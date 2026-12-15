import { html, setHtml, setText, $, pct, signed } from '../utils.js';
import { state, currentBundle, strategyConfig } from '../state.js';
import { buildCandidates, rankCandidates, evaluate, promoBonus } from '../candidates.js';
import { compareActiveRisk, simulateBankroll } from '../sim.js';
import { renderFanChart } from '../chart.js';

const num = (id, d) => { const n = Number(($(id) || {}).value); return Number.isFinite(n) && n > 0 ? n : d; };
const kpi = (label, value) => html`<div class="kpi"><div class="label">${label}</div><div class="val">${value}</div></div>`;

let cache = { bundle: null, cands: [] };
function candidates() {
  const b = currentBundle();
  if (cache.bundle !== b) cache = { bundle: b, cands: buildCandidates(b) };
  return cache.cands;
}

function optimizerCtx(b) {
  const sc = strategyConfig();
  return {
    coverageTables: (b && b.portfolio_optimizer && b.portfolio_optimizer.coverage_tables) || {},
    promoUplift: sc.demo_promo_uplift || {},
  };
}

/* ---------- 1. 玩法优选器 ---------- */
export function renderOptimizer() {
  const b = currentBundle();
  const sc = strategyConfig();
  const budget = num('opt-budget', sc.single_issue_budget_cap_rmb || 20);
  const allocMode = $('opt-alloc') ? $('opt-alloc').value : 'coverage';
  const promo = $('opt-promo').checked;
  const paretoOnly = $('opt-pareto-only') ? $('opt-pareto-only').checked : false;
  const sortKey = $('opt-sort').value;

  const ctx = optimizerCtx(b);
  const rawRanked = rankCandidates(candidates(), { budget, promo, sortKey, allocMode, paretoOnly: false, ctx });
  const deduped = [];
  const seenEval = new Set();
  for (const r of rawRanked) {
    const k = `${r.spend}|${r.hitProb.toFixed(4)}|${r.rtp.toFixed(4)}|${r.sigma.toFixed(2)}`;
    if (seenEval.has(k)) continue;
    seenEval.add(k);
    deduped.push(r);
  }
  const allRanked = deduped;
  const ranked = paretoOnly ? allRanked.filter((x) => x.isPareto) : allRanked;

  if (!ranked.length) {
    setHtml('opt-result', html`<p class="muted">预算 ${budget} 元下没有可用玩法，请调高预算。</p>`);
    setHtml('opt-tbody', '');
    return;
  }

  const best = ranked[0];
  const minRtp = Math.min(...allRanked.map((r) => r.rtp));
  const maxRtp = Math.max(...allRanked.map((r) => r.rtp));
  const verifiedBest = ranked.find((r) => r.verified) || best;
  setHtml('opt-result', html`
    <div class="callout">
      <strong>按${{ rtp: '返奖率（最低亏损）', hit: '命中概率', sigma: '最低波动' }[sortKey]}排序，首选：${best.name}</strong>
      （花费 ${best.spend} 元${best.n > 1 ? ` · ${best.n} 注` : ''}${best.modeNote ? ` · ${best.modeNote}` : ''}，命中率 ${pct(best.hitProb, 1)}，盈利概率 ${pct(best.profitProb, 1)}，返奖率 ${pct(best.rtp, 2)}，亏损率 ${pct(best.lossRate, 2)}，σ=±${best.sigma.toFixed(1)} 元）。<br>
      <span class="muted">当前候选返奖率跨度 ${pct(minRtp, 2)} ~ ${pct(maxRtp, 2)}：选对玩法每 ${best.spend} 元预算期望少亏约 <strong>${(best.spend * (maxRtp - minRtp)).toFixed(2)} 元</strong>，但数学期望仍为负。${best.verified ? '' : '⚠️ 首选项为规则文字解释口径，可对照已核对官方表项：' + verifiedBest.name + '。'}</span>
    </div>`);

  setHtml('opt-tbody', ranked.slice(0, 18).map((r, i) => {
    const archTag = r.archetypes && r.archetypes.includes('min_loss') ? '最低亏损'
      : r.archetypes && r.archetypes.includes('max_hit') ? '最高命中'
        : r.archetypes && r.archetypes.includes('low_variance') ? '最低波动' : '';
    return html`
      <tr>
        <td>${i + 1}</td>
        <td><strong>${r.name}</strong><br><span class="muted">${r.source}${r.modeNote ? ` · ${r.modeNote}` : ''}${r.bonus ? ` · 加奖+${r.bonus}元` : ''}</span></td>
        <td>${r.n > 1 ? `${r.n} 注 / ` : ''}${r.spend} 元</td>
        <td>${pct(r.hitProb, 1)}</td>
        <td>${pct(r.profitProb, 1)}</td>
        <td><strong>${pct(r.rtp, 2)}</strong><br><span class="muted">亏 ${pct(r.lossRate, 2)}</span></td>
        <td class="neg">-${r.expectedLoss.toFixed(2)} 元</td>
        <td>±${r.sigma.toFixed(1)} 元</td>
        <td>
          ${r.isPareto ? html`<span class="tag PARETO">帕累托${archTag ? `·${archTag}` : ''}</span> ` : ''}
          ${r.verified ? html`<span class="tag OK">官方表</span>` : html`<span class="tag WARN">待核对</span>`}
        </td>
      </tr>`;
  }));
}

