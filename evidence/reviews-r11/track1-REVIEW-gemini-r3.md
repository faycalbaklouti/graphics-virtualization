# Independent Adversarial Security & Verification Review (Round 3): Track 1 (`drm_native`) & Track 8a v3

Reviewer: Independent cross-family security reviewer (`gemini-neon` / `gemini/gemini-4-neon`, strictly read-only)
Date: 2026-12-21
Target directory: `/srv/qubes-lab/runs/r11/track1-rust-drm-native`
Baseline compared: `git diff r11/drm-native-r2 r11/drm-native` in `src/rutabaga_gfx` and `src/qubes-virtgpu-host`, plus `track8a/v3/tests.diff`

## Verdict

- **Overall Verdict: `PASS-WITH-FINDINGS` (cleared for bare-metal acceptance on AMD, Intel Gen9.5, and NVIDIA T4)**
- **Track 1 (`#8974` / `#8983` pure-Rust `drm_native`, `qubes-virtgpu-host` `r11pre3` RPM): `PASS-WITH-FINDINGS`** (0 BLOCKER, 0 HIGH, 0 MEDIUM, 1 LOW crate-internal `ShmemAccess: Sync` type-system soundness gap, 1 NIT packaging changelog/comment/signing follow-up for the integrated `r11` build)
- **Track 8a v3 (`track8a/rutabaga-fix-double-cross-domain-init.patch`): `ACCEPT`** (0 findings; `GPT LOW X1` cleanly closed, `GPT LOW X2 / NC-01` agreed deferred to a separate upstream PR)

Every HIGH, MEDIUM, LOW, and NIT finding from `REVIEW-gpt-r2.md` (`#1`–`#12`, `X1`) and `REVIEW-gemini-r2.md` (`NC-02`, `N-01`, `N-02` unit test) is cleanly closed with deterministic tests and 91/91 killed mutants, with zero new functional or security regressions. All independent offline test replays passed on Fedora 41 (`rustc 1.91.1`): 141/141 `rutabaga_gfx` (`drm_native`) tests, 34/34 shipped `qubes-virtgpu-host` tests (`native-contexts,xen`, 16 hardware-dependent tests ignored), and 13/13 Track 8a v3 tests (0 leftover temp dirs). Nothing in this review ran on a physical GPU, under Xen, or in dom0; bare-metal acceptance on AMD, Intel Gen9.5, and NVIDIA T4 remains the required next step.

---

## Audited Round 3 Artifacts (Independently Verified Digests)

