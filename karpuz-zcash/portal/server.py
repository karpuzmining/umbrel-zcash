#!/usr/bin/env python3
"""Setup page and status for the Zcash node and solo pool on Umbrel.

The operator enters a transparent mainnet payout address here. It is saved to
DATA_DIR/payout-address, which the Zakura and s-nomp supervisors watch. No
address is built in.
"""

import hashlib
import json
import os
import tempfile
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
ADDRESS_FILE = DATA_DIR / "payout-address"
RPC_URL = os.environ.get("ZAKURA_RPC_URL", "http://zakura:8232")
STRATUM_PORT = os.environ.get("ZCASH_STRATUM_PORT", "45333")
CPU_STRATUM_PORT = os.environ.get("ZCASH_CPU_STRATUM_PORT", "45334")
DEVICE = os.environ.get("DEVICE_DOMAIN_NAME", "umbrel.local")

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


def status() -> dict:
    addr = load_address()
    out = {
        "configured": addr is not None,
        "payout_address": addr,
        "stratum": f"{DEVICE}:{STRATUM_PORT}",
        "cpu_stratum": f"{DEVICE}:{CPU_STRATUM_PORT}",
        "node": {"reachable": False},
    }
    if addr is None:
        out["node"]["state"] = "waiting for a payout address"
        return out
    try:
        out["node"] = {
            "reachable": True,
            "blocks": rpc("getblockcount"),
            "peers": len(rpc("getpeerinfo") or []),
        }
    except Exception:
        out["node"] = {"reachable": False, "state": "starting or syncing"}
    return out


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Zcash Node and Solo Pool</title>
<style>
body { font-family: system-ui, sans-serif; max-width: 720px; margin: 2rem auto; padding: 0 1rem; line-height: 1.45; }
label { display: block; margin-bottom: 0.4rem; }
input { width: 100%; box-sizing: border-box; font-family: monospace; padding: 0.5rem; }
button { margin-top: 0.6rem; padding: 0.5rem 1rem; }
dt { font-weight: 600; margin-top: 0.5rem; }
dd { margin-left: 0; font-family: monospace; }
.msg { min-height: 1.4em; }
.err { color: #a00; }
</style>
</head>
<body>
<h1>Zcash Node and Solo Pool</h1>
<p>Enter the transparent Zcash address that should receive block rewards. The node and the pool start after an address is saved. Changing the address restarts both.</p>
<form id="f">
<label for="a">Payout address (t1 or t3)</label>
<input id="a" name="address" autocomplete="off" spellcheck="false">
<button type="submit">Save</button>
</form>
<p id="m" class="msg"></p>
<h2>Status</h2>
<dl id="s"></dl>
<script>
async function refresh() {
  const r = await fetch('/api/status');
  const s = await r.json();
  const rows = [
    ['Payout address', s.payout_address || 'not set'],
    ['Node', s.node.reachable ? ('blocks ' + s.node.blocks + ', peers ' + s.node.peers) : (s.node.state || 'not reachable')],
    ['Stratum', s.stratum],
    ['Stratum, low difficulty', s.cpu_stratum],
  ];
  document.getElementById('s').innerHTML = rows.map(([k, v]) => {
    const dt = document.createElement('dt'); dt.textContent = k;
    const dd = document.createElement('dd'); dd.textContent = v;
    return dt.outerHTML + dd.outerHTML;
  }).join('');
  const input = document.getElementById('a');
  if (s.payout_address && !input.value) input.value = s.payout_address;
}
document.getElementById('f').addEventListener('submit', async (e) => {
  e.preventDefault();
  const m = document.getElementById('m');
  const r = await fetch('/api/payout', { method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ address: document.getElementById('a').value }) });
  const j = await r.json();
  m.textContent = r.ok ? 'Saved.' : (j.error || 'Could not save.');
  m.className = 'msg' + (r.ok ? '' : ' err');
  refresh();
});
refresh();
setInterval(refresh, 15000);
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print("[portal] " + (fmt % args), flush=True)

    def send(self, code, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, code, obj):
        self.send(code, json.dumps(obj).encode(), "application/json")

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/":
            self.send(200, PAGE.encode(), "text/html; charset=utf-8")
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
