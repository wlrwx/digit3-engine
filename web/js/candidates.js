// 精确离散 PMF 玩法候选池与帕累托优化器（消除同开奖期独立近似）

import { PROMO_BONUS } from './constants.js';

const typeFromName = (name) =>
  /组六|10选5/.test(name) ? 'zu6' : /组三/.test(name) ? 'zu3' : /直选/.test(name) ? 'zhixuan' : null;

const defaultPmf = (p, prize, tier = null) => [
  { payout: 0, prob: Math.max(0, 1 - p), tier: null },
  { payout: prize, prob: p, tier },
];

/** 从离散奖金分布 PMF 统一计算命中率、盈利概率、返奖率、亏损率、精确标准差与连黑预期 */
export function evaluatePmf(payoutPmf, cost) {
  let hitProb = 0;
  let profitProb = 0;
  let expPayout = 0;
  let expSq = 0;
  let maxPrize = 0;
  for (const row of payoutPmf) {
    const pay = Number(row.payout || 0);
    const prob = Number(row.prob || 0);
    if (pay > 0) {
      hitProb += prob;
      if (pay > maxPrize) maxPrize = pay;
    }
    if (pay > cost) profitProb += prob;
    expPayout += pay * prob;
    expSq += pay * pay * prob;
  }
  const sigma = Math.sqrt(Math.max(0, expSq - expPayout * expPayout));
  const rtp = cost > 0 ? expPayout / cost : 0;
  const lossRate = 1 - rtp;
  const p95Miss = hitProb >= 1 ? 0 : hitProb <= 0 ? 9999 : Math.ceil(Math.log(0.05) / Math.log(1 - hitProb));
  return {
    hitProb,
    profitProb,
    expectedPayout: expPayout,
    expectedLoss: cost - expPayout,
    rtp,
    lossRate,
    sigma,
    maxPrize,
    p95Miss,
  };
}

function applyPromoToPmf(pmf, promo, promoUplift) {
  if (!promo || !promoUplift) return pmf.map((x) => ({ ...x }));
  const map = new Map();
  for (const row of pmf) {
    const pay = Number(row.payout || 0);
    const tier = row.tier || null;
    const tiers = row.tiers || null;
    let bonus = 0;
    if (pay > 0) {
      if (tiers) {
        for (const [t, cnt] of Object.entries(tiers)) {
          bonus += Number(cnt || 0) * Number(promoUplift[t] || 0);
        }
      } else if (tier) {
        bonus = Number(promoUplift[tier] || 0);
      }
    }
    const nextPay = pay + bonus;
    const tiersKey = tiers ? JSON.stringify(Object.entries(tiers).sort()) : '';
    const key = `${nextPay}|${tier || ''}|${tiersKey}`;
    const prev = map.get(key);
    if (prev) prev.prob += Number(row.prob || 0);
    else {
      const item = { payout: nextPay, prob: Number(row.prob || 0), tier };
      if (tiers) item.tiers = tiers;
      map.set(key, item);
    }
  }
  return [...map.values()].sort((a, b) => a.payout - b.payout);
}

function scaleDisjointPmf(pmf, n) {
  const out = [];
  let missProb = 1;
  for (const row of pmf) {
    const pay = Number(row.payout || 0);
    if (pay > 0) {
      const p = Number(row.prob || 0) * n;
      missProb -= p;
      const item = { payout: pay, prob: p, tier: row.tier || null };
      if (row.tiers) item.tiers = row.tiers;
      out.push(item);
    }
  }
  out.unshift({ payout: 0, prob: Math.max(0, missProb), tier: null });
  return out;
}

function multiplyPmf(pmf, mult) {
  return pmf.map((row) => {
    const item = { payout: Number(row.payout || 0) * mult, prob: Number(row.prob || 0), tier: row.tier || null };
    if (row.tiers) item.tiers = row.tiers;
    return item;
  });
}

