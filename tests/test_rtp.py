import unittest
from itertools import product
from pathlib import Path

from engine.prediction.recommender import generate_recommendations
from engine.sources.draw_loader import load_draws, load_lottery_configs
from engine.strategy.rtp_table import ALL_DRAWS, best_hezhi_sum_in_corridor, build_rtp_table

ROOT_DIR = Path(__file__).resolve().parent.parent
# 依赖开奖数据的测试读固定样本，新开奖不会改变测试结果
FIXTURE_ROOT = ROOT_DIR / "tests" / "fixtures" / "repo"
CFG = load_lottery_configs(ROOT_DIR)


def _by_id(table: dict) -> dict:
    return {p["play_id"]: p for p in table["plays"]}


class TestRtpTable(unittest.TestCase):
    def test_core_plays_match_the_documented_1_04_yuan_expectation(self) -> None:
        for lot in ("pl3", "fc3d"):
            plays = _by_id(build_rtp_table(lot, CFG[lot]))
            self.assertAlmostEqual(plays["zhixuan"]["expected_payout_rmb"], 1.04, places=4)
            self.assertAlmostEqual(plays["zu3"]["expected_payout_rmb"], 1.038, places=4)   # 346 * 3/1000
            self.assertAlmostEqual(plays["zu6"]["expected_payout_rmb"], 1.038, places=4)   # 173 * 6/1000
            self.assertAlmostEqual(plays["zu6"]["hit_prob"], 0.006, places=6)
        self.assertEqual(set(_by_id(build_rtp_table("pl3", CFG["pl3"]))), {"zhixuan", "zu3", "zu6"})

    def test_fc3d_hezhi_tiers_are_not_equal_and_12_15_is_best(self) -> None:
        t = build_rtp_table("fc3d", CFG["fc3d"])
        rows = {tuple(r["sum_pair"]): r for r in t["hezhi_sums"]}
        self.assertEqual(len(rows), 14)
        self.assertAlmostEqual(rows[(12, 15)]["rtp"], 0.5475, places=4)   # 73 注 * 15 元 / 1000 / 2
        self.assertAlmostEqual(rows[(13, 14)]["rtp"], 0.525, places=4)    # 75 注 * 14 元 / 1000 / 2
        self.assertAlmostEqual(rows[(10, 17)]["rtp"], 0.504, places=4)    # 63 注 * 16 元 / 1000 / 2
        self.assertEqual(t["best_hezhi"]["sum_pair"], [12, 15])
        self.assertAlmostEqual(t["max_rtp"], 0.5475, places=4)
        # 和数 s 与 27-s 对称
        for lo, hi in rows:
            self.assertEqual(sum(1 for d in ALL_DRAWS if sum(d) == lo), sum(1 for d in ALL_DRAWS if sum(d) == hi))

    def test_every_rtp_is_negative_expectation(self) -> None:
        for lot in ("pl3", "fc3d"):
            t = build_rtp_table(lot, CFG[lot])
            self.assertLess(t["max_rtp"], 1.0)
            self.assertTrue(all(0.4 < r["rtp"] < 0.6 for r in t["plays"] + t["hezhi_sums"]))

    def test_basis_is_labelled_honestly(self) -> None:
        plays = _by_id(build_rtp_table("fc3d", CFG["fc3d"]))
        for pid in ("zhixuan", "zu3", "zu6", "guess_1d"):
            self.assertTrue(plays[pid]["verified"])
        for pid in ("tongxuan", "tractor", "guess_triple", "baoxuan3", "guess_size"):
            self.assertFalse(plays[pid]["verified"], pid)
            self.assertEqual(plays[pid]["basis"], "rule_text")
        self.assertEqual(plays["tractor"]["hit_prob"], 0.016)
        self.assertEqual(plays["guess_size"]["hit_prob"], 0.165)

    def test_symmetry_rtp_does_not_depend_on_the_chosen_ticket(self) -> None:
        # 1D：选任意号码对应百位；猜2D·同号：选任意数字 —— 全枚举核对，说明表里的代表性号码不失一般性
        for d in range(10):
            self.assertEqual(sum(1 for x in ALL_DRAWS if x[0] == d), 100)
            self.assertEqual(sum(1 for x in ALL_DRAWS if x.count(d) >= 2), 28)
        pairs = {sum(1 for x in ALL_DRAWS if a in x and b in x) for a, b in product(range(10), repeat=2) if a != b}
        self.assertEqual(pairs, {54})
        # 通选：任意投注号码，恰好两位按位对中的开奖号码恰为 27 个
        for ticket in ((3, 5, 7), (1, 1, 2), (0, 0, 0)):
            n = sum(1 for x in ALL_DRAWS if sum(a == b for a, b in zip(x, ticket)) == 2)
            self.assertEqual(n, 27)


class TestRtpAwareHezhiSelection(unittest.TestCase):
    PRIZES = CFG["fc3d"]["hezhi_prizes_rmb"]

    def test_picks_highest_rtp_sum_in_corridor_with_deterministic_tie_break(self) -> None:
        self.assertEqual(best_hezhi_sum_in_corridor(self.PRIZES, 12, 16, {12: 0.3, 15: 0.2}), 12)
        self.assertEqual(best_hezhi_sum_in_corridor(self.PRIZES, 12, 16, {12: 0.1, 15: 0.2}), 15)
        self.assertEqual(best_hezhi_sum_in_corridor(self.PRIZES, 12, 16), 15)   # 同分：离 14 近者
        self.assertEqual(best_hezhi_sum_in_corridor(self.PRIZES, 13, 14), 14)   # 13/14 并列，同分取离 14 近者
        self.assertIsNone(best_hezhi_sum_in_corridor({}, 12, 16))

    def test_recommender_reference_uses_max_rtp_and_main_play_is_unchanged(self) -> None:
        draws = load_draws(FIXTURE_ROOT, "fc3d")
        hp = CFG["fc3d"]["hezhi_prizes_rmb"]
        rec = generate_recommendations("fc3d", "2026331", draws, fc3d_hezhi_prizes=hp)
        ref = rec["plays"]["hezhi"]["fc3d_official_hezhi_ref"]
        self.assertIn(ref["target_sum"], (12, 15))
        self.assertEqual(ref["selection_basis"], "max_rtp_in_corridor")
        self.assertAlmostEqual(ref["expected_return_rate"], 0.5475, places=4)
        self.assertGreaterEqual(ref["expected_return_rate"], ref["frequency_pick_return_rate"])
        # 主推组六精选包点仍围绕频次得分最高的和值：与排列3 同一逻辑，账本口径不变
        self.assertEqual(rec["plays"]["hezhi"]["target_sum"], ref["frequency_pick_sum"])
        pl3 = generate_recommendations("pl3", "2026331", load_draws(FIXTURE_ROOT, "pl3"))
        self.assertIsNone(pl3["plays"]["hezhi"]["fc3d_official_hezhi_ref"])


if __name__ == "__main__":
    unittest.main()
