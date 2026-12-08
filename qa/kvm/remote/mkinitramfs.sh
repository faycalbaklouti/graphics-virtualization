#!/bin/bash
# Runs in the host image with the guest image mounted read-only at /guest and writes
# /work/out/vmlinuz, /work/out/kernel-version and /work/out/NAME.cpio.zst:
#   mkinitramfs.sh [NAME]   (default guest-root)
set -euo pipefail
name=${1:-guest-root}
[[ "$name" =~ ^[a-z][a-z-]*$ ]] || { echo "mkinitramfs.sh: bad name '$name'" >&2; exit 2; }
out=/work/out
mkdir -p "$out"
kver=$(ls /guest/lib/modules)
cp "/guest/lib/modules/$kver/vmlinuz" "$out/vmlinuz"
echo "$kver" > "$out/kernel-version"

# Rootless builds cannot mknod, so /dev/console is appended as a second hand-written
# newc archive; the kernel unpacks concatenated cpio archives in order.
console_cpio() {
    python3 - <<'EOF'
import sys

def entry(name, mode, rdev=(0, 0)):
    name = name.encode() + b"\0"
    fields = [1, mode, 0, 0, 1, 0, 0, 0, 0, rdev[0], rdev[1], len(name), 0]
    data = b"070701" + b"".join(b"%08x" % f for f in fields) + name
    return data + b"\0" * (-len(data) % 4)

sys.stdout.buffer.write(entry("dev/console", 0o020600, (5, 1)) + entry("TRAILER!!!", 0))
EOF
}

{
    (cd /guest && find . -xdev \( -path ./boot -o -path ./usr/share/doc -o -path ./usr/share/man \
        -o -path ./usr/share/locale -o -path ./var/cache -o -path ./var/lib/dnf \) -prune -o -print |
        cpio -o -H newc -R 0:0 --quiet)
    console_cpio
} | zstd -q -T0 -3 -f -o "$out/$name.cpio.zst"
ls -l "$out/vmlinuz" "$out/$name.cpio.zst"
echo "guest kernel $kver"
