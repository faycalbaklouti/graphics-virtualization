#!/bin/bash
# Round 3: install the round-3 hypervisor and the privcmd round-3 dom0 kernel
# (bzImage, all 21 modules, config, System.map, a new initramfs) into the nested
# dom0's lab entry, as install-lab.sh did for round 2, and prove every staged
# file by sha256 inside dom0. The tools (tools-r3) and the test files stay as
# round 2 used them; they are checked, and reinstalled only if one differs.
# The VM must be running. Usage: scripts/install-lab-r3.sh
set -euo pipefail
N=/srv/qubes-lab/runs/lending.QfgOPc8i/nested
cd $N
XEN=inputs/xen-r3/xen.gz
KVER=7.4.0-rc6-privcmd-lending-gde92b31720a6
K=inputs/privcmd-r3
vm() { timeout 300 ./vm-ssh.sh "$@"; }
same() { # LOCAL REMOTE
  local a b
  a=$(sha256sum "$1" | cut -d' ' -f1)
  b=$(vm "sha256sum $2" | cut -d' ' -f1)
  echo "$b  $2 (dom0), local $1 $([ "$a" = "$b" ] && echo equal || echo DIFFERENT)"
  [ "$a" = "$b" ]
}
vm 'df -h / /boot | tail -n 2'
echo "== tools: tools-r3/tools-dist.tar.gz (libxl round 3, 5b6baa52f2)"
tools_ok=1
for f in usr/sbin/xl usr/lib/x86_64-linux-gnu/libxenlight.so.4.23.0 usr/sbin/xentrace; do
  same tools-r3/dist/$f /$f || tools_ok=0
done
if [ $tools_ok = 0 ]; then
  echo "a tool differs: extracting tools-r3 as round 2 did (without ./etc)"
  vm 'tar -C / --no-overwrite-dir --keep-directory-symlink --exclude=./etc -xzf - && ldconfig' < tools-r3/tools-dist.tar.gz
  for f in usr/sbin/xl usr/lib/x86_64-linux-gnu/libxenlight.so.4.23.0 usr/sbin/xentrace; do
    same tools-r3/dist/$f /$f
  done
fi
vm 'grep -x XENCONSOLED_TRACE=guest /etc/default/xencommons'
echo "== hypervisor: $XEN -> /boot/lab/xen.gz"
vm 'cat > /boot/lab/xen.gz.new && mv /boot/lab/xen.gz.new /boot/lab/xen.gz && sync' < "$XEN"
same "$XEN" /boot/lab/xen.gz
echo "== dom0 kernel $KVER"
vm "cat > /boot/vmlinuz-$KVER" < $K/bzImage-$KVER
vm "cat > /boot/config-$KVER" < $K/config-$KVER
vm "cat > /boot/System.map-$KVER" < $K/System.map-$KVER
xz -dc $K/modules-$KVER.tar.xz | vm 'tar -C / --keep-directory-symlink -xf -'
vm "depmod -a $KVER && { if [ -e /boot/initrd.img-$KVER ]; then m=-u; else m=-c; fi; update-initramfs \$m -k $KVER > /root/lend/update-initramfs-$KVER.log 2>&1; rc=\$?; tail -n 2 /root/lend/update-initramfs-$KVER.log; echo \"update-initramfs \$m exit \$rc\"; exit \$rc; }"
vm "cp /boot/vmlinuz-$KVER /boot/lab/vmlinuz && cp /boot/initrd.img-$KVER /boot/lab/initrd.img && sync"
same $K/bzImage-$KVER /boot/lab/vmlinuz
same $K/bzImage-$KVER /boot/vmlinuz-$KVER
same $K/config-$KVER /boot/config-$KVER
same $K/System.map-$KVER /boot/System.map-$KVER
echo "== modules: every .ko of the tarball, by sha256, in dom0"
t=$(mktemp -d "$N/run/kmod.XXXXXX")
xz -dc $K/modules-$KVER.tar.xz | tar -C "$t" -xf -
(cd "$t" && find lib -name '*.ko' -print0 | sort -z | xargs -0 sha256sum) > "$t/want.txt"
vm "cd / && sha256sum $(cut -d' ' -f3 "$t/want.txt" | tr '\n' ' ')" > "$t/have.txt"
if diff "$t/want.txt" "$t/have.txt"; then echo "modules: $(wc -l < "$t/want.txt") of $(wc -l < "$t/want.txt") .ko files equal in dom0"; else echo "modules DIFFER"; rm -rf "$t"; exit 1; fi
echo "xen-privcmd.ko build ID (tarball member): $(readelf -n "$t/lib/modules/$KVER/kernel/drivers/xen/xen-privcmd.ko" | awk '/Build ID/ {print $3}')"
rm -rf "$t"
vm 'sha256sum /boot/lab/* /boot/control/*'
echo "== test files in /root/lend (round 2's, unchanged)"
same lender/lendtest /root/lend/lendtest
same borrower/vmlinuz /root/lend/vmlinuz
same reader/initrd-lend.cpio.gz /root/lend/initrd-lend.cpio.gz
same scripts/dom0/lend-borrower.cfg /root/lend/lend-borrower.cfg
same scripts/dom0/lend-run.sh /root/lend/lend-run.sh
echo "INSTALL R3 PASS"
