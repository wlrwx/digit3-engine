# 数据快照与只追加账本规范（Data & Ledger Schema）

沿用无数据库架构（CSV / JSON + Git 版本化），保证可审计与零串味。
**本文件描述的字段必须与 `engine/review/ledger.py` 的 `LEDGER_HEADER` 及 `engine/sources/fetcher.py` 的 `CSV_HEADER` 保持一致**，改代码时同步改这里。

## 1. 原始开奖真值快照
- 路径：`data/pl3/draws.csv` 与 `data/fc3d/draws.csv`
- 写入原则：**Append-Only（只追加，不修改历史行）**，合并后按期号严格升序原子落盘

| 字段名 | 类型 | 适用彩种 | 说明 |
| :--- | :--- | :--- | :--- |
| `issue` | string | 共有 | 期号（统一规范为 7 位 `YYYYNNN`，如 `2026300`），唯一主键，严格升序 |
| `draw_date` | string | 共有 | 开奖日期 `YYYY-MM-DD`，必须随期号单调不减 |
| `d1` / `d2` / `d3` | int | 共有 | 百位、十位、个位开奖数字（0–9） |
| `trial_d1` / `trial_d2` / `trial_d3` | int/empty | 仅 3D | 试机号（排列3为空）。**注意：福彩官网接口与 500.com 辅源均不提供该字段，当前恒为空** |
| `sales_rmb` | int | 共有 | 当期全国销售额（元） |
| `is_promo` | int (0/1) | 共有 | 是否处于官方派奖期 |
| `limit_note` | string | 共有 | 官方限号提示（无则留空） |
| `source_type` | string | 共有 | 见下表 |

### `source_type` 取值与含义

| 取值 | 含义 | 自检策略 |
| :--- | :--- | :--- |
| `official_verified` | 官方主源 + 500.com 辅源**双源交叉核验一致** | 正常 |
| `official_sporttery` / `official_cwl` | 单源模式下的官方主源原始标注 | 正常 |
| `official_sporttery_single` / `official_cwl_single` | 辅源不可达，仅官方主源入库（**未经交叉核验**） | `[WARN]` |
| `official_500_fallback` | 官方主源不可达，降级使用 500.com（**未经交叉核验**） | `[WARN]` |
| `demo_snapshot` | 演示数据 | `[CRITICAL]`，禁止参与结算与展示 |

## 2. 决策锁盘快照（开奖前生成）
- 路径：`data/<lottery>/snapshots/<issue>.json`
- 核心字段：`schema_version`（v2）、`lottery`、`target_issue`、`locked_at_utc`、`strategies`（`radars` + `plays` 五大玩法的具体号码/注数/成本）、`prev_sha256`（前一期快照的 `sha256`，首个为 `GENESIS`）、`sha256`。
  - **v2** 的哈希覆盖 `schema_version / lottery / target_issue / strategies / locked_at_utc / prev_sha256`，形成哈希链。
  - **v1**（无 `schema_version`，历史遗留）的哈希只覆盖 `lottery / target_issue / strategies`，时间戳不受保护；仍可校验，自检给出一条说明性 WARN。
- 完整性：`verify_snapshot_integrity()` 复算哈希；**校验失败的快照一律不采信**，该期降级为回放并在账本标注 `replay_snapshot_tampered`，同时 `engine.selfcheck` 以 CRITICAL 让流程失败。
  `verify_chain()` 检查哈希链断裂与 v2 之后出现 v1（降级）；已开奖期的 `locked_at_utc` 必须早于开奖日 20:00（北京时间）。详见 `docs/INTEGRITY.md`。

## 3. 虚拟结算账本（按玩法独立核算）
- 路径：`data/<lottery>/ledger.csv`
- 字段（与 `LEDGER_HEADER` 完全一致）：

| 字段 | 说明 |
| :--- | :--- |
| `issue` / `draw_date` / `draw_code` | 结算期号、开奖日期、实际开奖号 |
| `play_id` | 玩法标识：`zu6` / `dantuo` / `hezhi` / `zhixuan` / `zu3` |
| `strategy_id` / `strategy_name` | 固定为 `model_<play_id>` 及其展示名（历史 `shadow_*` 假策略行会被自检拦截） |
| `source_mode` | `locked_snapshot`（开奖前真实锁盘）/ `walk_forward_replay`（严格无未来函数回放）/ `replay_snapshot_tampered`（锁盘被篡改后的降级回放） |
| `picked_numbers` | 当期实际虚拟投注号码摘要 |
| `tickets_count` / `cost_rmb` | 注数与单期成本（自检强制 ≤ 20 元预算锁） |
| `hit` / `payout_rmb` / `net_rmb` | 命中标记、奖金、净盈亏 |
| `expected_random_net_rmb` | 同等注数**理论**随机期望净盈亏（非单次随机抽签） |
| `sha256_lock` | 锁盘指纹；回放行标注 `replay_no_prelock` 或 `replay_snapshot_tampered` |
| `settled_at_utc` | 结算时间（UTC） |
| `prize_rmb` | 该行结算使用的**实际单注奖金**（派奖期 = 基础奖金 + 加奖）；旧行为空，视为基础奖金（1040/346/173） |

- 派奖期：`draws.csv` 中 `is_promo=1` 的开奖期按 `config/strategy.json` 的 `bonus_promo` 加奖（`by_issue[期号]` 优先，否则 `uplift_rmb`；`enabled` 只控制下一期预测模板的试算）。事后补标 `is_promo` 时，已结算行因 `prize_rmb` 与新口径不一致会自动重结算；`is_promo` 期未配置加奖金额时 `selfcheck` 给出 WARN。
- 结算原则：**幂等结算**——同一 `(issue, play_id)` 已结算且奖金口径未变则跳过，绝不重复记账；若后续发现真实开奖前锁盘，会把已有回放行**升级**为 `locked_snapshot`。

## 4. 构建产物（不入库）
- `web/data/latest.json`：由 `python -m engine.main` 生成，**已加入 `.gitignore`**，仅作为 GitHub Pages artifact 上传。
- `v0.8` 升级后新增/调整字段：`strategy_config.monthly_spend_cap_rmb`（按彩种月度花费上限，`pl3: 620 / fc3d: 248`），各彩种下的 `today`（当期建议卡片，停手期 `cost_rmb=0`、`pick=null`，旧规则锁盘过渡期带 `legacy_rule=true`）与 `advice_ledger`（从开奖前锁盘快照推导的“按建议执行”账本）。
- 因此本地预览前必须先跑一次 `python -m engine.main`，否则页面会因为 `fetch('./data/latest.json')` 失败而提示。
