#!/bin/bash
# Byte-exact test of vm-ssh.sh: each case runs the same command through
# vm-ssh.sh (in dom0) and through bash -c on this host, and compares stdout,
# stderr and the exit status. The last case is a control that must differ.
set -uo pipefail
D=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
head -c 1048576 /dev/urandom > "$T/stdin.bin"
fail=0
run_case() {
  local name=$1 cmd=$2 in=${3:-/dev/null} vs ls
  "$D/vm-ssh.sh" "$cmd" < "$in" > "$T/vm.out" 2> "$T/vm.err"; vs=$?
  bash -c "$cmd" < "$in" > "$T/sh.out" 2> "$T/sh.err"; ls=$?
  if cmp -s "$T/vm.out" "$T/sh.out" && cmp -s "$T/vm.err" "$T/sh.err" && [ "$vs" = "$ls" ]; then
    echo "PASS $name: stdout $(wc -c < "$T/vm.out") bytes (sha256 $(sha256sum < "$T/vm.out" | cut -c1-16)), stderr $(wc -c < "$T/vm.err") bytes, exit $vs"
  else
    echo "FAIL $name: stdout $(wc -c < "$T/vm.out")/$(wc -c < "$T/sh.out") bytes, stderr $(wc -c < "$T/vm.err")/$(wc -c < "$T/sh.err") bytes, exit $vs/$ls (vm-ssh/bash)"
    fail=1
  fi
}
run_case terminated "printf 'one line\n'"
run_case unterminated "printf 'no newline'"
run_case trailing-newlines "printf 'text\n\n\n'"
run_case empty "true"
run_case binary "printf '\000\001\177\200\377\r\n\t x\r'"
run_case stderr-and-status "echo out; echo err >&2; printf 'err2' >&2; exit 3"
run_case large "seq 1 300000"
run_case stdin-binary "cat" "$T/stdin.bin"
run_case status-false "false"
"$D/vm-ssh.sh" "printf 'x\n'" < /dev/null > "$T/vm.out"
printf 'x' > "$T/sh.out"
if cmp -s "$T/vm.out" "$T/sh.out"; then
  echo "FAIL control: 'x\n' and 'x' compared equal"
  fail=1
else
  echo "PASS control: 'x\n' from vm-ssh.sh and 'x' compare different"
fi
if [ "$fail" = 0 ]; then echo "TRANSPORT TEST PASS"; else echo "TRANSPORT TEST FAIL"; exit 1; fi
