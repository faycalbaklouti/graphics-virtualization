# Independent Cross-Family Adversarial Security Review - Track 4 (Round 4)

- Reviewer: `gemini-neon` (strictly read-only audit; no source files, units, patches, or commits modified)
- Date: 2026-12-19
- Target: `/srv/qubes-lab/runs/r11/track4-gpuhang-zero-framing/` on `<lab-host>`
- Audited artifacts:
  - Kernel branch `gpuhang-r4` (`fd3ea65bcd29ff39bd73f44ce78badfebf03221b`, tag `gpuhang-r4-final`, tree `6052bd4dc5adaaffc01c7d0e5dd109f221e30836`) on `lab-base` (`97f58d61e`), delta `gpuhang-r3-final..gpuhang-r4-final` (6 files, +98/-47), and `patches/kernel/0122`..`0128` (all `SHA256SUMS` verified `OK`)
  - `patches/units-r3-to-r4/qubes-virtgpu-launch.diff` (+57/-43), `patches/units-r3-to-r4/qubes-virtgpu-notify.diff` (+22/-9), `units/*`, `patches/units/*` (all `SHA256SUMS` verified `OK`)
  - `tests/` (108/108 tests, 102/102 body-assertion mutants, 13/13 contract checks, `tests/nofork/`, `tests/baseline.py`), KUnit `drm_task_id` (4/4), and `logs/r4/*`

## Verdict: `ACCEPT`

