#!/bin/bash
# Artifact identities for the handoff: sha256 of every published RPM, of the
# repository metadata and of the source RPMs; build IDs read from the binaries
# later lanes compare with running ones; and the HOWTO-INSTALL.md step 6 query
# run on the published RPMs (rpmdb with only the lab key).
# mounts: /repo (published RPMs), /srpm (source RPMs), /key/RPM-GPG-KEY-virtgpu-lab
set -u
cd /repo
echo "\$ sha256sum *.rpm repodata/repomd.xml repodata/repomd.xml.asc"
sha256sum -- *.rpm repodata/repomd.xml repodata/repomd.xml.asc
echo "\$ sha256sum /srpm/*/*.src.rpm"
(cd /srpm && sha256sum -- */*.src.rpm)
mkdir -p /scratch/db /scratch/x
rpmkeys --root /scratch/db --import /key/RPM-GPG-KEY-virtgpu-lab
echo "\$ rpm --root <lab key only> -qp --qf '%{NAME}-%{EPOCH}:%{VERSION}-%{RELEASE}.%{ARCH}  %{SIGPGP:pgpsig}\n' <HOWTO step 6 packages>"
for n in xen-hypervisor xen-libs xen-runtime libvirt-daemon-driver-libxl qubes-core-dom0 kernel-latest; do
  rpm --root /scratch/db -qp --qf '%{NAME}-%{EPOCH}:%{VERSION}-%{RELEASE}.%{ARCH}  %{SIGPGP:pgpsig}\n' /repo/$n-[0-9]*.rpm
done
cd /scratch/x
for n in xen-hypervisor xen-libs kernel-latest kernel-latest-modules libvirt-daemon-driver-libxl; do
  rpm2cpio /repo/$n-[0-9]*.rpm | cpio -idm --quiet
done
echo "== build IDs read from the binaries (readelf -n)"
bid() { printf '%s  %s\n' "$(readelf -n "$1" 2>/dev/null | awk '/Build ID/ {print $3}' | head -1)" "$2"; }
for z in boot/xen-*.gz; do zcat "$z" > /tmp/xen.elf; bid /tmp/xen.elf "$z (decompressed)"; done
for k in lib/modules/*/kernel/drivers/xen/xen-privcmd.ko*; do
  case $k in *.xz) xz -dc "$k" > /tmp/privcmd.ko;; *.zst) zstd -qdc "$k" > /tmp/privcmd.ko;; *) cp "$k" /tmp/privcmd.ko;; esac
  bid /tmp/privcmd.ko "$k"
done
for f in usr/lib64/libxenctrl.so.* usr/lib64/libxendevicemodel.so.* usr/lib64/libxenforeignmemory.so.* usr/lib64/libvirt/connection-driver/libvirt_driver_libxl.so; do
  [ -L "$f" ] || bid "$f" "$f"
done
echo "== kernel images"
sha256sum boot/xen-*.gz lib/modules/*/vmlinuz 2>/dev/null
ls boot lib/modules
