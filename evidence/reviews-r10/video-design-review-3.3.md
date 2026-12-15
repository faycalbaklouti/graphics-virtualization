<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

# Independent Design Review (Round 3.3): Validated Hardware Video Decode (`<internal-record>`)

Verdict: PASS-WITH-FINDINGS

Version 3.3 (`DESIGN-v3.md`, SHA-256 `a3de2bd7ab5a694ddf465e505c31cddec9e3dabf13dfbbc0430bab79cea588fd`) resolves all five round-3.2 findings (`R3.2-F1` to `R3.2-F5`) with primary code evidence, passes all 18 automated document-check groups in an isolated re-run (`VERIFY PASS` five times, `MUTANTS PASS` twice, `OWNERSHIP PASS` on `73` package rows plus `5` external-lane rows, `V32 FAILS EQUAL 5 expected lines`, `1004` references with `0` bad, and `449` content checks across five lists with `0` bad), and passes `check_ownership.py` on workstream's `100` real committed files (`36` in `cros-codecs`/`cros-libva` plus `64` in `qubes-video-host` up to `allgpu/video-wp4`) and workstream's `13` committed files (`qubes-video-va-radeonsi` at `439be6c`). A 7-case live Fedora 41 `systemd-256.17-1.fc41` container test also confirms that moving the media socket to `/run/qubes-video-host/<xid>/media.sock<devid>` (`0700 root:root`, no `RuntimeDirectory=`) and binding individual socket files into `xen-vhost-frontend@.service` stops either server from deleting, replacing, or connecting to the other's socket across all start and kill orders.

No design round v3.4 is needed. Trying to refute the v3.3 delta against Xen `4.19.6` (`xen/common/grant_table.c`), the dom0 and guest Linux trees (`drivers/xen/`, `drivers/media/virtio/`, `mm/memory.c`), and the live `guest-unplug` and `video-core` trees on `<build-host>` and `<build-host>` found two major and two minor defects (`R3.3-F1` to `R3.3-F4` below). Each one sits inside files already owned by Lanes B, C, D, or `guest-unplug`, so the orchestrator can pass them directly to the active implementation lanes:
1. Sections 10.3 (`line 1205`) and 21 (`line 2708`) assume that ending a V4L2 frame buffer's Xen grants in `REQBUFS`, `close()`, or `virtio_media_remove()` always succeeds because `qubes-video-host` uses `IOCTL_GNTDEV_GRANT_COPY` and never maps guest frame pages. That assumption fails whenever a `GNTTABOP_copy` hypercall is concurrently in flight: Xen's `acquire_grant_for_copy()` (`xen/common/grant_table.c:2597-2840, 2794`) sets `GTF_reading` / `GTF_writing` on each grant entry during the copy, while Section 6.2 (`lines 541, 551`) answers `STREAMOFF` and `CLOSE` (`Test R1`) immediately on the device thread without waiting for an in-flight `28.3 MiB` (`6,912`-page) `grant_copy` on the VA thread. When the guest's `xen_grant_dma_unmap_phys()` (`drivers/xen/grant-dma-ops.c:227-235`) overtakes `gntdev_ioctl_grant_copy()` (`drivers/xen/gntdev.c:989-1007`), `gnttab_end_foreign_access_ref()` returns `0` (`drivers/xen/grant-table.c:469, 480`), `xen_grant_dma_unmap_phys()` sets `data->broken = true` and returns immediately without revoking the remaining grants (`grant-dma-ops.c:230-231, 222`), and Guest Patch 2/3 frees those still-granted CAPTURE pages back to the guest page allocator while dom0's ongoing `IOCTL_GNTDEV_GRANT_COPY` overwrites them with decoded video bytes (`R3.3-F1`, MAJOR, WP6/WP7/WP8).
2. Section 14.16's ownership tables have zero overlap between WP8 (`workstream`) and `guest-unplug`, and `guest-unplug`'s `12` kernel files in `drivers/gpu/drm/virtio/` (`1c0dbc2e0..93522e6b3`) do not touch `drivers/media/virtio/`. However, `guest-unplug` is already running on `<build-host>` and `<build-host>` and placed its patches flat at `components/guest-kernel/patches/0001-*.patch` to `0004-*.patch` with a non-recursive `for patch in /recipe/patches/*.patch` loop in `kbuild.sh`. Running `v33/scripts/check_ownership.py DESIGN-v3.md --diff guest-unplug` on `guest-unplug`'s real changed files fails (`rc = 1`, `4` unowned-file errors), and refutes Section 14.15's claim (`line 1992`) that WP8 can adapt to another patch-step form without touching `guest-unplug`'s files or violating Section 14.16 (`R3.3-F2`, MAJOR, `guest-unplug` / WP8).
3. Three `v13` locking and ioctl details in `drivers/media/virtio/` must be tightened in Guest Patches 2 and 3 to keep the new release order free of use-after-free and lock inversion: `virtio_media_remove()` in `v13` runs `cancel_work_sync(&vv->eventq_work)` (`virtio_media_driver.c:1021`) before `virtio_reset_device()` (`:1030`) and `virtio_media_device_close()` (`:653-654`) frees `session` without synchronizing against `virtio_media_process_events()` (`vv->events_lock` at `:479-571`, which uses an unrefcounted `session *` after dropping `sessions_lock` at `:205`); `virtio_media_device_mmap()` (`:795`) must drop `vv->vlock` (which inverts `vv->vlock -> mm->mmap_lock` from `virtio_media_device_ioctl` at `virtio_media_ioctls.c:1361 -> 1403`) and hold `session->queues_lock` across buffer lookup and `vm_map_pages_zero()`; and `.vidioc_create_bufs` / `.vidioc_prepare_buf` (`virtio_media_ioctls.c:882-885, 1232-1233`) must be set to `NULL` so an answered `CREATE_BUFS` cannot `vfree(queue->buffers)` without `queues_lock` or `memcpy` live `pending_dqbufs` list heads (`R3.3-F3`, MINOR, WP8).
4. In WP10 (`qubes-virtgpu-launch`), `video-stopped` must enter PID 1's mount namespace, unlink all `media.sock*` entries in `/run/qubes-video-host/<xid>`, and remove `/run/qubes-video-host/<xid>` unconditionally before checking `if reason is None: return` or reading `/run/qubes-video-decode/<xid>` (clarifying Section 8.4 `line 1012`); and Section 14.15 allows `<devid>` `0..255` in the video record whereas `xen-vhost-frontend@.service` (`Section 9.6`) binds only `media.sock0` and `media.sock1` (`R3.3-F4`, MINOR, WP9/WP10).