| Artifact | Verified Commit / Tree / SHA-256 |
|---|---|
| `HANDOFF.md` (Round 3) | `eaee1a884c38692a68b8036009526a822df915bb62b21881d690d94c5e2414cc` |
| `src/rutabaga_gfx` (`r11/drm-native`) | `8a548cc8c92cdffdaea8c88f7683fbecdb46eb8d` (engine), `6614b5cbfd158e6e707e32acc2729c9071b6a8d6` (tests), tree `ce04444a87768ff87ae880cab8a2b92661d01ae2` |
| `src/qubes-virtgpu-host` (`r11/drm-native`) | `5adc0ccd2031ee210c105930bf21458f65df19bf` (`drm_native` + `blob_error`), `0b165475d09c3efaa77f2947d43d4dbf183f9cef` (tests), tree `52d66a8beed76057f9f0a7a3abaf64c3d245081c` |
| `qubes-virtgpu-dom0-0^20261219.1326-1.r11pre3.virtgpulab1.fc41.x86_64.rpm` | `b9d649a7bf71bf6d523d38c99289469562ff1a34be8e030313c2812fbfd89002` |
| `qubes-virtgpu-dom0-debuginfo-...r11pre3...rpm` | `c92db268256e62186f9b05536663c8b929086b24f0991606a9b82b37418cd5b1` |
| `qubes-virtgpu-dom0-debugsource-...r11pre3...rpm` | `3cb630456c5ce2ae9c3a0f0538d73fe6f2de5067835372496527ab9c3039a02d` |
| `qubes-virtgpu-dom0-...r11pre3...src.rpm` | `ae2aae0ce3ec311d2359c379dbf2547de686c8f94048947ce2b9da0f708ef3b1` |
| `/usr/bin/qubes-virtgpu-host` (extracted from `r11pre3` RPM) | `a36d10da148de0c0a047aed476d8879eb03a7e45094c0bd357877ae58f8001d6` (3,138,280 bytes) |
| `patches/rutabaga_gfx/0001-drm_native-add-...patch` | `4279b15b5bcc51b73be48bed8c55c49a070b28078d835274a72a82f1413df2de` |
| `patches/rutabaga_gfx/0002-drm_native-test-...patch` | `67bcc2062df78285891e2e7716c8667c6073922dce3c1a25bdad2255fbad07e7` |
| `patches/qubes-virtgpu-host/0001-Run-native-...patch` | `5ab7141779ecefd26272da70db719cae45d0ca397b5e531debdeb8e3d758e468` |
| `patches/qubes-virtgpu-host/0002-Check-the-GPU-...patch` | `fb2b298f925305c1f1526da6ea7b444035b0ef0f49e3c17d23f31121692d52e5` |
| `track8a/rutabaga-fix-double-cross-domain-init.patch` (v3 series) | `e7391e3d7aef4ebd2b4ce0c08fe44d29923aa5c814712c976024f3fc0532f8f0` (branch `fix/cross-domain-init-once-v3`, tree `7de20d4e4e70ec146eadd552c3154463b69936f0`) |
| `logs/r3/mutants-r3-run1-to-run2.diff` | `0fc8df6edd619a218c8fab1af9fa00a851ad6887de804be3ec299be7e04b0a32` |
| `logs/r3/mutants-r3.json` | `74757429441874b96166a62f3947aad7dc40dc32b66cf6e30a8b4d6d3abec204` |
| `logs/r3/privacy-r3.log` | `5a4bcd060d70c1cb28357b5a966e8c8b373cd42e561f0a4d3455cebb3b6e0c41` |

Cross-checks verified:
- `git diff --check r11/drm-native-r2 r11/drm-native` returned 0 whitespace errors in both `rutabaga_gfx` (15 files, +1108/-194) and `qubes-virtgpu-host` (2 files, +120/-32).
- `sha256sum -c R/patches/SHA256SUMS` passed 4/4; `R/logs/r3/commit/am-check.txt` confirms `git am` reproduces exact branch trees `ce04444a...` and `52d66a8b...`.
- All 6 commits across `rutabaga_gfx`, `qubes-virtgpu-host`, and `track8a/rutabaga` have author `faycalbaklouti <133955468+faycalbaklouti@users.noreply.github.com>` and zero `Co-authored-by` trailers; all 4 Track 1 commit messages passed `style-check --kind commit-msg` with 0 failures and 0 warnings (spaCy active).
- Extracted `debugsource` from `r11pre3` matched `src/rutabaga_gfx/src/drm_native` (excluding `tests/`), `src/rutabaga_gfx/src/rutabaga_core.rs`, and `src/qubes-virtgpu-host/vhost-device-gpu/src` **byte for byte**.

---

## 1. Closure Verification: GPT Round 2 (`REVIEW-gpt-r2.md`) & Gemini Round 2 (`REVIEW-gemini-r2.md`)

`D/` = `src/rutabaga_gfx/src/drm_native/`, `T/` = `D/tests/`, `S/` = `src/qubes-virtgpu-host/vhost-device-gpu/`.

