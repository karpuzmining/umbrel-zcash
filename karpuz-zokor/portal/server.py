#!/usr/bin/env python3
"""Zokor dashboard and status API for the Zcash node and solo pool on Umbrel.

The operator enters a transparent mainnet payout address here. It is saved to
DATA_DIR/payout-address, which the Zakura and s-nomp supervisors watch. No
address is built in.

Status comes from the Zakura RPC and from the stats that s-nomp writes to
Redis. When a source cannot be read, the API says so and the dashboard shows
an empty state instead of numbers.
"""

import hashlib
import json
import os
import socket
import tempfile
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
ADDRESS_FILE = DATA_DIR / "payout-address"
DEFAULT_STORAGE = "archive"
STORAGE_MODES = ("archive", "pruned")
PRUNED_RETENTION = 10000
RPC_URL = os.environ.get("ZAKURA_RPC_URL", "http://zakura:8232")
REDIS_HOST = os.environ.get("REDIS_HOST", "redis")
REDIS_PORT = int(os.environ.get("REDIS_PORT", "6379"))
STRATUM_PORT = os.environ.get("ZCASH_STRATUM_PORT", "45333")
CPU_STRATUM_PORT = os.environ.get("ZCASH_CPU_STRATUM_PORT", "45334")
DEVICE = os.environ.get("DEVICE_DOMAIN_NAME", "umbrel.local")
STATIC_DIR = Path(__file__).resolve().parent / "static"

# s-nomp's stats code (libs/stats.js) was written for Bitcoin. It turns the
# summed share difficulties into a hashrate with the Bitcoin multiplier 2^32,
# but one Zcash (Equihash) difficulty unit is 8192 solutions, so every pool,
# worker, and history hashrate it stores is 2^32 / 8192 = 524288 times too
# high. It also stores each worker's difficulty multiplied by 8192. The
# portal corrects both here. Each entry in <coin>:hashrate is one share,
# "<difficulty>:<worker>:<time ms>", with a negative difficulty for a
# rejected share, so the portal counts those entries to show true share
# counts instead of s-nomp's per-worker difficulty sums.
SNOMP_HASHRATE_FACTOR = 2 ** 32 / 8192
SNOMP_WORKER_DIFF_FACTOR = 8192
STATS_WINDOW = 300  # website.stats.hashrateWindow default, in seconds

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/mark.svg": ("mark.svg", "image/svg+xml"),
    "/fonts/outfit.ttf": ("outfit.ttf", "font/ttf"),
    "/fonts/plex-mono.ttf": ("plex-mono.ttf", "font/ttf"),
    "/fonts/plex-mono-medium.ttf": ("plex-mono-medium.ttf", "font/ttf"),
}

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
# Mainnet transparent prefixes: 0x1CB8 for t1 (P2PKH), 0x1CBD for t3 (P2SH).
MAINNET_PREFIXES = (b"\x1c\xb8", b"\x1c\xbd")


class AddressError(ValueError):
    pass


class StorageError(ValueError):
    pass


def b58decode(text: str) -> bytes:
    n = 0
    for ch in text:
        i = B58.find(ch)
        if i < 0:
            raise AddressError("The address contains a character that is not valid base58.")
        n = n * 58 + i
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    pad = len(text) - len(text.lstrip("1"))
    return b"\x00" * pad + raw


def validate_address(value) -> str:
    if not isinstance(value, str):
        raise AddressError("Enter a payout address.")
    addr = value.strip()
    if not addr:
        raise AddressError("Enter a payout address.")
    if addr.startswith(("u1", "zs1")):
        raise AddressError("Shielded and Unified Addresses are not supported yet. Use a transparent t1 or t3 address.")
    if addr.startswith(("tm", "t2")):
        raise AddressError("That looks like a testnet address. Use a mainnet t1 or t3 address.")
    if not addr.startswith(("t1", "t3")) or len(addr) != 35:
        raise AddressError("Use a transparent mainnet address starting with t1 or t3.")
    raw = b58decode(addr)
    if len(raw) != 26:
        raise AddressError("The address length is not valid.")
    body, checksum = raw[:-4], raw[-4:]
    if hashlib.sha256(hashlib.sha256(body).digest()).digest()[:4] != checksum:
        raise AddressError("The address checksum is not valid. Check for a typo.")
    if body[:2] not in MAINNET_PREFIXES:
        raise AddressError("Use a transparent mainnet address starting with t1 or t3.")
    return addr


