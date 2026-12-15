// 运行：node --test tests/web/filter.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { computeFilter, DEFAULT_FILTER, parseDigitList } from '../../web/js/filter.js';

const run = (over = {}) => computeFilter({ ...DEFAULT_FILTER, ...over });
const open = { sumMin: 0, sumMax: 27, spanMin: 0, spanMax: 9, gtype: 'ALL', exTractor: false, exRoad: false };

test('无任何限制时直选共 1000 注、覆盖率 100%', () => {
  const r = run(open);
  assert.equal(r.count, 1000);
  assert.equal(r.coverage, 1);
});

test('组选去重：组六 120 + 组三 90 = 210 注，覆盖 990 个直选号（豹子被排除）', () => {
  const r = run({ ...open, betMode: 'group' });
  assert.equal(r.count, 210);
  assert.equal(r.coverage, 0.99);
});

test('杀号与胆码', () => {
  const r = run({ ...open, kill: [0], dan: [5] });
  assert.ok(r.items.every((x) => !x.code.includes('0') && x.code.includes('5')));
});

test('预算截断：最多 10 注 / 20 元，且不超预算', () => {
  const r = run({ ...open, budgetTrim: true });
  assert.equal(r.count, 10);
  assert.equal(r.cost, 20);
  assert.equal(r.overBudget, false);
  assert.ok(r.rawCount > 10);
});

test('权重排序：权重大的号码排在前面', () => {
  const w = Array(10).fill(0.1);
  const hi = w.slice(); hi[7] = 0.5;
  const r = computeFilter({ ...DEFAULT_FILTER, ...open }, [hi, w, w]);
  assert.ok(r.items[0].code.startsWith('7'));
});

test('定位拖拉机 123/321 可被排除', () => {
  const codes = run({ ...open, exTractor: true }).items.map((x) => x.code);
  assert.ok(!codes.includes('123') && !codes.includes('321') && codes.includes('132'));
});

test('parseDigitList 支持中英文逗号与空格', () => {
  assert.deepEqual(parseDigitList('3, 6，9 x'), [3, 6, 9]);
});

test('支持传入自定义 budgetCapRmb（如 6 元截断为 3 注）', () => {
  const r = computeFilter({ ...DEFAULT_FILTER, ...open, budgetTrim: true }, undefined, 6);
  assert.equal(r.count, 3);
  assert.equal(r.cost, 6);
  assert.equal(r.overBudget, false);
});

test('组选模式下开启定位拖拉机排除不会误扣 123 组选分值', () => {
  const rOn = computeFilter({ ...DEFAULT_FILTER, ...open, betMode: 'group', exTractor: true });
  const rOff = computeFilter({ ...DEFAULT_FILTER, ...open, betMode: 'group', exTractor: false });
  assert.equal(rOn.tractorIgnoredInGroup, true);
  assert.equal(rOn.count, rOff.count);
  const itemOn = rOn.items.find((x) => x.code === '123');
  const itemOff = rOff.items.find((x) => x.code === '123');
  assert.equal(itemOn.score, itemOff.score);
});
