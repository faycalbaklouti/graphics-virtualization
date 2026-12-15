<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

# Independent Review (Round 4): Lane `guest-unplug` (`virtio-gpu` Device Removal While Commands Are in Flight)

Verdict: PASS-WITH-FINDINGS

Round 4 (`b2f678ed8acb` / `f9939186db6d` on `d447dae5dbb4`, tree `b7c6c0c5bd2fe170ec185d98604a06f00f61164a`, 15 patches; `gv` `8282ca67b325` and `55d07ae798ad`) resolves all four findings from `REVIEW-3.md` (`F1` to `F4`):
1. Patch `0014` (`61f119acdf1d`) gives every `virtio_gpu_fence` its own inline `dma_fence` spinlock (`dma_fence_init(..., NULL, ...)`) and drops `fence->drv`, eliminating Round 3's `MAJOR` use-after-free on `vgdev->fence_drv.lock` after `virtio_gpu_remove()` and final `drm_release()` free `vgdev`.
2. Reworked Patch `0013` (`897fc4f34194`) switches `HOST3D` host-visible blobs to fault-time mapping (`virtio_gpu_vram_fault()` inside `drm_dev_enter()`, returning `VM_FAULT_SIGBUS` after unplug), zaps the temporary PAT-reservation PTEs of `io_remap_pfn_range()` via `zap_special_vma_range()` before `virtio_gpu_vram_mmap()` returns, rejects COW (`MAP_PRIVATE`) mappings with `-EINVAL`, and wraps `virtio_gpu_vram_map()` in `drm_dev_enter()`, closing Round 3's permanent pre-`vma_link_file()` PTE leak.
3. Patch `0015` (`f9939186db6d`) expands the KUnit suite to 34 parameterized tests (`68` cases across `virgl+blob` and `virgl+blob+guest_shareable`, `67` passing and `1` skipped by design) and kills all four Round-3 surviving mutants (`R3-GM1` to `R3-GM4`) plus all 37 other registered lane mutants (`41/41`).
4. `LIVE-REQUEST.md` and `FOR-PKG-VM.md` now match `<build-host>:<build-workspace>` (`MANIFEST.sha256` `613b12552b05...`, bundle `SHA256SUMS` `6bace2f0d190...`, `vmlinuz` `157dcfbe3cd6...`) and `<build-host>:<build-workspace>`.

No `BLOCKER` or `MAJOR` defect was found in Round 4 across our line-by-line audit of `AUDIT-round4.md` and `drivers/gpu/drm/virtio/`, our multi-thread KUnit race probes, or our six live nested Xen 4.19.6 PVH KASAN + `init_on_free=1` + lockdep runs (`r10` `server` feature set first, `+blob_guest_shareable` second). Two non-blocking `MINOR` findings are recorded below: one narrow transient post-unplug `io_remap_pfn_range()` race window in `0013` (`F1`), and three surviving one-site mutants plus a `debug_locks` harness blind spot in `0015` / `kunit-sum.py` (`F2`).

| ID | Severity | Affected files / patches | Summary |
|---|---|---|---|
| `F1` | MINOR | `virtgpu_vram.c:100, 127-132` (`0013`) | `virtio_gpu_vram_mmap()` checks `if (drm_dev_is_unplugged(obj->dev))` outside `drm_dev_enter()` and then calls `io_remap_pfn_range()` + `zap_special_vma_range()` unguarded. When `drm_dev_unplug()` runs after line 100, `synchronize_srcu()` does not wait for `io_remap_pfn_range()`, temporarily installing live hardware PTEs into `mm->pgd` after `virtio_gpu_remove()` returns (`15,797` live PTEs observed on a 64 MiB blob before `zap_special_vma_range()` zaps them) and returning `0` from `mmap()` with an active x86 PAT `pfnmap_track_ctx` reservation on the removed `host_visible_region`. |
| `F2` | MINOR | `tests/virtgpu_removal_test.c` (`0015`), `r4/kunit-sum.py` | 3 of 6 new independent one-site mutants (`R4-GM1` on `0013` multi-page fault offset, `R4-GM2` on `0007` `obj_restore_lock` destroy in `deinit`, and `R4-GM4` on `0014` `dma_fence_signal_locked` in `virtio_gpu_fence_event_process`) survive `0015` (`rc=0`, `0` failed). On `R4-GM2`, `DEBUG_LOCKS_WARN_ON(lock->magic != lock)` fires in `.kunit/test.log` and sets `debug_locks = 0`, causing `virtgpu_test_init_sets_up_import_lock` to silently `kunit_skip()` while `kunit-sum.py` reports `warning=0 lockdep=0`. |

