#!/bin/bash
# Round-3 checks for review finding M1: after PRESENTED, the window shows exactly the announced
# frame until the ACK. Same container and mounts as r2-checks.sh: /src (that revision's
# nonce_oracle.py), /build/release (its client), /doubles (TEST DOUBLES and expose-poke from
# r2-build.sh), /tests, /out.
#   r3-checks.sh lavapipe|gpu REPEAT TEST...
# gpu:      the build host's AMD iGPU, real RADV on bare-metal amdgpu; reference only, not virtio,
#           Xen or Qubes. This is where round 2 ran the client on RADV.
# lavapipe: software rendering through the TEST DOUBLE radv-identity-shim.so.
# Each test runs expose_check.py REPEAT times and ends with "TEST <name> PASS" only if every run
# passed, else "TEST <name> FAIL"; the exit status is 0 only if every named test passed.
set -euo pipefail
mode=$1
repeat=$2
shift 2
client=/build/release/vk-nonce-present
failed=0
case $mode in
lavapipe) preload="/doubles/radv-identity-shim.so /doubles/expose-gate.so" ;;
gpu) preload=/doubles/expose-gate.so ;;
*) echo "unknown mode $mode" >&2; exit 2 ;;
esac

run_test() {
    local name=$1 check=$2 i rc bad=0
    echo "== TEST $name"
    for i in $(seq 1 "$repeat"); do
        rc=0
        env GATE_PRELOAD="$preload" MESA_VK_WSI_DEBUG=sw PYTHONPATH=/src PATH="/doubles:$PATH" \
            timeout 180 python3 /tests/expose_check.py "$check" "/out/$name/run-$i" "$client" 7 8 || rc=$?
        echo "run $i of $repeat: exit status $rc"
        [ "$rc" -eq 0 ] || bad=1
    done
    if [ "$bad" -eq 0 ]; then echo "TEST $name PASS"; else echo "TEST $name FAIL"; failed=1; fi
}

echo "== environment"
cat /etc/fedora-release
rpm -q mesa-vulkan-drivers vulkan-loader xorg-x11-server-Xvfb xwd netpbm-progs || true
sha256sum "$client" /doubles/* /src/nonce_oracle.py /tests/expose_check.py
exec 3< <(exec Xvfb -displayfd 1 -screen 0 1280x1024x24 -nolisten tcp 2> /out/xvfb.log)
read -r -t 30 display <&3
export DISPLAY=:$display
echo "Xvfb ready on $DISPLAY"

for t in "$@"; do
    case $t in
    m1-expose-after-presented-clear) run_test "$t" after-clear ;;
    m1-expose-after-presented-overlap) run_test "$t" after-overlap ;;
    m1-expose-before-first-present) run_test "$t" before-first ;;
    *) echo "unknown test $t" >&2; exit 2 ;;
    esac
done
if [ "$failed" -eq 0 ]; then echo "R3_CHECKS_PASS $mode $*"; else echo "R3_CHECKS_FAIL $mode $*"; exit 1; fi
