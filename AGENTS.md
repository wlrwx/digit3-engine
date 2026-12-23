# AGENTS.md — digit3-engine
给进入本目录工作的 agent 的锚点。本项目 = 体彩排列3 / 福彩3D 概率统计、
五大玩法推荐与可审计滚动回测系统；独立随机事件，长期数学期望为负。
工程骨架与实验纪律迁移自 Sporttery Engine。

开工必读（只读）：README.md、docs/EXPERIMENT_REGISTRY.md、
docs/RULES_REFERENCE.md、docs/BACKTEST_REVIEW.md、docs/INTEGRITY.md、
docs/DATA_SCHEMA.md、config/strategy.json、data/pl3/ledger.csv、
data/fc3d/ledger.csv，以及 arena / selfcheck / budget_guard 的
最近落盘结论。web/data/latest.json 是构建产物不入库，从 Pages 或
Actions 产物读，不要指望仓库内有。

禁触（改了等于改考卷）：engine/backtest/、engine/review/ledger.py、
engine/review/advice.py（按建议执行账本，由锁盘快照推导）、
engine/integrity/lock_chain.py、engine/selfcheck.py、engine/sources/、
engine/strategy/ 下精确 PMF 与月度花费上限风控（budget_guard.py）、data/ 下 draws.csv /
snapshots/ / ledger.csv、锁盘快照、EXPERIMENT_REGISTRY 历史条目。

允许改动：config/strategy.json 取值、
engine/prediction/strategies.py 新增策略分支（不删改既有 4 策略：uniform_zu6_baseline / model_zu6_s75 / structural_min_loss / active_risk_paced）、
docs/EXPERIMENT_REGISTRY.md 追加新条目（只追加，不改历史）。
本仓库无 evolution/ 目录，候选区用 PR 描述承载，不要凭空建目录。

硬规则：
- 不跑全量回测、不跑 unittest/ruff/selfcheck 门禁、不抓数据；
  只读 Actions/CI 已产出的结论再归因。
- 每次只提 1 个最小候选，写清预期影响与证伪条件，附样本外结果；
  证据不足就答「无改动」。
- 判读口径：以是否落在随机 5%~95% 精确分位区间内、
  Clopper-Pearson 精确置信区间、精确二项检验与 Holm 校正 p 值为准，
  不以叙事或短期命中率拍板。
- 开 PR 不自动合并；严格 Zero Look-Ahead、不引入未来函数、
  不静默降级、哈希校验失败绝不跳过。
- 与 football-engine 只共享进化纪律，不共享特征、不互引指标。
