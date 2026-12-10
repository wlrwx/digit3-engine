import tempfile
import unittest
from pathlib import Path

from engine.backtest.experiments import run_all_experiments
from engine.backtest.walk_forward import run_walk_forward_backtest
from engine.integrity.lock_chain import lock_decision_snapshot, verify_snapshot_integrity
from engine.prediction.morphology import (
    classify_combo,
    digit_edge_mid,
    digit_prime,
    filter_combos,
)
from engine.prediction.recommender import RecommenderParams, generate_recommendations
from engine.sources.draw_loader import load_draws, load_lottery_configs
from engine.sources.fetcher import RawDrawCandidate, cross_verify_candidates
from engine.strategy.budget_guard import check_budget_guard, load_strategy_config
from engine.strategy.play_templates import evaluate_play_template

ROOT_DIR = Path(__file__).resolve().parent.parent


class TestDigit3Engine(unittest.TestCase):
    def test_circle_morphology_rules_and_full_filters(self) -> None:
        self.assertEqual(digit_prime(1), "质")
        self.assertEqual(digit_prime(4), "合")
        self.assertEqual(digit_edge_mid(8), "边")
        self.assertEqual(digit_edge_mid(5), "中")

        info = classify_combo((1, 2, 3))
        self.assertTrue(info["is_tractor"])
        self.assertEqual(info["group_type"], "组六")
        self.assertEqual(info["sum"], 6)

        corridor = filter_combos(
            sum_min=12,
            sum_max=16,
            span_min=3,
            span_max=7,
            allowed_group_types=("组六",),
            dan_digits=(5,),
            big_count_allowed=(1, 2),
            odd_count_allowed=(1, 2),
            exclude_tractor=True,
            exclude_all_same_road=True,
        )
        self.assertGreater(len(corridor), 10)
        for c in corridor:
            self.assertIn(5, c)

    def test_play_templates_math(self) -> None:
        p9 = evaluate_play_template("kill1_pack9_zu6")
        self.assertEqual(p9.tickets_count, 84)
        self.assertEqual(p9.cost_rmb, 168)

        d2 = evaluate_play_template("two_dan_all_tuo_zu6")
        self.assertEqual(d2.tickets_count, 8)
        self.assertEqual(d2.cost_rmb, 16)

        hp = evaluate_play_template("half_pack_1_8")
        self.assertEqual(hp.tickets_count, 125)
        self.assertEqual(hp.cost_rmb, 250)

    def test_five_play_recommendations_and_walk_forward(self) -> None:
        for lot in ("pl3", "fc3d"):
            draws = load_draws(ROOT_DIR, lot)
            rec = generate_recommendations(lot, "2026251", draws, params=RecommenderParams())
            for pid in ("zhixuan", "hezhi", "dantuo", "zu3", "zu6"):
                self.assertIn(pid, rec["plays"])
                pobj = rec["plays"][pid]
                self.assertGreater(len(pobj["numbers"]), 0)
                self.assertTrue(pobj["within_budget"])

            if lot == "fc3d":
                self.assertIsNotNone(rec["plays"]["dantuo"]["fc3d_dingwei_ref"])
            else:
                self.assertIsNone(rec["plays"]["dantuo"]["fc3d_dingwei_ref"])

            wf = run_walk_forward_backtest(lot, draws, eval_days=10)
            self.assertEqual(wf["eval_days"], 10)
            self.assertEqual(len(wf["daily_records"]), 10)
            self.assertGreaterEqual(len(wf["tuning_suggestions"]), 4)

    def test_isolation_and_budget_guards(self) -> None:
        cfgs = load_lottery_configs(ROOT_DIR)
        strat = load_strategy_config(ROOT_DIR)
        self.assertEqual(cfgs["pl3"]["max_multiplier"], 99)
        self.assertEqual(cfgs["fc3d"]["max_multiplier"], 50)
        self.assertFalse(cfgs["pl3"]["has_trial_code"])
        self.assertTrue(cfgs["fc3d"]["has_trial_code"])

        res_bad = check_budget_guard(
            "fc3d", cost_rmb=40, multiplier=2, consecutive_misses=0,
            month_loss_rmb=0, lottery_cfg=cfgs["fc3d"], strategy_cfg=strat,
        )
        self.assertFalse(res_bad["allowed"])
        self.assertGreaterEqual(len(res_bad["reasons"]), 2)

    def test_cross_verification_and_experiments_and_lock(self) -> None:
        p = RawDrawCandidate(lottery="pl3", issue="2026999", draw_date="2026-12-09", d1=1, d2=2, d3=3)
        s_ok = RawDrawCandidate(lottery="pl3", issue="2026999", draw_date="2026-12-09", d1=1, d2=2, d3=3)
        s_bad = RawDrawCandidate(lottery="pl3", issue="2026999", draw_date="2026-12-09", d1=1, d2=2, d3=4)

        ok1, _ = cross_verify_candidates(p, s_ok, require_secondary=True)
        ok2, _ = cross_verify_candidates(p, s_bad, require_secondary=True)
        self.assertTrue(ok1)
        self.assertFalse(ok2)

        draws_3d = load_draws(ROOT_DIR, "fc3d")
        exps = run_all_experiments("fc3d", draws_3d, min_samples=200)
        self.assertEqual(len(exps), 3)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            snap = lock_decision_snapshot(tmp_root, "pl3", "2026251", [{"id": "test", "tickets": 8}])
            self.assertTrue(verify_snapshot_integrity(snap))
            snap["strategies"][0]["tickets"] = 999
            self.assertFalse(verify_snapshot_integrity(snap))


if __name__ == "__main__":
    unittest.main()
