"""可审计虚拟投注与结算账本模块（v0.4）。

核心原则：
1. 绝不使用写死号码的假策略或超预算（66元）策略混算；账本只记录模型五大玩法（单玩法严格 <= 20元）。
2. 优先结算开奖前生成的 SHA-256 锁盘快照（source_mode = "locked_snapshot"）；
   对历史无锁盘期，使用严格无未来函数（draws[:idx]）模型回放（source_mode = "walk_forward_replay"），
   明确区分来源，绝不伪造锁盘指纹。
3. 每行记录实际虚拟投注号码（picked_numbers），随机对照采用精确数学理论期望（而非单次随机抽签噪声）。
4. 汇总统计按五大玩法各自独立核算，绝不将互斥的多玩法投入混加在一起。
"""

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from engine.backtest.statistics import min_detectable_hit_rate
from engine.integrity.lock_chain import (
    _issue_key,
    list_snapshots,
    load_snapshot,
    verify_snapshot_integrity,
)
from engine.prediction.morphology import combo_group_type
from engine.prediction.recommender import RecommenderParams, generate_recommendations
from engine.sources.draw_loader import DrawRecord
from engine.strategy.prizes import effective_prize

LEDGER_HEADER = [
    "issue",
    "draw_date",
    "draw_code",
    "play_id",
    "strategy_id",
    "strategy_name",
    "source_mode",
    "picked_numbers",
    "tickets_count",
    "cost_rmb",
    "hit",
    "payout_rmb",
    "net_rmb",
    "expected_random_net_rmb",
    "sha256_lock",
    "settled_at_utc",
    "prize_rmb",
]

PLAY_ORDER = ("zu6", "dantuo", "hezhi", "zhixuan", "zu3")

PLAY_META = {
    "zhixuan": ("直选（定位精选）", 1040, 1),
    "hezhi": ("和值（主走廊组六精选）", 173, 6),
    "dantuo": ("胆拖（不定位2胆全拖）", 173, 6),
    "zu3": ("组三（对子精选）", 346, 3),
    "zu6": ("组六（10选5半包复式）", 173, 6),
}


def _row_prize(row: dict) -> int:
    """账本行实际使用的单注奖金；旧行没有 prize_rmb 列，视为基础奖金。"""
    raw = str(row.get("prize_rmb", "") or "").strip()
    if raw.isdigit():
        return int(raw)
    meta = PLAY_META.get(str(row.get("play_id", "")))
    return int(meta[1]) if meta else 0


def load_ledger(root_dir: Path, lottery: str) -> List[dict]:
    ledger_path = root_dir / "data" / lottery / "ledger.csv"
    if not ledger_path.exists():
        return []
    with ledger_path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _write_ledger_rows(ledger_path: Path, rows: List[dict]) -> None:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    # 按期号升序、玩法固定顺序稳定落盘
    order_idx = {pid: i for i, pid in enumerate(PLAY_ORDER)}
    sorted_rows = sorted(
        rows,
        key=lambda r: (str(r.get("issue", "")), order_idx.get(str(r.get("play_id", "")), 99)),
    )
    tmp_path = ledger_path.with_suffix(".csv.tmp")
    with tmp_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=LEDGER_HEADER)
        writer.writeheader()
        for r in sorted_rows:
            writer.writerow({k: r.get(k, "") for k in LEDGER_HEADER})
    tmp_path.replace(ledger_path)


def _check_play_hit(play_id: str, numbers: List[str], actual: DrawRecord) -> bool:
    sorted_code = "".join(str(x) for x in sorted(actual.digits))
    gt = combo_group_type(actual.digits)
    if play_id == "zhixuan":
        return actual.code_str in numbers
    if play_id in ("hezhi", "dantuo", "zu6"):
        return gt == "组六" and sorted_code in numbers
    if play_id == "zu3":
        return gt == "组三" and sorted_code in numbers
    return False


