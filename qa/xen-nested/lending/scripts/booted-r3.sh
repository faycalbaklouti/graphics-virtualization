#!/bin/bash
# Prove that the running nested dom0 booted the round-3 inputs, from what runs
# (not what was copied): Xen's build ID and changeset from xl info, the running
# kernel's vmlinux build ID (/sys/kernel/notes), the running xen-privcmd
# module's build ID, and the sha256 of the lab entry's files and the module.
# Usage: scripts/booted-r3.sh
set -euo pipefail
N=/srv/qubes-lab/runs/lending.QfgOPc8i/nested
cd $N
KVER=7.4.0-rc6-privcmd-lending-gde92b31720a6
rc=0
out=$(timeout 120 ./vm-ssh.sh 'bash -s' < scripts/dom0/booted-facts.sh) || rc=$?
echo "$out" | sed -E 's/^(kernel_notes_hex .{48}).*/\1.../'
echo "dom0 facts: exit $rc, $(echo "$out" | grep -c .) lines"
t=$(mktemp -d "$N/run/kmod.XXXXXX")
xz -dc inputs/privcmd-r3/modules-$KVER.tar.xz | tar -C "$t" -xf - lib/modules/$KVER/kernel/drivers/xen/xen-privcmd.ko
ko=$(sha256sum "$t/lib/modules/$KVER/kernel/drivers/xen/xen-privcmd.ko" | cut -d' ' -f1)
rm -rf "$t"
bad=0
[ $rc = 0 ] || bad=1
want() { # DESCRIPTION EXTENDED-REGEX
  if echo "$out" | grep -q -E -- "$2"; then echo "BOOTED $1 PASS"; else echo "BOOTED $1 FAIL"; bad=1; fi
}
want "xen_changeset git:4de49e4944" '^xen_changeset +: .* git:4de49e4944$'
want "Xen build ID 4f54da2e" '^build_id +: 4f54da2ec60db41a3465a8e233db845324719421$'
want "kernel release $KVER" "^uname_r $KVER$"
want "vmlinux build ID b72cac9e" '^kernel_notes_hex .*b72cac9e1dd30dc9576e4537cfba601a70583e37'
want "running xen-privcmd build ID f3079f3e" '^privcmd_build_id f3079f3e64f88365ee83b2a8cc76cfee1eeddc18$'
want "xen-privcmd loaded from the $KVER tree" "^privcmd_path /lib/modules/$KVER/kernel/drivers/xen/xen-privcmd.ko$"
want "/boot/lab/xen.gz is round 3 (a58f7d70)" '^a58f7d70a589f86483c647b857c268b0e054a9e0056ece5aa07899cd4c572b8e  /boot/lab/xen.gz$'
want "/boot/lab/vmlinuz is privcmd round 3 (b90516d9)" '^b90516d9bfe2858e0193efbba82e69310d5e029b62003606961f7afea54be40a  /boot/lab/vmlinuz$'
want "xen-privcmd.ko equals the tarball member ($ko)" "^$ko  /lib/modules/$KVER/kernel/drivers/xen/xen-privcmd.ko$"
[ $bad = 0 ] && echo "BOOTED R3 PASS" || echo "BOOTED R3 FAIL"
exit $bad
