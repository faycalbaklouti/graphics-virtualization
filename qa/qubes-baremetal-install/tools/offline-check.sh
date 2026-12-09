#!/bin/bash
# Offline check of the installed target from Debian, run as root after the VM has powered off.
# It creates no kernel partition devices for the new layout and mounts nothing: it reads the GPT
# from the whole disk, copies the ESP and /boot byte ranges into vm/ with a read-only dd, and
# inspects those copies (mtools in the tools container, debugfs). The target is selected by serial.
set -euo pipefail
L=/srv/qubes-lab/runs/lending.QfgOPc8i/install
VM=$L/vm
out=$("$L/tools/target-check.sh") || { echo "$out"; exit 1; }
dev=$(sed -n 's/^target_dev=//p' <<< "$out")
echo "# target (selected by serial): $dev"
echo "## sfdisk --dump $dev"
/usr/sbin/sfdisk --dump "$dev"
json=$(/usr/sbin/sfdisk -J "$dev")
pick() {  # pick <GPT type GUID>... -> "start size node" of the single partition whose type is one of them
    python3 -c '
import json, sys
t = json.load(sys.stdin)["partitiontable"]
p = [x for x in t["partitions"] if x["type"].upper() in sys.argv[1:]]
assert len(p) == 1, "expected exactly one partition of type " + " or ".join(sys.argv[1:])
print(p[0]["start"], p[0]["size"], p[0]["node"])' "$@" <<< "$json"
}
read -r esp_start esp_size esp_node < <(pick C12A7328-F81F-11D2-BA4B-00A0C93EC93B)
# /boot: this anaconda gives it the XBOOTLDR type (Linux extended boot); older layouts use the generic Linux type.
read -r boot_start boot_size boot_node < <(pick BC13C2FF-59E6-4262-A352-B275FD6F7172 0FC63DAF-8483-4772-8E79-3D69D8477DE4)
echo "## ESP = $esp_node start=$esp_start size=$esp_size sectors; /boot = $boot_node start=$boot_start size=$boot_size sectors"
dd if="$dev" of="$VM/esp-offline.img" bs=4M iflag=direct,skip_bytes,count_bytes skip=$((esp_start * 512)) count=$((esp_size * 512)) status=none
dd if="$dev" of="$VM/boot-offline.img" bs=4M iflag=direct,skip_bytes,count_bytes skip=$((boot_start * 512)) count=$((boot_size * 512)) status=none
chown debian:debian "$VM/esp-offline.img" "$VM/boot-offline.img"
chmod 0600 "$VM/esp-offline.img" "$VM/boot-offline.img"
echo "## filesystem probes of the copies"
/sbin/blkid -p -o export "$VM/esp-offline.img" | grep -E '^(TYPE|LABEL|UUID|VERSION)='
/sbin/blkid -p -o export "$VM/boot-offline.img" | grep -E '^(TYPE|LABEL|UUID)='
boot_uuid=$(/sbin/blkid -p -o value -s UUID "$VM/boot-offline.img")
echo "## ESP tree"
runuser -u debian -- podman run --rm --network=none --cpus 2 --memory 2g -v "$VM:/vm:ro" localhost/lending-install-tools \
    sh -c 'mdir -/ -i /vm/esp-offline.img :: ; echo "### ESP EFI/qubes/grub.cfg"; mtype -i /vm/esp-offline.img ::/EFI/qubes/grub.cfg'
echo "## /boot listing"
/sbin/debugfs -R 'ls -l /' "$VM/boot-offline.img" 2>/dev/null
echo "## /boot/grub2/grub.cfg: search, multiboot2 and module2 lines"
/sbin/debugfs -R 'cat /grub2/grub.cfg' "$VM/boot-offline.img" 2>/dev/null | grep -nE 'search|multiboot2|module2|^menuentry|set default|set timeout' | head -40
echo "## checks"
cfg=$(/sbin/debugfs -R 'cat /grub2/grub.cfg' "$VM/boot-offline.img" 2>/dev/null)
esp_cfg=$(runuser -u debian -- podman run --rm --network=none -v "$VM:/vm:ro" localhost/lending-install-tools mtype -i /vm/esp-offline.img ::/EFI/qubes/grub.cfg)
tree=$(runuser -u debian -- podman run --rm --network=none -v "$VM:/vm:ro" localhost/lending-install-tools mdir -/ -b -i /vm/esp-offline.img ::)
[ -n "$tree" ] && [ -n "$cfg" ] && [ -n "$esp_cfg" ] || { echo "FAIL could not read the ESP or /boot copies"; exit 1; }
ok=1
check() { if eval "$2"; then echo "PASS $1"; else echo "FAIL $1"; ok=0; fi; }
check "ESP holds \\EFI\\qubes\\grubx64.efi" 'grep -qix "::/EFI/qubes/grubx64.efi" <<< "$tree"'
check "ESP has no \\EFI\\BOOT\\ fallback loader and no fbx64.efi" '! grep -qiE "^::/EFI/BOOT/|fbx64" <<< "$tree"'
check "ESP grub.cfg finds /boot by UUID $boot_uuid" 'grep -qE "^search[[:space:]].*--fs-uuid[[:space:]].*$boot_uuid" <<< "$esp_cfg"'
check "Xen line carries console=com1 com1=115200,8n1" 'grep -qE "multiboot2[[:space:]].*console=com1 com1=115200,8n1" <<< "$cfg"'
check "dom0 line carries console=hvc0" 'grep -qE "module2[[:space:]].*vmlinuz.*console=hvc0" <<< "$cfg"'
check "no console=none, rhgb or quiet on boot lines" '! grep -qE "^[[:space:]]*(multiboot2|module2)[[:space:]].*([[:space:]]console=none|[[:space:]]rhgb([[:space:]]|\$)|[[:space:]]quiet([[:space:]]|\$))" <<< "$cfg"'
echo "## stale kernel partition view of $dev (what udev will probe when the quarantine lock is released)"
for p in /sys/block/"${dev#/dev/}"/"${dev#/dev/}"p*; do
    n=${p##*/}
    printf '%s start=%s size=%s probe: ' "$n" "$(cat "$p/start")" "$(cat "$p/size")"
    /sbin/blkid -p -o export "/dev/$n" 2>/dev/null | grep -E '^(TYPE|PTTYPE)=' | tr '\n' ' ' || true
    echo
done
[ "$ok" = 1 ] && echo "OFFLINE CHECK PASS" || { echo "OFFLINE CHECK FAIL"; exit 1; }
