"""Tests for the pool stats corrections in the portal."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402

FACTOR = 524288
ADDR = "t1SyntheticAddressForTestsOnly00000"
ASIC = ADDR + ".z1mini"
CPU = ADDR + ".cpu"
T = 1798656240  # snapshot time, seconds


def raw(hashrate):
    """A hashrate as s-nomp stores it: 2^32 per difficulty unit instead of 8192."""
    return hashrate * FACTOR


def snapshot(time=T):
    return {
        "time": time,
        "pools": {
            "zcash": {
                "hashrate": raw(50680.5),
                "workers": {
                    ASIC: {"name": ASIC, "hashrate": raw(49800.25), "shares": 1856, "invalidshares": 192, "diff": 64 * 8192},
                    CPU: {"name": CPU, "hashrate": raw(880.25), "shares": 0.0005, "invalidshares": 0, "diff": round(0.000125 * 8192)},
                },
            }
        },
    }


def entry(difficulty, worker, when):
    return f"{difficulty}:{worker}:{when * 1000 + 123}"


class FakeRedis:
    def __init__(self, host, port, timeout=2.0):
        pass

    def close(self):
        pass

    def cmd(self, *args):
        data = FakeRedis.data
        if args[0] == "ZRANGE" and args[1] == "statHistory":
            hist = [json.dumps(h) for h in data["history"]]
            start = args[2]
            return hist[start:] if start < 0 else hist[start: args[3] + 1]
        if args[0] == "KEYS":
            return ["zcash:stats"]
        if args[0] == "HGETALL":
            return ["validShares", "1200", "invalidShares", "7", "validBlocks", "0"]
        if args[0] == "SMEMBERS":
            return []
        if args[0] == "ZRANGE" and args[1] == "zcash:hashrate":
            if data.get("hashrate_error"):
                raise server.RedisError("no such key")
            return list(data["hashrate"])
        raise AssertionError(args)


def entries():
    out = []
    # 29 accepted ASIC shares at difficulty 64 inside the window.
    for i in range(29):
        out.append(entry(64, ASIC, T - 290 + i * 10))
    # 3 rejected ASIC shares inside the window.
    for i in range(3):
        out.append(entry(-64, ASIC, T - 200 + i * 30))
    # 4 accepted CPU shares at difficulty 0.000125 inside the window.
    for i in range(4):
        out.append(entry(0.000125, CPU, T - 100 + i * 20))
    # Shares after the snapshot, and shares older than the window.
    out.append(entry(64, ASIC, T + 5))
    out.append(entry(64, ASIC, T - 301))
    out.append(entry(0.000125, CPU, T - 400))
    return out


class StatsCorrectionTests(unittest.TestCase):
    def setUp(self):
        self.orig = server.Redis
        server.Redis = FakeRedis
        FakeRedis.data = {"history": [snapshot(T - 60), snapshot(T)], "hashrate": entries()}

    def tearDown(self):
        server.Redis = self.orig

    def workers(self, pool):
        return {w["name"]: w for w in pool["workers"]}

    def test_factor_is_two_to_the_32_over_8192(self):
        self.assertEqual(server.SNOMP_HASHRATE_FACTOR, 524288)
        self.assertEqual(2 ** 32 / 8192, 524288)

    def test_pool_hashrate_is_corrected(self):
        pool = server.pool_status(True)
        self.assertAlmostEqual(pool["hashrate"], 50680.5, places=3)

    def test_live_value_matches_diagnosis(self):
        self.assertAlmostEqual(server._scaled(26571531004.59, server.SNOMP_HASHRATE_FACTOR), 26571531004.59 / 524288, places=6)
        self.assertAlmostEqual(server._scaled(26571531004.59, server.SNOMP_HASHRATE_FACTOR), 50680.5, delta=1)

    def test_history_hashrate_is_corrected(self):
        pool = server.pool_status(True)
        self.assertEqual(len(pool["history"]), 2)
        for point in pool["history"]:
            self.assertAlmostEqual(point["hashrate"], 50680.5, places=3)

    def test_worker_hashrate_is_corrected(self):
        w = self.workers(server.pool_status(True))
        self.assertAlmostEqual(w["z1mini"]["hashrate"], 49800.25, places=3)
        self.assertAlmostEqual(w["cpu"]["hashrate"], 880.25, places=3)

    def test_worker_difficulty_is_corrected(self):
        w = self.workers(server.pool_status(True))
        self.assertEqual(w["z1mini"]["difficulty"], 64)
        self.assertEqual(w["cpu"]["difficulty"], 0.000125)

    def test_worker_shares_are_true_counts(self):
        w = self.workers(server.pool_status(True))
        self.assertEqual(w["z1mini"]["shares"], 29)
        self.assertEqual(w["z1mini"]["invalid_shares"], 3)
        self.assertEqual(w["cpu"]["shares"], 4)
        self.assertEqual(w["cpu"]["invalid_shares"], 0)

    def test_pool_totals_are_left_alone(self):
        pool = server.pool_status(True)
        self.assertEqual(pool["valid_shares"], 1200)
        self.assertEqual(pool["invalid_shares"], 7)

    def test_fallback_without_share_entries(self):
        FakeRedis.data["hashrate_error"] = True
        w = self.workers(server.pool_status(True))
        self.assertEqual(w["z1mini"]["difficulty"], 64)
        self.assertEqual(w["z1mini"]["shares"], 29)
        # s-nomp rounds the stored CPU difficulty, so the fallback is approximate.
        self.assertAlmostEqual(w["cpu"]["difficulty"], 1 / 8192, places=9)

    def test_parse_share_entry(self):
        s = server.parse_share_entry(entry(64, ASIC, T))
        self.assertEqual(s["difficulty"], 64)
        self.assertEqual(s["worker"], ASIC)
        self.assertEqual(s["time"], T)
        self.assertIsNone(server.parse_share_entry("garbage"))
        self.assertIsNone(server.parse_share_entry("64:only"))

    def test_unconfigured(self):
        self.assertEqual(server.pool_status(False), {"available": False, "state": "waiting", "best_share": None})


if __name__ == "__main__":
    unittest.main()
