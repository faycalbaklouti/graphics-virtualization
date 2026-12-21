# Independent Adversarial Security & Memory-Safety Review (Round 2): Track 1 (`drm_native`) & Track 8a v2

Reviewer: Independent cross-family security reviewer (`gemini-neon`, strictly read-only)
Date: 2026-12-18
Target directory: `/srv/qubes-lab/runs/r11/track1-rust-drm-native/`
Baseline compared: `git diff r11/drm-native-r1 r11/drm-native`

## Verdict

- **Overall Verdict: `PASS-WITH-FINDINGS` (cleared for bare-metal acceptance on AMD, Intel Gen9.5, and NVIDIA T4)**
- **Track 1 (`#8974` / `#8983` pure-Rust `drm_native`, `qubes-virtgpu-host` `r11pre2` RPM, guest Mesa patches): `PASS-WITH-FINDINGS`** (0 BLOCKER, 0 HIGH, 0 MEDIUM, 2 LOW follow-up / non-change items, 2 NITs)
- **Track 8a v2 (`track8a/rutabaga-fix-double-cross-domain-init.patch`): `ACCEPT`** (0 findings; both internal-socket and channel-0 regression tests added with RAII temp-dir cleanup)

Every BLOCKER, HIGH, MEDIUM, LOW, and NIT finding from both Round 1 reviews (`REVIEW-gemini-r1.md` `F-01`..`F-19` and `REVIEW-gpt-r1.md` `HIGH 1-2`, `MEDIUM 3-8`, `LOW 9-12`, `X1`) is resolved in the committed Round 2 code and backed by deterministic regression tests and 73/73 killed mutants (including a real ThreadSanitizer kill on `SharedMemory`). Neither documented non-change (`GPT LOW X2` upstream `unwrap()` and uncapped `i915` `VM_CREATE`/`GETPARAM(VM)`) blocks bare-metal acceptance.

---

## Audited Round 2 Artifacts (Independently Verified Digests)

| Artifact | Verified Reference / SHA-256 |
|---|---|
| `src/rutabaga_gfx` (`r11/drm-native`) | `6ee4ee31ed427d13c01c499c421524afb6d86262` (engine), `6525eacd21fe83161e8eddfdbd038faefc7ae5bf` (tests) |
| `src/qubes-virtgpu-host` (`r11/drm-native`) | `dcd180d053dbb6856c8b150a4651af777740ad76` (drm_native), `5bdc56b2e8d7b0eb7398ad1fa46512234f777e60` (GPU test controls) |
| `qubes-virtgpu-dom0-0^20261218.1642-1.r11pre2.virtgpulab1.fc41.x86_64.rpm` | `775eefbfcda1b755576ecc4892bc9b6c9c859117b16676d39b36935c0448448d` |
| `qubes-virtgpu-dom0-debuginfo-...r11pre2...rpm` | `8ec8314c8e454fafd7d0af78a399e8a641410e03db408f1dbf1910b834ae9fb5` |
| `qubes-virtgpu-dom0-debugsource-...r11pre2...rpm` | `5e2c5ffb01a6a52021bcf0e0f9a6d26d2c04d3d5ea76bab9b5d8094ea14678c2` |
| `qubes-virtgpu-dom0-...r11pre2...src.rpm` | `2fc81d795c1917579703daa6cf813de8f1e21c5b4eab15f70265c5fab5e499a2` |
| `/usr/bin/qubes-virtgpu-host` (extracted from `r11pre2` RPM) | `d6a0899c49d511b203ecfd54bc4a88ff4517803ddb7d96b5a2c69c4f16bd3b8a` (3,125,928 bytes) |
| `patches/rutabaga_gfx/0001-drm_native-add-...patch` | `7322478125864a716120526aec79b81b1d8c87c14c3aa69e0d24ea9b929ab993` |
| `patches/rutabaga_gfx/0002-drm_native-test-...patch` | `e67e5daf089bd7e7198761572de6e304676eb6547330ba78beee69f36c54292d` |
| `patches/qubes-virtgpu-host/0001-Run-native-...patch` | `f434dc2408069d601ae246c991dbdd34714715ccf3832f560e36a86248a568d3` |
| `patches/qubes-virtgpu-host/0002-Check-the-GPU-...patch` | `2cafb70adc31d1b4a1f0a19ca9b29c20a4f05ed36380dafd2b96549dd9c5a4ed` |
| `track8a/rutabaga-fix-double-cross-domain-init.patch` (v2 series) | `b95d37b1d70903f26f244ce4fcfc428acc57fa16666ec1e3331dd6e7958bd1bf` |
| `round2/mesa/patches/0001-amd-virtio-...patch` | `74773a917fd86d846354f4183fa605735077b38545e676ff3f4fab519f64dd13` |
| `round2/mesa/patches/0002-intel-virtio-...patch` | `3a63d6cf7ce62dc8374d62bee2d858e6ba345fd560375a2d11ad82227edcfdb8` |

