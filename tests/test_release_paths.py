import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from real2sim.labels.paths import reserve


class ReleasePaths(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_exact_names_and_independent_task_counters(self):
        pick = "General_Pick"
        other = "General_Pick_And_Place"
        self.assertEqual(reserve(self.root, pick).name, "v1")
        custom = reserve(self.root, pick, "Desk_small")
        self.assertEqual(custom, self.root / pick / "Desk_small")
        with self.assertRaises(FileExistsError):
            reserve(self.root, pick, "Desk_small")
        self.assertEqual(reserve(self.root, pick).name, "v2")
        reserve(self.root, pick, "v10")
        self.assertEqual(reserve(self.root, pick).name, "v11")
        self.assertEqual(reserve(self.root, other).name, "v1")

    def test_parallel(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            paths = list(pool.map(lambda _: reserve(self.root, "Pick"), range(16)))
        self.assertEqual({p.name for p in paths}, {f"v{i}" for i in range(1, 17)})
        self.assertTrue(all(p.is_dir() for p in paths))

    def test_no_path_traversal_or_overwrite(self):
        for bad in ["", "..", "../x", "a/b", "/tmp", ".hidden", " ", "x\n"]:
            with self.assertRaises(ValueError):
                reserve(self.root, bad)
            with self.assertRaises(ValueError):
                reserve(self.root, "Pick", bad)
        (self.root / "Redirect").symlink_to(self.root)
        with self.assertRaises(ValueError):
            reserve(self.root, "Redirect")
        with self.assertRaises(ValueError):
            reserve(Path("."), "Pick")
