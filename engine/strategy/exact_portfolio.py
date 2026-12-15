"""基于 1000 个开奖号全枚举的精确组合评估、帕累托前沿与派奖门槛引擎。

核心职责：
1. 对任意玩法组合在 000-999 上做精确枚举，输出离散奖金分布 PMF（含 tier 标签）、
   命中率、净盈利概率、精确返奖率（RTP）、亏损率与精确标准差。
2. 预计算对称重叠玩法（如猜1D、猜2D同号）及官方和数精选包的多注精确覆盖表，
   供后端优化器与前端按唯一真值口径查表。
3. 生成预算内的帕累托前沿（亏损率↓、命中率↑、标准差↓）与派奖加奖门槛表。
"""

import math
from collections import Counter
from typing import Dict, List, Optional, Sequence, Tuple

from engine.strategy.play_templates import list_all_templates
from engine.strategy.rtp_table import ALL_DRAWS, TICKET_COST_RMB, build_rtp_table


def _p95_streak(event_prob: float) -> int:
    if event_prob >= 1.0:
        return 0
    if event_prob <= 0.0:
        return 9999
    return math.ceil(math.log(0.05) / math.log(1.0 - event_prob))


def evaluate_pmf(payout_pmf: List[dict], cost_rmb: int) -> dict:
    """从离散奖金分布 PMF 统一计算命中率、盈利概率、返奖率、亏损率、精确标准差与连黑预期。"""
    if cost_rmb <= 0:
        raise ValueError("cost_rmb 必须为正整数")
    hit_prob = sum(float(x["prob"]) for x in payout_pmf if float(x["payout"]) > 0)
    profit_prob = sum(float(x["prob"]) for x in payout_pmf if float(x["payout"]) > cost_rmb)
    breakeven_prob = sum(float(x["prob"]) for x in payout_pmf if float(x["payout"]) >= cost_rmb)
    exp_payout = sum(float(x["payout"]) * float(x["prob"]) for x in payout_pmf)
    exp_sq = sum((float(x["payout"]) ** 2) * float(x["prob"]) for x in payout_pmf)
    exact_sigma = math.sqrt(max(0.0, exp_sq - exp_payout * exp_payout))
    rtp = exp_payout / cost_rmb
    loss_rate = 1.0 - rtp
    return {
        "cost_rmb": int(cost_rmb),
        "hit_prob": round(hit_prob, 6),
        "profit_prob": round(profit_prob, 6),
        "breakeven_prob": round(breakeven_prob, 6),
        "expected_payout_rmb": round(exp_payout, 4),
        "expected_loss_rmb": round(cost_rmb - exp_payout, 4),
        "rtp": round(rtp, 4),
        "loss_rate": round(loss_rate, 4),
        "exact_sigma_rmb": round(exact_sigma, 4),
        "p95_max_miss": _p95_streak(hit_prob),
        "p95_max_no_profit": _p95_streak(profit_prob),
    }


def _pmf_from_records(
    records: List[Tuple[int, Optional[str], Tuple[Tuple[str, int], ...]]],
    cost_rmb: int,
    meta: Optional[dict] = None,
) -> dict:
    counts = Counter(records)
    n = len(records)
    pmf = []
    for (p, tier, tiers_key), cnt in sorted(
        counts.items(), key=lambda kv: (kv[0][0], kv[0][1] or "", kv[0][2])
    ):
        entry: dict = {"payout": int(p), "prob": round(cnt / n, 9), "tier": tier}
        if tiers_key:
            entry["tiers"] = dict(tiers_key)
        pmf.append(entry)
    metrics = evaluate_pmf(pmf, cost_rmb)
    metrics["payout_pmf"] = pmf
    if meta:
        metrics.update(meta)
    return metrics


def _pmf_from_payouts(payouts: List[int], cost_rmb: int, meta: Optional[dict] = None) -> dict:
    return _pmf_from_records([(int(p), None, ()) for p in payouts], cost_rmb, meta=meta)


