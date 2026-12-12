"""按期奖金：派奖/加奖期的实际单注奖金。

旧版账本与回测一律按固定基础奖金（1040/346/173）结算，`is_promo` 与 `bonus_promo` 只用于前端试算模板，
遇到派奖期会少算奖金，并让随机区间（按固定奖金换算）与实际净盈亏不在同一口径。

规则：
- 只有 `DrawRecord.is_promo` 为真的那一期才加奖；加奖金额取 `bonus_promo.by_issue[期号]`，没有则取
  `bonus_promo.uplift_rmb`。`bonus_promo.enabled` 只控制"下一期预测模板"的试算，不影响已开奖期的结算。
- 和值 / 胆拖 / 组六 都是组六奖金，统一取 `zu6` 的加奖。
"""
from typing import Dict, Optional

PLAY_PRIZE_KEY = {
    "zhixuan": "zhixuan",
    "zu3": "zu3",
    "zu6": "zu6",
    "hezhi": "zu6",
    "dantuo": "zu6",
}


def promo_uplift_for_draw(promo_cfg: Optional[dict], issue: str, is_promo: bool) -> Dict[str, int]:
    if not is_promo or not promo_cfg:
        return {}
    by_issue = promo_cfg.get("by_issue") or {}
    table = by_issue.get(str(issue), promo_cfg.get("uplift_rmb") or {})
    return {str(k): int(v) for k, v in table.items()}


def effective_prize(
    play_id: str,
    base_prize_rmb: int,
    is_promo: bool,
    issue: str,
    promo_cfg: Optional[dict],
) -> int:
    """该期该玩法的实际单注奖金。非派奖期恒等于基础奖金。"""
    uplift = promo_uplift_for_draw(promo_cfg, issue, is_promo)
    return int(base_prize_rmb) + int(uplift.get(PLAY_PRIZE_KEY.get(play_id, ""), 0))
