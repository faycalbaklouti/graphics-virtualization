#!/bin/sh
# Apply each mutant to scratch copies of the patched files and run the
# harness against it.  A mutant changes one line; m53 also marks the function
# it unhooks as unused, so that the build stays free of warnings.  The
# committed tree is not modified.  A mutant
# counts as caught only if the harness ran and ended as listed below (see
# expect.py); a failed build or a missing log is never accepted.
# Output goes to test/out-$OUT_PREFIX<mutant>.  Exit status 0 if all caught.
set -u
W=/srv/qubes-lab/runs/lending.QfgOPc8i/libxl
SRC=${SRC:-xen}
L=$W/$SRC/tools/libs/light
P=${OUT_PREFIX:-mut-}
bad=0
while read -r m expect want; do
    d=$W/test/scratch/$P$m
    rm -rf "$d"
    mkdir -p "$d"
    cp "$L/libxl_x86.c" "$L/libxl_virtio.c" "$L/libxl_device.c" \
        "$L/libxl_create.c" "$L/libxl_domain.c" "$d/"
    if ! python3 "$W/test/apply_edits.py" "$W/test/mutants/$m.json" "$d" \
            < /dev/null > /dev/null; then
        echo "$m NOT-APPLIED"
        bad=1
        continue
    fi
    SRCDIR="$d" sh "$W/test/run.sh" "$SRC" "$P$m" < /dev/null > /dev/null 2>&1
    status=$?
    if python3 "$W/test/expect.py" "$W/test/out-$P$m" "$status" "$expect" \
            "$want" < /dev/null; then
        echo "$m CAUGHT"
    else
        echo "$m NOT-CAUGHT"
        bad=1
    fi
