import argparse
import json
import sys
from pathlib import Path

from engine.integrity.lock_chain import verify_snapshot_integrity
from engine.review.ledger import load_ledger
from engine.sources.draw_loader import load_draws, load_lottery_configs
from engine.strategy.budget_guard import load_strategy_config


def run_selfcheck(root_dir: Path) -> bool:
    ok = True
    cfgs = load_lottery_configs(root_dir)
    strat = load_strategy_config(root_dir)

    if strat.get("allow_martingale", True):
        print("[CRITICAL] allow_martingale 必须为 false，严禁启用倍投放大。")
        ok = False

    for lot in ("pl3", "fc3d"):
        draws = load_draws(root_dir, lot)
        if not draws:
            print(f"[CRITICAL] [{lot}] 开奖快照为空。")
            ok = False
            continue
        issues = [r.issue for r in draws]
        if issues != sorted(issues):
            print(f"[CRITICAL] [{lot}] 开奖期号未按升序严格排列。")
            ok = False

        if lot == "pl3" and cfgs[lot]["max_multiplier"] != 99:
            print("[CRITICAL] 排列3 倍投上限配置异常。")
            ok = False
        if lot == "fc3d" and cfgs[lot]["max_multiplier"] != 50:
            print("[CRITICAL] 福彩3D 倍投上限配置异常。")
            ok = False

        snap_dir = root_dir / "data" / lot / "snapshots"
        if snap_dir.exists():
            for p in snap_dir.glob("*.json"):
                with p.open("r", encoding="utf-8") as f:
                    snap = json.load(f)
                if not verify_snapshot_integrity(snap):
                    print(f"[CRITICAL] [{lot}] 锁盘快照哈希校验失败: {p.name}")
                    ok = False

        ledger_rows = load_ledger(root_dir, lot)
        for row in ledger_rows:
            if str(row.get("strategy_id", "")).startswith("shadow_"):
                print(f"[CRITICAL] [{lot}] 检测到旧版固定假策略账本行 {row.get('strategy_id')}，请重建账本。")
                ok = False
                break
            if int(row.get("cost_rmb", 0) or 0) > int(strat.get("single_issue_budget_cap_rmb", 20)):
                print(f"[CRITICAL] [{lot}] 账本存在超预算单期投注: {row.get('issue')} {row.get('play_id')} {row.get('cost_rmb')}元。")
                ok = False
                break

    if ok:
        print("[OK] Digit3 Engine 自检全部通过（隔离性 / 预算锁 / 账本口径 / 锁盘哈希完整）。")
    return ok


def main() -> None:
    parser = argparse.ArgumentParser(description="Digit3 Engine 完整性与风控自检")
    parser.add_argument("--fail-on-critical", action="store_true")
    args = parser.parse_args()

    root_dir = Path(__file__).resolve().parent.parent
    passed = run_selfcheck(root_dir)
    if args.fail_on_critical and not passed:
        sys.exit(1)


if __name__ == "__main__":
    main()
