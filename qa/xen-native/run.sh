#!/bin/bash
# Lab only: the rented AMD GPU host booted into Xen 4.20 with Debian as dom0. Starts the published
# xen-vhost-frontend and, for one PVH guest, the native profile of qubes-virtgpu-host (Xen
# transport) in a rootless container that gets only /dev/xen/gntdev and the host render node.
# The guest boots the guest-only kernel with the KVM harness root; its console is recorded and
# checked with qa/kvm/remote/verify_native.py. Mode "control" boots the same guest without the
# virtio device. Everything started is removed, and the outputs are given to WORK's owner.
#   run.sh WORK RUN_ID native|control      (as root)
set -euo pipefail
work=${1:?usage: run.sh WORK RUN_ID native|control}
run=${2:?usage: run.sh WORK RUN_ID native|control}
mode=${3:?usage: run.sh WORK RUN_ID native|control}
test -f "$work/.owner"
[[ $run =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || { echo "bad RUN_ID" >&2; exit 2; }
case $mode in native | control) ;; *) echo "bad mode" >&2; exit 2 ;; esac
out=$work/runs/$run/$mode
[ ! -e "$out" ] || { echo "$out exists" >&2; exit 2; }
mkdir -p "$out"
user=$(stat -c %U "$work/.owner")
uid=$(id -u "$user")
image=localhost/xen-native-server:${work##*.}
rs=/run/virtgpu-xen-native
name=vg-$mode-${run//[^A-Za-z0-9-]/-}
unit=vg-frontend-${run//[^A-Za-z0-9-]/-}-$mode
ctr=vgsrv-${run//[^A-Za-z0-9-]/-}-$mode
console=/var/log/xen/console/guest-$name.log
as_user() { runuser -u "$user" -- env XDG_RUNTIME_DIR="/run/user/$uid" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" "$@"; }
stamp() { echo "$(date -u +%T.%N | cut -c1-12) $*" >> "$out/timeline.txt"; }
domid=
bg=()

cleanup() {
    local rc=$? bad=0
    [ "${#bg[@]}" -eq 0 ] || kill "${bg[@]}" 2> /dev/null || true
    xl destroy "$name" > /dev/null 2>&1 || true
    if [ -n "$domid" ]; then
        for _ in $(seq 1 75); do
            xenstore-list /local/domain/0/backend/virtio 2> /dev/null | grep -Fxq "$domid" || break
            sleep 0.2
        done
    fi
    as_user podman logs "$ctr" > "$out/server.log" 2>&1 || true
    as_user podman rm -f "$ctr" > /dev/null 2>&1 || true
    journalctl -q -o short-monotonic -u "$unit" > "$out/frontend.log" 2>&1 || true
    systemctl stop "$unit" > /dev/null 2>&1 || true
    [ -f "$console" ] && cp "$console" "$out/console.log" && rm -f "$console"
    rm -rf -- "$rs"
    setfacl -x "u:$user" /dev/xen/gntdev 2> /dev/null || true
    if [ -n "$domid" ]; then
        for p in /local/domain /libxl /local/domain/0/backend/virtio; do
            if xenstore-list "$p" 2> /dev/null | grep -Fxq "$domid"; then
                echo "CLEANUP XenStore $p/$domid left behind"
                xenstore-rm "$p/$domid" 2> /dev/null || true
                bad=1
            fi
        done
    fi
    if xl list | awk 'NR > 1 {print $1}' | grep -Fxq "$name"; then echo "CLEANUP domain $name still exists"; bad=1; fi
    if systemctl is-active --quiet "$unit"; then echo "CLEANUP frontend unit still active"; bad=1; fi
    echo "CLEANUP done bad=$bad"
    [ "$bad" -eq 0 ] || rc=1
    echo "RUNNER mode=$mode status=$rc" >> "$out/summary.txt"
    chown -R "$user:" "$work/runs/$run"
    exit "$rc"
}
trap cleanup EXIT

{
    echo "date_utc=$(date -u +%FT%TZ) mode=$mode dom0_kernel=$(uname -r)"
    xl info | grep -E '^(xen_version|xen_caps|xen_scheduler|virt_caps|total_memory|free_memory|nr_cpus)\s'
    echo "dom0_gpu=$(lspci -nnk -s 08:00.0 | tr '\n' ' ' | tr -s ' \t' ' ')"
    echo "host_render_nodes=$(cd /dev/dri && echo *)"
    sha256sum "$work/art/xen-vhost-frontend" "$work/art/vmlinuz-virtgpu-guest" "$work/art/xen-guest-native-root.img" \
        "$work/art/initxen.cpio.zst" "$work/art/libxl/libxenlight.so.4.20.0"
    echo "guest_kernel=$(cat "$work/art/kernelrelease")"
    echo "server_image=$(as_user podman image inspect --format '{{.Id}}' "$image")"
    as_user podman run --rm --entrypoint /bin/sh "$image" -c 'sha256sum /usr/local/bin/qubes-virtgpu-host /usr/lib64/libvirglrenderer.so.1.*'
    dpkg -l 'xen-hypervisor-*' 'xen-utils-4*' | awk '/^ii/ {print $2, $3}'
} > "$out/versions.txt" 2>&1

install -d -m 0755 "$rs"
xenstore-watch /local/domain/0/backend/virtio > "$out/xenstore-watch.txt" 2>&1 &
bg+=($!)
systemd-run --quiet --unit="$unit" --property=RuntimeMaxSec=900 --property=Restart=no \
    --setenv=RUST_BACKTRACE=1 -- \
    "$work/art/xen-vhost-frontend" --per-domain-sockets --userspace-queue-notify --socket-path "$rs"
stamp frontend started

cat > "$out/guest.cfg" <<EOF
name = "$name"
type = "pvh"
kernel = "$work/art/vmlinuz-virtgpu-guest"
ramdisk = "$work/art/xen-guest-native-root.img"
cmdline = "console=hvc0 rdinit=/init.xen smoke.mode=native smoke.vendor=AMD loglevel=4"
memory = 4096
vcpus = 2
on_poweroff = "destroy"
on_reboot = "destroy"
on_crash = "destroy"
EOF
if [ "$mode" = native ]; then
    echo 'virtio = [ "backend=0,transport=mmio,grant_usage=1,type=virtio,device16" ]' >> "$out/guest.cfg"
fi
rm -f "$console"
LD_LIBRARY_PATH=$work/art/libxl xl create -p "$out/guest.cfg" > "$out/xl-create.log" 2>&1
domid=$(xl domid "$name")
[[ $domid =~ ^[1-9][0-9]*$ ]]
echo "domid=$domid" >> "$out/versions.txt"
stamp "domain $domid created paused"
(
    last=
    while :; do
        now="be=$(xenstore-read "/local/domain/0/backend/virtio/$domid/0/state" 2> /dev/null) fe=$(xenstore-read "/local/domain/$domid/device/virtio-mmio/0/state" 2> /dev/null)"
        [ "$now" = "$last" ] || { stamp "xenstore $now"; last=$now; }
        sleep 0.1
    done
) &
bg+=($!)

if [ "$mode" = native ]; then
    install -d -o "$user" -m 0700 "$rs/$domid"
    setfacl -m "u:$user:rw" /dev/xen/gntdev
    as_user podman run -d --name "$ctr" --network=none --group-add keep-groups \
        --device /dev/xen/gntdev --device /dev/dri/renderD128 -v "$rs/$domid:$rs/$domid" \
        -e RUST_LOG=debug --entrypoint /usr/local/bin/qubes-virtgpu-host "$image" \
        --capset cross-domain,drm --socket-path "$rs/$domid/gpu.sock0" > /dev/null
    for _ in $(seq 1 150); do [ -S "$rs/$domid/gpu.sock0" ] && break; sleep 0.2; done
    [ -S "$rs/$domid/gpu.sock0" ] || { echo "server socket missing" >&2; exit 1; }
    stamp "server socket ready"
fi
xenstore-ls -f "/local/domain/0/backend/virtio/$domid" > "$out/xenstore-backend.txt" 2>&1 || true
xl unpause "$name"
stamp "domain unpaused"
for _ in $(seq 1 600); do
    xl list | awk 'NR > 1 {print $1}' | grep -Fxq "$name" || break
    grep -q '^SMOKE_DONE' "$console" 2> /dev/null && break
    sleep 0.5
done
stamp "guest finished or gone"
sleep 3
grep -hE '^(SMOKE_RESULT|PROBE_RESULT|GLPROBE_RESULT|SMOKE_DONE|XEN_GUEST)' "$console" > "$out/summary.txt" 2> /dev/null || true
if [ "$mode" = native ]; then
    as_user podman logs "$ctr" > "$out/server-at-end.log" 2>&1 || true
    python3 "$work/src/qa/kvm/remote/verify_native.py" "$console" "$out/server-at-end.log" AMD \
        > "$out/verify-native.json" || true
    verdict=$(grep -o '"verdict": "[A-Z]*"' "$out/verify-native.json" || true)
    echo "CHECK verify-native ${verdict:-\"verdict\": \"MISSING\"}" >> "$out/summary.txt"
fi
cat "$out/summary.txt"
