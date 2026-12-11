<!-- Published copy of the PF-1 libxl fix's review review-pf1-libxl.md (sha256 aa3b16579145ffcc3efa5d812535ac0d2bc64792d74a754b5bb1b6ed55d8a678): copy as written; nothing replaced; nothing else is changed. -->
VERDICT: REJECT

## F1 [BLOCKER] tools/libs/light/libxl_create.c:1267-1268 (R4.3 tools/libs/light/libxl_create.c:1359-1360)

`libxl__domain_config_setdefault()` is no longer idempotent on `d_config->b_info.shadow_memkb`. Adding `virtio_shm_paging_memkb(d_config)` whenever `shadow_memkb != LIBXL_MEMKB_DEFAULT` double-counts the window paging pool whenever `libxl_domain_need_memory()` runs on `d_config` before `libxl_domain_create_new()` or `libxl_domain_create_restore()`, leaves `need_memkb` one window term smaller than what domain creation actually allocates, and saves the already-incremented `shadow_memkb` into `guest_config_saved` so every reboot, save/restore, migration, or subsequent soft-reset adds the window term again without bound.

Failing sequence:
1. Build an x86 PVH `libxl_domain_config d_config` (2 vCPUs, 2 GiB RAM, `hap=1`, one virtio-mmio device with `shm_size = GB(1)`, so `W = virtio_shm_paging_memkb(&d_config) = 2060` KiB), with `b_info.shadow_memkb` either left at `LIBXL_MEMKB_DEFAULT` (default base `10240` KiB) or set by the caller to `8192` KiB (`shadow_memory=8` in `xl.cfg`).
2. Run `xl create` or `xl restore` with default `autoballoon=1` (`tools/xl/xl.c:83,134`), or any Xen 4.14+ caller using `LIBXL_HAVE_DOMAIN_NEED_MEMORY_CONFIG`. `freemem(domid, &d_config)` (`tools/xl/xl_vmcontrol.c:932`, `:369`) calls `libxl_domain_need_memory(ctx, &d_config, domid, &need_memkb)`. As specified in `tools/include/libxl.h:2073-2077` (`config /* ^ will be partially defaulted */`), `libxl_domain_need_memory()` (`tools/libs/light/libxl_mem.c:499`) calls `libxl__domain_config_setdefault(gc, d_config, domid_for_logging)` in place on `&d_config`. That mutates `d_config.b_info.shadow_memkb` to `12300` KiB (from `LIBXL_MEMKB_DEFAULT`) or `10252` KiB (from `8192`) and computes `need_memkb` with `+1 * W`.
3. `xl` then passes the same `&d_config` to `libxl_domain_create_new(ctx, &d_config, &domid, ...)` (`xl_vmcontrol.c:986`) or `libxl_domain_create_restore()` (`:967`).
4. `do_domain_create()` (`tools/libs/light/libxl_create.c:2150`) copies `&d_config` into `cdcs->dcs.guest_config_saved`, storing `12300` (or `10252`) KiB in the saved `libxl-json` domain config rather than the caller's original `LIBXL_MEMKB_DEFAULT` (or `8192`).
5. `initiate_domain_create()` (`tools/libs/light/libxl_create.c:1339`) calls `libxl__domain_config_setdefault(gc, d_config, domid)` a second time on `&d_config`. Because `d_config->b_info.shadow_memkb` is now `12300` (or `10252`) `!= LIBXL_MEMKB_DEFAULT`, line `1268` adds `2060` KiB a second time. `xc_set_paging_mempool_size()` requests `14360` (or `12312`) KiB (`+2 * W`), which is `2060` KiB more than `libxl_domain_need_memory()` told `freemem()` to free.
6. On guest reboot (`tools/xl/xl_vmcontrol.c:505,1134`: `reload_domain_config()` -> `goto start;` -> `freemem()` -> `libxl_domain_create_new()`), `xl` reloads `guest_config_saved` (`+1 * W`), `freemem()` mutates it to `+2 * W` (saved to `guest_config_saved`), and `initiate_domain_create()` requests `+3 * W` from Xen. After `N` reboots, the paging pool requested from Xen grows to `base + (N + 2) * W` without bound; `xl save`/`xl restore`, live migration, and any soft-reset after an `autoballoon=1` creation likewise re-add `+W` on top of the tainted saved config.

