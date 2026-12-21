# Independent Cross-Family Adversarial Security Review - Track 4 (Round 2)

- Reviewer: `gemini-neon` (strictly read-only audit; no source files, units, patches, or commits modified)
- Date: 2026-12-18
- Target: `/srv/qubes-lab/runs/r11/track4-gpuhang-zero-framing/` on `<lab-host>`
- Audited artifacts:
  - Kernel branch `gpuhang-zero-framing` (`887446f8e246c5e93a93f213eb8acc4a76a5addf`, tag `gpuhang-r2`, tree `d6b899e7a24fc1ae23f6c6163248157738dec586`) on `lab-base` (`97f58d61e`) and `patches/kernel/0122`..`0126` (all `SHA256SUMS` verified `OK`)
  - `units/qubes-virtgpu-nofork.c`, `units/qubes-virtgpu-launch`, `units/qubes-virtgpu-notify`, `units/qubes-virtgpu-notify.service`, `units/qubes-virtgpu-notify.desktop`, `units/qubes-virtgpu-observer.service`, `units/qubes-virtgpu-host@.service`, and `patches/units/*` (all `SHA256SUMS` verified `OK`)
  - `tests/` (83 tests, 62 mutants, 10 contract checks, `tests/nofork/`) and `logs/r2/*`

## Verdict: `REJECT`

Round 2 is a major architectural improvement and cleanly closes all 21 findings from Round 1 (`F-01` through `F-21`). In particular, keying runs by `(cgroup_id, dynamic_uid)` with `qubes-virtgpu-nofork`, moving all amdgpu verdict fields (per-job `enforce_isolation`, `isolation_untracked`, `user_queues`, `timed out ring`, bitmap `busy rings`, immutable per-job `submitter`) ahead of `process_name:`, marking `xe` and `nouveau` diagnostic-only, adding `Engines skipped` and `Monotonic:` to `i915`, hardening `server-started` with a `pidfd` + single `/proc/<pid>` dirfd, moving `qubes-virtgpu-manager` launch to `systemd-run --user`, and upgrading the mutation/contract/nofork test gates are all solid engineering.

However, Round 2 still requires **REJECT** under the review bar (`any BLOCKER/HIGH/MEDIUM`) due to **1 HIGH** and **1 MEDIUM** finding in the new Round 2 code (plus **2 LOW** and **1 NIT**):

- `R2-01` [HIGH]: In `i915` GuC submission/capture mode (`CORE_DUMP_FLAG_IS_GUC_CAPTURE` / `intel_uc_uses_guc_submission()`), `intel_engine_get_hung_entity()` returns `(ce=NULL, rq=NULL)` for every non-hung engine on the GT (`drivers/gpu/drm/i915/gt/intel_engine_cs.c:2519-2532`), so Patch `0124` leaves `gt->engines_skipped == 0` even when another qube's work is actively running on `bcs0`/`vcs0`/`vecs0`! On non-CCS GuC-enabled Intel GPUs (e.g., Tiger Lake, Rocket Lake, Alder Lake-S/N, or Gen9.5/Gen11 with `enable_guc=3`), `Observer.i915()` sees `Engines skipped: 0` and only the hung engine's owner, re-opening cross-engine framing.
- `R2-02` [MEDIUM] (directly reproduced): In `Observer.flush()` (`units/qubes-virtgpu-launch:1720-1748`), when a request is in `state == "sending"` (left behind when a prior observer died mid-send) and `get_feature()` raises `OSError` (qubesd momentarily restarting/unreachable), line 1738 unconditionally resets `request["state"] = "pending"`. On the next retry, line 1732 calls `set_feature()` again, re-applying a block the user may already have cleared (the same happens if `set_feature()` times out on `sock.recv()` after `sendall()` + `shutdown(SHUT_WR)` already delivered the request to qubesd).

Both defects are small, self-contained fixes.

---

## Round 1 Findings Closure Status (`F-01` to `F-21`)

