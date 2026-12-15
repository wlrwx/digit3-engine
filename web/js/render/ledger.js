import { html, setHtml, setText, pct, signed, shortHash } from '../utils.js';
import { state, currentBundle } from '../state.js';


const kpi = (label, value) => html`<div class="kpi"><div class="label">${label}</div><div class="val">${value}</div></div>`;

function sourceBadge(mode) {
  if (mode === 'locked_snapshot') return html`<span class="tag OK">✅ 真实锁盘</span>`;
  if (mode === 'replay_snapshot_tampered') return html`<span class="tag HIGH">⚠️ 快照被篡改·已降级回放</span>`;
  return html`<span class="tag">历史回放</span>`;
}

function forwardBox(f, s) {
  if (!(f.issues_count > 0)) {
    return html`<div class="callout warn"><strong>前向锁盘记录：0 期。</strong>目前没有任何可作为样本外证据的记录，下方数字全部来自历史回放。</div>`;
  }
  const power = f.min_detectable_ratio
    ? html`该样本量只有约 80% 把握检出 <strong>≥ ${f.min_detectable_ratio} 倍</strong> 于理论的命中率（真实命中率需 ≥ ${pct(f.min_detectable_hit_rate)}）。`
    : '该样本量太小，任何结果都无法与随机区分。';
  const since = f.launch_date ? `自项目上线（${f.launch_date} · 期号 ${f.launch_issue || '-'}）起` : '真正的样本外';
  const replayNote = s && s.replay_issues_count > 0
    ? html`<br><span class="muted">另有 ${s.replay_issues_count} 期上线后缺盘自动补算回放（全账本 ${s.issues_count} 期合计投入 ${s.total_cost_rmb} 元 · 净盈亏 ${signed(s.net_rmb)} 元），未计入风控止损。</span>`
    : '';
  return html`<div class="callout"><strong>前向锁盘记录（${since}）：${f.issues_count} 期</strong> · 命中 ${f.hits} 次 · 净盈亏 ${signed(f.net_rmb)} 元（ROI ${pct(f.roi)}）<br><span class="muted">${power}在样本达到数百期之前，这些数字只是流水账，不是结论。</span>${replayNote}</div>`;
}

export function renderVirtualLedger() {
  const b = currentBundle();
  const s = b && b.virtual_ledger && b.virtual_ledger.by_play && b.virtual_ledger.by_play[state.ledgerPlay];
  if (!s) return;

  const f = s.forward || {};
  const hasLocked = (f.issues_count || 0) > 0;
  const kpiSrc = hasLocked ? f : s;
  const kpiScope = hasLocked
    ? `项目上线以来真实锁盘累计（${f.launch_date || ''} 起 · 与顶部风控口径一致）：`
    : '历史回放模拟累计（当前尚无已开奖真实锁盘记录）：';

  document.querySelectorAll('[data-ledger-play]').forEach((btn) => {
    btn.setAttribute('aria-pressed', String(btn.dataset.ledgerPlay === state.ledgerPlay));
  });
  const launchNote = f.launch_issue ? ` · 上线 ${f.launch_issue} 起` : '';
  setText('ledger-lock-count-tag', `${s.name} · 真实锁盘 ${s.locked_issues_count} 期 / 共 ${s.issues_count} 期${launchNote}`);
  setHtml('forward-box', forwardBox(f, s));
  setText('ledger-kpi-scope', kpiScope);
  setHtml('shadow-kpis', html`
    ${kpi('累计真实锁盘投入（独立账户）', `${kpiSrc.total_cost_rmb} 元`)}
    ${kpi('累计奖金 / 命中', `${kpiSrc.total_payout_rmb} 元 (${kpiSrc.hits}/${kpiSrc.issues_count}期)`)}
    ${kpi('策略净盈亏 (ROI)', `${signed(kpiSrc.net_rmb)} 元 (${pct(kpiSrc.roi)})`)}
    ${kpi('同等注数随机理论期望', `${signed(kpiSrc.expected_random_net_rmb ?? 0)} 元 (${pct(kpiSrc.expected_random_roi ?? 0)})`)}`);

  setHtml('ledger-tbody', (s.recent_rows || []).map((r) => {
    const locked = r.source_mode === 'locked_snapshot';
    const lock = locked ? (String(r.sha256_lock || '').length > 16 ? shortHash(r.sha256_lock) + '...' : r.sha256_lock || '-') : '-';
    const net = Number(r.net_rmb || 0);
    const exp = Number(r.expected_random_net_rmb || 0);
    return html`
      <tr>
        <td>${r.issue}<br><span class="muted">${r.draw_date}</span></td>
        <td><code>${r.draw_code}</code></td>
        <td><code>${r.picked_numbers || '-'}</code></td>
        <td>${sourceBadge(r.source_mode)}</td>
        <td>${r.tickets_count} 注 / ${r.cost_rmb} 元</td>
        <td>${r.hit === '1' ? html`<span class="chip hit">中 ${r.payout_rmb} 元</span>` : html`<span class="muted">未中</span>`}</td>
        <td>${signed(net)} 元</td>
        <td class="muted">${exp >= 0 ? '+' : ''}${exp.toFixed(2)} 元</td>
        <td><code>${lock}</code></td>
      </tr>`;
  }));
}

