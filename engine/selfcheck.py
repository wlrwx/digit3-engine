import argparse
import json
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from engine.integrity.lock_chain import verify_snapshot_integrity
from engine.review.ledger import load_ledger
from engine.sources.draw_loader import is_official_source, load_draws, load_lottery_configs
from engine.strategy.budget_guard import load_strategy_config

BEIJING_TZ = timezone(timedelta(hours=8))

# 数据新鲜度默认阈值（天）：连续两次日更失败即告警
DEFAULT_MAX_STALE_DAYS = 3

# 单源降级来源标识：允许存在，但必须显式告警
SINGLE_SOURCE_MARKERS = ("_single", "fallback")


def _parse_draw_date(raw: str) -> Optional[date]:
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except (ValueError, TypeError):
        return None


def check_data_freshness(
    draws,
    today: Optional[date] = None,
    max_stale_days: int = DEFAULT_MAX_STALE_DAYS,
) -> Tuple[bool, int, str]:
    """返回 (是否新鲜, 距今天数, 说明)。仅告警不阻断，除非显式 --fail-on-stale。"""
    if not draws:
        return False, -1, "无开奖数据"
    last_date = _parse_draw_date(draws[-1].draw_date)
    if last_date is None:
        return False, -1, f"最新一期 {draws[-1].issue} 的开奖日期无法解析: {draws[-1].draw_date!r}"
    ref = today or datetime.now(BEIJING_TZ).date()
    days = (ref - last_date).days
    if days < 0:
        return False, days, f"最新一期 {draws[-1].issue} 开奖日期 {last_date} 晚于今天 {ref}，数据异常"
    fresh = days <= max_stale_days
    msg = f"最新一期 {draws[-1].issue}（{last_date}）距今 {days} 天（阈值 {max_stale_days} 天）"
    return fresh, days, msg


def summarize_source_types(draws) -> Dict[str, int]:
    return dict(Counter((r.source_type or "unknown").strip() for r in draws))


def run_selfcheck(
    root_dir: Path,
    max_stale_days: int = DEFAULT_MAX_STALE_DAYS,
    today: Optional[date] = None,
) -> bool:
    ok = True
    stale_lots: List[str] = []
    cfgs = load_lottery_configs(root_dir)
    strat = load_strategy_config(root_dir)

    if strat.get("allow_martingale", True):
        print("[CRITICAL] allow_martingale 必须为 false，严禁启用倍投放大。")
        ok = False

    for lot in ("pl3", "fc3d"):
        try:
            draws = load_draws(root_dir, lot)
        except (FileNotFoundError, ValueError) as exc:
            print(f"[CRITICAL] [{lot}] 开奖快照不可用: {exc}")
            ok = False
            continue
        if not draws:
            print(f"[CRITICAL] [{lot}] 开奖快照为空。")
            ok = False
            continue
        issues = [r.issue for r in draws]
        if issues != sorted(issues):
            print(f"[CRITICAL] [{lot}] 开奖期号未按升序严格排列。")
            ok = False

        # 开奖日期必须随期号单调不减（防止补采乱序写入）
        dates = [_parse_draw_date(r.draw_date) for r in draws]
        if any(d is None for d in dates):
            print(f"[CRITICAL] [{lot}] 存在无法解析的开奖日期。")
            ok = False
        else:
            if any(dates[i] > dates[i + 1] for i in range(len(dates) - 1)):
                print(f"[CRITICAL] [{lot}] 开奖日期未随期号单调递增。")
                ok = False

        # 数据来源核验：演示数据绝不允许混入；单源降级必须显式告警
        src_counts = summarize_source_types(draws)
        demo_rows = sum(c for k, c in src_counts.items() if not is_official_source(k))
        if demo_rows:
            print(f"[CRITICAL] [{lot}] 检测到 {demo_rows} 行非官方来源数据（演示快照），禁止参与结算与展示。")
            ok = False
        degraded = {
            k: c for k, c in src_counts.items()
            if any(m in k for m in SINGLE_SOURCE_MARKERS)
        }
        if degraded:
            print(f"[WARN] [{lot}] 存在单源降级数据（未经双源交叉核验）: {degraded}")

        # 数据新鲜度：同步失败时站点会静默冻结，这里必须显式告警
        fresh, days, msg = check_data_freshness(draws, today=today, max_stale_days=max_stale_days)
        if not fresh:
            stale_lots.append(lot)
            print(f"[WARN] [{lot}] 数据陈旧：{msg}。请检查 scripts.sync_draws 是否被上游拦截。")
        else:
            print(f"[OK] [{lot}] 数据新鲜度：{msg}")

        if lot == "pl3" and cfgs[lot]["max_multiplier"] != 99:
            print("[CRITICAL] 排列3 倍投上限配置异常。")
            ok = False
        if lot == "fc3d" and cfgs[lot]["max_multiplier"] != 50:
            print("[CRITICAL] 福彩3D 倍投上限配置异常。")
            ok = False

        snap_dir = root_dir / "data" / lot / "snapshots"
        if snap_dir.exists():
            for p in sorted(snap_dir.glob("*.json")):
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
            if row.get("source_mode") == "replay_snapshot_tampered":
                print(
                    f"[CRITICAL] [{lot}] 账本存在因锁盘快照被篡改而降级的记录: "
                    f"{row.get('issue')} {row.get('play_id')}，审计链已受损，请排查快照文件。"
                )
                ok = False
                break

    if ok:
        print("[OK] Digit3 Engine 自检全部通过（隔离性 / 预算锁 / 账本口径 / 锁盘哈希完整 / 来源核验）。")
    return ok


def main() -> None:
    parser = argparse.ArgumentParser(description="Digit3 Engine 完整性与风控自检")
    parser.add_argument("--fail-on-critical", action="store_true")
    parser.add_argument(
        "--fail-on-stale",
        action="store_true",
        help="数据陈旧（超过阈值天数）时以非零码退出，用于每日流水线告警",
    )
    parser.add_argument(
        "--max-stale-days",
        type=int,
        default=DEFAULT_MAX_STALE_DAYS,
        help=f"数据新鲜度阈值（天），默认 {DEFAULT_MAX_STALE_DAYS}",
    )
    args = parser.parse_args()

    root_dir = Path(__file__).resolve().parent.parent
    passed = run_selfcheck(root_dir, max_stale_days=args.max_stale_days)
    if args.fail_on_stale:
        for lot in ("pl3", "fc3d"):
            try:
                draws = load_draws(root_dir, lot)
            except Exception:
                continue
            fresh, _, msg = check_data_freshness(draws, max_stale_days=args.max_stale_days)
            if not fresh:
                print(f"[FAIL] [{lot}] 数据陈旧：{msg}")
                passed = False
    if args.fail_on_critical and not passed:
        sys.exit(1)
    if args.fail_on_stale and not passed:
        sys.exit(1)


if __name__ == "__main__":
    main()
