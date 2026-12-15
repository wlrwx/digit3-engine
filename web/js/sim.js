// 本金-连亏蒙特卡洛：支持多档离散 PMF 抽样与真实离散主动风控状态机

import { mulberry32, quantileSorted } from './stats.js';

function buildCdf(payoutPmf, p, prize) {
  const pmf = Array.isArray(payoutPmf) && payoutPmf.length
    ? payoutPmf
    : [{ payout: 0, prob: 1 - p }, { payout: prize, prob: p }];
  const cdf = [];
  let acc = 0;
  for (const row of pmf) {
    acc += Number(row.prob || 0);
    cdf.push({ acc, payout: Number(row.payout || 0) });
  }
  if (cdf.length) cdf[cdf.length - 1].acc = 1.0;
  return cdf;
}

function samplePmf(cdf, u) {
  for (let i = 0; i < cdf.length; i++) {
    if (u <= cdf[i].acc) return cdf[i].payout;
  }
  return cdf.length ? cdf[cdf.length - 1].payout : 0;
}

/**
 * @param {{
 *   bankroll:number, cost:number, p?:number, prize?:number, payoutPmf?:Array<{payout:number,prob:number}>,
 *   periods:number, paths?:number, seed?:number,
 *   activeRisk?:{enabled:boolean, downshiftMiss?:number, downshiftCost?:number, downshiftPmf?:Array, pauseMiss?:number, cooldownPeriods?:number}|null
 * }} o
 */
export function simulateBankroll({
  bankroll, cost, p = 0, prize = 0, payoutPmf = null, periods, paths = 2000, seed = 1, activeRisk = null,
}) {
  const rnd = mulberry32(seed);
  const baseCdf = buildCdf(payoutPmf, p, prize);
  const useRisk = Boolean(activeRisk && activeRisk.enabled);
  const downCost = useRisk ? Number(activeRisk.downshiftCost || cost) : cost;
  const downCdf = useRisk && activeRisk.downshiftPmf ? buildCdf(activeRisk.downshiftPmf, p, prize) : baseCdf;
  const downshiftMiss = useRisk ? Number(activeRisk.downshiftMiss ?? 4) : Infinity;
  const pauseMiss = useRisk ? Number(activeRisk.pauseMiss ?? 8) : Infinity;
  const cooldownLen = useRisk ? Number(activeRisk.cooldownPeriods ?? 3) : 0;

  const stride = Math.max(1, Math.ceil(periods / 120));
  const sampleAt = [];
  for (let t = 0; t <= periods; t += stride) sampleAt.push(t);
  if (sampleAt[sampleAt.length - 1] !== periods) sampleAt.push(periods);

  const snap = sampleAt.map(() => new Float64Array(paths));
  const finals = new Float64Array(paths);
  const maxMiss = new Int32Array(paths);
  const maxDrawdowns = new Float64Array(paths);
  let ruined = 0;
  let totalSpent = 0;
  let totalPaused = 0;
  const ruinPeriods = [];

  for (let i = 0; i < paths; i++) {
    let money = bankroll;
    let peak = bankroll;
    let maxDd = 0;
    let miss = 0;
    let worst = 0;
    let dead = false;
    let cooldown = 0;
    let probe = false;
    let si = 1;
    snap[0][i] = money;

    for (let t = 1; t <= periods; t++) {
      if (!dead) {
        if (useRisk && cooldown > 0) {
          cooldown--;
          totalPaused++;
          if (cooldown === 0) {
            miss = 0;
            probe = true;
          }
        } else {
          const isDown = useRisk && (probe || miss >= downshiftMiss);
          const curCost = isDown ? downCost : cost;
          const curCdf = isDown ? downCdf : baseCdf;
          if (money < curCost) {
            dead = true;
            ruined++;
            ruinPeriods.push(t - 1);
          } else {
            money -= curCost;
            totalSpent += curCost;
            const pay = samplePmf(curCdf, rnd());
            money += pay;
            const net = pay - curCost;
            if (net < 0) {
              miss++;
              if (miss > worst) worst = miss;
              if (useRisk && miss >= pauseMiss) cooldown = cooldownLen;
            } else {
              miss = 0;
              probe = false;
            }
            if (money > peak) peak = money;
            const dd = peak - money;
            if (dd > maxDd) maxDd = dd;
          }
        }
      }
      if (si < sampleAt.length && t === sampleAt[si]) {
        snap[si][i] = money;
        si++;
      }
    }
    finals[i] = money;
    maxMiss[i] = worst;
    maxDrawdowns[i] = maxDd;
  }

  const bands = snap.map((arr) => {
    const s = Float64Array.from(arr).sort();
    let sum = 0;
    for (const v of arr) sum += v;
    return {
      p5: quantileSorted(s, 0.05),
      p25: quantileSorted(s, 0.25),
      p50: quantileSorted(s, 0.5),
      p75: quantileSorted(s, 0.75),
      p95: quantileSorted(s, 0.95),
      mean: sum / paths,
    };
  });
  const sf = Float64Array.from(finals).sort();
  const sm = Float64Array.from(maxMiss).sort();
  const sd = Float64Array.from(maxDrawdowns).sort();
  return {
    xs: sampleAt,
    bands,
    ruinProb: ruined / paths,
    medianRuinPeriod: ruinPeriods.length ? quantileSorted(Float64Array.from(ruinPeriods).sort(), 0.5) : null,
    medianFinal: quantileSorted(sf, 0.5),
    p5Final: quantileSorted(sf, 0.05),
    p95Final: quantileSorted(sf, 0.95),
    meanFinal: sf.reduce((a, b) => a + b, 0) / paths,
    p95MaxMiss: quantileSorted(sm, 0.95),
    medianMaxDrawdown: quantileSorted(sd, 0.5),
    meanSpent: totalSpent / paths,
    meanPausedPeriods: totalPaused / paths,
    paths,
  };
}

/** 同一种子下双跑对比：无风控硬扛 vs 开启真实离散主动风控 */
export function compareActiveRisk(baseOpts, activeRisk) {
  const unguarded = simulateBankroll({ ...baseOpts, activeRisk: null });
  const guarded = simulateBankroll({ ...baseOpts, activeRisk });
  return { unguarded, guarded };
}
