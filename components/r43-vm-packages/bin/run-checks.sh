#!/bin/bash
# Run every verification of the lane. Each check writes evidence/<name>.txt
# (time, exact command, full output, exit status) and one line to
# evidence/checks-summary.txt: PASS only if it exits 0 and prints "RESULT PASS".
# usage: run-checks.sh [NAME...]   (default: all)
set -euo pipefail
. "$(dirname "$0")/lib.sh"
SUM=$EV/checks-summary.txt
D=$L/repo/dom0-fc41-vm V=$L/repo/vm-fc44 KEY=$L/repo/RPM-GPG-KEY-virtgpu-lab
I=/home/user/QubesIncoming/dom0
base=(--rm --pull=never "${CAPS[@]}" -v "$L/bin/check:/check:ro" -v "$KEY:/key/RPM-GPG-KEY-virtgpu-lab:ro")
want() { [ "$#" = 0 ] || return 0; }
run() {
  local name=$1; shift
  if [ -n "${ONLY:-}" ] && ! grep -qw -- "$name" <<<"$ONLY"; then return 0; fi
  local v=FAIL rc=0
  ev "$name" "$@" > /dev/null || rc=$?
  [ "$rc" = 0 ] && grep -qx 'RESULT PASS' "$EV/$name.txt" && v=PASS
  sed -i "/ $name evidence\//d" "$SUM" 2>/dev/null || true
  printf '%s %s evidence/%s.txt\n' "$v" "$name" "$name" | tee -a "$SUM"
}
ONLY="$*"; touch "$SUM"
run rpmK-dom0-f41 podman run --network=none "${base[@]}" -v "$D:/repo:ro" -v "$L/build/rpms:/unsigned:ro" "$F41" bash /check/rpmk.sh "$LAB_FPR"
run rpmK-vm-f44 podman run --network=none "${base[@]}" -v "$V:/repo:ro" -v "$L/inputs/guest/mesa/rpms:/unsigned:ro" "$F44" bash /check/rpmk.sh "$LAB_FPR"
run repomd-signatures podman run --network=none "${base[@]}" -e FPR="$LAB_FPR" -v "$D:/repos/dom0-fc41-vm:ro" -v "$V:/repos/vm-fc44:ro" "$PKG_IMG" bash /check/repomd-sig.sh
run dnf-repoquery-dom0-f41 podman run --network=none "${base[@]}" -v "$D:$I/dom0-fc41-vm:ro" -v "$L/repo/virtgpu-lab-vmkernel.repo:/in/virtgpu-lab-vmkernel.repo:ro" "$F41" bash /check/dnf.sh virtgpu-lab-vmkernel
run dnf-repoquery-vm-f44 podman run --network=none "${base[@]}" -v "$V:$I/vm-fc44:ro" -v "$L/repo/virtgpu-lab-vm.repo:/in/virtgpu-lab-vm.repo:ro" "$F44" bash /check/dnf.sh virtgpu-lab-vm
run dom0-receive-replica podman run --network=none "${base[@]}" -v "$RUN_DIR/pkg/builder/check:/pkgcheck:ro" -v "$D:/repo:ro" -v "$L/build:/unsigned/r43-vm/build:ro" localhost/lending-pkg-dom0check bash /pkgcheck/receive-replica.sh
run install-vmkernel-f41 podman run --network=none "${base[@]}" -v "$D:$I/dom0-fc41-vm:ro" -v "$L/repo/virtgpu-lab-vmkernel.repo:/in/virtgpu-lab-vmkernel.repo:ro" \
  -v "$L/HOWTO-VM.md:/in/HOWTO-VM.md:ro" -v "$L/inputs/guest/kernel/$KVER.SHA256SUMS:/in/manifest:ro" -v "$L/work/testdoubles/rpms:/td:ro" "$F41" bash /check/install-vmkernel-f41.sh
run install-mesa-f44 podman run "${base[@]}" -v "$V:$I/vm-fc44:ro" -v "$L/repo/virtgpu-lab-vm.repo:/in/virtgpu-lab-vm.repo:ro" "$F44" bash /check/install-mesa-f44.sh
run template-howto podman run --network=none "${base[@]}" -v "$V:$I/vm-fc44:ro" -v "$KEY:$I/RPM-GPG-KEY-virtgpu-lab:ro" -v "$L/repo/virtgpu-lab-vm.repo:$I/virtgpu-lab-vm.repo:ro" \
  -v "$L/HOWTO-VM.md:/in/HOWTO-VM.md:ro" -v "$L/bin/check/lock_probe.py:/in/lock_probe.py:ro" -v "$L/work/testdoubles/lockprobe:/probe:ro" "$TMPL_IMG:fedora-44-xfce" bash /check/template-howto.sh
echo "summary:"; cat "$SUM"
! grep -q '^FAIL' "$SUM"
