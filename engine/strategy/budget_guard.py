"""月度花费上限风控：实盘建议、回测与前端模拟共用同一套规则。

规则只看"本月按建议已经花了多少"：开奖相互独立，连黑与浮亏不含下一期的任何信息，
因此不再按连黑或月亏损停手、降档。花费余量够常规档就按常规档，只够轻仓档就收尾，
连轻仓档都不够则本月停手，次月恢复。前端同名实现见 web/js/sim.js 的 pickSpendTier，
两端由 tests/fixtures/spend_tiers.json 对照。
"""

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, Iterable, Optional

from engine.integrity.lock_chain import lock_before_draw, verify_snapshot_integrity

# 缺省上限 = 常规档买满 31 天（pl3 20×31，fc3d 8×31），只在超出常规节奏时兜底
DEFAULT_MONTHLY_SPEND_CAP_RMB = {"pl3": 620, "fc3d": 248}
# 各彩种的常规档与轻仓档：(玩法 id, 单期金额)
SPEND_TIERS = {
    "pl3": {"normal": ("zu6", 20), "light": ("pl3_zu6_light", 6)},
    "fc3d": {"normal": ("fc3d_hezhi_quad", 8), "light": ("fc3d_hezhi_opt", 4)},
}
PLAY_COSTS = {
    "zu6": 20,
    "pl3_zu6_light": 6,
    "fc3d_hezhi_quad": 8,
    "fc3d_hezhi_opt": 4,
}


def load_strategy_config(root_dir: Path) -> dict:
    with (root_dir / "config" / "strategy.json").open("r", encoding="utf-8") as f:
        return json.load(f)


def monthly_cap(strategy_cfg: Optional[dict], lottery: str) -> int:
    """配置可写成按彩种的字典，或两个彩种通用的单个数字。"""
    cap = (strategy_cfg or {}).get("monthly_spend_cap_rmb", DEFAULT_MONTHLY_SPEND_CAP_RMB)
    if isinstance(cap, dict):
        cap = cap.get(lottery, DEFAULT_MONTHLY_SPEND_CAP_RMB[lottery])
    return int(cap)


def pick_spend_tier(spent_rmb: int, cap_rmb: int, normal_cost: int, light_cost: int) -> str:
    """返回 NORMAL / TRIM / PAUSE。"""
    remaining = cap_rmb - spent_rmb
    if normal_cost <= remaining:
        return "NORMAL"
    if light_cost <= remaining:
        return "TRIM"
    return "PAUSE"


def plan_issue(
    lottery: str,
    month_spent_rmb: int,
    strategy_cfg: Optional[dict] = None,
    promo_active: bool = False,
    promo_best_play_id: Optional[str] = None,
) -> Dict[str, object]:
    """单期可执行动作计划。"""
    scfg = strategy_cfg or {}
    cap = monthly_cap(scfg, lottery)
    single_cap = int(scfg.get("single_issue_budget_cap_rmb", 20))
    tiers = SPEND_TIERS[lottery]
    normal_id, normal_cost = tiers["normal"]
    light_id, light_cost = tiers["light"]
    # 单期上限低于常规档时，常规档退到轻仓档
    if normal_cost > single_cap:
        normal_id, normal_cost = light_id, light_cost
    used = f"本月按建议已花 {month_spent_rmb} / {cap} 元"

    def plan(mode: str, cost: int, play_id: Optional[str], reason: str) -> Dict[str, object]:
        return {
            "rule": "spend_cap",
            "mode": mode,
            "recommended_budget_rmb": cost,
            "recommended_play_id": play_id,
            "reason": reason,
        }

    promo_auto = bool(scfg.get("promo_auto_switch", True))
    if lottery == "fc3d":
        promo_id, promo_cost = light_id, light_cost
    else:
        promo_id, promo_cost = normal_id, normal_cost
    chosen_promo_id = promo_best_play_id or promo_id
    chosen_promo_cost = PLAY_COSTS.get(chosen_promo_id, promo_cost)
    if promo_active and promo_auto and chosen_promo_cost <= single_cap and month_spent_rmb + chosen_promo_cost <= cap:
        return plan(
            "PROMO_BOOST",
            chosen_promo_cost,
            chosen_promo_id,
            f"官方派奖期间切至加奖后高返奖玩法，禁止倍投；{used}。",
        )

    tier = pick_spend_tier(month_spent_rmb, cap, normal_cost, light_cost)
    if tier == "NORMAL" and light_cost <= single_cap:
        return plan("NORMAL", normal_cost, normal_id, f"常规档 {normal_cost} 元；{used}。")
    if tier == "TRIM" and light_cost <= single_cap:
        return plan("TRIM", light_cost, light_id,
                    f"余额不足常规档，改用轻仓档 {light_cost} 元收尾；{used}。")
    return plan("PAUSE", 0, None, f"本月花费额度已用完，下月恢复；{used}。")


