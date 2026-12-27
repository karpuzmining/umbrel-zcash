"""Tests for payout address validation in the portal."""

import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402

B58 = server.B58


def b58encode(raw: bytes) -> str:
    n = int.from_bytes(raw, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = B58[r] + out
    pad = len(raw) - len(raw.lstrip(b"\x00"))
    return "1" * pad + out


def make(prefix: bytes, fill: int = 0) -> str:
    """Synthetic address from a prefix and 20 repeated bytes. Not a real wallet."""
    body = prefix + bytes([fill]) * 20
    checksum = hashlib.sha256(hashlib.sha256(body).digest()).digest()[:4]
    return b58encode(body + checksum)


T1 = make(b"\x1c\xb8", 1)
T3 = make(b"\x1c\xbd", 2)
TM = make(b"\x1d\x25", 3)


class ValidateTests(unittest.TestCase):
    def test_accepts_t1_and_t3(self):
        self.assertTrue(T1.startswith("t1"), T1)
        self.assertTrue(T3.startswith("t3"), T3)
        self.assertEqual(server.validate_address(T1), T1)
        self.assertEqual(server.validate_address("  " + T3 + "\n"), T3)

    def test_rejects_empty(self):
        for value in ("", "   ", None, 5):
            with self.assertRaises(server.AddressError):
                server.validate_address(value)

    def test_rejects_bad_checksum(self):
        bad = T1[:-1] + ("1" if T1[-1] != "1" else "2")
        with self.assertRaises(server.AddressError):
            server.validate_address(bad)

    def test_rejects_testnet(self):
        self.assertTrue(TM.startswith("tm"), TM)
        with self.assertRaises(server.AddressError):
            server.validate_address(TM)

    def test_rejects_shielded_and_unified(self):
        for value in ("u1" + "q" * 60, "zs1" + "q" * 70):
            with self.assertRaises(server.AddressError):
                server.validate_address(value)

    def test_rejects_pool_user_string(self):
        with self.assertRaises(server.AddressError):
            server.validate_address(T1 + ".worker1")

    def test_save_and_load(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            server.DATA_DIR = Path(d)
            server.ADDRESS_FILE = Path(d) / "payout-address"
            self.assertIsNone(server.load_address())
            server.save_address(T1)
            self.assertEqual(server.load_address(), T1)
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["payout-address"])


if __name__ == "__main__":
    unittest.main()
