// 玩法顺序、过滤集合与缺省回退常量（权威配置优先从 latest.json.strategy_config 读取）

/** 玩法展示顺序：预测卡 / 回测 / 逐日明细 */
export const PLAY_ORDER_FORECAST = ['zhixuan', 'hezhi', 'dantuo', 'zu3', 'zu6'];
/** 玩法展示顺序：锁盘档案 / 虚拟账本 */
export const PLAY_ORDER_LEDGER = ['zu6', 'dantuo', 'hezhi', 'zhixuan', 'zu3'];

export const WF_WINDOWS = ['10', '30', '100'];
export const ARENA_WINDOWS = ['30', '100', '300'];

/** 圈内口径：质数 12357、边码 89012 */
export const PRIME_SET = new Set([1, 2, 3, 5, 7]);
export const EDGE_SET = new Set([8, 9, 0, 1, 2]);

export const TICKET_PRICE_RMB = 2;
export const BUDGET_CAP_RMB = 20;
export const BUDGET_TRIM_MAX_TICKETS = BUDGET_CAP_RMB / TICKET_PRICE_RMB;

/** 派奖加奖试算默认值（实际运行时优先读取 strategy_config.demo_promo_uplift） */
export const PROMO_BONUS = {
  zhixuan: 100,
  zu3: 40,
  zu6: 20,
  hezhi_12_15: 3,
  hezhi_13_14: 2,
};

export const EQUITY_SERIES = [
  { key: 'zu6', label: '组六(10注)', color: '#4f8cff' },
  { key: 'dantuo', label: '胆拖(8注)', color: '#22c55e' },
  { key: 'hezhi', label: '和值包点', color: '#f59e0b' },
  { key: 'zhixuan', label: '直选(5注)', color: '#a855f7' },
  { key: 'zu3', label: '组三(5注)', color: '#ef4444' },
  { key: 'rand_zu6', label: '随机理论期望(组六10注)', color: '#94a3b8', dashed: true },
];
