"""Tests for persistent per-worker share counts recorded by the s-nomp entrypoint."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402
from test_stats import ASIC, CPU, T, FakeRedis, entries, snapshot  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
ENTRYPOINT = ROOT / "karpuz-zokor" / "scripts" / "s-nomp-entrypoint.sh"
NODE = shutil.which("node")

STOCK = """module.exports = function () {
    this.handleShare = function(isValidShare, isValidBlock, shareData) {

        var redisCommands = [];
        redisCommands.push(isValidShare);
        calls.push([isValidShare, shareData]);
        return "processed";
    };
};
"""

RUNNER = r"""
const fs = require('fs');
const vm = require('vm');
const calls = [];
const context = {module: {exports: null}, require: require, process: process, console: console, calls: calls};
vm.createContext(context);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), context);
const processor = {};
context.module.exports.call(processor);
const shares = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
let processed = 0;
for (const s of shares) {
    if (processor.handleShare(s.valid, false, {worker: s.worker}) === 'processed') processed++;
}
if (processed !== shares.length || calls.length !== shares.length) process.exit(2);
"""


class WorkerTotalsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.data = self.dir / "best-share"
        self.data.mkdir()
        self.file = self.data / "worker-totals.json"
        self.backup = self.data / "worker-totals.json.bak"
        self.processor = self.dir / "shareProcessor.js"
        self.processor.write_text(STOCK)
        self.patcher = self.dir / "patch.js"
        text = ENTRYPOINT.read_text()
        block = text.split("# Worker totals recorder.\n", 1)[1]
        code = block.split("node <<'NODE'\n", 1)[1].split("\nNODE\n", 1)[0]
        self.assertIn("/app/libs/shareProcessor.js", code)
        self.patcher.write_text(code.replace("/app/libs/shareProcessor.js", str(self.processor)))
        self.runner = self.dir / "runner.js"
        self.runner.write_text(RUNNER)
        self.patches = [
            mock.patch.object(server, "WORKER_TOTALS_FILE", self.file),
            mock.patch.object(server, "BEST_SHARE_FILE", self.data / "best.json"),
            mock.patch.object(server, "Redis", FakeRedis),
        ]
        for p in self.patches:
            p.start()
        FakeRedis.data = {"history": [snapshot(T)], "hashrate": entries()}

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def env(self, enabled=True):
        env = dict(os.environ)
        if enabled:
            env["BEST_SHARE_FILE"] = str(self.data / "best.json")
        else:
            env.pop("BEST_SHARE_FILE", None)
        return env

    def apply(self, enabled=True, check=True):
        return subprocess.run(
            [NODE, str(self.patcher)], env=self.env(enabled), text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=check, timeout=20,
        )

    def record(self, shares, enabled=True):
        path = self.dir / "shares.json"
        path.write_text(json.dumps([{"worker": w, "valid": v} for w, v in shares]))
        return subprocess.run(
            [NODE, str(self.runner), str(self.processor), str(path)], env=self.env(enabled),
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=30,
        )

    def state(self):
        return json.loads(self.file.read_text())

    @unittest.skipUnless(NODE, "node is required")
    def test_startup_and_idempotent_patch(self):
        self.assertIn("applied", self.apply().stdout)
        patched = self.processor.read_text()
        initial = self.state()
        self.assertEqual(initial["workers"], {})
        self.assertGreater(initial["since"], 0)
        self.assertIn("already applied", self.apply().stdout)
        self.assertEqual(self.processor.read_text(), patched)
        self.assertEqual(self.state(), initial)

    @unittest.skipUnless(NODE, "node is required")
    def test_counts_persist_and_reach_api(self):
        self.apply()
        since = self.state()["since"]
        self.record([(ASIC, True), (ASIC, True), (ASIC, False), (CPU, False)])
        self.apply()
        self.record([(ASIC, True), (CPU, True)])
        state = self.state()
        self.assertEqual(state["since"], since)
        self.assertEqual(state["workers"], {
            ASIC: {"valid": 3, "invalid": 1},
            CPU: {"valid": 1, "invalid": 1},
        })
        self.assertEqual(json.loads(self.backup.read_text()), state)
        self.assertFalse((self.data / "best.json").exists())
        with mock.patch.object(server, "load_address", return_value="synthetic"), \
             mock.patch.object(server, "node_status", return_value={}):
            pool = server.status()["pool"]
        workers = {w["name"]: w for w in pool["workers"]}
        self.assertEqual((workers["z1mini"]["total_shares"], workers["z1mini"]["total_invalid"]), (3, 1))
        self.assertEqual((workers["cpu"]["total_shares"], workers["cpu"]["total_invalid"]), (1, 1))
        self.assertEqual((workers["z1mini"]["shares"], workers["z1mini"]["invalid_shares"]), (29, 3))
        self.assertEqual(pool["worker_totals_since"], since)
        self.assertEqual(pool["valid_shares"], 1200)
        self.assertNotIn(ASIC, json.dumps(pool))
        self.assertEqual(sorted(p.name for p in self.data.iterdir()),
                         ["worker-totals.json", "worker-totals.json.bak"])
        self.assertEqual(self.file.stat().st_mode & 0o044, 0o044)

    @unittest.skipUnless(NODE, "node is required")
    def test_recovers_corrupt_or_missing_file_from_backup(self):
        self.apply()
        self.record([(ASIC, True)])
        since = self.state()["since"]
        for bad in ("not json", "[]", '{"version":1,"since":1,"workers":{"x":{"valid":-1,"invalid":0}}}'):
            self.file.write_text(bad)
            self.assertEqual(server.load_worker_totals()["workers"][ASIC]["valid"],
                             json.loads(self.backup.read_text())["workers"][ASIC]["valid"])
        self.record([(ASIC, False)])
        self.assertEqual(self.state()["workers"][ASIC], {"valid": 1, "invalid": 1})
        self.assertEqual(self.state()["since"], since)
        self.assertTrue((self.data / "worker-totals.json.corrupt").exists())
        self.file.unlink()
        self.apply()
        self.assertEqual(self.state()["workers"][ASIC], {"valid": 1, "invalid": 1})

    @unittest.skipUnless(NODE, "node is required")
    def test_resets_when_both_copies_are_corrupt(self):
        self.file.write_text("bad")
        self.backup.write_text("bad")
        self.assertIsNone(server.load_worker_totals())
        self.apply()
        self.record([(ASIC, True)])
        self.assertEqual(self.state()["workers"], {ASIC: {"valid": 1, "invalid": 0}})
        self.assertEqual(json.loads(self.backup.read_text()), self.state())

    @unittest.skipUnless(NODE, "node is required")
    def test_concurrent_processes_do_not_lose_shares(self):
        self.apply()
        paths = []
        procs = []
        for i in range(3):
            path = self.dir / f"shares-{i}.json"
            path.write_text(json.dumps([{"worker": ASIC, "valid": True}] * 20))
            paths.append(path)
            procs.append(subprocess.Popen(
                [NODE, str(self.runner), str(self.processor), str(path)], env=self.env(),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            ))
        for p in procs:
            out, err = p.communicate(timeout=30)
            self.assertEqual(p.returncode, 0, err)
            self.assertNotIn("Worker totals recorder:", out)
        self.assertEqual(self.state()["workers"][ASIC], {"valid": 60, "invalid": 0})

    @unittest.skipUnless(NODE, "node is required")
    def test_stale_lock_and_unusual_worker_names(self):
        self.apply()
        lock = self.data / "worker-totals.json.lock"
        lock.mkdir()
        os.utime(lock, (1, 1))
        self.record([("__proto__", True), ("constructor", False)])
        workers = self.state()["workers"]
        self.assertEqual(workers["__proto__"], {"valid": 1, "invalid": 0})
        self.assertEqual(workers["constructor"], {"valid": 0, "invalid": 1})
        self.assertFalse(lock.exists())

    @unittest.skipUnless(NODE, "node is required")
    def test_disabled_and_write_failure_do_not_stop_share_processing(self):
        self.apply(enabled=False)
        self.record([(ASIC, True)], enabled=False)
        self.assertFalse(self.file.exists())
        shutil.rmtree(self.data)
        result = self.record([(ASIC, True)])
        self.assertIn("Worker totals recorder:", result.stdout)

    @unittest.skipUnless(NODE, "node is required")
    def test_unexpected_source_is_not_patched(self):
        self.processor.write_text("// unexpected source\n")
        result = self.apply(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.processor.read_text(), "// unexpected source\n")

    def test_api_distinguishes_unavailable_totals_from_zero(self):
        pool = server.pool_status(True)
        self.assertIsNone(pool["worker_totals_since"])
        for w in pool["workers"]:
            self.assertIsNone(w["total_shares"])
            self.assertIsNone(w["total_invalid"])
        self.file.write_text(json.dumps({
            "version": 1, "since": T, "workers": {ASIC: {"valid": 8, "invalid": 2}},
        }))
        workers = {w["name"]: w for w in server.pool_status(True)["workers"]}
        self.assertEqual(workers["z1mini"]["total_shares"], 8)
        self.assertEqual(workers["cpu"]["total_shares"], 0)
        self.assertEqual(workers["cpu"]["total_invalid"], 0)

    def test_portal_ignores_invalid_data(self):
        bad_values = [
            "not json", "[]", {"version": 1, "since": T, "workers": []},
            {"version": 1, "since": True, "workers": {}},
            {"version": 1, "since": T, "workers": {ASIC: {"valid": True, "invalid": 0}}},
            {"version": 1, "since": T, "workers": {ASIC: {"valid": 1, "invalid": -1}}},
            {"version": 2, "since": T, "workers": {}},
        ]
        for bad in bad_values:
            self.file.write_text(bad if isinstance(bad, str) else json.dumps(bad))
            self.assertIsNone(server.load_worker_totals(), bad)

    def test_dashboard_labels(self):
        static = ROOT / "karpuz-zokor" / "portal" / "static"
        js = (static / "app.js").read_text()
        html = (static / "index.html").read_text()
        for label in ("Shares (5 min)", "Rejected (5 min)", "Shares (total)", "Rejected (total)"):
            self.assertIn(label, js)
        self.assertIn("wk.total_shares", js)
        self.assertIn("wk.total_invalid", js)
        self.assertIn("worker_totals_since", js)
        self.assertIn('id="workers-note"', html)


if __name__ == "__main__":
    unittest.main()
