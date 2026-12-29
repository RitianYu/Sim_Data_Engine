"""Exercise the launcher's transient directory on success and on errors."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from real2sim.engine import REPO


class Scratch(unittest.TestCase):
    def test_private_caches_keep_receipts(self):
        lib = REPO / "src/real2sim/backends/isaac/scratch.sh"
        for rc in (0, 9, 143):
            with self.subTest(rc=rc), tempfile.TemporaryDirectory() as root:
                base = Path(root)
                slot = base / "work"
                slot.mkdir()
                seed = base / "seed"
                seed.mkdir()
                (seed / "sentinel").write_text("original")
                res = subprocess.run(
                    ["bash", "-euc", """
                    slot=$1; source "$2"; prepare_isaac_worker
                    echo ok > "$slot/complete.json"
                    mkdir -p "$R2S_ISAAC_SCRATCH/kit/logs"
                    echo log > "$R2S_ISAAC_SCRATCH/kit/logs/test"
                    echo new > "$R2S_ISAAC_SCRATCH/kit/cache/nv_shadercache/sentinel"
                    if [[ "$3" == 143 ]]; then kill -TERM $$; fi
                    exit "$3"
                    """, "worker", str(slot), str(lib), str(rc)],
                    env=dict(os.environ, R2S_NODE_TMP=root, ARX_SHADER_CACHE=str(seed)),
                )
                self.assertEqual(res.returncode, rc)
                self.assertEqual(int((slot / "exit").read_text()), rc)
                self.assertTrue((slot / "complete.json").is_file())
                self.assertTrue((slot / "kit-logs.tar.gz").is_file())
                self.assertEqual((seed / "sentinel").read_text(), "original")
                self.assertFalse(list(base.glob("real2sim-isaac.*")))


    def test_depleted_inodes_block_new_workers(self):
        lib = REPO / "src/real2sim/backends/isaac/scratch.sh"
        with tempfile.TemporaryDirectory() as root:
            res = subprocess.run(
                ["bash", "-euc", """
                slot=$1; source "$2"
                stat() { echo "4000000 0 7000000"; }
                prepare_isaac_worker
                """, "worker", root, str(lib)],
                env=dict(os.environ, R2S_NODE_TMP=root),
                capture_output=True, text=True,
            )
            self.assertNotEqual(0, res.returncode)
            self.assertIn("inodes", res.stderr)
            self.assertFalse(list(Path(root).iterdir()))