def enumerate_guess_1d_pack(
    k: int,
    prizes: dict,
    uplift: Optional[dict] = None,
    digits: Optional[Sequence[int]] = None,
) -> dict:
    """精确枚举福彩3D 猜1D 选择 k 个不同数字（花费 2k 元）的完整奖金分布。"""
    if not (1 <= k <= 10):
        raise ValueError("猜1D 选码个数必须在 1..10 之间")
    chosen = tuple(digits) if digits is not None else tuple(range(k))
    if len(set(chosen)) != k:
        raise ValueError("猜1D 分号覆盖数字必须互不相同")

    up = uplift or {}
    p1 = int(prizes.get("guess_1d_1", 2)) + int(up.get("guess_1d_1", 0))
    p2 = int(prizes.get("guess_1d_2", 12)) + int(up.get("guess_1d_2", 0))
    p3 = int(prizes.get("guess_1d_3", 230)) + int(up.get("guess_1d_3", 0))
    table = {1: p1, 2: p2, 3: p3}
    tier_names = {1: "guess_1d_1", 2: "guess_1d_2", 3: "guess_1d_3"}

    records: List[Tuple[int, Optional[str], Tuple[Tuple[str, int], ...]]] = []
    for d in ALL_DRAWS:
        pay = 0
        tc: Dict[str, int] = {}
        for x in chosen:
            c = d.count(x)
            if c > 0:
                pay += table.get(c, 0)
                t = tier_names[c]
                tc[t] = tc.get(t, 0) + 1
        single_tier = next(iter(tc)) if (k == 1 and len(tc) == 1) else None
        records.append((pay, single_tier, tuple(sorted(tc.items()))))

    return _pmf_from_records(
        records,
        cost_rmb=k * TICKET_COST_RMB,
        meta={
            "play_id": f"guess_1d_{k}",
            "name": f"猜1D · {k}码覆盖（{k}注）",
            "tickets_count": k,
            "play_type": "guess_1d",
        },
    )


def enumerate_guess_2d_same_pack(k: int, prizes: dict, digits: Optional[Sequence[int]] = None) -> dict:
    """精确枚举福彩3D 猜2D·同号 选择 k 个不同数字（花费 2k 元）的奖金分布。"""
    if not (1 <= k <= 10):
        raise ValueError("猜2D·同号 选码个数必须在 1..10 之间")
    chosen = tuple(digits) if digits is not None else tuple(range(k))
    p = int(prizes.get("guess_2d_same", 37))
    payouts = [sum(p for x in chosen if d.count(x) >= 2) for d in ALL_DRAWS]
    return _pmf_from_payouts(
        payouts,
        cost_rmb=k * TICKET_COST_RMB,
        meta={
            "play_id": f"guess_2d_same_{k}",
            "name": f"猜2D·同号 {k}码（{k}注）",
            "tickets_count": k,
            "play_type": "guess_2d_same",
        },
    )


def enumerate_hezhi_pack(
    sums: Sequence[int],
    hezhi_prizes: dict,
    uplift: Optional[dict] = None,
    name: Optional[str] = None,
    pack_id: Optional[str] = None,
) -> dict:
    """精确枚举福彩3D 官方多档和数单注覆盖（每个不同和数 1 注 = 2 元）的奖金分布。"""
    unique_sums = sorted(set(int(s) for s in sums))
    if not unique_sums:
        raise ValueError("和数列表不能为空")
    up = uplift or {}

    def _sum_tier(sm: int) -> str:
        if sm in (12, 15):
            return "hezhi_12_15"
        if sm in (13, 14):
            return "hezhi_13_14"
        return "hezhi_other"

    def _sum_prize(sm: int) -> int:
        base = int(hezhi_prizes.get(str(sm), 0))
        if base <= 0:
            return 0
        return base + int(up.get(_sum_tier(sm), 0))

    prize_map = {sm: (_sum_prize(sm), _sum_tier(sm)) for sm in unique_sums}
    records: List[Tuple[int, Optional[str], Tuple[Tuple[str, int], ...]]] = []
    for d in ALL_DRAWS:
        s_val = sum(d)
        if s_val in prize_map and prize_map[s_val][0] > 0:
            records.append((prize_map[s_val][0], prize_map[s_val][1], ()))
        else:
            records.append((0, None, ()))

    cost = len(unique_sums) * TICKET_COST_RMB
    return _pmf_from_records(
        records,
        cost_rmb=cost,
        meta={
            "play_id": pack_id or f"hezhi_pack_{'_'.join(str(x) for x in unique_sums)}",
            "name": name or f"3D 官方和数 {'+'.join(str(x) for x in unique_sums)}",
            "sums": unique_sums,
            "tickets_count": len(unique_sums),
            "play_type": "hezhi_12_15" if set(unique_sums).issubset({12, 15}) else "hezhi_pack",
        },
    )


