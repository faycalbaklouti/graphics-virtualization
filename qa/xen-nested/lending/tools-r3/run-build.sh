#!/bin/bash
# Run tools-r3/build-tools.sh in the prep lane's capped, network-less build container.
set -euo pipefail
cd "$(dirname "$0")/.."
img=localhost/lending-nested-build:1
exec podman run --rm --cpus 6 --memory 12g --memory-swap 12g --network=none \
  -e BUILD_IMAGE_ID="$(podman image inspect --format '{{.Id}}' "$img")" \
  -v /srv/qubes-lab/runs/lending.QfgOPc8i/src:/srv/qubes-lab/runs/lending.QfgOPc8i/src:ro -v "$PWD:$PWD" -w "$PWD" \
  "$img" tools-r3/build-tools.sh
