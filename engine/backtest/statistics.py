"""零依赖精确统计工具（对数阶乘 + 分布卷积，避免正态近似在大样本/小概率下失真）。

所有函数均为纯函数，供冻结实验（experiments.py）与滚动回测（walk_forward.py）共用，
确保"显著性判据"在全项目只有一份实现。
"""

import math
from typing import Dict, List, Optional, Sequence, Tuple


def binomial_pmf(k: int, n: int, p: float) -> float:
    """二项分布单点概率 P(X=k)，对数空间计算避免阶乘溢出。"""
    if k < 0 or k > n:
        return 0.0
    if p <= 0.0:
        return 1.0 if k == 0 else 0.0
    if p >= 1.0:
        return 1.0 if k == n else 0.0
    log_c = math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
    log_p = log_c + k * math.log(p) + (n - k) * math.log(1.0 - p)
    return math.exp(log_p)


def binomial_cdf(k: int, n: int, p: float) -> float:
    """累积分布 P(X<=k)。"""
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    total = 0.0
    for i in range(0, k + 1):
        total += binomial_pmf(i, n, p)
    return min(1.0, total)


def binomial_quantile(n: int, p: float, q: float) -> int:
    """精确分位数：返回满足 P(X<=k) >= q 的最小整数 k。"""
    if n <= 0 or q <= 0.0:
        return 0
    if q >= 1.0:
        return n
    acc = 0.0
    for k in range(0, n + 1):
        acc += binomial_pmf(k, n, p)
        if acc >= q:
            return k
    return n


def two_sided_binomial_p(k: int, n: int, p0: float) -> float:
    """精确双侧二项检验 p 值（对所有 pmf 不大于观测值的结局求和）。"""
    if n <= 0:
        return 1.0
    if not (0.0 < p0 < 1.0):
        return 1.0
    p_obs = binomial_pmf(k, n, p0)
    tol = 1e-12
    total = 0.0
    for i in range(n + 1):
        pi = binomial_pmf(i, n, p0)
        if pi <= p_obs + tol:
            total += pi
    return round(min(1.0, total), 6)


def _solve_increasing(f, target: float, lo: float = 0.0, hi: float = 1.0, iters: int = 80) -> float:
    """求解单调递增函数 f(p)=target（二分法，80 次迭代精度约 1e-24）。"""
    for _ in range(iters):
        mid = (lo + hi) / 2.0
        if f(mid) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def _solve_decreasing(f, target: float, lo: float = 0.0, hi: float = 1.0, iters: int = 80) -> float:
    """求解单调递减函数 f(p)=target（二分法）。"""
    for _ in range(iters):
        mid = (lo + hi) / 2.0
        if f(mid) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def clopper_pearson_ci(k: int, n: int, alpha: float = 0.05) -> Tuple[float, float]:
    """Clopper-Pearson 精确二项置信区间（双侧 1-alpha），小样本下优于正态近似。"""
    if n <= 0:
        return (0.0, 1.0)
    lower = 0.0
    if k > 0:
        lower = _solve_increasing(
            lambda p: 1.0 - binomial_cdf(k - 1, n, p),
            alpha / 2.0,
        )
    upper = 1.0
    if k < n:
        upper = _solve_decreasing(
            lambda p: binomial_cdf(k, n, p),
            alpha / 2.0,
        )
    return (round(max(0.0, lower), 6), round(min(1.0, upper), 6))


def poisson_binomial_pmf(probs: Sequence[float]) -> List[float]:
    """独立非同分布伯努利之和的精确分布（逐次卷积），返回 P(命中次数=k) 的列表。"""
    dist: List[float] = [1.0]
    for p in probs:
        p = min(max(float(p), 0.0), 1.0)
        nxt = [0.0] * (len(dist) + 1)
        for k, pk in enumerate(dist):
            if pk == 0.0:
                continue
            nxt[k] += pk * (1.0 - p)
            nxt[k + 1] += pk * p
        dist = nxt
    return dist


def poisson_binomial_two_sided_p(k: int, pmf: Sequence[float]) -> float:
    """基于精确分布 pmf 的双侧检验 p 值（对所有概率不大于观测值的结局求和）。

    与 two_sided_binomial_p 的口径一致，但允许各期成功概率不同（泊松二项分布），
    用于每期覆盖率会随历史变化的玩法（如和值走廊），避免用单一概率近似。
    """
    if not pmf or k < 0 or k >= len(pmf):
        return 1.0
    p_obs = pmf[k]
    tol = 1e-12
    total = sum(pk for pk in pmf if pk <= p_obs + tol)
    return round(min(1.0, total), 6)