Smallest fix:
Do not mutate `d_config->b_info.shadow_memkb` with `virtio_shm_paging_memkb(d_config)` in `libxl__domain_config_setdefault()`. Keep `b_info.shadow_memkb` strictly as the base paging pool setting (defaulted once when `LIBXL_MEMKB_DEFAULT`), make `libxl__virtio_shm_paging_memkb(const libxl_domain_config *d_config)` `_hidden`, and add it where the paging pool is sized or budgeted from `d_config`: `libxl__domain_set_paging_mempool_size()` (`tools/libs/light/libxl_dom.c:1508`), `libxl_domain_need_memory()` (`tools/libs/light/libxl_mem.c:504`), and `numa_place_domain()` (`tools/libs/light/libxl_dom.c:191`) via an extra parameter to `libxl__domain_need_memory_calculate()` (`0` for the legacy `b_info`-only `libxl_domain_need_memory_0x041200()`).

## F2 [MAJOR] components/xen-pvh-layout/staging/test/pvh_virtio_test.c:1606-1643

The harness only calls `libxl__domain_config_setdefault()` once per `libxl_domain_config` and never calls `libxl_domain_need_memory()`, so all 486 checks and 58 mutants pass despite F1 double-counting the window on the normal `libxl_domain_need_memory()` -> `libxl_domain_create_new()` sequence (and would also pass if `libxl_domain_need_memory()` omitted the window).

Failing sequence:
`run_config_case()` builds `dc`, calls `libxl__domain_config_setdefault(gc, &dc, INVALID_DOMID)` once (`pvh_virtio_test.c:1606`), and calls `libxl__domain_set_paging_mempool_size(gc, &dc, DOMID)` (`:1634`). `libxenlight.a` (including `libxl_mem.o`) is already linked into `pvh_virtio_test`, yet no test calls `libxl_domain_need_memory(ctx, &dc, INVALID_DOMID, &need_memkb)` followed by `libxl__domain_config_setdefault(gc, &dc, DOMID)` and `libxl__domain_set_paging_mempool_size(gc, &dc, DOMID)` on the same `dc`.

Smallest fix:
Extend `pvh_virtio_test.c` (for both `LIBXL_MEMKB_DEFAULT` and caller-set `shadow_memkb`, with and without `shm_size`) to call `libxl_domain_need_memory(ctx, &dc, INVALID_DOMID, &need_memkb)`, assert `need_memkb` includes `virtio_shm_paging_memkb`, then run `libxl__domain_config_setdefault(gc, &dc, DOMID)` and `libxl__domain_set_paging_mempool_size(gc, &dc, DOMID)` on the same `dc` and assert `got_pool_bytes == (base_shadow_memkb + window_memkb) << 10` while `dc.b_info.shadow_memkb` stays at `base_shadow_memkb`, plus a mutant dropping the `libxl_domain_need_memory()` term.

## F3 [MINOR] tools/libs/light/libxl_create.c:1068-1082,1267-1268 (R4.3 tools/libs/light/libxl_create.c:1154-1168,1359-1360)

Unchecked `uint64_t` arithmetic in `d_config->b_info.shadow_memkb += virtio_shm_paging_memkb(d_config)` (and `pages * 4` in `virtio_shm_paging_memkb()`, which runs before `domain_construct_memmap()` bounds `shm_size`) can wrap modulo `2^64` and bypass `libxl__domain_set_paging_mempool_size()`'s `(shadow_mem >> 10) != shadow_memkb` overflow check (`tools/libs/light/libxl_dom.c:1509-1515`).

Failing sequence:
Pass a PVH config with `shm_size = GB(1)` (`virtio_shm_paging_memkb = 2060`) and `b_info.shadow_memkb = UINT64_MAX - 2059` (not `LIBXL_MEMKB_DEFAULT`, which is `UINT64_MAX`). Without `shm_size`, `libxl__domain_set_paging_mempool_size()` rejects `shadow_memkb` with `ERROR_FAIL` (`"shadow_memkb value ... too large"`). With `shm_size = GB(1)`, `libxl_create.c:1268` wraps `shadow_memkb` to `0` KiB, so `libxl__domain_set_paging_mempool_size()` succeeds with a 0-byte request instead of failing (and `libxl__domain_need_memory_calculate()` wraps `need_memkb`).