Reviewed artifacts:
- `<internal-record>` (v3.3, SHA-256 `a3de2bd7ab5a694ddf465e505c31cddec9e3dabf13dfbbc0430bab79cea588fd`), diffed line by line (`591` lines, `38` hunks) against `<internal-record>` (SHA-256 `e41d302e3f4c545f8c5e747f188224c47ca17d5a858098cba1e2d20a631561cd`)
- `<internal-record>` (SHA-256 `bfd4eb3dc0d30a543b35cd95cd55dbdca9cf06142a94826025a828bee7af841d`)
- `<internal-record>`
- `<internal-record>` (SHA-256 `eff5ac1bacdff6dc5b6616f6297795320870f204dab79354cbc371b9933f2d10`)
- `<build-host>:<build-workspace>,verify_design_v33.py,refs_extract_v33.py,refs_content_v33.py,roots-v33.json,v32-expected-fails.txt,run-checks-v33.sh}`

Verified read-only on `<build-host>` (`boot_id` `f5499e3c-8777-430a-b19c-e05bdad32330`: `video/v33`, `video/src/{guest-linux,virtio-media}`, `guest-unplug/{src/linux,recipe,patches}`, `video-pkg/src/qubes-video-va-radeonsi` at `439be6c`, `pkg/repo` at `61f02e5`, `pkg-core/repo` at `36f151d`, plus an isolated `--rm` `localhost/allgpu-pkg-dom0test:r9-core` Fedora 41 `systemd-256.17-1.fc41` container), on `<build-host>` (`boot_id` `b09c74d7-8e85-44e6-8f77-eae7f8c6831a`: `guest-unplug/src/{linux,gv}`, `video-core/src/{qubes-video-host,cros-codecs,cros-libva}` through `0bb2a29` on `allgpu/video-wp4`, `gpuhang/src/{units,server,qubes-core-admin}` at `300db2d`, `4a4aa50`, `1f4b0f2c`, and `sechost-sync2/src/{frontend,units}` at `da8a53b`/`0543dcf` and `ba805d9`), on `<archive-host>` (`xen/common/grant_table.c`), and in `<workstation-path>` at `0d40d34d`. Zero lane files or git refs were modified and all scratch directories and containers were removed.

---

## Summary of findings

| ID | Severity | `DESIGN-v3` (v3.3) sections & lanes | Short summary |
|---|---|---|---|
| R3.3-F1 | MAJOR | 6.2, 7.1, 7.2, 10.3 (Patches 2 & 3), 12.6 (`R1`), 21 (`R3.2-F1`); WP6, WP7, WP8 (Lanes B, C) | Xen's `acquire_grant_for_copy()` (`xen/common/grant_table.c:2794`) sets `GTF_reading` / `GTF_writing` during `GNTTABOP_copy`, while `qubes-video-host` answers `STREAMOFF` and `CLOSE` (`Test R1`) immediately on the device thread without waiting for an in-flight `IOCTL_GNTDEV_GRANT_COPY` on the VA thread; when `xen_grant_dma_unmap_phys()` hits an active copy segment, `gnttab_end_foreign_access_ref()` returns `0`, `grant-dma-ops.c:230-231` sets `data->broken = true` and aborts leaving remaining buffer grants writable, and `__free_page()` frees still-granted pages while dom0's ongoing copy overwrites them. |
| R3.3-F2 | MAJOR | 10.4, 14.8, 14.15, 14.16, 16.4, 21 (`R3.2-F2`); `guest-unplug` & WP8 (workstream) | Zero source overlap exists in Section 14.16 or `guest-linux`, except live `guest-unplug` on `<build-host>`/`<build-host>` put `0001..0004` flat in `components/guest-kernel/patches/*.patch` with a non-recursive `/recipe/patches/*.patch` loop in `kbuild.sh`; `v33/scripts/check_ownership.py --diff guest-unplug` fails (`rc = 1`, `4` lines) on `guest-unplug`'s real files, and WP8 cannot adapt without either steering `guest-unplug` to `patches/*/*.patch` or switching Section 14.16 to prefix globs. |
| R3.3-F3 | MINOR | 10.3 (Patches 2 & 3), 14.8 (WP8, workstream) | Three `v13` locking/UAF details in `drivers/media/virtio/`: `cancel_work_sync(&vv->eventq_work)` must run after `virtio_reset_device()` and `virtio_media_device_close()` must synchronize with `vv->events_lock` before `kfree(session)`; `virtio_media_device_mmap()` must drop `vv->vlock` (avoiding `mmap_lock -> vlock` inversion) and hold `session->queues_lock` across `vm_map_pages_zero()`; and `.vidioc_create_bufs` / `.vidioc_prepare_buf` must be `NULL`. |
| R3.3-F4 | MINOR | 8.4, 9.6, 11.3, 14.9–14.11, 14.15 (WP9, WP10, WP11; Lanes C, D) | `video-stopped` must clean `/run/qubes-video-host/<xid>` unconditionally before `if reason is None: return` and without requiring `/run/qubes-video-decode/<xid>` to exist; Section 14.15 allows `<devid>` `0..255` whereas `xen-vhost-frontend@.service` binds only `media.sock0` and `media.sock1`; and `FE-1` has landed at `sechost-sync2` `0543dcf341f2` for WP11. |

