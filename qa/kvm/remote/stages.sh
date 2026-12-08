#!/bin/bash
# Build-host side of the KVM smoke harness (runs outside containers, never in dom0):
#   WORK=<dir made by run-kvm-smoke.sh> [RUN_ID=id] [MODES="..."] [CARGO_SEED=dir] stages.sh STAGE...
# Stages: sources host-image build guest-image initramfs run teardown
# WORK must hold the .qa-kvm-owner marker written when run-kvm-smoke.sh created it. Image,
# container and label names derive from that marker, so separate work dirs never collide.
# The native modes also need a host render node bound to i915 or amdgpu (found under DRM_SYSFS,
# default /sys/class/drm).
set -euo pipefail

die() {
    echo "stages.sh: $*" >&2
    exit 2
}

WORK=${WORK:-}
[[ "$WORK" =~ ^/[A-Za-z0-9._/-]+$ && "$WORK" != *..* ]] || die "WORK must be a safe absolute path"
[ -d "$WORK" ] && [ ! -L "$WORK" ] || die "WORK=$WORK is not a directory"
WORK=$(cd "$WORK" && pwd -P)
[ "$WORK" != / ] || die "WORK must not be /"
[ -f "$WORK/.qa-kvm-owner" ] || die "$WORK has no .qa-kvm-owner; refusing a directory this harness did not create"
PREFIX=$(cat "$WORK/.qa-kvm-owner")
[[ "$PREFIX" =~ ^qa-kvm-[0-9a-f]{8}$ ]] || die "malformed $WORK/.qa-kvm-owner"

MODES=${MODES:-crossdomain virgl venus}
for mode in $MODES; do
    case "$mode" in
        crossdomain | virgl | venus | native | native-control) ;;
        *) die "unknown mode '$mode'" ;;
    esac
done
RUN_ID=${RUN_ID:-$(date -u +%Y%m%dT%H%M%SZ)-$(od -An -N3 -tx1 /dev/urandom | tr -d ' \n')}
[[ "$RUN_ID" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || die "RUN_ID must be a single name starting with a letter or digit"
CARGO_SEED=${CARGO_SEED:-}
[ -z "$CARGO_SEED" ] || [[ "$CARGO_SEED" =~ ^/[A-Za-z0-9._/-]+$ ]] || die "CARGO_SEED must be a safe absolute path"

H=$WORK/harness/remote
HOST_IMG=localhost/$PREFIX-host:latest
GUEST_IMG=localhost/$PREFIX-guest:latest
GUEST_NATIVE_IMG=localhost/$PREFIX-guest-native:latest
NATIVE_SERVER_IMG=localhost/$PREFIX-native-server:latest
DRM_SYSFS=${DRM_SYSFS:-/sys/class/drm}
BACKEND_REPO=https://github.com/QubesOS/qubes-virtgpu-host
BACKEND_COMMIT=b81683f9b12d2e6aa3713da060af6aea92660d7b
CROSVM_REPO=https://chromium.googlesource.com/crosvm/crosvm
CROSVM_COMMIT=4f7ef5573dbbd5b7366772966303cec70be4efb9
PROXY_REPO=https://codeberg.org/drakulix/wl-cross-domain-proxy.git
PROXY_COMMIT=c6ce1ca89fb4d6f4f18d3aaf88324d40d4589177

in_host() { podman run --rm -v "$WORK:/work" "$@"; }
build_image() { podman build --build-arg "HARNESS_LABEL=$PREFIX" "$@"; }

wants() {
    local mode
    for mode in $MODES; do
        [ "$mode" != "$1" ] || return 0
    done
    return 1
}

# Prints "NODE VENDOR" for the first render node bound to a driver that has native contexts in
# the server's virglrenderer build (components/virtgpu-host: amdgpu and i915).
host_render_node() {
    local node driver
    for node in "$DRM_SYSFS"/renderD*; do
        [ -e "$node/device/driver" ] || continue
        driver=$(basename "$(readlink "$node/device/driver")")
        case "$driver" in
            i915) echo "/dev/dri/${node##*/} Intel"; return 0 ;;
            amdgpu) echo "/dev/dri/${node##*/} AMD"; return 0 ;;
        esac
    done
    return 1
}

checkout() {
    local dir=$1 repo=$2 commit=$3
    if [ ! -d "$dir/.git" ]; then
        git init -q "$dir"
        git -C "$dir" remote add origin "$repo"
    fi
    if ! git -C "$dir" cat-file -e "$commit^{commit}" 2>/dev/null; then
        git -C "$dir" fetch -q --depth 1 origin "$commit" || git -C "$dir" fetch -q origin
    fi
    git -C "$dir" checkout -q "$commit"
}

