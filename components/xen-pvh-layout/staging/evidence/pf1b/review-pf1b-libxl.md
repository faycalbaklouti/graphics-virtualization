<!-- Published copy of the PF-1b re-review review-pf1b-libxl.md (sha256 3d5e957d66e66c6658fd7d7b98ee273f59df5e807db8eb52a0ec82caa06fedb3): copy as written; nothing replaced; nothing else is changed. -->
VERDICT: ACCEPT

No confirmed defects.

## Checks Performed

1. Callers of `shadow_memkb` and paging-pool sizing (`libxl/xen` `e4df7e60`, `r43/xen` `78d40915`):
   - `tools/libs/light/libxl_create.c:1275-1285` (R4.3 `:1367-1377`): `libxl__domain_config_setdefault()` restores upstream's default branch (`shadow_memkb == LIBXL_MEMKB_DEFAULT && ok_to_default_memkb_in_create(gc)`) and never adds window tables to `b_info.shadow_memkb`.
   - `tools/libs/light/libxl_dom.c:1506-1533` (R4.3 `:1484-1511`), `tools/libs/light/libxl_mem.c:506-514`, `tools/libs/light/libxl_dom.c:191-196`: pool sizing (`libxl__domain_set_paging_mempool_size()`), `libxl_domain_need_memory()`, and `numa_place_domain()` each compute `b_info.shadow_memkb` plus window tables once via `libxl__domain_paging_memkb()` without mutating `d_config`.
   - `tools/libs/light/libxl_create.c:2167,2097` and `tools/libs/light/libxl_domain.c:2504-2604`: `guest_config_saved` and `libxl_retrieve_domain_configuration()` preserve `b_info.shadow_memkb` without window tables across reboots; restore and migration receive of x86 PVH `virtio-mmio` guests are refused before `libxl__domain_make()` (`libxl_create.c:1360`, `libxl_virtio.c:161-174`).

2. Overflow and failure paths (`tools/libs/light/libxl_create.c:1069-1107`, R4.3 `:1155-1193`):
   - `virtio_shm_paging_memkb()` is only called for non-zero `shm_size` (`< 2^46` KiB for any `uint64_t`), and `libxl__domain_paging_memkb()` rejects `memkb > UINT64_MAX - shm_memkb` with one `LOGD(ERROR, ...)` and `ERROR_INVAL`; non-wrapping sums above `UINT64_MAX >> 10` still fail `(shadow_mem >> 10) != memkb` in `libxl__domain_set_paging_mempool_size()` with `ERROR_FAIL`.
   - Failure in `numa_place_domain()` or `libxl__domain_set_paging_mempool_size()` disposes local bitmaps and NUMA candidates (`libxl_dom.c:233-238,289-292`) and destroys the domain in `domcreate_complete()` (`libxl_create.c:2108-2115`).

3. Legacy `libxl_domain_need_memory_0x041200()` and documentation:
   - `tools/libs/light/libxl_mem.c:538-541` passes `b_info->shadow_memkb` unchanged; `tools/include/libxl.h:643-648` (R4.3 `:617-622`), `tools/libs/light/libxl_types.idl:599-602` (R4.3 `:588-591`), and `docs/man/xl.cfg.5.pod.in:1723-1724` (R4.3 `:1679-1680`) match the implementation.

4. Harness, mutants, and exports:
   - `export/SHA256SUMS` (`2329c10439ad9b3313cc784bd87bb3e31fbaa8413d900b6b4b65512e7682ff22`) verifies (38/38 OK); `0003` and `1312` have identical `+/-` lines (`336` lines).
   - `pvh_virtio_test.c:1690-1844` exercises `need_memory` then create, repeated `setdefault` + pool sizing, `guest_config_saved` reload across restart, and `uint64_t` overflow; `m39`, `m40`, and `m59`-`m63` each fail named assertions in `pf1b-gate2/mutants-named-failures.txt` (`63/63` caught, `CI PASS`, `SELFTEST PASS`). `numa_place_domain()` is static and unmocked in `pvh_virtio_test`, verified by source inspection and `-Wall -Werror` build.
