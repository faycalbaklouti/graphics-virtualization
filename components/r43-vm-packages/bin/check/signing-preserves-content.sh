#!/bin/bash
# Signing must add signatures only: for each of the 14 published RPMs, the
# unsigned original and the signed copy must have the same main-header SHA-256
# (SHA256HEADER) and payload digest (PAYLOADDIGEST), and different file
# hashes (the signed copy carries the signature header).
# Negative control: two different RPMs must differ in both values.
# mounts: /u/{dom0,vm} (unsigned), /s/{dom0,vm} (signed)
set -u
fail=0 n=0
q() { rpm -qp --qf '%{SHA256HEADER} %{PAYLOADDIGEST}' "$1" 2>/dev/null; }
for s in /s/dom0/*.rpm /s/vm/*.rpm; do
  b=$(basename "$s"); u=$(ls /u/*/"$b"); n=$((n+1))
  a=$(q "$u"); c=$(q "$s")
  if [ -n "$a" ] && [ "$a" = "$c" ] && [ "$(sha256sum < "$u")" != "$(sha256sum < "$s")" ]; then echo "SAME $b $a"; else echo "DIFF $b unsigned=[$a] signed=[$c]"; fail=1; fi
done
x=$(q /s/vm/mesa-libGL-26.2.8-1.fc44.amdvirtio1.x86_64.rpm); y=$(q /s/vm/mesa-libEGL-26.2.8-1.fc44.amdvirtio1.x86_64.rpm)
[ "${x% *}" != "${y% *}" ] && [ "${x#* }" != "${y#* }" ] && echo "negative control: mesa-libGL and mesa-libEGL differ in both values" || { echo "negative control failed"; fail=1; }
echo "RPMs compared: $n"
[ "$n" = 14 ] && [ $fail = 0 ] && echo "RESULT PASS" || echo "RESULT FAIL"