---

## Audit of the four requested review checks

### 1. Resolution of `R3.2-F1` to `R3.2-F5` with evidence

| Round-3.2 ID | Version 3.3 resolution | Verification (tier: code reading, document checks, container) |
|---|---|---|
| R3.2-F1 (MAJOR) | Moves all V4L2 buffer `dma_unmap_sgtable()` calls inside Patch 3's failure routine before `virtio_media_remove()` returns (noting `&pdev->dev` itself is freed at `platform.c:917-921` after `devres_release_all` at `dd.c:1362`); switches Patch 2's `mmap()` to `split_page()` + `vm_map_pages_zero()`; expands `J1` with a mapped buffer across unplug, a zero-DMA-mapped post-remove assertion, and two negative-control builds (v3.2 order under KASAN, PFN mapping under `init_on_free=1`). | Device/devres teardown sequence (`dd.c:594-598, 1357-1362`, `core.c:3994`, `kobject.c:619-628`, `platform.c:597-612, 917-921`, `v4l2-device.c:26`) and `split_page()` + `vm_map_pages_zero()` refcounting (`mm/page_alloc.c:3126-3137`, `mm/memory.c:2474-2540, 2851-2911`) hold. Remaining host `grant_copy` race and `v13` locking traps are `R3.3-F1` and `R3.3-F3`. |
| R3.2-F2 (MAJOR) | Narrows Sections 9.5 and 20 to state that `virtio_gpu_remove()` unblocks `xenwatch` on ring-space waits while leaving in-flight `RESOURCE_MAP_BLOB`, `RESOURCE_ASSIGN_UUID`, and post-unplug fence waits in `TASK_UNINTERRUPTIBLE`; assigns the fix to `guest-unplug` with a separate 5-row external-lane ownership table in Section 14.16 and a patch-step contract in Section 14.15; records `drm_gem_shmem_helper.c:174-178` post-remove unmap note for `guest-unplug` and Risk 33. | All `virtio-gpu` wait/reclaim citations (`virtgpu_drv.c:91, 122-147`, `virtgpu_kms.c:355-368`, `virtgpu_vq.c:211-224, 439-469`, `virtgpu_vram.c:48-55`, `virtgpu_prime.c:33-47`, `virtgpu_object.c:127-146`, `drm_gem_shmem_helper.c:174-178`) match `guest-linux`. Live `guest-unplug` flat `gv` patch layout mismatch is `R3.3-F2`. |
| R3.2-F3 (MAJOR) | Moves `media.sock<devid>` out of `/run/qubes-virtgpu/<xid>` into `/run/qubes-video-host/<xid>/` (`0700 root:root` inside `0700 root:root`, created by `qubes-virtgpu-launch video <xid>` in PID 1's mount namespace, removed by `video-stopped`, no `RuntimeDirectory=`); binds socket files individually in `xen-vhost-frontend@.service`; leaves `qubes-virtgpu-host@.service` and `r10-frontend` code unchanged; closes Risk 21 and fixes Risk 32's GPU-only wording. | Confirmed against upstream `systemd` `v256.17` (`exec-invoke.c:2672-2729`, `execute.c:276-289`, `namespace.c:1711-1729`) and proven end-to-end across 7 cases in a live Fedora 41 `systemd-256.17-1.fc41` container on `<build-host>` (`rc = 0`; see Check 3 below). Minor `video-stopped` cleanup-order and `<devid>` range notes are `R3.3-F4`. |
| R3.2-F4 (MINOR) | Rewrites `Probe S0` (`Section 12.5`), `Section 8.1`, `WP7` (`Section 14.7`), and `Section 20` to verify via `kcmp(pid, pid, KCMP_FILE, gntdev, fd) == 0` that all `1 + N` `/dev/xen/gntdev` descriptors share the single Gate-2-verified open file description, matching `sechost-sync2`'s `fe-getfd.c:85`. | Verified against `sync2-probes: fe-getfd.c:53-95`, `r10-frontend: src/mmio.rs:672-682`, `r9-vm-memory: src/mmap/xen.rs:800-812`, and `<internal-record>` (`81/81` probes passing with `kcmp` on `r9`'s Xen and dom0 kernel). Fully resolved. |
| R3.2-F5 (MINOR) | Commits `v13` (without `MAINTAINERS`) as `allgpu/video-v13-base` in workstream's `guest-linux` clone before `allgpu/video-wp8`; maps `recipe/manifests/core-r10-video.manifest` to `pkg-core` and hands `r10-video` manifest rows + `inputs/` patches to `pkg`'s `make-manifests.py` via the orchestrator; calls `os.chmod(..., 0o644)` before `os.replace()` in WP9 and runs `test_140` under `umask 0077`; keeps workstream crate stand-ins inside workstream's own crates. | Verified against `pkg: recipe/make-manifests.py:1-5, 204-208` (`61f02e5`), `pkg-core: recipe/manifests/core-r10.manifest:6-11` (`36f151d`), `gpuhang-core-admin: qubes/ext/virtio_gpu.py:167-173`, and `v33/scripts/check_ownership.py`. Fully resolved. |

### 2. Buffer release order and use-after-free analysis

