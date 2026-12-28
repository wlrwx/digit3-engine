import unittest

from scripts.probe_sources import find_draw, plain_text


class ProbeMatcherTest(unittest.TestCase):
    def test_finds_digits_after_full_or_short_issue(self):
        page = "<tr><td>26347</td><td>2026-12-27</td><td><b>7</b><b>5</b><b>5</b></td></tr>"
        self.assertIsNotNone(find_draw(plain_text(page), "2026347", (7, 5, 5)))
        self.assertIsNotNone(find_draw("第2026347期 开奖号码 3,3,3", "2026347", (3, 3, 3)))

    def test_rejects_wrong_digits_and_date_fragments(self):
        self.assertIsNone(find_draw("2026347期 号码 1 2 3", "2026347", (7, 5, 5)))
        self.assertIsNone(find_draw("2026347期 2026-12-27", "2026347", (1, 2, 2)))


if __name__ == "__main__":
    unittest.main()
