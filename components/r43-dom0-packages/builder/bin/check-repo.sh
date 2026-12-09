#!/bin/bash
# Verify the pkg lane's signed repository and rebuilds. Each check writes
# evidence/<name>.txt with the exact command, its full output and exit status,
# and one PASS/FAIL line to evidence/checks-summary.txt. A check passes only if
# its command exits 0 and prints "RESULT PASS"; each script in builder/check/
# prints that only when its positive cases pass and its negative controls are
# rejected.
# usage: check-repo.sh
set -euo pipefail
. "$(dirname "$0")/lib.sh"
EV=$L/evidence; C=$B/check; R=$L/repo/dom0-fc41
F41=registry.fedoraproject.org/fedora@sha256:893f7eeffce8e3e2bb2bc62786ba5603fb1e0bd6ba07091acb892266b95bafdf
F44=registry.fedoraproject.org/fedora:44
CHK=localhost/lending-$LANE-dom0check
KEY=$RUN_DIR/pkg/repo/RPM-GPG-KEY-virtgpu-lab
FPR=$(cat "$RUN_DIR/pkg/keys/fingerprint")
SUM=$EV/checks-summary.txt
: > "$SUM"
mkdir -p "$EV/stock-vs-rebuilt"

check() {
  local name=$1; shift
  local f=$EV/$name.txt rc=0 v=FAIL
  printf '# check %s, %s\n$ %s\n' "$name" "$(date -u +%FT%TZ)" "$*" > "$f"
  "$@" >> "$f" 2>&1 || rc=$?
  printf '# exit status %s\n' "$rc" >> "$f"
  if [ "$rc" = 0 ] && grep -qx 'RESULT PASS' "$f"; then v=PASS; fi
  printf '%s %s evidence/%s.txt\n' "$v" "$name" "$name" | tee -a "$SUM"
}

caps=(--cpus "$CPUS" --memory "$MEM")
{ # images (network): Qubes' rpmcanon for the dom0 replica, Fedora 44 for the UpdateVM replay
  podman build --pull=never --cpu-period=100000 --cpu-quota=$((CPUS*100000)) --memory "$MEM" \
    -t "$CHK" -f "$C/Containerfile.dom0check" "$C"
  podman pull -q "$F44"
  podman image inspect "$F41" "$F44" "$CHK" --format '{{.RepoTags}} {{.RepoDigests}} {{.Id}}'
  podman run --rm --network=none "${caps[@]}" "$CHK" rpm -q qubes-rpm-oxide
} > "$EV/check-images.txt" 2>&1

ro=(--rm --pull=never --network=none "${caps[@]}" -v "$C:/check:ro")
lab=(-v "$R:/repo:ro" -v "$L/rpms:/unsigned:ro" -v "$KEY:/key/RPM-GPG-KEY-virtgpu-lab:ro")
check rpm-K podman run "${ro[@]}" "${lab[@]}" "$F41" bash /check/rpmk.sh "$FPR"
check dom0-receive-replica podman run "${ro[@]}" "${lab[@]}" "$CHK" bash /check/receive-replica.sh
check stock-vs-rebuilt podman run "${ro[@]}" -v "$L/stock/rpms:/stock:ro" -v "$R:/lab:ro" -v "$EV/stock-vs-rebuilt:/out" \
  "$IMG" python3 /check/compare.py /stock /lab /out "$DIST_TAG" fc41 xen-hypervisor kernel-latest
check dnf-repoquery-f41 podman run "${ro[@]}" "${lab[@]}" "$F41" bash /check/dnf-f41.sh
check updatevm-replay-f44 podman run "${ro[@]}" -v "$R:/home/user/QubesIncoming/dom0/dom0-fc41:ro" \
  -v "$L/repo/virtgpu-lab.repo:/in/virtgpu-lab.repo:ro" -v "$KEY:/in/RPM-GPG-KEY-virtgpu-lab:ro" \
  -v "$L/work/iso-extract/qubes-release:/in/qubes-release:ro" -v "$L/work/updatevm-agent/x:/agent:ro" \
  "$F44" bash /check/updatevm-f44.sh
check dom0-scripts podman run "${ro[@]}" -v "$L/work/iso-rpms:/iso-rpms:ro" -v "$L/work/iso-extract:/extract:ro" \
  -v "$L/work/updatevm-agent:/agent-rpm:ro" -v "$L/work/updatevm-agent/x:/agentx:ro" \
  -v "$KEY:/key/RPM-GPG-KEY-virtgpu-lab:ro" "$IMG" bash /check/dom0-scripts.sh
! grep -q '^FAIL' "$SUM"