- What now holds:
  - Running Patch 3's device-failure routine at the top of `virtio_media_remove()` before `mutex_lock(&vv->vlock)` (`virtio_media_driver.c:1027`), unmapping every session's V4L2 buffer scatter tables under `vv->sessions_lock -> session->queues_lock`, and removing a session from `vv->sessions` in `virtio_media_device_close()` only after its buffer grants have ended under `session->queues_lock` (without nesting `queues_lock -> sessions_lock`) ensures that no `dma_unmap_sgtable()` call ever runs after `virtio_media_remove()` returns to `__device_release_driver()` (`dd.c:1357-1362`) and `platform_device_unregister()` (`platform.c:917-921`).
  - Splitting higher-order page runs with `split_page(page, order)` (`mm/page_alloc.c:3126`, allocated with `GFP_KERNEL | __GFP_ZERO` and without `__GFP_COMP`) gives every 4 KiB subpage its own order-0 folio reference count (`1`), while preserving physical contiguity so multi-page runs still collapse into single `scatterlist` and `virtio_media_sg_entry` descriptors. `vm_map_pages_zero()` (`mm/memory.c:2906 -> 2851 -> 2647 -> 2529`) validates `!folio_test_anon(folio) && !page_has_type(page)` (`:2486`) and calls `folio_get(folio)` (`1 -> 2`), so `__free_page()` during `REQBUFS(0)` or `close()` leaves pages mapped in live user VMAs allocated (`2 -> 1`) until `munmap()`.
- What is refuted:
  - Inflight host `IOCTL_GNTDEV_GRANT_COPY` vs guest `dma_unmap_sgtable()` + `__free_page()` (`R3.3-F1`, MAJOR): Xen's `GNTTABOP_copy` hypercall transiently pins `GTF_reading` / `GTF_writing` on each grant entry (`xen/common/grant_table.c:2794`), and `qubes-video-host` answers `STREAMOFF` and `CLOSE` immediately on the device thread while the VA thread can be inside a `6,912`-page `gntdev_ioctl_grant_copy()` loop. When `xen_grant_dma_unmap_phys()` hits that active page, `gnttab_end_foreign_access_ref()` returns `0`, `grant-dma-ops.c:230-231` sets `data->broken = true` and returns early leaving the remaining grants writable, and `__free_page()` releases still-granted pages to the guest kernel while dom0's copy finishes writing decoded pixels into them.
  - Three `v13` locking/ioctl gaps in `drivers/media/virtio/` (`R3.3-F3`, MINOR): `eventq_work` unrefcounted `session *` UAF on `close()` + `cancel_work_sync` ordering before `virtio_reset_device()`, `mmap_lock -> vv->vlock` lock inversion and missing `queues_lock` around `vm_map_pages_zero()` in `virtio_media_device_mmap()`, and unlocked `vfree(queue->buffers)` + `list_head` `memcpy` in `virtio_media_create_bufs()`.

### 3. Runtime directories and socket isolation (live Fedora 41 `systemd-256.17-1.fc41` verification)

Executed a 7-case empirical test in an isolated Fedora 41 `systemd-256.17-1.fc41` container (`localhost/allgpu-pkg-dom0test:r9-core`, tier: container) on `<build-host>` with three template units matching Sections 8.2, 8.4, and 9.6 (`DynamicUser=yes`, `TemporaryFileSystem=/run`, `ProtectSystem=strict`, `PrivateTmp=yes`, `NoNewPrivileges=yes`, `RuntimeDirectory=qubes-virtgpu/%i` on GPU only, launcher-created `/run/qubes-video-host/%i` `0700 root:root` + `FDSTORE=1` for video, and `BindPaths=-/run/qubes-virtgpu/%i/gpu.sock0 -/run/qubes-video-host/%i/media.sock0:/run/qubes-virtgpu/%i/media.sock0 -/run/qubes-video-host/%i/media.sock1:/run/qubes-virtgpu/%i/media.sock1` on the frontend):

```text
systemd 256 (256.17-1.fc41)
--- CASE 1: Dual-device start (42) ---
700 root:root /run/qubes-video-host
700 root:root /run/qubes-video-host/42
660 root:qubes-virtgpu /run/qubes-video-host/42/media.sock1
750 qubes-virtgpu-host-42:qubes-virtgpu /run/qubes-virtgpu/42
660 qubes-virtgpu-host-42:qubes-virtgpu /run/qubes-virtgpu/42/gpu.sock0
listdir(/run/qubes-virtgpu/42) = ['gpu.sock0', 'media.sock1']
connect(/run/qubes-virtgpu/42/gpu.sock0) -> GPU-OK
connect(/run/qubes-virtgpu/42/media.sock1) -> VIDEO-OK
unlink(/run/qubes-virtgpu/42/gpu.sock0) -> errno=13 (Permission denied) PASS
unlink(/run/qubes-virtgpu/42/media.sock1) -> errno=13 (Permission denied) PASS
listdir(/run/qubes-virtgpu/42) = ['gpu.sock0']
absent(/run/qubes-video-host) -> ENOENT PASS
absent(/run/qubes-virtgpu/42/media.sock1) -> ENOENT PASS
absent(/run/qubes-virtgpu) -> ENOENT PASS
absent(/run/qubes-video-host) -> ENOENT PASS
--- CASE 2: Kill GPU server (SIGKILL) while video & fe run ---
states: gpu=failed video=active fe=active
host /run/qubes-virtgpu/42 removed: PASS
660 root:qubes-virtgpu /run/qubes-video-host/42/media.sock1
connect(/run/qubes-virtgpu/42/media.sock1) -> VIDEO-OK
--- CASE 3 & 7: Stop fe after gpu dir gone, restart 42, then kill VIDEO service while GPU & fe run ---
Case 7 check: fe ExecStopPost ran after gpu dir gone: PASS
states: gpu=active video=failed fe=active
host /run/qubes-video-host/42 cleanly removed despite fe bind mount: PASS
750 qubes-virtgpu-host-42:qubes-virtgpu /run/qubes-virtgpu/42
660 qubes-virtgpu-host-42:qubes-virtgpu /run/qubes-virtgpu/42/gpu.sock0
connect(/run/qubes-virtgpu/42/gpu.sock0) -> GPU-OK
Case 7b check: fe ExecStopPost ran after video dir gone: PASS
--- CASE 4: Start video BEFORE gpu (43) ---
connect(/run/qubes-virtgpu/43/gpu.sock0) -> GPU-OK
connect(/run/qubes-virtgpu/43/media.sock1) -> VIDEO-OK
--- CASE 5: Video-only qube (44, media.sock0, no gpu) ---
host /run/qubes-virtgpu/44 absent: PASS
listdir(/run/qubes-virtgpu/44) = ['media.sock0']
connect(/run/qubes-virtgpu/44/media.sock0) -> VIDEO-OK
--- CASE 6: Stale /run/qubes-video-host/45 refused by start & cleaned by stop hook ---
refused stale dir: PASS
stop hook cleaned stale dir: PASS
```

