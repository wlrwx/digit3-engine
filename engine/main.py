import argparse
from pathlib import Path

from engine.build_site import build_site
from engine.prediction.recommender import RecommenderParams
from engine.review.ledger import settle_virtual_ledger
from engine.sources.draw_loader import load_draws, load_lottery_configs
from engine.strategy.budget_guard import load_strategy_config


def main() -> None:
    parser = argparse.ArgumentParser(description="Digit3 Engine 主运行入口")
    parser.add_argument("--lottery", choices=["pl3", "fc3d", "all"], default="all")
    parser.add_argument("--settle-recent", type=int, default=30)
    parser.add_argument("--no-lock", action="store_true", help="只构建页面，不生成锁盘快照")
    args = parser.parse_args()

    root_dir = Path(__file__).resolve().parent.parent
    targets = ["pl3", "fc3d"] if args.lottery == "all" else [args.lottery]
    cfgs = load_lottery_configs(root_dir)
    strategy_cfg = load_strategy_config(root_dir)
    params = RecommenderParams(
        budget_cap_rmb=int(strategy_cfg.get("single_issue_budget_cap_rmb", 20)),
    )

    for lot in targets:
        draws = load_draws(root_dir, lot)
        hezhi_prizes = cfgs[lot].get("hezhi_prizes_rmb") if lot == "fc3d" else None
        res = settle_virtual_ledger(
            root_dir,
            lot,
            draws,
            recent_n=args.settle_recent,
            params=params,
            fc3d_hezhi_prizes=hezhi_prizes,
            promo_cfg=strategy_cfg.get("bonus_promo"),
        )
        print(
            f"[{lot}] 已加载 {len(draws)} 期历史开奖；"
            f"真实锁盘核验 {res['verified_snapshots']} 期（新增锁盘结算 {res['settled_locked']} 条），"
            f"历史无未来函数模型回放新增 {res['settled_replay']} 条，账本共 {res['total_rows']} 条。"
        )
        if res["tampered_skipped"]:
            print(
                f"[{lot}] ⚠️ 警告：{res['tampered_skipped']} 个锁盘快照哈希校验失败"
                f"（期号 {res['tampered_issues']}），已拒绝采信并降级为回放（标注 replay_snapshot_tampered）。"
                "审计链已受损，请立即运行 python -m engine.selfcheck --fail-on-critical 排查。"
            )

    out_path = build_site(root_dir, lock=not args.no_lock)
    print(f"静态报告数据已生成: {out_path}")


if __name__ == "__main__":
    main()
