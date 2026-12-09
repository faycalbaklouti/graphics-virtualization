#!/bin/bash
# Round-2 checks: one named test per review finding, under Xvfb in
# localhost/lending-guest-clienttest:f44-validation without network. The same tests run against
# every revision of the client (round 1, round 2 and each mutant), so they take their subjects
# from mounts: /src (that revision's present_capture.py and nonce_oracle.py), /build/release (its
# client), /doubles (the TEST DOUBLES that r2-build.sh builds), /out (logs).
#   r2-checks.sh lavapipe|gpu TEST...
# lavapipe: no GPU device; the TEST DOUBLE radv-identity-shim.so lets the client run on lavapipe,
#           software rendering only. Every test below assumes this mode except f4-validation-layer.
# gpu:      the build host's AMD iGPU, real RADV on bare-metal amdgpu; reference only, not virtio,
#           Xen or Qubes.
# Each test ends with "TEST <name> PASS" or "TEST <name> FAIL"; the exit status is 0 only if
# every named test passed.
set -euo pipefail
mode=$1
shift
client=/build/release/vk-nonce-present
failed=0
bad=0
case $mode in
lavapipe) preload=/doubles/radv-identity-shim.so ;;
gpu) preload= ;;
*) echo "unknown mode $mode" >&2; exit 2 ;;
esac

check() {
    local what=$1
    shift
    if "$@"; then echo "ok: $what"; else echo "NOT OK: $what"; bad=1; fi
}
has() { grep -qE -- "$2" "$1"; }
lacks() { ! grep -qE -- "$2" "$1"; }
show() { local f; for f in "$@"; do echo "--- $f"; cat "$f"; done; }
begin() { bad=0; mkdir -p "/out/$1"; echo "== TEST $1"; }
end() { if [ "$bad" -eq 0 ]; then echo "TEST $1 PASS"; else echo "TEST $1 FAIL"; failed=1; fi; }

# F1: a nonce equal to its predecessor is refused before any Vulkan or X work; a repeat that is
# not adjacent passes the argument check (and then exits 3 here: lavapipe is no RADV).
t_f1_refuse_adjacent() {
    local t=f1-refuse-adjacent d=/out/f1-refuse-adjacent rc args
    begin $t
    for args in "5 5" "5 6 6" "5 6 5"; do
        rc=0
        env -u DISPLAY -u LD_PRELOAD "$client" $args > "$d/out" 2> "$d/err" < /dev/null || rc=$?
        echo "\$ vk-nonce-present $args: exit status $rc"
        show "$d/out" "$d/err"
        if [ "$args" = "5 6 5" ]; then
            check "'$args' passes the argument check (exit status 3)" [ "$rc" -eq 3 ]
        else
            check "'$args' refused with exit status 2" [ "$rc" -eq 2 ]
            check "'$args' printed nothing on stdout" [ ! -s "$d/out" ]
        fi
    done
    end $t
}

# F1: the window already shows the expected image and presents never reach it (TEST DOUBLE
# stale-window-shim.so). The client must time out (exit 9) without printing PRESENTED.
t_f1_stale_window() {
    local t=f1-stale-window d=/out/f1-stale-window rc=0
    begin $t
    python3 /src/nonce_oracle.py expect 7 > "$d/expect-7.ppm"
    # stdin is a pipe that stays open and silent: neither input nor EOF stops the client before it
    # would print PRESENTED, and the driver kills it once it does (it would wait for an ACK).
    timeout 90 python3 - "$d/out" "$d/err" env MESA_VK_WSI_DEBUG=sw STALE_WINDOW_PPM="$d/expect-7.ppm" \
        LD_PRELOAD="${preload:+$preload:}/doubles/stale-window-shim.so" "$client" 7 <<'EOF' || rc=$?
import subprocess, sys
with open(sys.argv[1], "w") as out, open(sys.argv[2], "w") as err:
    p = subprocess.Popen(sys.argv[3:], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, text=True)
    for line in p.stdout:
        out.write(line)
        out.flush()
        if line.startswith("PRESENTED"):
            p.kill()
            break
    rc = p.wait()
sys.exit(rc if rc >= 0 else 128 - rc)
EOF
    echo "exit status $rc"
    show "$d/out" "$d/err"
    check "the double painted the expected image into the window first" has "$d/err" '^stale-window-shim: painted '
    check "the double dropped the present" has "$d/err" '^stale-window-shim: dropped the present'
    check "exit status 9: the window did not show the frame" [ "$rc" -eq 9 ]
    check "no PRESENTED line" lacks "$d/out" '^PRESENTED'
    end $t
}

# F2: a client that repeats an earlier nonce (TEST DOUBLE: the real client run with 1 2 1,
# whatever it is asked for) must fail a harness that asked for 1 2 3.
t_f2_repeat_nonce() {
    local t=f2-repeat-nonce d=/out/f2-repeat-nonce rc=0
    begin $t
    printf '#!/bin/sh\n# TEST DOUBLE: draws and prints the nonces 1 2 1, whatever it is asked for.\nexec env LD_PRELOAD=%s %s 1 2 1\n' \
        "$preload" "$client" > "$d/repeat-client"
    chmod +x "$d/repeat-client"
    MESA_VK_WSI_DEBUG=sw timeout 120 python3 /src/present_capture.py "$d" "$d/repeat-client" 1 2 3 > "$d/log" 2>&1 || rc=$?
    echo "exit status $rc"
    show "$d/log"
    check "the double presented three frames" [ "$(grep -c '^client: PRESENTED nonce=' "$d/log")" -eq 3 ]
    check "harness exit status 1" [ "$rc" -eq 1 ]
    check "harness verdict FAIL" has "$d/log" 'frames matched; FAIL$'
    end $t
}