def _format_picks_summary(play_id: str, pobj: dict) -> str:
    numbers = list(pobj.get("numbers", []))
    if play_id == "zu6" and pobj.get("base_digits"):
        base = "".join(str(x) for x in pobj["base_digits"])
        return f"5码[{base}]→{len(numbers)}注"
    if play_id == "dantuo" and pobj.get("dan_codes"):
        dan = ",".join(str(x) for x in pobj["dan_codes"])
        return f"双胆[{dan}]拖全→{len(numbers)}注"
    if play_id == "hezhi" and pobj.get("target_sum") is not None:
        return f"和{pobj['target_sum']}: {' '.join(numbers[:4])}" + ("..." if len(numbers) > 4 else "")
    if len(numbers) <= 5:
        return " ".join(numbers)
    return " ".join(numbers[:4]) + f" 等{len(numbers)}注"


def _make_row(
    actual: DrawRecord,
    play_id: str,
    pobj: dict,
    source_mode: str,
    sha256_lock: str,
    now_utc: str,
    promo_cfg: Optional[dict] = None,
) -> dict:
    label, base_prize_rmb, mult_coverage = PLAY_META[play_id]
    # 派奖期按该期实际奖金结算；非派奖期恒等于基础奖金
    prize_rmb = effective_prize(play_id, base_prize_rmb, actual.is_promo, actual.issue, promo_cfg)
    numbers = list(pobj.get("numbers", []))
    tickets = int(pobj.get("tickets_count", len(numbers)))
    cost = int(pobj.get("cost_rmb", tickets * 2))
    hit = _check_play_hit(play_id, numbers, actual)
    payout = prize_rmb if hit else 0
    prob = (tickets * mult_coverage) / 1000.0
    exp_rand_net = round(prob * prize_rmb - cost, 2)

    return {
        "issue": actual.issue,
        "draw_date": actual.draw_date,
        "draw_code": actual.code_str,
        "play_id": play_id,
        "strategy_id": f"model_{play_id}",
        "strategy_name": label,
        "source_mode": source_mode,
        "picked_numbers": _format_picks_summary(play_id, pobj),
        "tickets_count": str(tickets),
        "cost_rmb": str(cost),
        "hit": str(int(hit)),
        "payout_rmb": str(payout),
        "net_rmb": str(payout - cost),
        "expected_random_net_rmb": f"{exp_rand_net:.2f}",
        "sha256_lock": sha256_lock,
        "settled_at_utc": now_utc,
        "prize_rmb": str(prize_rmb),
    }


