#!/bin/sh
# Run the harness against the patched build ($SRC, default xen: the whole
# series), unpatched staging (xen-base), staging with 0001 (xen-s1), staging
# with 0001 and 0002 (xen-s2), the round-1 series (xen-r1, dedf8c3055), the
# round-2 series (xen-r2, 57daac5e38) and the mutants.  Exit status 0 only if the patched build passes every check;
# staging and xen-s1 both fail exactly the scenarios that need 0002 or 0003,
# with identical results; xen-s2 fails exactly the scenarios that need 0003;
# the round-1 series fails exactly the scenarios of the round-2 fixes and the
# round-3 scenarios it has no code for; the round-2 series fails exactly the
# scenarios of the round-3 fixes;
# compare.py accepts every pair; and every mutant is caught.
# Output goes to test/out-$OUT_PREFIX*.
set -u
W=/srv/qubes-lab/runs/lending.QfgOPc8i/libxl
SRC=${SRC:-xen}
P=${OUT_PREFIX:-ci-}
. "$W/test/lists.sh"
bad=0
R=$W/test

sh "$R/run.sh" "$SRC" "${P}patched"
python3 "$R/expect.py" "$R/out-${P}patched" $? pass || bad=1

sh "$R/run.sh" xen-base "${P}base"
python3 "$R/expect.py" "$R/out-${P}base" $? checks "$BASE_FAILS" || bad=1
python3 "$R/compare.py" "$R/out-${P}base/results.txt" \
    "$R/out-${P}patched/results.txt" || bad=1

# 0001 changes nothing the harness reaches: every section is identical.
sh "$R/run.sh" xen-s1 "${P}s1"
python3 "$R/expect.py" "$R/out-${P}s1" $? checks "$BASE_FAILS" || bad=1
python3 "$R/compare.py" "$R/out-${P}base/results.txt" \
    "$R/out-${P}s1/results.txt" "" || bad=1

# The saved configuration records shm_base only with 0003.
sh "$R/run.sh" xen-s2 "${P}s2"
python3 "$R/expect.py" "$R/out-${P}s2" $? checks "$SHM_FAILS" || bad=1
python3 "$R/compare.py" "$R/out-${P}s2/results.txt" \
    "$R/out-${P}patched/results.txt" "$SHM_FAILS,pvh-update-config" || bad=1

# Both earlier series return ERROR_FAIL, not ERROR_INVAL, for a full hole.
sh "$R/run.sh" xen-r1 "${P}r1"
python3 "$R/expect.py" "$R/out-${P}r1" $? checks "$R1_FAILS" || bad=1
python3 "$R/compare.py" "$R/out-${P}r1/results.txt" \
    "$R/out-${P}patched/results.txt" "$R1_FAILS,pvh-hole-full" || bad=1

sh "$R/run.sh" xen-r2 "${P}r2"
python3 "$R/expect.py" "$R/out-${P}r2" $? checks "$R3_FAILS" || bad=1
python3 "$R/compare.py" "$R/out-${P}r2/results.txt" \
    "$R/out-${P}patched/results.txt" "$R3_FAILS,pvh-hole-full" || bad=1

OUT_PREFIX="${P}mut-" sh "$R/mutate.sh" || bad=1

if [ "$bad" = 0 ]; then
    echo "CI PASS"
else
    echo "CI FAIL"
fi
exit $bad
