# umbrel-zcash

Zecshade: Umbrel app for a Zcash node and solo mining pool.

Status: early development. The repository holds a local regtest stack and a first draft of the Umbrel package. Nothing here has been installed on an Umbrel.

## Defaults

These hold unless changed:

- Zakura only, as the Zcash node.
- Solo mining only.
- Transparent payouts first. Shielded and Unified Address payouts come later.

## Layout

| Path | Purpose |
|------|---------|
| `PROJECT.md` | Work plan. Stands in for a GitHub Project board until the token can create one. |
| `local/` | Local regtest stack: Zakura 1.11.0, Redis, and Valargroup s-nomp. See `local/README.md`. |
| `umbrel-app-store.yml` | Umbrel app store manifest. |
| `karpuz-zecshade/` | Umbrel app package draft: `umbrel-app.yml`, `docker-compose.yml` with `app_proxy`, `exports.sh`, `hooks/pre-start`, setup portal, and start scripts. See `karpuz-zecshade/README.md`. |
| `scripts/verify-package.sh` | Local checks for the package files. Does not install on an Umbrel. |

## Safety

- No wallet addresses, pool user strings, private keys, or Wi-Fi defaults belong in this repository. The payout address is an environment variable that the operator sets.
- The local stack binds RPC, stratum, and the pool page to 127.0.0.1.