def settle_virtual_ledger(
    root_dir: Path,
    lottery: str,
    draws: List[DrawRecord],
    recent_n: int = 30,
    params: RecommenderParams = RecommenderParams(),
    fc3d_hezhi_prizes: Optional[Dict[str, int]] = None,
    promo_cfg: Optional[dict] = None,
    since_issue: Optional[str] = None,
    only_since_launch: bool = True,
) -> Dict[str, object]:
    """对近期开奖执行真实模型五大玩法虚拟投注幂等结算（优先消费开奖前 SHA-256 锁盘快照）。

    当存在真实锁盘快照且 only_since_launch=True（或显式指定 since_issue）时，
    仅从最早上线快照期号起算虚拟账本并清理上线前的回放旧行，避免把网站上线前的模拟回放误计为实盘亏损；
    历史开奖数据库 draws.csv 本身保持完整不动，供统计与策略竞技场使用。
    promo_cfg 为 strategy.json 的 bonus_promo：仅对 is_promo 的开奖期加奖（见 engine.strategy.prizes）。
    已结算行的奖金口径与当前口径不一致时（如事后补标了 is_promo）会自动按新口径重结算。
    """
    ledger_path = root_dir / "data" / lottery / "ledger.csv"
    existing_rows = load_ledger(root_dir, lottery)

    launch_issue: Optional[str] = since_issue
    if launch_issue is None and only_since_launch:
        snaps = list_snapshots(root_dir, lottery)
        if snaps:
            launch_issue = str(snaps[0].get("target_issue"))
    launch_key = _issue_key(launch_issue) if launch_issue is not None else None

    # 仅保留符合新 Schema（含 play_id 字段、非旧假策略、且不早于上线起算期）的已有记录
    valid_existing: List[dict] = [
        r for r in existing_rows
        if r.get("play_id") in PLAY_META
        and not str(r.get("strategy_id", "")).startswith("shadow_")
        and (launch_key is None or _issue_key(r.get("issue", "")) >= launch_key)
    ]
    row_by_key: Dict[tuple, dict] = {
        (r["issue"], r["play_id"]): r for r in valid_existing
    }

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    start_idx = max(1, len(draws) - recent_n)

    settled_locked = 0
    settled_replay = 0
    verified_snapshots = 0
    tampered_skipped = 0
    tampered_issues: List[str] = []
    dirty = len(valid_existing) != len(existing_rows)

    for idx in range(start_idx, len(draws)):
        actual = draws[idx]
        if launch_key is not None and _issue_key(actual.issue) < launch_key:
            continue
        history = draws[:idx]

        # 1. 优先检查是否存在该期开奖前 SHA-256 锁盘快照
        snap = load_snapshot(root_dir, lottery, actual.issue)
        snap_plays = None
        snap_hash = ""
        snapshot_tampered = False
        if snap is not None:
            if verify_snapshot_integrity(snap):
                strategies = snap.get("strategies", {})
                if isinstance(strategies, dict) and strategies.get("plays"):
                    snap_plays = strategies["plays"]
                    snap_hash = str(snap["sha256"])
                    verified_snapshots += 1
            else:
                # 哈希不符 = 快照被篡改或损坏：绝不采信其选号，也绝不静默当作"从未锁盘"。
                # 该期降级为回放并显式标注 replay_snapshot_tampered，由 selfcheck 负责让流程失败。
                tampered_skipped += 1
                tampered_issues.append(actual.issue)
                snapshot_tampered = True

        def _prize_for(pid: str, draw: DrawRecord = actual) -> int:
            return effective_prize(pid, PLAY_META[pid][1], draw.is_promo, draw.issue, promo_cfg)

        if snap_plays is not None:
            for pid in PLAY_ORDER:
                if pid not in snap_plays:
                    continue
                key = (actual.issue, pid)
                # 若此前仅有回放记录，发现真实开奖前锁盘则升级为真实锁盘记录；已锁盘且奖金口径未变则幂等跳过
                prev = row_by_key.get(key)
                if (
                    prev is not None
                    and prev.get("source_mode") == "locked_snapshot"
                    and _row_prize(prev) == _prize_for(pid)
                ):
                    continue
                row_by_key[key] = _make_row(
                    actual=actual,
                    play_id=pid,
                    pobj=snap_plays[pid],
                    source_mode="locked_snapshot",
                    sha256_lock=snap_hash,
                    now_utc=now_utc,
                    promo_cfg=promo_cfg,
                )
                settled_locked += 1
                dirty = True
            continue

        # 2. 若无开奖前锁盘快照且尚未结算，用 draws[:idx] 严格无未来函数模型生成当期虚拟投注
        missing_pids = [
            pid for pid in PLAY_ORDER
            if (actual.issue, pid) not in row_by_key
            or _row_prize(row_by_key[(actual.issue, pid)]) != _prize_for(pid)
        ]
        if not missing_pids:
            continue

        replay_mode = "replay_snapshot_tampered" if snapshot_tampered else "walk_forward_replay"
        replay_lock = "replay_snapshot_tampered" if snapshot_tampered else "replay_no_prelock"

        forecast = generate_recommendations(
            lottery,
            actual.issue,
            history,
            params=params,
            fc3d_hezhi_prizes=fc3d_hezhi_prizes,
        )
        for pid in missing_pids:
            pobj = forecast["plays"][pid]
            row_by_key[(actual.issue, pid)] = _make_row(
                actual=actual,
                play_id=pid,
                pobj=pobj,
                source_mode=replay_mode,
                sha256_lock=replay_lock,
                now_utc=now_utc,
                promo_cfg=promo_cfg,
            )
            settled_replay += 1
            dirty = True

    if dirty or not ledger_path.exists():
        _write_ledger_rows(ledger_path, list(row_by_key.values()))

    return {
        "settled_locked": settled_locked,
        "settled_replay": settled_replay,
        "verified_snapshots": verified_snapshots,
        "tampered_skipped": tampered_skipped,
        "tampered_issues": tampered_issues,
        "total_rows": len(row_by_key),
    }


