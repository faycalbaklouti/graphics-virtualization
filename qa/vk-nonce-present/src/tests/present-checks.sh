#!/bin/bash
# vk-nonce-present under Xvfb, in localhost/lending-guest-clienttest:f44 (the template's Fedora
# release with the rebuilt Mesa RPMs installed), without network. Xvfb has no DRI3, so with
# MESA_VK_WSI_DEBUG=sw Mesa's X11 WSI presents by PutImage (wsi_common_x11.c uses MIT-SHM only with
# DRI3 and Present), the same path that RADV over virtio takes for lack of VK_EXT_external_memory_host.
#   present-checks.sh lavapipe  no GPU device. The shipped binary must refuse lavapipe. Then the
#                               TEST DOUBLE radv-identity-shim.so lets the same binary render,
#                               present and read back on lavapipe: software rendering only.
#   present-checks.sh gpu       the build host's AMD iGPU render node: real RADV on bare-metal
#                               amdgpu, not virtio, Xen or Qubes; the pre-fix and the fixed client.
# Mounts: /src (client/src), /build (release/, asan/, shim/ of the fixed source), /prefix (pre-fix
# release binary), /out (logs and captures). Exit status 0 only if every case behaved as expected.
set -euo pipefail
mode=$1
nonces=(1 3141592653)
unexpected=0

# run NAME WANT_RC CMD...: runs CMD with its output in /out/NAME.log and compares the exit status.
run() {
    local name=$1 want=$2 rc=0
    shift 2
    echo "== $name"
    printf '$ %s\n' "$*"
    "$@" > "/out/$name.log" 2>&1 || rc=$?
    cat "/out/$name.log"
    echo "exit status $rc (expected $want)"
    if [ "$rc" -ne "$want" ]; then
        echo "UNEXPECTED exit status in $name"
        unexpected=1
    fi
}

has() {
    if grep -qE -- "$2" "/out/$1.log"; then echo "ok: $1 has /$2/"; else echo "UNEXPECTED: $1 lacks /$2/"; unexpected=1; fi
}
lacks() {
    if grep -qE -- "$2" "/out/$1.log"; then echo "UNEXPECTED: $1 has /$2/"; unexpected=1; else echo "ok: $1 lacks /$2/"; fi
}

wrapper() {
    local path=/tmp/$1
    shift
    printf '#!/bin/sh\nexec env %s "$@"\n' "$*" > "$path"
    chmod +x "$path"
    echo "$path"
}

capture() {
    local name=$1 want=$2 wsi=$3 client=$4
    run "$name" "$want" env MESA_VK_WSI_DEBUG="$wsi" timeout 120 python3 /src/present_capture.py "/out/$name" "$client" "${nonces[@]}"
}

# shmget calls under strace show whether a run used MIT-SHM images: Mesa's alloc_shm calls shmget.
shmget_calls() {
    local name=$1 want=$2 calls
    shift 2
    run "$name" 0 strace -f -qq -e trace=shmget -o "/out/$name.strace" "$@"
    calls=$(grep -c 'shmget(' "/out/$name.strace" || true)
    echo "$name: $calls shmget calls (expected $want)"
    if [ "$calls" -ne "$want" ]; then
        echo "UNEXPECTED shmget count in $name"
        unexpected=1
    fi
}

# PutImage, not MIT-SHM, for both settings; the first case shows that the probe sees a shmget call.
wsi_path_checks() {
    local prefix=$1 client=$2
    shmget_calls "$prefix-probe-control" 1 python3 -c 'import ctypes; c = ctypes.CDLL(None); i = c.shmget(0, 4096, 0o1600); print("shmid", i); c.shmctl(i, 0, None)'
    shmget_calls "$prefix-path-sw" 0 env MESA_VK_WSI_DEBUG=sw timeout 120 python3 /src/present_capture.py "/out/$prefix-path-sw" "$client" 1
    shmget_calls "$prefix-path-sw-noshm" 0 env MESA_VK_WSI_DEBUG=sw,noshm timeout 120 python3 /src/present_capture.py "/out/$prefix-path-sw-noshm" "$client" 1
}

