import { html, setHtml, pct } from '../utils.js';

/** "为什么无法预测"说明卡：数字来自当期数据，避免写死 */
export function renderScienceNote(b) {
  const t = b.rtp_table;
  const rtp = t ? `${pct(t.min_rtp, 1)}~${pct(t.max_rtp, 1)}` : '约 50%~52%';
  const rb = b.randomness_baseline;
  const randomLine = rb
    ? (rb.anomaly_flag
      ? '⚠️ 随机性基线检测出异常，请先核查数据源（更可能是脏数据而非"规律"）。'
      : `本站对历史开奖做的多重校正随机性检验未发现偏离随机（最小 Holm p=${rb.min_holm_p}）。`)
    : '';
  setHtml('science-note', html`
    <strong>读这个页面前请先知道：</strong>${b.config.name}是数字型开奖彩票，每期每位数字等概率、相互独立，<strong>历史开奖不包含任何可用于预测下一期的信息</strong>。
    所有玩法的长期返奖率固定在 <strong>${rtp}</strong>，期望必然为负；不同玩法、胆拖、和值、杀号、遗漏追号只改变<strong>中奖频率与波动</strong>，不改变期望。
    ${randomLine}
    页面中的"号码"只是按规则生成的等概率样本，<strong>不具备预测力</strong>；它与竞彩（固定赔率的体育竞猜）性质不同，不存在"找到信息差"的空间。`);
}
