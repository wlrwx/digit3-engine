"""历史补采（backfill）与每日增量同步（daily）调度入口。

默认执行双源交叉核验（官方主源 + 500.com 辅源）；如在特定网络环境下辅源不可达，
可显式传入 --allow-single-source 降级为单源模式，但会在 source_type 中如实标注。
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
    for page in range(1, pages + 1):
        if lottery == "pl3":
            primary_all.extend(fetch_official_pl3_page(page_size=page_size, page_no=page))
        else:
            primary_all.extend(fetch_official_fc3d_page(page_size=page_size, page_no=page))

    secondary_all: List[RawDrawCandidate] = []
    try:
        secondary_all = fetch_secondary_500(lottery, limit=pages * page_size + 10)
    except Exception as exc:
        if not allow_single_source:
            print(f"[{lottery}] 交叉核验辅源抓取失败，已拦截入库: {exc}")
            return False
        print(f"[{lottery}] 警告：交叉核验辅源不可达 ({exc})，按 --allow-single-source 降级单源校验。")

    require_secondary = not allow_single_source or len(secondary_all) > 0
    verified, rejects = cross_verify_batch(
        primary_all,
        secondary_all if secondary_all else None,
        require_secondary=require_secondary,
    )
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
