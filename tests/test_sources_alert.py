import unittest
from types import SimpleNamespace

from scripts.check_sources import trailing_single_source


class TrailingSingleSourceTest(unittest.TestCase):
    def test_counts_only_the_latest_unverified_run(self) -> None:
        rows = [SimpleNamespace(source_type=s) for s in (
            "official_500_fallback_single", "official_verified",
            "official_500_fallback_single", "official_sporttery_single",
        )]
        self.assertEqual(trailing_single_source(rows), 2)
        self.assertEqual(trailing_single_source(rows[:2]), 0)


if __name__ == "__main__":
    unittest.main()
