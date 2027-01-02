# Zokor

**Add to Umbrel:** open **App Store**, then **...** > **Community App Stores**, and paste this community store link:

```
https://github.com/karpuzmining/zokor
```

See [Install on Umbrel](#install-on-umbrel) for the full steps.

![Zokor dashboard overview](docs/dashboard-overview.png)

*Dashboard overview with the near-black, cream, and cyan design. The screenshot uses example data and a synthetic payout address, not a real wallet.*

Zokor is an Umbrel community app store package that runs a Zcash full node and a solo mining pool on your own Umbrel. It combines:

- **Zakura**, a Zcash full node, which validates the chain and builds the block templates.
- **Redis**, which stores the pool's share, worker, and block statistics.
- **s-nomp** (Valargroup's Zcash fork of NOMP), which serves Stratum to miners and submits found blocks to Zakura.
- **A dashboard** with four tabs: Overview, Miners, Connect, and Setup. The operator sets the payout address and the node storage mode on the Setup tab.

The repository also contains a local regtest stack that runs the same node, Redis, and pool on a throwaway regtest chain, for development and testing.

**Status:** experimental, version 0.2.2. Tested on umbrelOS 2.0 (x86_64) with a real Equihash miner on mainnet (node synced, shares accepted, pool hashrate reported); no mainnet block has been found yet. See [Status](#status) and [Known limitations](#known-limitations) (including the Zakura 1.11.1 end-of-support window).

## Why Zokor exists

Zokor adds a solo mining pool to a self-hosted Zcash node, for people who are starting to mine Zcash from home. Running your own node and pool means a home miner does not have to depend on a third-party pool to get work or to receive block rewards. More people running nodes and mining from home strengthens the Zcash network and helps keep it decentralized. That is the purpose of this project.

Solo mining here means that a block found by your miners pays your own payout address directly in the coinbase transaction. Zokor does not hold a wallet, and it does not hold anyone's coins.

Project defaults, unless changed:

- Zakura is the Zcash node.
- Solo mining only.
- Transparent payouts first. Shielded and Unified Address payouts may come later.

## Install on Umbrel

1. In your Umbrel dashboard, open **App Store**, click the **...** menu in the top right, and choose **Community App Stores**.
2. Paste the community store URL and click **Add**:

   `https://github.com/karpuzmining/zokor`

3. Open the **Karpuz Mining - Zokor** store and install **Zokor**.
4. Open the Zokor dashboard (port 3827), go to the **Setup** tab, and save a transparent mainnet Zcash payout address (`t1` or `t3`) from a wallet you control. Need a Zcash wallet? [Zodl](https://zodl.com/) works: tap **Receive**, choose **Transparent Address**, and shield the rewards in one tap after they arrive. Neither Zakura nor s-nomp starts until an address is saved.
5. On the same Setup tab, choose **Full (archive)** or **Pruned** storage. Full is the default and keeps every historic block. Pruned keeps consensus state and the last 10,000 blocks. Switching an existing full node to pruned is one-way and asks for confirmation. Switching a pruned node back to Full wipes the chain and asks for confirmation, because Zakura must sync from genesis again.
6. Wait for Zakura to finish its initial mainnet sync. The pool does not hand out work before the node is synced.
7. Point your Equihash miners at your Umbrel on Stratum port **45333** (difficulty 64), or **45334** for lower-difficulty miners, using your payout address (or `address.worker`) as the username and `x` as the password.

Requirements for an Umbrel install:

- An Umbrel running umbrelOS with community app store support (tested on umbrelOS 2.0, x86_64).
- **Disk space:** plan for **300+ GB** of free SSD space for a full (archive) Zcash mainnet node and growth, or about **12-20 GB** if you choose pruned storage. The first sync still takes time in either mode. This release does not download a Zakura snapshot.
- A transparent mainnet payout address (`t1` or `t3`) that you control.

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
- **portal** is the dashboard server, a Python standard library HTTP server in `python:3.12-alpine`. It serves the static dashboard, exposes `GET /api/status`, `POST /api/payout`, and `POST /api/storage`, reads node status from the Zakura RPC, and reads pool and worker statistics from Redis with read-only commands. It saves the payout address to `data/payout-address` and the storage mode to `data/storage-mode`.
- **zakura** runs Zakura 1.11.1 on mainnet. It stores chain state in `data/zakura`. A supervisor script, `scripts/run-zakura.sh`, starts the node only after a valid payout address is saved, passes that address as `ZAKURA_MINING__MINER_ADDRESS`, sets `ZAKURA_STATE__STORAGE_MODE` from the saved storage mode, and restarts the node when the address or storage mode changes. Switching a pruned database back to archive wipes `data/zakura`, because Zakura cannot reopen a pruned database as archive.
- **redis** runs Redis 7. No volume is attached, so pool statistics do not survive removal of the Redis container.
- **s-nomp** runs Valargroup s-nomp on mainnet with the stock mainnet share checks (`REGTEST_SHARE_CHECK` is `"0"`). A supervisor script, `scripts/run-s-nomp.sh`, starts the pool only after a valid payout address is saved, passes it as `POOL_ADDRESS`, and restarts the pool when the address or storage mode changes. Before starting the pool, it waits until Zakura RPC responds successfully to `getblockchaininfo`. s-nomp waits until Zakura reports that it is synced before it hands out work. A watchdog checks both stratum ports and restarts the pool if they remain unavailable for 4 minutes at startup, or 2 minutes after they had opened, while Zakura is synced and able to provide block templates. It does not restart the pool while the node is still syncing. Repeated watchdog restarts wait 10 seconds, doubling up to 5 minutes.
- All services share an internal `mining` network. The portal joins it so it can reach Zakura RPC and Redis.

RPC port 8232 is not published on the host. It is reachable only on the internal `mining` network. RPC cookie authentication is off because s-nomp connects to RPC without credentials.

## Repository layout

| Path | Purpose |
|------|---------|
| `README.md` | This file. |
| `LICENSE` | GNU General Public License version 2. |
| `THIRD_PARTY_NOTICES.md` | Licenses of the components Zokor builds on or bundles. |
| `CONTRIBUTING.md` | How to work on the project. |
| `umbrel-app-store.yml` | Umbrel app store manifest, store id `karpuz-zokor`. |
| `karpuz-zokor/` | Umbrel app package: `umbrel-app.yml`, `docker-compose.yml`, `exports.sh`, `hooks/pre-start`, the dashboard (`portal/`), start scripts, icon, and gallery. Details in `karpuz-zokor/README.md`. |
| `local/` | Local regtest stack: `docker-compose.yml`, `zakura-regtest.toml`, `s-nomp/Dockerfile`, `s-nomp-entrypoint.sh`, and the Stratum test client `scripts/stratum_probe.py`. Details in `local/README.md`. |
| `scripts/verify-package.sh` | Local checks for the package files. Does not install on an Umbrel. |
| `scripts/build-s-nomp-image.sh` | Multi-arch (amd64 + arm64) `docker buildx` script to publish `ghcr.io/karpuzmining/zokor-s-nomp:749658d`. |

## Run the local regtest stack

The local stack runs Zakura on a fresh regtest chain, with Redis and s-nomp. It is not an Umbrel app. Do not run it on an Umbrel.

Requirements: Docker with the Compose plugin, Python 3 (with PyYAML for `scripts/verify-package.sh`), and `curl`.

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

Run the Stratum test client against port 3334 to verify share acceptance and block production:

```bash
python3 scripts/stratum_probe.py --port 3334 --mode bad
python3 scripts/stratum_probe.py --port 3334 --mode solve --count 2
```

Stop the stack:

```bash
sudo docker compose down
```

## Configuration and payout address

No payout address, pool user string, key, or wallet secret is built into the package.

1. The operator opens the dashboard and enters a transparent mainnet address on the Setup tab.
2. The portal accepts only `t1` or `t3` addresses: 35 base58 characters, with a valid base58check checksum and a mainnet transparent prefix. Testnet (`tm`), shielded (`zs1`), and Unified Addresses (`u1`) are rejected, and so is a pool username such as an address followed by `.worker1`.
3. The portal saves the address to `data/payout-address`.
4. Until that file holds a valid address, neither Zakura nor s-nomp runs. The dashboard shows "Set your payout address to start".
5. Saving a different valid address restarts both the node and the pool.

The upstream s-nomp entrypoint has fallback pool addresses. They are not used: `POOL_ADDRESS` is always set from the saved file, and `s-nomp-entrypoint.sh` exits if it is empty.

For the local regtest stack, the payout address comes from `MINER_ADDRESS` in `local/.env`, which is ignored by git.

## Storage mode

The Setup tab offers two Zakura storage modes:

- **Full (archive)** is the default. The node keeps every historic block. Plan for 300+ GB of free SSD space.
- **Pruned** sets Zakura `storage_mode` to `pruned` (`ZAKURA_STATE__STORAGE_MODE=pruned`). The node keeps consensus state and raw transactions for the default and minimum mainnet retention of 10,000 blocks. Plan for about 12-20 GB. Pruned nodes still serve `getblocktemplate` and `submitblock` for solo mining. Historic `getrawtransaction` lookups below the retention window are not available.

The portal saves the choice to `data/storage-mode`. Missing or invalid values are treated as archive, so existing installs stay on full storage until the operator changes the setting.

Switching an existing full node to pruned is one-way: Zakura deletes historic transaction data, and a pruned database cannot be reopened as archive. The dashboard warns and requires an explicit confirmation. Switching pruned back to Full wipes the chain cache and requires confirmation, because the node must sync from genesis again.

This release does not download a Zakura pruned snapshot. Snapshot bootstrap would start the node near the tip from Zakura's published ~12 GiB archive, but that trusts the published snapshot, needs about twice that disk while the download and extract overlap, and needs `zstd`, which the pinned Zakura 1.11.1 image does not include. A pruned node in this release still syncs from genesis, then stays near the pruned disk size.

## Dashboard

| Tab | What it shows |
|-----|---------------|
| Overview | Node state, node height, sync progress, pool hashrate with a history chart, the best share, workers online, blocks found, node details (height, headers, estimated tip, verified progress, peers, difficulty, version), the Stratum URLs, and recent blocks found. |
| Miners | Accepted shares, rejected shares, pool hashrate, and the workers in the latest stats window, with each worker's recent and total share counts, assigned difficulty and best share. |
| Connect | Stratum URL, low difficulty Stratum URL, username (your payout address), username with an optional worker name, and password (`x`, not checked), each with a copy button, plus connection steps. |
| Setup | Payout address form, Full or Pruned storage with disk estimates, confirmation for one-way or resync switches, the saved address and storage mode, node and pool state, and notes on what happens after saving. |

Best share is the highest difficulty that an accepted share actually reached, in the same units as the share difficulty (64 on the ASIC port). s-nomp computes this value for every share (shareDiff) but only stores the difficulty assigned to the miner. A small recorder added by scripts/s-nomp-entrypoint.sh listens for accepted shares and keeps the best value overall and per worker in data/best-share/best.json, so it survives restarts and updates. The portal reads that file and returns it as pool.best_share and workers[].best_share in /api/status. Before the first accepted share, the dashboard shows an empty state. Rejected shares are not counted.

The worker table shows accepted and rejected shares for the five minutes before the latest pool stats. It also shows accepted and rejected totals for each worker. The same entrypoint script records these totals in data/best-share/worker-totals.json, with a backup copy, starting when the updated pool first runs. The dashboard shows that start date. The portal returns the counts as workers[].total_shares and workers[].total_invalid, and the start time as pool.worker_totals_since, in /api/status.

Node status comes from the Zakura RPC. Pool and worker statistics come from Redis. When a source cannot be read, the dashboard shows an empty state instead of numbers. Worker names are shown without the payout address part.

## Testing

Package checks:

```bash
bash scripts/verify-package.sh
python3 -m unittest discover -s karpuz-zokor/portal/tests -v
```

`scripts/verify-package.sh` checks the store and app manifests, the compose file, shell syntax, that the packaged s-nomp entrypoint matches the local one, scans the package for addresses, keys, and emojis, checks the dashboard files, icon, and gallery, runs the portal unit tests (address validation, CSRF protection, storage mode validation and confirmation, regtest node status, and hashrate stats correction), and tests the `hooks/pre-start` hook including multi-store selection. It needs Docker Compose for `docker compose config`.

## Known limitations

- **Zakura 1.11.1 end of support.** The Zakura v1.11.1 release notes state that mainnet support ends at block 3,773,636 (around January 10-11, 2027). Zokor will need a manifest/compose update as soon as a newer Zakura release ships.
- **No mainnet block found yet.** Mainnet sync, Stratum connections, share acceptance, and dashboard hashrate reporting have been tested on umbrelOS 2.0 (x86_64) with a real Equihash miner, and full block submission has been verified on regtest, but a mainnet block has not yet been found with Zokor.
- **ARM64 runtime not yet tested on hardware.** The s-nomp image builds for both `linux/amd64` and `linux/arm64`, and Zakura 1.11.1 is multi-arch, but live Umbrel testing so far has been on x86_64.
- **Node 10 pool runtime.** s-nomp is built with Node 10.24.1, because its native Equihash module does not work with newer Node versions. Node 10 is past end of life.
- **Redis has no volume.** Pool statistics are lost when the Redis container is removed.
- **Transparent payouts only.** Only `t1` and `t3` payout addresses are accepted.
- **Mobile layout polish.** On narrow (390 px) viewports, the Overview tab still has minor horizontal overflow.

## Security notes

- Never commit wallet addresses, pool user strings, private keys, seeds, viewing keys, or other wallet secrets. `local/.env` is ignored by git.
- The payout address is chosen by the operator in the dashboard. Nothing in the package sets one.
- `POST /api/payout` requires `Content-Type: application/json`, the custom header `X-Zokor-Request: 1` (forcing a CORS preflight on cross-origin browser requests), and rejects cross-site `Sec-Fetch-Site` values and `Origin: null`.
- `POST /api/storage` uses the same JSON content type, `X-Zokor-Request: 1` header, and cross-site checks as payout updates. Destructive storage switches also require `confirm: true`.
- Access control to the dashboard itself relies on Umbrel's app gateway authentication.
- Zakura RPC has cookie authentication off and is not published on the host. It is reachable only on the app's internal `mining` network.
- `REGTEST_SHARE_CHECK` relaxes share checks and must never be enabled outside local regtest. The Umbrel package sets it to `"0"`.
- Solo mining pays the coinbase directly to the payout address. Use an address from a wallet you control.

## License

Zokor is licensed under the GNU General Public License version 2 (GPL-2.0). See [LICENSE](LICENSE).

GPL-2.0 was chosen because the pool is Valargroup s-nomp, whose `LICENSE` file is GPL-2.0, and its Stratum library `stratum-pool` is GPL-2.0. The s-nomp entrypoint in this repository, `local/s-nomp-entrypoint.sh` and its copy in `karpuz-zokor/scripts/`, contains a verbatim copy of the `generateProgress` function from `stratum-pool/lib/pool.js` and a modified version of it. Parts of the local stack are adapted from Zakura, which is MIT or Apache-2.0, and MIT-licensed code can be included in a GPL-2.0 project.

The bundled Outfit and IBM Plex Mono fonts are under the SIL Open Font License 1.1. Other components keep their own licenses. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Status

- **Umbrel package:** version 0.2.2. Tested on umbrelOS 2.0 (x86_64) with a real Equihash miner on mainnet; no mainnet block found yet.
- **Local regtest stack:** working (template, Stratum, share acceptance, and block production verified).
- **Pool image:** published from `local/s-nomp/Dockerfile` for `linux/amd64` and `linux/arm64` as `ghcr.io/karpuzmining/zokor-s-nomp:749658d@sha256:d436292a8b567af01d06861825e09713b5f120eb75832f8bf108de861dda96ac` (see `karpuz-zokor/README.md`).
- **Zakura node:** pinned to `zakuracore/zakura:1.11.1` (mainnet support ends at block 3,773,636, around January 10-11, 2027).
