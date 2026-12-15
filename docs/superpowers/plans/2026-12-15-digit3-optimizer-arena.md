# Digit3 Engine v0.8 科学最优投注引擎与多策略实验室 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复原仓库与 Claude 补丁中的全部数学口径 Bug，建立基于 1000 号精确离散 PMF 的组合优化与派奖门槛引擎、主动风控状态机、结构性优势玩法闭环，以及 6 策略并行 Zero Look-Ahead Walk-Forward 对比实验台。

**Architecture:** Python 后端作为唯一数学真值源（`exact_portfolio.py` / `rtp_table.py` / `play_templates.py`），对 000–999 全枚举精确离散奖金分布（含 `tier` 标签与覆盖上限），向下 100% 兼容原有 5 玩法锁盘哈希链与账本，并扩展 `structural_plays`、主动风控 `action_plan` 与 6 策略 `strategy_arena`；前端模块化 ES 引擎读取 `latest.json` 中的统一配置与精确 PMF，彻底消除近似公式与硬编码。

**Tech Stack:** Python 3.9+（零外部依赖，标准库 `unittest`）、原生 HTML/CSS/ES Modules（Node 18+ 内置 `node:test` 零依赖单测）、零依赖 SVG 绘图。

**Spec:** [docs/superpowers/specs/2026-12-15-digit3-optimizer-arena-design.md](../specs/2026-12-15-digit3-optimizer-arena-design.md)

## Global Constraints

- 零外部依赖：Python 仅用标准库（3.9+），前端仅用原生 ES Modules 与 SVG，不引入第三方包或构建器。
- 审计链向后兼容：严禁修改既有 `data/pl3|fc3d/snapshots/2026330..2026335.json`；保留原有 5 玩法 ID（`zhixuan`, `hezhi`, `dantuo`, `zu3`, `zu6`）与全部 50 条既有 Python 单测 100% 通过。
- 风控红线：`config/strategy.json` 中 `allow_martingale` 恒为 `false`；自动推荐与 `PROMO_BOOST` 严禁倍投，仅在 `single_issue_budget_cap_rmb` 内使用互不重叠单注覆盖。
- 统计诚实：所有策略回测严格 Zero Look-Ahead（第 `t` 期仅可见 `draws[:t]`），同时汇报实测命中率、净盈利概率、实际亏损率 vs 理论结构亏损率与 Holm-Bonferroni 校正 `p` 值。
- 数学唯一口径：所有 `payout_pmf` 概率和严格等于 `1.0`（容差 `1e-9`），方差统一用 $\sqrt{E[X^2] - E[X]^2}$ 计算，蒙特卡洛主动降档使用真实离散降档组合 `{ downshiftCost, downshiftPmf }`。

## Review Focus

- **短历史样本边界**：`draws` 长度仅 40 期时，`run_strategy_arena` 在 `windows=(30, 100, 300)` 下必须安全裁剪窗口，不能出现负索引或空窗口除零（由 Task 4 测试钉死）。
- **全期休战除零边界**：策略某窗口内 `active_days == 0`（全期处于 `PAUSE`）时，必须安全返回 `hit_rate=0.0`, `loss_rate=0.0`, `roi=0.0`, `vs_random_p_value=1.0`（由 Task 4 测试钉死）。
- **非偶数/过小预算边界**：前端 `evaluate()` 遇到 `budget < cost` 返回 `null`，遇到奇数预算（如 `budget = 5` 元）截断为整数注 `floor(5/2) = 2` 注（4 元），不产生 `NaN` 或超预算花费（由 Task 6 测试钉死）。
- **老快照缺省字段兼容**：不含 `structural_plays` / `action_plan` 的历史 v1/v2 快照在 `build_forecast_archive` 中必须正常核验且不抛 `KeyError`（由 Task 3 测试钉死）。
- **缺省配置向后兼容**：`promo_cfg=None`、`active_risk` 缺省或为空 `{}` 时，`check_budget_guard`、`build_forecast_archive`、`run_strategy_arena` 与 `compute_promo_thresholds` 均自动回退到默认配置（由 Task 2 & Task 3 测试钉死）。

---

### Task 1: Config Extension, Exact PMF RTP Table & Play Templates Bug Fix

**Files:**
- Modify: `config/strategy.json`
- Modify: `engine/strategy/rtp_table.py`
- Modify: `engine/strategy/play_templates.py`
- Create: `tests/test_exact_portfolio.py`

