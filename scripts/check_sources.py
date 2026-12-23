"""最新连续单源期数超过阈值时以退出码 1 报警（不参与锁盘，仅供流水线发通知）。"""

import argparse
import sys
from pathlib import Path

from engine.selfcheck import SINGLE_SOURCE_MARKERS
from engine.sources.draw_loader import load_draws


def trailing_single_source(draws) -> int:
    """从最新一期往回数，连续未经双源交叉核验的期数。"""
    count = 0
    for draw in reversed(draws):
        if not any(marker in draw.source_type for marker in SINGLE_SOURCE_MARKERS):
            break
        count += 1
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description="单源数据告警")
    parser.add_argument("--max-streak", type=int, default=3)
    args = parser.parse_args()

    root_dir = Path(__file__).resolve().parent.parent
    alert = False
    for lottery in ("pl3", "fc3d"):
        draws = load_draws(root_dir, lottery)
        streak = trailing_single_source(draws)
        print(f"[{lottery}] 最新连续单源 {streak} 期（阈值 {args.max_streak}）")
        alert = alert or streak > args.max_streak
    if alert:
        sys.exit(1)


if __name__ == "__main__":
    main()