`debugsource` inside the `r11pre2` RPM was extracted and diffed against `src/rutabaga_gfx/src/drm_native` (excluding `tests/`) and `src/qubes-virtgpu-host/vhost-device-gpu/src`: **exact byte-for-byte match**.

---

## 1. Closure Verification: Gemini Round 1 (`F-01`..`F-19`)

| ID | Round 1 Severity | Status | Verified Implementation & Regression Evidence |
|---|---|---|---|
| F-01 | BLOCKER | CLOSED | `i915.rs:905-942` checks `I915_USER_EXTENSION_NAME == I915_CONTEXT_CREATE_EXT_SETPARAM`, bytes `12..36` (`flags`, `rsvd[4]`, `param.ctx_id`) all zero, `SSEU` exact size 32, `ENGINES` size >= 8, scalar params size 0. `sys.rs:726-763` enforces the exact same invariants directly inside the `unsafe` boundary before `raw_ioctl`. Verified by `i915::context_extensions_are_plain_setparams`, `sys::context_extensions_are_checked_before_the_kernel_reads_them`, and 7/7 `c1-*` mutants killed. |
| F-02 | BLOCKER | CLOSED | `amdgpu.rs:213-219, 1192-1256` validates all chunks up front, enforces `ib.ip_instance == 0` and `ib.ring < ctx_entities(ib.ip_type)` (GFX: 1, DMA: 2, matching Linux `amdgpu_ctx_num_entities`), reserves new entities together via `Limits::reserve_entities()` (`limits.rs:244-287`) with bounded `wait_ns = core.guest_wait_ns(u64::MAX)` (<= 1 s), and only waits when dying GPU contexts (`entities_dying`/`release_dying_entities`) or closing/releasing native contexts can actually free enough slots. Pre-ioctl failures (`timeline.reserve`, `SyncobjSignal::new`) roll back entity reservations; entities commit immediately before `self.file.cs()` because the kernel may allocate entities once entered. Verified by 6 tests and 6/6 `c2-*` mutants killed. |
| F-03 | HIGH | CLOSED | `kernel.rs:15-26`, `sys.rs:158-161, 265-276`, `context.rs:38-44`: `prime_handle_to_fd` takes `Access::{ReadOnly, ReadWrite}` (`DRM_CLOEXEC` vs `DRM_CLOEXEC | DRM_RDWR`). `export_dmabuf()` and `attach()` request `Access::ReadOnly`; `create_blob()` requests `Access::ReadOnly` unless `BLOB_FLAG_USE_MAPPABLE` is set (required for VMM guest mapping). Because Linux `drm_gem_prime_handle_to_fd` reuses the first export's file, `DmabufMeta.read_only` (`rutabaga_utils.rs:696`) reports the kernel's true `fcntl(F_GETFL)` mode (`sys::read_only()`). Verified by 3 vendor tests and 6/6 `c3-*` mutants killed. |
| F-04 | HIGH | CLOSED | `mod.rs:149-160, 504-514, 629-688, 753-803`: `Record` stores `blob_flags` and authoritative creator `map_info`. `export_dmabuf()` requires `record.blob_flags & (USE_SHAREABLE | USE_CROSS_DEVICE) != 0` (else `ComponentError(-EPERM)`) and uses the creator's `record.map_info` even when falling back to an importing context. `attach()` enforces sharing flags (`USE_SHAREABLE | USE_CROSS_DEVICE`, plus `amdgpu` successful `SET_METADATA`, or nouveau domain shareability) before importing. Verified by 5 tests and 5/5 `c4-*` mutants killed. |
| F-05 | HIGH | CLOSED | `nouveau.rs:648-664, 749-870, 1196-1215`: split into work items (`Reap`, holding `file`) and file-less completion records (`Reaped`). `Reaper::run()` drops `file` on `nouveau-reaper` before pushing `Reaped::Freed` or `Reaped::Closed`. `Reaper::close_file()` drops queued `Reap::Free` entries for the closing key while `close.file` still holds a live `Arc` (so `retain` never drops the last ref on `drm-closer`), then hands the final `Arc` to `Reaper::run()`. Verified by `nouveau::the_file_of_a_destroyed_context_closes_on_the_reaper` and `queued_frees_go_with_the_close_of_their_file` (asserting drop thread identity) and 2/2 `c5-*` mutants killed. |
| F-06 | MEDIUM | CLOSED | `context.rs:28, 197-199`: `CONTEXT_MAX_PENDING_BLOBS = 256` enforced via `core.blobs_full()` before kernel allocation in `amdgpu.rs:803`, `i915.rs:754, 783`, and `nouveau.rs:1441`. Verified by 3 tests and 4/4 `c7-*` mutants killed. |
| F-07 | MEDIUM | CLOSED | `i915.rs:145-151, 1091-1098` allowlists only Mesa's `EXEC_FLAGS_ALLOWED` (excluding `FENCE_IN`, `FENCE_OUT`, `FENCE_ARRAY`, `FENCE_SUBMIT`, `USE_EXTENSIONS`); `sys.rs:821-829` independently rejects `FENCE_IN | FENCE_ARRAY | FENCE_SUBMIT | USE_EXTENSIONS` before `raw_ioctl`. Verified by 2 tests and 2/2 `c8-*` mutants killed. |
| F-08 | MEDIUM | CLOSED | `i915.rs:562-576, 938`: priority compared signed (`value as i64 > I915_CONTEXT_DEFAULT_PRIORITY`) and checked only on `ContextSetparam` (not `ContextGetparam`), with `param.size == 0` enforced on `ContextSetparam`. Verified by 2 tests and 4/4 `c9-*` mutants killed. |
| F-09 | MEDIUM | CLOSED | `nouveau.rs:2128-2142`: `BLOB_FLAG_USE_CROSS_DEVICE` accepted alongside `BLOB_FLAG_USE_SHAREABLE`, requiring `bo.shareable` and exporting via `blob_access(flags)`. Verified by `nouveau::a_cross_device_buffer_is_shared_as_the_guest_asked` and `c10-nouveau-no-cross-device` killed. |
| F-10 | MEDIUM | CLOSED | `sys.rs:1068-1101`, `context.rs:321-324`: `SharedMemory::write()` and `read()` now use `AtomicU8::from_ptr` with `Ordering::Relaxed` (zero `write_volatile`/`read_volatile` left); `Core::dispatch()` writes response body (`at + 4`), then length word (`store_u32(at, len)`), then `SeqCst` `swap_u32(0, hdr.seqno)`. Verified clean under ThreadSanitizer (`r2-tsan-final.log`) and Round 1 mutant `c11-shmem-plain-stores` killed by TSan (exit 66, data race in `write_volatile`). |
| F-11 | LOW | CLOSED | `amdgpu.rs:1543-1550`: verifies `object.size == size`, releasing `object.handle` on mismatch. Verified by `amdgpu::a_blob_has_the_size_of_its_object` and `c18-amdgpu-blob-any-size` killed. |
| F-12 | LOW | CLOSED | `amdgpu.rs:1332-1343`: allows only `AMDGPU_CTX_OP_GET_STABLE_PSTATE` (`5`), returns `-EPERM` on `SET_STABLE_PSTATE` (`6`), and `-EINVAL` on all other ops. Verified by test and `c19-amdgpu-set-pstate` killed. |
| F-13 | LOW | CLOSED | `i915.rs:711-740`: rejects second `DRM_I915_QUERY_ENGINE_INFO` answer larger than `data.len()` and slices via `data.get(..len)`. Verified by `i915::an_engine_list_that_grew_is_an_error` and `c20-engine-list-grows` killed. |
| F-14 | LOW | CLOSED | `i915.rs:500-509, 578-587`: rejects `CONTEXT_DESTROY` and `GET_RESET_STATS` on `ctx_id == 0` with `ENOENT`, and `ContextSetparam` of `RECOVERABLE | GTT_SIZE | VM` on `ctx_id == 0` with `EINVAL`, while keeping Mesa's read probes (`GETPARAM` and `SETPARAM(PRIORITY <= 0)`) working. Verified by test and `c21-context-zero-setparam` killed. |
| F-15 | LOW | CLOSED | `uapi.rs:188` removes `Plain` from `SyncFileInfo` (`sys.rs:119-133` calls `raw_ioctl` directly); `sys.rs:623-624` requires `length == 0` when `data.is_none()`; `sys.rs:528-534` (`link_chain`) links extension chains in reverse (`rev()`) after final writes; `sys.rs:665-692` and `i915.rs:815-822` enforce zero flags/rsvd on object extensions. Verified by 3 tests and 4/4 `c22-*` mutants killed. |
| F-16 | LOW | CLOSED | `fence.rs:237-305`: `wake()` tolerates `EAGAIN`; `poll()` retries `EINTR` immediately and other errors with exponential backoff (`1 ms..100 ms`), never stranding pending jobs. Verified by `amdgpu::the_fence_watcher_retries_a_failed_poll` and `c14-watcher-gives-up` killed. |
| F-17 | LOW | CLOSED | `i915.rs:316, 334-352, 759, 845, 1367, 1398`: adds per-file `handles: BTreeMap<u32, u32>` with balanced `hold()`/`release()` across all create, attach, error, detach, and drop paths. Verified by `i915::a_gem_handle_closes_with_the_last_object_that_holds_it` and `c23-i915-handle-not-counted` killed. |
| F-18 | NIT | CLOSED | `amdgpu.rs:791` (`u32::try_from(r.blob_id)`), `amdgpu.rs:916` (`has_metadata` only on `ret == 0`), `amdgpu.rs:1144` (`fence.is_some()` duplicate fence rejected), `nouveau.rs:480` (`u32::try_from(push_max)`), `nouveau.rs:1465` (kernel-rounded `args.info.size` quota check), `nouveau.rs:2357` (`if close.is_some() { begin_close() }`), and `HANDOFF.md` nouveau sysmem limit wording aligned with `ram_mb / 2`. All 5 `c24-*` mutants killed. |
| F-19 | NIT | CLOSED | Track 8a v2 adds `initialize_without_a_channel_only_once` (bounded 30 s wait) and `TempDir` RAII cleanup (`0o700`). |

