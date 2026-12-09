#!/bin/bash
# Build the read-only kickstart disk for the installer VM: GPT with one FAT32 EFI system partition
# labelled OEMDRV, holding ks.cfg (with the real password hash), the lab openssh repo, and the ISO's
# own GRUB boot files (EFI/BOOT/BOOTX64.EFI, fonts) with the one-entry ks/oemdrv-grub.cfg.
# Runs as user debian. Secrets stay in secrets/ and vm/ (both 0700); nothing secret is printed.
set -euo pipefail
L=/srv/qubes-lab/runs/lending.QfgOPc8i/install
VM=$L/vm
STAGE=$VM/oemdrv-stage
IMG=$VM/oemdrv.img
TOOLS=localhost/lending-install-tools
umask 077
rm -rf "$STAGE"
mkdir -p "$STAGE/lab-repo" "$STAGE/EFI/BOOT/fonts"

# 1. user password: generated once, stored only in secrets/user-password (one line), never printed
if [ ! -s "$L/secrets/user-password" ]; then
    head -c 18 /dev/urandom | base64 > "$L/secrets/user-password"
fi
chmod 0600 "$L/secrets/user-password"
hash=$(openssl passwd -6 -stdin < "$L/secrets/user-password")
python3 -c '
import sys
src, dst = sys.argv[1], sys.argv[2]
text = open(src).read()
assert text.count("@USER_PASSWORD_HASH@") == 1, "placeholder count"
open(dst, "w").write(text.replace("@USER_PASSWORD_HASH@", sys.stdin.read().strip()))
' "$L/ks/ks.cfg" "$STAGE/ks.cfg" <<< "$hash"
unset hash

# 2. lab repo (the signature-checked Fedora 41 openssh-server) and the ISO GRUB files
cp "$L/ks/lab-repo/openssh-server-9.9p1-4.fc41.x86_64.rpm" "$STAGE/lab-repo/"
cp "$L/ks/oemdrv-grub.cfg" "$STAGE/EFI/BOOT/grub.cfg"
cp "$L/ks/oemdrv-grub.cfg" "$STAGE/EFI/BOOT/BOOT.conf"
podman run --rm --network=none --cpus 2 --memory 2g -v "$L/iso:/iso:ro" -v "$VM:/vm" "$TOOLS" sh -euc '
    createrepo_c --quiet /vm/oemdrv-stage/lab-repo
    mcopy -n -i /iso/efiboot.img ::/EFI/BOOT/BOOTX64.EFI /vm/oemdrv-stage/EFI/BOOT/BOOTX64.EFI
    mcopy -n -i /iso/efiboot.img ::/EFI/BOOT/fonts/unicode.pf2 /vm/oemdrv-stage/EFI/BOOT/fonts/unicode.pf2
'

# 3. the disk image: GPT, one ESP from sector 2048, FAT32 labelled OEMDRV
rm -f "$IMG"
truncate -s 64M "$IMG"
/usr/sbin/sfdisk --quiet "$IMG" <<'EOF'
label: gpt
start=2048, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name="OEMDRV"
EOF
read -r pstart psize < <(/usr/sbin/sfdisk -J "$IMG" | python3 -c 'import json,sys; p=json.load(sys.stdin)["partitiontable"]["partitions"][0]; print(p["start"], p["size"])')
[ "$pstart" = 2048 ]
podman run --rm --network=none --cpus 2 --memory 2g -v "$VM:/vm" "$TOOLS" sh -euc "
    mkfs.vfat -F 32 -n OEMDRV --offset $pstart /vm/oemdrv.img $((psize / 2)) >/dev/null
    cd /vm/oemdrv-stage
    mcopy -s -i /vm/oemdrv.img@@$((pstart * 512)) ks.cfg lab-repo EFI ::/
    mlabel -s -i /vm/oemdrv.img@@$((pstart * 512)) ::
    mdir -/ -b -i /vm/oemdrv.img@@$((pstart * 512)) ::
"
chmod 0600 "$IMG"
sha256sum "$IMG"
