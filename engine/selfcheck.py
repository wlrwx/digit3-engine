import argparse
import json
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from engine.backtest.statistics import run_randomness_baseline
from engine.integrity.lock_chain import (
    LOCK_DEADLINE_BEIJING,
    count_legacy_snapshots,
    lock_before_draw,
    verify_chain,
    verify_snapshot_integrity,
)
from engine.review.ledger import load_ledger
from engine.sources.draw_loader import is_official_source, load_draws, load_lottery_configs
from engine.sources.fetcher import MIRROR_DUAL_TAG
from engine.strategy.budget_guard import load_strategy_config
from engine.strategy.prizes import promo_uplift_for_draw

BEIJING_TZ = timezone(timedelta(hours=8))

# 数据新鲜度默认阈值（开奖日）：连续超过 3 个应开奖日未更新即告警（法定休市日不计入）
DEFAULT_MAX_STALE_DAYS = 3

# 单源降级来源标识：允许存在，但必须显式告警
SINGLE_SOURCE_MARKERS = ("_single", "fallback")


def is_single_source(source_type: str) -> bool:
    """只有一个来源。双镜像互核虽带降级标记（供官网恢复后升级），但不属于单源。"""
    return source_type != MIRROR_DUAL_TAG and any(m in source_type for m in SINGLE_SOURCE_MARKERS)


def _parse_draw_date(raw: str) -> Optional[date]:
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except (ValueError, TypeError):
        return None


def _parse_holiday_ranges(holiday_windows: Optional[List[dict]]) -> List[Tuple[date, date]]:
    ranges: List[Tuple[date, date]] = []
    for item in holiday_windows or []:
        s = _parse_draw_date(item.get("start", ""))
        e = _parse_draw_date(item.get("end", ""))
        if s is not None and e is not None and s <= e:
            ranges.append((s, e))
    return ranges


def _count_missed_open_days(
    last_date: date,
    ref: date,
    holiday_ranges: List[Tuple[date, date]],
) -> Tuple[int, int]:
    """统计 (last_date, ref] 区间内的应开奖日数与跳过休市日数。"""
    if not holiday_ranges:
        return (ref - last_date).days, 0
    open_days = 0
    holiday_days = 0
    cursor = last_date + timedelta(days=1)
    while cursor <= ref:
        if any(start <= cursor <= end for start, end in holiday_ranges):
            holiday_days += 1
        else:
            open_days += 1
        cursor += timedelta(days=1)
    return open_days, holiday_days


def check_data_freshness(
    draws,
    today: Optional[date] = None,
    max_stale_days: int = DEFAULT_MAX_STALE_DAYS,
    holiday_windows: Optional[List[dict]] = None,
) -> Tuple[bool, int, str]:
    """返回 (是否新鲜, 距今应开奖日数, 说明)。自动跳过法定休市期，避免春节连报误告警。"""
    if not draws:
        return False, -1, "无开奖数据"
    last_date = _parse_draw_date(draws[-1].draw_date)
    if last_date is None:
        return False, -1, f"最新一期 {draws[-1].issue} 的开奖日期无法解析: {draws[-1].draw_date!r}"
    ref = today or datetime.now(BEIJING_TZ).date()
    cal_days = (ref - last_date).days
    if cal_days < 0:
        return False, cal_days, f"最新一期 {draws[-1].issue} 开奖日期 {last_date} 晚于今天 {ref}，数据异常"

    holiday_ranges = _parse_holiday_ranges(holiday_windows)
    open_days, skipped_holidays = _count_missed_open_days(last_date, ref, holiday_ranges)
    fresh = open_days <= max_stale_days
    holiday_note = f"（已自动跳过 {skipped_holidays} 天法定休市）" if skipped_holidays else ""
    msg = (
        f"最新一期 {draws[-1].issue}（{last_date}）距今 {open_days} 个开奖日"
        f"{holiday_note}（阈值 {max_stale_days} 天）"
    )
    return fresh, open_days, msg


def summarize_source_types(draws) -> Dict[str, int]:
    return dict(Counter((r.source_type or "unknown").strip() for r in draws))


