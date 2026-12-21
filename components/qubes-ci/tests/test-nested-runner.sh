#!/usr/bin/env bash
# Control-flow test of run-nested-ci-llvmpipe.sh with TEST DOUBLES for
# qemu-img and qemu-system-x86_64 (tests/fake-nested-dom0.py): no VM boots.
# Prints one PASS or FAIL line per case and NESTED_RUNNER_TESTS pass=N fail=M;
# exits 0 only if every case passed.
set -uo pipefail

here=$(dirname "$(realpath "$0")")
runner=$here/../run-nested-ci-llvmpipe.sh
t=$(mktemp -d /tmp/vgci-runner-test.XXXXXX)
trap 'rm -rf "$t"' EXIT
mkdir -p "$t/bin" "$t/in"
printf '#!/bin/sh\nexec python3 %s "$@"\n' "$here/fake-nested-dom0.py" > "$t/bin/qemu-system-x86_64"
printf '#!/bin/sh\nfor a; do last=$a; done\n: > "$last"\n' > "$t/bin/qemu-img"
chmod +x "$t/bin/qemu-system-x86_64" "$t/bin/qemu-img"
head -c 4096 /dev/urandom > "$t/in/base.qcow2"
head -c 4096 /dev/urandom > "$t/in/vars.fd"
head -c 4096 /dev/urandom > "$t/in/qubes-virtgpu-ci-llvmpipe-1.0-1.fc41.x86_64.rpm"
head -c 4096 /dev/urandom > "$t/in/code.fd"
base_sum=$(sha256sum < "$t/in/base.qcow2")
pass=0 fail=0
n=0

check() {
    local name=$1 want=$2 got=$3 cond=$4
    if [ "$got" -eq "$want" ] && eval "$cond"; then
        echo "PASS $name (exit $got)"; pass=$((pass + 1))
    else
        echo "FAIL $name (exit $got, wanted $want; condition: $cond)"; fail=$((fail + 1))
    fi
}
run() {
    n=$((n + 1))
    w=$t/w$n
    : > "$t/trace"
    rm -rf "$t/scripts" && mkdir "$t/scripts"
    env PATH="$t/bin:$PATH" VGCI_READY_TIMEOUT=5 OVMF_CODE="$t/in/code.fd" FAKE_TRACE="$t/trace" FAKE_SCRIPTS="$t/scripts" "$@" bash "$runner" --base-disk "$t/in/base.qcow2" \
        --base-vars "$t/in/vars.fd" --rpm "$t/in/qubes-virtgpu-ci-llvmpipe-1.0-1.fc41.x86_64.rpm" \
        --work "$w" > "$t/out$n.txt" 2>&1
}

run; check "all steps pass" 0 $? 'grep -q "^NESTED_CI_INTEG ran=9 verdict=PASS" "$w/summary.txt" && [ -s "$w/logs/integ.log" ] && grep -q "^NESTED_CI_RC=0 " "$w/summary.txt"'
dnf_line="dnf -y --disablerepo='*' install --allowerasing /root/vgci/qubes-virtgpu-ci-llvmpipe-*.rpm"
check "INSTALL puts --allowerasing after install, where dnf5 takes it" 0 0 'grep -qxF "$dnf_line" "$t/scripts/INSTALL.sh" && [ "$(grep -c "^dnf " "$t/scripts/INSTALL.sh")" -eq 1 ]'
run FAKE_RC_INSTALL=1; check "install fails, no test step, logs collected, powered off" 1 $? 'grep -q "^NESTED_CI_STEP INSTALL rc=1" "$w/summary.txt" && ! grep -q "STEP INTEG" "$w/summary.txt" && grep -q "^NESTED_CI_STEP COLLECT rc=0" "$w/summary.txt" && grep -qx POWEROFF "$t/trace"'
run FAKE_RC_INTEG=1; check "integration tests fail, their logs still come back" 1 $? 'grep -q "^NESTED_CI_STEP INTEG rc=1" "$w/summary.txt" && grep -q "^NESTED_CI_STEP COLLECT rc=0" "$w/summary.txt" && [ -s "$w/logs/integ.log" ] && grep -q "^NESTED_CI_RC=1 " "$w/summary.txt"'
run FAKE_SPLIT_RC=1; check "exit status sent after its marker" 0 $? 'grep -q "^NESTED_CI_STEP INTEG rc=0" "$w/summary.txt" && grep -q "^NESTED_CI_INTEG ran=9 verdict=PASS" "$w/summary.txt"'
run FAKE_SPLIT_RC=1 FAKE_RC_INTEG=3; check "split exit status 3 read as 3" 3 $? 'grep -q "^NESTED_CI_STEP INTEG rc=3" "$w/summary.txt"'
run FAKE_NO_LOGS=1; check "no logs is a failure, without a traceback, powered off" 1 $? 'grep -q "no integ.log" "$w/summary.txt" && ! grep -q Traceback "$t/out$n.txt" && grep -qx POWEROFF "$t/trace"'
run "FAKE_INTEG_LOG=test_020 ... skipped 'render-check is not installed in fedora-44-gpu'
Ran 9 tests in 300.0s