**Interfaces:**
- Produces:
  - `config/strategy.json` 新增 `active_risk` 与 `bonus_promo.demo_uplift_rmb` 及 `uplift_rmb` 扩展键
  - `engine/strategy/rtp_table.py`:
    - `exact_distribution(prize_fn, cost=2, tier_fn=None) -> dict`（返回 `payout_pmf`, `hit_prob`, `profit_prob`, `expected_payout_rmb`, `rtp`, `exact_sigma_rmb`）
    - `build_rtp_table(lottery, lottery_cfg)` 每条 play/hezhi 行新增 `payout_pmf`, `profit_prob`, `exact_sigma_rmb`, `play_type`, `max_distinct_bets`, `overlap_mode`
  - `engine/strategy/play_templates.py`:
    - `PlayTemplateResult` 新增 `payout_pmf: List[dict]` 与 `exact_sigma_rmb: float`（带默认值兼容旧构造）
    - `evaluate_play_template("one_dan_all_tuo_mix", ...)` 精确计算 `0.5190` 并响应 `promo_uplift_zhixuan`/`zu3`/`zu6`
    - `compute_variance_profiles(lottery, budget_cap_rmb=20)` 含精确 `exact_sigma_rmb` 与 `payout_pmf`，FC3D 新增 `fc3d_hezhi_12_15`（4 元）与 `fc3d_guess1d_3`（6 元）

- [ ] **Step 1: Write failing tests in `tests/test_exact_portfolio.py`**

```python
import unittest
from pathlib import Path
from engine.sources.draw_loader import load_lottery_configs
from engine.strategy.play_templates import compute_variance_profiles, evaluate_play_template
from engine.strategy.rtp_table import build_rtp_table

ROOT_DIR = Path(__file__).resolve().parent.parent
CFG = load_lottery_configs(ROOT_DIR)

class TestExactRtpAndTemplates(unittest.TestCase):
    def test_one_dan_all_tuo_mix_exact_rtp_and_promo_response(self) -> None:
        base = evaluate_play_template("one_dan_all_tuo_mix")
        self.assertAlmostEqual(base.expected_return_rate, 0.5190, places=4)
        self.assertAlmostEqual(sum(x["prob"] for x in base.payout_pmf), 1.0, places=9)
        promo = evaluate_play_template("one_dan_all_tuo_mix", promo_uplift_zhixuan=100, promo_uplift_zu3=40, promo_uplift_zu6=20)
        expected_promo_rtp = (216 * 193 + 54 * 386 + 1 * 1140) / (1000 * 110)
        self.assertAlmostEqual(promo.expected_return_rate, expected_promo_rtp, places=4)

    def test_rtp_table_emits_exact_pmf_sigma_and_overlap_metadata(self) -> None:
        t = build_rtp_table("fc3d", CFG["fc3d"])
        by_id = {p["play_id"]: p for p in t["plays"]}
        g1d = by_id["guess_1d"]
        self.assertAlmostEqual(sum(x["prob"] for x in g1d["payout_pmf"]), 1.0, places=9)
        self.assertAlmostEqual(g1d["exact_sigma_rmb"], 7.5285, delta=0.01)
        self.assertEqual(g1d["max_distinct_bets"], 10)
        self.assertEqual(g1d["overlap_mode"], "overlapping")
        self.assertEqual(by_id["guess_triple"]["overlap_mode"], "single_event")
        self.assertEqual(by_id["guess_triple"]["max_distinct_bets"], 1)
        self.assertEqual(by_id["guess_size"]["max_distinct_bets"], 2)
        self.assertEqual(by_id["zhixuan"]["play_type"], "zhixuan")

    def test_fc3d_variance_profiles_include_structural_low_loss_and_high_hit(self) -> None:
        ids = {p["profile_id"] for p in compute_variance_profiles("fc3d", budget_cap_rmb=20)}
        self.assertIn("fc3d_hezhi_12_15", ids)
        self.assertIn("fc3d_guess1d_3", ids)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_exact_portfolio -v`
Expected: FAIL (`AssertionError: 0.528 != 0.519` and `KeyError: 'payout_pmf'`)

- [ ] **Step 3: Update `config/strategy.json`, `engine/strategy/rtp_table.py`, and `engine/strategy/play_templates.py`**

