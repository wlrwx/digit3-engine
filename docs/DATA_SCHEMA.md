# 数据快照与只追加账本规范（Data & Ledger Schema）

沿用无数据库架构（CSV / JSON + Git 版本化），保证可审计与零串味。

## 1. 原始开奖真值快照
- 路径：`data/pl3/draws.csv` 与 `data/fc3d/draws.csv`
- 写入原则：**Append-Only（只追加，不修改历史行）**

| 字段名 | 类型 | 适用彩种 | 说明 |
| :--- | :--- | :--- | :--- |
| `issue` | string | 共有 | 期号（如 `2026300`），唯一主键，严格升序 |
| `draw_date` | string | 共有 | 开奖日期 `YYYY-MM-DD` |
| `d1` / `d2` / `d3` | int | 共有 | 百位、十位、个位开奖数字（0–9） |
| `trial_d1` / `trial_d2` / `trial_d3` | int/empty | 仅 3D | 官方试机号（排列3为空） |
| `sales_rmb` | int | 共有 | 当期全国销售额（元） |
| `is_promo` | int (0/1) | 共有 | 是否处于官方派奖期 |
| `limit_note` | string | 共有 | 官方限号提示（无则留空） |
| `source_type` | string | 共有 | `official` 或 `demo_snapshot` |

## 2. 决策锁盘快照（开奖前生成）
- 路径：`data/<lottery>/snapshots/<issue>.json`
- 核心字段：`lottery`、`issue`、`locked_at_utc`、`strategies`（各策略选号范围、注数、预算校验状态）、`sha256`（对选号集合与配置做哈希锁定）。

## 3. Shadow 虚拟结算账本
- 路径：`data/<lottery>/ledger.csv`
- 字段：`issue`, `strategy_id`, `tickets_count`, `cost_rmb`, `hit`, `payout_rmb`, `net_rmb`, `baseline_random_net_rmb`, `sha256_lock`, `settled_at_utc`
- 结算原则：**幂等结算**——同一 `(issue, strategy_id)` 已结算则跳过，绝不重复记账。
