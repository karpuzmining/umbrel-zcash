# Zokor

<p align="center">
  <img src="docs/logo.png" alt="Zokor logo" width="128" height="128">
</p>

![Zokor dashboard overview](docs/dashboard-overview.png)

*Dashboard overview with the charcoal, cream, and cyan design. The screenshot uses example data and a synthetic payout address, not a real wallet.*

Zokor is an Umbrel community app store package that runs a Zcash full node and a solo mining pool on your own Umbrel. It combines:

- **Zakura**, a Zcash full node, which validates the chain and builds the block templates.
- **Redis**, which stores the pool's share, worker, and block statistics.
- **s-nomp** (Valargroup's Zcash fork of NOMP), which serves Stratum to miners and submits found blocks to Zakura.
- **A dashboard** with four tabs: Overview, Miners, Connect, and Setup. The operator sets the payout address on the Setup tab.

The repository also contains a local regtest stack that runs the same node, Redis, and pool on a throwaway regtest chain, for development and testing.

Status: early development, version 0.1.0. The Umbrel package has not been installed on an Umbrel, and the s-nomp image has not been published, so Zokor cannot be installed from a store yet. See [Status](#status).

## Why Zokor exists

Zokor adds a solo mining pool to a self-hosted Zcash node, for people who are starting to mine Zcash from home. Running your own node and pool means a home miner does not have to depend on a third-party pool to get work or to receive block rewards. More people running nodes and mining from home strengthens the Zcash network and helps keep it decentralized. That is the purpose of this project.

Solo mining here means that a block found by your miners pays your own payout address directly in the coinbase transaction. Zokor does not hold a wallet, and it does not hold anyone's coins.

Project defaults, unless changed:

- Zakura is the Zcash node.
- Solo mining only.
- Transparent payouts first. Shielded and Unified Address payouts may come later.

## Architecture

```
                 miners (ASIC or small miners)
                     |  Stratum, ports 45333 and 45334
                     v
   +-----------+   +---------+   +---------+
   | dashboard |   | s-nomp  |-->|  Redis  |
   | (portal)  |   |  pool   |   |  stats  |
   +-----------+   +---------+   +---------+
     |     |            |
     |     |            | getblocktemplate / submitblock
     |     +------------+--------+
     |  reads Redis              v
     +------------------->  +---------+
        reads RPC           | Zakura  |<---- Zcash peers, port 8233
                            +---------+
```

How the pieces work together in the Umbrel package (`karpuz-zokor/docker-compose.yml`):

- **app_proxy** is the Umbrel gateway. It serves the dashboard on the app port, 3827.
- **portal** is the dashboard server, a Python standard library HTTP server in `python:3.12-alpine`. It serves the static dashboard, exposes `GET /api/status` and `POST /api/payout`, reads node status from the Zakura RPC, and reads pool and worker statistics from Redis with read-only commands. It saves the payout address to `data/payout-address`.
- **zakura** runs Zakura 1.11.0 on mainnet. It stores chain state in `data/zakura`. A supervisor script, `scripts/run-zakura.sh`, starts the node only after a valid payout address is saved, passes that address as `ZAKURA_MINING__MINER_ADDRESS`, and restarts the node when the address changes.
- **redis** runs Redis 7. No volume is attached, so pool statistics do not survive removal of the Redis container.
- **s-nomp** runs Valargroup s-nomp on mainnet with the stock mainnet share checks (`REGTEST_SHARE_CHECK` is `"0"`). A supervisor script, `scripts/run-s-nomp.sh`, starts the pool only after a valid payout address is saved, passes it as `POOL_ADDRESS`, and restarts the pool when the address changes.
- All services share an internal `mining` network. The portal joins it so it can reach Zakura RPC and Redis.
- `hooks/pre-start` copies `portal/` and `scripts/` from the updated store checkout into the app data directory before the app starts, because Umbrel updates do not copy those directories. It does not touch `data/`, so the saved payout address and the chain stay.

### Ports

| Host port | Service |
|-----------|---------|
| 3827 | Dashboard, through the Umbrel app proxy |
| 45333 | Stratum, difficulty 64, for ASIC miners |
| 45334 | Stratum, difficulty 0.000125, for small miners |
| 8233 | Zcash peer port |

RPC port 8232 is not published on the host. It is reachable only on the internal `mining` network. RPC cookie authentication is off because s-nomp connects to RPC without credentials.

## Repository layout

| Path | Purpose |
|------|---------|
| `README.md` | This file. |
| `LICENSE` | GNU General Public License version 2. |
| `THIRD_PARTY_NOTICES.md` | Licenses of the components Zokor builds on or bundles. |
| `CONTRIBUTING.md` | How to work on the project. |
| `PROJECT.md` | Work plan and history. |
| `umbrel-app-store.yml` | Umbrel app store manifest, store id `karpuz`. |
| `karpuz-zokor/` | Umbrel app package draft: `umbrel-app.yml`, `docker-compose.yml`, `exports.sh`, `hooks/pre-start`, the dashboard (`portal/`), start scripts, icon, and gallery. Details in `karpuz-zokor/README.md`. |
| `local/` | Local regtest stack: `docker-compose.yml`, `zakura-regtest.toml`, `s-nomp/Dockerfile`, `s-nomp-entrypoint.sh`, and the Stratum test client `scripts/stratum_probe.py`. Details and earlier test records in `local/README.md`. |
| `scripts/verify-package.sh` | Local checks for the package files. Does not install on an Umbrel. |

## Requirements

For the local regtest stack:

- Docker with the Compose plugin. The test run recorded below used Docker 26.1.5 and Compose 2.26.1 on amd64 Linux.
- Python 3, for `scripts/verify-package.sh` and `local/scripts/stratum_probe.py`. The verify script imports PyYAML.
- `curl`.

For an Umbrel, once the package can be installed:

- An Umbrel that can add a community app store.
- Enough disk space and time for a full Zcash node's first sync. The dashboard notes that a full Zcash node needs a large amount of disk space and that the first sync can take a long time.
- A transparent mainnet payout address that you control, starting with `t1` or `t3`.

The s-nomp image has been built locally for amd64 and for arm64 (arm64 under emulation). Neither image has been published.

## Run the local regtest stack

The local stack runs Zakura on a fresh regtest chain, with Redis and s-nomp. It is not an Umbrel app. Do not run it on an Umbrel.

```bash
cd local
cp .env.example .env
# Set MINER_ADDRESS in .env. For a local test, the published Zakura regtest
# example address in .env.example can be used. Do not commit .env.
# If you cannot access the Docker socket as your user, prefix docker with sudo.
sudo docker compose up -d --build
```

Ports are bound to 127.0.0.1:

| Port | Service |
|------|---------|
| 18232 | Zakura RPC |
| 3333 | Stratum, difficulty 64 |
| 3334 | Stratum, difficulty 0.000125 |
| 8080 | s-nomp web page |

Check the block template:

```bash
curl -s -H 'Content-Type: application/json' 127.0.0.1:18232 \
  -d '{"jsonrpc":"2.0","id":1,"method":"getblocktemplate","params":[]}'
```

Connect to Stratum and submit a test share on the low difficulty port:

```bash
python3 scripts/stratum_probe.py --port 3334 --mode solve
```

Other probe modes: `--mode listen` subscribes and authorizes only, and `--mode bad` submits a malformed share that the pool should reject.

Regtest differs from mainnet in ways that matter for testing:

- Zakura regtest disables proof of work, and regtest blocks carry a short Equihash (48, 5) solution. s-nomp expects the mainnet 1344-byte (200, 9) solution. `REGTEST_SHARE_CHECK=1`, set in `.env.example`, makes the entrypoint accept the regtest solution shape. This is for local regtest only. The Umbrel package sets it to `"0"`.
- s-nomp has no regtest mode, so it runs with the testnet coin file. Regtest uses testnet address encoding (`tm...`).
- `zakura-regtest.toml` activates NU5 and NU6 at height 1, so regtest uses the same header commitment that s-nomp writes.

Stop the stack:

```bash
sudo docker compose down
```

## Umbrel package

The package is a draft. It has not been installed on an Umbrel.

It is laid out as an Umbrel community app store: `umbrel-app-store.yml` at the root, and the app folder `karpuz-zokor/` with the app manifest, compose file, `exports.sh`, and hooks. The intended flow, once the package is installable, is:

1. Add the repository as a community app store in Umbrel, then install Zokor.
2. Open the dashboard and save a transparent mainnet payout address on the Setup tab.
3. Wait for the node to finish its first sync.
4. Point miners at the Umbrel on port 45333, or 45334 for small miners, using the payout address as the username.

This cannot work from a store yet, for two reasons:

- The s-nomp image is referenced as the local tag `umbrel-zcash-s-nomp:749658d`. Umbrel cannot pull that name. The planned published name and digest pinning are described in `karpuz-zokor/README.md`. Nothing has been published.
- The repository is private, and the store icon and gallery URLs in `umbrel-app.yml` point at the `main` branch, which does not contain the `karpuz-zokor` folder yet. `ui-zokor` has not been merged into `main`.

The package containers have been started directly with `docker run` on the development box, which is recorded in `karpuz-zokor/README.md`. That was not an Umbrel install.

## Configuration and payout address

No payout address, pool user string, key, or wallet secret is built into the package.

1. The operator opens the dashboard and enters a transparent mainnet address on the Setup tab.
2. The portal accepts only `t1` or `t3` addresses: 35 base58 characters, with a valid base58check checksum and a mainnet transparent prefix. Testnet (`tm`), shielded (`zs1`), and Unified Addresses (`u1`) are rejected, and so is a pool username such as an address followed by `.worker1`.
3. The portal saves the address to `data/payout-address`.
4. Until that file holds a valid address, neither Zakura nor s-nomp runs. The dashboard shows "Set your payout address to start".
5. Saving a different valid address restarts both the node and the pool.

The upstream s-nomp entrypoint has fallback pool addresses. They are not used: `POOL_ADDRESS` is always set from the saved file, and `s-nomp-entrypoint.sh` exits if it is empty.

For the local regtest stack, the payout address comes from `MINER_ADDRESS` in `local/.env`, which is ignored by git.

## Dashboard

| Tab | What it shows |
|-----|---------------|
| Overview | Node state, node height, sync progress, pool hashrate with a history chart, workers online, blocks found, node details (height, headers, estimated tip, verified progress, peers, difficulty, version), the Stratum URLs, and recent blocks found. |
| Miners | Accepted shares, rejected shares, pool hashrate, and the workers in the latest stats window. |
| Connect | Stratum URL, low difficulty Stratum URL, username (your payout address), username with an optional worker name, and password (`x`, not checked), each with a copy button, plus connection steps. |
| Setup | Payout address form, the saved address, node and pool state, and notes on what happens after saving. |

Node status comes from the Zakura RPC. Pool and worker statistics come from Redis. When a source cannot be read, the dashboard shows an empty state instead of numbers. Worker names are shown without the payout address part.

To try the dashboard on a development machine against the local regtest stack, run the portal on the host and point it at the stack's containers:

```bash
Z=$(sudo docker inspect umbrel-zcash-regtest-zakura-1 --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}')
R=$(sudo docker inspect umbrel-zcash-regtest-redis-1 --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}')
mkdir -p /tmp/zokor-portal-data
cd karpuz-zokor/portal
DATA_DIR=/tmp/zokor-portal-data ZAKURA_RPC_URL=http://$Z:18232 REDIS_HOST=$R PORT=18080 python3 server.py
```

Then open `http://127.0.0.1:18080/`. The Setup tab accepts mainnet `t1` or `t3` addresses only, so use a synthetic address for this, never a real wallet. The Stratum ports shown are the Umbrel ports 45333 and 45334, not the local stack's 3333 and 3334.

## Testing

Package checks:

```bash
bash scripts/verify-package.sh
python3 -m unittest discover -s karpuz-zokor/portal/tests -v
```

`scripts/verify-package.sh` checks the store and app manifests, the compose file, shell syntax, that the packaged s-nomp entrypoint matches the local one, scans the package for addresses, keys, and emojis, checks the dashboard files, icon, and gallery, runs the portal address tests, and tests the pre-start hook. It needs Docker Compose for `docker compose config`.

### Test run on Dec 28, 2026

Run on the development box, amd64, Docker 26.1.5, Compose 2.26.1. The local stack used the published Zakura regtest example address as the payout address.

| Check | Result |
|-------|--------|
| `bash scripts/verify-package.sh` | Passed, including all 7 portal address tests. |
| `sudo docker compose up -d --build` in `local/`, fresh chain | Passed. Zakura healthy, Redis answered `PONG`, s-nomp logged `Stratum Pool Server Started`, and the s-nomp web page on 8080 answered HTTP 200. |
| `getblocktemplate` | Passed. Template for height 1, bits `200f0f0f`. |
| Stratum on 3333 and 3334 | Passed. Subscribe, `mining.set_target`, `mining.notify`, and authorize (`result=true`) on both ports. |
| Malformed share (`--mode bad`) | Rejected, as expected: `Incorrect size of solution (2), expected 2694`. |
| Solved shares (`--mode solve`) on 3334 | Accepted (`result=true`). `getblockcount` went from 0 to 1, then to 2. s-nomp logged `Submitted Block using submitblock successfully`, and Zakura logged `mined block accepted` for heights 1 and 2. |
| `sudo docker compose restart s-nomp` | Passed. The container stayed up, logged that the regtest share check and the sync progress guard were already applied, and the next solved share was accepted and produced height 3. |
| Redis statistics | `zcash_testnet:stats` held valid shares, invalid shares, and valid blocks, and `zcash_testnet:blocksPending` listed the found blocks. |
| Dashboard against the live regtest stack | Before an address was saved, the dashboard showed "Set your payout address to start". `POST /api/payout` rejected an empty address, a testnet address, a bad checksum, a Unified Address, a Sapling address, a pool username, invalid JSON, and an oversized body, and saved a synthetic `t1` address. After saving, `/api/status` reported the node synced at the regtest height, with pool shares and blocks found. All four tabs rendered on desktop (1440 px) and mobile (390 px) with no JavaScript errors. |

Issues found in that run, not fixed yet:

- `POST /api/payout` does not check the request origin or content type. A POST with `Content-Type: text/plain` and an `Origin` header from another site changed the saved payout address. A page on another site could try the same against a dashboard the browser can reach.
- On a 390 px wide mobile viewport, the Overview tab is wider than the screen, and text on the right edge is cut off.
- On regtest, the node details show an "Estimated tip" of about 6.69 million, which is not meaningful for a regtest chain.

Not tested: installation on an Umbrel, mainnet or testnet mining with a real Equihash miner, and arm64 runtime with a real node.

## Known limitations

- **Zakura 1.11.0 end of support.** The Zakura v1.11.0 release notes say it is supported on mainnet until block 3,752,904, around January 4, 2027. The package pins 1.11.0. It needs to move to a release that extends mainnet support before then.
- **Mainnet sync.** On the development box, a mainnet Zakura container logged DNS timeouts for its seed peers and stayed at height 0 with no peers. Mainnet sync has not been demonstrated. The s-nomp entrypoint includes a guard so the pool waits instead of crashing while the node is unsynced and has no peers.
- **Node 10 pool runtime.** s-nomp is built with Node 10.24.1, because its native Equihash module does not work with newer Node versions. Node 10 is past end of life.
- **Redis has no volume.** Pool statistics are lost when the Redis container is removed.
- **Transparent payouts only.** Only `t1` and `t3` payout addresses are accepted.
- **Not installable yet.** The s-nomp image is not published, and the package has not been installed on an Umbrel.
- **Regtest only so far.** Share acceptance and block production have been shown on regtest with a test client, not with a real miner on testnet or mainnet.

## Security notes

- Never commit wallet addresses, pool user strings, private keys, seeds, viewing keys, or other wallet secrets. `local/.env` is ignored by git.
- The payout address is chosen by the operator in the dashboard. Nothing in the package sets one.
- The dashboard and the payout API have no authentication of their own in the code. Access control depends on how Umbrel serves the app, which has not been tested on an Umbrel.
- The payout API does not check the request origin. See the issues listed under Testing.
- Zakura RPC has cookie authentication off and is not published on the host. It is reachable on the app's internal network.
- The local stack binds RPC, Stratum, and the pool page to 127.0.0.1.
- `REGTEST_SHARE_CHECK` relaxes share checks and must never be enabled outside local regtest. The Umbrel package sets it to `"0"`.
- Solo mining pays the coinbase directly to the payout address. Use an address from a wallet you control.

## License

Zokor is licensed under the GNU General Public License version 2 (GPL-2.0). See [LICENSE](LICENSE).

GPL-2.0 was chosen because the pool is Valargroup s-nomp, whose `LICENSE` file is GPL-2.0, and its Stratum library `stratum-pool` is GPL-2.0. The s-nomp entrypoint in this repository, `local/s-nomp-entrypoint.sh` and its copy in `karpuz-zokor/scripts/`, contains a verbatim copy of the `generateProgress` function from `stratum-pool/lib/pool.js` and a modified version of it. Parts of the local stack are adapted from Zakura, which is MIT or Apache-2.0, and MIT-licensed code can be included in a GPL-2.0 project.

The bundled Outfit and IBM Plex Mono fonts are under the SIL Open Font License 1.1. Other components keep their own licenses. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Status

- Local regtest stack: working. Template, Stratum, share acceptance, and block production were confirmed again on Dec 28, 2026.
- Umbrel package: draft on branch `ui-zokor`. Not merged into `main`. Not installed on an Umbrel.
- s-nomp image: built locally for amd64 and arm64, not published.
- Dashboard: works locally against the regtest stack, with the issues listed under Testing.
