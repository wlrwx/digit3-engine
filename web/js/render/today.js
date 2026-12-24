// 首页"今日卡片"与"按建议执行"账本。数值全部由后端算好，这里只负责展示。

import { html, setHtml, $, pct, signed } from '../utils.js';

const kpi = (label, value) => html`<div class="kpi"><div class="label">${label}</div><div class="val">${value}</div></div>`;

const MODE_LABELS = {
  NORMAL: ['常规', 'NORMAL'],
  TRIM: ['额度收尾', 'DOWNSHIFT'],
  PAUSE: ['本期不买', 'PAUSE'],
  PROMO_BOOST: ['派奖期', 'PROMO_BOOST'],
  DOWNSHIFT: ['降档', 'DOWNSHIFT'],
};

/** 开奖日北京时间 21:00 停售；之后到下次构建前，页面上的"本期"已经过时 */
export function isIssueClosed(drawDate, now = new Date()) {
  return now.getTime() >= Date.parse(`${drawDate}T21:00:00+08:00`);
}

export function renderToday(b) {
  const t = b.today;
  const g = b.budget_guard;
  if (!t || !g) return;
  const closed = isIssueClosed(t.draw_date);
  const [label, tone] = closed ? ['已停售', 'WARN'] : MODE_LABELS[t.mode] || [t.mode, 'NORMAL'];
  const pick = t.pick;
  $('today-card').classList.toggle('blocked', !t.cost_rmb);
  // 停手期不展示任何选号
  $('picks-details').hidden = !t.cost_rmb;

  setHtml('today-card', html`
    <h2><span>第 ${t.issue} 期 · ${t.draw_date} 开奖</span><span class="tag ${tone}">${label}</span></h2>
    <p class="today-verdict">${closed ? '本期已停售，等待开奖结果同步' : t.cost_rmb ? html`本期建议：${pick ? pick.name : '—'} · ${t.cost_rmb} 元` : '本期建议：不买（0 元）'}</p>
    ${closed && pick ? html`<p class="muted m0">停售前的建议：${pick.name} · ${t.cost_rmb} 元</p>` : ''}
    ${pick ? html`<div class="chips">${pick.labels.map((n) => html`<span class="chip">${n}</span>`)}</div>` : ''}
    <div class="kpi-row">
      ${kpi(`本月(${g.target_month})已花 / 上限`, `${g.month_spent_rmb} / ${g.monthly_spend_cap_rmb} 元`)}
      ${pick ? kpi('长期亏损率', pct(pick.loss_rate, 1)) : ''}
      ${pick ? kpi('本期期望亏损', `${pick.expected_loss_rmb} 元`) : ''}
      ${pick ? kpi('命中率', pct(pick.hit_prob, 1)) : ''}
    </div>
    <p class="muted m0">${t.unlocked ? '本期尚未锁盘，以下仅为预览，不计入花费。' : ''}${t.legacy_rule ? '本期在旧风控规则下已开奖前锁定，新规则从下一次锁盘起生效。' : ''}${t.reason || ''}
      虚拟记账，号码没有预测力，单期上限 ${g.budget_cap_rmb} 元，不倍投。</p>`);
}

export function renderAdviceLedger(b) {
  const a = b.advice_ledger;
  const f = (((b.virtual_ledger || {}).by_play || {}).zu6 || {}).forward || {};
  if (!a) return;
  setHtml('advice-kpis', html`
    ${kpi('按建议执行：买入期数', `${a.bought_count} / ${a.issues_count}`)}
    ${kpi('按建议执行：投入 / 奖金', `${a.total_cost_rmb} / ${a.total_payout_rmb} 元`)}
    ${kpi('按建议执行：净盈亏', `${signed(a.net_rmb)} 元`)}
    ${kpi(`策略跟踪（组六每期照买，${f.issues_count || 0} 期）`, `${signed(f.net_rmb || 0)} 元`)}`);
  setHtml('advice-tbody', a.recent_rows.map((r) => html`
    <tr>
      <td>${r.issue}<br><span class="muted">${r.draw_date}</span></td>
      <td><code>${r.actual_code}</code></td>
      <td>${r.play_name}</td>
      <td>${r.cost_rmb} 元</td>
      <td>${r.payout_rmb} 元</td>
      <td class="${r.net_rmb >= 0 ? 'pos' : 'neg'}">${signed(r.net_rmb)} 元</td>
    </tr>`));
}