| Round 1 ID | Original Severity | Round 2 Closure Status | Independent Verification |
|---|---|---|---|
| `F-01` | BLOCKER | CLOSED | Patch `0126` uses a 3 s sliding quiet window (30 s max) and deduplicates by unique `drm_task_id` owners (`nouveau_chan.c:46-152`); `parse_nouveau()` never blocks (`units/qubes-virtgpu-launch:1132-1147`), verified by `test_f05`, `test_f06`, `test_n01`, mutant `nouveau-blames`. |
| `F-02` | HIGH | CLOSED | Patch `0122` adds kernel 64-bit `cgroup` ID (`cgroup_id(task_dfl_cgroup(task))`, unique per boot via kernfs `id_highbits << 32 | ret` in `fs/kernfs/dir.c:671-681`) + `shared` bit; `Observer.attribute()` matches `(cgroup, uid)`; `units/qubes-virtgpu-nofork.c` installs an x86-64 seccomp filter blocking `fork`/`vfork`/`clone` without `CLONE_THREAD` (`EPERM`), `clone3` (`ENOSYS`), x32 (`ENOSYS`), and non-x86-64 arches (`KILL_PROCESS`), verified by `tests/nofork/` with control. |
| `F-03` | HIGH | CLOSED | Patch `0123` prints `enforce isolation:`, `isolation untracked:`, `user queues:`, `timed out ring:`, `busy rings:`, and `owner:` before `process_name:`; `AMDGPU_HEAD.match(data)` is anchored at byte 0 and stops at `owner:`, never scanning user-chosen names (`units/qubes-virtgpu-launch:1043-1094`, `test_a02`, `tests/contract/`). |
| `F-04` | HIGH | CLOSED | Patch `0123` records busy rings in an inline `DECLARE_BITMAP(busy_rings, AMDGPU_MAX_RINGS)` inside `struct amdgpu_coredump_info` (zero allocation, `amdgpu_dev_coredump.h:60`, `amdgpu_dev_coredump.c:619-623`), and `parse_amdgpu()` requires `timed_out in busy` (`units/qubes-virtgpu-launch:1085-1086`). |
| `F-05` | HIGH | CLOSED | `intel_compute_check()` raises `RecordError("the GPU lists no engines")` on empty engine lists (`units/qubes-virtgpu-launch:1159-1161`), and `parse_xe()` is diagnostic-only (`1108-1115`). |
| `F-06` | HIGH | CLOSED (with new defect `R2-02`) | `PENDING_DIR` stores one file per `(dest, feature)`; `QubesdRefusal` (`b"2\x00"`) drops only that request and `OSError` backs off only that file (`units/qubes-virtgpu-launch:1695-1748`). No head-of-line blocking remains, though `state == "sending"` error handling introduced `R2-02`. |
| `F-07` | HIGH | CLOSED | Per-job `job->enforce_isolation` is stamped at `amdgpu_cs` and emitted in the dump (`enforce isolation: 0|1`), `isolate_render_gpu()` runs in `ExecStartPre=+` (`launch("server", xid)`) on every server start for the render node's GPU only (preserving modes 2 and 3), and pre-startup records only inform (`self.before`). |
| `F-08` | HIGH | CLOSED | `nouveau_drm_device_init()` now calls `nouveau_channel_kills_fini(drm)` at `fail_wq:` (`nouveau_drm.c:719`) after `nouveau_cli_fini(&drm->client)`, while `drm->dev->dev` is valid (set by `nouveau_drm_device_new()` before `nouveau_drm_device_init()`). |
| `F-09` | MEDIUM | CLOSED | `drm_task_id_init(&chan->owner, current)` now runs in `nouveau_channel_prep()` (`nouveau_chan.c:280-281`, guarded by `if (cli != &drm->client)`) before `nouveau_channel_init()` registers `chan->kill`; both `nouveau_exec_ioctl_exec` and `nouveau_gem_ioctl_pushbuf` call `drm_task_id_note()`. |
| `F-10` | MEDIUM | CLOSED | `amdgpu_vm.*` reverted; Patch `0123` records immutable per-job `job->submitter` in `amdgpu_cs_pass1()` (`amdgpu_cs.c:314`) before queueing, copied once in `amdgpu_coredump()`. |
| `F-11` | MEDIUM | CLOSED | `parse_xe()` never blocks (`units/qubes-virtgpu-launch:1108-1115`). |
| `F-12` | MEDIUM | CLOSED | `unit_process()` (`units/qubes-virtgpu-launch:782-809`) pins `pidfd`, verifies `InvocationID`/`MainPID`/`ControlGroup`/`ControlGroupId`, reads `stat`/`status`/`cgroup` from one `O_DIRECTORY` `/proc/<pid>` fd, and checks `pidfd_send_signal(pidfd, 0)` afterward. |
| `F-13` | MEDIUM | CLOSED (minor residual `R2-03`) | Added `os.geteuid() == 0` refusal, `ConditionUser=!root`, `MAX_KEYS = 1024` pruning/capping on `self.last` and `self.shown`, `BoundedSemaphore(MAX_ACTIVE = 4)`, `ACTION_WAIT = 600` kill timer, and `subprocess.run(..., timeout=30)` with `systemd-run`. Minor slot-contention retry gap noted in `R2-03`. |
| `F-14` | MEDIUM | CLOSED | `Sender.show()` launches `qubes-virtgpu-manager` via `systemd-run --user --no-block --collect --quiet -- /usr/bin/qubes-virtgpu-manager` (`units/qubes-virtgpu-notify:281-289`), outside `qubes-virtgpu-notify.service`'s cgroup and sandbox. |
| `F-15` | MEDIUM | CLOSED | `nouveau_channel_kills_fini()` calls `dev_coredump_put(drm->dev->dev)` after `cancel_delayed_work_sync(&drm->kills.work)` (`nouveau_chan.c:105-106`). |
| `F-16` | MEDIUM | CLOSED | 83 passing tests (including `test_g01`..`test_g05`, `test_a02` newline/ring injection, `test_a07c`, `test_i08`..`test_i12`, `test_q01`..`test_q05`, `test_u01`..`test_u14`), 62/62 mutants killed strictly on `AssertionError` after a passing control run (45 launcher + 17 notifier), full-head `tests/contract/` (10/10), and `tests/nofork/` with control. |
| `F-17` | LOW | CLOSED | `html.escape(..., quote=False)` escapes `&` in body, `OBSERVER_ALARMS` + `utc_time()` (`strptime`) validate all 3 alarm forms and UTC timestamps, `done(shown)` credits rate limit only after `notify-send --print-id` returns ID > 0 (retrying up to 3 times), `enable_cache=False` set in `main()`, and `.desktop` runs `dbus-update-activation-environment --systemd DISPLAY XAUTHORITY`. |
| `F-18` | LOW | CLOSED | Patch `0124` emits `Monotonic:` (`ktime_get()`) directly in `i915` error states; `read_capture()` reads `Monotonic:` directly without cross-clock conversion. |
| `F-19` | LOW | CLOSED | `Observer.prune()` deletes exited runs older than `PRUNE_AFTER` (300 s) every 60 s under `runs_locked()`; `qubes-virtgpu-observer.service` sets `UMask=0077`. |
| `F-20` | LOW | CLOSED | Patch `0123` prints `user queues: %d` from `amdgpu_userq_enabled(dev)` at dump time (`amdgpu_dev_coredump.c:610`), and `parse_amdgpu()` requires `user queues: 0`. |
| `F-21` | NIT | CLOSED | Copyright headers updated to `faycalbaklouti <133955468+faycalbaklouti@users.noreply.github.com>` in `units/qubes-virtgpu-launch`, `units/qubes-virtgpu-notify`, and `units/qubes-virtgpu-nofork.c` (zero `sisyphus` matches in Round 2 deliverables). |