1. `config/strategy.json`：按 Spec 4.1 补充 `active_risk`、`bonus_promo.uplift_rmb` 扩展键与 `bonus_promo.demo_uplift_rmb`。
2. `engine/strategy/rtp_table.py`：实现 `exact_distribution(prize_fn, cost=TICKET_COST_RMB, tier_fn=None) -> dict` 对 `ALL_DRAWS` 统计带 `tier` 的 `payout_pmf`、精确 `exact_sigma_rmb`、`profit_prob`、`hit_prob`、`expected_payout_rmb`、`rtp`；在 `_entry(...)` 中接受 `play_type`, `max_distinct_bets`, `overlap_mode`, `tier_fn` 并输出；为 `hezhi_sums` 每行补充 `play_type`（12/15 为 `"hezhi_12_15"`，13/14 为 `"hezhi_13_14"`，其余 `"hezhi_other"`）、`max_distinct_bets=2`、`overlap_mode="disjoint"`。
3. `engine/strategy/play_templates.py`：给 `PlayTemplateResult` 增加带默认值的 `payout_pmf` 与 `exact_sigma_rmb`；为全部 8 个模板计算精确 `payout_pmf`（含 `tier` 标签）与 `exact_sigma_rmb`，其中 `one_dan_all_tuo_mix` 按 216 组六 / 54 组三 / 1 豹子精确枚举计算 RTP 与 4 档 PMF；在 `compute_variance_profiles("fc3d")` 新增 `fc3d_hezhi_12_15`（4 元、14.6%、15 元、RTP 54.75%）与 `fc3d_guess1d_3`（6 元、通过 1000 号精确枚举 3 码 `guess_1d` PMF，命中率 65.7%、RTP 52.00%、精确 $\sigma$）。

- [ ] **Step 4: Run all Python tests to verify pass and zero regression**

Run: `python -m unittest discover -s tests -v`
Expected: PASS（既有 50 条 + 新增 3 条全部通过）

- [ ] **Step 5: Commit**

```bash
git add config/strategy.json engine/strategy/rtp_table.py engine/strategy/play_templates.py tests/test_exact_portfolio.py
git commit -m "fix(strategy): add exact PMF enumeration and fix one_dan_all_tuo_mix RTP"
```

---

### Task 2: Exact Portfolio Optimizer, Coverage Tables & Promo Break-Even Engine

**Files:**
- Create: `engine/strategy/exact_portfolio.py`
- Modify: `tests/test_exact_portfolio.py`

**Interfaces:**
- Consumes: `engine/strategy/rtp_table.py` (`ALL_DRAWS`, `TICKET_COST_RMB`, `build_rtp_table`), `engine/strategy/play_templates.py` (`list_all_templates`)
- Produces: `engine/strategy/exact_portfolio.py`:
  - `evaluate_pmf(payout_pmf: List[dict], cost_rmb: int) -> dict`（返回 `hit_prob`, `profit_prob`, `breakeven_prob`, `expected_payout_rmb`, `rtp`, `loss_rate`, `expected_loss_rmb`, `exact_sigma_rmb`, `p95_max_miss`, `p95_max_no_profit`）
  - `enumerate_guess_1d_pack(k: int, prizes: dict, uplift: Optional[dict] = None) -> dict`
  - `enumerate_guess_2d_same_pack(k: int, prizes: dict) -> dict`
  - `enumerate_hezhi_pack(sums: Sequence[int], hezhi_prizes: dict, uplift: Optional[dict] = None) -> dict`
  - `build_coverage_tables(lottery: str, lottery_cfg: dict) -> dict`（FC3D 含 `guess_1d` 1..10、`guess_2d_same` 1..10、`hezhi_corridor_packs`；PL3 为 `{}`）
  - `mark_pareto_frontier(portfolios: List[dict]) -> List[dict]`（对 `(loss_rate ↓, hit_prob ↑, exact_sigma_rmb ↓)` 标记 `is_pareto` 及 `archetypes` 标签 `min_loss`/`max_hit`/`low_variance`）
  - `build_portfolio_optimizer(lottery: str, lottery_cfg: dict, budget_cap_rmb: int = 20, demo_uplift: Optional[dict] = None) -> dict`
  - `compute_promo_thresholds(lottery: str, lottery_cfg: dict, demo_uplift: Optional[dict] = None) -> List[dict]`

- [ ] **Step 1: Append failing tests to `tests/test_exact_portfolio.py`**

