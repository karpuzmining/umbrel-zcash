# Zecshade Umbrel package draft: karpuz-zecshade

First draft of the Umbrel app for a Zakura Zcash node and solo pool. Modeled on the packaging in the Hydrapool Umbrel store (`karpuz-hydrapool`). Nothing here has been installed on an Umbrel, and no image or release has been published.

| File | Purpose |
|------|---------|
| `../umbrel-app-store.yml` | Store manifest, id `karpuz`. |
| `umbrel-app.yml` | App manifest. |
| `docker-compose.yml` | `app_proxy`, setup portal, Zakura, Redis, and s-nomp. Mainnet, solo only. |
| `exports.sh` | Exports the stratum and peer ports. |
| `hooks/pre-start` | Copies `portal/` and `scripts/` from the updated store checkout into the app data directory before start, because Umbrel updates do not copy those directories. Leaves `data/` alone. |
| `portal/server.py` | Dashboard server and status API. The operator enters the payout address here. Node status comes from the Zakura RPC, and pool and worker stats from Redis. |
| `portal/static/` | Dashboard pages: `index.html`, `app.css`, `app.js`, `mark.svg`, and the bundled Outfit and IBM Plex Mono fonts (SIL OFL 1.1, see `OFL.txt`). |
| `icon.svg`, `icon.png`, `gallery/` | Store icon and dashboard screenshots. The screenshots use example data only. |
| `scripts/run-zakura.sh` | Starts Zakura only after a payout address is saved, and restarts it when the address changes. |
| `scripts/run-s-nomp.sh` | Same for s-nomp. |
| `scripts/s-nomp-entrypoint.sh` | Copy of `local/s-nomp-entrypoint.sh`. `scripts/verify-package.sh` checks that the two match. |

## Payout address

No payout address, pool user string, key, or Wi-Fi default is in the package.

1. The operator opens the app and enters a transparent mainnet address (`t1` or `t3`).
2. The portal checks the base58 checksum and saves the address to `data/payout-address`. Testnet, shielded, and Unified Addresses are rejected. Shielded and Unified Address payouts come later.
3. `run-zakura.sh` and `run-s-nomp.sh` wait for that file. Until it holds a valid address, neither Zakura nor s-nomp runs. Zakura gets the address as `ZAKURA_MINING__MINER_ADDRESS`, and s-nomp as `POOL_ADDRESS`.
4. Saving a different address restarts both.

The upstream s-nomp entrypoint has fallback pool addresses. They are not used, because `POOL_ADDRESS` is always set from the saved file and `s-nomp-entrypoint.sh` exits if it is empty.

## Networks and ports

| Host port | Service |
|-----------|---------|
| app port 3827 | Setup page, through `app_proxy` |
| 45333 | Stratum, difficulty 64 |
| 45334 | Stratum, difficulty 0.000125 |
| 8233 | Zcash peer port |

RPC port 8232 is not published. It is reachable only on the app's internal `mining` network, which the portal joins so it can read node status and Redis stats. Cookie auth is off because s-nomp connects without credentials.

`REGTEST_SHARE_CHECK` is `"0"` in this package, so s-nomp uses the stock mainnet share checks. The regtest share check stays in the local stack only.

## Images

| Service | Image |
|---------|-------|
| portal | `python:3.12-alpine` pinned by digest, multi-arch |
| zakura | `zakuracore/zakura:1.11.0` pinned by index digest, amd64 and arm64 |
| redis | `redis:7-alpine` pinned by digest, multi-arch |
| s-nomp | `umbrel-zcash-s-nomp:749658d`, built locally from `local/s-nomp`, not published, amd64 only |

Because the s-nomp image is not published, this package cannot be installed from a store yet.

## Local checks

`bash scripts/verify-package.sh` from the repository root checks the manifests, the compose file, script syntax, the entrypoint copy, and the pre-start hook, scans the package for addresses, keys, and emojis, and runs the portal address tests.

On Dec 26, 2026, on the development box, the packaged portal, Zakura, Redis, and s-nomp were also started directly with `docker run`, using the package scripts and mounts:

- With no saved address, the portal answered, and both supervisors logged that they were waiting for a payout address. Zakura did not start.
- The portal rejected a testnet address and a malformed address, and saved a synthetic `t1` address.
- After the save, Zakura started and logged that miner address, and RPC answered `getblockcount` 0. s-nomp started on Mainnet with `REGTEST_SHARE_CHECK off: stock share checks in use` and the mainnet coin file.
- Saving a synthetic `t3` address restarted both.
- Restarting the Zakura and s-nomp containers started both again with the saved address, and s-nomp kept the stock share checks.
- s-nomp's pool worker crashed and respawned about every 2 seconds while Zakura was at height 0 and not synced: `Daemon is still syncing with network` followed by `Cannot read property 'startingheight' of undefined`. Zakura could not resolve its DNS seed peers from that container on this box.

This was not an Umbrel install.