/* ---------- 2. 加奖期对比与回本门槛 ---------- */
export function renderPromoCompare() {
  const b = currentBundle();
  const sc = strategyConfig();
  const uplift = sc.demo_promo_uplift || {};
  const ctx = optimizerCtx(b);

  const rows = candidates()
    .filter((c) => !c.repeatable)
    .map((c) => {
      const e0 = evaluate(c, 1e9, false, 'coverage', ctx);
      const e1 = evaluate(c, 1e9, true, 'coverage', ctx);
      const bonus = promoBonus(c, uplift) || e1.bonus || 0;
      return { c, bonus, e0, e1 };
    })
    .filter((row) => row.e1.rtp > row.e0.rtp + 1e-6)
    .sort((a, b) => b.e1.rtp - a.e1.rtp);

  setText('promo-bonus-note', `试算口径：直选 +${uplift.zhixuan || 0} / 组三 +${uplift.zu3 || 0} / 组六 +${uplift.zu6 || 0} / 3D和数12·15 +${uplift.hezhi_12_15 || 0} 元（仅官方派奖期有效，以官网公告为准）`);
  setHtml('promo-tbody', rows.map(({ c, bonus, e0, e1 }) => {
    const prizeText = c.playType === 'mix'
      ? html`173/346/1040 → <strong>${173 + Number(uplift.zu6 || 0)}/${346 + Number(uplift.zu3 || 0)}/${1040 + Number(uplift.zhixuan || 0)}</strong> 元`
      : html`${Math.round(c.prize)} → <strong>${Math.round(c.prize + bonus)}</strong> 元`;
    return html`
      <tr>
        <td>${c.name}</td><td>${c.cost} 元</td><td>${pct(e0.hitProb, 2)}</td>
        <td>${prizeText}</td>
        <td>${pct(e0.rtp, 2)}</td>
        <td><strong>${pct(e1.rtp, 2)}</strong></td>
        <td class="${e1.rtp >= 1 ? 'pos' : ''}">${signed(((e1.rtp - e0.rtp) * 100).toFixed(2))} 个百分点</td>
        <td class="muted">${e1.rtp >= 1 ? '返奖率 ≥100%' : '仍 <100%'}</td>
      </tr>`;
  }));

  const thresholds = (b && b.promo_thresholds) || [];
  setHtml('promo-threshold-tbody', thresholds.map((t) => html`
    <tr>
      <td><strong>${t.name}</strong>${t.note ? html`<br><span class="muted">${t.note}</span>` : ''}</td>
      <td>${t.cost_rmb} 元</td>
      <td>${pct(t.hit_prob, 2)}</td>
      <td>${pct(t.base_rtp, 2)}</td>
      <td>+${t.uplift_for_rtp_60} 元</td>
      <td>+${t.uplift_for_rtp_75} 元</td>
      <td>+${t.uplift_for_rtp_90} 元</td>
      <td><strong>+${t.uplift_for_rtp_100} 元</strong></td>
      <td>+${t.demo_uplift_rmb} 元 → <strong>${pct(t.demo_rtp, 2)}</strong></td>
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

function resolveDownshiftTarget(b, cands, baseEval, promo, ctx) {
  const lot = state.lottery;
  if (lot === 'fc3d') {
    const found = cands.find((x) => x.id === 'hezhi_pack_12_15');
    if (found && found.cost < baseEval.spend) {
      const ev = evaluate(found, 1e9, promo, 'coverage', ctx);
      return { downshiftCost: ev.spend, downshiftPmf: ev.payoutPmf, label: found.name };
    }
  }
  // 排列3 或已低至 ≤4 元时：6元轻仓组六 3注
  if (baseEval.spend > 6) {
    const bonus = promo ? Number((ctx.promoUplift || {}).zu6 || 0) : 0;
    return {
      downshiftCost: 6,
      downshiftPmf: [{ payout: 0, prob: 0.982 }, { payout: 173 + bonus, prob: 0.018 }],
      label: '轻仓组六 3注(6元)',
    };
  }
  return { downshiftCost: baseEval.spend, downshiftPmf: baseEval.payoutPmf, label: baseEval.name };
}

export function runSimulation() {
  const b = currentBundle();
  const cands = candidates();
  const c = cands.find((x) => x.id === $('sim-profile').value);
  if (!c) return;

  const sc = strategyConfig();
  const riskCfg = sc.active_risk || {};
  const ctx = optimizerCtx(b);
  const promo = $('sim-promo').checked;
  const useActiveRisk = $('sim-active-risk') ? $('sim-active-risk').checked : false;
  const e = evaluate(c, Math.max(c.cost, 1e9), promo, 'coverage', ctx);
  const bankroll = num('sim-bankroll', 1000);
  const periods = Math.min(2000, Math.round(num('sim-periods', 200)));

  const baseOpts = {
    bankroll,
    cost: e.spend,
    payoutPmf: e.payoutPmf,
    periods,
    seed: state.simSeed,
  };

  let sim;
  let guarded = null;
  if (useActiveRisk) {
    const ds = resolveDownshiftTarget(b, cands, e, promo, ctx);
    const cmp = compareActiveRisk(baseOpts, {
      enabled: true,
      downshiftMiss: riskCfg.downshift_miss_threshold ?? 4,
      downshiftCost: ds.downshiftCost,
      downshiftPmf: ds.downshiftPmf,
      pauseMiss: sc.max_consecutive_miss_circuit_breaker ?? 8,
      cooldownPeriods: riskCfg.pause_cooldown_periods ?? 3,
    });
    sim = cmp.unguarded;
    guarded = cmp.guarded;
    setHtml('sim-compare-note', html`
      <div class="callout">
        <strong>主动风控实测对照（绿线 vs 蓝线，降档目标：${ds.label} ${ds.downshiftCost}元）：</strong>
        破产概率 <strong>${pct(sim.ruinProb, 1)} → ${pct(guarded.ruinProb, 1)}</strong>，
        中位终值 <strong>${Math.round(sim.medianFinal)} → ${Math.round(guarded.medianFinal)} 元</strong>，
        中位最大回撤 <strong>${Math.round(sim.medianMaxDrawdown)} → ${Math.round(guarded.medianMaxDrawdown)} 元</strong>
        （平均休战保护 ${guarded.meanPausedPeriods.toFixed(1)} 期，平均少花 ${(sim.meanSpent - guarded.meanSpent).toFixed(0)} 元）。
      </div>`);
  } else {
    sim = simulateBankroll(baseOpts);
    setHtml('sim-compare-note', '');
  }

  setHtml('sim-kpis', html`
    ${kpi('无风控破产概率', pct(sim.ruinProb, 1))}
    ${kpi('破产中位撑到期数', sim.medianRuinPeriod === null ? '—' : `第 ${sim.medianRuinPeriod} 期`)}
    ${kpi(`第 ${periods} 期中位本金`, `${Math.round(sim.medianFinal)} 元`)}
    ${kpi('5% ~ 95% 终值区间', `${Math.round(sim.p5Final)} ~ ${Math.round(sim.p95Final)} 元`)}
    ${kpi('单期期望亏损', `${e.expectedLoss.toFixed(2)} 元`)}
    ${kpi('95% 最长净亏连黑', `${Math.round(sim.p95MaxMiss)} 期`)}`);
  renderFanChart('sim-chart', sim, bankroll, guarded);
  setText('sim-note', `${sim.paths} 条多档离散 PMF 模拟路径（种子 ${state.simSeed}）。浅带 5%~95%，深带 25%~75%，蓝线无风控中位数，橙虚线均值${guarded ? '，绿实线开启主动风控中位数' : ''}。`);
}

export function renderOptimizerTab() {
  renderOptimizer();
  renderPromoCompare();
  fillSimProfiles();
  runSimulation();
}
