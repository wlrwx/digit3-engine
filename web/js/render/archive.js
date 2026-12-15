import { html, setHtml, setText, $, pct, signed, shortHash } from '../utils.js';
import { PLAY_ORDER_LEDGER } from '../constants.js';

const kpi = (label, value, style) => html`<div class="kpi"><div class="label">${label}</div><div class="val" style="${style || ''}">${value}</div></div>`;
const roiText = (s) => `${signed(s.net_rmb)} 元 (${pct(s.roi)})`;

/** 上一期复盘速览卡（预测页顶部） */
function renderLatestSettled(arch) {
  const card = $('latest-settled-card');
  const ls = arch.latest_settled;
  card.hidden = !(ls && ls.actual_draw && ls.postmortem);
  if (card.hidden) return;

  setText('latest-settled-title', `上一期真实锁盘复盘（第 ${ls.issue} 期 · ${ls.actual_draw.draw_date} 开奖 ${ls.actual_draw.code}）`);
  setText('latest-settled-lock-tag', `锁盘 ${ls.locked_at_beijing} · SHA-256 ${shortHash(ls.sha256, 10)}...`);
  setText('latest-settled-postmortem', ls.postmortem.summary_text);
  setHtml('latest-settled-plays-chips', PLAY_ORDER_LEDGER.filter((id) => ls.plays && ls.plays[id]).map((id) => {
    const p = ls.plays[id];
    const net = `${signed(p.net_rmb)}元`;
    return p.hit
      ? html`<span class="chip hit">${p.name}：中 ${p.hit_code} (${net})</span>`
      : html`<span class="chip">${p.name}：未中 (${net})</span>`;
  }));
}

function recordCard(rec) {
  const badge = rec.status === 'SETTLED'
    ? html`<span class="tag OK">✅ 已开奖复盘 · 开奖号 ${rec.actual_draw.code}</span>`
    : rec.status === 'TAMPERED'
      ? html`<span class="tag HIGH">⚠️ 锁盘哈希校验失败</span>`
      : html`<span class="tag ACCUMULATING">⏳ 已锁盘待开奖</span>`;

  const postmortem = rec.postmortem
    ? html`<div class="banner banner--info"><strong>逐期复盘诊断：</strong>${rec.postmortem.summary_text}</div>`
    : html`<p class="muted mb-8">该期已在开奖前完成不可变锁盘，等待今晚开奖抓取后自动核验结算。</p>`;

  const plays = PLAY_ORDER_LEDGER.filter((id) => rec.plays && rec.plays[id]).map((id) => {
    const p = rec.plays[id];
    const outcome = p.hit === true
      ? html`<span class="tag OK">中奖 +${p.payout_rmb}元（净 ${signed(p.net_rmb)}元）</span>`
      : p.hit === false
        ? html`<span class="tag">未中（${p.net_rmb}元）</span>`
        : html`<span class="tag">${p.tickets_count}注 / ${p.cost_rmb}元 · 待开奖</span>`;
    return html`
      <div class="card card--inset">
        <h2><span>${p.name}</span>${outcome}</h2>
        <div class="chips chips--tight">${(p.numbers || []).map((n) =>
          html`<span class="chip${p.hit_code && n === p.hit_code ? ' hit' : ''}">${n}</span>`)}</div>
      </div>`;
  });

  const spMap = rec.structural_plays || {};
  const spKeys = Object.keys(spMap);
  const structuralBlock = spKeys.length
    ? html`<div class="chips mt-6">${spKeys.map((k) => {
        const sp = spMap[k];
        const txt = sp.hit === true
          ? `${sp.name}：中 ${sp.hit_code || ''} (${signed(sp.net_rmb)}元)`
          : sp.hit === false ? `${sp.name}：未中 (${sp.net_rmb}元)` : `${sp.name}：待开奖`;
        return html`<span class="chip${sp.hit ? ' hit' : ''}">${txt}</span>`;
      })}</div>`
    : '';

  return html`
    <div class="card">
      <h2>
        <span>第 ${rec.issue} 期锁盘预测记录${rec.actual_draw ? `（${rec.actual_draw.draw_date}）` : ''}</span>
        <span class="h2-actions">${badge}<span class="tag" title="${rec.sha256}">SHA-256: ${shortHash(rec.sha256)}...</span></span>
      </h2>
      <p class="muted mb-8">锁盘时间（北京时间）：${rec.locked_at_beijing}</p>
      ${postmortem}
      <div class="grid-2 grid-flush">${plays}</div>
      ${structuralBlock}
    </div>`;
}

export function renderArchive(b) {
  const arch = b.forecast_archive;
  if (!arch) { $('latest-settled-card').hidden = true; return; }

  renderLatestSettled(arch);

  setText('archive-summary-tag',
    `累计锁盘 ${arch.total_locked_issues} 期 · 已复盘 ${arch.settled_locked_issues} 期 · 待开奖 ${arch.pending_locked_issues} 期`);
  setHtml('archive-kpis', html`
    ${kpi('累计铁证锁盘期数', `${arch.total_locked_issues} 期`)}
    ${kpi('已开奖真实复盘', `${arch.settled_locked_issues} 期`)}
    ${kpi('已锁盘待开奖', `${arch.pending_locked_issues} 期`)}
    ${kpi('锁盘哈希完整性',
      arch.tampered_locked_issues ? `异常 ${arch.tampered_locked_issues} 期` : '100% 完整',
      `color:${arch.tampered_locked_issues ? 'var(--bad)' : 'var(--good)'}`)}`);

  const stats = arch.per_play_locked_stats || {};
  setHtml('archive-per-play-tbody', PLAY_ORDER_LEDGER.filter((id) => stats[id]).map((id) => {
    const s = stats[id];
    return html`
      <tr>
        <td><strong>${s.name}</strong></td>
        <td>${s.settled_issues} 期</td><td>${s.hits} 次</td>
        <td>${s.total_cost_rmb} 元</td><td>${s.total_payout_rmb} 元</td>
        <td>${roiText(s)}</td>
      </tr>`;
  }));

  const records = arch.records || [];
  setHtml('archive-records-container', records.length
    ? records.map(recordCard)
    : html`<div class="card"><p class="muted m0">暂无开奖前锁盘记录。</p></div>`);
}
