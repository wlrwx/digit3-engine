"""各玩法返奖率（RTP）精确表：对 1000 个开奖号码逐一枚举，不靠手算。

这不是预测。每个玩法"选什么号码"不影响返奖率（对称），但**选哪种玩法、和数选哪一档**会：
- 排列3 / 福彩3D 的直选、组三、组六每 2 元期望回报相同（约 51.9%~52.0%）；
- 福彩3D 的 14 档和数奖金不均等：和数 12/15 返奖率最高（约 54.75%），13/14 约 52.5%，10/17 仅约 50.4%；
- 一部分 3D 独有玩法低于核心玩法（猜大小、猜奇偶、1D 约 50%）。
这些差异是固定的、可验证的，但**所有玩法的长期期望仍然是负的**，没有任何选法能把它变成正。

可信度分级（`verified` / `basis`）：
- `config`：奖金取自 config 的官方奖金表，规则是单一、无歧义的枚举（直选/组三/组六/和数/猜1D）。
- `rule_text`：规则由 docs/RULES_REFERENCE.md 的文字描述解释而来，存在解释空间（如通选的"任两位"、
  拖拉机的方向、包选的单注成本）。解释以"返奖率与官方整体 53% 量级自洽"为旁证，上线前应对照官方规则确认。
"""
import math
from collections import Counter
from itertools import product
from typing import Callable, Dict, List, Optional, Tuple

Draw = Tuple[int, int, int]
ALL_DRAWS: List[Draw] = list(product(range(10), repeat=3))
TICKET_COST_RMB = 2

# 拖拉机：按位严格递增或递减的连续三数（如 123 / 321），890/098/901/109 等首尾相接的不算
_TRACTOR = {
    d for d in ALL_DRAWS
    if (d[1] - d[0] == 1 and d[2] - d[1] == 1) or (d[0] - d[1] == 1 and d[1] - d[2] == 1)
}


def _count_same_positions(a: Draw, b: Draw) -> int:
    return sum(1 for x, y in zip(a, b) if x == y)


def exact_distribution(
    prize_fn: Callable[[Draw], int],
    cost: int = TICKET_COST_RMB,
    tier_fn: Optional[Callable[[Draw], Optional[str]]] = None,
) -> dict:
    """对 1000 个开奖号码逐一枚举，计算精确离散奖金分布 PMF 与各项统计指标。"""
    counts: Counter = Counter()
    for d in ALL_DRAWS:
        prize = int(prize_fn(d))
        tier = tier_fn(d) if (prize > 0 and tier_fn is not None) else None
        counts[(prize, tier)] += 1

    n = len(ALL_DRAWS)
    payout_pmf = [
        {"payout": p, "prob": round(cnt / n, 9), "tier": tier}
        for (p, tier), cnt in sorted(counts.items(), key=lambda kv: (kv[0][0], kv[0][1] or ""))
    ]
    hit_prob = sum(cnt for (p, _), cnt in counts.items() if p > 0) / n
    profit_prob = sum(cnt for (p, _), cnt in counts.items() if p > cost) / n
    exp_payout = sum(p * cnt for (p, _), cnt in counts.items()) / n
    exp_sq = sum((p * p) * cnt for (p, _), cnt in counts.items()) / n
    exact_sigma = math.sqrt(max(0.0, exp_sq - exp_payout * exp_payout))
    rtp = (exp_payout / cost) if cost > 0 else 0.0
    return {
        "payout_pmf": payout_pmf,
        "hit_prob": round(hit_prob, 6),
        "profit_prob": round(profit_prob, 6),
        "expected_payout_rmb": round(exp_payout, 4),
        "rtp": round(rtp, 4),
        "exact_sigma_rmb": round(exact_sigma, 4),
    }


def _expected(prize_fn: Callable[[Draw], int]) -> Tuple[float, float]:
    """返回 (任意奖项的中奖概率, 每注期望奖金)。"""
    dist = exact_distribution(prize_fn)
    return dist["hit_prob"], dist["expected_payout_rmb"]


def _entry(
    play_id: str,
    name: str,
    prize_fn: Callable[[Draw], int],
    basis: str,
    note: str = "",
    cost: int = TICKET_COST_RMB,
    play_type: Optional[str] = None,
    max_distinct_bets: int = 1,
    overlap_mode: str = "disjoint",
    tier_fn: Optional[Callable[[Draw], Optional[str]]] = None,
) -> dict:
    dist = exact_distribution(prize_fn, cost=cost, tier_fn=tier_fn)
    return {
        "play_id": play_id,
        "name": name,
        "cost_rmb": cost,
        "hit_prob": dist["hit_prob"],
        "profit_prob": dist["profit_prob"],
        "expected_payout_rmb": dist["expected_payout_rmb"],
        "rtp": dist["rtp"],
        "exact_sigma_rmb": dist["exact_sigma_rmb"],
        "payout_pmf": dist["payout_pmf"],
        "play_type": play_type or play_id,
        "max_distinct_bets": max_distinct_bets,
        "overlap_mode": overlap_mode,
        "basis": basis,
        "verified": basis == "config",
        "note": note,
    }