def longest_run_at_least_prob(n: int, p_event: float, r: int) -> float:
    """n 次独立试验中，出现至少一段长度 >= r 的连续\"事件\"的精确概率（有限状态 DP）。

    用途：把\"最大连黑 >= 熔断阈值\"放回纯随机下评估，区分\"风险事实\"与\"策略缺陷证据\"。
    """
    if r <= 0:
        return 1.0
    if n < r or p_event <= 0.0:
        return 0.0
    if p_event >= 1.0:
        return 1.0
    # state[j]：当前连续事件长度为 j（j < r）且尚未达到 r 的概率
    state = [0.0] * r
    state[0] = 1.0
    hit = 0.0
    for _ in range(n):
        nxt = [0.0] * r
        for j, pj in enumerate(state):
            if pj == 0.0:
                continue
            nxt[0] += pj * (1.0 - p_event)
            if j + 1 == r:
                hit += pj * p_event
            else:
                nxt[j + 1] += pj * p_event
        state = nxt
    return round(min(1.0, hit), 6)


def _binomial_pmf_list(n: int, p: float) -> List[float]:
    return [
        math.exp(
            math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
            + k * math.log(p) + (n - k) * math.log(1.0 - p)
        )
        for k in range(n + 1)
    ]


def _binomial_rejection_set(n: int, p0: float, alpha: float) -> List[int]:
    """双侧精确二项检验的拒绝域：{k : p 值 <= alpha}，p 值口径与 two_sided_binomial_p 一致。"""
    pm = _binomial_pmf_list(n, p0)
    order = sorted(range(n + 1), key=lambda k: pm[k])
    rejected: List[int] = []
    cum = 0.0
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and abs(pm[order[j + 1]] - pm[order[i]]) <= 1e-12:
            j += 1
        group = order[i:j + 1]
        mass = sum(pm[k] for k in group)
        if cum + mass > alpha:
            break
        cum += mass
        rejected.extend(group)
        i = j + 1
    return rejected


def min_detectable_hit_rate(
    n: int,
    p0: float,
    alpha: float = 0.05,
    power: float = 0.8,
) -> Optional[Dict[str, float]]:
    """检验功效：n 期、理论命中率 p0 时，双侧精确二项检验以 `power` 的把握检出所需的最小真实命中率。

    返回 {"min_detectable_hit_rate", "min_detectable_ratio"}（后者为相对 p0 的倍数）；
    样本太小以至于任何结果都无法拒绝零假设（或命中率到 99.9% 也达不到功效）时返回 None。
    用途：回答"这个窗口到底有没有能力发现差异"，避免把"没检出"读成"已证明无效/有潜力"。
    """
    if n <= 0 or not (0.0 < p0 < 1.0):
        return None
    rejected = _binomial_rejection_set(n, p0, alpha)
    if not rejected:
        return None

    def _power(p1: float) -> float:
        pm = _binomial_pmf_list(n, p1)
        return sum(pm[k] for k in rejected)

    hi = 0.999
    if _power(hi) < power:
        return None
    lo = p0
    for _ in range(50):
        mid = (lo + hi) / 2.0
        if _power(mid) < power:
            lo = mid
        else:
            hi = mid
    # 向上取整到 4 位小数：四舍五入可能让返回值的实际功效略低于要求（如 79.96% < 80%）
    rate = math.ceil(hi * 1e4) / 1e4
    return {
        "min_detectable_hit_rate": rate,
        "min_detectable_ratio": round(rate / p0, 2),
    }


def distribution_quantile(pmf: Sequence[float], q: float) -> int:
    """离散分布分位数：返回满足累积概率 >= q 的最小 k。"""
    if not pmf:
        return 0
    if q <= 0.0:
        return 0
    acc = 0.0
    for k, pk in enumerate(pmf):
        acc += pk
        if acc >= q:
            return k
    return len(pmf) - 1


def chi2_survival_p(chi2: float, df: int) -> float:
    """精确卡方上尾 p 值 Q(df/2, chi2/2)（正则不完全 Gamma，纯标准库零依赖）。"""
    if df <= 0 or chi2 <= 0.0:
        return 1.0
    a = df / 2.0
    x = chi2 / 2.0
    log_gamma_a = math.lgamma(a)

    if x < a + 1.0:
        ap = a
        term = 1.0 / a
        total = term
        for _ in range(500):
            ap += 1.0
            term *= x / ap
            total += term
            if abs(term) < abs(total) * 1e-13:
                break
        p_lower = total * math.exp(-x + a * math.log(x) - log_gamma_a)
        return round(max(0.0, min(1.0, 1.0 - p_lower)), 6)

    tiny = 1e-300
    b = x + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / b if abs(b) > tiny else 1.0 / tiny
    h = d
    for i in range(1, 500):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-13:
            break
    q = math.exp(-x + a * math.log(x) - log_gamma_a) * h
    return round(max(0.0, min(1.0, q)), 6)


