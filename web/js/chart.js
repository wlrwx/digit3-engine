// 累计盈亏曲线（零依赖 SVG）：五大玩法 + 随机理论期望 + 随机 5%~95% 区间带

import { html, setHtml, $ } from './utils.js';
import { EQUITY_SERIES } from './constants.js';

const W = 760, H = 200;
const M = { left: 54, right: 18, top: 14, bottom: 26 };
const valueOf = (pt, key) => (key === 'rand_zu6' ? pt.cum_random_expected.zu6 : pt.cum_net[key]);

export function renderEquityChart(wf) {
  const curve = wf.equity_curve || [];
  if (curve.length < 2) {
    setHtml('wf-chart-legend', '');
    setHtml('wf-chart-svg', html`<span class="muted">样本点不足，暂不绘制曲线。</span>`);
    return;
  }

  setHtml('wf-chart-legend', html`
    ${EQUITY_SERIES.map((s) => html`<span><i class="dot" style="--dot:${s.color}"></i>${s.label}</span>`)}
    <span><i class="dot dot--band"></i>随机 5%~95% 区间(组六)</span>`);

  // Y 轴范围
  let minY = 0, maxY = 0;
  for (const pt of curve) {
    for (const s of EQUITY_SERIES) {
      const v = valueOf(pt, s.key);
      if (v < minY) minY = v;
      if (v > maxY) maxY = v;
    }
    if (pt.cum_random_band) {
      minY = Math.min(minY, pt.cum_random_band.low);
      maxY = Math.max(maxY, pt.cum_random_band.high);
    }
  }
  const pad = Math.max(20, (maxY - minY) * 0.12);
  minY -= pad; maxY += pad;

  const plotW = W - M.left - M.right;
  const plotH = H - M.top - M.bottom;
  const x = (i) => M.left + (i / (curve.length - 1)) * plotW;
  const y = (v) => M.top + ((maxY - v) / (maxY - minY || 1)) * plotH;
  const f = (n) => n.toFixed(1);
  const zeroY = y(0);

  const lines = EQUITY_SERIES.map((s) => {
    const pts = curve.map((pt, i) => `${f(x(i))},${f(y(valueOf(pt, s.key)))}`).join(' ');
    return html`<polyline fill="none" stroke="${s.color}" stroke-width="${s.dashed ? 1.6 : 2}"
      ${s.dashed ? html`stroke-dasharray="5,4"` : ''} points="${pts}" />`;
  });

  const upper = [], lower = [];
  curve.forEach((pt, i) => {
    if (!pt.cum_random_band) return;
    upper.push(`${f(x(i))},${f(y(pt.cum_random_band.high))}`);
    lower.unshift(`${f(x(i))},${f(y(pt.cum_random_band.low))}`);
  });
  const band = upper.length
    ? html`<polygon points="${upper.concat(lower).join(' ')}" fill="#94a3b8" fill-opacity="0.16" stroke="none" />` : '';

  setHtml('wf-chart-svg', html`
    <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="累计净盈亏曲线：五大玩法对比随机理论期望">
      <line class="zero-line" x1="${M.left}" y1="${f(zeroY)}" x2="${W - M.right}" y2="${f(zeroY)}" />
      <text x="${M.left - 6}" y="${f(M.top + 8)}" text-anchor="end">${Math.round(maxY)}元</text>
      <text x="${M.left - 6}" y="${f(zeroY + 4)}" text-anchor="end">0元</text>
      <text x="${M.left - 6}" y="${f(H - M.bottom - 3)}" text-anchor="end">${Math.round(minY)}元</text>
      <text x="${M.left}" y="${H - 6}" text-anchor="start">${curve[0].issue}</text>
      <text x="${W - M.right}" y="${H - 6}" text-anchor="end">${curve[curve.length - 1].issue}</text>
      ${band}${lines}
    </svg>`);
}

/** 与排在前面的策略逐项相同的策略 → { 重复者: 原策略 } */
export function duplicateStrategies(win) {
  const curve = (win && win.equity_curve) || [];
  const sums = (win && win.strategy_summaries) || {};
  const key = (sid) => JSON.stringify([
    sums[sid]?.total_cost_rmb, sums[sid]?.total_payout_rmb,
    curve.map((pt) => (pt.cum_net || {})[sid]),
  ]);
  const seen = new Map();
  const out = {};
  for (const sid of (win && win.strategy_order) || []) {
    const k = key(sid);
    if (seen.has(k)) out[sid] = seen.get(k);
    else seen.set(k, sid);
  }
  return out;
}