def build_rtp_table(lottery: str, lottery_cfg: dict) -> dict:
    """返回该彩种全部可枚举玩法的返奖率表（按返奖率从高到低）。"""
    prizes = lottery_cfg.get("prizes_rmb", {})
    zx, z3, z6 = int(prizes.get("zhixuan", 1040)), int(prizes.get("zu3", 346)), int(prizes.get("zu6", 173))

    def s(d: Draw) -> Tuple[int, int, int]:
        return tuple(sorted(d))  # type: ignore[return-value]

    ticket_zx = (3, 5, 7)
    ticket_z3 = (1, 1, 2)
    ticket_z6 = (1, 2, 3)

    plays: List[dict] = [
        _entry(
            "zhixuan", "直选", lambda d: zx if d == ticket_zx else 0, "config",
            note=f"三位数字及位置全对中 {zx} 元（每注 2 元）",
            play_type="zhixuan", max_distinct_bets=1000, overlap_mode="disjoint",
            tier_fn=lambda d: "zhixuan",
        ),
        _entry(
            "zu3", "组选三", lambda d: z3 if s(d) == s(ticket_z3) else 0, "config",
            note=f"含一对重复数字且顺序不限中 {z3} 元",
            play_type="zu3", max_distinct_bets=90, overlap_mode="disjoint",
            tier_fn=lambda d: "zu3",
        ),
        _entry(
            "zu6", "组选六", lambda d: z6 if s(d) == s(ticket_z6) else 0, "config",
            note=f"三位数字各不相同且顺序不限中 {z6} 元",
            play_type="zu6", max_distinct_bets=120, overlap_mode="disjoint",
            tier_fn=lambda d: "zu6",
        ),
    ]

    hezhi_rows: List[dict] = []
    best_hezhi: Optional[dict] = None
    if lottery == "fc3d":
        hz = lottery_cfg.get("hezhi_prizes_rmb", {})
        for lo in range(0, 14):
            hi = 27 - lo
            prize = int(hz.get(str(lo), 0))
            if prize <= 0:
                continue
            hz_type = "hezhi_12_15" if lo == 12 else ("hezhi_13_14" if lo == 13 else "hezhi_other")
            e = _entry(
                f"hezhi_{lo}",
                f"和数 {lo}/{hi}",
                lambda d, lo=lo, prize=prize: prize if sum(d) == lo else 0,
                "config",
                note=f"和数 {lo} 与 {hi} 对称，返奖率相同",
                play_type=hz_type,
                max_distinct_bets=2,
                overlap_mode="disjoint",
                tier_fn=lambda d, hz_type=hz_type: hz_type,
            )
            e["sum_pair"] = [lo, hi]
            e["combos_per_sum"] = sum(1 for d in ALL_DRAWS if sum(d) == lo)
            e["prize_rmb"] = prize
            hezhi_rows.append(e)
        hezhi_rows.sort(key=lambda r: (-r["rtp"], r["sum_pair"][0]))
        best_hezhi = hezhi_rows[0] if hezhi_rows else None

        # 以下由规则文字解释而来（basis = rule_text），详见模块文档
        d1 = (5, 6, 7)
        plays += [
            _entry("1d", "1D（猜一位）", lambda d: int(prizes.get("1d", 10)) if d[0] == 5 else 0, "rule_text",
                   "选一个号码对应百位", play_type="1d", max_distinct_bets=10, overlap_mode="disjoint"),
            _entry("guess_1d", "猜1D",
                   lambda d: {1: int(prizes.get("guess_1d_1", 2)), 2: int(prizes.get("guess_1d_2", 12)),
                              3: int(prizes.get("guess_1d_3", 230))}.get(d.count(5), 0), "config",
                   "已对照《中国福利彩票3D游戏规则》核实：猜中 1/2/3 位固定奖 2/12/230 元（实际开通以本省为准）",
                   play_type="guess_1d", max_distinct_bets=10, overlap_mode="overlapping",
                   tier_fn=lambda d: {1: "guess_1d_1", 2: "guess_1d_2", 3: "guess_1d_3"}.get(d.count(5))),
            _entry("2d", "2D（猜两位）",
                   lambda d: int(prizes.get("2d", 104)) if (d[0], d[1]) == (5, 6) else 0, "rule_text",
                   "两个号码对应百十位", play_type="2d", max_distinct_bets=100, overlap_mode="disjoint"),
            _entry("guess_2d_same", "猜2D·同号",
                   lambda d: int(prizes.get("guess_2d_same", 37)) if d.count(5) >= 2 else 0, "rule_text",
                   "同一数字在开奖号中至少出现两次",
                   play_type="guess_2d_same", max_distinct_bets=10, overlap_mode="overlapping"),
            _entry("guess_2d_diff", "猜2D·不同号",
                   lambda d: int(prizes.get("guess_2d_diff", 19)) if 5 in d and 6 in d else 0, "rule_text",
                   "两个不同数字都在开奖号中出现",
                   play_type="guess_2d_diff", max_distinct_bets=45, overlap_mode="overlapping"),
            _entry("tongxuan", "通选",
                   lambda d: {3: int(prizes.get("tongxuan1", 470)), 2: int(prizes.get("tongxuan2", 21))}.get(
                       _count_same_positions(d, d1), 0),
                   "rule_text",
                   "全按位对 470；恰好任意两位按位对 21。若改按“首两位或末两位”解释，返奖率仅约 42%，"
                   "与官方整体 53% 量级不自洽，故采用前者；需对照官方规则确认",
                   play_type="tongxuan", max_distinct_bets=1000, overlap_mode="overlapping"),
            _entry("guess_size", "猜大小（猜大）",
                   lambda d: int(prizes.get("guess_size", 6)) if sum(d) >= 19 else 0, "rule_text",
                   "和值 19–27 为大，0–8 为小",
                   play_type="guess_size", max_distinct_bets=2, overlap_mode="disjoint"),
            _entry("guess_parity", "猜奇偶（猜全奇）",
                   lambda d: int(prizes.get("guess_parity", 8)) if all(x % 2 == 1 for x in d) else 0, "rule_text",
                   "三位全为奇数（13579）或全为偶数（02468）即中 8 元",
                   play_type="guess_parity", max_distinct_bets=2, overlap_mode="disjoint"),
            _entry("guess_triple", "猜三同（豹子）",
                   lambda d: int(prizes.get("guess_triple", 104)) if d[0] == d[1] == d[2] else 0, "rule_text",
                   "开出任一豹子（10 注）即中。若理解为只押某一个豹子号（概率 0.1%），返奖率仅约 5%，"
                   "与官方整体 53% 量级严重不自洽，故采用前者；需对照官方规则确认",
                   play_type="guess_triple", max_distinct_bets=1, overlap_mode="single_event"),
            _entry("tractor", "拖拉机",
                   lambda d: int(prizes.get("tractor", 65)) if d in _TRACTOR else 0, "rule_text",
                   "按位严格递增或递减的连续三数共 16 注（890/098/901/109 除外）",
                   play_type="tractor", max_distinct_bets=1, overlap_mode="single_event"),
            _entry("baoxuan3", "包选3",
                   lambda d: (int(prizes.get("baoxuan3_full", 693)) if d == (1, 1, 2)
                              else int(prizes.get("baoxuan3_group", 173)) if s(d) == s((1, 1, 2)) else 0),
                   "rule_text", "单注成本按 2 元假设（规则文档未给出）；全中指与投注号码位置也一致",
                   play_type="baoxuan3", max_distinct_bets=90, overlap_mode="overlapping"),
            _entry("baoxuan6", "包选6",
                   lambda d: (int(prizes.get("baoxuan6_full", 606)) if d == (1, 2, 3)
                              else int(prizes.get("baoxuan6_group", 86)) if s(d) == s((1, 2, 3)) else 0),
                   "rule_text", "单注成本按 2 元假设（规则文档未给出）；全中指与投注号码位置也一致",
                   play_type="baoxuan6", max_distinct_bets=120, overlap_mode="overlapping"),
        ]

    plays.sort(key=lambda r: (-r["rtp"], r["play_id"]))
    core_rtp = next(p["rtp"] for p in plays if p["play_id"] == "zu6")
    return {
        "lottery": lottery,
        "plays": plays,
        "hezhi_sums": hezhi_rows,
        "best_hezhi": best_hezhi,
        "core_rtp": core_rtp,
        "max_rtp": max(r["rtp"] for r in plays + hezhi_rows),
        "min_rtp": min(r["rtp"] for r in plays + hezhi_rows),
        "disclaimer": "所有玩法的长期期望回报均为负；返奖率差异是固定的、与选号无关的结构性差异，不是预测。",
    }


def best_hezhi_sum_in_corridor(
    hezhi_prizes: Dict[str, int],
    sum_min: int,
    sum_max: int,
    tie_break_scores: Optional[Dict[int, float]] = None,
) -> Optional[int]:
    """走廊 [sum_min, sum_max] 内返奖率最高的和数（福彩3D 官方和数单注）。

    返奖率相同（如 12 与 15）时，先比 tie_break_scores（如近期频次得分，越大越优先），再取离 14 近者、再取较小者。
    """
    best: Optional[Tuple[float, float, int, int]] = None
    best_sum: Optional[int] = None
    for sm in range(sum_min, sum_max + 1):
        prize = hezhi_prizes.get(str(sm))
        if not prize:
            continue
        cnt = sum(1 for d in ALL_DRAWS if sum(d) == sm)
        rtp = cnt * int(prize) / (1000.0 * TICKET_COST_RMB)
        score = float((tie_break_scores or {}).get(sm, 0.0))
        key = (round(rtp, 9), score, -abs(sm - 14), -sm)
        if best is None or key > best:
            best, best_sum = key, sm
    return best_sum
