"""多策略并行 Zero Look-Ahead Walk-Forward 对比实验台（Strategy Arena）。"""

from typing import Dict, List, Optional, Sequence

from engine.backtest.statistics import (
    clopper_pearson_ci,
    holm_bonferroni,
    poisson_binomial_two_sided_p,
)
from engine.backtest.walk_forward import _convolve_once
from engine.prediction.recommender import RecommenderParams, _score_digits_by_position
from engine.prediction.strategies import (
    ALL_STRATEGY_IDS,
    STRATEGY_META,
    StrategyRiskState,
    advance_risk_state,
    decide_strategy,
    settle_decision,
)
from engine.sources.draw_loader import DrawRecord


def _run_window(
    lottery: str,
    draws: List[DrawRecord],
    eval_days: int,
    lottery_cfg: dict,
    strategy_cfg: dict,
    score_cache: Dict[int, dict],
) -> dict:
    start_idx = len(draws) - eval_days
    promo_cfg = strategy_cfg.get("bonus_promo")

    states: Dict[str, StrategyRiskState] = {sid: StrategyRiskState() for sid in ALL_STRATEGY_IDS}
    agg: Dict[str, dict] = {
        sid: {
            "strategy_id": sid,
            "name": STRATEGY_META[sid]["name"],
            "color": STRATEGY_META[sid]["color"],
            "dashed": STRATEGY_META[sid]["dashed"],
            "active_days": 0,
            "paused_days": 0,
            "downshift_days": 0,
            "hits": 0,
            "profit_days": 0,
            "total_cost_rmb": 0,
            "total_payout_rmb": 0,
            "net_rmb": 0,
            "expected_payout_sum": 0.0,
            "prob_sum": 0.0,
            "profit_prob_sum": 0.0,
            "hit_dist": [1.0],
            "cum_net": 0,
            "peak_net": 0,
            "max_drawdown_rmb": 0,
            "curr_miss_streak": 0,
            "max_consecutive_miss": 0,
        }
        for sid in ALL_STRATEGY_IDS
    }

    equity_curve: List[dict] = []

    for idx in range(start_idx, len(draws)):
        history = draws[:idx]
        actual = draws[idx]
        draw_month = str(actual.draw_date or "")[:7]
        if idx not in score_cache:
            score_cache[idx] = {
                "s75": _score_digits_by_position(history, RecommenderParams(prior_shrinkage=0.75)),
                "s90": _score_digits_by_position(history, RecommenderParams(prior_shrinkage=0.90)),
            }

        point_net: Dict[str, int] = {}
        for sid in ALL_STRATEGY_IDS:
            st = states[sid]
            if draw_month and st.month != draw_month:
                st.month = draw_month
                st.month_loss_rmb = 0

            dec = decide_strategy(
                sid,
                lottery,
                lottery_cfg,
                actual.issue,
                history,
                st,
                strategy_cfg=strategy_cfg,
                is_promo=actual.is_promo,
                precomputed_scores=score_cache[idx],
            )
            hit, payout, net = settle_decision(dec, actual, lottery_cfg, promo_cfg=promo_cfg)
            states[sid] = advance_risk_state(st, dec, net, strategy_cfg=strategy_cfg)

            item = agg[sid]
            if dec.action_mode == "PAUSE":
                item["paused_days"] += 1
            else:
                item["active_days"] += 1
                if dec.action_mode == "DOWNSHIFT":
                    item["downshift_days"] += 1
                item["hits"] += int(hit)
                if net > 0:
                    item["profit_days"] += 1
                item["total_cost_rmb"] += dec.cost_rmb
                item["total_payout_rmb"] += payout
                item["net_rmb"] += net
                item["expected_payout_sum"] += dec.cost_rmb * dec.theoretical_rtp
                item["prob_sum"] += dec.theoretical_hit_prob
                item["profit_prob_sum"] += dec.theoretical_profit_prob
                item["hit_dist"] = _convolve_once(item["hit_dist"], dec.theoretical_hit_prob)
                item["cum_net"] += net
                if item["cum_net"] > item["peak_net"]:
                    item["peak_net"] = item["cum_net"]
                dd = item["peak_net"] - item["cum_net"]
                if dd > item["max_drawdown_rmb"]:
                    item["max_drawdown_rmb"] = dd
                if net < 0:
                    item["curr_miss_streak"] += 1
                    if item["curr_miss_streak"] > item["max_consecutive_miss"]:
                        item["max_consecutive_miss"] = item["curr_miss_streak"]
                else:
                    item["curr_miss_streak"] = 0

            point_net[sid] = item["cum_net"]

        equity_curve.append({
            "issue": actual.issue,
            "draw_date": actual.draw_date,
            "cum_net": point_net,
        })

    summaries: Dict[str, dict] = {}
    baseline_cost = agg["model_zu6_s75"]["total_cost_rmb"]
    baseline_net = agg["model_zu6_s75"]["net_rmb"]

    for sid in ALL_STRATEGY_IDS:
        item = agg[sid]
        act = item["active_days"]
        cost = item["total_cost_rmb"]
        net = item["net_rmb"]
        roi = (net / cost) if cost > 0 else 0.0
        loss_rate = (-roi) if cost > 0 else 0.0
        theo_rtp = (item["expected_payout_sum"] / cost) if cost > 0 else 0.0
        theo_loss_rate = (1.0 - theo_rtp) if cost > 0 else 0.0
        ci_lo, ci_hi = clopper_pearson_ci(item["hits"], act) if act > 0 else (0.0, 1.0)
        p_val = poisson_binomial_two_sided_p(item["hits"], item["hit_dist"]) if act > 0 else 1.0

        summaries[sid] = {
            "strategy_id": sid,
            "name": item["name"],
            "color": item["color"],
            "dashed": item["dashed"],
            "total_days": eval_days,
            "active_days": act,
            "paused_days": item["paused_days"],
            "downshift_days": item["downshift_days"],
            "hits": item["hits"],
            "hit_rate": round(item["hits"] / act, 4) if act > 0 else 0.0,
            "hit_rate_ci95": [ci_lo, ci_hi],
            "theoretical_hit_prob": round(item["prob_sum"] / act, 4) if act > 0 else 0.0,
            "profit_days": item["profit_days"],
            "profit_rate": round(item["profit_days"] / act, 4) if act > 0 else 0.0,
            "theoretical_profit_prob": round(item["profit_prob_sum"] / act, 4) if act > 0 else 0.0,
            "total_cost_rmb": cost,
            "total_payout_rmb": item["total_payout_rmb"],
            "net_rmb": net,
            "roi": round(roi, 4),
            "loss_rate": round(loss_rate, 4),
            "theoretical_loss_rate": round(theo_loss_rate, 4),
            "max_drawdown_rmb": item["max_drawdown_rmb"],
            "max_consecutive_miss": item["max_consecutive_miss"],
            "saved_cost_vs_baseline_rmb": baseline_cost - cost,
            "saved_loss_vs_baseline_rmb": net - baseline_net,
            "vs_random_p_value": p_val,
            "vs_random_p_holm": 1.0,
        }

    raw_ps = [summaries[sid]["vs_random_p_value"] for sid in ALL_STRATEGY_IDS]
    for sid, hp in zip(ALL_STRATEGY_IDS, holm_bonferroni(raw_ps)):
        summaries[sid]["vs_random_p_holm"] = hp

    return {
        "eval_days": eval_days,
        "issue_range": f"{draws[start_idx].issue} ~ {draws[-1].issue}" if eval_days > 0 else "-",
        "strategy_order": list(ALL_STRATEGY_IDS),
        "strategy_summaries": summaries,
        "equity_curve": equity_curve,
    }


def run_strategy_arena(
    lottery: str,
    draws: List[DrawRecord],
    lottery_cfg: dict,
    strategy_cfg: Optional[dict] = None,
    windows: Sequence[int] = (30, 100, 300),
    min_warmup: int = 30,
) -> dict:
    """在多个滚动窗口上并行对比全部 6 套策略的严格无未来函数实测表现。"""
    scfg = strategy_cfg or {}
    max_eval = max(1, len(draws) - min_warmup)
    score_cache: Dict[int, dict] = {}
    out_windows: Dict[str, dict] = {}

    for w in windows:
        actual_days = min(int(w), max_eval)
        out_windows[str(w)] = _run_window(
            lottery, draws, actual_days, lottery_cfg, scfg, score_cache
        )

    return {
        "lottery": lottery,
        "strategy_order": list(ALL_STRATEGY_IDS),
        "windows": out_windows,
    }