/** 4 策略 Arena 累计净盈亏曲线 */
export function renderArenaChart(arenaWin) {
  const curve = (arenaWin && arenaWin.equity_curve) || [];
  if (curve.length < 2) {
    setHtml('arena-chart-legend', '');
    setHtml('arena-chart-svg', html`<span class="muted">样本点不足，暂不绘制曲线。</span>`);
    return;
  }
  const order = arenaWin.strategy_order || [];
  const sums = arenaWin.strategy_summaries || {};
  const dup = duplicateStrategies(arenaWin);
  const drawn = order.filter((sid) => !dup[sid]);
  setHtml('arena-chart-legend', drawn.map((sid) => {
    const s = sums[sid] || {};
    return html`<span><i class="dot" style="--dot:${s.color || '#94a3b8'}"></i>${s.name || sid}</span>`;
  }));

  let minY = 0; let maxY = 0;
  for (const pt of curve) {
    for (const sid of order) {
      const v = Number((pt.cum_net || {})[sid] || 0);
      if (v < minY) minY = v;
      if (v > maxY) maxY = v;
    }
  }
  const pad = Math.max(20, (maxY - minY) * 0.12);
  minY -= pad; maxY += pad;
  const plotW = W - M.left - M.right;
  const plotH = H - M.top - M.bottom;
  const x = (i) => M.left + (i / (curve.length - 1)) * plotW;
  const y = (v) => M.top + ((maxY - v) / (maxY - minY || 1)) * plotH;
  const f = (n) => n.toFixed(1);
  const zeroY = y(0);

  const lines = drawn.map((sid) => {
    const s = sums[sid] || {};
    const pts = curve.map((pt, i) => `${f(x(i))},${f(y(Number((pt.cum_net || {})[sid] || 0)))}`).join(' ');
    return html`<polyline fill="none" stroke="${s.color || '#94a3b8'}" stroke-width="${s.dashed ? 1.6 : 2}"
      ${s.dashed ? html`stroke-dasharray="5,4"` : ''} points="${pts}" />`;
  });

  setHtml('arena-chart-svg', html`
    <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="4策略并行实测累计净盈亏曲线">
      <line class="zero-line" x1="${M.left}" y1="${f(zeroY)}" x2="${W - M.right}" y2="${f(zeroY)}" />
      <text x="${M.left - 6}" y="${f(M.top + 8)}" text-anchor="end">${Math.round(maxY)}元</text>
      <text x="${M.left - 6}" y="${f(zeroY + 4)}" text-anchor="end">0元</text>
      <text x="${M.left - 6}" y="${f(H - M.bottom - 3)}" text-anchor="end">${Math.round(minY)}元</text>
      <text x="${M.left}" y="${H - 6}" text-anchor="start">${curve[0].issue}</text>
      <text x="${W - M.right}" y="${H - 6}" text-anchor="end">${curve[curve.length - 1].issue}</text>
      ${lines}
    </svg>`);
}

/** 本金扇形图：5%~95% / 25%~75% 分位带 + 中位数 + 均值 + 可选月度上限中位线 */
export function renderFanChart(targetId, sim, bankroll, guardedSim = null) {
  const { xs, bands } = sim;
  const FW = 760, FH = 220;
  const m = { left: 54, right: 18, top: 14, bottom: 26 };
  let maxY = bankroll, minY = 0;
  for (const b of bands) { maxY = Math.max(maxY, b.p95, b.mean); minY = Math.min(minY, b.p5); }
  if (guardedSim) {
    for (const b of guardedSim.bands) { maxY = Math.max(maxY, b.p50); minY = Math.min(minY, b.p50); }
  }
  maxY *= 1.05;
  const plotW = FW - m.left - m.right, plotH = FH - m.top - m.bottom;
  const last = xs[xs.length - 1] || 1;
  const x = (t) => m.left + (t / last) * plotW;
  const y = (v) => m.top + ((maxY - v) / (maxY - minY || 1)) * plotH;
  const f = (n) => n.toFixed(1);
  const poly = (hi, lo) => xs.map((t, i) => `${f(x(t))},${f(y(bands[i][hi]))}`)
    .concat(xs.map((t, i) => [t, i]).reverse().map(([t, i]) => `${f(x(t))},${f(y(bands[i][lo]))}`)).join(' ');
  const line = (arr, key) => xs.map((t, i) => `${f(x(t))},${f(y(arr[i][key]))}`).join(' ');
  const guardedLine = guardedSim
    ? html`<polyline fill="none" stroke="#22c55e" stroke-width="2.2" points="${line(guardedSim.bands, 'p50')}" />`
    : '';

  setHtml(targetId, html`
    <svg class="chart-svg" viewBox="0 0 ${FW} ${FH}" role="img" aria-label="本金随期数变化的模拟分布">
      <line class="zero-line" x1="${m.left}" y1="${f(y(bankroll))}" x2="${FW - m.right}" y2="${f(y(bankroll))}" />
      <polygon points="${poly('p95', 'p5')}" fill="#4f8cff" fill-opacity="0.14" />
      <polygon points="${poly('p75', 'p25')}" fill="#4f8cff" fill-opacity="0.26" />
      <polyline fill="none" stroke="#4f8cff" stroke-width="2" points="${line(bands, 'p50')}" />
      <polyline fill="none" stroke="#f59e0b" stroke-width="1.6" stroke-dasharray="5,4" points="${line(bands, 'mean')}" />
      ${guardedLine}
      <text x="${m.left - 6}" y="${f(m.top + 8)}" text-anchor="end">${Math.round(maxY)}元</text>
      <text x="${m.left - 6}" y="${f(y(bankroll) + 4)}" text-anchor="end">本金</text>
      <text x="${m.left - 6}" y="${f(FH - m.bottom)}" text-anchor="end">${Math.round(minY)}元</text>
      <text x="${m.left}" y="${FH - 6}" text-anchor="start">第 0 期</text>
      <text x="${FW - m.right}" y="${FH - 6}" text-anchor="end">第 ${last} 期</text>
    </svg>`);
}
