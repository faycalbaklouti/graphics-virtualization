#!/bin/bash
# Install the lane's tools, a hypervisor and the privcmd round-2 dom0 kernel
# into the nested dom0's lab entry (HANDOFF-prep.md "Swap procedure"), plus
# the test files under /root/lend. The VM must be running.
# Usage: scripts/install-lab.sh XEN_GZ
set -euo pipefail
N=/srv/qubes-lab/runs/lending.QfgOPc8i/nested
cd $N
XEN=$1
KVER=7.4.0-rc6-privcmd-lending-g6ced75c76b17
K=inputs/privcmd-r2
vm() { ./vm-ssh.sh "$@"; }
same() { # LOCAL REMOTE
  local a b
  a=$(sha256sum "$1" | cut -d' ' -f1)
  b=$(vm "sha256sum $2" | cut -d' ' -f1)
  echo "$b  $2 (dom0), local $1 $([ "$a" = "$b" ] && echo equal || echo DIFFERENT)"
  [ "$a" = "$b" ]
}
echo "== tools: tools-r3/tools-dist.tar.gz (libxl round 3, 5b6baa52f2)"
# ./etc is excluded: its 37 files equal the prep's own build (dist-SHA256SUMS), and
# extracting them would revert the prep's XENCONSOLED_TRACE=guest (image/customize.sh).
vm 'tar -C / --no-overwrite-dir --keep-directory-symlink --exclude=./etc -xzf - && ldconfig' < tools-r3/tools-dist.tar.gz
vm 'grep -x XENCONSOLED_TRACE=guest /etc/default/xencommons'
for f in usr/sbin/xl usr/lib/x86_64-linux-gnu/libxenlight.so.4.23.0 usr/sbin/xentrace; do
  same tools-r3/dist/$f /$f
done
echo "libxenlight build ID (host copy, identical by sha256): $(readelf -n tools-r3/dist/usr/lib/x86_64-linux-gnu/libxenlight.so.4.23.0 | awk '/Build ID/ {print $3}')"
echo "== hypervisor: $XEN -> /boot/lab/xen.gz"
vm 'cat > /boot/lab/xen.gz.new && mv /boot/lab/xen.gz.new /boot/lab/xen.gz && sync' < "$XEN"
same "$XEN" /boot/lab/xen.gz
echo "== dom0 kernel $KVER"
vm "cat > /boot/vmlinuz-$KVER" < $K/bzImage-$KVER
vm "cat > /boot/config-$KVER" < $K/config-$KVER
vm "cat > /boot/System.map-$KVER" < $K/System.map-$KVER
xz -dc $K/modules-$KVER.tar.xz | vm 'tar -C / --keep-directory-symlink -xf -'
vm "depmod -a $KVER && update-initramfs -c -k $KVER 2>&1 | tail -n 2"
vm "cp /boot/vmlinuz-$KVER /boot/lab/vmlinuz && cp /boot/initrd.img-$KVER /boot/lab/initrd.img && sync"
same $K/bzImage-$KVER /boot/lab/vmlinuz
t=$(mktemp -d "$N/run/kmod.XXXXXX")
xz -dc $K/modules-$KVER.tar.xz | tar -C "$t" -xf - lib/modules/$KVER/kernel/drivers/xen/xen-privcmd.ko
same "$t/lib/modules/$KVER/kernel/drivers/xen/xen-privcmd.ko" /lib/modules/$KVER/kernel/drivers/xen/xen-privcmd.ko
echo "xen-privcmd.ko build ID (tarball member, identical by sha256): $(readelf -n "$t/lib/modules/$KVER/kernel/drivers/xen/xen-privcmd.ko" | awk '/Build ID/ {print $3}')"
rm -rf "$t"
vm 'sha256sum /boot/lab/* /boot/control/*'
echo "== test files -> /root/lend"
vm 'mkdir -p /root/lend/ev'
vm 'cat > /root/lend/lendtest && chmod 0755 /root/lend/lendtest' < lender/lendtest
vm 'cat > /root/lend/vmlinuz' < borrower/vmlinuz
vm 'cat > /root/lend/initrd-lend.cpio.gz' < reader/initrd-lend.cpio.gz
vm 'cat > /root/lend/lend-borrower.cfg' < scripts/dom0/lend-borrower.cfg
vm 'cat > /root/lend/lend-run.sh && chmod 0755 /root/lend/lend-run.sh' < scripts/dom0/lend-run.sh
same lender/lendtest /root/lend/lendtest
same borrower/vmlinuz /root/lend/vmlinuz
same reader/initrd-lend.cpio.gz /root/lend/initrd-lend.cpio.gz
same scripts/dom0/lend-borrower.cfg /root/lend/lend-borrower.cfg
same scripts/dom0/lend-run.sh /root/lend/lend-run.sh
echo "INSTALL PASS"