echo "== environment"
cat /etc/fedora-release
rpm -q mesa-vulkan-drivers mesa-dri-drivers vulkan-loader libdrm xorg-x11-server-Xvfb
ls -l /dev/dri 2>&1 || true
sha256sum /build/release/vk-nonce-present /build/asan/vk-nonce-present /build/shim/radv-identity-shim.so /prefix/vk-nonce-present
vulkaninfo --summary 2>&1 | sed -n '/^Devices:/,$p'
echo "per-device extensions that decide the WSI path:"
vulkaninfo 2>/dev/null | grep -E '^GPU[0-9]|^	deviceName|VK_EXT_external_memory_host|VK_KHR_present_wait |VK_KHR_present_id ' || true

exec 3< <(exec Xvfb -displayfd 1 -screen 0 1280x1024x24 -nolisten tcp 2> "/out/xvfb.log")
read -r -t 30 display <&3
export DISPLAY=:$display
echo "Xvfb ready on $DISPLAY"
xdpyinfo | sed -n '/^number of extensions/,/^default screen number/p'

case $mode in
lavapipe)
    run refuse-lavapipe 3 env MESA_VK_WSI_DEBUG=sw /build/release/vk-nonce-present 1 2
    has refuse-lavapipe '"llvmpipe[^"]*" driverID 13 "llvmpipe": rejected'
    has refuse-lavapipe 'refusing every other driver'
    lacks refuse-lavapipe '^PRESENTED'

    shim=/build/shim/radv-identity-shim.so
    new=$(wrapper new-shim "LD_PRELOAD=$shim" /build/release/vk-nonce-present)
    capture shim-sw 0 sw "$new"
    has shim-sw 'DEVICE name="TEST DOUBLE renamed software device"'
    has shim-sw 'DRIVER id=3 name="llvmpipe"'
    has shim-sw '2 of 2 frames matched; PASS'
    capture shim-sw-noshm 0 sw,noshm "$new"
    has shim-sw-noshm '2 of 2 frames matched; PASS'
    wsi_path_checks shim "$new"
    capture shim-asan-sw 0 sw "$(wrapper asan-shim "ASAN_OPTIONS=detect_leaks=0:verify_asan_link_order=0" \
        "UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1" "LD_PRELOAD=$shim" /build/asan/vk-nonce-present)"
    has shim-asan-sw '2 of 2 frames matched; PASS'
    lacks shim-asan-sw 'ERROR: AddressSanitizer|runtime error'
    # The pre-fix client needed VK_KHR_present_id and VK_KHR_present_wait, which lavapipe lacks.
    capture prefix-shim-sw 1 sw "$(wrapper prefix-shim "LD_PRELOAD=$shim" /prefix/vk-nonce-present)"
    has prefix-shim-sw 'lacks VK_KHR_present_id'
    ;;
gpu)
    # Xvfb has no DRI3: without MESA_VK_WSI_DEBUG=sw RADV cannot present to it.
    run radv-no-sw 5 /build/release/vk-nonce-present 1
    has radv-no-sw 'DRIVER id=3 name="radv"'
    has radv-no-sw 'no graphics queue of .* can present to this X11 window'
    lacks radv-no-sw '^PRESENTED'

    capture radv-sw 0 sw /build/release/vk-nonce-present
    has radv-sw 'DRIVER id=3 name="radv"'
    has radv-sw '2 of 2 frames matched; PASS'
    capture radv-sw-noshm 0 sw,noshm /build/release/vk-nonce-present
    has radv-sw-noshm '2 of 2 frames matched; PASS'
    wsi_path_checks radv /build/release/vk-nonce-present
    capture radv-asan-sw 0 sw "$(wrapper asan "ASAN_OPTIONS=detect_leaks=0" \
        "UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1" /build/asan/vk-nonce-present)"
    has radv-asan-sw '2 of 2 frames matched; PASS'
    lacks radv-asan-sw 'ERROR: AddressSanitizer|runtime error'

    # The pre-fix client waited for a present completion that the PutImage path never reports.
    capture prefix-radv-sw 1 sw /prefix/vk-nonce-present
    has prefix-radv-sw 'did not confirm the frame of nonce 1 within 10 s: VK_TIMEOUT'
    capture prefix-radv-sw-noshm 1 sw,noshm /prefix/vk-nonce-present
    has prefix-radv-sw-noshm 'did not confirm the frame of nonce 1 within 10 s: VK_TIMEOUT'
    ;;
*)
    echo "unknown mode: $mode" >&2
    exit 2
    ;;
esac

if [ "$unexpected" -eq 0 ]; then
    echo "PRESENT_CHECKS_PASS $mode"
else
    echo "PRESENT_CHECKS_FAIL $mode"
    exit 1
fi
