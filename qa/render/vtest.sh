#!/bin/sh
# CI comparison only: upstream Mesa client -> virglrenderer -> host llvmpipe.
# Never expose this protocol as a qube service or run it in dom0.
set -eu
umask 077
runtime=$(mktemp -d)
server=
cleanup() {
    if [ -n "$server" ]; then
        kill "$server" 2>/dev/null || :
        wait "$server" 2>/dev/null || :
    fi
    rm -f "$runtime/vtest.sock"
    rmdir "$runtime"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
export VTEST_SOCKET_NAME="$runtime/vtest.sock"
LIBGL_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe \
    virgl_test_server --no-loop-or-fork --use-egl-surfaceless \
    --socket-path "$VTEST_SOCKET_NAME" &
server=$!
i=0
while [ ! -S "$VTEST_SOCKET_NAME" ]; do
    kill -0 "$server" && [ "$i" -lt 100 ] || exit 1
    sleep 0.05
    i=$((i + 1))
done
LIBGL_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=virpipe timeout 20 ./render-check --vtest
wait "$server"
server=
