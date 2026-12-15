// 本金-连亏蒙特卡洛：每期以概率 p 获得奖金 prize，成本 cost；本金不足以支付下一期即视为破产

import { mulberry32, quantileSorted } from './stats.js';

/**
 * @param {{bankroll:number,cost:number,p:number,prize:number,periods:number,paths?:number,seed?:number}} o
 */
export function simulateBankroll({ bankroll, cost, p, prize, periods, paths = 2000, seed = 1 }) {
  const rnd = mulberry32(seed);
  const stride = Math.max(1, Math.ceil(periods / 120)); // 曲线最多约 120 个采样点
  const sampleAt = [];
  for (let t = 0; t <= periods; t += stride) sampleAt.push(t);
  if (sampleAt[sampleAt.length - 1] !== periods) sampleAt.push(periods);

  const snap = sampleAt.map(() => new Float64Array(paths)); // [采样点][路径]
  const finals = new Float64Array(paths);
  const maxMiss = new Int32Array(paths);
  let ruined = 0;
  const ruinPeriods = [];

  for (let i = 0; i < paths; i++) {
    let money = bankroll, miss = 0, worst = 0, dead = false, si = 0;
    snap[0][i] = money; si = 1;
    for (let t = 1; t <= periods; t++) {
      if (!dead) {
        if (money < cost) { dead = true; ruined++; ruinPeriods.push(t - 1); }
        else {
          money -= cost;
          if (rnd() < p) { money += prize; miss = 0; }
          else { miss++; if (miss > worst) worst = miss; }
        }
      }
      if (si < sampleAt.length && t === sampleAt[si]) { snap[si][i] = money; si++; }
    }
    finals[i] = money;
    maxMiss[i] = worst;
  }

  const bands = snap.map((arr) => {
    const s = Float64Array.from(arr).sort();
    let sum = 0; for (const v of arr) sum += v;
    return {
      p5: quantileSorted(s, 0.05), p25: quantileSorted(s, 0.25), p50: quantileSorted(s, 0.5),
      p75: quantileSorted(s, 0.75), p95: quantileSorted(s, 0.95), mean: sum / paths,
    };
  });
  const sf = Float64Array.from(finals).sort();
  const sm = Float64Array.from(maxMiss).sort();
  return {
    xs: sampleAt, bands,
    ruinProb: ruined / paths,
    medianRuinPeriod: ruinPeriods.length ? quantileSorted(Float64Array.from(ruinPeriods).sort(), 0.5) : null,
    medianFinal: quantileSorted(sf, 0.5),
    p5Final: quantileSorted(sf, 0.05),
    p95Final: quantileSorted(sf, 0.95),
    meanFinal: sf.reduce((a, b) => a + b, 0) / paths,
    p95MaxMiss: quantileSorted(sm, 0.95),
    paths,
  };
}
