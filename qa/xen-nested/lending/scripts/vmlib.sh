# Sourced by the lane's scripts: robust control of the nested VM.
# The prep's vport-sshd relay can stall when a new client connects right after a
# session closes (evidence/recovery/journal-boot-1-*.txt): stop-vm.sh closes the
# ssh master and reconnects at once for the poweroff. So: power off through the
# existing master, put a timeout on every ssh call, and if contact is lost, stop
# QEMU over QMP and boot again (the default entry).
stop_vm() {
  local pid log
  pid=$(cat run/qemu.pid)
  log=$(readlink -f run/serial.log)
  timeout 60 ./vm-ssh.sh 'systemctl poweroff' >/dev/null 2>&1 || true
  for _ in $(seq 1 180); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
  if kill -0 "$pid" 2>/dev/null; then
    echo "stop_vm: QEMU pid $pid still runs 180 s after the poweroff; QMP quit"
    python3 scripts/qmp-quit.py run/qmp.sock "$pid"
    return 1
  fi
  echo "stop_vm: QEMU pid $pid exited; console: $(tr -d '\r' < "$log" | grep -a -E 'reboot: Power down|Entering ACPI S5' | tr '\n' ' ')"
}
restart_vm() {
  echo "restart_vm: stopping QEMU over QMP and booting the default entry"
  rm -f run/ssh-control
  python3 scripts/qmp-quit.py run/qmp.sock "$(cat run/qemu.pid)" || true
  ./run-vm.sh --wait
}
contact() {
  local try
  for try in 1 2 3; do
    if timeout 60 ./vm-ssh.sh true; then echo "contact: ssh works (try $try)"; return 0; fi
    echo "contact: no ssh contact (try $try)"
    [ "$try" = 3 ] && return 1
    restart_vm || return 1
  done
}
