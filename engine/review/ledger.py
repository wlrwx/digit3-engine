import csv
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from engine.integrity.lock_chain import load_snapshot, verify_snapshot_integrity
from engine.prediction.morphology import (
    combo_group_type,
    combo_span,
    combo_sum,
    filter_combos,
    is_golden_span,
    is_main_corridor_sum,
)
from engine.sources.draw_loader import DrawRecord

LEDGER_HEADER = [
    "issue",
    "draw_date",
    "draw_code",
    "strategy_id",
    "strategy_name",
    "tickets_count",
    "cost_rmb",
    "hit",
    "payout_rmb",
    "net_rmb",
    "baseline_random_net_rmb",
    "sha256_lock",
    "settled_at_utc",
]

PLAY_META = {
    "zhixuan": ("锁盘·直选（定位精选）", 1040, 1),
    "hezhi": ("锁盘·和值（主走廊组六精选）", 173, 6),
    "dantuo": ("锁盘·胆拖（不定位2胆全拖）", 173, 6),
    "zu3": ("锁盘·组三（对子精选）", 346, 3),
    "zu6": ("锁盘·组六（10选5半包复式）", 173, 6),
}

# 主走廊（和值12-16 + 跨度3-7 组六）真实去重注数：198 直选 / 6 = 33 注组六（66 元）
_CORRIDOR_ZU6_DIRECT = filter_combos(
    sum_min=12,
    sum_max=16,
    span_min=3,
    span_max=7,
    allowed_group_types=("组六",),
)
CORRIDOR_ZU6_TICKETS = len(_CORRIDOR_ZU6_DIRECT) // 6
CORRIDOR_ZU6_COST_RMB = CORRIDOR_ZU6_TICKETS * 2
CORRIDOR_ZU6_HIT_PROB = len(_CORRIDOR_ZU6_DIRECT) / 1000.0


