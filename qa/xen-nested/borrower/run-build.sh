#!/bin/bash
# Run borrower/build-initrd.sh in the capped, network-less build container.
set -euo pipefail
cd "$(dirname "$0")/.."
exec podman run --rm --cpus 6 --memory 12g --memory-swap 12g --network=none \
  -v "$PWD:$PWD" -w "$PWD" localhost/lending-nested-build:1 borrower/build-initrd.sh
