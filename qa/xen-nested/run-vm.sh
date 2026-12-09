#!/bin/bash
# Start the nested-prep VM: Debian 13 dom0 under Xen, inside KVM on this host.
# Usage: run-vm.sh [--fresh] [--wait]
#   --fresh  recreate the writable overlay image/dom0.qcow2 on image/base.qcow2
#   --wait   return only once dom0 has printed its ready line (fail after 900 s)
# Console (Xen, then dom0 on hvc0): owner-only socket run/serial.sock, logged to
# run/serial-<UTC>.log; run/serial.log points to the newest log.
# Access: vm-ssh.sh (SSH over a virtio-serial port, host end run/ssh.sock).
# QEMU monitor: run/qmp.sock. Nothing listens on TCP.
set -euo pipefail
D=$(cd "$(dirname "$0")" && pwd)
RUN=$D/run
umask 077
fresh=0 wait=0
for a; do
  case $a in
    --fresh) fresh=1 ;;
    --wait) wait=1 ;;
    *) echo "usage: $0 [--fresh] [--wait]" >&2; exit 2 ;;
  esac
done

# Other lanes share this host: never touch their processes, and do not start
# without room for a 16 GiB guest.
if [ -s "$RUN/qemu.pid" ] && kill -0 "$(cat "$RUN/qemu.pid")" 2>/dev/null; then
  echo "run-vm: already running, pid $(cat "$RUN/qemu.pid")" >&2
  exit 1
fi
avail=$(free -g | awk '/^Mem:/ {print $7}')
if [ "$avail" -lt 20 ]; then
  echo "run-vm: refusing to start: $avail GiB available, 20 GiB needed" >&2
  exit 1
fi
nested=$(cat /sys/module/kvm_amd/parameters/nested)
case $nested in
  1|Y) ;;
  *) echo "run-vm: nested SVM is off (kvm_amd nested=$nested)" >&2; exit 1 ;;
esac
echo "run-vm: $avail GiB available, kvm_amd nested=$nested"

mkdir -p "$RUN"
chmod 700 "$RUN"
if [ "$fresh" = 1 ] || [ ! -e "$D/image/dom0.qcow2" ]; then
  qemu-img create -q -f qcow2 -F qcow2 -b "$D/image/base.qcow2" "$D/image/dom0.qcow2"
  echo "run-vm: new overlay image/dom0.qcow2 on image/base.qcow2"
fi
rm -f "$RUN/serial.sock" "$RUN/ssh.sock" "$RUN/qmp.sock" "$RUN/ssh-control"
log=$RUN/serial-$(date -u +%Y%m%dT%H%M%SZ).log
ln -sfn "$(basename "$log")" "$RUN/serial.log"
qemu-system-x86_64 -name nested-prep-dom0 -nodefaults -no-user-config \
  -machine q35 -enable-kvm -cpu host \
  -smp 8,sockets=2,cores=4,threads=1 -m 16G \
  -object memory-backend-ram,id=mem0,size=8G -numa node,nodeid=0,cpus=0-3,memdev=mem0 \
  -object memory-backend-ram,id=mem1,size=8G -numa node,nodeid=1,cpus=4-7,memdev=mem1 \
  -drive file="$D/image/dom0.qcow2",if=none,id=disk0,format=qcow2,discard=unmap \
  -device virtio-blk-pci,drive=disk0,bootindex=0 \
  -chardev socket,id=ser0,path="$RUN/serial.sock",server=on,wait=off,logfile="$log" \
  -serial chardev:ser0 \
  -device virtio-serial-pci,id=vser0 \
  -chardev socket,id=ssh0,path="$RUN/ssh.sock",server=on,wait=off \
  -device virtserialport,bus=vser0.0,chardev=ssh0,name=lab.nested.ssh \
  -qmp unix:"$RUN/qmp.sock",server=on,wait=off \
  -display none -vga none -nic none \
  -daemonize -pidfile "$RUN/qemu.pid" -D "$RUN/qemu.log"
pid=$(cat "$RUN/qemu.pid")
# QEMU's -daemonize sets umask 027; make the sockets and the log owner-only.
chmod 0600 "$RUN/serial.sock" "$RUN/ssh.sock" "$RUN/qmp.sock" "$log" "$RUN/qemu.log"
echo "run-vm: QEMU pid $pid, console log $log"
[ "$wait" = 1 ] || exit 0
deadline=$((SECONDS + 900))
until grep -a -q 'nested-prep: dom0 ready' "$log"; do
  if ! kill -0 "$pid" 2>/dev/null; then
    echo "run-vm: QEMU exited before dom0 was ready" >&2
    exit 1
  fi
  if [ "$SECONDS" -ge "$deadline" ]; then
    echo "run-vm: no ready line after 900 s" >&2
    exit 1
  fi
  sleep 2
done
grep -a -m1 'nested-prep: dom0 ready' "$log" | tr -d '\r'
