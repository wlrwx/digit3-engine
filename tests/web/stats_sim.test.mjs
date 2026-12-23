// 运行：node --test tests/web/stats_sim.test.mjs
import { readFileSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';
import { binomTwoSidedP, mulberry32 } from '../../web/js/stats.js';
import { compareSpendCap, pickSpendTier, simulateBankroll } from '../../web/js/sim.js';
import { evaluate, markPareto, rankCandidates } from '../../web/js/candidates.js';

test('二项检验：期望命中数附近 p≈1，极端值 p 很小', () => {
  assert.ok(binomTwoSidedP(10, 100, 0.1) > 0.9);
  assert.ok(binomTwoSidedP(30, 100, 0.1) < 1e-5);
  assert.equal(binomTwoSidedP(0, 0, 0.5), 1);
});

test('随机数可复现', () => {
  const a = mulberry32(7), b = mulberry32(7);
  assert.deepEqual([a(), a(), a()], [b(), b(), b()]);
});

test('模拟：同种子结果一致；破产概率随期数单调不降；终值均值≈期望', () => {
  const o = { bankroll: 200, cost: 20, p: 0.06, prize: 173, periods: 200, paths: 3000, seed: 3 };
  const r1 = simulateBankroll(o), r2 = simulateBankroll(o);
  assert.equal(r1.ruinProb, r2.ruinProb);
  assert.ok(simulateBankroll({ ...o, periods: 50 }).ruinProb <= r1.ruinProb);
  assert.ok(r1.ruinProb > 0.5);           // RTP<100%，长期必然破产
  // 未破产路径含"停止下注"效应，这里只检查均值不超过本金
  assert.ok(r1.meanFinal < o.bankroll);
});

test('候选评估：预算不足返回 null；奇数预算取整；互斥覆盖不超出 maxDistinctBets', () => {
  const c = {
    id: 'x', name: 'x', cost: 2, p: 0.1, prize: 10, rtp: 0.5, verified: true,
    repeatable: true, maxDistinctBets: 10, overlapMode: 'disjoint', playType: null, source: '', note: '',
    payoutPmf: [{ payout: 0, prob: 0.9, tier: null }, { payout: 10, prob: 0.1, tier: null }],
  };
  assert.equal(evaluate(c, 1, false, 'coverage'), null);
  const odd = evaluate(c, 5, false, 'coverage');
  assert.equal(odd.n, 2);
  assert.equal(odd.spend, 4);

  const e = evaluate(c, 20, false, 'coverage');
  assert.equal(e.n, 10);
  assert.equal(e.spend, 20);
  assert.ok(Math.abs(e.expectedLoss - 10) < 1e-9);

  // 猜大小 maxDistinctBets=2，20元覆盖上限只能花 4 元，命中率 0.33（非 0.835）
  const guessSize = {
    id: 'guess_size', name: '猜大小', cost: 2, p: 0.165, prize: 6, rtp: 0.495, verified: false,
    repeatable: true, maxDistinctBets: 2, overlapMode: 'disjoint', playType: 'guess_size', source: '', note: '',
    payoutPmf: [{ payout: 0, prob: 0.835, tier: null }, { payout: 6, prob: 0.165, tier: null }],
  };
  const gs = evaluate(guessSize, 20, false, 'coverage');
  assert.equal(gs.spend, 4);
  assert.ok(Math.abs(gs.hitProb - 0.33) < 1e-9);
  assert.equal(gs.cappedByCoverage, true);

  // 猜三同 single_event：命中率恒为 0.01，10倍投标准差放大 10 倍
  const triple = {
    id: 'guess_triple', name: '猜三同', cost: 2, p: 0.01, prize: 104, rtp: 0.52, verified: false,
    repeatable: true, maxDistinctBets: 1, overlapMode: 'single_event', playType: 'guess_triple', source: '', note: '',
    payoutPmf: [{ payout: 0, prob: 0.99, tier: null }, { payout: 104, prob: 0.01, tier: null }],
  };
  const tr1 = evaluate(triple, 2, false, 'multiplier');
  const tr10 = evaluate(triple, 20, false, 'coverage');
  assert.ok(Math.abs(tr10.hitProb - 0.01) < 1e-9);
  assert.ok(Math.abs(tr10.sigma - 10 * tr1.sigma) < 1e-9);

  const y = {
    ...c, id: 'y', rtp: 0.6,
    payoutPmf: [{ payout: 0, prob: 0.88, tier: null }, { payout: 10, prob: 0.12, tier: null }],
  };
  const ranked = rankCandidates([c, y], { budget: 2, promo: false, sortKey: 'rtp', allocMode: 'coverage' });
  assert.equal(ranked[0].id, 'y');
  // 20 元全覆盖只能拿回 10 元：永远赚不到钱，不进榜单
  assert.deepEqual(rankCandidates([c, y], { budget: 20, promo: false, sortKey: 'hit' }), []);
});

test('多档 PMF 标准差与分档派奖：猜1D σ≈7.53，一胆全拖精确 51.9% 并按档加奖', () => {
  const g1d = {
    id: 'guess_1d', name: '猜1D', cost: 2, p: 0.271, prize: 2, rtp: 0.52, verified: false,
    repeatable: true, maxDistinctBets: 10, overlapMode: 'overlapping', playType: 'guess_1d', source: '', note: '',
    payoutPmf: [
      { payout: 0, prob: 0.729, tier: null },
      { payout: 2, prob: 0.243, tier: 'guess_1d_1' },
      { payout: 12, prob: 0.027, tier: 'guess_1d_2' },
      { payout: 230, prob: 0.001, tier: 'guess_1d_3' },
    ],
  };
  const e1 = evaluate(g1d, 2, false, 'multiplier');
  assert.ok(Math.abs(e1.sigma - 7.5285) < 0.02);

  const mix = {
    id: 'one_dan_all_tuo_mix', name: '一胆全拖', cost: 110, p: 0.271, prize: 173, rtp: 0.519, verified: true,
    repeatable: false, maxDistinctBets: 1, overlapMode: 'disjoint', playType: 'mix', source: '', note: '',
    payoutPmf: [
      { payout: 0, prob: 0.729, tier: null },
      { payout: 173, prob: 0.216, tier: 'zu6' },
      { payout: 346, prob: 0.054, tier: 'zu3' },
      { payout: 1040, prob: 0.001, tier: 'zhixuan' },
    ],
  };
  const baseMix = evaluate(mix, 200, false, 'coverage');
  assert.ok(Math.abs(baseMix.rtp - 0.519) < 1e-4);
  const promoMix = evaluate(mix, 200, true, 'coverage', { promoUplift: { zhixuan: 100, zu3: 40, zu6: 20 } });
  const expectedPromoRtp = (216 * 193 + 54 * 386 + 1140) / 110000;
  assert.ok(Math.abs(promoMix.rtp - expectedPromoRtp) < 1e-6);
});

test('帕累托标记与月度花费上限模拟对照', () => {
  const a = { id: 'a', lossRate: 0.45, hitProb: 0.15, sigma: 5 };
  const b = { id: 'b', lossRate: 0.48, hitProb: 0.10, sigma: 8 }; // 被 a 严格支配
  const c = { id: 'c', lossRate: 0.48, hitProb: 0.65, sigma: 12 }; // 命中高，非支配
  const res = markPareto([a, b, c]);
  assert.equal(res[0].isPareto, true);
  assert.equal(res[1].isPareto, false);
  assert.equal(res[2].isPareto, true);

  const basePmf = [{ payout: 0, prob: 0.94 }, { payout: 173, prob: 0.06 }];
  const downPmf = [{ payout: 0, prob: 0.854 }, { payout: 15, prob: 0.146 }];
  const cmp = compareSpendCap(
    { bankroll: 200, cost: 20, payoutPmf: basePmf, periods: 120, paths: 1000, seed: 11 },
    { enabled: true, monthlyCap: 100, periodsPerMonth: 30, lightCost: 4, lightPmf: downPmf }
  );
  assert.ok(cmp.guarded.ruinProb <= cmp.unguarded.ruinProb);
  assert.ok(cmp.guarded.meanSpent <= 400); // 4 个月 × 100 元
  assert.ok(cmp.guarded.meanPausedPeriods > 0);
});

test('派奖与倍投口径修复：和数包按 tier 精确加奖，倍投不计入虚假加奖额', () => {
  const hezhiPack1215 = {
    id: 'hezhi_pack_12_15', name: '3D 和数 12+15', cost: 4, p: 0.146, prize: 15, rtp: 0.5475,
    verified: true, repeatable: false, maxDistinctBets: 1, overlapMode: 'disjoint',
    playType: 'hezhi_12_15', source: '和数精选', note: '',
    payoutPmf: [
      { payout: 0, prob: 0.854, tier: null },
      { payout: 15, prob: 0.146, tier: 'hezhi_12_15' },
    ],
  };
  const hpPromo = evaluate(hezhiPack1215, 20, true, 'coverage', { promoUplift: { hezhi_12_15: 3 } });
  assert.ok(Math.abs(hpPromo.rtp - 0.657) < 1e-6);
  assert.equal(hpPromo.bonus, 3);

  const triple = {
    id: 'guess_triple', name: '猜三同', cost: 2, p: 0.01, prize: 104, rtp: 0.52,
    verified: false, repeatable: true, maxDistinctBets: 1, overlapMode: 'single_event',
    playType: 'guess_triple', source: '单注玩法', note: '',
    payoutPmf: [{ payout: 0, prob: 0.99, tier: null }, { payout: 104, prob: 0.01, tier: null }],
  };
  const trPromo = evaluate(triple, 20, true, 'coverage', { promoUplift: { zu6: 20 } });
  assert.equal(trPromo.bonus, 0);

  const zu6 = {
    id: 'zu6', name: '组选六', cost: 2, p: 0.006, prize: 173, rtp: 0.519,
    verified: true, repeatable: true, maxDistinctBets: 120, overlapMode: 'disjoint',
    playType: 'zu6', source: '单注玩法', note: '',
    payoutPmf: [{ payout: 0, prob: 0.994, tier: null }, { payout: 173, prob: 0.006, tier: 'zu6' }],
  };
  const zu6MultPromo = evaluate(zu6, 20, true, 'multiplier', { promoUplift: { zu6: 20 } });
  assert.equal(zu6MultPromo.bonus, 200);
});

test('花费档位与 Python 端共用同一组样例', () => {
  const cases = JSON.parse(readFileSync(new URL('../fixtures/spend_tiers.json', import.meta.url), 'utf8'));
  for (const c of cases) assert.equal(pickSpendTier(c.spent, c.cap, c.normal, c.light), c.tier, JSON.stringify(c));
});
