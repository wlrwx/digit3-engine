"""冻结实验模块（EXP-01 / EXP-02 / EXP-03 / EXP-04）。

纪律：判据先冻结、运行中不改标准、失败实验永久留档。
统计原语统一来自 engine.backtest.statistics，避免多处实现导致口径漂移。
"""

import json
import random
from pathlib import Path
from typing import Dict, List

from engine.backtest.statistics import (
    benjamini_hochberg,
    binomial_pmf,
    chi2_survival_p,
    clopper_pearson_ci,
    contingency_chi2,
    holm_bonferroni,
    longest_run_at_least_prob,
    two_sided_binomial_p,
)
from engine.prediction.morphology import (
    combo_group_type,
    combo_span,
    combo_sum,
    digit_size,
    size_half_pack_key,
)
from engine.sources.draw_loader import DrawRecord

# 兼容既有调用方（tests / 外部脚本）的私有名
_two_sided_binomial_p = two_sided_binomial_p

# EXP-02 使用的 1/8 大小半包参数（单期 125 注直选 = 250 元，命中 1040 元）
HALF_PACK_TICKETS = 125
HALF_PACK_COST_RMB = 250
HALF_PACK_PRIZE_RMB = 1040
HALF_PACK_HIT_PROB = 0.125
HALF_PACK_THEORETICAL_ROI = round(HALF_PACK_HIT_PROB * HALF_PACK_PRIZE_RMB / HALF_PACK_COST_RMB - 1.0, 4)


def load_experiments_config(root_dir: Path) -> dict:
    with (root_dir / "config" / "experiments.json").open("r", encoding="utf-8") as f:
        return json.load(f)


def run_exp01_trial_code(draws: List[DrawRecord], min_samples: int = 200) -> Dict[str, object]:
    """EXP-01：检验福彩3D官方试机号与正选号是否存在超越随机先验的重现率，并校验前后半段方向一致性。

    数据源说明：福彩官网 findDrawNotice 接口与 500.com 历史表格均不返回试机号字段，
    因此在未接入第三方试机号源之前，本实验处于 BLOCKED_NO_DATA_SOURCE（无法启动）状态，
    不再以 ACCUMULATING 伪装成"正在累积样本"。
    """
    valid = [r for r in draws if r.trial_digits is not None]
    n = len(valid)

    # 精确计算均匀先验下 1000 种试机号至少命中 1 个正选数字的理论期望概率
    total_prob = 0.0
    for a in range(10):
        for b in range(10):
            for c in range(10):
                u = len({a, b, c})
                total_prob += 1.0 - ((10 - u) / 10.0) ** 3
    uniform_expected = total_prob / 1000.0

    if n == 0:
        return {
            "id": "EXP-01",
            "name": "福彩3D官方试机号相关性检验",
            "sample_issues": 0,
            "min_sample_issues": min_samples,
            "hits": 0,
            "hit_rate": 0.0,
            "hit_rate_ci95": [0.0, 1.0],
            "first_half_rate": 0.0,
            "second_half_rate": 0.0,
            "split_consistent": False,
            "uniform_baseline_rate": round(uniform_expected, 4),
            "two_sided_p_value": 1.0,
            "test_method": "exact_binomial",
            "data_source_available": False,
            "verdict": "BLOCKED_NO_DATA_SOURCE",
            "note": (
                "无法启动：福彩官网接口与 500.com 辅源均不提供试机号字段，draws.csv 的 trial_d1~d3 全为空。"
                "在接入真实试机号数据源之前，本实验不产生任何结论（既不拒绝也不晋级），严禁据此宣称任何特征已被验证。"
            ),
        }

    hit_flags = [
        1 if len(set(r.digits) & set(r.trial_digits or ())) >= 1 else 0
        for r in valid
    ]
    hits = sum(hit_flags)
    hit_rate = hits / n
    p_val = two_sided_binomial_p(hits, n, uniform_expected)
    ci_lo, ci_hi = clopper_pearson_ci(hits, n)

    # 前后半段独立时间切分窗口方向一致性校验
    mid = n // 2
    first_half_rate = (sum(hit_flags[:mid]) / mid) if mid > 0 else 0.0
    second_half_rate = (sum(hit_flags[mid:]) / (n - mid)) if (n - mid) > 0 else 0.0
    split_consistent = (
        mid >= 30
        and first_half_rate > uniform_expected
        and second_half_rate > uniform_expected
    )

    if n < min_samples:
        verdict = "ACCUMULATING"
        note = f"当前有效试机号样本 {n} 期，低于冻结阈值 {min_samples} 期，继续累积中。"
    elif p_val < 0.01 and hit_rate > uniform_expected and split_consistent:
        verdict = "CANDIDATE_FOR_SPLIT_CHECK"
        note = "全样本精确二项检验显著且前后半段窗口方向一致，允许进入下一阶段特征复核。"
    else:
        verdict = "REJECTED_NO_EDGE"
        note = (
            f"未通过双侧精确检验或前后窗口一致性校验（前半段 {first_half_rate*100:.1f}% / 后半段 {second_half_rate*100:.1f}%），"
            "定性为无效预测特征，仅作展示不加权。"
        )

    return {
        "id": "EXP-01",
        "name": "福彩3D官方试机号相关性检验",
        "sample_issues": n,
        "min_sample_issues": min_samples,
        "hits": hits,
        "hit_rate": round(hit_rate, 4),
        "hit_rate_ci95": [ci_lo, ci_hi],
        "first_half_rate": round(first_half_rate, 4),
        "second_half_rate": round(second_half_rate, 4),
        "split_consistent": split_consistent,
        "uniform_baseline_rate": round(uniform_expected, 4),
        "two_sided_p_value": p_val,
        "test_method": "exact_binomial",
        "data_source_available": True,
        "verdict": verdict,
        "note": note,
    }


