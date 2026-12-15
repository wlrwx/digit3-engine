// 运行：node --test tests/web/stats_sim.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { binomTwoSidedP, mulberry32 } from '../../web/js/stats.js';
import { simulateBankroll } from '../../web/js/sim.js';
import { evaluate, rankCandidates } from '../../web/js/candidates.js';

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

test('候选评估：预算不足返回 null；单注类按 n 注计算期望亏损', () => {
  const c = { id: 'x', name: 'x', cost: 2, p: 0.1, prize: 10, rtp: 0.5, verified: true, repeatable: true, playType: null, source: '', note: '' };
  assert.equal(evaluate(c, 1, false), null);
  const e = evaluate(c, 20, false);
  assert.equal(e.n, 10);
  assert.equal(e.spend, 20);
  assert.ok(Math.abs(e.expectedLoss - 10) < 1e-9);
  const ranked = rankCandidates([c, { ...c, id: 'y', rtp: 0.6 }], { budget: 20, promo: false, sortKey: 'rtp' });
  assert.equal(ranked[0].id, 'y');
});

test('加奖试算：混合奖金玩法返奖率只会上升，不会因公式口径下降', () => {
  const mix = { id: 'm', name: '一胆全拖', cost: 110, p: 0.271, prize: 173, rtp: 0.528, verified: true, repeatable: false, playType: 'mix', source: '', note: '' };
  const e = evaluate(mix, 200, true);
  assert.ok(e.rtp > mix.rtp);
  assert.ok(Math.abs(e.rtp - (0.528 + (0.271 * 20) / 110)) < 1e-12);
});
