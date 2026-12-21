# Independent Cross-Family Adversarial Security Review - Track 4 (Round 3)

- Reviewer: `gemini-neon` (strictly read-only audit; no source files, units, patches, or commits modified)
- Date: 2026-12-18
- Target: `/srv/qubes-lab/runs/r11/track4-gpuhang-zero-framing/` on `<lab-host>`
- Audited artifacts:
  - Kernel branch `gpuhang-r3` (`58da54a0b`, tag `gpuhang-r3-final`, tree `7773708b2e83a09e79d3626ee41d788c6a5a89af`) on `lab-base` (`97f58d61e`) and `patches/kernel/0122`..`0128` (all `SHA256SUMS` verified `OK`)
  - `units/qubes-virtgpu-amdgpu.conf`, `units/qubes-virtgpu-launch`, `units/qubes-virtgpu-notify`, `units/qubes-virtgpu-nofork.c`, `units/qubes-virtgpu-host@.service`, `units/qubes-virtgpu-observer.service`, `units/qubes-virtgpu-notify.service`, `units/qubes-virtgpu-notify.desktop`, `patches/units/*`, `patches/units-r2-to-r3/*` (all `SHA256SUMS` verified `OK`)
  - `tests/` (103/103 tests, 96/96 body-assertion mutants, 13/13 contract checks, `tests/nofork/`, `tests/baseline.py`, `tests/run_one.py`), KUnit `drm_task_id` (4/4), and `logs/r3/*`

## Verdict: `REJECT`

Round 3 is a substantial hardening leap and cleanly closes all 5 Round 2 findings (`R2-01` through `R2-05`). Moving `amdgpu` attribution to observed hardware activity since `job->start`, adding the `i915` GT summary (`guc`, `compute`, `skipped`, `captured`), `GTs: N`, and monotonic end marker, removing the time window in favor of boot-unique cgroups enforced at admission (`cgroups.json`), eliminating runtime sysfs mutation via `qubes-virtgpu-amdgpu.conf`, overhauling the notifier queue/revalidation/UUID-keyed persistence, and hardening the test/mutant/KUnit gates are all high quality.

However, the review verdict under the bar (`any BLOCKER/HIGH/MEDIUM`) is **REJECT** due to **1 HIGH** and **2 MEDIUM** defects introduced in the new Round 3 code (plus **2 LOW**):

- `R3-01` [MEDIUM]: Patch `0123` (`amdgpu_dev_coredump.c:602-611`) handles rings without `emit_pipeline_sync` (`VCN_DEC`, `VCN_ENC`, `VCN_JPEG`, `UVD`, `VCE`) by checking only `sync_seq != coredump->job_seq` (later jobs), while skipping `other == ring` in the activity loop. It misses an *earlier* job from another client that was already running concurrently on that same VCN/JPEG ring after `job->start` and signaled before the timeout.
- `R3-02` [HIGH]: New upstream-fix Patch `0128` (`xe_devcoredump.c:264-298`) avoids the self-deadlock in `xe_devcoredump_free()`, but still lets `xe_devcoredump_free()` run `memset(&coredump->snapshot, 0, sizeof(coredump->snapshot))` on the actively running `struct work_struct work` and set `coredump->captured = false` + unlock `coredump->lock` before `xe_devcoredump_deferred_snap_work()` checks `if (!coredump->captured) return;`. A concurrent hang on another CPU can re-enter `xe_devcoredump()`, re-`INIT_WORK` and `queue_work` the running `work_struct`, and cause CPU 1 to observe `coredump->captured == true` and race concurrently on CPU 2's snapshot (workqueue corruption, double-free, UAF).
- `R3-03` [MEDIUM]: `Observer.flush()` (`units/qubes-virtgpu-launch:2152-2164`) regressed Round 2's pre-send disk state transition: it calls `send_request()` (which runs `set_feature()`) *before* writing `state = "unknown"` to disk via `keep_request()`. If the observer is killed (SIGKILL/OOM/crash) after `set_feature()` delivered the block to `qubesd` (or if `keep_request()` fails with `OSError`), disk still holds `state = "unsent"`, so the restarted observer calls `set_feature()` again and re-applies a block after the user cleared it.

All three blocking defects are small and surgical (~30 lines total).

---

## Round 2 Findings Closure Status (`R2-01` to `R2-05`)

