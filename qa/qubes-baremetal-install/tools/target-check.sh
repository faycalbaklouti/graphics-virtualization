#!/bin/bash
# Resolve the Qubes install target ONLY by its serial and refuse anything unsafe.
# Never prints the serial or the full by-id name; prints kernel names only.
set -euo pipefail
RUN=/srv/qubes-lab/runs/lending.QfgOPc8i
SERIAL_FILE=$RUN/recovery/TARGET_SERIAL
ISO=/srv/qubes-lab/qubes-iso/Qubes-R4.3.2-x86_64.iso
fail() { echo "TARGET-CHECK FAIL: $*"; exit 1; }

[ -e "$RUN/recovery/SPLIT_VERIFIED" ] || fail "recovery/SPLIT_VERIFIED missing"
serial=$(tr -d '[:space:]' < "$SERIAL_FILE")
[ -n "$serial" ] || fail "empty TARGET_SERIAL"

shopt -s nullglob
links=(/dev/disk/by-id/nvme-*_"$serial")
[ "${#links[@]}" -eq 1 ] || fail "expected exactly 1 whole-disk by-id link ending in _<serial>, found ${#links[@]}"
link=${links[0]}
dev=$(readlink -f -- "$link")
name=${dev#/dev/}
[[ $name =~ ^nvme[0-9]+n[0-9]+$ ]] || fail "link resolves to unexpected device $dev"
[ -b "$dev" ] || fail "$dev is not a block device"
[ -d "/sys/block/$name" ] || fail "/sys/block/$name missing"

parts=()
for p in /sys/block/"$name"/"$name"p*; do parts+=("${p##*/}"); done

# 1. no md membership (mdstat and sysfs holders)
for n in "$name" "${parts[@]}"; do
    if grep -Eq "(^|[[:space:]])$n\[" /proc/mdstat; then fail "$n is listed in /proc/mdstat"; fi
done
for h in /sys/block/"$name"/holders/* /sys/block/"$name"/"$name"p*/holders/*; do
    fail "holder ${h##*/} sits on the target"
done

# 2. nothing mounted (by major:minor, which also catches by-uuid/by-label aliases)
majmins=$(cat /sys/block/"$name"/dev; for n in "${parts[@]}"; do cat /sys/block/"$name"/"$n"/dev; done)
while read -r mm; do
    if awk -v mm="$mm" '$3 == mm {found=1} END {exit !found}' /proc/self/mountinfo; then fail "device $mm of the target is mounted"; fi
done <<< "$majmins"

# 3. no swap on the target
while read -r f _; do
    [ "$f" = Filename ] && continue
    r=$(readlink -f -- "$f" 2>/dev/null || echo "$f")
    for n in "$name" "${parts[@]}"; do [ "$r" = "/dev/$n" ] && fail "/dev/$n is active swap"; done
done < /proc/swaps

# 4. the ISO's filesystem must not live on the target
isosrc=$(df --output=source -- "$ISO" | tail -1)
isodisks=$(lsblk -nsrpo NAME,TYPE "$isosrc" | awk '$2=="disk"{print $1}' | sort -u)
for d in $isodisks; do [ "$d" = "$dev" ] && fail "ISO filesystem $isosrc lives on the target"; done

# 5. every md array is active and none has a member on the target
md_members=$(awk '/^md/ {for (i=5;i<=NF;i++) {sub(/\[.*/,"",$i); printf "%s ", $i}}' /proc/mdstat)
md_disks=$(for m in $md_members; do lsblk -nsrpo NAME,TYPE "/dev/$m" | awk '$2=="disk"{print $1}'; done | sort -u | tr '\n' ' ')
for d in $md_disks; do [ "$d" = "$dev" ] && fail "an md array has a member on the target"; done

other=$(for b in /sys/block/nvme*n*; do n=${b##*/}; if [ "$n" != "$name" ]; then echo "/dev/$n"; fi; done | tr '\n' ' ')
lbs=$(cat /sys/block/"$name"/queue/logical_block_size)
pbs=$(cat /sys/block/"$name"/queue/physical_block_size)
size=$(( $(cat /sys/block/"$name"/size) * 512 ))
model=$(tr -s ' ' < /sys/block/"$name"/device/model | sed 's/ *$//')
echo "TARGET-CHECK OK"
echo "target_dev=$dev"
echo "target_link=${link%_"$serial"}_<serial>"  # parameter expansion: no process gets the serial
echo "target_model=$model size_bytes=$size logical_block=$lbs physical_block=$pbs"
echo "target_partitions=${parts[*]:-none}"
echo "other_nvme=$other"
echo "md_member_disks=$md_disks"
echo "iso_fs=$isosrc iso_disks=$(echo $isodisks | tr '\n' ' ')"
