"""Behavioral tests for the s-nomp supervisor with local RPC and stratum servers."""

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
POOL_SCRIPT = ROOT / "karpuz-zokor" / "scripts" / "run-s-nomp.sh"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_address import T1, T3  # noqa: E402


FAKE_POOL = r"""
import json, os, socket, sys, time
from pathlib import Path

base = Path(sys.argv[1])
starts = base / "starts"
with starts.open("a") as f:
    f.write(json.dumps({"pid": os.getpid(), "address": os.environ["POOL_ADDRESS"],
                        "time": time.time()}) + chr(10))
count = len(starts.read_text().splitlines())
import signal
def on_term(*args):
    if (base / "outage-on-stop").exists():
        (base / "outage-on-stop").unlink()
        (base / "rpc-outage").touch()
    sys.exit(0)
signal.signal(signal.SIGTERM, on_term)
servers = []
while True:
    behavior = (base / "behavior").read_text().strip()
    listen = behavior == "healthy" or (behavior == "recover" and count > 1)
    if listen and not servers:
        for port in (int(os.environ["STRATUM_PORT"]), int(os.environ["CPU_STRATUM_PORT"])):
            s = socket.socket()
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", port))
            s.listen(16)
            s.setblocking(False)
            servers.append(s)
    elif not listen and servers:
        for s in servers:
            s.close()
        servers = []
    for s in servers:
        try:
            c, _ = s.accept()
            c.close()
        except BlockingIOError:
            pass
    time.sleep(0.05)
"""


