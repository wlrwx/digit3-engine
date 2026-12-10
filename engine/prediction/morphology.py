from typing import Dict, List, Optional, Tuple

# 彩民圈标准形态定义
BIG_DIGITS = frozenset({5, 6, 7, 8, 9})
SMALL_DIGITS = frozenset({0, 1, 2, 3, 4})
ODD_DIGITS = frozenset({1, 3, 5, 7, 9})
EVEN_DIGITS = frozenset({0, 2, 4, 6, 8})
# 彩民圈口径：1 归为质数
PRIME_DIGITS = frozenset({1, 2, 3, 5, 7})
COMPOSITE_DIGITS = frozenset({0, 4, 6, 8, 9})
EDGE_DIGITS = frozenset({8, 9, 0, 1, 2})
MIDDLE_DIGITS = frozenset({3, 4, 5, 6, 7})

ALL_COMBOS: List[Tuple[int, int, int]] = [
    (a, b, c) for a in range(10) for b in range(10) for c in range(10)
]


def digit_size(d: int) -> str:
    return "大" if d in BIG_DIGITS else "小"


def digit_parity(d: int) -> str:
    return "单" if d in ODD_DIGITS else "双"


def digit_prime(d: int) -> str:
    return "质" if d in PRIME_DIGITS else "合"


def digit_edge_mid(d: int) -> str:
    return "边" if d in EDGE_DIGITS else "中"


def digit_road012(d: int) -> int:
    return d % 3


def combo_sum(combo: Tuple[int, int, int]) -> int:
    return combo[0] + combo[1] + combo[2]


def combo_span(combo: Tuple[int, int, int]) -> int:
    return max(combo) - min(combo)


def combo_group_type(combo: Tuple[int, int, int]) -> str:
    unique_cnt = len(set(combo))
    if unique_cnt == 1:
        return "豹子"
    if unique_cnt == 2:
        return "组三"
    return "组六"


def is_tractor(combo: Tuple[int, int, int]) -> bool:
    """定位拖拉机（顺序连续三码，不含 890/098/901/109，共 16 注：012..789 与 210..987）。"""
    a, b, c = combo
    return (b - a == 1 and c - b == 1) or (a - b == 1 and b - c == 1)


def is_group_straight(combo: Tuple[int, int, int]) -> bool:
    """组选顺子（不限位置，排序后为连续三码如 132/213，不含 890/901，共 48 注直选 / 8 注组六）。"""
    x, y, z = sorted(combo)
    return (y - x == 1) and (z - y == 1)


def is_all_same_road(combo: Tuple[int, int, int]) -> bool:
    return len({d % 3 for d in combo}) == 1


def size_half_pack_key(combo: Tuple[int, int, int]) -> str:
    """1/8 大小半包编码（如 大大小、小小大），共8种，每种125注。"""
    return "".join(digit_size(d) for d in combo)


def parity_half_pack_key(combo: Tuple[int, int, int]) -> str:
    """1/8 单双半包编码（如 单双单），共8种，每种125注。"""
    return "".join(digit_parity(d) for d in combo)


def is_main_corridor_sum(s: int) -> bool:
    """主走廊：和值 12-16 密集区。"""
    return 12 <= s <= 16


def is_extreme_sum(s: int) -> bool:
    """极端区 / 老手常杀区：和值 0-8 或 19-27。"""
    return s <= 8 or s >= 19


def is_golden_span(span: int) -> bool:
    """常规跨度区间：3-7（占全组合约七成）。"""
    return 3 <= span <= 7


