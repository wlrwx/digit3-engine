import json
from pathlib import Path
from typing import Dict, Optional


DEFAULT_ACTIVE_RISK = {
    "downshift_miss_threshold": 4,
    "downshift_budget_rmb": 6,
    "pause_on_circuit_breaker": True,
    "pause_cooldown_periods": 3,
    "promo_auto_switch": True,
}


def load_strategy_config(root_dir: Path) -> dict:
    with (root_dir / "config" / "strategy.json").open("r", encoding="utf-8") as f:
        return json.load(f)


def check_budget_guard(
    lottery: str,
    cost_rmb: int,
    multiplier: int,
    consecutive_misses: int,
    month_loss_rmb: int,
    lottery_cfg: dict,
    strategy_cfg: dict,
    target_month: str = "-",
    reference_strategy: str = "shadow_pick5_zu6",
    active_risk_cfg: Optional[dict] = None,
    promo_active: bool = False,
    promo_best_play_id: Optional[str] = None,
) -> Dict[str, object]:
    """执行固定预算锁、倍投上限校验、当月止损线、连黑熔断与主动风控可执行动作计划。"""
    reasons = []
    if not strategy_cfg.get("allow_martingale", False) and multiplier > 1:
        reasons.append(f"当前风控禁止倍投放大（请求 {multiplier} 倍）")

    max_mult = int(lottery_cfg.get("max_multiplier", 50))
    if multiplier > max_mult:
        reasons.append(f"[{lottery}] 超出官方倍投上限 {max_mult} 倍")

    cap = int(strategy_cfg.get("single_issue_budget_cap_rmb", 20))
    if cost_rmb > cap:
        reasons.append(f"单期金额 {cost_rmb} 元超出娱乐预算上限 {cap} 元")

    stop_loss = int(strategy_cfg.get("monthly_stop_loss_rmb", 200))
    if month_loss_rmb >= stop_loss:
        reasons.append(f"本月({target_month})累计亏损 {month_loss_rmb} 元已触发月度止损线 {stop_loss} 元")

    cb = int(strategy_cfg.get("max_consecutive_miss_circuit_breaker", 8))
    if consecutive_misses >= cb:
        reasons.append(f"主力参考策略连续未中 {consecutive_misses} 期已触发连黑熔断（阈值 {cb} 期）")

    risk = {**DEFAULT_ACTIVE_RISK, **(strategy_cfg.get("active_risk") or {}), **(active_risk_cfg or {})}
    downshift_miss = int(risk["downshift_miss_threshold"])
    downshift_budget = min(cap, int(risk["downshift_budget_rmb"]))
    pause_on_cb = bool(risk["pause_on_circuit_breaker"])
    promo_auto = bool(risk["promo_auto_switch"])

    if (month_loss_rmb >= stop_loss) or (consecutive_misses >= cb and pause_on_cb):
        action_plan = {
            "mode": "PAUSE",
            "recommended_budget_rmb": 0,
            "recommended_play_id": None,
            "reason": f"已触发止损/熔断（当月亏损 {month_loss_rmb}/{stop_loss} 元，连亏 {consecutive_misses}/{cb} 期），建议休战保护本金。",
        }
    elif promo_active and promo_auto:
        best_pid = promo_best_play_id or ("fc3d_hezhi_opt" if lottery == "fc3d" else "zu6")
        action_plan = {
            "mode": "PROMO_BOOST",
            "recommended_budget_rmb": cap,
            "recommended_play_id": best_pid,
            "reason": f"官方派奖期间：严守禁止倍投，切至加奖后高返奖玩法 {best_pid}（预算上限 {cap} 元）。",
        }
    elif consecutive_misses >= downshift_miss or month_loss_rmb >= int(stop_loss * 0.7):
        ds_pid = "fc3d_hezhi_opt" if lottery == "fc3d" else "pl3_zu6_light"
        ds_cost = 4 if lottery == "fc3d" else min(6, downshift_budget)
        action_plan = {
            "mode": "DOWNSHIFT",
            "recommended_budget_rmb": ds_cost,
            "recommended_play_id": ds_pid,
            "reason": f"连亏 {consecutive_misses} 期或月亏达止损线 70%（{month_loss_rmb} 元），主动降档至 {ds_cost} 元轻仓防守。",
        }
    else:
        norm_pid = "fc3d_hezhi_quad" if lottery == "fc3d" else "zu6"
        norm_cost = 8 if lottery == "fc3d" else min(20, cap)
        action_plan = {
            "mode": "NORMAL",
            "recommended_budget_rmb": norm_cost,
            "recommended_play_id": norm_pid,
            "reason": (
                "常规防守：福彩3D 优先结构高返奖和数 12–15（8 元，RTP 53.6%）。"
                if lottery == "fc3d"
                else "常规节奏：排列3 组六 10 选 5 复式（20 元）或轻仓 3 注（6 元）。"
            ),
        }

    allowed = len(reasons) == 0
    return {
        "allowed": allowed,
        "status": "OK" if allowed else "CIRCUIT_BREAKER_TRIGGERED",
        "reasons": reasons,
        "budget_cap_rmb": cap,
        "max_multiplier": max_mult,
        "target_month": target_month,
        "reference_strategy": reference_strategy,
        "month_loss_rmb": month_loss_rmb,
        "monthly_stop_loss_rmb": stop_loss,
        "consecutive_misses": consecutive_misses,
        "circuit_breaker_threshold": cb,
        "action_plan": action_plan,
    }
