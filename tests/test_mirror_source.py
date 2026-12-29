"""17500 镜像源解析与双镜像降级核验的离线单测（零网络依赖）。"""

import csv
import shutil
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

from engine.selfcheck import is_single_source
from engine.sources.draw_loader import load_draws
from engine.sources.fetcher import (
    CSV_HEADER,
    MIRROR_DUAL_TAG,
    RawDrawCandidate,
    append_verified_draws,
    cross_verify_batch,
    parse_17500_mirror,
)
from scripts.check_sources import trailing_single_source
from scripts.sync_draws import _pair_verify

ROOT_DIR = Path(__file__).resolve().parent.parent


def _pl3_line(issue: str, draw_date: str, d1: int, d2: int, d3: int, sales: int) -> str:
    return f"{issue} {draw_date} {d1} {d2} {d3} {sales} 12589 1040 0 346 43337 173"


class Parse17500MirrorTest(unittest.TestCase):
    def test_pl3_valid_lines_parsed_garbage_skipped(self) -> None:
        text = "\n".join(
            [
                _pl3_line("2026001", "2026-01-01", 1, 2, 3, 45748240),
                _pl3_line("2026002", "2026-01-02", 4, 5, 6, 47964642),
                "开奖公告 数据仅供参考",
                _pl3_line("2026003", "not-a-date", 7, 8, 9, 11111111),
                _pl3_line("2609", "2026-01-04", 1, 1, 1, 22222222),
                _pl3_line("2026004", "2026-01-05", 1, 10, 2, 33333333),
            ]
        )
        rows = parse_17500_mirror("pl3", text)
        self.assertEqual([r.issue for r in rows], ["2026001", "2026002"])
        first = rows[0]
        self.assertEqual((first.d1, first.d2, first.d3), (1, 2, 3))
        self.assertEqual(first.draw_date, "2026-01-01")
        self.assertEqual(first.sales_rmb, 45748240)
        self.assertEqual(first.source_name, "mirror_17500")
        self.assertIsNone(first.trial_d1)

    def test_fc3d_sales_skips_extra_single_digit_tokens_and_trial_ignored(self) -> None:
        # 真实格式：期号 日期 开奖3位 试机号3位(不采信) 2位杂项 销量 ...
        text = "2026348 2026-12-28 3 9 1 2 6 5 1 1 99981142 0 1040 0 346 0 173\n"
        rows = parse_17500_mirror("fc3d", text)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row.d1, row.d2, row.d3), (3, 9, 1))
        self.assertEqual(row.sales_rmb, 99981142)
        self.assertIsNone(row.trial_d1)
        self.assertIsNone(row.trial_d2)
        self.assertIsNone(row.trial_d3)

    def test_future_issue_dropped_and_empty_text_yields_nothing(self) -> None:
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        self.assertEqual(parse_17500_mirror("pl3", _pl3_line("2026999", tomorrow, 1, 2, 3, 12345678)), [])
        self.assertEqual(parse_17500_mirror("fc3d", "完全乱码内容\n\n"), [])


class PairVerifyTest(unittest.TestCase):
    def _cand(
        self, issue: str, digits=(1, 2, 3), draw_date: str = "2026-12-28", name: str = "official_500_fallback"
    ) -> RawDrawCandidate:
        d1, d2, d3 = digits
        return RawDrawCandidate("pl3", issue, draw_date, d1, d2, d3, source_name=name)

    def test_paired_gets_degraded_tag_unpaired_falls_to_single(self) -> None:
        primary = [self._cand("2026347"), self._cand("2026348")]
        mirror = [self._cand("2026347", name="mirror_17500")]
        verified, rejects = _pair_verify(primary, mirror, MIRROR_DUAL_TAG, allow_single_unpaired=True)
        tags = {c.issue: c.source_name for c in verified}
        self.assertEqual(tags, {"2026347": MIRROR_DUAL_TAG, "2026348": "official_500_fallback_single"})
        self.assertEqual(rejects, [])

    def test_unpaired_blocked_when_single_source_not_allowed(self) -> None:
        primary = [self._cand("2026347"), self._cand("2026348")]
        mirror = [self._cand("2026347", name="mirror_17500")]
        verified, rejects = _pair_verify(primary, mirror, MIRROR_DUAL_TAG, allow_single_unpaired=False)
        self.assertEqual([c.issue for c in verified], ["2026347"])
        self.assertEqual(len(rejects), 1)
        self.assertIn("2026348", rejects[0])

    def test_digit_mismatch_between_mirrors_is_never_written(self) -> None:
        primary = [self._cand("2026348", digits=(1, 2, 3))]
        mirror = [self._cand("2026348", digits=(9, 9, 9), name="mirror_17500")]
        verified, rejects = _pair_verify(primary, mirror, "official_verified", allow_single_unpaired=True)
        self.assertEqual(verified, [])
        self.assertEqual(len(rejects), 1)
        self.assertIn("号码不一致", rejects[0])

    def test_verified_tag_default_keeps_legacy_behavior(self) -> None:
        primary = [self._cand("2026348", name="official_sporttery")]
        secondary = [self._cand("2026348", name="secondary_500")]
        verified, rejects = cross_verify_batch(primary, secondary, require_secondary=True)
        self.assertEqual(verified[0].source_name, "official_verified")
        self.assertEqual(rejects, [])


