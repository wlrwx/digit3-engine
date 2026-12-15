import unittest
from pathlib import Path

from engine.sources.draw_loader import load_lottery_configs
from engine.strategy.play_templates import compute_variance_profiles, evaluate_play_template
from engine.strategy.rtp_table import build_rtp_table

ROOT_DIR = Path(__file__).resolve().parent.parent
CFG = load_lottery_configs(ROOT_DIR)


class TestExactRtpAndTemplates(unittest.TestCase):
    def test_one_dan_all_tuo_mix_exact_rtp_and_promo_response(self) -> None:
        base = evaluate_play_template("one_dan_all_tuo_mix")
        self.assertAlmostEqual(base.expected_return_rate, 0.5190, places=4)
        self.assertAlmostEqual(sum(x["prob"] for x in base.payout_pmf), 1.0, places=9)
        promo = evaluate_play_template(
            "one_dan_all_tuo_mix",
            promo_uplift_zhixuan=100,
            promo_uplift_zu3=40,
            promo_uplift_zu6=20,
        )
        expected_promo_rtp = (216 * 193 + 54 * 386 + 1 * 1140) / (1000 * 110)
        self.assertAlmostEqual(promo.expected_return_rate, expected_promo_rtp, places=4)

    def test_rtp_table_emits_exact_pmf_sigma_and_overlap_metadata(self) -> None:
        t = build_rtp_table("fc3d", CFG["fc3d"])
        by_id = {p["play_id"]: p for p in t["plays"]}
        g1d = by_id["guess_1d"]
        self.assertAlmostEqual(sum(x["prob"] for x in g1d["payout_pmf"]), 1.0, places=9)
        self.assertAlmostEqual(g1d["exact_sigma_rmb"], 7.5285, delta=0.01)
        self.assertEqual(g1d["max_distinct_bets"], 10)
        self.assertEqual(g1d["overlap_mode"], "overlapping")
        self.assertEqual(by_id["guess_triple"]["overlap_mode"], "single_event")
        self.assertEqual(by_id["guess_triple"]["max_distinct_bets"], 1)
        self.assertEqual(by_id["guess_size"]["max_distinct_bets"], 2)
        self.assertEqual(by_id["zhixuan"]["play_type"], "zhixuan")

    def test_fc3d_variance_profiles_include_structural_low_loss_and_high_hit(self) -> None:
        ids = {p["profile_id"] for p in compute_variance_profiles("fc3d", budget_cap_rmb=20)}
        self.assertIn("fc3d_hezhi_12_15", ids)
        self.assertIn("fc3d_guess1d_3", ids)


if __name__ == "__main__":
    unittest.main()
