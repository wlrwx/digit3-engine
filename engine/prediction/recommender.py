"""排列3 / 福彩3D 五大玩法（直选、和值、胆拖、组三、组六）预测生成与推荐号码输出模块。

核心数学声明：
- 每期开奖均为独立随机事件，任何历史频率或遗漏加权都无法保证提高长期数学期望。
- 本模块采用“均匀先验强收缩（prior_shrinkage）+ 结构化组合缩水”的方式输出可审计、可回测的候选号，
  所有参数均显式暴露，供滚动回测（walk-forward）检验与调优。
"""

from dataclasses import asdict, dataclass
from itertools import combinations
from typing import Dict, List, Optional, Tuple

from engine.prediction.morphology import (
    ALL_COMBOS,
    combo_group_type,
    combo_sum,
    filter_combos,
)
from engine.sources.draw_loader import DrawRecord
from engine.strategy.exact_portfolio import (
    enumerate_guess_1d_pack,
    enumerate_hezhi_pack,
    evaluate_pmf,
)
from engine.strategy.rtp_table import best_hezhi_sum_in_corridor


@dataclass(frozen=True)
class RecommenderParams:
    recent_window: int = 30
    prior_shrinkage: float = 0.75  # 向均匀先验 0.10 的收缩比例，防止对短期噪声过拟合
    reversion_weight: float = 0.35  # 遗漏偏离调节权重（0=纯频次，1=偏重长遗漏）
    sum_min: int = 12
    sum_max: int = 16
    span_min: int = 3
    span_max: int = 7
    zhixuan_picks: int = 5  # 5注直选 = 10元
    zu3_picks: int = 5  # 5注组三 = 10元
    zu6_code_count: int = 5  # 5码组六复式 = 10注 = 20元
    dantuo_dan_count: int = 2  # 2胆全拖（组六）= 8注 = 16元
    budget_cap_rmb: int = 20


def _score_digits_by_position(
    history: List[DrawRecord],
    params: RecommenderParams,
) -> Tuple[List[List[float]], List[float]]:
    """仅基于 history 计算每位 0-9 的收缩后参考权重，以及全局不定位 0-9 综合权重。"""
    recent = history[-params.recent_window:] if len(history) > params.recent_window else history
    n_recent = len(recent)
    pos_weights: List[List[float]] = []

    for pos in range(3):
        raw_scores = []
        for d in range(10):
            freq_rate = (
                sum(1 for r in recent if r.digits[pos] == d) / n_recent
                if n_recent > 0 else 0.1
            )
            miss = 0
            for r in reversed(history):
                if r.digits[pos] == d:
                    break
                miss += 1
            # 将遗漏偏离度温和映射到 [0.05, 0.15] 附近
            reversion_signal = 0.10 + min(miss - 9.0, 20.0) * 0.0025
            empirical = (1.0 - params.reversion_weight) * freq_rate + params.reversion_weight * reversion_signal
            shrunk = params.prior_shrinkage * 0.10 + (1.0 - params.prior_shrinkage) * empirical
            raw_scores.append(max(shrunk, 0.01))
        total = sum(raw_scores)
        pos_weights.append([round(x / total, 5) for x in raw_scores])

    overall = [round((pos_weights[0][d] + pos_weights[1][d] + pos_weights[2][d]) / 3.0, 5) for d in range(10)]
    return pos_weights, overall


def _score_sums(history: List[DrawRecord], params: RecommenderParams) -> Dict[int, float]:
    """计算主走廊和值（sum_min..sum_max）的收缩后参考分。"""
    recent = history[-params.recent_window:] if len(history) > params.recent_window else history
    n_recent = len(recent)
    scores: Dict[int, float] = {}
    for s in range(params.sum_min, params.sum_max + 1):
        combo_cnt = sum(1 for c in ALL_COMBOS if combo_sum(c) == s)
        prior = combo_cnt / 1000.0
        emp = sum(1 for r in recent if combo_sum(r.digits) == s) / n_recent if n_recent > 0 else prior
        scores[s] = round(params.prior_shrinkage * prior + (1.0 - params.prior_shrinkage) * emp, 5)
    return scores


