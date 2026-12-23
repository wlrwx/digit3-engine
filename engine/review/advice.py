"""今日建议与"按建议执行"账本：一律从开奖前锁盘快照推导，不另存数据。

与 engine/review/ledger.py 的"策略跟踪"账本互补：后者每期照常记五种玩法用于检验；
这里只记页面实际建议买的那一份，停手期记 0 元。
"""

from types import SimpleNamespace
from typing import Dict, Iterable, List, Optional

from engine.integrity.lock_chain import lock_before_draw, verify_snapshot_integrity
from engine.prediction.strategies import settle_decision
from engine.sources.draw_loader import DrawRecord

PLAY_NAMES = {
    "zu6": "组六 10 注复式",
    "pl3_zu6_light": "组六 3 注轻仓",
    "fc3d_hezhi_quad": "和数 12–15 四点",
    "fc3d_hezhi_opt": "和数 12+15 双点",
}


def resolve_pick(strategies: dict, play_id: Optional[str]) -> Optional[Dict[str, object]]:
    """按快照内容取出某个建议玩法的具体号码。取不到返回 None。"""
    if not play_id:
        return None
    if play_id == "zu6":
        source = (strategies.get("plays") or {}).get("zu6")
    else:
        source = (strategies.get("structural_plays") or {}).get(play_id)
    if not source:
        return None
    if play_id.startswith("fc3d_hezhi"):
        sums = [int(x) for x in source.get("target_sums") or []]
        if not sums:
            return None
        kind, selection, labels = "fc3d_hezhi_sums", {"sums": sums}, [f"和数 {x}" for x in sums]
    elif play_id in ("zu6", "pl3_zu6_light"):
        numbers = list(source.get("numbers") or [])
        if not numbers:
            return None
        kind, selection, labels = "zu6", {"numbers": numbers}, numbers
    else:
        return None
    return {
        "play_id": play_id,
        "name": PLAY_NAMES.get(play_id, play_id),
        "kind": kind,
        "selection": selection,
        "labels": labels,
    }


def build_advice_ledger(
    lottery: str,
    snapshots: Iterable[dict],
    draws: List[DrawRecord],
    lottery_cfg: dict,
    promo_cfg: Optional[dict] = None,
    recent: int = 20,
) -> Dict[str, object]:
    by_issue = {d.issue: d for d in draws}
    rows: List[dict] = []
    for snap in snapshots:
        draw = by_issue.get(str(snap.get("target_issue")))
        if draw is None or not lock_before_draw(snap, draw.draw_date) or not verify_snapshot_integrity(snap):
            continue
        strategies = snap.get("strategies") or {}
        plan = strategies.get("action_plan")
        if not plan:
            continue
        cost = int(plan.get("recommended_budget_rmb") or 0)
        pick = resolve_pick(strategies, plan.get("recommended_play_id")) if cost else None
        if cost and pick is None:
            continue
        payout = 0
        if pick:
            decision = SimpleNamespace(play_kind=pick["kind"], cost_rmb=cost, selection=pick["selection"])
            payout = settle_decision(decision, draw, lottery_cfg, promo_cfg)[1]
        rows.append({
            "issue": draw.issue,
            "draw_date": draw.draw_date,
            "actual_code": draw.code_str,
            "mode": plan.get("mode"),
            "play_name": pick["name"] if pick else "停手",
            "cost_rmb": cost,
            "payout_rmb": payout,
            "net_rmb": payout - cost,
        })
    rows.sort(key=lambda r: r["issue"])
    cost = sum(r["cost_rmb"] for r in rows)
    payout = sum(r["payout_rmb"] for r in rows)
    return {
        "issues_count": len(rows),
        "bought_count": sum(1 for r in rows if r["cost_rmb"]),
        "total_cost_rmb": cost,
        "total_payout_rmb": payout,
        "net_rmb": payout - cost,
        "recent_rows": list(reversed(rows[-recent:])),
    }
