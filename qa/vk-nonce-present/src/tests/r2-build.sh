#!/bin/bash
# Builds what the round-2 checks (r2-checks.sh) run, in localhost/lending-guest-clientbuild:f44
# without network:
#   r2-build.sh client    the client of /src, any revision of this tree, into /build/release
#   r2-build.sh doubles   the TEST DOUBLES of /tests, and expose-poke for r3-checks.sh, into
#                         /build/doubles; never shipped
set -euo pipefail
shopt -s nullglob
case $1 in
client)
    rm -rf /build/release
    mkdir -p /build/release
    cp /src/*.c /src/*.h /src/*.vert /src/*.frag /src/Makefile /build/release/
    make -C /build/release vk-nonce-present
    sha256sum /build/release/vk-nonce-present
    readelf -n /build/release/vk-nonce-present | grep 'Build ID'
    ;;
doubles)
    rm -rf /build/doubles
    mkdir -p /build/doubles
    flags="-std=c11 -Wall -Wextra -Werror -O2"
    cc $flags -fPIC -shared -o /build/doubles/radv-identity-shim.so /tests/radv-identity-shim.c
    cc $flags -fPIC -shared -o /build/doubles/stale-window-shim.so /tests/stale-window-shim.c -lxcb
    cc $flags -o /build/doubles/withhold-map /tests/withhold-map.c -lxcb
    cc $flags -fPIC -shared -o /build/doubles/expose-gate.so /tests/expose-gate.c -lxcb -lpthread
    cc $flags -o /build/doubles/expose-poke /tests/expose-poke.c -lxcb
    sha256sum /build/doubles/*
    ;;
*)
    echo "usage: r2-build.sh client|doubles" >&2
    exit 2
    ;;
esac