def _forward_block(pid: str, rows: List[dict]) -> dict:
    """只统计开奖前锁盘（locked_snapshot）的真正前向记录，并给出该样本量的检验功效。

    历史回放用的是已知历史后的参数，不是真正的样本外；前向记录才是证据，也是样本最少的部分，
    必须单独、优先展示，并说明它能检出多大的差异。
    """
    fwd = sorted(
        [r for r in rows if r.get("source_mode") == "locked_snapshot"],
        key=lambda x: _issue_key(x.get("issue", "")),
    )
    n = len(fwd)
    cost = sum(int(r["cost_rmb"]) for r in fwd)
    payout = sum(int(r["payout_rmb"]) for r in fwd)
    hits = sum(int(r["hit"]) for r in fwd)
    exp_rand_net = round(sum(float(r.get("expected_random_net_rmb", 0.0) or 0.0) for r in fwd), 2)
    exp_rand_roi = round(exp_rand_net / cost, 4) if cost > 0 else 0.0
    coverage = PLAY_META[pid][2]
    probs = [int(r.get("tickets_count") or 0) * coverage / 1000.0 for r in fwd]
    p0 = sum(probs) / n if n else 0.0
    mde = min_detectable_hit_rate(n, p0, alpha=0.05, power=0.8) if n else None
    consec_miss = 0
    for r in reversed(fwd):
        if int(r["hit"]) == 1:
            break
        consec_miss += 1
    return {
        "issues_count": n,
        "hits": hits,
        "total_cost_rmb": cost,
        "total_payout_rmb": payout,
        "net_rmb": payout - cost,
        "roi": round((payout - cost) / cost, 4) if cost > 0 else 0.0,
        "expected_random_net_rmb": exp_rand_net,
        "expected_random_roi": exp_rand_roi,
        "consecutive_misses": consec_miss,
        "launch_issue": fwd[0].get("issue") if fwd else None,
        "launch_date": fwd[0].get("draw_date") if fwd else None,
        "theoretical_hit_prob": round(p0, 6),
        "min_detectable_hit_rate": mde["min_detectable_hit_rate"] if mde else None,
        "min_detectable_ratio": mde["min_detectable_ratio"] if mde else None,
    }


