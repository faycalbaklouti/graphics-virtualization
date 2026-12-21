# Independent Adversarial Security & Memory-Safety Review: Track 1 (`drm_native`) & Track 8a (`cross_domain` init-once)

Reviewer: Independent cross-family security reviewer (`gemini-neon`, read-only audit)
Date: 2026-12-18
Target directory: `/srv/qubes-lab/runs/r11/track1-rust-drm-native/`

## Verdict

- **Overall Verdict: `REJECT`**
- **Track 1 (`#8974` / `#8983` pure-Rust `drm_native` + `qubes-virtgpu-host` RPM): `REJECT`** (2 BLOCKER, 3 HIGH, 5 MEDIUM, 7 LOW, 2 NIT)
- **Track 8a (`track8a/rutabaga-fix-double-cross-domain-init.patch`): `ACCEPT`** (0 BLOCKER/HIGH/MEDIUM/LOW, 1 test-only NIT; sound and ready to carry independently)

The Rust rewrite of the three native contexts is structurally clean: all `unsafe` code is confined to `sys.rs` and `uapi.rs`, guest command framing uses bounds-checked slices with zero `unwrap()`/`expect()`/`panic!()` in `src/drm_native/` (non-test), the `#8984` media-engine allowlists block VCN/UVD/VCE/JPEG/VPE, VCS/VECS, and all 22 NVIDIA video classes, the `amdgpu` 16-job cap cleanly eliminates the old `amdgpu_flush()` spare-fd issue, and the built `qubes-virtgpu-host` binary completely drops `libvirglrenderer` with zero legacy symbols and zero privacy leaks.