def classify_combo(combo: Tuple[int, int, int]) -> Dict[str, object]:
    s = combo_sum(combo)
    sp = combo_span(combo)
    big_cnt = sum(1 for d in combo if d in BIG_DIGITS)
    odd_cnt = sum(1 for d in combo if d in ODD_DIGITS)
    prime_cnt = sum(1 for d in combo if d in PRIME_DIGITS)
    edge_cnt = sum(1 for d in combo if d in EDGE_DIGITS)
    return {
        "code": f"{combo[0]}{combo[1]}{combo[2]}",
        "sum": s,
        "sum_tail": s % 10,
        "span": sp,
        "group_type": combo_group_type(combo),
        "size_pattern": size_half_pack_key(combo),
        "size_ratio": f"{big_cnt}:{3 - big_cnt}",
        "parity_pattern": parity_half_pack_key(combo),
        "parity_ratio": f"{odd_cnt}:{3 - odd_cnt}",
        "prime_pattern": "".join(digit_prime(d) for d in combo),
        "prime_ratio": f"{prime_cnt}:{3 - prime_cnt}",
        "edge_pattern": "".join(digit_edge_mid(d) for d in combo),
        "edge_ratio": f"{edge_cnt}:{3 - edge_cnt}",
        "road_pattern": "".join(str(digit_road012(d)) for d in combo),
        "is_tractor": is_tractor(combo),
        "is_group_straight": is_group_straight(combo),
        "is_all_same_road": is_all_same_road(combo),
        "is_main_corridor": is_main_corridor_sum(s),
        "is_extreme_sum": is_extreme_sum(s),
        "is_golden_span": is_golden_span(sp),
    }


def dedupe_to_group_combos(combos: List[Tuple[int, int, int]]) -> Dict[str, object]:
    """将直选组合列表去重折叠为组六 / 组三 / 豹子注数与成本。"""
    zu6 = sorted({"".join(str(x) for x in sorted(c)) for c in combos if combo_group_type(c) == "组六"})
    zu3 = sorted({"".join(str(x) for x in sorted(c)) for c in combos if combo_group_type(c) == "组三"})
    leopard = sorted({"".join(str(x) for x in sorted(c)) for c in combos if combo_group_type(c) == "豹子"})
    group_tickets = len(zu6) + len(zu3)
    return {
        "zu6": zu6,
        "zu3": zu3,
        "leopard": leopard,
        "zu6_count": len(zu6),
        "zu3_count": len(zu3),
        "leopard_count": len(leopard),
        "group_tickets": group_tickets,
        "group_cost_rmb": group_tickets * 2,
    }


def filter_combos(
    sum_min: int = 0,
    sum_max: int = 27,
    span_min: int = 0,
    span_max: int = 9,
    allowed_group_types: Tuple[str, ...] = ("组六", "组三", "豹子"),
    kill_digits: Tuple[int, ...] = (),
    dan_digits: Tuple[int, ...] = (),
    exclude_extreme_sum: bool = False,
    big_count_allowed: Optional[Tuple[int, ...]] = None,
    odd_count_allowed: Optional[Tuple[int, ...]] = None,
    prime_count_allowed: Optional[Tuple[int, ...]] = None,
    edge_count_allowed: Optional[Tuple[int, ...]] = None,
    road_unique_allowed: Optional[Tuple[int, ...]] = None,
    exclude_tractor: bool = False,
    exclude_group_straight: bool = False,
    exclude_all_same_road: bool = False,
) -> List[Tuple[int, int, int]]:
    """按圈内全维度条件过滤全量 1,000 注组合，返回满足条件的直选注集合。"""
    kill_set = set(kill_digits)
    dan_set = set(dan_digits)
    results = []
    for combo in ALL_COMBOS:
        if kill_set and any(d in kill_set for d in combo):
            continue
        if dan_set and not dan_set.issubset(set(combo)):
            continue
        s = combo_sum(combo)
        if not (sum_min <= s <= sum_max):
            continue
        if exclude_extreme_sum and is_extreme_sum(s):
            continue
        sp = combo_span(combo)
        if not (span_min <= sp <= span_max):
            continue
        if combo_group_type(combo) not in allowed_group_types:
            continue
        if big_count_allowed is not None:
            if sum(1 for d in combo if d in BIG_DIGITS) not in big_count_allowed:
                continue
        if odd_count_allowed is not None:
            if sum(1 for d in combo if d in ODD_DIGITS) not in odd_count_allowed:
                continue
        if prime_count_allowed is not None:
            if sum(1 for d in combo if d in PRIME_DIGITS) not in prime_count_allowed:
                continue
        if edge_count_allowed is not None:
            if sum(1 for d in combo if d in EDGE_DIGITS) not in edge_count_allowed:
                continue
        if road_unique_allowed is not None:
            if len({d % 3 for d in combo}) not in road_unique_allowed:
                continue
        if exclude_tractor and is_tractor(combo):
            continue
        if exclude_group_straight and is_group_straight(combo):
            continue
        if exclude_all_same_road and is_all_same_road(combo):
            continue
        results.append(combo)
    return results
