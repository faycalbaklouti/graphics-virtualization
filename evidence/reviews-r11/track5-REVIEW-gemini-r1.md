# Track 5 Cross-Family Security Review (Gemini 4 Neon, Round 1)

Reviewed target: `/srv/qubes-lab/runs/r11/track5-video-hardening/` (`qubes-video-host` commit `6c9ddcf`, tree `9dd093f6cbc0`; `cros-codecs` `15fb5d1`; `cros-libva` `4866108`; `virtio-media` `e9caeaf`; `vhost-device` `5ba875a`; `server-vhost` `511777e`; `vm-memory` `b2d7f21`; `qubes-virtgpu-video-guest` `f84fcf7`; `qubes-virtgpu-manager` `0bc060b`; `host-rpm` `b1be7d8`; `va-radeonsi` `c2e0f0d`; all 7 RPMs in `rpms/r11/`).
Reviewer: Gemini 4 Neon (read-only audit; no source trees or commits modified).
Date: 2026-12-18.

## Verdict: REJECT

Finding counts: 0 BLOCKER, 2 HIGH, 4 MEDIUM, 3 LOW, 1 NIT group.

Two HIGH findings (`R1-01` dom0-to-guest uninitialized memory disclosure and Rust UB in `virtio-media`, and `R1-02` `export_delay` measured after `va.decode()` returns in `qvh-va`, defeating `Verdict::FenceLate`) and four MEDIUM findings (`R1-03` root-caused `i915` execlists `fence_missing` reliability failure, `R1-04` AMD/xe Gate 4 DoS weakening and missing Intel `vecs`/`xe` checks, `R1-05` `stage2-xe.list` policy/comment defects, and `R1-06` `verified-drivers` lacking generation/PCI scoping before `i915` can be added) require remediation before shipping.

The r11 closure work for F-04, F-06, F-08, F-09, F-10, F-11, F-12, R2-01, i965 removal, `stage2-i915.list` (13 traced ioctls), Gate 3 to Stage 2 binding, the unified AMD worker rebuild, the privacy scan (0 leaks across all binary RPMs and SRPMs), and the current `amdgpu`-only `verified-drivers` default gate is sound.

## Findings Summary

| ID | Severity | Area | Location | Summary |
|---|---|---|---|---|
| R1-01 | HIGH | virtio-media | `virtio-media/device/src/protocol.rs:304-338`, `devices/video_decoder.rs:639,773-782`, `io.rs:121-127` | Uninitialized dom0 stack/heap memory (up to 68 bytes per `SOURCE_CHANGE`, 8 bytes per `DQBUF`/`QBUF`/`QUERYBUF`) leaked to guest + Rust UB |
| R1-02 | HIGH | qvh-va fence | `qubes-video-host/crates/qvh-va/src/kernel.rs:67-69` | `export_delay` measured after `va.decode()` returns instead of from `began_ns`, bypassing `Verdict::FenceLate` |
| R1-03 | MEDIUM | iHD fence_missing | `qubes-video-host/crates/qvh-va/src/fence.rs:96-105`, `kernel.rs:59-88`, `examples/hardware.rs:1213` | `i915` execlists `process_csb()` drops runtime updates on fast jobs, causing 1.9% unstraced `fence_missing` drops on valid streams; runner adds 60 s stall per hit |
| R1-04 | MEDIUM | Gate 4 timeouts | `qubes-video-host/crates/qvh-va/src/gates.rs:120,298-312`, `system.rs:71-97` | `MAX_KERNEL_TIMEOUT` doubled to 20 s for AMD and `xe`; Intel Gate 4 omits `vecs*` and `xe` `preempt_timeout_us`/`wedged_mode` |
| R1-05 | MEDIUM | seccomp (`xe`) | `qubes-video-host/seccomp/stage2-xe.list:1-17` | Still allows `DRM_IOCTL_VERSION` and `DRM_IOCTL_GET_CAP`, misstates `userptr` exclusion (`XE_VM_BIND` includes `MAP_USERPTR`), permits `LR_MODE` timeout bypass, omits `XE_WAIT_USER_FENCE` |
| R1-06 | MEDIUM | verified-drivers | `src/host-rpm/qubes-video-host.spec:9`, `src/manager/.../backend.py:148-155,223-237`, `seccomp/stage2-i915.list` | Driver-only gating would default-enable untested Gen12+ AV1/GuC `i915` hosts after a Gen9.5 pass, risking first-boot `SIGSYS` and permanent video block |
| R1-07 | LOW | virtio-media | `virtio-media/device/src/devices/video_decoder.rs:1122-1137` | Early `?` in `reqbufs()` leaks `MmapMappingManager` offsets and leaves `DecoderState` desynchronized after `old_buffers` are dropped |
| R1-08 | LOW | qvh-backend | `qubes-video-host/crates/qvh-backend/src/lib.rs:304,331,541-546` | Unbounded `mpsc::channel()` allows guest-driven OOM self-DoS; `release_stream()` leaves `formats.pending` stale on `Failed` |
| R1-09 | LOW | vhost-device-media | `vhost-device/vhost-device-media/src/vhu_media.rs:299-305`, `vhu_adapters.rs:284-285` | Uncapped `EVENT_IDX` command-queue loop can starve `EVENT_Q`, session `poll_fd`s, and `exit_event`; unchecked `total_size` sum in `GuestMemoryMapping::new` |
| R1-10 | NIT | Hygiene | `dispatcher/qubes-video-host.c:120`, `contract.rs:55`, `video_decoder.rs:813`, `vhu_media.rs:318,331`, `system.rs:219`, `va-intel` RPM | Render minor `< 192` bound, `wrapping_add` on `sequence_cpt`, checked arithmetic in `vhu_media.rs`, empty `CREDENTIALS_DIRECTORY` guard, unused `i965_drv_video.so`, stale `final-privacy.log` RPM rev |

