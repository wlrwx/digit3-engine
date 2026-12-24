import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict

from engine.backtest.arena import run_strategy_arena
from engine.backtest.experiments import run_all_experiments
from engine.backtest.statistics import run_randomness_baseline
from engine.backtest.walk_forward import run_walk_forward_backtest
from engine.integrity.lock_chain import list_snapshots, load_snapshot, lock_decision_snapshot
from engine.prediction.morphology import classify_combo, filter_combos
from engine.prediction.recommender import RecommenderParams, generate_recommendations
from engine.prediction.stats import (
    compute_half_pack_missing,
    compute_position_stats,
    compute_uniform_prior,
    summarize_recent_morphology,
)
from engine.review.advice import build_advice_ledger, resolve_pick
from engine.review.archive import build_forecast_archive
from engine.review.ledger import (
    compute_monthly_budget_metrics,
    load_ledger,
    summarize_ledger_by_play,
)
from engine.sources.draw_loader import (
    is_official_source,
    load_draws,
    load_lottery_configs,
    predict_next_issue,
)
from engine.strategy.budget_guard import (
    check_budget_guard,
    load_strategy_config,
    month_spent_from_snapshots,
    monthly_cap,
    next_draw_date,
)
from engine.strategy.exact_portfolio import (
    build_portfolio_optimizer,
    compute_promo_thresholds,
    enumerate_hezhi_pack,
)
from engine.strategy.play_templates import compute_variance_profiles, list_all_templates
from engine.strategy.prizes import promo_uplift_for_draw
from engine.strategy.rtp_table import build_rtp_table

BEIJING_TZ = timezone(timedelta(hours=8))

COVERAGE_CHECKLIST = {
    "plays": [
        {"id": "zhixuan", "name": "直选（定位精选）", "status": "已纳入", "detail": "主走廊和值 + 跨度3-7 + 排顺子/全同路，输出具体直选号"},
        {"id": "hezhi", "name": "和值（主走廊组六精选）", "status": "已纳入", "detail": "输出核心和值点组六精选（≤20元）；3D同步附官方14档和数单注参考"},
        {"id": "dantuo", "name": "胆拖（不定位 / 3D定位）", "status": "已纳入", "detail": "排3不定位2胆全拖组六；3D同步附定位胆拖参考"},
        {"id": "zu3", "name": "组三（对子精选）", "status": "已纳入", "detail": "输出精选对子组合并提示27%低频特征与防重仓预警"},
        {"id": "zu6", "name": "组六（10选5半包复式）", "status": "已纳入", "detail": "输出5码组六复式完整10注展开号，贴合20元单期预算"},
    ],
    "filters": [
        "和值范围（含主走廊 12-16 / 杀极端区 0-8, 19-27）",
        "跨度范围（默认常规 3-7）",
        "形态切分（组六 / 组三 / 豹子）",
        "胆码必含（1胆 / 2胆）与杀号剔除",
        "大小比（01234小 / 56789大）与 1/8 大小半包",
        "单双比（13579单 / 02468双）",
        "质合比（圈内口径：12357质 / 04689合）",
        "边中比（89012边 / 34567中）与 012 路形态",
        "排除定位拖拉机（16注）/ 组选顺子（48注）/ 全同路",
        "直选 / 组选去重切换与一键复制/按权重截断至20元",
    ],
}


