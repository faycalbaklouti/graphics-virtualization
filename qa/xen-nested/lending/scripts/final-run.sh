#!/bin/bash
# Final round-2 matrix on the xen lane's final hypervisor (art/debug-y, lending
# 6f214c921f09, sha256 bc0b33ac...): install it in the lab entry and boot it,
# prove the sanitizers on the exact lendtest, run main (positive path, live
# rewrite, movement, ordering, negative cases, FAIL policy), teardown (destroy
# while lent) and rofault, each with xentrace, the privcmd tracepoints and a
# lendtrace report; then the three boot-entry controls and back to lab.
# Usage: scripts/final-run.sh RUN
set -uo pipefail
N=/srv/qubes-lab/runs/lending.QfgOPc8i/nested
cd $N
. scripts/vmlib.sh
run=$1
E=evidence/$run
mkdir -p $E/controls
echo $run > evidence/CURRENT-R2
X=bc0b33ac32ee8b7a049bb488a2a64cdf32b0bbaad290c5f46df39f796e93c6f4
fail=0
say() { echo "FINAL-RUN $(date -u +%H:%M:%S) $*"; }
bin/rec $E/copy-xen-r2.txt scripts/copy-xen-r2.sh || { say "copy failed"; exit 1; }
bin/rec $E/contact.txt bash -c '. scripts/vmlib.sh; contact' || { say "no contact"; exit 1; }
bin/rec $E/install-lendtest.txt timeout 120 ./vm-ssh.sh 'cat > /root/lend/lendtest.new && chmod 0755 /root/lend/lendtest.new && mv /root/lend/lendtest.new /root/lend/lendtest && sha256sum /root/lend/lendtest' < lender/lendtest
grep -q "$(sha256sum lender/lendtest | cut -d' ' -f1)" $E/install-lendtest.txt || { say "lendtest copy differs"; exit 1; }
bin/rec $E/install-xen.txt timeout 120 ./vm-ssh.sh 'cat > /boot/lab/xen.gz.new && mv /boot/lab/xen.gz.new /boot/lab/xen.gz && sync && sha256sum /boot/lab/xen.gz' < inputs/xen-r2/xen.gz
grep -q $X $E/install-xen.txt || { say "lab xen.gz is not the final round-2 build"; exit 1; }
bin/rec $E/boot-lab.txt scripts/boot-entry.sh lab || { say "boot lab failed"; exit 1; }
bin/rec $E/boot-facts.txt scripts/boot-facts.sh
grep -q 'git:6f214c921f' $E/boot-facts.txt || { say "the booted hypervisor is not 6f214c921f"; exit 1; }
say "lab boots the final build"
bin/rec $E/asan-probe.txt timeout 120 ./vm-ssh.sh /root/lend/lendtest asan-probe
grep -q 'ERROR: AddressSanitizer: heap-use-after-free' $E/asan-probe.txt || { say "asan probe did not report"; fail=1; }
bin/rec $E/ubsan-probe.txt timeout 120 ./vm-ssh.sh /root/lend/lendtest ubsan-probe
grep -q 'runtime error: signed integer overflow' $E/ubsan-probe.txt || { say "ubsan probe did not report"; fail=1; }
for c in "main lend-b1" "teardown lend-b2" "rofault lend-b3"; do
  set -- $c
  bin/rec $E/contact-before-$1.txt bash -c '. scripts/vmlib.sh; contact' || { say "no contact before $1"; exit 1; }
  bin/rec $E/case-$1.txt scripts/run-case.sh $run $1 $1 $2 || fail=1
  bin/rec $E/$1/lendtrace-report.txt python3 analysis/lendtrace.py report $E/$1 --expect $1 || fail=1
  say "$1: $(grep -h 'LT RESULT' $E/$1/lendtest.log | sed -E 's/^LT \[[0-9.]+\] //') / $(grep -h '^LENDTRACE' $E/$1/lendtrace-report.txt)"
done
for id in stock-xen-lab-kernel lab-xen-stock-kernel control lab; do
  bin/rec $E/controls/boot-$id.txt scripts/boot-entry.sh $id || { say "boot $id failed"; fail=1; continue; }
  bin/rec $E/controls/facts-$id.txt scripts/boot-facts.sh
  case $id in
    stock-xen-lab-kernel) bin/rec $E/controls/case-$id.txt scripts/run-case.sh $run control-$id control lend-ctl1 open-fails || fail=1 ;;
    lab-xen-stock-kernel) bin/rec $E/controls/case-$id.txt scripts/run-case.sh $run control-$id control lend-ctl2 enotty || fail=1 ;;
  esac
  [ -e $E/control-$id/lendtest.log ] && say "control $id: $(grep -h -E 'control LEND_OPEN|LT RESULT' $E/control-$id/lendtest.log | sed -E 's/^LT \[[0-9.]+\] //' | tr '\n' ' ')"
  say "boot $id: $(grep -h -E 'serial:|BOOT ENTRY' $E/controls/boot-$id.txt | tr '\n' ' ')"
done
say "DONE fail=$fail"
exit $fail