添加以下断言：
1. `test_guess_1d_subset_symmetry_and_coverage_table`：验证任意 3 个不同数字子集（如 `(0,1,2)` 与 `(2,5,9)`）的 `guess_1d` PMF 完全一致；`k=3` 命中率 `0.657`、`k=5` 命中率 `0.875`、`k=10` 命中率 `1.0`、全部 `k=1..10` 精确 RTP 均为 `0.5200`。
2. `test_hezhi_corridor_packs_exact_metrics`：`sums=(12, 15)` 成本 4 元、命中率 `0.146`、盈利概率 `0.146`、RTP `0.5475`；`sums=(12, 13, 14, 15)` 成本 8 元、命中率 `0.296`、RTP `0.5361`。
3. `test_pareto_frontier_non_dominance_and_archetypes`：调用 `build_portfolio_optimizer("fc3d", CFG["fc3d"], 20)`，验证非支配解集合非空且无任意解被另一解在 `(loss_rate, -hit_prob, exact_sigma_rmb)` 上严格支配；`min_loss` 首选 RTP = `0.5475`；`max_hit` 命中率 >= `0.875`。
4. `test_promo_thresholds_breakeven_roundtrip_and_none_fallback`：验证 `compute_promo_thresholds("fc3d", CFG["fc3d"], None)` 不报错，每行把 `uplift_for_rtp_100` 反代回 `(base_exp + p_hit * uplift) / cost` 均等于 `1.0`（容差 `1e-3`）。

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_exact_portfolio -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'engine.strategy.exact_portfolio'`)

- [ ] **Step 3: Implement `engine/strategy/exact_portfolio.py`**

按接口与 Spec 4.2.B 实现全部函数，确保所有 `payout_pmf` 均合并同 `(payout, tier)` 桶并按 `payout` 升序排列，`demo_uplift=None` 时安全回退为 `{}`。

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m unittest tests.test_exact_portfolio -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add engine/strategy/exact_portfolio.py tests/test_exact_portfolio.py
git commit -m "feat(strategy): add exact 1000-draw portfolio optimizer and promo break-even engine"
```

---

### Task 3: Active Risk State Machine, Structural Plays & Archive Promo/Compat Fix

**Files:**
- Modify: `engine/strategy/budget_guard.py`
- Modify: `engine/prediction/recommender.py`
- Modify: `engine/review/archive.py`
- Create: `tests/test_strategy_arena.py`

**Interfaces:**
- Consumes: `engine/strategy/exact_portfolio.py` (`enumerate_hezhi_pack`, `enumerate_guess_1d_pack`, `evaluate_pmf`), `engine/strategy/prizes.py` (`effective_prize`)
- Produces:
  - `engine/strategy/budget_guard.py`: `check_budget_guard(..., active_risk_cfg: Optional[dict] = None, promo_active: bool = False, promo_best_play_id: Optional[str] = None) -> Dict[str, object]` 新增 `action_plan: {"mode", "recommended_budget_rmb", "recommended_play_id", "reason"}`
  - `engine/prediction/recommender.py`: `generate_recommendations(...)` 返回字典新增 `structural_plays: Dict[str, dict]`（FC3D 含 `fc3d_hezhi_opt`, `fc3d_hezhi_quad`, `fc3d_guess1d_3`, `fc3d_guess1d_1`；PL3 含 `pl3_zu6_light`）
  - `engine/review/archive.py`: `build_forecast_archive(root_dir, lottery, draws, promo_cfg: Optional[dict] = None, lottery_cfg: Optional[dict] = None)` 使用 `effective_prize` 结算原 5 玩法，并可选结算 `structural_plays`

- [ ] **Step 1: Write failing tests in `tests/test_strategy_arena.py`**

