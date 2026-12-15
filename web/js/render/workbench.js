import { html, setHtml, setText, $, pct } from '../utils.js';
import { state, currentBundle, strategyConfig } from '../state.js';
import { DEFAULT_FILTER, computeFilter, parseDigitList } from '../filter.js';
import { evaluatePmf } from '../candidates.js';
import { binomTwoSidedP } from '../stats.js';

const val = (id) => $(id).value;
const checked = (id) => $(id).checked;
const intOr = (id, fallback) => {
  const n = parseInt(val(id), 10);
  return Number.isNaN(n) ? fallback : n;
};

/** 从表单读取筛选条件 */
export function readFilterOptions() {
  return {
    ...DEFAULT_FILTER,
    betMode: val('f-bet-mode'),
    sumMin: intOr('f-sum-min', 0), sumMax: intOr('f-sum-max', 27),
    spanMin: intOr('f-span-min', 0), spanMax: intOr('f-span-max', 9),
    dan: parseDigitList(val('f-dan')), kill: parseDigitList(val('f-kill')),
    gtype: val('f-gtype'),
    big: val('f-big'), odd: val('f-odd'), prime: val('f-prime'), edge: val('f-edge'), road: val('f-road'),
    exTractor: checked('f-ex-tractor'), exGStraight: checked('f-ex-gstraight'),
    exRoad: checked('f-ex-road'), exExtSum: checked('f-ex-extsum'),
    budgetTrim: checked('f-budget-trim'),
  };
}

function digitWeights() {
  const b = currentBundle();
  const pw = b && b.next_forecast && b.next_forecast.position_weights;
  return pw && pw['百位'] && pw['十位'] && pw['个位'] ? [pw['百位'], pw['十位'], pw['个位']] : undefined;
}

const PREVIEW_LIMIT = 40;
const kpi = (label, value, style) => html`<div class="kpi"><div class="label">${label}</div><div class="val" style="${style || ''}">${value}</div></div>`;

export function recalcFilter() {
  const budgetCap = strategyConfig().single_issue_budget_cap_rmb;
  setText('workbench-budget-tag', `预算上限 ${budgetCap} 元`);
  setText('f-budget-trim-label', `按位置权重截断至 ${budgetCap} 元预算内（≤${Math.floor(budgetCap / 2)}注）`);

  const opts = readFilterOptions();
  const r = computeFilter(opts, digitWeights(), budgetCap);
  state.filteredNumbers = r.items.map((x) => x.code);

  const group = opts.betMode === 'group';
  setHtml('filter-kpis', html`
    ${kpi(group ? '组选去重注数' : '直选注数', `${r.count} 注${opts.budgetTrim && r.rawCount > r.count ? ` (原${r.rawCount})` : ''}`)}
    ${kpi('单期所需金额', `${r.cost} 元`)}
    ${kpi('理论覆盖率', pct(r.coverage, 2))}
    ${kpi('预算锁状态', r.overBudget ? `超${budgetCap}元上限` : '在预算内', `color:${r.overBudget ? 'var(--warn)' : 'var(--good)'}`)}`);
  renderFilterCheck(r, opts);
  const tractorHint = r.tractorIgnoredInGroup ? ' · 注：定位拖拉机仅在直选口径生效，组选模式已自动跳过' : '';
  setText('filter-preview-label',
    `满足条件的${group ? '组选' : '直选'}号码预览（共 ${r.count} 注，按位置权重排序，展示前 ${Math.min(r.count, PREVIEW_LIMIT)} 注${tractorHint}）：`);
  setHtml('filter-preview-chips', r.items.length
    ? r.items.slice(0, PREVIEW_LIMIT).map((x) => html`<span class="chip">${x.code}</span>`)
    : html`<span class="muted">无满足条件的号码，请放宽筛选条件。</span>`);
}