def _unique_group_combos_for_sum(target_sum: int) -> Tuple[List[str], List[str]]:
    """返回指定和值下的所有去重后组六号码和组三号码（不含豹子）。"""
    zu6_set = set()
    zu3_set = set()
    for c in ALL_COMBOS:
        if combo_sum(c) != target_sum:
            continue
        gt = combo_group_type(c)
        key = "".join(str(x) for x in sorted(c))
        if gt == "组六":
            zu6_set.add(key)
        elif gt == "组三":
            zu3_set.add(key)
    return sorted(zu6_set), sorted(zu3_set)


def generate_recommendations(
    lottery: str,
    target_issue: str,
    history: List[DrawRecord],
    params: RecommenderParams = RecommenderParams(),
    fc3d_hezhi_prizes: Optional[Dict[str, int]] = None,
) -> Dict[str, object]:
    """基于 target_issue 之前的历史数据，输出五大玩法的具体推荐号码与预算核算。"""
    pos_weights, overall_weights = _score_digits_by_position(history, params)
    ranked_digits = sorted(range(10), key=lambda d: (-overall_weights[d], d))

    # 1. 直选（Direct）：主走廊和值 + 常规跨度 3-7 + 组六/组三缩水，按位置权重得分取 Top N
    zhixuan_pool = filter_combos(
        sum_min=params.sum_min,
        sum_max=params.sum_max,
        span_min=params.span_min,
        span_max=params.span_max,
        allowed_group_types=("组六", "组三"),
        exclude_tractor=True,
        exclude_all_same_road=True,
    )
    zhixuan_scored = sorted(
        zhixuan_pool,
        key=lambda c: (
            -(pos_weights[0][c[0]] * pos_weights[1][c[1]] * pos_weights[2][c[2]]),
            c,
        ),
    )
    zhixuan_picks = [f"{c[0]}{c[1]}{c[2]}" for c in zhixuan_scored[: params.zhixuan_picks]]
    zhixuan_cost = len(zhixuan_picks) * 2

    # 2. 和值（Sum / 组六精选包点 + 3D官方和数单注参考）
    sum_scores = _score_sums(history, params)
    best_sum = max(sum_scores.keys(), key=lambda s: (sum_scores[s], -abs(s - 14)))
    sum_zu6, sum_zu3 = _unique_group_combos_for_sum(best_sum)
    sum_zhixuan_cnt = sum(1 for c in ALL_COMBOS if combo_sum(c) == best_sum)
    hezhi_group_all = sum_zu6 + sum_zu3
    hezhi_budget_picks = sorted(
        sum_zu6,
        key=lambda code: (
            -sum(overall_weights[int(ch)] for ch in code),
            code,
        ),
    )[:10]
    hezhi_cost = len(hezhi_budget_picks) * 2

    fc3d_official_hezhi_ref = None
    if lottery == "fc3d" and fc3d_hezhi_prizes and str(best_sum) in fc3d_hezhi_prizes:
        # 官方和数单注的 14 档奖金并不等回报：走廊内 12/15 返奖率最高，13/14 次之。
        # 单注选哪一档与"预测"无关，只取返奖率最高者（并列时才看近期得分）；
        # 主推组六精选包点（hezhi 玩法本身）仍按原逻辑围绕 best_sum，账本口径不变。
        ref_sum = best_hezhi_sum_in_corridor(
            fc3d_hezhi_prizes, params.sum_min, params.sum_max, tie_break_scores=sum_scores
        )
        if ref_sum is None:
            ref_sum = best_sum
        ref_cnt = sum(1 for c in ALL_COMBOS if combo_sum(c) == ref_sum)
        official_prize = int(fc3d_hezhi_prizes[str(ref_sum)])
        official_prob = round(ref_cnt / 1000.0, 4)
        freq_prize = int(fc3d_hezhi_prizes[str(best_sum)])
        fc3d_official_hezhi_ref = {
            "target_sum": ref_sum,
            "selection_basis": "max_rtp_in_corridor",
            "ticket_cost_rmb": 2,
            "official_prize_rmb": official_prize,
            "theoretical_hit_prob": official_prob,
            "expected_return_rate": round((official_prob * official_prize) / 2.0, 4),
            "frequency_pick_sum": best_sum,
            "frequency_pick_return_rate": round((sum_zhixuan_cnt / 1000.0 * freq_prize) / 2.0, 4),
        }

    # 3. 胆拖（Dan-Tuo）：排列3用不定位 2胆全拖组六（8注/16元）；福彩3D同步提供定位胆拖参考
    dan_codes = sorted(ranked_digits[: params.dantuo_dan_count])
    tuo_codes = sorted([d for d in range(10) if d not in dan_codes])
    dantuo_combos = [
        "".join(str(x) for x in sorted(dan_codes + [t]))
        for t in tuo_codes
    ]
    dantuo_cost = len(dantuo_combos) * 2
    pos0_dan = max(range(10), key=lambda d: pos_weights[0][d])
    pos1_tuo = sorted(range(10), key=lambda d: (-pos_weights[1][d], d))[:3]
    pos2_tuo = sorted(range(10), key=lambda d: (-pos_weights[2][d], d))[:3]
    fc3d_dingwei_combos = [f"{pos0_dan}{b}{c}" for b in pos1_tuo for c in pos2_tuo]

    # 4. 组三（Group 3）：从前 4 个高权重数字构造对子组合，按综合分与和值主走廊过滤后取 5 注（10元）
    top4 = ranked_digits[:4]
    zu3_candidates = []
    for dup in top4:
        for single in ranked_digits[:7]:
            if single == dup:
                continue
            code = "".join(str(x) for x in sorted([dup, dup, single]))
            s = dup * 2 + single
            sp = abs(dup - single)
            in_corridor = 1 if (params.sum_min <= s <= params.sum_max and params.span_min <= sp <= params.span_max) else 0
            score = overall_weights[dup] * 2 + overall_weights[single] + in_corridor * 0.02
            zu3_candidates.append((score, code))
    seen_z3 = set()
    zu3_unique = []
    for _score, code in sorted(zu3_candidates, key=lambda x: (-x[0], x[1])):
        if code not in seen_z3:
            seen_z3.add(code)
            zu3_unique.append(code)
    zu3_picks = zu3_unique[: params.zu3_picks]
    zu3_cost = len(zu3_picks) * 2

    # 5. 组六（Group 6）：5码组六复式（10选5半包），C(5,3)=10注=20元，严格落在预算上限内
    zu6_base_digits = sorted(ranked_digits[: params.zu6_code_count])
    zu6_picks = ["".join(str(x) for x in comb) for comb in combinations(zu6_base_digits, 3)]
    zu6_cost = len(zu6_picks) * 2

    # 6. 结构性优势方案（高 RTP / 高命中 / 轻仓降损，兼容原有 5 玩法）
    structural_plays: Dict[str, dict] = {}
    if lottery == "fc3d":
        hz_map = fc3d_hezhi_prizes or {
            "12": 15, "13": 14, "14": 14, "15": 15,
        }
        hz_opt = enumerate_hezhi_pack((12, 15), hz_map, name="3D 官方和数 12+15（最低亏损率）", pack_id="fc3d_hezhi_opt")
        hz_quad = enumerate_hezhi_pack((12, 13, 14, 15), hz_map, name="3D 官方和数 12–15（四点主走廊）", pack_id="fc3d_hezhi_quad")
        g1d3_digits = sorted(ranked_digits[:3])
        g1d1_digits = [ranked_digits[0]]
        g1d3 = enumerate_guess_1d_pack(3, {}, digits=g1d3_digits)
        g1d1 = enumerate_guess_1d_pack(1, {}, digits=g1d1_digits)

        structural_plays = {
            "fc3d_hezhi_opt": {
                "play_id": "fc3d_hezhi_opt",
                "name": "3D 官方和数 12+15（最低亏损率）",
                "mode": "官方和数单注双点",
                "target_sums": [12, 15],
                "numbers": ["和12", "和15"],
                "tickets_count": 2,
                "cost_rmb": 4,
                "theoretical_hit_prob": hz_opt["hit_prob"],
                "theoretical_profit_prob": hz_opt["profit_prob"],
                "expected_return_rate": hz_opt["rtp"],
                "exact_sigma_rmb": hz_opt["exact_sigma_rmb"],
                "payout_pmf": hz_opt["payout_pmf"],
                "within_budget": 4 <= params.budget_cap_rmb,
                "rationale": "全盘最低亏损率组合（RTP 54.75%，亏损率 45.25%），14.6% 概率中 15 元且命中即盈利。",
            },
            "fc3d_hezhi_quad": {
                "play_id": "fc3d_hezhi_quad",
                "name": "3D 官方和数 12–15（四点均衡）",
                "mode": "官方和数单注四点",
                "target_sums": [12, 13, 14, 15],
                "numbers": ["和12", "和13", "和14", "和15"],
                "tickets_count": 4,
                "cost_rmb": 8,
                "theoretical_hit_prob": hz_quad["hit_prob"],
                "theoretical_profit_prob": hz_quad["profit_prob"],
                "expected_return_rate": hz_quad["rtp"],
                "exact_sigma_rmb": hz_quad["exact_sigma_rmb"],
                "payout_pmf": hz_quad["payout_pmf"],
                "within_budget": 8 <= params.budget_cap_rmb,
                "rationale": "覆盖和值密集中心 12–15（8 元），29.6% 命中且命中即净赚 6–7 元，精确 RTP 53.63%。",
            },
            "fc3d_guess1d_3": {
                "play_id": "fc3d_guess1d_3",
                "name": "3D 猜1D 3码覆盖（高命中）",
                "mode": "猜1D 3码覆盖",
                "digits": g1d3_digits,
                "numbers": [f"猜1D:{d}" for d in g1d3_digits],
                "tickets_count": 3,
                "cost_rmb": 6,
                "theoretical_hit_prob": g1d3["hit_prob"],
                "theoretical_profit_prob": g1d3["profit_prob"],
                "expected_return_rate": g1d3["rtp"],
                "exact_sigma_rmb": g1d3["exact_sigma_rmb"],
                "payout_pmf": g1d3["payout_pmf"],
                "within_budget": 6 <= params.budget_cap_rmb,
                "rationale": f"选取参考码 {g1d3_digits} 各投 1 注猜1D（6 元），65.7% 期数有返奖，精确 RTP 52.0%（全国规则已核实，实际开通以本省为准）。",
            },
            "fc3d_guess1d_1": {
                "play_id": "fc3d_guess1d_1",
                "name": "3D 猜1D 单码轻仓（2元）",
                "mode": "猜1D 单码",
                "digits": g1d1_digits,
                "numbers": [f"猜1D:{g1d1_digits[0]}"],
                "tickets_count": 1,
                "cost_rmb": 2,
                "theoretical_hit_prob": g1d1["hit_prob"],
                "theoretical_profit_prob": g1d1["profit_prob"],
                "expected_return_rate": g1d1["rtp"],
                "exact_sigma_rmb": g1d1["exact_sigma_rmb"],
                "payout_pmf": g1d1["payout_pmf"],
                "within_budget": 2 <= params.budget_cap_rmb,
                "rationale": f"单码 {g1d1_digits[0]} 猜1D（2 元），供高命中策略收尾使用（全国规则已核实，实际开通以本省为准）。",
            },
        }
    else:
        light_pool = filter_combos(
            sum_min=params.sum_min,
            sum_max=params.sum_max,
            span_min=params.span_min,
            span_max=params.span_max,
            allowed_group_types=("组六",),
            exclude_tractor=True,
            exclude_all_same_road=True,
        )
        # 按组选去重并按综合权重排序，取前 3 注轻仓防守
        seen_light = {}
        for c in light_pool:
            key = "".join(str(x) for x in sorted(c))
            sc = pos_weights[0][c[0]] * pos_weights[1][c[1]] * pos_weights[2][c[2]]
            seen_light[key] = seen_light.get(key, 0.0) + sc
        sorted_light = [k for k, _ in sorted(seen_light.items(), key=lambda kv: (-kv[1], kv[0]))]
        light_picks = sorted_light[:3]
        quad_picks = sorted_light[:4]
        light_prob = len(light_picks) * 6 / 1000.0
        light_pmf = [
            {"payout": 0, "prob": round(1.0 - light_prob, 9), "tier": None},
            {"payout": 173, "prob": round(light_prob, 9), "tier": "zu6"},
        ]
        light_metrics = evaluate_pmf(light_pmf, len(light_picks) * 2)
        quad_prob = len(quad_picks) * 6 / 1000.0
        quad_pmf = [
            {"payout": 0, "prob": round(1.0 - quad_prob, 9), "tier": None},
            {"payout": 173, "prob": round(quad_prob, 9), "tier": "zu6"},
        ]
        quad_metrics = evaluate_pmf(quad_pmf, len(quad_picks) * 2)
        structural_plays = {
            "pl3_zu6_light": {
                "play_id": "pl3_zu6_light",
                "name": "排列3 轻仓组六精选（3注）",
                "mode": "组六3注轻仓防守",
                "numbers": light_picks,
                "tickets_count": len(light_picks),
                "cost_rmb": len(light_picks) * 2,
                "theoretical_hit_prob": light_metrics["hit_prob"],
                "theoretical_profit_prob": light_metrics["profit_prob"],
                "expected_return_rate": light_metrics["rtp"],
                "exact_sigma_rmb": light_metrics["exact_sigma_rmb"],
                "payout_pmf": light_pmf,
                "within_budget": len(light_picks) * 2 <= params.budget_cap_rmb,
                "rationale": "将单期绝对期望亏损从 9.62 元压低至 2.89 元，用于收尾与防守。",
            },
            "pl3_zu6_quad": {
                "play_id": "pl3_zu6_quad",
                "name": "排列3 轻仓组六精选（4注）",
                "mode": "组六4注均衡轻仓",
                "numbers": quad_picks,
                "tickets_count": len(quad_picks),
                "cost_rmb": len(quad_picks) * 2,
                "theoretical_hit_prob": quad_metrics["hit_prob"],
                "theoretical_profit_prob": quad_metrics["profit_prob"],
                "expected_return_rate": quad_metrics["rtp"],
                "exact_sigma_rmb": quad_metrics["exact_sigma_rmb"],
                "payout_pmf": quad_pmf,
                "within_budget": len(quad_picks) * 2 <= params.budget_cap_rmb,
                "rationale": "4注（8元）轻仓覆盖主走廊组六，期望亏损 3.85 元，显著低于满仓 20 元。",
            },
        }

    plays = {
        "zhixuan": {
            "play_id": "zhixuan",
            "name": "直选（定位精选）",
            "mode": "直选单式",
            "numbers": zhixuan_picks,
            "tickets_count": len(zhixuan_picks),
            "cost_rmb": zhixuan_cost,
            "single_hit_prize_rmb": 1040,
            "theoretical_hit_prob": round(len(zhixuan_picks) / 1000.0, 4),
            "within_budget": zhixuan_cost <= params.budget_cap_rmb,
            "rationale": f"主走廊和值({params.sum_min}-{params.sum_max}) + 跨度({params.span_min}-{params.span_max}) + 排顺子/全同路，按位置收缩权重取前 {len(zhixuan_picks)} 注。",
        },
        "hezhi": {
            "play_id": "hezhi",
            "name": f"和值（主走廊 {best_sum} 组六精选）",
            "mode": "组六精选包点（非全包和值，3D另附官方和数单注口径）",
            "target_sum": best_sum,
            "numbers": hezhi_budget_picks,
            "all_zu6_count": len(sum_zu6),
            "all_group_count": len(hezhi_group_all),
            "all_zhixuan_count": sum_zhixuan_cnt,
            "tickets_count": len(hezhi_budget_picks),
            "cost_rmb": hezhi_cost,
            "single_hit_prize_rmb": 173,
            "theoretical_hit_prob": round((len(hezhi_budget_picks) * 6) / 1000.0, 4),
            "within_budget": hezhi_cost <= params.budget_cap_rmb,
            "fc3d_official_hezhi_ref": fc3d_official_hezhi_ref,
            "rationale": (
                f"和值 {best_sum} 全量含直选 {sum_zhixuan_cnt} 注 / 组选 {len(hezhi_group_all)} 注（组六 {len(sum_zu6)} 注），"
                f"为严控 ≤ {params.budget_cap_rmb} 元预算仅截取权重靠前的 {len(hezhi_budget_picks)} 注组六单式（不含该和值下其余组六/组三）。"
            ),
        },
        "dantuo": {
            "play_id": "dantuo",
            "name": "胆拖（不定位2胆全拖组六）" if lottery == "pl3" else "胆拖（2胆全拖 + 3D定位胆拖）",
            "mode": "不定位2胆全拖（组六）",
            "dan_codes": dan_codes,
            "tuo_codes": tuo_codes,
            "numbers": dantuo_combos,
            "tickets_count": len(dantuo_combos),
            "cost_rmb": dantuo_cost,
            "single_hit_prize_rmb": 173,
            "theoretical_hit_prob": round((len(dantuo_combos) * 6) / 1000.0, 4),
            "within_budget": dantuo_cost <= params.budget_cap_rmb,
            "fc3d_dingwei_ref": (
                {
                    "bai_dan": pos0_dan,
                    "shi_tuo": pos1_tuo,
                    "ge_tuo": pos2_tuo,
                    "numbers": fc3d_dingwei_combos,
                    "tickets_count": len(fc3d_dingwei_combos),
                    "cost_rmb": len(fc3d_dingwei_combos) * 2,
                }
                if lottery == "fc3d" else None
            ),
            "rationale": f"不定位双胆 {dan_codes} 拖其余 8 码展开 {len(dantuo_combos)} 注组六，单期 {dantuo_cost} 元；开奖组六同时含双胆即中。",
        },
        "zu3": {
            "play_id": "zu3",
            "name": "组三（对子精选）",
            "mode": "组三单式精选",
            "numbers": zu3_picks,
            "tickets_count": len(zu3_picks),
            "cost_rmb": zu3_cost,
            "single_hit_prize_rmb": 346,
            "theoretical_hit_prob": round((len(zu3_picks) * 3) / 1000.0, 4),
            "within_budget": zu3_cost <= params.budget_cap_rmb,
            "rationale": f"基于综合权重前4码 {top4} 构造对子，优先保留主走廊和值区间，严控 {len(zu3_picks)} 注（组三理论出现率仅 27%，切忌重仓）。",
        },
        "zu6": {
            "play_id": "zu6",
            "name": "组六（10选5半包复式）",
            "mode": "5码组六复式",
            "base_digits": zu6_base_digits,
            "numbers": zu6_picks,
            "tickets_count": len(zu6_picks),
            "cost_rmb": zu6_cost,
            "single_hit_prize_rmb": 173,
            "theoretical_hit_prob": round((len(zu6_picks) * 6) / 1000.0, 4),
            "within_budget": zu6_cost <= params.budget_cap_rmb,
            "rationale": f"选取综合分前5码 {zu6_base_digits} 构成 5 码组六复式（10注/20元），覆盖 6% 全组合空间，体验较均衡。",
        },
    }

    total_all_cost = sum(int(p["cost_rmb"]) for p in plays.values())
    return {
        "lottery": lottery,
        "target_issue": target_issue,
        "history_issues_used": len(history),
        "params": asdict(params),
        "total_all_plays_cost_rmb": total_all_cost,
        "budget_allocation_note": (
            f"每项玩法各自独立控制在 {params.budget_cap_rmb} 元预算上限内，仅建议择一参考；"
            f"五项叠加总成本 {total_all_cost} 元，切勿多玩法同时满配叠加。"
        ),
        "digit_ranking": [
            {"digit": d, "weight": overall_weights[d]} for d in ranked_digits
        ],
        "position_weights": {
            "百位": pos_weights[0],
            "十位": pos_weights[1],
            "个位": pos_weights[2],
        },
        "position_top3": {
            "百位": sorted(range(10), key=lambda d: (-pos_weights[0][d], d))[:3],
            "十位": sorted(range(10), key=lambda d: (-pos_weights[1][d], d))[:3],
            "个位": sorted(range(10), key=lambda d: (-pos_weights[2][d], d))[:3],
        },
        "plays": plays,
        "structural_plays": structural_plays,
    }
