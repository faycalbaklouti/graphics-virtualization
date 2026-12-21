# Adversarial Security and Kernel Correctness Review: r11 Unified dom0 Kernel (`kernel-latest-7.3.7-2.qubes.virtgpulab5.fc41`, Round 2)

Reviewer: Gemini 4 Neon (`gemini-neon`, strictly read-only)
Date: 2026-12-21
Target: `<lab-host>:/srv/qubes-lab/runs/r11/build-dom0-kernel/`
Handoff: `HANDOFF.md` (`sha256: eb140fe6d21eb5b27955aa80e6d2420b9fcd1f6fd8e63dd2f71647dc7058d5da`)
Tree: `src/linux` branch `r11` (`b6feff054de77f2ae123b98439e50b11ac1b97e7`, tree `e56b8fcec343641ad2c8b5fecbe076815e51943d`) over `r11-base` (`493213f134e0d1f4812b079f0ff2c74206c6f2c9`, Qubes `v7.3.7-2-latest` with XSA-544 and XSA-546)
Packaging: `src/qubes-linux-kernel` branch `r11-virtgpulab5` (`b376ecaac8fb29b6781b6f142b5a4377b7f85f2b`)
Round 1 baseline: `r11-round1` (`8fb6baf060c5449d379a72f2bcb5fd6203971506`), `REVIEW-gemini-r1.md` (`c6117487418d6d1da1aef18acb1094fe2e747468fc4bcf1687460efefeeaf03f`, verdict `REJECT`)

## Verdict: ACCEPT

Every Round 1 finding (`R1-F1`..`R1-F5`) is cleanly and minimally closed in `0132`, `0133`, `0135`, and `0139` (`+41/-14` production lines across 8 files), with zero regressions and zero changes to any of the other 18 patches (`0101`-`0106`, `0122`-`0128`, `0131`, `0134`, `0136`-`0138`). The memory-ordering reasoning flagged in `HANDOFF.md` for `nouveau_fence_emit()` vs `nv84_fence_read()` holds on x86_64 and weakly-ordered architectures. All Round 2 KUnit suites (`57/57` nouveau across plain/4-CPU SMP/KASAN+UBSAN+lockdep, `42/42` xen, `4/4` `drm_task_id`), `44/44` plain mutants, `2/2` SMP sync-`VM_BIND` mutants across two 4-CPU runs, `W=1`, `checkpatch --strict`, `23/23` `style-check`, `58/58` RPM/module checks, `0`-leak privacy scan, and Claude Opus 5.5 writer provenance (`st_01a28e26` and `st_01a29515`) are independently verified.

No blocking or non-blocking defects remain in the r11 dom0 kernel build; two minor upstream-submission notes (outside x86_64 dom0 correctness) are recorded below for eventual `dri-devel` upstreaming.

---

## 1. Round 1 Finding Closure (`R1-F1`..`R1-F5`) and Patch Parity

Production diff `git diff r11-round1..r11 -- ':!drivers/gpu/drm/nouveau/tests/*' ':!drivers/gpu/drm/nouveau/.kunitconfig'` is strictly **8 files, +41 insertions, -14 deletions** (`nouveau_abi16.c` +4/-1, `nouveau_chan.c` +9/-4 including the 3-line `#include "tests/nouveau_chan_test.c"` guard, `nouveau_chan.h` +2/-0, `nouveau_exec.c` +1/-2, `nouveau_fence.c` +4/-2, `nouveau_fence.h` +1/-1, `nouveau_uvmm.c` +1/-1, `nv84_fence.c` +19/-3).