Reviewed artifacts (read-only):
- `<internal-record>,REVIEW-REQUEST.md,AUDIT-round4.md,WAITS.md,LIVE-REQUEST.md,FOR-PKG-VM.md,MUTANTS-round4.txt,REVIEW-2.md,REVIEW-3.md}` and `<internal-record>`
- `<build-host>:<build-workspace>,src/gv,r4,live}` (`linux` `b2f678ed8acb`, tree `b7c6c0c5bd2f`; `gv` `8282ca67b325` and `55d07ae798ad`)
- `<build-host>:<build-workspace>,for-pkg-vm-r4,r3}` (`f9939186db6d`, tree `b7c6c0c5bd2f`)
- `<build-host>:<build-workspace>` (read-only; `<build-host>` had 37 GB free `< 40` GB, so no jobs were started there)

All independent builds, KUnit probes, mutant runs, and nested Xen 4.19.6 PVH runs executed in isolated review directories (`<build-host>:<build-workspace>`, `hostname-sha` `4c3ce3117712`, `boot_id` `5e6384ad-944f-4e81-9cb6-f6743021a317`, `load <= 21.6 <= 48`; and `<build-host>:<build-workspace>`, `hostname-sha` `468adb138460`, `boot_id` `eabbd401-4f94-406b-8682-6afc77350be9`, `load <= 25.7 <= 96`, private Fedora 41 + r9 Xen 4.19.6 nested bed VM powered off at completion), leaving all `guest-unplug` repositories clean and untouched.

---

## Findings

### F1 [MINOR]: `virtio_gpu_vram_mmap()` runs `io_remap_pfn_range()` + `zap_special_vma_range()` outside `drm_dev_enter()`, allowing transient hardware PTEs and a persistent x86 PAT reservation on `host_visible_region` after `virtio_gpu_remove()` returns

Code sites:
- `guest-linux`: `drivers/gpu/drm/virtio/virtgpu_vram.c:99-133` (`virtio_gpu_vram_mmap`, Patch `0013`).
- `guest-linux`: `mm/memory.c:3312-3347` (`remap_pfn_range_track`), `drivers/gpu/drm/drm_drv.c:485-512` (`drm_dev_unplug`).

What breaks:
1. In Round 3, `0013` guarded `io_remap_pfn_range()` inside `drm_dev_enter(obj->dev, &idx)` / `drm_dev_exit(idx)`. In Round 4, `0013` replaced that SRCU guard with a bare unlocked check at `virtgpu_vram.c:100`:
   ```c
   if (drm_dev_is_unplugged(obj->dev))
           return -ENODEV;
   ...
   ret = io_remap_pfn_range(vma, vma->vm_start,
                            (vram->vram_node.start >> PAGE_SHIFT) + vma->vm_pgoff,
                            vm_size, vma->vm_page_prot);
   if (!ret)
           zap_special_vma_range(vma, vma->vm_start, vm_size);
   return ret;
   ```
2. Because neither `io_remap_pfn_range()` nor `zap_special_vma_range()` runs inside `drm_dev_enter()`, an `mmap(dmabuf_fd)` (or in-flight `mmap(card_fd)`) that passes line 100 just before `virtio_gpu_remove()` runs is invisible to `drm_dev_unplug()`'s `synchronize_srcu(&drm_unplug_srcu)`.
3. `virtio_gpu_remove()` can then run to completion (releasing `devm_request_mem_region()` on `host_visible_region` when `virtio-mmio` unbinds) while `virtio_gpu_vram_mmap()` executes `io_remap_pfn_range()`:
   - While `io_remap_pfn_range()` populates `current->mm->pgd` and before `zap_special_vma_range()` finishes zapping the range, live user-accessible hardware PTEs pointing to `host_visible_region` exist in `CR3` after `virtio_gpu_remove()` has returned (accessible without page-faulting by any sibling thread in `current->mm` if mapped at a known or `MAP_FIXED` virtual address).
   - `mmap()` returns `0` (creating a live VMA instead of returning `-ENODEV`), and `vma->pfnmap_track_ctx` holds an active x86 PAT `pfnmap_track()` (`memtype_reserve()`) reservation on the released `[vram_node.start, +vm_size)` physical address range until `munmap()`.
   - Once `zap_special_vma_range()` finishes, `0` PTEs remain in the VMA and any later fault hits `VM_FAULT_SIGBUS` via `virtio_gpu_vram_fault()`'s `drm_dev_enter()`, so unlike Round 3's `F2` the PTEs do not persist after `mmap()` returns.
4. Patch `0015`'s `virtgpu_test_mmap_racing_removal` missed this window because `virtgpu_test_mmap_then_remove()` runs `virtgpu_test_removal` only *after* `r->orig->mmap(obj, vma)` returns.