# F2: PRESENTED before any WINDOW line (TEST DOUBLE shell client) must fail without a traceback.
t_f2_presented_before_window() {
    local t=f2-presented-before-window d=/out/f2-presented-before-window rc=0
    begin $t
    printf '#!/bin/sh\n# TEST DOUBLE: prints PRESENTED before any WINDOW line, then waits for stdin to close.\necho PRESENTED nonce=1\nexec cat > /dev/null\n' \
        > "$d/early-client"
    chmod +x "$d/early-client"
    timeout 60 python3 /src/present_capture.py "$d" "$d/early-client" 1 > "$d/log" 2>&1 || rc=$?
    echo "exit status $rc"
    show "$d/log"
    check "harness exit status 1" [ "$rc" -eq 1 ]
    check "harness verdict FAIL" has "$d/log" 'frames matched; FAIL$'
    check "no Python traceback" lacks "$d/log" '^Traceback'
    end $t
}

# F4: the Khronos validation layer over ten frames, more than the swapchain has images. Since
# SDK 1.4.313 it reports a semaphore signalled while a present may still wait on it as
# VUID-vkQueueSubmit-pSignalSemaphores-00067.
t_f4_validation_layer() {
    local t=f4-validation-layer d=/out/f4-validation-layer rc=0 errors
    begin $t
    rpm -q vulkan-validation-layers
    printf '#!/bin/sh\nexec env LD_PRELOAD=%s %s "$@"\n' "$preload" "$client" > "$d/client"
    chmod +x "$d/client"
    env VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation VK_LOADER_DEBUG=layer MESA_VK_WSI_DEBUG=sw \
        timeout 300 python3 /src/present_capture.py "$d" "$d/client" 1 2 3 4 5 6 7 8 9 10 > "$d/log" 2>&1 || rc=$?
    echo "exit status $rc"
    grep -E 'instance layer "VK_LAYER_KHRONOS_validation"|swapchain of|frames matched' "$d/log" | sort | uniq -c
    errors=$(grep -c 'Validation Error' "$d/log" || true)
    echo "validation errors: $errors"
    grep -o 'VUID-[A-Za-z0-9_-]*' "$d/log" | sort | uniq -c || true
    grep -m 2 -A 4 'Validation Error' "$d/log" || true
    check "the loader inserted the validation layer" has "$d/log" 'instance layer "VK_LAYER_KHRONOS_validation"'
    check "no validation error" [ "$errors" -eq 0 ]
    check "10 of 10 frames matched" has "$d/log" '10 of 10 frames matched; PASS$'
    end $t
}

# F5: a stand-in window manager (TEST DOUBLE withhold-map) never maps the window and sends it
# events that the client must ignore. The client must give up 10 s after mapping on the monotonic
# clock (exit 7, 9.5 to 15 s after the MapRequest), for a burst and for a steady stream of events.
t_f5() {
    local t=$1 min_sent=$2 d=/out/$1 rc=0 ready= elapsed sent
    shift 2
    begin $t
    exec 4< <(exec /doubles/withhold-map "$@" 2> "$d/wm.err")
    read -r -t 10 ready <&4 || true
    check "the double holds the substructure redirect" [ "$ready" = READY ]
    env MESA_VK_WSI_DEBUG=sw LD_PRELOAD="$preload" timeout 90 "$client" 1 < /dev/null > "$d/out" 2> "$d/err" || rc=$?
    timeout 70 cat <&4 > "$d/wm.out" || true
    exec 4<&-
    echo "exit status $rc"
    show "$d/out" "$d/err" "$d/wm.out" "$d/wm.err"
    elapsed=$(sed -n 's/^WINDOW_GONE after \([0-9.]*\) s$/\1/p' "$d/wm.out")
    sent=$(sed -n 's/^SENT \([0-9]*\)$/\1/p' "$d/wm.out")
    check "the double withheld the map and saw the window go" [ -n "$elapsed" ]
    check "the double sent at least $min_sent events" [ "${sent:-0}" -ge "$min_sent" ]
    check "exit status 7: not exposed" [ "$rc" -eq 7 ]
    check "no WINDOW line" lacks "$d/out" '^WINDOW'
    check "gave up 9.5 to 15 s after the MapRequest (${elapsed:-no} s)" \
        awk -v e="${elapsed:-0}" 'BEGIN { exit !(e >= 9.5 && e <= 15) }'
    end $t
}

echo "== environment"
cat /etc/fedora-release
rpm -q mesa-vulkan-drivers vulkan-loader vulkan-validation-layers xorg-x11-server-Xvfb || true
sha256sum "$client" /doubles/* /src/present_capture.py /src/nonce_oracle.py
exec 3< <(exec Xvfb -displayfd 1 -screen 0 1280x1024x24 -nolisten tcp 2> /out/xvfb.log)
read -r -t 30 display <&3
export DISPLAY=:$display
echo "Xvfb ready on $DISPLAY"

for t in "$@"; do
    case $t in
    f1-refuse-adjacent) t_f1_refuse_adjacent ;;
    f1-stale-window) t_f1_stale_window ;;
    f2-repeat-nonce) t_f2_repeat_nonce ;;
    f2-presented-before-window) t_f2_presented_before_window ;;
    f4-validation-layer) t_f4_validation_layer ;;
    f5-expose-wait-burst) t_f5 f5-expose-wait-burst 300 burst 300 ;;
    f5-expose-wait-stream) t_f5 f5-expose-wait-stream 400 stream 20 30 ;;
    *) echo "unknown test $t" >&2; exit 2 ;;
    esac
done
if [ "$failed" -eq 0 ]; then echo "R2_CHECKS_PASS $mode $*"; else echo "R2_CHECKS_FAIL $mode $*"; exit 1; fi
