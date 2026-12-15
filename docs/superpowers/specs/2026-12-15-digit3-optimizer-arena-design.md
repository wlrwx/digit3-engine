# Digit3 Engine v0.8 架构与数学重构设计文档

> **项目地址**：`https://github.com/wlrwx/digit3-engine`（本地开发目录：`d:\github\digit3-engine`，基于原仓库合入 Claude Code 前端模块化补丁后升级重构）
> **架构选型**：方案一（后端唯一数学真值源 + 完整兼容历史锁盘链）
> **状态**：已完成独立审阅查漏，待你最终确认后进入实施计划

---

## 1. 意图与背景（Intent & Why）

在 `digit3-engine`（排列 3 / 福彩 3D 概率统计与可审计回测系统）及 Claude Code 前端模块化补丁基础上进行重构升级，核心目标是**在坚持数字彩独立随机与统计诚实的前提下，用数学上真实可验证的手段「提高命中率、减少亏损率」**，修掉现有仓库与补丁中的全部数学口径错误，并将系统升级为兼具**科学最优投注引擎（A）**与**可插拔多策略对比实验台（B）**的一体化平台。

### 底层数学共识与 4 大真实抓手
排列 3 / 福彩 3D 每期开奖为 000–999 独立均匀随机事件（305 期真实开奖 `EXP-02/03/04` 与随机性基线均已验证无预测信号）。真正有效的 4 个抓手：
1. **结构性高 RTP / 高命中玩法闭环**：福彩 3D 官方和数 12/15 的精确 RTP 为 **54.75%**（亏损率 **45.25%**，比组六 48.10% 低 2.85 个百分点；双买 12+15 仅 4 元，命中率与单期净盈利概率均为 **14.6%**；四点 12–15 仅 8 元，命中率与净盈利概率均为 **29.6%**，RTP **53.61%**）；福彩 3D `猜1D` 3 码覆盖（6 元）命中率 **65.7%**、5 码（10 元）**87.5%**，精确 RTP 保持 **52.00%**。
2. **1000 号精确枚举的预算组合优化器（帕累托前沿）**：替代 Claude 补丁里错误的同开奖期独立近似 $1-(1-p)^n$，明确区分「分号覆盖」与「同号倍投」，用真实离散奖金分布 PMF（`[{payout, prob, tier?}]`）计算任意预算下的最优组合与多档奖金蒙特卡洛破产曲线。
3. **派奖期门控与回本阈值计算**：常规期轻仓/高 RTP 防守，派奖期按公告加奖重算精确 RTP 并自动切换主推（遵守 `allow_martingale: false`，仅用互不重叠单注覆盖）；并精确测算各玩法达到 60% / 75% / 90% / 100%（回本）RTP 所需的单注加奖门槛。
4. **主动风控节奏（降档 / 休战）与多策略实验室（Strategy Arena）**：将 `budget_guard` 升级为可执行状态机（`NORMAL` / `DOWNSHIFT` / `PAUSE` / `PROMO_BOOST`），并在严格 Zero Look-Ahead Walk-Forward 实验台中将 6 套策略并行回测对比。

---

## 2. 目标、非目标与反目标

### Goals
1. **修复 5 处已确认的数学与工程 Bug**：
   - `engine/strategy/play_templates.py`：`one_dan_all_tuo_mix`（一胆全拖 55 注 / 110 元）硬编码 `0.528` 改为 1000 号精确枚举 **`0.5190`**（`(216*p_z6 + 54*p_z3 + 1*p_zx) / 110000`），响应 `promo_uplift_*` 并输出带 `tier` 标签的精确 4 档 `payout_pmf` 和 `exact_sigma_rmb`。
   - `engine/review/archive.py`：`build_forecast_archive` 增加可选参数 `promo_cfg=None`、`lottery_cfg=None`（100% 兼容现有 3 参调用方），派奖期统一调用 `effective_prize(...)`，并兼容核验新快照中的 `structural_plays`。
   - `engine/strategy/rtp_table.py`：为全部官方玩法与 14 档和数补充精确 `payout_pmf`（含 `tier` 标签）、`exact_sigma_rmb`、`profit_prob`、`max_distinct_bets`、`overlap_mode` 和 `play_type`。
   - `web/js/candidates.js` & `web/js/sim.js`：彻底删除同开奖期 $1-(1-p)^n$ 和 $\sqrt{n}\sigma_1$ 近似；实现「分号覆盖」vs「同号倍投」精确计算、多档 PMF 蒙特卡洛与真实离散降档组合模拟；消除 `PROMO_BONUS`/`BUDGET_CAP_RMB` 前端权威硬编码，改读 `latest.json` 中的 `strategy_config`。
   - `web/js/filter.js` & `web/js/render/workbench.js`：`computeFilter` 支持传入 `budgetCapRmb`（读自 `strategy_config`）；组选模式下 `exTractor` 不再扣减 `g.score` 并在界面注明仅对直选生效。
