"""开奖前锁盘预测记录与开奖后逐期复盘档案模块。

严格基于 data/<lottery>/snapshots/*.json 的不可变开奖前锁盘文件构建：
- 未开奖期标注为 PENDING_DRAW（已锁盘待开奖），完整展示锁定的五大玩法号码与 SHA-256 指纹；
- 已开奖期标注为 SETTLED（已开奖复盘），核验 SHA-256 完整性、逐项核算五大玩法命中与盈亏，
  并输出客观的形态/和值/跨度/胆码/按位偏差复盘摘要。
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Set

from engine.integrity.lock_chain import list_snapshots, verify_snapshot_integrity
from engine.prediction.morphology import (
    combo_group_type,
    combo_span,
    combo_sum,
    is_golden_span,
    is_main_corridor_sum,
)
from engine.review.ledger import PLAY_META, PLAY_ORDER
from engine.sources.draw_loader import DrawRecord
from engine.strategy.prizes import effective_prize, promo_uplift_for_draw

BEIJING_TZ = timezone(timedelta(hours=8))


def _utc_iso_to_beijing(utc_iso: str) -> str:
    raw = (utc_iso or "").strip()
    if not raw:
        return "-"
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S CST")
    except ValueError:
        return raw


def _infer_dan_codes(dantuo_numbers: List[str]) -> List[int]:
    """从锁盘胆拖展开号中反推双胆（所有组合共同包含的数字）。"""
    if not dantuo_numbers:
        return []
    common: Optional[Set[int]] = None
    for code in dantuo_numbers:
        ds = {int(ch) for ch in str(code) if ch.isdigit()}
        common = ds if common is None else (common & ds)
    return sorted(common) if common else []


def _infer_base_digits(zu6_numbers: List[str]) -> List[int]:
    """从锁盘组六复式展开号中反推全部基码。"""
    digits: Set[int] = set()
    for code in zu6_numbers:
        for ch in str(code):
            if ch.isdigit():
                digits.add(int(ch))
    return sorted(digits)


def _check_play_hit(play_id: str, numbers: List[str], actual: DrawRecord) -> Optional[str]:
    """若命中返回具体命中的锁盘号码字符串，否则返回 None。"""
    sorted_code = "".join(str(x) for x in sorted(actual.digits))
    gt = combo_group_type(actual.digits)
    if play_id == "zhixuan":
        return actual.code_str if actual.code_str in numbers else None
    if play_id in ("hezhi", "dantuo", "zu6"):
        return sorted_code if (gt == "组六" and sorted_code in numbers) else None
    if play_id == "zu3":
        return sorted_code if (gt == "组三" and sorted_code in numbers) else None
    return None


def _build_postmortem(plays: Dict[str, dict], actual: DrawRecord, settled_plays: Dict[str, dict]) -> dict:
    """生成客观、可核对的逐期形态与选号偏差复盘。"""
    actual_sum = combo_sum(actual.digits)
    actual_span = combo_span(actual.digits)
    actual_gt = combo_group_type(actual.digits)
    actual_digit_set = set(actual.digits)

    dan_codes = _infer_dan_codes(list(plays.get("dantuo", {}).get("numbers", [])))
    dan_matched = sorted(set(dan_codes) & actual_digit_set)

    zu6_base = _infer_base_digits(list(plays.get("zu6", {}).get("numbers", [])))
    base_matched = sorted(set(zu6_base) & actual_digit_set)

    zx_numbers = list(plays.get("zhixuan", {}).get("numbers", []))
    max_pos_hits = 0
    best_zx_code = "-"
    for code in zx_numbers:
        if len(code) != 3 or not code.isdigit():
            continue
        pos_hits = sum(1 for i in range(3) if int(code[i]) == actual.digits[i])
        if pos_hits > max_pos_hits:
            max_pos_hits = pos_hits
            best_zx_code = code

    hit_play_names = [
        settled_plays[pid]["name"]
        for pid in PLAY_ORDER
        if pid in settled_plays and settled_plays[pid]["hit"]
    ]

    parts: List[str] = [
        f"实际开奖 {actual.code_str}（{actual_gt}，和值 {actual_sum}，跨度 {actual_span}）。"
    ]
    if hit_play_names:
        parts.append(f"本期命中：{'、'.join(hit_play_names)}。")
    else:
        parts.append("本期五大玩法均未命中。")

    if actual_gt != "组六":
        parts.append(f"因实际开出{actual_gt}，组六/胆拖/和值组六三项方案结构性不覆盖。")
    if dan_codes:
        parts.append(
            f"不定位双胆 {dan_codes} 命中 {len(dan_matched)}/2 码"
            + (f"（{dan_matched}）" if dan_matched else "")
            + "；"
        )
    if zu6_base:
        parts.append(
            f"组六5码池 {zu6_base} 覆盖开奖去重数字 {len(base_matched)}/{len(actual_digit_set)} 码；"
        )
    parts.append(
        f"直选5注最多按位对中 {max_pos_hits}/3 位"
        + (f"（最接近 {best_zx_code}）" if max_pos_hits > 0 else "")
        + "。"
    )

    return {
        "actual_code": actual.code_str,
        "draw_date": actual.draw_date,
        "actual_sum": actual_sum,
        "actual_span": actual_span,
        "actual_group_type": actual_gt,
        "sum_in_corridor": is_main_corridor_sum(actual_sum),
        "span_in_golden": is_golden_span(actual_span),
        "dan_codes": dan_codes,
        "dan_matched": dan_matched,
        "zu6_base_digits": zu6_base,
        "base_digits_matched": base_matched,
        "zhixuan_max_pos_hits": max_pos_hits,
        "zhixuan_closest_code": best_zx_code,
        "hit_plays_count": len(hit_play_names),
        "summary_text": "".join(parts),
    }


def _settle_structural_play(
    sp_id: str,
    sp_obj: dict,
    actual: DrawRecord,
    lottery_cfg: Optional[dict],
    promo_cfg: Optional[dict],
) -> dict:
    cost = int(sp_obj.get("cost_rmb", 0))
    tickets = int(sp_obj.get("tickets_count", 0))
    uplift = promo_uplift_for_draw(promo_cfg, actual.issue, actual.is_promo)
    payout = 0
    hit_code = None

    if sp_id in ("fc3d_hezhi_opt", "fc3d_hezhi_quad"):
        sums = [int(s) for s in sp_obj.get("target_sums", [])]
        actual_sum = combo_sum(actual.digits)
        if actual_sum in sums:
            hz_map = (lottery_cfg or {}).get("hezhi_prizes_rmb") or {"12": 15, "13": 14, "14": 14, "15": 15}
            base = int(hz_map.get(str(actual_sum), 0))
            tier_key = "hezhi_12_15" if actual_sum in (12, 15) else ("hezhi_13_14" if actual_sum in (13, 14) else "hezhi_other")
            payout = base + int(uplift.get(tier_key, 0))
            hit_code = f"和{actual_sum}"
    elif sp_id in ("fc3d_guess1d_3", "fc3d_guess1d_1"):
        digits = [int(d) for d in sp_obj.get("digits", [])]
        prizes = (lottery_cfg or {}).get("prizes_rmb") or {}
        table = {
            1: int(prizes.get("guess_1d_1", 2)) + int(uplift.get("guess_1d_1", 0)),
            2: int(prizes.get("guess_1d_2", 12)) + int(uplift.get("guess_1d_2", 0)),
            3: int(prizes.get("guess_1d_3", 230)) + int(uplift.get("guess_1d_3", 0)),
        }
        matched = []
        for x in digits:
            cnt = actual.digits.count(x)
            if cnt > 0:
                payout += table.get(cnt, 0)
                matched.append(str(x))
        hit_code = ",".join(matched) if matched else None
    elif sp_id == "pl3_zu6_light":
        sorted_code = "".join(str(x) for x in sorted(actual.digits))
        if combo_group_type(actual.digits) == "组六" and sorted_code in sp_obj.get("numbers", []):
            payout = effective_prize("zu6", 173, actual.is_promo, actual.issue, promo_cfg)
            hit_code = sorted_code

    return {
        "play_id": sp_id,
        "name": sp_obj.get("name", sp_id),
        "tickets_count": tickets,
        "cost_rmb": cost,
        "hit": payout > 0,
        "hit_code": hit_code,
        "payout_rmb": payout,
        "net_rmb": payout - cost,
    }


def build_forecast_archive(
    root_dir: Path,
    lottery: str,
    draws: List[DrawRecord],
    promo_cfg: Optional[dict] = None,
    lottery_cfg: Optional[dict] = None,
) -> Dict[str, object]:
    """构建全量不可变锁盘预测记录与已开奖复盘档案（按期号倒序，不截断锁盘号码）。"""
    draws_by_issue = {d.issue: d for d in draws}
    snapshots = list_snapshots(root_dir, lottery)

    records: List[dict] = []
    per_play_agg: Dict[str, dict] = {
        pid: {
            "play_id": pid,
            "name": PLAY_META[pid][0],
            "settled_issues": 0,
            "hits": 0,
            "total_cost_rmb": 0,
            "total_payout_rmb": 0,
            "net_rmb": 0,
            "roi": 0.0,
        }
        for pid in PLAY_ORDER
    }

    settled_count = 0
    pending_count = 0
    tampered_count = 0

    for snap in reversed(snapshots):
        issue = str(snap.get("target_issue", ""))
        integrity_ok = verify_snapshot_integrity(snap)
        if not integrity_ok:
            tampered_count += 1

        strategies = snap.get("strategies", {})
        raw_plays = strategies.get("plays", {}) if isinstance(strategies, dict) else {}
        raw_structural = strategies.get("structural_plays", {}) if isinstance(strategies, dict) else {}
        actual = draws_by_issue.get(issue)

        play_entries: Dict[str, dict] = {}
        for pid in PLAY_ORDER:
            if pid not in raw_plays:
                continue
            pobj = raw_plays[pid]
            label, base_prize_rmb, _ = PLAY_META[pid]
            numbers = list(pobj.get("numbers", []))
            tickets = int(pobj.get("tickets_count", len(numbers)))
            cost = int(pobj.get("cost_rmb", tickets * 2))

            if actual is not None:
                prize_rmb = effective_prize(pid, base_prize_rmb, actual.is_promo, actual.issue, promo_cfg)
                hit_code = _check_play_hit(pid, numbers, actual)
                hit = hit_code is not None
                payout = prize_rmb if hit else 0
                net = payout - cost
                if integrity_ok:
                    agg = per_play_agg[pid]
                    agg["settled_issues"] += 1
                    agg["hits"] += int(hit)
                    agg["total_cost_rmb"] += cost
                    agg["total_payout_rmb"] += payout
                    agg["net_rmb"] += net
                play_entries[pid] = {
                    "play_id": pid,
                    "name": label,
                    "numbers": numbers,
                    "tickets_count": tickets,
                    "cost_rmb": cost,
                    "hit": hit,
                    "hit_code": hit_code,
                    "payout_rmb": payout,
                    "net_rmb": net,
                }
            else:
                play_entries[pid] = {
                    "play_id": pid,
                    "name": label,
                    "numbers": numbers,
                    "tickets_count": tickets,
                    "cost_rmb": cost,
                    "hit": None,
                    "hit_code": None,
                    "payout_rmb": None,
                    "net_rmb": None,
                }

        if not integrity_ok:
            status = "TAMPERED"
        elif actual is not None:
            status = "SETTLED"
            settled_count += 1
        else:
            status = "PENDING_DRAW"
            pending_count += 1

        postmortem = (
            _build_postmortem(raw_plays, actual, play_entries)
            if actual is not None
            else None
        )

        structural_entries: Dict[str, dict] = {}
        if isinstance(raw_structural, dict):
            for sp_id, sp_obj in raw_structural.items():
                if actual is not None:
                    structural_entries[sp_id] = _settle_structural_play(
                        sp_id, sp_obj, actual, lottery_cfg, promo_cfg
                    )
                else:
                    structural_entries[sp_id] = {
                        "play_id": sp_id,
                        "name": sp_obj.get("name", sp_id),
                        "tickets_count": int(sp_obj.get("tickets_count", 0)),
                        "cost_rmb": int(sp_obj.get("cost_rmb", 0)),
                        "hit": None,
                        "hit_code": None,
                        "payout_rmb": None,
                        "net_rmb": None,
                    }

        records.append({
            "issue": issue,
            "status": status,
            "integrity_ok": integrity_ok,
            "locked_at_utc": snap.get("locked_at_utc", ""),
            "locked_at_beijing": _utc_iso_to_beijing(str(snap.get("locked_at_utc", ""))),
            "sha256": snap.get("sha256", ""),
            "actual_draw": (
                {
                    "issue": actual.issue,
                    "draw_date": actual.draw_date,
                    "code": actual.code_str,
                    "sales_rmb": actual.sales_rmb,
                }
                if actual is not None
                else None
            ),
            "plays": play_entries,
            "structural_plays": structural_entries,
            "postmortem": postmortem,
        })

    for pid in PLAY_ORDER:
        agg = per_play_agg[pid]
        if agg["total_cost_rmb"] > 0:
            agg["roi"] = round(agg["net_rmb"] / agg["total_cost_rmb"], 4)

    latest_settled = next((r for r in records if r["status"] == "SETTLED"), None)

    return {
        "total_locked_issues": len(records),
        "settled_locked_issues": settled_count,
        "pending_locked_issues": pending_count,
        "tampered_locked_issues": tampered_count,
        "per_play_locked_stats": per_play_agg,
        "latest_settled": latest_settled,
        "records": records,
    }
