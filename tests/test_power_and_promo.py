import contextlib
import io
import random
import shutil
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from engine.backtest.statistics import (
    _binomial_pmf_list,
    _binomial_rejection_set,
    distribution_quantile,
    min_detectable_hit_rate,
    two_sided_binomial_p,
)
from engine.backtest.walk_forward import _convolve_once, _convolve_payout, run_walk_forward_backtest
from engine.integrity.lock_chain import lock_decision_snapshot
from engine.review.ledger import load_ledger, settle_virtual_ledger, summarize_ledger_by_play
from engine.selfcheck import run_selfcheck
from engine.sources.draw_loader import DrawRecord, load_draws
from engine.strategy.prizes import effective_prize

ROOT_DIR = Path(__file__).resolve().parent.parent
# 依赖开奖数据的测试读固定样本，新开奖不会改变测试结果
FIXTURE_ROOT = ROOT_DIR / "tests" / "fixtures" / "repo"


def _draw(issue: str, day: str, digits=(3, 5, 7), promo=False) -> DrawRecord:
    return DrawRecord(
        lottery="pl3", issue=issue, draw_date=day, d1=digits[0], d2=digits[1], d3=digits[2],
        trial_d1=None, trial_d2=None, trial_d3=None, sales_rmb=1, is_promo=promo,
        limit_note="", source_type="official_verified",
    )


class TestMinDetectableHitRate(unittest.TestCase):
    def test_rejection_set_matches_brute_force(self) -> None:
        for n, p0, alpha in ((40, 0.06, 0.05), (60, 0.015, 0.01), (25, 0.3, 0.05)):
            brute = sorted(k for k in range(n + 1) if two_sided_binomial_p(k, n, p0) <= alpha)
            self.assertEqual(sorted(_binomial_rejection_set(n, p0, alpha)), brute)

    def test_returned_rate_achieves_80_percent_power_and_is_minimal(self) -> None:
        n, p0, alpha = 100, 0.06, 0.05
        res = min_detectable_hit_rate(n, p0, alpha=alpha, power=0.8)
        rej = _binomial_rejection_set(n, p0, alpha)

        def power(p1):
            pm = _binomial_pmf_list(n, p1)
            return sum(pm[k] for k in rej)

        self.assertGreaterEqual(power(res["min_detectable_hit_rate"]), 0.8 - 1e-4)
        self.assertLess(power(res["min_detectable_hit_rate"] - 0.002), 0.8)
        self.assertAlmostEqual(res["min_detectable_hit_rate"], 0.1449, delta=0.003)
        self.assertAlmostEqual(res["min_detectable_ratio"], res["min_detectable_hit_rate"] / p0, delta=0.01)

    def test_more_data_detects_smaller_effects_and_tiny_samples_detect_nothing(self) -> None:
        rates = [min_detectable_hit_rate(n, 0.06)["min_detectable_hit_rate"] for n in (30, 100, 300, 1000)]
        self.assertEqual(rates, sorted(rates, reverse=True))
        self.assertIsNone(min_detectable_hit_rate(1, 0.06))  # 1 期：任何结果的 p 值都 > 0.05
        self.assertGreater(min_detectable_hit_rate(10, 0.005, alpha=0.01)["min_detectable_ratio"], 50)
        self.assertIsNone(min_detectable_hit_rate(0, 0.06))
        self.assertIsNone(min_detectable_hit_rate(50, 0.0))