OK (skipped=1)
"; check "one test skipped is a failure" 1 $? 'grep -q "^NESTED_CI_INTEG ran=9 verdict=FAIL" "$w/summary.txt"'
run "FAKE_INTEG_LOG=test_000 ... skipped 'not a CI machine with qubes-virtgpu-ci-llvmpipe'
Ran 9 tests in 1.0s

OK (skipped=9)
"; check "all skipped is a failure" 1 $? 'grep -q "verdict=FAIL" "$w/summary.txt"'
run "FAKE_INTEG_LOG=Ran 0 tests in 0.000s

OK
"; check "no test ran is a failure" 1 $? 'grep -q "verdict=FAIL" "$w/summary.txt"'
run FAKE_NO_READY=1; check "no ready marker" 1 $? 'grep -q "READY rc=-1" "$w/summary.txt"'

n=$((n + 1))
env PATH="$t/bin:$PATH" bash "$runner" --base-disk in/base.qcow2 --base-vars "$t/in/vars.fd" \
    --rpm "$t/in/qubes-virtgpu-ci-llvmpipe-1.0-1.fc41.x86_64.rpm" --work "$t/w$n" > /dev/null 2>&1
check "relative path refused" 2 $? '[ ! -e "$t/w$n" ]'
mkdir "$t/existing"
env PATH="$t/bin:$PATH" bash "$runner" --base-disk "$t/in/base.qcow2" --base-vars "$t/in/vars.fd" \
    --rpm "$t/in/qubes-virtgpu-ci-llvmpipe-1.0-1.fc41.x86_64.rpm" --work "$t/existing" > /dev/null 2>&1
check "existing work dir refused" 2 $? '[ -z "$(ls -A "$t/existing")" ]'
env PATH="$t/bin:$PATH" bash "$runner" --base-disk "$t/in/base.qcow2" --base-vars "$t/in/vars.fd" \
    --rpm "$t/in/vars.fd" --work "$t/w-badrpm" > /dev/null 2>&1
check "other package name refused" 2 $? '[ ! -e "$t/w-badrpm" ]'
env PATH="$t/bin:$PATH" bash "$runner" --base-disk "$t/in/base.qcow2" --base-vars "$t/in/vars.fd" \
    --rpm "$t/in/qubes-virtgpu-ci-llvmpipe-1.0-1.fc41.x86_64.rpm" --work "$t/w-badtpl" --template 'x;rm' > /dev/null 2>&1
check "bad template name refused" 2 $? '[ ! -e "$t/w-badtpl" ]'
out=$(python3 "$here/../nested-ci-driver.py" "$t/none.sock" "$t" 'x;rm' "$(printf 'a%.0s' $(seq 64))" 2>&1)
check "the driver refuses a bad template itself" 1 $? '[[ $out == *"TEMPLATE must be a qube name"* && $out != *Traceback* ]]'
check "base disk unchanged" 0 0 '[ "$(sha256sum < "$t/in/base.qcow2")" = "$base_sum" ]'

echo "NESTED_RUNNER_TESTS pass=$pass fail=$fail"
[ "$fail" -eq 0 ]