def load_address():
    try:
        text = ADDRESS_FILE.read_text().strip()
    except OSError:
        return None
    return text or None


def save_address(addr: str) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=DATA_DIR, prefix=".payout-")
    with os.fdopen(fd, "w") as f:
        f.write(addr + "\n")
    os.chmod(tmp, 0o644)
    os.replace(tmp, ADDRESS_FILE)


def _write_data_file(path: Path, text: str, prefix: str) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=DATA_DIR, prefix=prefix)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def normalize_storage_mode(value) -> str:
    if not isinstance(value, str):
        raise StorageError("Choose Full or Pruned storage.")
    mode = value.strip().lower()
    if mode in ("full", "archive"):
        return "archive"
    if mode == "pruned":
        return "pruned"
    raise StorageError("Choose Full or Pruned storage.")


def _read_storage_file(path: Path):
    try:
        text = path.read_text().strip().lower()
    except OSError:
        return None
    if text in ("full", "archive"):
        return "archive"
    if text == "pruned":
        return "pruned"
    return None


def storage_file() -> Path:
    return DATA_DIR / "storage-mode"


def storage_applied_file() -> Path:
    return DATA_DIR / "storage-applied"


def chain_dir() -> Path:
    return DATA_DIR / "zakura"


def load_storage_mode() -> str:
    return _read_storage_file(storage_file()) or DEFAULT_STORAGE


def load_applied_storage():
    return _read_storage_file(storage_applied_file())


def has_chain_state() -> bool:
    try:
        next(chain_dir().iterdir())
    except (OSError, StopIteration):
        return False
    return True


def storage_change_requires_confirm(requested: str) -> bool:
    current = load_storage_mode()
    if requested == current:
        return False
    applied = load_applied_storage()
    # A first choice on an empty install is not a destructive switch.
    if not has_chain_state() and applied is None:
        return False
    return True


def save_storage_mode(mode: str) -> None:
    _write_data_file(storage_file(), mode + "\n", ".storage-")


def apply_storage_choice(payload) -> dict:
    if not isinstance(payload, dict):
        raise StorageError("Choose Full or Pruned storage.")
    mode = normalize_storage_mode(payload.get("mode"))
    confirm = payload.get("confirm") is True
    current = load_storage_mode()
    if mode == current:
        return {"ok": True, "mode": mode, "unchanged": True}
    if storage_change_requires_confirm(mode) and not confirm:
        if mode == "pruned":
            raise StorageError(
                "Switching a full node to pruned storage is one-way. "
                "Confirm that you understand historic transaction data will be deleted."
            )
        raise StorageError(
            "Switching a pruned node back to full storage wipes the chain state. "
            "Confirm that you understand Zakura must sync from genesis again."
        )
    save_storage_mode(mode)
    return {"ok": True, "mode": mode, "unchanged": False}


def storage_status() -> dict:
    mode = load_storage_mode()
    applied = load_applied_storage()
    has_state = has_chain_state()
    pending = applied is not None and applied != mode
    return {
        "mode": mode,
        "applied": applied,
        "pending": pending,
        "has_chain_state": has_state,
        "retention_blocks": PRUNED_RETENTION,
        "disk_full": "300+ GB",
        "disk_pruned": "12-20 GB",
        "needs_confirm_to_pruned": storage_change_requires_confirm("pruned") if mode != "pruned" else False,
        "needs_confirm_to_archive": storage_change_requires_confirm("archive") if mode != "archive" else False,
        "snapshot_bootstrap": False,
    }


def rpc(method: str):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": []}).encode()
    req = urllib.request.Request(RPC_URL, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=3) as resp:
        data = json.loads(resp.read())
    if data.get("error"):
        raise RuntimeError(str(data["error"]))
    return data.get("result")