stage_sources() {
    mkdir -p "$WORK/src" "$WORK/cargo-home" "$WORK/out" "$WORK/logs"
    checkout "$WORK/src/qubes-virtgpu-host" "$BACKEND_REPO" "$BACKEND_COMMIT"
    checkout "$WORK/src/crosvm" "$CROSVM_REPO" "$CROSVM_COMMIT"
    git -C "$WORK/src/crosvm" submodule update -q --init --depth 1 third_party/minijail
    checkout "$WORK/src/wl-cross-domain-proxy" "$PROXY_REPO" "$PROXY_COMMIT"
    if [ -n "$CARGO_SEED" ] && [ ! -d "$WORK/cargo-home/registry" ]; then
        cp -a "$CARGO_SEED" "$WORK/cargo-home/registry"
    fi
}

stage_host_image() {
    build_image -t "$HOST_IMG" -f "$H/Containerfile.host" "$H"
    if wants native || wants native-control; then
        # The server as the native profile ships it, without the xen feature, which changes the
        # vhost-user wire format (see build.sh).
        podman build --label "qa.kvm.harness=$PREFIX" --build-arg PROFILE=native --build-arg TRANSPORT=kvm \
            -t "$NATIVE_SERVER_IMG" "$WORK/harness/virtgpu-host"
    fi
}

# Copies the native server and its native-only virglrenderer out of the image. Single files go
# through cat: copying system directories out of an image brings read-only directories along.
extract_native_server() {
    local dir=$WORK/out/native lib
    rm -rf -- "$dir"
    mkdir -p "$dir/lib"
    podman run --rm --entrypoint /bin/cat "$NATIVE_SERVER_IMG" /usr/local/bin/qubes-virtgpu-host \
        > "$dir/qubes-virtgpu-host"
    chmod 0755 "$dir/qubes-virtgpu-host"
    lib=$(podman run --rm --entrypoint /bin/sh "$NATIVE_SERVER_IMG" -c 'cd /usr/lib64 && ls libvirglrenderer.so.1.*')
    [[ "$lib" =~ ^libvirglrenderer\.so\.1\.[0-9.]+$ ]] || die "unexpected virglrenderer library '$lib'"
    podman run --rm --entrypoint /bin/cat "$NATIVE_SERVER_IMG" "/usr/lib64/$lib" > "$dir/lib/$lib"
    ln -s "$lib" "$dir/lib/libvirglrenderer.so.1"
}

stage_build() {
    local target targets=(proxy guest-tools)
    if wants crossdomain; then targets=(backend "${targets[@]}"); fi
    if wants crossdomain || wants native || wants native-control; then targets+=(crosvm); fi
    for target in "${targets[@]}"; do
        in_host --name "$PREFIX-build" "$HOST_IMG" bash /work/harness/remote/build.sh "$target"
    done
    mkdir -p "$WORK/out/bin"
    if wants crossdomain; then
        install -m 0755 "$WORK/target-backend/debug/qubes-virtgpu-host" "$WORK/out/bin/"
    fi
    if wants crossdomain || wants native || wants native-control; then
        install -m 0755 "$WORK/target-crosvm/release/crosvm" "$WORK/out/bin/"
    fi
    # The non-native --gpu track must never block the other tracks; a requested
    # virgl/venus mode without this binary fails later in stage_run instead.
    if wants virgl || wants venus; then
        if in_host --name "$PREFIX-build" "$HOST_IMG" bash /work/harness/remote/build.sh crosvm-gpu; then
            install -m 0755 "$WORK/target-crosvm-gpu/release/crosvm" "$WORK/out/bin/crosvm-gpu"
        else
            echo "crosvm-gpu build failed: requested virgl/venus modes will fail" >&2
        fi
    fi
    if wants native || wants native-control; then extract_native_server; fi
}

stage_guest_image() {
    local ctx=$WORK/out/guest-ctx
    rm -rf -- "$ctx"
    mkdir -p "$ctx"
    cp -r "$WORK/out/guest-bin" "$ctx/guest-bin"
    install -m 0755 "$H/guest/init" "$ctx/init"
    build_image -t "$GUEST_IMG" -f "$H/Containerfile.guest" "$ctx"
    if wants native; then
        build_image --build-arg "GUEST_IMAGE=$GUEST_IMG" -t "$GUEST_NATIVE_IMG" \
            -f "$H/Containerfile.guest-native" "$H"
    fi
}

