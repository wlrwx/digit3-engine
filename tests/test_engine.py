import dataclasses
import json
import random
import shutil
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from engine.backtest.experiments import (
    _two_sided_binomial_p,
    run_all_experiments,
    run_exp01_trial_code,
    run_exp02_half_pack_chase,
    run_exp04_higher_order_independence,
)
from engine.backtest.statistics import (
    benjamini_hochberg,
    binomial_pmf,
    binomial_quantile,
    chi2_survival_p,
    clopper_pearson_ci,
    distribution_quantile,
    holm_bonferroni,
    longest_run_at_least_prob,
    poisson_binomial_pmf,
    poisson_binomial_two_sided_p,
    run_randomness_baseline,
    two_sided_binomial_p,
)
from engine.backtest.walk_forward import run_walk_forward_backtest
from engine.build_site import build_site
from engine.integrity.lock_chain import lock_decision_snapshot, verify_snapshot_integrity
from engine.prediction.morphology import (
    classify_combo,
    dedupe_to_group_combos,
    digit_edge_mid,
    digit_prime,
    filter_combos,
    is_group_straight,
    is_tractor,
)
from engine.prediction.recommender import RecommenderParams, generate_recommendations
from engine.review.archive import build_forecast_archive
from engine.review.ledger import (
    compute_monthly_budget_metrics,
    load_ledger,
    settle_virtual_ledger,
    summarize_ledger_by_play,
)
from engine.selfcheck import check_data_freshness, run_selfcheck, summarize_source_types
from engine.sources.draw_loader import (
    DrawRecord,
    is_official_source,
    load_draws,
    load_lottery_configs,
    normalize_issue,
    predict_next_issue,
)
from engine.sources.fetcher import (
    RawDrawCandidate,
    append_verified_draws,
    cross_verify_batch,
    cross_verify_candidates,
    parse_500_history_html,
)
from engine.strategy.budget_guard import check_budget_guard, load_strategy_config
from engine.strategy.play_templates import compute_variance_profiles, evaluate_play_template

ROOT_DIR = Path(__file__).resolve().parent.parent
# 依赖开奖数据的测试读固定样本，新开奖不会改变测试结果
FIXTURE_ROOT = ROOT_DIR / "tests" / "fixtures" / "repo"


def _copy_config_to_tmp(tmp_root: Path) -> None:
    shutil.copytree(ROOT_DIR / "config", tmp_root / "config")


