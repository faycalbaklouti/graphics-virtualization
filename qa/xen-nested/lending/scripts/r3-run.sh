#!/bin/bash
# Round 3 rerun of round 2's matrix (scripts/final-run.sh) on the round-3
# inputs: Xen lending 4de49e4944dc (art/debug-y, sha256 a58f7d70...), privcmd
# lending-r3 de92b31720a6 (7.4.0-rc6-privcmd-lending-gde92b31720a6), tools-r3
# (libxl 5b6baa52f2). Nested Xen inside KVM on the AMD build host, not Qubes,
# not bare metal. Steps: install and prove the staged files in dom0, boot lab
# and prove what booted, sanitizer probes, main / teardown / rofault with
# lendtrace reports, the GR9 capability check, the boot-entry controls, back to
# lab for the timing repeat (main-timing-2), then power the VM off.
# Usage: scripts/r3-run.sh RUN   (RUN = lending/r3-<UTC timestamp>)
set -uo pipefail
N=/srv/qubes-lab/runs/lending.QfgOPc8i/nested
cd $N
. scripts/vmlib.sh
run=$1
E=evidence/$run
mkdir -p $E/controls $E/gr9
fail=0
say() { echo "R3-RUN $(date -u +%H:%M:%S) $*"; }
contact_rec() { # RECORD-STEM: one more round of contact's 3 tries if the first round fails
  bin/rec $1.txt bash -c '. scripts/vmlib.sh; contact' && return 0
  say "no contact in 3 tries ($1.txt); one more round"
  bin/rec $1-retry.txt bash -c '. scripts/vmlib.sh; contact'
}
boot_rec() { # ID RECORD-STEM: one more boot-entry.sh run if the first fails
  bin/rec $2.txt scripts/boot-entry.sh $1 && return 0
  say "boot $1 failed ($2.txt); once more"
  bin/rec $2-retry.txt scripts/boot-entry.sh $1
}
case_run() { # CASE SCENARIO NAME [ARG]
  contact_rec $E/contact-before-$1 || { say "no contact before $1"; return 1; }
  bin/rec $E/case-$1.txt scripts/run-case.sh $run "$@" || fail=1
  bin/rec $E/$1/lendtrace-report.txt python3 analysis/lendtrace.py report $E/$1 --expect $2 || fail=1
  say "$1: $(grep -h 'LT RESULT' $E/$1/lendtest.log | sed -E 's/^LT \[[0-9.]+\] //') / $(grep -h '^LENDTRACE' $E/$1/lendtrace-report.txt)"
}
contact_rec $E/contact || { say "no contact"; exit 1; }
bin/rec $E/booted-before-install.txt scripts/booted-r3.sh
b=$E/booted-before-install.txt
if grep -q '^dom0 facts: exit 0' $b && grep -q '^BOOTED kernel release .* FAIL$' $b && grep -q '^BOOTED vmlinux build ID .* FAIL$' $b \
   && grep -q '^BOOTED running xen-privcmd build ID .* FAIL$' $b && grep -q '^BOOTED R3 FAIL$' $b; then
  say "negative control: the round-2 kernel fails the round-3 identity check by name ($(grep -c 'FAIL$' $b) FAIL lines)"
else
  say "the identity check did not fail by name on the round-2 kernel"; exit 1
fi
bin/rec $E/install-lab-r3.txt scripts/install-lab-r3.sh || { say "install failed"; exit 1; }
boot_rec lab $E/boot-lab || { say "boot lab failed"; exit 1; }
bin/rec $E/boot-facts.txt scripts/boot-facts.sh
bin/rec $E/booted-r3.txt scripts/booted-r3.sh || { say "the booted system is not the round-3 inputs"; exit 1; }
say "lab boots round 3: $(grep -c 'PASS$' $E/booted-r3.txt) identity lines PASS"
bin/rec $E/asan-probe.txt timeout 120 ./vm-ssh.sh /root/lend/lendtest asan-probe
grep -q 'ERROR: AddressSanitizer: heap-use-after-free' $E/asan-probe.txt || { say "asan probe did not report"; fail=1; }
bin/rec $E/ubsan-probe.txt timeout 120 ./vm-ssh.sh /root/lend/lendtest ubsan-probe
grep -q 'runtime error: signed integer overflow' $E/ubsan-probe.txt || { say "ubsan probe did not report"; fail=1; }
case_run main main lend-b1 || exit 1
case_run teardown teardown lend-b2 || exit 1
case_run rofault rofault lend-b3 || exit 1
contact_rec $E/gr9/contact || { say "no contact before GR9"; exit 1; }
bin/rec $E/gr9/hvm-probe.txt timeout 300 ./vm-ssh.sh 'bash -s' < scripts/dom0/gr9-probe.sh
timeout 120 ./vm-ssh.sh 'cat /root/lend/gr9-create.log' > $E/gr9/xl-create-vvv.log || true
say "GR9: $(grep -h -E 'device model binary: /usr/bin|xl create exit' $E/gr9/hvm-probe.txt | tr '\n' ' ')"
for id in stock-xen-lab-kernel lab-xen-stock-kernel control lab; do
  boot_rec $id $E/controls/boot-$id || { say "boot $id failed"; fail=1; continue; }
  bin/rec $E/controls/facts-$id.txt scripts/boot-facts.sh
  case $id in
    stock-xen-lab-kernel) bin/rec $E/controls/case-$id.txt scripts/run-case.sh $run control-$id control lend-ctl1 open-fails || fail=1 ;;
    lab-xen-stock-kernel) bin/rec $E/controls/case-$id.txt scripts/run-case.sh $run control-$id control lend-ctl2 enotty || fail=1 ;;
    lab) bin/rec $E/controls/booted-r3-lab.txt scripts/booted-r3.sh || fail=1 ;;
  esac
  [ -e $E/control-$id/lendtest.log ] && say "control $id: $(grep -h -E 'control LEND_OPEN|LT RESULT' $E/control-$id/lendtest.log | sed -E 's/^LT \[[0-9.]+\] //' | tr '\n' ' ')"
  say "boot $id: $(grep -h -E 'serial:|BOOT ENTRY' $E/controls/boot-$id.txt $E/controls/boot-$id-retry.txt 2>/dev/null | tr '\n' ' ')"
done
case_run main-timing-2 main lend-b4 || fail=1
bin/rec $E/vm-poweroff-final.txt bash -c '. scripts/vmlib.sh; stop_vm' || fail=1
say "DONE fail=$fail"
exit $fail
