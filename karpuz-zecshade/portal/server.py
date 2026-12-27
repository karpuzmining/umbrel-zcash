#!/usr/bin/env python3
"""Zecshade dashboard and status API for the Zcash node and solo pool on Umbrel.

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
RPC_URL = os.environ.get("ZAKURA_RPC_URL", "http://zakura:8232")
REDIS_HOST = os.environ.get("REDIS_HOST", "redis")
REDIS_PORT = int(os.environ.get("REDIS_PORT", "6379"))
STRATUM_PORT = os.environ.get("ZCASH_STRATUM_PORT", "45333")
CPU_STRATUM_PORT = os.environ.get("ZCASH_CPU_STRATUM_PORT", "45334")
DEVICE = os.environ.get("DEVICE_DOMAIN_NAME", "umbrel.local")
STATIC_DIR = Path(__file__).resolve().parent / "static"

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
        return {
            "reachable": True,
            "state": "synced" if synced else "syncing",
            "blocks": blocks,
            "headers": headers,
            "estimated_height": info.get("estimatedheight"),
            "progress": progress,
            "difficulty": info.get("difficulty"),
            "chain": info.get("chain"),
            "peers": peers,
            "version": net.get("subversion"),
            "synced": synced,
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


def pool_status(configured: bool) -> dict:
    if not configured:
        return {"available": False, "state": "waiting"}
    try:
        r = Redis(REDIS_HOST, REDIS_PORT)
    except OSError:
        return {"available": False, "state": "unreachable"}
    try:
        latest = r.cmd("ZRANGE", "statHistory", -1, -1)
        history_raw = r.cmd("ZRANGE", "statHistory", -240, -1)
        keys = r.cmd("KEYS", "*:stats") or []
        totals = {}
        blocks = []
        pool_names = []
        for key in keys:
            name = key[: -len(":stats")]
            pool_names.append(name)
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
        return {"available": False, "state": "unreachable"}
    finally:
        r.close()

    snapshot = None
    if latest:
        try:
            snapshot = json.loads(latest[0])
        except ValueError:
            snapshot = None
    if snapshot is None and not totals:
        return {"available": False, "state": "no stats yet"}

    pool = {}
    if snapshot:
        pools = snapshot.get("pools") or {}
        for name in pool_names or list(pools):
            if name in pools:
                pool = pools[name]
                break
        if not pool and pools:
            pool = next(iter(pools.values()))

    workers = []
    for name, w in (pool.get("workers") or {}).items():
        workers.append({
            "name": _worker_label(str(w.get("name") or name)),
            "hashrate": _num(w.get("hashrate")),
            "shares": _num(w.get("shares")),
            "invalid_shares": _num(w.get("invalidshares")),
            "difficulty": _num(w.get("diff")),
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
            "hashrate": _num(p.get("hashrate")) or 0,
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
        "hashrate": _num(pool.get("hashrate")) if pool else None,
        "workers_online": len(workers) if pool else None,
        "valid_shares": valid,
        "invalid_shares": invalid,
        "blocks_found": found,
        "workers": workers,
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
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "Zecshade"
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

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/api/payout":
            self.send_json(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > 4096:
            self.send_json(400, {"error": "The request was empty or too large."})
            return
        try:
            payload = json.loads(self.rfile.read(length))
        except ValueError:
            self.send_json(400, {"error": "The request was not valid JSON."})
            return
        try:
            addr = validate_address(payload.get("address") if isinstance(payload, dict) else None)
        except AddressError as exc:
            self.send_json(400, {"error": str(exc)})
            return
        save_address(addr)
        print("[portal] payout address saved", flush=True)
        self.send_json(200, {"ok": True})


def main():
    port = int(os.environ.get("PORT", "8080"))
    print(f"[portal] listening on {port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
