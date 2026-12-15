import { html, setHtml, setText, $, formatSalesRmb } from '../utils.js';

/** 顶栏副标题、数据来源标签、页脚、风控条 */
export function renderHeader(b) {
  const cfg = b.config;
  const latest = (b.recent_draws && b.recent_draws[0]) || null;
  const sales = latest && latest.sales_rmb ? ` · 上期(${latest.issue})销售额 ${formatSalesRmb(latest.sales_rmb)}` : '';
  setText('subtitle',
    `${cfg.name}（${cfg.issuer}）· 已累积 ${b.sample_count} 期${sales} · 倍投上限 ${cfg.max_multiplier} 倍 · 多期上限 ${cfg.max_multi_issue} 期`);

  setText('footer-lock',
    `下一期锁盘（${b.locked_snapshot.target_issue}）SHA-256：${b.locked_snapshot.sha256.slice(0, 16)}... · 累计锁盘 ${b.locked_snapshots_count || 1} 期`);

  renderBudgetGuard(b.budget_guard);
}

export function renderFooterBuild(data) {
  const ver = data.version ? `v${data.version} · ` : '';
  setText('footer-build', `${ver}构建时间（北京时间）：${data.generated_at_beijing}`);
  setText('disclaimer-banner', data.disclaimer);
}

export function renderBudgetGuard(g) {
  const plan = g.action_plan || {};
  const paused = !g.allowed || plan.mode === 'PAUSE';
  $('budget-guard-bar').classList.toggle('blocked', paused);
  const badge = $('guard-badge');
  const modeLabels = {
    NORMAL: '正常防守 NORMAL',
    DOWNSHIFT: '主动降档 DOWNSHIFT',
    PAUSE: '熔断休战 PAUSE',
    PROMO_BOOST: '派奖切换 PROMO',
  };
  badge.className = 'tag ' + (plan.mode || (g.allowed ? 'OK' : 'CIRCUIT_BREAKER_TRIGGERED'));
  badge.textContent = modeLabels[plan.mode] || (g.allowed ? '风控放行 OK' : '触发风控熔断');

  const base = `单期上限 ${g.budget_cap_rmb} 元 · 本月(${g.target_month})主力亏损 ${g.month_loss_rmb} / ${g.monthly_stop_loss_rmb} 元 · 连黑 ${g.consecutive_misses} / ${g.circuit_breaker_threshold} 期 · 严禁倍投`;
  const planLine = plan.reason
    ? html`<br><span class="muted">执行动作：${plan.reason}（建议单期预算 ${plan.recommended_budget_rmb ?? 0} 元）</span>`
    : '';
  setHtml('guard-summary', g.allowed
    ? html`<strong>预算与风控状态：</strong>${base}${planLine}`
    : html`<strong>风控熔断提示：</strong>${base}<br><span class="text-bad">拦截原因：${(g.reasons || []).join('；')}</span>${planLine}`);
}

/** 历史开奖表所用的数据来源徽章 */
export function renderSourceTag(b) {
  const isOfficial = Boolean(b.is_official_data) || String(b.data_source_type || '').startsWith('official');
  const counts = b.source_type_counts || {};
  const keys = Object.keys(counts);
  const degraded = keys.filter((k) => /_single|fallback/.test(k));
  const summary = keys.map((k) => `${k}×${counts[k]}`).join(' / ');
  const tag = $('source-tag');
  tag.textContent = isOfficial ? `官方真值快照（${summary || b.data_source_type}）` : '演示基准快照 (demo_snapshot)';
  tag.className = 'tag ' + (!isOfficial || degraded.length ? 'WARN' : 'OK');
  tag.title = degraded.length ? '存在未经双源交叉核验的单源降级数据，请留意' : '全部期号均通过双源交叉核验';
}
