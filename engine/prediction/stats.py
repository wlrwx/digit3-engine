from typing import Dict, List

from engine.prediction.morphology import (
    classify_combo,
    size_half_pack_key,
)
from engine.sources.draw_loader import DrawRecord

ALL_SIZE_PATTERNS = (
    "大大大", "大大小", "大小大", "大小小",
    "小大大", "小大小", "小小大", "小小小",
)


def compute_uniform_prior() -> Dict[str, float]:
    """数学硬先验：每位 0-9 各 10%，单注直选 0.1%，1/8半包理论间隔 8 期。"""
    return {
        "single_digit_prob": 0.1,
        "zhixuan_combo_prob": 0.001,
        "half_pack_prob": 0.125,
        "half_pack_theoretical_interval": 8.0,
        "zu6_theoretical_prob": 0.72,
        "zu3_theoretical_prob": 0.27,
        "leopard_theoretical_prob": 0.01,
    }


def compute_position_stats(draws: List[DrawRecord], window: int = 100) -> Dict[str, List[dict]]:
    """计算百位/十位/个位在指定窗口内的出现频率、当前遗漏、历史最大遗漏。"""
    recent = draws[-window:] if len(draws) > window else draws
    pos_names = ("百位", "十位", "个位")
    result: Dict[str, List[dict]] = {}

    for pos_idx, pos_name in enumerate(pos_names):
        rows = []
        for digit in range(10):
            freq = sum(1 for r in recent if r.digits[pos_idx] == digit)
            # 当前遗漏与历史最大遗漏基于全量历史 draws 计算
            curr_miss = 0
            for r in reversed(draws):
                if r.digits[pos_idx] == digit:
                    break
                curr_miss += 1

            max_miss = 0
            streak = 0
            for r in draws:
                if r.digits[pos_idx] == digit:
                    if streak > max_miss:
                        max_miss = streak
                    streak = 0
                else:
                    streak += 1
            if streak > max_miss:
                max_miss = streak

            rows.append({
                "digit": digit,
                "freq": freq,
                "window_rate": round(freq / len(recent), 4) if recent else 0.0,
                "current_missing": curr_miss,
                "max_missing": max_miss,
                "interval_ratio": round(curr_miss / 10.0, 2),
            })
        result[pos_name] = rows
    return result


def compute_half_pack_missing(draws: List[DrawRecord]) -> List[dict]:
    """计算 1/8 大小半包（理论间隔 8 期）的当前遗漏与间隔倍率。"""
    out = []
    for pat in ALL_SIZE_PATTERNS:
        curr_miss = 0
        for r in reversed(draws):
            if size_half_pack_key(r.digits) == pat:
                break
            curr_miss += 1

        max_miss = 0
        streak = 0
        for r in draws:
            if size_half_pack_key(r.digits) == pat:
                max_miss = max(max_miss, streak)
                streak = 0
            else:
                streak += 1
        max_miss = max(max_miss, streak)

        out.append({
            "pattern": pat,
            "current_missing": curr_miss,
            "max_missing": max_miss,
            "theoretical_interval": 8,
            "interval_ratio": round(curr_miss / 8.0, 2),
            "high_risk_flag": curr_miss >= 24,
        })
    out.sort(key=lambda x: x["interval_ratio"], reverse=True)
    return out


def summarize_recent_morphology(draws: List[DrawRecord], window: int = 30) -> dict:
    recent = draws[-window:] if len(draws) > window else draws
    if not recent:
        return {}
    classified = [classify_combo(r.digits) for r in recent]
    n = len(classified)
    return {
        "window": n,
        "zu6_ratio": round(sum(1 for c in classified if c["group_type"] == "组六") / n, 4),
        "zu3_ratio": round(sum(1 for c in classified if c["group_type"] == "组三") / n, 4),
        "leopard_ratio": round(sum(1 for c in classified if c["group_type"] == "豹子") / n, 4),
        "main_corridor_ratio": round(sum(1 for c in classified if c["is_main_corridor"]) / n, 4),
        "golden_span_ratio": round(sum(1 for c in classified if c["is_golden_span"]) / n, 4),
        "latest_draw": {
            "issue": recent[-1].issue,
            "draw_date": recent[-1].draw_date,
            "code": recent[-1].code_str,
            "trial_code": (
                f"{recent[-1].trial_d1}{recent[-1].trial_d2}{recent[-1].trial_d3}"
                if recent[-1].trial_digits is not None else None
            ),
            "morphology": classified[-1],
        },
    }
