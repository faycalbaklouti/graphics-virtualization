# Adversarial Security and Kernel Correctness Review: r11 Unified dom0 Kernel (`kernel-latest-7.3.7-2.qubes.virtgpulab5.fc41`, Round 1)

Reviewer: Gemini 4 Neon (`gemini-neon`, strictly read-only)
Date: 2026-12-21
Target: `<lab-host>:/srv/qubes-lab/runs/r11/build-dom0-kernel/`
Handoff: `HANDOFF.md` (`sha256: a988306ea0a669a708a0132a87756bb5f076366f8ce1757e6e0604e9b35a6774`)
Tree: `src/linux` branch `r11` (`8fb6baf060c5449d379a72f2bcb5fd6203971506`, tree `6c1d8b06b83e79191d3f94b8f0111ee7ac66a3c6`) over `r11-base` (`493213f134e0d1f4812b079f0ff2c74206c6f2c9`, Qubes `v7.3.7-2-latest` with XSA-544 and XSA-546)
Packaging: `src/qubes-linux-kernel` branch `r11-virtgpulab5` (`bae59d2bb10e8b31eaf384ba1dfd84a8f950b4dd`)

## Verdict: REJECT

The build, packaging, UAPI/ABI alignment, prior-series parity (`0101`-`0106` and `0122`-`0128`), `W=1`, `checkpatch`, `style-check`, KUnit sanitizer/SMP runs, 34/34 mutant kills, 58/58 RPM checks, and 0-leak privacy scan are all cleanly verified. However, line-by-line kernel audit of the primary target (`0131`-`0139`) found **2 HIGH** defects in `0133` (one breaking KP3's bounded-teardown / sibling-kill invariant on real 10s hangs, and one allowing an untrusted guest to suppress Track 4 `0126` hang/alarm records on sibling channels), **2 MEDIUM** defects in `0132` (dangling GPU VA on same-VMM `nv84_fence_sync` after `CHANNEL_FREE`, and a lockless `nv84_fence_read` data race on `fctx->seen`), and **1 LOW** test/mutant coverage gap in `0139`. All four code fixes are small and surgical (`0132` and `0133` only; `0101`-`0106` and `0122`-`0128` stay untouched) and should be fixed and re-tested before booting on hardware or promoting the RPM.

## Summary of Findings

| ID | Severity | Patch / File | Summary |
|---|---|---|---|
| `R1-F1` | HIGH | `0133` (`nouveau_abi16.c:180-202`, `nouveau_chan.c:204-229`, `nouveau_fence.c:324-338`) | When a channel is killed right before or during `nouveau_channel_idle()` (including deterministically when `drm_sched`'s 10 s job timeout fires before `nouveau_fence_wait()`'s 15 s timeout, or on a GSP-RM kill event), `nouveau_fence_wait()` ignores `fence->base.error == -ENODEV` and returns `0`. `nouveau_abi16_chan_idle()` then returns `0` without killing sibling channels, letting a multi-channel hang stall `nouveau-reaper` for `10 s * N` channels (breaking KP3's one-channel bound) and leaving sibling channels alive in the shared VMM. |
| `R1-F2` | HIGH | `0133` + `0126` (`nouveau_abi16.c:196-199`, `nouveau_chan.c:174-201`, `nouveau_exec.c:198-199`) | `__nouveau_channel_kill()` sets `chan->killed = 1` on sibling channels without reporting, poisoning the `!atomic_read(&chan->killed)` gate in `nouveau_channel_killed()` and `nouveau_exec_job_timeout()`. An untrusted guest using `drm_native/nouveau.rs` can hold a previously killed channel `c0`, hang the GPU on `c1`, and send `CHANNEL_FREE(c0)` to kill `c1` silently before GSP-RM recovery or `c1`'s timeout fires, omitting the attacker from Track 4's devcoredump (leaving only innocent victim qubes listed, or emitting no dump at all to evade `gpu-hang-alarm`). |
| `R1-F3` | MEDIUM | `0132` (`nv84_fence.c:109-120, 141-153`) | With per-channel fence BOs/VMAs (`vma->refs == 1`), `nv84_fence_sync()` still emits GPU `SEMAPHORE ACQ_GEQ` referencing `pfctx->vma->addr` for same-VMM channels without taking a lifetime reference. Freeing `prev` via `CHANNEL_FREE` unmaps `pfctx->vma` and frees `pfctx->bo` while `chan`'s pushbuffer still holds an unexecuted acquire to that VA, causing a GPU MMU fault or stale-VA read on legacy `GEM_PUSHBUF` multi-channel clients. |
| `R1-F4` | MEDIUM | `0132` (`nv84_fence.c:123-138`, `nouveau_fence.c:217-222, 458-472`) | `nv84_fence_read()` reads and writes `fctx->seen` with plain unsynchronized accesses under the inaccurate assumption `/* Under the fence lock */`. `nouveau_fence_is_signaled()` (`dma_fence_ops.signaled`) invokes `fctx->read(chan)` locklessly under only `rcu_read_lock()` (from `dma_fence_is_signaled()`, `sync_file`, `drm_syncobj`, and `nouveau_fence_done()`), causing a concurrent data race on `fctx->seen` (plus missing `WRITE_ONCE` on `fctx->sequence` in `nouveau_fence_emit()`). |
| `R1-F5` | LOW | `0139` (`nouveau_uvmm_test.c`, `nouveau_abi16_test.c`, `scripts/mutants.json`), `0135` (`nouveau_uvmm.c:1084`) | `0139` lacks a test and mutant for `0134`'s `err_job_fini` sync kref drop (`r3k_m06` regression check from r10 review 4), lacks a mid-wait-kill / `CHANNEL_FREE` / `GPUOBJ_FREE` test (which allowed `R1-F1` to pass 41/41 and 34/34), and `bind_validate_kind()` uses `!(nvbo->valid_domains & ~NOUVEAU_GEM_DOMAIN_VRAM)` (true for `valid_domains == 0`, caught only later in `bind_lock_validate()`) rather than `nvbo->valid_domains == NOUVEAU_GEM_DOMAIN_VRAM`. |

---

## Detailed Findings

### R1-F1 [HIGH]: `nouveau_abi16_chan_idle()` returns `0` and skips sibling-channel kills when a channel is killed right before or during `nouveau_channel_idle()`

Locations:
- `drivers/gpu/drm/nouveau/nouveau_abi16.c:180-202` (`0133`)
- `drivers/gpu/drm/nouveau/nouveau_chan.c:204-229` (`0133`)
- `drivers/gpu/drm/nouveau/nouveau_fence.c:324-338` (upstream)

Mechanism (two distinct paths, the second deterministic on real hangs):
1. **Mid-wait kill (deterministic 10 s vs 15 s window):** `nouveau_sched.c:15` sets `NOUVEAU_SCHED_JOB_TIMEOUT_MS` to `10000` (10 s), while `nouveau_fence_wait()` waits `15 * HZ` (15 s) via `dma_fence_wait_timeout(&fence->base, intr, 15 * HZ)`. When a client context with hung work on channels `c0..cN` is closed by `nouveau-reaper` (a live thread: neither `PF_EXITING` nor `fatal_signal_pending`), `nouveau_abi16_chan_idle(abi16, c0)` sees `killed == false`, emits an idle fence `F`, and sleeps in `dma_fence_wait_timeout(&F->base, true, 15 * HZ)`. When `drm_sched` fires `nouveau_exec_job_timeout()` at 10 s (or GSP-RM delivers `nouveau_channel_killed()` at any point during the wait), `nouveau_channel_kill()` calls `nouveau_fence_context_kill(c0->fence, -ENODEV)`, which sets `F->base.error = -ENODEV` and signals `F->base`. `dma_fence_wait_timeout()` returns remaining jiffies `> 0`, and `nouveau_fence_wait()` (`nouveau_fence.c:331-337`) returns `0` without inspecting `fence->base.error`. `nouveau_channel_idle()` returns `0`, and `nouveau_abi16_chan_idle()` takes `if (!ret || ...)` and returns `0` without executing the sibling-kill loop (`nouveau_abi16.c:196-199`).
2. **Pre-wait TOCTOU:** If `nouveau_channel_kill()` sets `chan->killed = 1` between `bool killed = atomic_read(&chan->chan->killed);` (`nouveau_abi16.c:184`) and `if (likely(chan && chan->fence && !atomic_read(&chan->killed)))` (`nouveau_chan.c:206`), `nouveau_channel_idle()` skips waiting and returns `0`, again bypassing the sibling-kill loop and returning `0`.

Impact:
- Directly defeats KP3's bounded-teardown guarantee ("A file whose channels are freed thus waits for at most one channel"): in `nouveau_abi16_fini()`, when `c0` is killed mid-wait by its 10 s job timeout, `c1..c61` remain alive and each can block the single `nouveau-reaper` thread in `drm_native/nouveau.rs` for another 10-15 s (up to ~10 minutes for a 62-channel context), pinning `files` and `channels` quotas.
- `CHANNEL_FREE` and `GPUOBJ_FREE` return `0` on a killed channel instead of `-ENODEV`, while sibling channels sharing the same `uvmm` keep running.

Required fix:
In `nouveau_abi16_chan_idle()` (`0133`), re-check `chan->chan->killed` when `nouveau_channel_idle()` returns `0` (and optionally also inspect `fence->base.error` in `nouveau_channel_idle()` for client channels):
```c
	ret = killed ? -ENODEV : nouveau_channel_idle(chan->chan);
	if (!ret && atomic_read(&chan->chan->killed))
		ret = -ENODEV;
	if (!ret || ret == -ERESTARTSYS || ret == -ENOMEM)
		return ret;
```
Add a KUnit test in `nouveau_abi16_test.c` where a worker/callback calls `nouveau_channel_kill(chan0, true)` while `nouveau_abi16_chan_idle()` is blocked inside `nouveau_fence_wait()`, asserting return `-ENODEV` and `atomic_read(&chan1->killed) == 1`, plus a matching mutant in `scripts/mutants.json`.

---

### R1-F2 [HIGH]: `0133`'s `__nouveau_channel_kill()` suppresses Track 4 (`0126`) devcoredump reports on sibling channels that actually hang or fault

Locations:
- `drivers/gpu/drm/nouveau/nouveau_abi16.c:196-199` (`0133`)
- `drivers/gpu/drm/nouveau/nouveau_chan.c:174-201` (`0126` + `0133`)
- `drivers/gpu/drm/nouveau/nouveau_exec.c:198-199` (`0126`)

Mechanism:
Track 4 (`0126`) uses `chan->killed` for both dead-channel state and one-shot devcoredump reporting (`if (!atomic_xchg(&chan->killed, 1)) nouveau_channel_kill_report(chan, timeout);`), and both real fault paths (`nouveau_channel_killed()` at `nouveau_chan.c:197` and `nouveau_exec_job_timeout()` at `nouveau_exec.c:198`) skip calling `nouveau_channel_kill()` if `atomic_read(&chan->killed)` is already non-zero.

`0133` adds `__nouveau_channel_kill()`, which sets `atomic_set(&chan->killed, 1)` without reporting, and calls it on every sibling channel in `abi16->channels` whenever a freed channel was killed or failed to idle.

Guest-triggerable exploit sequence via `drm_native/nouveau.rs`:
1. Untrusted qube A opens one context with channels `c0` and `c1` (same `abi16->channels`).
2. At `t = 0`, qube A causes `c0` to be killed (e.g., forged fence page on `c0`). `drm_native/nouveau.rs` records `c0` dead in `shmem` without freeing `c0` until the guest sends `NOUVEAU_CCMD_CHANNEL_FREE(c0)`.
3. After Track 4 dumps batch 1 (`3 s`, and after the 10-minute alarm window if evading `gpu-hang-alarm`), qube A submits a hanging GPU job on `c1` while innocent victim qube V is active on `v0`.
4. Qube A immediately sends `NOUVEAU_CCMD_CHANNEL_FREE(c0)`. Since `c0` has no pending jobs, `nouveau-reaper` immediately issues `DRM_IOCTL_NOUVEAU_CHANNEL_FREE(c0)`.
5. `nouveau_abi16_chan_idle(abi16, c0)` sees `c0->killed == 1` and calls `__nouveau_channel_kill(c1)`, setting `c1->killed = 1` with zero Track 4 report.
6. When GSP-RM kills `c1` and victim `v0` (or `c1`'s job hits `nouveau_exec_job_timeout()`), `!atomic_read(&c1->killed)` is false, so `c1` is silently dropped from `drm->kills`.

Impact:
- Track 4's observer (`qubes-virtgpu-launch`) intentionally treats `nouveau` devcoredumps as informational / alarm-only rather than auto-blocking a qube, so this does not directly auto-block victim V.
- However, it lets an untrusted guest omit itself from the devcoredump during a real GPU hang (leaving only innocent victim qubes listed in `owner:` lines, misleading dom0 triage) and, when running alone after an expired window, emit **no devcoredump at all** during the hang, evading Track 4's 3-record `gpu-hang-alarm`. (This is the r11 counterpart of `K4-F1` in `evidence/reviews-r10/nv-impl-review-4.md`, made guest-reachable through `drm_native/nouveau.rs`.)

Required fix:
Keep `0122`-`0128` byte-identical to Track 4 and separate dead-channel state from report state inside `0133`:
- Add `atomic_t kill_reported;` to `struct nouveau_channel` (`nouveau_chan.h`, initialized to `0` in `nouveau_channel_prep()`).
- In `nouveau_channel_kill(chan, timeout)` (`nouveau_chan.c`):
  ```c
  if (!atomic_xchg(&chan->kill_reported, 1))
      nouveau_channel_kill_report(chan, timeout);
  __nouveau_channel_kill(chan);
  ```
- Remove the `if (unlikely(!atomic_read(&chan->killed)))` pre-checks in `nouveau_channel_killed()` (`nouveau_chan.c:197`) and `nouveau_exec_job_timeout()` (`nouveau_exec.c:198`) so a real GSP-RM kill or job timeout on an already `__nouveau_channel_kill()`'d sibling still reports `chan->owner` once, while innocent siblings that never fault or time out still emit nothing.
- Add a KUnit test proving that after `__nouveau_channel_kill(c1)`, a subsequent `nouveau_channel_kill(c1, true)` / `nouveau_channel_kill(c1, false)` still records `c1->owner` once in `drm->kills`, and a matching mutant.

---

### R1-F3 [MEDIUM]: Dangling GPU virtual address in `nv84_fence_sync()` when `prev` is freed before `chan` executes its semaphore acquire

Locations:
- `drivers/gpu/drm/nouveau/nv84_fence.c:109-120, 141-153` (`0132`)
- `drivers/gpu/drm/nouveau/nouveau_fence.c:370-384` (upstream)

Mechanism:
Before `0132`, all channels shared one `priv->bo` and refcounted a shared `nouveau_vma` per `vmm` (`nouveau_vmm.c:85-87`), so freeing channel `prev` kept the fence VMA mapped while sibling `chan` existed in the same `vmm`.

After `0132`, each channel has its own `fctx->bo` and `fctx->vma` (`refs == 1`). `nv84_fence_sync()` allows same-VMM GPU waits (`if (prev->vmm != chan->vmm) return -EOPNOTSUPP;`) and writes `pfctx->vma->addr` into `chan`'s GPU pushbuffer without taking any reference on `prev`'s BO or VMA. `nouveau_fence_sync()` drops `rcu_read_lock()` immediately after `sync32` queues the instruction. If `prev` is then freed (`CHANNEL_FREE`), `nv84_fence_context_del(prev)` completes `synchronize_rcu()`, unmaps `pfctx->vma`, and frees `pfctx->bo` even though `chan` may still be queued behind earlier work and has not executed the `ACQ_GEQ` yet (or if `prev` was freed with `-EINTR`, `prev` wasn't even idle and `chan` wasn't killed). When the GPU executes `chan`'s `ACQ_GEQ`, `pfctx->vma->addr` is either unmapped (GPU MMU page fault killing `chan`) or reallocated to another BO in `chan->vmm`.

Scope:
Does not trigger in `drm_native/nouveau.rs` (which uses `VM_BIND`/`EXEC` rather than legacy `GEM_PUSHBUF`; `nouveau_bo_move` uses `drm->cechan`/`drm->channel` which are never freed independently, and cross-VMM syncs already return `-EOPNOTSUPP`). Affects any multi-channel legacy `GEM_PUSHBUF` client on the same kernel.

Required fix:
In `nv84_fence_sync()`, return `-EOPNOTSUPP` for user channels whenever `prev != chan` (or return `-EOPNOTSUPP` unconditionally unless `prev->cli == &prev->cli->drm->client && chan->cli == &chan->cli->drm->client`, since `prev == chan` is already handled in `nouveau_fence.c:378` before `fctx->sync()` is called). Update `nv84_fence_test_sync` accordingly.

---

### R1-F4 [MEDIUM]: Unsynchronized `fctx->seen` data race in lockless `nv84_fence_read()` (`nouveau_fence_is_signaled()`)

Locations:
- `drivers/gpu/drm/nouveau/nv84_fence.c:123-138` (`0132`)
- `drivers/gpu/drm/nouveau/nouveau_fence.c:217-222, 458-472` (upstream)

Mechanism:
`nv84_fence_read()` carries the comment `/* Under the fence lock: the next emit kills the channel */` and accesses `fctx->seen` with plain reads/writes (`return fctx->seen;` / `fctx->seen = seq;`). However, `nouveau_fence_is_signaled()` (`nouveau_fence.c:458-472`), registered as `.signaled` in `nouveau_fence_ops_uevent` and `nouveau_fence_ops_legacy`, is invoked locklessly by `dma_fence_is_signaled()` under only `rcu_read_lock()` (from `nouveau_fence_done()`, `sync_file_poll()`, `drm_syncobj`, and `dma_resv_test_signaled()`). Concurrent readers on SMP CPUs (and a reader racing with `nouveau_fence_update()` under `fctx->lock`) race on plain loads/stores to `fctx->seen` (KCSAN data race), and `nouveau_fence_emit()` increments `++fctx->sequence` without `WRITE_ONCE()` despite `nv84_fence_read()` pairing `smp_rmb()` with `READ_ONCE(fctx->base.sequence)`.

Required fix:
Use `READ_ONCE(fctx->seen)` / `WRITE_ONCE(fctx->seen, seq)` (or `atomic_t` / monotonic update so a concurrent rollback write cannot move `seen` backward), update the inaccurate lock comment in `nv84_fence_read()`, and use `WRITE_ONCE(fctx->sequence, fctx->sequence + 1)` (with `smp_wmb()` before `fctx->emit(fence)` if relying on explicit pairing with `nv84_fence_read()`'s `smp_rmb()`) in `nouveau_fence_emit()`.

---

### R1-F5 [LOW]: Test/mutant coverage gaps in `0139` and minor `bind_validate_kind()` clarity nit in `0135`

1. **`0134` error-path kref drop untested (`r3k_m06`):** `nouveau_uvmm.c:1790-1794` (`err_job_fini: if (sync) nouveau_uvmm_bind_job_put(job);`) has no KUnit test and no mutant in `scripts/mutants.json` (compare `K3-F2`/`r3k_m06` in `evidence/reviews-r10/nv-impl-review-4.md`). Removing those two lines leaks the `nouveau_uvmm_bind_job` on every failed sync `VM_BIND` while all 41/41 KUnit tests pass.
2. **`0133` coverage gaps:** `nouveau_abi16_test.c` tests only `nouveau_abi16_chan_idle()` with an always-complete fence stub, leaving mid-wait kills (`R1-F1`), sibling-report suppression (`R1-F2`), `nouveau_abi16_chan_fini()`, `CHANNEL_FREE` (`-ERESTARTSYS` -> `-EINTR`), and `GPUOBJ_FREE` untested.
3. **SMP determinism of `nouveau_uvmm_test_bind_sync`:** Honestly disclosed in `HANDOFF.md` ("Not tested"): relying on `sched_set_fifo(current)` is deterministic on UP but can allow a missing `wait_for_completion_killable()` to pass by chance on SMP; pinning test + worker to one CPU (or holding cleanup with a test gate) would make it SMP-deterministic.
4. **`0135` `bind_validate_kind()` (`nouveau_uvmm.c:1084`):** `!(nvbo->valid_domains & ~NOUVEAU_GEM_DOMAIN_VRAM)` returns `true` for `nvbo->valid_domains == 0` (a `CPU`-only BO). `bind_lock_validate()` (`nouveau_uvmm.c:1286`) rejects `valid_domains == 0` with `-EINVAL` before mapping, so this is not exploitable, but `nvbo->valid_domains == NOUVEAU_GEM_DOMAIN_VRAM` is clearer and self-contained.

---

## Verified Clean (Checked and Holds)

1. **Git state, base provenance, and checksums:**
   - `r11` (`8fb6baf060c5449d379a72f2bcb5fd6203971506`) has the exact same tree (`6c1d8b06b83e79191d3f94b8f0111ee7ac66a3c6`) as `r11-before-lendmsg` (`ee34f0f255cd099f563ec8a318a537cfa5e1eba0`), where KUnit, mutants, and `W=1` ran.
   - `r11-base` (`493213f134e0d1f4812b079f0ff2c74206c6f2c9`) is `linux-7.3.7.tar.xz` (GPG-verified `GOODSIG`/`VALIDSIG` Greg Kroah-Hartman) plus Qubes `v7.3.7-2-latest` `Patch1`-`Patch63`, including `Patch3`/`Patch4` (`xsa544-linux-{1,2}.patch`) and `Patch6` (`xsa546-linux.patch`).
   - `patches/SHA256SUMS` (`01a53ba7ee7f69d3cd60bf6b729cd387a8a7b8c497087f91bc3d5dcef045bab1`): 22/22 OK, and all 22 patch files inside `kernel-latest-7.3.7-2.qubes.virtgpulab5.fc41.src.rpm` match `patches/SHA256SUMS` 22/22 byte-for-byte.
   - `rpms/SHA256SUMS`: 5/5 OK. All 22 kernel commits and the packaging commit carry author `faycalbaklouti <133955468+faycalbaklouti@users.noreply.github.com>` and zero `Co-authored-by:` / `Signed-off-by:` trailers (only `Cc: stable@vger.kernel.org` on `0104`).

2. **Prior accepted series parity (`0101`-`0106` and `0122`-`0128`):**
   - `0101`-`0106`: 6/6 `git patch-id --stable` identical to `/srv/qubes-lab/runs/r11/track4-gpuhang-zero-framing/src/lab-patches/`. `0101`-`0105` diffs are byte-identical; `0106` differs only in blob index and `+9` hunk offset in `drivers/xen/events/events_base.c` from XSA-544/546 in `v7.3.7-2-latest`.
   - `0122`-`0128`: 7/7 byte-identical to `/srv/qubes-lab/runs/r11/track4-gpuhang-zero-framing/patches/kernel/` except line 1 (`From <commit-sha>`).

3. **Zero UAPI/ABI mismatch with `drm_native`, `t4-kernel-test.c`, and r10:**
   - `include/uapi/drm/nouveau_drm.h` is byte-identical across `src/linux`, `r11`'s `kernel-latest-devel` RPM, and `r10`'s published `kernel-latest-devel-7.3.7-1.qubes.virtgpulab4.fc41.x86_64.rpm`.
   - Verified field-by-field against `/srv/qubes-lab/runs/r11/track1-rust-drm-native/src/rutabaga_gfx/src/drm_native/{uapi.rs,nouveau.rs}` and `/home/user/graphics-virtualization/evidence/nvidia-t4-20261216/plain-linux/sources/t4-kernel-test.c`:
     - `NOUVEAU_GETPARAM_GSP_RM = 21` (`0137`): returns `1` with GSP-RM, `0` without (`nvkm_gsp_rm()` safely handles `gsp == NULL`).
     - `NOUVEAU_GETPARAM_VIRTGPU_HARDENING = 0x51554201` -> `NOUVEAU_VIRTGPU_HARDENING_REVISION = 0x51554231` (`0138`); unknown params return `-EINVAL`.
     - `NOUVEAU_GEM_DOMAIN_NO_SHARE = 1 << 5`: upstream `nouveau_gem_prime_export()` returns `ERR_PTR(-EPERM)` (verified in `nouveau.ko` disassembly `74-prime-export.asm`), `nouveau_gem_object_open()` refuses cross-VM open with `-EPERM`, and `DRM_IOCTL_GEM_FLINK` lacks `DRM_RENDER_ALLOW`.
     - `0135` PTE kinds: matches `tu102_mmu_kind` (used by Turing through Hopper/Blackwell `gh100.c`), allowing the exact 7 uncompressed kinds `0x00..0x06` on GART BOs (`t4-kernel-test.c` `k14`: `accepted=7 rejected_einval=249`), rejecting invalid kinds (`0x07`, `0x0f`, `0x10..0xff`) and non-zero kind bits on non-`OP_MAP` ops, and guarding compressed kinds in `gp100_vmm_valid()` (GSP-RM path) and `gh100_vmm_valid()`. TTM eviction of a VRAM-only compressed BO unmaps it via `nouveau_uvmm_bo_unmap_all()`, and `vmm_valid` fails closed (`-EINVAL`) if a compressed kind ever reaches host memory or 4 KiB pages.
     - `0131` GET bounds: `nvif_chan_gpfifo_wait()` (`get > chan->gpfifo.max`, `max = (gpfifo_size >> 3) - 1`) and `nvif_chan_dma_wait()` (`get > push->hw.max` before and after wrap, `hw.max = push_size >> 2`, keeping `get == push->hw.max` valid) cover both `nvif_chan906f` / `nvif_chanc36f` semaphore-memory reads and `nvif_chan506f` userd reads.
     - `0134` sync `VM_BIND`: takes `nouveau_uvmm_bind_job_get()` before `nouveau_job_submit()`, waits via `wait_for_completion_killable(&job->complete)` signaled after BO/GPUVA refs are dropped in `nouveau_uvmm_bind_job_cleanup()`, and releases on both normal and `err_job_fini` paths; `SIGKILL` falls back to `nouveau_sched_fini()` waiting for `sched->job.list.head` to drain.
     - `0136` kill-on-push-fail: rejects already-killed channels with `-ENODEV` in `nouveau_exec_job_run()`, and calls `nouveau_channel_kill(chan, false)` on both `nvif_chan_gpfifo_wait()` failure and `nouveau_fence_emit()` failure.

4. **KUnit, Mutants, `W=1`, `checkpatch`, `style-check`, RPMs, and Privacy:**
   - KUnit: `41/41` nouveau PASS across plain (`kunit-nv-lean.log` + 4 clean mutant controls), 4-CPU SMP (`kunit-nv-smp.log`, `smp: Brought up 1 node, 4 CPUs` confirmed in `build/kunit/nv-smp/test.log`), and debug (`CONFIG_KASAN=y`, `CONFIG_UBSAN=y`, `CONFIG_PROVE_LOCKING=y`, `CONFIG_LOCKDEP=y`, `CONFIG_DEBUG_ATOMIC_SLEEP=y`, `CONFIG_DEBUG_LIST=y`); `42/42` xen (`25` privcmd lending + `2` + `15` gntdev restrict); `4/4` `drm_task_id`; `0` skipped in JSON; `0` KASAN/UBSAN/lockdep/BUG/WARNING lines in all three `*.raw.log` files.
   - Mutants: `34/34` KILLED in `logs/mutants/summary.json`, every named test failed and every mutated `.o` hash differed from the clean build, with `4/4` clean controls (`a`/`b` before/after) passing `41/41`.
   - `W=1`: `27/27` modified objects (r10 config, `0` errors, `0` warnings); `766` nouveau + test objects (KUnit config, `0` errors, `0` warnings).
   - `checkpatch.pl --strict`: `0131`-`0138` `0/0/0`; `0139` only `WARNING:FILE_PATH_CHANGES` (covered by `MAINTAINERS`); `0101`-`0106` only unchanged pre-existing checks/warnings plus `MISSING_FIXES_TAG` on `0104` (from moving `Fixes:` into the body for Qubes `style-check`, with `6` `BAD_SIGN_OFF` warnings removed).
   - `style-check --kind commit-msg`: `23/23` (`22` kernel + `1` packaging) `0 failures, 0 warnings`, with spaCy detectors active (`S2`/`S3`/`W7` INFO lines present in `logs/63-style.log`).
   - RPM & module verification: `58/58` PASS (`logs/74-verify.log`), `%autopatch` applied `38` patches with `--fuzz=0`, `0` kernel build warnings (only 4 `dummy_psu.c`, 1 `egrep`, 1 absolute `build` symlink), config differs from r10 solely in `CONFIG_GCC_PLUGINS=y` and `CONFIG_GCC_PLUGIN_LATENT_ENTROPY=y` (matching stock Qubes `config-qubes` lines 28-29), `5105` modules = r10's `5104` + `drm_task_id_test.ko`, `nouveau.ko` has zero test symbols/sections/strings and its `U kunit_hooks`/`U kunit_running` stubs resolve against `vmlinux` (same as r10, no `kunit.ko` dependency), `buildhost=reproducible`, `mockbuild@reproducible`, unsigned.
   - Privacy scan: `0` leaks (`logs/73-privacy.log`), self-tested on planted positive and negative inputs across all pattern classes, scanning patches, 129 SRPM members, RPM metadata, and all 4 binary RPMs (upstream matches verified against r10/build-root/pinned sources).

5. **Governance note (writer provenance of `0131`-`0138`):**
   - `HANDOFF.md` notes that the pre-restart transcript that reconstructed `0131`-`0138` is not present on `<lab-host>`, while Opus 5.5 wrote `0139`, the `0133` style refactor, commit messages, packaging, and scripts. For Round 2, having Claude (Opus 5.5 / Fable 5.1) apply the fixes for `R1-F1`..`R1-F5` and re-reviewing on `gemini-neon` (and/or `gpt-astra`) guarantees full cross-family coverage; the orchestrator should also confirm the pre-restart writer of `0131`-`0138` from its run ledger.