All 5 findings from Round 3 (`R3-01` through `R3-05`) are cleanly closed with zero new BLOCKER, HIGH, MEDIUM, or LOW defects or regressions. Both flagged design choices are sound and fail closed on the safe side, and every automated verification gate (clean Linux 7.3.7 kernel build, `W=1`, KUnit, 108 unit/framing/notifier tests, pinned r10-rc5 baseline, 102 body-assertion mutants, 13 header contracts, `qubes-virtgpu-nofork`, systemd/desktop validation, modprobe check, commit-msg `style-check`, checksums, and leak scan) passed cleanly. Track 4 is ready to proceed to bare-metal GPU fault injection (and GPT 6.3 Astra's review of Round 4).

---

## Round 3 Findings Closure Status (`R3-01` to `R3-05`)

| Round 3 ID | Original Severity | Round 4 Closure Status | Independent Verification |
|---|---|---|---|
| `R3-02` | HIGH | CLOSED | Patch `0128` (`xe_devcoredump.c`, `xe_devcoredump_types.h`) moves `work` out of `struct xe_devcoredump_snapshot` into `struct xe_devcoredump`, initializes it once in `xe_devcoredump_init()` (`line 447`), and splits teardown into `__xe_devcoredump_free()` (always under `coredump->lock`). When `dev_coredumpm_timeout()` fails and calls `xe_devcoredump_free()` synchronously on `current_work() == &coredump->work` (including twice on `device_add()` failure via `put_device` -> `devcd_dev_release` + `free:` fallthrough in `drivers/base/devcoredump.c:436-445`), it only sets `coredump->reg_failed = true` and leaves `captured = true`. Right after `dev_coredumpm_timeout()` returns on the same thread, `if (coredump->reg_failed)` calls `__xe_devcoredump_free(coredump)` once (clearing `snapshot`, `reg_failed = false`, `captured = false` under `coredump->lock`) and returns without touching `coredump` again. If a concurrent hang re-queues `&coredump->work` immediately after `mutex_unlock()`, Linux workqueues serialize the re-queued run after the current worker returns, with no `INIT_WORK`/`memset` on the live `work_struct`, no double-free, and no UAF. |
| `R3-01` | MEDIUM | CLOSED | Patch `0123` (`amdgpu_fence.c:422-432`, `amdgpu_dev_coredump.c:603-605`) adds `amdgpu_fence_ring_alone_since(ring, seq, start)`, reading `last_seq = atomic_read(&drv->last_seq)`, issuing `smp_rmb()` (pairing with `atomic_cmpxchg(&drv->last_seq, ...)` in `amdgpu_fence_process()`), and requiring all three: `READ_ONCE(drv->sync_seq) == seq` (no later fence), `(s32)(last_seq - (seq - 1)) >= 0` (wrap-safe check that every earlier fence is processed), and `ktime_before(atomic64_read(&drv->last_signaled), start)` (no fence processed at or after `job->start`). On rings without `emit_pipeline_sync` (`VCN`, `JPEG`, `UVD`, `VCE`), any earlier concurrent job that overlapped `job->start` now marks `ring->idx` in `active_rings` and fails closed. |
| `R3-03` | MEDIUM | CLOSED | `units/qubes-virtgpu-launch:1504-1565, 2130-2190`: `send_request(request, now, keep)` sets `request["state"] = "unknown"` and persists it via `keep()` (under `runs_locked()`) *before* calling `set_feature()`. If that pre-send `keep()` raises `OSError`, `send_request()` raises before calling `set_feature()`, leaving `"unsent"` on disk (`test_q13`, mutant `presend-failure-sends`). Only `QubesdUnreachable` (connect failed before any byte left) restores `"unsent"` (`test_q01`, mutant `unreachable-kept-unknown`). A crash/kill after `set_feature()` (`test_q11`, mutant `presend-not-kept`) or post-send `keep()` failure (`test_q12`, mutant `written-after-send-lost`) leaves `"unknown"` on disk, so retries only read back via `get_feature()` and never re-apply a block after the user cleared it. |
| `R3-04` | LOW | CLOSED | Patch `0123` (`amdgpu_ring.h:117-126`, `amdgpu_fence.c:222, 409`, `amdgpu_vm.c:2855`) extracts monotonic-max `amdgpu_ktime_advance(atomic64_t *time)` using `atomic64_try_cmpxchg()` and uses it for both `drv->last_signaled` and `adev->vm_manager.compute_vm_ended` (retaining `smp_mb__before_atomic()` before `atomic_dec(&compute_vms)`), and changes `amdgpu_fence_ring_active_since()` to `!ktime_before(..., start)` (`>=`), aligning the boundary with `amdgpu_fence_ring_alone_since()` (`<`) and the observer's `last ended >= started`. |
| `R3-05` | LOW | CLOSED | `units/qubes-virtgpu-notify:541-583` adds `lookups(new_app, errors)` so every `current()` (retry threads) and `listing()` (catch-up timer threads) call constructs a fresh `qubesadmin.Qubes()`, while `events_app` stays dedicated to the asyncio event loop thread. Verified in `tests/vendor/qubesadmin/app.py:921-975` that `QubesLocal` opens/closes a fresh Unix socket per `qubesd_call` and retains no persistent descriptor per instance, so per-lookup instances leak no FDs. Verified by `test_u16` and mutant `shared-app`. |

---

## Explicit Evaluation of the Two Flagged Design Choices

### Design Choice (a): Dropping `failed` state and reading back a refused `Set` without resending (`R3-03`)

**Assessment: Sound and the right call for Qubes OS.**

- In Qubes OS `qubesd` (`admin.vm.feature.Set`), mutating `vm.features[feature]` synchronously dispatches `domain-feature-set:<feature>` handlers (including `qubes/ext/virtio_gpu.py`, which stops the GPU systemd units). If a handler throws an exception *after* the feature has been written, `qubesd` returns a `2\0` exception (`QubesdRefusal`) even though `gpu-blocked` was already applied.
- Re-sending `set_feature()` on a non-`QubesVMNotFoundError` refusal would therefore risk re-applying a block after the user cleared it. Leaving `state = "unknown"` after a refused `Set` and reading back with `get_feature()` cleanly handles all three subcases:
  1. **Post-set handler error (`test_q14`, mutant `refusal-resent`)**: the readback finds the feature set and completes as `"done"` with no spurious alarm and no second `Set`.
  2. **Pre-set refusal (`test_q07`, mutant `refusal-never-final`)**: if `Set` truly did not apply, the readback sees `None`/old value (or reaches `RETRY_LIMIT` on repeated `Get` refusals), transitions to `"unconfirmed"`, and raises the `"undelivered"` alarm so the failure is never silent.
  3. **Destroyed qube (`QubesVMNotFoundError`, `test_q02`)**: immediately transitions to `"gone"` and stops.
- Dropping the unused `"failed"` state simplifies the state machine (`OPEN_REQUESTS = ("unsent", "unknown")`, finals `("done", "gone", "unconfirmed")`) without losing any alerting guarantee, because every unconfirmed `"gpu-blocked"` raises `"undelivered"`.

### Design Choice (b): `amdgpu_fence_ring_alone_since()` failing closed on video jobs that required an `amdgpu_vm_flush()` (`R3-01`)

**Assessment: Security-sound (strictly fail-closed, zero framing risk); coverage trade-off is acceptable.**

- On rings without `emit_pipeline_sync` (`VCN`, `JPEG`, `UVD`, `VCE`), `amdgpu_ib_schedule()` calls `amdgpu_vm_flush()` (`amdgpu_ib.c:225`) after `job->start` was stamped in `amdgpu_job_run()` (`amdgpu_job.c:447`). When `amdgpu_vm_flush()` emits `job->hw_vm_fence` (`seq - 1`, `amdgpu_vm.c:888`) and hardware signals it before the video IB hangs, `amdgpu_fence_process()` advances `last_signaled >= job->start`, causing `amdgpu_fence_ring_alone_since()` to return `false` and mark the video ring active -> blocks nobody.
- **Security verdict**: Completely sound. It never blames an innocent qube under earlier-job or later-job overlap, and handles 32-bit sequence wraparound cleanly via `(s32)(last_seq - (seq - 1)) >= 0`.
- **Answer to `HANDOFF.md` Question 2 ("Would a sample at push time of whether the ring was idle be better?")**: Sampling push-time hardware idleness in `amdgpu_job_run()` (e.g., `job->ring_was_idle = (amdgpu_fence_read(ring) == READ_ONCE(ring->fence_drv.sync_seq))`) and then checking `job->ring_was_idle && READ_ONCE(drv->sync_seq) == seq` at dump time would recover auto-block coverage on VM-flushed video hangs (e.g., the first decode job of a qube or after a VMID switch) without reopening framing, because `hw_vm_fence` (`seq - 1`) is the same job's own flush and `drm_sched` serializes `run_job()` per ring. However, in Qubes OS dedicated hardware video decoding already uses `qubes-video-host` (which has its own `video-blocked` path), and 3 unattributed GPU hangs still raise the user alarm, so keeping the simpler fail-closed `amdgpu_fence_ring_alone_since()` for Round 4 is completely acceptable (push-time idle sampling is an optional future coverage improvement if bare-metal case A11 shows too many unblocked video hangs).

---

## Answers to the 7 Round 4 Review Questions from `HANDOFF.md`

1. **`0128` (`xe_devcoredump.c`)**: No path introduced by `0128` can UAF, double-free, or double-capture the snapshot. Failed `device_add()` double-free calls both run in `current_work() == &coredump->work` and idempotently set `reg_failed = true`; `flush_work(&coredump->work)` in `xe_devcoredump_read()` cleanly serializes against the persistent `work_struct`; normal/timeout/device-removal `xe_devcoredump_free()` runs on another thread and calls `cancel_work_sync(&coredump->work)` before `__xe_devcoredump_free()`. See non-blocking upstream note below regarding `xe_driver_devcoredump_fini()` if device removal races a still-queued work before `dev_coredumpm_timeout()`.
2. **`0123` (`amdgpu_fence_ring_alone_since`)**: Yes, completely sound (fail-closed); see Design Choice (b) above regarding push-time idle sampling as an optional future coverage enhancement.
3. **`0123` (`amdgpu_ktime_advance` and `>=`)**: Yes. `atomic64_try_cmpxchg()` ensures both `last_signaled` and `compute_vm_ended` move strictly forward under concurrent CPUs, `smp_mb__before_atomic()` pairs with `smp_rmb()` in `amdgpu_coredump_job()`, and `>=` (`!ktime_before` in kernel, `>=` in observer) is the exact right fail-closed boundary.
4. **Queue (`R3-03`)**: No path re-sets a block that may have reached `qubesd`, and no decided block is lost without raising the `"undelivered"` alarm. Reading back a refused `Set` instead of resending is the right call for Qubes; see Design Choice (a) above.
5. **Notifier (`R3-05`)**: Yes. `events_app` is touched only on the asyncio event loop thread (`EventsDispatcher` + `subject.uuid`), while `current()` and `listing()` each create an isolated `qubesadmin.Qubes()` instance whose `QubesLocal.qubesd_call()` opens and closes a fresh Unix socket per call without leaking descriptors.
6. **`amdgpu` stalls (`0123`)**: Both Round 3 gaps (`R3-01` and `R3-04`) are closed; no new escape paths found in Round 4.
7. **Upstream readiness of `0127` and `0128`**: Both `0127` and `0128` are clean and ready to send upstream (with the optional pre-existing `xe_driver_devcoredump_fini()` `flush_work` note below if desired).

---

## Non-Blocking Notes (Optional Upstream / Future Follow-Up, Zero Findings)

- **Upstream `0128` device-removal edge (`xe_driver_devcoredump_fini`)**: Pre-existing upstream `xe_driver_devcoredump_fini()` (`xe_devcoredump.c:432-437`) only calls `dev_coredump_put(drm->dev)`. If a device unbind happens while `coredump->work` is queued in `system_dfl_wq` and has not yet called `dev_coredumpm_timeout()`, `dev_coredump_put()` finds no `devcd` device and returns without draining `coredump->work`. Calling `flush_work(&to_xe_device(drm)->devcoredump.work)` before `dev_coredump_put(drm->dev)` in `xe_driver_devcoredump_fini()` would close that pre-existing upstream race too (not a regression of `0128`, and `xe` is diagnostic-only in Track 4).
- **Exponent clamp in `send_request()` (`units/qubes-virtgpu-launch:1522`)**: `min(RETRY_MAX, 2 ** request["attempts"])` computes an unbounded Python int when `qubesd` is unreachable for days; `min(RETRY_MAX, 1 << min(request["attempts"], 10))` avoids unnecessary bignum allocation (negligible impact).

---

## Verified Clean Checks (Round 4)

- **Patch application & git tree**: `patches/kernel/0122`..`0128` apply cleanly with zero fuzz on `lab-base` (`97f58d61e`, matching built tree `6052bd4dc5adaaffc01c7d0e5dd109f221e30836`, tag `gpuhang-r4-final`, commit `fd3ea65bc`) and vanilla Linux 7.3.7 (`d34b28f75`, tree `edbd29b60a56`); `src/linux-7.3.7` working tree is clean.
- **Kernel build, `W=1`, KUnit, checkpatch, commit messages**: `logs/r4/kbuild.log` confirms clean from-scratch build (`rc=0` in 1359 s, 0 warnings, 0 errors; `CONFIG_DRM=y`; `amdgpu`, `i915`, `xe`, `nouveau`, `drm_task_id_test` modules built; `drm_task_id_init` and `drm_task_id_note` in `Module.symvers`); `W=1` has 0 warnings on both base (16 objs) and series (17 objs); KUnit `drm_task_id` passes 4/4 on UML; `checkpatch.pl --strict` has only the same expected 10 items (7 missing Signed-off-by, 1 MAINTAINERS reminder for new test file, 2 `DRM_TASK_ID_ARGS` argument-list macro flags); commit-msg `style-check` passes 7/7 with 0 failures and 0 warnings.
- **Userspace verification (`logs/r4/verify-r4.log`)**: `rc=0`; 108/108 tests pass (0 skipped); pinned r10-rc5 baseline matches exactly (6/6 F01-F06 fail on innocent B block assertion, 7/7 G01-G07 skipped, 0 other outcomes); 102/102 mutants killed strictly on `AssertionError` in the named test body after a clean control run (0 check errors); 13/13 header contract checks pass; `tests/nofork/` passes 5/5 under filter, fails 4/4 process calls in control, and rejects relative paths with status 2; `systemd-analyze verify` and `desktop-file-validate` pass; `qubes-virtgpu-amdgpu.conf` matches `amdgpu_drv.c:1023`.
- **Checksums and leak hygiene**: All `SHA256SUMS` pass (`patches/kernel`, `patches/units`, `patches/units-r3-to-r4`, `units`); regex scans across all Round 4 deliverables find zero secrets, zero AWS IDs, zero IP addresses, zero internal host aliases, and zero `sisyphus` lines in Round 4 files.
