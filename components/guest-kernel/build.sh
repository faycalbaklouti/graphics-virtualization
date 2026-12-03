#!/bin/bash
# Guest-only kernel for an isolated disposable PVH lab qube: the Qubes maintainer's pinned
# Linux stack, configured by Qubes' own gen-config plus guest.config. Never a dom0 kernel.
# Every stage runs in a rootless podman container under the CPU and memory caps of pins.env;
# nothing is installed on the build host and no stage touches a running kernel.
#   ./build.sh [STAGE...]   stages: image sources config kernel inventory (default: all five)
#   env: WORK  fresh, dedicated output directory on the build host.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=pins.env
. "$here/pins.env"
work=${WORK:?set WORK to a dedicated build directory}
mkdir -p -- "$work"
work=$(cd "$work" && pwd -P)
[ "$work" != / ] && [ "$work" != "$HOME" ] && [ "$work" != "$here" ] || exit 2
marker=$work/.qubes-virtgpu-guest-kernel
if [ ! -e "$marker" ]; then
    if [ -n "$(ls -A -- "$work")" ]; then
        echo "refusing nonempty, unmarked build directory: $work" >&2
        exit 2
    fi
    (umask 077; printf '%s\n' "$LINUX_COMMIT" > "$marker")
fi
[[ ! -L "$marker" && $(cat -- "$marker") == "$LINUX_COMMIT" ]] || exit 2
digest=${TOOLCHAIN_IMAGE##*:}
image=localhost/guest-kernel-toolchain:${digest:0:12}

run() {
    local stage=$1
    shift
    mkdir -p "$work/logs"
    podman run --rm --cpus="$BUILD_CPUS" --memory="$BUILD_MEMORY" --memory-swap="$BUILD_MEMORY" \
        "$@" -v "$work":/work -v "$here":/recipe:ro --env-file "$here/pins.env" \
        "$image" /recipe/kbuild.sh "$stage" 2>&1 | tee "$work/logs/$stage.log"
}

[ $# -gt 0 ] || set -- image sources config kernel inventory
for stage in "$@"; do
    case $stage in
    image)
        podman build --cpu-period=100000 --cpu-quota=$((BUILD_CPUS * 100000)) \
            --memory="$BUILD_MEMORY" --build-arg BASE="$TOOLCHAIN_IMAGE" -t "$image" "$here"
        ;;
    sources) run sources ;;
    config | kernel | inventory) run "$stage" --network=none ;;
    *)
        echo "unknown stage: $stage" >&2
        exit 2
        ;;
    esac
done
