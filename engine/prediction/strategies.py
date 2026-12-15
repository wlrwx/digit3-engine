"""可插拔多策略统一协议与内置 6 套策略实现（Zero Look-Ahead）。

内置策略：
1. uniform_zu6_baseline : 确定性无偏均匀基准（5码组六，10注/20元）
2. model_zu6_s75        : 原默认模型（prior_shrinkage=0.75，5码组六 10注/20元）
3. model_zu6_s90        : 强收缩保守模型（prior_shrinkage=0.90，5码组六 10注/20元）
4. structural_min_loss  : 结构最低亏损策略（FC3D 和数 12+15 4元 / PL3 轻仓3注6元 + 派奖自动切换）
5. structural_high_hit  : 高命中稳健策略（FC3D 猜1D 3码6元→降档1码2元 / PL3 组六10注→降档3注）
6. active_risk_paced    : 主动风控节奏策略（正常/降档/熔断休战冷却/跨月恢复/派奖升档）
"""

import hashlib
from dataclasses import dataclass, replace
from itertools import combinations
from typing import Dict, List, Optional, Tuple

from engine.prediction.morphology import combo_group_type, combo_sum, filter_combos
from engine.prediction.recommender import RecommenderParams, _score_digits_by_position
from engine.sources.draw_loader import DrawRecord
from engine.strategy.budget_guard import DEFAULT_ACTIVE_RISK
from engine.strategy.exact_portfolio import (
    enumerate_guess_1d_pack,
    enumerate_hezhi_pack,
    evaluate_pmf,
)
from engine.strategy.prizes import effective_prize, promo_uplift_for_draw
from engine.strategy.rtp_table import build_rtp_table

ALL_STRATEGY_IDS = (
    "uniform_zu6_baseline",
    "model_zu6_s75",
    "model_zu6_s90",
    "structural_min_loss",
    "structural_high_hit",
    "active_risk_paced",
)

STRATEGY_META: Dict[str, dict] = {
    "uniform_zu6_baseline": {"name": "均匀基线 (5码组六)", "color": "#94a3b8", "dashed": True},
    "model_zu6_s75": {"name": "默认模型 (收缩 0.75)", "color": "#4f8cff", "dashed": False},
    "model_zu6_s90": {"name": "强收缩模型 (收缩 0.90)", "color": "#38bdf8", "dashed": False},
    "structural_min_loss": {"name": "结构最低亏损 (Min-Loss)", "color": "#22c55e", "dashed": False},
    "structural_high_hit": {"name": "高命中覆盖 (High-Hit)", "color": "#f59e0b", "dashed": False},
    "active_risk_paced": {"name": "主动风控节奏 (Active-Risk)", "color": "#a855f7", "dashed": False},
}

# PL3 轻仓过滤池固定不变，模块加载时计算一次
_PL3_LIGHT_POOL = filter_combos(
    sum_min=12,
    sum_max=16,
    span_min=3,
    span_max=7,
    allowed_group_types=("组六",),
    exclude_tractor=True,
    exclude_all_same_road=True,
)


@dataclass(frozen=True)
class StrategyDecision:
    strategy_id: str
    play_kind: str  # "zu6" | "zhixuan" | "zu3" | "fc3d_hezhi_sums" | "fc3d_guess_1d" | "pause"
    tickets_count: int
    cost_rmb: int
    selection: dict
    payout_pmf: List[dict]
    theoretical_hit_prob: float
    theoretical_profit_prob: float
    theoretical_rtp: float
    action_mode: str  # "NORMAL" | "DOWNSHIFT" | "PAUSE" | "PROMO_BOOST"
    rationale: str


@dataclass
class StrategyRiskState:
    month: str = ""
    month_loss_rmb: int = 0
    consecutive_misses: int = 0
    cooldown_left: int = 0
    downshift_probe: bool = False


def _zu6_pmf(tickets: int, prize: int) -> List[dict]:
    p_hit = round((tickets * 6) / 1000.0, 9)
    return [
        {"payout": 0, "prob": round(1.0 - p_hit, 9), "tier": None},
        {"payout": prize, "prob": p_hit, "tier": "zu6"},
    ]


