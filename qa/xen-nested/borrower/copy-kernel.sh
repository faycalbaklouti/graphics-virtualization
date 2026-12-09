#!/bin/bash
# Copy the guest lane's verified kernel into borrower/ and prove it is that file.
set -euo pipefail
cd "$(dirname "$0")"
G=/srv/qubes-lab/runs/lending.QfgOPc8i/guest/kernel
V=7.4.0-rc4-next-20261127-virtgpu-guest
(cd "$G" && sha256sum -c "$V.SHA256SUMS")
cp "$G/$V/vmlinuz" vmlinuz
want=$(awk -v f="$V/vmlinuz" '$2 == f {print $1}' "$G/$V.SHA256SUMS")
have=$(sha256sum vmlinuz | cut -d' ' -f1)
echo "manifest: $want  $V/vmlinuz"
echo "borrower: $have  borrower/vmlinuz"
test -n "$want" && test "$want" = "$have"
echo "KERNEL COPY PASS"