def run_exp02_half_pack_chase(
    draws: List[DrawRecord],
    trigger_ratio: float = 3.0,
    min_samples: int = 200,
    circuit_breaker_miss: int = 8,
) -> Dict[str, object]:
    """EXP-02：1/8大小半包（理论间隔8期）间隔倍率>=3.0追杀压力测试。

    裁决拆成两个独立维度，避免"高风险"与"无统计优势"混成一个不可证伪的结论：
    - stat_verdict：命中率是否显著偏离理论 0.125（精确二项检验，p<0.01）
    - risk_verdict：是否触发连黑熔断（>=circuit_breaker_miss 期）
    """
    n = len(draws)
    patterns = ("大大大", "大大小", "大小大", "大小小", "小大大", "小大小", "小小大", "小小小")
    miss_counter = {p: 0 for p in patterns}

    active_target = None
    total_bets = 0
    total_cost = 0
    total_payout = 0
    curr_miss_streak = 0
    max_miss_streak = 0
    circuit_breaker_hits = 0
    cum_net = 0
    peak_net = 0
    max_drawdown = 0
    hits = 0

    for r in draws:
        actual_pat = size_half_pack_key(r.digits)

        if active_target is not None:
            total_bets += 1
            total_cost += HALF_PACK_COST_RMB
            if actual_pat == active_target:
                total_payout += HALF_PACK_PRIZE_RMB
                cum_net += (HALF_PACK_PRIZE_RMB - HALF_PACK_COST_RMB)
                hits += 1
                curr_miss_streak = 0
                active_target = None
            else:
                cum_net -= HALF_PACK_COST_RMB
                curr_miss_streak += 1
                if curr_miss_streak == circuit_breaker_miss:
                    circuit_breaker_hits += 1
                max_miss_streak = max(max_miss_streak, curr_miss_streak)

            peak_net = max(peak_net, cum_net)
            max_drawdown = max(max_drawdown, peak_net - cum_net)

        for p in patterns:
            if p == actual_pat:
                miss_counter[p] = 0
            else:
                miss_counter[p] += 1

        if active_target is None:
            threshold = int(round(8 * trigger_ratio))
            over = [(p, m) for p, m in miss_counter.items() if m >= threshold]
            if over:
                over.sort(key=lambda x: x[1], reverse=True)
                active_target = over[0][0]

    roi = (total_payout - total_cost) / total_cost if total_cost > 0 else 0.0
    p_val = two_sided_binomial_p(hits, total_bets, HALF_PACK_HIT_PROB) if total_bets > 0 else 1.0
    ci_lo, ci_hi = clopper_pearson_ci(hits, total_bets) if total_bets > 0 else (0.0, 1.0)

    rng = random.Random(20261209)
    mc_rois = []
    if total_bets > 0:
        for _ in range(500):
            mc_hits = sum(1 for _ in range(total_bets) if rng.random() < HALF_PACK_HIT_PROB)
            mc_roi = (mc_hits * HALF_PACK_PRIZE_RMB - total_bets * HALF_PACK_COST_RMB) / (
                total_bets * HALF_PACK_COST_RMB
            )
            mc_rois.append(mc_roi)
    mc_avg_roi = sum(mc_rois) / len(mc_rois) if mc_rois else HALF_PACK_THEORETICAL_ROI

    # 维度一：统计显著性
    if total_bets == 0:
        stat_verdict = "NO_TRIGGER"
    elif p_val < 0.01 and roi > 0:
        stat_verdict = "SIGNIFICANT_POSITIVE"
    elif p_val < 0.01:
        stat_verdict = "SIGNIFICANT_NEGATIVE"
    else:
        stat_verdict = "NO_SIGNIFICANT_EDGE"

    # 维度二：操作风险
    risk_verdict = "HIGH_RISK" if max_miss_streak >= circuit_breaker_miss else "MODERATE_RISK"

    # 把连黑放回纯随机下评估：每注独立、命中概率 0.125，追号序列中最长连黑 >= k 的精确概率。
    # 这不改变 risk_verdict（连黑对真金白银的冲击是事实），只让读者知道它"是否出人意料"。
    p_streak_breaker_null = longest_run_at_least_prob(
        total_bets, 1.0 - HALF_PACK_HIT_PROB, circuit_breaker_miss
    )
    p_streak_observed_null = longest_run_at_least_prob(
        total_bets, 1.0 - HALF_PACK_HIT_PROB, max_miss_streak
    ) if max_miss_streak > 0 else 1.0

    if n < min_samples:
        verdict = "ACCUMULATING"
        note = (
            f"样本期数 {n} 低于 {min_samples}，压力测试结果仅供初期参考"
            f"（统计：{stat_verdict}；风险：{risk_verdict}）。"
        )
    elif stat_verdict == "SIGNIFICANT_POSITIVE" and risk_verdict != "HIGH_RISK":
        verdict = "CANDIDATE_FOR_SPLIT_CHECK"
        note = "命中率显著高于理论值且未触发连黑熔断，需继续做时间切分验证。"
    elif risk_verdict == "HIGH_RISK":
        verdict = "HIGH_RISK_REJECTED"
        note = (
            f"操作风险维度否决：最大连黑 {max_miss_streak} 期（熔断阈值 {circuit_breaker_miss} 期）、"
            f"最大回撤 {max_drawdown} 元，且单期 {HALF_PACK_COST_RMB} 元为 20 元预算锁的 "
            f"{HALF_PACK_COST_RMB / 20:.1f} 倍。"
            f"统计维度：{stat_verdict}（p={p_val}，理论 ROI {HALF_PACK_THEORETICAL_ROI*100:.0f}%）。"
            f"注意：纯随机下 {total_bets} 注内出现 ≥{circuit_breaker_miss} 连黑的概率为 "
            f"{p_streak_breaker_null*100:.1f}%，该风险是任何追号方式的固有属性，不是策略失效的证据。"
        )
    else:
        verdict = "REJECTED_NO_EDGE"
        note = f"命中率与理论值无显著差异（p={p_val}），无法克服返奖率损耗，证伪留档。"

    return {
        "id": "EXP-02",
        "name": "1/8大小半包间隔倍率>=3.0追杀压力测试",
        "sample_issues": n,
        "min_sample_issues": min_samples,
        "triggered_bets": total_bets,
        "hits": hits,
        "hit_rate": round(hits / total_bets, 4) if total_bets else 0.0,
        "hit_rate_ci95": [ci_lo, ci_hi],
        "theoretical_hit_prob": HALF_PACK_HIT_PROB,
        "total_cost_rmb": total_cost,
        "total_payout_rmb": total_payout,
        "net_roi": round(roi, 4),
        "theoretical_roi": HALF_PACK_THEORETICAL_ROI,
        "mc_random_avg_roi": round(mc_avg_roi, 4),
        "two_sided_p_value": p_val,
        "test_method": "exact_binomial",
        "max_consecutive_miss": max_miss_streak,
        "p_streak_ge_breaker_under_null": p_streak_breaker_null,
        "p_streak_ge_observed_under_null": p_streak_observed_null,
        "circuit_breaker_threshold": circuit_breaker_miss,
        "circuit_breaker_hits": circuit_breaker_hits,
        "max_drawdown_rmb": max_drawdown,
        "stat_verdict": stat_verdict,
        "risk_verdict": risk_verdict,
        "verdict": verdict,
        "note": note,
    }