def contingency_chi2(
    pairs: Sequence[Tuple[int, int]],
    n_rows: int,
    n_cols: int,
) -> Tuple[float, int, float]:
    """计算二维联列表的皮尔逊卡方统计量、自由度与精确上尾 p 值。"""
    if not pairs:
        return (0.0, 0, 1.0)
    table = [[0] * n_cols for _ in range(n_rows)]
    for r, c in pairs:
        table[r][c] += 1
    total = len(pairs)
    row_sums = [sum(row) for row in table]
    col_sums = [sum(table[r][c] for r in range(n_rows)) for c in range(n_cols)]
    active_rows = [r for r in range(n_rows) if row_sums[r] > 0]
    active_cols = [c for c in range(n_cols) if col_sums[c] > 0]
    if len(active_rows) < 2 or len(active_cols) < 2:
        return (0.0, 0, 1.0)
    chi2 = 0.0
    for r in active_rows:
        for c in active_cols:
            exp = row_sums[r] * col_sums[c] / total
            if exp > 0.0:
                chi2 += (table[r][c] - exp) ** 2 / exp
    df = (len(active_rows) - 1) * (len(active_cols) - 1)
    return (round(chi2, 4), df, chi2_survival_p(chi2, df))


def holm_bonferroni(pvals: Sequence[float]) -> List[float]:
    """Holm-Bonferroni 校正后的 p 值（控制 FWER，严格优于静态 Bonferroni，保持原序）。"""
    m = len(pvals)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda i: pvals[i])
    adj = [0.0] * m
    running = 0.0
    for rank, idx in enumerate(order):
        running = max(running, min(1.0, (m - rank) * float(pvals[idx])))
        adj[idx] = round(running, 6)
    return adj


def benjamini_hochberg(pvals: Sequence[float]) -> List[float]:
    """Benjamini-Hochberg 校正后的 q 值（控制 FDR，保持原序）。"""
    m = len(pvals)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda i: pvals[i], reverse=True)
    adj = [0.0] * m
    running = 1.0
    for k, idx in enumerate(order):
        rank = m - k
        running = min(running, float(pvals[idx]) * m / rank)
        adj[idx] = round(min(1.0, running), 6)
    return adj


def _norm_two_sided_p(z: float) -> float:
    return round(min(1.0, max(0.0, math.erfc(abs(z) / math.sqrt(2.0)))), 6)


def _sum_theoretical_probs() -> List[float]:
    counts = [0] * 28
    for a in range(10):
        for b in range(10):
            for c in range(10):
                counts[a + b + c] += 1
    return [c / 1000.0 for c in counts]


