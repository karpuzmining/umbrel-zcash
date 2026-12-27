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
  - Done on Dec 26, 2026 for getblocktemplate, stratum connect, and one accepted share. The accepted share needed the local-only regtest share check. The share did not produce a block. Evidence: `local/README.md`, section "Test run".
- [ ] Package as an Umbrel app, using the Hydrapool Umbrel store (`hydrapool-umbrel-store`) as the packaging reference: `umbrel-app-store.yml`, `umbrel-app.yml`, `docker-compose.yml` with `app_proxy`, `exports.sh`, and hooks.
  - Pin images by digest and publish multi-arch images (amd64 and arm64) for Umbrel Home.
  - The operator enters the payout address in the app. No address is baked into the package.
- [ ] Track Zakura releases. v1.11.0 mainnet support ends around Jan 4, 2027 (block 3,752,904). Move to the release that extends support before then.
- [ ] Transparent payouts first. Shielded and Unified Address payouts later.
- [ ] Testnet run with a real Equihash miner, after the regtest path works.

## Notes

- s-nomp checks Equihash (200, 9) solutions. Zakura regtest uses (48, 5) solutions and disables proof of work, so regtest share acceptance needs the local-only check in `local/s-nomp-entrypoint.sh`.
- Zakura's mining compose pins Valargroup s-nomp at 749658d21f30a96358f202eba4e01dd752a11f02.