---

## Answers to the 10 Round 2 Review Questions from `HANDOFF.md`

### Q1. Can any task outside unit U's cgroup and dynamic user produce an owner with U's `(cgroup ID, UID)` and `shared 0`?

**No, under the Qubes sandbox, with one narrow theoretical caveat on `amdgpu` if an fd were passed by `SCM_RIGHTS`.**

- **Cgroup ID uniqueness and migration**: `cgroup_id(task_dfl_cgroup(task))` reads `kn->id = (u64)id_highbits << 32 | ret` (`fs/kernfs/dir.c:671-681`), monotonically unique for the entire boot. `task_dfl_cgroup()` reads `task_css_set(task)->dfl_cgrp` inside `rcu_read_lock()` (`drivers/gpu/drm/drm_drv.c:629-637`), which is RCU-safe. Unprivileged tasks cannot migrate into unit U's cgroup (`ProtectControlGroups=yes`, no write permission to `/sys/fs/cgroup`), and root-owned services do not migrate into `qubes-virtgpu-host@XID.service`.
- **Setuid helpers and user namespaces**: `NoNewPrivileges=yes`, `RestrictSUIDSGID=yes`, `RestrictNamespaces=yes`, and empty `CapabilityBoundingSet=` on `qubes-virtgpu-host@.service` prevent UID changes and user namespace creation, and `drm_task_id_init()` reads real UID in `init_user_ns`.
- **`SCM_RIGHTS`**: `i915` (`eb_select_context`), `xe` (`xe_exec_ioctl`), and `nouveau` (`nouveau_exec_ioctl_exec`, `nouveau_gem_ioctl_pushbuf`) all call `drm_task_id_note()`, which flips `shared` to `true` (`WRITE_ONCE`) when a task of another cgroup or UID submits on the object. On `amdgpu`, each job stamps `job->submitter = current` directly at `amdgpu_cs_pass1()`, so a recipient submitting on a passed fd produces its own `(cgroup, uid)` (not U's). The one theoretical edge if an `amdgpu` fd were shared across units via `SCM_RIGHTS` is that both units' jobs would share `f->owner == vm` in `amdgpu_device_enforce_isolation()`, bypassing cross-unit shader serialization for that shared VM; in Qubes, `qubes-virtgpu-host@.service` has `PrivateNetwork=yes`, private `/run`, and never passes its render fd to another qube.
- **Kernel jobs submitted on a client's behalf**: On `amdgpu`, kernel jobs (VM page-table updates, cleaner shader, etc.) do not pass through `amdgpu_cs_pass1()`, so `job->submitter.tgid == 0` and no `owner:` line is printed (`amdgpu_dev_coredump.c:376-378`). On `i915`, kernel contexts have `!ctx` in `record_context()`, causing `capture_engine()` to return `ERR_PTR(-ENODATA)` and increment `gt->engines_skipped` (blocking nobody).

### Q2. Is `drm_task_id_note()` reached on every path that runs work on a recorded object?

- **`amdgpu`**: Records per-job `submitter` at `amdgpu_cs_pass1()` (`amdgpu_cs.c:314`), covering all kernel-queue CS submissions (user queues are separately gated by `user queues: 0` and `/dev/kfd` is blocked by `DevicePolicy=closed`). Does not mark `vm` shared (see Q1).
- **`i915`**: `DRM_IOCTL_I915_GEM_EXECBUFFER` is `drm_invalid_op` (`i915_driver.c:1709`); `DRM_IOCTL_I915_GEM_EXECBUFFER2_WR` (`i915_gem_execbuffer2_ioctl`) is the sole submission path (for both execlists and GuC) and always calls `eb_select_context()` (`i915_gem_execbuffer.c:3435`), which calls `drm_task_id_note(&ctx->owner, current)` (`line 832`). Complete.
- **`xe`**: `xe_exec_ioctl()` (`xe_exec.c:143`) calls `drm_task_id_note(&xef->owner, current)` (note: `xe` is diagnostic-only anyway; VM bind ioctl `xe_vm_bind_ioctl` can submit bind jobs on a VM without passing `xe_exec_ioctl`, which is inconsequential while `xe` never blocks).
- **`nouveau`**: Checked all `DRM_IOCTL_DEF_DRV(NOUVEAU_*)` ioctls in `nouveau_drm.c:1320-1337`: both `NOUVEAU_EXEC` (`nouveau_exec_ioctl_exec`, `nouveau_exec.c:372`) and `NOUVEAU_GEM_PUSHBUF` (`nouveau_gem_ioctl_pushbuf`, `nouveau_gem.c:781`) call `drm_task_id_note(&chan->owner, current)`. Complete (`nouveau` is diagnostic-only anyway).

### Q3. `amdgpu`: with `enforce isolation: 1`, `isolation untracked: 0`, and `user queues: 0`, can another client's work be on gfx or compute rings at time-out? Is `amdgpu_userq_enabled()` the right signal?

- **GFX/COMPUTE isolation**: With `enforce isolation: 1` (from `job->enforce_isolation`), `isolation untracked: 0` (meaning `amdgpu_sync_fence(&isolation->active, &f->finished, GFP_NOWAIT)` never OOM'd since boot), and `user queues: 0`:
  - Cross-ring submissions (`comp` vs `gfx`) serialize on `isolation->prev` (`amdgpu_device.c:6751`), waiting for the prior client's `finished` fence before scheduling.
  - Same-ring submissions pipeline FIFO behind the prior client (`amdgpu_sync.c:331-340`), with `drm_sched` timing only the head job on `pending_list`.
  - Gang submits serialize via `amdgpu_device_switch_gang()` before `amdgpu_device_enforce_isolation()` (`amdgpu_job.c:398-406`, `amdgpu_device.c:6731-6736`).
  - Kernel jobs on GFX/COMPUTE either set `enforce_isolation = true` (cleaner shader) or map to `(void *)~0l`, which still serializes against any client's `vm` pointer.
  - MES: with `user queues: 0` and `/dev/kfd` blocked by `DevicePolicy=closed`, no MES user-mode queues exist; kernel queues still serialize in `amdgpu_device_enforce_isolation()`.
- **`amdgpu_userq_enabled(dev)`**: Verified in `amdgpu_userq.c:883-905` that `amdgpu_userq_ioctl()` checks `if (!amdgpu_userq_enabled(dev)) return -ENOTSUPP;`, and `amdgpu_userq_enabled()` checks whether any `adev->userq_funcs[i]` is non-NULL. Yes, it is the exact kernel gate for DRM user queues (KFD is independently blocked by `DevicePolicy=closed`).

### Q4. Does `last_seq != sync_seq` mark every ring with unfinished work at dump time?

- **Yes, for rings whose work has already been emitted to hardware**: In `amdgpu_fence_emit()` (`amdgpu_fence.c:112-118`), `sync_seq` is incremented before the fence packet is emitted to the ring and before `amdgpu_ring_commit()` writes the doorbell/wptr, while `last_seq` is updated only after the GPU writes back the fence sequence and `amdgpu_fence_process()` runs. Thus `last_seq` can lag hardware completion (failing closed, marking a recently finished ring busy), never lead it. `adev->rings[AMDGPU_MAX_RINGS]` (`amdgpu.h:726`) guarantees `adev->num_rings <= AMDGPU_MAX_RINGS` for `DECLARE_BITMAP(busy_rings, AMDGPU_MAX_RINGS)`.
- **Residual timing boundary** (already documented in `HANDOFF.md`): work on `sdma`/`vcn` that completed and had its fence processed milliseconds before `amdgpu_coredump()` runs will already have `last_seq == sync_seq`.

### Q5. `i915`: does `Engines skipped` count every engine with work that the capture left out, in GuC capture mode too?

**No - broken in GuC submission/capture mode (`R2-01`, HIGH).**

- **Execlists mode**: Yes. `engine_execlist_find_hung_request()` (`intel_engine_cs.c:2462-2509`) checks both `execlists_active(&engine->execlists)` and `engine->sched_engine->requests` for every engine on the GT. If an active engine cannot be captured (`NO_ERROR_CAPTURE`, no GEM context, or `ALLOW_FAIL` OOM), `capture_engine()` returns `ERR_PTR(-ENODATA)` or `ERR_PTR(-ENOMEM)` and `gt->engines_skipped` increments.
- **GuC submission/capture mode**: **No.** In `intel_guc_submission.c:5210-5216`, GuC calls `intel_engine_set_hung_context()` only for the hung engine(s) and invokes `i915_capture_error_state(gt, engine_mask, CORE_DUMP_FLAG_IS_GUC_CAPTURE)`. For every other engine on the GT, `intel_engine_get_hung_entity()` (`intel_engine_cs.c:2519-2532`) sees `intel_engine_get_hung_context(engine) == NULL`, hits `if (intel_uc_uses_guc_submission(&engine->gt->uc)) return;`, and leaves `ce == NULL` and `rq == NULL` even while another qube's work is actively running on that engine in GuC. Patch `0124` (`i915_gpu_error.c:1743`) returns `NULL` rather than `ERR_PTR(-ENODATA)`, so `gt->engines_skipped` stays `0` while active non-hung engines are completely omitted!

### Q6. `nouveau` 0126: is anything unsafe in the IRQ-time report, the sliding batch, or the teardown?

**Safe.**
- **IRQ-time report (`nouveau_chan.c:117-153`)**: Runs under leaf `spin_lock_irqsave(&drm->kills.lock, flags)` with zero sleeping, zero allocation, and IRQ-safe `ktime_get_ts64()` + `mod_delayed_work()` (`kernel/workqueue.c:2696-2709`). `chan->owner` is initialized in `nouveau_channel_prep()` (`nouveau_chan.c:280-281`) before `chan->kill` is registered.
- **Sliding batch**: `NOUVEAU_KILLS_QUIET` (3 s) and `NOUVEAU_KILLS_MAX` (30 s) bound batch age cleanly; `drm->kills.owners` deduplicates by `(tgid, start_boottime, uid, cgroup)` and ORs `READ_ONCE(chan->owner.shared)`.
- **Teardown (`nouveau_drm.c:631, 719`, `nouveau_chan.c:103-107`)**: Both `nouveau_drm_device_fini()` and `nouveau_drm_device_init()`'s `fail_wq:` path call `nouveau_channel_kills_fini(drm)` after `nouveau_cli_fini(&drm->client)` (after all channels and kill events are torn down) and while `drm->dev->dev` is still valid (`nouveau_drm_device_new()` runs before `nouveau_drm_device_init()`), canceling `drm->kills.work` and calling `dev_coredump_put(drm->dev->dev)`.

### Q7. Observer: can any order of `server-started`, `server-stopped`, pruning, and attribution under the run lock blame a run outside its window, or a start that systemd replaced?

**No.**
- `server_started`, `server_stopped`, `Observer.attribute`, and `Observer.prune` all serialize under `runs_locked()` (`flock(LOCK_EX)`).
- `Observer.attribute()` performs lookup (`run_key(run) == (cgroup, uid)`), uniqueness (`len(named) == 1`), window check (`outside()`), duplicate-verdict check, `queue_feature()`, and `write_run()` atomically inside one `runs_locked()` critical section (`units/qubes-virtgpu-launch:1580-1597`).
- Because `cgroup_id` is a boot-unique 64-bit kernfs ID (`fs/kernfs/dir.c:671-681`), a restarted unit cannot collide with an earlier run's `cgroup`.
- If a run has `exit is None` because `server-stopped` failed to run and systemd replaced the unit with a new start, `outside()` checks `unit_properties(run["unit"], "InvocationID") == started` (`lines 1623-1629`) and rejects the stale run. (Minor non-security note: `unit_properties` runs `systemctl show` under `runs_locked()`, bounded by `QUBESD_TIMEOUT = 5 s`.)
- `Observer.prune()` only removes runs with `ended is not None and now > ended + 300` (well past `EXIT_MARGIN = 1.0 s`).

### Q8. Queue: is there any path where a decided block is lost, other than the cut-off request, or re-applied after the user cleared it?

**Yes - re-applied after user clear (`R2-02`, MEDIUM, directly reproduced).**
- **Re-applied after user clear**:
  1. When a cut-off request is in `state == "sending"` and the restarted observer calls `get_feature()` (`units/qubes-virtgpu-launch:1722`) while `qubesd` is temporarily down/restarting (`OSError`), line 1738 unconditionally resets `request["state"] = "pending"`. On the next retry, line 1732 calls `set_feature()` again, re-applying the block even if the user cleared it (reproduced directly on `<lab-host>`).
  2. If `set_feature()` completes `sock.sendall()` + `sock.shutdown(SHUT_WR)` (delivering the block to `qubesd`, which applies it) and then hits `TimeoutError` (`OSError`) on `sock.recv()`, line 1738 resets `state` to `"pending"` and retries `set_feature()` up to 300 s later, re-applying the block if the user cleared it in the meantime.
- **Lost block**: No new loss paths beyond the documented cut-off `"sending"` check (`HANDOFF.md:147`), because `queue_feature()` runs under `runs_locked()` before `write_run()` and before `free_dump()`/`clear_capture()`.

### Q9. Notifier: can a value that the observer didn't set reach the screen, or a block the user must hear about be dropped?

- **Non-observer values**: Properly blocked. `gpu-blocked` requires `OBSERVER_BLOCK` (`<valid UTC> gpu-hang`), valid `QUBE_NAME`, `qube != "dom0"`, and non-None `subject`. `gpu-hang-alarm` requires `qube == "dom0"`, one of the three exact `OBSERVER_ALARMS` templates, and a valid UTC timestamp parsed by `datetime.strptime()`.
- **Dropped blocks (`R2-03`, LOW)**:
  1. If 4 notifications with `--action` stay pending on screen (up to `ACTION_WAIT = 600 s`), a 5th concurrent block hits `self.slots.acquire(blocking=False) == False`, calls `done(False)`, exhausts `RETRIES = 3` at `RETRY_DELAY = 30 s` (90 s total < 600 s), and is permanently dropped until reconnect/restart.
  2. In `main()`'s `qubes()` helper (`units/qubes-virtgpu-notify:337`), a single `QubesVMNotFoundError` for a disappearing disposable VM aborts the list comprehension and skips `reconcile()` for all remaining VMs.
  3. On `notify-send --print-id`: verified on Fedora's `libnotify` (`0.8.x`) that `/usr/bin/notify-send` links `fflush` and supports `--print-id` and `--action`; still untested in a live dom0 XFCE session (`HANDOFF.md:138`).

### Q10. `qubes-virtgpu-nofork`: does the filter allow every thread the server's libraries start and deny every new process?

**Yes (on x86-64).**
- Verified every BPF instruction in `units/qubes-virtgpu-nofork.c:38-59`:
  - Enforces `AUDIT_ARCH_X86_64` (kills non-x86-64 syscalls such as `i386` `int 0x80` with `SECCOMP_RET_KILL_PROCESS`).
  - Denies x32 syscalls (`nr >= 0x40000000`, `ENOSYS`).
  - Denies `__NR_fork` (`EPERM`), `__NR_vfork` (`EPERM`), and `__NR_clone3` (`ENOSYS`, triggering glibc's `clone()` fallback used by both C `pthread_create` and Rust `std::thread`).
  - Allows `__NR_clone` only when `args[0]` (low 32-bit word on little-endian x86-64) has `CLONE_THREAD` set; denies all other `clone` calls with `EPERM`. In Linux `copy_process()`, `CLONE_THREAD` always keeps the child in the caller's thread group (`tgid`), `group_leader`, and cgroup (and rejects `CLONE_NEWPID`/`CLONE_PARENT`, while `RestrictNamespaces=yes` blocks all `CLONE_NEW*`).
  - `execv()` replaces the process in-place without changing `pid`/`LISTEN_PID`/`tgid`/`cgroup`, preserving `Type=notify` and `FDSTORE` fd passing. Verified by `tests/nofork/` with negative control (`logs/r2/nofork.out`).

---

## New Round 2 Findings

### HIGH

#### `R2-01` [HIGH] `i915` GuC submission/capture mode silently omits active non-hung engines with `Engines skipped: 0`

- Location:
  - `patches/kernel/0124-drm-i915-name-context-owners-in-the-error-state.patch` (`drivers/gpu/drm/i915/i915_gpu_error.c:868, 1707-1775`)
  - Interacting with `drivers/gpu/drm/i915/gt/intel_engine_cs.c:2514-2539` (`intel_engine_get_hung_entity`) and `drivers/gpu/drm/i915/gt/uc/intel_guc_submission.c:5185-5217`
  - `units/qubes-virtgpu-launch:1540-1570` (`Observer.i915`)
- Exploit / failure scenario:
  - On any non-CCS `i915` GPU running GuC submission (e.g., Tiger Lake, Rocket Lake, Alder Lake-S/N, or Gen9.5/Gen11 booted with `i915.enable_guc=3` - none of which have `ccs*` engines, so `i915_device_check()` accepts them), `intel_guc_submission.c:5210` sets `hung_ctx` only on the hung engine (`rcs0`) and invokes `i915_capture_error_state(gt, engine_mask, CORE_DUMP_FLAG_IS_GUC_CAPTURE)`.
  - For every other engine (`bcs0`, `vcs0`, `vecs0`), `intel_engine_get_hung_entity()` returns early at `intel_engine_cs.c:2531` (`if (intel_uc_uses_guc_submission(&engine->gt->uc)) return;`) with `*ce == NULL` and `*rq == NULL`, even while another qube's work is actively executing on that engine in GuC.
  - Patch `0124`'s check `ee = rq || ce ? ERR_PTR(-ENODATA) : NULL;` (`i915_gpu_error.c:1743`) therefore returns `NULL` instead of `ERR_PTR(-ENODATA)`, leaving `gt->engines_skipped == 0`.
  - The error state prints `Engines skipped: 0` and only the hung engine's owner, so `Observer.i915()` blames that qube despite concurrent work from another qube on another engine of the same GT.
- Fix requirement:
  - In patch `0124` (`i915_gpu_error.c`), emit `GuC capture: %u\n` (reflecting `!!(dump_flags & CORE_DUMP_FLAG_IS_GUC_CAPTURE) || intel_uc_uses_guc_submission(gt->_gt)`) alongside `Engines skipped:` (or increment `gt->engines_skipped` for every engine skipped because GuC submission prevents inspecting non-hung engines), and have `Observer.i915()` refuse to blame on GuC-submission captures. Add a regression test in `tests/test_observer.py` and a mutant in `tests/mutants.py`.

---

### MEDIUM

#### `R2-02` [MEDIUM] `Observer.flush()` downgrades `state == "sending"` back to `"pending"` on `OSError`, re-applying a block after the user cleared it (reproduced)

- Location:
  - `units/qubes-virtgpu-launch:1720-1748` (`Observer.flush`), `603-625` (`qubesd_call`)
- Exploit / failure scenario:
  - Path 1 (reproduced directly on `<lab-host>` against `units/qubes-virtgpu-launch`): When a request file is in `state == "sending"` (observer died mid-send) and the restarted observer calls `get_feature()` (`line 1722`) while `qubesd` is temporarily unreachable (`OSError`), the shared `except OSError:` block (`line 1738`) overwrites `request["state"] = "pending"` and saves it to disk. On the next flush after `qubesd` recovers, line 1732 calls `set_feature()` again, re-blocking a qube that the user already unblocked.
  - Path 2: During a normal `set_feature()`, if `sock.sendall()` + `sock.shutdown(SHUT_WR)` already delivered the block to `qubesd` (which applied it) and `sock.recv()` subsequently raises `TimeoutError` (`OSError`), line 1738 resets `state` to `"pending"` and retries `set_feature()` up to 300 s later, re-blocking the qube if the user unblocked it during backoff.
- Fix requirement:
  - Never downgrade `request["state"]` from `"sending"` back to `"pending"` on `OSError` during `get_feature()`: keep `request["state"] = "sending"` so retries re-check via `get_feature()`.
  - In `qubesd_call()`, distinguish a connect error (before `sendall` starts, where `request["state"]` may safely return to `"pending"`) from a post-send `OSError`/timeout (keep `request["state"] = "sending"` so the next retry checks with `get_feature()` rather than re-sending `set_feature()`).
  - Add a unit test in `tests/test_observer.py` and a mutant in `tests/mutants.py` verifying that `OSError` on a `"sending"` request never calls `set_feature()` on retry.

---

### LOW

#### `R2-03` [LOW] `qubes-virtgpu-notify` drops a 5th concurrent block when 4 notifications stay active (90 s retry window < 600 s `ACTION_WAIT`), single-VM lookup error aborts `reconcile()`, and `"unreadable"` uses misleading alarm wording

- Location:
  - `units/qubes-virtgpu-notify:57-61, 195-219, 241-244, 307-312, 336-338`
- Failure scenario:
  - With `MAX_ACTIVE = 4` and `ACTION_WAIT = 600`, if 4 action notifications remain un-dismissed for > 90 s, a 5th concurrent block fails `slots.acquire(blocking=False)` on initial attempt and all 3 retries (`3 * 30 s = 90 s`) and is dropped until restart/reconnect.
  - In `main()`'s `qubes()` (`line 337`), `[(vm.name, vm.features.get("gpu-blocked")) for vm in app.domains]` has no per-VM exception handling, so one `QubesVMNotFoundError` from a disappearing disposable aborts reconciliation for all remaining VMs.
  - `OBSERVER_ALARMS["unreadable"]` displays `"The GPU hung more than once"` (`line 197`) instead of saying kernel hang records could not be read.
- Fix requirement:
  - Queue pending notifications when all `MAX_ACTIVE` slots are busy (or avoid burning `RETRIES` on slot contention), catch `qubesadmin.exc.QubesException` per VM inside `qubes()`, and give `"unreadable"` its own accurate notification summary/body.

#### `R2-04` [LOW] `Observer.captures()` discards `self.before` even when `self.clear(path)` fails with `OSError`, and `migrate_runs()` omits `DYNAMIC_UIDS` check

- Location:
  - `units/qubes-virtgpu-launch:1356-1380` (`migrate_runs`), `1529-1538` (`captures`, `clear`)
- Failure scenario:
  - If `self.clear(path)` catches `OSError` on a pre-startup `i915` capture (`line 1530`), `self.before.discard(card)` still runs (`line 1531`). On the next 0.25 s tick, the same uncleared pre-startup capture is re-read with `card not in self.before` and can blame a run or trigger 3 unmapped alarms in 0.75 s.
  - `migrate_runs()` upgrades live pre-v2 runs via `unit_process()` without checking `uid in DYNAMIC_UIDS` (unlike `server_started()` at line 853).
- Fix requirement:
  - Return a boolean from `self.clear(path)` and discard `card` from `self.before` only if clearing succeeded; add `if uid not in DYNAMIC_UIDS: continue` in `migrate_runs()`.

---

### NIT

#### `R2-05` [NIT] Stale comments in `units/qubes-virtgpu-observer.service` and `units/qubes-virtgpu-host@.service`

- Location:
  - `units/qubes-virtgpu-observer.service:35-36`
  - `units/qubes-virtgpu-host@.service:37-38`
- Issue:
  - `qubes-virtgpu-observer.service:35-36` still states that the observer turns on amdgpu's `enforce_isolation` (moved to `launch("server", ...)` in Round 2). `qubes-virtgpu-host@.service:37-38` does not mention the cgroup ID recorded by `server-started`.
- Fix requirement:
  - Update both comments to match Round 2 behavior.

---

## Verified Clean Checks (Round 2)

- Patch series and build integrity: `patches/kernel/0122`..`0126` apply cleanly with zero fuzz on both `lab-base` (`97f58d61e`, matching built tree `d6b899e7a24fc1ae23f6c6163248157738dec586`) and vanilla Linux 7.3.7 (`d34b28f75`); `logs/r2-clean/run.log` and `logs/r2/kbuild-run.log` confirm 0 errors and 0 W=1 warnings; `logs/r2/style-check-commit-msgs.log` shows 0 failures and 0 warnings across all 5 commit messages.
- Checksums and hygiene: all `SHA256SUMS` pass (`patches/kernel`, `patches/units`, `units`); regex scans across `patches/kernel/`, `patches/units/`, `units/`, `build/`, and `tests/` show zero leaked secrets, zero AWS IDs, zero IP addresses (only amdgpu ring names `0.0.0`/`0.2.1.0`/`3.1.0` in tests), zero internal host aliases, and zero `sisyphus` lines in Round 2 files.
- Test suite integrity: `logs/r2/verify-r2.log` passes 83/83 unit/framing/notifier tests, 6/6 r10-rc5 framing reproductions, 62/62 mutants strictly on `AssertionError` after a clean control pass, 10/10 full-head contract checks, `tests/nofork/` with control, `systemd-analyze verify`, and `desktop-file-validate`.