---

## Detailed Root-Cause Assessment: `fence_missing` on `iHD`

### Summary Verdict on `fence_missing`

`fence_missing` on `iHD` is neither a file-descriptor/memory leak, nor a missing-fence bug in `iHD`, nor a security bypass. It is a deterministic interaction between fast 64x64 VP9 decodes finishing before `DMA_BUF_IOCTL_EXPORT_SYNC_FILE` (producing a stub fence) and an upstream Linux `i915` execlists `fdinfo` accounting blind spot in `process_csb()` and `intel_context_get_total_runtime_ns()`. The service fails closed (`SessionError("fence_missing")`), so isolation holds, but valid VP9 streams suffer spurious session aborts (25% in `sessions`, 1.9% unstraced in `out-fence`).

### Evidence from the Hardware Traces

Inspecting `logs/r11/intel-trace-2/out-ihd-kill/strace-sessions.txt`, `strace-fuzzed.txt`, `run-fuzzed.txt`, and `out-fence/run-fuzzed.txt` establishes four facts:

1. Identical syscalls on pass vs fail: Comparing `exec #2` (pass, `strace-fuzzed.txt:2058-2109`) and `exec #3` (`fence_missing`, `strace-fuzzed.txt:2722-2774`) decoding the exact same 64x64 VP9 keyframe shows byte-for-byte identical ioctl sequences (`0xc0406469` `EXECBUFFER2_WR` = 0, `0xc0086202` `EXPORT_SYNC_FILE` = 0, `poll` = 1, 2x `0xc0383e04` `SYNC_IOC_FILE_INFO` = 0, `pread64(fdinfo)` = 492 bytes). Across all 29 `fence_missing` events in `strace-fuzzed.txt`, `err_exports = 0` and `err_infos = 0`, and `run-sessions.txt` confirms `dmabufs ok` (0 leaked descriptors).
2. 35% of all 64x64 VP9 decodes already get a stub fence: Classifying all 10,121 exports in `strace-fuzzed.txt` yields `fast_ok (<40 us poll) = 3,490` (34.5%), `slow_ok (>=40 us) = 6,602` (65.2%), `fast_fail (<40 us) = 26`, `slow_fail (>=40 us) = 3` (all 3 `slow_fail` cases occurred during host CPU scheduling stalls where surrounding non-blocking ioctls also took 100-430 us). In `exec #2`, `poll()` waited 212 us for the real unsignalled fence; in `exec #3`, `poll()` returned immediately in 21 us because the job had already finished during the 171 us `EXECBUFFER2 -> EXPORT_SYNC_FILE` gap.
3. Linux `dma_resv_get_singleton()` drops already-signalled clean fences: When the GPU finishes before `DMA_BUF_IOCTL_EXPORT_SYNC_FILE`, `dma_buf_export_sync_file()` -> `dma_resv_get_singleton()` -> `dma_fence_unwrap_merge()` prunes error-free signalled fences and substitutes `dma_fence_get_stub()` (`status = 1`, `timestamp_ns = 0 < began_ns`). `classify_with()` (`fence.rs:96`) therefore cannot match the fence timestamp and falls back to `observation.engine_after_ns > observation.engine_before_ns` (`fence.rs:101`).
4. `drm-engine-video` failed to advance even 2.17 ms after `EXECBUFFER2`: In `fm#20` (`strace-fuzzed.txt:4993200-4993208`), `pread64(fdinfo)` ran 2,173 us after `EXECBUFFER2` and 1,009 us after `EXPORT_SYNC_FILE`, yet `engine_after_ns` was still `<= engine_before_ns`.

### Exact Linux v6.12 `i915` Kernel Mechanism

In Linux v6.12 (`drivers/gpu/drm/i915/gt/intel_execlists_submission.c:process_csb()`, `gt/intel_lrc.h:lrc_runtime_start()/stop()`, `gt/intel_context.c:intel_context_get_total_runtime_ns()`, `i915_drm_client.c:show_client_class()`):