def build_coverage_tables(lottery: str, lottery_cfg: dict) -> dict:
    """为前端优选器与模拟器预计算精确分号覆盖查找表（排列3暂无重叠玩法返回空字典）。"""
    if lottery != "fc3d":
        return {}
    prizes = lottery_cfg.get("prizes_rmb", {})
    hz = lottery_cfg.get("hezhi_prizes_rmb", {})

    guess_1d_table = {str(k): enumerate_guess_1d_pack(k, prizes) for k in range(1, 11)}
    guess_2d_same_table = {str(k): enumerate_guess_2d_same_pack(k, prizes) for k in range(1, 11)}
    hezhi_packs = [
        enumerate_hezhi_pack((12,), hz, name="3D 和数 12（单点）", pack_id="hezhi_pack_12"),
        enumerate_hezhi_pack((12, 15), hz, name="3D 和数 12+15（双点最高返奖）", pack_id="hezhi_pack_12_15"),
        enumerate_hezhi_pack((12, 13, 14, 15), hz, name="3D 和数 12–15（四点主走廊）", pack_id="hezhi_pack_12_15_quad"),
        enumerate_hezhi_pack((11, 12, 13, 14, 15, 16), hz, name="3D 和数 11–16（六点宽走廊）", pack_id="hezhi_pack_11_16"),
    ]
    return {
        "guess_1d": guess_1d_table,
        "guess_2d_same": guess_2d_same_table,
        "hezhi_corridor_packs": hezhi_packs,
    }


def _apply_promo_to_pmf(payout_pmf: List[dict], uplift: dict) -> List[dict]:
    if not uplift:
        return payout_pmf
    buckets: Dict[Tuple[int, Optional[str], Tuple[Tuple[str, int], ...]], float] = {}
    for row in payout_pmf:
        tier = row.get("tier")
        tiers_dict = row.get("tiers") or {}
        if tiers_dict:
            bonus = sum(int(cnt) * int(uplift.get(t, 0)) for t, cnt in tiers_dict.items())
        else:
            bonus = int(uplift.get(tier, 0)) if tier else 0
        payout = int(row["payout"]) + (bonus if int(row["payout"]) > 0 else 0)
        tiers_key = tuple(sorted((str(k), int(v)) for k, v in tiers_dict.items()))
        key = (payout, tier, tiers_key)
        buckets[key] = buckets.get(key, 0.0) + float(row["prob"])
    out = []
    for (p, tier, tiers_key), prob in sorted(buckets.items(), key=lambda kv: (kv[0][0], kv[0][1] or "", kv[0][2])):
        item: dict = {"payout": p, "prob": round(prob, 9), "tier": tier}
        if tiers_key:
            item["tiers"] = dict(tiers_key)
        out.append(item)
    return out


def _scale_disjoint_coverage(row: dict, n_tickets: int, uplift: dict) -> dict:
    base_pmf = _apply_promo_to_pmf(row["payout_pmf"], uplift)
    scaled_pmf: List[dict] = []
    miss_prob = 1.0
    for item in base_pmf:
        if int(item["payout"]) > 0:
            p_k = float(item["prob"]) * n_tickets
            miss_prob -= p_k
            scaled_pmf.append({"payout": int(item["payout"]), "prob": round(p_k, 9), "tier": item.get("tier")})
    scaled_pmf.insert(0, {"payout": 0, "prob": round(max(0.0, miss_prob), 9), "tier": None})
    cost = n_tickets * int(row["cost_rmb"])
    metrics = evaluate_pmf(scaled_pmf, cost)
    metrics["payout_pmf"] = scaled_pmf
    return metrics


def _multiply_pmf(payout_pmf: List[dict], mult: int, base_cost: int, uplift: dict) -> dict:
    promo_pmf = _apply_promo_to_pmf(payout_pmf, uplift)
    scaled = [
        {"payout": int(item["payout"]) * mult, "prob": float(item["prob"]), "tier": item.get("tier")}
        for item in promo_pmf
    ]
    metrics = evaluate_pmf(scaled, base_cost * mult)
    metrics["payout_pmf"] = scaled
    return metrics


