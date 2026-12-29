"""历史补采（backfill）与每日增量同步（daily）调度入口。

默认执行双源交叉核验（官方主源 + 500.com 辅源）。如在海外 CI 环境任一源被 WAF/地域拦截，
自动补位第三镜像（17500 乐彩网文本）与可达源互核：
- 官方 + 17500 一致 → official_verified；
- 500.com + 17500 一致 → official_mirror_dual_fallback_single（双镜像互核、无官方锚点，
  保留 fallback/_single 标记继续告警；官方恢复并复核后可升级为 official_verified）；
- 以上均不可达且传 --allow-single-source 时，降级单源并在 source_type 中如实标注。
"""

import argparse
import sys
from pathlib import Path
from typing import List, Tuple

from engine.sources.fetcher import (
    MIRROR_DUAL_TAG,
    RawDrawCandidate,
    append_verified_draws,
    cross_verify_batch,
    fetch_17500_mirror,
    fetch_official_fc3d_page,
    fetch_official_pl3_page,
    fetch_secondary_500,
)


def _pair_verify(
    primary_list: List[RawDrawCandidate],
    secondary_list: List[RawDrawCandidate],
    verified_tag: str,
    allow_single_unpaired: bool,
) -> Tuple[List[RawDrawCandidate], List[str]]:
    """能配上期号的做双源交叉核验；配不上对的期号按主源单源如实标注（或拒入）。

    镜像源偶尔缺当日一期时，不应把整批开奖拦死——数据停更是比降级更糟的失败模式。
    """
    sec_issues = {c.issue for c in secondary_list}
    paired = [c for c in primary_list if c.issue in sec_issues]
    alone = [c for c in primary_list if c.issue not in sec_issues]
    verified, rejects = cross_verify_batch(
        paired, secondary_list, require_secondary=True, verified_tag=verified_tag
    )
    if alone:
        v2, r2 = cross_verify_batch(alone, None, require_secondary=not allow_single_unpaired)
        verified.extend(v2)
        rejects.extend(r2)
    return verified, rejects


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

    mirror_all: List[RawDrawCandidate] = []
    mirror_err = None
    if bool(primary_all) != bool(secondary_all) or not (primary_all or secondary_all):
        # 恰好一方不可达时镜像补位最有价值；全不可达时探测一次成本也低
        try:
            mirror_all = fetch_17500_mirror(lottery, limit=pages * page_size + 10)
        except Exception as exc:
            mirror_err = exc
            print(f"[{lottery}] 镜像源(17500)抓取失败: {exc}")

    if primary_all and secondary_all:
        verified, rejects = cross_verify_batch(primary_all, secondary_all, require_secondary=True)
    else:
        degraded_rows: List[RawDrawCandidate] = []
        degraded_label = ""
        degraded_is_official = False
        if primary_all:
            degraded_rows, degraded_label = primary_all, "官方主源"
            degraded_is_official = True
        elif secondary_all:
            degraded_rows = [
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
            degraded_label = "500.com 辅源"

        if degraded_rows and mirror_all:
            dual_tag = "official_verified" if degraded_is_official else MIRROR_DUAL_TAG
            print(
                f"[{lottery}] 官方主源与 500.com 仅一方在当前节点可达，"
                f"改用 {degraded_label} + 17500 镜像交叉核验（一致标注 {dual_tag}）。"
            )
            verified, rejects = _pair_verify(degraded_rows, mirror_all, dual_tag, allow_single_source)
        elif degraded_rows and allow_single_source:
            print(
                f"[{lottery}] 交叉核验源均不可达（mirror_err={mirror_err}），"
                f"按 --allow-single-source 使用 {degraded_label} 单源入库。"
            )
            verified, rejects = cross_verify_batch(degraded_rows, None, require_secondary=False)
        else:
            print(
                f"[{lottery}] 核验源不足且未开启单源降级，已拦截入库 "
                f"(primary_err={primary_err}, secondary_err={secondary_err}, mirror_err={mirror_err})。"
            )
            return False

    if rejects:
        print(f"[{lottery}] 交叉核验拦截 {len(rejects)} 期（示例：{rejects[:3]}）")

    res = append_verified_draws(root_dir, lottery, verified, replace_demo=replace_demo)
    print(
        f"[{lottery}] 同步完成：拉取主源 {len(primary_all)} 期 / 辅源 {len(secondary_all)} 期 / "
        f"镜像 {len(mirror_all)} 期，核验通过 {len(verified)} 期，新增入库 {res['appended']} 期，"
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
