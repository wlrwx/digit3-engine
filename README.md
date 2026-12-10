# Digit3 Engine（排列3 / 福彩3D 概率统计、五大玩法推荐与可审计回测系统）

面向**体彩排列3**与**福彩3D**的概率统计、五大玩法推荐生成、全维度缩水工作台、多期滚动回测与可审计复盘系统。工程骨架与实验纪律迁移自 [Sporttery Engine](https://github.com/wlrwx/football-engine)，每日可通过 GitHub Actions 自动运行，静态页面发布到 GitHub Pages。

> **免责声明**：本项目仅用于概率统计研究、彩民圈术语标准化与系统开发验证，**不构成任何购彩建议，不承诺任何命中率或收益**。排列3与福彩3D均为独立随机事件，长期数学期望为负。

## 核心能力覆盖

- **五大玩法完整纳入**：`直选（定位精选）`、`和值（主走廊包点）`、`胆拖（排3不定位2胆全拖 / 3D同步附定位胆拖）`、`组三（对子精选）`、`组六（10选5半包复式）`，均输出具体展开号码与单期预算校验。
- **全维度缩水筛选**：支持和值（含主走廊 12–16 / 杀极端区）、跨度（3–7）、形态（组六/组三/豹子）、胆码必含、杀号剔除、大小比、单双比、质合比（圈内口径 `12357` 为质）、边中比（`89012` 为边）、012 路、排除拖拉机顺子与全同路，前端实时预览具体缩水号码。
- **后续多期逐日滚动回测（Walk-Forward）**：严格按时间顺序用 $1 \dots t-1$ 期历史生成第 $t$ 期五大玩法推荐号，与实际开奖结果逐日比对并对照同等成本纯随机机选期望，自动输出参数与策略调整建议。
- **双源交叉核验与只追加真值库**：`engine/sources/fetcher.py` 强制主辅源交叉核验与 Append-Only 落盘，防止脏数据污染长期样本累积。
- **防篡改锁盘与风控熔断**：开奖前将五大玩法推荐号生成 SHA-256 锁盘快照；强制 20 元单期预算锁、200 元月度止损、禁倍投放大。

## 标准 GitHub 项目结构

```text
digit3-engine/
├── .github/workflows/      # ci.yml（PR回归）+ daily-forecast.yml（每日运行与Pages发布）
├── config/                 # lotteries.json / strategy.json / experiments.json
├── data/                   # pl3/ 与 fc3d/ 物理隔离的 draws.csv、snapshots/、ledger.csv
├── docs/                   # UI_DESIGN.md / EXPERIMENT_REGISTRY.md / DATA_SCHEMA.md / BACKTEST_REVIEW.md
├── engine/
│   ├── sources/            # draw_loader.py（隔离加载）+ fetcher.py（双源交叉核验）
│   ├── prediction/         # morphology.py（全维度切号）+ stats.py + recommender.py（五大玩法生成）
│   ├── strategy/           # play_templates.py（圈内手法速算）+ budget_guard.py（硬预算锁）
│   ├── backtest/           # walk_forward.py（逐日滚动回测与调优）+ experiments.py（冻结实验）
│   ├── integrity/          # lock_chain.py（SHA-256锁盘）
│   ├── review/             # ledger.py（Shadow虚拟账本与幂等结算）
│   ├── main.py / selfcheck.py / build_site.py
├── scripts/                # sync_draws.py（历史补采与每日增量同步）
├── tests/                  # test_engine.py（Python标准库unittest回归测试）
├── web/                    # index.html（4标签静态工作台）+ data/latest.json
├── pyproject.toml / requirements.txt / LICENSE / .gitignore
```

## 快速开始

```bash
# 1. 运行全量单元测试（Python 3.9+ 零外部依赖）
python3 -m unittest discover -s tests -v

# 2. 运行五大玩法预测生成、10期逐日滚动回测、Shadow结算并构建静态站数据
python3 -m engine.main --lottery all

# 3. 运行隔离性、预算锁与锁盘哈希完整性自检
python3 -m engine.selfcheck --fail-on-critical

# 4. 本地预览静态页面（包含历史开奖、预测推荐、缩水筛选和回测对比）
python3 -m http.server 8080 --directory web
```
