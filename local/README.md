# Local regtest stack

Zakura node, Redis, and Valargroup s-nomp on a fresh regtest chain. This is the first build of the Umbrel Zcash node and pool project. It is not an Umbrel app.

Overview of the project, setup, testing, and license: see the [root README](../README.md).

Adapted from Zakura v1.11.0 `docker/mining/`.

| Piece | Source |
|-------|--------|
| Zakura | `zakuracore/zakura:1.11.0` |
| Redis | `redis:7-alpine` |
| s-nomp | Valargroup s-nomp `749658d21f30a96358f202eba4e01dd752a11f02`, built by `s-nomp/Dockerfile` |

## Run

```bash
cd local
cp .env.example .env
# Set MINER_ADDRESS in .env. For a local test, the published Zakura regtest
# example address in .env.example can be used. Do not commit .env.
sudo docker compose up -d --build
```

Ports are bound to 127.0.0.1:

| Port | Service |
|------|---------|
| 18232 | Zakura RPC |
| 3333 | Stratum, difficulty 64 |
| 3334 | Stratum, difficulty 0.000125 |
| 8080 | s-nomp web page |

Check the template:

```bash
curl -s -H 'Content-Type: application/json' 127.0.0.1:18232 \
  -d '{"jsonrpc":"2.0","id":1,"method":"getblocktemplate","params":[]}'
```

Connect to stratum and submit a test share on the low-difficulty port:

```bash
python3 scripts/stratum_probe.py --port 3334 --mode solve
```

Stop:

```bash
sudo docker compose down
```

## Regtest differences from the upstream mining stack

- Zakura regtest disables proof of work. Blocks it generates carry a 36-byte Equihash (48, 5) solution, usually all zeros. Mainnet and testnet use 1344-byte (200, 9) solutions.
- s-nomp only accepts the 1344-byte solution and verifies Equihash (200, 9). With the stock check it rejects every regtest share with `Error: Incorrect size of solution (74), expected 2694`.
- `REGTEST_SHARE_CHECK=1` makes `s-nomp-entrypoint.sh` accept the regtest solution shape (compact size 0x24 plus 36 bytes) and skip Equihash verification for that shape. Share difficulty is still checked. This is only for local regtest. It must stay off for testnet and mainnet.
- s-nomp has no regtest mode. It runs with `NETWORK=Testnet`, which selects the testnet coin file. Regtest uses testnet address encoding.
- The entrypoint requires `MINER_ADDRESS`. The upstream fallback pool addresses were removed.
- Default Zakura regtest activates Overwinter through Canopy at height 1 and never activates NU5. Before NU5 the block header reserved field holds the chain history root, and at the Heartwood activation block (height 1 here) it must be 32 zero bytes. s-nomp always writes the NU5 block commitment, `defaultroots.blockcommitmentshash`. `zakura-regtest.toml` activates NU5 and NU6 at height 1, so regtest uses the same NU5 header commitment as mainnet and testnet. NU6.1 and later stay inactive because NU6.1 at height 1 made Zakura reject the block with `missing lockbox disbursements for NU6.1 activation block`. The node reads this file through `CONFIG_FILE_PATH`. Payout address, ephemeral state, and listen addresses are still set by the environment in `docker-compose.yml`.
- `scripts/stratum_probe.py` hashes the header the way s-nomp builds it. s-nomp sends `previousblockhash` and `nbits` in `mining.notify` already in header byte order, so the probe does not reverse them.
- Upstream builds s-nomp with `Dockerfile.arch`. That build failed here: first `patch: command not found`, then `ERROR: The Python ssl extension was not compiled. Missing the OpenSSL lib?`. `s-nomp/Dockerfile` builds the same pinned source on Ubuntu 22.04 with Node 10.24.1 and keeps the upstream npm steps, dummy libboost_system, and Zebra RPC patches.

## Test run

Run on Dec 26, 2026, on the development box, amd64, Docker 26.1.5, Compose 2.26.1. Payout address: the published Zakura regtest example address `tmJymvcUCn1ctbghvTJpXBwHiMEB8P6wxNV`.

Box note: containers on the Compose bridge could not reach each other at first. The legacy iptables FORWARD policy was DROP and did not allow the Compose bridge, so s-nomp failed with `Error: Redis connection to redis:6379 failed - connect ETIMEDOUT 172.18.0.3:6379` and restarted. Adding this box-local rule fixed it:

```bash
sudo iptables-legacy -I DOCKER-FORWARD -i br-+ -o br-+ -j ACCEPT
```

