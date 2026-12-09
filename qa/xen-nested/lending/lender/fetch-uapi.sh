#!/bin/bash
# Extract, read-only, the privcmd lane's UAPI header and the kernel's
# headers_install inputs at the round-2 head, with their blob ids.
set -euo pipefail
N=/srv/qubes-lab/runs/lending.QfgOPc8i/nested
G=/srv/qubes-lab/runs/lending.QfgOPc8i/privcmd/linux
C=6ced75c76b17e230059535e64cd789a539e8301f
test "$(git -C $G rev-parse lending)" = $C
O=$N/lender/uapi-src
mkdir -p $O/scripts
for f in include/uapi/xen/privcmd.h scripts/headers_install.sh scripts/unifdef.c; do
  git -C $G show $C:$f > $O/${f#include/uapi/xen/}.tmp
  echo "$(git -C $G rev-parse $C:$f)  $C:$f"
done
mv $O/privcmd.h.tmp $O/privcmd.h
mv $O/scripts/headers_install.sh.tmp $O/scripts/headers_install.sh
mv $O/scripts/unifdef.c.tmp $O/scripts/unifdef.c
chmod 0755 $O/scripts/headers_install.sh
sha256sum $O/privcmd.h $O/scripts/headers_install.sh $O/scripts/unifdef.c
echo "UAPI FETCH PASS"
