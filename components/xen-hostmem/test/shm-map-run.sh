#!/bin/bash
# Lab only, as root on a host booted into Xen: boots a small PVH guest that prints the first two
# quadwords of frame shm.gfn once a second through /dev/mem, then runs shm-map-test from dom0 to
# map a patterned memfd at that frame, rewrite it and unmap it. Mode destroy-mapped destroys the
# guest while the frames are mapped instead of waiting for the unmap.
#   shm-map-run.sh WORK RUN_ID normal|destroy-mapped
set -euo pipefail
work=${1:?usage: shm-map-run.sh WORK RUN_ID normal|destroy-mapped}
run=${2:?usage: shm-map-run.sh WORK RUN_ID normal|destroy-mapped}
mode=${3:?usage: shm-map-run.sh WORK RUN_ID normal|destroy-mapped}
test -f "$work/.owner"
[[ $run =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || { echo "bad RUN_ID" >&2; exit 2; }
case $mode in normal | destroy-mapped) ;; *) echo "bad mode" >&2; exit 2 ;; esac
out=$work/runs/$run/shmtest-$mode
[ ! -e "$out" ] || { echo "$out exists" >&2; exit 2; }
mkdir -p "$out"
user=$(stat -c %U "$work/.owner")
name=shmtest-$mode-${run//[^A-Za-z0-9-]/-}
console=/var/log/xen/console/guest-$name.log
# Qubes dom0 runs xenconsoled with --timestamp=all, which puts "[date time] " before each line.
ts='^(\[[^]]*\] )?'
gfn=0x400000
domid=
tester=

cleanup() {
    local rc=$? bad=0
    [ -z "$tester" ] || wait "$tester" 2> /dev/null || true
    xl destroy "$name" > /dev/null 2>&1 || true
    [ -f "$console" ] && cp "$console" "$out/console.log" && rm -f "$console"
    if xl list | awk 'NR > 1 {print $1}' | grep -Fxq "$name"; then echo "CLEANUP domain $name still exists"; bad=1; fi
    if [ -n "$domid" ] && xenstore-list /local/domain 2> /dev/null | grep -Fxq "$domid"; then
        echo "CLEANUP XenStore /local/domain/$domid left behind"
        bad=1
    fi
    echo "CLEANUP done bad=$bad"
    [ "$bad" -eq 0 ] || rc=1
    echo "RUNNER mode=$mode status=$rc" >> "$out/summary.txt"
    chown -R "$user:" "$work/runs/$run"
    exit "$rc"
}
trap cleanup EXIT

{
    echo "date_utc=$(date -u +%FT%TZ) mode=$mode dom0_kernel=$(uname -r)"
    xl info | grep -E '^(xen_version|xen_changeset)\s'
    echo "privcmd=$(modinfo -n xen-privcmd)"
    sha256sum "$(modinfo -n xen-privcmd)" "$work/art/vmlinuz-virtgpu-guest" "$work/art/shmtest-initrd.cpio.gz" \
        "$work/art/shm-map-test"
} > "$out/versions.txt" 2>&1

cat > "$out/guest.cfg" << EOF
name = "$name"
type = "pvh"
kernel = "$work/art/vmlinuz-virtgpu-guest"
ramdisk = "$work/art/shmtest-initrd.cpio.gz"
cmdline = "console=hvc0 rdinit=/init shm.gfn=$gfn shm.reads=40 loglevel=4"
memory = 1024
vcpus = 1
on_poweroff = "destroy"
on_reboot = "destroy"
on_crash = "destroy"
EOF
rm -f "$console"
xl create "$out/guest.cfg" > "$out/xl-create.log" 2>&1
domid=$(xl domid "$name")
[[ $domid =~ ^[1-9][0-9]*$ ]]
for _ in $(seq 1 150); do grep -qE "${ts}SHMTEST_BOOT" "$console" 2> /dev/null && break; sleep 0.2; done

if [ "$mode" = normal ]; then
    "$work/art/shm-map-test" "$domid" "$gfn" 2 6 > "$out/map-test.txt" 2>&1 || true
    for _ in $(seq 1 120); do
        xl list | awk 'NR > 1 {print $1}' | grep -Fxq "$name" || break
        grep -qE "${ts}SHMTEST_DONE" "$console" 2> /dev/null && break
        sleep 0.5
    done
else
    "$work/art/shm-map-test" "$domid" "$gfn" 2 8 >> "$out/map-test.txt" 2>&1 &
    tester=$!
    for _ in $(seq 1 100); do grep -q '^STEP map ' "$out/map-test.txt" && break; sleep 0.1; done
    sleep 2
    xl destroy "$name"
    echo "destroyed d$domid while mapped at $(date -u +%T)" >> "$out/map-test.txt"
    wait "$tester" || true
    tester=
fi
sleep 1
xl dmesg | tail -n 40 > "$out/xl-dmesg-tail.txt" 2>&1 || true
{ sed -E 's/^\[[^]]*\] //' "$console"; cat "$out/map-test.txt"; } 2> /dev/null |
    grep -E '^(SHMTEST_|STEP |PATTERN |destroyed |DONE)' > "$out/summary.txt" || true
cat "$out/summary.txt"
