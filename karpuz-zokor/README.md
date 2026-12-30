# Zokor Umbrel package draft: karpuz-zokor

First draft of the Umbrel app for a Zakura Zcash node and solo pool. Modeled on the packaging in the Hydrapool Umbrel store (`karpuz-hydrapool`). Nothing here has been installed on an Umbrel, and no image or release has been published.

Overview of the project, setup, testing, and license: see the [root README](../README.md).

| File | Purpose |
|------|---------|
| `../umbrel-app-store.yml` | Store manifest, id `karpuz`. |
| `umbrel-app.yml` | App manifest. |
| `docker-compose.yml` | `app_proxy`, dashboard (portal), Zakura, Redis, and s-nomp. Mainnet, solo only. |
| `exports.sh` | Exports the stratum and peer ports. |
| `hooks/pre-start` | Copies `portal/` and `scripts/` from the updated store checkout into the app data directory before start, because Umbrel updates do not copy those directories. Leaves `data/` alone. |
| `portal/server.py` | Dashboard server and status API. The operator enters the payout address here. Node status comes from the Zakura RPC, and pool and worker stats from Redis. |
| `portal/static/` | Dashboard pages: `index.html`, `app.css`, `app.js`, `mark.svg`, and the bundled Outfit and IBM Plex Mono fonts (SIL OFL 1.1, see `OFL.txt`). The dashboard uses a charcoal background, the logo cream for text, and the cyan of the logo eye as the accent. `mark.svg` is the favicon and the header mark. |
| `icon.svg`, `icon.png`, `gallery/` | Store icon and dashboard screenshots. `icon.png` is 512x512. The icon is Ryan's zokor logo with its black background replaced by dark charcoal `#1f2124`; the black linework of the artwork is kept. The screenshots use example data and a synthetic payout address, not a real wallet. |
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
| app port 3827 | Dashboard, through `app_proxy` |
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
| s-nomp | `umbrel-zcash-s-nomp:749658d`, built locally from `local/s-nomp`, not published |

Because the s-nomp image is not published, this package cannot be installed from a store yet.

arm64 check on Dec 26, 2026: the Dockerfile downloaded `node-v10.24.1-linux-x64`, so it could not produce an arm64 image. It now selects the Node 10.24.1 tarball for `TARGETARCH`. A local `docker buildx build --platform linux/arm64` on the development box, using qemu user emulation, finished successfully. The image reports `arm64`, runs Node v10.24.1, and its `bignum`, `equihashverify`, and `secp256k1` native modules are AArch64 and load. Started on arm64 against a stand-in unsynced node with no peers, s-nomp applied the sync progress guard and waited without crashing. An amd64 rebuild with the same Dockerfile also succeeded. Neither image was published. An arm64 run with a real node and a multi-arch manifest are still to do.

## Local checks

`bash scripts/verify-package.sh` from the repository root checks the manifests, the compose file, script syntax, the entrypoint copy, and the pre-start hook, scans the package for addresses, keys, and emojis, and runs the portal address tests.

On Dec 26, 2026, on the development box, the packaged portal, Zakura, Redis, and s-nomp were also started directly with `docker run`, using the package scripts and mounts:

- With no saved address, the portal answered, and both supervisors logged that they were waiting for a payout address. Zakura did not start.
- The portal rejected a testnet address and a malformed address, and saved a synthetic `t1` address.
- After the save, Zakura started and logged that miner address, and RPC answered `getblockcount` 0. s-nomp started on Mainnet with `REGTEST_SHARE_CHECK off: stock share checks in use` and the mainnet coin file.
- Saving a synthetic `t3` address restarted both.
- Restarting the Zakura and s-nomp containers started both again with the saved address, and s-nomp kept the stock share checks.
- s-nomp's pool worker crashed and respawned about every 2 seconds while Zakura was at height 0 and not synced: `Daemon is still syncing with network` followed by `Cannot read property 'startingheight' of undefined`. Zakura could not resolve its DNS seed peers from that container on this box.
- Fixed later on Dec 26, 2026: the s-nomp entrypoint now guards that progress logging. Against a real mainnet Zakura at height 0 with no peers, the pool waited and logged `Node is at height 0 and reports no peer height yet (0 peers); pool waits until the node is synced` instead of crashing. See `local/README.md`, section "Sync wait fix". The Zakura DNS seed timeouts on this box are still there.

This was not an Umbrel install.

## Image name and digest plan

Nothing in this plan has been published. Do not push an image until that is approved.

The compose file currently uses the local tag `umbrel-zcash-s-nomp:749658d`. Umbrel cannot pull that name, and Umbrel Home needs every image pinned by digest.

Planned published name, after approval:

`ghcr.io/karpuzmining/zokor-s-nomp:749658d`

Build both architectures from `local/s-nomp/Dockerfile`, with the s-nomp source pinned at `749658d21f30a96358f202eba4e01dd752a11f02`, then publish one multi-arch index that contains `linux/amd64` and `linux/arm64`. Pin the package to that index digest:

```yaml
image: ghcr.io/karpuzmining/zokor-s-nomp:749658d@sha256:<index-digest>
```

The index digest is only known after the image is pushed. A local image ID is not that digest, so do not write a local ID into `docker-compose.yml`.

Local images on the development box on Dec 26, 2026, not published:

| Local tag | Architecture | Local image ID |
|-----------|--------------|----------------|
| `umbrel-zcash-s-nomp:749658d` | amd64 | `sha256:2f4755d5b1e983d2030a29293c2f07382d3bda94dedfa4c3f2b73be534b576af` |
| `umbrel-zcash-s-nomp:749658d-amd64-test` | amd64 | `sha256:90ed144408e798ad2b5d1ff40a17e8bb3fa4315a4081fa673a8d2846f257c73d` |
| `umbrel-zcash-s-nomp:749658d-arm64-test` | arm64 | `sha256:0bd3adee90e9188857e9d2c43e28ff77e3848141d12ee3d0df64901e81534966` |

Already pinned and public:

| Service | Image |
|---------|-------|
| portal | `python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc` |
| zakura | `zakuracore/zakura:1.11.0@sha256:9ef71f74ff7dc8d934fda47f48d3389eb4743b55851985facd0cc51da0de0a5e` |
| redis | `redis:7-alpine@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe` |

Zakura check on Dec 26, 2026: the latest GitHub release is still v1.11.0, published Dec 23, 2026. Its notes say mainnet support lasts until block 3,752,904, around January 4, 2027. Docker Hub `zakuracore/zakura:latest` is the same index digest as `1.11.0`. No newer release was found, so the pin was not changed.