def run_selfcheck(
    root_dir: Path,
    max_stale_days: int = DEFAULT_MAX_STALE_DAYS,
    today: Optional[date] = None,
    fail_on_stale: bool = False,
) -> bool:
    ok = True
    cfgs = load_lottery_configs(root_dir)
    strat = load_strategy_config(root_dir)
    holiday_windows = strat.get("official_holiday_windows", [])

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
        degraded = {k: c for k, c in src_counts.items() if is_single_source(k)}
        if degraded:
            print(f"[WARN] [{lot}] 存在单源降级数据（未经双源交叉核验）: {degraded}")
        mirrored = src_counts.get(MIRROR_DUAL_TAG, 0)
        if mirrored:
            print(f"[INFO] [{lot}] {mirrored} 期由两个第三方镜像互核一致，尚无官网确认。")

        # 数据新鲜度：自动跳过法定休市期；非休市期超时则告警，--fail-on-stale 时阻断
        fresh, _, msg = check_data_freshness(
            draws,
            today=today,
            max_stale_days=max_stale_days,
            holiday_windows=holiday_windows,
        )
        if not fresh:
            tag = "FAIL" if fail_on_stale else "WARN"
            print(f"[{tag}] [{lot}] 数据陈旧：{msg}。请检查 scripts.sync_draws 是否被上游拦截。")
            if fail_on_stale:
                ok = False
        else:
            print(f"[OK] [{lot}] 数据新鲜度：{msg}")

        # 派奖期：is_promo 的开奖期必须能查到加奖金额，否则账本与回测按基础奖金结算，会系统性低估
        promo_draws = [r for r in draws if r.is_promo]
        if promo_draws:
            promo_cfg = strat.get("bonus_promo")
            unpriced = [
                r.issue for r in promo_draws
                if not any(promo_uplift_for_draw(promo_cfg, r.issue, True).values())
            ]
            if unpriced:
                print(
                    f"[WARN] [{lot}] {len(unpriced)} 个派奖期（is_promo）未配置加奖金额，"
                    f"账本与回测按基础奖金结算会低估收益: {unpriced[:5]}"
                    "。请在 config/strategy.json 的 bonus_promo 填写 uplift_rmb 或 by_issue。"
                )
            else:
                print(f"[OK] [{lot}] {len(promo_draws)} 个派奖期均已配置加奖金额。")

        # 随机性基线探针：Holm 校正后出现极端偏离（<0.001）时发出 WARN，排查抓取错位或脏数据
        rb = run_randomness_baseline([r.digits for r in draws])
        if rb["anomaly_flag"]:
            print(
                f"[WARN] [{lot}] 随机性基线异常：{rb['min_holm_test']} "
                f"(Holm p={rb['min_holm_p']})，请核查是否存在抓取错位或重复脏数据。"
            )
        else:
            print(
                f"[OK] [{lot}] 随机性基线正常（{rb['valid_tests_count']} 项检验，"
                f"最小 Holm p={rb['min_holm_p']}）。"
            )

        if lot == "pl3" and cfgs[lot]["max_multiplier"] != 99:
            print("[CRITICAL] 排列3 倍投上限配置异常。")
            ok = False
        if lot == "fc3d" and cfgs[lot]["max_multiplier"] != 50:
            print("[CRITICAL] 福彩3D 倍投上限配置异常。")
            ok = False

        snap_dir = root_dir / "data" / lot / "snapshots"
        if snap_dir.exists():
            loaded_snaps: List[dict] = []
            for p in sorted(snap_dir.glob("*.json")):
                with p.open("r", encoding="utf-8") as f:
                    snap = json.load(f)
                loaded_snaps.append(snap)
                if not verify_snapshot_integrity(snap):
                    print(f"[CRITICAL] [{lot}] 锁盘快照哈希校验失败: {p.name}")
                    ok = False

            # 哈希链：改写/删除中间快照、v2 之后出现 legacy 快照（降级）
            for problem in verify_chain(loaded_snaps):
                print(f"[CRITICAL] [{lot}] 锁盘哈希链异常：{problem}")
                ok = False

            # 锁盘必须早于开奖：只对已开奖的期号核验（哈希只保护 v2 的时间戳）
            draw_date_by_issue = {r.issue: r.draw_date for r in draws}
            for snap in loaded_snaps:
                issue = str(snap.get("target_issue"))
                draw_date = draw_date_by_issue.get(issue)
                if draw_date is not None and not lock_before_draw(snap, draw_date):
                    print(
                        f"[CRITICAL] [{lot}] 期号 {issue} 的锁盘时间 {snap.get('locked_at_utc')} "
                        f"不早于开奖日 {draw_date} {LOCK_DEADLINE_BEIJING.strftime('%H:%M')}（北京时间），"
                        "不能作为开奖前锁盘的证据。"
                    )
                    ok = False

            legacy_n = count_legacy_snapshots(loaded_snaps)
            if legacy_n:
                print(
                    f"[WARN] [{lot}] {legacy_n} 个 v1 快照的锁盘时间未受哈希保护且不在哈希链内"
                    "（历史遗留，新快照均为 v2）。"
                )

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
        print("[OK] Digit3 Engine 自检全部通过（隔离性 / 预算锁 / 账本口径 / 锁盘哈希完整 / 来源与休市新鲜度核验）。")
    return ok


def main() -> None:
    parser = argparse.ArgumentParser(description="Digit3 Engine 完整性与风控自检")
    parser.add_argument("--fail-on-critical", action="store_true")
    parser.add_argument(
        "--fail-on-stale",
        action="store_true",
        help="数据陈旧（非休市期超过阈值开奖日）时以非零码退出，用于每日流水线告警",
    )
    parser.add_argument(
        "--max-stale-days",
        type=int,
        default=DEFAULT_MAX_STALE_DAYS,
        help=f"数据新鲜度阈值（应开奖日数），默认 {DEFAULT_MAX_STALE_DAYS}",
    )
    args = parser.parse_args()

    root_dir = Path(__file__).resolve().parent.parent
    passed = run_selfcheck(
        root_dir,
        max_stale_days=args.max_stale_days,
        fail_on_stale=args.fail_on_stale,
    )
    if (args.fail_on_critical or args.fail_on_stale) and not passed:
        sys.exit(1)


if __name__ == "__main__":
    main()
