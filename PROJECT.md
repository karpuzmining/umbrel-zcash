# Project plan

Work plan for the Umbrel Zcash node and pool project.

A GitHub Project board could not be created with the current token:

```
Resource not accessible by personal access token (createProjectV2)
```

Creating issues also failed with HTTP 403 because the token does not have Issues permission. This file tracks the work until a board can be created.

## Defaults

Unless changed:

- Zakura only.
- Solo only.
- Transparent payouts first. Shielded and Unified Address payouts later.

## Plan

- [x] Local regtest stack: Zakura node + Redis + Valargroup s-nomp, placeholder payout address, confirm getblocktemplate, stratum connect, one accepted share.
  - Done on Dec 26, 2026 for getblocktemplate, stratum connect, and one accepted share. The accepted share needed the local-only regtest share check. A submitted share now produces blocks on the regtest node: `getblockcount` went from 0 to 1, then to 2. Evidence: `local/README.md`, section "Block test run".
- [ ] Package as an Umbrel app, using the Hydrapool Umbrel store (`hydrapool-umbrel-store`) as the packaging reference: `umbrel-app-store.yml`, `umbrel-app.yml`, `docker-compose.yml` with `app_proxy`, `exports.sh`, and hooks.
  - Started on Dec 26, 2026: draft package in `karpuz-zokor/`, with a setup portal where the operator enters the payout address. No address is baked into the package. Zakura and Redis are pinned by digest. Local checks are in `scripts/verify-package.sh`. Not installed on an Umbrel.
  - Dec 26, 2026: the app folder and id were `karpuz-zecshade`, displayed as Zecshade. The setup page is replaced by a dashboard with Overview, Miners, Connect, and Setup tabs. The portal joins the `mining` network so it can read Zakura RPC and Redis stats.
  - Dec 27, 2026: renamed to Zokor, with the app folder and id `karpuz-zokor`. The dashboard uses the cool navy blueprint look and a line-drawn zokor icon, and the store icon and gallery screenshots are the matching Zokor versions. Branch `ui-zokor`, pushed to origin; not merged into `main`.
  - Still open: publish the s-nomp image for amd64 and arm64, and pin it by digest for Umbrel Home. On Dec 26, 2026 the s-nomp Dockerfile was changed to pick the Node 10.24.1 build for the target architecture, and a local arm64 build succeeded under emulation. Nothing was published.
  - Fixed on Dec 26, 2026: s-nomp worker crash loop while the mainnet node is not synced (`Cannot read property 'startingheight' of undefined`). See `local/README.md`, section "Sync wait fix".
  - Still open: on the development box, a mainnet Zakura container logs DNS timeouts for its seed peers and stays at height 0 with no peers.
- [ ] Track Zakura releases. v1.11.0 mainnet support ends around Jan 4, 2027 (block 3,752,904). Move to the release that extends support before then.
  - Checked on Dec 26, 2026: the latest Zakura release is still v1.11.0. No newer release extends mainnet support, so the package pin stays at 1.11.0.
- [ ] Transparent payouts first. Shielded and Unified Address payouts later.
- [ ] Testnet run with a real Equihash miner, after the regtest path works.

## Notes

- s-nomp checks Equihash (200, 9) solutions. Zakura regtest uses (48, 5) solutions and disables proof of work, so regtest share acceptance needs the local-only check in `local/s-nomp-entrypoint.sh`.
- Zakura's mining compose pins Valargroup s-nomp at 749658d21f30a96358f202eba4e01dd752a11f02.
- nickpio/umbrel-zcash v0.1.28 is a useful reference for the node dashboard and Zakura release updates, but it has no pool, its published image is amd64 only, and its license is PolyForm Noncommercial 1.0.0, so do not copy its code.
- Default Zakura regtest never activates NU5, and s-nomp writes the NU5 header commitment, so the local stack activates NU5 and NU6 at height 1. See `local/README.md`.
