"""用完整历史检验常见选号方法。每期只使用该期之前的开奖；结果写入 web/data/。"""

from __future__ import annotations

import csv
import json
import math
import random
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WARMUP = 1000  # 回测起点：前 1000 期只用来积累统计
RANDOM_HIT = 0.3  # 每位选 3 个数
CHI2_95_DF9 = 16.919
MIN_RULE_SAMPLES = 100
TOP_RULES = 20
OMISSION_BUCKETS = [(0, 0), (1, 3), (4, 9), (10, 19), (20, 29), (30, 39), (40, None)]


def load(lottery: str, root: Path = ROOT) -> list[tuple[str, date, tuple[int, int, int]]]:
    path = root / "research" / "history" / f"{lottery}.csv"
    with path.open(encoding="utf-8") as f:
        return [
            (r["issue"], date.fromisoformat(r["draw_date"]), (int(r["d1"]), int(r["d2"]), int(r["d3"])))
            for r in csv.DictReader(f)
        ]


def walk(draws):
    """逐期产出 (t, 出现次数前缀, 上次出现位置, 转移计数)，均只含 t 之前的信息。"""
    counts = [[0] * 10 for _ in range(3)]
    last = [[-1] * 10 for _ in range(3)]
    trans = [[[1] * 10 for _ in range(10)] for _ in range(3)]
    prefix = []
    previous = None
    for t, (_, _, nums) in enumerate(draws):
        prefix.append([row[:] for row in counts])
        yield t, prefix, last, trans, previous
        for p, d in enumerate(nums):
            counts[p][d] += 1
            last[p][d] = t
            if previous is not None:
                trans[p][previous[p]][d] += 1
        previous = nums


def strategy_table(draws, seed: int = 20261224):
    windows = (10, 30, 50, 100, 300, 1000)
    names = [f"热号（近{n}期）" for n in windows] + [f"冷号（近{n}期）" for n in windows]
    names += ["热号（全历史）", "冷号（全历史）", "追遗漏最大", "追最近开出", "按上期转移"]
    hits = dict.fromkeys(names, 0)
    straight = dict.fromkeys(names, 0)
    rng = random.Random(seed)

    for t, prefix, last, trans, previous in walk(draws):
        if t < WARMUP:
            continue
        nums = draws[t][2]
        jitter = [[rng.random() for _ in range(10)] for _ in range(3)]
        matched = dict.fromkeys(names, 0)
        for p in range(3):
            total = prefix[t][p]
            scores = {}
            for n in windows:
                recent = [total[d] - prefix[t - n][p][d] for d in range(10)]
                scores[f"热号（近{n}期）"] = recent
                scores[f"冷号（近{n}期）"] = [-v for v in recent]
            scores["热号（全历史）"] = total
            scores["冷号（全历史）"] = [-v for v in total]
            gap = [t - last[p][d] for d in range(10)]
            scores["追遗漏最大"] = gap
            scores["追最近开出"] = [-v for v in gap]
            row = trans[p][previous[p]]
            scores["按上期转移"] = [v / sum(row) for v in row]
            for name, score in scores.items():
                pick = sorted(range(10), key=lambda d: (score[d], jitter[p][d]), reverse=True)[:3]
                if nums[p] in pick:
                    hits[name] += 1
                    matched[name] += 1
        for name in names:
            straight[name] += matched[name] == 3

    periods = len(draws) - WARMUP
    trials = periods * 3
    rows = []
    for name in names:
        rate = hits[name] / trials
        z = (rate - RANDOM_HIT) / math.sqrt(RANDOM_HIT * (1 - RANDOM_HIT) / trials)
        rows.append({"name": name, "hit": rate, "z": z, "straight27": straight[name] / periods})
    rows.sort(key=lambda r: r["hit"], reverse=True)
    return periods, rows


def omission_table(draws):
    seen = [0] * len(OMISSION_BUCKETS)
    hit = [0] * len(OMISSION_BUCKETS)
    for t, _, last, _, _ in walk(draws):
        if t < 200:
            continue
        for p in range(3):
            for d in range(10):
                gap = t - last[p][d] - 1
                for i, (lo, hi) in enumerate(OMISSION_BUCKETS):
                    if gap >= lo and (hi is None or gap <= hi):
                        seen[i] += 1
                        hit[i] += draws[t][2][p] == d
                        break
    labels = [str(lo) if lo == hi else (f"{lo} 以上" if hi is None else f"{lo}–{hi}") for lo, hi in OMISSION_BUCKETS]
    return [{"gap": label, "samples": n, "next_hit": h / n} for label, n, h in zip(labels, seen, hit)]