def load_ledger(root_dir: Path, lottery: str) -> List[dict]:
    ledger_path = root_dir / "data" / lottery / "ledger.csv"
    if not ledger_path.exists():
        return []
    with ledger_path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _append_ledger_rows(ledger_path: Path, new_rows: List[list]) -> None:
    if not new_rows:
        return
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not ledger_path.exists()
    with ledger_path.open("a", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        if write_header:
            writer.writerow(LEDGER_HEADER)
        writer.writerows(new_rows)


def _check_locked_play_hit(play_id: str, numbers: List[str], actual: DrawRecord) -> bool:
    sorted_code = "".join(str(x) for x in sorted(actual.digits))
    gt = combo_group_type(actual.digits)
    if play_id == "zhixuan":
        return actual.code_str in numbers
    if play_id in ("hezhi", "dantuo", "zu6"):
        return gt == "组六" and sorted_code in numbers
    if play_id == "zu3":
        return gt == "组三" and sorted_code in numbers
    return False


def settle_locked_snapshots(
    root_dir: Path,
    lottery: str,
    draws: List[DrawRecord],
) -> Dict[str, int]:
    """对已开奖且存在开奖前 SHA-256 锁盘快照的期号执行真实幂等结算。"""
    ledger_path = root_dir / "data" / lottery / "ledger.csv"
    existing = load_ledger(root_dir, lottery)
    settled_keys = {(row["issue"], row["strategy_id"]) for row in existing}

    new_rows = []
    verified_snapshots = 0
    tampered_skipped = 0
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for r in draws:
        snap = load_snapshot(root_dir, lottery, r.issue)
        if snap is None:
            continue
        if not verify_snapshot_integrity(snap):
            tampered_skipped += 1
            continue

        strategies = snap.get("strategies", {})
        plays = strategies.get("plays", {}) if isinstance(strategies, dict) else {}
        if not plays:
            continue

        verified_snapshots += 1
        snap_hash = str(snap["sha256"])
        rng = random.Random(f"locked-{lottery}-{r.issue}")

        for pid, (label, prize_rmb, mult_coverage) in PLAY_META.items():
            if pid not in plays:
                continue
            sid = f"locked_{pid}"
            if (r.issue, sid) in settled_keys:
                continue

            pobj = plays[pid]
            numbers = list(pobj.get("numbers", []))
            tickets = int(pobj.get("tickets_count", len(numbers)))
            cost = int(pobj.get("cost_rmb", tickets * 2))
            hit = _check_locked_play_hit(pid, numbers, r)
            payout = prize_rmb if hit else 0
            prob = (tickets * mult_coverage) / 1000.0
            rand_hit = rng.random() < prob
            rand_net = (prize_rmb if rand_hit else 0) - cost

            new_rows.append([
                r.issue,
                r.draw_date,
                r.code_str,
                sid,
                label,
                tickets,
                cost,
                int(hit),
                payout,
                payout - cost,
                rand_net,
                snap_hash,
                now_utc,
            ])

    _append_ledger_rows(ledger_path, new_rows)
    return {
        "settled_locked": len(new_rows),
        "verified_snapshots": verified_snapshots,
        "tampered_skipped": tampered_skipped,
    }


def settle_shadow_strategies(
    root_dir: Path,
    lottery: str,
    draws: List[DrawRecord],
    recent_n: int = 30,
) -> Dict[str, int]:
    """按近期历史开奖对标准固定基线影子策略做幂等结算，并同步记录同等概率随机对照。"""
    ledger_path = root_dir / "data" / lottery / "ledger.csv"
    existing = load_ledger(root_dir, lottery)
    settled_keys = {(row["issue"], row["strategy_id"]) for row in existing}

    target_draws = draws[-recent_n:] if len(draws) > recent_n else draws
    new_rows = []
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for r in target_draws:
        rng = random.Random(f"{lottery}-{r.issue}")
        gtype = combo_group_type(r.digits)
        s = combo_sum(r.digits)
        sp = combo_span(r.digits)

        # 影子基线 1：10选5半包组六（固定基准 13568，10注 / 20元，理论命中率 6.0%）
        strat1_key = (r.issue, "shadow_pick5_zu6")
        if strat1_key not in settled_keys:
            pick5 = {1, 3, 5, 6, 8}
            hit1 = gtype == "组六" and set(r.digits).issubset(pick5)
            payout1 = 173 if hit1 else 0
            rand_hit1 = rng.random() < 0.06
            rand_net1 = (173 if rand_hit1 else 0) - 20
            new_rows.append([
                r.issue, r.draw_date, r.code_str,
                "shadow_pick5_zu6", "基线·10选5半包组六（10注/20元）",
                10, 20, int(hit1), payout1, payout1 - 20, rand_net1,
                "baseline_fixed_no_lock", now_utc,
            ])

        # 影子基线 2：双胆全拖组六（固定双胆 3,6，8注 / 16元，理论命中率 4.8%）
        strat2_key = (r.issue, "shadow_two_dan_zu6")
        if strat2_key not in settled_keys:
            hit2 = gtype == "组六" and {3, 6}.issubset(set(r.digits))
            payout2 = 173 if hit2 else 0
            rand_hit2 = rng.random() < 0.048
            rand_net2 = (173 if rand_hit2 else 0) - 16
            new_rows.append([
                r.issue, r.draw_date, r.code_str,
                "shadow_two_dan_zu6", "基线·双胆全拖组六（8注/16元）",
                8, 16, int(hit2), payout2, payout2 - 16, rand_net2,
                "baseline_fixed_no_lock", now_utc,
            ])

        # 影子基线 3：主走廊全包组六（和值12-16 + 跨度3-7 真实全包 33注 / 66元，理论命中率 19.8%）
        strat3_key = (r.issue, "shadow_corridor_zu6_all")
        if strat3_key not in settled_keys:
            hit3 = gtype == "组六" and is_main_corridor_sum(s) and is_golden_span(sp)
            payout3 = 173 if hit3 else 0
            rand_hit3 = rng.random() < CORRIDOR_ZU6_HIT_PROB
            rand_net3 = (173 if rand_hit3 else 0) - CORRIDOR_ZU6_COST_RMB
            new_rows.append([
                r.issue, r.draw_date, r.code_str,
                "shadow_corridor_zu6_all",
                f"基线·主走廊组六全包（{CORRIDOR_ZU6_TICKETS}注/{CORRIDOR_ZU6_COST_RMB}元，超预算对照）",
                CORRIDOR_ZU6_TICKETS, CORRIDOR_ZU6_COST_RMB,
                int(hit3), payout3, payout3 - CORRIDOR_ZU6_COST_RMB, rand_net3,
                "baseline_fixed_no_lock", now_utc,
            ])

    _append_ledger_rows(ledger_path, new_rows)
    return {"settled_new": len(new_rows), "total_rows": len(existing) + len(new_rows)}


def compute_monthly_budget_metrics(
    ledger_rows: List[dict],
    reference_date_str: Optional[str] = None,
) -> Dict[str, object]:
    """按自然月与单一主力参考策略（优先 locked_zu6，其次 shadow_pick5_zu6）计算真实当月亏损与连黑期数。"""
    if not ledger_rows:
        return {
            "target_month": (reference_date_str or "")[:7] or "-",
            "reference_strategy": "shadow_pick5_zu6",
            "month_cost_rmb": 0,
            "month_payout_rmb": 0,
            "month_loss_rmb": 0,
            "consecutive_misses": 0,
            "locked_rows_count": 0,
        }

    target_month = (reference_date_str or ledger_rows[-1].get("draw_date", ""))[:7]
    locked_rows = [r for r in ledger_rows if str(r.get("strategy_id", "")).startswith("locked_")]
    ref_strat = (
        "locked_zu6"
        if any(r.get("strategy_id") == "locked_zu6" for r in locked_rows)
        else "shadow_pick5_zu6"
    )
    strat_rows = sorted(
        [r for r in ledger_rows if r.get("strategy_id") == ref_strat],
        key=lambda x: x.get("issue", ""),
    )

    month_rows = [r for r in strat_rows if str(r.get("draw_date", "")).startswith(target_month)]
    month_cost = sum(int(r["cost_rmb"]) for r in month_rows)
    month_payout = sum(int(r["payout_rmb"]) for r in month_rows)
    month_loss = max(0, month_cost - month_payout)

    consecutive_misses = 0
    for r in reversed(strat_rows):
        if int(r["hit"]) == 1:
            break
        consecutive_misses += 1

    return {
        "target_month": target_month,
        "reference_strategy": ref_strat,
        "month_cost_rmb": month_cost,
        "month_payout_rmb": month_payout,
        "month_loss_rmb": month_loss,
        "consecutive_misses": consecutive_misses,
        "locked_rows_count": len(locked_rows),
    }