添加以下测试：
1. `test_budget_guard_action_plan_transitions_and_missing_config`：验证 `active_risk_cfg=None` 时回退默认值不报错；正常 → `NORMAL`（FC3D 推荐 `fc3d_hezhi_quad` 8 元，PL3 推荐 `zu6` 20 元）；连亏 4 期或月亏 >= 140 元 → `DOWNSHIFT`（FC3D `fc3d_hezhi_opt` 4 元 / PL3 `pl3_zu6_light` 6 元）；连亏 8 期或月亏 >= 200 元 → `PAUSE`（0 元）；派奖期且未熔断 → `PROMO_BOOST`。
2. `test_recommender_outputs_structural_plays_without_breaking_core_five`：验证 `fc3d` 返回 `structural_plays` 含 4 个结构玩法（`fc3d_hezhi_opt` RTP `0.5475` / 4 元，`fc3d_guess1d_3` 命中率 `0.657` / 6 元），`pl3` 返回 `pl3_zu6_light`（6 元），且原有 `plays` 5 玩法键与字段不变。
3. `test_archive_promo_settlement_matches_ledger_and_handles_legacy_snapshots`：构造含 `is_promo=True` 的测试期号，验证 `build_forecast_archive(..., promo_cfg=...)` 结算奖金与 `ledger.py` 一致；对不带 `structural_plays` 的老快照（以及仓库真实 `data/pl3/snapshots`）调用不抛异常，对带 `structural_plays` 的新快照正确核算 `fc3d_hezhi_opt` 与 `fc3d_guess1d_3` 命中与奖金。

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_strategy_arena -v`
Expected: FAIL (`KeyError: 'action_plan'` / `TypeError` on `build_forecast_archive`)

- [ ] **Step 3: Implement updates in `budget_guard.py`, `recommender.py`, and `archive.py`**

1. `budget_guard.py`：在 `check_budget_guard` 中按 Spec 4.3 优先级（`PAUSE` > `PROMO_BOOST` > `DOWNSHIFT` > `NORMAL`）构造 `action_plan`，默认读取 `strategy_cfg.get("active_risk")` 或 `active_risk_cfg`，完全缺省时用 Spec 4.1 默认值。
2. `recommender.py`：在 `generate_recommendations` 中保留原 `plays` 不变，新增 `structural_plays`（每个包含 `play_id`, `name`, `mode`, `numbers`/`target_sums`/`digits`, `tickets_count`, `cost_rmb`, `theoretical_hit_prob`, `theoretical_profit_prob`, `expected_return_rate`, `exact_sigma_rmb`, `payout_pmf`, `within_budget`, `rationale`）。
3. `archive.py`：`build_forecast_archive` 增加默认 `None` 的 `promo_cfg` 和 `lottery_cfg`，原 5 玩法用 `effective_prize(...)`；若快照 `strategies` 中存在 `structural_plays`，同步核验并记录到 `record["structural_plays"]`。

- [ ] **Step 4: Run all Python tests to verify pass**

Run: `python -m unittest discover -s tests -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add engine/strategy/budget_guard.py engine/prediction/recommender.py engine/review/archive.py tests/test_strategy_arena.py
git commit -m "feat(engine): add active risk action_plan, structural plays, and archive promo settlement"
```

---

### Task 4: Pluggable 6-Strategy Arena & Zero Look-Ahead Backtest

**Files:**
- Create: `engine/prediction/strategies.py`
- Create: `engine/backtest/arena.py`
- Modify: `tests/test_strategy_arena.py`

**Interfaces:**
- Consumes: `engine/prediction/recommender.py` (`_score_digits_by_position`), `engine/strategy/exact_portfolio.py` (`evaluate_pmf`, `enumerate_hezhi_pack`, `enumerate_guess_1d_pack`), `engine/strategy/prizes.py` (`effective_prize`), `engine/backtest/statistics.py` (`clopper_pearson_ci`, `holm_bonferroni`, `benjamini_hochberg`, `poisson_binomial_two_sided_p`)
- Produces:
  - `engine/prediction/strategies.py`:
    - `StrategyDecision` dataclass & `StrategyRiskState` dataclass
    - `ALL_STRATEGY_IDS = ("uniform_zu6_baseline", "model_zu6_s75", "model_zu6_s90", "structural_min_loss", "structural_high_hit", "active_risk_paced")`
    - `decide_strategy(strategy_id, lottery, lottery_cfg, target_issue, history, risk_state, strategy_cfg, is_promo=False, precomputed_scores=None) -> StrategyDecision`
    - `settle_decision(decision, actual, lottery_cfg, promo_cfg=None) -> Tuple[bool, int, int]`（返回 `(hit, payout_rmb, net_rmb)`）
  - `engine/backtest/arena.py`:
    - `run_strategy_arena(lottery, draws, lottery_cfg, strategy_cfg=None, windows=(30, 100, 300)) -> dict`

- [ ] **Step 1: Append failing tests to `tests/test_strategy_arena.py`**

添加以下测试：
1. `test_arena_zero_look_ahead_invariance`：复制真实 `draws`，篡改最后 10 期开奖号，验证前 `N-10` 期所有 6 个策略的决策与结算逐字节完全一致。
2. `test_arena_active_risk_state_machine_pause_cooldown_and_month_rollover`：用构造的全未中序列验证 `active_risk_paced`：第 4 次净亏切 `DOWNSHIFT`、第 8 次净亏切 `PAUSE` 停手 3 期、冷却后先回 `DOWNSHIFT` 试探且不再立即重触发 `PAUSE`、跨自然月清零 `month_loss_rmb`；并验证 `guess_1d` 部分返还（花 6 返 2 净亏 4）计入连亏触发降档。
3. `test_arena_edge_cases_short_history_and_all_paused`：40 期短样本调用 `windows=(30, 100, 300)` 不报错且窗口长度自动裁剪；全期 `PAUSE`（`active_days == 0`）时安全返回 `hit_rate=0.0, loss_rate=0.0, roi=0.0, vs_random_p_value=1.0`。
4. `test_arena_fc3d_structural_strategies_reduce_theoretical_loss_and_boost_hit`：在真实 305 期 FC3D 上跑 `run_strategy_arena`，验证 `structural_min_loss` 理论亏损率 `<= 0.453`（低于 `model_zu6_s75` 的 `0.481`），`structural_high_hit` 理论命中率明显高于 `model_zu6_s75`（`>= 0.27` vs `0.06`），且 `active_risk_paced` 总投入与最大回撤均低于硬投 20 元基线。

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_strategy_arena -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'engine.backtest.arena'`)

- [ ] **Step 3: Implement `engine/prediction/strategies.py` and `engine/backtest/arena.py`**

