#!/bin/bash
# Build borrower/initrd.cpio.gz from a static busybox and borrower/init.
# Runs inside localhost/lending-nested-build:1 (borrower/run-build.sh).
set -euo pipefail
B=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d)
mkdir -p "$T/bin" "$T/dev" "$T/proc" "$T/sys"
bb=$(dpkg -L busybox-static | grep -E '/s?bin/busybox$' | head -1)
file -L "$bb" | grep -q -E 'statically linked|static-pie linked'
install -m 0755 "$bb" "$T/bin/busybox"
install -m 0755 "$B/init" "$T/init"
find "$T" -exec touch -h -d @0 {} +
(cd "$T" && find . -mindepth 1 | LC_ALL=C sort | cpio -o -H newc -R 0:0 --reproducible --quiet) | gzip -n -9 > "$B/initrd.cpio.gz"
rm -rf "$T"
echo "busybox: $bb from $(dpkg-query -W -f '${Package} ${Version}' busybox-static): $(file -L -b "$bb" | cut -d, -f1-2)"
gzip -dc "$B/initrd.cpio.gz" | cpio -t -v --quiet
sha256sum "$B/initrd.cpio.gz"
