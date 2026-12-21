# Independent Cross-Family Adversarial Security Review - Track 4 (Round 1)

- Reviewer: `gemini-neon` (read-only audit; no source files or commits modified)
- Date: 2026-12-18
- Target: `/srv/qubes-lab/runs/r11/track4-gpuhang-zero-framing/` on `<lab-host>`
- Audited artifacts:
  - Kernel branch `gpuhang-zero-framing` (`872e17d7c`, tree `711ee956d37c29b1f444fda9d68fe130ca56f0cf`) on `lab-base` (`97f58d61e`) and patches `patches/kernel/0122`..`0126` (all `SHA256SUMS` verified `OK`)
  - `units/qubes-virtgpu-launch` (`0f1e8f68...`), `units/qubes-virtgpu-notify` (`1adbdafe...`), `units/qubes-virtgpu-notify.service`, `units/qubes-virtgpu-notify.desktop`, `units/qubes-virtgpu-observer.service`, `units/qubes-virtgpu-host@.service`, and `patches/units/*` (all `SHA256SUMS` verified `OK`)
  - `tests/` (`test_observer.py`, `test_framing.py`, `test_notify.py`, `fixtures.py`, `mutants.py`, `contract/*`, `run-tests.sh`) and `logs/*`

## Verdict: `REJECT`

Track 4 substantially improves on r10-rc5 by introducing kernel-recorded `struct drm_task_id` (`tgid`, `start_boottime`, `uid`) before user-controlled command strings and by eliminating bare PID/TID/comm matching. However, the submission is **REJECTED** due to **1 BLOCKER**, **7 HIGH**, and **8 MEDIUM** findings (plus **4 LOW** and **1 NIT**), including:

- A deterministic cross-qube framing vulnerability in patch `0126` (`nouveau` fixed 1-second dump window boundary split, `F-01`).
- A universal `#8982` GPU-blocking bypass via `fork()` affecting all four drivers (`F-02`).
- A directly reproduced 14-byte `PR_SET_NAME` (`\nring name: x\n`) `#8982` bypass on `amdgpu` (`F-03`).
- Two directly reproduced fail-open bugs (`amdgpu` OOM/empty-rings `F-04` and `xe_device_check()` missing-sysfs `F-05`).
- A host-wide `Observer.flush()` head-of-line DoS triggered whenever a destroyed disposable VM returns `QubesVMNotFoundError` (`F-06`).
- A boot-probe race in `isolate_amdgpu()` that silently disables `enforce_isolation` and `#8982` blocking for the entire boot (`F-07`).
- A kernel UAF on `nouveau_drm_device_init()` failure paths (`F-08`).

---

## Summary of Findings by Severity

| Severity | Count | IDs |
|---|---|---|
| BLOCKER | 1 | `F-01` |
| HIGH | 7 | `F-02`, `F-03`, `F-04`, `F-05`, `F-06`, `F-07`, `F-08` |
| MEDIUM | 8 | `F-09`, `F-10`, `F-11`, `F-12`, `F-13`, `F-14`, `F-15`, `F-16` |
| LOW | 4 | `F-17`, `F-18`, `F-19`, `F-20` |
| NIT | 1 | `F-21` |

---

## Answers to the 8 Review Questions from `HANDOFF.md`

### Q1. Can any process other than run R's server make the kernel print R's `(tgid, start_boottime, uid)` in an owner line?

**No other qube's server can, under Qubes's current fd/sandbox isolation, but `fork()` breaks `#8982` in the opposite direction and `amdgpu` has an unlocked concurrent write/read race.**

- `drm_task_id_init()` (`drivers/gpu/drm/drm_drv.c:624-632`) and non-leader `exec()`: Safe. In Linux 7.3.7 `de_thread()` (`fs/exec.c:996-1020`), a non-leader thread executing `execve()` copies `tsk->start_boottime = leader->start_boottime` before updating `group_leader` under `tasklist_lock`, and `release_task(leader)` frees the old leader after an RCU grace period. `rcu_read_lock(); READ_ONCE(task->group_leader)->start_boottime; rcu_read_unlock()` is RCU-safe and preserves the leader's boot timestamp. `task_uid(task)` (`include/linux/cred.h:365-373`) takes `rcu_read_lock()` internally, so it is also safe when `task != current` (`xe_file_open`). `nsec_to_clock_t()` (`kernel/time/time.c:745-748`, `fs/proc/array.c:586`) computes `div_u64(x, NSEC_PER_SEC / USER_HZ)`, matching `start // NSEC_PER_TICK` in dom0's initial time namespace.
- Snapshots in `i915` (`i915_gem_context.c:1731`), `xe` (`xe_device.c:120`), and `nouveau` (`nouveau_abi16.c:445`): Recorded once at context-register / file-open / channel-alloc and never mutated afterward (except for a pre-initialization race in `nouveau`, see `F-09`). `xe_devcoredump_free()` (`xe_devcoredump.c:269`) zeroes `coredump->snapshot` with `memset`, preventing stale `ss->owner` reuse across dumps.
- Descriptor passing (`SCM_RIGHTS` / `fork()`): If a DRM fd (or i915 context / nouveau channel / xe file) is passed to another process, the recipient can hang the GPU and trigger a dump naming the creator/opener/allocator. In Qubes, `qubes-virtgpu-host@XID.service` runs under `PrivateNetwork=yes`, private `/run`, and a unique dynamic UID, and never passes its render fd to another qube's server. However, a compromised server A can `fork()` inside its own unit (`TasksMax=512`, no seccomp restriction on `fork`/`clone`) and hang the GPU from a child process (different `tgid` and `start_boottime`), causing all four drivers to emit the child's `drm_task_id` and bypassing `#8982` blocking completely (`F-02`).
- Torn reads in `amdgpu` (`amdgpu_vm.c:2585`, `amdgpu_dev_coredump.c:580`): `amdgpu_vm_set_task_info()` writes all three fields of `vm->task_info->id` without any lock on every `amdgpu_cs_ioctl()`, while `amdgpu_coredump()` copies `*ti` without any lock (`F-10`). Within a single non-execing process, all threads write identical `(tgid, start_boottime, uid)` values (still a C/KCSAN data race); if a compromised server forks and submits from both parent and child on the shared VM fd, concurrent submissions race and can both tear `reset_task_info.id` and overwrite the parent's `id` with the child's while a hang is pending.

### Q2. Are the observer's patterns anchored so that no byte a process chooses can form or shift an owner line or an engine block?

**No - broken on `amdgpu` (`F-03`).**