按 Spec 4.5 实现 6 套策略与并行 Walk-Forward 回测：
- 预计算每期的 `s75` / `s90` 权重并缓存，避免重复扫描历史（目标 305 期 × 6 策略运行 < 1.5s）。
- `uniform_zu6_baseline` 用 `hashlib.sha256(f"{lottery}:{target_issue}".encode()).digest()` 确定性洗牌 `0..9` 取前 5 码组成 10 注组六。
- `PROMO_BOOST` 严守 `allow_martingale: false`：在 `budget_cap_rmb` 内选择加奖后精确 RTP 最高的单玩法并用互不重叠单注覆盖。
- `arena.py` 对每个窗口计算每策略的 `active_days`, `paused_days`, `downshift_days`, `hits`, `hit_rate`, `hit_rate_ci95`, `theoretical_hit_prob`, `profit_days`, `profit_rate`, `theoretical_profit_prob`, `total_cost_rmb`, `total_payout_rmb`, `net_rmb`, `roi`, `loss_rate`, `theoretical_loss_rate`, `max_drawdown_rmb`, `max_consecutive_miss`, `saved_loss_vs_baseline_rmb`, `vs_random_p_value`, `vs_random_p_holm` 及 6 策略 `equity_curve`。

- [ ] **Step 4: Run all Python tests to verify pass and runtime < 2s**

Run: `python -m unittest discover -s tests -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add engine/prediction/strategies.py engine/backtest/arena.py tests/test_strategy_arena.py
git commit -m "feat(backtest): add pluggable 6-strategy arena with active risk state machine"
```

---

### Task 5: Site Bundle Wiring (`build_site.py`) & Selfcheck Verification

**Files:**
- Modify: `engine/build_site.py`
- Modify: `tests/test_engine.py`（仅增量补充对新 `latest.json` 字段的断言，不删改既有断言）

**Interfaces:**
- Consumes: `build_portfolio_optimizer`, `compute_promo_thresholds`, `run_strategy_arena`, `check_budget_guard` (`action_plan`), `build_forecast_archive` (`promo_cfg`, `lottery_cfg`)
- Produces: `web/data/latest.json`（v0.8.0）顶层新增 `strategy_config`，每个彩种 bundle 新增 `portfolio_optimizer`, `promo_thresholds`, `strategy_arena`，并在 `locked_snapshot` 新快照写入 `structural_plays` 与 `action_plan`

- [ ] **Step 1: Add failing test assertion in `tests/test_strategy_arena.py` for end-to-end `build_site` schema**

