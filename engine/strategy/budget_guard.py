import json
from pathlib import Path
from typing import Dict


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
) -> Dict[str, object]:
    """执行固定预算锁、倍投上限校验与连黑熔断。"""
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
        reasons.append(f"本月累计亏损 {month_loss_rmb} 元已触发月度止损线 {stop_loss} 元")

    cb = int(strategy_cfg.get("max_consecutive_miss_circuit_breaker", 8))
    if consecutive_misses >= cb:
        reasons.append(f"连续未中 {consecutive_misses} 期已触发连黑熔断（阈值 {cb} 期）")

    return {
        "allowed": len(reasons) == 0,
        "reasons": reasons,
        "budget_cap_rmb": cap,
        "max_multiplier": max_mult,
    }
