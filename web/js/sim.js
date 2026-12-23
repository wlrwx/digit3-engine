// 本金蒙特卡洛：支持多档离散 PMF 抽样与月度花费上限规则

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

/** 与 engine/strategy/budget_guard.py 的 pick_spend_tier 同一规则 */
export function pickSpendTier(spent, cap, normalCost, lightCost) {
  const remaining = cap - spent;
  if (normalCost <= remaining) return 'NORMAL';
  if (lightCost <= remaining) return 'TRIM';
  return 'PAUSE';
}

/**
 * @param {{
 *   bankroll:number, cost:number, p?:number, prize?:number, payoutPmf?:Array<{payout:number,prob:number}>,
 *   periods:number, paths?:number, seed?:number,
 *   spendCap?:{enabled:boolean, monthlyCap:number, periodsPerMonth?:number, lightCost?:number, lightPmf?:Array}|null
 * }} o
 */
export function simulateBankroll({
  bankroll, cost, p = 0, prize = 0, payoutPmf = null, periods, paths = 2000, seed = 1, spendCap = null,
}) {
  const rnd = mulberry32(seed);
  const baseCdf = buildCdf(payoutPmf, p, prize);
  const useCap = Boolean(spendCap && spendCap.enabled);
  const monthlyCap = useCap ? Number(spendCap.monthlyCap) : Infinity;
  const perMonth = useCap ? Number(spendCap.periodsPerMonth ?? 30) : Infinity;
  const lightCost = useCap ? Number(spendCap.lightCost || cost) : cost;
  const lightCdf = useCap && spendCap.lightPmf ? buildCdf(spendCap.lightPmf, p, prize) : baseCdf;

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
    let monthSpent = 0;
    let si = 1;
    snap[0][i] = money;

    for (let t = 1; t <= periods; t++) {
      if (useCap && (t - 1) % perMonth === 0) monthSpent = 0;
      if (!dead) {
        const tier = useCap ? pickSpendTier(monthSpent, monthlyCap, cost, lightCost) : 'NORMAL';
        if (tier === 'PAUSE') {
          totalPaused++;
        } else {
          const curCost = tier === 'TRIM' ? lightCost : cost;
          const curCdf = tier === 'TRIM' ? lightCdf : baseCdf;
          if (money < curCost) {
            dead = true;
            ruined++;
            ruinPeriods.push(t - 1);
          } else {
            money -= curCost;
            totalSpent += curCost;
            monthSpent += curCost;
            const pay = samplePmf(curCdf, rnd());
            money += pay;
            if (pay - curCost < 0) {
              miss++;
              if (miss > worst) worst = miss;
            } else {
              miss = 0;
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

/** 同一种子下双跑对比：不设上限 vs 月度花费上限 */
export function compareSpendCap(baseOpts, spendCap) {
  const unguarded = simulateBankroll({ ...baseOpts, spendCap: null });
  const guarded = simulateBankroll({ ...baseOpts, spendCap });
  return { unguarded, guarded };
}