验证 `build_site(tmp_root)` 输出的 `latest.json` 顶层含 `strategy_config`（含 `single_issue_budget_cap_rmb`, `active_risk`, `demo_promo_uplift`），且 `lotteries.fc3d` 与 `lotteries.pl3` 均含 `portfolio_optimizer`, `promo_thresholds`, `strategy_arena`, `budget_guard.action_plan`, `next_forecast.structural_plays`。

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_strategy_arena -v`
Expected: FAIL (`KeyError: 'strategy_config'`)

- [ ] **Step 3: Update `engine/build_site.py`**

- 版本号升至 `"0.8.0"`；
- 顶层输出 `strategy_config`（预算上限、月止损、连黑阈值、`active_risk`、`demo_promo_uplift`）；
- 给 `check_budget_guard` 传入 `active_risk_cfg=strategy_cfg.get("active_risk")`、`promo_active=bool(promo_cfg.get("enabled"))`；
- 给 `build_forecast_archive` 传入 `promo_cfg=promo_cfg, lottery_cfg=cfg`；
- 新锁盘快照 `strategies` 中追加 `structural_plays` 与 `action_plan`（老快照不改写，哈希链 100% 完整）；
- 导出 `portfolio_optimizer`, `promo_thresholds`, `strategy_arena`。

- [ ] **Step 4: Run full Python test suite + `engine.main` + `engine.selfcheck`**

Run: `python -m unittest discover -s tests -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add engine/build_site.py tests/test_strategy_arena.py
git commit -m "feat(site): wire exact optimizer, promo thresholds, and strategy arena into latest.json"
```

---

### Task 6: Frontend Exact Math Core (`candidates.js`, `sim.js`, `filter.js`, `constants.js`) + Node Tests

**Files:**
- Modify: `web/js/constants.js`
- Modify: `web/js/filter.js`
- Modify: `web/js/candidates.js`
- Modify: `web/js/sim.js`
- Modify: `tests/web/filter.test.mjs`
- Modify: `tests/web/stats_sim.test.mjs`

**Interfaces:**
- Consumes: `latest.json` 的 `strategy_config`, `rtp_table`, `play_templates`, `variance_profiles`, `portfolio_optimizer.coverage_tables`
- Produces:
  - `web/js/filter.js`: `computeFilter(f, weights, budgetCapRmb = BUDGET_CAP_RMB)`（组选模式 `exTractor` 不影响组选去重分值并给出 `tractorIgnoredInGroup: boolean`）
  - `web/js/candidates.js`:
    - `buildCandidates(bundle)`：整合 `play_templates`、`variance_profiles`、`rtp_table.plays`（含正确 `playType`）、`rtp_table.hezhi_sums`、`portfolio_optimizer.coverage_tables.hezhi_corridor_packs`、`guess_1d` 常用组合，均携带精确 `payoutPmf`、`maxDistinctBets`、`overlapMode`
    - `evaluate(c, budget, promo, allocMode = 'coverage', ctx = {})`：零独立近似；覆盖模式遵守 `maxDistinctBets`（超预算截断并标 `cappedByCoverage: true`）、查 `coverageTables`、非对称重叠回退单注倍投并标 `fallbackToMultiplier: true`；倍投模式放大奖金 `m` 倍且命中率不变；派奖按 `payoutPmf` 的 `tier` 精确叠加；返回 `spend, n, hitProb, profitProb, rtp, lossRate, expectedLoss, sigma, payoutPmf, p95Miss, modeNote`
    - `markPareto(evaluatedList)` & `rankCandidates(cands, { budget, promo, sortKey, allocMode, paretoOnly, ctx })`
  - `web/js/sim.js`:
    - `simulateBankroll({ bankroll, cost, p, prize, payoutPmf, periods, paths, seed, activeRisk })`：支持精确离散 `payoutPmf` 抽样与真实离散 `{ downshiftCost, downshiftPmf, downshiftMiss, pauseMiss, cooldownPeriods }` 主动风控状态机；导出 `compareActiveRisk(baseOpts, activeRisk)` 同种子双跑对照

- [ ] **Step 1: Write failing Node.js tests in `tests/web/stats_sim.test.mjs` and `tests/web/filter.test.mjs`**

在 `tests/web/stats_sim.test.mjs` 中新增断言：
1. 猜大小（`maxDistinctBets=2, overlapMode='disjoint', p=0.165, prize=6`）在 20 元覆盖模式下：`spend === 4`, `hitProb === 0.33`（绝不是 0.835！）, `cappedByCoverage === true`。
2. 猜三同（`maxDistinctBets=1, overlapMode='single_event', p=0.01, prize=104`）在 20 元下：命中率恒为 `0.01`，`sigma === 10 * sigma1`。
3. 猜 1D 多档 PMF（`2/12/230` 元）：单注精确 `sigma ≈ 7.53`（误差 < 0.02）；奇数预算 5 元在单注 2 元下花费 4 元；预算 1 元返回 `null`。
4. 一胆全拖（4 档 `tier` PMF）开派奖试算（`zhixuan:+100, zu3:+40, zu6:+20`）：精确 RTP = `(216*193 + 54*386 + 1140) / 110000`。
5. `markPareto` 正确筛选非支配解；`simulateBankroll` 支持离散 `payoutPmf` 且开启真实离散 `activeRisk` 后在相同种子下破产率/总花费不高于无风控硬扛。
在 `tests/web/filter.test.mjs` 中新增断言：`budgetCapRmb = 6` 时预算截断上限为 3 注 / 6 元；组选模式下开启 `exTractor` 不改变 `123` 组选分值且 `tractorIgnoredInGroup === true`。

- [ ] **Step 2: Run Node tests to verify they fail**

Run: `node --test tests/web/filter.test.mjs tests/web/stats_sim.test.mjs`
Expected: FAIL

- [ ] **Step 3: Implement `constants.js`, `filter.js`, `candidates.js`, and `sim.js`**

按上述精确接口重写核心数学模块，保留与 `render/workbench.js` / `render/optimizer.js` 的清晰导出。

- [ ] **Step 4: Run Node tests to verify pass**

Run: `node --test tests/web/filter.test.mjs tests/web/stats_sim.test.mjs`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add web/js/constants.js web/js/filter.js web/js/candidates.js web/js/sim.js tests/web/filter.test.mjs tests/web/stats_sim.test.mjs
git commit -m "fix(web): replace independent approximation with exact PMF evaluator and active-risk Monte Carlo"
```

---

### Task 7: Frontend UI, Strategy Arena Chart & Optimizer/Risk Views

**Files:**
- Modify: `web/index.html`
- Modify: `web/css/components.css`
- Modify: `web/js/state.js`
- Modify: `web/js/main.js`
- Modify: `web/js/chart.js`
- Modify: `web/js/render/header.js`
- Modify: `web/js/render/forecast.js`
- Modify: `web/js/render/archive.js`
- Modify: `web/js/render/backtest.js`
- Modify: `web/js/render/workbench.js`
- Modify: `web/js/render/optimizer.js`

