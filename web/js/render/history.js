import { html, setHtml, $, pct, formatSalesRmb } from '../utils.js';

export function renderPositionStats(b) {
  const ps = b.position_stats_100 || {};
  setHtml('pos-stats-container', ['百位', '十位', '个位'].map((pos) => html`
    <div class="card card--inset">
      <h2><span>${pos}（近100期频次与全量遗漏）</span></h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>数字</th><th>近100期</th><th>当前遗漏</th><th>最大遗漏</th><th>倍率</th></tr></thead>
          <tbody>${(ps[pos] || []).map((r) => {
            const cls = r.interval_ratio >= 2.0 ? 'heat-cold' : r.freq >= 13 ? 'heat-hot' : '';
            return html`
              <tr>
                <td><strong>${r.digit}</strong></td>
                <td>${r.freq} 次 (${pct(r.window_rate, 0)})</td>
                <td><span class="heat-cell ${cls}">${r.current_missing} 期</span></td>
                <td class="muted">${r.max_missing} 期</td>
                <td class="muted">${r.interval_ratio}x</td>
              </tr>`;
          })}</tbody>
        </table>
      </div>
    </div>`));
}

export function renderDraws(b) {
  const hasTrial = Boolean(b.config.has_trial_code && (b.recent_draws || []).some((d) => d.trial_code));
  $('th-trial').hidden = !hasTrial;
  setHtml('draws-tbody', b.recent_draws.map((d) => html`
    <tr>
      <td>${d.issue}</td>
      <td>${d.draw_date}</td>
      <td><code>${d.code}</code></td>
      ${hasTrial ? html`<td><code>${d.trial_code || '-'}</code></td>` : ''}
      <td>${d.sum} / ${d.span}</td>
      <td>${d.group_type}</td>
      <td title="${d.sales_rmb ? Number(d.sales_rmb).toLocaleString('zh-CN') + ' 元' : ''}">${formatSalesRmb(d.sales_rmb)}</td>
      <td class="muted">${d.size_ratio} · ${d.parity_ratio} · ${d.edge_ratio || '-'} · ${d.road_pattern}</td>
    </tr>`));
}

export function renderHalfPack(b) {
  setHtml('halfpack-tbody', b.half_pack_missing.map((m) => html`
    <tr>
      <td>${m.pattern}</td>
      <td>${m.current_missing} 期</td><td>${m.max_missing} 期</td><td>${m.interval_ratio}x</td>
      <td><span class="tag ${m.high_risk_flag ? 'HIGH' : 'LOW'}">${m.high_risk_flag ? '高遗漏警示' : '常规波动'}</span></td>
    </tr>`));
}

export function renderRandomness(b) {
  const rb = b.randomness_baseline;
  if (!rb) return;
  const tag = $('rb-verdict-tag');
  tag.textContent = rb.anomaly_flag ? '⚠️ 分布异常告警' : `基线正常（最小 Holm p=${rb.min_holm_p}）`;
  tag.className = 'tag ' + (rb.anomaly_flag ? 'HIGH' : 'OK');
  $('rb-note').textContent = rb.note || '';
  setHtml('rb-tbody', (rb.tests || []).map((t) => {
    const stat = t.df !== null && t.df !== undefined
      ? `χ²=${t.stat} (df=${t.df})`
      : `${t.id.startsWith('runs_') ? 'z' : 'r'}=${t.stat}`;
    const status = t.status !== 'ok'
      ? html`<span class="tag">样本不足</span>`
      : t.p_holm < rb.anomaly_alpha
        ? html`<span class="tag HIGH">显著偏离</span>`
        : html`<span class="tag OK">与随机一致</span>`;
    return html`
      <tr>
        <td>${t.name}</td><td><code>${stat}</code></td>
        <td>${Number(t.p).toFixed(4)}</td>
        <td><strong>${Number(t.p_holm).toFixed(4)}</strong></td>
        <td class="muted">${Number(t.q_bh).toFixed(4)}</td>
        <td>${status}</td>
      </tr>`;
  }));
}

function experimentResult(e) {
  if (e.data_source_available === false) return '无数据源，无法计算';
  if (e.subtests_count !== undefined) {
    return `${e.subtests_count} 项卡方子检验 · Holm 通过 ${e.holm_hits_count ?? e.bonferroni_hits_count} 项 · 前后复现 ${e.replicated_hits_count} 项（最小 Holm p=${e.min_holm_p ?? e.min_p_value}，${e.min_p_subtest}）`;
  }
  if (e.net_roi !== undefined && e.max_consecutive_miss !== undefined) {
    return `ROI ${pct(e.net_roi)} / 最大连黑 ${e.max_consecutive_miss} 期 / 连黑≥8 共 ${e.circuit_breaker_hits || 0} 次`;
  }
  if (e.first_half_rate !== undefined) {
    return `命中率 ${pct(e.hit_rate, 2)} (精确p=${e.two_sided_p_value}) · 前/后窗 ${pct(e.first_half_rate)}/${pct(e.second_half_rate)}`;
  }
  return `命中率 ${pct(e.hit_rate, 2)} (精确p=${e.two_sided_p_value}) / ROI ${pct(e.net_roi)}`;
}

function experimentBaseline(e) {
  if (e.data_source_available === false) return '—';
  if (e.subtests_count !== undefined) return 'Holm-Bonferroni / BH (α=0.05)';
  if (e.mc_random_avg_roi !== undefined) return `蒙特卡洛均值 ${pct(e.mc_random_avg_roi)}`;
  return `均匀基准 ${pct(e.uniform_baseline_rate, 2)}`;
}

/** EXP-01 数据源缺失时必须如实展示为 BLOCKED，而非静默消失 */
export function renderExperiments(b) {
  setHtml('experiments-tbody', (b.experiments || []).map((e) => html`
    <tr>
      <td><code>${e.id}</code></td>
      <td>${e.name}</td>
      <td>${e.sample_issues} / ${e.min_sample_issues}</td>
      <td>${experimentResult(e)}${e.stat_verdict
        ? html`<br><span class="muted">统计：${e.stat_verdict}（p=${e.two_sided_p_value}）· 风险：${e.risk_verdict}</span>` : ''}</td>
      <td>${experimentBaseline(e)}</td>
      <td><span class="tag ${e.verdict}">${e.verdict}</span></td>
      <td class="muted">${e.note}</td>
    </tr>`));
}
