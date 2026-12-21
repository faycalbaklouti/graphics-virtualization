# Track 5 Cross-Family Security Re-Review (Gemini 4 Neon, Round 2)

Reviewed target: `/srv/qubes-lab/runs/r11/track5-video-hardening/` (`qubes-video-host` commit `51115f1`, tree `000bf9e5ce6f`; `cros-codecs` `15fb5d1`; `cros-libva` `4866108`; `virtio-media` `4f244df`, tree `2f10d12813e1`; `vhost-device` `84cc596`, tree `d728025218f0`; `server-vhost` `511777e`; `vm-memory` `b2d7f21`; `qubes-virtgpu-video-guest` `f84fcf7`; `qubes-virtgpu-manager` `d9fd797` (`1.0-8`); `host-rpm` `50f882f` (`0^20261218.1800`); `va-intel` `ef51d70` (`1.0-2`); `va-radeonsi` `c2e0f0d` (`25.0.7-2`); all 7 RPMs in `rpms/r11/`).
Reviewer: Gemini 4 Neon (strictly read-only audit; no source trees or commits modified).
Date: 2026-12-18.

## Verdict: PASS-WITH-FINDINGS (NIT only — cleared for bare-metal verification)

Finding counts: 0 BLOCKER, 0 HIGH, 0 MEDIUM, 0 LOW, 2 NIT.

All 10 Round 1 findings (`R1-01` through `R1-10`) are cleanly closed, along with the two additional defects discovered during rework (`GuestMemoryMapping::new` switching `read()` to `read_slice()`, and `qvh-va/examples/hardware.rs` `max_timeout` + `46-final-recheck.sh` exit status). No memory-safety, concurrency, seccomp, or privacy regressions were found in the Round 2 commits or rebuilt packages. Bare-metal Qubes verification on Intel hardware (Phase 3) and bare-metal AMD C4(b) regression rerun remain required before release signing or listing any Intel PCI ID in `verified-drivers`, as `HANDOFF.md` sections 6 and 7 state.

## Round 1 Closure Matrix (`R1-01` through `R1-10`)

