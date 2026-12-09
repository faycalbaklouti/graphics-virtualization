#!/bin/bash
# Copy the xen lane's FINAL round-2 hypervisor (art/debug-y, branch lending at
# 6f214c921f09, PASS XEN-R2) into inputs/xen-r2, 0444, pinned by sha256.
set -euo pipefail
L=/srv/qubes-lab/runs/lending.QfgOPc8i
S=$L/xen/art/debug-y
O=$L/nested/inputs/xen-r2
mkdir -p "$O"
copy() { rm -f "$O/$1"; install -m 0444 "$S/$1" "$O/$1"; h=$(sha256sum "$O/$1" | cut -d' ' -f1); [ "$h" = "$2" ] || { echo "MISMATCH $1 $h"; exit 1; }; echo "OK $h  $1"; }
copy xen.gz   bc0b33ac32ee8b7a049bb488a2a64cdf32b0bbaad290c5f46df39f796e93c6f4
copy xen-syms 11c566ad9c1ed1da98f3b813e2a5b5c90e4f14048c4620da91c5c959f815e1a8
copy xen      a5516af5d7cd10ef44cb6f76d1b396b684469bf59b618d9625f4cdd472acc3a6
copy config   4b11c86d87dca3c3846e2310518354d2ec8ddeaba5a8d461a6b47b1415f268a8
cp "$L/xen/art/SHA256SUMS-and-build-ids.txt" "$O/"
cmp <(zcat "$O/xen.gz") "$O/xen" && echo "gunzip(xen.gz) == xen"
b=$(readelf -n "$O/xen-syms" | awk '/Build ID/ {print $3}')
echo "xen-syms build ID $b"; test "$b" = 7c52da69e1554567ade09ed58376e668ce0c4d55
echo "COPY XEN-R2 PASS"
