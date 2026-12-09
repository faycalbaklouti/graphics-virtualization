# Scenario lists of test/ci.sh and test/selftest.sh, which source this file.
# Scenarios that need 0002: virtio-mmio devices for x86 PVH guests
MMIO_FAILS=api-remus-pvh-mmio,api-restore-pvh-mmio,api-save-pvh-mmio,api-suspend-pvh-mmio
MMIO_FAILS=$MMIO_FAILS,config-hvm-mmio,config-pv-mmio,config-pvh-mixed,config-pvh-unset
MMIO_FAILS=$MMIO_FAILS,pvh-2g-gpu,pvh-2g-gpu-iomem,pvh-2g-gpu-rsdp-below-1m,pvh-2g-iomem-wraps
MMIO_FAILS=$MMIO_FAILS,pvh-2g-two-devices,pvh-8g-gpu,pvh-frontend-path,pvh-gpu,pvh-hole-full
MMIO_FAILS=$MMIO_FAILS,pvh-mixed-kinds,pvh-rdm-over-first-pages,pvh-rdm-unaligned,pvh-rdm-up-to-lapic
MMIO_FAILS=$MMIO_FAILS,pvh-rdm-up-to-special,pvh-read-back-trusted,pvh-two-devices,pvh-update-config
# Scenarios that need 0003: shared memory windows
SHM_FAILS=config-hvm-unset-shm,config-pvh-shm,config-pvh-shm-3m,config-pvh-shm-no-hap
SHM_FAILS=$SHM_FAILS,config-pvh-two-shm,pvh-2g-shm,pvh-2g-shm-37bit-fits,pvh-2g-shm-37bit-over
SHM_FAILS=$SHM_FAILS,pvh-2g-shm-and-plain,pvh-2g-shm-iomem,pvh-2g-shm-no-leaf-fits
SHM_FAILS=$SHM_FAILS,pvh-2g-shm-no-leaf-no-pae,pvh-2g-shm-no-leaf-over,pvh-2g-shm-no-leaf-pse36
SHM_FAILS=$SHM_FAILS,pvh-2g-shm-no-policy,pvh-2g-shm-too-large,pvh-2g-shm-top-rdm,pvh-2g-two-shm
SHM_FAILS=$SHM_FAILS,pvh-8g-shm,pvh-shm,pvh-shm-and-plain,pvh-shm-read-back,pvh-shm-read-back-trusted
# Round 3
MMIO_FAILS=$MMIO_FAILS,pvh-2g-iomem-to-top,pvh-2g-rdm-to-top,pvh-list-trusted
SHM_FAILS=$SHM_FAILS,pvh-2g-shm-iomem-to-top
BASE_FAILS=$MMIO_FAILS,$SHM_FAILS
# Scenarios of the round-2 fixes, which the round-1 series fails
R2_FAILS=api-remus-pvh-mmio,api-restore-pvh-mmio,api-save-pvh-mmio,api-suspend-pvh-mmio
R2_FAILS=$R2_FAILS,config-hvm-mmio,config-hvm-unset-shm,config-pv-mmio,config-pvh-mixed
R2_FAILS=$R2_FAILS,config-pvh-shm,config-pvh-shm-3m,config-pvh-shm-no-hap,config-pvh-two-shm
R2_FAILS=$R2_FAILS,config-pvh-unset,pvh-2g-gpu-iomem,pvh-2g-iomem-wraps,pvh-2g-shm-iomem
R2_FAILS=$R2_FAILS,pvh-2g-shm-no-leaf-no-pae,pvh-frontend-path,pvh-mixed-kinds,pvh-read-back-trusted
R2_FAILS=$R2_FAILS,pvh-shm-read-back-trusted,pvh-update-config
# The round-1 series also fails the round-3 scenarios it has no code for: it
# ignores iomem ranges and has no get_path, and its page search wraps too
R1_FAILS=$R2_FAILS,pvh-2g-iomem-to-top,pvh-2g-rdm-to-top
R1_FAILS=$R1_FAILS,pvh-2g-shm-iomem-to-top,pvh-list-trusted
# Scenarios of the round-3 fixes, which the round-2 series fails
R3_FAILS=pvh-2g-iomem-to-top,pvh-2g-rdm-to-top,pvh-list-trusted
R3_FAILS=$R3_FAILS,pvh-read-back-trusted,pvh-shm-read-back-trusted