Evidence:
- QEMU KUnit + KASAN + `init_on_free=1` + lockdep (`<build-host>:<build-workspace>`, `bzImage` `f6e710485dc2ea29`):
  On a registered `drm_device` (`drm_dev_register()` -> real `drm_dev_unplug()` + `synchronize_srcu()`) with a 16,384-page (`64 MiB`) `HOST3D` blob at `SZ_4G`, triggering `virtgpu_test_remove(vgdev)` via a 1-line non-blocking kprobe notification when `mmap_task` enters `remap_pfn_range`:
  ```text
  # virtgpu_test_rev4_vram_mmap_io_remap_window: rev4_hw_ptes_after_remove=15797
  # virtgpu_test_rev4_vram_mmap_io_remap_window: rev4_io_remap_window: remove_during_mmap=1 ptes_live_after_remove=0 mmap_ok_after_remove=1 pat_tracked_after_remove=1 addr=7ffff3ffe000
  ```
  Walking `arg.mm->pgd` immediately after `virtgpu_test_remove(vgdev)` returns finds `15,797` present hardware PTEs mapping `SZ_4G + i * PAGE_SIZE`, followed by `mmap()` returning `0x7ffff3ffe000` with `vma->pfnmap_track_ctx != NULL`.

Smallest upstream-shaped fix:
Replace the unlocked `if (drm_dev_is_unplugged(obj->dev)) return -ENODEV;` in `virtio_gpu_vram_mmap()` with `if (!drm_dev_enter(obj->dev, &idx)) return -ENODEV;` wrapping `io_remap_pfn_range()` and `zap_special_vma_range()` through `drm_dev_exit(idx)`. `drm_dev_enter()` is an SRCU read lock, so page-table allocation/zapping inside it is legal, `drm_dev_unplug()` cannot return until `zap_special_vma_range()` has cleared every temporary PTE, and post-unplug callers fail with `-ENODEV` before touching `io_remap_pfn_range()` or PAT.

---

### F2 [MINOR]: Three of six new independent one-site mutants (`R4-GM1`, `R4-GM2`, `R4-GM4`) survive Patch `0015`'s 68-case KUnit suite, and `0015` / `kunit-sum.py` silently swallow `DEBUG_LOCKS_WARN_ON` failures

Code sites:
- `guest-linux`: `drivers/gpu/drm/virtio/tests/virtgpu_removal_test.c:280, 1612` (`0015`), `virtgpu_vram.c:49-50` (`0013`), `virtgpu_kms.c:380` (`0007`), `virtgpu_fence.c:149` (`0014`).
- Lane tooling: `<build-host>:<build-workspace>` and `r4-30-kunit.sh`.

Assessment:
We tested 6 new independent one-site mutants (`R4-GM1` to `R4-GM6`, none present in `mutants4.py`) against Round 4's unmodified 68-case KUnit suite (`f9939186db6d`, tree `b7c6c0c5bd2f`) under KASAN + `init_on_free=1` + lockdep (`<build-host>:<build-workspace>,2}.log`, each verified on its own `bzImage` SHA-256):

| Mutant | Target patch & one-site mutation | `bzImage` SHA-256 (prefix) | KUnit + KASAN + `init_on_free` + lockdep (`0015`, 68 cases) | Reason / how killed |
|---|---|---|---|---|
| `baseline-w1` / `w2` | Clean `f9939186db6d` (tree `b7c6c0c5bd2f`) | `a68c89b8d295b33a` / `14051f4389ffed13` | `67/68` pass, `1` skip (`kasan=0 warning=0 lockdep=0`) | clean baseline |
| `R4-GM1` | `0013` `virtgpu_vram.c:49-50`: drop `+ ((vmf->address - vma->vm_start) >> PAGE_SHIFT)` in `virtio_gpu_vram_fault()` | `d0e5087de82de0da` | SURVIVED (`rc=0`, `67/68` pass, `1` skip) | every `HOST3D` blob test in `0015` maps `1` page (`PAGE_SIZE`) and faults at `vmf->address == vma->vm_start`, so mapping page 0 onto non-zero fault offsets goes untested |
| `R4-GM2` | `0007` `virtgpu_kms.c:380`: add `mutex_destroy(&vgdev->obj_restore_lock)` back to `virtio_gpu_deinit()` | `acfa225c9a94f026` | SURVIVED (`rc=0`, `65/68` pass, `3` skip, `0` failed; `kunit-sum.py` reports `warning=0 lockdep=0`) | raw `.kunit/test.log` fires `DEBUG_LOCKS_WARN_ON(lock->magic != lock)` and `WARNING: kernel/locking/mutex.c:625` during `virtgpu_test_blob_mmap_ends_on_release`, turning `debug_locks = 0`; `virtgpu_test_init_sets_up_import_lock` then calls `kunit_skip("lock debugging is off already")` and `kunit.py` exits `0` while suppressing dmesg on stdout |
| `R4-GM3` | `0003`/`0004` `virtgpu_vq.c:456`: revert `!drm_dev_enter()` site in `virtio_gpu_queue_ctrl_sgs()` to `unlock_resv` + `free_vbuf` | `8a3accd8dafb9ae6` | KILLED (`rc=1`, `10` failed) | `dropped_command_signals_fence`, `dropped_command_sends_event`, `dropped_command_unlocks_objects`, `dropped_command_releases_objects`, `no_sync_after_unplug` |
| `R4-GM4` | `0014` `virtgpu_fence.c:149`: revert `dma_fence_signal(&signaled->f)` to `dma_fence_signal_locked(&signaled->f)` in `virtio_gpu_fence_event_process()` | `668660f009abdf8f` | SURVIVED (`rc=0`, `67/68` pass, `1` skip) | `0015` never calls `virtio_gpu_fence_event_process()`, which `0014` changed from `dma_fence_signal_locked()` to `dma_fence_signal()` (triggers `dma_fence_assert_held()` lockdep warning on live fence completion) |
| `R4-GM5` | `0009` `virtgpu_object.c:131`: replace `list_del_init(&bo->dma_node)` with `list_del(&bo->dma_node)` in `virtio_gpu_object_dma_next()` | `c3ea615cf2a2932f` | KILLED (`rc=1`, `5` failed, `10` oops) | `removal_unmaps_objects`, `transfer_after_removal`, `removal_unmaps_imports` |
| `R4-GM6` | `0009` `virtgpu_object.c:101-102`: delete `if (list_empty(...)) wake_up_var_locked(...)` in `virtio_gpu_object_dma_del()` | `69139f882f2db511` | KILLED (`rc=1`, `7` crashed / QEMU timeout) | `removal_waits_for_freed_object` hangs in `wait_var_event_spinlock()` |

