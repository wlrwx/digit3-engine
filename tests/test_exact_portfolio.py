import unittest
from pathlib import Path

from engine.sources.draw_loader import load_lottery_configs
from engine.strategy.exact_portfolio import (
    build_coverage_tables,
    build_portfolio_optimizer,
    compute_promo_thresholds,
    enumerate_guess_1d_pack,
    enumerate_hezhi_pack,
    evaluate_pmf,
)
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

    def test_guess_1d_subset_symmetry_and_coverage_table(self) -> None:
        prizes = CFG["fc3d"]["prizes_rmb"]
        p_a = enumerate_guess_1d_pack(3, prizes, digits=(0, 1, 2))
        p_b = enumerate_guess_1d_pack(3, prizes, digits=(2, 5, 9))
        self.assertEqual(p_a["payout_pmf"], p_b["payout_pmf"])
        self.assertAlmostEqual(p_a["hit_prob"], 0.657, places=4)
        self.assertAlmostEqual(p_a["rtp"], 0.5200, places=4)

        tables = build_coverage_tables("fc3d", CFG["fc3d"])
        g1d = tables["guess_1d"]
        self.assertEqual(len(g1d), 10)
        self.assertAlmostEqual(g1d["5"]["hit_prob"], 0.875, places=4)
        self.assertAlmostEqual(g1d["10"]["hit_prob"], 1.0, places=6)
        for row in g1d.values():
            self.assertAlmostEqual(row["rtp"], 0.5200, places=4)
            self.assertAlmostEqual(sum(x["prob"] for x in row["payout_pmf"]), 1.0, places=9)
        self.assertEqual(build_coverage_tables("pl3", CFG["pl3"]), {})

    def test_hezhi_corridor_packs_exact_metrics(self) -> None:
        hp = CFG["fc3d"]["hezhi_prizes_rmb"]
        p2 = enumerate_hezhi_pack((12, 15), hp)
        self.assertEqual(p2["cost_rmb"], 4)
        self.assertAlmostEqual(p2["hit_prob"], 0.146, places=4)
        self.assertAlmostEqual(p2["profit_prob"], 0.146, places=4)
        self.assertAlmostEqual(p2["rtp"], 0.5475, places=4)

        p4 = enumerate_hezhi_pack((12, 13, 14, 15), hp)
        self.assertEqual(p4["cost_rmb"], 8)
        self.assertAlmostEqual(p4["hit_prob"], 0.296, places=4)
        self.assertAlmostEqual(p4["rtp"], 4290 / 8000, places=3)

        # evaluate_pmf sanity check
        m = evaluate_pmf(p2["payout_pmf"], 4)
        self.assertAlmostEqual(m["loss_rate"], 0.4525, places=4)

    def test_pareto_frontier_non_dominance_and_archetypes(self) -> None:
        opt = build_portfolio_optimizer("fc3d", CFG["fc3d"], budget_cap_rmb=20)
        cands = opt["candidates"]
        pareto = [c for c in cands if c["is_pareto"]]
        self.assertGreaterEqual(len(pareto), 3)
        for a in pareto:
            for b in cands:
                dominates = (
                    b["loss_rate"] <= a["loss_rate"]
                    and b["hit_prob"] >= a["hit_prob"]
                    and b["exact_sigma_rmb"] <= a["exact_sigma_rmb"]
                    and (
                        b["loss_rate"] < a["loss_rate"]
                        or b["hit_prob"] > a["hit_prob"]
                        or b["exact_sigma_rmb"] < a["exact_sigma_rmb"]
                    )
                )
                self.assertFalse(dominates, f"{b['id']} dominates {a['id']}")
        self.assertAlmostEqual(opt["recommended"]["min_loss"]["rtp"], 0.5475, places=4)
        self.assertGreaterEqual(opt["recommended"]["max_hit"]["hit_prob"], 0.875)

    def test_promo_thresholds_breakeven_roundtrip_and_none_fallback(self) -> None:
        rows = compute_promo_thresholds("fc3d", CFG["fc3d"], None)
        self.assertGreaterEqual(len(rows), 5)
        for r in rows:
            roundtrip = (r["base_expected_payout_rmb"] + r["hit_prob"] * r["uplift_for_rtp_100"]) / r["cost_rmb"]
            self.assertAlmostEqual(roundtrip, 1.0, places=3)

    def test_hezhi_pack_and_guess_1d_pmf_carry_tier_tags_for_promo(self) -> None:
        hp = CFG["fc3d"]["hezhi_prizes_rmb"]
        p2 = enumerate_hezhi_pack((12, 15), hp)
        self.assertEqual([x["tier"] for x in p2["payout_pmf"] if x["payout"] > 0], ["hezhi_12_15"])

        # 11/16 与 12/15 同为 15 元但属于不同加奖档位，必须分桶不混淆
        p6 = enumerate_hezhi_pack((11, 12, 13, 14, 15, 16), hp)
        tiers_at_15 = {x["tier"] for x in p6["payout_pmf"] if x["payout"] == 15}
        self.assertEqual(tiers_at_15, {"hezhi_12_15", "hezhi_other"})

        # variance_profiles 的 fc3d_hezhi_12_15 也应带 tier 标签
        vp = {p["profile_id"]: p for p in compute_variance_profiles("fc3d", 20)}
        self.assertEqual([x["tier"] for x in vp["fc3d_hezhi_12_15"]["payout_pmf"] if x["payout"] > 0], ["hezhi_12_15"])

        # 猜1D 带加奖时可精确叠加
        g1d3 = enumerate_guess_1d_pack(3, CFG["fc3d"]["prizes_rmb"], uplift={"guess_1d_1": 1})
        g1d3_base = enumerate_guess_1d_pack(3, CFG["fc3d"]["prizes_rmb"])
        self.assertGreater(g1d3["rtp"], g1d3_base["rtp"])
        self.assertTrue(any(x.get("tiers") for x in g1d3_base["payout_pmf"] if x["payout"] > 0))

    def test_variance_profiles_carry_tier_and_rtp_notes_non_empty(self) -> None:
        for lot in ("pl3", "fc3d"):
            t = build_rtp_table(lot, CFG[lot])
            for row in t["plays"]:
                self.assertTrue(row["note"].strip(), f"{lot}:{row['play_id']} note empty")
            vp = {p["profile_id"]: p for p in compute_variance_profiles(lot, 20)}
            self.assertEqual([x["tier"] for x in vp["zu3_10"]["payout_pmf"] if x["payout"] > 0], ["zu3"])
            self.assertEqual([x["tier"] for x in vp["zu6_10"]["payout_pmf"] if x["payout"] > 0], ["zu6"])
            self.assertEqual([x["tier"] for x in vp["zhixuan_10"]["payout_pmf"] if x["payout"] > 0], ["zhixuan"])
        pl3_vp = {p["profile_id"]: p for p in compute_variance_profiles("pl3", 20)}
        self.assertIn("pl3_zu6_light", pl3_vp)
        self.assertEqual(pl3_vp["pl3_zu6_light"]["cost_rmb"], 6)


if __name__ == "__main__":
    unittest.main()