def node_status(configured: bool) -> dict:
    if not configured:
        return {"reachable": False, "state": "waiting"}
    try:
        info = rpc("getblockchaininfo") or {}
        net = {}
        try:
            net = rpc("getnetworkinfo") or {}
        except Exception:
            net = {}
        peers = None
        try:
            peers = len(rpc("getpeerinfo") or [])
        except Exception:
            peers = net.get("connections")
        progress = info.get("verificationprogress")
        blocks = info.get("blocks")
        headers = info.get("headers")
        synced = None
        if isinstance(progress, (int, float)):
            synced = progress >= 0.9999 and (headers is None or blocks is None or blocks >= headers)
        chain = info.get("chain")
        estimated_height = info.get("estimatedheight")
        if chain == "regtest" or (
            chain not in ("main", "mainnet", None)
            and synced
            and isinstance(estimated_height, (int, float))
            and isinstance(blocks, (int, float))
            and estimated_height > blocks + 1000
        ):
            estimated_height = None
        return {
            "reachable": True,
            "state": "synced" if synced else "syncing",
            "blocks": blocks,
            "headers": headers,
            "estimated_height": estimated_height,
            "progress": progress,
            "difficulty": info.get("difficulty"),
            "chain": info.get("chain"),
            "peers": peers,
            "version": net.get("subversion"),
            "synced": synced,
            "pruned": info.get("pruned"),
            "pruneheight": info.get("pruneheight"),
        }
    except Exception:
        return {"reachable": False, "state": "starting"}


# --- Redis (read-only) -------------------------------------------------------
# A small RESP client, so the portal image needs no extra packages.


class RedisError(Exception):
    pass


