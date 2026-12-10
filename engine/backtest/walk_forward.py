"""多期逐日滚动回测（Walk-Forward）与参数调优诊断模块。

严格遵循无未来函数（Zero Look-Ahead）：
对验证区间内的每一期 t，仅使用 draws[:t] 生成五大玩法推荐号码，
再与第 t 期实际开奖号比对结算，并与同等成本的纯随机机选对照，
最后输出累计盈亏曲线与基于实测数据的参数/策略调整建议。
"""

import random
from typing import Dict, List, Optional

from engine.prediction.morphology import combo_group_type, combo_span, combo_sum
from engine.prediction.recommender import RecommenderParams, generate_recommendations
from engine.sources.draw_loader import DrawRecord

PLAY_ORDER = ("zhixuan", "hezhi", "dantuo", "zu3", "zu6")


def _check_play_hit(play_id: str, play_obj: dict, actual: DrawRecord) -> bool:
    code = actual.code_str
    sorted_code = "".join(str(x) for x in sorted(actual.digits))
    gt = combo_group_type(actual.digits)

    if play_id == "zhixuan":
        return code in play_obj["numbers"]
    if play_id in ("hezhi", "dantuo", "zu6"):
        return gt == "组六" and sorted_code in play_obj["numbers"]
    if play_id == "zu3":
        return gt == "组三" and sorted_code in play_obj["numbers"]
    return False


def _diagnose_tuning_suggestions(
    lottery: str,
    play_summaries: Dict[str, dict],
    params: RecommenderParams,
    eval_days: int,
) -> List[dict]:
    """根据滚动回测实测表现，生成诚实、可操作的参数与策略调整建议。"""
    suggestions: List[dict] = []

    total_net = sum(s["net_rmb"] for s in play_summaries.values())
    total_rand_net = sum(s["random_expected_net_rmb"] for s in play_summaries.values())
    suggestions.append({
        "area": "先验收缩比例 (prior_shrinkage)",
        "current_value": f"{params.prior_shrinkage}",
        "recommended_action": "保持 ≥ 0.75 或进一步提高至 0.85–0.95",
        "reason": (
            f"在最近 {eval_days} 期逐日实测中，五大玩法合计净盈亏 {total_net:+.1f} 元，"
            f"同等注数随机理论期望为 {total_rand_net:+.1f} 元。样本外未出现稳定超额收益，"
            "调低收缩比例只会放大短期噪声过拟合，建议保持强收缩、仅把模型当作结构化缩水工具。"
        ),
    })

    zx = play_summaries["zhixuan"]
    z3 = play_summaries["zu3"]
    suggestions.append({
        "area": "直选与组三注数配额 (zhixuan_picks / zu3_picks)",
        "current_value": f"直选 {params.zhixuan_picks} 注 / 组三 {params.zu3_picks} 注",
        "recommended_action": "直选保持 ≤ 5 注；组三改为“仅观察形态，不每期固定跟投”",
        "reason": (
            f"直选 {eval_days} 期命中 {zx['hits']} 次（理论单期仅 {zx['theoretical_hit_prob']*100:.1f}%），"
            f"组三命中 {z3['hits']} 次（理论单期仅 {z3['theoretical_hit_prob']*100:.1f}%）。"
            "组三本身全盘仅占 27%，每期固定跟买极易连续空窗，建议改为低频娱乐或并入 10 选 5 组六观察。"
        ),
    })

    hz = play_summaries["hezhi"]
    dt = play_summaries["dantuo"]
    suggestions.append({
        "area": "和值包点与胆拖预算分配 (sum_min/max / dantuo_dan_count)",
        "current_value": f"和值 {params.sum_min}-{params.sum_max} / 胆拖 {params.dantuo_dan_count} 胆全拖",
        "recommended_action": "严守单期 ≤ 20 元总预算；不建议放宽为“直选全包单一和值（最高75注/150元）”",
        "reason": (
            f"精简和值包点 {eval_days} 期投入 {hz['total_cost_rmb']} 元（命中 {hz['hits']} 次），"
            f"2胆全拖投入 {dt['total_cost_rmb']} 元（命中 {dt['hits']} 次）。"
            "若放宽到全包单一和值直选，单期成本飙升至 150 元且仍为约 52% 固定返奖率，资金回撤会成倍放大。"
        ),
    })

    if lottery == "fc3d":
        suggestions.append({
            "area": "福彩3D 专有规则与试机号护栏",
            "current_value": "倍投上限 50 倍 / 试机号仅对照不加权",
            "recommended_action": "继续隔离试机号，不将其纳入权重；定位胆拖单期严控 ≤ 9 注（18元）",
            "reason": "在 EXP-01 样本外精确检验及前后窗口一致性均通过前，严禁把试机号加入胆码排序，避免引入伪信号。",
        })
    else:
        suggestions.append({
            "area": "排列3 滑动窗口长度 (recent_window)",
            "current_value": f"{params.recent_window} 期",
            "recommended_action": "待接入 1,000+ 期真实官方历史后，对 30/60/100 期窗口做配对回放再定夺",
            "reason": "短期样本方差极大，不足以作为调参依据；遵循冻结判据原则，仅在 ≥ 200 期样本外显著改善时才修改窗口参数。",
        })

    return suggestions


