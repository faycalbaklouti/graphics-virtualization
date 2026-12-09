#!/bin/bash
# GR9 capability check, run in dom0 (vm-ssh.sh 'bash -s' < this file): can this
# bed run an ordinary HVM guest with a QEMU device model? Lists the device model
# binaries libxl could use and the HVM firmware, then tries to create a minimal
# HVM guest (no disk, no network) and records how far libxl gets; any domain it
# leaves behind is destroyed.
set -uo pipefail
for b in /usr/bin/qemu-system-i386 /usr/libexec/xen-qemu-system-i386 /usr/lib/xen/bin/qemu-system-i386; do
  if [ -x "$b" ]; then echo "device model binary: $b present"; else echo "device model binary: $b absent"; fi
done
echo "device model path compiled into libxenlight: $(grep -a -o -m1 '/usr/bin/qemu-system-i386' /usr/lib/x86_64-linux-gnu/libxenlight.so.4.23.0 || echo none)"
echo "packages named qemu, seabios, ovmf or ipxe: $(dpkg -l | grep -c -i -E 'qemu|seabios|ovmf|ipxe')"
ls -l /usr/lib/xen/boot/
xl info | grep -E '^(virt_caps|xen_changeset)'
cat > /root/lend/gr9-hvm.cfg <<'EOF'
name = "gr9-hvm"
type = "hvm"
memory = 64
vcpus = 1
disk = []
vif = []
vnc = 0
sdl = 0
on_crash = "destroy"
EOF
echo "--- xl list before"
xl list
echo "--- xl create /root/lend/gr9-hvm.cfg"
timeout 120 xl -vvv create /root/lend/gr9-hvm.cfg > /root/lend/gr9-create.log 2>&1
echo "xl create exit $?"
grep -a -i -E 'error|fail|qemu|device model|firmware|bios|hvmloader' /root/lend/gr9-create.log | tail -n 20
echo "--- xl list after"
xl list
if xl domid gr9-hvm > /dev/null 2>&1; then echo "gr9-hvm exists: destroying it"; xl destroy gr9-hvm; xl list; fi
echo "--- xl dmesg, last 8 lines"
xl dmesg | tail -n 8
