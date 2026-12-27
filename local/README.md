# Local regtest stack

Zakura node, Redis, and Valargroup s-nomp on a fresh regtest chain. This is the first build of the Umbrel Zcash node and pool project. It is not an Umbrel app.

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

The accepted share did not add a block. `getblockcount` stayed 0. s-nomp logged no block candidate or submission. Finding out why is still open.

## Not done yet

- Why an accepted share that meets the regtest target is not submitted as a block.
- A testnet run with a real Equihash (200, 9) miner and the stock share check.
- arm64 build of the s-nomp image.
- Umbrel packaging.