Verbatim raw `.kunit/test.log` excerpt from `R4-GM2` (`<build-host>:<build-workspace>`):
```text
        # Subtest: virtgpu_test_blob_mmap_ends_on_release
------------[ cut here ]------------
DEBUG_LOCKS_WARN_ON(lock->magic != lock)
WARNING: kernel/locking/mutex.c:625 at __mutex_lock+0xa93/0x2370, CPU#0: kunit_try_catch/66
```

Smallest fix:
1. Assert `KUNIT_EXPECT_TRUE_MSG(test, debug_locks, "lock debugging turned off during test");` in `virtgpu_removal_test_exit()` (when `IS_ENABLED(CONFIG_DEBUG_MUTEXES)` or `IS_ENABLED(CONFIG_PROVE_LOCKING)` and `debug_locks` was true at init), and point `kunit-sum.py` at `$bdir/test.log` in addition to `kunit.py` stdout (kills `R4-GM2`).
2. Fault page `2` of a 4-page `HOST3D` blob first in `virtgpu_test_fault_keeps_memory_type` (or a dedicated test) and assert `fa2.pfn == fa0.pfn + 2` via `follow_pfnmap_start()` (as verified in `virtgpu_test_rev4_concurrent_races`, killing `R4-GM1`).
3. Export `virtio_gpu_fence_event_process` with `EXPORT_SYMBOL_IF_KUNIT` and signal one emitted fence via `virtio_gpu_fence_event_process()` before removal in `virtgpu_test_fence_outlives_device` (as verified in `virtgpu_test_rev4_f1_all_fence_containers`, killing `R4-GM4`).

---

## Notes (Outside Device Removal)

