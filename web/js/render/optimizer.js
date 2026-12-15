import { html, setHtml, setText, $, pct, signed } from '../utils.js';
import { state, currentBundle } from '../state.js';
import { PROMO_BONUS } from '../constants.js';
import { buildCandidates, rankCandidates, evaluate, promoBonus } from '../candidates.js';
import { simulateBankroll } from '../sim.js';
import { renderFanChart } from '../chart.js';

const num = (id, d) => { const n = Number(($(id) || {}).value); return Number.isFinite(n) && n > 0 ? n : d; };
const kpi = (label, value) => html`<div class="kpi"><div class="label">${label}</div><div class="val">${value}</div></div>`;

let cache = { bundle: null, cands: [] };
function candidates() {
  const b = currentBundle();
  if (cache.bundle !== b) cache = { bundle: b, cands: buildCandidates(b) };
  return cache.cands;
}

/* ---------- 1. 玩法优选器 ---------- */
export function renderOptimizer() {
  const budget = num('opt-budget', 20);
  const promo = $('opt-promo').checked;
  const sortKey = $('opt-sort').value;
  const ranked = rankCandidates(candidates(), { budget, promo, sortKey });
  if (!ranked.length) { setHtml('opt-result', html`<p class="muted">预算 ${budget} 元下没有可用玩法，请调高预算。</p>`); setHtml('opt-tbody', ''); return; }

  const best = ranked[0];
  const base = ranked.slice().sort((a, b) => a.rtp - b.rtp)[0];
  const verifiedBest = ranked.find((r) => r.verified) || best;
  setHtml('opt-result', html`
    <div class="callout">
      <strong>按${{ rtp: '返奖率', hit: '至少中一注概率', sigma: '低波动' }[sortKey]}排序，首选：${best.name}</strong>
      （${best.n > 1 ? `${best.n} 注 × ${best.cost} 元` : `${best.cost} 元`}，返奖率 ${pct(best.rtp, 2)}，
      命中概率 ${pct(best.pAny, 2)}，期望亏损 ${best.expectedLoss.toFixed(2)} 元，σ≈${best.sigma.toFixed(1)} 元）。<br>
      <span class="muted">候选里最低返奖率是 ${pct(base.rtp, 2)}，最高 ${pct(Math.max(...ranked.map((r) => r.rtp)), 2)}：
      选对玩法每 ${budget} 元预算期望少亏约 <strong>${(budget * (Math.max(...ranked.map((r) => r.rtp)) - base.rtp)).toFixed(2)} 元</strong>，
      但期望仍为负，改变不了"长期亏损"。${best.verified ? '' : '⚠️ 首选项奖金规则尚未用官方奖金表核对，建议改看已核对的 ' + verifiedBest.name + '。'}</span>
    </div>`);

  setHtml('opt-tbody', ranked.slice(0, 15).map((r, i) => html`
    <tr>
      <td>${i + 1}</td>
      <td><strong>${r.name}</strong><br><span class="muted">${r.source}${r.bonus ? ` · 含加奖 +${r.bonus} 元` : ''}</span></td>
      <td>${r.n > 1 ? `${r.n} 注 / ` : ''}${r.spend} 元</td>
      <td>${pct(r.pAny, 2)}</td>
      <td>${Math.round(r.prize)} 元</td>
      <td><strong>${pct(r.rtp, 2)}</strong></td>
      <td class="neg">-${r.expectedLoss.toFixed(2)} 元</td>
      <td>±${r.sigma.toFixed(1)} 元</td>
      <td>${r.verified ? html`<span class="tag OK">官方奖金表</span>` : html`<span class="tag WARN">待核对</span>`}</td>
    </tr>`));
}

/* ---------- 2. 加奖期对比 ---------- */
export function renderPromoCompare() {
  const rows = candidates().filter((c) => promoBonus(c) > 0 && !c.repeatable)
    .map((c) => ({ c, bonus: promoBonus(c), rtp1: c.rtp, rtp2: c.rtp + (c.p * promoBonus(c)) / c.cost }))
    .sort((a, b) => b.rtp2 - a.rtp2);
  setText('promo-bonus-note', `试算口径：直选 +${PROMO_BONUS.zhixuan} / 组三 +${PROMO_BONUS.zu3} / 组六 +${PROMO_BONUS.zu6} 元（仅官方派奖期有效，是否开启以官方公告为准）`);
  setHtml('promo-tbody', rows.map(({ c, bonus, rtp1, rtp2 }) => html`
    <tr>
      <td>${c.name}</td><td>${c.cost} 元</td><td>${pct(c.p, 2)}</td>
      <td>${Math.round(c.prize)} → <strong>${Math.round(c.prize + bonus)}</strong> 元</td>
      <td>${pct(rtp1, 2)}</td>
      <td><strong>${pct(rtp2, 2)}</strong></td>
      <td class="${rtp2 >= 1 ? 'pos' : ''}">${signed(((rtp2 - rtp1) * 100).toFixed(2))} 个百分点</td>
      <td class="muted">${rtp2 >= 1 ? '返奖率 ≥100%' : '仍 <100%'}</td>
    </tr>`));
}

/* ---------- 3. 连亏 / 破产模拟 ---------- */
export function fillSimProfiles() {
  const sel = $('sim-profile');
  const cur = sel.value;
  const list = candidates().filter((c) => !c.repeatable && c.cost <= 100);
  sel.innerHTML = '';
  for (const c of list) {
    const o = document.createElement('option');
    o.value = c.id; o.textContent = `${c.name}（${c.cost}元 · 返奖率 ${(c.rtp * 100).toFixed(1)}%）`;
    sel.appendChild(o);
  }
  if (list.some((c) => c.id === cur)) sel.value = cur;
}

export function runSimulation() {
  const c = candidates().find((x) => x.id === $('sim-profile').value);
  if (!c) return;
  const promo = $('sim-promo').checked;
  const e = evaluate(c, Math.max(c.cost, 1e9), promo);
  const bankroll = num('sim-bankroll', 1000);
  const periods = Math.min(2000, Math.round(num('sim-periods', 200)));
  const sim = simulateBankroll({ bankroll, cost: c.cost, p: c.p, prize: e.prize, periods, seed: state.simSeed });

  setHtml('sim-kpis', html`
    ${kpi('期内破产概率（本金不足以投下一期）', pct(sim.ruinProb, 1))}
    ${kpi('破产者的中位撑到期数', sim.medianRuinPeriod === null ? '—' : `第 ${sim.medianRuinPeriod} 期`)}
    ${kpi(`第 ${periods} 期本金：中位数`, `${Math.round(sim.medianFinal)} 元`)}
    ${kpi('5% ~ 95% 区间', `${Math.round(sim.p5Final)} ~ ${Math.round(sim.p95Final)} 元`)}
    ${kpi('理论期望亏损 / 期', `${(c.cost * (1 - e.rtp)).toFixed(2)} 元`)}
    ${kpi('95% 情形下最长连黑', `${sim.p95MaxMiss} 期`)}`);
  renderFanChart('sim-chart', sim, bankroll);
  setText('sim-note', `${sim.paths} 条模拟路径（种子 ${state.simSeed}）。浅带 5%~95%，深带 25%~75%，蓝线中位数，橙虚线均值。点"重新模拟"换种子；返奖率 <100% 时，期数越长破产概率越趋近 100%。`);
}

export function renderOptimizerTab() {
  renderOptimizer();
  renderPromoCompare();
  fillSimProfiles();
  runSimulation();
}
