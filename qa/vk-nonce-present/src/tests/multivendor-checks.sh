#!/bin/bash
# Multi-vendor and Wayland positive/negative checks for vk-nonce-present (tier: container / test double).
# Mounts: /src (vk-src/src), /build (release/, asan/, shim/), /out (logs).
set -euo pipefail
bin=/build/release/vk-nonce-present
asan_bin=/build/asan/vk-nonce-present
shim=/build/shim/radv-identity-shim.so
unexpected=0

run() {
    local name=$1 want=$2 rc=0
    shift 2
    echo "== $name"
    "$@" > "/out/$name.log" 2>&1 || rc=$?
    echo "exit status $rc (expected $want)"
    if [ "$rc" -ne "$want" ]; then
        echo "UNEXPECTED exit status in $name"
        cat "/out/$name.log"
        unexpected=1
    fi
}

has() {
    if grep -qE -- "$2" "/out/$1.log"; then
        echo "ok: $1 has /$2/"
    else
        echo "UNEXPECTED: $1 lacks /$2/"
        cat "/out/$1.log"
        unexpected=1
    fi
}

lacks() {
    if grep -qE -- "$2" "/out/$1.log"; then
        echo "UNEXPECTED: $1 has /$2/"
        cat "/out/$1.log"
        unexpected=1
    else
        echo "ok: $1 lacks /$2/"
    fi
}

wrapper() {
    local path=/tmp/mv-$1
    shift
    printf '#!/bin/sh\nexec env %s "$@"\n' "$*" > "$path"
    chmod +x "$path"
    echo "$path"
}

echo "== environment"
cat /etc/fedora-release
sha256sum "$bin" "$asan_bin" "$shim"

# 1. CLI usage & UX checks
run cli-help 0 "$bin" --help
has cli-help '^usage: vk-nonce-present \[--driver anv\|nvk\|radv\] \[--wayland\] NONCE\.\.\.$'
run cli-bogus-driver 2 "$bin" --driver bogus 1
run cli-missing-driver 2 "$bin" --driver
run cli-dup-driver 2 "$bin" --driver nvk --driver anv 1
run cli-dup-wayland 2 "$bin" --wayland --wayland 1
run cli-driver-expect 2 "$bin" --driver nvk --expect 1
run cli-wayland-expect 2 "$bin" --wayland --expect 1
run cli-nvk-adj-repeat 2 "$bin" --driver nvk 5 5
has cli-nvk-adj-repeat 'nonce 5 follows itself at position 2'
run cli-nvk-nonadj-repeat 3 env -u DISPLAY -u WAYLAND_DISPLAY "$bin" --driver nvk 5 6 5
has cli-nvk-nonadj-repeat '^vk-nonce-present: no Vulkan device has driverID VK_DRIVER_ID_MESA_NVK\b'

# Start Xvfb for X11 checks
exec 3< <(exec Xvfb -displayfd 1 -screen 0 1280x1024x24 -nolisten tcp 2> /out/xvfb-mv.log)
read -r -t 30 display <&3
export DISPLAY=:$display
echo "Xvfb ready on $DISPLAY"

# 2. Unshimmed lavapipe rejection for every driver mode
run refuse-lvp-default 3 env MESA_VK_WSI_DEBUG=sw "$bin" 1 2
has refuse-lvp-default '^vk-nonce-present: no Vulkan device has driverID VK_DRIVER_ID_MESA_RADV\b'
lacks refuse-lvp-default '^PRESENTED'

run refuse-lvp-radv 3 env MESA_VK_WSI_DEBUG=sw "$bin" --driver radv 1 2
has refuse-lvp-radv '^vk-nonce-present: no Vulkan device has driverID VK_DRIVER_ID_MESA_RADV\b'
lacks refuse-lvp-radv '^PRESENTED'

run refuse-lvp-anv 3 env MESA_VK_WSI_DEBUG=sw "$bin" --driver anv 1 2
has refuse-lvp-anv '^vk-nonce-present: no Vulkan device has driverID VK_DRIVER_ID_INTEL_OPEN_SOURCE_MESA\b'
lacks refuse-lvp-anv '^PRESENTED'