Every isolation property holds:
- Neither server can delete, replace, or `connect()` to the other's socket (`ENOENT` in both server namespaces; Risk 21 is closed).
- Inside `xen-vhost-frontend@<xid>`'s private `/run`, systemd creates `/run/qubes-virtgpu/<xid>` owned by `root:root` (`0755`) and bind-mounts only the existing socket files, so even a compromised frontend dynamic user gets `EACCES` on `unlink()`.
- Killing `qubes-virtgpu-host@42` removes `/run/qubes-virtgpu/42` without touching `/run/qubes-video-host/42/media.sock1`; killing `qubes-video-host@42` cleanly unlinks `media.sock1` and removes `/run/qubes-video-host/42` on the host even while `xen-vhost-frontend@42` holds its bind mount; starting video before GPU and video-only starts both succeed; and `xen-vhost-frontend@42`'s `ExecStopPost=+` runs without `226/NAMESPACE` after both host directories are gone.
- Two minor implementation details for `video-stopped` and `<devid>` bounds are recorded in `R3.3-F4`.

### 4. Ownership table and overlap check against live `guest-unplug`, `video-core`, and `video-pkg`

- Re-ran `v31/scripts/check_ownership.py DESIGN-v3.md` (`73` package rows, `OWNERSHIP PASS`) and `v33/scripts/check_ownership.py DESIGN-v3.md` (`73` package rows + `5` external-lane rows, `16` negative and `3` positive controls, `OWNERSHIP PASS`).
- Tested `--diff A` against all `100` real committed files of `video-core` on `<build-host>` (`36` in `cros-codecs`/`cros-libva` plus `64` in `qubes-video-host` from `f638f82aae4c..0bb2a29` on `allgpu/video-wp4`): `OWNERSHIP PASS`.
- Tested `--diff E` against all `13` real committed files of `video-pkg` on `<build-host>` (`qubes-video-va-radeonsi` at `439be6c`): `OWNERSHIP PASS`.
- Tested `--diff guest-unplug` against `guest-unplug`'s real changed files on `<build-host>` and `<build-host>` (`12` kernel files in `drivers/gpu/drm/virtio/` on `1c0dbc2e0..93522e6b3` plus `kbuild.sh` and `4` flat patch files in `gv` `components/guest-kernel/patches/`): zero overlap with WP8 in `guest-linux`, while the `4` flat `gv` patch paths fail `check_ownership.py` (`rc = 1`; `R3.3-F2`).

---

## Findings by severity

### R3.3-F1 [MAJOR]: Unsynchronized host `IOCTL_GNTDEV_GRANT_COPY` against guest `dma_unmap_sgtable()` + `__free_page()` on `STREAMOFF` / `CLOSE` (`Test R1`) trips `grant-dma-ops.c` `data->broken`, leaves remaining grants writable, and frees still-granted guest CAPTURE pages during active hypervisor writes

Affected sections: `DESIGN-v3.md` 6.2 (lines 541, 551), 7.1–7.2, 10.3 (Patches 2 and 3, lines 1205, 1217, 1223), 12.6 (`R1`, line 1506), 12.8 (`J1`, line 1629), 21 (`R3.2-F1`, line 2708); WP6, WP7 (workstream) and WP8 (workstream).
Code references:
- Xen `4.19.6`: `xen/common/grant_table.c:2529-2588, 2597-2840` (`acquire_grant_for_copy` calls `_set_status` at `:2794`, setting `GTF_reading` and, when `!readonly`, `GTF_writing` in `shared_entry_v1.flags` / `status_entry` until `release_grant_for_copy` at `:2570`).
- `video-core`: `crates/qvh-sys/src/gntdev.rs:68-97` (`grant_copy` issues one `IOCTL_GNTDEV_GRANT_COPY` covering all segments of a frame, up to `6,912` 4 KiB pages = `28.3 MiB` for 4K P010 CAPTURE).
- `dom0-linux` / `guest-linux`: `drivers/xen/gntdev.c:965-1016` (`gntdev_ioctl_grant_copy` loops across all `copy.count` segments in batches of 24 with `cond_resched()` at `:1004`).
- `guest-linux`: `drivers/xen/grant-table.c:462-511, 587-645` (`gnttab_end_foreign_access_ref_v1` at `:469` and `_v2` at `:480` return `0` whenever `GTF_reading | GTF_writing` is set) and `drivers/xen/grant-dma-ops.c:206-251`.

