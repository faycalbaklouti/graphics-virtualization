#!/bin/bash
# Runs inside the host image (with /dev/kvm) for one mode and leaves all evidence in RUN_DIR:
#   run-smoke.sh crossdomain|virgl|venus|native|native-control RUN_DIR
# Only the native modes get a host render node: NATIVE_RENDER_NODE (i915 or amdgpu) and
# NATIVE_VENDOR, the word the guest's GL renderer must contain. native-control boots the guest
# root with Fedora's own Mesa instead of the rebuilt one.
set -euo pipefail
mode=$1
run=$2
out=/work/out
bin=/work/out/bin
mkdir -p "$run"
export XDG_RUNTIME_DIR=$run/xdg
mkdir -p -m 0700 "$XDG_RUNTIME_DIR"
cmdline="console=ttyS0 panic=-1 loglevel=4 rdinit=/init smoke.mode=$mode"
pids=()

# Evidence is written on every exit path, so a failing step never drops the
# captures or the guest/host capset traces gathered before it.
finish() {
    local rc=$? pid status=0 verdict need
    [ "$rc" -eq 0 ] || status=1
    for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
    wait 2>/dev/null || true
    touch "$run/console.log"
    grep -E '^PROBE|virtio-gpu-features|^(virgl|blob resources|context init|cap sets|host visible region) +:' \
        "$run/console.log" > "$run/guest-capset-trace.txt" || true
    if [ -s "$run/backend.log" ]; then
        grep -E 'GpuBackend using capsets|Get shmem config|process_gpu_command: (GetCapset|Ctx|Resource)' \
            "$run/backend.log" > "$run/host-capset-trace.txt" || true
        grep -oE 'process_gpu_command: [A-Za-z0-9]+' "$run/backend.log" | sort | uniq -c | sort -rn \
            > "$run/backend-commands.txt" || true
    elif [ -s "$run/crosvm.log" ]; then
        grep -iE 'capset|context|virgl|venus|render_server|gl_version|GLSL' "$run/crosvm.log" \
            > "$run/host-capset-trace.txt" || true
    fi
    {
        grep -hE '^(SMOKE_RESULT|PROBE_RESULT|GLPROBE_RESULT|SMOKE_DONE)' "$run/console.log" || true
        for f in "$run"/verify-*.json; do
            if [ -e "$f" ]; then
                verdict=$(grep -o '"verdict": "[A-Z]*"' "$f" || true)
                echo "CHECK $(basename "$f" .json) ${verdict:-\"verdict\": \"MISSING\"}"
            fi
        done
    } > "$run/summary.txt"
    if ! grep -q '^SMOKE_DONE' "$run/summary.txt" || grep -qE '=FAIL|"(FAIL|MISSING)"' "$run/summary.txt"; then
        status=1
    fi
    case "$mode" in
        native) need=(native) ;;
        crossdomain) need=(shm egl) ;;
        *) need=() ;;
    esac
    for f in "${need[@]}"; do
        grep -q "^CHECK verify-$f \"verdict\": \"PASS\"\$" "$run/summary.txt" || status=1
    done
    echo "RUNNER mode=$mode status=$status" >> "$run/summary.txt"
    cat "$run/summary.txt"
    exit "$status"
}
trap finish EXIT

wait_for() {
    local deadline=$((SECONDS + $1))
    shift
    until "$@"; do
        ((SECONDS < deadline)) || return 1
        sleep 0.2
    done
}

console_has() { grep -qE "$1" "$run/console.log"; }

