import json
import shutil
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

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
from engine.review.ledger import (
    compute_monthly_budget_metrics,
    load_ledger,
    settle_virtual_ledger,
    summarize_ledger_by_play,
)
from engine.sources.draw_loader import (
    DrawRecord,
    load_draws,
    load_lottery_configs,
    predict_next_issue,
)
from engine.sources.fetcher import RawDrawCandidate, append_verified_draws
from engine.strategy.budget_guard import (
    check_budget_guard,
    load_strategy_config,
    month_spent_from_snapshots,
    monthly_cap,
    next_draw_date,
    pick_spend_tier,
    plan_issue,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
# 依赖开奖数据的测试读固定样本，新开奖不会改变测试结果
FIXTURE_ROOT = ROOT_DIR / "tests" / "fixtures" / "repo"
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
    def test_spend_tiers_match_shared_fixture(self) -> None:
        cases = json.loads((ROOT_DIR / "tests" / "fixtures" / "spend_tiers.json").read_text("utf-8"))
        for c in cases:
            self.assertEqual(pick_spend_tier(c["spent"], c["cap"], c["normal"], c["light"]), c["tier"], c)

    def test_plan_issue_modes_and_promo(self) -> None:
        for lot, normal, light in (("pl3", 20, 6), ("fc3d", 8, 4)):
            cap = monthly_cap(STRAT, lot)
            self.assertEqual(cap, normal * 31)  # 常规档可买满整月
            self.assertEqual(plan_issue(lot, normal * 30, STRAT)["recommended_budget_rmb"], normal)
            trim = plan_issue(lot, cap - light, STRAT)
            self.assertEqual((trim["mode"], trim["recommended_budget_rmb"]), ("TRIM", light))
            self.assertEqual(plan_issue(lot, cap, STRAT)["mode"], "PAUSE")
        flat = {**STRAT, "monthly_spend_cap_rmb": 200}
        self.assertEqual(plan_issue("fc3d", 0, flat, promo_active=True)["mode"], "PROMO_BOOST")
        # 派奖也不能突破月度上限
        self.assertEqual(plan_issue("fc3d", 197, flat, promo_active=True)["mode"], "PAUSE")
        self.assertEqual(plan_issue("pl3", 185, flat, promo_active=True)["mode"], "TRIM")

    def test_backtest_decision_matches_live_plan(self) -> None:
        for lot in ("pl3", "fc3d"):
            history = load_draws(FIXTURE_ROOT, lot)[-60:]
            cap = monthly_cap(STRAT, lot)
            for spent in (0, cap - 20, cap - 8, cap - 4, cap):
                plan = plan_issue(lot, spent, STRAT)
                dec = decide_strategy(
                    "active_risk_paced", lot, CFG[lot], "2026999", history,
                    StrategyRiskState(month_spent_rmb=spent), STRAT,
                )
                self.assertEqual(dec.cost_rmb, plan["recommended_budget_rmb"], (lot, spent))
                self.assertEqual(dec.action_mode, plan["mode"], (lot, spent))

    def test_month_spend_counts_only_settled_prelocked_snapshots(self) -> None:
        def snap(issue, locked, cost):
            return {"target_issue": issue, "locked_at_utc": locked,
                    "strategies": {"action_plan": {"recommended_budget_rmb": cost}}}

        dates = {"1": "2026-11-30", "2": "2026-12-01", "3": "2026-12-02", "4": "2026-12-03"}
        snaps = [
            snap("1", "2026-11-29T14:00:00Z", 20),   # 上月
            snap("2", "2026-11-30T14:00:00Z", 20),
            snap("3", "2026-12-02T14:00:00Z", 20),   # 北京时间开奖后才锁，不计
            snap("4", "2026-12-02T14:00:00Z", 6),
            snap("5", "2026-12-03T14:00:00Z", 20),   # 尚未开奖
            {"target_issue": "4", "locked_at_utc": "2026-12-02T14:00:00Z", "strategies": {}},
        ]
        self.assertEqual(month_spent_from_snapshots(snaps, dates, "2026-12"), 26)

    def test_budget_guard_pause_is_blocked_and_promo_respects_single_cap(self) -> None:
        cap = monthly_cap(STRAT, "fc3d")
        res = check_budget_guard("fc3d", month_spent_rmb=cap, lottery_cfg=CFG["fc3d"], strategy_cfg=STRAT, target_month="2026-12")
        self.assertFalse(res["allowed"])
        self.assertEqual(res["status"], "BLOCKED")
        self.assertEqual(res["action_plan"]["mode"], "PAUSE")

        tiny_cap = {**STRAT, "single_issue_budget_cap_rmb": 2}
        self.assertEqual(plan_issue("fc3d", 0, tiny_cap, promo_active=True)["mode"], "PAUSE")

        bad_snap = {
            "target_issue": "2",
            "locked_at_utc": "2026-11-30T14:00:00Z",
            "sha256": "deadbeef",
            "strategies": {"action_plan": {"recommended_budget_rmb": 20}},
        }
        self.assertEqual(month_spent_from_snapshots([bad_snap], {"2": "2026-12-01"}, "2026-12"), 0)

    def test_next_draw_date_rolls_month_and_skips_holidays(self) -> None:
        self.assertEqual(next_draw_date("2026-12-31"), "2027-01-01")
        self.assertEqual(
            next_draw_date("2027-02-04", STRAT["official_holiday_windows"]), "2027-02-15"
        )

    def test_recommender_outputs_structural_plays_without_breaking_core_five(self) -> None:
        fc_draws = load_draws(FIXTURE_ROOT, "fc3d")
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

        pl_draws = load_draws(FIXTURE_ROOT, "pl3")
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
        draws = load_draws(FIXTURE_ROOT, "fc3d")[-60:]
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

    def test_arena_spend_cap_pauses_then_resumes_next_month(self) -> None:
        hist = [_draw(f"202600{i}", "2026-11-01", digits=(1, 2, 3)) for i in range(1, 10)]
        all_miss = [_draw(f"20261{i:02d}", f"2026-12-{i+1:02d}", digits=(0, 0, 0)) for i in range(15)]
        all_miss.append(_draw("2027001", "2027-01-01", digits=(0, 0, 0)))

        capped = {**STRAT, "monthly_spend_cap_rmb": 100}
        arena = run_strategy_arena("fc3d", hist + all_miss, CFG["fc3d"], capped, windows=(16,), min_warmup=len(hist))
        st = arena["windows"]["16"]["strategy_summaries"]["active_risk_paced"]
        # 12 月：12 期 8 元 + 1 期 4 元 = 100 元，之后停 2 期；1 月恢复 8 元
        self.assertEqual(st["trim_days"], 1)
        self.assertEqual(st["paused_days"], 2)
        self.assertEqual(st["total_cost_rmb"], 108)

        # 验证 guess_1d 部分返还（花6返2净亏4）
        dec_g1d = SimpleNamespace(play_kind="fc3d_guess_1d", cost_rmb=6, selection={"digits": [1, 2, 3]})
        partial_draw = _draw("2026300", "2026-12-01", digits=(1, 0, 0))
        hit, payout, net = settle_decision(dec_g1d, partial_draw, CFG["fc3d"])
        self.assertTrue(hit)
        self.assertEqual(payout, 2)
        self.assertLess(net, 0)

    def test_arena_edge_cases_short_history_and_all_paused(self) -> None:
        short = load_draws(FIXTURE_ROOT, "pl3")[-40:]
        res = run_strategy_arena("pl3", short, CFG["pl3"], STRAT, windows=(30, 100, 300))
        self.assertIn("30", res["windows"])
        self.assertEqual(res["windows"]["300"]["eval_days"], 10)  # 40 - 30 = 10

        # 上限为 0 时全期停手
        zero_stop = {**STRAT, "monthly_spend_cap_rmb": 0}
        paused_res = run_strategy_arena("pl3", short, CFG["pl3"], zero_stop, windows=(10,))
        st = paused_res["windows"]["10"]["strategy_summaries"]["active_risk_paced"]
        self.assertEqual(st["active_days"], 0)
        self.assertEqual(st["paused_days"], 10)
        self.assertEqual(st["hit_rate"], 0.0)
        self.assertEqual(st["loss_rate"], 0.0)
        self.assertEqual(st["vs_random_p_value"], 1.0)

    def test_arena_fc3d_structural_strategies_reduce_theoretical_loss_and_boost_hit(self) -> None:
        draws = load_draws(FIXTURE_ROOT, "fc3d")
        res = run_strategy_arena("fc3d", draws, CFG["fc3d"], STRAT, windows=(30, 100, 300))
        w100 = res["windows"]["100"]["strategy_summaries"]
        self.assertLessEqual(w100["structural_min_loss"]["theoretical_loss_rate"], 0.453)
        self.assertGreater(w100["model_zu6_s75"]["theoretical_loss_rate"], 0.48)
        self.assertLess(w100["active_risk_paced"]["total_cost_rmb"], w100["model_zu6_s75"]["total_cost_rmb"])
        self.assertIn("equity_curve", res["windows"]["100"])
        self.assertEqual(len(res["windows"]["100"]["equity_curve"]), 100)


class TestTask5SiteBundleWiring(unittest.TestCase):
    def test_build_site_outputs_v08_fields_and_keeps_snapshot_chain_intact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            shutil.copytree(ROOT_DIR / "config", tmp_root / "config")
            shutil.copytree(FIXTURE_ROOT / "data", tmp_root / "data")
            # 动态追加下一期模拟开奖，触发生成全新锁盘快照（不硬编码期号，避免真实开奖同步后期号重复）
            for lot in ("pl3", "fc3d"):
                cur_draws = load_draws(tmp_root, lot)
                next_day = date.fromisoformat(cur_draws[-1].draw_date) + timedelta(days=1)
                next_issue = predict_next_issue(cur_draws, today_bj=next_day)
                csv_path = tmp_root / "data" / lot / "draws.csv"
                with csv_path.open("a", encoding="utf-8") as f:
                    f.write(
                        f"{next_issue},{next_day.isoformat()},2,5,8,,,,45000000,0,,official_verified\n"
                    )
            out_path = build_site(tmp_root)
            payload = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["version"], "0.10.0")
            self.assertIn("strategy_config", payload)
            sc = payload["strategy_config"]
            self.assertEqual(sc["single_issue_budget_cap_rmb"], 20)
            self.assertEqual(sc["monthly_spend_cap_rmb"], {"pl3": 620, "fc3d": 248})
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