---

## 2. Closure Verification: GPT Round 1 (`HIGH 1-2`, `MEDIUM 3-8`, `LOW 9-12`, `X1`)

| ID | Status | Verified Implementation & Regression Evidence |
|---|---|---|
| HIGH 1 | CLOSED | Same as F-02, plus `amdgpu::entities_count_from_the_ioctl_on` and `c2-amdgpu-no-rollback` / `c2-limits-wait-unbounded` killed. |
| HIGH 2 | CLOSED | Same as F-05, plus `c5-close-leaves-frees-queued` killed. |
| MEDIUM 3 | CLOSED | `nouveau.rs:715-748, 808-811, 1396-1402`: `Qube::drop()` calls `reaper.qube_gone()`, and `Reaper::run()` exits cleanly once `queue.is_empty() && state.qube_gone && state.closing == 0` without joining under any lock; `drop(reaper)` drops the final `Arc<Reaper>` (detaching `JoinHandle` cleanly). Verified by `nouveau::the_reaper_ends_with_its_qube`, `the_reaper_ends_after_the_close_that_it_owes`, and 2/2 `c6-*` mutants killed. |
| MEDIUM 4 | CLOSED | `rutabaga_core.rs:351-353, 1122-1129`, `mod.rs:542-553, 726-739`, `i915.rs:319, 1194-1208, 1454-1464`: `Rutabaga::map_info()` queries `DrmNative::resource_map_info()`, which reads creator `Record.map_info` (updated from `GEM_SET_MMAP_MODE` via `take_map_changes()` only for `record.ctx_id == self.ctx_id`) and freezes `object.mmap_configured = true` so subsequent mode changes are rejected. Confirmed `qubes-virtgpu-host` `renderer.rs` calls `rutabaga.map_info()` only in `resource_map_blob()` (not `resource_create_blob()`). Guest Mesa patch `0002` switches `i915_virtio_gem_mmap_offset()` `vdrm_send_req(..., true)` (verified valid in Mesa 26.2.8: `Core::dispatch()` updates `shmem.seqno` for no-response commands). Verified by 2 tests and 2/2 `c12-*` mutants killed. |
| MEDIUM 5 | CLOSED | `kernel.rs:31`, `sys.rs:278-280`, `mod.rs:669-679`: `dmabuf_sync_file()` returns `None` ONLY on `ENOTTY`; every other error propagates as `Err(component_error(e))` and drops `dmabuf: OwnedFd` cleanly (no fd leak). Verified by `amdgpu::an_export_carries_its_fences_or_fails` and 2/2 `c13-*` mutants killed. |
| MEDIUM 6 | CLOSED | Same as F-16 (`fence.rs:237-305`, `c14-watcher-gives-up` killed). |
| MEDIUM 7 | CLOSED | Guest Mesa patch `round2/mesa/patches/0001-amd-virtio-fix-the-response-offset-of-RESERVE_VMID.patch` initializes `req->hdr = AMDGPU_CCMD(RESERVE_VMID, req_len)` before `vdrm_alloc_rsp()`, preserving `rsp_off`. Verified minimal and clean against Mesa 26.2.8 `amdgpu_virtio.c:474-485`. |
| MEDIUM 8 | CLOSED | `src/qubes-virtgpu-host` commit `5bdc56b2` (`tests/vhost_user.rs`) switches AMD GPU test controls from blocked `AMDGPU_INFO_ACCEL_WORKING` to allowed `AMDGPU_INFO_HW_IP_INFO(AMDGPU_HW_IP_GFX)`, asserts `ret == 0 && major > 0`, guards `FrontendDouble::drop` `wait()` on `kill().is_ok()`, and replaces the obsolete C virglrenderer log grep. |
| LOW 9 | CLOSED | `uapi.rs:324, 430` adds `#[repr(C, align(8))]` to `DrmAmdgpuCtx` and `DrmAmdgpuVm`; `i915.rs:139, 1222` changes `GemBusyRsp.busy` to `i32` (`busy as i32`); `wire.rs` + `layout.rs` check alignment and field signedness against C. All 3 `c17-*` mutants killed. |
| LOW 10 | CLOSED | Same as F-08. |
| LOW 11 | CLOSED | Same as F-18 (`amdgpu.rs:791`, `c24-amdgpu-wide-blob-id` killed). |
| LOW 12 | CLOSED | `tests/fuzz.rs` now tracks `engine_maps: BTreeSet<u32>` per GEM context on Intel and uses an independent low-byte + `VIDEO_CLASSES` oracle on nouveau; `layout.rs` checks 15 C-serialized records; `logs/mutants-r2.py` fails on missing/ambiguous edits, build errors, timeouts, or survivors (73/73 killed). |
| LOW X1 | CLOSED | Track 8a v2 (`341b576e`) uses RAII `TempDir` (`0o700`, `remove_dir_all` on drop) and adds bounded `initialize_without_a_channel_only_once`. |

