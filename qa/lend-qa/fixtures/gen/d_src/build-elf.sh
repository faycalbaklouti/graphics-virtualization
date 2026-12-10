#!/bin/bash
# Runs in localhost/lending-qa-clientbuild without network: builds the S01 privcmd module
# stand-ins with chosen build IDs and extracts each .note.gnu.build-id section with objcopy, as
# /sys/module/xen_privcmd/notes/.note.gnu.build-id exposes it.  Usage: build-elf.sh SRC OUT
set -euo pipefail
src=$1 out=$2
while read -r stage release build_id; do
    cc -std=c11 -Wall -Wextra -Werror -O2 -c -DVERMAGIC="\"$release SMP preempt mod_unload \"" \
        -o "$out/$stage.o" "$src/privcmd_module.c"
    ld -r --build-id="0x$build_id" -o "$out/xen-privcmd-$stage.ko" "$out/$stage.o"
    objcopy -O binary --only-section=.note.gnu.build-id "$out/xen-privcmd-$stage.ko" "$out/xen-privcmd-$stage.note"
    echo "== $stage: $release"
    readelf -h "$out/xen-privcmd-$stage.ko" | grep -E 'Class|Type:|Machine'
    readelf -n "$out/xen-privcmd-$stage.ko" | grep -E 'GNU|Build ID'
    readelf -p .modinfo "$out/xen-privcmd-$stage.ko" | grep -E 'name=|vermagic='
    od -A d -t x1 "$out/xen-privcmd-$stage.note"
    rm "$out/$stage.o"
done <<'EOF'
stock 7.3.7-1.qubes.fc41.x86_64 0e3b5a7c9d1f2468ace013579bdf02468ace1357
candidate 7.3.7-1.lend1.qubes.fc41.x86_64 9b8a7c6d5e4f30211203f4e5d6c7b8a9f0e1d2c3
recovery 6.12.57+deb13-amd64 61d2c8e4a7b39f05c1e6d8a2b4f7093e5c1a6d8f
EOF
sha256sum "$out"/xen-privcmd-*.ko "$out"/xen-privcmd-*.note
