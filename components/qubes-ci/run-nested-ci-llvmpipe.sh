#!/usr/bin/env bash
# Hands-free run of the CI-only fake backend in a nested Qubes R4.3.2 dom0,
# on a KVM host. It boots a copy-on-write overlay of an installed and
# first-booted testing-ISO image (the base is never written), whose dom0
# answers on the virtio console e2e.exec, as the testing-ISO end-to-end runs
# set it up. Through that console it installs qubes-virtgpu-ci-llvmpipe from a
# read-only payload disk, runs qubes.tests.integ.virtio_gpu with qubesd
# stopped, as upstream's run-tests does, collects the logs and powers off.
#
# Results: WORK/summary.txt (NESTED_CI_* lines), WORK/logs/. Exit status 0
# only if every step passed; 1 if a step failed; 2 for bad arguments.
# OVMF_CODE names the UEFI firmware code (default /usr/share/OVMF/OVMF_CODE_4M.fd,
# Debian's and Ubuntu's path): the build whose variables the base image has.
set -euo pipefail

usage() {
    echo 'usage: run-nested-ci-llvmpipe.sh --base-disk DISK.qcow2 --base-vars OVMF_VARS.fd --rpm CI.rpm --work NEW_DIR [--template NAME]' >&2
    exit 2
}

base_disk='' base_vars='' rpm='' work='' template=fedora-44-gpu
while [ $# -gt 0 ]; do
    [ $# -ge 2 ] || usage
    case $1 in
        --base-disk) base_disk=$2 ;;
        --base-vars) base_vars=$2 ;;
        --rpm) rpm=$2 ;;
        --work) work=$2 ;;
        --template) template=$2 ;;
        *) usage ;;
    esac
    shift 2
done
ovmf_code=${OVMF_CODE:-/usr/share/OVMF/OVMF_CODE_4M.fd}
for p in "$base_disk" "$base_vars" "$rpm" "$work" "$ovmf_code"; do
    [[ $p == /* && $p != *..* && $p =~ ^[A-Za-z0-9._/^~+-]+$ ]] || usage
done
[[ $template =~ ^[a-zA-Z][a-zA-Z0-9_.-]{0,30}$ ]] || usage
[ -f "$base_disk" ] && [ -f "$base_vars" ] && [ -f "$rpm" ] && [ -f "$ovmf_code" ] || usage
[[ $(basename "$rpm") == qubes-virtgpu-ci-llvmpipe-*.x86_64.rpm ]] || usage
[ ! -e "$work" ] || { echo "$work exists: use a new work directory" >&2; exit 2; }

here=$(dirname "$(realpath "$0")")
mkdir -p "$work/logs" "$work/payload"
qemu-img create -q -f qcow2 -b "$base_disk" -F qcow2 "$work/overlay.qcow2"
cp "$base_vars" "$work/OVMF_VARS.fd"
cp "$rpm" "$work/payload/"
(cd "$work/payload" && sha256sum ./*.rpm > SHA256SUMS)
tar -C "$work/payload" -cf "$work/payload.tar" .
rpm_sha=$(sha256sum < "$rpm" | cut -c1-64)
{
    echo "NESTED_CI_START $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "NESTED_CI_BASE_DISK_SHA256_HEAD $(head -c 1048576 "$base_disk" | sha256sum | cut -c1-64)"
    echo "NESTED_CI_RPM $(basename "$rpm") sha256=$rpm_sha"
    echo "NESTED_CI_TEMPLATE $template"
} > "$work/summary.txt"

sock=$work/hvc1.sock
qmp=$work/qmp.sock
qemu-system-x86_64 \
    -name vgci-nested \
    -no-user-config -nodefaults \
    -machine q35,kernel-irqchip=split,accel=kvm \
    -cpu host,+vmx,+invtsc -smp 8 -m 16G \
    -device intel-iommu,intremap=on,caching-mode=on \
    -global ICH9-LPC.disable_s3=1 \
    -drive "if=pflash,format=raw,unit=0,readonly=on,file=$ovmf_code" \
    -drive "if=pflash,format=raw,unit=1,file=$work/OVMF_VARS.fd" \
    -drive "file=$work/overlay.qcow2,format=qcow2,if=none,id=t,cache=writeback" \
    -device nvme,drive=t,serial=e2etarget,bootindex=1 \
    -drive "file=$work/payload.tar,format=raw,if=none,id=pl,readonly=on" \
    -device virtio-blk-pci,drive=pl,serial=vgcipayload \
    -netdev user,id=net0 -device e1000e,netdev=net0 \
    -device virtio-serial-pci \
    -chardev "socket,id=ch1,path=$sock,server=on,wait=off" \
    -device virtconsole,chardev=ch1,name=e2e.exec \
    -vga std -display none \
    -qmp "unix:$qmp,server=on,wait=off" \
    -serial "file:$work/logs/serial.log" &
qpid=$!
trap 'if kill -0 "$qpid" 2> /dev/null; then kill "$qpid" 2> /dev/null || :; timeout 30 tail --pid="$qpid" -f /dev/null || kill -KILL "$qpid" 2> /dev/null || :; wait "$qpid" 2> /dev/null || :; fi' EXIT

rc=0
python3 "$here/nested-ci-driver.py" "$sock" "$work" "$template" "$rpm_sha" || rc=$?
timeout 180 tail --pid="$qpid" -f /dev/null || :
echo "NESTED_CI_RC=$rc $(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$work/summary.txt"
exit "$rc"