| ID | Round 1 Severity | Status | Verified Commits and Evidence |
|---|---|---|---|
| R1-01 | HIGH | CLOSED | `virtio-media` `d21b97f`, `f2a2850`: `device/src/wire.rs` serializes every V4L2 and protocol response field-by-field at `offset_of!` into zeroed buffers (`[0; N]`), handles packed structs via value copy, switches union serialization strictly on discriminant, omits host pointers (`m.planes`, `controls`, `clips`, `bitmap`), removes `unsafe impl IntoBytes for LeWrapper<T>`, and stores pre-serialized wire bytes in `DequeueBufferEvent` and `SessionEvent`. Checked against GCC `__builtin_clear_padding` (`wire/uapi-padding.c`) and stack-poisoned tests (`r2-vm-final.log`: 55/55 passed). |
| R1-02 | HIGH | CLOSED | `qubes-video-host` `cb8ac97`, `7bea001`: `KernelFences::observe()` (`crates/qvh-va/src/kernel.rs:74`) now computes `export_delay` from `began_ns` (before `va.decode()`), closing the bypass of `Verdict::FenceLate`. Real `/dev/udmabuf` test `kernel_fences_count_the_fence_window_from_the_pictures_start` passes (`final-worker.log`: 2/2). |
| R1-03 | MEDIUM | CLOSED | `qubes-video-host` `2072867`, `dcc556d`, `fa6699a`: On `i915`, stub fences within `fence_window` are judged via `DRM_IOCTL_I915_GET_RESET_STATS` (`0xc0186472`, already in `stage2-i915.list`) across context IDs `0..64` (verified Linux v6.12 `i915_gem_context.c` uses lowest-free-ID `xa_alloc`, not cyclic allocation; fails closed if ID 63 exists or any non-`ENOENT` error occurs; preserves `Stuck`, `FenceLate`, and Gate 7 `real_fence_on_step_surface` checks). `examples/hardware.rs:1179,1220` looks up refusal rules only after `REJECT`. Verified on Intel UHD P630 (`logs/r11/intel-r2-v8/`): 10,004 untraced sessions (`sessions` 4 + `fuzzed` 10,000), 0 `fence_missing`, 0 session errors, ~11 ms/session, 3,810,917 + 3,794,204 traced syscalls with 0 refused and 0 kernel seccomp records, 7/7 V2 PASS. |
| R1-04 | MEDIUM | CLOSED | `qubes-video-host` `7bd0fad`, `42293de`: `PlatformEntry.max_timeout` restores 10 s for `amdgpu` and `xe` while keeping 20 s (`MAX_KERNEL_TIMEOUT`) for `i915` only. `intel_engines()` (`crates/qvh-va/src/system.rs:81-109`) scans all `i915` engines (`drm/card*/engine/*`) and all `xe` classes (`tile*/gt*/engines/*`), marks `vcs*` and `vecs*` as video engines, requires non-zero heartbeat on every `i915` engine and non-zero `job_timeout_ms` and `preempt_timeout_us` on every `xe` class, bounds `xe` by `job_timeout_ms + min(preempt_timeout_us, 5 s)`, and passes `xe-wedged-mode` as a systemd credential (`SetCredential=xe-wedged-mode:absent`, accepting only `"0" | "1"`, verified 2/2 in `final-credentials.log`: `absent absent absent` and `3 Y 1`). |
| R1-05 | MEDIUM | CLOSED | `qubes-video-host` `08b7141`, `48d7e62`: Removed `0xc0406400` (`DRM_IOCTL_VERSION`) and `0xc010640c` (`DRM_IOCTL_GET_CAP`) from `seccomp/stage2-xe.list` (tested killed across every driver in `seccomp/tests.rs`). Updated comments in `stage2-xe.list` and `seccomp/README.md` to state accurately that seccomp cannot inspect `DRM_XE_VM_BIND_OP_MAP_USERPTR` or `DRM_XE_VM_CREATE_FLAG_LR_MODE`, and that `xe` remains unverified until hardware-traced. |
| R1-06 | MEDIUM | CLOSED | `manager` `b0229a2`, `fab652d` (`1.0-8`) and `host-rpm` `97e02c4`, `50f882f` (`0^20261218.1800`): `/usr/share/qubes-video-host/verified-drivers` now supports per-GPU `vendor:device` PCI IDs; `_video_verified()` (`backend.py:169-172`) refuses bare or `*` entries for `i915` and `xe`, requiring exact PCI ID match. Shipped package lists `amdgpu` only, keeping Intel disabled by default. |
| R1-07 | LOW | CLOSED | `virtio-media` `b9f1dc1`, `0170000`: `VideoDecoder::reqbufs()` reads `sizeimage` before dropping `old_buffers` (0 when `count == 0`) and routes both `register_buffer()` and `VideoDecoderBuffer::new()` errors through full rollback (`unregister_buffer`, `buffers_allocated(direction, 0)`, `queue_released`, `Reqbufs(direction, false)`). |
| R1-08 | LOW | CLOSED | `qubes-video-host` `eeffe23`, `2ca611c`: Bounded VA job channel with `mpsc::sync_channel(1024)` (deadlock-free: at most `4 * 32 = 128` unreleased buffers can exist across all sessions, so any excess jobs are already released and skipped in `copy_in()`); coalesced `QBUF` refusals via `SessionShared::refused: AtomicU64` + single `Job::Refused`; cleared `self.formats.pending = None;` in `BackendSession::release_stream()`. |
| R1-09 | LOW | CLOSED | `vhost-device` `3f46835`, `c88a335`, `be7d177`, `ba4aea1`, `84cc596`: Capped `EVENT_IDX` loop at `MAX_COMMAND_PASSES = 64` with self-kick (`kick(commandq)` writing `1u64` to the kick eventfd, handling `WouldBlock`) so `epoll_wait` stays responsive to `EVENT_Q`, session `poll_fd`s, and `exit_event` without stalling `COMMAND_Q`; bounded `GuestMemoryMapping::new` with `checked_add` and `MAX_MAPPING_LEN = 256 MiB`, and replaced `read()` with `read_slice()` so out-of-bounds SG entries fail closed instead of zero-padding. |
| R1-10 | NIT | CLOSED | Render node minor bounded to `128..192` in `contract.rs` and `dispatcher/qubes-video-host.c` (`af111b3`, `f667fd7`, 14/14 dispatcher mutants killed); `sequence_cpt.wrapping_add(1)` (`7e5f039`, `4f244df`); `checked_sub(NUM_QUEUES + 1)` and `checked_add` in `vhu_media.rs` (`9aa14f3`, `4cc7d26`); `CREDENTIALS_DIRECTORY` requires `dir.is_absolute()` (`86e6995`, `13e0dd6`); `qubes-video-va-intel-1.0-2` (`ef51d70`) ships `iHD` only with 0 `i965` files; `manager` 1.0-8 (`a5e4414`, `41b378f`) checks `iHD_drv_video.so` alone; `qvh-va/Cargo.toml` (`51115f1`) updated; `final-privacy.log` covers all 7 Round 2 RPMs. |

---

## Round 2 New Findings (NIT only)

### R2-N1 (NIT) — `no_job_fence()` returns `true` on an empty slice

Location: `src/worker/qubes-video-host/crates/qvh-va/src/fence.rs:97-99`

Details: `fences.iter().all(|f| f.status == 1 && f.timestamp_ns < began_ns)` evaluates to `true` when `fences` is empty. In `kernel.rs`, any `export_sync_file()` or `file_info()` error returns early with `resets: None`, and Linux `dma_buf_export_sync_file()` always returns at least one fence or the one-fence stub, so this is not reachable in normal kernel operation. Checking `!fences.is_empty() && fences.iter().all(...)` would make `no_job_fence` fail closed even if a buggy driver or mock returned an empty `Vec<FenceInfo>`.

