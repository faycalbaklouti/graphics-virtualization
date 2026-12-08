#!/bin/bash
# Builds Debian 13's Xen 4.20 tool libraries with components/xen-pvh-layout's libxl patch (x86 PVH
# virtio-mmio), without the hypervisor, and copies the patched libxenlight to WORK/art/libxl.
#   libxl-build.sh WORK      (as WORK's owner; uses sudo only for apt)
set -euo pipefail
work=${1:?usage: libxl-build.sh WORK}
test -f "$work/.owner"
version=4.20.4+63-g7abfd2bce2-0+deb13u1
patch=$work/src/components/xen-pvh-layout/0001-tools-libxl-Set-up-virtio-mmio-devices-for-x86-PVH-g.patch
export DEBIAN_FRONTEND=noninteractive
sudo apt-get -q update
{ sudo apt-get -q -y build-dep "xen=$version"; } > "$work/logs/xen-build-dep.log" 2>&1
cd "$work/src"
rm -rf -- "$work"/src/xen-4.20.4* "$work"/src/xen_4.20.4*
apt-get -q source "xen=$version" > "$work/logs/xen-source.log" 2>&1
tree=$(find "$work/src" -maxdepth 1 -type d -name 'xen-4.20.4*' | head -n 1)
test -n "$tree"
cd "$tree"
echo "== dry run of the 4.19.6 patch on $(basename "$tree")"
if ! patch -p1 --dry-run -F2 < "$patch"; then
    echo "PATCH_DOES_NOT_APPLY"
    exit 3
fi
patch -p1 -F2 < "$patch"
test -x configure || ./autogen.sh > "$work/logs/xen-autogen.log" 2>&1
cp -f /usr/share/misc/config.guess /usr/share/misc/config.sub .
./configure --disable-xen --disable-stubdom --disable-docs --disable-ocamltools \
    --disable-qemu-traditional --disable-seabios --disable-ipxe --disable-rombios \
    --with-system-qemu=/usr/bin/qemu-system-i386 > "$work/logs/xen-configure.log" 2>&1
make -C tools/include -j"$(nproc)" > "$work/logs/xen-include.log" 2>&1
make -C tools/libs -j"$(nproc)" > "$work/logs/xen-libs.log" 2>&1
lib=$(find tools/libs/light -maxdepth 1 -name 'libxenlight.so.4.20.*' -type f | head -n 1)
test -n "$lib"
install -d "$work/art/libxl"
install -m 0644 "$lib" "$work/art/libxl/"
ln -sf "$(basename "$lib")" "$work/art/libxl/libxenlight.so.4.20"
grep -c 'LIBXL_HAVE_PVH_VIRTIO_MMIO' tools/include/libxl.h
sha256sum "$work/art/libxl/$(basename "$lib")"
echo LIBXL_BUILD_DONE