def summarize_ledger_by_play(ledger_rows: List[dict]) -> Dict[str, dict]:
    """按五大玩法各自独立汇总虚拟投注账户表现，绝不把互斥玩法金额混加。"""
    summaries: Dict[str, dict] = {}
    for pid in PLAY_ORDER:
        label, _, _ = PLAY_META[pid]
        rows = sorted(
            [r for r in ledger_rows if r.get("play_id") == pid],
            key=lambda x: str(x.get("issue", "")),
        )
        cost = sum(int(r["cost_rmb"]) for r in rows)
        payout = sum(int(r["payout_rmb"]) for r in rows)
        hits = sum(int(r["hit"]) for r in rows)
        net = payout - cost
        exp_rand_net = round(sum(float(r.get("expected_random_net_rmb", 0.0) or 0.0) for r in rows), 2)
        locked_cnt = sum(1 for r in rows if r.get("source_mode") == "locked_snapshot")
        tampered_cnt = sum(1 for r in rows if r.get("source_mode") == "replay_snapshot_tampered")
        roi = round(net / cost, 4) if cost > 0 else 0.0
        exp_roi = round(exp_rand_net / cost, 4) if cost > 0 else 0.0

        consec_miss = 0
        for r in reversed(rows):
            if int(r["hit"]) == 1:
                break
            consec_miss += 1

        summaries[pid] = {
            "play_id": pid,
            "name": label,
            "issues_count": len(rows),
            "locked_issues_count": locked_cnt,
            "replay_issues_count": len(rows) - locked_cnt - tampered_cnt,
            "forward": _forward_block(pid, rows),
            "tampered_issues_count": tampered_cnt,
            "hits": hits,
            "hit_rate": round(hits / len(rows), 4) if rows else 0.0,
            "total_cost_rmb": cost,
            "total_payout_rmb": payout,
            "net_rmb": net,
            "roi": roi,
            "expected_random_net_rmb": exp_rand_net,
            "expected_random_roi": exp_roi,
            "consecutive_misses": consec_miss,
            "recent_rows": list(reversed(rows[-20:])),
        }
    return summaries


def compute_monthly_budget_metrics(
    ledger_rows: List[dict],
    reference_date_str: Optional[str] = None,
    primary_play_id: str = "zu6",
    locked_only: bool = True,
) -> Dict[str, object]:
    """按自然月与单一主力参考玩法（默认组六 10注/20元）计算真实当月亏损与当前连黑期数。

    默认 locked_only=True，仅计入网站上线后的真实开奖前锁盘（locked_snapshot），
    绝不把上线前的历史模拟回放误计为实盘累计亏损或触发熔断停手。
    """
    if not ledger_rows:
        return {
            "target_month": (reference_date_str or "")[:7] or "-",
            "reference_strategy": f"model_{primary_play_id}",
            "month_cost_rmb": 0,
            "month_payout_rmb": 0,
            "month_loss_rmb": 0,
            "consecutive_misses": 0,
            "locked_rows_count": 0,
            "tampered_rows_count": 0,
            "launch_issue": None,
            "launch_date": None,
            "accounting_scope": "locked_snapshot_only" if locked_only else "all_rows",
        }

    target_month = (reference_date_str or ledger_rows[-1].get("draw_date", ""))[:7] or "-"
    play_rows = sorted(
        [
            r for r in ledger_rows
            if r.get("play_id") == primary_play_id
            and (not locked_only or r.get("source_mode") == "locked_snapshot")
        ],
        key=lambda x: _issue_key(x.get("issue", "")),
    )

    month_rows = [r for r in play_rows if str(r.get("draw_date", "")).startswith(target_month)]
    month_cost = sum(int(r["cost_rmb"]) for r in month_rows)
    month_payout = sum(int(r["payout_rmb"]) for r in month_rows)
    month_loss = max(0, month_cost - month_payout)

    consecutive_misses = 0
    for r in reversed(play_rows):
        if int(r["hit"]) == 1:
            break
        consecutive_misses += 1

    locked_rows_count = sum(1 for r in ledger_rows if r.get("source_mode") == "locked_snapshot")
    tampered_rows_count = sum(1 for r in ledger_rows if r.get("source_mode") == "replay_snapshot_tampered")

    return {
        "target_month": target_month,
        "reference_strategy": f"model_{primary_play_id}",
        "month_cost_rmb": month_cost,
        "month_payout_rmb": month_payout,
        "month_loss_rmb": month_loss,
        "consecutive_misses": consecutive_misses,
        "locked_rows_count": locked_rows_count,
        "tampered_rows_count": tampered_rows_count,
        "launch_issue": play_rows[0].get("issue") if play_rows else None,
        "launch_date": play_rows[0].get("draw_date") if play_rows else None,
        "accounting_scope": "locked_snapshot_only" if locked_only else "all_rows",
    }
