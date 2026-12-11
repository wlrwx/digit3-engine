"""多期逐日滚动回测（Walk-Forward）与统计诊断模块。

严格遵循无未来函数（Zero Look-Ahead）：
对验证区间内的每一期 t，仅使用 draws[:t] 生成五大玩法推荐号码，
再与第 t 期实际开奖号比对结算。

随机对照口径（v0.5 起变更）：
- 不再输出"单次随机抽签"的命中数与单路径盈亏——单条随机路径的噪声与模型曲线同量级，
  直接并排展示会把噪声读成"跑赢/跑输随机"。
- 改为输出**精确随机区间**：把每期命中视为独立伯努利（概率取该期理论覆盖率），
  用泊松二项卷积得到累计净盈亏的精确分布，取 5% / 95% 分位作为随机区间。
- 命中率同步给出 Clopper-Pearson 精确 95% 置信区间。
结论字段 `within_random_band` 才是判断"是否与随机无异"的依据。
"""

from typing import Dict, List, Optional, Tuple

from engine.backtest.statistics import (
    clopper_pearson_ci,
    distribution_quantile,
    two_sided_binomial_p,
)
from engine.prediction.morphology import combo_group_type, combo_span, combo_sum
from engine.prediction.recommender import RecommenderParams, generate_recommendations
from engine.sources.draw_loader import DrawRecord

PLAY_ORDER = ("zhixuan", "hezhi", "dantuo", "zu3", "zu6")

# 随机区间分位点（90% 区间）与图表主参考玩法
BAND_LOW_Q = 0.05
BAND_HIGH_Q = 0.95
PRIMARY_PLAY = "zu6"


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


def _band_from_distribution(pmf: List[float], prize: int, cum_cost: int) -> Tuple[float, float]:
    """由累计命中次数分布换算累计净盈亏的 5% / 95% 分位。"""
    lo_hits = distribution_quantile(pmf, BAND_LOW_Q)
    hi_hits = distribution_quantile(pmf, BAND_HIGH_Q)
    return (round(lo_hits * prize - cum_cost, 2), round(hi_hits * prize - cum_cost, 2))