def run_exp03_streak3_reversal(draws: List[DrawRecord], min_samples: int = 200) -> Dict[str, object]:
    """EXP-03：百位连续3期开出同大小后第4期"换向"策略对照实验（精确二项检验）。"""
    n = len(draws)
    triggers = 0
    hits = 0

    for i in range(3, n):
        s1 = digit_size(draws[i - 3].d1)
        s2 = digit_size(draws[i - 2].d1)
        s3 = digit_size(draws[i - 1].d1)
        if s1 == s2 == s3:
            triggers += 1
            expected_reversal = "小" if s3 == "大" else "大"
            if digit_size(draws[i].d1) == expected_reversal:
                hits += 1

    hit_rate = hits / triggers if triggers > 0 else 0.0
    p_val = two_sided_binomial_p(hits, triggers, 0.5)
    ci_lo, ci_hi = clopper_pearson_ci(hits, triggers) if triggers > 0 else (0.0, 1.0)
    net_roi = ((hits * 1040) - (triggers * 1000)) / (triggers * 1000) if triggers > 0 else 0.0

    if n < min_samples or triggers < 20:
        verdict = "ACCUMULATING"
        note = f"当前样本 {n} 期（触发 {triggers} 次），样本累积中。"
    elif p_val < 0.01 and net_roi > 0:
        verdict = "CANDIDATE_FOR_SPLIT_CHECK"
        note = "触发命中率显著偏离50%，需继续做时间切分验证。"
    else:
        verdict = "REJECTED_NO_EDGE"
        note = "换向命中率围绕 50% 随机波动，无法克服返奖率损耗，证伪留档。"

    return {
        "id": "EXP-03",
        "name": "百位连续3期同大小后“换向”对照实验",
        "sample_issues": n,
        "min_sample_issues": min_samples,
        "triggers": triggers,
        "hits": hits,
        "hit_rate": round(hit_rate, 4),
        "hit_rate_ci95": [ci_lo, ci_hi],
        "uniform_baseline_rate": 0.5,
        "two_sided_p_value": p_val,
        "test_method": "exact_binomial",
        "net_roi": round(net_roi, 4),
        "verdict": verdict,
        "note": note,
    }


