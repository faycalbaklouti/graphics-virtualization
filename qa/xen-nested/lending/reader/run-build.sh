#!/bin/bash
# Run reader/build.sh in the prep lane's capped, network-less build container.
set -euo pipefail
cd "$(dirname "$0")/.."
exec podman run --rm --cpus 2 --memory 4g --memory-swap 4g --network=none \
  -v "$PWD:$PWD" -w "$PWD" localhost/lending-nested-build:1 reader/build.sh