2. **后端唯一数学真值源（`engine/strategy/exact_portfolio.py`）**：全枚举计算精确 PMF、命中率、单期净盈利概率、RTP、亏损率、精确 $\sigma$、95% 最长连黑，导出预计算重叠覆盖表、默认预算帕累托前沿与派奖门槛表。
3. **结构性新玩法与主动风控闭环**：将 FC3D 结构性优势玩法（和数 12+15、和数 12–15 四点、猜 1D 3 码）与 PL3 轻仓组六纳入 `next_forecast["structural_plays"]`、新锁盘快照与档案复盘；`budget_guard` 输出明确 `action_plan`。
4. **可插拔 6 策略实验台（`engine/prediction/strategies.py` + `engine/backtest/arena.py`）**：在 `30 / 100 / 全量` 窗口并行做无未来函数回测，输出公平对比表、SVG 曲线、相对默认策略少亏金额与 Holm-Bonferroni 校正 `p` 值。
5. **零外部依赖 & 100% 审计链兼容**：纯 Python 3.9+ 标准库 + 原生 ES Module，原有 50 条 Python 单测、历史 `2026330–2026335` 哈希链和 `selfcheck` 全部通过。

### Non-Goals & Anti-Goals
- 不宣称任何“历史选号/AI 预测”可跑赢随机期望；不引入第三方 Python/npm 依赖；不改写或破坏既有不可变快照链。
- 绝不在前端或后端使用近似方差或连续分数倍投制造虚假“低破产率/高命中率”。

---

## 3. 架构方案对比与选型（Approaches）

| 方案 | 做法 | 权衡 | 结论 |
| :--- | :--- | :--- | :--- |
| **方案一（用户已选）** | 后端建唯一精确分布引擎 + 保留原有 5 玩法 ID 兼容旧锁盘/账本 + 扩展 `structural_plays`、主动风控状态机与 6 策略 Arena + 重构前端模块 | 100% 兼容历史 SHA-256 链与全部既有单测；前后端口径唯一；完整落地 4 抓手 + A + B。 | **采用** |
| **方案二** | 废弃旧 5 玩法，重写 `snapshots` 与 `ledger.csv` schema | 破坏历史不可变哈希链、旧账本与既有自检/测试。 | 放弃 |

---

## 4. 详细模块与精确口径设计

### 4.1 配置扩展（`config/strategy.json`，向后兼容）
新增可选块（缺省时代码自动回退至下列默认值）：
```json
{
  "single_issue_budget_cap_rmb": 20,
  "monthly_stop_loss_rmb": 200,
  "allow_martingale": false,
  "max_consecutive_miss_circuit_breaker": 8,
  "active_risk": {
    "downshift_miss_threshold": 4,
    "downshift_budget_rmb": 6,
    "pause_on_circuit_breaker": true,
    "pause_cooldown_periods": 3,
    "promo_auto_switch": true
  },
  "bonus_promo": {
    "enabled": false,
    "label": "常规固定奖金模式",
    "uplift_rmb": {
      "zhixuan": 0, "zu3": 0, "zu6": 0,
      "hezhi_12_15": 0, "hezhi_13_14": 0,
      "guess_1d_1": 0, "guess_1d_2": 0, "guess_1d_3": 0
    },
    "demo_uplift_rmb": {
      "zhixuan": 100, "zu3": 40, "zu6": 20,
      "hezhi_12_15": 3, "hezhi_13_14": 2
    },
    "by_issue": {}
  }
}
```
- 已开奖期实际结算继续严格依赖 `DrawRecord.is_promo` + `by_issue` / `uplift_rmb`；`demo_uplift_rmb` 仅用于前端「派奖试算开关」与门槛对比表。

### 4.2 精确分布与组合优化引擎

