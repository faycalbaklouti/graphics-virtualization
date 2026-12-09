#!/bin/bash
# Build reader/lendread (static) and reader/initrd-lend.cpio.gz: the prep lane's
# busybox-static plus reader/init and reader/lendread. Runs inside
# localhost/lending-nested-build:1 (reader/run-build.sh).
set -euo pipefail
R=$(cd "$(dirname "$0")" && pwd)
cd "$R"
gcc --version | head -1
gcc -static -O2 -Wall -Wextra -Werror -o lendread lendread.c
file -b lendread | cut -d, -f1-2
T=$(mktemp -d)
mkdir -p "$T/bin" "$T/dev" "$T/proc" "$T/sys"
bb=$(dpkg -L busybox-static | grep -E '/s?bin/busybox$' | head -1)
file -L "$bb" | grep -q -E 'statically linked|static-pie linked'
install -m 0755 "$bb" "$T/bin/busybox"
install -m 0755 lendread "$T/bin/lendread"
install -m 0755 init "$T/init"
find "$T" -exec touch -h -d @0 {} +
(cd "$T" && find . -mindepth 1 | LC_ALL=C sort | cpio -o -H newc -R 0:0 --reproducible --quiet) | gzip -n -9 > initrd-lend.cpio.gz
rm -rf "$T"
echo "busybox: $bb from $(dpkg-query -W -f '${Package} ${Version}' busybox-static)"
gzip -dc initrd-lend.cpio.gz | cpio -t -v --quiet
sha256sum lendread.c init lendread initrd-lend.cpio.gz
echo "READER BUILD DONE"
