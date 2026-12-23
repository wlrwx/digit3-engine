import unittest

from engine.integrity.lock_chain import compute_sha256
from engine.review.advice import build_advice_ledger, resolve_pick
from engine.sources.draw_loader import DrawRecord

STRATEGIES = {
    "plays": {"zu6": {"numbers": ["123", "456"]}},
    "structural_plays": {"fc3d_hezhi_opt": {"target_sums": [12, 15]}},
}


def _draw(issue: str, day: str, digits: tuple) -> DrawRecord:
    return DrawRecord("fc3d", issue, day, *digits, None, None, None, 0, False, "", "official_verified")


def _snap(issue: str, locked: str, plan: dict) -> dict:
    snap = {"lottery": "fc3d", "target_issue": issue, "strategies": {**STRATEGIES, "action_plan": plan}}
    snap["sha256"] = compute_sha256(dict(snap))  # v1 口径：哈希只覆盖这三个字段
    snap["locked_at_utc"] = locked
    return snap


def _plan(cost: int, play_id) -> dict:
    return {"mode": "NORMAL" if cost else "PAUSE", "recommended_budget_rmb": cost, "recommended_play_id": play_id}


class AdviceLedgerTest(unittest.TestCase):
    def test_records_only_what_was_advised(self) -> None:
        draws = [
            _draw("2026001", "2026-12-01", (3, 2, 1)),  # 组六 123 中
            _draw("2026002", "2026-12-02", (4, 4, 4)),  # 和数 12 中
            _draw("2026003", "2026-12-03", (1, 2, 3)),  # 建议停手
        ]
        snaps = [
            _snap("2026001", "2026-11-30T14:00:00Z", _plan(20, "zu6")),
            _snap("2026002", "2026-12-01T14:00:00Z", _plan(4, "fc3d_hezhi_opt")),
            _snap("2026003", "2026-12-02T14:00:00Z", _plan(0, None)),
            _snap("2026004", "2026-12-03T14:00:00Z", _plan(20, "zu6")),  # 未开奖
        ]
        cfg = {"hezhi_prizes_rmb": {"12": 15, "15": 15}}
        ledger = build_advice_ledger("fc3d", snaps, draws, cfg)
        self.assertEqual(ledger["issues_count"], 3)
        self.assertEqual(ledger["bought_count"], 2)
        self.assertEqual(ledger["total_cost_rmb"], 24)
        self.assertEqual(ledger["total_payout_rmb"], 173 + 15)

    def test_resolve_pick_rejects_unknown_play_id(self) -> None:
        self.assertIsNone(resolve_pick(STRATEGIES, "unknown_play"))
        self.assertIsNone(resolve_pick({**STRATEGIES, "structural_plays": {"fc3d_guess1d_3": {"digits": [1, 2, 3]}}}, "fc3d_guess1d_3"))


if __name__ == "__main__":
    unittest.main()
