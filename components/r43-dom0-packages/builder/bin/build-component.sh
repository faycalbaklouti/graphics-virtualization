#!/bin/bash
# Stock rebuild of one Qubes R4.3 dom0 component (see builder/README.md).
# usage: build-component.sh COMPONENT
# Steps, each logged with its exact command line and exit status:
#   clone    git clone --shared of the read-only upstream clone, detached at the tag
#   fetch    (network) tag verification + verified sources, builderv2 scripts
#   srpm     (--network=none) rendered specs + source RPMs
#   per spec: builddep (network, committed as an image), rpmbuild (--network=none),
#             then the RPMs join builder-local for later components
set -euo pipefail
. "$(dirname "$0")/lib.sh"
comp=$1
tag=${TAG[$comp]}
EV=$L/evidence; LG=$EV/build-logs; mkdir -p "$LG" "$L/distfiles/$comp" "$L/srpm/$comp" "$L/rpms/$comp" "$L/local-repo"

run_step() {
  local name=$1 log=$2; shift 2
  local t0; t0=$(date -u +%FT%TZ)
  printf '$ %s\n' "$*" > "$log"
  local rc=0
  "$@" >> "$log" 2>&1 || rc=$?
  printf '# exit status %s at %s\n' "$rc" "$(date -u +%FT%TZ)" >> "$log"
  printf '%-20s %-28s rc=%-3s start=%s end=%s log=%s\n' "$comp" "$name" "$rc" "$t0" "$(date -u +%FT%TZ)" "${log#"$L"/}" >> "$EV/build-steps.txt"
  return "$rc"
}

# clone
if [ ! -d "$L/src/$comp" ]; then
  git clone -q --shared --no-checkout "$RUN_DIR/src/$comp" "$L/src/$comp"
  git -C "$L/src/$comp" remote set-url origin "$(git -C "$RUN_DIR/src/$comp" remote get-url origin)"
  git -C "$L/src/$comp" checkout -q --detach "$tag"
fi
log "$comp: HEAD $(git -C "$L/src/$comp" rev-parse HEAD) ($(git -C "$L/src/$comp" describe --tags --always))"

common=(-v "$QB/qubesbuilder/plugins:/plugins:ro" -v "$B/bin:/lane-bin:ro"
        -v "$RUN_DIR/src/$comp:$RUN_DIR/src/$comp:ro")

# fetch (skipped when the verified sources are already present)
if [ ! -s "$L/distfiles/$comp/SHA256SUMS.lane" ]; then
  run_step fetch "$LG/$comp-fetch.log" prun "${common[@]}" \
    -v "$L/src/$comp:/builder/src/$comp" -v "$L/distfiles/$comp:/distfiles" \
    "$IMG" /lane-bin/fetch-in-container.sh "$comp" "$tag" "$MAINTAINER"
fi

# source RPMs
rm -rf "$L/srpm/$comp"; mkdir -p "$L/srpm/$comp"
run_step srpm "$LG/$comp-srpm.log" prun --network=none "${common[@]}" \
  -v "$L/src/$comp:/src/$comp:ro" -v "$L/distfiles/$comp:/distfiles:ro" -v "$L/srpm/$comp:/out" \
  "$IMG" /lane-bin/srpm-in-container.sh "$comp" "$DIST_TAG"

# make sure builder-local has metadata before the first builddep
[ -d "$L/local-repo/repodata" ] || flock "$L/local-repo.lock" podman run --rm --network=none --cpus "$CPUS" --memory "$MEM" -v "$L/local-repo:/repo" "$IMG" createrepo_c -q /repo

while read -r spec srpm; do
  sb=${spec%.spec}
  bdname=lending-$LANE-bd-$sb
  bdimg=localhost/lending-$LANE-builddeps-$sb
  podman rm -f "$bdname" >/dev/null 2>&1 || true
  run_step "builddep-$sb" "$LG/$comp-$sb-builddep.log" flock "$L/local-repo.lock" podman run --name "$bdname" \
    --cpus "$CPUS" --memory "$MEM" \
    -v "$L/local-repo:/builder/local-repo:ro" \
    -v "$B/repos/builder-local.repo:/etc/yum.repos.d/builder-local.repo:ro" \
    -v "$L/srpm/$comp:/srpm:ro" \
    "$IMG" dnf -y builddep --setopt=install_weak_deps=False --setopt=best=True "/srpm/$srpm"
  podman commit -q "$bdname" "$bdimg" > /dev/null
  podman rm "$bdname" > /dev/null
  out=$L/rpms/$comp/$sb; rm -rf "$out"; mkdir -p "$out"
  run_step "rpmbuild-$sb" "$LG/$comp-$sb-rpmbuild.log" prun --network=none \
    -v "$B/bin:/lane-bin:ro" -v "$L/srpm/$comp:/srpm:ro" -v "$out:/out" \
    "$bdimg" /lane-bin/rpmbuild-in-container.sh "$srpm" "$DIST_TAG"
  # binary packages (no debuginfo/debugsource) become build deps of later components
  find "$out/rpms" -name '*.rpm' ! -name '*-debuginfo-*' ! -name '*-debugsource-*' -exec cp {} "$L/local-repo/" \;
  flock "$L/local-repo.lock" podman run --rm --network=none --cpus "$CPUS" --memory "$MEM" -v "$L/local-repo:/repo" "$IMG" createrepo_c -q --update /repo
  log "$comp: $spec built: $(ls "$out/rpms" | wc -l) RPMs"
done < "$L/srpm/$comp/order.txt"
log "$comp: done"