def month_spent_from_snapshots(
    snapshots: Iterable[dict],
    draw_dates_by_issue: Dict[str, str],
    target_month: str,
) -> int:
    """从开奖前锁盘快照累加某月"按建议执行"的花费。

    只计已开奖、且在开奖前锁定的期号；待开奖的那一期不计入。没有 action_plan 的旧快照记 0。
    """
    total = 0
    for snap in snapshots:
        draw_date = draw_dates_by_issue.get(str(snap.get("target_issue")), "")
        if not draw_date.startswith(target_month) or not lock_before_draw(snap, draw_date):
            continue
        if "sha256" in snap and not verify_snapshot_integrity(snap):
            continue
        strategies = snap.get("strategies")
        plan = strategies.get("action_plan") if isinstance(strategies, dict) else None
        if plan:
            total += int(plan.get("recommended_budget_rmb") or 0)
    return total


def next_draw_date(last_draw_date: str, holiday_windows: Optional[Iterable[dict]] = None) -> str:
    """下一个开奖日：逐日开奖，跳过配置的休市区间。"""
    day = date.fromisoformat(last_draw_date[:10]) + timedelta(days=1)
    closed = [
        (date.fromisoformat(w["start"]), date.fromisoformat(w["end"]))
        for w in (holiday_windows or [])
    ]
    while any(start <= day <= end for start, end in closed):
        day += timedelta(days=1)
    return day.isoformat()


def check_budget_guard(
    lottery: str,
    month_spent_rmb: int,
    lottery_cfg: dict,
    strategy_cfg: dict,
    target_month: str = "-",
    promo_active: bool = False,
    promo_best_play_id: Optional[str] = None,
    cost_rmb: int = 0,
    multiplier: int = 1,
) -> Dict[str, object]:
    """校验单期请求（金额、倍数、月度额度），并附上可执行动作计划。"""
    reasons = []
    if not strategy_cfg.get("allow_martingale", False) and multiplier > 1:
        reasons.append(f"当前风控禁止倍投放大（请求 {multiplier} 倍）")

    max_mult = int(lottery_cfg.get("max_multiplier", 50))
    if multiplier > max_mult:
        reasons.append(f"[{lottery}] 超出官方倍投上限 {max_mult} 倍")

    single_cap = int(strategy_cfg.get("single_issue_budget_cap_rmb", 20))
    if cost_rmb > single_cap:
        reasons.append(f"单期金额 {cost_rmb} 元超出娱乐预算上限 {single_cap} 元")

    cap = monthly_cap(strategy_cfg, lottery)
    if month_spent_rmb + cost_rmb > cap:
        reasons.append(
            f"本月({target_month})已花 {month_spent_rmb} 元，再投 {cost_rmb} 元将超过月度花费上限 {cap} 元"
        )

    action_plan = plan_issue(
        lottery, month_spent_rmb, strategy_cfg,
        promo_active=promo_active, promo_best_play_id=promo_best_play_id,
    )
    if action_plan["mode"] == "PAUSE" and month_spent_rmb + cost_rmb <= cap:
        reasons.append(
            f"本月({target_month})已花 {month_spent_rmb} 元，余量不足轻仓档，已达月度花费上限 {cap} 元"
        )

    allowed = not reasons
    return {
        "allowed": allowed,
        "status": "OK" if allowed else "BLOCKED",
        "reasons": reasons,
        "budget_cap_rmb": single_cap,
        "max_multiplier": max_mult,
        "target_month": target_month,
        "month_spent_rmb": month_spent_rmb,
        "monthly_spend_cap_rmb": cap,
        "action_plan": action_plan,
    }