class TestLaunchDateLedgerAccounting(unittest.TestCase):
    @staticmethod
    def _ledger_row(issue: str, draw_date: str, mode: str, hit: bool, cost: int = 20, payout: int = 0) -> dict:
        return {
            "issue": issue,
            "draw_date": draw_date,
            "draw_code": "123",
            "play_id": "zu6",
            "strategy_id": "model_zu6",
            "strategy_name": "组六（10选5半包复式）",
            "source_mode": mode,
            "picked_numbers": "5码[12345]→10注",
            "tickets_count": "10",
            "cost_rmb": str(cost),
            "hit": "1" if hit else "0",
            "payout_rmb": str(payout),
            "net_rmb": str(payout - cost),
            "expected_random_net_rmb": "-9.62",
            "sha256_lock": "abc123" if mode == "locked_snapshot" else "replay_no_prelock",
            "settled_at_utc": "2026-12-15T00:00:00Z",
            "prize_rmb": "173",
        }

    def test_budget_metrics_ignore_prelaunch_replay_rows_and_only_count_locked(self) -> None:
        # 复现上线前大量回放连黑（280元亏损 / 15连黑）不应污染真实风控状态机
        rows = [
            self._ledger_row(f"20263{i:02d}", f"2026-12-{i - 19:02d}", "walk_forward_replay", False)
            for i in range(20, 30)  # 10期上线前 2026-12 回放全黑 = 200元亏损
        ]
        # 上线后（2026-12-10 起）仅 4 期真实锁盘
        pl3_rows = rows + [
            self._ledger_row("2026330", "2026-12-10", "locked_snapshot", False),
            self._ledger_row("2026331", "2026-12-11", "locked_snapshot", False),
            self._ledger_row("2026332", "2026-12-12", "walk_forward_replay", False),
            self._ledger_row("2026333", "2026-12-13", "locked_snapshot", False),
            self._ledger_row("2026334", "2026-12-14", "locked_snapshot", False),
        ]
        m = compute_monthly_budget_metrics(pl3_rows, reference_date_str="2026-12-14", primary_play_id="zu6")
        self.assertEqual(m["month_cost_rmb"], 80)
        self.assertEqual(m["month_payout_rmb"], 0)
        self.assertEqual(m["month_loss_rmb"], 80)
        self.assertEqual(m["consecutive_misses"], 4)
        self.assertEqual(m["launch_issue"], "2026330")
        self.assertEqual(m["launch_date"], "2026-12-10")

        # 尚无任何真实锁盘时，回放亏损不计入账本亏损与连黑
        no_locked = compute_monthly_budget_metrics(rows, reference_date_str="2026-12-09")
        self.assertEqual(no_locked["month_loss_rmb"], 0)
        self.assertEqual(no_locked["consecutive_misses"], 0)
        self.assertIsNone(no_locked["launch_issue"])

        # 验证 forward 区块补全随机理论期望与上线起算点
        fwd = summarize_ledger_by_play(pl3_rows)["zu6"]["forward"]
        self.assertAlmostEqual(fwd["expected_random_net_rmb"], -38.48, places=2)
        self.assertAlmostEqual(fwd["expected_random_roi"], -0.481, places=3)
        self.assertEqual(fwd["launch_issue"], "2026330")
        self.assertEqual(fwd["launch_date"], "2026-12-10")

    def test_settle_virtual_ledger_anchors_to_first_snapshot_and_keeps_draws(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            shutil.copytree(ROOT_DIR / "config", tmp_root / "config")
            draws = load_draws(FIXTURE_ROOT, "pl3")[-40:]  # 含上线前与上线后共40期历史开奖
            launch_draw = draws[-3]  # 倒数第3期作为网站上线日第一期快照
            lock_decision_snapshot(
                tmp_root,
                "pl3",
                launch_draw.issue,
                {
                    "plays": {
                        "zhixuan": {"numbers": ["000"], "tickets_count": 1, "cost_rmb": 2},
                        "zu6": {"numbers": ["123"], "tickets_count": 1, "cost_rmb": 2},
                    }
                },
                locked_at=datetime(2026, 1, 1, 2, tzinfo=timezone.utc),
            )
            # 先写入一条上线前的陈旧回放脏行，确认结算会自动清掉
            pre_draw = draws[5]
            ledger_path = tmp_root / "data" / "pl3" / "ledger.csv"
            ledger_path.parent.mkdir(parents=True, exist_ok=True)
            with ledger_path.open("w", encoding="utf-8") as f:
                f.write(
                    "issue,draw_date,draw_code,play_id,strategy_id,strategy_name,source_mode,"
                    "picked_numbers,tickets_count,cost_rmb,hit,payout_rmb,net_rmb,"
                    "expected_random_net_rmb,sha256_lock,settled_at_utc,prize_rmb\n"
                    f"{pre_draw.issue},{pre_draw.draw_date},{pre_draw.code_str},zu6,model_zu6,"
                    "组六（10选5半包复式）,walk_forward_replay,123,1,2,0,0,-2,-0.96,"
                    "replay_no_prelock,2026-12-01T00:00:00Z,173\n"
                )

            settle_virtual_ledger(tmp_root, "pl3", draws, recent_n=30)
            settled_rows = load_ledger(tmp_root, "pl3")
            issues = {r["issue"] for r in settled_rows}
            self.assertNotIn(pre_draw.issue, issues)
            self.assertTrue(all(iss >= launch_draw.issue for iss in issues))
            self.assertIn(launch_draw.issue, issues)


if __name__ == "__main__":
    unittest.main()