- `amdgpu` (`units/qubes-virtgpu-launch:903, 916-925`): `AMDGPU_HEAD.match(data)` is anchored at byte 0 and stops at `process_name: `, so no user-chosen byte can forge `owner:`. However, `AMDGPU_RING = re.compile(rb"\nring name: ([^\s]+)\n")` is run with `.findall(data)` across the entire dump, including the raw `%s` `process_name` and `task.comm` fields printed at `amdgpu_dev_coredump.c:369`. Because `__set_task_comm()` (`fs/exec.c:1098-1105`) accepts 15 arbitrary non-NUL bytes including `\n`, `prctl(PR_SET_NAME, "\nring name: x\n")` (14 bytes) injects a fake busy ring `x` and makes `parse_amdgpu()` raise `RecordError("other rings had unfinished jobs: x")` -> blocks nobody (reproduced directly against `units/qubes-virtgpu-launch`).
- `i915` (`units/qubes-virtgpu-launch:1046-1084`): Safe today because `BOOTTIME` (`\nBoottime: 0 s 0 us\nUptime: `, >= 28 bytes) and `ENGINE` (`\n  hung: 0\n  engine reset count: 0\n`, >= 35 bytes) exceed `TASK_COMM_LEN - 1` (15 bytes), and VMA contents are ASCII85-encoded (`intel_gpu_error_print_vma`, `i915_gpu_error.c:613-645`, printable `[!-u]` without spaces or newlines inside lines). Still, relying on `TASK_COMM_LEN == 16` as the security boundary is fragile if `comm` length ever changes.
- `xe` (`units/qubes-virtgpu-launch:933-948`): Safe. `XE_HEAD.match(data)` is anchored at byte 0 and stops at `Process: `; `Reason:` comes solely from fixed kernel format strings (`xe_guc_submit.c:1627, 1651`).
- `nouveau` (`units/qubes-virtgpu-launch:956-986`): Safe. Patch `0126` emits no user-chosen strings, and `parse_nouveau()` matches contiguously from byte 0 to `len(data)`.

### Q3. With `enforce_isolation` 1 to 3 on Linux 7.3.7, can one client's work still run on the gfx or compute rings while another client's job runs?

**Mostly serialized across GFX/COMPUTE rings when active on 7.3.7, with specific caveats:**

- Cross-ring vs same-ring serialization: `amdgpu_device_enforce_isolation()` (`amdgpu_device.c:6683-6762`) serializes different `f->owner` (`vm`) submissions across `AMDGPU_RING_TYPE_GFX` and `AMDGPU_RING_TYPE_COMPUTE` per partition. Across different rings (e.g., `comp_1.0.0` vs `gfx_0.0.0`), `amdgpu_sync_peek_fence(&isolation->prev, ring)` (`amdgpu_sync.c:316-347`) returns the previous client's `finished` fence, blocking submission until the prior client's job finishes in hardware. On the same ring, `amdgpu_sync_peek_fence()` only waits for `s_fence->scheduled`, pipelining FIFO behind the prior job in hardware (while `drm_sched` times only the head job on `pending_list`).
- Gang submits (`amdgpu_job.c:398-406`, `amdgpu_device.c:6731-6736`): `amdgpu_device_switch_gang()` runs before `amdgpu_device_enforce_isolation()`, and non-gang owner switches wait on `amdgpu_device_get_gang(adev)`, preventing gang interleaving across clients.
- OOM fail-open in `amdgpu_device_enforce_isolation()` (`amdgpu_device.c:6752-6754`): If `amdgpu_sync_fence(&isolation->active, &f->finished, GFP_NOWAIT)` returns `-ENOMEM`, the kernel logs a warning and proceeds without tracking that fence; the next client on another ring will not wait for that job.
- `user_queue = -1`: Verified on Linux 7.3.7 (`gfx_v11_0.c:5382-5388`, `gfx_v12_0.c:3980-3986`, `gfx_v12_1.c:3259-3264`, `sdma_v6_0.c:1278`, `sdma_v7_0.c:1261`) that `-1` sets `disable_uq = true`, leaving `adev->userq_funcs[]` NULL and `amdgpu_userq_enabled()` false. However, `-1` means `"auto"` upstream and can flip on future kernels (`F-20`).
- MES: `amdgpu_mes_update_enforce_isolation()` (`amdgpu_mes.c:911-926`) only enables MES isolation for mode `1` (`AMDGPU_ENFORCE_ISOLATION_ENABLE`) when `enable_mes && enable_cleaner_shader`; modes `2` and `3` pass `false` to MES, though kernel rings still serialize in `amdgpu_device_enforce_isolation()` while user queues and `/dev/kfd` are disabled/blocked.
- Kernel/pre-isolation jobs (`amdgpu_device.c:6709`): Any job with `job->enforce_isolation == false` (kernel jobs other than cleaner-shader jobs, or any client job submitted while `enforce_isolation` was still `0` due to `F-07`) shares the sentinel owner `(void *)~0l` rather than its `vm`.
- Non-GFX/COMPUTE rings: `amdgpu_device_enforce_isolation()` returns `NULL` immediately for `SDMA`, `VCN`, `JPEG`, etc. (`amdgpu_device.c:6697-6699`), relying entirely on `parse_amdgpu()` detecting other busy rings - which is undermined by `F-04`.

### Q4. Does a ring that appears in the dump's ring list without unfinished jobs ever hide one that has them? Can a busy ring be missing from the list?

**Yes - a busy ring can be missing from the list, and `parse_amdgpu()` fails open (`F-04`).**

- `GFP_NOWAIT` allocation failure (`amdgpu_dev_coredump.c:609-612`): `coredump->rings = kvzalloc_objs(struct amdgpu_coredump_ring, ring_count, GFP_NOWAIT)`. If this atomic allocation fails under memory pressure, `coredump->rings == NULL` and `coredump->num_rings == 0`, so `Ring buffer information` lists zero rings. `parse_amdgpu()` (`units/qubes-virtgpu-launch:919-925`) computes `set(AMDGPU_RING.findall(data)) - {timed_out[0]}` without checking that `timed_out[0]` is present; an empty ring list produces `busy == []` and blames the listed owner (reproduced directly).
- Two-pass TOCTOU truncation (`amdgpu_dev_coredump.c:599-634`): Loop 1 counts `ring_count` where `last_seq != sync_seq` (or `coredump->ring == ring`), allocates `ring_count` entries, and Loop 2 stops at `idx < ring_count`. If another ring (e.g., `sdma0`) gets a submission between Loop 1 and Loop 2, Loop 2 silently omits it because `coredump->ring` (even if its fence already signalled) and earlier rings fill the `ring_count` slots.
- Pre-capture completion race (`amdgpu_job.c:112`, `amdgpu_dev_coredump.c:603`): If attacker A's job on `sdma0` or `vcn` stalls the GPU or memory bus long enough to push B's `gfx_0.0.0` job past its 2 s timeout, and A's `sdma0` job completes milliseconds before `amdgpu_coredump()` inspects `last_seq == sync_seq`, `sdma0` is absent from the dump.
- Size cap: `AMDGPU_CORE_DUMP_SIZE_MAX` is 256 MiB (`amdgpu_dev_coredump.c:44`), larger than the observer's `DUMP_MAX` (64 MiB, `units/qubes-virtgpu-launch:227`), so dumps >= 64 MiB are rejected by `len(data) >= DUMP_MAX` before parsing.

### Q5. Do nouveau's kills of one recovery always land within the one-second window, on GSP-RM and on older firmware paths?

**No - neither under adversarial timing nor on multi-second non-GSP recoveries (`F-01`, BLOCKER).**