class TestDigit3Engine(unittest.TestCase):
    def test_circle_morphology_rules_and_full_filters(self) -> None:
        self.assertEqual(digit_prime(1), "质")
        self.assertEqual(digit_prime(4), "合")
        self.assertEqual(digit_edge_mid(8), "边")
        self.assertEqual(digit_edge_mid(5), "中")

        info = classify_combo((1, 2, 3))
        self.assertTrue(info["is_tractor"])
        self.assertTrue(info["is_group_straight"])
        self.assertEqual(info["group_type"], "组六")
        self.assertEqual(info["sum"], 6)

        # 定位拖拉机 vs 组选顺子区别
        self.assertFalse(is_tractor((1, 3, 2)))
        self.assertTrue(is_group_straight((1, 3, 2)))

        corridor = filter_combos(
            sum_min=12,
            sum_max=16,
            span_min=3,
            span_max=7,
            allowed_group_types=("组六",),
            dan_digits=(5,),
            big_count_allowed=(1, 2),
            odd_count_allowed=(1, 2),
            edge_count_allowed=(1, 2),
            road_unique_allowed=(2, 3),
            exclude_tractor=True,
            exclude_group_straight=True,
            exclude_all_same_road=True,
        )
        self.assertGreater(len(corridor), 5)
        for c in corridor:
            self.assertIn(5, c)
            self.assertFalse(is_group_straight(c))

        grouped = dedupe_to_group_combos(corridor)
        self.assertEqual(grouped["group_tickets"], grouped["zu6_count"])
        self.assertEqual(grouped["group_cost_rmb"], grouped["group_tickets"] * 2)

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

    def test_issue_normalization_and_year_rollover(self) -> None:
        self.assertEqual(normalize_issue("26092", "2026-04-12"), "2026092")
        self.assertEqual(normalize_issue("2026092", "2026-04-12"), "2026092")
        self.assertTrue(is_official_source("official_sporttery"))
        self.assertTrue(is_official_source("official_verified"))
        self.assertFalse(is_official_source("demo_snapshot"))

        dec_draw = DrawRecord(
            lottery="pl3", issue="2026351", draw_date="2026-12-31",
            d1=1, d2=2, d3=3, trial_d1=None, trial_d2=None, trial_d3=None,
            sales_rmb=100, is_promo=False, limit_note="", source_type="official_verified",
        )
        self.assertEqual(predict_next_issue([dec_draw], today_bj=date(2026, 12, 31)), "2027001")
        self.assertEqual(predict_next_issue([dec_draw], today_bj=date(2027, 1, 1)), "2027001")
        eve = dataclasses.replace(dec_draw, issue="2026350", draw_date="2026-12-30")
        self.assertEqual(predict_next_issue([eve], today_bj=date(2026, 12, 30)), "2026351")

    def test_fetcher_500_parser_and_sorted_append_and_demo_replace(self) -> None:
        sample_html = """
        <table>
          <tr class="t_tr1"><!--<td>2</td>--><td class="t_tr1">26092</td><td class="cfont2">4 7 2</td><td class="cfont4">13</td><td class="t_tr1">52,431,234</td><td>2026-04-12</td></tr>
          <tr class="t_tr1"><!--<td>2</td>--><td>2026091</td><td>0 5 9</td><td>14</td><td>48,000,000</td><td>2026-04-11</td></tr>
        </table>
        """
        parsed = parse_500_history_html("pl3", sample_html)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0].issue, "2026092")
        self.assertEqual((parsed[0].d1, parsed[0].d2, parsed[0].d3), (4, 7, 2))
        self.assertEqual(parsed[1].issue, "2026091")

        p1 = RawDrawCandidate("pl3", "2026092", "2026-04-12", 4, 7, 2, source_name="official_sporttery")
        p2 = RawDrawCandidate("pl3", "2026091", "2026-04-11", 0, 5, 9, source_name="official_sporttery")
        verified, rejects = cross_verify_batch([p1, p2], parsed, require_secondary=True)
        self.assertEqual(len(verified), 2)
        self.assertEqual(len(rejects), 0)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            _copy_config_to_tmp(tmp_root)
            # 先写入一条 demo 和一条更晚的官方期号
            demo_cand = RawDrawCandidate("pl3", "2026001", "2026-04-01", 1, 2, 3, source_name="demo_snapshot")
            append_verified_draws(tmp_root, "pl3", [demo_cand, verified[0]])
            # 再补采更早期号并 replace_demo=True，校验严格升序且清除 demo
            res = append_verified_draws(tmp_root, "pl3", [verified[1]], replace_demo=True)
            self.assertEqual(res["removed_demo"], 1)
            loaded = load_draws(tmp_root, "pl3")
            self.assertEqual([r.issue for r in loaded], ["2026091", "2026092"])

    def test_five_play_recommendations_and_walk_forward(self) -> None:
        cfgs = load_lottery_configs(ROOT_DIR)
        for lot in ("pl3", "fc3d"):
            draws = load_draws(FIXTURE_ROOT, lot)
            hezhi_prizes = cfgs[lot].get("hezhi_prizes_rmb") if lot == "fc3d" else None
            rec = generate_recommendations(
                lot, "2026251", draws, params=RecommenderParams(), fc3d_hezhi_prizes=hezhi_prizes
            )
            for pid in ("zhixuan", "hezhi", "dantuo", "zu3", "zu6"):
                self.assertIn(pid, rec["plays"])
                pobj = rec["plays"][pid]
                self.assertGreater(len(pobj["numbers"]), 0)
                self.assertTrue(pobj["within_budget"])

            if lot == "fc3d":
                self.assertIsNotNone(rec["plays"]["dantuo"]["fc3d_dingwei_ref"])
                self.assertIsNotNone(rec["plays"]["hezhi"]["fc3d_official_hezhi_ref"])
            else:
                self.assertIsNone(rec["plays"]["dantuo"]["fc3d_dingwei_ref"])
                self.assertIsNone(rec["plays"]["hezhi"]["fc3d_official_hezhi_ref"])

            wf = run_walk_forward_backtest(lot, draws, eval_days=10, fc3d_hezhi_prizes=hezhi_prizes)
            self.assertEqual(wf["eval_days"], 10)
            self.assertEqual(len(wf["daily_records"]), 10)
            self.assertEqual(len(wf["equity_curve"]), 10)

    def test_real_locked_snapshot_settlement_and_per_play_accounting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            _copy_config_to_tmp(tmp_root)
            history_draw = DrawRecord(
                lottery="pl3", issue="2026329", draw_date="2026-12-09",
                d1=3, d2=1, d3=1, trial_d1=None, trial_d2=None, trial_d3=None,
                sales_rmb=40440390, is_promo=False, limit_note="", source_type="official_verified",
            )
            locked_draw = DrawRecord(
                lottery="pl3", issue="2026330", draw_date="2026-12-10",
                d1=3, d2=5, d3=7, trial_d1=None, trial_d2=None, trial_d3=None,
                sales_rmb=39565384, is_promo=False, limit_note="", source_type="official_verified",
            )
            snap = lock_decision_snapshot(
                tmp_root,
                "pl3",
                "2026330",
                {
                    "plays": {
                        "zhixuan": {"numbers": ["357"], "tickets_count": 1, "cost_rmb": 2},
                        "zu6": {"numbers": ["357", "124"], "tickets_count": 2, "cost_rmb": 4},
                    }
                },
            )
            res = settle_virtual_ledger(tmp_root, "pl3", [history_draw, locked_draw], recent_n=5)
            self.assertEqual(res["verified_snapshots"], 1)
            self.assertEqual(res["settled_locked"], 2)

            # 幂等复跑不重复记账
            res2 = settle_virtual_ledger(tmp_root, "pl3", [history_draw, locked_draw], recent_n=5)
            self.assertEqual(res2["settled_locked"], 0)
            self.assertEqual(res2["settled_replay"], 0)

            rows = load_ledger(tmp_root, "pl3")
            self.assertEqual(len(rows), 2)
            zx_row = [r for r in rows if r["play_id"] == "zhixuan"][0]
            self.assertEqual(zx_row["source_mode"], "locked_snapshot")
            self.assertEqual(zx_row["sha256_lock"], snap["sha256"])
            self.assertEqual(zx_row["hit"], "1")
            self.assertEqual(zx_row["payout_rmb"], "1040")
            self.assertEqual(zx_row["picked_numbers"], "357")

            by_play = summarize_ledger_by_play(rows)
            self.assertEqual(by_play["zu6"]["total_cost_rmb"], 4)
            self.assertEqual(by_play["zu6"]["locked_issues_count"], 1)
            self.assertEqual(by_play["zhixuan"]["total_cost_rmb"], 2)

            metrics = compute_monthly_budget_metrics(rows, reference_date_str="2026-12-10")
            self.assertEqual(metrics["reference_strategy"], "model_zu6")
            self.assertEqual(metrics["month_loss_rmb"], 0)
            self.assertEqual(metrics["consecutive_misses"], 0)

    def test_exact_binomial_and_isolation_and_budget_guards(self) -> None:
        # Exact binomial p-value for 5 heads in 10 fair flips must be 1.0
        self.assertEqual(_two_sided_binomial_p(5, 10, 0.5), 1.0)
        # Exact binomial p-value for 10 heads in 10 fair flips is 2 / 1024 = 0.001953
        self.assertAlmostEqual(_two_sided_binomial_p(10, 10, 0.5), 2 / 1024, places=5)

        cfgs = load_lottery_configs(ROOT_DIR)
        strat = load_strategy_config(ROOT_DIR)
        self.assertEqual(cfgs["pl3"]["max_multiplier"], 99)
        self.assertEqual(cfgs["fc3d"]["max_multiplier"], 50)
        self.assertFalse(cfgs["pl3"]["has_trial_code"])
        self.assertTrue(cfgs["fc3d"]["has_trial_code"])

        res_bad = check_budget_guard(
            "fc3d", month_spent_rmb=240, cost_rmb=40, multiplier=51,
            lottery_cfg=cfgs["fc3d"], strategy_cfg=strat,
            target_month="2026-12",
        )
        self.assertFalse(res_bad["allowed"])
        self.assertEqual(res_bad["status"], "BLOCKED")
        self.assertGreaterEqual(len(res_bad["reasons"]), 4)

    def test_cross_verification_and_experiments_and_end_to_end_site_build(self) -> None:
        p = RawDrawCandidate(lottery="pl3", issue="2026999", draw_date="2026-12-09", d1=1, d2=2, d3=3)
        s_ok = RawDrawCandidate(lottery="pl3", issue="2026999", draw_date="2026-12-09", d1=1, d2=2, d3=3)
        s_bad = RawDrawCandidate(lottery="pl3", issue="2026999", draw_date="2026-12-09", d1=1, d2=2, d3=4)

        ok1, _ = cross_verify_candidates(p, s_ok, require_secondary=True)
        ok2, _ = cross_verify_candidates(p, s_bad, require_secondary=True)
        self.assertTrue(ok1)
        self.assertFalse(ok2)

        draws_3d = load_draws(FIXTURE_ROOT, "fc3d")
        exps = run_all_experiments("fc3d", draws_3d, min_samples=200)
        self.assertEqual(len(exps), 4)
        exp1 = run_exp01_trial_code(draws_3d, min_samples=200)
        self.assertEqual(exp1["test_method"], "exact_binomial")
        self.assertIn("split_consistent", exp1)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            _copy_config_to_tmp(tmp_root)
            shutil.copytree(FIXTURE_ROOT / "data", tmp_root / "data")
            # 删除旧账本以验证干净端到端重建
            for lot in ("pl3", "fc3d"):
                lp = tmp_root / "data" / lot / "ledger.csv"
                if lp.exists():
                    lp.unlink()
            for lot in ("pl3", "fc3d"):
                draws = load_draws(tmp_root, lot)
                settle_virtual_ledger(tmp_root, lot, draws, recent_n=30)
            out_path = build_site(tmp_root)
            self.assertTrue(out_path.exists())
            self.assertTrue(run_selfcheck(tmp_root))

            snap = lock_decision_snapshot(tmp_root, "pl3", "2026999", [{"id": "test", "tickets": 8}])
            self.assertTrue(verify_snapshot_integrity(snap))
            snap["strategies"][0]["tickets"] = 999
            self.assertFalse(verify_snapshot_integrity(snap))

    def test_statistics_primitives_match_reference_values(self) -> None:
        # Clopper-Pearson 精确区间与公开参考值一致
        lo, hi = clopper_pearson_ci(5, 10)
        self.assertAlmostEqual(lo, 0.1871, places=3)
        self.assertAlmostEqual(hi, 0.8129, places=3)
        self.assertEqual(clopper_pearson_ci(0, 10)[0], 0.0)
        self.assertEqual(clopper_pearson_ci(10, 10)[1], 1.0)

        # 泊松二项卷积：两次公平硬币 = [0.25, 0.5, 0.25]
        self.assertEqual(poisson_binomial_pmf([0.5, 0.5]), [0.25, 0.5, 0.25])
        # 同分布时必须与二项分布一致
        pb = poisson_binomial_pmf([0.06] * 10)
        for k in range(11):
            self.assertAlmostEqual(pb[k], binomial_pmf(k, 10, 0.06), places=12)
        self.assertEqual(distribution_quantile(pb, 0.0), 0)
        self.assertEqual(distribution_quantile(pb, 1.0), 10)

        # 精确二项分位数：100 期 6% 命中率的 5% 分位为 2 次
        self.assertEqual(binomial_quantile(100, 0.06, 0.05), 2)

    def test_walk_forward_reports_band_ci_and_verdict(self) -> None:
        draws = load_draws(FIXTURE_ROOT, "pl3")
        wf = run_walk_forward_backtest("pl3", draws, eval_days=30)
        self.assertEqual(wf["band_quantiles"], [0.05, 0.95])
        self.assertEqual(wf["primary_play"], "zu6")
        for pid in ("zhixuan", "hezhi", "dantuo", "zu3", "zu6"):
            s = wf["play_summaries"][pid]
            lo, hi = s["hit_rate_ci95"]
            self.assertLessEqual(lo, s["hit_rate"])
            self.assertGreaterEqual(hi, s["hit_rate"])
            band_lo, band_hi = s["random_band_net_rmb"]
            self.assertLessEqual(band_lo, s["random_expected_net_rmb"])
            self.assertGreaterEqual(band_hi, s["random_expected_net_rmb"])
            self.assertEqual(s["within_random_band"], band_lo <= s["net_rmb"] <= band_hi)
            self.assertIn("vs_random_p_value", s)
        # 曲线点必须带随机区间（供前端绘制带状图）
        self.assertIn("cum_random_band", wf["equity_curve"][-1])
        self.assertLessEqual(
            wf["equity_curve"][-1]["cum_random_band"]["low"],
            wf["equity_curve"][-1]["cum_random_band"]["high"],
        )

    def test_exp01_blocked_without_data_source_and_exp02_dual_verdict(self) -> None:
        draws_3d = load_draws(FIXTURE_ROOT, "fc3d")
        exp1 = run_exp01_trial_code(draws_3d)
        self.assertEqual(exp1["sample_issues"], 0)
        self.assertFalse(exp1["data_source_available"])
        self.assertEqual(exp1["verdict"], "BLOCKED_NO_DATA_SOURCE")

        exp2 = run_exp02_half_pack_chase(draws_3d)
        self.assertIn(exp2["stat_verdict"], {"NO_TRIGGER", "NO_SIGNIFICANT_EDGE", "SIGNIFICANT_POSITIVE", "SIGNIFICANT_NEGATIVE"})
        self.assertIn(exp2["risk_verdict"], {"HIGH_RISK", "MODERATE_RISK"})
        self.assertEqual(exp2["theoretical_roi"], -0.48)
        self.assertIn("two_sided_p_value", exp2)

    def test_tampered_snapshot_is_downgraded_and_blocked_by_selfcheck(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            _copy_config_to_tmp(tmp_root)
            history_draw = DrawRecord(
                lottery="pl3", issue="2026329", draw_date="2026-12-09",
                d1=3, d2=1, d3=1, trial_d1=None, trial_d2=None, trial_d3=None,
                sales_rmb=40440390, is_promo=False, limit_note="", source_type="official_verified",
            )
            locked_draw = DrawRecord(
                lottery="pl3", issue="2026330", draw_date="2026-12-10",
                d1=3, d2=5, d3=7, trial_d1=None, trial_d2=None, trial_d3=None,
                sales_rmb=39565384, is_promo=False, limit_note="", source_type="official_verified",
            )
            lock_decision_snapshot(
                tmp_root, "pl3", "2026330",
                {"plays": {"zu6": {"numbers": ["357"], "tickets_count": 1, "cost_rmb": 2}}},
            )
            # 写入最小 draws.csv，保证自检走完整路径（而不是因缺文件提前失败）
            data_dir = tmp_root / "data" / "pl3"
            data_dir.mkdir(parents=True, exist_ok=True)
            (data_dir / "draws.csv").write_text(
                "issue,draw_date,d1,d2,d3,trial_d1,trial_d2,trial_d3,sales_rmb,is_promo,limit_note,source_type\n"
                "2026329,2026-12-09,3,1,1,,,,40440390,0,,official_verified\n"
                "2026330,2026-12-10,3,5,7,,,,39565384,0,,official_verified\n",
                encoding="utf-8",
            )

            # 篡改已落盘的锁盘快照
            snap_path = tmp_root / "data" / "pl3" / "snapshots" / "2026330.json"
            snap = json.loads(snap_path.read_text(encoding="utf-8"))
            snap["strategies"]["plays"]["zu6"]["numbers"] = ["999"]
            snap_path.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")

            res = settle_virtual_ledger(tmp_root, "pl3", [history_draw, locked_draw], recent_n=5)
            self.assertEqual(res["tampered_skipped"], 1)
            self.assertEqual(res["tampered_issues"], ["2026330"])
            self.assertEqual(res["settled_locked"], 0)

            rows = load_ledger(tmp_root, "pl3")
            self.assertEqual(rows[0]["source_mode"], "replay_snapshot_tampered")
            self.assertEqual(rows[0]["sha256_lock"], "replay_snapshot_tampered")

            by_play = summarize_ledger_by_play(rows)
            self.assertEqual(by_play["zu6"]["tampered_issues_count"], 1)

            # 自检必须因审计链受损而失败
            self.assertFalse(run_selfcheck(tmp_root, today=date(2026, 12, 11)))

    def test_selfcheck_freshness_and_source_type_guards(self) -> None:
        draws = load_draws(FIXTURE_ROOT, "pl3")
        latest_day = date.fromisoformat(draws[-1].draw_date)
        fresh, days, _ = check_data_freshness(
            draws, today=latest_day + timedelta(days=1), max_stale_days=3
        )
        self.assertTrue(fresh)
        self.assertEqual(days, 1)
        stale, days2, _ = check_data_freshness(
            draws, today=latest_day + timedelta(days=10), max_stale_days=3
        )
        self.assertFalse(stale)
        self.assertEqual(days2, 10)

        counts = summarize_source_types(draws)
        self.assertEqual(sum(counts.values()), len(draws))
        self.assertTrue(all(is_official_source(src) for src in counts), f"非官方数据来源: {counts}")

        # 春节 10 天法定休市期间不应触发陈旧误报，休市结束超过 3 个开奖日则正常告警
        holidays = [{"label": "2027春节休市", "start": "2027-02-05", "end": "2027-02-14"}]
        pre_holiday_draw = [
            DrawRecord(
                lottery="pl3", issue="2027035", draw_date="2027-02-04",
                d1=1, d2=2, d3=3, trial_d1=None, trial_d2=None, trial_d3=None,
                sales_rmb=40000000, is_promo=False, limit_note="", source_type="official_verified",
            )
        ]
        fresh_h, open_days_h, _ = check_data_freshness(
            pre_holiday_draw, today=date(2027, 2, 14), max_stale_days=3, holiday_windows=holidays
        )
        self.assertTrue(fresh_h)
        self.assertEqual(open_days_h, 0)

        stale_h, open_days_after, _ = check_data_freshness(
            pre_holiday_draw, today=date(2027, 2, 19), max_stale_days=3, holiday_windows=holidays
        )
        self.assertFalse(stale_h)
        self.assertEqual(open_days_after, 5)

    def test_variance_profiles_math(self) -> None:
        pl3_profiles = {p["profile_id"]: p for p in compute_variance_profiles("pl3", budget_cap_rmb=20)}
        self.assertNotIn("fc3d_1d_10x", pl3_profiles)
        self.assertAlmostEqual(pl3_profiles["dantuo_8"]["std_dev_rmb"], 36.98, places=2)
        self.assertAlmostEqual(pl3_profiles["zu6_10"]["std_dev_rmb"], 41.09, places=2)
        self.assertAlmostEqual(pl3_profiles["zu3_10"]["std_dev_rmb"], 59.02, places=2)
        self.assertAlmostEqual(pl3_profiles["zhixuan_10"]["std_dev_rmb"], 103.48, places=2)
        for p in pl3_profiles.values():
            self.assertLessEqual(p["cost_rmb"], 20)

        fc3d_profiles = {p["profile_id"]: p for p in compute_variance_profiles("fc3d", budget_cap_rmb=20)}
        self.assertIn("fc3d_1d_10x", fc3d_profiles)
        self.assertAlmostEqual(fc3d_profiles["fc3d_1d_10x"]["std_dev_rmb"], 30.0, places=2)

    def test_chi2_survival_and_exp04_higher_order(self) -> None:
        # 公开标准临界值：chi2(df=1, 3.8415)=0.05, chi2(df=2, 5.9915)=0.05, chi2(df=81, 103.0095)=0.05
        self.assertAlmostEqual(chi2_survival_p(3.8414588, 1), 0.05, places=4)
        self.assertAlmostEqual(chi2_survival_p(5.9914645, 2), 0.05, places=4)
        self.assertAlmostEqual(chi2_survival_p(103.0095, 81), 0.05, places=3)

        for lot in ("pl3", "fc3d"):
            draws = load_draws(FIXTURE_ROOT, lot)
            exp4 = run_exp04_higher_order_independence(draws, min_samples=200)
            self.assertEqual(exp4["id"], "EXP-04")
            self.assertGreaterEqual(exp4["subtests_count"], 16)
            self.assertEqual(exp4["test_method"], "exact_chi2_holm_bh")
            self.assertIn("min_holm_p", exp4)
            self.assertIn("min_bh_q", exp4)
            self.assertIn(exp4["verdict"], {"REJECTED_NO_EDGE", "CANDIDATE_FOR_SPLIT_CHECK"})

    def test_holm_bh_and_randomness_baseline_probe(self) -> None:
        self.assertEqual(holm_bonferroni([0.01, 0.04, 0.03]), [0.03, 0.06, 0.06])
        self.assertEqual(benjamini_hochberg([0.01, 0.04, 0.03]), [0.03, 0.04, 0.04])

        # 真实官方数据应通过随机性基线探针（不误报脏数据）
        for lot in ("pl3", "fc3d"):
            draws = load_draws(FIXTURE_ROOT, lot)
            rb = run_randomness_baseline([d.digits for d in draws])
            self.assertEqual(rb["valid_tests_count"], 10)
            self.assertFalse(rb["anomaly_flag"])
            self.assertEqual(rb["verdict"], "CONSISTENT_WITH_UNIFORM")

        # 模拟严重损坏/重复抓错列的脏数据必须触发异常告警
        rng = random.Random(2026)
        corrupted = [(0, rng.randrange(10), rng.randrange(10)) for _ in range(300)]
        rb_bad = run_randomness_baseline(corrupted)
        self.assertTrue(rb_bad["anomaly_flag"])
        self.assertEqual(rb_bad["verdict"], "DATA_ANOMALY_WARN")

    def test_forecast_archive_settled_and_pending(self) -> None:
        for lot in ("pl3", "fc3d"):
            draws = load_draws(FIXTURE_ROOT, lot)
            arch = build_forecast_archive(FIXTURE_ROOT, lot, draws)
            self.assertGreaterEqual(arch["total_locked_issues"], 2)
            self.assertGreaterEqual(arch["settled_locked_issues"], 1)
            self.assertEqual(arch["tampered_locked_issues"], 0)
            self.assertIsNotNone(arch["latest_settled"])
            self.assertIn("summary_text", arch["latest_settled"]["postmortem"])
            # 确认锁盘号码完整未截断（组六必含 10 注）
            self.assertEqual(len(arch["latest_settled"]["plays"]["zu6"]["numbers"]), 10)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            draw = DrawRecord(
                lottery="pl3", issue="2026999", draw_date="2026-12-31",
                d1=3, d2=5, d3=7, trial_d1=None, trial_d2=None, trial_d3=None,
                sales_rmb=40000000, is_promo=False, limit_note="", source_type="official_verified",
            )
            lock_decision_snapshot(
                tmp_root,
                "pl3",
                "2026999",
                {
                    "plays": {
                        "zhixuan": {"numbers": ["357"], "tickets_count": 1, "cost_rmb": 2},
                        "zu6": {"numbers": ["357", "124"], "tickets_count": 2, "cost_rmb": 4},
                    }
                },
            )
            lock_decision_snapshot(
                tmp_root,
                "pl3",
                "2027000",
                {
                    "plays": {
                        "zhixuan": {"numbers": ["123"], "tickets_count": 1, "cost_rmb": 2},
                        "zu6": {"numbers": ["123", "456"], "tickets_count": 2, "cost_rmb": 4},
                    }
                },
            )
            arch_hit = build_forecast_archive(tmp_root, "pl3", [draw])
            self.assertEqual(arch_hit["settled_locked_issues"], 1)
            self.assertEqual(arch_hit["pending_locked_issues"], 1)
            settled_recs = [r for r in arch_hit["records"] if r["status"] == "SETTLED"]
            rec = settled_recs[0]
            self.assertTrue(rec["plays"]["zhixuan"]["hit"])
            self.assertEqual(rec["plays"]["zhixuan"]["hit_code"], "357")
            self.assertEqual(rec["plays"]["zhixuan"]["payout_rmb"], 1040)
            self.assertEqual(rec["postmortem"]["hit_plays_count"], 2)

        # 演示数据混入必须被自检拦截
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            _copy_config_to_tmp(tmp_root)
            shutil.copytree(FIXTURE_ROOT / "data", tmp_root / "data")
            for lot in ("pl3", "fc3d"):
                lp = tmp_root / "data" / lot / "ledger.csv"
                if lp.exists():
                    lp.unlink()
            csv_path = tmp_root / "data" / "pl3" / "draws.csv"
            lines = csv_path.read_text(encoding="utf-8").splitlines()
            cols = lines[1].split(",")
            cols[-1] = "demo_snapshot"
            lines[1] = ",".join(cols)
            csv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            latest_day = date.fromisoformat(load_draws(FIXTURE_ROOT, "pl3")[-1].draw_date)
            self.assertFalse(run_selfcheck(tmp_root, today=latest_day + timedelta(days=1)))

    def test_poisson_binomial_p_matches_binomial_and_handles_varying_probs(self) -> None:
        # 各期概率恒定时，必须与精确二项检验完全一致
        for n, k, p0 in ((30, 4, 0.06), (100, 3, 0.015), (30, 0, 0.005)):
            pmf = poisson_binomial_pmf([p0] * n)
            self.assertAlmostEqual(poisson_binomial_two_sided_p(k, pmf), two_sided_binomial_p(k, n, p0), places=6)
        # 概率不同（0.054 / 0.06 混合）时 p 值是合法概率，且观测在众数处时 p = 1
        pmf = poisson_binomial_pmf([0.054] * 10 + [0.06] * 20)
        mode = max(range(len(pmf)), key=lambda i: pmf[i])
        self.assertEqual(poisson_binomial_two_sided_p(mode, pmf), 1.0)
        self.assertLess(poisson_binomial_two_sided_p(len(pmf) - 1, pmf), 1e-6)
        self.assertEqual(poisson_binomial_two_sided_p(5, []), 1.0)

    def test_longest_run_probability_matches_brute_force(self) -> None:
        import itertools

        def brute(n: int, p: float, r: int) -> float:
            total = 0.0
            for seq in itertools.product((0, 1), repeat=n):
                run = best = 0
                for v in seq:
                    run = run + 1 if v else 0
                    best = max(best, run)
                if best >= r:
                    total += p ** sum(seq) * (1 - p) ** (n - sum(seq))
            return total

        for n, p, r in ((3, 0.5, 2), (10, 0.875, 4), (12, 0.3, 3), (8, 0.875, 8)):
            self.assertAlmostEqual(longest_run_at_least_prob(n, p, r), brute(n, p, r), places=5)
        self.assertEqual(longest_run_at_least_prob(5, 0.5, 6), 0.0)
        self.assertEqual(longest_run_at_least_prob(5, 0.5, 0), 1.0)

    def test_walk_forward_multiple_testing_fields_and_false_alarm_control(self) -> None:
        draws = load_draws(FIXTURE_ROOT, "pl3")
        wf = run_walk_forward_backtest("pl3", draws, eval_days=30)
        self.assertEqual(wf["multiple_testing"]["family_size"], 5)
        for s in wf["play_summaries"].values():
            self.assertGreaterEqual(s["vs_random_p_holm"], s["vs_random_p_value"])
            self.assertLessEqual(s["vs_random_q_bh"], s["vs_random_p_holm"] + 1e-9)
            self.assertEqual(s["significant_after_correction"], s["vs_random_p_holm"] < 0.05)

        # 纯随机开奖序列：校正后的误报次数必须明显少于“逐玩法越界”的误报次数（固定种子，结果确定）
        raw_alarm = corrected_alarm = 0
        for seed in range(60):
            rng = random.Random(seed)
            fake = [
                DrawRecord("pl3", f"2025{i + 1:03d}", "2025-01-01", rng.randrange(10), rng.randrange(10),
                           rng.randrange(10), None, None, None, 0, False, "", "official")
                for i in range(200)
            ]
            res = run_walk_forward_backtest("pl3", fake, eval_days=30)
            sums = res["play_summaries"].values()
            raw_alarm += any(not s["within_random_band"] for s in sums)
            corrected_alarm += any(s["significant_after_correction"] for s in sums)
        self.assertLess(corrected_alarm, raw_alarm)
        self.assertLessEqual(corrected_alarm / 60, 0.12)

    def test_exp02_streak_probability_under_null(self) -> None:
        exp2 = run_exp02_half_pack_chase(load_draws(FIXTURE_ROOT, "pl3"))
        p_breaker = exp2["p_streak_ge_breaker_under_null"]
        p_obs = exp2["p_streak_ge_observed_under_null"]
        self.assertTrue(0.0 <= p_breaker <= 1.0 and 0.0 <= p_obs <= 1.0)
        if exp2["max_consecutive_miss"] >= exp2["circuit_breaker_threshold"]:
            self.assertLessEqual(p_obs, p_breaker)
        # 没有任何触发时不应报告连黑概率异常
        empty = run_exp02_half_pack_chase(load_draws(FIXTURE_ROOT, "pl3")[:10])
        self.assertEqual(empty["p_streak_ge_breaker_under_null"], 0.0)

    def test_fetcher_rejects_future_draw_date(self) -> None:
        from engine.sources.fetcher import _is_future_date

        self.assertFalse(_is_future_date("2020-01-01"))
        self.assertFalse(_is_future_date(""))
        self.assertFalse(_is_future_date("not-a-date"))
        self.assertTrue(_is_future_date("2999-01-01"))



if __name__ == "__main__":
    unittest.main()