### R2-N2 (NIT) — `qubes-video-host.manifest` column 5 label stale for `virtio-media` and `vhost-device`

Location: `usr/share/doc/qubes-video-host/qubes-video-host.manifest` inside `qubes-video-host-0^20261218.1800-1.r11.virtgpulab1.fc41.x86_64.rpm` (and SRPM)

Details: The commit SHAs (`4f244df`, `84cc596`), git tree hashes (`2f10d12813e1...`, `d728025218f0...`), and tarball SHA-256s in the manifest are all exact Round 2 values, but the human-readable `relation to r10.2` column still reads `same-git-tree-as-r10.2` for `virtio-media` and `vhost-device` even though Round 2 added 6 commits to `virtio-media` and 7 commits to `vhost-device`. Cosmetic only; update on the next host RPM rebuild.

---

## Round 2 Regression, Package, and Privacy Verification

- Concurrency and deadlock audit (`eeffe23`, `3f46835`):
  - `SessionShared::note_refused()` / `take_refused()` (`fetch_add(1, AcqRel) == 0` paired with `swap(0, AcqRel)`) loses no refusal counts and bounds refusal heap usage to O(1).
  - `mpsc::sync_channel(1024)` cannot deadlock device vs VA thread: VA thread never sends on `jobs` and never locks `VhostUserMediaThread`; at most `4 * 32 = 128` unreleased buffers exist across all sessions, so any additional `Job::Decode` items in the channel are already released and discarded in `copy_in()` without GPU work.
  - `vhost-device-media` `kick(commandq)` uses `write` (allowed in `stage2.list`), handles `WouldBlock`, and guarantees `COMMAND_Q` makes progress without starving `EVENT_Q`, session `poll_fd`s, or `exit_event`.
- Memory-safety audit (`virtio-media/device/src/wire.rs`, `protocol.rs`, `qvh-sys/src/drm.rs`):
  - `wire.rs` uses `offset_of!` with zero-initialized buffers and explicit union discriminant matching; `buffer_wire` bounds `planes <= VIDEO_MAX_PLANES (8)`; `DQBUF_EVENT_SIZE` and `SESSION_EVENT_SIZE` match `copy_from_slice` lengths exactly.
  - `I915ResetStats` matches `struct drm_i915_reset_stats` (24 bytes, `0xc0186472`).
- RPM and privacy verification (`rpms/r11/`):
  - All 7 RPM SHA-256 hashes match `HANDOFF.md` section 4 byte-for-byte (`qubes-video-host-0^20261218.1800` `b110f57e...`, `src.rpm` `d6dfbc55...`, `qubes-video-va-intel-1.0-2` `8ede3313...`, `qubes-video-va-radeonsi-25.0.7-2` `352298fb...` / `d867031c...`, `qubes-virtgpu-manager-1.0-8` `8828336e...`, `qubes-virtgpu-video-guest-1.0-2` `601cb5c5...`).
  - `qubes-video-host` RPM contains freshly built `qubes-video-host-amd` (`Build ID: 5dd7fce6...`), `qubes-video-host-intel` (`Build ID: 1f737c6b...`), `qubes-video-host` (`Build ID: bb1a08b4...`), all 3 `LoadCredential=`/`SetCredential=` pairs in `qubes-video-host@.service`, and `verified-drivers` listing `amdgpu` only.
  - `qubes-video-va-intel-1.0-2` contains 0 `i965` files; `iHD_drv_video.so` Build ID (`b5035e48...`) and `radeonsi_drv_video.so` Build ID (`fc48751b...`) match Gate 5 pins.
  - 0 scriptlets and 0 triggers across all 7 RPMs; `BUILDHOST=reproducible` on all dom0 RPMs (`rpmbuild` on guest RPM); 0 `.build-id` links on all dom0 RPMs.
  - Independent leak scan across all 5 binary RPMs and both SRPMs (including unpacked source and vendor tarballs) found 0 leaked lab aliases, private IPs, workstation paths, AWS instance IDs, or keys.
- Test suite logs verified: `final-worker.log` (10 runs, 0 failed), `final-other.log` (7 suites, 0 failed; 14/14 dispatcher mutants killed), `final-recheck.log` (`recheck steps that failed: 0`; 53 malformed + 1999 crash + 20,000 fuzzed units), `final-credentials.log` (2/2 PASS), `r2-vm-final.log` (55/55 plain and model), `r2-vdm-3.log` (115/117/136 passed), `r2-vdm-clippy.log` (0 warnings), `r2-ci-sw.log` (0 errors), `r2-percommit2.log` (58/58 commits passed, 0 failures).

## Upstream Kernel Reference Verified in Round 2

- Linux v6.12 `i915` context ID allocation (`xa_alloc` lowest-free-ID): `https://cregit.linuxsources.org/code/6.12/drivers/gpu/drm/i915/gem/i915_gem_context.c.html`