def run_randomness_baseline(
    digits_seq: Sequence[Tuple[int, int, int]],
    anomaly_alpha: float = 0.001,
) -> Dict[str, object]:
    """开奖序列随机性基线套件（位置均匀性 + 和值拟合 + 游程 + 自相关 + Holm/BH 校正）。

    核心用途：作为数据源质量探针（捕捉爬虫抓错列、重复脏数据），而非寻找“必中规律”。
    """
    n = len(digits_seq)
    checks: List[dict] = []

    # 1. 百/十/个位 0-9 均匀性（卡方 df=9）
    for pos, (key, label) in enumerate((
        ("uniform_bai", "百位 0-9 均匀性"),
        ("uniform_shi", "十位 0-9 均匀性"),
        ("uniform_ge", "个位 0-9 均匀性"),
    )):
        if n < 50:
            checks.append({"id": key, "name": label, "stat": 0.0, "df": 9, "p": 1.0, "status": "insufficient_data"})
            continue
        counts = [0] * 10
        for d in digits_seq:
            counts[d[pos]] += 1
        exp = n / 10.0
        stat = sum((c - exp) ** 2 / exp for c in counts)
        checks.append({
            "id": key,
            "name": label,
            "stat": round(stat, 3),
            "df": 9,
            "p": chi2_survival_p(stat, 9),
            "status": "ok",
        })

    # 2. 和值分布拟合（期望频数 < 5 的相邻档自动合并）
    probs = _sum_theoretical_probs()
    obs = [0] * 28
    for d in digits_seq:
        obs[d[0] + d[1] + d[2]] += 1
    bins: List[List[float]] = []
    cur_o = 0.0
    cur_e = 0.0
    for o, p in zip(obs, probs):
        cur_o += o
        cur_e += n * p
        if cur_e >= 5.0:
            bins.append([cur_o, cur_e])
            cur_o = 0.0
            cur_e = 0.0
    if cur_e > 0.0 and bins:
        bins[-1][0] += cur_o
        bins[-1][1] += cur_e
    if len(bins) >= 2:
        sum_stat = sum((o - e) ** 2 / e for o, e in bins)
        sum_df = len(bins) - 1
        checks.append({
            "id": "sum_distribution",
            "name": f"和值分布拟合（合并后 {len(bins)} 桶）",
            "stat": round(sum_stat, 3),
            "df": sum_df,
            "p": chi2_survival_p(sum_stat, sum_df),
            "status": "ok",
        })
    else:
        checks.append({"id": "sum_distribution", "name": "和值分布拟合", "stat": 0.0, "df": 0, "p": 1.0, "status": "insufficient_data"})

    # 3. Wald-Wolfowitz 游程检验（和值>=14 大小游程 + 和值奇偶游程）
    sums = [d[0] + d[1] + d[2] for d in digits_seq]
    for key, label, seq in (
        ("runs_sum_high", "和值高低游程（>=14）", [1 if s >= 14 else 0 for s in sums]),
        ("runs_sum_odd", "和值奇偶游程", [s % 2 for s in sums]),
    ):
        n1 = sum(seq)
        n0 = n - n1
        if n < 20 or n1 == 0 or n0 == 0:
            checks.append({"id": key, "name": label, "stat": 0.0, "df": None, "p": 1.0, "status": "insufficient_data"})
            continue
        runs = 1 + sum(1 for i in range(1, n) if seq[i] != seq[i - 1])
        mu = 2.0 * n1 * n0 / n + 1.0
        var = (mu - 1.0) * (mu - 2.0) / (n - 1.0)
        z = (runs - mu) / math.sqrt(var) if var > 0 else 0.0
        checks.append({
            "id": key,
            "name": label,
            "stat": round(z, 3),
            "df": None,
            "p": _norm_two_sided_p(z),
            "status": "ok",
        })

    # 4. 和值序列滞后自相关（lag = 1, 2, 3, 7）
    mean_s = (sum(sums) / n) if n else 0.0
    den = sum((s - mean_s) ** 2 for s in sums)
    for lag in (1, 2, 3, 7):
        key = f"autocorr_lag{lag}"
        label = f"和值自相关（Lag-{lag}）"
        if n <= lag + 20 or den <= 0.0:
            checks.append({"id": key, "name": label, "stat": 0.0, "df": None, "p": 1.0, "status": "insufficient_data"})
            continue
        num = sum((sums[i] - mean_s) * (sums[i + lag] - mean_s) for i in range(n - lag))
        r = num / den
        z = r * math.sqrt(n)
        checks.append({
            "id": key,
            "name": label,
            "stat": round(r, 4),
            "df": None,
            "p": _norm_two_sided_p(z),
            "status": "ok",
        })

    # 对有效子检验统一做 Holm-Bonferroni（FWER）与 Benjamini-Hochberg（FDR）多重校正
    valid_indices = [i for i, c in enumerate(checks) if c["status"] == "ok"]
    raw_ps = [checks[i]["p"] for i in valid_indices]
    holm_ps = holm_bonferroni(raw_ps)
    bh_qs = benjamini_hochberg(raw_ps)
    for idx, hp, bq in zip(valid_indices, holm_ps, bh_qs):
        checks[idx]["p_holm"] = hp
        checks[idx]["q_bh"] = bq
    for c in checks:
        c.setdefault("p_holm", 1.0)
        c.setdefault("q_bh", 1.0)

    min_holm_p = min(holm_ps) if holm_ps else 1.0
    min_item = min(
        (checks[i] for i in valid_indices),
        key=lambda c: c["p_holm"],
        default={"name": "-", "p_holm": 1.0},
    )
    anomaly_flag = min_holm_p < anomaly_alpha

    return {
        "sample_issues": n,
        "valid_tests_count": len(valid_indices),
        "anomaly_alpha": anomaly_alpha,
        "min_holm_p": min_holm_p,
        "min_holm_test": min_item["name"],
        "anomaly_flag": anomaly_flag,
        "verdict": "DATA_ANOMALY_WARN" if anomaly_flag else "CONSISTENT_WITH_UNIFORM",
        "note": (
            f"检测到随机性基线显著偏离（{min_item['name']} Holm p={min_holm_p} < {anomaly_alpha}），请优先排查数据源是否抓错列或存在重复脏数据。"
            if anomaly_flag
            else f"{len(valid_indices)} 项开奖序列随机性基线经 Holm/BH 校正后均无显著偏离（最小 Holm p={min_holm_p}），未发现脏数据或分布异常。"
        ),
        "tests": checks,
    }
