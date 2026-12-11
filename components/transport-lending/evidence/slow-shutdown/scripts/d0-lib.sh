#!/bin/bash
# Sourced by the live-final dom0 scripts. The run directory is the parent of scripts/, named after the run id.
R=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
RUN_ID=$(basename "$R")
LOGS=$R/logs
REC=$R/records
mkdir -p "$LOGS" "$REC" "$R/out"
TEMPLATE=fedora-44-xfce
LAB_VM_KERNEL=7.4.0-rc4-next-20261127-virtgpu-guest
LENDER_KERNEL=7.3.7-1.virtgpulab3.fc41
LENDER_PKG=kernel-latest-qubes-vm-7.3.7-1.qubes.virtgpulab3.fc41
XEN_BUILD_ID=70f66f72714ccc0eee18e502dd4445450da07ba3
KERNEL_RELEASE=7.3.7-1.qubes.virtgpulab3.fc41.x86_64
PRIVCMD_BUILD_ID=e951b1276f9e904720a7fc9f2711657855dfd03b
BOOT_ORDER=0006,0007,000A,0001,0009
STOCK_KERNEL_RELEASE=6.18.51-1.qubes.fc41.x86_64
STOCK_XEN_VERSION=4.19.5
STOCK_PRIVCMD_BUILD_ID=33bbefe00e2c0a85b02c42e69e06da5f1993c699
PROBE_QUBE=lend-probe-a
GPU_QUBES="gpu-a gpu-b gpu-off gpu-dvm stock-a gpu-nowindow fe-throwaway"
MEM_QUBES="lend-borrower-a lend-borrower-b lend-throwaway-1 lend-throwaway-2 lend-throwaway-3 lend-throwaway-4 lend-throwaway-5 lend-t-del lend-t-munmap lend-t-exec lend-t-close lend-t-bdeath lend-t-ldeath"
S02_QUBES="gpu-disp-copy gpu-a-clone gpu-disp-own"
PEER_QUBE=lend-peer-a
X_ENV="env DISPLAY=:0 XAUTHORITY=/run/lightdm/user/xauthority"
run() { echo "+ $*"; "$@"; local rc=$?; echo "exit=$rc"; return $rc; }
finish() { echo "END $(basename "$0") rc=$1 $(date -u +%FT%TZ)"; exit "$1"; }
gate() { echo "GATE_FAIL $*"; finish 1; }
opt_in() { qvm-features "$1" virtio-gpu "native:$(qvm-prefs "$1" uuid)"; }
head_info() { awk -v s="$1" '$1 == s {print $2, $3, $4; f = 1} END {exit !f}' "$R/kit/HEADS"; }
runtime_dropins() { find "${1:-/run/systemd/system}" -mindepth 1 -maxdepth 2 \( -path '*virtgpu*' -o -path '*xen-vhost*' \) ! -type d 2>/dev/null | wc -l; }
