#!/bin/bash
# Build lender/lendtest inside localhost/lending-nested-build:1 (lender/run-build.sh):
# 1. process the privcmd lane's UAPI header with that tree's headers_install.sh;
# 2. compile with -Wall -Wextra -Werror -fsanitize=address,undefined; the
#    sanitizer runtimes are linked statically because dom0 has no libasan.
set -euo pipefail
D=$(cd "$(dirname "$0")" && pwd)
cd "$D/uapi-src"
gcc -O2 -o scripts/unifdef scripts/unifdef.c
mkdir -p "$D/include/xen"
sh scripts/headers_install.sh privcmd.h "$D/include/xen/privcmd.h"
cd "$D"
grep -n -E 'struct privcmd_lend_(open|slot) \{|define IOCTL_PRIVCMD_LEND|PRIVCMD_LEND_(F_WRITE|SLOT_ADD|SLOT_DELETE)' include/xen/privcmd.h
CFLAGS=(-O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
echo "gcc: $(gcc --version | head -1)"
echo "flags: ${CFLAGS[*]} -static-libasan -static-libubsan"
gcc "${CFLAGS[@]}" -static-libasan -static-libubsan -I include -o lendtest lendtest.c
ldd lendtest
echo "lendtest build id: $(readelf -n lendtest | awk '/Build ID/ {print $3}')"
nm lendtest | grep -c -E ' __asan_report_store1$| __ubsan_handle_add_overflow_abort$' | sed 's/^/sanitizer entry points linked: /'
sha256sum lendtest.c include/xen/privcmd.h include/xen/interface/xen.h lendtest
echo "LENDER BUILD DONE"