record_versions() {
    {
        echo "date_utc=$(date -u +%FT%TZ) mode=$mode host_kernel=$(uname -r)"
        if [ "$mode" = native ] || [ "$mode" = native-control ]; then
            echo "backend=native profile of components/virtgpu-host, TRANSPORT=kvm, patches 0001-0003:"
            grep -E '^ARG (UPSTREAM|VIRGLRENDERER|DRM_RENDERERS)=' /work/harness/virtgpu-host/Containerfile | sort -u
            sha256sum "$out/native/qubes-virtgpu-host" "$out/native/lib/libvirglrenderer.so.1"
            local dev=/sys/class/drm/${NATIVE_RENDER_NODE##*/}/device
            echo "host_gpu=$NATIVE_RENDER_NODE driver=$(readlink "$dev/driver" | sed 's,.*/,,') pci=$(cat "$dev/vendor" "$dev/device" | paste -sd:)"
        else
            echo "backend=qubes-virtgpu-host $(git -C /work/src/qubes-virtgpu-host rev-parse HEAD) (default features, no xen)"
        fi
        echo "crosvm=$(git -C /work/src/crosvm rev-parse HEAD)"
        echo "wl-cross-domain-proxy=$(git -C /work/src/wl-cross-domain-proxy rev-parse HEAD)"
        echo "guest_kernel=$(cat "$out/kernel-version")"
        echo "container_dri_nodes=$(ls /dev/dri 2>/dev/null || echo none)"
        (cd /work/harness && sha256sum remote/*.py remote/*.sh remote/guest/*)
        rpm -q weston virglrenderer mesa-dri-drivers mesa-vulkan-drivers
    } > "$run/versions.txt"
}

capture() {
    local shot marker
    marker=$(grep -oE "SMOKE_SURFACE_PRESENTED mode=$1 .*marker=[0-9a-f]+" "$run/console.log" |
        grep -oE '[0-9a-f]+$')
    (cd "$run" && WAYLAND_DISPLAY=wayland-host weston-screenshooter) >> "$run/screenshooter.log" 2>&1
    shot=$(ls -t "$run"/wayland-screenshot-*.png | head -n 1)
    mv "$shot" "$run/capture-$1.png"
    python3 /work/harness/remote/verify_capture.py --marker "$marker" "$run/capture-$1.png" \
        > "$run/verify-$1.json" || true
}

# Headless Weston for the cross-domain channel, then the server SERVER with CAPSETS; any further
# arguments are environment assignments for the server.
start_backend() {
    local server=$1 capsets=$2
    shift 2
    weston --backend=headless --renderer=pixman --shell=kiosk --socket=wayland-host \
        --width=640 --height=480 --idle-time=0 --debug > "$run/weston.log" 2>&1 &
    pids+=($!)
    wait_for 30 test -S "$XDG_RUNTIME_DIR/wayland-host"
    env "$@" WAYLAND_DISPLAY=wayland-host RUST_LOG=debug "$server" \
        --socket-path "$XDG_RUNTIME_DIR/gpu.sock" --capset "$capsets" > "$run/backend.log" 2>&1 &
    pids+=($!)
    wait_for 30 test -S "$XDG_RUNTIME_DIR/gpu.sock"
}

run_crossdomain() {
    start_backend "$bin/qubes-virtgpu-host" cross-domain
    mkfifo "$run/console.in"
    timeout 900 "$bin/crosvm" run --disable-sandbox --cpus 2 --mem 4096 \
        --serial type=stdout,hardware=serial,num=1,console=true,stdin=true \
        --vhost-user "gpu,max-queue-size=1024,socket=$XDG_RUNTIME_DIR/gpu.sock" \
        --initrd "$out/guest-root.cpio.zst" -p "$cmdline" "$out/vmlinuz" \
        < "$run/console.in" > "$run/console.log" 2> "$run/crosvm.log" &
    local vm=$!
    exec 3> "$run/console.in"
    local client
    for client in shm egl; do
        wait_for 300 console_has "SMOKE_SURFACE_PRESENTED mode=$client|SMOKE_DONE" || break
        if console_has "SMOKE_SURFACE_PRESENTED mode=$client"; then
            capture "$client"
            echo ACK >&3
        fi
    done
    local rc=0
    wait "$vm" || rc=$?
    echo "crosvm exit status $rc" >> "$run/crosvm.log"
}

# The native profile's capsets, as the gpu-lifecycle hook starts them for a native qube. The guest
# root is the one with the rebuilt Mesa, or for the control the one with Fedora's Mesa. The native
# mode's console is then checked here, outside the guest, by verify_native.py.
run_native() {
    local rc=0 root=$1
    start_backend "$out/native/qubes-virtgpu-host" cross-domain,drm "LD_LIBRARY_PATH=$out/native/lib"
    timeout 900 "$bin/crosvm" run --disable-sandbox --cpus 2 --mem 4096 \
        --serial type=stdout,hardware=serial,num=1,console=true \
        --vhost-user "gpu,max-queue-size=1024,socket=$XDG_RUNTIME_DIR/gpu.sock" \
        --initrd "$out/$root.cpio.zst" -p "$cmdline smoke.vendor=$NATIVE_VENDOR" \
        "$out/vmlinuz" < /dev/null > "$run/console.log" 2> "$run/crosvm.log" || rc=$?
    echo "crosvm exit status $rc" >> "$run/crosvm.log"
    if [ "$mode" = native ]; then
        python3 /work/harness/remote/verify_native.py "$run/console.log" "$run/backend.log" "$NATIVE_VENDOR" \
            > "$run/verify-native.json" || true
    fi
}

run_gpu() {
    local gpu=$1
    shift
    local rc=0
    LIBGL_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe \
        VK_DRIVER_FILES=/usr/share/vulkan/icd.d/lvp_icd.x86_64.json \
        timeout 900 "$bin/crosvm-gpu" --log-level=info,rutabaga_gfx=debug,devices::virtio::gpu=debug \
        run --disable-sandbox --cpus 2 --mem 4096 \
        --serial type=stdout,hardware=serial,num=1,console=true \
        --gpu "$gpu" "$@" \
        --initrd "$out/guest-root.cpio.zst" -p "$cmdline" "$out/vmlinuz" \
        < /dev/null > "$run/console.log" 2> "$run/crosvm.log" || rc=$?
    echo "crosvm exit status $rc" >> "$run/crosvm.log"
}

record_versions
case "$mode" in
    crossdomain) run_crossdomain ;;
    virgl) run_gpu "backend=virglrenderer,context-types=virgl:virgl2,egl=true,surfaceless=true,gles=true" ;;
    venus)
        run_gpu "backend=virglrenderer,context-types=venus,vulkan=true,egl=true,surfaceless=true" \
            --gpu-render-server "path=/usr/libexec/virgl_render_server"
        ;;
    native) run_native guest-native-root ;;
    native-control) run_native guest-root ;;
    *) echo "unknown mode $mode" >&2; exit 2 ;;
esac