What breaks:
1. Sections 10.3 (`line 1205`) and 21 (`line 2708`) assert that *"Ending a grant always works here, because dom0 never holds a mapping of these pages"*. While `qubes-video-host` never maps frame grants, Xen's `GNTTABOP_copy` hypercall still sets `GTF_reading` / `GTF_writing` on each 4 KiB grant entry while copying that page (`xen/common/grant_table.c:2794`).
2. Under Section 6.2 (`lines 541, 551`), `qubes-video-host`'s device thread *"never waits for the VA thread, so every command is answered at once"*, and *"`STREAMOFF` and `CLOSE` on a session whose decode is in progress mark the session cancelled and return"*. When a guest process exits or is killed during active 4K decoding (`Test R1`, `line 1506`), or calls `VIDIOC_STREAMOFF` followed by `VIDIOC_REQBUFS(0)`, while `qubes-video-host`'s VA thread is inside `IOCTL_GNTDEV_GRANT_COPY` (`~3-10 ms` for `6,912` pages), the device thread replies `0` immediately and the guest kernel immediately runs `dma_unmap_sgtable()` -> `xen_grant_dma_unmap_sg()` -> `xen_grant_dma_unmap_phys()` (`grant-dma-ops.c:227-235`), followed by `__free_page()` on the buffer's pages.
3. Because clearing grant flags in `xen_grant_dma_unmap_phys()` runs roughly an order of magnitude faster per page than `gntdev_ioctl_grant_copy()`'s hypercall `memcpy`, the guest unmap sweep catches up to the page `grant + i` currently inside `acquire_grant_for_copy()..release_grant_for_copy()`:
   - `gnttab_end_foreign_access_ref(grant + i)` sees `GTF_reading | GTF_writing` and returns `0` (`grant-table.c:469, 480`, leaving `GTF_permit_access` intact in grant-table v1 because `sync_try_cmpxchg` never executes);
   - `xen_grant_dma_unmap_phys()` logs `"Grant still in use by backend domain, disabled for further use"`, sets `data->broken = true`, and returns immediately (`grant-dma-ops.c:229-231`);
   - every remaining grant `grant + i + 1 .. grant + n_pages - 1` of that SG entry and every subsequent SG entry or buffer (`grant-dma-ops.c:222`: `if (unlikely(data->broken)) return;`) stays unrevoked with `GTF_permit_access` writable by dom0, `/dev/video0` is permanently disabled (`data->broken == true`) until the qube reboots, and because `dma_unmap_sgtable()` returns `void`, Guest Patch 2/3 immediately calls `__free_page()` on all `6,912` CAPTURE pages while dom0's in-flight `gntdev_ioctl_grant_copy()` continues writing decoded YUV pixels into `grant + i + 1 ..` (guest-kernel page use-after-free / memory corruption).

Fix:
1. Host side (`WP6` / `WP7`, workstream): Chunk `qvh-bufio`'s `grant_copy` calls (for example, `64` or `128` pages = `256-512 KiB` per `IOCTL_GNTDEV_GRANT_COPY`, checking the session's atomic `cancelled` flag before each chunk) and guard ONLY the `grant_copy` syscall chunks with a lightweight `copy_lock` (`Mutex<()>`, never held across `vaBeginPicture`/`vaEndPicture` or fence `poll()`). When `STREAMOFF`, `REQBUFS`, `CLOSE`, or `RESET_DEVICE` arrives on the device thread, set `cancelled = true` and acquire-then-drop `copy_lock` before replying to the guest. Because `grant_copy` is pure RAM-to-RAM hypercall work, that barrier waits at most one chunk (`< 100 us`, even during a VCN hardware hang) and guarantees zero `GNTTABOP_copy` is in flight whenever the guest receives a `STREAMOFF`, `REQBUFS`, `CLOSE`, or `RESET_DEVICE` reply. Update `Test R1`'s expected observation accordingly (killing the guest app cancels cleanly via `CMD_CLOSE` without tripping `data->broken`, while failed `grant_copy` segment handling is tested deterministically in `M1` and on guest force-unbind / `qvm-kill`).
2. Guest side (`WP8`, workstream, Guest Patches 2 & 3): As defense-in-depth for asynchronous `XenbusStateClosed` unplug (`virtio_media_remove()` after a 5 s frontend timeout if a stopped backend were ever resumed concurrently), never pass a `struct page *` back to `__free_page()` if its Xen grant remained active after `dma_unmap_sgtable()`: inspect the buffer's `virtio_media_sg_entry` grant refs (or `gnttab_try_end_foreign_access` / `gnttab_end_foreign_access(gref, page)`, `include/xen/grant_table.h:127`, `drivers/xen/grant-table.c:637`, which takes an extra page ref and defers freeing on `deferred_list` until `GTF_reading | GTF_writing` clears) whenever `dma_map_sgtable` mapped grants on `&pdev->dev` and any grant ref was not freed.

---

### R3.3-F2 [MAJOR]: Live `guest-unplug` on `<build-host>`/`<build-host>` uses flat `components/guest-kernel/patches/*.patch` and a non-recursive `kbuild.sh` loop, failing `v33/scripts/check_ownership.py --diff guest-unplug` (`rc = 1`) and breaking WP8's subdirectory patch set

Affected sections: `DESIGN-v3.md` 10.4 (line 1230), 14.8 (line 1875), 14.15 (lines 1957, 1987–1992), 14.16 (lines 2065, 2109–2115), 16.4 (line 2354), 21 (`R3.2-F2`, line 2718); `guest-unplug` and WP8 (workstream).
Code & verification references:
- `<build-host>:<build-workspace>` (`1c0dbc2e0..93522e6b3`, 5 commits touching 12 files, all under `drivers/gpu/drm/virtio/`).
- `<build-host>:<build-workspace>` and `<build-host>:<build-workspace>`:
  ```sh
  # components/guest-kernel/kbuild.sh (+4 lines):
  for patch in /recipe/patches/*.patch; do
      (cd "$tree" && git apply "$patch")
  done
  ```
  with untracked flat files `components/guest-kernel/patches/0001-drm-virtio-Wake-up-response-waiters-when-the-virtque.patch` through `0004-drm-virtio-Fail-mmap-when-a-deferred-mapping-cannot-.patch`.