#### A. `engine/strategy/rtp_table.py`
- 统一用 1000 号全枚举输出带 `tier` 标签的精确 `payout_pmf`（`[{"payout": int, "prob": float, "tier": str|null}, ...]`，概率和严格 = 1.0）、`hit_prob`（$P(X>0)$）、`profit_prob`（$P(X>\text{cost})$）、`expected_payout_rmb`、`rtp`、`exact_sigma_rmb`。
- 每个玩法声明 `play_type`、`max_distinct_bets` 与 `overlap_mode`：
  - `single_event`（`guess_triple=1`, `tractor=1`）：全盘仅 1 个事件，多注恒为倍投；
  - `disjoint`（`zhixuan=1000`, `zu3=90`, `zu6=120`, `1d=10`, `2d=100`, `hezhi_lo=2`, `guess_size=2`, `guess_parity=2`）：不同注严格互斥；
  - `overlapping`（`guess_1d=10`, `guess_2d_same=10`, `guess_2d_diff=45`, `tongxuan=1000`, `baoxuan3=90`, `baoxuan6=120`）：同开奖号可同时命中多注。

#### B. `engine/strategy/exact_portfolio.py`
1. **精确评估原语 `evaluate_pmf(payout_pmf, cost_rmb)`**：统一产出 `hit_prob`、`profit_prob`、`breakeven_prob`、`expected_payout_rmb`、`rtp`、`loss_rate`、`expected_loss_rmb`、`exact_sigma_rmb`、`p95_max_miss`、`p95_max_no_profit`。
2. **对称重叠玩法预计算表（`coverage_tables`）**：
   - `guess_1d`（$k = 1 \dots 10$ 码，花费 $2k$ 元）与 `guess_2d_same`（$k = 1 \dots 10$ 码）在 1000 号上逐 $k$ 精确枚举（因数字对称，取 `{0..k-1}` 不失一般性，由单测验证任意子集同分布）。
   - `hezhi_corridor_packs`（单点 12 = 2 元 / 54.75% RTP；双点 12+15 = 4 元 / 14.6% 命中 / 54.75% RTP；四点 12–15 = 8 元 / 29.6% 命中 / 53.61% RTP；六点 11–16 = 12 元 / 43.4% 命中 / 53.02% RTP）。
3. **覆盖模式明确语义（架构裁定）**：
   - **未建对称表的 4 个重叠玩法**（`guess_2d_diff`, `tongxuan`, `baoxuan3`, `baoxuan6`）：因多注重叠取决于具体选号、不具备子集对称性，在 `allocMode = 'coverage'` 下**自动按单注倍投（$k=1, m=\lfloor\text{budget}/2\rfloor$）精确计算**，并在界面标注“存在非对称重叠，按单注倍投精确计”。
   - **预算超过 `max_distinct_bets * cost` 时**：在 `allocMode = 'coverage'` 下**自动截断至满覆盖上限（不悄悄加倍投）**，并注明“满覆盖上限 X 元（余 Y 元未动用）”；想把预算打满同一事件可显式切到「同号倍投」口径。
4. **帕累托前沿与候选网格（架构裁定）**：
   - 候选池由**精选固定组合**（`hezhi_corridor_packs`、`guess_1d` $k \in \{1,2,3,5,10\}$、`play_templates` ≤ 预算）+ **各官方玩法在当前预算下的上限覆盖/倍投配置**组成（不铺开所有中间 $k$，保持约 5–10 个清晰非支配解）。
   - 帕累托非支配判定（目标：`loss_rate ↓`, `hit_prob ↑`, `exact_sigma_rmb ↓`）在 Python（输出默认预算摘要）与 `web/js/candidates.js`（按用户实时输入预算/模式/加奖动态重算）采用**完全一致的算法**，并打标 `min_loss` / `max_hit` / `low_variance`。
5. **派奖回本与目标 RTP 门槛表（`compute_promo_thresholds`）**：
   - 对每个主要玩法（PL3：直选/组三/组六；FC3D：直选/组三/组六/和数 12,15/和数 13,14/猜 1D），按统一口径 $\Delta P = \frac{\text{cost} \cdot (\text{target\_rtp} - \text{base\_rtp})}{p_{\text{hit}}}$ 求解使 RTP 达到 **60% / 75% / 90% / 100%（回本）** 所需的单次命中统一加奖额（对 `猜1D` 按全体命中概率 $p_{\text{hit}}=0.271$ 算统一加奖，并在备注补充单档 1/2/3 次敏感度）。