getblocktemplate: passed. Zakura answered on 127.0.0.1:18232 with a template for height 1, bits `200f0f0f`, previous block the regtest genesis `029f11d80ef9765602235e1bc9727e3eb6ba20839319f761fee920d63401e327`.

Stratum connect: passed. On port 3334 the probe received a subscribe result with extranonce1, `mining.set_target`, and a `mining.notify` job `cccd`. Authorize returned true, and s-nomp logged `Authorized ...probe`.

Accepted share, stock s-nomp check (`REGTEST_SHARE_CHECK=0`): failed. The pool answered:

```json
{"id": 3, "result": false, "error": [20, "Error: Incorrect size of solution (74), expected 2694"]}
```

Accepted share, `REGTEST_SHARE_CHECK=1`: passed. The pool answered:

```json
{"id": 3, "result": true, "error": null}
```

Redis then held `validShares` = 1 for the probe worker in `zcash_testnet:shares:roundCurrent`, plus `invalidShares` = 7 from the earlier rejected attempts.

The accepted share did not add a block. `getblockcount` stayed 0. s-nomp logged no block candidate or submission.

## Why the accepted share was not a block, and the fix

There were two separate causes.

1. The probe hashed the wrong header. It reversed the job's `previousblockhash` and `nbits`, but s-nomp already sends both in header byte order. For the share submitted at 20:15 ET on Dec 26, 2026, job `cccf`, the probe computed hash `0309297987839ce0...`, which meets the regtest target `0f0f0f00...`. s-nomp computed `2fe855535b7e84d9...` for the same share. That is above the block target but below the port 3334 share target `fa0000...`, so the share was accepted and was not a block candidate. s-nomp only submits a block when the hash it computes meets the block target. Fixed in `scripts/stratum_probe.py`.
2. With the probe fixed, the share became a block candidate and s-nomp submitted it, but Zakura rejected it. On default regtest, height 1 is the Heartwood activation block, where the header reserved field must be 32 zero bytes:

```
2026-12-27 01:16:25 [Pool] [zcash_testnet] (Thread 1) Daemon instance 0 rejected a supposedly valid block
mined block failed verification error=Ok(Block { source: Commit(ValidateContextError(InvalidBlockCommitment(InvalidChainHistoryActivationReserved { actual: [61, 129, 66, 62, 96, 146, 90, 66, 221, 63, 23, 77, 167, 123, 39, 205, 0, 22, 91, 227, 102, 210, 252, 214, 74, 103, 76, 156, 77, 97, 113, 105] }))) }) ... height=Height(1)
```

The rejected reserved value is `defaultroots.blockcommitmentshash` (`6971614d...42813d`) in header byte order. The template's `defaultroots.chainhistoryroot` was all zeros. s-nomp was not changed. Instead the local regtest node now activates NU5 and NU6 at height 1 (`zakura-regtest.toml`), where the NU5 commitment s-nomp writes is the correct header field.

Activating NU5, NU6, and NU7 at height 1 was also tried. Zakura rejected that block with `missing lockbox disbursements for NU6.1 activation block`, so NU6.1 and later are not activated.

## Block test run

Dec 26, 2026, about 20:20 ET, same box and images as above, fresh chain, `REGTEST_SHARE_CHECK=1`, fixed probe.

`getblockcount` before: 0.

```
RESULT found nonce=6000000007000000000000000000000000000000000000000000000000000000 hash=033f53f277f07068d2fb5b9382b9fb0a4ac30d9385498e47903dbb67d494e0e2 after 8 tries
RESULT share response result=true error=null
```

s-nomp:

```
2026-12-27 01:20:32 [Pool] [zcash_testnet] (Thread 1) Submitted Block using submitblock successfully to daemon instance(s)
2026-12-27 01:20:32 [Pool] [zcash_testnet] (Thread 1) Block found: 033f53f277f07068d2fb5b9382b9fb0a4ac30d9385498e47903dbb67d494e0e2 by tmJymvcUCn1ctbghvTJpXBwHiMEB8P6wxNV.probe
```

Zakura:

```
mined block accepted hash=block::Hash("033f53f277f07068d2fb5b9382b9fb0a4ac30d9385498e47903dbb67d494e0e2") height=Height(1) method="submitblock"
```

`getblockcount` after: 1. `getbestblockhash`: `033f53f277f07068d2fb5b9382b9fb0a4ac30d9385498e47903dbb67d494e0e2`, the same hash the probe computed. The pool then sent a new job `ccce` on the previous block `033f53f2...`.

