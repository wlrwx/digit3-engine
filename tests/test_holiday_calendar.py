import json
import unittest
from pathlib import Path

from engine.strategy.budget_guard import next_draw_date

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = json.loads((ROOT / "config" / "strategy.json").read_text(encoding="utf-8"))["official_holiday_windows"]


class HolidayCalendarTest(unittest.TestCase):
    """财政部《关于2027年彩票市场休市安排的公告》：春节 2/4–2/13，国庆 10/1–10/4。"""

    def test_2027_closures(self) -> None:
        self.assertEqual(next_draw_date("2027-02-03", WINDOWS), "2027-02-14")
        self.assertEqual(next_draw_date("2027-09-30", WINDOWS), "2027-10-05")


if __name__ == "__main__":
    unittest.main()
