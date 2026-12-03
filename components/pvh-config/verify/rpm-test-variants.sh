#!/bin/bash
# Run in the Fedora 41 Qubes RPM buildroot, against a dedicated %prep tree.
set -euo pipefail
[[ $# == 3 && ( $3 == cap || $3 == nocap ) ]]
top=$1 out=$2 state=$3
src=$top/BUILD/libvirt-10.5.0-build/libvirt-10.5.0
b=$src/redhat-linux-build
driver=src/libxl/libxl_conf.c
targets=(tests/libxlxml2domconfigtest tests/xlconfigtest tests/xmconfigtest tests/libxlmock.so)
mkdir -p "$out"
mapfile -t meta < <(rpmspec -q --srpm --qf '%{name}\n%{version}\n%{release}\n' "$top/SPECS/libvirt.spec")
[[ ${#meta[@]} == 3 && ${meta[0]} == libvirt && ${meta[1]} == 10.5.0 ]]
export RPM_PACKAGE_NAME=${meta[0]} RPM_PACKAGE_VERSION=${meta[1]} RPM_PACKAGE_RELEASE=${meta[2]}
RPM_ARCH=$(rpm --eval '%{_target_cpu}')
export RPM_ARCH
git -C "$src" diff --quiet HEAD -- "$driver"
trap 'git -C "$src" restore --source=HEAD -- "$driver"' EXIT
for phase in prefix postfix; do
    if [[ $phase == prefix ]]; then
        git -C "$src" show "HEAD^:$driver" >"$src/$driver"
    else
        git -C "$src" restore --source=HEAD -- "$driver"
    fi
    label=libvirt-10.5.0-$state-$phase
    sha256sum "$src/$driver"
    # Do not run the previous executable if a compile or relink fails.
    ninja -C "$b" -j2 "${targets[@]}" >"$out/$label-build.log" 2>&1
    suite=0 single=0
    meson test -C "$b" --no-rebuild --print-errorlogs \
        libxlxml2domconfigtest xlconfigtest xmconfigtest >"$out/$label.log" 2>&1 || suite=$?
    echo '===== libxlxml2domconfigtest, VIR_TEST_DEBUG=1 =====' >>"$out/$label.log"
    VIR_TEST_DEBUG=1 "$b/tests/libxlxml2domconfigtest" >>"$out/$label.log" 2>&1 || single=$?
    printf '%s: suite=%d xml-to-libxl=%d\n' "$label" "$suite" "$single"
    if [[ $phase == postfix ]]; then
        [[ $suite == 0 && $single == 0 ]]
    else
        [[ $suite != 0 && $single == 1 ]]
        grep -Eq 'LibXL XML-2-JSON virtio-gpu-pvh +\.\.\.' "$out/$label.log"
    fi
done