run refuse-lvp-nvk 3 env MESA_VK_WSI_DEBUG=sw "$bin" --driver nvk 1 2
has refuse-lvp-nvk '^vk-nonce-present: no Vulkan device has driverID VK_DRIVER_ID_MESA_NVK\b'
lacks refuse-lvp-nvk '^PRESENTED'

# 3. Positive X11 selection & full pixel-exact capture for RADV (default & explicit), ANV, NVK (release + ASan)
w_radv_def=$(wrapper radv-def "LD_PRELOAD=$shim VK_SHIM_DRIVER_ID=3 VK_SHIM_VENDOR_ID=0x1002" "$bin")
run pos-x11-radv-default 0 env MESA_VK_WSI_DEBUG=sw timeout 120 python3 /src/present_capture.py /out/cap-radv-def "$w_radv_def" 1 3141592653
has pos-x11-radv-default 'vendorID=0x1002'
has pos-x11-radv-default 'DRIVER id=3 '
has pos-x11-radv-default '2 of 2 frames matched; PASS'

w_radv_exp=$(wrapper radv-exp "LD_PRELOAD=$shim VK_SHIM_DRIVER_ID=3 VK_SHIM_VENDOR_ID=0x1002" "$bin --driver radv")
run pos-x11-radv-explicit 0 env MESA_VK_WSI_DEBUG=sw timeout 120 python3 /src/present_capture.py /out/cap-radv-exp "$w_radv_exp" 1 3141592653
has pos-x11-radv-explicit 'vendorID=0x1002'
has pos-x11-radv-explicit 'DRIVER id=3 '
has pos-x11-radv-explicit '2 of 2 frames matched; PASS'

w_anv=$(wrapper anv "LD_PRELOAD=$shim VK_SHIM_DRIVER_ID=6 VK_SHIM_VENDOR_ID=0x8086" "$bin --driver anv")
run pos-x11-anv 0 env MESA_VK_WSI_DEBUG=sw timeout 120 python3 /src/present_capture.py /out/cap-anv "$w_anv" 1 3141592653
has pos-x11-anv 'vendorID=0x8086'
has pos-x11-anv 'DRIVER id=6 '
has pos-x11-anv '2 of 2 frames matched; PASS'

w_nvk=$(wrapper nvk "LD_PRELOAD=$shim VK_SHIM_DRIVER_ID=24 VK_SHIM_VENDOR_ID=0x10de" "$bin --driver nvk")
run pos-x11-nvk 0 env MESA_VK_WSI_DEBUG=sw timeout 120 python3 /src/present_capture.py /out/cap-nvk "$w_nvk" 1 3141592653
has pos-x11-nvk 'vendorID=0x10de'
has pos-x11-nvk 'DRIVER id=24 '
has pos-x11-nvk '2 of 2 frames matched; PASS'

w_nvk_asan=$(wrapper nvk-asan "ASAN_OPTIONS=detect_leaks=0:verify_asan_link_order=0 UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1 LD_PRELOAD=$shim VK_SHIM_DRIVER_ID=24 VK_SHIM_VENDOR_ID=0x10de" "$asan_bin --driver nvk")
run pos-x11-nvk-asan 0 env MESA_VK_WSI_DEBUG=sw timeout 120 python3 /src/present_capture.py /out/cap-nvk-asan "$w_nvk_asan" 7 42
has pos-x11-nvk-asan '2 of 2 frames matched; PASS'
lacks pos-x11-nvk-asan 'ERROR: AddressSanitizer|runtime error'

# 4. Negative cross-driver rejection (all 6 cross pairs)
run neg-radv-shim-wants-anv 3 env MESA_VK_WSI_DEBUG=sw LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=3 VK_SHIM_VENDOR_ID=0x1002 "$bin" --driver anv 1
has neg-radv-shim-wants-anv 'VK_DRIVER_ID_INTEL_OPEN_SOURCE_MESA'
lacks neg-radv-shim-wants-anv '^PRESENTED'

run neg-radv-shim-wants-nvk 3 env MESA_VK_WSI_DEBUG=sw LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=3 VK_SHIM_VENDOR_ID=0x1002 "$bin" --driver nvk 1
has neg-radv-shim-wants-nvk 'VK_DRIVER_ID_MESA_NVK'
lacks neg-radv-shim-wants-nvk '^PRESENTED'

