#!/bin/bash
# Start a PVH borrower in the nested dom0, record its console and XenStore
# entries, destroy it, and check the window with check-window.py.
# Usage: borrower/run-borrower.sh CFG OUTDIR
#   CFG     borrower.cfg (1 GiB window) or borrower-nowindow.cfg (control)
#   OUTDIR  evidence directory; bin/rec records every step there
# Exit status: that of check-window.py, run last.
set -euo pipefail
B=$(cd "$(dirname "$0")" && pwd)
D=$(dirname "$B")
cfg=$1
out=$2
S=$D/vm-ssh.sh
rec=$D/bin/rec
name=$(sed -n 's/^name = "\(.*\)"$/\1/p' "$B/$cfg")
[ -n "$name" ]
mkdir -p "$out"
exec </dev/null  # vm-ssh.sh would otherwise read this script's stdin
"$S" 'mkdir -p /root/borrower'
for f in vmlinuz initrd.cpio.gz "$cfg"; do
  "$S" "cat > /root/borrower/$f" < "$B/$f"
done
(cd "$B" && sha256sum vmlinuz initrd.cpio.gz "$cfg") > "$out/sha256-lane.txt"
"$rec" "$out/sha256-dom0.txt" "$S" "cd /root/borrower && sha256sum vmlinuz initrd.cpio.gz $cfg"
grep -v '^#' "$out/sha256-dom0.txt" | cmp - "$out/sha256-lane.txt"
log=/var/log/xen/console/guest-$name.log
"$S" "rm -f $log"
"$rec" "$out/xl-create.txt" "$S" "xl create /root/borrower/$cfg"
"$rec" "$out/wait-init.txt" "$S" "for i in \$(seq 300); do grep -q BORROWER-INIT-DONE $log 2>/dev/null && { echo \"BORROWER-INIT-DONE seen after about \$i s\"; exit 0; }; sleep 1; done; echo 'no BORROWER-INIT-DONE after 300 s'; exit 1" || true
domid=$("$S" "xl domid $name")
"$rec" "$out/xl-list.txt" "$S" "xl list"
"$rec" "$out/xenstore-ls.txt" "$S" "xenstore-ls -f /local/domain/0/backend/virtio/$domid" || true
"$rec" "$out/console.txt" "$S" "cat $log"
"$rec" "$out/xl-dmesg.txt" "$S" "xl dmesg"
"$rec" "$out/xl-destroy.txt" "$S" "xl destroy $name"
"$rec" "$out/after-destroy.txt" "$S" "xl list; if xl domid $name; then echo 'domain $name still exists'; exit 1; fi; echo 'domain $name is gone'; if xenstore-ls -f /local/domain/0/backend/virtio/$domid; then echo 'backend entries for domid $domid remain'; exit 1; fi; echo 'no backend entries for domid $domid'"
"$rec" "$out/check-window.txt" python3 "$B/check-window.py" "$out/console.txt" "$out/xenstore-ls.txt"