class TestEffectivePrize(unittest.TestCase):
    CFG = {"enabled": False, "uplift_rmb": {"zhixuan": 100, "zu3": 50, "zu6": 20}, "by_issue": {"2026100": {"zu6": 7}}}

    def test_only_promo_draws_get_uplift(self) -> None:
        self.assertEqual(effective_prize("zu6", 173, False, "2026101", self.CFG), 173)
        self.assertEqual(effective_prize("zu6", 173, True, "2026101", self.CFG), 193)
        self.assertEqual(effective_prize("zhixuan", 1040, True, "2026101", self.CFG), 1140)
        self.assertEqual(effective_prize("zu3", 346, True, "2026101", self.CFG), 396)

    def test_combo_plays_use_zu6_uplift_and_by_issue_overrides(self) -> None:
        for pid in ("hezhi", "dantuo", "zu6"):
            self.assertEqual(effective_prize(pid, 173, True, "2026101", self.CFG), 193)
        self.assertEqual(effective_prize("zu6", 173, True, "2026100", self.CFG), 180)
        self.assertEqual(effective_prize("zu6", 173, True, "2026101", None), 173)
        self.assertEqual(effective_prize("zu6", 173, True, "2026101", {}), 173)


class TestPromoSettlement(unittest.TestCase):
    def test_ledger_resettles_when_promo_flag_is_added_later(self) -> None:
        cfg = {"uplift_rmb": {"zhixuan": 100, "zu3": 0, "zu6": 20}}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT_DIR / "config", root / "config")
            plays = {"plays": {
                "zhixuan": {"numbers": ["357"], "tickets_count": 1, "cost_rmb": 2},
                "zu6": {"numbers": ["357"], "tickets_count": 1, "cost_rmb": 2},
            }}
            lock_decision_snapshot(root, "pl3", "2026330", plays,
                                   locked_at=datetime(2026, 12, 9, 2, tzinfo=timezone.utc))
            hist = _draw("2026329", "2026-12-09", (3, 1, 1))

            settle_virtual_ledger(root, "pl3", [hist, _draw("2026330", "2026-12-10")], recent_n=5, promo_cfg=cfg)
            rows = {r["play_id"]: r for r in load_ledger(root, "pl3") if r["issue"] == "2026330"}
            self.assertEqual((rows["zu6"]["payout_rmb"], rows["zu6"]["prize_rmb"]), ("173", "173"))
            self.assertEqual(rows["zhixuan"]["payout_rmb"], "1040")

            # 事后补标 is_promo：已结算行按新口径自动重结算（锁盘快照不变）
            settle_virtual_ledger(root, "pl3", [hist, _draw("2026330", "2026-12-10", promo=True)],
                                  recent_n=5, promo_cfg=cfg)
            rows = {r["play_id"]: r for r in load_ledger(root, "pl3") if r["issue"] == "2026330"}
            self.assertEqual((rows["zu6"]["payout_rmb"], rows["zu6"]["prize_rmb"]), ("193", "193"))
            self.assertEqual(rows["zhixuan"]["payout_rmb"], "1140")
            self.assertEqual(rows["zu6"]["source_mode"], "locked_snapshot")
            # 随机理论期望同口径：期望净值 = p*奖金 - 成本
            self.assertAlmostEqual(float(rows["zu6"]["expected_random_net_rmb"]), 0.006 * 193 - 2, places=2)

    def test_walk_forward_promo_changes_expected_but_not_hits(self) -> None:
        draws = load_draws(FIXTURE_ROOT, "pl3")
        base = run_walk_forward_backtest("pl3", draws, eval_days=10)
        promo_draws = draws[:-3] + [
            DrawRecord(**{**d.__dict__, "is_promo": True}) for d in draws[-3:]
        ]
        cfg = {"uplift_rmb": {"zhixuan": 0, "zu3": 0, "zu6": 100}}
        promo = run_walk_forward_backtest("pl3", promo_draws, eval_days=10, promo_cfg=cfg)
        b, p = base["play_summaries"]["zu6"], promo["play_summaries"]["zu6"]
        self.assertEqual(b["hits"], p["hits"])
        delta = p["random_expected_net_rmb"] - b["random_expected_net_rmb"]
        self.assertTrue(3 * 100 * 0.05 <= delta <= 3 * 100 * 0.0601, delta)
        # 直选没有加奖，必须完全不变
        self.assertEqual(base["play_summaries"]["zhixuan"], promo["play_summaries"]["zhixuan"])

    def test_payout_band_equals_hit_band_when_prize_is_constant(self) -> None:
        rng = random.Random(11)
        hit_dist, pay_dist = [1.0], {0: 1.0}
        for _ in range(40):
            p = rng.choice((0.054, 0.06))
            hit_dist = _convolve_once(hit_dist, p)
            pay_dist = _convolve_payout(pay_dist, p, 173)
        self.assertAlmostEqual(sum(pay_dist.values()), 1.0, places=12)
        for q in (0.05, 0.5, 0.95):
            acc, got = 0.0, None
            for payout in sorted(pay_dist):
                acc += pay_dist[payout]
                if acc >= q:
                    got = payout
                    break
            self.assertEqual(got, distribution_quantile(hit_dist, q) * 173)

    def test_selfcheck_warns_on_promo_draw_without_uplift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT_DIR / "config", root / "config")
            shutil.copytree(FIXTURE_ROOT / "data", root / "data")
            csv_path = root / "data" / "pl3" / "draws.csv"
            lines = csv_path.read_text(encoding="utf-8").splitlines()
            header = lines[0].split(",")
            idx = header.index("is_promo")
            cols = lines[-1].split(",")
            cols[idx] = "1"
            lines[-1] = ",".join(cols)
            csv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            latest_day = max(
                date.fromisoformat(load_draws(root, lot)[-1].draw_date) for lot in ("pl3", "fc3d")
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                ok = run_selfcheck(root, today=latest_day + timedelta(days=1))
            self.assertTrue(ok, buf.getvalue())
            self.assertIn("未配置加奖金额", buf.getvalue())


class TestForwardSummary(unittest.TestCase):
    def _row(self, issue, mode, hit, tickets=10, cost=20):
        return {
            "issue": issue, "play_id": "zu6", "source_mode": mode, "cost_rmb": str(cost),
            "payout_rmb": str(173 if hit else 0), "hit": str(int(hit)), "tickets_count": str(tickets),
            "expected_random_net_rmb": "-9.62",
        }

    def test_forward_block_counts_only_locked_rows_and_reports_power(self) -> None:
        rows = [self._row(f"20260{i:02d}", "walk_forward_replay", i % 5 == 0) for i in range(30)]
        rows += [self._row("2026330", "locked_snapshot", True), self._row("2026331", "locked_snapshot", False)]
        s = summarize_ledger_by_play(rows)["zu6"]
        f = s["forward"]
        self.assertEqual((f["issues_count"], f["hits"], f["total_cost_rmb"], f["net_rmb"]), (2, 1, 40, 133))
        self.assertAlmostEqual(f["theoretical_hit_prob"], 0.06, places=6)
        self.assertGreater(f["min_detectable_ratio"], 10)  # 2 期：只有近乎全中才可能被检出
        self.assertEqual(s["replay_issues_count"], 30)
        self.assertEqual(s["issues_count"], 32)

    def test_forward_block_single_issue_detects_nothing(self) -> None:
        s = summarize_ledger_by_play([self._row("2026330", "locked_snapshot", True)])["zu6"]
        self.assertIsNone(s["forward"]["min_detectable_hit_rate"])

    def test_forward_block_with_no_locked_rows(self) -> None:
        s = summarize_ledger_by_play([self._row("2026001", "walk_forward_replay", False)])["zu6"]
        self.assertEqual(s["forward"]["issues_count"], 0)
        self.assertIsNone(s["forward"]["min_detectable_ratio"])

    def test_forward_block_reports_ratio_when_sample_is_large_enough(self) -> None:
        rows = [self._row(f"2026{i:03d}", "locked_snapshot", i % 17 == 0) for i in range(400)]
        f = summarize_ledger_by_play(rows)["zu6"]["forward"]
        self.assertEqual(f["issues_count"], 400)
        self.assertTrue(1.0 < f["min_detectable_ratio"] < 2.0)


if __name__ == "__main__":
    unittest.main()