| Round 2 ID | Original Severity | Round 3 Closure Status | Independent Verification |
|---|---|---|---|
| `R2-01` | HIGH | CLOSED | Patch `0124` (`i915_gpu_error.c:868, 2216`) records `error->gt->guc_submission = intel_uc_uses_guc_submission(&gt->uc)` and prints `GT %u: engines %u captured %u skipped %u compute %u guc %d`, `GTs: %u`, and `End of error state: monotonic %lld s %ld us`. `check_capture()` (`units/qubes-virtgpu-launch:1348-1374`) requires matching end marker, `num_gts == 1`, `len(gts) == 1`, `guc == 0`, `compute == 0`, `skipped == 0`, and `len(listed) == captured == len(engines) > 0`. Verified by `test_i12`, `test_g06`, mutant `guc-ignored`, and contract `i915-gt`. |
| `R2-02` | MEDIUM | CLOSED (regression in crash window tracked as `R3-03`) | `send_request()` (`units/qubes-virtgpu-launch:1502-1556`) distinguishes `QubesdUnreachable` (connect failed, keeps `"unsent"`) from post-connect `OSError` (moves `"unsent" -> "unknown"` and never downgrades `"unknown"` back to `"unsent"` on `get_feature()` errors). Verified by `test_q04`, `test_q05`, `test_q09`, `test_q10`. However, removing the pre-send disk write before calling `send_request()` opened crash/write-error window `R3-03`. |
| `R2-03` | LOW | CLOSED | `Notifier` separates `MAX_SHOWING = 4` (bounded by `SHOW_WAIT = 30 s`) from `MAX_ACTIONS = 4` (`ACTION_WAIT = 600 s`), displaying a 5th concurrent notification without action instead of dropping it (`units/qubes-virtgpu-notify:306-387`); `list_qubes()` isolates per-VM lookup errors (`lines 521-538`); `ALARM_TEXTS` gives each alarm kind accurate text (`lines 100-126`). |
| `R2-04` | LOW | CLOSED | `Observer.captures()` tracks `self.cleared[card] = capture[0]` so a failed clear retries clearing without re-judging or re-counting (`units/qubes-virtgpu-launch:1930-1934`); `Observer.migrate()` checks `uid not in DYNAMIC_UIDS or cgroup in cgroups_seen()` (`line 1758`). |
| `R2-05` | NIT | CLOSED | `units/qubes-virtgpu-observer.service` and `units/qubes-virtgpu-host@.service` comments accurately describe Round 3 (`patches/units-r2-to-r3/`). |

---

## Answers to the 8 Round 3 Review Questions from `HANDOFF.md`

### Q1. `amdgpu`: can any work that stalls a gfx, compute, or SDMA job escape every check of 0123?

