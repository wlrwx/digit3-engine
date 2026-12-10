"""排列3 / 福彩3D 五大玩法（直选、和值、胆拖、组三、组六）预测生成与推荐号码输出模块。

核心数学声明：
- 每期开奖均为独立随机事件，任何历史频率或遗漏加权都无法保证提高长期数学期望。
- 本模块采用“均匀先验强收缩（prior_shrinkage）+ 结构化组合缩水”的方式输出可审计、可回测的候选号，
  所有参数均显式暴露，供滚动回测（walk-forward）检验与调优。
"""

from dataclasses import asdict, dataclass
from itertools import combinations
from typing import Dict, List, Tuple

from engine.prediction.morphology import (
    ALL_COMBOS,
    combo_group_type,
    combo_span,
    combo_sum,
    filter_combos,
)
from engine.sources.draw_loader import DrawRecord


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
        # 该和值的组合密度作为理论先验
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

    # 2. 和值（Sum / 包点）：选主走廊得分最高的 1 个核心和值点，输出组选包点（精简）与直选包点信息
    sum_scores = _score_sums(history, params)
    best_sum = max(sum_scores.keys(), key=lambda s: (sum_scores[s], -abs(s - 14)))
    sum_zu6, sum_zu3 = _unique_group_combos_for_sum(best_sum)
    sum_zhixuan_cnt = sum(1 for c in ALL_COMBOS if combo_sum(c) == best_sum)
    # 预算内精简：组选和值包点通常约 12-15 注（24-30元），此处同时给出精选前 10 注组六包点（20元）
    hezhi_group_all = sum_zu6 + sum_zu3
    hezhi_budget_picks = sorted(
        sum_zu6,
        key=lambda code: (
            -sum(overall_weights[int(ch)] for ch in code),
            code,
        ),
    )[:10]
    hezhi_cost = len(hezhi_budget_picks) * 2

    # 3. 胆拖（Dan-Tuo）：排列3用不定位 2胆全拖组六（8注/16元）；福彩3D同步提供定位胆拖参考
    dan_codes = sorted(ranked_digits[: params.dantuo_dan_count])
    tuo_codes = sorted([d for d in range(10) if d not in dan_codes])
    dantuo_combos = [
        "".join(str(x) for x in sorted(dan_codes + [t]))
        for t in tuo_codes
    ]
    dantuo_cost = len(dantuo_combos) * 2
    # 福彩3D定位胆拖参考：百位取最高分 1 胆，十位/个位各取前 3 拖（3×3=9注/18元）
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
    # 去重后排序
    seen_z3 = set()
    zu3_unique = []
    for sc, code in sorted(zu3_candidates, key=lambda x: (-x[0], x[1])):
        if code not in seen_z3:
            seen_z3.add(code)
            zu3_unique.append(code)
    zu3_picks = zu3_unique[: params.zu3_picks]
    zu3_cost = len(zu3_picks) * 2

    # 5. 组六（Group 6）：5码组六复式（10选5半包），C(5,3)=10注=20元，严格落在预算上限内
    zu6_base_digits = sorted(ranked_digits[: params.zu6_code_count])
    zu6_picks = ["".join(str(x) for x in comb) for comb in combinations(zu6_base_digits, 3)]
    zu6_cost = len(zu6_picks) * 2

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
            "name": f"和值（主走廊包点 {best_sum}）",
            "mode": "组六精选包点（同步附直选全包参考）",
            "target_sum": best_sum,
            "numbers": hezhi_budget_picks,
            "all_group_count": len(hezhi_group_all),
            "all_zhixuan_count": sum_zhixuan_cnt,
            "tickets_count": len(hezhi_budget_picks),
            "cost_rmb": hezhi_cost,
            "single_hit_prize_rmb": 173,
            "theoretical_hit_prob": round((len(hezhi_budget_picks) * 6) / 1000.0, 4),
            "within_budget": hezhi_cost <= params.budget_cap_rmb,
            "rationale": f"和值 {best_sum} 位于主走廊密集区（直选共 {sum_zhixuan_cnt} 注 / 组选共 {len(hezhi_group_all)} 注），截取权重靠前的 {len(hezhi_budget_picks)} 注组六控制单期成本。",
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

    return {
        "lottery": lottery,
        "target_issue": target_issue,
        "history_issues_used": len(history),
        "params": asdict(params),
        "digit_ranking": [
            {"digit": d, "weight": overall_weights[d]} for d in ranked_digits
        ],
        "position_top3": {
            "百位": sorted(range(10), key=lambda d: (-pos_weights[0][d], d))[:3],
            "十位": sorted(range(10), key=lambda d: (-pos_weights[1][d], d))[:3],
            "个位": sorted(range(10), key=lambda d: (-pos_weights[2][d], d))[:3],
        },
        "plays": plays,
    }
