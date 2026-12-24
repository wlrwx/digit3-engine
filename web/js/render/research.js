// 选号方法历史回测：读取 research/selection_backtest.py 预先算好的静态结果
import { html, setHtml, pct } from '../utils.js';

const rate = (x) => pct(x, 2);

export function renderResearch(data, lottery) {
  const r = data?.[lottery];
  if (!r) return;
  const card = document.getElementById('research-card');
  card.hidden = false;

  setHtml('research-scope', html`
    数据：${r.first_date} 至 ${r.last_date} 共 <strong>${r.draws}</strong> 期。回测 ${r.backtest_periods} 期，每期只用之前的开奖，
    每个位置选 3 个数，纯随机应命中 <strong>${rate(r.random_hit)}</strong>。`);

  setHtml('research-strategy-tbody', html`${r.strategies.map((s) => html`<tr>
    <td>${s.name}</td><td>${rate(s.hit)}</td><td>${(s.hit - r.random_hit >= 0 ? '+' : '') + rate(s.hit - r.random_hit)}</td>
    <td>${s.z.toFixed(2)}</td><td>${rate(s.straight27)}</td></tr>`)}`);

  setHtml('research-omission-tbody', html`${r.omission.map((o) => html`<tr>
    <td>${o.gap}</td><td>${rate(o.next_hit)}</td><td>${o.samples}</td></tr>`)}`);

  const m = r.mining;
  setHtml('research-mining-note', html`
    自动生成 ${m.rules} 条"条件 → 某位出某数"规则，用前半段历史挑出最好的 ${m.top_n} 条：
    当时平均命中 <strong>${rate(m.first_half)}</strong>，拿到后半段检验只剩 <strong>${rate(m.second_half)}</strong>（随机为 10%）。`);
  setHtml('research-mining-tbody', html`${m.examples.map((e) => html`<tr>
    <td>${e.rule}</td><td>${rate(e.first_half)}</td><td>${rate(e.second_half)}</td></tr>`)}`);

  setHtml('research-hindsight', html`
    即使事后挑出每一位出现最多的数字、一直买这注直选，返奖率也只有 <strong>${pct(r.hindsight_straight_rtp, 1)}</strong>。`);
}
