#!/bin/bash
# Build components in order; record the overall exit status for monitoring.
# usage: run-chain.sh NAME COMPONENT...
set -euo pipefail
. "$(dirname "$0")/lib.sh"
name=$1; shift
mkdir -p "$L/logs"
rc=0
for c in "$@"; do
  "$B/bin/build-component.sh" "$c" || { rc=$?; log "$c failed rc=$rc"; break; }
done
echo "$rc" > "$L/logs/chain-$name.rc"
exit "$rc"