def mark_pareto_frontier(portfolios: List[dict]) -> List[dict]:
    """标记帕累托非支配解（目标：loss_rate ↓, hit_prob ↑, exact_sigma_rmb ↓）与三大推荐原型。"""
    for a in portfolios:
        dominated = False
        for b in portfolios:
            if b is a:
                continue
            if (
                b["loss_rate"] <= a["loss_rate"]
                and b["hit_prob"] >= a["hit_prob"]
                and b["exact_sigma_rmb"] <= a["exact_sigma_rmb"]
                and (
                    b["loss_rate"] < a["loss_rate"]
                    or b["hit_prob"] > a["hit_prob"]
                    or b["exact_sigma_rmb"] < a["exact_sigma_rmb"]
                )
            ):
                dominated = True
                break
        a["is_pareto"] = not dominated
        a["archetypes"] = []

    if portfolios:
        min_loss = min(portfolios, key=lambda c: (c["loss_rate"], -c["hit_prob"], c["exact_sigma_rmb"]))
        max_hit = max(portfolios, key=lambda c: (c["hit_prob"], -c["loss_rate"], -c["exact_sigma_rmb"]))
        low_var = min(portfolios, key=lambda c: (c["exact_sigma_rmb"], c["loss_rate"], -c["hit_prob"]))
        min_loss["archetypes"].append("min_loss")
        max_hit["archetypes"].append("max_hit")
        low_var["archetypes"].append("low_variance")
    return portfolios


