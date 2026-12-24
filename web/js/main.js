import { state, currentBundle } from './state.js';
import { $, setText } from './utils.js';
import { renderHeader, renderFooterBuild, renderSourceTag } from './render/header.js';
import { renderRadars, renderForecast, renderVariance, renderCoverage } from './render/forecast.js';
import { renderArchive } from './render/archive.js';
import { renderWalkForward, renderStrategyArena } from './render/backtest.js';
import { renderTemplates, renderRtpTable, recalcFilter, copyFilteredNumbers } from './render/workbench.js';
import { renderPositionStats, renderDraws, renderHalfPack, renderRandomness, renderExperiments } from './render/history.js';
import { renderVirtualLedger } from './render/ledger.js';
import { renderResearch } from './render/research.js';
import { renderScienceNote } from './render/science.js';
import { renderToday, renderAdviceLedger } from './render/today.js';
import { renderOptimizerTab, renderOptimizer, runSimulation } from './render/optimizer.js';

const TABS = ['today', 'records', 'checks', 'tools'];
// 旧链接（六页结构）指向新页面
const LEGACY_TABS = { forecast: 'today', archive: 'records', backtest: 'checks', history: 'checks', workbench: 'tools', optimizer: 'tools' };

/* ---------- 渲染入口 ---------- */
function render() {
  const b = currentBundle();
  if (!b) return;
  renderHeader(b);
  renderScienceNote(b);
  renderToday(b);
  renderAdviceLedger(b);
  renderRadars(b);
  renderForecast(b);
  renderVariance(b);
  renderCoverage(b);
  renderArchive(b);
  renderWalkForward();
  renderStrategyArena();
  renderTemplates();
  renderRtpTable();
  renderPositionStats(b);
  renderSourceTag(b);
  renderDraws(b);
  renderHalfPack(b);
  renderRandomness(b);
  renderExperiments(b);
  renderResearch(state.research, state.lottery);
  renderVirtualLedger();
  recalcFilter();
  renderOptimizerTab();
}

/* ---------- 状态切换 ---------- */
function setTab(tab, { focus = false, updateHash = true } = {}) {
  tab = LEGACY_TABS[tab] || tab;
  if (!TABS.includes(tab)) tab = 'today';
  state.tab = tab;
  for (const t of TABS) {
    const on = t === tab;
    const btn = $('tab-btn-' + t);
    btn.setAttribute('aria-selected', String(on));
    btn.tabIndex = on ? 0 : -1;
    $('tab-' + t).hidden = !on;
    if (on && focus) btn.focus();
  }
  if (updateHash) syncHash();
}

function setLottery(lot) {
  if (lot !== 'pl3' && lot !== 'fc3d') return;
  state.lottery = lot;
  document.querySelectorAll('[data-lottery]').forEach((btn) => {
    btn.setAttribute('aria-pressed', String(btn.dataset.lottery === lot));
  });
  render();
  syncHash();
}

/* URL hash：#fc3d/backtest，刷新或分享链接可还原视图 */
function syncHash() {
  try { history.replaceState(null, '', `#${state.lottery}/${state.tab}`); } catch { /* file:// 等环境忽略 */ }
}
function readHash() {
  const [lot, tab] = location.hash.slice(1).split('/');
  return { lot, tab };
}

/* ---------- 事件（统一委托，无内联 onclick） ---------- */
function bindEvents() {
  document.addEventListener('click', (e) => {
    const el = e.target.closest('[data-lottery],[data-tab],[data-wf-window],[data-arena-window],[data-ledger-play],[data-action]');
    if (!el) return;
    if (el.dataset.lottery) setLottery(el.dataset.lottery);
    else if (el.dataset.tab) setTab(el.dataset.tab);
    else if (el.dataset.wfWindow) { state.wfWindow = el.dataset.wfWindow; renderWalkForward(); }
    else if (el.dataset.arenaWindow) { state.arenaWindow = el.dataset.arenaWindow; renderStrategyArena(); }
    else if (el.dataset.ledgerPlay) { state.ledgerPlay = el.dataset.ledgerPlay; renderVirtualLedger(); }
    else if (el.dataset.action === 'copy-filter') copyFilteredNumbers();
    else if (el.dataset.action === 'sim-run') { state.simSeed = (state.simSeed * 1664525 + 1013904223) >>> 0; runSimulation(); }
  });

  // ARIA tablist 键盘操作：←/→/Home/End
  $('tablist').addEventListener('keydown', (e) => {
    const i = TABS.indexOf(state.tab);
    const next = { ArrowRight: (i + 1) % TABS.length, ArrowLeft: (i - 1 + TABS.length) % TABS.length, Home: 0, End: TABS.length - 1 }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    setTab(TABS[next], { focus: true });
  });

  const filterForm = $('filter-form');
  filterForm.addEventListener('input', recalcFilter);
  filterForm.addEventListener('change', recalcFilter);
  filterForm.addEventListener('submit', (e) => e.preventDefault());

  $('promo-mode-toggle').addEventListener('change', renderTemplates);
  for (const id of ['opt-form', 'sim-form']) $(id).addEventListener('submit', (e) => e.preventDefault());
  $('opt-form').addEventListener('input', renderOptimizer);
  $('opt-form').addEventListener('change', renderOptimizer);
  $('sim-form').addEventListener('change', runSimulation);
  window.addEventListener('hashchange', () => {
    const { lot, tab } = readHash();
    if (lot && lot !== state.lottery) setLottery(lot);
    if (tab && tab !== state.tab) setTab(tab, { updateHash: false });
  });
}

/* ---------- 启动 ---------- */
async function init() {
  bindEvents();
  const { lot, tab } = readHash();
  if (lot === 'pl3' || lot === 'fc3d') state.lottery = lot;
  try {
    const resp = await fetch('./data/latest.json');
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    state.data = await resp.json();
  } catch (err) {
    setText('subtitle', '数据加载失败：请先运行 python3 -m engine.main --lottery all 生成 data/latest.json，再通过本地 HTTP 服务打开（python3 -m http.server 8080 --directory web）');
    console.error(err);
    return;
  }
  renderFooterBuild(state.data);
  // 研究结果是附加内容：缺失时只隐藏该卡片，不影响主页面
  try {
    const res = await fetch('./data/selection_backtest.json');
    if (res.ok) state.research = await res.json();
  } catch (err) {
    console.warn('历史回测结果未加载', err);
  }
  setLottery(state.lottery);
  setTab(tab || 'today');
}

init();

