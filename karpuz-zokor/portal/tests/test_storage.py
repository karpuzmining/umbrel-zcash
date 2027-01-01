"""Tests for storage mode validation, confirmation, and the portal API."""

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
ZAKURA_SCRIPT = ROOT / "karpuz-zokor" / "scripts" / "run-zakura.sh"
POOL_SCRIPT = ROOT / "karpuz-zokor" / "scripts" / "run-s-nomp.sh"


class StorageValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.orig_dir = server.DATA_DIR
        server.DATA_DIR = Path(self.tmp.name)

    def tearDown(self):
        server.DATA_DIR = self.orig_dir
        self.tmp.cleanup()

    def test_normalizes_full_and_archive(self):
        self.assertEqual(server.normalize_storage_mode("archive"), "archive")
        self.assertEqual(server.normalize_storage_mode(" Full "), "archive")
        self.assertEqual(server.normalize_storage_mode("pruned"), "pruned")

    def test_rejects_unknown_mode(self):
        for value in (None, 5, "", "snapshot", "ArchiveMode"):
            with self.assertRaises(server.StorageError):
                server.normalize_storage_mode(value)

    def test_missing_file_defaults_to_archive(self):
        self.assertEqual(server.load_storage_mode(), "archive")
        self.assertIsNone(server.load_applied_storage())
        self.assertFalse(server.has_chain_state())

    def test_fresh_choice_does_not_need_confirm(self):
        result = server.apply_storage_choice({"mode": "pruned"})
        self.assertTrue(result["ok"])
        self.assertEqual(server.load_storage_mode(), "pruned")
        self.assertEqual((Path(self.tmp.name) / "storage-mode").read_text(), "pruned\n")

    def test_existing_full_node_requires_confirm_to_prune(self):
        chain = Path(self.tmp.name) / "zakura"
        chain.mkdir()
        (chain / "state").write_text("chain\n")
        (Path(self.tmp.name) / "storage-applied").write_text("archive\n")
        with self.assertRaises(server.StorageError) as ctx:
            server.apply_storage_choice({"mode": "pruned"})
        self.assertIn("one-way", str(ctx.exception))
        self.assertEqual(server.load_storage_mode(), "archive")
        result = server.apply_storage_choice({"mode": "pruned", "confirm": True})
        self.assertTrue(result["ok"])
        self.assertEqual(server.load_storage_mode(), "pruned")

    def test_pruned_to_full_requires_confirm(self):
        server.save_storage_mode("pruned")
        (Path(self.tmp.name) / "storage-applied").write_text("pruned\n")
        chain = Path(self.tmp.name) / "zakura"
        chain.mkdir()
        (chain / "state").write_text("pruned-chain\n")
        with self.assertRaises(server.StorageError) as ctx:
            server.apply_storage_choice({"mode": "archive", "confirm": False})
        self.assertIn("sync from genesis", str(ctx.exception))
        self.assertEqual(server.load_storage_mode(), "pruned")
        result = server.apply_storage_choice({"mode": "full", "confirm": True})
        self.assertTrue(result["ok"])
        self.assertEqual(server.load_storage_mode(), "archive")

    def test_status_reports_disk_estimates_and_pending(self):
        server.save_storage_mode("pruned")
        (Path(self.tmp.name) / "storage-applied").write_text("archive\n")
        st = server.storage_status()
        self.assertEqual(st["mode"], "pruned")
        self.assertEqual(st["applied"], "archive")
        self.assertTrue(st["pending"])
        self.assertEqual(st["disk_pruned"], "12-20 GB")
        self.assertEqual(st["disk_full"], "300+ GB")
        self.assertEqual(st["retention_blocks"], 10000)
        self.assertFalse(st["snapshot_bootstrap"])

    def test_invalid_saved_mode_falls_back_to_archive(self):
        (Path(self.tmp.name) / "storage-mode").write_text("nope\n")
        self.assertEqual(server.load_storage_mode(), "archive")


class StorageApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.orig_dir = server.DATA_DIR
        self.orig_file = server.ADDRESS_FILE
        server.DATA_DIR = Path(self.tmp.name)
        server.ADDRESS_FILE = server.DATA_DIR / "payout-address"
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        server.DATA_DIR = self.orig_dir
        server.ADDRESS_FILE = self.orig_file
        self.tmp.cleanup()

    def post(self, body, headers=None):
        headers = headers or {"Content-Type": "application/json", "X-Zokor-Request": "1"}
        data = body.encode() if isinstance(body, str) else body
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/storage",
            data=data,
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_accepts_pruned_on_fresh_install(self):
        code, body = self.post(json.dumps({"mode": "pruned"}))
        self.assertEqual(code, 200)
        self.assertTrue(body.get("ok"))
        self.assertEqual(server.load_storage_mode(), "pruned")

    def test_rejects_missing_custom_header(self):
        code, _ = self.post(json.dumps({"mode": "pruned"}), {"Content-Type": "application/json"})
        self.assertEqual(code, 403)
        self.assertEqual(server.load_storage_mode(), "archive")

    def test_rejects_unconfirmed_prune_when_chain_exists(self):
        chain = Path(self.tmp.name) / "zakura"
        chain.mkdir()
        (chain / "state").write_text("chain\n")
        code, body = self.post(json.dumps({"mode": "pruned"}))
        self.assertEqual(code, 400)
        self.assertIn("one-way", body.get("error", ""))
        self.assertEqual(server.load_storage_mode(), "archive")

    def test_status_includes_storage(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/status", timeout=5) as resp:
            data = json.loads(resp.read())
        self.assertEqual(data["storage"]["mode"], "archive")
        self.assertEqual(data["storage"]["disk_full"], "300+ GB")


class StorageScriptTests(unittest.TestCase):
    def test_zakura_supervisor_sets_storage_mode_and_wipes_on_archive_return(self):
        text = ZAKURA_SCRIPT.read_text()
        self.assertIn("ZAKURA_STATE__STORAGE_MODE", text)
        self.assertIn("/data/storage-mode", text)
        self.assertIn("/data/storage-applied", text)
        self.assertIn("wipe_chain_state", text)
        self.assertIn('applied}" = "pruned"', text)

    def test_pool_supervisor_restarts_when_storage_changes(self):
        text = POOL_SCRIPT.read_text()
        self.assertIn("/data/storage-mode", text)
        self.assertIn("Storage mode changed; restarting s-nomp", text)


if __name__ == "__main__":
    unittest.main()
