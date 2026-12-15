import { html, setHtml, setText, $, pct, signed } from '../utils.js';
import { state, currentBundle } from '../state.js';
import { PLAY_ORDER_FORECAST } from '../constants.js';
import { renderArenaChart, renderEquityChart } from '../chart.js';

function verdictBadge(s) {
  if (s.within_random_band !== false) return html`<span class="tag OK">与随机无异</span>`;
  // 五玩法同时检验：越界但 Holm 校正后不显著，只算多重比较噪声（WARN）
  return s.significant_after_correction === false
    ? html`<span class="tag WARN">越界·校正后不显著</span>`
    : html`<span class="tag HIGH">超出随机区间</span>`;
}

const dailyCell = (p) => p.hit
  ? html`<span class="chip hit">中 +${p.net_rmb}元</span>`
  : html`<span class="muted">未中 (${p.net_rmb}元)</span>`;

export function renderWalkForward() {
  const b = currentBundle();
  const wf = b && (b.walk_forward_windows || {})[state.wfWindow];
  if (!wf) return;

  document.querySelectorAll('[data-wf-window]').forEach((btn) => {
    btn.setAttribute('aria-pressed', String(btn.dataset.wfWindow === state.wfWindow));
  });
  setText('wf-summary-title', `后续 ${wf.eval_days} 期逐日滚动回测汇总（${wf.issue_range}）`);
  setText('wf-daily-tag', wf.daily_records_truncated
    ? `展示最近 ${wf.daily_records.length} 期（共 ${wf.eval_days} 期）` : `共 ${wf.eval_days} 期`);

  renderEquityChart(wf);

  setHtml('wf-summary-tbody', PLAY_ORDER_FORECAST.map((id) => {
    const s = wf.play_summaries[id];
    const ci = s.hit_rate_ci95 || [0, 1];
    const band = s.random_band_net_rmb || [0, 0];
    return html`
      <tr>
        <td>${s.name}</td>
        <td>${s.days} 期</td>
        <td>${s.hits} 次</td>
        <td>${pct(s.hit_rate)} (${pct(ci[0])}~${pct(ci[1])}) / ${pct(s.theoretical_hit_prob, 2)}</td>
        <td>${s.total_cost_rmb} 元</td>
        <td>${s.total_payout_rmb} 元</td>
        <td>${signed(s.net_rmb)} 元 (${pct(s.roi)})</td>
        <td>${signed(s.random_expected_net_rmb)} 元 (${pct(s.random_expected_roi)})</td>
        <td class="muted">${band[0]} ~ ${band[1]} 元</td>
        <td>${verdictBadge(s)}<br>
          <span class="muted">p=${s.vs_random_p_value}${s.vs_random_p_holm !== undefined ? ` / Holm ${s.vs_random_p_holm}` : ''}</span><br>
          <span class="muted">${s.min_detectable_ratio ? `功效：仅能检出 ≥${s.min_detectable_ratio}× 理论命中率` : '功效：此窗口无法检出差异'}</span></td>
      </tr>`;
  }));

  setHtml('wf-tuning-tbody', wf.tuning_suggestions.map((t) => html`
    <tr>
      <td><strong>${t.area}</strong></td>
      <td><code>${t.current_value}</code></td>
      <td>${t.recommended_action}</td>
      <td class="muted">${t.reason}</td>
    </tr>`));

  setHtml('wf-daily-tbody', wf.daily_records.map((d) => html`
    <tr>
      <td>${d.issue}<br><span class="muted">${d.draw_date}</span></td>
      <td><code>${d.actual_code}</code></td>
      <td>和${d.actual_sum} / 跨${d.actual_span} / ${d.actual_group_type}</td>
      ${['zhixuan', 'hezhi', 'dantuo', 'zu3', 'zu6'].map((id) => html`<td>${dailyCell(d.plays[id])}</td>`)}
    </tr>`));
}

export function renderStrategyArena() {
  const b = currentBundle();
  const arena = b && b.strategy_arena;
  const win = arena && arena.windows && arena.windows[state.arenaWindow];
  if (!win) return;

  document.querySelectorAll('[data-arena-window]').forEach((btn) => {
    btn.setAttribute('aria-pressed', String(btn.dataset.arenaWindow === state.arenaWindow));
  });
  setText('arena-summary-title', `多策略实验室（${win.eval_days} 期并行无未来函数回测 · ${win.issue_range}）`);
  renderArenaChart(win);

  const order = win.strategy_order || [];
  setHtml('arena-tbody', order.map((sid) => {
    const s = win.strategy_summaries[sid];
    const saved = Number(s.saved_loss_vs_baseline_rmb || 0);
    return html`
      <tr>
        <td><strong>${s.name}</strong></td>
        <td>${s.active_days} / ${s.paused_days} / ${s.downshift_days}</td>
        <td>${pct(s.hit_rate, 1)} / <span class="muted">${pct(s.theoretical_hit_prob, 1)}</span></td>
        <td>${s.profit_days} 期 (${pct(s.profit_rate, 1)} vs ${pct(s.theoretical_profit_prob, 1)})</td>
        <td>${s.total_cost_rmb} / ${s.total_payout_rmb} 元</td>
        <td>${signed(s.net_rmb)} 元<br><span class="muted">实亏 ${pct(s.loss_rate, 1)} vs 理论 ${pct(s.theoretical_loss_rate, 1)}</span></td>
        <td>${s.max_drawdown_rmb} 元<br><span class="muted">最长连亏 ${s.max_consecutive_miss} 期</span></td>
        <td class="${saved >= 0 ? 'pos' : 'neg'}">${signed(saved)} 元<br><span class="muted">省投入 ${s.saved_cost_vs_baseline_rmb} 元</span></td>
        <td class="muted">${s.vs_random_p_holm}</td>
      </tr>`;
  }));
}

