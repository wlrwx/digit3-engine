import csv
import json
import unittest
from datetime import date, timedelta
from pathlib import Path

from research.selection_backtest import WARMUP, analyse, load, strategy_table

ROOT = Path(__file__).resolve().parents[1]


class SelectionBacktestTest(unittest.TestCase):
    def test_history_agrees_with_project_draws(self):
        for lottery in ("pl3", "fc3d"):
            history = {issue: (day, nums) for issue, day, nums in load(lottery)}
            last = max(history)
            with (ROOT / "data" / lottery / "draws.csv").open(encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    if row["issue"] > last:  # 研究数据是一次性快照
                        continue
                    day, nums = history[row["issue"]]
                    self.assertEqual(day.isoformat(), row["draw_date"])
                    self.assertEqual(nums, (int(row["d1"]), int(row["d2"]), int(row["d3"])))

    def test_no_look_ahead(self):
        draws = [(f"{i:07d}", date(2004, 1, 1) + timedelta(i), (i % 10, i * 7 % 10, i * 3 % 10))
                 for i in range(WARMUP + 40)]
        _, rows = strategy_table(draws)
        changed = draws[:-1] + [(draws[-1][0], draws[-1][1], (9, 9, 9))]
        _, after = strategy_table(changed)
        periods = len(draws) - WARMUP
        before = {r["name"]: r["hit"] for r in rows}
        # 只改最后一期开奖：任何方法的总命中数最多变化这一期的 3 个位置
        for r in after:
            self.assertLessEqual(abs(r["hit"] - before[r["name"]]) * periods * 3, 3 + 1e-9)

    def test_published_result_covers_history(self):
        result = json.loads((ROOT / "web" / "data" / "selection_backtest.json").read_text(encoding="utf-8"))
        for lottery in ("pl3", "fc3d"):
            self.assertEqual(result[lottery]["draws"], len(load(lottery)))
            # 完整重算一遍：脚本在当前 Python 版本可运行，且发布结果可复现
            fresh = json.loads(json.dumps(analyse(lottery)))
            self.assertEqual(fresh, result[lottery])


if __name__ == "__main__":
    unittest.main()