def _build_candidates_for_budget(
    lottery: str,
    lottery_cfg: dict,
    budget_cap_rmb: int,
    uplift: Optional[dict] = None,
) -> List[dict]:
    up = uplift or {}
    rt = build_rtp_table(lottery, lottery_cfg)
    prizes = lottery_cfg.get("prizes_rmb", {})
    hz = lottery_cfg.get("hezhi_prizes_rmb", {})
    cands: List[dict] = []
    seen = set()

    def _add(entry: dict) -> None:
        key = (entry["cost_rmb"], entry["hit_prob"], entry["exact_sigma_rmb"], entry["rtp"])
        if key in seen or entry["cost_rmb"] > budget_cap_rmb:
            return
        seen.add(key)
        cands.append(entry)

    # 1. FC3D 精选结构覆盖包
    if lottery == "fc3d":
        for k in (1, 2, 3, 5, 10):
            if k * 2 <= budget_cap_rmb:
                p = enumerate_guess_1d_pack(k, prizes, uplift=up)
                p["id"] = p.pop("play_id")
                p["source"] = "分号覆盖"
                p["verified"] = False
                _add(p)
        for sums, name, pid in (
            ((12,), "3D 和数 12（单点）", "hezhi_pack_12"),
            ((12, 15), "3D 和数 12+15（双点最高返奖）", "hezhi_pack_12_15"),
            ((12, 13, 14, 15), "3D 和数 12–15（四点主走廊）", "hezhi_pack_12_15_quad"),
            ((11, 12, 13, 14, 15, 16), "3D 和数 11–16（六点宽走廊）", "hezhi_pack_11_16"),
        ):
            if len(sums) * 2 <= budget_cap_rmb:
                p = enumerate_hezhi_pack(sums, hz, uplift=up, name=name, pack_id=pid)
                p["id"] = p.pop("play_id")
                p["source"] = "和数精选"
                p["verified"] = True
                _add(p)

    # 2. 包号手法模板
    for tpl in list_all_templates(
        promo_uplift_zhixuan=int(up.get("zhixuan", 0)),
        promo_uplift_zu3=int(up.get("zu3", 0)),
        promo_uplift_zu6=int(up.get("zu6", 0)),
    ):
        if tpl["cost_rmb"] <= budget_cap_rmb:
            m = evaluate_pmf(tpl["payout_pmf"], tpl["cost_rmb"])
            m.update({
                "id": tpl["template_id"],
                "name": tpl["name"],
                "tickets_count": tpl["tickets_count"],
                "play_type": tpl["play_type"],
                "source": "包号手法",
                "verified": True,
                "payout_pmf": tpl["payout_pmf"],
            })
            _add(m)

    # 3. 官方单注玩法在预算内的最大有效分号覆盖（非对称重叠与单事件按 1 注或预算倍投）
    for row in rt["plays"]:
        if row["cost_rmb"] > budget_cap_rmb:
            continue
        max_n = min(budget_cap_rmb // row["cost_rmb"], int(row["max_distinct_bets"]))
        if row["overlap_mode"] == "disjoint" and max_n >= 1:
            m = _scale_disjoint_coverage(row, max_n, up)
            m.update({
                "id": f"{row['play_id']}_cov_{max_n}",
                "name": f"{row['name']}（{max_n}注覆盖）" if max_n > 1 else row["name"],
                "tickets_count": max_n,
                "play_type": row["play_type"],
                "source": "官方玩法",
                "verified": bool(row["verified"]),
            })
            _add(m)
        elif row["overlap_mode"] == "single_event":
            mult = budget_cap_rmb // row["cost_rmb"]
            m = _multiply_pmf(row["payout_pmf"], mult, row["cost_rmb"], up)
            m.update({
                "id": f"{row['play_id']}_mult_{mult}",
                "name": f"{row['name']}（{mult}倍）" if mult > 1 else row["name"],
                "tickets_count": mult,
                "play_type": row["play_type"],
                "source": "单事件倍投",
                "verified": bool(row["verified"]),
            })
            _add(m)

    return mark_pareto_frontier(cands)


def build_portfolio_optimizer(
    lottery: str,
    lottery_cfg: dict,
    budget_cap_rmb: int = 20,
    demo_uplift: Optional[dict] = None,
) -> dict:
    """生成完整组合优化数据包：预计算覆盖表 + 常规/派奖试算帕累托前沿。"""
    cands = _build_candidates_for_budget(lottery, lottery_cfg, budget_cap_rmb, uplift=None)
    cands_sorted = sorted(cands, key=lambda c: (not c["is_pareto"], c["loss_rate"], -c["hit_prob"]))

    def _pick_arch(rows: List[dict]) -> dict:
        out = {}
        for arch in ("min_loss", "max_hit", "low_variance"):
            found = next((r for r in rows if arch in r["archetypes"]), None)
            if found:
                out[arch] = {
                    "id": found["id"],
                    "name": found["name"],
                    "cost_rmb": found["cost_rmb"],
                    "hit_prob": found["hit_prob"],
                    "profit_prob": found["profit_prob"],
                    "rtp": found["rtp"],
                    "loss_rate": found["loss_rate"],
                    "exact_sigma_rmb": found["exact_sigma_rmb"],
                }
        return out

    promo_cands = (
        _build_candidates_for_budget(lottery, lottery_cfg, budget_cap_rmb, uplift=demo_uplift)
        if demo_uplift
        else []
    )
    return {
        "budget_cap_rmb": budget_cap_rmb,
        "coverage_tables": build_coverage_tables(lottery, lottery_cfg),
        "candidates": cands_sorted,
        "recommended": _pick_arch(cands),
        "promo_recommended": _pick_arch(promo_cands) if promo_cands else {},
    }


def compute_promo_thresholds(
    lottery: str,
    lottery_cfg: dict,
    demo_uplift: Optional[dict] = None,
) -> List[dict]:
    """计算主要玩法达到 60%/75%/90%/100%(回本) RTP 所需的单次命中统一加奖门槛。"""
    up = demo_uplift or {}
    rt = build_rtp_table(lottery, lottery_cfg)
    by_id = {p["play_id"]: p for p in rt["plays"]}
    hz_by_id = {h["play_id"]: h for h in rt.get("hezhi_sums", [])}

    targets: List[dict] = [by_id["zu6"], by_id["zu3"], by_id["zhixuan"]]
    if lottery == "fc3d":
        for key in ("hezhi_12", "hezhi_13"):
            if key in hz_by_id:
                targets.append(hz_by_id[key])
        if "guess_1d" in by_id:
            targets.append(by_id["guess_1d"])

    rows: List[dict] = []
    for item in targets:
        cost = int(item["cost_rmb"])
        p_hit = float(item["hit_prob"])
        base_exp = float(item["expected_payout_rmb"])
        base_rtp = float(item["rtp"])
        ptype = item["play_type"]
        demo_bonus = int(up.get(ptype, 0))
        demo_rtp = round((base_exp + p_hit * demo_bonus) / cost, 4)

        def _req(target_rtp: float, cost: int = cost, base_exp: float = base_exp, p_hit: float = p_hit) -> float:
            return round(max(0.0, (cost * target_rtp - base_exp) / p_hit), 2)

        rows.append({
            "play_id": item["play_id"],
            "name": item["name"],
            "play_type": ptype,
            "cost_rmb": cost,
            "hit_prob": p_hit,
            "base_expected_payout_rmb": base_exp,
            "base_rtp": base_rtp,
            "demo_uplift_rmb": demo_bonus,
            "demo_rtp": demo_rtp,
            "uplift_for_rtp_60": _req(0.60),
            "uplift_for_rtp_75": _req(0.75),
            "uplift_for_rtp_90": _req(0.90),
            "uplift_for_rtp_100": _req(1.00),
            "note": (
                "按全命中率 27.1% 计算统一加奖（若仅给出现3次加奖，回本需 +1070 元）"
                if item["play_id"] == "guess_1d"
                else ""
            ),
        })
    return rows