export function buildCandidates(bundle) {
  const out = [];
  const seen = new Set();
  const push = (c) => {
    const key = `${c.cost}|${c.p.toFixed(4)}|${Math.round(c.prize)}|${c.repeatable}|${c.maxDistinctBets}`;
    if (seen.has(key)) return;
    seen.add(key);
    out.push(c);
  };

  // 1) 结构性精选和数覆盖包（仅 3D）
  const covTables = (bundle.portfolio_optimizer && bundle.portfolio_optimizer.coverage_tables) || {};
  for (const hp of covTables.hezhi_corridor_packs || []) {
    push({
      id: hp.play_id,
      name: hp.name,
      cost: hp.cost_rmb,
      p: hp.hit_prob,
      prize: 15,
      rtp: hp.rtp,
      verified: true,
      repeatable: false,
      maxDistinctBets: 1,
      overlapMode: 'disjoint',
      playType: hp.play_type || 'hezhi_pack',
      payoutPmf: hp.payout_pmf,
      source: '和数精选',
      note: '官方和数多档组合，命中即净盈利',
    });
  }

  // 2) 圈内包号手法
  for (const t of bundle.play_templates || []) {
    push({
      id: t.template_id,
      name: t.name,
      cost: t.cost_rmb,
      p: t.theoretical_hit_prob,
      prize: t.single_hit_prize_rmb,
      rtp: t.expected_return_rate,
      verified: true,
      repeatable: false,
      maxDistinctBets: 1,
      overlapMode: 'disjoint',
      playType: t.play_type,
      payoutPmf: t.payout_pmf || defaultPmf(t.theoretical_hit_prob, t.single_hit_prize_rmb, t.play_type),
      source: '包号手法',
      note: t.note || '',
    });
  }

  // 3) 方差配置
  for (const v of bundle.variance_profiles || []) {
    const pType = typeFromName(v.name);
    push({
      id: v.profile_id,
      name: v.name,
      cost: v.cost_rmb,
      p: v.hit_prob,
      prize: v.single_hit_prize_rmb,
      rtp: v.expected_return_rate,
      verified: true,
      repeatable: false,
      maxDistinctBets: 1,
      overlapMode: 'disjoint',
      playType: pType,
      payoutPmf: v.payout_pmf || defaultPmf(v.hit_prob, v.single_hit_prize_rmb, pType),
      source: '方差配置',
      note: v.note || '',
    });
  }

  // 4) 官方单注玩法 + 3D 和数 14 档
  const rt = bundle.rtp_table || {};
  for (const p of rt.plays || []) {
    if (!p.hit_prob) continue;
    push({
      id: p.play_id,
      name: p.name,
      cost: p.cost_rmb,
      p: p.hit_prob,
      prize: p.expected_payout_rmb / p.hit_prob,
      rtp: p.rtp,
      verified: Boolean(p.verified),
      repeatable: true,
      maxDistinctBets: p.max_distinct_bets || 1,
      overlapMode: p.overlap_mode || 'disjoint',
      playType: p.play_type || null,
      payoutPmf: p.payout_pmf || defaultPmf(p.hit_prob, p.expected_payout_rmb / p.hit_prob, p.play_type || null),
      source: '单注玩法',
      note: p.note || '',
    });
  }
  for (const r of rt.hezhi_sums || []) {
    push({
      id: r.play_id,
      name: `3D ${r.name}`,
      cost: r.cost_rmb,
      p: r.hit_prob,
      prize: r.prize_rmb,
      rtp: r.rtp,
      verified: Boolean(r.verified),
      repeatable: true,
      maxDistinctBets: r.max_distinct_bets || 2,
      overlapMode: r.overlap_mode || 'disjoint',
      playType: r.play_type || 'hezhi_other',
      payoutPmf: r.payout_pmf || defaultPmf(r.hit_prob, r.prize_rmb, r.play_type || null),
      source: '和数档',
      note: r.note || '',
    });
  }
  return out;
}

export const promoBonus = (c, promoUplift = PROMO_BONUS) => (c.playType ? Number(promoUplift[c.playType] || 0) : 0);