make_initramfs() {
    podman run --rm --mount "type=image,source=$1,destination=/guest" -v "$WORK:/work" \
        "$HOST_IMG" bash /work/harness/remote/mkinitramfs.sh "$2"
}

stage_initramfs() {
    make_initramfs "$GUEST_IMG" guest-root
    if wants native; then make_initramfs "$GUEST_NATIVE_IMG" guest-native-root; fi
}

missing_inputs() {
    local file
    local needed=("out/vmlinuz")
    case "$1" in
        crossdomain) needed+=("out/guest-root.cpio.zst" "out/bin/crosvm" "out/bin/qubes-virtgpu-host") ;;
        native | native-control)
            needed+=("out/bin/crosvm" "out/native/qubes-virtgpu-host" "out/native/lib/libvirglrenderer.so.1")
            if [ "$1" = native ]; then needed+=("out/guest-native-root.cpio.zst"); else needed+=("out/guest-root.cpio.zst"); fi
            ;;
        *) needed+=("out/guest-root.cpio.zst" "out/bin/crosvm-gpu") ;;
    esac
    for file in "${needed[@]}"; do
        [ -e "$WORK/$file" ] || printf '%s ' "$file"
    done
}

stage_run() {
    local runs=$WORK/runs/$RUN_ID mode missing rc gpu status=0
    local extra
    [ ! -e "$runs" ] || die "run $RUN_ID already exists in $WORK/runs"
    mkdir -p "$runs"
    for mode in $MODES; do
        mkdir -p "$runs/$mode"
        missing=$(missing_inputs "$mode")
        if [ -n "$missing" ]; then
            echo "RUNNER mode=$mode status=1 reason=not-built missing=${missing% }" > "$runs/$mode/summary.txt"
            echo "mode $mode: FAILED, requested but not built (missing ${missing% })" >&2
            status=1
            continue
        fi
        extra=()
        if [ "$mode" = native ] || [ "$mode" = native-control ]; then
            if ! gpu=$(host_render_node); then
                echo "RUNNER mode=$mode status=1 reason=no-supported-gpu" > "$runs/$mode/summary.txt"
                echo "mode $mode: FAILED, no render node bound to i915 or amdgpu on this host" >&2
                status=1
                continue
            fi
            extra=(--device "${gpu% *}" -e "NATIVE_RENDER_NODE=${gpu% *}" -e "NATIVE_VENDOR=${gpu#* }")
        fi
        echo "== mode $mode"
        rc=0
        podman run --rm --name "$PREFIX-run-$mode" --device /dev/kvm "${extra[@]}" --group-add keep-groups \
            -v "$WORK:/work" "$HOST_IMG" bash /work/harness/remote/run-smoke.sh "$mode" "/work/runs/$RUN_ID/$mode" ||
            rc=$?
        if [ ! -s "$runs/$mode/summary.txt" ]; then
            echo "RUNNER mode=$mode status=1 reason=no-summary runner_exit=$rc" > "$runs/$mode/summary.txt"
            [ "$rc" -ne 0 ] || rc=1
        fi
        if [ "$rc" -ne 0 ]; then
            echo "mode $mode: FAILED, runner exit status $rc" >&2
            status=1
        fi
    done
    cat "$runs"/*/summary.txt | grep '^RUNNER' > "$runs/run-summary.txt" || true
    echo "RUN_DIR=$runs status=$status"
    return "$status"
}

stage_teardown() {
    local names images
    names=$(podman ps -a --format '{{.Names}}' | grep -E "^$PREFIX-" || true)
    if [ -n "$names" ]; then podman rm -f $names; fi
    images=$(podman images -a -q --filter "label=qa.kvm.harness=$PREFIX" | sort -u)
    if [ -n "$images" ]; then podman rmi -f $images; fi
    rm -rf -- "$WORK/target-backend" "$WORK/target-proxy" "$WORK/target-crosvm" "$WORK/target-crosvm-gpu" \
        "$WORK/cargo-home" "$WORK/out" "$WORK/src"
    echo "teardown done; kept $WORK/harness, runs and logs"
}

for stage in "$@"; do
    case "$stage" in
        sources) stage_sources ;;
        host-image) stage_host_image ;;
        build) stage_build ;;
        guest-image) stage_guest_image ;;
        initramfs) stage_initramfs ;;
        run) stage_run ;;
        teardown) stage_teardown ;;
        *) die "unknown stage $stage" ;;
    esac
done