| Finding | R2 Severity | Status | Verified Round 3 Implementation & Regression Evidence |
|---|---|---|---|
| GPT #1 (F-11): AMD 8-byte RADV page-rounded blob size | HIGH | CLOSED | `D/amdgpu.rs:821-825, 841` computes `r.alloc_size.checked_next_multiple_of(page_size() as u64)` (returning `EINVAL` + `async_error` on overflow) and stores the page-rounded backing size on `Object`, matching Linux `amdgpu_bo_create` (`PAGE_ALIGN`) and guest `virtgpu_ioctl.c` (`ALIGN(size, PAGE_SIZE)`). `D/amdgpu.rs:1625-1634` enforces `object.size == size` and releases `object.handle` on mismatch. `Cargo.toml` adds `rustix` feature `"param"`. Tested by `amdgpu::a_blob_has_its_objects_size_in_whole_pages` (8, 4095, 4096, 4097 bytes, wrong adjacent sizes, and exported dma-buf `file_size`), mutant `c25-amdgpu-blob-request-size` killed (rc 101). *Physical RADV Vulkan event test remains for bare-metal AMD acceptance.* |
| GPT #2 (M4, F-04): Intel `map_info` freeze across detach/reattach | MEDIUM | CLOSED | Freeze moved from disposable `i915::Object` to `D/mod.rs:160` (`Record.map_frozen`). `DrmNative::resource_map_info()` (`D/mod.rs:554-562`) sets `record.map_frozen = true`; `DrmNativeContext::submit_cmd()` (`D/mod.rs:739-754`) refuses updates once frozen; `DrmNativeContext::drop()` (`D/mod.rs:900-906`) freezes all records with `record.ctx_id == self.ctx_id` to block reuse of the same context ID. Tested by `i915::a_mode_that_the_vmm_maps_with_stays_for_the_resources_life` (direct, detach/reattach, creator drop + ctx ID reuse, unread resource after creator exit, and `export_dmabuf` consistency); mutants `c26-record-freeze-ignored` and `c26-creator-end-not-frozen` killed. |
| GPT #3 (HIGH 1, F-02): AMD entity accounting for all lookups | MEDIUM | CLOSED | `D/amdgpu.rs:1186-1206` validates every `AMDGPU_CHUNK_ID_DEPENDENCIES` entry (`ip_type_allowed`, `instance == 0`, `ring < ctx_entities(ip_type)`). `D/amdgpu.rs:1257-1280` checks every dependency's `(ctx_id, ip, ring)` against `rings[ip] | new_rings[ip]` (same context) or `self.gpu.get(&ctx_id)` (other context): unknown context returns `EINVAL`; unused ring with null fence `0` or `u64::MAX` is omitted (matching kernel `amdgpu_ctx_get_fence` with `sequence == 1`; empty dep chunks dropped at `:1330-1332`); unused ring with any other fence returns `EINVAL`. `D/amdgpu.rs:1446-1469` (`cs_query_fence_status`) enforces `ip_instance == 0 && ring < ctx_entities(ip_type)` and answers unused rings without calling `wait_cs` (`u64::MAX` -> expired, others -> `-EINVAL`). `T/mock.rs:255-333, 615-685` models lazy kernel entity creation on IB, dependency, and `wait_cs`. Tested by `amdgpu::dependencies_and_waits_make_no_entity_that_no_job_counts`; mutants `c27-amdgpu-dependency-uncharged` and `c27-amdgpu-wait-uncharged` killed. |
| GPT #4 (F-10): `SharedMemory::lock()` / `ShmemAccess` `Sync` soundness | MEDIUM | CLOSED WITH LOW FOLLOW-UP (R3-01) | `D/sys.rs:973-1079` adds `Mutex<()>` to `SharedMemory` and funnels all accesses through `lock() -> ShmemAccess<'_>`. All production sites (`context.rs:170, 331`, `amdgpu.rs:699, 743`, `i915.rs:363`, `nouveau.rs:981`) hold a local guard and never share it across threads. `Core::dispatch` (`D/context.rs:331-344`) holds one lock across length read, body write, length store, and `SeqCst` sequence swap. TSan passed 8/8 runs (`verify.status`), `sys::shared_memory_is_reached_one_thread_at_a_time` passes, and mutants `c28-shmem-unlocked` (rc 101) and `c11-shmem-plain-stores-unlocked` (rc 66, TSan trace naming both `ShmemAccess::write` and `::read`) are killed. See **R3-01 [LOW]** below: `ShmemAccess<'a>` is still auto-`Sync` with `&self` methods. |
| GPT #5 (F-11, M8): `CheckedRange` -> `ERR_INVALID_PARAMETER` | MEDIUM | CLOSED | `D/context.rs:48-54` defines `BlobError::Size { object: u64 }`, returned by all three drivers (`amdgpu.rs:1631`, `i915.rs:1383`, `nouveau.rs:2155`) after releasing handles and mapped by `D/mod.rs:504-507` to `RutabagaError::CheckedRange` (verified no unrelated `drm_native` path emits `CheckedRange`). `S/src/renderer.rs:230-235, 890` (`blob_error()`) maps `CheckedRange` to `ErrInvalidParameter` while leaving other errors as `ERR_UNSPEC`. Verified by new non-GPU unit test `renderer::blob_error_tests::a_blob_of_another_size_than_its_object_is_an_invalid_parameter` (independently replayed, passed), all three engine tests, and mutants `c29-blob-size-unspecified`, `c29-server-blob-size-unspecified` killed. |
| GPT #6 (F-06): resource-limit test batching | MEDIUM | CLOSED | `S/tests/vhost_user.rs:2157-2179` creates batches of up to 256 objects (`2..=65537`) and claims `first..=last.min(65536)` before creating the next batch, keeping pending objects <= 256 while preserving the 65,536 live-resource cap, 65,537th `ERR_OUT_OF_MEMORY` refusal, unref of resource 2, and retry. *(GPU-only `#[ignore]` test; source-verified.)* |
| GPT #7 + Gemini NC-02 (C29): `i915` `CONTEXT_MAX_VMS = 64` cap | MEDIUM / LOW | CLOSED | `D/i915.rs:58, 323, 575-581, 612-618, 630-643` tracks per-file VM IDs in `vms: BTreeSet<u32>`, capped at 64. Both `VM_CREATE` and `GETPARAM(VM)` return `ENOSPC` before entering the kernel at cap; successful calls insert the returned ID; successful `VM_DESTROY` removes it; failed calls do not consume slots; file close releases all IDs. `I915_VM_CONTROL_VM_ID = 12` checked against C headers in `T/layout.rs:522-525`. Tested by `i915::a_context_holds_a_bounded_number_of_vm_ids` and 4/4 `c30-*` mutants killed. |
| GPT #8 (F-01): `DrmFile::context_create_ext` engine-map check | LOW | CLOSED | Shared `i915_engine_map_is_plain()` (`D/uapi.rs:644-648`) enforces `8..=128` length, 4-byte stride, and zeroed 8-byte `extensions` word, called inside `D/sys.rs:741` before `raw_ioctl` as well as in `D/i915.rs:172, 1011`. Tested on `/dev/null` by `sys::context_extensions_are_checked_before_the_kernel_reads_them` (positive + 3 new negative cases) and mutants `c31-sys-engine-map-chain`, `c31-engine-map-extensions` killed. |
| GPT #9 (HIGH 1): refused sync AMD submit publishes seqno | LOW | CLOSED | `D/amdgpu.rs:1076-1093, 1284-1355` distinguishes outer malformed-request `Err` (stops batch, no seqno) from inner valid-submission `Ok(Err(e))` (entity/job cap, syncobj failure, or `cs` ioctl error -> writes `-e.0` to response, increments `async_error`, and returns `Ok(Some(rsp))` so `Core::dispatch` publishes `seqno`). Tested by `amdgpu::a_refused_submission_publishes_its_sequence_number` (plus updated existing tests) and mutant `c32-amdgpu-refusal-unanswered` killed. |
| GPT #10 (M3, L12): nouveau reaper exit probe race | LOW | CLOSED | `D/nouveau.rs:689-706, 2436-2451` adds `#[cfg(test)] Released` drop notifier inside `Reaper` so `ReaperProbe::ended()` waits within a single deadline for thread exit AND drop of the final `Arc<Reaper>`, while keeping `reaper.upgrade().is_none()`. Passed 300/300 repeats and 20/20 full-suite repeats (`verify2.status`), with zero spurious failures across all 91 mutant logs. |
| GPT #11 (M8): two weak server test oracles | LOW | CLOSED | `S/tests/vhost_user.rs:746-768, 1325-1330, 1972-2001` adds bounded `shmem_released(STEP)` polling after reset and `/proc/<pid>/fd` `/dmabuf:` counting (`dmabufs()`) contrasting private (`flags=0`, +0) against shareable (`USE_SHAREABLE`, +1) blobs. `D/mod.rs:533-547` skips handle export when `blob_flags & (MAPPABLE | SHAREABLE | CROSS_DEVICE) == 0`; `T/mock.rs:431-434` records `PrimeExport` before error injection. Tested by `amdgpu::a_blob_that_is_neither_mappable_nor_shareable_is_never_exported` and mutant `c33-export-flags-zero-blob` killed. |
| GPT #12 (L12): mutant selection & TSan report check | LOW | CLOSED | `logs/r3/mutants-r3.py:580-585, 628-638, 683` rejects empty, unknown, or duplicate selections with exit 2 (`SELECTION_REFUSED`, verified in `sel-*.out`), isolates partial runs to `mutants-r3-selected.json`, and requires all target frames inside one TSan data-race report (`mutants-r3-races-check.out`: 6/6 controls). |
| GPT #13: package/handoff overstatement & `spec.in` changelog | NIT | PARTIALLY CLOSED (R3-02) | `HANDOFF.md` and RPM description accurately state `Preview r11-pre3` and open items. Two packaging follow-ups remain open and documented for the integrated `r11` build: `spec.in:125-148` changelog macro reuse and carried `qubes-virtgpu-host@.service` comments (see **R3-02**). |
| GPT X1: Track 8a timeout temp-dir leak | LOW | CLOSED | `track8a/v3/tests.diff` moves `TempDir` onto the test's own thread (`context.rs:1151-1171`), drops it before asserting `result`, and asserts `!path.exists()`. `without-fix.log` fails both tests with 0 entries left; independent offline replay of v3 passed 13/13 with `TMPDIR_LEFTOVER=0`. |
| GPT X2 / Gemini NC-01: upstream `cross_domain` `unwrap()` | LOW | DEFERRED (AGREED) | Pre-existing upstream code, absent from `r11pre3` (`cross_domain` feature disabled). Appropriate as a separate upstream PR. |
| Gemini N-01: nouveau kernel-rounded size near quota | NIT | CLOSED | `D/nouveau.rs:1401-1407, 1494` calls `quota_fits(args.info.size)` (retiring completed buffers via `poll(true)` before returning `ENOSPC`). Tested by `nouveau::a_rounded_buffer_fits_once_released_buffers_stop_counting` and mutant `c34-nouveau-rounded-size-no-poll` killed. |
| Gemini N-02: `Rutabaga::map_info()` test & RPM signing | NIT | TEST CLOSED / SIGNING OPEN | `rutabaga_core::tests::map_info_is_the_components_current_one` (`rutabaga_core.rs:1797-1817`) covers component override, creation fallback, `None`, and invalid ID; mutant `c35-core-map-info-creation-first` killed. RPM remains unsigned (`SIG=(none)`) until lab-key signing at release. |