---

## 3. Evaluation of Documented Non-Changes (Bare-Metal Acceptance Decision)

### NC-01 [LOW — Does NOT block bare-metal acceptance] GPT LOW X2: pre-existing `worker_result.unwrap()` in upstream `cross_domain/context.rs:213`

- **Location:** `track8a/rutabaga/src/cross_domain/context.rs:201-216`
- **Assessment:** This `.unwrap()` on `thread::Builder::spawn()` is pre-existing upstream code in `cross_domain`. The shipped `r11pre2` `qubes-virtgpu-host` binary does not enable or compile the `cross_domain` feature at all, so this code is absent from the bare-metal binary. For upstream `magma-gpu/rutabaga_gfx`, keeping Track 8a tightly scoped to the double-`INIT` bug (rather than bundling an unrelated spawn-error refactor) is clean upstream practice.
- **Decision:** **Does NOT block bare-metal acceptance** or Track 8a submission. Handle as a separate upstream follow-up PR if desired.

### NC-02 [LOW for bare-metal acceptance / Pre-GA Intel hardening follow-up — Does NOT block bare-metal acceptance] Uncapped `i915` `DRM_IOCTL_I915_GEM_VM_CREATE` and `ContextGetparam(VM)` per DRM file

- **Location:** `src/rutabaga_gfx/src/drm_native/i915.rs:578-599`, `src/rutabaga_gfx/src/drm_native/sys.rs:580-582`
- **Assessment:** `i915.rs` checks `extensions == 0` and `flags == 0` on `VM_CREATE`/`VM_DESTROY` and passes them through without a per-file VM count cap. In Linux `i915`, each `VM_CREATE` allocates an `i915_ppgtt` (top-level page directory + `vm_xa` entry), and each `ContextGetparam(I915_CONTEXT_PARAM_VM)` also allocates a new `vm_xa` ID reference (`get_ppgtt()`). Because `qubes-virtgpu-host@.service` sets no `MemoryMax=`, a malicious Intel guest can spam `VM_CREATE` or `GETPARAM(VM)` in `SUBMIT_3D` batches to grow dom0 kernel slab/page allocations until the context closes (dom0 kmem DoS).
- **Decision:** **Does NOT block bare-metal acceptance.** This behavior is pre-existing parity with r10-rc5 (`i915_ccmd.c:480-494`), affects neither memory safety nor `#8984` media-engine isolation, and does not affect AMD or NVIDIA. Track 1 can proceed directly to bare-metal testing on AMD, Intel Gen9.5, and NVIDIA T4. **Follow-up before general r11 release on Intel:** track created/queried VM IDs in a per-context `BTreeSet<u32>` (cap e.g. 64, returning `ENOSPC` on `VM_CREATE` / `GETPARAM(VM)` at cap and removing on `VM_DESTROY`).

