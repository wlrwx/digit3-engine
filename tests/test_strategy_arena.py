import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from engine.integrity.lock_chain import lock_decision_snapshot
from engine.prediction.recommender import RecommenderParams, generate_recommendations
from engine.review.archive import build_forecast_archive
from engine.sources.draw_loader import DrawRecord, load_draws, load_lottery_configs
from engine.strategy.budget_guard import check_budget_guard, load_strategy_config

ROOT_DIR = Path(__file__).resolve().parent.parent
CFG = load_lottery_configs(ROOT_DIR)
STRAT = load_strategy_config(ROOT_DIR)


def _draw(issue: str, day: str, digits=(3, 5, 7), promo=False) -> DrawRecord:
    return DrawRecord(
        lottery="fc3d", issue=issue, draw_date=day,
        d1=digits[0], d2=digits[1], d3=digits[2],
        trial_d1=None, trial_d2=None, trial_d3=None,
        sales_rmb=50000000, is_promo=promo, limit_note="", source_type="official_verified",
    )


class TestTask3ActiveRiskAndStructuralPlays(unittest.TestCase):
    def test_budget_guard_action_plan_transitions_and_missing_config(self) -> None:
        # 1. Normal mode with active_risk_cfg=None fallback
        n_fc = check_budget_guard(
            "fc3d", cost_rmb=8, multiplier=1, consecutive_misses=0, month_loss_rmb=0,
            lottery_cfg=CFG["fc3d"], strategy_cfg={}, target_month="2026-12", active_risk_cfg=None,
        )
        self.assertEqual(n_fc["action_plan"]["mode"], "NORMAL")
        self.assertEqual(n_fc["action_plan"]["recommended_play_id"], "fc3d_hezhi_quad")
        self.assertEqual(n_fc["action_plan"]["recommended_budget_rmb"], 8)

        n_pl = check_budget_guard(
            "pl3", cost_rmb=20, multiplier=1, consecutive_misses=0, month_loss_rmb=0,
            lottery_cfg=CFG["pl3"], strategy_cfg={}, target_month="2026-12",
        )
        self.assertEqual(n_pl["action_plan"]["mode"], "NORMAL")
        self.assertEqual(n_pl["action_plan"]["recommended_play_id"], "zu6")

        # 2. Downshift at 4 misses or 70% monthly stop loss (140 RMB)
        d_fc = check_budget_guard(
            "fc3d", cost_rmb=8, multiplier=1, consecutive_misses=4, month_loss_rmb=20,
            lottery_cfg=CFG["fc3d"], strategy_cfg=STRAT, target_month="2026-12",
        )
        self.assertEqual(d_fc["action_plan"]["mode"], "DOWNSHIFT")
        self.assertEqual(d_fc["action_plan"]["recommended_play_id"], "fc3d_hezhi_opt")
        self.assertLessEqual(d_fc["action_plan"]["recommended_budget_rmb"], 6)

        d_pl = check_budget_guard(
            "pl3", cost_rmb=6, multiplier=1, consecutive_misses=1, month_loss_rmb=140,
            lottery_cfg=CFG["pl3"], strategy_cfg=STRAT, target_month="2026-12",
        )
        self.assertEqual(d_pl["action_plan"]["mode"], "DOWNSHIFT")
        self.assertEqual(d_pl["action_plan"]["recommended_play_id"], "pl3_zu6_light")

        # 3. Pause at 8 misses or monthly stop loss
        p_fc = check_budget_guard(
            "fc3d", cost_rmb=8, multiplier=1, consecutive_misses=8, month_loss_rmb=50,
            lottery_cfg=CFG["fc3d"], strategy_cfg=STRAT, target_month="2026-12",
        )
        self.assertEqual(p_fc["action_plan"]["mode"], "PAUSE")
        self.assertEqual(p_fc["action_plan"]["recommended_budget_rmb"], 0)
        self.assertIsNone(p_fc["action_plan"]["recommended_play_id"])

        # 4. Promo boost when not paused
        pr = check_budget_guard(
            "fc3d", cost_rmb=8, multiplier=1, consecutive_misses=4, month_loss_rmb=20,
            lottery_cfg=CFG["fc3d"], strategy_cfg=STRAT, target_month="2026-12",
            promo_active=True, promo_best_play_id="zu6",
        )
        self.assertEqual(pr["action_plan"]["mode"], "PROMO_BOOST")
        self.assertEqual(pr["action_plan"]["recommended_play_id"], "zu6")

    def test_recommender_outputs_structural_plays_without_breaking_core_five(self) -> None:
        fc_draws = load_draws(ROOT_DIR, "fc3d")
        rec_fc = generate_recommendations(
            "fc3d", "2026335", fc_draws, RecommenderParams(), fc3d_hezhi_prizes=CFG["fc3d"]["hezhi_prizes_rmb"]
        )
        for pid in ("zhixuan", "hezhi", "dantuo", "zu3", "zu6"):
            self.assertIn(pid, rec_fc["plays"])
        sp = rec_fc["structural_plays"]
        self.assertEqual(set(sp.keys()), {"fc3d_hezhi_opt", "fc3d_hezhi_quad", "fc3d_guess1d_3", "fc3d_guess1d_1"})
        self.assertEqual(sp["fc3d_hezhi_opt"]["cost_rmb"], 4)
        self.assertAlmostEqual(sp["fc3d_hezhi_opt"]["expected_return_rate"], 0.5475, places=4)
        self.assertAlmostEqual(sp["fc3d_guess1d_3"]["theoretical_hit_prob"], 0.657, places=4)
        self.assertEqual(len(sp["fc3d_guess1d_3"]["digits"]), 3)

        pl_draws = load_draws(ROOT_DIR, "pl3")
        rec_pl = generate_recommendations("pl3", "2026335", pl_draws, RecommenderParams())
        self.assertIn("pl3_zu6_light", rec_pl["structural_plays"])
        self.assertEqual(rec_pl["structural_plays"]["pl3_zu6_light"]["cost_rmb"], 6)
        self.assertEqual(rec_pl["structural_plays"]["pl3_zu6_light"]["tickets_count"], 3)

    def test_archive_promo_settlement_matches_ledger_and_handles_legacy_snapshots(self) -> None:
        promo_cfg = {"uplift_rmb": {"zhixuan": 0, "zu3": 0, "zu6": 20, "hezhi_12_15": 3}}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # sum=15 (3,5,7), guess_1d_3 contains 3
            d = _draw("2026330", "2026-12-10", digits=(3, 5, 7), promo=True)
            lock_decision_snapshot(
                root, "fc3d", "2026330",
                {
                    "plays": {"zu6": {"numbers": ["357"], "tickets_count": 1, "cost_rmb": 2}},
                    "structural_plays": {
                        "fc3d_hezhi_opt": {"target_sums": [12, 15], "tickets_count": 2, "cost_rmb": 4},
                        "fc3d_guess1d_3": {"digits": [3, 8, 9], "tickets_count": 3, "cost_rmb": 6},
                    },
                },
                locked_at=datetime(2026, 12, 9, 2, tzinfo=timezone.utc),
            )
            # Legacy snapshot without structural_plays
            lock_decision_snapshot(
                root, "fc3d", "2026331",
                {"plays": {"zu6": {"numbers": ["123"], "tickets_count": 1, "cost_rmb": 2}}},
                locked_at=datetime(2026, 12, 10, 2, tzinfo=timezone.utc),
            )
            arch = build_forecast_archive(root, "fc3d", [d], promo_cfg=promo_cfg, lottery_cfg=CFG["fc3d"])
            rec330 = [r for r in arch["records"] if r["issue"] == "2026330"][0]
            self.assertEqual(rec330["plays"]["zu6"]["payout_rmb"], 193)
            self.assertEqual(rec330["structural_plays"]["fc3d_hezhi_opt"]["payout_rmb"], 18)
            self.assertTrue(rec330["structural_plays"]["fc3d_hezhi_opt"]["hit"])
            self.assertEqual(rec330["structural_plays"]["fc3d_guess1d_3"]["payout_rmb"], 2)


if __name__ == "__main__":
    unittest.main()
