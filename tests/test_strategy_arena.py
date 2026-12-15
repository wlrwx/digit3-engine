import json
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from engine.backtest.arena import run_strategy_arena
from engine.build_site import build_site
from engine.integrity.lock_chain import lock_decision_snapshot
from engine.prediction.recommender import RecommenderParams, generate_recommendations
from engine.prediction.strategies import (
    ALL_STRATEGY_IDS,
    StrategyRiskState,
    decide_strategy,
    settle_decision,
)
from engine.review.archive import build_forecast_archive
from engine.sources.draw_loader import DrawRecord, load_draws, load_lottery_configs
from engine.sources.fetcher import RawDrawCandidate, append_verified_draws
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
        self.assertIn("pl3_zu6_quad", rec_pl["structural_plays"])
        self.assertEqual(rec_pl["structural_plays"]["pl3_zu6_light"]["cost_rmb"], 6)
        self.assertEqual(rec_pl["structural_plays"]["pl3_zu6_light"]["tickets_count"], 3)
        self.assertEqual(rec_pl["structural_plays"]["pl3_zu6_quad"]["cost_rmb"], 8)
        self.assertEqual(rec_pl["structural_plays"]["pl3_zu6_quad"]["tickets_count"], 4)

    def test_append_verified_draws_enriches_zero_sales_and_single_source_safely(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            shutil.copytree(ROOT_DIR / "config", tmp_root / "config")
            initial = RawDrawCandidate(
                "pl3", "2026334", "2026-12-14", 7, 8, 9, sales_rmb=0, source_name="official_500_fallback_single"
            )
            append_verified_draws(tmp_root, "pl3", [initial])
            # 同号补齐销售额并升级为双源 verified
            enriched = RawDrawCandidate(
                "pl3", "2026334", "2026-12-14", 7, 8, 9, sales_rmb=39477874, source_name="official_verified"
            )
            # 号码不匹配的恶意覆盖不得生效
            bad = RawDrawCandidate(
                "pl3", "2026334", "2026-12-14", 1, 2, 3, sales_rmb=999, source_name="official_verified"
            )
            res = append_verified_draws(tmp_root, "pl3", [enriched, bad])
            self.assertEqual(res["enriched"], 1)
            loaded = load_draws(tmp_root, "pl3")
            self.assertEqual(loaded[0].sales_rmb, 39477874)
            self.assertEqual(loaded[0].source_type, "official_verified")
            self.assertEqual(loaded[0].digits, (7, 8, 9))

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


class TestTask4StrategyArena(unittest.TestCase):
    def test_arena_zero_look_ahead_invariance(self) -> None:
        draws = load_draws(ROOT_DIR, "fc3d")[-60:]
        mutated = draws[:-10] + [
            DrawRecord(
                lottery="fc3d", issue=d.issue, draw_date=d.draw_date,
                d1=(d.d1 + 1) % 10, d2=(d.d2 + 2) % 10, d3=(d.d3 + 3) % 10,
                trial_d1=None, trial_d2=None, trial_d3=None,
                sales_rmb=d.sales_rmb, is_promo=d.is_promo, limit_note="", source_type="official_verified",
            )
            for d in draws[-10:]
        ]
        for sid in ALL_STRATEGY_IDS:
            d1 = decide_strategy(sid, "fc3d", CFG["fc3d"], draws[-10].issue, draws[:-10], StrategyRiskState(), STRAT)
            d2 = decide_strategy(sid, "fc3d", CFG["fc3d"], draws[-10].issue, mutated[:-10], StrategyRiskState(), STRAT)
            self.assertEqual(d1, d2)

    def test_arena_active_risk_state_machine_pause_cooldown_and_month_rollover(self) -> None:
        # 构造连续开 000 的序列：和数 12-15 与 猜1D(不含0) 均未中
        # 使得 active_risk_paced 在第4期净亏切 DOWNSHIFT，第8期净亏切 PAUSE 停3期，冷却后先回 DOWNSHIFT
        hist = [_draw(f"202600{i}", "2026-11-01", digits=(1, 2, 3)) for i in range(1, 10)]
        # 加入历史保证 0 不在前几位 (让猜1D 3码不含0，仅用于下方局部测试)
        all_miss = [_draw(f"20261{i:02d}", f"2026-12-{i+1:02d}", digits=(0, 0, 0)) for i in range(15)]
        # 追加跨月期号 2027-01-01
        all_miss.append(_draw("2027001", "2027-01-01", digits=(0, 0, 0)))

        arena = run_strategy_arena("fc3d", hist + all_miss, CFG["fc3d"], STRAT, windows=(16,), min_warmup=len(hist))
        win = arena["windows"]["16"]
        st = win["strategy_summaries"]["active_risk_paced"]
        self.assertGreaterEqual(st["paused_days"], 3)
        self.assertGreaterEqual(st["downshift_days"], 4)
        self.assertLess(st["total_cost_rmb"], 16 * 8)

        # 验证 guess_1d 部分返还（花6返2净亏4）计入连亏
        dec_g1d = decide_strategy(
            "structural_high_hit", "fc3d", CFG["fc3d"], "2026300", hist, StrategyRiskState(), STRAT
        )
        # 挑一个只中 1 码的开奖号（花6返2净亏4）
        chosen_set = set(dec_g1d.selection["digits"])
        hit_digit = dec_g1d.selection["digits"][0]
        other = next(d for d in range(10) if d not in chosen_set)
        partial_draw = _draw("2026300", "2026-12-01", digits=(hit_digit, other, other))
        hit, payout, net = settle_decision(dec_g1d, partial_draw, CFG["fc3d"])
        self.assertTrue(hit)
        self.assertEqual(payout, 2)
        self.assertLess(net, 0)

    def test_arena_edge_cases_short_history_and_all_paused(self) -> None:
        short = load_draws(ROOT_DIR, "pl3")[-40:]
        res = run_strategy_arena("pl3", short, CFG["pl3"], STRAT, windows=(30, 100, 300))
        self.assertIn("30", res["windows"])
        self.assertEqual(res["windows"]["300"]["eval_days"], 10)  # 40 - 30 = 10

        # 全期因月度止损停手 (monthly_stop_loss_rmb = 0)
        zero_stop = {**STRAT, "monthly_stop_loss_rmb": 0}
        paused_res = run_strategy_arena("pl3", short, CFG["pl3"], zero_stop, windows=(10,))
        st = paused_res["windows"]["10"]["strategy_summaries"]["active_risk_paced"]
        self.assertEqual(st["active_days"], 0)
        self.assertEqual(st["paused_days"], 10)
        self.assertEqual(st["hit_rate"], 0.0)
        self.assertEqual(st["loss_rate"], 0.0)
        self.assertEqual(st["vs_random_p_value"], 1.0)

    def test_arena_fc3d_structural_strategies_reduce_theoretical_loss_and_boost_hit(self) -> None:
        draws = load_draws(ROOT_DIR, "fc3d")
        res = run_strategy_arena("fc3d", draws, CFG["fc3d"], STRAT, windows=(30, 100, 300))
        w100 = res["windows"]["100"]["strategy_summaries"]
        self.assertLessEqual(w100["structural_min_loss"]["theoretical_loss_rate"], 0.453)
        self.assertGreater(w100["model_zu6_s75"]["theoretical_loss_rate"], 0.48)
        self.assertGreaterEqual(w100["structural_high_hit"]["theoretical_hit_prob"], 0.27)
        self.assertLess(w100["active_risk_paced"]["total_cost_rmb"], w100["model_zu6_s75"]["total_cost_rmb"])
        self.assertIn("equity_curve", res["windows"]["100"])
        self.assertEqual(len(res["windows"]["100"]["equity_curve"]), 100)


class TestTask5SiteBundleWiring(unittest.TestCase):
    def test_build_site_outputs_v08_fields_and_keeps_snapshot_chain_intact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            shutil.copytree(ROOT_DIR / "config", tmp_root / "config")
            shutil.copytree(ROOT_DIR / "data", tmp_root / "data")
            # 追加一期 2026335 开奖，触发生成全新的 2026336 锁盘快照
            for lot in ("pl3", "fc3d"):
                csv_path = tmp_root / "data" / lot / "draws.csv"
                with csv_path.open("a", encoding="utf-8") as f:
                    f.write("2026335,2026-12-15,2,5,8,,,,45000000,0,,official_verified\n")
            out_path = build_site(tmp_root)
            payload = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["version"], "0.8.0")
            self.assertIn("strategy_config", payload)
            sc = payload["strategy_config"]
            self.assertEqual(sc["single_issue_budget_cap_rmb"], 20)
            self.assertIn("active_risk", sc)
            self.assertIn("demo_promo_uplift", sc)

            for lot in ("pl3", "fc3d"):
                b = payload["lotteries"][lot]
                self.assertIn("portfolio_optimizer", b)
                self.assertIn("promo_thresholds", b)
                self.assertIn("strategy_arena", b)
                self.assertIn("action_plan", b["budget_guard"])
                self.assertIn("structural_plays", b["next_forecast"])
                self.assertIn("structural_plays", b["locked_snapshot"]["strategies"])
                self.assertIn("action_plan", b["locked_snapshot"]["strategies"])


if __name__ == "__main__":
    unittest.main()