def run_walk_forward_backtest(
    lottery: str,
    draws: List[DrawRecord],
    eval_days: int = 10,
    params: RecommenderParams = RecommenderParams(),
    fc3d_hezhi_prizes: Optional[Dict[str, int]] = None,
    max_daily_rows: int = 30,
) -> Dict[str, object]:
    """对最近 eval_days 期执行严格无未来函数的逐日滚动回测、累计曲线与随机基线对比。"""
    if len(draws) <= eval_days + 30:
        eval_days = max(1, len(draws) - 30)

    start_idx = len(draws) - eval_days
    daily_records: List[dict] = []
    equity_curve: List[dict] = []

    agg = {
        pid: {
            "play_id": pid,
            "name": "",
            "days": 0,
            "hits": 0,
            "total_cost_rmb": 0,
            "total_payout_rmb": 0,
            "theoretical_hit_prob": 0.0,
            "random_expected_payout_rmb": 0.0,
            "random_sim_hits_total": 0,
            "cum_net": 0.0,
            "cum_rand_exp_net": 0.0,
        }
        for pid in PLAY_ORDER
    }

    for idx in range(start_idx, len(draws)):
        history = draws[:idx]
        actual = draws[idx]
        forecast = generate_recommendations(
            lottery,
            actual.issue,
            history,
            params=params,
            fc3d_hezhi_prizes=fc3d_hezhi_prizes,
        )
        rng = random.Random(f"wf-{lottery}-{actual.issue}")

        day_plays = {}
        point_cum_net = {}
        point_cum_rand = {}
        for pid in PLAY_ORDER:
            pobj = forecast["plays"][pid]
            hit = _check_play_hit(pid, pobj, actual)
            cost = int(pobj["cost_rmb"])
            prize = int(pobj["single_hit_prize_rmb"])
            payout = prize if hit else 0
            prob = float(pobj["theoretical_hit_prob"])

            rand_hit = rng.random() < prob
            rand_payout = prize if rand_hit else 0
            day_net = payout - cost
            day_rand_exp = prob * prize - cost

            agg[pid]["name"] = pobj["name"]
            agg[pid]["days"] += 1
            agg[pid]["hits"] += int(hit)
            agg[pid]["total_cost_rmb"] += cost
            agg[pid]["total_payout_rmb"] += payout
            agg[pid]["theoretical_hit_prob"] = prob
            agg[pid]["random_expected_payout_rmb"] += prob * prize
            agg[pid]["random_sim_hits_total"] += int(rand_hit)
            agg[pid]["cum_net"] += day_net
            agg[pid]["cum_rand_exp_net"] += day_rand_exp

            point_cum_net[pid] = round(agg[pid]["cum_net"], 2)
            point_cum_rand[pid] = round(agg[pid]["cum_rand_exp_net"], 2)

            day_plays[pid] = {
                "name": pobj["name"],
                "recommended_preview": pobj["numbers"][:5],
                "tickets_count": pobj["tickets_count"],
                "cost_rmb": cost,
                "hit": hit,
                "payout_rmb": payout,
                "net_rmb": day_net,
                "random_net_rmb": rand_payout - cost,
            }

        equity_curve.append({
            "issue": actual.issue,
            "draw_date": actual.draw_date,
            "cum_net": point_cum_net,
            "cum_random_expected": point_cum_rand,
        })

        daily_records.append({
            "issue": actual.issue,
            "draw_date": actual.draw_date,
            "actual_code": actual.code_str,
            "actual_sum": combo_sum(actual.digits),
            "actual_span": combo_span(actual.digits),
            "actual_group_type": combo_group_type(actual.digits),
            "plays": day_plays,
        })

    play_summaries: Dict[str, dict] = {}
    for pid in PLAY_ORDER:
        item = agg[pid]
        cost = item["total_cost_rmb"]
        payout = item["total_payout_rmb"]
        net = payout - cost
        roi = (net / cost) if cost > 0 else 0.0
        rand_exp_net = round(item["random_expected_payout_rmb"] - cost, 2)
        rand_exp_roi = round((rand_exp_net / cost), 4) if cost > 0 else 0.0
        play_summaries[pid] = {
            "play_id": pid,
            "name": item["name"],
            "days": item["days"],
            "hits": item["hits"],
            "hit_rate": round(item["hits"] / item["days"], 4) if item["days"] else 0.0,
            "theoretical_hit_prob": item["theoretical_hit_prob"],
            "total_cost_rmb": cost,
            "total_payout_rmb": payout,
            "net_rmb": net,
            "roi": round(roi, 4),
            "random_expected_net_rmb": rand_exp_net,
            "random_expected_roi": rand_exp_roi,
            "random_sim_hits": item["random_sim_hits_total"],
        }

    suggestions = _diagnose_tuning_suggestions(lottery, play_summaries, params, eval_days)
    recent_daily = list(reversed(daily_records))[:max_daily_rows]

    return {
        "lottery": lottery,
        "eval_days": eval_days,
        "issue_range": (
            f"{daily_records[0]['issue']} ~ {daily_records[-1]['issue']}"
            if daily_records else "-"
        ),
        "play_summaries": play_summaries,
        "equity_curve": equity_curve,
        "daily_records": recent_daily,
        "daily_records_truncated": len(daily_records) > max_daily_rows,
        "tuning_suggestions": suggestions,
    }
