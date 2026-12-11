"""零依赖精确统计工具（对数阶乘 + 分布卷积，避免正态近似在大样本/小概率下失真）。

所有函数均为纯函数，供冻结实验（experiments.py）与滚动回测（walk_forward.py）共用，
确保"显著性判据"在全项目只有一份实现。
"""

import math
from typing import List, Sequence, Tuple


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
