#!/bin/sh
# Build the Xen tool libraries and xl the way qubes-vmm-xen's xen.spec.in
# configures them, then stage an install tree.  Usage: build.sh TREE NAME
set -eu
W=/srv/qubes-lab/runs/virtgpu.9xi0drYu/pvh-layout
tree=$1
name=$2
cd "$W/$tree"
export TMPDIR="$W/tmp"
export PYTHON=/usr/bin/python3
export EXTRA_CFLAGS_XEN_TOOLS="$(rpm -E %optflags) $(rpm -E %build_ldflags) -Wno-error=use-after-free"
unset CFLAGS CXXFLAGS LDFLAGS
git -C "$W/$tree" log -1 --format='tree %H %s'
git -C "$W/$tree" status --short
./configure --prefix=/usr --libdir=/usr/lib64 --libexecdir=/usr/libexec \
    --with-system-qemu=/usr/bin/qemu-system-x86_64 \
    --with-linux-backend-modules="xen-evtchn xen-gntdev xen-gntalloc xen-blkback xen-netback xen-pciback xen-scsiback xen-acpi-processor" \
    --enable-systemd --disable-pygrub --disable-seabios --disable-ipxe \
    --disable-rombios --disable-pvshim --disable-stubdom --disable-docs \
    --disable-qemu-traditional --disable-ocamltools --disable-golang
make -C tools/include -j2
make -C tools/libs -j2 V=1
make -C tools/xl -j2 V=1
rm -rf "$W/artifact/$name/root"
make -C tools/libs DESTDIR="$W/artifact/$name/root" install
make -C tools/xl DESTDIR="$W/artifact/$name/root" install
echo "BUILD_OK $name"
