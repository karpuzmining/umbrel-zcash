# Third-party notices

Zokor is licensed under the GNU General Public License version 2 (GPL-2.0). See `LICENSE`.

Zokor builds on, adapts, or bundles the components below. Each keeps its own license. This file records what was checked on Dec 28, 2026.

## Pool

| Component | Version | License | How Zokor uses it |
|-----------|---------|---------|-------------------|
| Valargroup s-nomp, https://github.com/valargroup/s-nomp | commit `749658d21f30a96358f202eba4e01dd752a11f02` | GPL-2.0 | Built into the s-nomp image by `local/s-nomp/Dockerfile`, which downloads the source at build time. The source is not stored in this repository. |
| Valargroup node-stratum-pool, https://github.com/valargroup/node-stratum-pool | commit `c1ef172f9db594552b0cfb5bbbfeb1cd3e90dfe1` | GPL-2.0 | Dependency of s-nomp, installed into the s-nomp image. |

Notes:

- The `LICENSE` file of Valargroup s-nomp at the pinned commit is the GNU General Public License version 2. Its `package.json` and `README.md` say MIT, which conflicts with that file. This project treats s-nomp as GPL-2.0, following the `LICENSE` file and the GPL-2.0 license of `stratum-pool`.
- `local/s-nomp-entrypoint.sh` and `karpuz-zokor/scripts/s-nomp-entrypoint.sh` contain a verbatim copy of the `generateProgress` function from `stratum-pool/lib/pool.js`, used to recognize the stock code, and a modified version of that function, the sync progress guard. They also change share checks in `stratum-pool/lib/jobManager.js` when `REGTEST_SHARE_CHECK=1`.
- `local/s-nomp/Dockerfile` follows the build steps of the s-nomp `Dockerfile.arch`.
- The npm dependencies installed into the s-nomp image are mostly under permissive licenses such as MIT, ISC, BSD, and Apache-2.0. Their license files are included in the image under `/app/node_modules`.

When the s-nomp image is distributed, the GPL-2.0 requires that recipients also receive the corresponding source code, or a written offer for it, including the changes Zokor makes at startup.

## Adapted from Zakura

| Component | Version | License | How Zokor uses it |
|-----------|---------|---------|-------------------|
| Zakura, https://github.com/zakura-core/zakura | v1.11.0 | MIT or Apache-2.0 | `local/docker-compose.yml` is adapted from Zakura v1.11.0 `docker/mining/docker-compose.yml`. `local/s-nomp-entrypoint.sh` is based on Zakura v1.11.0 `docker/mining/s-nomp-entrypoint.sh`. The node runs from the published image `zakuracore/zakura:1.11.0`. |

## Services pulled as container images

| Component | Image | License |
|-----------|-------|---------|
| Redis | `redis:7-alpine` | The image used in testing ran Redis 7.4.12. Since Redis 7.4, Redis is offered under the Redis Source Available License v2 (RSALv2) or the Server Side Public License v1 (SSPLv1). Redis runs as a separate service and talks to s-nomp and the dashboard over the network. |
| Python | `python:3.12-alpine` | Python is under the Python Software Foundation License. Alpine packages keep their own licenses. |
| Ubuntu | `ubuntu:22.04`, base of the s-nomp image | Ubuntu packages keep their own licenses. |
| Node.js | 10.24.1, installed in the s-nomp image | MIT |

## Fonts

| Component | Files | License |
|-----------|-------|---------|
| Outfit | `karpuz-zokor/portal/static/outfit.ttf` | SIL Open Font License 1.1 |
| IBM Plex Mono | `karpuz-zokor/portal/static/plex-mono.ttf`, `karpuz-zokor/portal/static/plex-mono-medium.ttf` | SIL Open Font License 1.1 |

The font license text and copyright notices are in `karpuz-zokor/portal/static/OFL.txt`.