| ID | Round 1 Defect | Round 2 Fix & Audit Result | Tests & Mutants Verified |
|---|---|---|---|
| `R1-F1` (HIGH) | `nouveau_abi16_chan_idle()` returned `0` and skipped sibling kills when a channel was killed before or during `nouveau_channel_idle()` (deterministic 10 s `drm_sched` timeout vs 15 s fence wait). | **CLOSED** (`0133`, `nouveau_abi16.c:192-196`): calls `nouveau_channel_idle(chan->chan)` and checks `if (!ret && atomic_read(&chan->chan->killed)) ret = -ENODEV;` before the early return, while keeping the entry `killed` check so an exiting task still kills siblings of an already-killed channel instead of returning `-EINTR`. Verified synchronization: `__nouveau_channel_kill()` sets `chan->killed = 1` before `nouveau_fence_context_kill()` signals the idle fence under `fctx->lock`, so the awakened waiter always observes `killed == 1`. | `nouveau_abi16`: `idle_killed_while_waiting`, `channel_free_killed_while_waiting`, `gpuobj_free_killed_while_waiting`, `fini_waits_once` (`t->emits == 1` across 3 hung channels); `m35`, `m45` KILLED. |
| `R1-F2` (HIGH) | `__nouveau_channel_kill()` set `chan->killed = 1` without reporting, suppressing Track 4 `0126` fault/timeout reports on sibling channels (`!atomic_read(&chan->killed)` guard). | **CLOSED** (`0133`, `nouveau_chan.{c,h}`, `nouveau_exec.c`; `0126` untouched): adds `atomic_t kill_reported` initialized to `0` in `nouveau_channel_prep()`; `nouveau_channel_kill()` gates `nouveau_channel_kill_report()` on `!atomic_xchg(&chan->kill_reported, 1)` while `__nouveau_channel_kill()` sets only `killed`; removes the `!atomic_read(&chan->killed)` pre-guards in `nouveau_channel_killed()` and `nouveau_exec_job_timeout()`. Repeat kills remain idempotent (counted once; `nouveau_fence_context_kill()` is safe under `spin_lock_irqsave` on an empty pending list). | `nouveau_chan`: `kill_event`, `kill_event_after_client_kill`; `nouveau_exec`: `timeout`, `timeout_after_client_kill`; `nouveau_abi16`: `kill_then_timeout`; `m36`, `m37`, `m38` KILLED. |
| `R1-F3` (MEDIUM) | Same-VMM `nv84_fence_sync()` emitted GPU `ACQ_GEQ` on a client channel's per-channel fence VMA (`refs == 1`) with no lifetime reference across `CHANNEL_FREE`. | **CLOSED** (`0132`, `nv84_fence.c:119-124`): returns `-EOPNOTSUPP` whenever `prev->cli != &prev->cli->drm->client`, falling back to CPU `dma_fence_wait()` for all client channels. Driver-internal channels (`drm->cechan`, `drm->channel`) share `&drm->client.vmm` and live until device teardown (`nouveau_accel_ce_fini`/`nouveau_accel_gr_fini` after `nouveau_channel_idle()`), so GPU sync between driver channels remains safe. | `nouveau_nv84_fence`: `sync` (driver channels), `sync_client` (same-VMM client channels + cross-VMM client/driver); `m09`, `m39` KILLED. |
| `R1-F4` (MEDIUM) | Plain unsynchronized `fctx->seen` accesses in lockless `nv84_fence_read()` (`nouveau_fence_is_signaled()`) and plain `++fctx->sequence` in `nouveau_fence_emit()`. | **CLOSED** (`0132`, `nv84_fence.c:130-154`, `nouveau_fence.c:217-224`, `nouveau_fence.h:99`): `nv84_fence_read()` reads `fctx->seen` with `READ_ONCE()` and advances it monotonically with a `try_cmpxchg(&fctx->seen, &seen, seq)` loop using signed 32-bit wrap-safe `(s32)(seq - seen) > 0`; `nouveau_fence_emit()` stores `WRITE_ONCE(fctx->sequence, fctx->sequence + 1)`; inaccurate fence-lock comment removed. Zero plain accesses to `fctx->seen` remain after init. | `nouveau_nv84_fence`: `read_ahead`, `read_older`, `signaled_without_lock`; `m40` KILLED. |
| `R1-F5` (LOW) | Missing `0134` `err_job_fini` kref-drop test/mutant, missing `CHANNEL_FREE`/`GPUOBJ_FREE` tests, UP-only sync `VM_BIND` determinism, and `!(valid_domains & ~VRAM)` allowing `0` in `0135`. | **CLOSED** (`0135` `nouveau_uvmm.c:1084` + `0139`): `bind_validate_kind()` now requires `nvbo->valid_domains == NOUVEAU_GEM_DOMAIN_VRAM`; added `nouveau_uvmm_test_bind_sync_fails`, CPU pinning via `set_cpus_allowed_ptr(current, cpumask_of(raw_smp_processor_id()))` in `nouveau_uvmm_test_bind_sync` (matching `nouveau_sched`'s `WQ_PERCPU` workqueue), `CHANNEL_FREE` and `GPUOBJ_FREE` normal/interrupted/killed tests, and `nouveau_abi16_test_fini_waits_once`. | `m41`, `m42`, `m43`, `m44` KILLED; `m18` and `m19` KILLED on 4-CPU SMP in both `mutants-smp-1` and `mutants-smp-2`. |

**Unchanged series parity (`patches-r1/` vs `patches/`):**
- `0101`-`0106` (lending/gntdev): 6/6 identical `git patch-id --stable` and identical bytes (`r11-lending` `0ec02403f`, tree `844496565832...`).
- `0122`-`0128` (Track 4 zero-framing GPU hang reports): 7/7 identical `git patch-id --stable` and identical bytes (`r11-gpuhang` `864a13a48`, tree `d2c607cf7bf2...`), matching Track 4 round 4 apart from the `From` commit line.
- `0131`, `0134`: identical `git patch-id --stable`, differing from Round 1 solely in line 1 (`From <sha>`).
- `0136`, `0137`, `0138`: identical `git patch-id --stable`, differing from Round 1 solely in `From`, `index`, and `+3` hunk line offsets from `0133`.
- Packaging (`r11-virtgpulab5` `b376eca` vs `r11-virtgpulab5-round1` `bae59d2`): zero diff in `kernel.spec.in` and `config-qubes`; only the updated patch files changed.

---

## 2. Explicit Memory-Ordering Audit: `nouveau_fence_emit()` vs `nv84_fence_read()`

`HANDOFF.md` explicitly asks whether omitting an extra `smp_wmb()` around `WRITE_ONCE(fctx->sequence, fctx->sequence + 1)` in `nouveau_fence_emit()` (`nouveau_fence.c:218`) is safe against a lockless reader on another CPU running `nouveau_fence_is_signaled()` -> `nv84_fence_read()` (`nv84_fence.c:133-142`):

```c
// CPU0: nouveau_fence_emit()
WRITE_ONCE(fctx->sequence, fctx->sequence + 1);            // (1) store N to WB RAM
dma_fence_init(&fence->base, ..., fctx->sequence);
kref_get(&fctx->fence_ref);                                // (2) refcount_inc
ret = fctx->emit(fence);                                   // (3) nv84_fence_emit -> emit32 -> PUSH_KICK

// CPU1: lockless nv84_fence_read()
u32 seq = nouveau_bo_rd32(fctx->bo, 0);                    // (4) load fence page
smp_rmb();                                                 // (5) read barrier
if ((s32)(seq - READ_ONCE(fctx->base.sequence)) > 0)       // (6) load fctx->sequence
```

**Question:** Can CPU1 observe a legitimate GPU DMA write `seq == N` at (4) and a stale `fctx->base.sequence == N - 1` at (6), falsely latching `fctx->forged = true` and killing a healthy channel?

**Result: No — the `HANDOFF.md` reasoning holds on x86_64 (Qubes dom0) and on weakly-ordered architectures for real hardware kicks.**

1. **x86_64 (Qubes dom0 target):**
   - `fctx->sequence` is normal write-back (WB) RAM; `fctx->bo` (`NOUVEAU_GEM_DOMAIN_GART | NOUVEAU_GEM_DOMAIN_COHERENT`) is mapped coherent WB (`ttm_cached` when `nouveau_drm_use_coherent_gpu_mapping(drm)` is true) or uncached (`ttm_uncached` when `force_coherent` is true), never write-combining (WC).
   - Between (1) and the channel kick in (3), `kref_get(&fctx->fence_ref)` at (2) executes a `LOCK`-prefixed atomic RMW (`lock xadd` / `lock inc`), which is a full hardware memory barrier on x86_64 draining CPU0's store buffer to the cache-coherent fabric before any pushbuffer write or Volta/Turing+ WC BAR1 write (`nvif_chanc36f_gpfifo_kick()` line 16) can issue.
   - In addition, `nvif_chan506f_gpfifo_kick()` (`chan506f.c:10-11`) executes `wmb()` (`sfence`) before `nvif_wr32(&chan->userd, 0x8c, ...)`, and `nvif_chanc36f_gpfifo_kick()` (`chanc36f.c:16-21`) executes `wmb()` (`sfence`) + `nvif_rd32(&chan->userd, 0)` + `nvif_userc361_doorbell()` (UC `iowrite32_native`/`writel`).
   - Thus (1) is globally visible to all CPUs strictly before the GPU can receive the kick and DMA-write `N` to `fctx->bo[0]`. On CPU1, x86 TSO + `smp_rmb()` (`barrier()`) order the load of `fctx->bo[0]` before `READ_ONCE(fctx->base.sequence)`. CPU1 therefore cannot observe `seq == N` together with `fctx->sequence == N - 1` from any legitimate fence completion.
   - If a malicious channel's GPU work speculatively writes `N` to its own fence page *before* the kick, CPU1 observing `seq == N` with `fctx->sequence == N - 1` and latching `forged = true` is the intended detection of an ahead-of-emit forgery.

2. **Weakly-ordered architectures (ARM64 / PowerPC / RISC-V):**
   - On ARM64, `kref_get()` is relaxed, but `nvif_wr32()` expands to `iowrite32_native()` -> `writel()` -> `__io_bw()` = `dma_wmb()` = `dmb(oshst)` (Outer Shareable store barrier, strictly stronger than `smp_wmb()` = `dmb(ishst)`), and both `chan506f_gpfifo_kick` and `chanc36f_gpfifo_kick` execute `wmb()` (`dsb(st)`). On `asm-generic/io.h`, `__io_bw()` is `wmb()`. So (1) is also ordered before the MMIO kick on non-x86 architectures without an extra `smp_wmb()`.

3. **Non-blocking upstream-submission polish notes (not bugs on x86_64 dom0):**
   - For eventual upstream submission to `dri-devel`, `dma_rmb()` (`dmb(oshld)` on ARM64, `barrier()` on x86_64) rather than `smp_rmb()` (`dmb(ishld)`) is the canonical Linux primitive in `nv84_fence_read()` for ordering a DMA-written buffer load before a normal-memory load on non-x86 architectures.
   - Upstream `nouveau_bo_rd32()` (`nouveau_bo.c:825`) reads non-iomem sysmem with plain `*mem` rather than `READ_ONCE(*mem)`; it is safe here because it is an out-of-line function in `nouveau_bo.c` called immediately before `smp_rmb()`, though under LTO or KCSAN `READ_ONCE(*mem)` would be stricter.

---

## 3. Test, Mutant, Build, RPM, Privacy, and Provenance Verification

| Check | Verified Evidence | Result |
|---|---|---|
| Checksums (`HANDOFF.md`, `patches/SHA256SUMS`, `rpms/SHA256SUMS`) | `HANDOFF.md` `eb140fe6d21e...`; `patches/SHA256SUMS` `1468d4d9...` (22/22 OK); `rpms/SHA256SUMS` `6daad24d...` (5/5 OK); all 22 patch files inside `.src.rpm` match `patches/SHA256SUMS` 22/22 byte-for-byte. | PASS |
| KUnit nouveau (plain, 4-CPU SMP, KASAN+UBSAN+lockdep) | `nv-lean`: 57/57 PASS; `nv-smp`: 57/57 PASS (`CONFIG_SMP=y`, `smp: Brought up 1 node, 4 CPUs`); `all-debug`: 57/57 nouveau (`CONFIG_KASAN=y`, `CONFIG_UBSAN=y`, `CONFIG_PROVE_LOCKING=y`, `CONFIG_LOCKDEP=y`, `CONFIG_DEBUG_ATOMIC_SLEEP=y`, `CONFIG_DEBUG_LIST=y`), 42/42 xen, 4/4 `drm_task_id`, 0 skipped; 0 KASAN/UBSAN/lockdep/BUG/WARNING lines in all three `*.raw.log` files. | PASS |
| Mutants (plain + 4-CPU SMP) | `logs/mutants/summary.json` (`head=b6feff054de7`): **44/44 KILLED**, every named test failed and every mutated `.o` changed hash, 4/4 clean controls 57/57 PASS. `logs/mutants-smp-1/summary.json` and `logs/mutants-smp-2/summary.json`: `m18_sync_bind_no_wait` and `m19_sync_bind_keeps_reference` **2/2 KILLED** in both runs on verified `CONFIG_SMP=y` 4-CPU kernels (`mut-smp-a` and `mut-smp-b` both show `smp: Brought up 1 node, 4 CPUs`), with 8/8 clean controls 57/57 PASS. | PASS |
| `W=1` builds | `logs/65-objs-w1.out`: 28/28 modified objects (r10 config + `nouveau_fence.o`), 0 errors, 0 warnings. `logs/make-nv-lean.log`: 766 nouveau + test objects, 0 errors, 0 warnings. | PASS |
| `checkpatch.pl --strict` & `style-check` | `logs/63-checkpatch.log`: `0131`-`0138` 0/0/0, `0139` only `FILE_PATH_CHANGES`; `logs/79-checkpatch-lending.log` identical to Round 1. `logs/76-style-all.log`: **23/23** (`22` kernel + `1` packaging) `0 failures, 0 warnings` with spaCy detectors active (`S2`/`S3`/`W7` INFO lines in `logs/63-style.log`). | PASS |
| Export, RPM build, module checks, UAPI parity | `logs/70-export.log` + `logs/77-recheck.out`: 22/22 apply cleanly via `git apply` and `patch -p1 --fuzz=0` producing tree `e56b8fce...`, byte-identical on re-export. `logs/72-rpmbuild.log`: 38 patches applied with `--fuzz=0`, 0 kernel warnings (only 4 `dummy_psu.c`, 1 `egrep`, 1 absolute `build` symlink). `logs/74-verify.log`: **58/58 PASS**; config differs from r10 solely in stock Qubes `CONFIG_GCC_PLUGINS=y` and `CONFIG_GCC_PLUGIN_LATENT_ENTROPY=y`; all 6 module SHA-256s match `HANDOFF.md`; direct `nm`/`strings` on `nouveau.ko` confirms 0 `nouveau_chan_test` symbols/strings; `include/uapi/drm/nouveau_drm.h` in `kernel-latest-devel` is byte-identical to r10. | PASS |
| Privacy scan | `logs/73-privacy.out`: self-tested across all pattern classes, `PRIVACY_DONE leaks=0`, `PRIVACY rc=0`; all matches are Round 1's verified upstream ones. | PASS |
| Writer provenance (cross-family verification) | Independently verified on the workstation: `st_01a28e26` (`r11-build-dom0-kernel`, pre-restart author of `0131`-`0138`) is recorded in `/home/user/.omo/memory/agents/graphics-virtualization-5e543765/runtime/facts-queue/parked/20261219T135407639Z-dace4502db2f-8cdd2e88.json` with its own `env()` showing `PI_MODEL=claude-opus-5-5`, `PI_PROVIDER=anthropic`; `st_01a29515`'s session JSONL on disk records exclusively `claude-opus-5-5` across all entries (274 total at task completion: 229 `anthropic` + 45 `ai-gateway-anthropic`; 268/268 when `HANDOFF.md` was written; 0 Gemini and 0 GPT entries). Gemini 4 Neon's Round 1 and Round 2 reviews are strictly cross-family. | PASS |

**Scope honestly disclosed in `HANDOFF.md`:** This build has not yet been booted on Xen/Qubes or run on NVIDIA hardware (T4 hardware coverage is carried from r10 with identical UAPI/ABI); `PF_EXITING`, fence uevents, and suspend/resume are not exercised in KUnit; untouched Track 4 `0126` queues `nouveau_channel_kills_dump` on deprecated `system_wq` (follow-up for Track 4).