/** 把当前筛选条件放到全部历史开奖上，与"随机选同样覆盖率"做精确二项检验 */
function renderFilterCheck(r, opts) {
  const codes = (currentBundle() || {}).history_codes || [];
  const n = codes.length;
  if (!n || r.coverage <= 0) { setHtml('filter-check', ''); return; }
  const set = new Set(r.items.map((x) => x.code));
  const keyOf = opts.betMode === 'group' ? (c) => [...c].sort().join('') : (c) => c;
  const hits = codes.filter((c) => set.has(keyOf(c))).length;
  const expected = r.coverage * n;
  const p = binomTwoSidedP(hits, n, r.coverage);
  const same = p >= 0.05;
  setHtml('filter-check', html`
    <div class="callout${same ? '' : ' warn'}">
      <strong>历史对照（${n} 期）：</strong>该筛选条件命中 <strong>${hits}</strong> 次（${pct(hits / n, 1)}），
      随机选同样覆盖率的期望命中 ${expected.toFixed(1)} 次（${pct(r.coverage, 1)}），精确二项检验 p=${p.toFixed(3)}
      → ${same ? html`<span class="tag OK">与随机无异</span>` : html`<span class="tag WARN">偏离随机</span>`}<br>
      <span class="muted">条件是看过历史后设定的（样本内），且换条件反复试会"碰巧"显著（多重比较）；只有样本外长期成立才有意义。</span>
    </div>`);
}

export async function copyFilteredNumbers() {
  const btn = $('btn-copy-filter');
  const label = '一键复制号码';
  const reset = (ms) => setTimeout(() => { btn.textContent = label; }, ms);
  if (!state.filteredNumbers.length) { btn.textContent = '无可复制号码'; reset(1500); return; }
  const text = state.filteredNumbers.join(' ');
  try {
    await navigator.clipboard.writeText(text);
    btn.textContent = `已复制 ${state.filteredNumbers.length} 注`;
  } catch {
    window.prompt('复制以下缩水号码：', text);
    btn.textContent = '已弹出复制框';
  }
  reset(1800);
}

export function renderTemplates() {
  const b = currentBundle();
  if (!b) return;
  const promo = checked('promo-mode-toggle');
  const uplift = strategyConfig().demo_promo_uplift || {};
  setHtml('templates-tbody', b.play_templates.map((t) => {
    const pmf = (t.payout_pmf && t.payout_pmf.length)
      ? t.payout_pmf.map((row) => ({
          payout: row.payout > 0 && promo && row.tier ? row.payout + Number(uplift[row.tier] || 0) : row.payout,
          prob: row.prob,
        }))
      : [{ payout: 0, prob: 1 - t.theoretical_hit_prob }, { payout: t.single_hit_prize_rmb + (promo ? Number(uplift[t.play_type] || 0) : 0), prob: t.theoretical_hit_prob }];
    const m = evaluatePmf(pmf, t.cost_rmb);
    const bonus = promo ? Number(uplift[t.play_type] || 0) : 0;
    const prizeLabel = t.play_type === 'mix' && promo
      ? `${t.single_hit_prize_rmb + Number(uplift.zu6 || 0)} / ${346 + Number(uplift.zu3 || 0)} / ${1040 + Number(uplift.zhixuan || 0)} 元`
      : `${t.single_hit_prize_rmb + bonus} 元`;
    return html`
      <tr>
        <td>${t.name}</td>
        <td>${t.tickets_count}</td>
        <td>${t.cost_rmb} 元</td>
        <td>${pct(t.theoretical_hit_prob)}</td>
        <td>${prizeLabel}${promo ? html` <span class="tag ACCUMULATING">派奖试算</span>` : ''}</td>
        <td>${pct(m.rtp, 2)}</td>
        <td class="muted">${t.note}</td>
      </tr>`;
  }));
}

export function renderRtpTable() {
  const b = currentBundle();
  const t = b && b.rtp_table;
  if (!t) return;
  setText('rtp-tag', `返奖率区间 ${pct(t.min_rtp)} ~ ${pct(t.max_rtp, 2)}`);
  setText('rtp-note', t.disclaimer);
  setHtml('rtp-tbody', t.plays.map((p) => html`
    <tr>
      <td>${p.name}</td>
      <td>${pct(p.hit_prob, 2)}</td>
      <td>${p.expected_payout_rmb.toFixed(3)} 元</td>
      <td><strong>${pct(p.rtp, 2)}</strong></td>
      <td>${p.verified ? html`<span class="tag OK">官方奖金表</span>` : html`<span class="tag WARN">规则文字解释·待核对</span>`}</td>
      <td class="muted">${p.note || ''}</td>
    </tr>`));
  const sums = t.hezhi_sums || [];
  $('rtp-sum-box').hidden = !sums.length;
  setHtml('rtp-sum-tbody', sums.map((r) => html`
    <tr>
      <td>${r.sum_pair[0]}/${r.sum_pair[1]}</td><td>${r.combos_per_sum}</td>
      <td>${r.prize_rmb} 元</td><td><strong>${pct(r.rtp, 2)}</strong></td>
    </tr>`));
}
