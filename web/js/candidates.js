// 玩法候选池与排序：把 variance_profiles / play_templates / rtp_table 统一成同一结构

import { PROMO_BONUS } from './constants.js';

/**
 * @typedef {{id:string,name:string,cost:number,p:number,prize:number,rtp:number,
 *   verified:boolean,repeatable:boolean,playType:string|null,source:string,note:string}} Candidate
 */

const typeFromName = (name) =>
  /组六|10选5/.test(name) ? 'zu6' : /组三/.test(name) ? 'zu3' : /直选/.test(name) ? 'zhixuan' : null;

export function buildCandidates(bundle) {
  const out = [];
  const seen = new Set();
  const push = (c) => {
    const key = `${c.cost}|${c.p.toFixed(4)}|${Math.round(c.prize)}`;
    if (seen.has(key)) return;
    seen.add(key);
    out.push(c);
  };

  // 1) 圈内包号手法（带玩法类型，优先）
  for (const t of bundle.play_templates || []) {
    push({
      id: t.template_id, name: t.name, cost: t.cost_rmb, p: t.theoretical_hit_prob,
      prize: t.single_hit_prize_rmb, rtp: t.expected_return_rate, verified: true,
      repeatable: false, playType: t.play_type, source: '包号手法', note: t.note || '',
    });
  }
  // 2) 方差配置
  for (const v of bundle.variance_profiles || []) {
    push({
      id: v.profile_id, name: v.name, cost: v.cost_rmb, p: v.hit_prob,
      prize: v.single_hit_prize_rmb, rtp: v.expected_return_rate, verified: true,
      repeatable: false, playType: typeFromName(v.name), source: '方差配置', note: v.note || '',
    });
  }
  // 3) 官方单注玩法 + 3D 和数档（2 元/注，可重复购买）
  const rt = bundle.rtp_table || {};
  for (const p of rt.plays || []) {
    if (!p.hit_prob) continue;
    push({
      id: p.play_id, name: p.name, cost: p.cost_rmb, p: p.hit_prob,
      prize: p.expected_payout_rmb / p.hit_prob, rtp: p.rtp, verified: Boolean(p.verified),
      repeatable: true, playType: null, source: '单注玩法', note: p.note || '',
    });
  }
  for (const r of rt.hezhi_sums || []) {
    push({
      id: r.play_id, name: `3D ${r.name}`, cost: r.cost_rmb,
      p: r.hit_prob, prize: r.prize_rmb, rtp: r.rtp, verified: Boolean(r.verified),
      repeatable: true, playType: null, source: '和数档', note: r.note || '',
    });
  }
  return out;
}

export const promoBonus = (c) => (c.playType ? PROMO_BONUS[c.playType] || 0 : 0);

/** 在预算内评估一个候选：花费、期望亏损、σ（单注类按 n 注近似独立） */
export function evaluate(c, budget, promo) {
  if (c.cost > budget) return null;
  const n = c.repeatable ? Math.floor(budget / c.cost) : 1;
  const spend = n * c.cost;
  const bonus = promo ? promoBonus(c) : 0;
  const prize = c.prize + bonus;
  // 加奖按"每次命中多得 bonus"叠加，混合奖金玩法（如一胆全拖）也保持正确
  const rtp = c.rtp + (c.p * bonus) / c.cost;
  const sigmaOne = prize * Math.sqrt(c.p * (1 - c.p));
  return {
    ...c, n, spend, prize, rtp, bonus,
    pAny: c.repeatable ? 1 - Math.pow(1 - c.p, n) : c.p, // 至少中一注的概率（独立近似）
    expectedLoss: spend * (1 - rtp),
    sigma: sigmaOne * Math.sqrt(n),
  };
}

const SORTERS = {
  rtp: (a, b) => b.rtp - a.rtp || a.sigma - b.sigma,
  hit: (a, b) => b.pAny - a.pAny || b.rtp - a.rtp,
  sigma: (a, b) => a.sigma - b.sigma || b.rtp - a.rtp,
};

export function rankCandidates(cands, { budget, promo, sortKey }) {
  return cands.map((c) => evaluate(c, budget, promo)).filter(Boolean).sort(SORTERS[sortKey] || SORTERS.rtp);
}
