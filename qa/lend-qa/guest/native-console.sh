#!/bin/sh
# S03 guest console, run as root in the opted-in qube: the native-mode lines of
# qa/kvm/remote/guest/init, in the format qa/kvm/remote/verify_native.py reads. No `set -e`:
# every step's failure must still print its verdict line. Usage: native-console.sh VENDOR
set -u
vendor=${1:?usage: native-console.sh AMD}
verdict() { if [ "$1" -eq 0 ]; then echo PASS; else echo "FAIL(rc=$1)"; fi; }
result() { echo "SMOKE_RESULT $1=$2"; }
tmp=$(mktemp -d /tmp/lend-qa-native.XXXXXX)
trap 'rm -rf "$tmp"' EXIT

echo "SMOKE_BOOT mode=native kernel=$(uname -r)"
ls -l /dev/dri
pci=0
for d in /sys/bus/pci/devices/*; do
    [ -e "$d" ] || continue
    pci=$((pci + 1))
    echo "guest-pci| ${d##*/} $(cat "$d/vendor"):$(cat "$d/device") class=$(cat "$d/class")"
done
[ "$pci" -gt 0 ] || echo "guest-pci| none"
virtgpu-capset-probe /dev/dri/renderD128 drm
result capset_probe "$(verdict $?)"
render-check --native /dev/dri/renderD128 --write-rgba "$tmp/native.rgba"
result native_render_check "$(verdict $?)"
[ -s "$tmp/native.rgba" ] && echo "SMOKE native_rgba=$(od -An -tx1 "$tmp/native.rgba" | tr -d ' \n')"
if [ "$vendor" = "NVIDIA" ]; then
    GLPROBE_RGBA_FILE="$tmp/readback.rgba" gl-readback-probe zink NVK
else
    GLPROBE_RGBA_FILE="$tmp/readback.rgba" gl-readback-probe "$vendor"
fi
result native_gl_readback "$(verdict $?)"
[ -s "$tmp/readback.rgba" ] && echo "SMOKE readback_rgba_gz_b64=$(gzip -9nc "$tmp/readback.rgba" | base64 -w0)"
echo "SMOKE_DONE mode=native"
