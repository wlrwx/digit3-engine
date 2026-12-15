// 全局应用状态：单一来源，渲染模块只读，变更统一走 setters

export const state = {
  data: null,          // latest.json
  lottery: 'pl3',
  tab: 'forecast',
  wfWindow: '10',
  ledgerPlay: 'zu6',
  filteredNumbers: [], // 最近一次筛选结果（供"一键复制"）
  simSeed: 20261215,
};

/** 当前彩种的数据块；数据未加载时返回 null */
export function currentBundle() {
  return state.data ? state.data.lotteries[state.lottery] : null;
}