1. `__execlists_schedule_out()` does not call `lrc_update_runtime()`. On Gen9.5 execlists, `lrc_runtime_start()` and `lrc_runtime_stop()` (the sole caller of `lrc_update_runtime()`) run only at the end of `process_csb()`, gated by `if (*prev != *execlists->active) { ... if (prev_ce != active_ce) { lrc_runtime_stop(prev_ce); lrc_runtime_start(active_ce); } }`.
2. Permanent zero accounting on CSB `PROMOTE` + `COMPLETE` coalescing: When an idle `vcs0` receives a tiny 64x64 decode batch and finishes it before `process_csb()` processes the `PROMOTE` CSB event, a single `process_csb()` pass drains both `PROMOTE` and `COMPLETE`. Before the loop `*prev == NULL`; after the loop `*execlists->active == NULL`. Thus `if (*prev != *execlists->active)` evaluates `NULL != NULL` (`false`), skipping `lrc_runtime_start()`, `lrc_runtime_stop()`, and `lrc_update_runtime()` completely. `ce->stats.runtime.total` remains 0 and `ce->stats.active` remains 0 permanently for that job (explaining `fm#20` at 2.17 ms).
3. Pre-CSB window explains the 7.2x higher unstraced rate (0.26% with strace vs 1.88% without): Because `lrc_runtime_start()` is driven by the CSB softirq tasklet rather than submission, the seqno breadcrumb can signal the `dma_fence` (yielding a stub fence) before `process_csb()` has run. With `strace` attached, ~92-134 us of ptrace overhead between `EXPORT_SYNC_FILE` and `pread64(fdinfo)` usually lets `process_csb()` settle. Without `strace`, `pread64(fdinfo)` runs ~10-15 us after `EXPORT_SYNC_FILE`, hitting the pre-CSB zero window 7.2x more often.
4. Lockless TOCTOU and non-monotonicity: `intel_context_get_total_runtime_ns()` reads `ce->stats.runtime.total` then `READ_ONCE(ce->stats.active)` with no seqlock or barrier; a concurrent `lrc_runtime_stop()` causes a reader to see old `total` (0) and new `active` (0). In addition, `show_client_class()` mixes CPU wall-clock active time (`ktime_get_raw_fast_ns() - active`) with hardware `CTX_TIMESTAMP` on schedule-out, which can step backward between rapid back-to-back frames on the same context (as seen in `strace-sessions.txt` `S0` Frame 0 -> Frame 1).

### Resolution of the Unstraced Slowdown (0.77 s vs 0.15 s/session)

The 5x slowdown without `strace` noted in `HANDOFF.md` sections 2 and 6 is a test-runner artifact in `crates/qubes-video-host/examples/hardware.rs:1213`, not a service or GPU stall. `fuzzed_mode()` unconditionally calls `play.rejection(&mut service, log_from)` after every iteration, including sessions that failed on `fence_missing`. `play.rejection()` (`hardware.rs:838`) polls the service log in a 5 ms loop waiting for `"access unit refused"` and `"rule"`, which `fence_missing` never emits, blocking for the full `WAIT = 60 s` on every `fence_missing` session (`26 * 60 / 10000 = 0.156 s/session` with strace; `~13..19 * 60 / 1010 = 0.77..1.13 s/session` without strace) while the service sits idle in `futex`.

---

## Detailed Findings

### R1-01 (HIGH) — Uninitialized dom0 memory disclosure and Rust UB in `virtio-media` event and ioctl serialization

Locations:
- `src/worker/virtio-media/device/src/protocol.rs:304-312` (`DequeueBufferEvent::as_bytes`)
- `src/worker/virtio-media/device/src/protocol.rs:329-337` (`SessionEvent::as_bytes`)
- `src/worker/virtio-media/device/src/devices/video_decoder.rs:636-643` and `:770-783`
- `src/worker/virtio-media/device/src/io.rs:97-99,121-127` (`unsafe impl IntoBytes for LeWrapper<T>`)

Failure / Exploit Scenario:
On x86_64 (verified against `/usr/include/linux/videodev2.h` via `gcc`):
- `struct v4l2_event` has size 136, align 8, `offsetof(type)=0`, `offsetof(u)=8` (4 bytes padding at `4..8`), `sizeof(u)=64`, `sizeof(v4l2_event_src_change)=4`, `offsetof(reserved)+32=132` (4 bytes tail padding at `132..136`).
- `video_decoder.rs:773-782` constructs `v4l2_event` with `u: v4l2_event__bindgen_ty_1 { src_change: v4l2_event_src_change { changes: SrcChanges::RESOLUTION.bits() } }`, initializing only 4 of the 64 union bytes and leaving 60 union bytes plus 8 struct padding bytes uninitialized.
- `SessionEvent::as_bytes()` (`protocol.rs:331`) asserts in its `SAFETY` comment that `SessionEvent` has "no padding and fully initialized bytes" and creates `&[u8]` over all `size_of::<Self>()` bytes via `std::slice::from_raw_parts`. `vhost-device-media/src/vhu_adapters.rs:107` writes that slice directly into the untrusted guest's eventq memory.
- Likewise, `struct v4l2_buffer` has size 88, align 8, `offsetof(field)=16`, `offsetof(timestamp)=24` (4 bytes padding at `20..24`), and `offsetof(request_fd)+4=84` (4 bytes tail padding at `84..88`). Both `DequeueBufferEvent::as_bytes()` (`protocol.rs:307`) and `unsafe impl IntoBytes for LeWrapper<T>` (`io.rs:121`) read across these 8 padding bytes on every `DQBUF`, `QBUF`, and `QUERYBUF`.
- Because creating a `&[u8]` over uninitialized bytes is Rust UB and struct moves do not preserve padding initialization, an unprivileged guest can harvest up to 68 uninitialized dom0 worker stack/heap bytes per resolution change (by repeatedly starting streams or toggling formats) and 8 bytes per buffer dequeue, potentially leaking dom0 ASLR pointers or heap contents across the guest/dom0 boundary.

