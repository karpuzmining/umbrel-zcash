"""Tests for CSRF protection on POST /api/payout and regtest node status."""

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
from test_address import T1  # noqa: E402


class PayoutCsrfTests(unittest.TestCase):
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

    def post(self, body, headers):
        data = body.encode() if isinstance(body, str) else body
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/payout",
            data=data,
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_accepts_json_with_custom_header(self):
        code, body = self.post(
            json.dumps({"address": T1}),
            {"Content-Type": "application/json", "X-Zokor-Request": "1"},
        )
        self.assertEqual(code, 200)
        self.assertTrue(body.get("ok"))
        self.assertEqual(server.load_address(), T1)

    def test_accepts_json_with_charset_and_same_origin_behind_proxy(self):
        code, body = self.post(
            json.dumps({"address": T1}),
            {
                "Content-Type": "application/json; charset=utf-8",
                "X-Zokor-Request": "1",
                "Sec-Fetch-Site": "same-origin",
                "Origin": "http://umbrel.local:3827",
                "X-Forwarded-Host": "umbrel.local:3827",
            },
        )
        self.assertEqual(code, 200)
        self.assertTrue(body.get("ok"))

    def test_rejects_missing_content_type(self):
        code, _ = self.post(json.dumps({"address": T1}), {"X-Zokor-Request": "1"})
        self.assertEqual(code, 415)
        self.assertIsNone(server.load_address())

    def test_rejects_form_content_type(self):
        code, _ = self.post(
            f"address={T1}",
            {"Content-Type": "application/x-www-form-urlencoded", "X-Zokor-Request": "1"},
        )
        self.assertEqual(code, 415)
        self.assertIsNone(server.load_address())

    def test_rejects_text_plain_content_type(self):
        code, _ = self.post(
            json.dumps({"address": T1}),
            {"Content-Type": "text/plain", "X-Zokor-Request": "1"},
        )
        self.assertEqual(code, 415)
        self.assertIsNone(server.load_address())

    def test_rejects_missing_custom_header(self):
        code, _ = self.post(
            json.dumps({"address": T1}),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(code, 403)
        self.assertIsNone(server.load_address())

    def test_rejects_cross_site_sec_fetch_site(self):
        code, _ = self.post(
            json.dumps({"address": T1}),
            {
                "Content-Type": "application/json",
                "X-Zokor-Request": "1",
                "Sec-Fetch-Site": "cross-site",
            },
        )
        self.assertEqual(code, 403)
        self.assertIsNone(server.load_address())

    def test_rejects_same_site_sec_fetch_site(self):
        code, _ = self.post(
            json.dumps({"address": T1}),
            {
                "Content-Type": "application/json",
                "X-Zokor-Request": "1",
                "Sec-Fetch-Site": "same-site",
            },
        )
        self.assertEqual(code, 403)
        self.assertIsNone(server.load_address())

    def test_rejects_null_origin(self):
        code, _ = self.post(
            json.dumps({"address": T1}),
            {
                "Content-Type": "application/json",
                "X-Zokor-Request": "1",
                "Origin": "null",
            },
        )
        self.assertEqual(code, 403)
        self.assertIsNone(server.load_address())


class NodeStatusRegtestTests(unittest.TestCase):
    def setUp(self):
        self.orig_rpc = server.rpc

    def tearDown(self):
        server.rpc = self.orig_rpc

    def test_hides_bogus_regtest_estimated_height(self):
        def fake_rpc(method):
            if method == "getblockchaininfo":
                return {
                    "chain": "test",
                    "blocks": 4,
                    "headers": 4,
                    "estimatedheight": 6692689,
                    "verificationprogress": 1.0,
                    "difficulty": 1.0,
                }
            if method == "getnetworkinfo":
                return {"subversion": "/Zakura:1.11.1/", "connections": 0}
            if method == "getpeerinfo":
                return []
            raise AssertionError(method)

        server.rpc = fake_rpc
        st = server.node_status(True)
        self.assertTrue(st["synced"])
        self.assertIsNone(st["estimated_height"])

    def test_keeps_mainnet_estimated_height(self):
        def fake_rpc(method):
            if method == "getblockchaininfo":
                return {
                    "chain": "main",
                    "blocks": 3741206,
                    "headers": 3741206,
                    "estimatedheight": 3741206,
                    "verificationprogress": 1.0,
                    "difficulty": 130694211.7,
                }
            if method == "getnetworkinfo":
                return {"subversion": "/Zakura:1.11.1/", "connections": 8}
            if method == "getpeerinfo":
                return [{}] * 8
            raise AssertionError(method)

        server.rpc = fake_rpc
        st = server.node_status(True)
        self.assertEqual(st["estimated_height"], 3741206)


if __name__ == "__main__":
    unittest.main()