def build_lottery_bundle(root_dir: Path, lottery: str, lock: bool = True) -> Dict[str, object]:
    lottery_cfgs = load_lottery_configs(root_dir)
    strategy_cfg = load_strategy_config(root_dir)
    cfg = lottery_cfgs[lottery]
    draws = load_draws(root_dir, lottery)

    promo_cfg = strategy_cfg.get("bonus_promo", {})
    uplift = promo_cfg.get("uplift_rmb", {}) if promo_cfg.get("enabled") else {}

    corridor_combos = filter_combos(
        sum_min=12,
        sum_max=16,
        span_min=3,
        span_max=7,
        allowed_group_types=("组六",),
    )

    half_pack_missing = compute_half_pack_missing(draws)
    top_missing = half_pack_missing[0] if half_pack_missing else {}

    radars = [
        {
            "id": "radar_balanced",
            "title": "均衡形态参考（主走廊）",
            "tag": "结构密集区",
            "risk_level": "MEDIUM",
            "summary": f"和值 12-16 + 跨度 3-7 组六形态，共覆盖 {len(corridor_combos)} 注直选（{len(corridor_combos)//6} 注组六）空间。",
            "note": "覆盖度高是因为该区间组合密度大，不代表单注中奖概率提升。",
        },
        {
            "id": "radar_low_var",
            "title": "低方差组选参考",
            "tag": "预算可控",
            "risk_level": "LOW",
            "summary": "推荐以 10选5半包组六（10注/20元）或双胆全拖（8注/16元）控制单期波动。",
            "note": "命中体感更稳，单次奖金相应缩水，长期数学返奖率仍约 52%。",
        },
        {
            "id": "radar_risk_watch",
            "title": "高风险 / 偏态观察池",
            "tag": "禁止盲目追杀",
            "risk_level": "HIGH",
            "summary": (
                f"当前遗漏最高 1/8 半包：{top_missing.get('pattern', '-')} "
                f"（已漏 {top_missing.get('current_missing', 0)} 期，间隔倍率 {top_missing.get('interval_ratio', 0)}x）"
            ),
            "note": "仅作分布偏离观察，严格禁止按“漏久必出”进行倍投追杀。",
        },
    ]

    next_issue = predict_next_issue(draws)
    params = RecommenderParams(
        budget_cap_rmb=int(strategy_cfg.get("single_issue_budget_cap_rmb", 20)),
    )
    fc3d_hezhi_prizes = cfg.get("hezhi_prizes_rmb") if lottery == "fc3d" else None
    next_forecast = generate_recommendations(
        lottery,
        next_issue,
        draws,
        params=params,
        fc3d_hezhi_prizes=fc3d_hezhi_prizes,
    )

    # 多窗口逐日滚动回测（10 / 30 / 100 期）
    wf_windows: Dict[str, dict] = {}
    for w in (10, 30, 100):
        wf_windows[str(w)] = run_walk_forward_backtest(
            lottery,
            draws,
            eval_days=w,
            params=params,
            fc3d_hezhi_prizes=fc3d_hezhi_prizes,
            max_daily_rows=20,
            promo_cfg=promo_cfg,
        )

    ledger_rows = load_ledger(root_dir, lottery)
    ledger_by_play = summarize_ledger_by_play(ledger_rows)
    primary_play_summary = ledger_by_play["zu6"]

    # 账本口径（上线以来的锁盘记录数等），仅用于展示，不参与停手判断
    budget_metrics = compute_monthly_budget_metrics(
        ledger_rows,
        reference_date_str=draws[-1].draw_date if draws else None,
        primary_play_id="zu6",
    )
    target_date = next_draw_date(draws[-1].draw_date, strategy_cfg.get("official_holiday_windows"))
    target_month = target_date[:7]
    snapshots = list_snapshots(root_dir, lottery)
    month_spent = month_spent_from_snapshots(
        snapshots,
        {d.issue: d.draw_date for d in draws},
        target_month,
    )
    budget_check = check_budget_guard(
        lottery=lottery,
        month_spent_rmb=month_spent,
        lottery_cfg=cfg,
        strategy_cfg=strategy_cfg,
        target_month=target_month,
        promo_active=bool(promo_cfg.get("enabled")),
    )

    # 将下期五大玩法及结构性优势方案纳入 SHA-256 锁盘快照（不改写已有快照）
    strategies = {
        "radars": radars,
        "plays": {
            pid: {
                "numbers": pobj["numbers"],
                "tickets_count": pobj["tickets_count"],
                "cost_rmb": pobj["cost_rmb"],
            }
            for pid, pobj in next_forecast["plays"].items()
        },
        "structural_plays": {
            sp_id: {
                k: sp_obj[k]
                for k in ("name", "numbers", "target_sums", "digits", "tickets_count", "cost_rmb")
                if k in sp_obj
            }
            for sp_id, sp_obj in (next_forecast.get("structural_plays") or {}).items()
        },
        "action_plan": budget_check["action_plan"],
    }
    snapshot = load_snapshot(root_dir, lottery, next_issue)
    if snapshot is None and lock:
        snapshot = lock_decision_snapshot(root_dir, lottery, next_issue, strategies)
    unlocked = snapshot is None
    if unlocked:
        # 只读构建：只做预览，不伪造锁盘时间与哈希
        snapshot = {"target_issue": next_issue, "strategies": strategies, "sha256": "", "locked_at_utc": None}

    # 页面展示的建议必须等于开奖前锁进快照的那一份（花费也按它累计）
    locked_plan = (snapshot.get("strategies") or {}).get("action_plan")
    if locked_plan:
        budget_check["action_plan"] = locked_plan
    plan = budget_check["action_plan"]
    pick = resolve_pick(snapshot.get("strategies") or {}, plan.get("recommended_play_id"))
    cost = int(plan.get("recommended_budget_rmb") or 0)
    today = {
        "issue": next_issue,
        "draw_date": target_date,
        "mode": plan.get("mode"),
        "legacy_rule": plan.get("rule") != "spend_cap",
        "reason": plan.get("reason"),
        "cost_rmb": cost,
        "unlocked": unlocked,
        "pick": None,
    }
    if pick and cost:
        uplift = promo_uplift_for_draw(promo_cfg, next_issue, bool(promo_cfg.get("enabled")))
        if pick["kind"] == "zu6":
            zu6_prize = 173 + int(uplift.get("zu6", 0))
            hit_prob = len(pick["labels"]) * 6 / 1000
            rtp = len(pick["labels"]) * 6 * zu6_prize / 1000 / cost
        else:
            hz = enumerate_hezhi_pack(tuple(pick["selection"]["sums"]), cfg["hezhi_prizes_rmb"], uplift=uplift)
            hit_prob, rtp = hz["hit_prob"], hz["rtp"]
        today["pick"] = {
            "name": pick["name"],
            "labels": pick["labels"],
            "hit_prob": round(hit_prob, 4),
            "loss_rate": round(1 - rtp, 4),
            "expected_loss_rmb": round(cost * (1 - rtp), 2),
        }

    recent_draws_enriched = []
    for d in reversed(draws[-20:]):
        morph = classify_combo(d.digits)
        recent_draws_enriched.append({
            "issue": d.issue,
            "draw_date": d.draw_date,
            "code": d.code_str,
            "trial_code": f"{d.trial_d1}{d.trial_d2}{d.trial_d3}" if d.trial_digits else None,
            "sum": morph["sum"],
            "span": morph["span"],
            "group_type": morph["group_type"],
            "size_ratio": morph["size_ratio"],
            "parity_ratio": morph["parity_ratio"],
            "prime_ratio": morph["prime_ratio"],
            "edge_ratio": morph["edge_ratio"],
            "road_pattern": morph["road_pattern"],
            "sales_rmb": d.sales_rmb,
            "is_promo": d.is_promo,
            "limit_note": d.limit_note,
        })

    source_type = draws[-1].source_type if draws else "empty"
    source_type_counts: Dict[str, int] = {}
    for d in draws:
        key = (d.source_type or "unknown").strip()
        source_type_counts[key] = source_type_counts.get(key, 0) + 1
    all_snapshots = list_snapshots(root_dir, lottery)

    demo_uplift = promo_cfg.get("demo_uplift_rmb") or {
        "zhixuan": 100,
        "zu3": 40,
        "zu6": 20,
        "hezhi_12_15": 3,
        "hezhi_13_14": 2,
    }
    portfolio_opt = build_portfolio_optimizer(
        lottery,
        cfg,
        budget_cap_rmb=int(params.budget_cap_rmb),
        demo_uplift=demo_uplift,
    )
    promo_thresholds = compute_promo_thresholds(lottery, cfg, demo_uplift=demo_uplift)
    strategy_arena = run_strategy_arena(
        lottery,
        draws,
        cfg,
        strategy_cfg=strategy_cfg,
        windows=(30, 100, 300),
    )

    return {
        "config": cfg,
        "coverage": COVERAGE_CHECKLIST,
        "sample_count": len(draws),
        "data_source_type": source_type,
        "source_type_counts": source_type_counts,
        "is_official_data": is_official_source(source_type)
        and all(is_official_source(k) for k in source_type_counts),
        "uniform_prior": compute_uniform_prior(),
        "recent_morphology": summarize_recent_morphology(draws, window=30),
        "position_stats_100": compute_position_stats(draws, window=100),
        "half_pack_missing": half_pack_missing,
        "radars": radars,
        "next_forecast": next_forecast,
        "walk_forward_windows": wf_windows,
        "strategy_arena": strategy_arena,
        "rtp_table": build_rtp_table(lottery, cfg),
        "portfolio_optimizer": portfolio_opt,
        "promo_thresholds": promo_thresholds,
        "play_templates": list_all_templates(
            promo_uplift_zhixuan=int(uplift.get("zhixuan", 0)),
            promo_uplift_zu3=int(uplift.get("zu3", 0)),
            promo_uplift_zu6=int(uplift.get("zu6", 0)),
        ),
        "variance_profiles": compute_variance_profiles(
            lottery,
            budget_cap_rmb=int(params.budget_cap_rmb),
        ),
        "budget_guard": budget_check,
        "today": today,
        "advice_ledger": build_advice_ledger(lottery, snapshots, draws, cfg, promo_cfg),
        "randomness_baseline": run_randomness_baseline([d.digits for d in draws]),
        "experiments": run_all_experiments(lottery, draws, min_samples=200),
        "locked_snapshot": snapshot,
        "locked_snapshots_count": len(all_snapshots),
        "forecast_archive": build_forecast_archive(
            root_dir, lottery, draws, promo_cfg=promo_cfg, lottery_cfg=cfg
        ),
        "virtual_ledger": {
            "default_play": "zu6",
            "total_rows": len(ledger_rows),
            "locked_rows_count": int(budget_metrics["locked_rows_count"]),
            "launch_issue": budget_metrics.get("launch_issue"),
            "launch_date": budget_metrics.get("launch_date"),
            "accounting_scope": budget_metrics.get("accounting_scope"),
            "by_play": ledger_by_play,
        },
        "shadow_summary": {
            "rows_count": primary_play_summary["issues_count"],
            "locked_rows_count": int(budget_metrics["locked_rows_count"]),
            "total_cost_rmb": primary_play_summary["total_cost_rmb"],
            "total_payout_rmb": primary_play_summary["total_payout_rmb"],
            "net_rmb": primary_play_summary["net_rmb"],
            "baseline_random_net_rmb": primary_play_summary["expected_random_net_rmb"],
            "recent_ledger": primary_play_summary["recent_rows"],
        },
        "recent_draws": recent_draws_enriched,
        # 全部历史开奖号（旧→新），供前端做"筛选条件 vs 随机"的命中对照
        "history_codes": [d.code_str for d in draws],
    }