#### C. `engine/strategy/play_templates.py`
- `one_dan_all_tuo_mix` 改为 1000 号精确枚举（`216*p_z6 + 54*p_z3 + 1*p_zx`），常规期精确 RTP **`0.5190`**，派奖期随 `p_z6`/`p_z3`/`p_zx` 联动，并导出带 `tier` 的精确 4 档 `payout_pmf`（前端派奖试算按 `tier` 分别叠 `+20/+40/+100`）。
- 所有模板与 `variance_profiles` 均输出精确 `payout_pmf` 与 `exact_sigma_rmb`；FC3D `variance_profiles` 新增 `fc3d_hezhi_12_15`（4 元）与 `fc3d_guess1d_3`（6 元）。

### 4.3 主动风控状态机（`engine/strategy/budget_guard.py` · 架构裁定）

保留原签名与所有原返回字段，新增可选参数 `active_risk_cfg=None, promo_active=False` 与返回字段 `action_plan`：
- **连黑（miss）统一口径**：定义为**单期净亏损 `payout < cost`**（对单档奖金玩法与 `payout == 0` 完全等价；对多档部分返还如 `猜1D` 3 码花 6 元返 2 元仍净亏 4 元，按 `net < 0` 才能防止资金持续失血却永不触发风控）。所有统计表同时分开展示 `hit_rate`（任意返奖 $X>0$）与 `profit_rate`（单期净盈利 $X>C$）。
- **各模式具体执行方案**：
  - **`PAUSE`**（触发条件：当月亏损 $\ge$ 月度止损线 200 元，或连亏 $\ge$ 8 期且 `pause_on_circuit_breaker=True`）：预算 **`0` 元**，休战保护本金。
    - 恢复规则：因连亏触发的休战冷却 **3 期** 后，重置 `consecutive_misses = 0` 并先进入 **`DOWNSHIFT`** 试探，直到出现一次 `net >= 0` 后恢复 `NORMAL`；跨自然月时清零 `month_loss_rmb`（若仅因月度止损休战，跨月立即恢复 `NORMAL`）。
  - **`PROMO_BOOST`**（未触发 `PAUSE`，且处于派奖期 + `promo_auto_switch=True`）：自动切到当前派奖后精确 RTP 最高的玩法，在 `budget_cap_rmb`（20 元）内**仅用互不重叠单注覆盖**（严守 `allow_martingale: false`）。
  - **`DOWNSHIFT`**（连亏 $\ge$ 4 期，或当月亏损已达月度止损线 70%，即 $\ge 140$ 元）：单期预算压至 `downshift_budget_rmb`（6 元）以内——FC3D 切至 `fc3d_hezhi_opt`（和数 12+15 双点 **4 元**，RTP 54.75%）；PL3 切至 `pl3_zu6_light`（轻仓组六 3 注 **6 元**，RTP 51.90%）。
  - **`NORMAL`**：FC3D 默认 `fc3d_hezhi_quad`（官方和数 12–15 四点 **8 元**，命中率与盈利概率均 29.6%，RTP 53.61%；月满投 240 元 > 200 元止损线，与 `DOWNSHIFT` 4 元形成清晰梯度）；PL3 默认 `zu6`（10 选 5 组六 10 注 **20 元**，与 `DOWNSHIFT` 6 元形成清晰梯度）。

### 4.4 结构性新玩法与推荐/锁盘/复盘闭环
- `engine/prediction/recommender.py`：原 `plays`（5 玩法）零破坏；新增 `structural_plays`：
  - FC3D：`fc3d_hezhi_opt`（和数 12+15 双点，4 元）、`fc3d_hezhi_quad`（和数 12–15 四点，8 元）、`fc3d_guess1d_3`（猜 1D 精选 3 码，6 元）、`fc3d_guess1d_1`（猜 1D 精选 1 码，2 元，供高命中策略降档使用）。
  - PL3：`pl3_zu6_light`（精选 3 注组六，6 元）。
- 新锁盘快照把 `structural_plays` 与 `action_plan` 一并写入 `strategies` 参与 SHA-256 哈希链；`engine/review/archive.py` 兼容旧快照（无该字段时平滑跳过），有该字段时一并核验复盘，且原 5 玩法统一使用 `effective_prize(...)` 结算派奖期。

