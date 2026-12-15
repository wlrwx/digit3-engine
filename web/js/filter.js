// 缩水筛选：纯函数，不依赖 DOM，便于单测

import { PRIME_SET, EDGE_SET, TICKET_PRICE_RMB, BUDGET_CAP_RMB } from './constants.js';

export const DEFAULT_FILTER = Object.freeze({
  betMode: 'direct',          // direct | group
  sumMin: 12, sumMax: 16,
  spanMin: 3, spanMax: 7,
  dan: [], kill: [],          // number[]
  gtype: '组六',              // 组六 | 组三 | ALL
  big: 'ALL', odd: 'ALL', prime: 'ALL', edge: 'ALL', // 'ALL' | '1,2' | '2' | '1'
  road: 'ALL',                // ALL | '3' | '2'
  exTractor: true, exGStraight: false, exRoad: true, exExtSum: false,
  budgetTrim: false,
});

const UNIFORM = Array(10).fill(0.1);
const countOf = (digits, set) => digits.reduce((n, d) => n + (set.has(d) ? 1 : 0), 0);
const allowed = (opt, n) => opt === 'ALL' || opt.split(',').map(Number).includes(n);

/** 把 "3, 6，9" 解析为 [3,6,9] */
export function parseDigitList(text) {
  return (text || '')
    .split(/[,，\s]+/)
    .filter(Boolean)
    .map((x) => parseInt(x, 10))
    .filter((x) => !Number.isNaN(x));
}

function groupType(a, b, c) {
  const u = new Set([a, b, c]).size;
  return u === 1 ? '豹子' : u === 2 ? '组三' : '组六';
}

/**
 * @param {typeof DEFAULT_FILTER} f 筛选条件
 * @param {number[][]} weights  [百位, 十位, 个位] 各 10 个权重
 * @param {number} budgetCapRmb 预算上限（元），默认 20
 */
export function computeFilter(f, weights = [UNIFORM, UNIFORM, UNIFORM], budgetCapRmb = BUDGET_CAP_RMB) {
  const [w0, w1, w2] = weights;
  const kills = new Set(f.kill);
  const dans = new Set(f.dan);
  const direct = [];
  const isGroup = f.betMode === 'group';
  const tractorIgnoredInGroup = isGroup && Boolean(f.exTractor);

  for (let a = 0; a < 10; a++) {
    for (let b = 0; b < 10; b++) {
      for (let c = 0; c < 10; c++) {
        const digits = [a, b, c];
        if (kills.has(a) || kills.has(b) || kills.has(c)) continue;
        if (dans.size && ![...dans].every((d) => digits.includes(d))) continue;

        const sum = a + b + c;
        if (sum < f.sumMin || sum > f.sumMax) continue;
        if (f.exExtSum && (sum <= 8 || sum >= 19)) continue;

        const span = Math.max(a, b, c) - Math.min(a, b, c);
        if (span < f.spanMin || span > f.spanMax) continue;

        const gt = groupType(a, b, c);
        if (f.gtype !== 'ALL' && gt !== f.gtype) continue;

        if (!allowed(f.big, digits.filter((d) => d >= 5).length)) continue;
        if (!allowed(f.odd, digits.filter((d) => d % 2 === 1).length)) continue;
        if (!allowed(f.prime, countOf(digits, PRIME_SET))) continue;
        if (!allowed(f.edge, countOf(digits, EDGE_SET))) continue;

        const roadUnique = new Set(digits.map((d) => d % 3)).size;
        if (f.road !== 'ALL' && roadUnique !== parseInt(f.road, 10)) continue;

        // 定位拖拉机（如 123/321）仅在直选定位口径下生效；组选去重下不误扣组选分值
        if (!isGroup && f.exTractor && ((b - a === 1 && c - b === 1) || (a - b === 1 && b - c === 1))) continue;
        const sorted = [...digits].sort((x, y) => x - y);
        if (f.exGStraight && sorted[1] - sorted[0] === 1 && sorted[2] - sorted[1] === 1) continue;
        if (f.exRoad && roadUnique === 1) continue;

        direct.push({ code: `${a}${b}${c}`, sorted: sorted.join(''), gt, score: w0[a] * w1[b] * w2[c] });
      }
    }
  }

  const byScore = (x, y) => y.score - x.score || x.code.localeCompare(y.code);
  let items;
  if (isGroup) {
    const groups = new Map();
    for (const it of direct) {
      if (it.gt === '豹子') continue;
      const g = groups.get(it.sorted);
      if (g) g.score += it.score;
      else groups.set(it.sorted, { code: it.sorted, score: it.score, mult: it.gt === '组六' ? 6 : 3 });
    }
    items = [...groups.values()].sort(byScore);
  } else {
    items = direct.map((x) => ({ code: x.code, score: x.score, mult: 1 })).sort(byScore);
  }

  const rawCount = items.length;
  const maxTickets = Math.max(0, Math.floor(budgetCapRmb / TICKET_PRICE_RMB));
  if (f.budgetTrim && items.length > maxTickets) items = items.slice(0, maxTickets);

  const count = items.length;
  const cost = count * TICKET_PRICE_RMB;
  const coverage = items.reduce((acc, x) => acc + x.mult, 0) / 1000;
  return {
    items,
    count,
    rawCount,
    cost,
    coverage,
    overBudget: cost > budgetCapRmb,
    tractorIgnoredInGroup,
  };
}
