# Digit3 Engine（排列3 / 福彩3D 概率统计、五大玩法推荐与可审计回测系统）

面向**体彩排列3**与**福彩3D**的概率统计、五大玩法推荐生成、全维度缩水工作台、多窗口滚动回测与可审计复盘系统。工程骨架与实验纪律迁移自 [Sporttery Engine](https://github.com/wlrwx/football-engine)，支持 GitHub Actions 每日自动同步、锁盘结算并发布静态工作台到 GitHub Pages。

> **免责声明**：本项目仅用于概率统计研究、彩民圈术语标准化与系统开发验证，**不构成任何购彩建议，不承诺任何命中率或收益**。排列3与福彩3D均为独立随机事件，长期数学期望为负。

## 核心能力覆盖（v0.9）

- **结构性优势方案与五大玩法兼容**：完整保留原有 `直选 / 和值 / 胆拖 / 组三 / 组六`（控在 ≤ 20 元预算上限并兼容历史 SHA-256 锁盘哈希链），同时纳入 **3D 官方和数 12+15**（RTP **54.75%**，全场最低亏损率 **45.25%**，命中即盈利）、**3D 和数 12–15 四点**（8 元，命中率 **29.6%**）与 **3D 猜1D 3 码覆盖**（6 元，命中率 **65.7%**，精确 RTP **52.00%**），排列3附带**轻仓组六 3 注**（6 元防守）。
- **多策略实验室（Strategy Arena · 4 策略并行 Walk-Forward）**：`engine/prediction/strategies.py` + `engine/backtest/arena.py` 在 30 / 100 / 全量窗口上严格无未来函数并行对比 `uniform_zu6_baseline`、`model_zu6_s75`、`structural_min_loss`、`active_risk_paced`，输出实测命中率、净盈利概率、实际亏损率 vs 理论亏损率、最大回撤、相对默认策略少亏金额与 Holm 校正 `p` 值。
- **1000 号精确离散 PMF 优化器与派奖回本门槛**：`engine/strategy/exact_portfolio.py` 对 000–999 全枚举计算所有玩法的精确奖金分布（`payout_pmf`）、精确 $\sigma$、帕累托非支配前沿，并计算达 60% / 75% / 90% / 100% 回本所需的单注加奖门槛。
- **月度花费上限**：`engine/strategy/budget_guard.py` 按"本月按建议已花多少"输出 `action_plan`（`NORMAL` / `TRIM` / `PAUSE` / `PROMO_BOOST`），默认排列3 每月 620 元、3D 248 元（常规档买满 31 天），花完即停、次月恢复。实盘建议、回测与前端模拟共用同一规则；不按连黑或浮亏停手。
- **全维度缩水筛选工作台**：支持**直选单式 / 组选去重切换**、和值（主走廊 12–16 / 杀极端区）、跨度（3–7）、形态（组六/组三/豹子）、胆码/杀号、大小比、单双比、质合比（圈内口径 `12357` 质）、边中比（`89012` 边）、012 路结构、排除定位拖拉机（16注）与组选顺子（48注）、按权重截断至 20 元预算内、一键复制号码及派奖加奖试算。
- **多窗口滚动回测与 SVG 盈亏曲线**：严格按时间顺序（Zero Look-Ahead）支持近 10 / 30 / 100 期逐日滚动推演，内置零依赖 SVG 累计盈亏对比曲线（五大玩法 vs 随机理论期望 + **随机 5%~95% 精确区间带**）。
- **统计判读以"是否落在随机区间内"为准**：随机对照不再输出单条随机抽签路径（其噪声与模型曲线同量级，并排展示极易误读），改为用泊松二项卷积给出累计净盈亏的精确 5%/95% 分位；命中率同步给出 Clopper-Pearson 精确 95% 置信区间与相对理论概率的双侧精确二项检验 `p` 值。
- **精确二项检验与冻结实验**：使用基于 `math.lgamma` 的精确双侧二项检验替代正态近似；`EXP-02` 的裁决拆成**统计显著性**与**操作风险**两个独立维度；`EXP-01`（试机号）因官方与辅源均不提供试机号字段，如实标记为 `BLOCKED_NO_DATA_SOURCE`，不再以"累积中"伪装。
- **双源交叉核验与真实锁盘闭环结算**：
  - `engine/sources/fetcher.py` 集成排列3官方（`webapi.sporttery.cn`）、福彩3D官方（`www.cwl.gov.cn`）与 500 彩票网历史表格辅源，支持双源交叉核验、跨年期号推算、补采升序原子落盘与演示数据一键替换。
  - `engine/review/ledger.py` 支持对开奖前生成的 SHA-256 锁盘快照执行真实核验与幂等结算（当月花费由开奖前锁盘快照里的建议金额累加）；**快照哈希校验失败时绝不静默降级**，该期账本行显式标注 `replay_snapshot_tampered` 并由自检以 CRITICAL 阻断。
- **自检覆盖来源核验与数据新鲜度**：`engine/selfcheck.py` 额外校验 `source_type`（演示数据一律 CRITICAL、单源降级 WARN）、开奖日期单调性，以及最新一期距今天数（`--fail-on-stale` 让每日流水线在同步被拦截时显式失败，避免站点静默冻结）。

## 每日流水线与告警

- 每日任务只做同步、结算、锁盘、自检与部署；单元测试在锁盘提交之后单独运行（`regression-tests`），失败不影响当天数据。
- 任务失败，或最新开奖连续超过 3 期只有单一来源（`python -m scripts.check_sources`），会自动开一个 issue，附同步日志末尾。
- 周一额外多拉 3 页，让早先单源入库的期号补做双源核验。

## 标准 GitHub 项目结构

```text
digit3-engine/
├── .github/workflows/      # ci.yml（Ruff + 单测 + 自检）+ daily-forecast.yml（同步 + 结算 + Pages发布）+ pages.yml
├── config/                 # lotteries.json / strategy.json / experiments.json
├── data/                   # pl3/ 与 fc3d/ 物理隔离的 draws.csv、snapshots/、ledger.csv
├── docs/                   # UI_DESIGN.md / EXPERIMENT_REGISTRY.md / DATA_SCHEMA.md / BACKTEST_REVIEW.md / RULES_REFERENCE.md（含各玩法返奖率表）/ INTEGRITY.md（锁盘哈希链）
├── engine/
│   ├── sources/            # draw_loader.py（隔离加载与跨年期号）+ fetcher.py（双源抓取与交叉核验）
│   ├── prediction/         # morphology.py（全维度切号与组选去重）+ stats.py + recommender.py（五大玩法+结构优势方案）+ strategies.py（4策略协议）
│   ├── strategy/           # play_templates.py（精确PMF模板）+ exact_portfolio.py（1000号帕累托与派奖门槛）+ budget_guard.py（月度花费上限）+ rtp_table.py + prizes.py
│   ├── backtest/           # walk_forward.py（多窗口滚动回测与曲线）+ arena.py（4策略并行实验台）+ experiments.py（精确二项冻结实验）
│   ├── integrity/          # lock_chain.py（SHA-256防篡改锁盘）
│   ├── review/             # ledger.py（真实锁盘结算 + 固定基线对照 + 月度统计）+ advice.py（按建议执行账本）
│   ├── main.py / selfcheck.py / build_site.py
├── scripts/                # sync_draws.py（排3 / 福彩3D 历史补采与每日双源同步）
├── tests/                  # test_engine.py 等（Python unittest）+ web/*.test.mjs（Node 内置 test runner：筛选、模拟、候选排序）+ smoke/（浏览器冒烟）+ fixtures/（固定样本）
├── web/                    # index.html（今日 / 记录 / 检验 / 工具 四页静态工作台，ES 模块）+ css/ + js/（render/ 各页渲染、filter.js 纯函数筛选、chart.js SVG 曲线）+ data/latest.json
├── pyproject.toml / requirements.txt / LICENSE / .gitignore
```

## 快速开始

```bash
# 1. 运行全量单元测试（Python 3.9+ 零外部依赖）
python3 -m unittest discover -s tests -v

# 2. （可选，联网环境）双源同步最新官方开奖数据并替换演示快照
python3 -m scripts.sync_draws --lottery all --mode backfill --pages 10 --replace-demo

# 3. 运行真实锁盘结算、基线影子结算、多窗口滚动回测并构建静态站数据
python3 -m engine.main --lottery all

# 4. 运行隔离性、预算锁、账本口径与锁盘哈希完整性自检
python3 -m engine.selfcheck --fail-on-critical

# 4b. 前端筛选逻辑单测（Node 18+，零依赖）
node --test tests/web/filter.test.mjs tests/web/stats_sim.test.mjs

# 5. 本地预览静态页面（latest.json 为构建产物，不入库，必须先执行第 3 步）
python3 -m http.server 8080 --directory web
```
