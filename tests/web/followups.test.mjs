import test from 'node:test';
import assert from 'node:assert/strict';
import { monthProfitProb } from '../../web/js/candidates.js';
import { duplicateStrategies } from '../../web/js/chart.js';
import { isIssueClosed } from '../../web/js/render/today.js';

test('整月盈利概率与二项分布精确值一致', () => {
  // 组六 10 注：单期 6% 中 173 元，31 期投 620 元，需中 4 次及以上
  let p = 0;
  const comb = (n, k) => (k === 0 ? 1 : (comb(n, k - 1) * (n - k + 1)) / k);
  for (let k = 4; k <= 31; k++) p += comb(31, k) * 0.06 ** k * 0.94 ** (31 - k);
  const got = monthProfitProb([{ payout: 0, prob: 0.94 }, { payout: 173, prob: 0.06 }], 20);
  assert.ok(Math.abs(got - p) < 1e-9, `${got} vs ${p}`);
});

test('开奖日 21:00（北京时间）起视为停售', () => {
  assert.equal(isIssueClosed('2026-12-24', new Date('2026-12-24T12:59:00Z')), false);
  assert.equal(isIssueClosed('2026-12-24', new Date('2026-12-24T13:00:00Z')), true);
});

test('逐项相同的策略只保留第一条', () => {
  const s = { total_cost_rmb: 20, total_payout_rmb: 0 };
  const win = {
    strategy_order: ['a', 'b', 'c'],
    strategy_summaries: { a: s, b: { ...s }, c: { ...s, total_payout_rmb: 173 } },
    equity_curve: [{ cum_net: { a: -20, b: -20, c: 153 } }],
  };
  assert.deepEqual(duplicateStrategies(win), { b: 'a' });
});

test('多档 PMF 精确剪枝与暴力枚举一致，且不可能盈利时返回 0', () => {
  const pmf = [
    { payout: 0, prob: 0.729 },
    { payout: 2, prob: 0.243 },
    { payout: 12, prob: 0.027 },
    { payout: 230, prob: 0.001 },
  ];
  const spend = 2;
  const periods = 5;
  const threshold = spend * periods;
  let exact = 0;
  const dfs = (step, sum, prob) => {
    if (step === periods) {
      if (sum > threshold) exact += prob;
      return;
    }
    for (const row of pmf) dfs(step + 1, sum + row.payout, prob * row.prob);
  };
  dfs(0, 0, 1);
  const got = monthProfitProb(pmf, spend, periods);
  assert.ok(Math.abs(got - exact) < 1e-12, `${got} vs ${exact}`);
  assert.equal(monthProfitProb([{ payout: 0, prob: 0.5 }, { payout: 2, prob: 0.5 }], 2, 31), 0);
});