function resolveScaledPmf(c, maxN, promo, promoUplift, allocMode, covTables) {
  const rawPmf = c.payoutPmf || defaultPmf(c.p, c.prize, c.playType || null);
  const basePmf = applyPromoToPmf(rawPmf, promo, promoUplift);
  let n = 1;
  let pmf = basePmf;
  let cappedByCoverage = false;
  let fallbackToMultiplier = false;
  let modeNote = '';

  if (!c.repeatable) {
    n = 1;
  } else if (allocMode === 'multiplier') {
    n = maxN;
    pmf = multiplyPmf(basePmf, n);
    modeNote = n > 1 ? `同号 ${n} 倍投` : '';
  } else {
    const overlapMode = c.overlapMode || 'disjoint';
    const maxDistinct = Number(c.maxDistinctBets || maxN);
    if (overlapMode === 'single_event') {
      n = maxN;
      pmf = multiplyPmf(basePmf, n);
      fallbackToMultiplier = n > 1;
      modeNote = n > 1 ? `全盘仅 1 项，按 ${n} 倍投计` : '';
    } else if (overlapMode === 'disjoint') {
      n = Math.min(maxN, maxDistinct);
      cappedByCoverage = maxN > maxDistinct;
      pmf = scaleDisjointPmf(basePmf, n);
      if (cappedByCoverage) modeNote = `满覆盖上限 ${n * c.cost} 元`;
    } else if (covTables[c.id]) {
      n = Math.min(maxN, maxDistinct);
      cappedByCoverage = maxN > maxDistinct;
      const entry = covTables[c.id][String(n)];
      if (entry && entry.payout_pmf) {
        pmf = applyPromoToPmf(entry.payout_pmf, promo, promoUplift);
      } else {
        n = maxN;
        pmf = multiplyPmf(basePmf, n);
        fallbackToMultiplier = n > 1;
      }
      if (cappedByCoverage) modeNote = `满覆盖上限 ${n * c.cost} 元`;
    } else {
      n = maxN;
      pmf = multiplyPmf(basePmf, n);
      fallbackToMultiplier = n > 1;
      modeNote = n > 1 ? '存在非对称重叠，按单注倍投精确计' : '';
    }
  }
  return { n, pmf, cappedByCoverage, fallbackToMultiplier, modeNote };
}

/**
 * 精确评估一个候选在给定预算、加奖与资金分配方式下的真实离散指标
 * @param {object} c
 * @param {number} budget
 * @param {boolean} promo
 * @param {'coverage'|'multiplier'} allocMode
 * @param {{coverageTables?: object, promoUplift?: object}} ctx
 */
/** 同一买法连续买 periods 期后，总奖金大于总投入的精确概率（对单期 PMF 做卷积） */
export function monthProfitProb(payoutPmf, spend, periods = 31) {
  if (!Array.isArray(payoutPmf) || !payoutPmf.length || periods <= 0) return 0;
  const threshold = spend * periods;
  const rows = payoutPmf
    .map((r) => ({ payout: Number(r.payout || 0), prob: Number(r.prob || 0) }))
    .filter((r) => r.prob > 0);
  const maxPayout = rows.reduce((m, r) => Math.max(m, r.payout), 0);
  if (maxPayout * periods <= threshold) return 0;
  let dist = new Map([[0, 1]]);
  let winProb = 0;
  for (let t = 0; t < periods; t++) {
    const remMax = maxPayout * (periods - 1 - t);
    const next = new Map();
    for (const [total, q] of dist) {
      for (const row of rows) {
        const p = q * row.prob;
        const v = total + row.payout;
        if (v > threshold) winProb += p;
        else if (v + remMax > threshold) next.set(v, (next.get(v) || 0) + p);
      }
    }
    dist = next;
  }
  return winProb;
}

