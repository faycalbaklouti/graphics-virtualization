#!/bin/bash
# Runs inside the host image with the per-run work dir mounted at /work:
#   build.sh backend|crosvm|crosvm-gpu|proxy|guest-tools
set -euo pipefail

BACKEND_COMMIT=b81683f9b12d2e6aa3713da060af6aea92660d7b
export CARGO_HOME=/work/cargo-home
export CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-8}"
GUEST_SRC=/work/harness/remote/guest

build_backend() {
    cd /work/src/qubes-virtgpu-host
    test "$(git rev-parse HEAD)" = "$BACKEND_COMMIT"
    # Default features on purpose: the `xen` feature changes the vhost-user
    # memory-region wire format and cannot talk to a KVM VMM such as crosvm.
    cargo build --locked --offline --target-dir /work/target-backend
}

build_crosvm() {
    cd /work/src/crosvm
    cargo build --locked --release --no-default-features --target-dir /work/target-crosvm
}

build_crosvm_gpu() {
    cd /work/src/crosvm
    cargo build --locked --release --no-default-features --features gpu,virgl_renderer \
        --target-dir /work/target-crosvm-gpu
}

build_proxy() {
    cd /work/src/wl-cross-domain-proxy
    cargo build --locked --release --target-dir /work/target-proxy
}

build_guest_tools() {
    local out=/work/out/guest-bin gen=/work/out/gen
    local xml=/usr/share/wayland-protocols/stable/xdg-shell/xdg-shell.xml
    mkdir -p "$out" "$gen"
    wayland-scanner client-header "$xml" "$gen/xdg-shell-client-protocol.h"
    wayland-scanner private-code "$xml" "$gen/xdg-shell-protocol.c"
    gcc -O2 -Wall -Wextra -Werror -o "$out/virtgpu-capset-probe" "$GUEST_SRC/virtgpu-capset-probe.c"
    gcc -O2 -Wall -Wextra -Werror -I"$gen" -o "$out/shm-pattern-client" \
        "$GUEST_SRC/shm-pattern-client.c" "$gen/xdg-shell-protocol.c" \
        -lwayland-client -lwayland-egl -lEGL -lGLESv2
    gcc -O2 -Wall -Wextra -Werror -o "$out/gl-readback-probe" "$GUEST_SRC/gl-readback-probe.c" \
        -lEGL -lGLESv2
    local -a cflags libs
    read -ra cflags <<< "$(pkg-config --cflags egl glesv2 gbm libdrm)"
    read -ra libs <<< "$(pkg-config --libs egl glesv2 gbm libdrm)"
    gcc -O2 -std=c11 -Wall -Wextra -Werror "${cflags[@]}" -o "$out/render-check" \
        /work/harness/render/render-check.c "${libs[@]}"
    install -m 0755 /work/target-proxy/release/wl-cross-domain-proxy "$out/"
}

case "${1:?usage: build.sh backend|crosvm|crosvm-gpu|proxy|guest-tools}" in
    backend) build_backend ;;
    crosvm) build_crosvm ;;
    crosvm-gpu) build_crosvm_gpu ;;
    proxy) build_proxy ;;
    guest-tools) build_guest_tools ;;
    *) echo "unknown target $1" >&2; exit 2 ;;
esac