Fix Requirement:
- Replace raw `std::slice::from_raw_parts` in `SessionEvent::as_bytes()` and `DequeueBufferEvent::as_bytes()` and the blanket `unsafe impl IntoBytes for LeWrapper<T>` with explicit serialization into zero-initialized byte arrays (`[0u8; N]`) writing each field at its V4L2 ABI offset (or `MaybeUninit::zeroed()` written directly in place before copying out via raw pointer / byte array, without by-value struct moves that leave padding undef).
- For `v4l2_event` in `video_decoder.rs:773-782`, zero the full 64-byte `u.data` array before setting `src_change.changes` (or serialize directly into a zeroed wire buffer).
- Add a regression test that poisons stack memory with a non-zero pattern (`0xAA`), constructs `SessionEvent` (`SOURCE_CHANGE` and `EOS`) and `DequeueBufferEvent`, and asserts every padding byte and unused union byte in the serialized output is `0x00`.

### R1-02 (HIGH) — `KernelFences::observe()` measures `export_delay` after `va.decode()` returns, bypassing `Verdict::FenceLate`

Location:
- `src/worker/qubes-video-host/crates/qvh-va/src/kernel.rs:67-69` (called from `crates/qvh-va/src/exec.rs:141-145`; consumed by `crates/qvh-va/src/fence.rs:77-105`)

Failure / Exploit Scenario:
- `exec.rs:141` captures `began = self.fences.now_ns()` before calling `self.va.decode(...)`.
- `kernel.rs:67-69` ignores `began_ns` for `export_delay` and instead computes:
  ```rust
  let ended = clock::monotonic_ns();
  let sync = buffer.and_then(|buffer| dmabuf::export_sync_file(buffer).ok());
  let export_delay = Duration::from_nanos(clock::monotonic_ns().saturating_sub(ended));
  ```
- This measures only the `DMA_BUF_IOCTL_EXPORT_SYNC_FILE` ioctl itself (~5-20 us), not the elapsed time since job submission inside `va.decode()`.
- If `vaEndPicture()` stalls or blocks internally (e.g. a synchronous `GEM_WAIT`/`SET_DOMAIN` call in a VA driver, or host CPU preemption between `EXECBUFFER2`/`AMDGPU_CS` and `vaEndPicture()` returning) for longer than `kernel_timeout` (2 s on AMD), a hung job can time out, reset, and have its fence pruned before `export_sync_file()` executes. `export_delay` still reads ~10 us (`<= 500 ms`), so `Verdict::FenceLate` (`fence.rs:99`) never triggers; because the hung job burned GPU engine time (`engine_after_ns > engine_before_ns`), `classify_with()` returns `Verdict::ReadBack` instead of `FenceLate` or `Guilty`, failing to blame/block the qube and returning corrupt surface data.

Fix Requirement:
- Measure `export_delay` from `began_ns`: `Duration::from_nanos(clock::monotonic_ns().saturating_sub(began_ns))`.
- Add a unit test verifying that a slow `va.decode()` exceeding `fence_window(kernel_timeout)` followed by a stub fence and grown engine time classifies as `Verdict::FenceLate`, not `Verdict::ReadBack`.

### R1-03 (MEDIUM) — `iHD` `fence_missing` reliability bug from `i915` execlists `fdinfo` blind spot, plus `hardware.rs` 60 s stall

Locations:
- `src/worker/qubes-video-host/crates/qvh-va/src/fence.rs:96-105`
- `src/worker/qubes-video-host/crates/qvh-va/src/kernel.rs:59-88`
- `src/worker/qubes-video-host/crates/qubes-video-host/examples/hardware.rs:1213`

Failure Scenario:
As proved in the Root-Cause Assessment above, relying on `i915` `fdinfo` `drm-engine-video` growth as the sole fallback when a fast job completes before `EXPORT_SYNC_FILE` causes 1.9% of single-frame 64x64 VP9 sessions (unstraced) and 1 of 4 valid streams in `sessions` to abort with `SessionError("fence_missing")`. Any legitimate Intel `i915` execlists user decoding small or fast VP9 frames will hit random playback failures.

