#!/bin/bash
# Round 2 payload-equality check of the published repositories against the
# guest lane's current outputs (bin/check/payload-equality.sh), in the pkg
# lane's Fedora 41 builder image, which has cpio, with no network.
set -euo pipefail
. "$(dirname "$0")/lib.sh"
G=$RUN_DIR/guest
podman image inspect "$PKG_IMG" --format 'image {{.Id}}'
podman run --rm --network=none "${CAPS[@]}" -e KVER="$KVER" -v "$L/bin/check:/check:ro" \
  -v "$L/repo:/repo:ro" -v "$L/repo.SHA256SUMS:/repo.SHA256SUMS:ro" \
  -v "$G/kernel:/gk:ro" -v "$G/mesa:/gm:ro" "$PKG_IMG" bash /check/payload-equality.sh
