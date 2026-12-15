// 统计与随机数工具（纯函数，无 DOM 依赖）

/** 可复现的伪随机数（mulberry32） */
export function mulberry32(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** 升序数组的分位数（线性插值） */
export function quantileSorted(sorted, q) {
  if (!sorted.length) return 0;
  const pos = (sorted.length - 1) * q;
  const lo = Math.floor(pos), hi = Math.ceil(pos);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}

/** 精确双侧二项检验：P(X=i) 不大于 P(X=k) 的所有 i 之和 */
export function binomTwoSidedP(k, n, p) {
  if (n <= 0) return 1;
  if (p <= 0) return k === 0 ? 1 : 0;
  if (p >= 1) return k === n ? 1 : 0;
  const logFact = [0];
  for (let i = 1; i <= n; i++) logFact[i] = logFact[i - 1] + Math.log(i);
  const lp = Math.log(p), lq = Math.log(1 - p);
  const logPmf = (i) => logFact[n] - logFact[i] - logFact[n - i] + i * lp + (n - i) * lq;
  const ref = logPmf(k) + 1e-9;
  let total = 0;
  for (let i = 0; i <= n; i++) {
    const l = logPmf(i);
    if (l <= ref) total += Math.exp(l);
  }
  return Math.min(1, total);
}
