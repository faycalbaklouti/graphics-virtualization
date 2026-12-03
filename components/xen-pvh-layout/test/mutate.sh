#!/bin/sh
# Apply each one-line mutant to scratch copies of the patched files and run
# the harness against it.  The committed tree is not modified.  A mutant
# counts as caught only if the harness ran and ended as listed below (see
# expect.py); a failed build or a missing log is never accepted.
# Output goes to test/out-$OUT_PREFIX<mutant>.  Exit status 0 if all caught.
set -u
W=/srv/qubes-lab/runs/virtgpu.9xi0drYu/pvh-layout
L=$W/src/tools/libs/light
P=${OUT_PREFIX:-mut-}
bad=0
while read -r m expect want; do
    d=$W/test/scratch/$P$m
    rm -rf "$d"
    mkdir -p "$d"
    cp "$L/libxl_x86.c" "$L/libxl_virtio.c" "$L/libxl_device.c" "$d/"
    if ! python3 "$W/test/apply_edits.py" "$W/test/mutants/$m.json" "$d" \
            < /dev/null > /dev/null; then
        echo "$m NOT-APPLIED"
        bad=1
        continue
    fi
    SRCDIR="$d" sh "$W/test/run.sh" src "$P$m" < /dev/null > /dev/null 2>&1
    status=$?
    if python3 "$W/test/expect.py" "$W/test/out-$P$m" "$status" "$expect" \
            "$want" < /dev/null; then
        echo "$m CAUGHT"
    else
        echo "$m NOT-CAUGHT"
        bad=1
    fi
done <<EOF
m1-devid-uses-virtio-kind checks pvh-two-devices
m2-no-lapic-exclusion checks pvh-hole-full,pvh-rdm-up-to-lapic,pvh-rdm-up-to-special
m3-entry-not-counted sanitizer domain_construct_memmap
m4-no-dash-frontend-path checks pvh-gpu,pvh-two-devices
m5-no-size-key checks pvh-gpu,pvh-two-devices
m6-search-from-zero checks pvh-2g-gpu,pvh-2g-gpu-rsdp-below-1m,pvh-2g-two-devices,pvh-hole-full,pvh-rdm-over-first-pages,pvh-rdm-unaligned,pvh-rdm-up-to-lapic,pvh-rdm-up-to-special
m7-no-e820-overlap-check checks pvh-2g-gpu,pvh-2g-gpu-rsdp-below-1m,pvh-2g-two-devices,pvh-8g-gpu,pvh-hole-full,pvh-rdm-over-first-pages,pvh-rdm-unaligned,pvh-rdm-up-to-lapic,pvh-rdm-up-to-special
EOF
exit $bad