def build_site(root_dir: Path, lock: bool = True) -> Path:
    now_bj = datetime.now(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S CST")
    strategy_cfg = load_strategy_config(root_dir)
    promo_cfg = strategy_cfg.get("bonus_promo") or {}
    demo_uplift = promo_cfg.get("demo_uplift_rmb") or {
        "zhixuan": 100,
        "zu3": 40,
        "zu6": 20,
        "hezhi_12_15": 3,
        "hezhi_13_14": 2,
    }
    payload = {
        "project": "Digit3 Engine",
        "version": "0.10.0",
        "disclaimer": "仅用于概率统计研究与虚拟记账验证，不构成投注建议，不承诺任何准确率或收益。",
        "generated_at_beijing": now_bj,
        "strategy_config": {
            "single_issue_budget_cap_rmb": int(strategy_cfg.get("single_issue_budget_cap_rmb", 20)),
            "monthly_spend_cap_rmb": {lot: monthly_cap(strategy_cfg, lot) for lot in ("pl3", "fc3d")},
            "allow_martingale": bool(strategy_cfg.get("allow_martingale", False)),
            "demo_promo_uplift": demo_uplift,
        },
        "lotteries": {
            "pl3": build_lottery_bundle(root_dir, "pl3", lock=lock),
            "fc3d": build_lottery_bundle(root_dir, "fc3d", lock=lock),
        },
    }
    out_dir = root_dir / "web" / "data"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "latest.json"
    # 构建产物使用紧凑序列化：体积约为 indent=2 的一半，页面加载更快
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    return out_path
