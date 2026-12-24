// 全局应用状态：单一来源，渲染模块只读，变更统一走 setters

export const state = {
  data: null,          // latest.json
  research: null,      // selection_backtest.json
  lottery: 'pl3',
  tab: 'today',
  wfWindow: '10',
  arenaWindow: '100',
  ledgerPlay: 'zu6',
  filteredNumbers: [], // 最近一次筛选结果（供"一键复制"）
  simSeed: 20261215,
};

/** 当前彩种的数据块；数据未加载时返回 null */
export function currentBundle() {
  return state.data ? state.data.lotteries[state.lottery] : null;
}

/** 全局风控与派奖试算配置（读自 latest.json，缺省回退默认值） */
export function strategyConfig() {
  return (state.data && state.data.strategy_config) || {
    single_issue_budget_cap_rmb: 20,
    monthly_spend_cap_rmb: { pl3: 620, fc3d: 248 },
    allow_martingale: false,
    demo_promo_uplift: {
      zhixuan: 100,
      zu3: 40,
      zu6: 20,
      hezhi_12_15: 3,
      hezhi_13_14: 2,
    },
  };
}
