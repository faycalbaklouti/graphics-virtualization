#!/bin/sh
# Show that the CI scripts accept the real results and reject what is not a
# real result: a failed build, missing logs, a wrong exit status, a missing
# section, check counts that differ, a changed section, a change that the
# 0001-only comparison does not list and a mutant the harness does not catch.
# Run test/ci.sh first; this reads its outputs.
# Exit status 0 only if every case ends as listed.
set -u
W=/srv/qubes-lab/runs/virtgpu.9xi0drYu/pvh-layout
T=$W/test
S=$T/scratch/selftest
B=$T/out-ci-base
P=$T/out-ci-patched
O=$T/out-ci-0001
M3=$T/out-ci-mut-m3-entry-not-counted
L=$W/src/tools/libs/light
SHM_FAILS=hvm-2g-shm,pv-2g-shm,pvh-2g-shm,pvh-2g-shm-3m,pvh-2g-shm-and-plain,pvh-2g-shm-too-large,pvh-2g-shm-top-rdm,pvh-2g-two-shm,pvh-2g-unset-shm,pvh-8g-shm,pvh-shm,pvh-shm-and-plain,pvh-shm-read-back
SHM_BUT_8G=$(echo "$SHM_FAILS" | sed 's/,pvh-8g-shm,/,/')
BASE_FAILS=pvh-2g-gpu,pvh-2g-gpu-rsdp-below-1m,pvh-2g-two-devices,pvh-8g-gpu,pvh-gpu,pvh-hole-full,pvh-rdm-over-first-pages,pvh-rdm-unaligned,pvh-rdm-up-to-lapic,pvh-rdm-up-to-special,pvh-two-devices,$SHM_FAILS
bad=0
rm -rf "$S"
mkdir -p "$S"

case_() {
    want=$1
    name=$2
    shift 2
    if "$@" > "$S/$name.out" 2>&1 < /dev/null; then got=accept; else got=reject; fi
    echo "$want $name: $got"
    grep -E '^(ERROR|UNEXPECTED|EXPECTED|COMPARE)' "$S/$name.out" |
        sed 's/^/    /'
    if [ "$got" != "$want" ]; then
        echo "  WRONG: expected $want"
        bad=1
    fi
}

case_ accept compare-normal python3 $T/compare.py $B/results.txt $P/results.txt
case_ accept expect-patched-pass python3 $T/expect.py $P 0 pass
case_ accept expect-base-checks python3 $T/expect.py $B 1 checks "$BASE_FAILS"
case_ accept expect-m3-sanitizer \
    python3 $T/expect.py $M3 3 sanitizer domain_construct_memmap
case_ accept compare-0001 \
    python3 $T/compare.py $O/results.txt $P/results.txt "$SHM_FAILS"
case_ accept expect-0001-checks python3 $T/expect.py $O 1 checks "$SHM_FAILS"

python3 -c 'import sys
out, skip = [], False
for l in open(sys.argv[1]):
    if l.startswith("memmap hvm-8g-none: "):
        skip = True
        continue
    if skip and l.startswith("  "):
        continue
    skip = False
    out.append(l)
open(sys.argv[2], "w").writelines(out)' $P/results.txt $S/no-section.txt
python3 -c 'import re, sys
out, dropped = [], False
for l in open(sys.argv[1]):
    if not dropped and l.startswith("CHECK pvh-gpu "):
        dropped = True
        continue
    m = re.match(r"SUMMARY pass=(\d+) fail=(\d+)$", l)
    if m:
        l = "SUMMARY pass=%d fail=%s\n" % (int(m.group(1)) - 1, m.group(2))
    out.append(l)
open(sys.argv[2], "w").writelines(out)' $P/results.txt $S/fewer-checks.txt
grep -v '^SUMMARY ' $P/results.txt > $S/no-summary.txt
sed 's|^  xs /libxl/7/type = "hvm" |  xs /libxl/7/type = "hvM" |' \
    $P/results.txt > $S/changed.txt
case_ reject compare-missing-file \
    python3 $T/compare.py $B/results.txt $S/does-not-exist.txt
case_ reject compare-missing-section \
    python3 $T/compare.py $B/results.txt $S/no-section.txt
case_ reject compare-fewer-checks \
    python3 $T/compare.py $B/results.txt $S/fewer-checks.txt
case_ reject compare-no-summary \
    python3 $T/compare.py $B/results.txt $S/no-summary.txt
case_ reject compare-changed-section \
    python3 $T/compare.py $B/results.txt $S/changed.txt
case_ reject compare-0001-unlisted-change \
    python3 $T/compare.py $O/results.txt $P/results.txt "$SHM_BUT_8G"
case_ reject compare-0001-changed-section \
    python3 $T/compare.py $O/results.txt $S/changed.txt "$SHM_FAILS"

cp -r $P $S/out-no-results
rm $S/out-no-results/results.txt
cp -r $P $S/out-no-build-log
rm $S/out-no-build-log/build.log
case_ reject expect-patched-as-checks \
    python3 $T/expect.py $P 0 checks "$BASE_FAILS"
case_ reject expect-base-as-pass python3 $T/expect.py $B 1 pass
case_ reject expect-status-mismatch python3 $T/expect.py $P 1 pass
case_ reject expect-missing-results \
    python3 $T/expect.py $S/out-no-results 0 pass
case_ reject expect-missing-build-log \
    python3 $T/expect.py $S/out-no-build-log 0 pass
case_ reject expect-sanitizer-as-checks \
    python3 $T/expect.py $M3 3 checks pvh-gpu
case_ reject expect-sanitizer-wrong-function \
    python3 $T/expect.py $M3 3 sanitizer no_such_function
case_ reject expect-0001-as-pass python3 $T/expect.py $O 1 pass
case_ reject expect-0001-missing-scenario \
    python3 $T/expect.py $O 1 checks "$SHM_BUT_8G"

for kind in broken noop; do
    mkdir -p $S/$kind
    cp $L/libxl_x86.c $L/libxl_virtio.c $L/libxl_device.c $S/$kind/
done
echo '#error selftest: deliberately broken' >> $S/broken/libxl_virtio.c
echo '/* selftest: no behaviour change */' >> $S/noop/libxl_x86.c
SRCDIR=$S/broken sh $T/run.sh src selftest-broken < /dev/null > /dev/null 2>&1
st=$?
echo "run.sh status for a broken build: $st (2 expected)"
[ "$st" = 2 ] || bad=1
case_ reject expect-build-failure \
    python3 $T/expect.py $T/out-selftest-broken $st checks pvh-gpu
SRCDIR=$S/noop sh $T/run.sh src selftest-noop < /dev/null > /dev/null 2>&1
st=$?
echo "run.sh status for a no-op mutant: $st (0 expected)"
[ "$st" = 0 ] || bad=1
case_ reject expect-uncaught-mutant \
    python3 $T/expect.py $T/out-selftest-noop $st checks pvh-two-devices

if [ "$bad" = 0 ]; then
    echo "SELFTEST PASS"
else
    echo "SELFTEST FAIL"
fi
exit $bad
