import json
import math
import random
from pathlib import Path
from typing import Dict, List

from engine.prediction.morphology import digit_size, size_half_pack_key
from engine.sources.draw_loader import DrawRecord


def load_experiments_config(root_dir: Path) -> dict:
    with (root_dir / "config" / "experiments.json").open("r", encoding="utf-8") as f:
        return json.load(f)


def _two_sided_binomial_p(k: int, n: int, p0: float) -> float:
    """用正态近似（n>=30时精度足够）计算双侧二项检验 p 值，零外部依赖。"""
    if n <= 0:
        return 1.0
    mean = n * p0
    std = math.sqrt(n * p0 * (1.0 - p0))
    if std == 0:
        return 1.0
    z = abs(k - mean) / std
    # erfc(|z| / sqrt(2)) 即双侧正态尾概率
    return round(math.erfc(z / math.sqrt(2.0)), 6)


def run_exp01_trial_code(draws: List[DrawRecord], min_samples: int = 200) -> Dict[str, object]:
    """EXP-01：检验福彩3D官方试机号与正选号是否存在超越随机先验的重现率。"""
    valid = [r for r in draws if r.trial_digits is not None]
    n = len(valid)
    # 理论基准：从0-9独立抽3次试机号，再独立抽3次正选号，至少命中1个数字的概率
    # P(overlap >= 1) = 1 - E[(1 - |set(trial)|/10)^3]
    # 精确计算均匀先验下 1000 种试机号的期望重现概率
    total_prob = 0.0
    for a in range(10):
        for b in range(10):
            for c in range(10):
                u = len({a, b, c})
                total_prob += 1.0 - ((10 - u) / 10.0) ** 3
    uniform_expected = total_prob / 1000.0

    hits = sum(
        1 for r in valid
        if len(set(r.digits) & set(r.trial_digits or ())) >= 1
    )
    hit_rate = hits / n if n else 0.0
    p_val = _two_sided_binomial_p(hits, n, uniform_expected)

    if n < min_samples:
        verdict = "ACCUMULATING"
        note = f"当前有效试机号样本 {n} 期，低于冻结阈值 {min_samples} 期，继续累积中。"
    elif p_val < 0.01 and hit_rate > uniform_expected:
        verdict = "CANDIDATE_FOR_SPLIT_CHECK"
        note = "单窗出现显著正偏离，需进一步做时间前后半段交叉验证。"
    else:
        verdict = "REJECTED_NO_EDGE"
        note = "未显著超越均匀随机基准，定性为无效预测特征，仅作展示不加权。"

    return {
        "id": "EXP-01",
        "name": "福彩3D官方试机号相关性检验",
        "sample_issues": n,
        "min_sample_issues": min_samples,
        "hits": hits,
        "hit_rate": round(hit_rate, 4),
        "uniform_baseline_rate": round(uniform_expected, 4),
        "two_sided_p_value": p_val,
        "verdict": verdict,
        "note": note,
    }


def run_exp02_half_pack_chase(
    draws: List[DrawRecord],
    trigger_ratio: float = 3.0,
    min_samples: int = 200,
) -> Dict[str, object]:
    """EXP-02：1/8大小半包（理论间隔8期）间隔倍率>=3.0追杀压力测试。"""
    n = len(draws)
    patterns = ("大大大", "大大小", "大小大", "大小小", "小大大", "小大小", "小小大", "小小小")
    miss_counter = {p: 0 for p in patterns}

    active_target = None
    total_bets = 0
    total_cost = 0
    total_payout = 0
    curr_miss_streak = 0
    max_miss_streak = 0
    cum_net = 0
    peak_net = 0
    max_drawdown = 0
    hits = 0

    for r in draws:
        actual_pat = size_half_pack_key(r.digits)

        # 若上一期已触发追杀目标，则本期结算
        if active_target is not None:
            total_bets += 1
            total_cost += 250  # 125注 * 2元
            if actual_pat == active_target:
                total_payout += 1040
                cum_net += (1040 - 250)
                hits += 1
                curr_miss_streak = 0
                active_target = None
            else:
                cum_net -= 250
                curr_miss_streak += 1
                max_miss_streak = max(max_miss_streak, curr_miss_streak)

            peak_net = max(peak_net, cum_net)
            max_drawdown = max(max_drawdown, peak_net - cum_net)

        # 更新各半包遗漏计数
        for p in patterns:
            if p == actual_pat:
                miss_counter[p] = 0
            else:
                miss_counter[p] += 1

        # 若当前未在追杀中，检查是否有半包达到触发倍率（例如 >= 24期）
        if active_target is None:
            threshold = int(round(8 * trigger_ratio))
            over = [(p, m) for p, m in miss_counter.items() if m >= threshold]
            if over:
                over.sort(key=lambda x: x[1], reverse=True)
                active_target = over[0][0]

    roi = (total_payout - total_cost) / total_cost if total_cost > 0 else 0.0

    # 蒙特卡洛同等注数随机基准（500次模拟取均值）
    rng = random.Random(20261209)
    mc_rois = []
    if total_bets > 0:
        for _ in range(500):
            mc_hits = sum(1 for _ in range(total_bets) if rng.random() < 0.125)
            mc_roi = (mc_hits * 1040 - total_bets * 250) / (total_bets * 250)
            mc_rois.append(mc_roi)
    mc_avg_roi = sum(mc_rois) / len(mc_rois) if mc_rois else -0.48

    if n < min_samples:
        verdict = "ACCUMULATING"
        note = f"样本期数 {n} 低于 {min_samples}，压力测试结果仅供初期参考。"
    elif roi <= 0 or max_miss_streak >= 8:
        verdict = "HIGH_RISK_REJECTED"
        note = "确认长期负期望且存在高连黑/回撤风险，禁止进入推荐方案。"
    else:
        verdict = "PASSED"
        note = "样本外暂未触发淘汰条件，继续观察。"

    return {
        "id": "EXP-02",
        "name": "1/8大小半包间隔倍率>=3.0追杀压力测试",
        "sample_issues": n,
        "min_sample_issues": min_samples,
        "triggered_bets": total_bets,
        "hits": hits,
        "total_cost_rmb": total_cost,
        "total_payout_rmb": total_payout,
        "net_roi": round(roi, 4),
        "mc_random_avg_roi": round(mc_avg_roi, 4),
        "max_consecutive_miss": max_miss_streak,
        "max_drawdown_rmb": max_drawdown,
        "verdict": verdict,
        "note": note,
    }


def run_exp03_streak3_reversal(draws: List[DrawRecord], min_samples: int = 200) -> Dict[str, object]:
    """EXP-03：百位连续3期开出同大小后第4期“换向”策略对照实验。"""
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
    p_val = _two_sided_binomial_p(hits, triggers, 0.5)
    # 覆盖百位5个数字（500注=1000元，命中单注1040元，理论返奖率52%）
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
        "uniform_baseline_rate": 0.5,
        "two_sided_p_value": p_val,
        "net_roi": round(net_roi, 4),
        "verdict": verdict,
        "note": note,
    }


def run_all_experiments(lottery: str, draws: List[DrawRecord], min_samples: int = 200) -> List[dict]:
    results = []
    if lottery == "fc3d":
        results.append(run_exp01_trial_code(draws, min_samples=min_samples))
    results.append(run_exp02_half_pack_chase(draws, min_samples=min_samples))
    results.append(run_exp03_streak3_reversal(draws, min_samples=min_samples))
    return results
