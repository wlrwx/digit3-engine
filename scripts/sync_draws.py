"""历史补采（backfill）与每日增量同步（daily）调度入口。"""

import argparse
from pathlib import Path

from engine.sources.fetcher import append_verified_draws, cross_verify_candidates, fetch_official_pl3_page


def main() -> None:
    parser = argparse.ArgumentParser(description="同步排列3/福彩3D开奖快照")
    parser.add_argument("--lottery", choices=["pl3", "fc3d"], required=True)
    parser.add_argument("--mode", choices=["daily", "backfill"], default="daily")
    parser.add_argument("--pages", type=int, default=1)
    args = parser.parse_args()

    root_dir = Path(__file__).resolve().parent.parent

    if args.lottery == "pl3":
        all_verified = []
        for page in range(1, args.pages + 1):
            candidates = fetch_official_pl3_page(page_size=30, page_no=page)
            for c in candidates:
                ok, _ = cross_verify_candidates(c, None, require_secondary=False)
                if ok:
                    all_verified.append(c)
        res = append_verified_draws(root_dir, "pl3", all_verified)
        print(f"[pl3][{args.mode}] 追加 {res['appended']} 期，跳过已存在 {res['skipped_existing']} 期。")
    else:
        print("[fc3d] 请接入福彩官方与交叉核验源适配器后执行同步。")


if __name__ == "__main__":
    main()