def _diagnose_tuning_suggestions(
    lottery: str,
    play_summaries: Dict[str, dict],
    params: RecommenderParams,
    eval_days: int,
) -> List[dict]:
    """根据滚动回测实测表现，生成诚实、可操作的参数与策略调整建议。

    与旧版的区别：建议动作不再写死，而是由"模型累计盈亏是否落在随机区间内"决定。
    """
    suggestions: List[dict] = []

    total_net = sum(s["net_rmb"] for s in play_summaries.values())
    total_rand_net = sum(s["random_expected_net_rmb"] for s in play_summaries.values())
    outside = [
        s["name"] for s in play_summaries.values() if not s.get("within_random_band", True)
    ]
    min_p = min(
        (s.get("vs_random_p_value", 1.0) for s in play_summaries.values()),
        default=1.0,
    )

    if outside:
        action = "先排查数据与实现错误（未来函数 / 口径不一致 / 成本记错），不要调参"
        reason_tail = (
            f"有 {len(outside)} 个玩法（{'、'.join(outside)}）的累计盈亏落在随机 5%~95% 区间之外，"
            f"最小精确 p 值 {min_p}。在独立样本外复现之前，这只能视为实现问题或多重比较噪声。"
        )
    else:
        action = "保持 ≥ 0.75 或进一步提高至 0.85–0.95"
        reason_tail = (
            f"五大玩法累计净盈亏全部落在同等注数随机区间内（最小精确 p 值 {min_p}），"
            "样本外未出现稳定超额收益；调低收缩比例只会放大短期噪声过拟合。"
        )

    suggestions.append({
        "area": "先验收缩比例 (prior_shrinkage)",
        "current_value": f"{params.prior_shrinkage}",
        "recommended_action": action,
        "reason": (
            f"在最近 {eval_days} 期逐日实测中，五大玩法合计净盈亏 {total_net:+.1f} 元，"
            f"同等注数随机理论期望为 {total_rand_net:+.1f} 元。{reason_tail}"
        ),
    })

    zx = play_summaries["zhixuan"]
    z3 = play_summaries["zu3"]
    suggestions.append({
        "area": "直选与组三注数配额 (zhixuan_picks / zu3_picks)",
        "current_value": f"直选 {params.zhixuan_picks} 注 / 组三 {params.zu3_picks} 注",
        "recommended_action": "直选保持 ≤ 5 注；组三改为“仅观察形态，不每期固定跟投”",
        "reason": (
            f"直选 {eval_days} 期命中 {zx['hits']} 次（理论单期 {zx['theoretical_hit_prob']*100:.1f}%，"
            f"95% 置信区间 {zx['hit_rate_ci95'][0]*100:.1f}%~{zx['hit_rate_ci95'][1]*100:.1f}%），"
            f"组三命中 {z3['hits']} 次（理论单期 {z3['theoretical_hit_prob']*100:.1f}%）。"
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
            "reason": (
                "EXP-01 因官方与辅源均不提供试机号字段而处于 BLOCKED_NO_DATA_SOURCE，"
                "在接入真实试机号数据源前不存在任何可加权依据；定位胆拖仍需严守预算锁。"
            ),
        })
    else:
        suggestions.append({
            "area": "排列3 滑动窗口长度 (recent_window)",
            "current_value": f"{params.recent_window} 期",
            "recommended_action": "待接入 1,000+ 期真实官方历史后，对 30/60/100 期窗口做配对回放再定夺",
            "reason": "短期样本方差极大，不足以作为调参依据；遵循冻结判据原则，仅在 ≥ 200 期样本外显著改善时才修改窗口参数。",
        })

    return suggestions


def _convolve_once(dist: List[float], p: float) -> List[float]:
    """在既有命中次数分布上再叠加一次成功概率为 p 的伯努利试验。"""
    p = min(max(float(p), 0.0), 1.0)
    nxt = [0.0] * (len(dist) + 1)
    for k, pk in enumerate(dist):
        if pk == 0.0:
            continue
        nxt[k] += pk * (1.0 - p)
        nxt[k + 1] += pk * p
    return nxt


def run_walk_forward_backtest(
    lottery: str,
    draws: List[DrawRecord],
    eval_days: int = 10,
    params: RecommenderParams = RecommenderParams(),
    fc3d_hezhi_prizes: Optional[Dict[str, int]] = None,
    max_daily_rows: int = 30,
) -> Dict[str, object]:
    """对最近 eval_days 期执行严格无未来函数的逐日滚动回测、精确随机区间与统计诊断。"""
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
            "prize_rmb": 0,
            "random_expected_payout_rmb": 0.0,
            "cum_net": 0.0,
            "cum_rand_exp_net": 0.0,
            # 随机区间：逐期卷积维护累计命中次数分布
            "hit_dist": [1.0],
            "final_band": (0.0, 0.0),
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

        day_plays = {}
        point_cum_net = {}
        point_cum_rand = {}
        point_band = {}
        for pid in PLAY_ORDER:
            pobj = forecast["plays"][pid]
            hit = _check_play_hit(pid, pobj, actual)
            cost = int(pobj["cost_rmb"])
            prize = int(pobj["single_hit_prize_rmb"])
            payout = prize if hit else 0
            prob = float(pobj["theoretical_hit_prob"])

            day_net = payout - cost
            day_rand_exp = prob * prize - cost

            item = agg[pid]
            item["name"] = pobj["name"]
            item["days"] += 1
            item["hits"] += int(hit)
            item["total_cost_rmb"] += cost
            item["total_payout_rmb"] += payout
            item["theoretical_hit_prob"] = prob
            item["prize_rmb"] = prize
            item["random_expected_payout_rmb"] += prob * prize
            item["cum_net"] += day_net
            item["cum_rand_exp_net"] += day_rand_exp
            # 用当期理论覆盖率推进随机玩家的累计命中分布（泊松二项卷积）
            item["hit_dist"] = _convolve_once(item["hit_dist"], prob)
            item["final_band"] = _band_from_distribution(
                item["hit_dist"], prize, item["total_cost_rmb"]
            )

            point_cum_net[pid] = round(item["cum_net"], 2)
            point_cum_rand[pid] = round(item["cum_rand_exp_net"], 2)
            if pid == PRIMARY_PLAY:
                point_band = {
                    "low": item["final_band"][0],
                    "high": item["final_band"][1],
                }

            day_plays[pid] = {
                "name": pobj["name"],
                "recommended_preview": pobj["numbers"][:5],
                "tickets_count": pobj["tickets_count"],
                "cost_rmb": cost,
                "hit": hit,
                "payout_rmb": payout,
                "net_rmb": day_net,
            }

        equity_curve.append({
            "issue": actual.issue,
            "draw_date": actual.draw_date,
            "cum_net": point_cum_net,
            "cum_random_expected": point_cum_rand,
            "cum_random_band": point_band,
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
        days = item["days"]
        hits = item["hits"]
        ci_lo, ci_hi = clopper_pearson_ci(hits, days) if days > 0 else (0.0, 1.0)
        band_lo, band_hi = item["final_band"]
        # 用"命中次数"做精确二项检验（各期理论概率相同），等价于与随机基线的显著性检验
        vs_random_p = two_sided_binomial_p(hits, days, item["theoretical_hit_prob"]) if days > 0 else 1.0

        play_summaries[pid] = {
            "play_id": pid,
            "name": item["name"],
            "days": days,
            "hits": hits,
            "hit_rate": round(hits / days, 4) if days else 0.0,
            "hit_rate_ci95": [ci_lo, ci_hi],
            "theoretical_hit_prob": item["theoretical_hit_prob"],
            "vs_random_p_value": vs_random_p,
            "total_cost_rmb": cost,
            "total_payout_rmb": payout,
            "net_rmb": net,
            "roi": round(roi, 4),
            "random_expected_net_rmb": rand_exp_net,
            "random_expected_roi": rand_exp_roi,
            "random_band_net_rmb": [band_lo, band_hi],
            "within_random_band": band_lo <= net <= band_hi,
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
        "band_quantiles": [BAND_LOW_Q, BAND_HIGH_Q],
        "primary_play": PRIMARY_PLAY,
        "play_summaries": play_summaries,
        "equity_curve": equity_curve,
        "daily_records": recent_daily,
        "daily_records_truncated": len(daily_records) > max_daily_rows,
        "tuning_suggestions": suggestions,
    }
