"""Tests for the best share recorded by the s-nomp entrypoint patch."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402


class BestShareTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.orig = server.BEST_SHARE_FILE
        server.BEST_SHARE_FILE = Path(self.tmp.name) / "best-share" / "best.json"
        server.BEST_SHARE_FILE.parent.mkdir(parents=True)

    def tearDown(self):
        server.BEST_SHARE_FILE = self.orig
        self.tmp.cleanup()

    def write(self, obj):
        server.BEST_SHARE_FILE.write_text(obj if isinstance(obj, str) else json.dumps(obj))

    def test_missing_file_is_empty(self):
        self.assertIsNone(server.load_best_shares())
        st = server.pool_status(False)
        self.assertIsNone(st["best_share"])

    def test_reads_best_and_worker_values(self):
        self.write({
            "version": 1,
            "best": {"difficulty": 812.5, "worker": "t1example.rig2", "time": 1798000000},
            "workers": {
                "t1example.rig1": {"difficulty": 70.25, "time": 1797999000},
                "t1example.rig2": {"difficulty": 812.5, "time": 1798000000},
            },
        })
        best = server.load_best_shares()
        self.assertEqual(best["difficulty"], 812.5)
        self.assertEqual(best["worker"], "rig2")
        self.assertEqual(best["workers"]["t1example.rig1"]["difficulty"], 70.25)
        st = server.pool_status(False)
        self.assertEqual(st["best_share"]["difficulty"], 812.5)
        self.assertNotIn("workers", st["best_share"])

    def test_corrupt_or_invalid_file_is_empty(self):
        for bad in ("not json", "[]", {"best": None}, {"best": {"difficulty": -3}}, {"best": {"difficulty": "x"}}):
            self.write(bad)
            self.assertIsNone(server.load_best_shares(), bad)


if __name__ == "__main__":
    unittest.main()