However, Track 1 cannot ship or be accepted as-is because of two BLOCKER defects (an `i915` context-extension `base.name` validation bypass that violates `sys.rs`'s `SAFETY` invariant, and an unconditional virtqueue-thread deadlock in `amdgpu` `reserve_entity()`), three HIGH defects (`export_dmabuf()` returning `O_RDWR` instead of `O_RDONLY | O_CLOEXEC`, missing cross-device/shareable and ownership checks in `export_dmabuf()`/`attach()`, and `nouveau` `Reaper` retaining `Arc<dyn NouveauDrm>` in `state.done`/`close.frees` so `close(drm_fd)` can run synchronously on the guest thread), and five MEDIUM defects.

---

## Audited Artifacts (Verified Digests)

| Artifact | Verified Reference / SHA-256 |
|---|---|
| `src/rutabaga_gfx` (`r11/drm-native`) | `229a78ebbd1a738ebcbd9911bf932aea34f2043f` (engine), `03bd3d22d71969e2455436dc8e5c08402929547d` (tests) |
| `src/qubes-virtgpu-host` (`r11/drm-native`) | `01e8d4046079775819388c5f9b8228443c6c0752` |
| `qubes-virtgpu-dom0-0^20261218.1316-1.r11pre1.virtgpulab1.fc41.x86_64.rpm` | `5fb8db0f04817bb665cfd9ea69f8b8cdce7083b9ea53c03e6b2d4a08f5dc21d1` |
| `/usr/bin/qubes-virtgpu-host` (extracted from RPM) | `2745d134f96783cec2ef0efa7c1e95b0eb48ff53e6bd0bb3a2dab1291461be93` (3,108,872 bytes) |
| `track8a/rutabaga-fix-double-cross-domain-init.patch` | `0e6116089e957d06911eff08194e6e56d33e28ecec3200864a93be1292c745cd` |

---

## Findings

### BLOCKER

#### F-01 [BLOCKER] `i915::State::gem_context_create` never checks `i915_user_extension.name` or scalar `param.size == 0` (extension-type confusion and `unsafe` FFI contract violation)

- **Location:**
  - `src/rutabaga_gfx/src/drm_native/i915.rs:810-890`
  - `src/rutabaga_gfx/src/drm_native/sys.rs:649-687`
- **Details:**
  In `gem_context_create()`, each 56-byte extension header is copied verbatim from guest bytes (`i915.rs:817`). Unlike `gem_create_ext()` (`i915.rs:723-732`), `gem_context_create()` never checks `u32::read(&raw, I915_USER_EXTENSION_NAME) == I915_CONTEXT_CREATE_EXT_SETPARAM` (`0`), nor `base.flags == 0` (offset 12), `base.rsvd == 0` (offsets 16..32), or `param.ctx_id == 0` (offset 32).
  In `sys.rs:675-678`, the `SAFETY` justification states that every element in `chain` is a full `struct drm_i915_gem_context_create_ext_setparam`, yet `DrmFile::context_create_ext()` never verifies `raw.len()` or `base.name` before calling `unsafe { raw_ioctl(..., DRM_IOCTL_I915_GEM_CONTEXT_CREATE_EXT, ...) }`.
  Additionally, `i915.rs:826-885` allows `size > 0` for scalar params (`PRIORITY`, `PERSISTENCE`, `BANNABLE`, `RECOVERABLE`, `VM`, `PROTECTED_CONTENT`), causing `sys.rs:658-661` to overwrite `param.value` with `data.as_ptr() as u64` (a host heap address) after the scalar validation ran, and allows `size == 0` for `SSEU` (leaving guest-controlled `param.value` untouched as a raw 64-bit value, relying on the kernel to reject `size < 32`).
- **Concrete exploit/failure scenario:**
  An untrusted guest submits `I915_CCMD_GEM_CONTEXT_CREATE` with `flags = I915_CONTEXT_CREATE_FLAGS_USE_EXTENSIONS`, places a non-`SETPARAM` extension ID in `raw[8..12]` (such as `I915_CONTEXT_CREATE_EXT_CLONE = 1`, `I915_CONTEXT_CREATE_EXT_PROTECTED_CONTENT = 2`, or any future i915 extension ID), and sets `raw[40..48]` to `I915_CONTEXT_PARAM_RECOVERABLE` with `size = 0`. `i915.rs` accepts it and passes `raw` directly to the kernel, which dispatches on `base.name`. Any extension whose kernel struct is larger than 56 bytes causes the kernel to read past the 56-byte `Vec<u64>` allocation in host memory, and any extension with a user-space pointer field causes the kernel to dereference a guest-controlled host virtual address inside `qubes-virtgpu-host`.
- **Fix requirement:**
  1. In `i915.rs:817`, validate `u32::read(&raw, I915_USER_EXTENSION_NAME) == I915_CONTEXT_CREATE_EXT_SETPARAM`, `base.flags == 0`, `base.rsvd == [0; 16]`, and `param.ctx_id == 0`.
  2. Enforce `size == 0` for every scalar param (`PRIORITY`, `PERSISTENCE`, `BANNABLE`, `RECOVERABLE`, `VM`, `PROTECTED_CONTENT`), `size >= I915_CONTEXT_PARAM_SSEU_SIZE` (or exact `== 32`) with `data.is_some()` for `SSEU`, and `size >= 8` with `data.is_some()` for `ENGINES`.
  3. Defensively enforce extension length, `base.name`, and pointer-field invariants inside `sys.rs:603-687` (`gem_create_ext` and `context_create_ext`) so the `unsafe` boundary does not rely solely on caller discipline. Add unit tests rejecting forged `base.name` and scalar-with-nonzero-`size`.

#### F-02 [BLOCKER] Permanent virtqueue-thread deadlock in `amdgpu` `submit_chunks()` -> `Limits::reserve_entity()` while holding `Shared::inner`

- **Location:**
  - `src/rutabaga_gfx/src/drm_native/limits.rs:209-233`
  - `src/rutabaga_gfx/src/drm_native/amdgpu.rs:1157-1170`
  - `src/rutabaga_gfx/src/drm_native/mod.rs:638-651`
- **Details:**
  `DrmNativeContext::submit_cmd()` (`mod.rs:638`) acquires the global `Shared::inner` mutex for the entire command submission. Inside `amdgpu::State::submit_chunks()` (`amdgpu.rs:1160-1169`), for every `AMDGPU_CHUNK_ID_IB` chunk with `ib.ring < 32` not yet set in `gctx.rings[ib.ip_type]`, the loop calls `self.limits.reserve_entity(&self.counts)` and mutates `gctx.rings` and `gctx.entities` immediately, before validating remaining chunks, before checking `ib.ring` against the hardware's actual `available_rings`, and before `self.file.cs()` succeeds.
  `Limits::reserve_entity()` (`limits.rs:212-217`) unconditionally sleeps in `while !state.ending && (counts.entities() >= CONTEXT_MAX_ENTITIES || state.entities >= MAX_ENTITIES) { state = self.wait_at_cap(state); }` with no timeout and no check whether any GPU context is being reaped or any native context is closing.
- **Concrete exploit/failure scenario:**
  1. **Single-command guest DoS:** A guest allocates 1 `amdgpu` GPU context and sends a single `AMDGPU_CCMD_CS_SUBMIT` containing 9 `AMDGPU_CHUNK_ID_IB` chunks on `ip_type = AMDGPU_HW_IP_GFX` with `ib.ring = 0, 1, 2, 3, 4, 5, 6, 7, 8` (all pass `< 32`). Chunks `0..=7` consume all 8 `CONTEXT_MAX_ENTITIES` slots on that single live context; chunk `8` enters `reserve_entity()` and blocks forever.
  2. **Legitimate multi-context workload:** A guest with 3-4 live GPU contexts using GFX + 2 DMA rings (9 entities > `CONTEXT_MAX_ENTITIES = 8`), or 4 live native contexts totaling 32 entities (`MAX_ENTITIES`), likewise freezes on the next new ring.
  Because all guest commands (`CREATE_CTX(DESTROY)`, `CtxDestroy`, and all other contexts) run serially on the same control-queue thread, and no GPU context is dying or closing, `release_entities()` can never be called. `Shared::inner` stays permanently locked (blocking `export_dmabuf` too) until the worker watchdog kills `qubes-virtgpu-host` or VM shutdown calls `drm_native_drain()`.
- **Fix requirement:**
  1. Never block indefinitely in `reserve_entity()` when all counted entities belong to live contexts. Return `Errno::ENOSPC` immediately if no GPU context is dying (`reaper.dying() == 0`) and no native context is closing (`state.closing.is_empty()`). When reaping/closing work is actually in flight, wait with a bounded deadline (within `GUEST_WAIT_MAX_NS`) and return `Errno::ENOSPC`/`Errno::EAGAIN` on timeout.
  2. Validate all chunks and check `ib.ring` against the device's real `available_rings` bitmask (recorded during context init) before reserving any entities; reserve newly needed entities atomically after validation, and roll back those reservations if `self.file.cs()` fails.

---

### HIGH

#### F-03 [HIGH] `export_dmabuf()` returns writable (`DRM_RDWR`) dma-bufs instead of `O_RDONLY | O_CLOEXEC`

- **Location:**
  - `src/rutabaga_gfx/src/drm_native/sys.rs:247-255`
  - `src/rutabaga_gfx/src/drm_native/kernel.rs:15-16`
  - `src/rutabaga_gfx/src/drm_native/amdgpu.rs:1495-1500, 1581-1584`
  - `src/rutabaga_gfx/src/drm_native/i915.rs:1247-1250, 1305-1311`
  - `src/rutabaga_gfx/src/drm_native/nouveau.rs:2088-2101, 2192-2205`
- **Details:**
  `Drm::prime_handle_to_fd()` (`sys.rs:247-255`) unconditionally passes `flags: DRM_CLOEXEC | DRM_RDWR` (`O_RDWR | O_CLOEXEC`) to `DRM_IOCTL_PRIME_HANDLE_TO_FD`. All three drivers' `export_meta()` implementations call `self.export()` -> `prime_handle_to_fd()`, so `Rutabaga::export_dmabuf()` returns a read-write dma-buf descriptor instead of `O_RDONLY | O_CLOEXEC`.
- **Concrete exploit/failure scenario:**
  Track 2 (`#8973`) passes the dma-buf from `export_dmabuf()` to `qubes-guid` / the compositor for read-only scanout/presentation. Granting `O_RDWR` gives the recipient write access (`mmap(PROT_WRITE)` succeeds on the dma-buf) instead of enforcing `O_RDONLY | O_CLOEXEC`.
- **Fix requirement:**
  Add `Drm::prime_handle_to_fd_ro(&self, handle: u32) -> SysResult<OwnedFd>` passing `flags: DRM_CLOEXEC` (without `DRM_RDWR`) to `DRM_IOCTL_PRIME_HANDLE_TO_FD`, and call it from `amdgpu::export_meta()`, `i915::export_meta()`, and `nouveau::export_meta()`. Keep `DMA_BUF_SYNC_READ` for `dmabuf_export_sync_file()`. Add a test asserting `O_RDONLY` and `FD_CLOEXEC` flags on the exported descriptor.

#### F-04 [HIGH] `export_dmabuf()` and `attach()` omit cross-device/shareable flag checks and allow cross-context export bypass (plus wrong `map_info` on fallback)

- **Location:**
  - `src/rutabaga_gfx/src/rutabaga_core.rs:1176-1189`
  - `src/rutabaga_gfx/src/drm_native/mod.rs:135-141, 482-489, 575-614, 656-712`
  - `src/rutabaga_gfx/src/drm_native/amdgpu.rs:1528-1536, 1581-1603`
  - `src/rutabaga_gfx/src/drm_native/i915.rs:1272-1278, 1305-1322`
- **Details:**
  1. Neither `Rutabaga::export_dmabuf()` (`rutabaga_core.rs:1176-1189`) nor `DrmNative::export_dmabuf()` (`mod.rs:575-614`) checks `resource.blob_flags` for `RUTABAGA_BLOB_FLAG_USE_CROSS_DEVICE` (or `RUTABAGA_BLOB_FLAG_USE_SHAREABLE`). `Record` (`mod.rs:135-141`) does not store `blob_flags`, and `amdgpu::export_meta()`/`i915::export_meta()` export any GEM object regardless of flags.
  2. `DrmNative::export_dmabuf()` (`mod.rs:588-597`) accepts no owning `ctx_id` parameter and falls back to scanning every live context (`inner.contexts.keys().find(...)`) if `record.ctx_id` no longer holds the resource. When it falls back to an importing context on `amdgpu` (`amdgpu.rs:1533`) or `i915` (`i915.rs:1273`), `attach()` previously reset `enable_cache_wc = false` / `map_info = MAP_CACHE_CACHED`, so `export_dmabuf()` returns wrong `DmabufMeta.map_info`.
  3. In `DrmNativeContext::attach()` (`mod.rs:687-690`), when `resource.handle` is `None` (a private resource created with `blob_flags == 0`), `attach()` falls back to `inner.export(owner, res_id)`, allowing another context to import a non-shareable GEM resource on `amdgpu` and `i915`.
- **Concrete exploit/failure scenario:**
  A Track 2 export request for a `resource_id` that was never flagged `USE_CROSS_DEVICE` (e.g., private command buffers, shader pools, or internal driver BOs created with `blob_flags == 0`) succeeds on `amdgpu`/`i915` and exports a dma-buf of private guest GPU memory. Cross-context import via `attach()` likewise bypasses non-shareable blob boundaries on `amdgpu`/`i915`, and creator-exit fallback yields wrong cacheability metadata in `DmabufMeta`.
- **Fix requirement:**
  1. Store `blob_flags` and authoritative `map_info` in `Record` (`mod.rs:135-141`).
  2. Require `RUTABAGA_BLOB_FLAG_USE_CROSS_DEVICE` (matching the Track 2 contract; reject private/non-cross-device blobs with `InvalidResourceId` or `EINVAL`) in `Rutabaga::export_dmabuf()` and `DrmNative::export_dmabuf()`.
  3. Enforce ownership checks (accept/verify the owning context or restrict fallback strictly to contexts that legitimately attached a cross-device/shareable resource) and preserve authoritative `map_info` from `Record` rather than an importer's defaulted `MAP_CACHE_CACHED`.
  4. In `DrmNativeContext::attach()`, refuse cross-context export of resources that lack `USE_SHAREABLE | USE_CROSS_DEVICE` (except `amdgpu` `lazy_shareable` metadata if required for Mesa compat).

#### F-05 [HIGH] `nouveau` `Reaper` keeps `Arc<dyn NouveauDrm>` alive in `state.done` and `Reap::Close::frees`, running blocking `close(drm_fd)` on the guest virtqueue thread

- **Location:**
  - `src/rutabaga_gfx/src/drm_native/nouveau.rs:626-646, 711-759, 789-813, 1133-1165`
- **Details:**
  `Reap::Free` carries `file: Arc<dyn NouveauDrm>`. When `Reaper::run()` finishes a `Reap::Free` (`nouveau.rs:731-758`), it pushes that `Reap::Free` (still holding `file`) onto `state.done`. When a context is destroyed while any `Reap::Free` for that context is queued, `Reaper::close_file()` (`789-806`) moves those `Reap::Free` entries into `Reap::Close::frees`. When `Reaper::run()` processes `Reap::Close` (`712-730`), it drops `close.file` at line 721, **but `close.frees` and any finished `Reap::Free` entries in `state.done` still hold `Arc<dyn NouveauDrm>` clones**, and `Reap::Close` (with `frees`) is pushed onto `state.done`.
- **Concrete exploit/failure scenario:**
  A guest allocates two channels on a nouveau context, hangs channel 0, frees channel 1 (`CHANNEL_FREE` queues `Reap::Free`), and destroys the context. `Reaper::run()` drops `close.file`, which does **not** close the DRM fd because `close.frees` (or an earlier finished `Reap::Free` in `state.done`) holds the final `Arc<dyn NouveauDrm>`. On the next guest command on any context, `Qube::reaper_collect()` (`nouveau.rs:1133-1165`) runs on the virtqueue thread (holding `Shared::inner`) and drops the final `Arc<dyn NouveauDrm>`, invoking `close(drm_fd)` synchronously on the guest thread. On nouveau, closing an fd with hung channels blocks up to 15 seconds per channel in the kernel, stalling the virtqueue thread, tripping the `qubes-virtgpu-host` worker watchdog, and terminating the GPU server (violating `nouveau.rs:658-660` and r10-rc5's `H-F1` fix).
- **Fix requirement:**
  Separate done-notifications from live `Arc<dyn NouveauDrm>` handles (or make `Reap::Free::file` an `Option` and drop it immediately after `channel_free()`, before pushing to `state.done`). In `Reap::Close`, drop every `file` in `frees` (reducing `frees` to file-less metadata/counts) before `drop(file)` so the last `Arc<dyn NouveauDrm>` is always dropped on the `nouveau-reaper` thread. Add a unit test verifying `DrmFile` drops on the reaper thread even when `CHANNEL_FREE` and `destroy` race.

---

### MEDIUM

#### F-06 [MEDIUM] Unbounded orphan GEM buffer allocations in `amdgpu` and `i915` (`Core::blobs`) bypass `qubes-virtgpu-host` `MAX_RESOURCES`

- **Location:**
  - `src/rutabaga_gfx/src/drm_native/context.rs:79-80, 172-184`
  - `src/rutabaga_gfx/src/drm_native/amdgpu.rs:772-810`
  - `src/rutabaga_gfx/src/drm_native/i915.rs:676-782`
- **Details:**
  Unlike `nouveau` (which checks `NOUVEAU_QUBE_MAX_BUFFERS` and `sysmem_limit` in `gem_new_inner()` at `nouveau.rs:1380-1385`), `amdgpu::State::gem_new()` and `i915::State::gem_create()`/`gem_create_ext()` impose no cap on pending entries in `Core::blobs` or on total GEM objects created via `submit_cmd()`. `qubes-virtgpu-host` only caps `MAX_RESOURCES = 65536` at `resource_create_blob` (`renderer.rs:65`).
- **Concrete exploit/failure scenario:**
  A guest sends repeated `SUBMIT_3D` batches of `AMDGPU_CCMD_GEM_NEW` or `I915_CCMD_GEM_CREATE` with distinct `blob_id`s and never calls `RESOURCE_CREATE_BLOB`. Each command allocates a kernel GEM object + handle and retains it in `Core::blobs`, exhausting host RAM, GPU VRAM/GTT, and kernel GEM handle tables while bypassing `MAX_RESOURCES`.
- **Fix requirement:**
  Cap pending entries in `Core::blobs` (e.g., per-context cap in `Core` plus total live GEM objects per process in `Limits`) and return `ENOSPC`/`ENOMEM` when reached.

#### F-07 [MEDIUM] `i915` `execbuffer2` forwards unfiltered guest `r.flags`, letting `I915_EXEC_FENCE_IN`/`I915_EXEC_FENCE_SUBMIT` reference host FD 0

- **Location:**
  - `src/rutabaga_gfx/src/drm_native/i915.rs:983-990, 1035-1042`
  - `src/rutabaga_gfx/src/drm_native/sys.rs:727-749`
- **Details:**
  `i915::State::execbuffer2()` validates only `r.flags & I915_EXEC_RING_MASK` (low 6 bits) and forwards all remaining flag bits verbatim to `DRM_IOCTL_I915_GEM_EXECBUFFER2_WR` with `rsvd2 = 0`, `num_cliprects = 0`, `cliprects_ptr = 0`.
- **Concrete exploit/failure scenario:**
  If a guest sets `I915_EXEC_FENCE_IN` (`1 << 16`) or `I915_EXEC_FENCE_SUBMIT` (`1 << 20`) in `r.flags`, Linux `i915_gem_do_execbuffer` interprets `lower_32_bits(args.rsvd2) == 0` as host file descriptor 0. Under systemd today fd 0 is `/dev/null` (failing with `EINVAL`), but if fd 0 is ever closed and reused for a sync_file, the guest can inject or probe it. `I915_EXEC_FENCE_ARRAY` (`1 << 19`) and `I915_EXEC_USE_EXTENSIONS` (`1 << 21`) are also unfiltered.
- **Fix requirement:**
  Explicitly reject `I915_EXEC_FENCE_IN | I915_EXEC_FENCE_OUT | I915_EXEC_FENCE_ARRAY | I915_EXEC_FENCE_SUBMIT | I915_EXEC_USE_EXTENSIONS` (or strictly allowlist only the execbuf flags Mesa uses) in `i915::State::execbuffer2()` and defensively strip/reject fence-in/extension flags in `sys.rs:732`.

#### F-08 [MEDIUM] `i915` `I915_CONTEXT_PARAM_PRIORITY` check uses unsigned `u64` comparison and also runs on `ContextGetparam`

- **Location:**
  - `src/rutabaga_gfx/src/drm_native/i915.rs:515-525, 827-832`
- **Details:**
  Both `ioctl_simple()` (`519-520`) and `gem_context_create()` (`828`) compare `value > I915_CONTEXT_DEFAULT_PRIORITY as u64` (`value > 0u64`). In i915 UAPI, priorities are signed (`-1023..=+1023`), so every negative (lower-than-default) priority wraps to `> 0u64` and is rejected with `EPERM`. Furthermore, `ioctl_simple()` applies this check to `I915Simple::ContextGetparam` as well as `ContextSetparam`, rejecting `GETPARAM(PRIORITY)` whenever the guest's output `value` slot is non-zero.
- **Concrete exploit/failure scenario:**
  Legitimate Mesa applications requesting low context priority (`EGL_CONTEXT_PRIORITY_LOW_IMG`, `-512`) or querying `ContextGetparam(PRIORITY)` without pre-zeroing `value` fail with `EPERM`.
- **Fix requirement:**
  Compare `(value as i64) > I915_CONTEXT_DEFAULT_PRIORITY` (and reject `< -1023` or let the kernel reject it), apply the priority check only to `I915Simple::ContextSetparam` (not `ContextGetparam`), and verify `param.size == 0` in `ioctl_simple()`.

#### F-09 [MEDIUM] `nouveau::Context::create_blob()` rejects `RUTABAGA_BLOB_FLAG_USE_CROSS_DEVICE` (`0x4`), breaking Track 2 cross-device blobs on NVIDIA

- **Location:**
  - `src/rutabaga_gfx/src/drm_native/nouveau.rs:2050-2058`
  - `src/rutabaga_gfx/src/drm_native/mod.rs:495-497`
  - `src/qubes-virtgpu-host/vhost-device-gpu/src/renderer.rs:886-890`
- **Details:**
  `nouveau.rs:2050` defines `let known = BLOB_FLAG_USE_MAPPABLE | BLOB_FLAG_USE_SHAREABLE;` (`0x3`) and rejects `flags & !known != 0` with `EINVAL`. Both `mod.rs:495-497` and `qubes-virtgpu-host` `renderer.rs:886` treat `RUTABAGA_BLOB_FLAG_USE_CROSS_DEVICE` (`0x4`) as a valid sharing flag.
- **Concrete exploit/failure scenario:**
  When a guest on NVIDIA creates a blob with `VIRTGPU_BLOB_FLAG_USE_CROSS_DEVICE` for Track 2 zero-copy presentation, `nouveau::Context::create_blob()` frees the GEM object and returns `EINVAL`.
- **Fix requirement:**
  Include `BLOB_FLAG_USE_CROSS_DEVICE` in `known` in `nouveau::Context::create_blob()`, require `shareable` whenever `flags & (BLOB_FLAG_USE_SHAREABLE | BLOB_FLAG_USE_CROSS_DEVICE) != 0`, export the dma-buf, and mark `bo.exported = true`.

#### F-10 [MEDIUM] `SharedMemory` implements `Sync` with non-atomic `&self` `write_volatile()`, making concurrent access UB

- **Location:**
  - `src/rutabaga_gfx/src/drm_native/sys.rs:847-858, 901-958`
  - `src/rutabaga_gfx/src/drm_native/context.rs:290-297`
- **Details:**
  `SharedMemory` declares `unsafe impl Sync for SharedMemory {}` (`sys.rs:857`), is shared via `Arc<SharedMemory>`, and implements `write(&self, offset, bytes)` using non-atomic `ptr::write_volatile` on the same mapped region accessed through `AtomicU32::from_ptr` / `AtomicU64::from_ptr`. Today `Shared::inner` serializes host accesses, so no active race occurs, but the safe API violates Rust's `Sync` soundness contract. In addition, `context.rs:294-295` writes `rsp.bytes[0..4]` with `write_volatile` and immediately overwrites it with `AtomicU32::store(len)`.
- **Concrete exploit/failure scenario:**
  Any safe host code that shares `Arc<SharedMemory>` across two threads (such as an async error/fence handler or concurrent `export_dmabuf`/monitor thread) can trigger a data race (Rust UB) between `write_volatile` and `AtomicU32`/`write_volatile`.
- **Fix requirement:**
  Use `AtomicU8::from_ptr` relaxed atomic stores/loads inside `SharedMemory::write()` (and `read()`), and write the clipped length into `rsp.bytes[0..4]` before copying (or copy `rsp.bytes[4..len]` and write `len` once via `store_u32` before the `SeqCst` `swap_u32(0, hdr.seqno)`).

---

### LOW

#### F-11 [LOW] `amdgpu::Context::create_blob()` does not verify `size` against `object.size`

- **Location:** `src/rutabaga_gfx/src/drm_native/amdgpu.rs:1441-1492`
- **Details:** Unlike `i915.rs:1213` and `nouveau.rs:2052`, `amdgpu::Context::create_blob()` ignores the `size` argument for non-shmem blobs. For non-mappable/non-shareable blobs (`blob_flags == 0`), `qubes-virtgpu-host` skips `export_blob()` / `has_size()`, allowing `RutabagaResource.size` to mismatch `object.size` (and `export_meta()` returns `object.size`).
- **Fix requirement:** Validate `size` against `object.size` (note amdgpu kernel may page-align `bo_size`, so check `size == object.size` or store kernel-aligned size and verify consistency).

#### F-12 [LOW] `amdgpu::State::set_pstate()` allows GPU-wide `SET_STABLE_PSTATE` and truncates `QUERY_STATE`/`QUERY_STATE2` outputs

- **Location:** `src/rutabaga_gfx/src/drm_native/amdgpu.rs:1251-1287`
- **Details:** `set_pstate()` allows ops `AMDGPU_CTX_OP_QUERY_STATE..=AMDGPU_CTX_OP_SET_STABLE_PSTATE` (`3..=6`). Op `6` (`SET_STABLE_PSTATE`) lets an unprivileged guest alter GPU-wide hardware clock states (`PEAK`/`MIN_SCLK`/`MIN_MCLK`), causing cross-qube thermal/clock/performance interference (inherited from r10-rc5). Ops `3` and `4` (`QUERY_STATE`/`QUERY_STATE2`) write a 16-byte `out.state` struct, of which `SetPstateRsp` returns only the first 4 bytes (`args.out_first()`).
- **Fix requirement:** Restrict `set_pstate()` to `AMDGPU_CTX_OP_GET_STABLE_PSTATE` (5) (and reject `SET_STABLE_PSTATE` unless explicitly enabled, or document the cross-qube clock trade-off explicitly).

#### F-13 [LOW] Potential slice OOB panic in `i915::State::query_engine_info()` if second kernel query grows

- **Location:** `src/rutabaga_gfx/src/drm_native/i915.rs:179-185, 645-673`
- **Details:** `engine_info_hide_engines()` returns `length` untouched when `len > data.len()`. If the second `DRM_IOCTL_I915_QUERY` returns a length larger than the first call's `data.len()`, line 671 `&data[..length as usize]` panics.
- **Fix requirement:** Reject `again > data.len() as i32` (return `-EIO` or `-EINVAL`) before calling `engine_info_hide_engines()`, and use `.get(..)` instead of unchecked indexing.

#### F-14 [LOW] `i915::State::ioctl_simple()` permits context ioctls targeting default context `ctx_id == 0`

- **Location:** `src/rutabaga_gfx/src/drm_native/i915.rs:453-541`
- **Details:** `execbuffer2()` explicitly forbids `context_id == 0` (the persistent kernel default context), but `ioctl_simple()` does not reject `first == 0` for `ContextSetparam`/`ContextGetparam`/`GetResetStats`/`ContextDestroy`.
- **Fix requirement:** Reject `first == 0` with `ENOENT`/`EINVAL` for context-targeted simple ioctls.

#### F-15 [LOW] `unsafe`/FFI hygiene gaps in `uapi.rs` and `sys.rs`

- **Location:**
  - `src/rutabaga_gfx/src/drm_native/uapi.rs:192`
  - `src/rutabaga_gfx/src/drm_native/sys.rs:561-569, 622-628, 663-669`
- **Details:**
  1. `unsafe impl Plain for SyncFileInfo {}` (`uapi.rs:192`) violates `Plain`'s safety contract (`uapi.rs:17-18`) because `SyncFileInfo::sync_fence_info` is a kernel-dereferenced pointer when `num_fences != 0`. Sound today only because `sys.rs:119` passes `SyncFileInfo::default()`.
  2. `I915Drm::query()` (`sys.rs:568`) sets `data_ptr = 0` for `data: None` without enforcing `length == 0`, contradicting its `SAFETY` comment (`sys.rs:582`).
  3. `gem_create_ext()` (`sys.rs:622-625`) and `context_create_ext()` (`sys.rs:663-666`) take `chain[i].as_ptr()` in iteration `i` before mutating `chain[i]` via `&mut chain[i]` in iteration `i + 1` (Stacked Borrows provenance invalidation on the stored raw pointer).
- **Fix requirement:** Call `raw_ioctl` directly in `sync_file_status()` (removing `Plain` from `SyncFileInfo`); enforce `length == 0` when `data.is_none()` in `I915Drm::query()`; link `chain` in reverse (`for i in (1..chain.len()).rev()`) so each element's pointer is taken after its final mutation.

#### F-16 [LOW] `WatcherShared::run()` exits permanently on non-`EINTR` `poll()` error while jobs remain queued

- **Location:** `src/rutabaga_gfx/src/drm_native/fence.rs:258-265`
- **Details:** If `poll()` returns any error other than `EINTR`, the fence watcher thread returns and terminates while jobs remain in `TimelineState::pending`, permanently leaking `MAX_JOBS` slots and preventing `Limits::close_context()` from ever completing.
- **Fix requirement:** Handle transient `poll()` errors (`ENOMEM`/`EAGAIN`) with bounded retry rather than silently abandoning live jobs.

#### F-17 [LOW] `i915::Context::attach()` has no per-file GEM handle refcount table

- **Location:** `src/rutabaga_gfx/src/drm_native/i915.rs:1258-1286`
- **Details:** Unlike `amdgpu.rs:650` (`handles: BTreeMap<u32, u32>`), `i915.rs` calls `gem_close(object.handle)` unconditionally on `detach()` and `Drop`. Safe today only because external dma-buf import (`handle_opt`) is ignored so two `res_id`s cannot alias one GEM object in the same file, but fragile if external import is ever enabled.
- **Fix requirement:** Add the same `handles: BTreeMap<u32, u32>` refcount table (`hold()`/`release()`) used in `amdgpu.rs`.

---

### NIT

#### F-18 [NIT] Minor consistency and edge-case items in `amdgpu.rs` and `nouveau.rs`

- `src/rutabaga_gfx/src/drm_native/amdgpu.rs:775`: `gem_new()` truncates `r.blob_id as u32` without checking `r.blob_id >> 32 != 0` (unlike `create_blob()` at line 1448).
- `src/rutabaga_gfx/src/drm_native/amdgpu.rs:893-895`: `set_metadata()` sets `object.has_metadata = true` even when `gem_metadata()` returned an error.
- `src/rutabaga_gfx/src/drm_native/amdgpu.rs:1111-1125`: `AMDGPU_CHUNK_ID_FENCE` does not reject duplicate fence chunks (unlike `bo_list.is_some()` at line 1093).
- `src/rutabaga_gfx/src/drm_native/nouveau.rs:463-469`: `HANDOFF.md` states `VIRGL_NOUVEAU_SYSMEM_LIMIT_MB` clamps up to `min(1 GiB, ram/4)`, whereas `nouveau.rs:467` allows up to `ram_mb / 2` (matching `nouveau_renderer.c:175`). Align the doc/comment with the code (or clamp to 1 GiB if intended).
- `src/rutabaga_gfx/src/drm_native/nouveau.rs:480`: `push_max as u32` truncates `u64`; use `u32::try_from(push_max).unwrap_or(u32::MAX).min(NOUVEAU_EXEC_MAX_PUSH)`.
- `src/rutabaga_gfx/src/drm_native/nouveau.rs:1380-1404`: `quota_left(r.size)` checks requested `r.size` before `gem_new`, then charges kernel-aligned `args.info.size` afterward (can slightly overshoot `sysmem_limit` by alignment rounding, up to 2 MiB on the final BO).
- `src/rutabaga_gfx/src/drm_native/nouveau.rs:2267`: `qube.reaper.begin_close()` is called unconditionally even if `close` is `None`; guard with `if close.is_some()`.
- `qubes-virtgpu-dom0` RPM (`5fb8db0f...`): unsigned (`sig=(none)`, already documented in `HANDOFF.md`), and carried-over `qubes-virtgpu-host@.service` comment still refers to "the render node of the AMD GPU".

#### F-19 [NIT — Track 8a tests only] `track8a/rutabaga-fix-double-cross-domain-init.patch` test coverage and temp-socket cleanup

- **Location:** `track8a/rutabaga/src/cross_domain/context.rs:973-1093`
- **Details:**
  1. The fix itself (`context.rs:142-144`) cleanly blocks duplicate `CROSS_DOMAIN_CMD_INIT` for all three wire variants (`InitLegacy`, `InitV1`, `Init`) and both `channel_type == 0` and external/internal sockets.
  2. The committed test (`initialize_only_once`) tests `WAYLAND -> INTERNAL_SOCKET` only; the `WAYLAND -> channel_type == 0` drop-hang regression was tested only in uncommitted `scratch-drop-hang-*`. Adding a second test asserting `channel_type == 0` after `WAYLAND` (or before `INTERNAL_SOCKET`) would lock both paths in CI.
  3. The test binds `/tmp/rutabaga_cross_domain_<pid>` without a drop guard, leaving a stale socket if an assertion panics.

---

## Verification Checklist Summary

### 1. `#8984` Media-Engine Allowlists Across All 3 Vendors

- **`amdgpu` (`amdgpu.rs`):**
  - `ip_type_allowed()` (`206-208`): ONLY `AMDGPU_HW_IP_GFX (0)` and `AMDGPU_HW_IP_DMA (2)`. Compute (`1`) stays closed per r10-rc5; UVD (`3`), VCE (`4`), UVD_ENC (`5`), VCN_DEC (`6`), VCN_ENC (`7`), VCN_JPEG (`8`), VPE (`9`), and `>= 10` are all refused in `IB` chunks (`1151`), `DEPENDENCIES` chunks (`1130`), and `CS_QUERY_FENCE_STATUS` (`1296`).
  - `info_query_hidden()` (`214-247`) & `hide_engines_in_info()` (`252-273`): `HW_IP_INFO`/`HW_IP_COUNT`, `FW_VERSION` (UVD/VCE/VCN hidden, unknown FW -> `-EINVAL`), `VIDEO_CAPS` (decode/encode hidden, unknown -> `-EINVAL`), `MAX_IBS` (disallowed IPs zeroed), and `DEV_INFO` (`vce_harvest_config = AMDGPU_VCE_HARVEST_ALL`, `userq_ip_mask = 0` written into the full 440-byte kernel struct before slicing to guest `return_size`, preventing partial-read leaks). All 440 bytes of `struct drm_amdgpu_info_device` verified against baseline `amdgpu_drm.h` with no other media fields present.
  - 16-job cap (`1183-1226`, `fence.rs:64-90`): `timeline.reserve()` runs before `SyncobjSignal::new()` (creating syncobj + eventfd before `cs()`), cleanly fixing the old `amdgpu_flush()` spare-fd exhaustion bug.
  - **Failed gate:** `reserve_entity()` deadlock (F-02), unbounded `Core::blobs` (F-06), `SET_STABLE_PSTATE` (F-12).

- **`i915` (`i915.rs`):**
  - `engine_class_allowed()` (`146-151`): ONLY `I915_ENGINE_CLASS_RENDER (0)` and `I915_ENGINE_CLASS_COPY (1)`. Compute (`4`), VCS/video (`2`), VECS/video-enhance (`3`), and all unknown classes are refused.
  - `exec_ring_allowed()` (`169-175`): legacy contexts allowed only `DEFAULT (0)`, `RENDER (1)`, `BLT (3)` (no `BSD`/`VEBOX`).
  - `context_engines_allowed()` (`156-164`): requires `size >= 8`, `(size - 8) % 4 == 0`, `extensions == 0` (blocks `ext_engines` load-balance/bond/parallel chains), and checks every engine class.
  - `getparam_allowed()` (`207-229`), `getparam_hide_engines()` (`245-256`), `query_allowed()` (`231-241`), `engine_info_hide_engines()` (`179-202`): strictly allowlisted, masks `HAS_CONTEXT_ISOLATION` to allowed classes, strips disallowed engines from `QUERY_ENGINE_INFO`.
  - Contexts forced non-persistent (`359-368`), `NO_ERROR_CAPTURE` refused (`849`), deferred context reaping keeps hang capture intact (`388-421`), `CONTEXT_MAX_GPU_CONTEXTS = 16`.
  - **Failed gates:** Missing `i915_user_extension.name` validation in `gem_context_create()` (F-01, BLOCKER), unfiltered `execbuffer2` flags (F-07), unsigned `PRIORITY` comparison + `ContextGetparam` bug (F-08), unbounded `Core::blobs` (F-06).

- **`nouveau` (`nouveau.rs`):**
  - `CLASSES` (`216-244`): 23-entry positive allowlist verified class-by-class (COPY `0xc5b5..0xcab5`, 2D `0x902d`, 3D `0xc597..0xce97`, M2MF `0xa140`/`0xcd40`, COMPUTE `0xc5c0..0xcec0`, Turing through Blackwell). All 22 video/NVDEC/NVENC/NVJPG/OFA classes are excluded and cannot be created; `NOUVEAU_ENGINE_VIDEO_DECODE` (`1 << 6`) returns `-EPERM` (`1700-1703`); no raw NVIF ccmd exists.
  - Memory & VA bounds: VRAM refused (`DOMAINS_ALLOWED` requires `GART` only, `1373-1375`); untiled GART-only host-visible rule enforced (`1399-1403`); default sysmem cap `min(1 GiB, ram/4)` with `NOUVEAU_QUBE_MAX_BUFFERS = 65536`; `va_range_ok()` keeps maps/pushes strictly in `[0, 1 << 39)` with overflow-free arithmetic; 2 jobs in flight per channel (`1795`), `NOUVEAU_VM_BIND_MAX_OPS = 256`, `NOUVEAU_EXEC_MAX_PUSH = 1024`, `NOUVEAU_PUSH_LEN_MAX = 0x7f_ffff`.
  - **Failed gates:** `Reaper` retaining `Arc<dyn NouveauDrm>` in `state.done`/`close.frees` (F-05, HIGH), `create_blob()` rejecting `USE_CROSS_DEVICE` (F-09, MEDIUM).

### 2. `export_dmabuf()` Interface for Track 2 (`#8973`)

- **Failed gates:** Exports `DRM_RDWR` instead of `O_RDONLY | O_CLOEXEC` (F-03, HIGH); lacks `USE_CROSS_DEVICE`/shareable flag check and allows cross-context export fallback with misreported `map_info` (F-04, HIGH); `nouveau::create_blob()` rejects `USE_CROSS_DEVICE` (F-09, MEDIUM).
- **Verified clean:** No fd leaks on error or success paths (`OwnedFd` everywhere; metadata ioctls execute before prime export; `dmabuf_export_sync_file` uses `DMA_BUF_SYNC_READ` and `.ok()` cleanly handles older kernels); `Kind::Guest` and `Kind::Shm` resources are rejected (`mod.rs:584`).

### 3. `qubes-virtgpu-host` (`01e8d404`) & Built RPM (`5fb8db0f...`)

Independently extracted and verified from `qubes-virtgpu-dom0-0^20261218.1316-1.r11pre1.virtgpulab1.fc41.x86_64.rpm`, `-debuginfo`, `-debugsource`, and `.src.rpm`:

- **`readelf -d` / `ldd`:** ONLY `libgcc_s.so.1`, `libc.so.6`, `ld-linux-x86-64.so.2`. No `RPATH`/`RUNPATH`, no `libvirglrenderer.so.1`, no `libdrm.so.2`, no `libdrm_amdgpu.so.1`, no `/usr/lib64/qubes-virtgpu`.
- **Symbols (`nm -D` and `nm -C` debuginfo):** 0 matches in `nm -D` for `virgl|vrend|venus|cross_domain|libdrm`. In all 5,879 debuginfo symbols (213 under `drm_native::`), 0 matches for `vrend_`, `virgl_video`, `virglrenderer`, `virgl_renderer`, `libvirglrenderer`, `::venus::`, or `::cross_domain::`.
- **`strings`:** Only benign capset name-table literals (`rutabaga_core` capset array and `GpuCapset::CROSS_DOMAIN` flag name); zero `vrend_`/`virgl_video`/`libvirglrenderer`.
- **Hardening preserved:** Grant-only guest memory (`device.rs:1127-1137`), per-domain `gntdev` via launcher + systemd `FileDescriptorStoreMax=1`, `forbid_new_processes()` seccomp BPF (`lib.rs:496-578`), `DevicePolicy=closed` + `MemoryDenyWriteExecute=yes` + `ProtectProc=invisible` + `ProtectSystem=strict`, `MAX_RESOURCES`/`MAX_CONTEXTS`/`MAX_GUEST_PAGES`, watchdog, `drm_native_drain()`, and lock ordering verified safe between `device.rs` (`&VringRwLock`), `renderer.rs` (`drop(fence_state)` before `create_fence`), and `drm_native` fence retirement.
- **Zero-panic audit of `src/drm_native/` (non-test):** 0 occurrences of `unwrap()`, `expect()`, `panic!()`, `todo!()`, `unimplemented!()`, or `unreachable!()`. One kernel-growth slice indexing hazard found in `i915.rs:671` (F-13).
- **Privacy scan:** 0 matches for private IPs, AWS instance IDs/keys, GitHub tokens, workstation/lab hostnames, or `/home/user`/`/srv/qubes-lab` paths across binary, debuginfo, debugsource, SRPM, spec, carried files, and all patches. All four RPMs have `BUILDHOST=reproducible`, `PACKAGER=(none)`.

### 4. Track 8a (`track8a/rutabaga-fix-double-cross-domain-init.patch`)

- **Verdict: `ACCEPT`** (with test-only NIT F-19).
- All three `CROSS_DOMAIN_CMD_INIT` formats (`CrossDomainInitLegacy`, `CrossDomainInitV1`, `CrossDomainInit`) route through `CrossDomainContext::initialize()` (`context.rs:822, 829, 834`).
- `self.state` starts `None`, is only populated on successful initialization (`214`, `218`), and is never cleared.
- Checking `if self.state.is_some() { return Err(RutabagaError::InvalidCrossDomainState); }` at `context.rs:142-144` runs before touching `self.paths`, `self.internal_sockets`, `self.state`, `self.worker_thread`, `self.kill_evt`, or `self.resample_evt`.
- Cleanly blocks duplicate `INIT` for both `channel_type == 0` (preventing `Drop::join()` hangs) and internal/Wayland sockets (preventing orphaned worker threads), while preserving retry after a failed first `INIT`.