def popcount(mask: int) -> int:
    return bin(mask).count("1")  # int.bit_count 需要 3.10，项目支持 3.9


def mine_rules(draws):
    """批量生成“条件 → 某位出某数”规则：前半段挑最好的，后半段检验。"""
    n = len(draws)
    features: dict[str, int] = {}  # 名称 -> 位掩码（第 t 位表示第 t 期条件成立）
    outcome = [[0] * 10 for _ in range(3)]

    def mark(name, t):
        features[name] = features.get(name, 0) | (1 << t)

    for t, _, last, _, previous in walk(draws):
        issue, day, nums = draws[t]
        for p, d in enumerate(nums):
            outcome[p][d] |= 1 << t
        mark(f"星期{day.isoweekday()}", t)
        mark(f"期号尾数为{issue[-1]}", t)
        if previous is None:
            continue
        total, span = sum(previous), max(previous) - min(previous)
        mark(f"上期和值为{total}", t)
        mark(f"上期和尾为{total % 10}", t)
        mark(f"上期跨度为{span}", t)
        for p in range(3):
            mark(f"上期第{p + 1}位为{previous[p]}", t)
            if t >= 2:
                mark(f"上上期第{p + 1}位为{draws[t - 2][2][p]}", t)
            for d in range(10):
                for k in (5, 10, 20, 30):
                    if t - last[p][d] >= k:
                        mark(f"第{p + 1}位的{d}遗漏达{k}期", t)

    half = n // 2
    first_mask = ((1 << half) - 1) & ~((1 << 100) - 1)
    second_mask = ((1 << n) - 1) & ~((1 << half) - 1)
    rules = []
    for name in sorted(features):
        a = features[name] & first_mask
        size = popcount(a)
        if size < MIN_RULE_SAMPLES:
            continue
        b = features[name] & second_mask
        for p in range(3):
            for d in range(10):
                rate = popcount(a & outcome[p][d]) / size
                z = (rate - 0.1) / math.sqrt(0.09 / size)
                after = popcount(b & outcome[p][d]) / popcount(b) if b else None
                rules.append((z, f"{name} → 第{p + 1}位出{d}", rate, after))
    rules.sort(key=lambda r: (-r[0], r[1]))
    top = rules[:TOP_RULES]
    checked = [r[3] for r in top if r[3] is not None]
    return {
        "rules": len(rules),
        "top_n": len(top),
        "first_half": math.fsum(r[2] for r in top) / len(top),
        "second_half": math.fsum(checked) / len(checked),
        "examples": [{"rule": r[1], "first_half": r[2], "second_half": r[3]} for r in top[:5]],
    }


def digit_frequency(draws):
    n = len(draws)
    positions = []
    for p in range(3):
        counts = [0] * 10
        for _, _, nums in draws:
            counts[nums[p]] += 1
        chi2 = math.fsum((c - n / 10) ** 2 / (n / 10) for c in counts)
        positions.append({"share": [c / n for c in counts], "chi2": chi2})
    return positions


def analyse(lottery: str, root: Path = ROOT) -> dict:
    draws = load(lottery, root)
    positions = digit_frequency(draws)
    periods, strategies = strategy_table(draws)
    best = math.prod(max(p["share"]) for p in positions)
    return {
        "draws": len(draws),
        "first_date": draws[0][1].isoformat(),
        "last_date": draws[-1][1].isoformat(),
        "positions": positions,
        "chi2_critical": CHI2_95_DF9,
        "hindsight_straight_rtp": best * 1000 * 0.52,  # 直选 2 元中 1040 元
        "backtest_periods": periods,
        "random_hit": RANDOM_HIT,
        "strategies": strategies,
        "omission": omission_table(draws),
        "mining": mine_rules(draws),
    }


def main() -> None:
    result = {name: analyse(name) for name in ("pl3", "fc3d")}
    out = ROOT / "web" / "data" / "selection_backtest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
