#!/bin/sh
# Run the harness against the patched build (src: 0001 and 0002), the
# unpatched build (src-base), the build with 0001 only (src-0001) and the
# mutants.  Exit status 0 only if the patched build passes every check, the
# unpatched build fails exactly the PVH virtio and shared memory scenarios,
# the 0001-only build fails exactly the shared memory scenarios, compare.py
# accepts both pairs, and every mutant is caught.
# Output goes to test/out-$OUT_PREFIX*.
set -u
W=/srv/qubes-lab/runs/virtgpu.9xi0drYu/pvh-layout
P=${OUT_PREFIX:-ci-}
SHM_FAILS=hvm-2g-shm,pv-2g-shm,pvh-2g-shm,pvh-2g-shm-3m,pvh-2g-shm-and-plain,pvh-2g-shm-too-large,pvh-2g-shm-top-rdm,pvh-2g-two-shm,pvh-2g-unset-shm,pvh-8g-shm,pvh-shm,pvh-shm-and-plain,pvh-shm-read-back
BASE_FAILS=pvh-2g-gpu,pvh-2g-gpu-rsdp-below-1m,pvh-2g-two-devices,pvh-8g-gpu,pvh-gpu,pvh-hole-full,pvh-rdm-over-first-pages,pvh-rdm-unaligned,pvh-rdm-up-to-lapic,pvh-rdm-up-to-special,pvh-two-devices,$SHM_FAILS
bad=0

sh "$W/test/run.sh" src "${P}patched"
python3 "$W/test/expect.py" "$W/test/out-${P}patched" $? pass || bad=1

sh "$W/test/run.sh" src-base "${P}base"
python3 "$W/test/expect.py" "$W/test/out-${P}base" $? checks "$BASE_FAILS" \
    || bad=1

python3 "$W/test/compare.py" "$W/test/out-${P}base/results.txt" \
    "$W/test/out-${P}patched/results.txt" || bad=1

sh "$W/test/run.sh" src-0001 "${P}0001"
python3 "$W/test/expect.py" "$W/test/out-${P}0001" $? checks "$SHM_FAILS" \
    || bad=1

python3 "$W/test/compare.py" "$W/test/out-${P}0001/results.txt" \
    "$W/test/out-${P}patched/results.txt" "$SHM_FAILS" || bad=1

OUT_PREFIX="${P}mut-" sh "$W/test/mutate.sh" || bad=1

if [ "$bad" = 0 ]; then
    echo "CI PASS"
else
    echo "CI FAIL"
fi
exit $bad
