# Shared settings for the pkg lane drivers. Source it from bash scripts that
# already run with `set -euo pipefail`.
RUN_DIR=/srv/qubes-lab/runs/lending.QfgOPc8i
# The builder (scripts, builderv2 checkout, build image) is the pkg lane's.
# Another lane builds into its own directory with LANE_DIR=<dir>; its sources,
# outputs, evidence and dependency images are then its own.
B=$RUN_DIR/pkg/builder
L=${LANE_DIR:-$RUN_DIR/pkg}
LANE=$(basename "$L")
QB=$B/qubes-builderv2
IMG=localhost/lending-pkg-rpmbuild
# Release marker for every package built here: stock NEVR plus a dist tag that
# sorts above the stock ".fc41" build of the same version (see builder/README.md).
DIST_TAG=${DIST_TAG:-virtgpulab0.fc41}
CPUS=${CPUS:-6}
MEM=${MEM:-12g}
# Maintainer whose signed tag must cover every component (builderv2
# example-configs/qubes-os-r4.3.yml, "marmarek").
MAINTAINER=0064428F455451B3EBE78A7F063938BA42CFA724

# Component table: name, git tag, specs (from each component's .qubesbuilder).
declare -A TAG=(
  [qubes-vmm-xen]=v4.19.6-7
  [qubes-linux-kernel]=v7.3.7-1-latest
  [qubes-core-libvirt]=v10.5.0-3
  [qubes-core-admin]=v4.3.53
)

log() { printf '[%s] %s\n' "$(date -u +%FT%TZ)" "$*"; }

# Every container of this lane: rootless, capped, removed afterwards.
prun() { podman run --rm --cpus "$CPUS" --memory "$MEM" "$@"; }