def _run_higher_order_subtests(draws: List[DrawRecord]) -> List[dict]:
    """执行 17 项高阶独立性子检验（同期位间、9组跨期跨位、和尾/跨度/形态转移、组三几何间隔、高销量形态）。"""
    subtests: List[dict] = []
    pos_names = ("百", "十", "个")

    for i, j in ((0, 1), (1, 2), (0, 2)):
        pairs = [(d.digits[i], d.digits[j]) for d in draws]
        c2, df, p = contingency_chi2(pairs, 10, 10)
        subtests.append({"name": f"同期位间({pos_names[i]}×{pos_names[j]})", "chi2": c2, "df": df, "p": p})

    for i in range(3):
        for j in range(3):
            pairs = [(draws[t - 1].digits[i], draws[t].digits[j]) for t in range(1, len(draws))]
            c2, df, p = contingency_chi2(pairs, 10, 10)
            subtests.append({"name": f"跨期({pos_names[i]}→{pos_names[j]})", "chi2": c2, "df": df, "p": p})

    tail_pairs = [(combo_sum(draws[t - 1].digits) % 10, combo_sum(draws[t].digits) % 10) for t in range(1, len(draws))]
    c2, df, p = contingency_chi2(tail_pairs, 10, 10)
    subtests.append({"name": "和值尾转移", "chi2": c2, "df": df, "p": p})

    def _span_bucket(sp: int) -> int:
        if sp <= 1:
            return 0
        if sp >= 8:
            return 7
        return sp - 1

    span_pairs = [(_span_bucket(combo_span(draws[t - 1].digits)), _span_bucket(combo_span(draws[t].digits))) for t in range(1, len(draws))]
    c2, df, p = contingency_chi2(span_pairs, 8, 8)
    subtests.append({"name": "跨度转移", "chi2": c2, "df": df, "p": p})

    gt_pairs = [
        (0 if combo_group_type(draws[t - 1].digits) == "组六" else 1,
         0 if combo_group_type(draws[t].digits) == "组六" else 1)
        for t in range(1, len(draws))
    ]
    c2, df, p = contingency_chi2(gt_pairs, 2, 2)
    subtests.append({"name": "形态连出(组六/非组六)", "chi2": c2, "df": df, "p": p})

    zu3_indices = [t for t, d in enumerate(draws) if combo_group_type(d.digits) == "组三"]
    gaps = [zu3_indices[k] - zu3_indices[k - 1] - 1 for k in range(1, len(zu3_indices))]
    if len(gaps) >= 20:
        obs = [0] * 9
        for g in gaps:
            obs[min(g, 8)] += 1
        n_gaps = len(gaps)
        p0 = 0.27
        chi2_geo = sum(((obs[k] - n_gaps * ((1.0 - p0) ** k) * p0) ** 2) / (n_gaps * ((1.0 - p0) ** k) * p0) for k in range(8))
        exp_tail = n_gaps * ((1.0 - p0) ** 8)
        chi2_geo += ((obs[8] - exp_tail) ** 2) / exp_tail
        subtests.append({"name": "组三间隔几何拟合", "chi2": round(chi2_geo, 4), "df": 8, "p": chi2_survival_p(chi2_geo, 8)})

    valid_sales = [d for d in draws if d.sales_rmb > 0]
    if len(valid_sales) >= 50:
        thresh = sorted(d.sales_rmb for d in valid_sales)[int(len(valid_sales) * 0.8)]
        sales_pairs = [
            (1 if d.sales_rmb >= thresh else 0, 0 if combo_group_type(d.digits) == "组六" else 1)
            for d in valid_sales
        ]
        c2, df, p = contingency_chi2(sales_pairs, 2, 2)
        subtests.append({"name": "高销售额(Top20%)×形态", "chi2": c2, "df": df, "p": p})

    return subtests