done <<EOF
m1-devid-uses-virtio-kind checks pvh-mixed-kinds,pvh-shm-and-plain,pvh-two-devices
m2-no-lapic-exclusion checks pvh-hole-full,pvh-rdm-up-to-lapic,pvh-rdm-up-to-special
m3-entry-not-counted sanitizer domain_construct_memmap
m4-no-dash-frontend-path checks pvh-frontend-path,pvh-gpu,pvh-mixed-kinds,pvh-shm,pvh-shm-and-plain,pvh-two-devices
m5-no-size-key checks pvh-gpu,pvh-shm,pvh-shm-and-plain,pvh-two-devices
m6-search-from-zero checks pvh-2g-gpu,pvh-2g-gpu-iomem,pvh-2g-gpu-rsdp-below-1m,pvh-2g-iomem-to-top,pvh-2g-rdm-to-top,pvh-2g-two-devices,pvh-hole-full,pvh-rdm-over-first-pages,pvh-rdm-unaligned,pvh-rdm-up-to-lapic,pvh-rdm-up-to-special
m7-no-e820-overlap-check checks pvh-2g-gpu,pvh-2g-gpu-iomem,pvh-2g-gpu-rsdp-below-1m,pvh-2g-iomem-to-top,pvh-2g-rdm-to-top,pvh-2g-two-devices,pvh-8g-gpu,pvh-hole-full,pvh-rdm-over-first-pages,pvh-rdm-unaligned,pvh-rdm-up-to-lapic,pvh-rdm-up-to-special
m8-shm-window-not-counted sanitizer domain_construct_memmap
m9-shm-1m-granularity checks config-pvh-shm-3m
m10-shm-fit-ignores-base checks pvh-2g-shm-too-large
m11-shm-2m-alignment checks pvh-2g-shm-iomem,pvh-2g-two-shm,pvh-8g-shm
m12-shm-ignores-map checks pvh-2g-shm-top-rdm,pvh-2g-two-shm,pvh-8g-shm
m13-shm-highmem-overwritten checks pvh-8g-shm
m14-shm-base-not-recorded checks pvh-2g-shm,pvh-2g-shm-37bit-fits,pvh-2g-shm-and-plain,pvh-2g-shm-iomem,pvh-2g-shm-no-leaf-fits,pvh-2g-shm-no-leaf-pse36,pvh-2g-two-shm,pvh-8g-shm
m15-shm-window-is-ram checks pvh-2g-shm,pvh-2g-shm-37bit-fits,pvh-2g-shm-and-plain,pvh-2g-shm-iomem,pvh-2g-shm-no-leaf-fits,pvh-2g-shm-no-leaf-pse36,pvh-2g-two-shm,pvh-8g-shm
m16-shm-no-type-check checks config-hvm-unset-shm
m17-shm-no-transport-check checks config-pvh-mixed,config-pvh-unset
m18-shm-no-keys checks pvh-shm,pvh-shm-and-plain,pvh-shm-read-back,pvh-shm-read-back-trusted
m19-shm-keys-without-size checks pvh-shm-and-plain
m20-shm-size-key-has-base checks pvh-shm,pvh-shm-and-plain,pvh-shm-read-back,pvh-shm-read-back-trusted
m21-shm-no-top-check checks pvh-2g-shm-iomem-to-top,pvh-2g-shm-top-rdm
m22-shm-no-read-back checks pvh-shm-read-back,pvh-shm-read-back-trusted
m23-shm-no-width-check checks pvh-2g-shm-37bit-over,pvh-2g-shm-no-leaf-no-pae,pvh-2g-shm-no-leaf-over
m24-shm-width-off-by-one checks pvh-2g-shm-37bit-fits,pvh-2g-shm-no-leaf-fits,pvh-2g-shm-no-leaf-pse36
m25-shm-width-ignores-policy checks pvh-2g-shm-37bit-fits
m26-shm-no-default-width checks pvh-2g-shm-no-leaf-over
m27-shm-policy-error-ignored checks pvh-2g-shm-no-policy
m28-save-not-refused checks api-save-pvh-mmio
m29-suspend-not-refused checks api-suspend-pvh-mmio
m30-remus-not-refused checks api-remus-pvh-mmio
m31-restore-not-refused checks api-restore-pvh-mmio
m32-save-check-wrong-kind checks api-remus-pvh-mmio,api-save-pvh-mmio,api-suspend-pvh-mmio
m33-restore-check-wrong-transport checks api-restore-pvh-mmio
m34-saved-config-no-devid-base checks pvh-update-config
m35-saved-config-no-shm-base checks pvh-update-config
m36-page-ignores-iomem checks pvh-2g-gpu-iomem,pvh-2g-iomem-to-top
m37-window-ignores-iomem checks pvh-2g-shm-iomem,pvh-2g-shm-iomem-to-top
m38-iomem-guard-and checks pvh-2g-iomem-wraps
m39-no-window-paging-tables checks config-pvh-shm,config-pvh-two-shm
m40-window-paging-leaves-only checks config-pvh-shm,config-pvh-two-shm
m41-window-allows-shadow-paging checks config-pvh-shm-no-hap
m42-no-leaf-assumes-36 checks pvh-2g-shm-no-leaf-no-pae
m43-no-leaf-ignores-pse36 checks pvh-2g-shm-no-leaf-pse36
m44-devid-per-kind checks pvh-mixed-kinds
m45-read-back-base-from-backend checks pvh-list-trusted,pvh-read-back-trusted,pvh-shm-read-back-trusted
m46-read-back-shm-base-from-backend checks pvh-shm-read-back-trusted
m47-read-back-shm-size-from-backend checks pvh-shm-read-back-trusted
m48-domain-frontend-path-no-dash checks pvh-frontend-path
m49-hvm-mmio-allowed checks config-hvm-mmio,config-pv-mmio
m50-config-check-not-called checks config-hvm-mmio,config-hvm-unset-shm,config-pv-mmio,config-pvh-mixed,config-pvh-shm-3m,config-pvh-shm-no-hap,config-pvh-unset
m51-page-no-4g-guard checks pvh-2g-iomem-to-top,pvh-2g-rdm-to-top
m52-no-room-error-fail checks pvh-2g-iomem-to-top,pvh-2g-rdm-to-top
m53-virtio-no-get-path checks pvh-list-trusted
m54-get-path-always-mmio checks hvm-list
m55-read-back-irq-from-backend checks pvh-list-trusted,pvh-read-back-trusted,pvh-shm-read-back-trusted
m56-read-back-transport-from-backend checks pvh-list-trusted
m57-read-back-grant-usage-from-backend checks pvh-list-trusted,pvh-read-back-trusted,pvh-shm-read-back-trusted
m58-read-back-type-from-backend checks pvh-list-trusted,pvh-read-back-trusted,pvh-shm-read-back-trusted
EOF
exit $bad