---

## 2. Residual Findings (Non-Blocking for Bare-Metal Acceptance)

### R3-01 [LOW — Crate-internal soundness gap; does NOT block bare-metal acceptance] `ShmemAccess<'a>` still implements `Sync` while exposing `&self` mixed-width accessors

- **Location:** `src/rutabaga_gfx/src/drm_native/sys.rs:970-986, 1088-1184`
- **Mechanism:** `SharedMemory` declares `unsafe impl Sync for SharedMemory {}` on the stated invariant that *"This process reaches the page only through a `ShmemAccess`, which holds `lock`: two of its threads never access the page at once, whatever the offsets and widths of their accesses."* However, `ShmemAccess<'a>` contains only `mem: &'a SharedMemory` (`Sync`) and `_held: MutexGuard<'a, ()>` (also `Sync`, since `std::sync::MutexGuard<'_, T>: Sync` whenever `T: Sync`). Consequently, `ShmemAccess<'a>` automatically implements `Sync` — independently confirmed on Fedora 41 `rustc 1.91.1` (`fn assert_sync<T: Sync>() {}` compiles for `ShmemAccess<'_>`). Because all methods on `ShmemAccess` (`load_u32`, `load_u64`, `store_u32`, `store_u64`, `swap_u32`, `write`, `read`) take `&self`, safe Rust code inside the crate can share `&ShmemAccess` across `std::thread::scope` and execute concurrent mixed-width atomic writes (e.g., `store_u64(0, ...)` vs `write(0, &[...])`) while holding a single mutex guard.
- **Impact & Risk:** **Zero runtime exposure today.** `ShmemAccess` is `pub(crate)` (unreachable outside `rutabaga_gfx`), and an audit of every `.lock()` call in `drm_native` (`context.rs`, `amdgpu.rs`, `i915.rs`, `nouveau.rs`) confirmed every caller uses a short-lived local guard and drops it on the same thread.
- **Recommended follow-up (before upstreaming `drm_native`):** Add `_not_sync: PhantomData<Cell<()>>` (or `*const ()`) to `ShmemAccess<'a>` (or require `&mut self` on `ShmemAccess` methods) so the compiler enforces single-thread access per lock guard, plus a compile-fail or static `!Sync` assertion.