@unittest.skipUnless(shutil.which("node") and shutil.which("bash"), "requires bash and node")
class PoolSupervisorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.rpc_state = "synced"
        self.requests = []
        test = self

        class RPC(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                method = body.get("method")
                test.requests.append((method, self.headers.get("Content-Type")))
                status = 200
                response = {"jsonrpc": "2.0", "id": body.get("id"), "result": None, "error": None}
                if test.rpc_state == "error" or (test.base / "rpc-outage").exists():
                    status = 500
                    response["error"] = {"code": -28, "message": "Loading"}
                elif test.rpc_state == "invalid":
                    response = {"unexpected": True}
                elif method == "getblockchaininfo":
                    response["result"] = {"chain": "main", "blocks": 100}
                elif method == "getblocktemplate":
                    if test.rpc_state == "syncing":
                        status = 500
                        response["error"] = {"code": -10, "message": "Still syncing"}
                    else:
                        response["result"] = {"height": 101}
                else:
                    status = 400
                raw = json.dumps(response).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.rpc = ThreadingHTTPServer(("127.0.0.1", 0), RPC)
        self.thread = threading.Thread(target=self.rpc.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_rpc)

        sockets = [socket.socket(), socket.socket()]
        for s in sockets:
            s.bind(("127.0.0.1", 0))
        self.ports = [s.getsockname()[1] for s in sockets]
        for s in sockets:
            s.close()

        self.address = self.base / "payout-address"
        self.mode = self.base / "storage-mode"
        self.address.write_text(T1)
        self.set_behavior("healthy")
        fake = self.base / "fake_pool.py"
        fake.write_text(FAKE_POOL)
        entry = self.base / "entrypoint.sh"
        entry.write_text("\n".join(["#!/bin/bash", 'exec "%s" "%s" "%s"' % (sys.executable, fake, self.base), ""]))
        script = POOL_SCRIPT.read_text()
        script = script.replace("/data/payout-address", str(self.address))
        script = script.replace("/data/storage-mode", str(self.mode))
        script = script.replace("/app/s-nomp-entrypoint.sh", str(entry))
        self.script = self.base / "run-s-nomp.sh"
        self.script.write_text(script)

        # Keep the real clocks and thresholds, but poll more often in tests.
        bindir = self.base / "bin"
        bindir.mkdir()
        sleep = bindir / "sleep"
        real_sleep = shutil.which("sleep")
        sleep.write_text("\n".join(["#!/bin/sh", 'exec "%s" 0.1' % real_sleep, ""]))
        sleep.chmod(0o755)

        self.env = dict(os.environ)
        self.env.update({
            "PATH": str(bindir) + os.pathsep + os.environ.get("PATH", ""),
            "ZEBRA_HOST": "127.0.0.1",
            "ZEBRA_RPC_PORT": str(self.rpc.server_address[1]),
            "STRATUM_PORT": str(self.ports[0]),
            "CPU_STRATUM_PORT": str(self.ports[1]),
            "SNOMP_WATCHDOG_INTERVAL": "1",
            "SNOMP_STARTUP_GRACE": "3",
            "SNOMP_RUNTIME_GRACE": "2",
            "SNOMP_RETRY_DELAY": "2",
            "SNOMP_STABLE_TIME": "300",
        })
        self.log = self.base / "supervisor.log"
        self.proc = None
        self.addCleanup(self.stop)

    def close_rpc(self):
        self.rpc.shutdown()
        self.rpc.server_close()
        self.thread.join(timeout=2)

    def stop(self):
        if self.proc is not None:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.proc.wait(timeout=5)
            self.proc = None

    def start(self):
        with self.log.open("w") as log:
            self.proc = subprocess.Popen(
                ["bash", str(self.script)], env=self.env, stdout=log,
                stderr=subprocess.STDOUT, start_new_session=True,
            )

    def logs(self):
        return self.log.read_text() if self.log.exists() else ""

    def starts(self):
        p = self.base / "starts"
        if not p.exists():
            return []
        return [json.loads(line) for line in p.read_text().splitlines()]

    def set_behavior(self, value):
        (self.base / "behavior").write_text(value)

    def wait_for(self, predicate, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            if self.proc is not None and self.proc.poll() is not None:
                self.fail("Supervisor exited: " + self.logs())
            time.sleep(0.05)
        self.fail("Timed out waiting for supervisor: " + self.logs())

    def assert_alive(self, pid):
        os.kill(pid, 0)

    def assert_stopped(self, pid):
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_waits_for_successful_rpc_before_starting(self):
        self.rpc_state = "error"
        self.start()
        self.wait_for(lambda: "Waiting for Zakura RPC" in self.logs())
        self.rpc_state = "invalid"
        time.sleep(1.2)
        self.assertEqual(self.starts(), [])
        self.rpc_state = "synced"
        self.wait_for(lambda: len(self.starts()) == 1)
        self.wait_for(lambda: "stratum ports are accepting connections" in self.logs())
        self.assertIn(("getblockchaininfo", "application/json"), self.requests)

    def test_healthy_pool_stays_running_and_restarts_on_settings_changes(self):
        self.start()
        self.wait_for(lambda: "stratum ports are accepting connections" in self.logs())
        first = self.starts()[0]["pid"]
        time.sleep(4)
        self.assertEqual(len(self.starts()), 1, self.logs())
        self.assert_alive(first)
        self.assertNotIn("Watchdog:", self.logs())

        self.address.write_text(T3)
        self.wait_for(lambda: len(self.starts()) == 2)
        self.assertEqual(self.starts()[1]["address"], T3)
        self.assert_stopped(first)

        self.mode.write_text("pruned")
        self.wait_for(lambda: len(self.starts()) == 3)
        self.address.unlink()
        self.wait_for(lambda: "Payout address removed or not valid" in self.logs())
        self.wait_for(lambda: not self.listening())
        self.assertEqual(len(self.starts()), 3)

    def listening(self):
        for port in self.ports:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    return True
            except OSError:
                pass
        return False

    def test_syncing_node_does_not_trigger_restart(self):
        self.rpc_state = "syncing"
        self.set_behavior("closed")
        self.start()
        self.wait_for(lambda: "Zakura is still syncing" in self.logs())
        time.sleep(4.5)
        self.assertEqual(len(self.starts()), 1, self.logs())

        # A normal pool opens its ports once the node finishes syncing.
        self.set_behavior("healthy")
        self.rpc_state = "synced"
        self.wait_for(lambda: "stratum ports are accepting connections" in self.logs())
        self.assertEqual(len(self.starts()), 1)

    def test_missing_stratum_restarts_with_increasing_backoff(self):
        self.set_behavior("closed")
        self.start()
        self.wait_for(lambda: len(self.starts()) >= 3, timeout=25)
        self.assertIn("restarting s-nomp in 2s", self.logs())
        self.assertIn("restarting s-nomp in 4s", self.logs())
        starts = self.starts()
        self.assert_stopped(starts[0]["pid"])
        self.assert_stopped(starts[1]["pid"])
        self.assertGreater(
            starts[2]["time"] - starts[1]["time"],
            starts[1]["time"] - starts[0]["time"],
        )

    def test_restart_waits_for_node_and_recovers(self):
        self.set_behavior("recover")
        (self.base / "outage-on-stop").touch()
        self.start()
        self.wait_for(lambda: "restarting s-nomp in" in self.logs())
        self.wait_for(lambda: "Waiting for Zakura RPC" in self.logs())
        time.sleep(2.2)
        self.assertEqual(len(self.starts()), 1, self.logs())
        (self.base / "rpc-outage").unlink()
        self.wait_for(lambda: len(self.starts()) == 2)
        self.wait_for(lambda: "stratum ports are accepting connections" in self.logs())
        time.sleep(3.5)
        self.assertEqual(len(self.starts()), 2, self.logs())

    def test_sustained_later_loss_restarts_pool(self):
        self.start()
        self.wait_for(lambda: "stratum ports are accepting connections" in self.logs())
        first = self.starts()[0]["pid"]
        self.set_behavior("recover")
        self.wait_for(lambda: len(self.starts()) == 2)
        self.assert_stopped(first)
        self.wait_for(lambda: self.logs().count("stratum ports are accepting connections") == 2)

    def test_node_outage_pauses_watchdog(self):
        self.set_behavior("closed")
        self.start()
        self.wait_for(lambda: len(self.starts()) == 1)
        self.rpc_state = "error"
        self.wait_for(lambda: "pausing watchdog" in self.logs())
        time.sleep(4)
        self.assertEqual(len(self.starts()), 1, self.logs())


if __name__ == "__main__":
    unittest.main()
