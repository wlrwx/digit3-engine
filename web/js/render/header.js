import { setText, $, formatSalesRmb } from '../utils.js';

/** 顶栏副标题、数据来源标签、页脚 */
export function renderHeader(b) {
  const cfg = b.config;
  const latest = (b.recent_draws && b.recent_draws[0]) || null;
  const sales = latest && latest.sales_rmb ? ` · 上期(${latest.issue})销售额 ${formatSalesRmb(latest.sales_rmb)}` : '';
  setText('subtitle',
    `${cfg.name}（${cfg.issuer}）· 已累积 ${b.sample_count} 期${sales} · 倍投上限 ${cfg.max_multiplier} 倍 · 多期上限 ${cfg.max_multi_issue} 期`);

  const snap = b.locked_snapshot;
  setText('footer-lock', snap.sha256
    ? `下一期锁盘（${snap.target_issue}）SHA-256：${snap.sha256.slice(0, 16)}... · 累计锁盘 ${b.locked_snapshots_count || 1} 期`
    : `第 ${snap.target_issue} 期尚未锁盘 · 累计锁盘 ${b.locked_snapshots_count || 0} 期`);
}

export function renderFooterBuild(data) {
  const ver = data.version ? `v${data.version} · ` : '';
  setText('footer-build', `${ver}构建时间（北京时间）：${data.generated_at_beijing}`);
  setText('disclaimer-banner', data.disclaimer);
}

/** 历史开奖表所用的数据来源徽章 */
export function renderSourceTag(b) {
  const isOfficial = Boolean(b.is_official_data) || String(b.data_source_type || '').startsWith('official');
  const counts = b.source_type_counts || {};
  const keys = Object.keys(counts);
  // 双镜像互核带降级标记但并非单源，单独说明
  const mirrored = counts.official_mirror_dual_fallback_single || 0;
  const degraded = keys.filter((k) => /_single|fallback/.test(k) && k !== 'official_mirror_dual_fallback_single');
  const summary = keys.map((k) => `${k}×${counts[k]}`).join(' / ');
  const tag = $('source-tag');
  tag.textContent = isOfficial ? `${mirrored ? '开奖快照' : '官方真值快照'}（${summary || b.data_source_type}）` : '演示基准快照 (demo_snapshot)';
  tag.className = 'tag ' + (!isOfficial || degraded.length ? 'WARN' : 'OK');
  tag.title = degraded.length ? '存在未经双源交叉核验的单源降级数据，请留意'
    : mirrored ? `全部期号均有两个来源核对一致；其中 ${mirrored} 期来自两个第三方镜像，尚无官网确认`
      : '全部期号均通过双源交叉核验';
}
