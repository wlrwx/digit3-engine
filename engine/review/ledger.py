import csv
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

from engine.prediction.morphology import combo_group_type, is_golden_span, is_main_corridor_sum, combo_sum, combo_span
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


def load_ledger(root_dir: Path, lottery: str) -> List[dict]:
    ledger_path = root_dir / "data" / lottery / "ledger.csv"
    if not ledger_path.exists():
        return []
    with ledger_path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def settle_shadow_strategies(
    root_dir: Path,
    lottery: str,
    draws: List[DrawRecord],
    recent_n: int = 30,
) -> Dict[str, int]:
    """按近期历史开奖对标准影子策略做幂等结算，并同步记录同等注数随机机选对照。"""
    ledger_path = root_dir / "data" / lottery / "ledger.csv"
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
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

        # 影子策略1：低方差组六参考（10选5半包组六，10注20元，使用固定前5码 13568 模拟）
        strat1_key = (r.issue, "shadow_pick5_zu6")
        if strat1_key not in settled_keys:
            pick5 = {1, 3, 5, 6, 8}
            hit1 = gtype == "组六" and set(r.digits).issubset(pick5)
            payout1 = 173 if hit1 else 0
            # 同等10注组六随机机选单期理论期望盈亏（60/1000 * 173 - 20 = -9.62）
            rand_hit1 = rng.random() < 0.06
            rand_net1 = (173 if rand_hit1 else 0) - 20
            new_rows.append([
                r.issue, r.draw_date, r.code_str,
                "shadow_pick5_zu6", "10选5半包组六（预算20元）",
                10, 20, int(hit1), payout1, payout1 - 20, rand_net1,
                f"shadow-{lottery}-{r.issue}-s1", now_utc,
            ])

        # 影子策略2：双胆全拖组六（8注16元，固定双胆 3,6 模拟）
        strat2_key = (r.issue, "shadow_two_dan_zu6")
        if strat2_key not in settled_keys:
            hit2 = gtype == "组六" and {3, 6}.issubset(set(r.digits))
            payout2 = 173 if hit2 else 0
            rand_hit2 = rng.random() < 0.048
            rand_net2 = (173 if rand_hit2 else 0) - 16
            new_rows.append([
                r.issue, r.draw_date, r.code_str,
                "shadow_two_dan_zu6", "双胆全拖组六（预算16元）",
                8, 16, int(hit2), payout2, payout2 - 16, rand_net2,
                f"shadow-{lottery}-{r.issue}-s2", now_utc,
            ])

        # 影子策略3：主走廊观察（和值12-16 + 跨度3-7 组六标记，仅记录命中形态）
        strat3_key = (r.issue, "shadow_corridor_watch")
        if strat3_key not in settled_keys:
            hit3 = gtype == "组六" and is_main_corridor_sum(s) and is_golden_span(sp)
            # 按10注等效采样对比
            rand_net3 = (173 if rng.random() < 0.06 else 0) - 20
            new_rows.append([
                r.issue, r.draw_date, r.code_str,
                "shadow_corridor_watch", "主走廊形态观察（等效10注）",
                10, 20, int(hit3), 173 if hit3 else 0, (173 if hit3 else 0) - 20, rand_net3,
                f"shadow-{lottery}-{r.issue}-s3", now_utc,
            ])

    write_header = not ledger_path.exists()
    if new_rows:
        with ledger_path.open("a", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            if write_header:
                writer.writerow(LEDGER_HEADER)
            writer.writerows(new_rows)

    return {"settled_new": len(new_rows), "total_rows": len(existing) + len(new_rows)}