1. `virtio_gpu_vram_map_dma_buf()` on unmapped deferred `HOST3D` blobs (`drivers/gpu/drm/virtio/virtgpu_vram.c:139-184`): On a live device, if a mappable `VIRTGPU_BLOB_MEM_HOST3D` blob was created with `DRM_VIRTGPU_BLOB_FLAG_HINT_DEFER_MAPPING` (or `vram->map_state != STATE_OK`), `virtio_gpu_vram_map_dma_buf()` neither calls `virtio_gpu_vram_map_deferred(vram)` nor checks `vram->map_state == STATE_OK` before passing `vram->vram_node.start` (`0`) and `vram->vram_node.size` (`0`) to `dma_map_resource()`. Pre-existing upstream bug outside device removal.
2. Pre-existing non-removal items documented in `WAITS.md`:
   - `131ac20c7808` (`virtgpu_dma_buf_init_obj()`): dereferences `vgdev->prime_import_file_priv->driver_priv` (`NULL` when `!has_virgl_3d && has_resource_blob`).
   - `81f58b8b` (`virtio_gpu_cmd_unref_cb()` -> `virtgpu_dma_buf_unmap()` -> `virtio_gpu_detach_object_fenced()`): on a live `+blob_guest_shareable` server that answers `RESOURCE_UNREF`, `ctrlq.dequeue_work` waits uninterruptibly for a `RESOURCE_DETACH_BACKING` fence that only `ctrlq.dequeue_work` can signal (unblocked on removal by `0007`'s `virtio_gpu_fence_cancel_all()`).
   - Non-unmapping foreign exporters (`videobuf2`): release Xen grant DMA mappings in `dma_buf_detach()` rather than `unmap_dma_buf()`; general lifetime fix belongs to `drivers/xen/grant-dma-ops.c`.
3. `checkpatch.pl` note on `0015`: `0015` has `0` errors and one minor deprecation warning on `idr_init_base(&file->object_idr, 1)` in `virtgpu_test_transfer_after_removal` (matching `drm_gem_open()`'s internal `object_idr` initialization). Also, in `LIVE-REQUEST.md` / `gu-live-qube.sh`, `gu-probe fence` checks `out_fence_fd` while `card_fd` is still open; adding `fencekeep` (post-`close(card_fd)` `SYNC_IOC_FILE_INFO` + `close(out_fence_fd)`) to `gu-live-qube.sh` is optional extra bare-metal coverage once `r10` runs on `<amd-host>`.

---

## Checked and holds

1. Verification of `AUDIT-round4.md` against all 18 files in `drivers/gpu/drm/virtio/` and Linux 7.4 core lifetimes:
   - `virtio_gpu_fence` (`0002`, `0003`, `0014`, `virtgpu_fence.c`, `dma-fence.c`):
     - `dma_fence_init(&fence->f, &virtio_gpu_fence_ops, NULL, fence_context, 0, 0)` sets `DMA_FENCE_FLAG_INLINE_LOCK_BIT` and initializes `fence->f.inline_lock` inside the `kzalloc`'d `struct virtio_gpu_fence` (where `f` is at offset `0`, freed via `kfree_rcu(&fence->f, rcu)`). `fence->drv` is removed.
     - Every fence that can escape to user space (`VIRTGPU_EXECBUF_FENCE_FD_OUT`, `out_syncobjs` binary or timeline `dma_fence_chain`, `DMA_BUF_IOCTL_EXPORT_SYNC_FILE` on `bo->resv`, `SYNC_IOC_MERGE` `dma_fence_array`) is either emitted inside `virtio_gpu_queue_ctrl_sgs()`'s `drm_dev_enter()` critical section (which `drm_dev_unplug()` drains via `synchronize_srcu()` before `virtio_gpu_fence_cancel_all()` signals all remaining `drv->fences` with `-ENODEV`) or dropped by `drop_vbuf()` (which immediately signals `-ENODEV` via `virtio_gpu_fence_cancel()`). Because `virtio_gpu_fence_ops` defines neither `.release` nor `.wait`, `dma_fence_signal_timestamp_locked()` sets `fence->f.ops = NULL`, detaching the fence from both `vgdev` and `virtio-gpu.ko`.
   - `VIRTGPU_EVENT_FENCE_SIGNALED` (`virtgpu_submit.c`, `virtgpu_fence.c`, `drm_file.c`):
     - If `card_fd` remains open across removal, `0002` and `0003` deliver `fence->e` via `drm_send_event()`, waking `drm_poll()` / `drm_read()`. If `card_fd` closed before removal, `drm_events_release()` (`drm_file.c:199`) unlinks `e` from `pending_event_list` and sets `e->file_priv = NULL` under `dev->event_lock`, so `drm_send_event()` during removal frees `e` cleanly without UAF.
   - Exported `dma-buf`s and attachments (`0001`, `0012`, `0013`, `virtgpu_prime.c`, `virtgpu_vram.c`):
     - `virtgpu_gem_prime_export()` holds `drm_dev_get(dev)`, `drm_gem_object_get(obj)`, and module owner ref, and sets `buf->file->f_mapping = dev->anon_inode->i_mapping` (`0012`).
     - `.map_dma_buf` (`virtgpu_gem_map_dma_buf`) guards `HOST3D` `vram` mapping with `drm_dev_enter()` (`0013`), returning `ERR_PTR(-ENODEV)` once unplugged, while `shmem` exports allocate a fresh `sg_table` from `shmem->pages` and DMA-map onto the importer's `attach->dev` (`drm_gem_map_dma_buf`), touching neither `bo->base.sgt` nor `virtio-gpu`'s removed transport.
     - `.get_uuid` (`virtgpu_virtio_get_uuid`) wakes on `vgdev->vqs_released` and returns `-ENODEV` (`0001`). `.release` (`drm_gem_dmabuf_release`) drops `obj` before `drm_dev_put(dev)`, guaranteeing `vgdev` and `vgdev->obj_restore_lock` outlive `virtio_gpu_free_object()`.
   - `mmap` of `card_fd` and `dma-buf` fds (`0001`, `0005`, `0012`, `0013`, `virtgpu_vram.c`, `drm_gem_shmem_helper.c`):
     - `shmem` VMAs (`RESOURCE_CREATE` and `VIRTGPU_BLOB_MEM_GUEST`) hold `vma->vm_file` and `drm_gem_object_get(obj)`. `__drm_gem_shmem_free_sgt_locked()` in `virtio_gpu_object_unmap_all()` frees only `shmem->sgt` without dropping `shmem->pages` or `pages_use_count`, so `drm_gem_shmem_fault()` safely re-faults guest RAM pages after `drm_dev_unplug()` zaps PTEs.
     - `HOST3D` VMAs reject COW mappings (`vma_is_cow_mapping(vma)` -> `-EINVAL`), fault inside `drm_dev_enter()` (`virtio_gpu_vram_fault()` -> `VM_FAULT_SIGBUS` once unplugged), zap all pre-existing PTEs in `drm_dev_unplug()`, and guard `virtio_gpu_vram_map()` with `drm_dev_enter()` (subject only to `F1`'s narrow transient window in `virtio_gpu_vram_mmap()`).
   - Object DMA mappings, foreign PRIME imports, VQs, works, and debugfs/sysfs (`0006`..`0011`):
     - `virtio_gpu_object_create()`, `virtgpu_dma_buf_import_sgt()`, `virtio_gpu_sync_for_device()`, `virtio_gpu_queue_ctrl_sgs()`, `virtio_gpu_queue_cursor()`, and `virtio_gpu_notify()` all enter `drm_dev_enter()` (`0006`, `0009`); `vgdev->use_dma_api` is cached at init (`0008`); `!has_blob_guest_shareable` devices reject foreign PRIME imports with `-ENODEV` before attaching (`0011`); `virtio_gpu_deinit()` resets the virtio device, cancels all fences, disables `config_changed_work`, `ctrlq.dequeue_work`, and `cursorq.dequeue_work` with `disable_work_sync()`, flushes `obj_free_work`, reclaims unused vbufs, unmaps all `obj_dma_list` entries (waiting via `wait_var_event_spinlock` for concurrently freeing objects), and deletes virtqueues (`0007`, `0009`); `debugfs` and `sysfs` readers are drained by `drm_dev_unregister()` and `device_del()`.

2. Independent KUnit race and reproduction runs (`<build-host>:<build-workspace>`, QEMU + KASAN + `init_on_free=1` + `PROVE_LOCKING` + `DEBUG_ATOMIC_SLEEP`, `load <= 21.6 <= 48`):
   - Reproducing `REVIEW-3` `F1` against Round 3 vs Round 4 (`virtgpu_test_rev4_f1_all_fence_containers`):
     - Round 3 fence locking (`R4-F1r` control, `bzImage` `4749924298b49551`): FAIL in both `virgl+blob` and `virgl+blob+guest_shareable` (`BUG: KASAN: use-after-free in _raw_spin_lock_irqsave+0x37/0x60` after `virtgpu_test_remove()`, `virtio_gpu_release()`, and `drmm_kfree()`).
     - Round 4 (`0014`, `bzImage` `cfa69d0456434bd7`): PASS (`2/2`, `kasan=0 warning=0 lockdep=0 oops=0`) across direct polled `sync_file` (`virtio_gpu_fence_event_process` + `SYNC_IOC_FILE_INFO` + `fput`), `dma_fence_array` (`SYNC_IOC_FILE_INFO` status `-ENODEV` + `fput`), and `dma_fence_chain` (`dma_fence_wait` + `SYNC_IOC_FILE_INFO` + `fput`) after `drmm_kfree(drm, gone)`.
   - Multi-thread KUnit race storm (`virtgpu_test_rev4_concurrent_races`, `bzImage` `eff88453645635b7`):
     - Verified non-zero page-2 fault offset (`fa2.pfn == fa0.pfn + 2`, matching WC `pgprot`) on a 4-page `HOST3D` blob, then raced 5 concurrent kthreads (page faults on `HOST3D` and `shmem` VMAs, `mmap` with `MAP_SHARED` and `MAP_SHARED | MAP_POPULATE` + `vm_munmap`, fence alloc/detach/poll/wait/close, `dma_buf_attach` + `dma_buf_map_sgt_unlocked` + `unmap` + `detach`, and shmem create/export/close) directly against registered `drm_dev_unplug()` removal:
     - `virgl+blob` (`r10`, run first): PASS (`fault=559, mmap=22, fence=244, dmabuf=194, close=36600`, `0` post-removal `HOST3D` PTEs, `obj_dma_list` empty, `exporter->maps == exporter->unmaps == 0`, `kasan=0 warning=0 lockdep=0 oops=0`).
     - `virgl+blob+guest_shareable` (run second): PASS (`fault=133, mmap=12, fence=119, dmabuf=150, close=17701`, foreign import mapped `1` and unmapped `1` during removal, `0` post-removal `HOST3D` PTEs, `obj_dma_list` empty, `kasan=0 warning=0 lockdep=0 oops=0`).

3. Independent nested Xen 4.19.6 PVH KASAN + `init_on_free=1` + lockdep live runs (`<build-host>:<build-workspace>`, `virtio-gpu-r4.ko` `05c1abc032815e54...`, `rev4_dmabuf_peer.ko` `3d4686d7154f7256...`, `rev4-probe` `7ebd9a320e7db3c6...`, `r10` `server` feature set run FIRST, `shareable` run SECOND, `load <= 25.7 <= 96`):

| Run ID (chronological) | Config (`features:`) | Mode & kill | Outcome | Key observables |
|---|---|---|---|---|
| `rev4-r10-f1-r4` | `server` (`-blob_guest_shareable`, real r10) | `f1_repro`, `armed` (`SIGKILL`) | PASS | 5 fence fds (`2x FENCE_FD_OUT`, `DMA_BUF_IOCTL_EXPORT_SYNC_FILE`, `SYNC_IOC_MERGE` array, timeline `point=7` `dma_fence_chain`) + persistent `syncobj` fd queried/polled/closed after `close(dbuf_fd)` and `close(renderD128)` freed `vgdev` (`statuses=[-19,-19,-19,-19,1]`); `kasan=0`, `virtio_gpu_warnings=0`, `lockdep_active=1`, `grant_ops=42` (`34/34` refs), `ops_after_release=0`, `refs_at_release=0`, `refs_at_end=0` |
| `rev4-r10-races-freeze` | `server` (`-blob_guest_shareable`, real r10) | `race_all`, `freeze` (`SIGSTOP` 3 s + `SIGKILL`) | PASS | 8 racing pthreads (`fault=46236, mmap=496, fence=471, dmabuf=548, close=500, fs=4890`, `MAP_POPULATE` `HOST3D` waiters `bm_err=(19,19)`, `prime=(ok=0,enodev=548)`, kernel `rev4_dmabuf_peer` `shm_ok=548, h3d_err=548`, `post_ok=1`, post-free fences clean); `kasan=0`, `virtio_gpu_warnings=0`, `bug=0`, `lockdep_active=1`, `grant_ops=90` (`57/57` refs), `ops_after_release=0`, `refs_at_release=0`, `cmd_map_after_release=0` |
| `rev4-r10-races-armed` | `server` (`-blob_guest_shareable`, real r10) | `race_all`, `armed` (`SIGKILL`) | PASS | `fault=35152, mmap=373, fence=714, dmabuf=371, close=411, fs=4490`, `bm_err=(19,19)`, `prime=(ok=0,enodev=371)`, `peer=(shm_ok=371,h3d_ok=0,h3d_err=371)`, `post_ok=1`; `kasan=0`, `virtio_gpu_warnings=0`, `bug=0`, `lockdep_active=1`, `grant_ops=2058` (`1041/1041` refs), `ops_after_release=0`, `refs_at_release=0`, `refs_at_end=0`, `cmd_map_after_release=0` |
| `rev4-shareable-f1-r4` | `shareable` (`+blob_guest_shareable`) | `f1_repro`, `armed` (`SIGKILL`) | PASS | All 5 post-`drm_dev_release` fence containers + persistent `syncobj` fd clean (`statuses=[-19,-19,-19,-19,1]`); `kasan=0`, `virtio_gpu_warnings=0`, `bug=0`, `lockdep_active=1`, `grant_ops=42` (`34/34` refs), `ops_after_release=0`, `refs_at_release=0`, `refs_at_end=0` |
| `rev4-shareable-races-armed` | `shareable` (`+blob_guest_shareable`) | `race_all`, `armed` (`SIGKILL`) | PASS | `pre_imp_err=0` (64-page `udmabuf` imported), `fault=1398, mmap=1282, fence=1271, dmabuf=1444, close=1384, fs=15770`, `prime=(ok=45,enodev=1399)`, `peer=(shm_ok=1444,h3d_ok=45,h3d_err=1399)`, `post_ok=1`; `kasan=0`, `virtio_gpu_warnings=0`, `bug=0`, `lockdep_active=1`, `grant_ops=6470` (`3922/3922` refs), `ops_after_release=0`, `refs_at_release=0`, `refs_at_end=0`, `cmd_map_after_release=0` |
| `rev4-shareable-races-freeze` | `shareable` (`+blob_guest_shareable`) | `race_all`, `freeze` (`SIGSTOP` 3 s + `SIGKILL`) | PASS | `pre_imp_err=0`, `fault=27836, mmap=1629, fence=174, dmabuf=1641, close=1644, fs=16430`, `bm_err=(19,19)`, `peer=(shm_ok=1641,h3d_err=1641)`, `post_ok=1`; `kasan=0`, `virtio_gpu_warnings=0`, `lockdep_active=1`, `grant_ops=106` (`126/126` refs), `ops_after_release=0`, `refs_at_release=0`, `refs_at_end=0`, `cmd_map_after_release=0` (note: an initial `rev4-r10-f1-r3control` booking hit the known 3-boot `multi_cpu_stop` early-boot stall before module load; `rev4-r10-f1-r4` and `rev4-shareable-races-freeze` logged nested-virt `ksoftirqd/1` soft-lockup watchdogs during CPU saturation with `0` driver warnings) |

4. Answers to all four reviewer questions in `REVIEW-REQUEST.md`:
   - Question 1 (mm API for reserving a VMA's PAT memory type without mapping PTEs in `0013`): Checked `mm/memory.c` (`remap_pfn_range_track`, `vmf_insert_pfn_prot`) and `arch/x86/mm/pat/memtype.c` (`pfnmap_track`, `pfnmap_setup_cachemode`, `arch_io_reserve_memtype_wc`). In Linux 7.4, `vmf_insert_pfn()` calls `pfnmap_setup_cachemode_pfn()`, which overwrites `pgprot`'s cache mode with `lookup_memtype(paddr)` (`UC-` on unreserved non-RAM); `pfnmap_track()` / `pfnmap_track_ctx_alloc()` are not `EXPORT_SYMBOL`, and `arch_io_reserve_memtype_wc()` only reserves `WC` (whereas `virtio-gpu` blobs inside `host_visible_region` can request `VIRTIO_GPU_MAP_CACHE_CACHED` = `WB`, `WC`, or `UNCACHED`). Keeping `io_remap_pfn_range()` + `zap_special_vma_range()` in `virtio_gpu_vram_mmap()` is therefore the cleanest upstream-compatible way to attach `vma->pfnmap_track_ctx` across VMA splits without modifying core `mm/`, provided it is wrapped inside `drm_dev_enter()` / `drm_dev_exit()` (`F1`).
   - Question 2 (mapping the whole VMA on first fault in `virtio_gpu_vram_fault()`): Sound and idiomatic (matches `ttm_bo_vm_dummy_page()` and `vfio-pci`'s prefault intent). Concurrent faults on the same VMA are safe because `insert_pfn()` (`mm/memory.c:2928`) checks `!pte_none(entry)` under the page-table spinlock (`ptl`) and returns `VM_FAULT_NOPAGE`. Add a multi-page non-zero fault-offset test in `0015` (`F2` / `R4-GM1`).
   - Question 3 (signaling fences under `drv->lock` vs after dropping `drv->lock` in `0014`): Signaling with `dma_fence_signal()` while holding `drv->lock` establishes a strict one-way lock hierarchy (`drv->lock -> fence->inline_lock -> waitqueue/event_lock`), which passed all KUnit and nested Xen `PROVE_LOCKING` tests across `sync_file`, `dma_fence_array`, and `dma_fence_chain` with `0` lockdep splats. Moving matched entries onto a local stack `struct list_head` under `drv->lock` and calling `dma_fence_signal()` + `drm_send_event()` + `dma_fence_put()` after `spin_unlock_irqrestore(&drv->lock, irq_flags)` (as `vc4` does) is slightly nicer for IRQ-off hold time on `drv->lock` when arbitrary importer callbacks are attached, though not required for correctness here.
   - Question 4 (the audit's two unfixed limits): Acceptable and accurately stated. Static importers holding a pre-removal `dma_map_resource()` on `HOST3D` cannot be revoked under the non-dynamic `dma-buf` contract and cannot occur on Xen PVH guests (`xen_grant_dma_ops` has no `.map_resource`), and non-unmapping foreign exporters (`videobuf2`) require `VIRTIO_GPU_F_BLOB_GUEST_SHAREABLE` (absent on `r9`/`r10`'s server) and belong in `drivers/xen/grant-dma-ops.c`.

5. Patch parity, `checkpatch.pl`, `W=1`, packaging manifests, ownership, and privacy:
   - Verified all four copies of the 15-patch series (`<internal-record>`, `<build-host>:G/r4/patches15/`, `<build-host>:G/for-pkg-vm-r4/patches/virtio-gpu/`, and `<build-host>:L/src/gv/components/guest-kernel/patches/virtio-gpu/`) have identical concatenated SHA-256 `0011aeb42a41fc7bdb338e452336e527fbe6126ee5f221f744e7535a8263fa08` and match tree `b7c6c0c5bd2fe170ec185d98604a06f00f61164a` on `<build-host>` (`b2f678ed8acb`) and `<build-host>` (`f9939186db6d`).
   - Verified `checkpatch.pl --no-signoff` across `0001`..`0015` (`0` errors), `W=1` module builds (`0` diagnostics across `0013`, `0014`, `0015` and our fresh rebuild `05c1abc03281...`), `<build-host>:G/for-pkg-vm-r4/MANIFEST.sha256` (`26/26 OK`, `613b12552b05...`; `bundle/...SHA256SUMS` `6bace2f0d190...`; `vmlinuz` `157dcfbe3cd6...`), `<build-host>:L/live/*` SHA-256 parity with `LIVE-REQUEST.md` (`6/6` exact), and `<build-host>:L4/r4/ownership/check-r4.out` (`OWNERSHIP PASS`).
   - Scanned `<internal-record>` (including `REVIEW-4.md`) for IP addresses, `ip-172-*` hostnames, cloud provider instance/account IDs, provider server names, and credentials: `0` hits.
