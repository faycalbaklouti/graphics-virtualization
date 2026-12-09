#!/bin/bash
# Copy the xen lane's INTERIM round-2 hypervisor (art-r2-interim, branch lending
# at 643336cb5622, fixes F1-F3 only) into inputs/xen-r2-interim, 0444, and
# prove each file by the sha256 the orchestrator and the sums file name.
set -euo pipefail
L=/srv/qubes-lab/runs/lending.QfgOPc8i
S=$L/xen/art-r2-interim
O=$L/nested/inputs/xen-r2-interim
mkdir -p "$O"
copy() { rm -f "$O/$1"; install -m 0444 "$S/$1" "$O/$1"; h=$(sha256sum "$O/$1" | cut -d' ' -f1); [ "$h" = "$2" ] || { echo "MISMATCH $1 $h"; exit 1; }; echo "OK $h  $1"; }
copy xen.gz   bd226c47b65f4048501378b6d2d6e0a0409e63b6f70df92f095b3ef24c692ebf
copy xen-syms c1b6f074ffd25494a32ae7c2b28225786115b94bbb26f0e7c19525a3402acff7
copy xen      1b4f13aac9cd0c6210297155c4292c5b790f89bda9d66c19b50469f088746e9c
copy config   4b11c86d87dca3c3846e2310518354d2ec8ddeaba5a8d461a6b47b1415f268a8
cp "$S/SHA256SUMS-and-build-ids.txt" "$O/"
cmp <(zcat "$O/xen.gz") "$O/xen" && echo "gunzip(xen.gz) == xen"
b=$(readelf -n "$O/xen-syms" | awk '/Build ID/ {print $3}')
echo "xen-syms build ID $b"; test "$b" = 379b265dfcb6f32851a586e8ff453f311d72d444
echo "COPY XEN-R2-INTERIM PASS"