run neg-anv-shim-wants-radv 3 env MESA_VK_WSI_DEBUG=sw LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=6 VK_SHIM_VENDOR_ID=0x8086 "$bin" 1
has neg-anv-shim-wants-radv 'VK_DRIVER_ID_MESA_RADV'
lacks neg-anv-shim-wants-radv '^PRESENTED'

run neg-anv-shim-wants-nvk 3 env MESA_VK_WSI_DEBUG=sw LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=6 VK_SHIM_VENDOR_ID=0x8086 "$bin" --driver nvk 1
has neg-anv-shim-wants-nvk 'VK_DRIVER_ID_MESA_NVK'
lacks neg-anv-shim-wants-nvk '^PRESENTED'

run neg-nvk-shim-wants-radv 3 env MESA_VK_WSI_DEBUG=sw LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=24 VK_SHIM_VENDOR_ID=0x10de "$bin" 1
has neg-nvk-shim-wants-radv 'VK_DRIVER_ID_MESA_RADV'
lacks neg-nvk-shim-wants-radv '^PRESENTED'

run neg-nvk-shim-wants-anv 3 env MESA_VK_WSI_DEBUG=sw LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=24 VK_SHIM_VENDOR_ID=0x10de "$bin" --driver anv 1
has neg-nvk-shim-wants-anv 'VK_DRIVER_ID_INTEL_OPEN_SOURCE_MESA'
lacks neg-nvk-shim-wants-anv '^PRESENTED'

# 5. Negative mismatched vendorID rejection (right driverID, wrong vendorID)
run neg-radv-wrong-vendor 3 env MESA_VK_WSI_DEBUG=sw LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=3 VK_SHIM_VENDOR_ID=0x10005 "$bin" 1
has neg-radv-wrong-vendor 'vendorID 0x1002'
lacks neg-radv-wrong-vendor '^PRESENTED'

run neg-anv-wrong-vendor 3 env MESA_VK_WSI_DEBUG=sw LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=6 VK_SHIM_VENDOR_ID=0x1002 "$bin" --driver anv 1
has neg-anv-wrong-vendor 'vendorID 0x8086'
lacks neg-anv-wrong-vendor '^PRESENTED'

run neg-nvk-wrong-vendor 3 env MESA_VK_WSI_DEBUG=sw LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=24 VK_SHIM_VENDOR_ID=0x1002 "$bin" --driver nvk 1
has neg-nvk-wrong-vendor 'vendorID 0x10de'
lacks neg-nvk-wrong-vendor '^PRESENTED'

# Also test driverID=27 (VK_DRIVER_ID_VULKAN_SC_EMULATION_ON_VULKAN) with vendor 0x10de is rejected by --driver nvk
run neg-nvk-wrong-driverid-27 3 env MESA_VK_WSI_DEBUG=sw LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=27 VK_SHIM_VENDOR_ID=0x10de "$bin" --driver nvk 1
has neg-nvk-wrong-driverid-27 'VK_DRIVER_ID_MESA_NVK'
lacks neg-nvk-wrong-driverid-27 '^PRESENTED'

# 6. Negative software-name rejection (right driverID and right vendorID, but software deviceName)
run neg-radv-llvmpipe-name 3 env MESA_VK_WSI_DEBUG=sw LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=3 VK_SHIM_VENDOR_ID=0x1002 VK_SHIM_DEVICE_NAME="llvmpipe spoof" "$bin" 1
lacks neg-radv-llvmpipe-name '^PRESENTED'

run neg-anv-lavapipe-name 3 env MESA_VK_WSI_DEBUG=sw LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=6 VK_SHIM_VENDOR_ID=0x8086 VK_SHIM_DEVICE_NAME="LavaPipe spoof" "$bin" --driver anv 1
lacks neg-anv-lavapipe-name '^PRESENTED'

run neg-nvk-llvmpipe-name 3 env MESA_VK_WSI_DEBUG=sw LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=24 VK_SHIM_VENDOR_ID=0x10de VK_SHIM_DEVICE_NAME="LLVMpipe NVK" "$bin" --driver nvk 1
lacks neg-nvk-llvmpipe-name '^PRESENTED'