- Output of `python3 v33/scripts/check_ownership.py DESIGN-v3.md --diff guest-unplug` on `guest-unplug`'s real 17 changed files on `<build-host>`:
  ```text
  FAIL gv components/guest-kernel/patches/0001-drm-virtio-Wake-up-response-waiters-when-the-virtque.patch: not lane guest-unplug's, owned by no package or lane
  FAIL gv components/guest-kernel/patches/0002-drm-virtio-Signal-pending-fences-with-ENODEV-on-remo.patch: not lane guest-unplug's, owned by no package or lane
  FAIL gv components/guest-kernel/patches/0003-drm-virtio-Signal-the-fence-of-a-command-that-is-not.patch: not lane guest-unplug's, owned by no package or lane
  FAIL gv components/guest-kernel/patches/0004-drm-virtio-Fail-mmap-when-a-deferred-mapping-cannot-.patch: not lane guest-unplug's, owned by no package or lane
  OWNERSHIP FAIL
  ```

What breaks:
1. In `guest-linux` and in Section 14.16's two tables, WP8 and `guest-unplug` have zero file overlap. However, `guest-unplug` started before v3.3 was written and placed its `gv` patches flat in `components/guest-kernel/patches/0001..0004` with a non-recursive `/recipe/patches/*.patch` loop in `kbuild.sh` (without subdirectories, `git apply --check`, or build-inventory recording).
2. Section 14.15 (`line 1992`) states: *"If lane `guest-unplug`'s step takes another form, WP8 adapts its set to it and still changes no file of that lane (section 14.16)."* Under `guest-unplug`'s current flat `/recipe/patches/*.patch` loop, WP8 cannot adapt without breaking either the build or `check_ownership.py`: if WP8 puts its nine patches in `components/guest-kernel/patches/virtio-media/`, `guest-unplug`'s `kbuild.sh` skips all nine patches; if WP8 puts them flat in `components/guest-kernel/patches/01*-virtio-media-*.patch`, `check_ownership.py --diff C` fails because WP8 owns only `components/guest-kernel/patches/virtio-media/`.
3. Also note for the orchestrator: `guest-unplug`'s five commits (`1c0dbc2e0..93522e6b3`) resolve all `virtio-gpu` uninterruptible-wait hangs from `R3.2-F2` (`resp_wq`, pending fences, dropped-command fences, and failed deferred blob mappings), while Section 21's observation (`line 2718`) that post-removal `drm_gem_shmem_free()` calls `dma_unmap_sgtable()` on the freed parent platform device (`virtgpu_drv.c:91`, `drm_gem_shmem_helper.c:174-178`) arrived after `guest-unplug` wrote its patches and is not addressed there.

Fix:
1. Steer `guest-unplug` (before it commits `gv`) with Sections 14.15 and 14.16 so it moves `0001..0004` into `components/guest-kernel/patches/virtio-gpu/` (with `README.md`) and updates `components/guest-kernel/kbuild.sh` (and `BUILD.md` / `kbundle.sh` inventory) to apply `/recipe/patches/*/*.patch` in byte order with `git apply --check` first. (Alternatively, if `guest-unplug`'s flat layout is kept, update Section 14.16's two `gv` patch rows to disjoint prefix globs `components/guest-kernel/patches/00*-drm-virtio-*` and `components/guest-kernel/patches/01*-virtio-media-*`.)

---

### R3.3-F3 [MINOR]: Three `v13` locking and ioctl invariants in `drivers/media/virtio/` (`eventq_work` session UAF on `close()`, `mmap_lock -> vv->vlock` inversion in `mmap()`, and unlocked `VIDIOC_CREATE_BUFS`) must be enforced in Guest Patches 2 and 3

Affected sections: `DESIGN-v3.md` 10.3 (Patches 2 and 3, lines 1198–1225), 14.8 (WP8, workstream).
Code references:
- `guest-linux`: `drivers/media/virtio/virtio_media_driver.c:190-208, 385-390, 470-572, 635-657, 770-856, 1012-1055`.
- `guest-linux`: `drivers/media/virtio/virtio_media_ioctls.c:838-890, 1232-1233, 1361-1408`.

What breaks if `v13`'s surrounding code is left unchanged when implementing Patches 2 and 3:
1. `eventq_work` vs `virtio_media_device_close()` slab UAF on `struct virtio_media_session`: `virtio_media_process_events()` (`virtio_media_driver.c:479-571`) holds `vv->events_lock`, calls `virtio_media_find_session()` (`:497`, which drops `vv->sessions_lock` at `:205` and returns an unrefcounted `session *`), and dereferences `session` at `:517-554`. Meanwhile, `v13`'s `virtio_media_remove()` calls `cancel_work_sync(&vv->eventq_work)` (`:1021`) *before* `virtio_reset_device()` (`:1030`, allowing `eventq_callback` at `:385` to schedule `eventq_work` again before reset), and `virtio_media_device_close()` (`:653-654`) removes and `kfree()`s `session` without acquiring `vv->events_lock`. When a session is closed (especially after Patch 3 marks it failed so `close()` skips `virtio_media_session_close()`), an in-flight `virtio_media_process_events()` worker can dereference `session` after `kfree(session)`.
2. `mmap_lock -> vv->vlock` AB-BA lock inversion and `REQBUFS(0)` race in `virtio_media_device_mmap()`: `virtio_media_device_ioctl()` (`virtio_media_ioctls.c:1361 -> 1403`) acquires `vv->vlock` before `video_ioctl2()`'s `copy_from_user()` / `copy_to_user()` (`vv->vlock -> mm->mmap_lock`), whereas `.mmap` (`virtio_media_driver.c:770`) is entered with `mm->mmap_lock` already write-locked. Keeping `v13`'s `mutex_lock(&vv->vlock)` at `:795` inverts lock order (`mmap_lock -> vlock`), while omitting `session->queues_lock` around buffer lookup and `vm_map_pages_zero()` allows a concurrent `REQBUFS(0)` on another thread to free `buf->pages` before `vm_map_pages_zero()` calls `folio_get()`.
3. Unlocked `VIDIOC_CREATE_BUFS` in `v13` (`virtio_media_ioctls.c:838-890, 1232`): `v13` wires `.vidioc_create_bufs = virtio_media_create_bufs`, which copies `struct virtio_media_buffer` (including live `pending_dqbufs` `struct list_head` links) by `memcpy` and calls `vfree(queue->buffers)` (`:882-885`) without `session->queues_lock`, racing Patch 3's failure routine if a faulty or compromised backend answers `0` to `CREATE_BUFS`.

