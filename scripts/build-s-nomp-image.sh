#!/usr/bin/env bash
# Build and push the multi-arch (amd64 + arm64) zokor-s-nomp image to GHCR.
# Requires: docker buildx and a prior 'docker login ghcr.io' with write:packages.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IMAGE="ghcr.io/karpuzmining/zokor-s-nomp:749658d"
SRC_REF="https://github.com/valargroup/s-nomp.git#749658d21f30a96358f202eba4e01dd752a11f02"

BUILDER="${BUILDX_BUILDER:-zokor-multiarch}"
if ! docker buildx inspect "${BUILDER}" >/dev/null 2>&1; then
  docker buildx create --name "${BUILDER}" --driver docker-container --bootstrap
fi

META="$(mktemp)"
trap 'rm -f "${META}"' EXIT

docker buildx build \
  --builder "${BUILDER}" \
  --platform linux/amd64,linux/arm64 \
  --file "${ROOT}/local/s-nomp/Dockerfile" \
  --build-context "s-nomp-src=${SRC_REF}" \
  --tag "${IMAGE}" \
  --metadata-file "${META}" \
  --push \
  "${ROOT}/local/s-nomp"

DIGEST="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["containerimage.digest"])' "${META}")"
echo "Pushed: ${IMAGE}@${DIGEST}"