def run_exp04_higher_order_independence(
    draws: List[DrawRecord],
    min_samples: int = 200,
) -> Dict[str, object]:
    """EXP-04：高阶位间独立性、跨期转移、组三几何间隔与高销售额形态关联联合检验（Holm/BH + 前后切分）。"""
    n = len(draws)
    subtests = _run_higher_order_subtests(draws) if n >= 30 else []
    m = len(subtests)
    bonf_alpha = round(0.05 / m, 6) if m > 0 else 0.05
    sparse_table_warning = n < 500

    raw_ps = [s["p"] for s in subtests]
    holm_ps = holm_bonferroni(raw_ps)
    bh_qs = benjamini_hochberg(raw_ps)
    for s, hp, bq in zip(subtests, holm_ps, bh_qs):
        s["p_holm"] = hp
        s["q_bh"] = bq

    mid = n // 2
    half1_p = {s["name"]: s["p"] for s in _run_higher_order_subtests(draws[:mid])} if mid >= 30 else {}
    half2_p = {s["name"]: s["p"] for s in _run_higher_order_subtests(draws[mid:])} if (n - mid) >= 30 else {}

    nominal_hits = [s for s in subtests if s["p"] < 0.05]
    holm_hits = [s for s in subtests if s["p_holm"] < 0.05]
    replicated_hits = [
        s for s in holm_hits
        if half1_p.get(s["name"], 1.0) < 0.05 and half2_p.get(s["name"], 1.0) < 0.05
    ]
    min_item = min(subtests, key=lambda s: s["p_holm"]) if subtests else {"name": "-", "p": 1.0, "p_holm": 1.0, "q_bh": 1.0}
    sparse_note = "（注：当前样本 <500，10×10 联列表单格期望频数 <5，卡方近似仅供参考）" if sparse_table_warning else ""

    if n < min_samples or m == 0:
        verdict = "ACCUMULATING"
        note = f"当前样本 {n} 期，低于高阶联列表检验最小阈值 {min_samples} 期，继续累积中。"
    elif replicated_hits:
        verdict = "CANDIDATE_FOR_SPLIT_CHECK"
        names = ", ".join(s["name"] for s in replicated_hits)
        note = f"检测到通过 Holm-Bonferroni 校正（<0.05）且前后半段均 p<0.05 的高阶偏离：{names}，需进一步独立样本复核。{sparse_note}"
    else:
        verdict = "REJECTED_NO_EDGE"
        note = (
            f"共执行 {m} 项高阶卡方检验（Holm-Bonferroni / BH 校正）："
            f"名义 p<0.05 仅 {len(nominal_hits)} 项，Holm 校正通过 {len(holm_hits)} 项、前后半段复现 0 项"
            f"（最小 Holm p={min_item['p_holm']} / BH q={min_item['q_bh']}，项：{min_item['name']}），位间/跨期/高销量均独立无信号。{sparse_note}"
        )

    return {
        "id": "EXP-04",
        "name": "高阶位间独立性、形态转移与高销售额联合检验",
        "sample_issues": n,
        "min_sample_issues": min_samples,
        "subtests_count": m,
        "nominal_p05_count": len(nominal_hits),
        "bonferroni_alpha": bonf_alpha,
        "bonferroni_hits_count": len(holm_hits),
        "holm_hits_count": len(holm_hits),
        "replicated_hits_count": len(replicated_hits),
        "min_p_subtest": min_item["name"],
        "min_p_value": min_item["p"],
        "min_holm_p": min_item["p_holm"],
        "min_bh_q": min_item["q_bh"],
        "sparse_table_warning": sparse_table_warning,
        "test_method": "exact_chi2_holm_bh",
        "verdict": verdict,
        "note": note,
    }


def run_all_experiments(lottery: str, draws: List[DrawRecord], min_samples: int = 200) -> List[dict]:
    results = []
    if lottery == "fc3d":
        results.append(run_exp01_trial_code(draws, min_samples=min_samples))
    results.append(run_exp02_half_pack_chase(draws, min_samples=min_samples))
    results.append(run_exp03_streak3_reversal(draws, min_samples=min_samples))
    results.append(run_exp04_higher_order_independence(draws, min_samples=min_samples))
    return results


__all__ = [
    "benjamini_hochberg",
    "binomial_pmf",
    "chi2_survival_p",
    "clopper_pearson_ci",
    "contingency_chi2",
    "holm_bonferroni",
    "load_experiments_config",
    "run_all_experiments",
    "run_exp01_trial_code",
    "run_exp02_half_pack_chase",
    "run_exp03_streak3_reversal",
    "run_exp04_higher_order_independence",
    "two_sided_binomial_p",
]
