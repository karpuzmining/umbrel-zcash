# Contributing

Thanks for your interest in Zokor, an Umbrel app for a Zcash node and solo mining pool.

## License

Zokor is licensed under the GNU General Public License version 2. By contributing, you agree that your contributions are licensed under GPL-2.0. See `LICENSE` and `THIRD_PARTY_NOTICES.md`.

## Before you start

- Read `README.md` for the architecture, the local regtest stack, and the current status.
- `PROJECT.md` tracks the open work.

## Never commit secrets

Do not commit wallet addresses, pool user strings, private keys, seeds, viewing keys, or other wallet secrets. `local/.env` is ignored by git. For local tests, use the published Zakura regtest example address listed in `local/.env.example`, or a synthetic address. Do not copy code from projects whose license does not allow it.

## Checks

Run the package checks from the repository root:

```bash
bash scripts/verify-package.sh
```

Run the portal address tests:

```bash
python3 -m unittest discover -s karpuz-zokor/portal/tests -v
```

To test mining locally, run the regtest stack as described in `README.md`, section "Run the local regtest stack", and submit test shares with `local/scripts/stratum_probe.py`.

`local/s-nomp-entrypoint.sh` and `karpuz-zokor/scripts/s-nomp-entrypoint.sh` must stay identical. `scripts/verify-package.sh` checks this.

## Changes

- Keep changes focused, and describe what you changed and how you tested it.
- Update `README.md` or the README in `local/` or `karpuz-zokor/` when behavior, commands, or limitations change.
- Keep `REGTEST_SHARE_CHECK` off outside local regtest.
- Do not publish images, install on an Umbrel, or change repository visibility as part of a contribution unless the maintainer has agreed.