- Adversarial fixed-window boundary split: `nouveau_channel_kill_report()` (`nouveau_chan.c:106-109`) schedules `drm->kills.work` for `HZ` (1 s) only when `drm->kills.count == 0`. It is a fixed cutoff from the first kill, not a sliding quiet-period timer and not tied to recovery completion. A compromised server A can trigger a kill on its own channel `C1` at `t = 0.000s` (learning the exact timestamp when `C1`'s fence returns `-ENODEV`), wait ~995 ms, and trigger a recovery-causing fault on `C2` at `t = 0.995s` so `C2`'s kill lands in Dump 1 (`t = 1.000s`) and innocent qube B's collateral kill lands in Dump 2 (`t = 1.002s`, emitted at `t = 2.002s` as `channels killed: 1`, owner B alone) -> observer blocks innocent qube B. Worse, if A killed 9+ channels in Dump 1, Dump 1 does not even block A.
- Non-GSP recovery durations: `nvkm_runl_rc()` (`nvkm/engine/fifo/runl.c:92`) waits up to 2000 ms (`nvkm_msec(device, 2000, runq->func->idle(runq))`) per `runq`, and `nvkm_runl_preempt_wait()` (`runl.c:251`) waits up to `timeout.chan_msec` (2000 ms). When an IRQ handler calls `nvkm_chan_error()` directly (`gf100.c:343`, `gv100.c:158`, `ga100.c:205, 244`) and recovery work (`nvkm_runl_rc`) kills other channels after waiting for runq idle or across runlists, a single recovery can span > 1 second.
- GSP-RM (`r535/fifo.c:361-375`): Each killed channel arrives as an asynchronous `NV_VGPU_MSG_EVENT_RC_TRIGGERED` RPC message from GSP firmware; there is no barrier marking start/end of a recovery event, so heavy GR reset delays or a pre-armed 1 s window readily split a single recovery across two dumps.

### Q6. Is it safe for `nouveau_channel_kill_report()` to run from interrupt context, and for `nouveau_channel_kills_fini()` to run at the end of `nouveau_drm_device_fini()`?

**IRQ context is safe (modulo an allocation-time data race), but teardown has a kernel UAF on init-failure paths and leaks unread devcoredumps on unbind (`F-08`, `F-09`, `F-15`).**

- Interrupt context (`nouveau_chan.c:99-118`): `spin_lock_irqsave(&drm->kills.lock, flags)` is a leaf lock (no sleeping, no allocations, no nested nvkm calls), and `ktime_get_ts64()` + `schedule_delayed_work()` are hard-IRQ safe. However, `nouveau_channel_new()` arms `chan->kill` (`nouveau_chan.c:460-464`) before `nouveau_abi16_ioctl_channel_alloc()` writes `chan->chan->owner` (`nouveau_abi16.c:445`), creating a concurrent read/write data race (`F-09`).
- Normal teardown (`nouveau_drm.c:606-633`): `nouveau_accel_fini(drm)`, all `nouveau_abi16_fini()` (`drm_sched_entity_kill` -> `nouveau_sched_destroy` -> `nouveau_channel_del` -> `nvif_event_dtor(&chan->kill)`), and `nouveau_cli_fini(&drm->client)` all finish before `nouveau_channel_kills_fini(drm)` runs `cancel_delayed_work_sync(&drm->kills.work)` at line 631, and `drm->dev` is still alive (`drm_dev_put` happens later in `nouveau_drm_device_del`).
- Init-failure UAF (`F-08`, HIGH): `nouveau_drm_device_init()` initializes `kills` at `nouveau_drm.c:647` and starts internal channels in `nouveau_accel_init(drm)` at line 674. If `nouveau_display_create()` (line 676) or `nouveau_display_init()` (line 681) fails, the `fail_dispinit` / `fail_dispctor` error labels (`nouveau_drm.c:708-721`) destroy `drm->sched_wq` and free `drm` via `nouveau_drm_device_del()` without calling `nouveau_channel_kills_fini(drm)`, leaving a pending delayed work pointing into freed `drm`.
- Missing `dev_coredump_put()` (`F-15`, MEDIUM): `nouveau_channel_kills_fini()` does not call `dev_coredump_put(drm->dev->dev)`, leaving an unread devcoredump attached to `&pdev->dev` across driver unbind/rebind for up to 5 minutes.

### Q7. Can turning on `enforce_isolation` at observer start break dom0's own display or compute use, or race amdgpu's probe?

**Yes - it races `amdgpu`'s probe at boot (`F-07`, HIGH), while dom0 display/compute impact is latency-only rather than functional breakage.**

- Boot/probe race (`F-07`): `qubes-virtgpu-observer.service` has no ordering dependency on DRM device probe completion, and `observe()` calls `isolate_amdgpu()` only once at startup (`units/qubes-virtgpu-launch:1475`), never on DRM `add` uevents or before server starts. If `amdgpu` finishes probing after the observer starts (or after rebind/hotplug/partition switch), `enforce_isolation` stays `0` and `amdgpu_device_check()` silently disables `#8982` blocking for the rest of the boot.
- Multi-partition GPUs: `amdgpu_gfx_get_enforce_isolation()` (`amdgpu_gfx.c:1936-1945`) prints space-separated values and `amdgpu_gfx_set_enforce_isolation()` (`amdgpu_gfx.c:1977-2005`) parses space-separated values for all `num_xcps` partitions, matching `b" ".join(b"1" for _ in modes)`. However, a later partition-mode change can reset `enforce_isolation` without the observer re-enabling it.
- Dom0 display/compute impact: Mode `1` (`AMDGPU_ENFORCE_ISOLATION_ENABLE`) serializes GFX/COMPUTE across processes and runs the cleaner shader only when `adev->gfx.enable_cleaner_shader && ring->funcs->emit_cleaner_shader` (`amdgpu_vm.c:828-831`), so GPUs without cleaner-shader support do not fail. Dom0 Xorg/compositor submissions will wait behind an active qube's GFX/compute job (up to the 2 s timeout on hang), and dom0 KFD/ROCm compute workloads are time-sliced in 1-second slices (`GFX_SLICE_PERIOD_MS`, `amdgpu_gfx.c:2648`).

### Q8. Does the notifier's rate limit or value filter drop a block the user must hear about, or let anything other than the observer's block reach the screen?

**Both have concrete gaps (`F-13`, `F-17`).**

- Dropped blocks:
  1. `Notifier.feature_set()` (`units/qubes-virtgpu-notify:80-91`) updates `self.last[qube]` inside `self.due(qube)` before `notify-send` executes asynchronously in a background thread. If `notify-send` fails (e.g., notification daemon not started yet at login or missing `DISPLAY`/`DBUS_SESSION_BUS_ADDRESS` in `systemd --user`), the user never sees a notification, yet the next 5 minutes of blocks for that qube are dropped.
  2. `gpu-hang-alarm` uses one shared `"dom0"` rate-limit bucket and identical text (`"The GPU hung more than once"`) for two distinct alarms (3 unattributed hangs in 10 min vs 2 different qubes blamed within 60 s), so the second alarm type is suppressed if it occurs within 5 minutes of the first.
  3. Re-blocking within 5 minutes after a user manually unblocks a qube is suppressed (intentional per `#8963` and `HANDOFF.md` Case A6, though worth confirming with UX expectations).
- Non-observer values reaching the screen:
  1. `gpu-blocked` is tightly filtered by `QUBE_NAME` (`[a-zA-Z][a-zA-Z0-9_.-]{0,30}`), `qube != "dom0"`, and `OBSERVER_BLOCK` (only minor regex laxness: `[0-9:]{8}` matches `T::::::::Z`). Zero shell or Pango injection via `qube`.
  2. `gpu-hang-alarm` (`units/qubes-virtgpu-notify:94`) performs no value-format validation (`if qube != "dom0" or not value`), allowing any non-empty string set on dom0's `gpu-hang-alarm` to trigger the alert.

---

## Detailed Findings

### BLOCKER

#### `F-01` [BLOCKER] Nouveau fixed 1-second dump window allows deterministic cross-qube framing (window-boundary split) and trivial >8-channel `#8982` bypass

- Location:
  - `patches/kernel/0126-drm-nouveau-write-a-devcoredump-when-channels-are-ki.patch` (`drivers/gpu/drm/nouveau/nouveau_chan.c:51-83, 99-118`; `drivers/gpu/drm/nouveau/nouveau_drv.h:279-290`)
  - `units/qubes-virtgpu-launch:965-986` (`parse_nouveau`)
- Exploit / failure scenario:
  1. Cross-qube framing (window-boundary split): `nouveau_channel_kill_report()` calls `schedule_delayed_work(&drm->kills.work, HZ)` only when `drm->kills.count == 0` (lines 106-109). This creates a fixed 1.000 s cutoff from the first kill rather than a sliding quiet window or recovery-scoped transaction.
     - Compromised server A creates channels `C1..C10`.
     - At `t = 0.000s`, A kills `C1..C9` (via faults or timeouts). `drm->kills.count` transitions `0 -> 9` (> 8 cap) and arms `drm->kills.work` for `t = 1.000s`. A observes the exact kill timestamp via `-ENODEV` on `C1`'s fence.
     - At `t = ~0.995s`, A triggers a GR fault on `C10` that forces GSP-RM/nvkm to kill `C10` and collateral-kill innocent qube B's channel `C_B`.
     - `C10`'s kill arrives at `t = 0.999s` -> Dump 1 (`t = 1.000s`) reports `channels killed: 10` with 8 channels listed. `parse_nouveau()` rejects Dump 1 (`10 channels killed, 8 of them named`), so A is not even blocked, and the observer immediately frees Dump 1 (`< 10 ms` via uevent).
     - `C_B`'s collateral kill arrives at `t = 1.002s` (after Dump 1 reset `drm->kills.count = 0` at `t = 1.000s`) -> starts Dump 2 alone.
     - Dump 2 (`t = 2.002s`) emits `channels killed: 1` and `channel <C_B> error owner: <B>`. `parse_nouveau()` accepts Dump 2 and blocks innocent qube B.
  2. Non-adversarial split: On non-GSP GPUs (`nvkm/engine/fifo/runl.c:92, 251`), runlist recovery waits up to 2000 ms for runq idle/preempt, exceeding the 1 s window naturally and splitting one recovery across two dumps.
  3. Self-evasion bypass (`#8982`): Because `drm->kills.chan` holds only 8 entries (`nouveau_drv.h:289`) and `parse_nouveau()` rejects any dump with `len(killed) != int(head[3])`, a compromised server A can bypass `#8982` on its own faults simply by opening 9 channels and killing all 9 within 1 s.
- Fix requirement:
  1. Replace the fixed 1 s deadline with a sliding quiet-period timer (`mod_delayed_work(system_wq, &drm->kills.work, ...)` on every kill, using a quiet period >= 2.5 s matching `timeout.chan_msec`, or pass GSP-RM `exceptType` and recovery boundaries from nvkm so collateral kills are explicitly distinguished).
  2. Deduplicate kills by unique `drm_task_id` owner in `drm->kills` (tracking per-owner `has_error` / `has_timeout` flags and kill count rather than capping total channel kills at 8) so killing 9 channels of the same owner A never overflows the dump or evades blocking A, while any kill of a second owner B is always preserved.
  3. In the observer, refuse single-owner nouveau blames if another nouveau dump occurred within a cooldown overlap window (e.g., 5 s) of the dump timestamp.

---

### HIGH

#### `F-02` [HIGH] Universal `#8982` GPU-blocking bypass via `fork()` across all four drivers (`amdgpu`, `i915`, `xe`, `nouveau`)

- Location:
  - `units/qubes-virtgpu-launch:721-739` (`server_started`), `1242-1256` (`Observer.attribute`)
  - `units/qubes-virtgpu-host@.service:54, 66-91`
- Exploit / failure scenario:
  - `server_started` records only `(main_pid, start_ticks, uid)` of `MAINPID`. `Observer.attribute()` matches exclusively `run_owner(run) == (tgid, start // NSEC_PER_TICK, uid)`.
  - `qubes-virtgpu-host@.service` sets `TasksMax=512`, `SupplementaryGroups=render`, `DeviceAllow=/dev/dri/qubes-virtgpu-render rw`, and imposes no seccomp filter blocking `fork`/`vfork`/`clone` (without `CLONE_THREAD`).
  - A compromised server calls `fork()`. The child gets a new `tgid` and `start_boottime`, inherits render-node access and the unit's dynamic UID, opens `/dev/dri/qubes-virtgpu-render` (or uses the inherited fd on `amdgpu`/`i915`/`nouveau`), and repeatedly hangs the GPU.
  - Every kernel hang record emits the child's `(tgid, start_boottime, uid)`, which matches 0 runs in `all_runs()`. The observer logs `is the server of 0 runs: blocks nobody`, never kills the server, and never sets `gpu-blocked`, enabling indefinite GPU DoS by a compromised server on all four GPU vendors.
- Fix requirement:
  - Block process creation inside `qubes-virtgpu-host` (seccomp filter rejecting `fork`, `vfork`, and `clone`/`clone3` without `CLONE_THREAD`), and/or extend `struct drm_task_id` with the kernel-assigned default cgroup ID (`cgroup_id(task_dfl_cgroup(task))`, recorded by `server_started` from the unit's cgroup) so any descendant process in the unit's cgroup is still unambiguously attributed to that server run.

#### `F-03` [HIGH] `amdgpu` 14-byte `prctl(PR_SET_NAME, "\nring name: x\n")` injects a fake busy ring and bypasses `#8982` blocking (reproduced)

- Location:
  - `units/qubes-virtgpu-launch:903, 916-925` (`AMDGPU_RING`, `parse_amdgpu`)
  - `patches/kernel/0123-drm-amdgpu-name-the-owner-of-a-hung-job-in-the-cored.patch` (`drivers/gpu/drm/amd/amdgpu/amdgpu_dev_coredump.c:369-374`)
- Exploit / failure scenario:
  - `amdgpu_devcoredump_format()` prints `process_name` and `task.comm` verbatim with `%s` (unescaped). `__set_task_comm()` (`fs/exec.c:1098-1105`) accepts up to 15 arbitrary non-NUL bytes including `\n`.
  - `parse_amdgpu()` runs `AMDGPU_RING.findall(data)` over the entire `data` buffer rather than only after `\nRing buffer information\n`.
  - A compromised server on `amdgpu` calls `prctl(PR_SET_NAME, "\nring name: x\n")` (14 bytes <= 15). When its GPU job hangs, `AMDGPU_RING.findall(data)` extracts `b"x"` alongside `b"gfx_0.0.0"`, causing `parse_amdgpu()` to raise `RecordError("other rings had unfinished jobs: x")` and block nobody.
  - Reproduced directly on `<lab-host>` against `units/qubes-virtgpu-launch`: `fixtures.amdgpu_dump(1000.5, A.owner(TICK), comm=b"\nring name: x\n")` caused `launch.parse_amdgpu(dump)` to raise `RecordError: other rings had unfinished jobs: x`.
- Fix requirement:
  - Anchor ring parsing strictly to the `\nRing buffer information\n` section (require `b"\nRing buffer information\n"` to appear exactly once after `AMDGPU_TIMED_OUT`, and run `AMDGPU_RING.findall()` only on the slice after `\nRing buffer information\n`).
  - Also anchor `AMDGPU_TIMED_OUT` after `\nSOC Information\n` (or emit busy-ring status before `process_name:` in patch `0123`, see `F-04`).

#### `F-04` [HIGH] `amdgpu` `parse_amdgpu()` fails open when `coredump->rings` fails to allocate (`GFP_NOWAIT`) or drops a busy ring (reproduced)

- Location:
  - `drivers/gpu/drm/amd/amdgpu/amdgpu_dev_coredump.c:598-634, 445-471`
  - `units/qubes-virtgpu-launch:916-925` (`parse_amdgpu`)
- Exploit / failure scenario:
  - In `amdgpu_coredump()`, `coredump->rings` is allocated with `GFP_NOWAIT` (`amdgpu_dev_coredump.c:610-611`). If allocation fails under memory pressure, `coredump->rings` is `NULL` and `coredump->num_rings` is `0`, so `Ring buffer information\n` contains zero `ring name:` lines - hiding all other busy rings (such as `sdma0`).
  - Additionally, between Loop 1 (lines 599-608) and Loop 2 (lines 613-633), a ring that becomes busy after `ring_count` was computed is silently dropped by `idx < ring_count`.
  - In `units/qubes-virtgpu-launch:919-925`, `parse_amdgpu()` computes `set(AMDGPU_RING.findall(data)) - {timed_out[0]}` without verifying that `Ring buffer information\n` exists and contains `timed_out[0]`. When `coredump->rings == NULL`, `AMDGPU_RING.findall(data)` is `[]`, `busy` is `[]`, and `parse_amdgpu()` fails open and blames the listed owner.
  - Reproduced directly on `<lab-host>` against `units/qubes-virtgpu-launch`: an amdgpu dump with empty `Ring buffer information` returned `(1000.5, (4100, 500001234567, 61200))` instead of raising `RecordError`.
- Fix requirement:
  1. In `parse_amdgpu()`, require `b"\nRing buffer information\n"` to be present and require `timed_out[0] in found_rings` (failing closed with `RecordError` otherwise).
  2. In patch `0123` (`amdgpu_dev_coredump.c`), emit an explicit kernel-generated busy-ring summary before `process_name:` (computed directly over `adev->num_rings` without `GFP_NOWAIT` ring-buffer array allocation) so the observer never relies on `GFP_NOWAIT` ring dumps or parses after user-controlled strings.

#### `F-05` [HIGH] `xe_device_check()` fails open when sysfs is missing, unreadable, or returns zero engines (reproduced)

- Location:
  - `units/qubes-virtgpu-launch:1013-1036` (`intel_compute_check`, `i915_device_check`, `xe_device_check`)
- Exploit / failure scenario:
  - `xe_device_check()` uses `glob.glob(os.path.join(device, "tile*", "gt*", "engines", "*"))`. `glob.glob()` suppresses all `OSError`s (`ENOENT`, `EACCES`, device unbind race) and returns `[]`.
  - `intel_compute_check([])` returns `None` ("no compute engines - safe to blame"), so `xe_device_check()` fails open on any sysfs lookup failure or layout change, allowing a CCS-equipped `xe` GPU to blame innocent qubes.
  - Similarly, `i915_device_check()` catches `OSError` on `os.listdir(card/engine)` but still returns `None` if `engine/` exists and is empty.
  - Reproduced directly on `<lab-host>`: `launch.xe_device_check("/nonexistent/sysfs/device")` returned `None`.
- Fix requirement:
  - In `intel_compute_check(engines)`, materialize `engines = list(engines)` and fail closed if `not engines` (return `"no engines found"`). In `xe_device_check(device)`, verify `os.path.isdir(device)` and that at least one engine directory was found. Add unit tests for missing/empty sysfs directories on both `xe` and `i915`.

#### `F-06` [HIGH] `Observer.flush()` head-of-line blocks permanently on `QubesVMNotFoundError` (e.g., destroyed DispVM), disabling `#8982` host-wide

- Location:
  - `units/qubes-virtgpu-launch:573-590` (`set_feature`), `1321-1323` (`Observer.blame`), `1354-1363` (`Observer.flush`)
- Exploit / failure scenario:
  - When a disposable VM hangs the GPU and exits/is destroyed before `Observer.flush()` calls `set_feature("uuid:<disp-uuid>", "gpu-blocked", ...)`, `qubesd` permanently rejects the Admin API call with `QubesVMNotFoundError` (`reply` does not start with `b"0\x00"`).
  - `set_feature()` raises `LaunchError`. `Observer.flush()` catches `(LaunchError, OSError)`, logs it, and returns without popping `self.pending[0]`.
  - On every `TICK` (0.25 s, 4 times/second forever), `Observer.flush()` retries the deleted DispVM at `self.pending[0]`, fails again, spams the journal, and never delivers `self.pending[1:]`. Every subsequent `gpu-blocked` verdict for any other qube and every `gpu-hang-alarm` is permanently stuck until `qubes-virtgpu-observer.service` is restarted (which discards `self.pending`).
- Fix requirement:
  - Distinguish permanent `qubesd` refusals (`QubesVMNotFoundError`, `QubesNoSuchPropertyError`, etc. in `reply`) from transient transport/socket errors (`OSError`, timeout): log and drop permanent VM-not-found errors so the queue advances, and bound retries or rotate failing items instead of stalling the entire queue. Add unit tests in `test_observer.py` for `flush()` with permanent and transient failures.

#### `F-07` [HIGH] `isolate_amdgpu()` runs only once at observer startup with no DRM readiness ordering or uevent hook, silently disabling `enforce_isolation` and `#8982` on boot-probe race

- Location:
  - `units/qubes-virtgpu-launch:1437-1486` (`isolate_amdgpu`, `observe`)
  - `units/qubes-virtgpu-observer.service:7-17`
- Exploit / failure scenario:
  - `qubes-virtgpu-observer.service` has no `After=` dependency on DRM device readiness (`systemd-udev-settle.service` or render-node `.device` unit), and `observe()` calls `isolate_amdgpu()` only once before `READY=1` (line 1475).
  - If `qubes-virtgpu-observer.service` starts before `amdgpu` finishes probing (common on boot during GPU firmware load/modesetting) or if an `amdgpu` device is rebound/hotplugged or switches compute partitions later, `isolate_amdgpu()` sees no device (or never re-runs), leaves `enforce_isolation` at `0`, and `amdgpu_device_check()` then rejects every amdgpu hang for the entire boot (`blocks nobody`).
- Fix requirement:
  - Enable `enforce_isolation` via a udev rule / module parameter (`amdgpu.enforce_isolation=1`) AND re-run `isolate_amdgpu()` inside `observe()` whenever a DRM `add`/`bind` uevent arrives, plus check/enable before starting a server if an `amdgpu` card is still at `0`.

#### `F-08` [HIGH] Kernel UAF on `nouveau_drm_device_init()` failure paths (`nouveau_channel_kills_fini()` missing in `fail_*` labels)

- Location:
  - `patches/kernel/0126-drm-nouveau-write-a-devcoredump-when-channels-are-ki.patch` (`drivers/gpu/drm/nouveau/nouveau_drm.c:647, 674-685, 708-721`)
- Exploit / failure scenario:
  - `nouveau_drm_device_init()` calls `nouveau_channel_kills_init(drm)` at line 647 and `nouveau_accel_init(drm)` at line 674 (which creates internal channels `drm->channel` and `drm->cechan` with armed `chan->kill` events).
  - If `nouveau_display_create()` (line 676) or `nouveau_display_init()` (line 681) fails, execution jumps to `fail_dispctor` / `fail_dispinit` -> `nouveau_accel_fini(drm)` -> `nouveau_cli_fini(&drm->client)` -> `fail_wq` -> `destroy_workqueue(drm->sched_wq)` and returns without calling `nouveau_channel_kills_fini(drm)`.
  - `nouveau_drm_probe()` then calls `nouveau_drm_device_del(drm)`, freeing `drm`. If an internal channel kill occurred during `nouveau_accel_init()` / display init, `drm->kills.work` fires up to 1 s later on freed `drm` -> kernel UAF.
- Fix requirement:
  - Call `nouveau_channel_kills_fini(drm)` in `nouveau_drm_device_init()`'s error unwind path right after `nouveau_cli_fini(&drm->client)` before `fail_wq:`, mirroring `nouveau_drm_device_fini()`.

---

### MEDIUM

#### `F-09` [MEDIUM] Data race in `nouveau_abi16_ioctl_channel_alloc()`: `chan->kill` event is armed before `chan->chan->owner` is initialized

- Location:
  - `patches/kernel/0126-drm-nouveau-write-a-devcoredump-when-channels-are-ki.patch` (`drivers/gpu/drm/nouveau/nouveau_abi16.c:440-445`)
  - `drivers/gpu/drm/nouveau/nouveau_chan.c:460-464, 584-595`
- Exploit / failure scenario:
  - `nouveau_channel_new()` -> `nouveau_channel_init()` registers and enables `chan->kill` (`nvif_event_ctor` + `nvif_event_allow`) before returning to `nouveau_abi16_ioctl_channel_alloc()`, which only then calls `drm_task_id_init(&chan->chan->owner, current)` at line 445.
  - A channel kill interrupt arriving during that window reads `chan->owner` in `nouveau_channel_kill_report()` without synchronization concurrently with `drm_task_id_init()`, producing zeroed or torn owner fields.
- Fix requirement:
  - Initialize `chan->owner` before `nvif_event_ctor(&chan->kill)` (e.g., pass `owner` / `userspace` into `nouveau_channel_new()` or initialize in `nouveau_channel_prep()` when `cli != &drm->client`).

#### `F-10` [MEDIUM] Unlocked concurrent data race on `vm->task_info->id` between `amdgpu_vm_set_task_info()` and `amdgpu_coredump()`

- Location:
  - `patches/kernel/0123-drm-amdgpu-name-the-owner-of-a-hung-job-in-the-cored.patch` (`drivers/gpu/drm/amd/amdgpu/amdgpu_vm.c:2579-2595`, `drivers/gpu/drm/amd/amdgpu/amdgpu_dev_coredump.c:575-582`)
- Exploit / failure scenario:
  - `amdgpu_vm_set_task_info()` writes all 3 fields (`tgid`, `uid`, `start_boottime`) of `vm->task_info->id` without locking on every `amdgpu_cs_ioctl()`, while `amdgpu_coredump()` executes a plain struct copy `coredump->reset_task_info = *ti;` without locking.
  - This is a KCSAN data race on concurrent submissions during a hang; if two processes share an `amdgpu` fd (e.g., after `fork()`), concurrent submission + coredump can tear `id` across the two processes, and a child submission overwrites the parent's `id` on an in-flight hang.
- Fix requirement:
  - Protect `vm->task_info` updates/copies with a `seqlock_t` or `spinlock_t`, or snapshot the immutable opener `drm_task_id` once in `amdgpu_vm_create_task_info()` at `open()`, matching `xe_file_open()`.

#### `F-11` [MEDIUM] `parse_xe()` does not check for concurrent work on other GT engines or GuC schedule-disable timeouts

- Location:
  - `units/qubes-virtgpu-launch:933-948` (`XE_HEAD`, `parse_xe`)
  - `drivers/gpu/drm/xe/xe_guc_submit.c:1627-1655`
- Exploit / failure scenario:
  - Unlike `i915` (which requires all captured engines to belong to one owner) and `amdgpu` (which rejects dumps with other busy rings), `parse_xe()` checks only `Owner:` and `Uptime:` and accepts any `Reason: [^\n]*`.
  - On a CCS-less `xe` GPU (with `rcs` + `bcs`/`vcs`/`vecs`), if client A stalls GuC or another engine on the same GT and client B's queue hits `"Schedule disable failed to respond"` (`xe_guc_submit.c:1627`) or times out first, `xe_devcoredump()` captures only B's `q->vm->xef->owner`, and `parse_xe()` blames innocent B.
- Fix requirement:
  - Reject `Reason: Schedule disable failed to respond...` and require kernel-side reporting of all active exec queues/engines on the GT before enabling single-qube blocking on `xe`, or refuse single-qube blocking on `xe` until multi-engine active-context attribution is added.

#### `F-12` [MEDIUM] `server_started` has a `/proc/<pid>` TOCTOU between `process_start()` and `process_uid()` and skips `MainPID`/`InvocationID` verification

- Location:
  - `units/qubes-virtgpu-launch:702-745` (`server_started`), compare with `1146-1168` (`kill_run`)
- Exploit / failure scenario:
  - `server_started` reads `/proc/<pid>/stat` (`process_start(pid)`) and then `/proc/<pid>/status` (`process_uid(pid)`) as two separate path opens without holding a `pidfd` or checking `unit_properties(unit, "InvocationID", "MainPID")`.
  - If `qubes-virtgpu-host` crashes immediately after sending `READY=1` before `ExecStartPost=+` runs and `pid` is recycled, `server_started` can mix `(start_ticks, uid)` across two processes or record an unrelated process as the run's server.
- Fix requirement:
  - Mirror `kill_run()`: open `os.pidfd_open(pid)`, verify `unit_properties(unit, "InvocationID", "MainPID")` matches `(started, str(pid))`, read `start_ticks` and `uid`, and re-verify `process_start(pid) == start_ticks` before writing the run record.

#### `F-13` [MEDIUM] `qubes-virtgpu-notify` lacks root-refusal checks, bounds on `self.last` / concurrent `notify-send --action` threads (no timeout), and `Popen` reaping/error handling

- Location:
  - `units/qubes-virtgpu-notify:61-69, 107-146, 160-171`
  - `units/qubes-virtgpu-notify.service:5-13`
- Exploit / failure scenario:
  1. No runtime/unit root refusal: Despite the docstring ("never as root"), neither `qubes-virtgpu-notify` (`os.geteuid() == 0`) nor `qubes-virtgpu-notify.service` (`ConditionUser=!root`) enforces refusing to run as UID 0.
  2. Unbounded `self.last` dict (lines 61-69): Expired entries (`now - ts >= RATE_LIMIT`) are never pruned, so disposable VMs (`dispNNNN`) grow `self.last` indefinitely over a long session.
  3. Unbounded hanging threads/subprocesses (lines 120-146): `notify-send --action=...` blocks until the notification is dismissed (or indefinitely if the notification daemon persists notifications or stalls). `subprocess.run(argv, ...)` has no `timeout=`, and each notification spawns a new unbounded `threading.Thread`, leaking threads and `notify-send` processes.
  4. Zombie `qubes-virtgpu-manager` + unhandled `OSError` (lines 138-144): `subprocess.Popen([MANAGER], ...)` is neither wrapped in `try/except OSError` nor reaped, leaving zombie processes until `qubes-virtgpu-notify` exits or crashing the worker thread with a traceback if `qubes-virtgpu-manager` is uninstalled.
- Fix requirement:
  - Add `ConditionUser=!root` to `qubes-virtgpu-notify.service` and `if os.geteuid() == 0: return 1` in `main()`.
  - Prune expired entries from `self.last` on each `due()` call (and cap dict size as defense-in-depth).
  - Add a bounded `timeout` (e.g. `timeout=300`) to `subprocess.run(argv, ...)` and bound concurrent notification threads (e.g. `threading.Semaphore(8)`).
  - Catch `OSError` around launching `MANAGER` and reap or launch via `systemd --user` transient unit (see `F-14`).

#### `F-14` [MEDIUM] `qubes-virtgpu-notify` launches `qubes-virtgpu-manager` inside its own sandboxed user service cgroup

- Location:
  - `units/qubes-virtgpu-notify:138-144`
  - `units/qubes-virtgpu-notify.service:17-27`
- Exploit / failure scenario:
  - `subprocess.Popen(["qubes-virtgpu-manager"], start_new_session=True)` inherits `qubes-virtgpu-notify.service`'s cgroup (`KillMode=control-group` default) and all its security directives (`NoNewPrivileges=yes`, `RestrictAddressFamilies=AF_UNIX`, `RestrictNamespaces=yes`, `RestrictSUIDSGID=yes`, `MemoryDenyWriteExecute=yes`, `SystemCallFilter=@system-service`, `UMask=0077`).
  - (We verified on Fedora 41 that `gi.repository.Gtk` / `GLib` closures do load under `PR_SET_MDWE` due to static libffi trampolines, so GTK3 import itself does not immediately fail.) However, `qubes-virtgpu-manager` launches `qvm-run`, `qvm-clone`, `qvm-create`, `qvm-pci`, and `qubes-virtgpu-setup-template`. Any restart/stop of `qubes-virtgpu-notify.service` kills the user's open `qubes-virtgpu-manager` window and aborts in-flight `qvm-clone`/`qubes-virtgpu-setup-template` commands, and `UMask=0077` / `NoNewPrivileges=yes` / `RestrictAddressFamilies=AF_UNIX` propagate into every tool spawned by the manager.
- Fix requirement:
  - Launch `qubes-virtgpu-manager` via `systemd-run --user --scope --quiet -- /usr/bin/qubes-virtgpu-manager` (or `gtk-launch qubes-virtgpu-manager.desktop` / D-Bus `StartTransientUnit`) so the GUI runs in its own session scope outside `qubes-virtgpu-notify.service`'s cgroup and seccomp sandbox, and wait on the short-lived launcher process so no zombie remains.

#### `F-15` [MEDIUM] Missing `dev_coredump_put()` on `nouveau` teardown

- Location:
  - `patches/kernel/0126-drm-nouveau-write-a-devcoredump-when-channels-are-ki.patch` (`drivers/gpu/drm/nouveau/nouveau_chan.c:92-96`)
- Exploit / failure scenario:
  - `nouveau_channel_kills_fini()` cancels `drm->kills.work` but never calls `dev_coredump_put(drm->dev->dev)`. If a devcoredump was emitted shortly before module unload or PCI unbind and not yet read/freed, it stays attached to `&pdev->dev` for up to 5 minutes (`DEVCD_TIMEOUT`), silently dropping any new devcoredump created after driver rebind (`dev_coredumpm_timeout` discards dumps when one already exists for `dev`).
- Fix requirement:
  - Call `dev_coredump_put(drm->dev->dev)` after `cancel_delayed_work_sync(&drm->kills.work)` in `nouveau_channel_kills_fini()`.

#### `F-16` [MEDIUM] Test and mutant suite gaps miss multiple real framing and bypass vectors

- Location:
  - `tests/test_framing.py`, `tests/test_observer.py`, `tests/test_notify.py`, `tests/mutants.py`, `tests/contract/check.py`
- Failure scenario / gaps:
  1. Circular `test_f05`: `test_framing.py:86-88` synthetically places both A's and B's kills in the same `nouveau_dump()`, assuming Patch `0126`'s 1 s window never splits a recovery - missing `F-01`.
  2. `test_a02` omits newline-injection: `test_observer.py:55-63` tests `comm=b"x TGID: 4200 th"` without `\n`, missing `F-03` (`\nring name: x\n`).
  3. Missing fail-open tests: No test covers empty `Ring buffer information` (`F-04`) or missing/unreadable `xe` sysfs (`F-05`).
  4. Missing `flush()` failure test: `World` stubs `set_feature` to always succeed, leaving `Observer.flush()` error handling (`F-06`) completely untested.
  5. Missing `fork()` child-process evasion test: No test checks whether a forked child process of a server unit can hang the GPU unblocked (`F-02`).
  6. Zero mutant coverage for `qubes-virtgpu-notify`: `tests/mutants.py` mutates only `qubes-virtgpu-launch`; `test_notify.py` also passes `enable_cache=False` in `test_u07` while production `main()` omits it (`F-17`).
  7. Narrow contract check (`tests/contract/check.py`): For `amdgpu`, `i915`, and `xe`, `check.py` validates only standalone `owner:` lines rather than feeding realistic multi-line headers through `parse_amdgpu()`, `parse_xe()`, and `scan_capture()`.
- Fix requirement:
  - Add regression tests for `F-01`..`F-07` and `F-13`, add mutants for `qubes-virtgpu-notify` and for `parse_amdgpu` ring-section anchoring + `xe_device_check` empty-dir fail-closed behavior, and expand `tests/contract/` to test full driver headers against the real `AMDGPU_HEAD`/`XE_HEAD`/`ENGINE_OWNER` regexes.

---

### LOW

#### `F-17` [LOW] `qubes-virtgpu-notify` edge defects: Pango `&` in body, unfiltered `gpu-hang-alarm` value, lax timestamp regex, rate-limit burn on failed `notify-send`, `enable_cache=True`, and `.desktop` env dependency

- Location:
  - `units/qubes-virtgpu-notify:47, 50, 80-103, 168`
  - `units/qubes-virtgpu-notify.desktop:5`
- Failure scenario:
  - `APP_NAME = "GPU & Video Acceleration"` puts an unescaped `&` into the notification body (line 88). Notification servers that parse body text as Pango markup (`xfce4-notifyd` in Qubes dom0) reject or strip text with unescaped `&`.
  - `gpu-hang-alarm` (line 94) accepts any non-empty string instead of validating the observer's UTC timestamp prefix.
  - `OBSERVER_BLOCK` (line 47) uses `[0-9:]{8}`, matching invalid strings such as `2026-12-18T::::::::Z gpu-hang`.
  - `self.due(qube)` records the timestamp before `notify-send` succeeds, suppressing notifications for 5 minutes if `notify-send` fails.
  - `main()` (line 168) creates `EventsDispatcher(qubesadmin.Qubes())` with default `enable_cache=True` (whereas `test_u07` passes `enable_cache=False`), unnecessarily caching all Qubes domain/feature/property state in memory.
  - `qubes-virtgpu-notify.desktop` runs `systemctl --user start qubes-virtgpu-notify.service`, which relies on `DISPLAY`/`XAUTHORITY`/`DBUS_SESSION_BUS_ADDRESS` already being imported into `systemd --user` before XDG autostart runs in XFCE dom0.
- Fix requirement:
  - Escape `&` (or write `"GPU and Video Acceleration"` in notification body / verify on live `xfce4-notifyd`), tighten `OBSERVER_BLOCK` to `[0-9]{2}:[0-9]{2}:[0-9]{2}`, require the observer's UTC timestamp prefix on `gpu-hang-alarm`, pass `enable_cache=False` to `EventsDispatcher`, avoid burning the rate limit when `notify-send` fails, and verify `systemd --user` environment import on live XFCE dom0.

#### `F-18` [LOW] `monotonic_of_boottime()` drifts across dom0 S3 suspend/resume for `i915` and `xe` captures

- Location:
  - `units/qubes-virtgpu-launch:882-885, 947, 1106`
- Failure scenario:
  - `monotonic_of_boottime(seconds)` subtracts the current `boot_clock() - clock()`. If dom0 suspends for duration `S` between a hang capture (`CLOCK_BOOTTIME`) and the observer reading it, `when` is shifted earlier by `S`, which can push an in-window hang before `run["start"]` (dropping a block) or pull a post-exit hang back into `[run["start"], run["exit"] + 1.0]`.
- Fix requirement:
  - Record `start_boot` (and `exit_boot`) on `CLOCK_BOOTTIME` in run records and compare `i915`/`xe` `CLOCK_BOOTTIME` capture timestamps directly against `CLOCK_BOOTTIME` run bounds without cross-clock conversion.

#### `F-19` [LOW] Unbounded `/run/qubes-virtgpu-runs/` growth per boot, `O(N)` JSON re-read per hang, and missing `UMask=0077` on `qubes-virtgpu-observer.service`

- Location:
  - `units/qubes-virtgpu-launch:657-673, 1248, 1531`
  - `units/qubes-virtgpu-observer.service:18-49`
- Failure scenario:
  - Exited run records in `/run/qubes-virtgpu-runs/` are never pruned, so long-lived dom0 sessions spawning many GPU disposables accumulate files and re-parse every JSON file on every hang event. Also `qubes-virtgpu-observer.service` omits `UMask=0077` (relying solely on `RuntimeDirectoryMode=0700`) and omits `SystemCallFilter=`.
- Fix requirement:
  - Prune exited run records older than a safe retention period (e.g., 1 hour past `exit`) under `runs_locked()`, and add `UMask=0077` to `qubes-virtgpu-observer.service`.

#### `F-20` [LOW] `amdgpu_device_check()` accepts `user_queue = -1` (`auto`), fragile across kernel upgrades

- Location:
  - `units/qubes-virtgpu-launch:1008`
- Failure scenario:
  - Although verified disabled (`disable_uq = true`) on Linux 7.3.7, `amdgpu.user_queue = -1` means `"auto"` upstream and is designed to enable user queues by default on newer kernels/firmware without changing the sysfs parameter value.
- Fix requirement:
  - Set `amdgpu.user_queue=0` explicitly in dom0 kernel configuration/modprobe.d and prefer checking `user_queue == b"0"` (or exposing `amdgpu_userq_enabled()` in sysfs/coredump) so a future kernel upgrade cannot silently enable user queues behind `-1`.

---

### NIT

#### `F-21` [NIT] Legacy `sisyphus-dev-ai` copyright header in new `units/qubes-virtgpu-notify` (and `units/qubes-virtgpu-launch`)

- Location:
  - `units/qubes-virtgpu-notify:5` (`patches/units/qubes-virtgpu-notify.new.diff:11`)
  - `units/qubes-virtgpu-launch:5`
- Issue:
  - Kernel patches `0122`..`0126` cleanly use `From: faycalbaklouti <133955468+faycalbaklouti@users.noreply.github.com>` without `sisyphus-dev-ai`, while the newly authored `units/qubes-virtgpu-notify` retained `# Copyright (C) 2026  sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com>`.
- Fix requirement:
  - Update the copyright header on new/edited files to match the repository's real contributor attribution policy.

---

## Verified Clean Checks (What Held Up)

- Clean patch application and build artifacts: `patches/kernel/0122`..`0126` match `git diff lab-base..HEAD` (21 files, +191/-6), all `SHA256SUMS` pass (`patches/kernel`, `patches/units`, `units`), `logs/apply-check.log` confirms clean apply on both `lab-base` (`97f58d61e`) and vanilla Linux 7.3.7 (`d34b28f75`), `W=1` and full kbuild logs show 0 warnings.
- No secrets, IPs, or internal host aliases leaked: Regex scans across `patches/`, `units/`, `build/`, `tests/`, and `git log lab-base..HEAD` returned zero AWS instance IDs, zero IP addresses, zero credentials/tokens, and zero internal host/VM aliases.
- Path traversal and symlink safety: `/run/qubes-virtgpu-runs/` filenames are strictly validated against `[0-9a-f]{32}` (`invocation()` and `all_runs()`) and stored in a `0700 root:root` directory (`RuntimeDirectoryMode=0700`); `/sys/class/drm` and `/sys/class/devcoredump` entries are matched against `card[0-9]+` and `devcd[0-9]+` in root-owned sysfs; `process_start()` uses `fields.rindex(b")")`; `/proc/<pid>/status` escapes `\n` and `\\` via `proc_task_name(..., escape=true)` (`fs/proc/array.c:115-116`), so `PR_SET_NAME` cannot spoof `Uid:`.
- `i915` `NO_ERROR_CAPTURE` non-framing: Verified in `drivers/gpu/drm/i915/i915_gpu_error.c:1765-1771, 2209, 2243-2245` that any simulated engine marks `error->simulated = true` and `i915_error_state_store()` discards the entire capture.
- `qubes-virtgpu-notify` shell injection safety: Both `notify-send` (`argv` list with `--` option terminator) and `MANAGER` launch use `shell=False`; `QUBE_NAME` restricts qube names to `[a-zA-Z][a-zA-Z0-9_.-]{0,30}`, eliminating shell injection and qube-name Pango injection.
- Unit verification: `systemd-analyze verify` and `desktop-file-validate` pass (`logs/verify-units.out`).
