"""历史补采（backfill）与每日增量同步（daily）调度入口。

默认执行双源交叉核验（官方主源 + 500.com 辅源）；如在海外 CI 环境任一源被 WAF/地域拦截，
传入 --allow-single-source 可自动降级使用可达源，并在 source_type 中如实标注来源。
"""

import argparse
import sys
from pathlib import Path
from typing import List

from engine.sources.fetcher import (
    RawDrawCandidate,
    append_verified_draws,
    cross_verify_batch,
    fetch_official_fc3d_page,
    fetch_official_pl3_page,
    fetch_secondary_500,
)


def sync_one_lottery(
    root_dir: Path,
    lottery: str,
    pages: int,
    allow_single_source: bool,
    replace_demo: bool,
) -> bool:
    page_size = 30
    primary_all: List[RawDrawCandidate] = []
    primary_err = None
    try:
        for page in range(1, pages + 1):
            if lottery == "pl3":
                primary_all.extend(fetch_official_pl3_page(page_size=page_size, page_no=page))
            else:
                primary_all.extend(fetch_official_fc3d_page(page_size=page_size, page_no=page))
    except Exception as exc:
        primary_err = exc
        print(f"[{lottery}] 官方主源抓取失败: {exc}")

    secondary_all: List[RawDrawCandidate] = []
    secondary_err = None
    try:
        secondary_all = fetch_secondary_500(lottery, limit=pages * page_size + 10)
    except Exception as exc:
        secondary_err = exc
        print(f"[{lottery}] 交叉核验辅源(500.com)抓取失败: {exc}")

    if primary_all and secondary_all:
        verified, rejects = cross_verify_batch(primary_all, secondary_all, require_secondary=True)
    elif allow_single_source and primary_all:
        print(f"[{lottery}] 辅源不可达，按 --allow-single-source 使用官方主源入库。")
        verified, rejects = cross_verify_batch(primary_all, None, require_secondary=False)
    elif allow_single_source and secondary_all:
        print(f"[{lottery}] 官方主源在当前节点不可达，按 --allow-single-source 降级使用 500 辅源。")
        fallback_rows = [
            RawDrawCandidate(
                lottery=c.lottery,
                issue=c.issue,
                draw_date=c.draw_date,
                d1=c.d1,
                d2=c.d2,
                d3=c.d3,
                trial_d1=c.trial_d1,
                trial_d2=c.trial_d2,
                trial_d3=c.trial_d3,
                sales_rmb=c.sales_rmb,
                is_promo=c.is_promo,
                limit_note=c.limit_note,
                source_name="official_500_fallback",
            )
            for c in secondary_all
        ]
        verified, rejects = cross_verify_batch(fallback_rows, None, require_secondary=False)
    else:
        print(
            f"[{lottery}] 双源均不可用或未开启单源降级，已拦截入库 "
            f"(primary_err={primary_err}, secondary_err={secondary_err})。"
        )
        return False

    if rejects:
        print(f"[{lottery}] 交叉核验拦截 {len(rejects)} 期（示例：{rejects[:3]}）")

    res = append_verified_draws(root_dir, lottery, verified, replace_demo=replace_demo)
    print(
        f"[{lottery}] 同步完成：拉取主源 {len(primary_all)} 期 / 辅源 {len(secondary_all)} 期，"
        f"核验通过 {len(verified)} 期，新增入库 {res['appended']} 期，"
        f"跳过已存在 {res['skipped_existing']} 期，清理演示行 {res['removed_demo']} 期。"
    )
    return len(verified) > 0


def main() -> None:
    parser = argparse.ArgumentParser(description="同步排列3/福彩3D开奖快照")
    parser.add_argument("--lottery", choices=["pl3", "fc3d", "all"], default="all")
    parser.add_argument("--mode", choices=["daily", "backfill"], default="daily")
    parser.add_argument("--pages", type=int, default=1)
    parser.add_argument("--allow-single-source", action="store_true")
    parser.add_argument("--replace-demo", action="store_true")
    parser.add_argument("--fail-on-error", action="store_true")
    args = parser.parse_args()

    root_dir = Path(__file__).resolve().parent.parent
    targets = ["pl3", "fc3d"] if args.lottery == "all" else [args.lottery]
    pages = max(1, args.pages if args.mode == "daily" else max(args.pages, 10))

    all_ok = True
    for lot in targets:
        try:
            ok = sync_one_lottery(
                root_dir=root_dir,
                lottery=lot,
                pages=pages,
                allow_single_source=args.allow_single_source,
                replace_demo=args.replace_demo,
            )
            all_ok = all_ok and ok
        except Exception as exc:
            print(f"[{lot}] 同步异常: {exc}")
            all_ok = False

    if args.fail_on_error and not all_ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
