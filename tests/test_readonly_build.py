import shutil
import tempfile
import unittest
from pathlib import Path

from engine.build_site import build_site

ROOT_DIR = Path(__file__).resolve().parent.parent
FIXTURE_ROOT = ROOT_DIR / "tests" / "fixtures" / "repo"


class ReadOnlyBuildTest(unittest.TestCase):
    def test_no_lock_build_creates_no_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT_DIR / "config", root / "config")
            shutil.copytree(FIXTURE_ROOT / "data", root / "data")
            (root / "web").mkdir()
            for lottery in ("pl3", "fc3d"):
                (root / "data" / lottery / "snapshots" / "2026343.json").unlink()
            before = sorted((root / "data").rglob("*.json"))
            build_site(root, lock=False)
            self.assertEqual(sorted((root / "data").rglob("*.json")), before)


if __name__ == "__main__":
    unittest.main()
