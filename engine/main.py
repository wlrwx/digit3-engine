import argparse
from pathlib import Path

from engine.build_site import build_site
from engine.review.ledger import settle_locked_snapshots, settle_shadow_strategies
from engine.sources.draw_loader import load_draws


def main() -> None:
    parser = argparse.ArgumentParser(description="Digit3 Engine 主运行入口")
    parser.add_argument("--lottery", choices=["pl3", "fc3d", "all"], default="all")
    parser.add_argument("--settle-recent", type=int, default=30)
    args = parser.parse_args()

    root_dir = Path(__file__).resolve().parent.parent
    targets = ["pl3", "fc3d"] if args.lottery == "all" else [args.lottery]

    for lot in targets:
        draws = load_draws(root_dir, lot)
        locked_res = settle_locked_snapshots(root_dir, lot, draws)
        shadow_res = settle_shadow_strategies(root_dir, lot, draws, recent_n=args.settle_recent)
        print(
            f"[{lot}] 已加载 {len(draws)} 期历史开奖；"
            f"真实锁盘核验 {locked_res['verified_snapshots']} 期（新增结算 {locked_res['settled_locked']} 条），"
            f"基线影子账本新增 {shadow_res['settled_new']} 条。"
        )

    out_path = build_site(root_dir)
    print(f"静态报告数据已生成: {out_path}")


if __name__ == "__main__":
    main()