**Interfaces:**
- Consumes: Task 5 `latest.json` 新字段 + Task 6 `candidates.js` / `sim.js` / `filter.js` 新接口
- Produces: 完整 6 标签页交互升级（Tab 1 主动风控计划 + 结构性优势方案卡；Tab 3 6 策略 Arena 并行回测表 + SVG 多策略曲线 + 窗口切换；Tab 4 动态预算锁 + 组选提示；Tab 6 覆盖/倍投切换 + 帕累托筛选 + 派奖回本门槛表 + 主动风控蒙特卡洛双线对照）

- [ ] **Step 1: Update `web/index.html`, `web/css/components.css`, `web/js/state.js`, `web/js/main.js`**

- `state.js` 新增 `arenaWindow: '100'` 和配置读取辅助 `strategyConfig()`；
- `index.html` 在 Tab 1 增加 `#structural-plays-card`，Tab 3 增加 `#arena-card`（含 30 / 100 / 全量 窗口按钮、`#arena-chart-legend`、`#arena-chart-svg`、`#arena-tbody`），Tab 6 增加 `#opt-alloc`（分号覆盖/同号倍投）、`#opt-pareto-only`、派奖回本门槛表 `#promo-threshold-tbody`、主动风控模拟开关 `#sim-active-risk` 及对照结果 `#sim-compare-note`；
- `main.js` 绑定 `[data-arena-window]` 切换和新增表单事件。

- [ ] **Step 2: Update `web/js/chart.js` and `web/js/render/*.js`**

- `chart.js`：新增 `renderArenaChart(arenaWin)` 绘制 6 策略累计净盈亏 SVG 对比图，升级 `renderFanChart` 支持叠加第二条「开启主动风控中位数」绿色实线；
- `render/header.js`：风控条展示 `budget_guard.action_plan` 的模式徽章（`NORMAL`/`DOWNSHIFT`/`PAUSE`/`PROMO_BOOST`）与执行建议；
- `render/forecast.js`：渲染 `structural_plays` 高亮卡片（展示精确 RTP、亏损率对比、命中率与单期盈利概率）；
- `render/archive.js`：兼容展示新快照里的 `structural_plays` 结算标签（老快照自动忽略）；
- `render/backtest.js`：新增 `renderStrategyArena()` 渲染 6 策略回测对比表（含出手/休战期数、命中率/盈利概率、实际亏损率 vs 理论亏损率、最大回撤、相对默认策略少亏金额、Holm `p` 值）与 Arena 图；
- `render/workbench.js`：从 `strategyConfig()` 读取 `single_issue_budget_cap_rmb` 和 `demo_promo_uplift`，用精确 `tier` PMF 渲染派奖试算模板表，组选模式下给出 `exTractor` 仅限直选提示；
- `render/optimizer.js`：接入新版精确 `candidates.js` 与 `sim.js`，渲染覆盖/倍投切换、帕累托标签、派奖回本门槛表与主动风控蒙特卡洛双曲线对照。

- [ ] **Step 3: Run syntax check & Node tests**

Run: `node --test tests/web/filter.test.mjs tests/web/stats_sim.test.mjs`
Expected: PASS

- [ ] **Step 4: Commit**

```bash
git add web/
git commit -m "feat(ui): add strategy arena, structural plays, promo thresholds, and active-risk fan chart"
```

---

### Task 8: Docs Sync, Live Pipeline Run & Final Verification

**Files:**
- Modify: `README.md`
- Modify: `docs/UI_DESIGN.md`

- [ ] **Step 1: Update `README.md` and `docs/UI_DESIGN.md`**

同步记录 v0.8 新增的精确 PMF 优化器、结构性优势玩法、主动风控状态机、6 策略 Arena 与测试命令。

- [ ] **Step 2: Run full end-to-end verification suite**

Run:
1. `python -m unittest discover -s tests -v`
2. `node --test tests/web/filter.test.mjs tests/web/stats_sim.test.mjs`
3. `python -m engine.main --lottery all`
4. `python -m engine.selfcheck --fail-on-critical`
5. 检查 `git status`（确认未误改 `data/*/snapshots/2026330..2026335.json` 且不提交生成的 `web/data/latest.json`）

Expected: 所有测试与 `selfcheck` 全部 GREEN，并抽查实测 `latest.json` 中 `strategy_arena` 与 `portfolio_optimizer` 数值合理性。

- [ ] **Step 3: Commit docs and verify clean working tree**

```bash
git add README.md docs/UI_DESIGN.md
git commit -m "docs: document v0.8 exact portfolio optimizer and 6-strategy arena"
```
