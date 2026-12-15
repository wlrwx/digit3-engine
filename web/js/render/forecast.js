import { html, setHtml, setText, $, pct } from '../utils.js';
import { PLAY_ORDER_FORECAST, BUDGET_CAP_RMB } from '../constants.js';

const kpi = (label, value, style) => html`<div class="kpi"><div class="label">${label}</div><div class="val" style="${style || ''}">${value}</div></div>`;

export function renderRadars(b) {
  setHtml('radars-container', b.radars.map((r) => html`
    <div class="card card--flush">
      <h2><span>${r.title}</span><span class="tag ${r.risk_level}">${r.tag}</span></h2>
      <p class="mt-6">${r.summary}</p>
      <p class="muted m0">${r.note}</p>
    </div>`));
}

function playExtras(p) {
  const out = [];
  if (p.fc3d_official_hezhi_ref) {
    const hr = p.fc3d_official_hezhi_ref;
    out.push(html`<p class="muted">3D官方14档和数单注参考（和值 ${hr.target_sum}）：2元/注，命中奖金 <code>${hr.official_prize_rmb} 元</code>，理论命中率 ${pct(hr.theoretical_hit_prob)}（返奖率 ${pct(hr.expected_return_rate)}）。</p>`);
  }
  if (p.dan_codes) {
    out.push(html`<p class="muted">不定位双胆：<code>${p.dan_codes.join(', ')}</code> · 拖码：<code>${p.tuo_codes.join(', ')}</code></p>`);
  }
  if (p.fc3d_dingwei_ref) {
    const r = p.fc3d_dingwei_ref;
    out.push(html`<p class="muted">3D定位胆拖参考（百胆 ${r.bai_dan} / 十拖 ${r.shi_tuo.join(',')} / 个拖 ${r.ge_tuo.join(',')}，${r.tickets_count}注/${r.cost_rmb}元）：<code>${r.numbers.join(' ')}</code></p>`);
  }
  if (p.base_digits) {
    out.push(html`<p class="muted">5码复式基码：<code>${p.base_digits.join(', ')}</code></p>`);
  }
  return out;
}

export function renderForecast(b) {
  const fc = b.next_forecast;
  setText('forecast-title', `第 ${fc.target_issue} 期参考号码生成与五大玩法对比（基于前 ${fc.history_issues_used} 期 · 无预测力）`);
  setText('budget-allocation-note', fc.budget_allocation_note || '');

  const total = Number(fc.total_all_plays_cost_rmb || 0);
  const warn = $('plays-budget-warning');
  warn.hidden = total <= BUDGET_CAP_RMB;
  if (total > BUDGET_CAP_RMB) {
    setHtml(warn, html`<span>⚠️ 以下五大玩法若同时购买，单期合计 <strong>${total} 元</strong>，是 ${BUDGET_CAP_RMB} 元预算锁的 ${(total / BUDGET_CAP_RMB).toFixed(1)} 倍。<strong>只能择一参考</strong>，切勿叠加满配。</span><span class="tag CIRCUIT_BREAKER_TRIGGERED">超出预算锁</span>`);
  }

  const top3 = fc.position_top3;
  setHtml('forecast-overview-kpis', html`
    ${kpi('百位参考前3码', top3['百位'].join(' / '))}
    ${kpi('十位参考前3码', top3['十位'].join(' / '))}
    ${kpi('个位参考前3码', top3['个位'].join(' / '))}
    ${kpi('均匀先验收缩比', (fc.params.prior_shrinkage * 100).toFixed(0) + '%')}`);

  setHtml('plays-cards-container', PLAY_ORDER_FORECAST.map((pid) => {
    const p = fc.plays[pid];
    return html`
      <div class="card card--inset">
        <h2><span>${p.name}</span><span class="tag ${p.within_budget ? 'OK' : 'HIGH'}">${p.tickets_count}注 / ${p.cost_rmb}元</span></h2>
        <div class="chips">${p.numbers.map((n) => html`<span class="chip">${n}</span>`)}</div>
        ${playExtras(p)}
        <p class="muted mt-6 m0">理论单期覆盖率 ${pct(p.theoretical_hit_prob, 2)} · 单次奖金 ${p.single_hit_prize_rmb} 元 · ${p.rationale}</p>
      </div>`;
  }));
}

const TIER_LABEL = { LOW: '低波动', MEDIUM: '中高波动' };

export function renderVariance(b) {
  setHtml('variance-profiles-tbody', (b.variance_profiles || []).map((v) => html`
    <tr>
      <td><strong>${v.name}</strong><br><span class="muted">${v.note}</span></td>
      <td>${v.cost_rmb} 元</td>
      <td>${pct(v.hit_prob, 2)}</td>
      <td>${v.single_hit_prize_rmb} 元</td>
      <td class="muted">${v.expected_net_rmb.toFixed(2)} 元 (${pct(v.expected_return_rate)})</td>
      <td><strong>±${v.std_dev_rmb.toFixed(2)} 元</strong></td>
      <td>约 ${v.p95_max_miss_streak} 期</td>
      <td><span class="tag ${v.risk_level}">${TIER_LABEL[v.risk_level] || '极高波动'}</span></td>
    </tr>`));
}

export function renderCoverage(b) {
  setHtml('coverage-plays-tbody', b.coverage.plays.map((x) => html`
    <tr><td>${x.name}</td><td><span class="tag OK">${x.status}</span></td><td class="muted">${x.detail}</td></tr>`));
  setHtml('coverage-filters-chips', b.coverage.filters.map((f) => html`<span class="chip">${f}</span>`));
}