# 7. Wayland presentation checks under headless weston
export XDG_RUNTIME_DIR=/tmp/xdg-wl
mkdir -p "$XDG_RUNTIME_DIR"
chmod 700 "$XDG_RUNTIME_DIR"
weston --backend=headless --renderer=pixman --socket=wl-test --no-config > /out/weston.log 2>&1 &
WESTON_PID=$!
trap 'kill "$WESTON_PID" 2>/dev/null || true' EXIT
for _ in $(seq 1 50); do
    [ -S "$XDG_RUNTIME_DIR/wl-test" ] && break
    sleep 0.1
done
if [ ! -S "$XDG_RUNTIME_DIR/wl-test" ]; then
    echo "UNEXPECTED: headless weston socket did not appear"
    cat /out/weston.log
    exit 1
fi
export WAYLAND_DISPLAY=wl-test
echo "Weston headless ready on WAYLAND_DISPLAY=$WAYLAND_DISPLAY (pid $WESTON_PID)"

wl_drive() {
    local name=$1; shift
    run "$name" 0 timeout 60 python3 - "$@" <<'PY'
import subprocess, sys
p = subprocess.Popen(sys.argv[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
presented = []
for line in p.stdout:
    sys.stdout.write(line)
    sys.stdout.flush()
    if line.startswith("PRESENTED nonce="):
        presented.append(line.strip())
        p.stdin.write("ACK\n")
        p.stdin.flush()
p.stdin.close()
rc = p.wait(timeout=30)
print(f"WL_DRIVE rc={rc} presented={len(presented)}")
sys.exit(rc if rc == 0 and len(presented) == 2 else 1)
PY
}

run neg-wl-refuse-lvp 3 "$bin" --driver nvk --wayland 1 2
has neg-wl-refuse-lvp '^vk-nonce-present: no Vulkan device has driverID VK_DRIVER_ID_MESA_NVK\b'
lacks neg-wl-refuse-lvp '^PRESENTED'

wl_drive pos-wl-radv env LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=3 VK_SHIM_VENDOR_ID=0x1002 "$bin" --wayland 1 3141592653
has pos-wl-radv '^WINDOW wayland width=256 height=128$'
has pos-wl-radv '^PRESENTED nonce=1$'
has pos-wl-radv '^PRESENTED nonce=3141592653$'
has pos-wl-radv 'the compositor presented nonce 1,'

wl_drive pos-wl-anv env LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=6 VK_SHIM_VENDOR_ID=0x8086 "$bin" --driver anv --wayland 10 20
has pos-wl-anv '^WINDOW wayland width=256 height=128$'
has pos-wl-anv 'DRIVER id=6 '
has pos-wl-anv '^PRESENTED nonce=10$'
has pos-wl-anv '^PRESENTED nonce=20$'

wl_drive pos-wl-nvk-revorder env LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=24 VK_SHIM_VENDOR_ID=0x10de "$bin" --wayland --driver nvk 111 222
has pos-wl-nvk-revorder '^WINDOW wayland width=256 height=128$'
has pos-wl-nvk-revorder 'vendorID=0x10de'
has pos-wl-nvk-revorder 'DRIVER id=24 '
has pos-wl-nvk-revorder '^PRESENTED nonce=111$'
has pos-wl-nvk-revorder '^PRESENTED nonce=222$'

wl_drive pos-wl-nvk-asan env ASAN_OPTIONS=detect_leaks=0:verify_asan_link_order=0 UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1 \
    LD_PRELOAD="$shim" VK_SHIM_DRIVER_ID=24 VK_SHIM_VENDOR_ID=0x10de "$asan_bin" --driver nvk --wayland 333 444
has pos-wl-nvk-asan '^PRESENTED nonce=444$'
lacks pos-wl-nvk-asan 'ERROR: AddressSanitizer|runtime error'

kill "$WESTON_PID" 2>/dev/null || true
wait "$WESTON_PID" 2>/dev/null || true

if [ "$unexpected" -eq 0 ]; then
    echo "MULTIVENDOR_CHECKS_PASS"
else
    echo "MULTIVENDOR_CHECKS_FAIL"
    exit 1
fi