Fix (all inside WP8, workstream):
1. In Patch 3's failure routine, run `cancel_work_sync(&vv->eventq_work)` *after* `virtio_reset_device(virtio_dev)` has stopped `eventq_callback`, and in `virtio_media_device_close()`, hold `mutex_lock(&vv->events_lock)` around `virtio_media_session_remove(vv, session)` (after `virtio_media_session_close()` has released `vv->vlock`, matching the existing `events_lock -> vlock` and `events_lock -> sessions_lock` hierarchy at `:479 -> :521 -> :167` and `:479 -> :497 -> :196`) so no `eventq_work` callback still holds `session` when `virtio_media_session_free(session)` runs.
2. In Patch 2, have `virtio_media_device_mmap()` take only `session->queues_lock` (not `vv->vlock`, since Guest Patch 2 sends no `VIRTIO_MEDIA_CMD_MMAP`) across buffer lookup and `vm_map_pages_zero()`, and allocate buffer pages with `GFP_KERNEL | __GFP_ZERO` (without `__GFP_COMP`) before `split_page()`.
3. In Patch 2, set `.vidioc_create_bufs = NULL` and `.vidioc_prepare_buf = NULL` in `virtio_media_ioctl_ops` (`virtio_media_ioctls.c:1232-1233`), matching Section 7.3 (`"PREPARE_BUF is refused"`).

---

### R3.3-F4 [MINOR]: `video-stopped` must remove `/run/qubes-video-host/<xid>` before checking `block_reason()` or reading the video record; `<devid>` `0..255` in Section 14.15 exceeds `xen-vhost-frontend@.service`'s `media.sock0`/`media.sock1` binds

Affected sections: `DESIGN-v3.md` 8.4 (lines 1011–1012), 9.6 (line 1157), 11.3 (line 1295), 14.9–14.11 (WP9, WP10, WP11; Lanes C, D), 14.15 (line 1978).
Code references:
- `gpuhang-units-r4`: `qubes-virtgpu-launch:189-229, 370-420`.
- `gpuhang-core-admin`: `qubes/ext/virtio_gpu.py:116-139, 234-247`.
- `<internal-record>` (`allgpu/sync2-hardened-r3` at `0543dcf341f2`).

What breaks:
1. Section 8.4 (`line 1012`) writes *"The roles `video` and `video-stopped` need the video record"*, while `line 1011` and `Test U1` (`line 1615`) require `video-stopped` to clean `/run/qubes-video-host/<xid>` after every end, including a failed start without a record or a failed start refusing a leftover `/run/qubes-video-host/<xid>`. In `qubes-virtgpu-launch:405-413`, `server_stopped` checks `if reason is None: return` before calling `enter_host_namespace()` or `recorded_uuid(xid)` (and `block_reason(env)` returns `None` both on clean stops and whenever `ExecStartPre=` failed before `ExecStart=` ran, `:376-377`). If `video-stopped` either returned before cleanup when `reason is None`, required `/run/qubes-video-decode/<xid>` to exist before cleaning `/run/qubes-video-host/<xid>`, or unlinked only `media.sock<current_devid>`, then clean stops, missing-record starts, or stale directories holding a different `media.sock<old_devid>` would leave `/run/qubes-video-host/<xid>` behind and wedge subsequent starts on `<xid>`.
2. Section 14.15 (`line 1978`) allows `<devid>` from `0` to `255` in `/run/qubes-video-decode/<xid>`, whereas `xen-vhost-frontend@.service` (`Section 9.6`, `line 1157`) binds only `media.sock0` and `media.sock1`. A domain whose XenStore `virtio,device48` entry had `<devid> >= 2` would pass `WP9` and `WP10` and then fail inside `qubes-vhost-frontend` with `ENOENT`.
3. Cross-lane note for `WP11` (workstream): work item `FE-1` has already landed and passed unit, nested, and 81-probe gates in `sechost-sync2` round 3 (`0543dcf341f2` on `allgpu/sync2-hardened-r3`), so `WP11` can target `0543dcf341f2` directly.

Fix:
1. In `WP10` (`qubes-virtgpu-launch`), have `video_stopped(xid, env)` first call `enter_host_namespace()`, unlink every `media.sock*` entry in `/run/qubes-video-host/<xid>` (without following symlinks), and `os.rmdir("/run/qubes-video-host/<xid>")` (ignoring `FileNotFoundError`), and only afterwards check `reason = block_reason(env)` and read `/run/qubes-video-decode/<xid>` when `reason is not None`.
2. In `WP9` (`virtio_gpu.py`, and Section 14.15 if edited), require `<devid>` of `virtio,device48` to be `0` (without `virtio-gpu`) or `1` (with `virtio-gpu`), matching `xen-vhost-frontend@.service`'s `BindPaths=`.
