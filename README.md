# umbrel-zcash

Umbrel app for a Zcash node and solo mining pool.

Status: early development. The repository holds a local regtest stack only. There is no Umbrel package yet, and nothing here has been installed on an Umbrel.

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

## Safety

- No wallet addresses, pool user strings, private keys, or Wi-Fi defaults belong in this repository. The payout address is an environment variable that the operator sets.
- The local stack binds RPC, stratum, and the pool page to 127.0.0.1.