### 4.5 可插拔 6 策略对比实验台（`engine/prediction/strategies.py` + `engine/backtest/arena.py`）
统一 `StrategyDecision` 接口，严格 Zero Look-Ahead（仅传 `draws[:t]` 与该策略自身风控状态），内置 6 套策略在 `30 / 100 / 全量` 窗口并行回测：
1. `uniform_zu6_baseline`：基于 `sha256(lottery + issue)` 确定性无偏抽取 5 码组六（10 注 / 20 元），纯随机基线。
2. `model_zu6_s75`：原默认模型（收缩比 0.75，组六 10 注 / 20 元）。
3. `model_zu6_s90`：强收缩保守模型（收缩比 0.90，组六 10 注 / 20 元）。
4. `structural_min_loss`：FC3D 和数 12+15（4 元，亏损率 45.25%）；PL3 轻仓组六 3 注（6 元）；派奖期自动切至当前最高 RTP 玩法（互不重叠单注 ≤ 20 元）。
5. `structural_high_hit`：FC3D 猜 1D 3 码覆盖（6 元，命中率 65.7%，连亏 ≥ 4 期降档为 1 码 2 元）；PL3 组六 10 注（20 元，连亏 ≥ 4 期降档为 3 注 6 元）。
6. `active_risk_paced`：完整执行 4.3 主动风控状态机（FC3D 正常 8 元和数四点 / 降档 4 元和数双点 / 休战 0 元；PL3 正常 20 元组六 / 降档 6 元轻仓组六 / 休战 0 元 + 月度 200 元止损 + 连亏 8 期冷却 3 期 + 派奖升档）。

每窗口输出完整指标（`active_days` / `paused_days` / `downshift_days`、`hit_rate` / `theoretical_hit_prob`、`profit_rate` / `theoretical_profit_prob`、`total_cost_rmb`、`net_rmb`、`loss_rate` / `theoretical_loss_rate`、`max_drawdown_rmb`、`max_consecutive_miss`、`saved_loss_vs_baseline_rmb`、`vs_random_p_value`、`vs_random_p_holm`）与 6 策略累计盈亏 `equity_curve`。

### 4.6 前端重构（基于 Claude 补丁）
- **配置统一**：`latest.json` 下发 `strategy_config`、`portfolio_optimizer`、`promo_thresholds`、`strategy_arena`。
- **`web/js/candidates.js`**：
  - `evaluate(candidate, budget, promo, allocMode, { coverageTables, promoUplift })` 完全基于带 `tier` 的精确离散 `payoutPmf` 计算，零独立近似；
  - 动态计算当前 `(budget, allocMode, promo)` 下的帕累托非支配标记。
- **`web/js/sim.js`（架构裁定）**：
  - `simulateBankroll()` 升级为真实离散 `payoutPmf` 抽样（向下兼容 `{p, prize}`）；
  - 主动风控模拟采用**真实离散降档组合 `{ downshiftCost, downshiftPmf }`**（绝不做虚假的连续分数缩放），支持同一种子并排对比「无风控硬扛」vs「开启主动降档休战」的破产率、中位终值与最大回撤。
- **页面增强**：
  - **Tab 1**：风控条展示可执行 `action_plan`；5 玩法上方新增「结构性优势方案」卡。
  - **Tab 3**：新增「多策略实验室（Strategy Arena · 6 策略并行回测）」专区与 6 策略 SVG 曲线。
  - **Tab 4**：同步后端 `budget_cap`；组选模式下提示 `exTractor` 仅限直选。
  - **Tab 6**：优选器支持「分号覆盖 / 同号倍投」切换与「仅看帕累托最优」筛选；升级「派奖回本门槛表」；破产模拟支持「开启主动风控对照」双曲线对比。

---

## 5. 验证与测试矩阵
- **Python 单测**：原有 50 条全通过 + 新增 `tests/test_exact_portfolio.py`、`tests/test_strategy_arena.py`（验证 1000 号枚举 PMF、51.90% 精确 `one_dan_all_tuo_mix`、猜 1D 对称性与 $\sigma \approx 7.53$、派奖回本反代、6 策略零未来函数、主动风控状态机与 `archive.py` 派奖一致性）。
- **Node 单测**：原有 12 条更新并通过 + 补充精确覆盖/倍投/多档 PMF/动态帕累托/主动风控蒙特卡洛测试。
- **端到端验证**：`python -m engine.main --lottery all`、`python -m engine.selfcheck --fail-on-critical`、`node --test tests/web/*.test.mjs`。

---

## 6. 留给实现者的细节
- `latest.json` 中全量窗口 `equity_curve` 的紧凑字段命名，保持总 JSON 体积合理；
- 新增 UI 卡片与表格的暗色主题样式微调（沿用 `web/css/tokens.css` 与 `components.css`）。