A second share, worker `probe2`, produced height 2, hash `08398841971ef51215bd82eccdf10af711aebce67d517481831b7dc46f5187fa`. `getblockcount` after: 2.

A malformed share was still rejected: `result=false error=[20, "Error: Incorrect size of solution (2), expected 2694"]`.

## Not done yet

- A testnet run with a real Equihash (200, 9) miner and the stock share check.
- Publishing the s-nomp image. A local arm64 build succeeded on Dec 26, 2026; see `karpuz-zokor/README.md`.
- Umbrel packaging. A draft package is in `karpuz-zokor/`. It has not been installed on an Umbrel.

## Restart fix

Fixed on Dec 26, 2026. The container filesystem survives `docker restart`, so the entrypoint ran again on a `jobManager.js` that was already patched, did not find the stock checks, and exited with `REGTEST_SHARE_CHECK: expected share checks not found`.

The entrypoint now checks the current state of both share checks in `jobManager.js`:

- `REGTEST_SHARE_CHECK=1` and stock checks: patch them.
- `REGTEST_SHARE_CHECK=1` and already patched: leave them and continue.
- Flag off or unset, and patched by an earlier start: restore the stock checks.
- Flag off or unset, and stock checks: leave them.
- Anything else, such as a half-patched or unrecognized file: stop with the same error instead of guessing.

Before the fix, `docker restart` left the s-nomp container in `Restarting (1)` with that error.

After the fix, with a fresh container, the first start logged `REGTEST_SHARE_CHECK enabled: regtest solution shape accepted, Equihash check skipped for it`. Two restarts each logged `REGTEST_SHARE_CHECK enabled: share checks already patched from an earlier start`, the container stayed up, and `jobManager.js` kept the same checksum. After the second restart the probe share was accepted (`result=true`), a malformed share was still rejected with `Incorrect size of solution (2)`, and the accepted share produced height 3, so `getblockcount` went from 2 to 3.

The state logic was also run directly against a copy of the stock `jobManager.js` from the image: patch, repeat, restore when the flag is unset, stock stays stock, and both unrecognized and half-patched files exit 1. Restoring gives back a file identical to the stock one. With the flag off, the stock mainnet and testnet checks are unchanged.

## Sync wait fix

Fixed on Dec 26, 2026. The same `s-nomp-entrypoint.sh` is used by the Umbrel package.

Cause: while the node answers `getblocktemplate` with the not-synced error (-10), s-nomp logs download progress in `generateProgress` in `stratum-pool/lib/pool.js`. It reads the block height, calls `getpeerinfo`, sorts the peers by `startingheight`, and reads `[0].startingheight`. A mainnet Zakura at height 0 that has not found peers returns an empty peer list, so `[0]` is undefined and the pool worker dies with `TypeError: Cannot read property 'startingheight' of undefined`. The master process logs `Fork 0 died, spawning replacement worker...` and starts a new worker 2 seconds later, which dies the same way.

Fix: before starting s-nomp, the entrypoint replaces only that progress logging in `pool.js`. If the block height is unavailable, or the peer list is empty or has no usable peer height, the pool logs that it is waiting and keeps checking every 5 seconds. When peers report a height, it logs the same download percentage as before. The check that decides whether the node is synced is unchanged, and so are the share checks. If `pool.js` is in neither the stock nor the guarded state, the entrypoint stops with an error instead of guessing. On a container restart, an already guarded `pool.js` is left as it is.

Checks:

- Before the fix, a stand-in RPC that answers `getblocktemplate` with -10 and `getpeerinfo` with `[]` reproduced the crash and the respawn every 2 seconds.
- After the fix, the same stand-in logged `Node is at height 0 and reports no peer height yet (0 peers); pool waits until the node is synced` every 5 seconds, with no worker death. A restart logged `Sync progress guard already applied from an earlier start`, and `pool.js` kept the same checksum. With two peers in the stand-in, the pool logged `Downloaded 0.00% of blockchain from 2 peers`. When the stand-in stopped returning -10, the pool left the wait and tried to create its first job.
- Against a real mainnet Zakura 1.11.0 at height 0 with 0 peers, the fixed pool logged the waiting line every 5 seconds for the observation period, with no `died` and no `startingheight` error. Stratum stayed closed while waiting.
- Regtest: after restarting the s-nomp container twice, the probe share was accepted (`result=true`) and produced a block, `getblockcount` went from 3 to 4, and a malformed share was still rejected with `Incorrect size of solution (2), expected 2694`. The stock share checks stayed in place with `REGTEST_SHARE_CHECK` off.
