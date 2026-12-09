#!/bin/bash
# Round-2 INTERIM run (xen art-r2-interim, 643336cb5622: F1-F3 fixed only):
# install lendtest and the interim hypervisor into the lab entry, boot it,
# prove the sanitizers on the exact lendtest binary, run the positive path,
# movement and ordering ("main interim": no FAIL step, teardown with the
# borrower paused), and analyse the traces. Usage: scripts/interim-run.sh RUN
set -uo pipefail
N=/srv/qubes-lab/runs/lending.QfgOPc8i/nested
cd $N
run=$1
E=evidence/$run
mkdir -p $E
echo $run > evidence/CURRENT-R2I
X=bd226c47b65f4048501378b6d2d6e0a0409e63b6f70df92f095b3ef24c692ebf
bin/rec $E/install-lendtest.txt ./vm-ssh.sh 'cat > /root/lend/lendtest.new && chmod 0755 /root/lend/lendtest.new && mv /root/lend/lendtest.new /root/lend/lendtest && sha256sum /root/lend/lendtest' < lender/lendtest || exit 1
grep -q "$(sha256sum lender/lendtest | cut -d' ' -f1)" $E/install-lendtest.txt || { echo "lendtest copy differs"; exit 1; }
bin/rec $E/install-xen.txt ./vm-ssh.sh 'cat > /boot/lab/xen.gz.new && mv /boot/lab/xen.gz.new /boot/lab/xen.gz && sync && sha256sum /boot/lab/xen.gz' < inputs/xen-r2-interim/xen.gz || exit 1
grep -q $X $E/install-xen.txt || { echo "lab xen.gz is not the interim build"; exit 1; }
bin/rec $E/boot-lab.txt scripts/boot-entry.sh lab || exit 1
bin/rec $E/boot-facts.txt scripts/boot-facts.sh || exit 1
grep -q 'git:643336cb56' $E/boot-facts.txt || { echo "the booted hypervisor is not 643336cb56"; exit 1; }
bin/rec $E/asan-probe.txt ./vm-ssh.sh /root/lend/lendtest asan-probe
grep -q 'ERROR: AddressSanitizer: heap-use-after-free' $E/asan-probe.txt || { echo "asan probe did not report"; exit 1; }
bin/rec $E/ubsan-probe.txt ./vm-ssh.sh /root/lend/lendtest ubsan-probe
grep -q 'runtime error: signed integer overflow' $E/ubsan-probe.txt || { echo "ubsan probe did not report"; exit 1; }
bin/rec $E/case-main.txt scripts/run-case.sh $run main main lend-b1 interim
m=$?
bin/rec $E/main/lendtrace-report.txt python3 analysis/lendtrace.py report $E/main --expect interim
t=$?
grep -h 'LT RESULT' $E/main/lendtest.log | sed -E 's/^LT \[[0-9.]+\] //'
grep -h '^LENDTRACE' $E/main/lendtrace-report.txt
echo "INTERIM-RUN main=$m trace=$t"
[ $m = 0 ] && [ $t = 0 ]
