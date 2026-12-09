#!/bin/bash
# The command blocks that the checks ran must be byte-identical to the blocks
# in the final HOWTO-VM.md: the "sh template" blocks (template-howto) and the
# "sh dom0-check" block (install-vmkernel-f41). Each evidence file prints the
# extracted script between a "== HOWTO-VM.md ..." line and the "$ bash -eu" line.
set -u
. "$(dirname "$0")/../lib.sh"
ext() { awk -v t="$1" '$0 == "```sh " t {f=1; next} /^```$/ {f=0} f' "$L/HOWTO-VM.md"; }
rec() { awk -v s="$2" 'index($0, "== HOWTO-VM.md") == 1 {f=1; next} index($0, s) == 1 {f=0} f' "$EV/$1.txt"; }
fail=0
for pair in "template template-howto" "dom0-check install-vmkernel-f41"; do
  set -- $pair
  a=$(ext "$1"); b=$(rec "$2" '$ bash -eu /scratch/')
  printf '%s blocks: %s lines in HOWTO-VM.md, %s lines recorded in evidence/%s.txt\n' "$1" "$(printf '%s\n' "$a" | wc -l)" "$(printf '%s\n' "$b" | wc -l)" "$2"
  if [ -n "$a" ] && [ "$a" = "$b" ]; then echo "PASS $1 blocks identical"; else echo "FAIL $1 blocks differ"; fail=1; fi
done
b=$(rec template-howto '$ bash -eu /scratch/'); bad=$(printf '%s\n' "$b" | sed '1s/$/x/')
[ "$bad" != "$(ext template)" ] && echo "negative control: a one-word change is detected" || { echo "negative control failed"; fail=1; }
[ $fail = 0 ] && echo "RESULT PASS" || echo "RESULT FAIL"