class MirrorDualUpgradeTest(unittest.TestCase):
    def test_dual_fallback_row_upgrades_when_official_pair_returns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT_DIR / "config", root / "config")
            data_dir = root / "data" / "pl3"
            data_dir.mkdir(parents=True)
            csv_path = data_dir / "draws.csv"
            with csv_path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(CSV_HEADER)
                writer.writerow(["2026347", "2026-12-27", 7, 5, 5, "", "", "", 46165108, 0, "", MIRROR_DUAL_TAG])

            official = [RawDrawCandidate("pl3", "2026347", "2026-12-27", 7, 5, 5, sales_rmb=46165108, source_name="official_sporttery")]
            secondary = [RawDrawCandidate("pl3", "2026347", "2026-12-27", 7, 5, 5, sales_rmb=46165108, source_name="secondary_500")]
            verified, _ = cross_verify_batch(official, secondary, require_secondary=True)
            res = append_verified_draws(root, "pl3", verified)
            self.assertEqual(res["enriched"], 1)
            self.assertEqual(load_draws(root, "pl3")[-1].source_type, "official_verified")

    def test_legacy_500_single_row_upgrades_to_mirror_dual(self) -> None:
        # 旧的纯 500 单源行在补采中被 500+17500 双镜像互证后，标签升级为双镜像互核；
        # 但号码不一致的候选绝不能改写历史行
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT_DIR / "config", root / "config")
            data_dir = root / "data" / "pl3"
            data_dir.mkdir(parents=True)
            with (data_dir / "draws.csv").open("w", encoding="utf-8", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(CSV_HEADER)
                writer.writerow(["2026347", "2026-12-27", 7, 5, 5, "", "", "", 46165108, 0, "", "official_500_fallback_single"])

            dual = RawDrawCandidate("pl3", "2026347", "2026-12-27", 7, 5, 5, sales_rmb=46165108, source_name=MIRROR_DUAL_TAG)
            res = append_verified_draws(root, "pl3", [dual])
            self.assertEqual(res["enriched"], 1)
            self.assertEqual(load_draws(root, "pl3")[-1].source_type, MIRROR_DUAL_TAG)

            wrong = RawDrawCandidate("pl3", "2026347", "2026-12-27", 1, 2, 3, source_name=MIRROR_DUAL_TAG)
            res2 = append_verified_draws(root, "pl3", [wrong])
            self.assertEqual(res2["enriched"], 0)
            last = load_draws(root, "pl3")[-1]
            self.assertEqual(last.digits, (7, 5, 5))
            self.assertEqual(last.source_type, MIRROR_DUAL_TAG)

    def test_mirror_dual_is_not_single_but_stays_upgradable(self) -> None:
        self.assertFalse(is_single_source(MIRROR_DUAL_TAG))
        self.assertTrue(is_single_source("official_500_fallback_single"))
        self.assertTrue(is_single_source("official_sporttery_single"))
        # 保留 _single 字样：官网恢复后 append_verified_draws 据此升级为 official_verified
        self.assertIn("_single", MIRROR_DUAL_TAG)
        rows = [SimpleNamespace(source_type=t) for t in (MIRROR_DUAL_TAG,) * 5]
        self.assertEqual(trailing_single_source(rows), 0)
        rows.append(SimpleNamespace(source_type="official_500_fallback_single"))
        self.assertEqual(trailing_single_source(rows), 1)


if __name__ == "__main__":
    unittest.main()
