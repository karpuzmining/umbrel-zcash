# Zokor Umbrel package: karpuz-zokor

Umbrel community store app for a Zakura Zcash full node and solo mining pool.

Overview of the project, install steps, testing, and license: see the [root README](../README.md).

| File | Purpose |
|------|---------|
| `../umbrel-app-store.yml` | Store manifest, id `karpuz-zokor` (distinct from `karpuz` used by `hydrapool-umbrel-store` so both community stores can coexist in umbrelOS). |
| `umbrel-app.yml` | App manifest (app id `karpuz-zokor`, version `0.2.2`). |
| `docker-compose.yml` | `app_proxy`, dashboard (portal), Zakura, Redis, and s-nomp. Mainnet, solo only. |
| `exports.sh` | Exports the stratum and peer ports. |
| `hooks/pre-start` | Copies `portal/` and `scripts/` from the matching or newest store checkout into the app data directory before start, because Umbrel updates do not copy those directories. Leaves `data/` alone. |
| `portal/server.py` | Dashboard server and status API. The operator enters the payout address here (`POST /api/payout` requires `application/json` and `X-Zokor-Request: 1`) and chooses Full or Pruned storage (`POST /api/storage`, same request checks). Node status comes from Zakura RPC, and pool/worker stats from Redis. |
| `portal/static/` | Dashboard pages: `index.html`, `app.css`, `app.js`, `mark.svg`, and the bundled Outfit and IBM Plex Mono fonts (SIL OFL 1.1, see `OFL.txt`). |
| `icon.svg`, `icon.png`, `gallery/` | Store icon (`512x512`) and dashboard screenshots (`1440px` wide, synthetic data only). |
| `scripts/run-zakura.sh` | Starts Zakura only after a payout address is saved, applies the saved storage mode, and restarts the node when the address or storage mode changes. Switching pruned back to archive wipes the chain cache. |
| `scripts/run-s-nomp.sh` | Same for s-nomp. Waits for Zakura RPC before starting. Restarts the pool when the address or storage mode changes, or when stratum ports remain unavailable while the node is synced. The pool still waits until the node is synced before it hands out work. |
| `scripts/s-nomp-entrypoint.sh` | Copy of `local/s-nomp-entrypoint.sh`. `scripts/verify-package.sh` checks that the two match. |

## Payout address

No payout address, pool user string, key, or wallet secret is in the package.

1. The operator opens the app and enters a transparent mainnet address (`t1` or `t3`).
2. The portal checks the base58check checksum and saves the address to `data/payout-address`. Testnet, shielded, and Unified Addresses are rejected.
3. `run-zakura.sh` and `run-s-nomp.sh` wait for that file. Until it holds a valid address, neither Zakura nor s-nomp runs. Zakura gets the address as `ZAKURA_MINING__MINER_ADDRESS`, and s-nomp as `POOL_ADDRESS`.
4. Saving a different address restarts both.

## Storage mode

The default is Full (archive). The operator can choose Pruned on the Setup tab. The portal saves `archive` or `pruned` to `data/storage-mode`. `run-zakura.sh` sets `ZAKURA_STATE__STORAGE_MODE` from that file and records the applied mode in `data/storage-applied`.

Pruned mode uses Zakura's default mainnet retention of 10,000 blocks and needs about 12-20 GB instead of 300+ GB. It is one-way. Returning to Full wipes `data/zakura` and resyncs from genesis. Both switches that change an existing chain require confirmation in the dashboard. This package does not download a Zakura snapshot.

The upstream s-nomp entrypoint has fallback pool addresses. They are not used, because `POOL_ADDRESS` is always set from the saved file and `s-nomp-entrypoint.sh` exits if it is empty.

## Networks and ports

| Host port | Service |
|-----------|---------|
| app port 3827 | Dashboard, through `app_proxy` |
| 45333 | Stratum, difficulty 64 |
| 45334 | Stratum, difficulty 0.000125 |
| 8233 | Zcash peer port |

RPC port 8232 is not published. It is reachable only on the app's internal `mining` network, which the portal joins so it can read node status and Redis stats. Cookie auth is off because s-nomp connects without credentials.

`REGTEST_SHARE_CHECK` is `"0"` in this package, so s-nomp uses the stock mainnet share checks. The regtest share check stays in the local stack only.

## Images

Published multi-arch image for the pool service:

`ghcr.io/karpuzmining/zokor-s-nomp:749658d`

Built from `local/s-nomp/Dockerfile` for `linux/amd64` and `linux/arm64`, with the Valargroup s-nomp source pinned at `749658d21f30a96358f202eba4e01dd752a11f02` (full GPL-2.0 source included in `/app` inside the image and build files in this repository). `karpuz-zokor/docker-compose.yml` pins the multi-arch index digest:

```yaml
image: ghcr.io/karpuzmining/zokor-s-nomp:749658d@sha256:d436292a8b567af01d06861825e09713b5f120eb75832f8bf108de861dda96ac
```

To rebuild it, run the **Build and push zokor-s-nomp** workflow manually with `workflow_dispatch`, then update `karpuz-zokor/docker-compose.yml` to the real index digest it prints. Never write a local image ID or a placeholder digest into `docker-compose.yml`.

Already pinned and public:

| Service | Image |
|---------|-------|
| portal | `python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc` |
| zakura | `zakuracore/zakura:1.11.1@sha256:d163c6e1e32cc0508dbcca6a3ea2efedfa1d3f86c566e04f3ab6d5ab52c8ee45` |
| redis | `redis:7-alpine@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe` |

Zakura v1.11.1 mainnet support lasts until block 3,773,636 (around January 10-11, 2027).
