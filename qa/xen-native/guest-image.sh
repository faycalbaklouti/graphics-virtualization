#!/bin/bash
# Builds the PVH guest initramfs for the Xen run in WORK/art: the KVM harness guest root (rebuilt
# Mesa, or Fedora's Mesa for the control), followed by a second archive with the guest kernel's
# modules and /init.xen, which loads the virtio-mmio driver and its XenBus probe module and then
# runs the harness init unchanged. The kernel unpacks concatenated archives in order.
#   guest-image.sh WORK KVM_WORK
set -euo pipefail
work=${1:?usage: guest-image.sh WORK KVM_WORK}
kvm=${2:?usage: guest-image.sh WORK KVM_WORK}
test -f "$work/.owner"
test -f "$kvm/.qa-kvm-owner"
release=$(cat "$work/art/kernelrelease")
stage=$work/art/initxen-stage
rm -rf -- "$stage"
mkdir -p "$stage/usr/lib/modules" "$work/art/modules-unpack"
tar --zstd -xf "$work/art/guest-modules.tar.zst" -C "$work/art/modules-unpack"
moddir=$(find "$work/art/modules-unpack" -type d -name "$release" | head -n 1)
test -n "$moddir"
test -f "$moddir/modules.dep"
cp -a "$moddir" "$stage/usr/lib/modules/"
for m in virtio_mmio_xenbus virtio_gpu; do
    pattern=${m//_/[-_]}
    grep -qE "/$pattern\.ko(\.[a-z]+)?:" "$stage/usr/lib/modules/$release/modules.dep" || { echo "module $m missing" >&2; exit 1; }
done
cat > "$stage/init.xen" <<'EOF'
#!/bin/sh
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
echo "XEN_GUEST kernel=$(uname -r)"
modprobe -a virtio_mmio virtio_mmio_xenbus || echo "XEN_GUEST modprobe virtio_mmio virtio_mmio_xenbus failed"
i=0
while [ ! -e /sys/bus/virtio/devices/virtio0 ] && [ "$i" -lt 300 ]; do sleep 0.1; i=$((i + 1)); done
echo "XEN_GUEST virtio devices: $(ls /sys/bus/virtio/devices 2>/dev/null | tr '\n' ' ')"
echo "XEN_GUEST xenbus state: $(cat /sys/bus/xen/devices/*/state 2>/dev/null | tr '\n' ' ')"
dmesg | grep -E 'BIOS-e820' | sed 's/^/guest-e820| /'
dmesg | grep -Ei 'virtio|xenbus|grant|mmio|xen:' | tail -n 40 | sed 's/^/guest-dmesg| /'
umount /dev /sys /proc 2>/dev/null
exec /init
EOF
chmod 0755 "$stage/init.xen"
(cd "$stage" && find . -mindepth 1 | LC_ALL=C sort | cpio -o -H newc -R 0:0 --quiet) | zstd -q -10 -T0 > "$work/art/initxen.cpio.zst"
for root in guest-native-root guest-root; do
    cat "$kvm/out/$root.cpio.zst" "$work/art/initxen.cpio.zst" > "$work/art/xen-$root.img"
done
rm -rf -- "$stage" "$work/art/modules-unpack"
ls -l "$work/art/"*.img
sha256sum "$work/art/xen-guest-native-root.img" "$work/art/xen-guest-root.img" "$work/art/initxen.cpio.zst"
echo GUEST_IMAGE_DONE