Fix Requirement:
- After fixing `R1-02` so `export_delay` accurately bounds total `began_ns -> export_sync_file` elapsed time (`<= fence_window(kernel_timeout)` <= 500 ms, far below `i915`'s 14.76 s timeout), supplement the stub-fence fallback on `i915` with `DRM_IOCTL_I915_GET_RESET_STATS` (`0xc0186472`, already in `stage2-i915.list`) or an equivalent kernel reset-counter check confirming zero guilty, pending, or new global GPU resets occurred, rather than treating an unchanged `i915` execlists `drm-engine-video` counter as a hard failure when Gate 7 has already verified write-fence attachment on the exported dmabuf.
- In `examples/hardware.rs:1213`, call `play.rejection()` only when `verdict == "REJECT"` so `ERROR` sessions do not sleep 60 s each.
- Re-run the unstraced 10,000-session fuzzed suite and `sessions` test on Intel hardware and verify 0 `fence_missing` errors.

### R1-04 (MEDIUM) — Gate 4 weakens AMD/`xe` DoS ceiling to 20 s and omits Intel `vecs*` and `xe` `preempt_timeout_us` / `wedged_mode` checks

Locations:
- `src/worker/qubes-video-host/crates/qvh-va/src/gates.rs:120` (`MAX_KERNEL_TIMEOUT`)
- `src/worker/qubes-video-host/crates/qvh-va/src/gates.rs:298-312` (`xe_job_timeout`)
- `src/worker/qubes-video-host/crates/qvh-va/src/system.rs:71-97` (`intel_video_engines`)

Failure / Exploit Scenario:
1. Raising `MAX_KERNEL_TIMEOUT` globally from 10 s to 20 s (`STUCK_TIMEOUT - 5 s`) solely for `i915`'s 14.76 s heartbeat default allows an `amdgpu` host with `lockup_timeout` between 10 s and 20 s (and `xe` up to 20 s) to pass Gate 4, doubling AMD's worst-case single-job VCN lockup DoS window from 10 s to 20 s and cutting the reset/drain margin under `STUCK_TIMEOUT` (25 s) to 5 s.
2. `intel_video_engines()` inspects only `drm/card*/engine/vcs*` (i915) and `tile*/gt*/engines/vcs` (xe), omitting `vecs*` even though `fence.rs:109-123` counts `drm-engine-video-enhance` / `drm-cycles-vecs`. Furthermore, because `DRM_IOCTL_I915_GEM_EXECBUFFER2_WR` and `DRM_IOCTL_XE_EXEC` cannot be ring-filtered by seccomp, a compromised worker can target `vecs0`, `rcs0`, or `bcs0`; if any of those has `heartbeat_interval_ms == 0`, Gate 4 misses it.
3. On `xe` (Linux v6.12 `drivers/gpu/drm/xe/xe_guc_submit.c:1031-1135`), `guc_exec_queue_timedout_job()` waits up to `min(preempt_timeout_us, 5 s)` for GuC `disable_scheduling`, and wedges the entire GPU instead of per-engine reset when `xe.wedged_mode == 2`. `xe_job_timeout()` checks neither `preempt_timeout_us` nor `wedged_mode`.

Fix Requirement:
- Move `max_timeout: Duration` onto `PlatformEntry` (`10 s` for `amdgpu` and `xe`, `20 s` for `i915` only).
- Include `vecs*` in `intel_video_engines()` (and evaluate checking non-zero heartbeat on all engines of the render node to bound hangs from a compromised worker).
- For `xe`, account for `preempt_timeout_us` (capped at 5 s) in `xe_job_timeout()` and check `/sys/module/xe/parameters/wedged_mode` != `2` (passing via `LoadCredential=` if root-only).

### R1-05 (MEDIUM) — `seccomp/stage2-xe.list` contains disallowed/untraced ioctls and misstates `userptr` / timeout-bypass surface

Location:
- `src/worker/qubes-video-host/seccomp/stage2-xe.list:1-17`

Failure / Exploit Scenario:
Cross-checking all 31 ioctl numbers in `stage2-xe.list` against `/usr/include/drm/xe_drm.h` shows:
1. `0xc0406400` (`DRM_IOCTL_VERSION`) and `0xc010640c` (`DRM_IOCTL_GET_CAP`) remain in line 17, directly contradicting line 7 ("without those that a render node refuses (KMS, client caps, version, unique name, flink and open)").
2. Line 8 claims `userptr` is excluded, but on `xe` userptr is `DRM_XE_VM_BIND_OP_MAP_USERPTR` (`0x2`) inside `DRM_IOCTL_XE_VM_BIND` (`0x40886445`), which line 17 allows. In addition, `DRM_IOCTL_XE_VM_CREATE` (`0xc0206443`) allows `DRM_XE_VM_CREATE_FLAG_LR_MODE` (`1 << 1`), setting `timeout = MAX_SCHEDULE_TIMEOUT` (`xe_guc_submit.c:1299`) and allowing a compromised worker on `xe` to bypass Gate 4's job timeout bound entirely.
3. Line 17 allows `lseek`, `sysinfo`, `uname`, `DMA_BUF_SET_NAME_B`, and 15 syncobj ioctls (including `FD_TO_HANDLE`, `HANDLE_TO_FD`, `EVENTFD`, `SIGNAL`, `TIMELINE_SIGNAL`), while omitting `0xc038644a` (`DRM_IOCTL_XE_WAIT_USER_FENCE`), because `xe` has never been traced on hardware.

Fix Requirement:
- Remove `0xc0406400` (`DRM_IOCTL_VERSION`) and `0xc010640c` (`DRM_IOCTL_GET_CAP`) from `stage2-xe.list`.
- Update the comments in `stage2-xe.list` and `seccomp/README.md` to state accurately that seccomp cannot block `DRM_XE_VM_BIND_OP_MAP_USERPTR` inside `XE_VM_BIND` or `DRM_XE_VM_CREATE_FLAG_LR_MODE` inside `XE_VM_CREATE`.
- Keep `xe` out of `verified-drivers` (and trace `xe` on real hardware before enabling it; consider gating `xe` off in `INTEL_TABLE` until traced).

### R1-06 (MEDIUM) — `verified-drivers` lacks Intel GPU generation/PCI-ID scoping

Locations:
- `src/host-rpm/qubes-video-host.spec:9` (`%global verified_drivers amdgpu`)
- `src/manager/qubes-virtgpu-manager-1.0/qubes_virtgpu_manager/backend.py:25,148-155,223-237`
- `src/worker/qubes-video-host/seccomp/stage2-i915.list:1-15`

Failure Scenario:
The current package lists only `amdgpu`, which safely gates Intel off by default today. However, the handoff workflow (`HANDOFF.md` section 7) plans to add bare `i915` once Gen9.5 passes Qubes bare-metal tests. Because `i915` serves both Gen9.5 (VP9-only, execlists) and Gen12+ (Tiger Lake / Alder Lake / Raptor Lake / Meteor Lake: AV1 decode + GuC submission), listing bare `i915` would default-enable hardware video on untested Gen12+ systems. On Gen12+, `iHD` exercises AV1 paths and newer `i915` ioctls (such as `I915_GEM_CREATE_EXT`, `I915_GEM_CONTEXT_CREATE_EXT`, `I915_QUERY`) not present in the Gen9.5-traced 13-ioctl `stage2-i915.list`, causing `SIGSYS` on first decode and triggering `ExecStopPost` (`video-stopped`) to permanently block the qube's video decode.

Fix Requirement:
- Support optional PCI device-ID or generation entries in `/usr/share/qubes-video-host/verified-drivers` and `backend.py` (matched against `/sys/class/drm/renderD*/device/device`), or block adding bare `i915` until both Gen9.5 and Gen12+ (AV1 + GuC) have been hardware-traced and bare-metal verified under `stage2-i915.list`.

### R1-07 (LOW) — `VideoDecoder::reqbufs()` early `?` leaks `host_mapper` registrations and desynchronizes `DecoderState`

Location:
- `src/worker/virtio-media/device/src/devices/video_decoder.rs:1122-1137`

Failure Scenario:
Lines 1101-1120 clear `pending_*_buffers` and drop `old_buffers`. Lines 1148-1169 properly roll back `new_buffers`, unregister `MmapMappingManager` offsets, notify `buffers_allocated(direction, 0)`, call `queue_released`, and transition state to `Queue::Free` if `VideoDecoderBuffer::new()` fails. However, an error from `.first().ok_or(EINVAL)?` (line 1127) or `host_mapper.register_buffer(...)?` (line 1135) returns early without running that rollback, leaking previously registered offsets (`0..i`) and leaving `DecoderState` in `Queue::Allocated` with an empty buffer vector. Not currently reachable in `qubes-video-host` (`without_host_memory()` selects `MemoryType::UserPtr` and `qvh-backend` always supplies 1 plane), but a real defect in `virtio-media`.

Fix Requirement:
- Validate `sizeimage` before dropping `old_buffers`, and handle `register_buffer` errors through the same rollback path as `VideoDecoderBuffer::new`.

### R1-08 (LOW) — `qvh-backend` unbounded `mpsc::channel()` and stale `formats.pending` in `release_stream()`

Locations:
- `src/worker/qubes-video-host/crates/qvh-backend/src/lib.rs:304,331,451,533`
- `src/worker/qubes-video-host/crates/qvh-backend/src/lib.rs:541-546`

Failure Scenario:
1. `Backend::start` creates an unbounded `std::sync::mpsc::channel()`. While the VA thread is busy on a decode, a malicious guest can flood `QBUF` with `data_offset != 0` (queuing unlimited `Job::Refused` messages because `QBUF` fails without marking the buffer `QUEUED`) or cycle `QBUF` + `STREAMOFF(OUTPUT)` (each queueing a `Job::Decode` holding up to a 16 KB `PageList`), growing host heap until `MemoryMax=512M` OOM-kills this qube's own worker. Impact is self-DoS only (per-qube process + `MemoryMax=512M` + `video-stopped` blocks the attacking qube).
2. `BackendSession::release_stream()` clears `self.formats.committed = None` but omits `self.formats.pending = None`. If a session fails (`Command::Error`) while in `CaptureSetup`/`ResolutionChange` before `STREAMOFF(OUTPUT)`, `G_FMT(CAPTURE)` and `G_SELECTION(CROP_BOUNDS)` in `Failed` state return the dead stream's pending format.

Fix Requirement:
- Add `self.formats.pending = None;` to `BackendSession::release_stream()` (`lib.rs:544`).
- Count `input_refused` atomically on `SessionShared` (or bound the job queue) so rejected `QBUF` calls cannot grow the VA thread inbox without bound.

### R1-09 (LOW) — `vhost-device-media` uncapped `EVENT_IDX` loop and unchecked `GuestMemoryMapping` sum

Locations:
- `src/worker/vhost-device/vhost-device-media/src/vhu_media.rs:299-305`
- `src/worker/vhost-device/vhost-device-media/src/vhu_adapters.rs:284-285`

Failure Scenario:
1. When `VIRTIO_RING_F_EVENT_IDX` is negotiated, a malicious guest continuously advancing `avail.idx` on `COMMAND_Q` keeps `enable_notification()` returning `true`, pinning the single vring worker thread inside `handle_event(COMMAND_Q)` and starving `EVENT_Q`, session `poll_fd`s, and `exit_event` until the domain is destroyed or paused.
2. In `vhu_adapters.rs:284-285`, `GuestMemoryMapping::new` computes `total_size` with unchecked addition and allocates `vec![0u8; total_size]` without a cap (not reachable by `qubes-video-host`, which does not call `VuMemoryMapper::new_mapping`, but present in `vhost-device-media`).

Fix Requirement:
- Cap consecutive `EVENT_IDX` iterations per `handle_event(COMMAND_Q)` wake (re-notifying/yielding back to `epoll_wait` when work remains so `exit_event` and session fds stay responsive).
- Use `try_fold` with `checked_add` and an explicit upper bound in `GuestMemoryMapping::new`.

### R1-10 (NIT) — Defense-in-depth and packaging hygiene items

- `dispatcher/qubes-video-host.c:120` and `crates/qubes-video-host/src/contract.rs:55`: `is_render_node` checks `minor >= 128` without `< 192` (minors `192..255` are Linux DRM `accel` nodes since 6.2; mitigated by `DRM_IOCTL_VERSION` and `DeviceAllow`).
- `virtio-media/device/src/devices/video_decoder.rs:813`: `session.sequence_cpt += 1` panics on `u32::MAX` wrap in debug builds; use `wrapping_add(1)`.
- `vhost-device/vhost-device-media/src/vhu_media.rs:318,331`: use `checked_sub(NUM_QUEUES + 1)` on `device_event` and `checked_add` in `get_config`.
- `qubes-video-host/crates/qvh-va/src/system.rs:219`: filter out empty `CREDENTIALS_DIRECTORY=""` so `dir.join(credential)` cannot resolve relative to cwd.
- `qubes-video-va-intel-1.0-1.fc41.x86_64.rpm` still ships unused `i965_drv_video.so` (already noted in `HANDOFF.md` section 6).
- `logs/r11/final-privacy.log` scanned `qubes-virtgpu-manager-1.0-6` before `1.0-7` was built (`privacy-context.log` and our independent scan confirmed `1.0-7` is clean).
- Inherited r10 commits in `server-vhost` (`511777e`) and `vm-memory` (`b2d7f21`) carry author `sisyphus-dev-ai`; all r11 commits across all other repos cleanly use `faycalbaklouti <133955468+faycalbaklouti@users.noreply.github.com>` with no trailers.

---

## Audit Verification Matrix

### Area 1: Intel `i915`/`xe` Hang Check and Fail-Closed Gate 4

- Systemd credentials (`units/qubes-video-host@.service:49-52`, `system.rs:102-111`, `gates.rs:262-275`, `dispatcher/qubes-video-host.c:53-55,142-165`): PASS. `LoadCredential=` with `SetCredential=...:absent` fallback delivers root-only `0400` parameters under `DynamicUser=yes` and `TemporaryFileSystem=/run` (verified in `final-credentials.log`: `absent absent` and `3 Y`). Dispatcher preserves `CREDENTIALS_DIRECTORY`. Gate 4 fails closed on missing, unreadable, `"absent"`, non-numeric, `reset < 2`, or `enable_hangcheck != "Y"`.
- `i915` heartbeat math (`gates.rs:247-295`): PASS for `i915` defaults (`4 * (2500 + 1030) + 640 = 14.76 s`, and `5 * beat` when `preempt_timeout_ms == 0`, verified against Linux v6.12 `intel_engine_heartbeat.c`).
- Timeout ceiling and engine/`xe` coverage: FAIL (`R1-04` MEDIUM — global 20 s ceiling weakens AMD and `xe` DoS bounds; `vecs*` omitted; `xe` `preempt_timeout_us` and `wedged_mode` unchecked).

### Area 2: Stage-2 Seccomp Allowlist and Gate 3 Binding

- Gate 3 to Stage 2 binding (`dispatcher/qubes-video-host.c`, `main.rs:36,57,62,169-194`, `gates.rs:339-345`, `service.rs:129-132`, `seccomp.rs:167-249`): PASS. `never.list` + `badarch` + `clone(!CLONE_THREAD)` installs at entry of `main()`; `DRM_IOCTL_VERSION` and sysfs `device/driver` match before VA display load; stage 2 installs with `SECCOMP_FILTER_FLAG_TSYNC` (or `_exit(1)`) strictly before `daemon.serve(&mut listener)` accepts any frontend connection; `seccomp`, `open`, and `openat` are blocked/EACCES under stage 2; zero ioctl type-byte collisions between `'G'`, `'b'`, `'>'`, and `'d'`.
- `stage2-i915.list` (13 ioctls): PASS. Verified all 13 ioctl numbers against `/usr/include/drm/i915_drm.h` (`GEM_CLOSE`, `PRIME_HANDLE_TO_FD`, `I915_GEM_CREATE`, `I915_GEM_MMAP_OFFSET`, `I915_GEM_SET_TILING`, `I915_GEM_SET_DOMAIN`, `I915_GEM_BUSY`, `I915_GEM_WAIT`, `I915_GEM_MADVISE`, `I915_GEM_CONTEXT_CREATE`, `I915_GEM_CONTEXT_DESTROY`, `I915_GEM_EXECBUFFER2_WR`, `I915_GET_RESET_STATS`). Excludes `USERPTR`, `REG_READ`, `PRIME_FD_TO_HANDLE`, `GEM_FLINK`, `GEM_OPEN`, `CONTEXT_CREATE_EXT`, `CONTEXT_SETPARAM`, `VM_CREATE`, `PERF_OPEN`, KMS. Note: `EXECBUFFER2_WR` inherently permits a compromised worker to target `rcs0`/`bcs0`/`vecs0` within its own PPGTT (see `R1-04`).
- `stage2-xe.list` (31 ioctls): FAIL (`R1-05` MEDIUM).

### Area 3: Full Audit of `virtio-media` State Machine and `vhost-device-media`

- Bounds and panic audit: Verified zero non-test `.unwrap()`/`.expect()`/`assert!` panics in `virtio-media/device/src/{lib,ioctl,mmap,protocol,io,devices/video_decoder,devices/video_decoder/state}.rs`; `QBUF` enforces `index < len`, rejects already-`QUEUED` buffers, restricts to 1 plane, and bounds `pending_*_buffers` to `<= 32`; SG lists bounded to 8,192 entries with zero-length and overflow rejection; ext controls bounded to `V4L2_CID_MAX_CTRLS` (1024); `EventQueue` bounded to `MAX_PENDING_EVENTS = 64` per session; `qvh-backend` caps sessions at `MAX_SESSIONS = 4` and synchronizes queue release atomically via `CopyGate` + `SessionShared::events` mutex.
- Defects found: `R1-01` (HIGH — uninitialized dom0 memory disclosure + Rust UB in `SessionEvent::as_bytes`, `DequeueBufferEvent::as_bytes`, `LeWrapper::IntoBytes`), `R1-07` (LOW — `reqbufs` early `?` rollback), `R1-08` (LOW — unbounded `mpsc::channel` + `release_stream` stale `formats.pending`), `R1-09` (LOW — uncapped `EVENT_IDX` loop + unchecked `GuestMemoryMapping` fold).

### Area 4: `fence_missing` on `iHD` and Fence Path Audit

- Root cause established (`R1-03` MEDIUM — `i915` execlists `process_csb()` coalescing + pre-CSB window + `examples/hardware.rs:1213` 60 s wait).
- Additional fence security defect found (`R1-02` HIGH — `kernel.rs:67-69` `export_delay` ignores `va.decode()` duration).

### Area 5: Clean AMD Rebuild, Privacy Scan, `verified-drivers`, and Round 1/2 Closures

- AMD rebuild: PASS. `qubes-video-host.spec` builds both `qubes-video-host-amd` (`--features xen`, Build ID `9f92c5e00010070bbfb9b9314a7b1d0ebdae5c88`) and `qubes-video-host-intel` (`--features xen,intel`, Build ID `329f2f72090e2e248313779b468f8b13569eec7d`) from the same r11 sources; `qubes-video-va-radeonsi-25.0.7-2` preserves pinned Build ID `fc48751b4bf61721c3dd04c2ef2c3453748ed03b` (`QUBES_VIDEO_VA_RADEONSI_25_0_7_1`); `iHD_drv_video.so` matches `b5035e483f18a1b05397513e9629fa55b2b5313d` (`QUBES_VIDEO_VA_INTEL_IHD_24_4_4`); 0 scriptlets and 0 triggers across all 7 RPMs; `_build_id_links none` on host and va-radeonsi packages. Bare-metal AMD C4(b) rerun remains required before release.
- Privacy scan: PASS. Independent scan across all 5 binary RPMs and both SRPMs (including unpacked source and vendor tarballs) found 0 leaked lab aliases, private IPs, workstation paths, AWS instance IDs, or keys. `BUILDHOST` is `reproducible` on all dom0 RPMs (`rpmbuild` on guest RPM).
- `verified-drivers` gating: PASS for current `amdgpu`-only state (Intel disabled by default in GUI and `setup_example_qubes`; CLI `enable --video` warns cleanly); FAIL for planned `i915` enablement without generation/PCI scoping (`R1-06` MEDIUM).
- Round 1/2 closure audit:
  - F-01, F-02, F-05: closed in r10.2.
  - F-03: partially closed (i915 formula verified; global 20 s ceiling and missing `vecs`/`xe` checks reopened as `R1-04`).
  - F-04: closed (credentials + fail-closed Gate 4 verified).
  - F-06: closed (`exec::drain()` removed, per-driver `FenceErrors` active).
  - F-07: partially closed (`stage2-i915.list` verified clean; `stage2-xe.list` reopened as `R1-05`).
  - F-08: closed (dispatcher checks verified; minor `< 192` NIT in `R1-10`).
  - F-09: closed (unified AMD build, `_build_id_links none`, comment scrubbed, 0 leaks).
  - F-10: closed (`video-guest-env.sh` `:=` defaults and single-insert ranks verified).
  - F-11: closed (`cros-codecs` `num_y_points <= 14`, `num_cb_points <= 10`, `num_cr_points <= 10`, spatial-only `highest_operating_point()`, `TryFrom<&FrameHeaderObu> for libva::AV1FilmGrain`, `qvh-validate` updated).
  - F-12: closed (`cros-libva` `vaTerminate` on failed `vaInitialize`, `segment_flags()` iterator).
  - R2-01: closed (`tests/intel-refusal/run.sh` hardened with `set -euo pipefail`, workdir marker, abstract socket).
  - i965 removal: closed (`INTEL_TABLE` and dispatcher require `iHD` only).

## Upstream Kernel References Consulted

- Linux v6.12 `i915` `fdinfo` client runtime accounting: `https://raw.githubusercontent.com/torvalds/linux/v6.12/drivers/gpu/drm/i915/i915_drm_client.c`
- Linux v6.12 `i915` `intel_context_get_total_runtime_ns()`: `https://raw.githubusercontent.com/torvalds/linux/v6.12/drivers/gpu/drm/i915/gt/intel_context.c`
- Linux v6.12 `i915` `lrc_runtime_start()` / `lrc_runtime_stop()`: `https://raw.githubusercontent.com/torvalds/linux/v6.12/drivers/gpu/drm/i915/gt/intel_lrc.h`
- Linux `i915` `process_csb()` runtime-tracking commits: `https://lists.freedesktop.org/archives/intel-gfx/2022-March/294466.html` and `https://lists.freedesktop.org/archives/dri-devel/2023-March/396501.html`
- Linux v6.12 `i915` heartbeat reset logic: `https://raw.githubusercontent.com/torvalds/linux/v6.12/drivers/gpu/drm/i915/gt/intel_engine_heartbeat.c`
- Linux v6.12 `xe` GuC timeout / LR mode / wedged mode logic: `https://raw.githubusercontent.com/torvalds/linux/v6.12/drivers/gpu/drm/xe/xe_guc_submit.c`