export function evaluate(c, budget, promo = false, allocMode = 'coverage', ctx = {}) {
  if (!Number.isFinite(budget) || c.cost > budget) return null;
  const promoUplift = ctx.promoUplift || PROMO_BONUS;
  const covTables = ctx.coverageTables || {};
  const maxN = Math.floor(budget / c.cost);
  if (maxN < 1) return null;

  const { n, pmf, cappedByCoverage, fallbackToMultiplier, modeNote } = resolveScaledPmf(
    c, maxN, promo, promoUplift, allocMode, covTables,
  );
  const noPromo = promo
    ? resolveScaledPmf(c, maxN, false, promoUplift, allocMode, covTables)
    : null;

  const spend = n * c.cost;
  const m = evaluatePmf(pmf, spend);
  const noPromoEval = noPromo ? evaluatePmf(noPromo.pmf, spend) : m;

  return {
    ...c,
    n,
    spend,
    prize: m.maxPrize || c.prize,
    rtp: m.rtp,
    lossRate: m.lossRate,
    bonus: promo ? Math.max(0, Math.round(m.maxPrize - noPromoEval.maxPrize)) : 0,
    pAny: m.hitProb,
    hitProb: m.hitProb,
    profitProb: m.profitProb,
    monthProfit: monthProfitProb(pmf, spend),
    expectedLoss: m.expectedLoss,
    sigma: m.sigma,
    p95Miss: m.p95Miss,
    payoutPmf: pmf,
    cappedByCoverage,
    fallbackToMultiplier,
    modeNote,
  };
}

/** 不进榜单的退化组合：永远赚不到钱，或多半只是拿回一部分本金 */
export const isDegenerate = (x) => x.profitProb <= 1e-9 || (x.hitProb >= 0.5 && x.profitProb < 0.05);

const winProb = (x) => x.profitProb ?? x.hitProb;

/** 标记帕累托非支配解（目标：lossRate↓, 盈利概率↑, sigma↓）与原型标签 */
export function markPareto(list) {
  const eps = 1e-9;
  for (const a of list) {
    let dominated = false;
    for (const b of list) {
      if (b === a) continue;
      if (
        b.lossRate <= a.lossRate + eps &&
        winProb(b) >= winProb(a) - eps &&
        b.sigma <= a.sigma + eps &&
        (b.lossRate < a.lossRate - eps || winProb(b) > winProb(a) + eps || b.sigma < a.sigma - eps)
      ) {
        dominated = true;
        break;
      }
    }
    a.isPareto = !dominated;
    a.archetypes = [];
  }
  if (list.length) {
    const minLoss = [...list].sort((a, b) => a.lossRate - b.lossRate || winProb(b) - winProb(a) || a.sigma - b.sigma)[0];
    const maxHit = [...list].sort((a, b) => winProb(b) - winProb(a) || a.lossRate - b.lossRate || a.sigma - b.sigma)[0];
    const lowVar = [...list].sort((a, b) => a.sigma - b.sigma || a.lossRate - b.lossRate || winProb(b) - winProb(a))[0];
    minLoss.archetypes.push('min_loss');
    maxHit.archetypes.push('max_hit');
    lowVar.archetypes.push('low_variance');
  }
  return list;
}

const SORTERS = {
  month: (a, b) => b.monthProfit - a.monthProfit || a.lossRate - b.lossRate,
  rtp: (a, b) => b.rtp - a.rtp || b.hitProb - a.hitProb || a.sigma - b.sigma,
  hit: (a, b) => winProb(b) - winProb(a) || b.rtp - a.rtp || a.sigma - b.sigma,
  sigma: (a, b) => a.sigma - b.sigma || b.rtp - a.rtp,
};

export function rankCandidates(cands, { budget, promo = false, sortKey = 'rtp', allocMode = 'coverage', paretoOnly = false, ctx = {} }) {
  const evaluated = markPareto(
    cands.map((c) => evaluate(c, budget, promo, allocMode, ctx)).filter((x) => x && !isDegenerate(x)),
  );
  const filtered = paretoOnly ? evaluated.filter((x) => x.isPareto) : evaluated;
  return filtered.sort(SORTERS[sortKey] || SORTERS.rtp);
}