def _pick_top_zu6_numbers(pos_weights: List[List[float]], count: int = 3) -> List[str]:
    seen: Dict[str, float] = {}
    for c in _PL3_LIGHT_POOL:
        key = "".join(str(x) for x in sorted(c))
        sc = pos_weights[0][c[0]] * pos_weights[1][c[1]] * pos_weights[2][c[2]]
        seen[key] = seen.get(key, 0.0) + sc
    return [k for k, _ in sorted(seen.items(), key=lambda kv: (-kv[1], kv[0]))[:count]]


def _uniform_five_digits(lottery: str, target_issue: str) -> List[int]:
    digest = hashlib.sha256(f"{lottery}:{target_issue}".encode("utf-8")).digest()
    pool = list(range(10))
    for i in range(5):
        j = i + (digest[i] % (10 - i))
        pool[i], pool[j] = pool[j], pool[i]
    return sorted(pool[:5])


def _best_promo_decision(
    strategy_id: str,
    lottery: str,
    lottery_cfg: dict,
    overall_weights: List[float],
    pos_weights: List[List[float]],
    budget_cap: int,
    promo_uplift: dict,
) -> StrategyDecision:
    """派奖期在严守禁止倍投红线前提下，按加奖后精确 RTP 选择互不重叠单注覆盖。"""
    candidates: List[Tuple[float, StrategyDecision]] = []
    # 1. 组六 10 注
    zu6_prize = 173 + int(promo_uplift.get("zu6", 0))
    zu6_tickets = min(10, budget_cap // 2)
    ranked = sorted(range(10), key=lambda d: (-overall_weights[d], d))
    base5 = sorted(ranked[:5])
    zu6_nums = ["".join(str(x) for x in c) for c in combinations(base5, 3)][:zu6_tickets]
    zu6_pmf = _zu6_pmf(len(zu6_nums), zu6_prize)
    zu6_m = evaluate_pmf(zu6_pmf, len(zu6_nums) * 2)
    candidates.append((
        zu6_m["rtp"],
        StrategyDecision(
            strategy_id=strategy_id, play_kind="zu6", tickets_count=len(zu6_nums),
            cost_rmb=zu6_m["cost_rmb"], selection={"numbers": zu6_nums},
            payout_pmf=zu6_pmf, theoretical_hit_prob=zu6_m["hit_prob"],
            theoretical_profit_prob=zu6_m["profit_prob"], theoretical_rtp=zu6_m["rtp"],
            action_mode="PROMO_BOOST", rationale="派奖期组六互不重叠覆盖",
        ),
    ))

    # 2. FC3D 和数 12+15
    if lottery == "fc3d":
        hz = lottery_cfg.get("hezhi_prizes_rmb") or {"12": 15, "15": 15}
        hz_m = enumerate_hezhi_pack((12, 15), hz, uplift=promo_uplift)
        if hz_m["cost_rmb"] <= budget_cap:
            candidates.append((
                hz_m["rtp"],
                StrategyDecision(
                    strategy_id=strategy_id, play_kind="fc3d_hezhi_sums", tickets_count=2,
                    cost_rmb=hz_m["cost_rmb"], selection={"sums": [12, 15]},
                    payout_pmf=hz_m["payout_pmf"], theoretical_hit_prob=hz_m["hit_prob"],
                    theoretical_profit_prob=hz_m["profit_prob"], theoretical_rtp=hz_m["rtp"],
                    action_mode="PROMO_BOOST", rationale="派奖期 3D 和数 12+15 覆盖",
                ),
            ))

    candidates.sort(key=lambda x: (-x[0], -x[1].theoretical_hit_prob))
    return candidates[0][1]


def decide_strategy(
    strategy_id: str,
    lottery: str,
    lottery_cfg: dict,
    target_issue: str,
    history: List[DrawRecord],
    risk_state: StrategyRiskState,
    strategy_cfg: Optional[dict] = None,
    is_promo: bool = False,
    precomputed_scores: Optional[dict] = None,
) -> StrategyDecision:
    """严格仅基于 history (draws[:t]) 生成单期策略决策，严禁未来函数。"""
    if strategy_id not in ALL_STRATEGY_IDS:
        raise ValueError(f"未知策略: {strategy_id}")

    scfg = strategy_cfg or {}
    cap = int(scfg.get("single_issue_budget_cap_rmb", 20))
    stop_loss = int(scfg.get("monthly_stop_loss_rmb", 200))
    cb = int(scfg.get("max_consecutive_miss_circuit_breaker", 8))
    risk_cfg = {**DEFAULT_ACTIVE_RISK, **(scfg.get("active_risk") or {})}
    downshift_miss = int(risk_cfg["downshift_miss_threshold"])
    pause_on_cb = bool(risk_cfg["pause_on_circuit_breaker"])
    promo_auto = bool(risk_cfg["promo_auto_switch"])
    promo_cfg = scfg.get("bonus_promo") or {}
    uplift = promo_uplift_for_draw(promo_cfg, target_issue, is_promo)

    scores = precomputed_scores or {}
    if "s75" not in scores:
        scores["s75"] = _score_digits_by_position(history, RecommenderParams(prior_shrinkage=0.75))
    if "s90" not in scores:
        scores["s90"] = _score_digits_by_position(history, RecommenderParams(prior_shrinkage=0.90))

    pos75, ov75 = scores["s75"]
    _, ov90 = scores["s90"]
    ranked75 = sorted(range(10), key=lambda d: (-ov75[d], d))
    ranked90 = sorted(range(10), key=lambda d: (-ov90[d], d))
    hz_map = lottery_cfg.get("hezhi_prizes_rmb") or {"12": 15, "13": 14, "14": 14, "15": 15}
    prizes_map = lottery_cfg.get("prizes_rmb") or {}

    if strategy_id == "uniform_zu6_baseline":
        digits = _uniform_five_digits(lottery, target_issue)
        nums = ["".join(str(x) for x in c) for c in combinations(digits, 3)]
        pmf = _zu6_pmf(len(nums), 173 + int(uplift.get("zu6", 0)))
        m = evaluate_pmf(pmf, len(nums) * 2)
        return StrategyDecision(
            strategy_id, "zu6", len(nums), m["cost_rmb"], {"numbers": nums},
            pmf, m["hit_prob"], m["profit_prob"], m["rtp"], "NORMAL", "纯均匀随机 5 码组六基准",
        )

    if strategy_id in ("model_zu6_s75", "model_zu6_s90"):
        rk = ranked75 if strategy_id == "model_zu6_s75" else ranked90
        base5 = sorted(rk[:5])
        nums = ["".join(str(x) for x in c) for c in combinations(base5, 3)]
        pmf = _zu6_pmf(len(nums), 173 + int(uplift.get("zu6", 0)))
        m = evaluate_pmf(pmf, len(nums) * 2)
        return StrategyDecision(
            strategy_id, "zu6", len(nums), m["cost_rmb"], {"numbers": nums},
            pmf, m["hit_prob"], m["profit_prob"], m["rtp"], "NORMAL",
            f"收缩比 {0.75 if strategy_id == 'model_zu6_s75' else 0.90} 5码组六",
        )

    if strategy_id == "structural_min_loss":
        if is_promo and promo_auto and any(uplift.values()):
            return _best_promo_decision(strategy_id, lottery, lottery_cfg, ov75, pos75, cap, uplift)
        if lottery == "fc3d":
            m = enumerate_hezhi_pack((12, 15), hz_map, uplift=uplift)
            return StrategyDecision(
                strategy_id, "fc3d_hezhi_sums", 2, m["cost_rmb"], {"sums": [12, 15]},
                m["payout_pmf"], m["hit_prob"], m["profit_prob"], m["rtp"],
                "NORMAL", "3D 结构最低亏损率：官方和数 12+15（4元）",
            )
        nums = _pick_top_zu6_numbers(pos75, 3)
        pmf = _zu6_pmf(len(nums), 173 + int(uplift.get("zu6", 0)))
        m = evaluate_pmf(pmf, len(nums) * 2)
        return StrategyDecision(
            strategy_id, "zu6", len(nums), m["cost_rmb"], {"numbers": nums},
            pmf, m["hit_prob"], m["profit_prob"], m["rtp"],
            "NORMAL", "PL3 轻仓组六 3 注（6元）压低绝对失血",
        )

    if strategy_id == "structural_high_hit":
        is_down = risk_state.consecutive_misses >= downshift_miss
        mode = "DOWNSHIFT" if is_down else "NORMAL"
        if lottery == "fc3d":
            k = 1 if is_down else 3
            chosen = sorted(ranked75[:k])
            m = enumerate_guess_1d_pack(k, prizes_map, uplift=uplift, digits=chosen)
            return StrategyDecision(
                strategy_id, "fc3d_guess_1d", k, m["cost_rmb"], {"digits": chosen},
                m["payout_pmf"], m["hit_prob"], m["profit_prob"], m["rtp"],
                mode, f"3D 猜1D {k}码覆盖（{'连亏降档' if is_down else '高命中 65.7%'}）",
            )
        cnt = 3 if is_down else 10
        nums = _pick_top_zu6_numbers(pos75, 3) if is_down else [
            "".join(str(x) for x in c) for c in combinations(sorted(ranked75[:5]), 3)
        ]
        pmf = _zu6_pmf(len(nums), 173 + int(uplift.get("zu6", 0)))
        m = evaluate_pmf(pmf, len(nums) * 2)
        return StrategyDecision(
            strategy_id, "zu6", len(nums), m["cost_rmb"], {"numbers": nums},
            pmf, m["hit_prob"], m["profit_prob"], m["rtp"],
            mode, f"PL3 组六 {cnt}注覆盖",
        )

    # 6. active_risk_paced：完整主动风控状态机
    if (
        risk_state.cooldown_left > 0
        or risk_state.month_loss_rmb >= stop_loss
        or (risk_state.consecutive_misses >= cb and pause_on_cb)
    ):
        return StrategyDecision(
            strategy_id, "pause", 0, 0, {}, [{"payout": 0, "prob": 1.0, "tier": None}],
            0.0, 0.0, 0.0, "PAUSE", "触发月度止损或连黑熔断冷却，休战保护本金",
        )

    if is_promo and promo_auto and any(uplift.values()):
        return _best_promo_decision(strategy_id, lottery, lottery_cfg, ov75, pos75, cap, uplift)

    is_down = (
        risk_state.downshift_probe
        or risk_state.consecutive_misses >= downshift_miss
        or risk_state.month_loss_rmb >= int(stop_loss * 0.7)
    )
    if is_down:
        if lottery == "fc3d":
            m = enumerate_hezhi_pack((12, 15), hz_map, uplift=uplift)
            return StrategyDecision(
                strategy_id, "fc3d_hezhi_sums", 2, m["cost_rmb"], {"sums": [12, 15]},
                m["payout_pmf"], m["hit_prob"], m["profit_prob"], m["rtp"],
                "DOWNSHIFT", "主动降档：3D 切和数 12+15（4元）",
            )
        nums = _pick_top_zu6_numbers(pos75, 3)
        pmf = _zu6_pmf(len(nums), 173 + int(uplift.get("zu6", 0)))
        m = evaluate_pmf(pmf, len(nums) * 2)
        return StrategyDecision(
            strategy_id, "zu6", len(nums), m["cost_rmb"], {"numbers": nums},
            pmf, m["hit_prob"], m["profit_prob"], m["rtp"],
            "DOWNSHIFT", "主动降档：PL3 切轻仓组六 3 注（6元）",
        )

    # NORMAL
    if lottery == "fc3d":
        m = enumerate_hezhi_pack((12, 13, 14, 15), hz_map, uplift=uplift)
        return StrategyDecision(
            strategy_id, "fc3d_hezhi_sums", 4, m["cost_rmb"], {"sums": [12, 13, 14, 15]},
            m["payout_pmf"], m["hit_prob"], m["profit_prob"], m["rtp"],
            "NORMAL", "常规期：3D 官方和数 12–15 四点（8元）",
        )
    nums = ["".join(str(x) for x in c) for c in combinations(sorted(ranked75[:5]), 3)]
    pmf = _zu6_pmf(len(nums), 173 + int(uplift.get("zu6", 0)))
    m = evaluate_pmf(pmf, len(nums) * 2)
    return StrategyDecision(
        strategy_id, "zu6", len(nums), m["cost_rmb"], {"numbers": nums},
        pmf, m["hit_prob"], m["profit_prob"], m["rtp"],
        "NORMAL", "常规期：PL3 10选5 组六复式（20元）",
    )


def settle_decision(
    decision: StrategyDecision,
    actual: DrawRecord,
    lottery_cfg: dict,
    promo_cfg: Optional[dict] = None,
) -> Tuple[bool, int, int]:
    """按实际开奖号与派奖配置精确结算单期决策，返回 (hit, payout_rmb, net_rmb)。"""
    if decision.play_kind == "pause" or decision.cost_rmb == 0:
        return False, 0, 0

    uplift = promo_uplift_for_draw(promo_cfg, actual.issue, actual.is_promo)
    payout = 0
    if decision.play_kind == "zu6":
        sorted_code = "".join(str(x) for x in sorted(actual.digits))
        if combo_group_type(actual.digits) == "组六" and sorted_code in decision.selection.get("numbers", []):
            payout = effective_prize("zu6", 173, actual.is_promo, actual.issue, promo_cfg)
    elif decision.play_kind == "zu3":
        sorted_code = "".join(str(x) for x in sorted(actual.digits))
        if combo_group_type(actual.digits) == "组三" and sorted_code in decision.selection.get("numbers", []):
            payout = effective_prize("zu3", 346, actual.is_promo, actual.issue, promo_cfg)
    elif decision.play_kind == "zhixuan":
        if actual.code_str in decision.selection.get("numbers", []):
            payout = effective_prize("zhixuan", 1040, actual.is_promo, actual.issue, promo_cfg)
    elif decision.play_kind == "fc3d_hezhi_sums":
        actual_sum = combo_sum(actual.digits)
        if actual_sum in decision.selection.get("sums", []):
            hz_map = lottery_cfg.get("hezhi_prizes_rmb") or {"12": 15, "13": 14, "14": 14, "15": 15}
            base = int(hz_map.get(str(actual_sum), 0))
            tier = "hezhi_12_15" if actual_sum in (12, 15) else ("hezhi_13_14" if actual_sum in (13, 14) else "hezhi_other")
            payout = base + int(uplift.get(tier, 0))
    elif decision.play_kind == "fc3d_guess_1d":
        prizes = lottery_cfg.get("prizes_rmb") or {}
        table = {
            1: int(prizes.get("guess_1d_1", 2)) + int(uplift.get("guess_1d_1", 0)),
            2: int(prizes.get("guess_1d_2", 12)) + int(uplift.get("guess_1d_2", 0)),
            3: int(prizes.get("guess_1d_3", 230)) + int(uplift.get("guess_1d_3", 0)),
        }
        for x in decision.selection.get("digits", []):
            payout += table.get(actual.digits.count(int(x)), 0)

    return payout > 0, payout, payout - decision.cost_rmb


def advance_risk_state(
    state: StrategyRiskState,
    decision: StrategyDecision,
    net_rmb: int,
    strategy_cfg: Optional[dict] = None,
) -> StrategyRiskState:
    """根据当期结算净盈亏更新连亏计数、冷却倒计时与月度累计亏损（miss 定义为 net < 0）。"""
    scfg = strategy_cfg or {}
    cb = int(scfg.get("max_consecutive_miss_circuit_breaker", 8))
    risk_cfg = {**DEFAULT_ACTIVE_RISK, **(scfg.get("active_risk") or {})}
    pause_on_cb = bool(risk_cfg["pause_on_circuit_breaker"])
    cooldown_len = int(risk_cfg["pause_cooldown_periods"])

    nxt = replace(state)
    if decision.action_mode == "PAUSE":
        if nxt.cooldown_left > 0:
            nxt.cooldown_left -= 1
            if nxt.cooldown_left == 0:
                nxt.consecutive_misses = 0
                nxt.downshift_probe = True
        return nxt

    nxt.month_loss_rmb = max(0, nxt.month_loss_rmb - net_rmb)
    if net_rmb < 0:
        nxt.consecutive_misses += 1
        if nxt.consecutive_misses >= cb and pause_on_cb:
            nxt.cooldown_left = cooldown_len
    else:
        nxt.consecutive_misses = 0
        nxt.downshift_probe = False
    return nxt