---

## 4. Minor Observations (NITs, Non-Blocking)

1. **N-01 [NIT] `nouveau.rs:1465`:** When `args.info.size != r.size` (kernel alignment rounding) and `!self.qube.quota_left(args.info.size)`, `gem_new_inner()` closes the handle and returns `ENOSPC` without first calling `self.qube.poll(true)` to retire deferred buffers. Safe and fail-closed, just slightly conservative near quota exhaustion.
2. **N-02 [NIT] `rutabaga_core.rs:1122-1129` & RPM signing:** `Rutabaga::map_info()`'s 4-line component lookup fallback has no standalone `rutabaga_core` test (though `DrmNative::resource_map_info()` and `freeze_map_mode()` are unit- and mutant-tested). The `r11pre2` RPM is unsigned (`sig=(none)`, already noted in `HANDOFF.md`) and must be signed with the lab key before non-`--nogpgcheck` dom0 deployment.

---

## 5. Independent Binary, Hardening, Privacy & Test Verification (`r11pre2`)

| Check | Independent Result |
|---|---|
| `readelf -d` & `ldd` on extracted `/usr/bin/qubes-virtgpu-host` (`d6a0899c...`) | ONLY `libgcc_s.so.1`, `libc.so.6`, `ld-linux-x86-64.so.2`. No `RPATH`/`RUNPATH`, no `libvirglrenderer`, no `libdrm`, no `/usr/lib64/qubes-virtgpu`. |
| `nm -D` & `nm -C` debuginfo (5,898 symbols; 223 `drm_native::`) | **0** matches for `libvirglrenderer`, `virglrenderer`, `virgl_renderer`, `vrend_`, `virgl_video`, `::venus::`, `::cross_domain::`, or `libdrm`. |
| `strings` on `/usr/bin/qubes-virtgpu-host` | **0** matches for `vrend_`, `virgl_video`, `virglrenderer`, `libvirglrenderer`. |
| RPM Requires / Provides / Files | 21 files; 0 `virgl`/`libdrm` Requires; 0 `virgl` Provides; 12/12 carried r10-rc5 files byte-identical (`carried.txt`). |
| Hardening preserved | `qubes-virtgpu-host@.service` keeps `DevicePolicy=closed`, `DeviceAllow=/dev/dri/qubes-virtgpu-render rw` + Xen nodes, `MemoryDenyWriteExecute=yes`, `ProtectProc=invisible`, `ProtectSystem=strict`, `NoNewPrivileges=yes`, `CapabilityBoundingSet=`, `FileDescriptorStoreMax=1`; `qubes-virtgpu-host` keeps grant-only guest memory, per-domain `gntdev`, and `forbid_new_processes()` seccomp BPF. |
| `unsafe` / panic audit (`src/drm_native/`, non-test) | `unsafe` strictly in `sys.rs` and `uapi.rs` (`SyncFileInfo` no longer `Plain`); **0** `unwrap()`, `expect()`, `panic!()`, `todo!()`, `unimplemented!()`, or `unreachable!()`. |
| Privacy scan | **0** hits for private IPs, AWS instance IDs/keys, GitHub tokens, lab host aliases, or `/home/user`/`/srv/qubes-lab` across `qubes-virtgpu-host`, `qubes-vhost-frontend`, debuginfo, debugsource, SRPM, carried files, Track 1 patches, Mesa patches, and Track 8a v2 patch. All 4 RPMs report `BUILDHOST=reproducible`, `PACKAGER=(none)`. |
| Independent `cargo test` replay (offline, read-only mount of `src/rutabaga_gfx`) | **132 passed, 0 failed, 0 ignored** (`--no-default-features --features drm_native`, 1.04 s). |
| Mutants (`logs/mutants-r2.json` + spot-checked logs) | **73/73 killed**: 72 unit-test mutants with `rc: 101` and named failing tests; 1 TSan mutant (`c11-shmem-plain-stores`) with `rc: 66` and data race trace in `write_volatile`. |
| ThreadSanitizer (`logs/r2-tsan-final.log`) | Clean pass on `sys::shared_memory_is_accessed_atomically_from_any_thread` (0.27 s). |
| Server test logs (`r2-srv-test-prod.log`, `r2-srv-test-def.log`) | Production features (`native-contexts,xen`): 33 passed, 16 ignored (GPU/frontend); default features: 114 passed, 19 ignored. |
| Track 8a v2 patch apply + logs | Both series (`b95d37b1...`) and combined (`b08cd630...`) apply cleanly (`git apply --check`) on `481477db`; `without-fix.log` fails both tests, `with-fix.log` passes both. |
| Untested scope (explicit) | No live Mesa 26.2.8 guest, physical GPU (AMD/Intel/NVIDIA), Xen, or dom0 execution yet; the two Mesa guest patches were syntax-checked only. |