class Redis:
    def __init__(self, host: str, port: int, timeout: float = 2.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.buf = b""

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def _read_line(self) -> bytes:
        while b"\r\n" not in self.buf:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RedisError("connection closed")
            self.buf += chunk
        line, self.buf = self.buf.split(b"\r\n", 1)
        return line

    def _read_exact(self, n: int) -> bytes:
        while len(self.buf) < n + 2:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RedisError("connection closed")
            self.buf += chunk
        data, self.buf = self.buf[:n], self.buf[n + 2:]
        return data

    def _read(self):
        line = self._read_line()
        kind, rest = line[:1], line[1:]
        if kind == b"+":
            return rest.decode()
        if kind == b"-":
            raise RedisError(rest.decode())
        if kind == b":":
            return int(rest)
        if kind == b"$":
            n = int(rest)
            return None if n < 0 else self._read_exact(n).decode(errors="replace")
        if kind == b"*":
            n = int(rest)
            return None if n < 0 else [self._read() for _ in range(n)]
        raise RedisError("unexpected reply")

    def cmd(self, *args):
        out = b"*%d\r\n" % len(args)
        for a in args:
            b = str(a).encode()
            out += b"$%d\r\n%s\r\n" % (len(b), b)
        self.sock.sendall(out)
        return self._read()


def _pairs(flat) -> dict:
    flat = flat or []
    return {flat[i]: flat[i + 1] for i in range(0, len(flat) - 1, 2)}


def _num(value):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    if n != n:  # NaN
        return None
    return int(n) if n.is_integer() else n


def _worker_label(name: str) -> str:
    # s-nomp worker names are "<payout address>.<worker>". Show the worker part.
    if "." in name:
        tail = name.split(".", 1)[1]
        return tail or "default"
    return "default"


def parse_block(entry: str):
    # "<block hash>:<tx hash>:<height>:<worker>:<time ms>"
    parts = entry.split(":")
    if len(parts) < 5:
        return None
    try:
        height = int(parts[2])
        when = int(parts[-1]) // 1000
    except ValueError:
        return None
    worker = ":".join(parts[3:-1])
    return {"height": height, "hash": parts[0], "worker": _worker_label(worker), "time": when}


def _scaled(value, factor: float):
    n = _num(value)
    if n is None:
        return None
    scaled = n / factor
    rounded = round(scaled, 12)
    return int(rounded) if float(rounded).is_integer() else rounded


def parse_share_entry(entry: str):
    # "<difficulty>:<worker>:<time ms>"; difficulty is negative when rejected.
    parts = str(entry).split(":")
    if len(parts) < 3:
        return None
    try:
        difficulty = float(parts[0])
        when = int(parts[-1]) // 1000
    except ValueError:
        return None
    worker = ":".join(parts[1:-1])
    if not worker or difficulty != difficulty:
        return None
    return {"difficulty": difficulty, "worker": worker, "time": when}


def count_shares(entries, start: int, end: int) -> dict:
    """Count accepted and rejected shares per worker with start <= time <= end.

    Also keeps the difficulty of each worker's latest accepted share."""
    counts: dict = {}
    for entry in entries or []:
        share = parse_share_entry(entry)
        if share is None or share["time"] < start or share["time"] > end:
            continue
        c = counts.setdefault(share["worker"], {"valid": 0, "invalid": 0, "difficulty": None, "last": -1})
        if share["difficulty"] > 0:
            c["valid"] += 1
            if share["time"] >= c["last"]:
                c["difficulty"] = share["difficulty"]
                c["last"] = share["time"]
        elif share["difficulty"] < 0:
            c["invalid"] += 1
    return counts


BEST_SHARE_FILE = DATA_DIR / "best-share" / "best.json"


def _difficulty(value):
    n = _num(value)
    if n is None or n != n or n <= 0 or n == float("inf"):
        return None
    return n


def load_best_shares():
    """Read the best share file written by the s-nomp entrypoint patch.

    The recorded difficulty is the difficulty each accepted share actually
    reached (shareDiff), in the same units as the assigned share difficulty.
    Returns None before the first accepted share or when the file is missing
    or unreadable."""
    try:
        data = json.loads(BEST_SHARE_FILE.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    best = data.get("best")
    best_diff = _difficulty(best.get("difficulty")) if isinstance(best, dict) else None
    if best_diff is None:
        return None
    workers = {}
    raw_workers = data.get("workers")
    if isinstance(raw_workers, dict):
        for name, item in raw_workers.items():
            d = _difficulty(item.get("difficulty")) if isinstance(item, dict) else None
            if d is not None:
                workers[str(name)] = {"difficulty": d, "time": _num(item.get("time"))}
    return {
        "difficulty": best_diff,
        "worker": _worker_label(str(best.get("worker") or "")),
        "time": _num(best.get("time")),
        "workers": workers,
    }


WORKER_TOTALS_FILE = DATA_DIR / "best-share" / "worker-totals.json"


def _count(value):
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 9007199254740991


def load_worker_totals():
    """Read persistent per-worker counts, falling back to the backup copy."""
    for path in (WORKER_TOTALS_FILE, WORKER_TOTALS_FILE.with_name(WORKER_TOTALS_FILE.name + ".bak")):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or data.get("version") != 1:
            continue
        since = data.get("since")
        workers = data.get("workers")
        if not _count(since) or not 0 < since <= 8640000000000 or not isinstance(workers, dict):
            continue
        valid = True
        clean = {}
        for name, item in workers.items():
            if not isinstance(item, dict) or not _count(item.get("valid")) or not _count(item.get("invalid")):
                valid = False
                break
            clean[name] = {"valid": item["valid"], "invalid": item["invalid"]}
        if valid:
            return {"since": since, "workers": clean}
    return None


def pool_status(configured: bool) -> dict:
    best = load_best_shares()
    best_public = (
        {"difficulty": best["difficulty"], "worker": best["worker"], "time": best["time"]}
        if best else None
    )
    if not configured:
        return {"available": False, "state": "waiting", "best_share": best_public}
    try:
        r = Redis(REDIS_HOST, REDIS_PORT)
    except OSError:
        return {"available": False, "state": "unreachable", "best_share": best_public}
    try:
        latest = r.cmd("ZRANGE", "statHistory", -1, -1)
        history_raw = r.cmd("ZRANGE", "statHistory", -240, -1)
        keys = r.cmd("KEYS", "*:stats") or []
        totals = {}
        blocks = []
        pool_names = []
        share_entries = {}
        for key in keys:
            name = key[: -len(":stats")]
            pool_names.append(name)
            try:
                share_entries[name] = r.cmd("ZRANGE", f"{name}:hashrate", 0, -1) or []
            except RedisError:
                share_entries[name] = None
            for field, value in _pairs(r.cmd("HGETALL", key)).items():
                n = _num(value)
                if n is not None:
                    totals[field] = totals.get(field, 0) + n
            for suffix in ("blocksPending", "blocksConfirmed"):
                for entry in r.cmd("SMEMBERS", f"{name}:{suffix}") or []:
                    b = parse_block(entry)
                    if b:
                        b["status"] = "pending" if suffix == "blocksPending" else "confirmed"
                        blocks.append(b)
    except (OSError, RedisError):
        return {"available": False, "state": "unreachable", "best_share": best_public}
    finally:
        r.close()

    snapshot = None
    if latest:
        try:
            snapshot = json.loads(latest[0])
        except ValueError:
            snapshot = None
    if snapshot is None and not totals:
        return {"available": False, "state": "no stats yet", "best_share": best_public}

    pool = {}
    pool_name = None
    if snapshot:
        pools = snapshot.get("pools") or {}
        for name in pool_names or list(pools):
            if name in pools:
                pool = pools[name]
                pool_name = name
                break
        if not pool and pools:
            pool_name, pool = next(iter(pools.items()))

    # Share counts and exact difficulty come from the share entries in the
    # same window the snapshot covers, which ends at the snapshot time.
    counts = None
    entries = share_entries.get(pool_name) if pool_name is not None else None
    if entries is None and len(share_entries) == 1:
        entries = next(iter(share_entries.values()))
    snapshot_time = _num(snapshot.get("time")) if snapshot else None
    if entries is not None and snapshot_time:
        counts = count_shares(entries, int(snapshot_time) - STATS_WINDOW, int(snapshot_time))

    best = load_best_shares()
    worker_totals = load_worker_totals()
    workers = []
    for name, w in (pool.get("workers") or {}).items():
        full_name = str(w.get("name") or name)
        difficulty = _scaled(w.get("diff"), SNOMP_WORKER_DIFF_FACTOR)
        shares = _num(w.get("shares"))
        invalid = _num(w.get("invalidshares"))
        if counts is not None:
            c = counts.get(full_name) or counts.get(str(name)) or {"valid": 0, "invalid": 0, "difficulty": None}
            shares = c["valid"]
            invalid = c["invalid"]
            if c["difficulty"] is not None:
                difficulty = _num(c["difficulty"])
        elif shares is not None and difficulty:
            # No share entries available: the stored shares are a difficulty sum.
            shares = _num(round(shares / difficulty, 3))
        best_workers = best["workers"] if best else {}
        worker_best = best_workers.get(full_name) or best_workers.get(str(name))
        worker_total = None
        if worker_totals is not None:
            recorded = worker_totals["workers"]
            worker_total = recorded.get(full_name, recorded.get(str(name), {"valid": 0, "invalid": 0}))
        workers.append({
            "total_shares": worker_total["valid"] if worker_total is not None else None,
            "total_invalid": worker_total["invalid"] if worker_total is not None else None,
            "best_share": worker_best["difficulty"] if worker_best else None,
            "name": _worker_label(full_name),
            "hashrate": _scaled(w.get("hashrate"), SNOMP_HASHRATE_FACTOR),
            "shares": shares,
            "invalid_shares": invalid,
            "difficulty": difficulty,
        })
    workers.sort(key=lambda w: (-(w["hashrate"] or 0), w["name"]))

    history = []
    for raw in history_raw or []:
        try:
            item = json.loads(raw)
        except ValueError:
            continue
        pools = item.get("pools") or {}
        p = None
        for name in pool_names:
            if name in pools:
                p = pools[name]
                break
        if p is None and pools:
            p = next(iter(pools.values()))
        if p is None:
            continue
        history.append({
            "time": item.get("time"),
            "hashrate": _scaled(p.get("hashrate"), SNOMP_HASHRATE_FACTOR) or 0,
            "workers": _num(p.get("workerCount")) or 0,
        })

    blocks.sort(key=lambda b: b["height"], reverse=True)
    stats = pool.get("poolStats") or {}
    valid = totals.get("validShares", _num(stats.get("validShares")))
    invalid = totals.get("invalidShares", _num(stats.get("invalidShares")))
    found = len(blocks) if blocks else totals.get("validBlocks", _num(stats.get("validBlocks")))
    updated = snapshot.get("time") if snapshot else None
    return {
        "available": True,
        "state": "reporting" if snapshot else "totals only",
        "updated": updated,
        "age": (int(time.time()) - int(updated)) if updated else None,
        "hashrate": _scaled(pool.get("hashrate"), SNOMP_HASHRATE_FACTOR) if pool else None,
        "workers_online": len(workers) if pool else None,
        "valid_shares": valid,
        "invalid_shares": invalid,
        "blocks_found": found,
        "best_share": (
            {"difficulty": best["difficulty"], "worker": best["worker"], "time": best["time"]}
            if best else None
        ),
        "workers": workers,
        "worker_totals_since": worker_totals["since"] if worker_totals is not None else None,
        "blocks": blocks[:10],
        "history": history,
    }


def status() -> dict:
    addr = load_address()
    configured = addr is not None
    return {
        "configured": configured,
        "payout_address": addr,
        "device": DEVICE,
        "stratum": f"{DEVICE}:{STRATUM_PORT}",
        "cpu_stratum": f"{DEVICE}:{CPU_STRATUM_PORT}",
        "stratum_url": f"stratum+tcp://{DEVICE}:{STRATUM_PORT}",
        "cpu_stratum_url": f"stratum+tcp://{DEVICE}:{CPU_STRATUM_PORT}",
        "node": node_status(configured),
        "pool": pool_status(configured),
        "storage": storage_status(),
    }


def check_payout_headers(headers):
    """Reject non-JSON and cross-site POST requests that change saved settings.

    Requiring application/json plus a custom header (X-Zokor-Request: 1) forces
    browsers to send a CORS preflight on cross-origin requests; this server
    never grants CORS, so cross-site scripts are blocked even behind proxies
    that rewrite Host. Sec-Fetch-Site and Origin: null are also checked.
    """
    ctype = (headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
    if ctype != "application/json":
        return 415, "Content-Type must be application/json."
    if (headers.get("X-Zokor-Request") or "").strip() != "1":
        return 403, "Missing X-Zokor-Request header."
    sec_fetch_site = (headers.get("Sec-Fetch-Site") or "").strip().lower()
    if sec_fetch_site and sec_fetch_site not in ("same-origin", "none"):
        return 403, "Cross-site requests are not allowed."
    origin = (headers.get("Origin") or "").strip().lower()
    if origin == "null":
        return 403, "Cross-site requests are not allowed."
    return None


class Handler(BaseHTTPRequestHandler):
    server_version = "Zokor"
    sys_version = ""

    def log_message(self, fmt, *args):
        print("[portal] " + (fmt % args), flush=True)

    def send(self, code, body: bytes, ctype: str, cache: str = "no-store"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, code, obj):
        self.send(code, json.dumps(obj).encode(), "application/json")

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in STATIC_FILES:
            name, ctype = STATIC_FILES[path]
            try:
                body = (STATIC_DIR / name).read_bytes()
            except OSError:
                self.send_json(404, {"error": "not found"})
                return
            self.send(200, body, ctype, "no-cache" if name.endswith(".ttf") else "no-store")
        elif path == "/healthz":
            self.send(200, b"ok\n", "text/plain")
        elif path == "/api/status":
            self.send_json(200, status())
        else:
            self.send_json(404, {"error": "not found"})

    def _read_json_body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > 4096:
            return None, (400, {"error": "The request was empty or too large."})
        try:
            payload = json.loads(self.rfile.read(length))
        except ValueError:
            return None, (400, {"error": "The request was not valid JSON."})
        return payload, None

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path not in ("/api/payout", "/api/storage"):
            self.send_json(404, {"error": "not found"})
            return
        err = check_payout_headers(self.headers)
        if err is not None:
            self.send_json(err[0], {"error": err[1]})
            return
        payload, body_err = self._read_json_body()
        if body_err is not None:
            self.send_json(body_err[0], body_err[1])
            return
        if path == "/api/payout":
            try:
                addr = validate_address(payload.get("address") if isinstance(payload, dict) else None)
            except AddressError as exc:
                self.send_json(400, {"error": str(exc)})
                return
            save_address(addr)
            print("[portal] payout address saved", flush=True)
            self.send_json(200, {"ok": True})
            return
        try:
            result = apply_storage_choice(payload)
        except StorageError as exc:
            self.send_json(400, {"error": str(exc)})
            return
        print("[portal] storage mode saved: " + result["mode"], flush=True)
        self.send_json(200, result)


def main():
    port = int(os.environ.get("PORT", "8080"))
    print(f"[portal] listening on {port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
