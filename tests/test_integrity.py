import contextlib
import io
import json
import shutil
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from engine.integrity.lock_chain import (
    GENESIS_PREV,
    SCHEMA_VERSION,
    compute_sha256,
    list_snapshots,
    lock_before_draw,
    lock_decision_snapshot,
    verify_chain,
    verify_snapshot_integrity,
)
from engine.selfcheck import run_selfcheck
from engine.sources.draw_loader import load_draws

ROOT_DIR = Path(__file__).resolve().parent.parent
# 依赖开奖数据的测试读固定样本，新开奖不会改变测试结果
FIXTURE_ROOT = ROOT_DIR / "tests" / "fixtures" / "repo"
PLAYS = {"plays": {"zu6": {"numbers": ["123"], "tickets_count": 1, "cost_rmb": 2}}}


def _utc(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc)


def _legacy_snapshot(issue: str, plays=PLAYS) -> dict:
    core = {"lottery": "pl3", "target_issue": issue, "strategies": plays}
    return {**core, "locked_at_utc": "2026-01-01T00:00:00Z", "sha256": compute_sha256(core)}


class TestLockChainV2(unittest.TestCase):
    def test_new_snapshots_are_v2_and_chained(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = lock_decision_snapshot(root, "pl3", "2026001", PLAYS, locked_at=_utc(2026, 1, 1, 2))
            b = lock_decision_snapshot(root, "pl3", "2026002", PLAYS, locked_at=_utc(2026, 1, 2, 2))
            self.assertEqual(a["schema_version"], SCHEMA_VERSION)
            self.assertEqual(a["prev_sha256"], GENESIS_PREV)
            self.assertEqual(b["prev_sha256"], a["sha256"])
            self.assertTrue(verify_snapshot_integrity(a) and verify_snapshot_integrity(b))
            self.assertEqual(verify_chain(list_snapshots(root, "pl3")), [])

    def test_existing_snapshot_is_never_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = lock_decision_snapshot(root, "pl3", "2026001", PLAYS, locked_at=_utc(2026, 1, 1, 2))
            again = lock_decision_snapshot(root, "pl3", "2026001", {"plays": {}}, locked_at=_utc(2026, 1, 5, 2))
            self.assertEqual(first, again)

    def test_timestamp_is_now_covered_by_the_hash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            snap = lock_decision_snapshot(Path(tmp), "pl3", "2026001", PLAYS, locked_at=_utc(2026, 1, 1, 2))
            snap["locked_at_utc"] = "2026-01-01T00:00:00Z"
            self.assertFalse(verify_snapshot_integrity(snap))
        # v1 的时间戳不受保护：这正是升级到 v2 的原因
        legacy = _legacy_snapshot("2026001")
        legacy["locked_at_utc"] = "2099-01-01T00:00:00Z"
        self.assertTrue(verify_snapshot_integrity(legacy))

    def test_v2_chains_onto_legacy_predecessor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snap_dir = root / "data" / "pl3" / "snapshots"
            snap_dir.mkdir(parents=True)
            legacy = _legacy_snapshot("2026001")
            (snap_dir / "2026001.json").write_text(json.dumps(legacy), encoding="utf-8")
            nxt = lock_decision_snapshot(root, "pl3", "2026002", PLAYS, locked_at=_utc(2026, 1, 2, 2))
            self.assertEqual(nxt["prev_sha256"], legacy["sha256"])
            self.assertEqual(verify_chain(list_snapshots(root, "pl3")), [])

    def test_chain_detects_rewrite_deletion_and_downgrade(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i, issue in enumerate(("2026001", "2026002", "2026003")):
                lock_decision_snapshot(root, "pl3", issue, PLAYS, locked_at=_utc(2026, 1, i + 1, 2))
            snaps = list_snapshots(root, "pl3")
            self.assertEqual(verify_chain(snaps), [])

            # 删除中间快照
            self.assertTrue(verify_chain([snaps[0], snaps[2]]))

            # 改写中间快照并"重算哈希"：自身校验通过，但后一期的 prev_sha256 对不上
            forged = json.loads(json.dumps(snaps[1]))
            forged["strategies"] = {"plays": {"zu6": {"numbers": ["999"], "tickets_count": 1, "cost_rmb": 2}}}
            from engine.integrity.lock_chain import _hash_input
            forged["sha256"] = compute_sha256(_hash_input(forged))
            self.assertTrue(verify_snapshot_integrity(forged))
            problems = verify_chain([snaps[0], forged, snaps[2]])
            self.assertEqual(len(problems), 1)
            self.assertIn("2026003", problems[0])

            # 降级：把中间快照换成合法的 legacy 格式
            downgraded = _legacy_snapshot("2026002")
            self.assertTrue(verify_snapshot_integrity(downgraded))
            self.assertTrue(any("legacy" in p for p in verify_chain([snaps[0], downgraded, snaps[2]])))

    def test_lock_before_draw_deadline(self) -> None:
        snap = {"locked_at_utc": "2026-12-10T09:06:09Z"}  # 北京 17:06
        self.assertTrue(lock_before_draw(snap, "2026-12-10"))
        self.assertFalse(lock_before_draw({"locked_at_utc": "2026-12-10T12:30:00Z"}, "2026-12-10"))  # 北京 20:30
        self.assertTrue(lock_before_draw({"locked_at_utc": "2026-12-09T14:00:00Z"}, "2026-12-10"))
        self.assertFalse(lock_before_draw({"locked_at_utc": "garbage"}, "2026-12-10"))
        self.assertFalse(lock_before_draw({}, "2026-12-10"))


class TestSelfcheckLockTiming(unittest.TestCase):
    def _fresh_root(self, tmp: str) -> Path:
        root = Path(tmp)
        shutil.copytree(ROOT_DIR / "config", root / "config")
        shutil.copytree(FIXTURE_ROOT / "data", root / "data")
        for lot in ("pl3", "fc3d"):
            shutil.rmtree(root / "data" / lot / "snapshots", ignore_errors=True)
        return root

    def _run(self, root: Path):
        latest_day = max(
            date.fromisoformat(load_draws(root, lot)[-1].draw_date) for lot in ("pl3", "fc3d")
        )
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ok = run_selfcheck(root, today=latest_day + timedelta(days=1))
        return ok, buf.getvalue()

    def test_late_lock_is_blocked_and_timely_lock_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._fresh_root(tmp)
            # 期号 2026329 开奖日 2026-12-09；开奖前一天锁盘 -> 通过
            lock_decision_snapshot(root, "pl3", "2026329", PLAYS, locked_at=_utc(2026, 12, 8, 14))
            ok, out = self._run(root)
            self.assertTrue(ok, out)

        with tempfile.TemporaryDirectory() as tmp:
            root = self._fresh_root(tmp)
            # 开奖当日 22:00（北京）才"锁盘" -> 不能证明开奖前，必须失败
            lock_decision_snapshot(root, "pl3", "2026329", PLAYS, locked_at=_utc(2026, 12, 9, 14))
            ok, out = self._run(root)
            self.assertFalse(ok)
            self.assertIn("不早于开奖日", out)

    def test_chain_break_is_blocked_by_selfcheck(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._fresh_root(tmp)
            lock_decision_snapshot(root, "pl3", "2026328", PLAYS, locked_at=_utc(2026, 12, 7, 2))
            lock_decision_snapshot(root, "pl3", "2026329", PLAYS, locked_at=_utc(2026, 12, 8, 2))
            lock_decision_snapshot(root, "pl3", "2026330", PLAYS, locked_at=_utc(2026, 12, 9, 2))
            ok, out = self._run(root)
            self.assertTrue(ok, out)
            (root / "data" / "pl3" / "snapshots" / "2026329.json").unlink()  # 删除中间快照
            ok, out = self._run(root)
            self.assertFalse(ok)
            self.assertIn("哈希链异常", out)


if __name__ == "__main__":
    unittest.main()