### R3-02 [NIT — Packaging metadata; does NOT block bare-metal acceptance] `spec.in` changelog macro reuse, stale carried service comments, and unsigned preview RPM

- **Locations:** `rpm/qubes-virtgpu-dom0.spec.in:125-148`, `qubes-virtgpu-host@.service` (carried from `r10-rc5`), `r11pre3` RPM header
- **Verified details:**
  1. `rpm -qp --changelog` on `r11pre3` confirms that `spec.in:135-149` expands `@VERSION@`, `@RUTABAGA_SHORT@`, and `@SERVER_SHORT@` into the older `r11pre2` and `r11pre1` changelog entries, so both display `0^20261219.1326` and Round 3's commit IDs (`6614b5cbfd15`, `0b165475d09c`). Already flagged in `HANDOFF.md` Open Item #2; fix by hardcoding prior release versions/commits when building the integrated `r11` `qubes-virtgpu-dom0` RPM.
  2. Carried `qubes-virtgpu-host@.service` (byte-identical to `r10-rc5`) still carries comments describing an AMD-only device and one thread per channel (`HANDOFF.md` Open Item #1).
  3. `r11pre3` RPM is unsigned (`SIG=(none)`, `HANDOFF.md` Open Item #3); must be signed with the lab GPG key before non-`--nogpgcheck` deployment.

---

## 3. Audit of Mutant Runner Fixes, Privacy Scan & Track 8a v3

### Mutant Runner (`logs/r3/mutants-r3-run1-to-run2.diff`, `logs/r3/mutants-r3.json`)
- **Run 1 -> Run 2 diff audit:** Strictly 2 entries changed, zero mutation edits weakened:
  1. `r1-amdgpu-allows-vcn-dec`: In Round 3, `AMDGPU_CHUNK_ID_DEPENDENCIES` also checks `ring < ctx_entities(ip_type)` (which returns `0` for VCN), giving defense-in-depth so submissions reject VCN even when `ip_type_allowed()` is mutated. Updating the expected test list from `submissions_run_only_on_graphics_and_dma` to the 4 tests where `ip_type_allowed()` is the sole gate (`queries_about_media_engines_never_reach_the_kernel`, `fence_queries_are_bounded_and_only_for_graphics_and_dma`, `max_ibs_counts_only_graphics_and_dma`, `fuzz::amdgpu_fuzzed_commands_never_reach_a_media_engine`) is sound; the actual log (`logs/r3/mut/r1-amdgpu-allows-vcn-dec.log`) shows 6 failing tests, including all 4 named tests.
  2. `c11-shmem-plain-stores-unlocked`: Updated frame matchers from `ShmemAccess::write`/`::read` to `<rutabaga_gfx::drm_native::sys::ShmemAccess>::write`/`::read` to match `rustc 1.100.1` TSan symbol formatting. Verified directly in `logs/r3/mut/c11-shmem-plain-stores-unlocked.log`: exit status 66, TSan `WARNING: ThreadSanitizer: data race` between `Atomic read of size 1` in `<rutabaga_gfx::drm_native::sys::ShmemAccess>::read` (T1) and `Previous write of size 1` (`write_volatile`) in `<rutabaga_gfx::drm_native::sys::ShmemAccess>::write` (T2). `mutants-r3-races-check.out` passed 6/6 positive and negative controls.
- **Full 91/91 ledger audit (`logs/r3/mutants-r3.json` + all 91 `logs/r3/mut/*.log`):**
  - 91/91 `verdict == "killed"`, 0 errors/issues.
  - 90/90 unit-test mutants exited 101 with fresh crate compilation and non-empty named failing tests; 1/1 TSan mutant (`c11`) exited 66 with fresh compilation and verified race stacks.
  - Every `c25`–`c35` Round 3 mutant (18 new mutants) is killed by its exact intended regression test.
  - `the_reaper_ends_*` failed ONLY on `c6-reaper-never-ends` and `c6-reaper-skips-owed-close` across all 91 runs (0 flakes).
  - Selection guard (`sel-empty.out`, `sel-misspelled.out`, `sel-repeated.out`) all refused with `SELECTION_REFUSED` before running.

### Privacy Scan (`privacy/stream-r3.sh`, `logs/r3/privacy-r3.log`)
- Inspected `privacy/stream-r3.sh` and `logs/r3/privacy-r3.log`: covers all 4 Round 3 patches, Track 8a v2/v3 patches, guest Mesa patches, `HANDOFF.md`, extracted files of all 3 binary RPMs + SRPM (excluding third-party `*/vendor/*` in debugsource while still scanning all 6 SRPM tarball listings), all 4 source trees, 12 carried files, and RPM headers/changelogs/file lists (383 files, 37,125,723 bytes, matching stream SHA-256 `2563699845648ec1...` on both sides).
- Canary self-test failed every category (`PRIVACY_FAIL`); clean control passed (`PRIVACY_EXACT_AND_SECRETS_CLEAN`).
- Final `HANDOFF.md` (`eaee1a88...`) re-scanned alone (`48b5f05b...`): 0 leaks (only expected `/srv/qubes-lab` in internal handoff doc).
- Independent regex privacy scan run across extracted `r11pre3` RPM, debuginfo, debugsource, SRPM, Track 1 patches, Track 8a v3 patch, and Mesa patches (95 non-vendor files): **0 hits** for AWS instance IDs, AWS keys, GitHub tokens, private keys, `/home/user`, `/srv/qubes-lab`, or private IPv4 addresses.

### Track 8a v3 (`track8a/rutabaga-fix-double-cross-domain-init.patch`)
- Independent `git apply --check` on upstream base `481477db08f02c1067011393c43551ee469a5eee`: **PASS** for both the 2-commit series (`e7391e3d...`) and the 1-commit combined patch (`0c1fe662...`).
- Fix commit (`1c66dedf...`) unchanged from accepted v2: guards `CrossDomainContext::initialize()` on `if self.state.is_some() { return Err(RutabagaError::InvalidCrossDomainState); }` before taking channels or spawning workers.
- Test commit (`0cc5ab97...`) cleanly resolves `GPT LOW X1` by owning `TempDir` on the test thread and asserting `!path.exists()` after `drop(dir)` even on timeout (`without-fix.log` confirms 0 leftover entries).
- Independent offline Fedora 41 replay of `fix/cross-domain-init-once-v3`: **13 passed, 0 failed, 0 ignored; `TMPDIR_LEFTOVER=0`**.

---

## 4. Independent `r11pre3` RPM, Linkage, Hardening & Test Replay Verification

| Check | Independent Result |
|---|---|
| Binary SHA-256 & size (`/usr/bin/qubes-virtgpu-host`) | `a36d10da148de0c0a047aed476d8879eb03a7e45094c0bd357877ae58f8001d6`, 3,138,280 bytes (matches `HANDOFF.md`) |
| `readelf -dW` (`NEEDED`/`RPATH`/`RUNPATH`) | ONLY `libgcc_s.so.1`, `libc.so.6`, `ld-linux-x86-64.so.2`; **0** `RPATH`/`RUNPATH`, **0** `libvirglrenderer`, **0** `libdrm` |
| Fedora 41 `ldd` & `--help` (offline container) | Links only `linux-vdso.so.1`, `libgcc_s.so.1`, `libc.so.6`, `/lib64/ld-linux-x86-64.so.2`; `--help` exits 0 |
| `nm -D` (116 entries) & `nm -C` debuginfo (5,904 entries; 226 `drm_native::`) | **0** matches for `libvirglrenderer`, `virglrenderer`, `virgl_renderer`, `vrend_`, `virgl_video`, `::venus::`, `::cross_domain::`, or `libdrm` |
| `strings` scan on `/usr/bin/qubes-virtgpu-host` | **0** matches for `vrend_`, `virgl_video`, `virglrenderer`, `libvirglrenderer`. The single `libdrm` substring is the PCI ID database path `/usr/share/libdrm/amdgpu.ids`; single `venus` and `cross_domain` hits are static capset name/flag tables (`rutabaga_core` capset names and `protocol` `CROSS_DOMAIN` flag name) |
| RPM metadata (`Requires`, `Provides`, `Files`, `Header`) | 21 files, `/usr/lib64/qubes-virtgpu` absent; **0** `virgl`/`libdrm` Requires or Provides; `BUILDHOST=reproducible`, `PACKAGER=(none)`, `SIG=(none)`; 12/12 carried `r10-rc5` files byte-identical (`carried.txt`) |
| Systemd & seccomp hardening | `qubes-virtgpu-host@.service` preserves `DevicePolicy=closed`, `DeviceAllow=/dev/dri/qubes-virtgpu-render rw` + Xen nodes, `MemoryDenyWriteExecute=yes`, `ProtectProc=invisible`, `ProtectSystem=strict`, `NoNewPrivileges=yes`, `CapabilityBoundingSet=`, `FileDescriptorStoreMax=1`, `LimitNOFILE=65536`, `TasksMax=512`. Server retains `forbid_new_processes()` (`PR_SET_NO_NEW_PRIVS` + `SECCOMP_SET_MODE_FILTER | SECCOMP_FILTER_FLAG_TSYNC`, confirmed present in debuginfo and `vhost-device-gpu/src/lib.rs:498-622`) |
| `unsafe` / panic audit (`src/drm_native/`, non-test) | `unsafe` strictly confined to `sys.rs` and `uapi.rs`; **0** `unwrap()`, `expect()`, `panic!()`, `todo!()`, `unimplemented!()`, or `unreachable!()` |
| Independent offline `cargo test` (`rutabaga_gfx`, F41 `rustc 1.91.1`) | **141 passed, 0 failed, 0 ignored** (`--no-default-features --features drm_native`, 1.06 s, read-only `/src`) |
| Independent offline `cargo test` (`qubes-virtgpu-host`, F41 `rustc 1.91.1`) | **34 passed (31+1+2), 0 failed, 16 ignored (1+1+14)** (`--no-default-features --features native-contexts,xen`, including `renderer::blob_error_tests::a_blob_of_another_size_than_its_object_is_an_invalid_parameter`), matching `rpmbuild.log` `%check` |
| Independent offline `cargo test` (Track 8a v3, F41 `rustc 1.91.1`) | **13 passed, 0 failed, 0 ignored** (`TMPDIR_LEFTOVER=0`) |
| Untested scope (explicit) | No physical GPU (AMD, Intel Gen9.5, NVIDIA T4), no live Mesa 26.2.8 guest (including RADV 8-byte event creation), no Xen/dom0 run, and 15 GPU-dependent `#[ignore]` server tests (`vhost_user.rs`) not executed here |

Written with AI assistance: Gemini 4 Neon (`gemini/gemini-4-neon`) performed the independent read-only Round 3 source review, binary/RPM/hardening/privacy verification, and offline Fedora 41 test replays. No human review or live GPU verification is claimed.