- **Other rings (GFX, COMPUTE, SDMA, VPE, UMSCH, CPER, VCN, JPEG)**: Every ring in `adev->rings[0..num_rings-1]` except `other == ring`, `KIQ`, and `MES` is checked by `amdgpu_fence_ring_active_since(other, job->start)`. Polling rings (such as `UMSCH_MM`) increment `sync_seq` without running `amdgpu_fence_process()`, so `last_seq != sync_seq` stays true once used (fails closed).
- **KFD compute VMs**: Counted via `amdgpu_vm_make_compute()` / `amdgpu_vm_fini()` (`compute_vms`, `compute_vm_ended`), with one minor monotonic-update race (`R3-04`).
- **User queues & XGMI hives**: Gated by `amdgpu_userq_enabled()` (`user queues: 0`) and `adev->gmc.xgmi.num_physical_nodes` (`xgmi nodes <= 1`).
- **KIQ / MES**: Kernel-only register/queue management rings (no untrusted user work when `user queues: 0` and `compute VMs: 0`).
- **Gang submits**: Multi-ring gangs touch another ring (caught by `active_rings`), and single-ring gangs belong to one submitter.
- **Retry page faults / prior residual GPU corruption**: Documented in `HANDOFF.md:143` (a prior client's work that finished before `job->start` yet left hardware broken is outside the fence-activity guarantee).
- **VCN / JPEG / UVD / VCE rings (without `emit_pipeline_sync`)**: **Gap found (`R3-01`, MEDIUM).** An *earlier* job from another client running concurrently on the *same* VCN/JPEG ring after `job->start` and finishing before the timeout escapes `amdgpu_coredump_job()` because line 603 checks only `sync_seq != coredump->job_seq` (later jobs) and line 608 skips `other == ring`.

### Q2. Is "owes a fence, or processed one after the start" a sound test that a ring may have run work since the start?

- **Yes, with a 1-ns equality nit (`R3-04`).** In `amdgpu_fence_emit()` (`amdgpu_fence.c:112-118`), `sync_seq` increments before ring emission/commit; in `amdgpu_fence_process()` (`lines 229-235`), `amdgpu_fence_note_signaled()` advances `last_signaled` monotonically via `atomic64_try_cmpxchg` *before* `atomic_cmpxchg(&drv->last_seq, last_seq, seq)`. Paired with `smp_rmb()` in `amdgpu_fence_ring_active_since()` (`lines 415-422`), any reader observing `last_seq == sync_seq` is guaranteed to observe `last_signaled >= T` where `T` was sampled after hardware wrote the fence. Polling rings never run `amdgpu_fence_process()`, so `last_seq != sync_seq` stays true (fails closed). Changing `ktime_after(last_signaled, start)` (`>`) to `!ktime_before(last_signaled, start)` (`>=`) closes the 1-ns equality corner case.

### Q3. Does the pipeline sync on a context switch keep later jobs of other entities from running beside the timed-out job on gfx, compute, and SDMA rings? Is treating video rings as active with later work enough?

- **GFX, COMPUTE, SDMA, VPE**: Verified across all `amdgpu_ring_funcs` tables in Linux 7.3.7 that every GFX, COMPUTE, SDMA, and VPE ring implements `.emit_pipeline_sync`. In `amdgpu_ib_schedule()` (`amdgpu_ib.c:208-241`), `need_ctx_switch = ring->current_ctx != fence_ctx` sets `need_pipe_sync = true` and emits `amdgpu_ring_emit_pipeline_sync(ring)` before `init_cond_exec` and before the IB. Thus a later job of another context waits in hardware for the timed-out job to finish, `COND_EXEC` occurs after the pipeline sync, high-prio MCBP runs on a separate ring (caught in `active_rings`), and resubmission via `amdgpu_job_run()` stamps a fresh `job->start`.
- **Video rings (VCN/JPEG/UVD/VCE)**: **Not enough as written (`R3-01`, MEDIUM).** Checking only later work (`sync_seq != coredump->job_seq`) misses an *earlier* job (`seq < job_seq`) on the same video ring that was still executing concurrently after `job->start`.

### Q4. `i915`: does the summary line cover every engine with work in execlists mode, as captured with an owner line or counted skipped?

- **Yes.** In execlists mode (`guc 0`), `gt_record_engines()` (`i915_gpu_error.c:1769-1800`) loops `for_each_engine(engine, gt->_gt, id)`, incrementing `engines_total` for each engine, `engines_compute` for `COMPUTE_CLASS`, `engines_skipped` whenever `capture_engine()` returns `ERR_PTR` (OOM, `NO_ERROR_CAPTURE`, or no GEM context when `rq || ce`), and `engines_captured` for each engine appended to `gt->engine` (each printed with `  owner:`). `check_capture()` enforces `num_gts == 1`, `len(gts) == 1`, `guc == 0`, `compute == 0`, `skipped == 0`, `len(listed) == captured == len(engines) > 0`, and matching header/footer monotonic timestamps.

### Q5. Observer: with one cgroup per start, enforced at admission, and no time window, can any record blame a run for work that was not its own?

- **No.** `cgroup_id` is a 64-bit boot-unique kernfs ID (`fs/kernfs/dir.c:671-681`), `server_started()` and `migrate()` refuse any start whose `cgroup` already appears in `cgroups.json` (which persists across pruning for the entire boot), and `Observer.attribute()` still checks `start >= run["start"]` (rejecting any pre-`server-started` work) and `owner[4] == 0` (`shared == 0`). Even if a run record is pruned 300 s after exit, a late dump matches 0 runs (`blocks nobody`), and no future run can ever inherit the pruned cgroup.

### Q6. Queue: is there any path where a block that may have reached qubesd is set again, or a decided block is lost without the alarm?

- **Yes - a block that may have reached qubesd can be set again (`R3-03`, MEDIUM).** In `Observer.flush()` (`units/qubes-virtgpu-launch:2152-2164`), `send_request()` calls `set_feature()` *before* `self.keep_request()` writes `state = "unknown"` to disk. If the observer is killed (SIGKILL/OOM) after `set_feature()` delivered bytes to `qubesd` and before `keep_request()` commits, or if `keep_request()` fails with `OSError`, disk retains `state = "unsent"`, and the restarted observer (or next tick) calls `set_feature()` again - re-blocking the qube even if the user already cleared it.
- **Lost without alarm**: No path loses a decided block silently once written (verdict + `"unsent"` request are written atomically in one `write_run()` under `runs_locked()` before `free_dump()`/`clear_capture()`, and terminal `"failed"`/`"unconfirmed"` states raise the `"undelivered"` alarm).

### Q7. Notifier: can a value that the observer did not write reach the screen, or can a block the user must hear about be dropped?

- **Non-observer values**: Properly blocked. Every block and all 4 alarm kinds match exact anchored regexes (`OBSERVER_BLOCK`, `OBSERVER_ALARMS`, `QUBE_NAME`), valid zero-padded UTC timestamps within `CLOCK_SKEW = 300 s`, and non-None `subject`; `test_o07` cross-checks the observer's own alarm strings against the notifier's patterns.
- **Dropped blocks**: Greatly improved (`MAX_SHOWING` separated from `MAX_ACTIONS`, per-VM error isolation in `list_qubes()` with retry, UUID-keyed boot-scoped rate-limit persistence, deletion cancellation, and retry revalidation). One low-probability race remains (`R3-05`, LOW): `qubes-virtgpu-notify` shares a single `qubesadmin.Qubes()` (`app.domains`) across the asyncio event loop thread, `show_one` retry threads, and `catch_up` timer threads without a lock, which can cause transient `RuntimeError` or cache corruption in `VMCollection`.

### Q8. Are 0127 and 0128 ready to send upstream as small fixes?

- **`0127` (`drm/amdgpu: handle a VM without task info`)**: **Yes.** Clean, minimal, matches upstream callers (all of which already check for NULL from `amdgpu_vm_get_task_info_vm()` and `amdgpu_vm_put_task_info(NULL)` is safe).
- **`0128` (`drm/xe: don't wait for the coredump work from itself`)**: **No (`R3-02`, HIGH).** As written, calling `xe_devcoredump_free()` synchronously from `xe_devcoredump_deferred_snap_work()` zeroes the running `coredump->snapshot.work` via `memset()` and clears `coredump->captured = false` + unlocks `coredump->lock` before the work function exits, introducing a concurrent re-entry / workqueue-corruption / double-free race.

---

## New Round 3 Findings

### HIGH

#### `R3-02` [HIGH] Patch `0128` (`xe_devcoredump.c`): synchronous `xe_devcoredump_free()` zeroes the running `work_struct` and unlocks `captured = false` before the worker exits, causing workqueue corruption / double-free / UAF under concurrent hangs

- **Location**:
  - `patches/kernel/0128-drm-xe-don-t-wait-for-the-coredump-work-from-itself.patch` (`drivers/gpu/drm/xe/xe_devcoredump.c:264-299, 396-415`)
- **Exploit / failure scenario**:
  1. `xe_devcoredump_deferred_snap_work()` calls `dev_coredumpm_timeout()` (`line 292`) without holding `coredump->lock`.
  2. When `dev_coredumpm_timeout()` fails (e.g., devcoredumps disabled or OOM), it calls `xe_devcoredump_free(coredump)` synchronously on the worker thread.
  3. `xe_devcoredump_free()` skips `cancel_work_sync()` (`current_work() == &coredump->snapshot.work`), acquires `coredump->lock`, executes **`memset(&coredump->snapshot, 0, sizeof(coredump->snapshot))`** (`line 273`, zeroing `coredump->snapshot.work` while `process_one_work()` is currently executing it!), sets `coredump->captured = false` (`line 274`), and unlocks `coredump->lock` (`line 278`).
  4. Before CPU 1 executes `if (!coredump->captured) return;` (`line 297`), a second hang on CPU 2 enters `xe_devcoredump()` (`line 396`), sees `coredump->captured == false`, sets `coredump->captured = true`, and runs `devcoredump_snapshot()` -> `INIT_WORK(&ss->work, ...)` + `queue_work(system_dfl_wq, &ss->work)` on the still-running `work_struct`!
  5. CPU 1 then reads `coredump->captured` (unlocked!) as `true` (from CPU 2's new hang) and runs lines 300-332 concurrently with CPU 2's worker on the same `coredump->snapshot`, causing workqueue corruption, double-free of `ss->vm`/`ss->ge`, and UAF.
- **Fix requirement**:
  - Do not `memset` `coredump->snapshot.work` while it is executing, and do not release `coredump->captured = false` inside `xe_devcoredump_free()` when `current_work() == &coredump->snapshot.work`:
    - Initialize `coredump->snapshot.work` once at device init (never `INIT_WORK` inside `devcoredump_snapshot()`), or exclude `work` from `memset`.
    - When `current_work() == &coredump->snapshot.work`, have `xe_devcoredump_free()` free the snapshot objects, set a `reg_failed` flag (leaving `coredump->captured = true`), and return; then in `xe_devcoredump_deferred_snap_work()`, check `reg_failed` right after `dev_coredumpm_timeout()`, and clear `reg_failed = false` and `captured = false` under `coredump->lock` right before returning (or allocate the snapshot dynamically / register `dev_coredumpm_timeout()` only after delayed capture completes so `xe_devcoredump_free()` has nothing left to race with).

---

### MEDIUM

#### `R3-01` [MEDIUM] Patch `0123` (`amdgpu_dev_coredump.c`): rings without `emit_pipeline_sync` (`VCN`/`JPEG`/`UVD`/`VCE`) check only later jobs, missing an earlier concurrent job on the same ring

- **Location**:
  - `patches/kernel/0123-drm-amdgpu-say-who-ran-a-timed-out-job-and-what-else.patch` (`drivers/gpu/drm/amd/amdgpu/amdgpu_dev_coredump.c:602-611`)
- **Exploit / failure scenario**:
  - Verified across all `amdgpu_ring_funcs` in Linux 7.3.7 that every `VCN_DEC`, `VCN_ENC`, `VCN_JPEG`, `UVD`, and most `VCE` rings have `emit_pipeline_sync == NULL`, and all are accessible through `/dev/dri/qubes-virtgpu-render`.
  - Suppose Client A submits `job_A` (`seq = 10`) on `vcn_dec_0`, and while `job_A` is still executing on hardware, Client B submits `job_B` (`seq = 11`, `job_B->start = T1`) on `vcn_dec_0`. Because `vcn_dec_0` has no pipeline sync, `job_A` and `job_B` overlap on the VCN engine.
  - `job_A` completes at `T2 > T1` (advancing `last_seq` to `10` and `last_signaled` to `T2 > T1`), and `job_B` (`seq = 11`) then times out.
  - In `amdgpu_coredump_job()`: line 603 sees `READ_ONCE(ring->fence_drv.sync_seq) == 11 == coredump->job_seq` (no *later* job), and line 608 skips `other == ring`, so `vcn_dec_0` is NOT marked in `active_rings` despite `job_A` having run concurrently on `vcn_dec_0` after `job_B->start` (and even if `job_A` hadn't signaled yet, `last_seq < job_seq - 1` is also unchecked!).
- **Fix requirement**:
  - For `!ring->funcs->emit_pipeline_sync`, mark `ring->idx` in `coredump->active_rings` if `sync_seq != coredump->job_seq` OR an earlier fence is still unprocessed (`(s32)(last_seq - (coredump->job_seq - 1)) < 0`) OR a fence was processed at/after `job->start` (`!ktime_before(last_signaled, job->start)`), using the same `smp_rmb()` barrier as `amdgpu_fence_ring_active_since()`.

#### `R3-03` [MEDIUM] `Observer.flush()` calls `set_feature()` before persisting `state = "unknown"` to disk, allowing a crash or write error to re-apply a block after the user cleared it

- **Location**:
  - `units/qubes-virtgpu-launch:1502-1556` (`send_request`), `2134-2177` (`Observer.flush`)
- **Exploit / failure scenario**:
  - Unlike Round 2 (which persisted `state = "sending"` to disk before calling `set_feature()`), Round 3 reads `request` (`state == "unsent"`) at line 2154, immediately calls `send_request(request, now)` -> `set_feature()` at line 2159, and only persists the new state at line 2162 (`self.keep_request()`).
  - If the observer process dies (SIGKILL / OOM / crash) while `set_feature()` is in flight after `qubesd` received and applied the block (or if `keep_request()` at line 2162 raises `OSError`), the run record on disk still contains `state = "unsent"`.
  - If the user unblocks the qube, the restarted observer (or next tick after `keep_request()` failure) sees `state = "unsent"` and executes `set_feature()` a second time, re-blocking the qube despite the user's explicit unblock.
- **Fix requirement**:
  - Before calling `set_feature()` for an `"unsent"` request, persist `state = "unknown"` (with incremented `attempts`/`tried`/`next`) under `runs_locked()` first. If `set_feature()` fails with `QubesdUnreachable` (proving zero bytes left on the socket), transition `state` back to `"unsent"` and persist; if `set_feature()` succeeds, persist `"done"`; if it fails with any other `OSError` or if the observer crashes/fails to write back, disk already holds `"unknown"` so retries only read back via `get_feature()`. Add a regression test and mutant verifying that `keep_request()` failure or crash after `set_feature()` never calls `set_feature()` again.

---

### LOW

#### `R3-04` [LOW] Patch `0123`: `compute_vm_ended` can move backwards under concurrent `amdgpu_vm_fini()`, and `amdgpu_fence_ring_active_since()` uses strict `>` (`ktime_after`)

- **Location**:
  - `patches/kernel/0123-drm-amdgpu-say-who-ran-a-timed-out-job-and-what-else.patch` (`drivers/gpu/drm/amd/amdgpu/amdgpu_vm.c:2850`, `drivers/gpu/drm/amd/amdgpu/amdgpu_fence.c:421`)
- **Failure scenario**:
  - Two concurrent `amdgpu_vm_fini()` calls on KFD compute VMs can race on `atomic64_set(&adev->vm_manager.compute_vm_ended, ktime_get())`, allowing a preempted thread with an older timestamp (`< job->start`) to overwrite a newer timestamp (`>= job->start`).
  - `amdgpu_fence_ring_active_since()` uses `ktime_after(..., start)` (strict `>`) rather than `!ktime_before(..., start)` (`>=`), leaving a 1-ns equality corner case.
- **Fix requirement**:
  - Update `compute_vm_ended` with a monotonic-max `atomic64_try_cmpxchg` loop (matching `amdgpu_fence_note_signaled()`), and use `!ktime_before(atomic64_read(&drv->last_signaled), start)`.

#### `R3-05` [LOW] `qubes-virtgpu-notify` shares one `qubesadmin.Qubes()` instance across the asyncio thread, `show_one` retry threads, and `catch_up` timer threads

- **Location**:
  - `units/qubes-virtgpu-notify:368, 413, 553-570`
  - Interacting with `tests/vendor/qubesadmin/app.py:76-127` (`VMCollection`)
- **Failure scenario**:
  - Even with `enable_cache=False`, `qubesadmin.app.VMCollection` (`app.domains`) mutates `_vm_dict`, `_vm_objects`, and `_vm_dict_initialized` without a lock in `clear_cache()`, `refresh_cache()`, and `get_blind()`. Sharing one `app` between `EventsDispatcher` (main thread), `current()` (`show_one` worker threads), and `listing()` (`catch_up` timer threads) risks `RuntimeError: dictionary changed size during iteration` or cache corruption.
- **Fix requirement**:
  - Create a fresh `qubesadmin.Qubes()` inside `current()` and `listing()` (the same pattern used in `qubes-virtgpu-manager`), or serialize all `app` accesses with a lock.

---

## Verified Clean Checks (Round 3)

- **Patch application, builds, KUnit, and style**: `patches/kernel/0122`..`0128` apply cleanly with zero fuzz on both `lab-base` (`97f58d61e`, matching built tree `7773708b2e83a09e79d3626ee41d788c6a5a89af`) and vanilla Linux 7.3.7 (`d34b28f75`); `W=1` has 0 warnings on both base and series; KUnit `drm_task_id` passes 4/4 on UML; commit-msg `style-check` passes 7/7 with 0 FAIL and 0 WARN.
- **Checksums and leak hygiene**: All `SHA256SUMS` pass (`patches/kernel`, `patches/units`, `patches/units-r2-to-r3`, `units`); regex scans across all Round 3 deliverables show zero secrets, zero AWS IDs, zero IP addresses, zero internal host aliases, and zero `sisyphus` lines in Round 3 files.
- **Verification suite**: `logs/r3/verify-r3.log` passes 103/103 tests, pinned r10-rc5 baseline (6/6 F01-F06 failing on innocent B assertion, 7/7 G01-G07 skipped), 96/96 mutants killed strictly on `AssertionError` in the named test body after a clean control pass, 13/13 contract checks, `tests/nofork/` with control, `systemd-analyze verify`, `desktop-file-validate`, and `qubes-virtgpu-amdgpu.conf` modprobe option verification.