Smallest fix:
Check for overflow when accumulating `pages`, scaling `pages * 4`, and adding `window_memkb` to `shadow_memkb` (specifically rejecting `shadow_memkb > (UINT64_MAX >> 10)` or `window_memkb > (UINT64_MAX >> 10) - shadow_memkb` in `libxl__domain_set_paging_mempool_size()` and `libxl__domain_need_memory_calculate()`).

## F4 [MINOR] tools/include/libxl.h:643-645, tools/libs/light/libxl_types.idl:599-601, docs/man/xl.cfg.5.pod.in:1722-1723 (R4.3 libxl.h:617-619, libxl_types.idl:588-590, xl.cfg.5.pod.in:1678-1679)

The public header, IDL comment, and `xl.cfg(5)` text say libxl adds the window's p2m tables directly to `shadow_memkb` / `shadow_memory` `"whether the caller set it or not"`, which is inaccurate both for pre-4.14 `libxl_domain_need_memory_0x041200()` callers and once F1 stops mutating `b_info.shadow_memkb` in place.

Failing sequence:
1. Under `LIBXL_API_VERSION < 0x041300`, calling `libxl_domain_need_memory_0x041200(ctx, &d_config.b_info, &need_memkb)` sets `ctx->libxl_domain_need_memory_0x041200_called = 1`. If `shadow_memkb == LIBXL_MEMKB_DEFAULT`, `ok_to_default_memkb_in_create(gc)` is false in `libxl_domain_create_new()`, so `libxl_create.c:1267` skips adding the window term (and on PVH upstream `libxl__domain_build_info_setdefault()` at `libxl_create.c:379` leaves `shadow_memkb` at `LIBXL_MEMKB_DEFAULT`); if `shadow_memkb` was set explicitly, `create` adds the window while `0x041200` (which receives only `b_info`) cannot count `virtios`.
2. In `xl.cfg(5)`, `shadow_memory` is an integer MiB setting (`xl_parse.c:1788`), whereas `virtio_shm_paging_memkb()` adds 4 KiB pages (`2060` KiB for 1 GiB), and under the F1 fix `b_info.shadow_memkb` itself remains unmutated while the guest's paging pool and 4.14+ `libxl_domain_need_memory()` include the extra tables.

Smallest fix:
Document in `libxl.h`, `libxl_types.idl`, and `xl.cfg.5.pod.in` that libxl adds the window's p2m tables on top of `shadow_memkb` / `shadow_memory` when sizing the guest's paging memory pool and in `libxl_domain_need_memory()` (noting that the deprecated pre-4.14 `b_info`-only `libxl_domain_need_memory` cannot see `virtios`).

## Notes on Verified Checks Without Defects

- Default branch in `libxl__domain_config_setdefault()`: byte-identical to upstream in both `0003` and `1312`.
- Page-table formula in `virtio_shm_paging_memkb()`: exact tight upper bound for Xen x86 4-level HAP p2m (`ept->wl = 3` / 4-level NPT), where `lend_window_fill()` (`xen/arch/x86/mm/mem_lending.c:218`) populates 4 KiB `p2m_lent_absent` leaves across a 1 GiB-aligned window (`ceil(S / 2M)` L1 + `ceil(S / 1G)` L2 + `floor((S - 1) / 512G) + 2` L3 4 KiB tables = `515` pages = `2060` KiB for 1 GiB; IOMMU and `altp2m` are refused on borrowers by `mem_lending`).
- Existing single-`setdefault` check and mutant `m39`: both fail when expected (`pre-r3` fails 2 checks in `config-pvh-shm-own-shadow`; `m39` fails 6 named checks across `config-pvh-shm`, `config-pvh-two-shm`, and `config-pvh-shm-own-shadow`), though they miss the two-call sequence in F1/F2.
