#!/usr/bin/env python3
"""Minimal Zcash stratum client for the local regtest stack.

Connects to s-nomp, subscribes, authorizes, waits for a job, and submits
shares. Standard library only.

Modes:
  solve   search nonces until the block hash meets the regtest target, using
          the 36-byte zero solution that Zakura regtest blocks carry
          (regtest disables proof of work)
  bad     submit one share with a malformed solution, to show rejection
  listen  subscribe and authorize only, then print the messages received

The worker name is sent as ADDRESS.WORKER. ADDRESS defaults to the
placeholder below, which is the address in Zakura's own regtest example
config. Do not pass a real wallet on the command line of a logged run.
"""
import argparse
import hashlib
import json
import socket
import sys
import time

PLACEHOLDER = "tmJymvcUCn1ctbghvTJpXBwHiMEB8P6wxNV"
REGTEST_SOLUTION = "24" + "00" * 36


def log(msg):
    print(msg, flush=True)


class Client:
    def __init__(self, host, port, timeout):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.buf = b""
        self.notes = []

    def send(self, obj):
        log("send " + json.dumps(obj))
        self.sock.sendall((json.dumps(obj) + "\n").encode())

    def recv(self):
        while b"\n" not in self.buf:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise EOFError("connection closed")
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        msg = json.loads(line.decode())
        log("recv " + json.dumps(msg))
        if msg.get("method"):
            self.notes.append(msg)
        return msg

    def wait_response(self, msg_id):
        while True:
            msg = self.recv()
            if msg.get("id") == msg_id and not msg.get("method"):
                return msg

    def wait_job(self, deadline):
        for n in self.notes:
            if n.get("method") == "mining.notify":
                return n
        while time.time() < deadline:
            try:
                msg = self.recv()
            except socket.timeout:
                break
            if msg.get("method") == "mining.notify":
                return msg
        return None


def header_hash(job, ntime, nonce_hex, solution_hex):
    p = job["params"]
    version, prevhash, merkleroot, reserved, _, nbits = p[1], p[2], p[3], p[4], p[5], p[6]
    h = bytes.fromhex(version)
    # s-nomp sends previousblockhash and nbits already in header byte order.
    h += bytes.fromhex(prevhash)
    h += bytes.fromhex(merkleroot)
    h += bytes.fromhex(reserved)
    h += bytes.fromhex(ntime)
    h += bytes.fromhex(nbits)
    h += bytes.fromhex(nonce_hex)
    h += bytes.fromhex(solution_hex)
    return hashlib.sha256(hashlib.sha256(h).digest()).digest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=3334)
    ap.add_argument("--address", default=PLACEHOLDER)
    ap.add_argument("--worker", default="probe")
    ap.add_argument("--mode", choices=["solve", "bad", "listen"], default="solve")
    ap.add_argument("--target", default="0f0f0f" + "00" * 29, help="regtest target, big-endian hex")
    ap.add_argument("--ntime", choices=["job", "now"], default="job")
    ap.add_argument("--seconds", type=float, default=60)
    args = ap.parse_args()

    c = Client(args.host, args.port, timeout=15)
    c.send({"id": 1, "method": "mining.subscribe", "params": ["umbrel-zcash-probe/0.1"]})
    sub = c.wait_response(1)
    if not sub.get("result"):
        log("RESULT subscribe failed")
        return 2
    extra1 = sub["result"][1]
    # s-nomp answers [null, extranonce1] with no extranonce2 size.
    # s-nomp answers [null, extranonce1] with no extranonce2 size.
    # The Zcash nonce is 32 bytes: extranonce1 followed by extranonce2.
    extra2_size = int(sub["result"][2]) if len(sub["result"]) > 2 and sub["result"][2] is not None else 32 - len(bytes.fromhex(extra1))
    log("RESULT subscribed extranonce1=%s extranonce2_size=%d" % (extra1, extra2_size))

    user = args.address + "." + args.worker
    c.send({"id": 2, "method": "mining.authorize", "params": [user, "x"]})
    auth = c.wait_response(2)
    log("RESULT authorize result=%s error=%s" % (json.dumps(auth.get("result")), json.dumps(auth.get("error"))))

    job = c.wait_job(time.time() + 30)
    if not job:
        log("RESULT no mining.notify job received")
        return 3
    job_id = job["params"][0]
    ntime = job["params"][5]
    log("RESULT job received id=%s" % job_id)
    if args.mode == "listen":
        return 0

    if args.ntime == "now":
        import struct
        ntime = struct.pack("<I", int(time.time())).hex()
        log("RESULT using current time as ntime=%s (job ntime was %s)" % (ntime, job["params"][5]))
    extra2 = "00" * extra2_size
    log("RESULT extranonce2=%s" % extra2)
    nonce_prefix = extra1

    if args.mode == "bad":
        nonce = nonce_prefix + "00" * (32 - len(bytes.fromhex(nonce_prefix)))
        c.send({"id": 3, "method": "mining.submit", "params": [user, job_id, ntime, extra2, "00"]})
        resp = c.wait_response(3)
        log("RESULT bad share response result=%s error=%s" % (json.dumps(resp.get("result")), json.dumps(resp.get("error"))))
        return 0

    target = int.from_bytes(bytes.fromhex(args.target), "big")
    deadline = time.time() + args.seconds
    tried = 0
    counter = 0
    pad = 32 - len(bytes.fromhex(nonce_prefix))
    while time.time() < deadline:
        extra2 = counter.to_bytes(extra2_size, "little").hex()
        nonce = nonce_prefix + extra2
        counter += 1
        tried += 1
        digest = header_hash(job, ntime, nonce, REGTEST_SOLUTION)
        if int.from_bytes(digest, "little") <= target:
            log("RESULT found nonce=%s hash=%s after %d tries" % (nonce, digest[::-1].hex(), tried))
            c.send({"id": 3, "method": "mining.submit", "params": [user, job_id, ntime, extra2, REGTEST_SOLUTION]})
            resp = c.wait_response(3)
            log("RESULT share response result=%s error=%s" % (json.dumps(resp.get("result")), json.dumps(resp.get("error"))))
            # Collect any follow-up messages briefly.
            c.sock.settimeout(3)
            try:
                while True:
                    c.recv()
            except (socket.timeout, EOFError):
                pass
            return 0 if resp.get("result") is True else 4
    log("RESULT no nonce met the target after %d tries" % tried)
    return 5


if __name__ == "__main__":
    sys.exit(main())
