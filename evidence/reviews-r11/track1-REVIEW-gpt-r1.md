# Track 1 and Track 8a: independent review, 18 December 2026

Verdict: REJECT

Track 1 can stall the only submission worker while waiting for a resource that only that worker can release. On nouveau, the last reference to a DRM file can survive its supposed close on the cleanup thread. Both affect teardown. The wire layouts alone would not reveal either problem.

| Scope | Verdict | Reason |
|---|---|---|
| Track 1, native DRM contexts | REJECT | Two HIGH findings, plus correctness and test gaps below. Do not sign off the GPU build yet. |
| Track 8a, upstream double INIT patch | PASS-WITH-FINDINGS | The guard fixes the observed failure. The remaining notes are LOW. This patch is not in the Track 1 RPM. |

## Reviewed material

Paths are relative to the directory containing this report. Line numbers refer to these revisions, not a moving branch.

| Prefix | Source | Commit | Git tree |
|---|---|---|---|
| `R` | `src/rutabaga_gfx` (0.1.85); `D` = `R/src/drm_native` | `03bd3d22d71969e2455436dc8e5c08402929547d` | `2d44be36d3fd83a7c48365f76359011aee37bff2` |
| `S` | `src/qubes-virtgpu-host/vhost-device-gpu` | `01e8d4046079775819388c5f9b8228443c6c0752` | `5a181aa3f5e68b6ba27cb4a68dae4976159aa94f` |
| `X` | `track8a/rutabaga` (0.1.90) | `a97a7018ba9ce342972908db51c286f226dc3c3a` | `2d363affaced37d76336788c73dbe5a46f4c782b` |

`C` is `baseline/usr/src/debug/qubes-virtgpu-dom0-0^20261215.1100-1.r10rc5.virtgpulab1.fc41.x86_64/virglrenderer/src/drm`. `M` is the Mesa 26.2.8 release source. `K` is Linux stable v7.3.7, the upstream kernel base, not the running lab kernel. `V` is `src/vhost/vhost-user-backend` at `4fd62125180073a6b5145d5e454c50a16e365601`.

I read both handoffs. I verified the three Track 1 patch checksums, all four package checksums and the Track 8a patch checksums against them. The RPM build sources match the 25 engine, fixture and core files and eight server source files I compared. The extracted server hashes to `2745d134f96783cec2ef0efa7c1e95b0eb48ff53e6bd0bb3a2dab1291461be93`. Its dynamic dependencies are libgcc_s, libc and the loader, not libvirglrenderer. These checks do not prove a working GPU session.

## Track 1 findings

### HIGH 1. Waiting for an AMD entity can stop the only worker

`D/amdgpu.rs:1160-1169`, `D/limits.rs:197-244`, `D/mod.rs:638-651`, `S/src/device.rs:433-443,479-507,1170-1190`.

The limit counts distinct rings used by live GPU contexts, not jobs. At eight entities in a native context or 32 globally, `reserve_entity` waits on `changed`. It releases the limits mutex, but the caller still holds `Shared.inner` and occupies the one GPU worker. A finished job only decrements `jobs`. Entities are released by the AMD reaper or by context drop (`D/amdgpu.rs:608-611,968-971,1622-1632`).

If the owners are still live and no free is already pending, no other thread can release a slot. Later frees and reset cannot run. The 60-second watchdog ends the server instead (`S/src/device.rs:117`, `S/src/lib.rs:649-655`). The wait also existed in `C/drm_renderer.c:371-395`. The tests exercise a job limit, not this condition. `D/tests/fuzz.rs:152-161,185-194` deliberately changes contexts before it.

The code also commits the ring bit and count before the remaining descriptors, job reservation and syncobj preparation succeed. An early return before the CS ioctl can leave an entity charged that the kernel never created.

Fix: validate the complete submission first. Reserve its new entities together without waiting for a future guest command. On exhaustion return a bounded failure through the AMD asynchronous error and completion path, or reserve capacity earlier at context creation. Roll back provisional charges on pre-submit failure. Keep accounting for entities the kernel actually created. Test idle live owners at both limits, cancellation, a pre-ioctl failure, and progress of destroy and reset without the watchdog.

### HIGH 2. Nouveau completion records can own the last DRM file reference

`D/nouveau.rs:624-645,711-758,789-812,1133-1163,1218-1243,1611,2252-2258,2295-2303`.

`Reap::Free` owns an `Arc` to the file. The reaper puts that same `Arc` in `done` after freeing a channel. It also moves pending frees for the closing file into `Close.frees` without shedding their references. The close arm drops `file` but keeps `frees`. An in-progress free can likewise become a completed record after `destroy` has already collected previous completions.

In either case the drop at line 721 need not be the last one. `Qube::reaper_collect` can perform the last drop on the next caller, under the component lock, or the file can stay open with no further caller. That contradicts the off-thread close promised at lines 658-660. The counter test at `D/tests/nouveau.rs:848-891` settles the free before destroying the context. The mock itself holds every opened file at `D/tests/mock.rs:740-753,765-774`.

Fix: separate work items from completion records. Return only keys, slot numbers and accounting data. Drop every file reference from completed and coalesced frees on the reaper before publishing close completion. Exercise queued and in-progress frees concurrent with destroy. Observe the final file drop, its thread and its ordering relative to completion, not just counters.

### MEDIUM 3. The nouveau reaper never exits when its component is dropped

`D/nouveau.rs:669-708,756-768,838-887`. `start` moves a strong reference into a thread that loops forever. There is no stop transition, and the thread owns the queue it waits on. A component that has used a channel can leave the thread, uncollected records and their contents behind. This is a component lifetime leak, not a new thread on every `RESET_DEVICE`. `S/src/device.rs:12-37,1030` reuses the renderer.

Fix: make the worker exit when the last producer, including pending `Closing` objects, is gone and queued work is drained. Do not join under the component lock. Verify repeated create/use/drop cycles end the workers and release all retained records. Keep the process-wide `Limits::global` lifetime separate.

### MEDIUM 4. Intel map mode and the MAP_BLOB reply can disagree

`D/i915.rs:284-291,1059-1087,1231-1233,1311-1316`, `D/mod.rs:510-512`, `R/src/rutabaga_core.rs:1110-1119`, `S/src/renderer.rs:943-975`.

The Intel object starts cached. Blob creation copies the cache mode into the resource. `GEM_SET_MMAP_MODE` changes only the object. Export metadata reads the object, but the map reply reads the old resource value. The C handler updated both (`C/i915/i915_ccmd.c:1178-1212`). The old Rust wrapper also took a snapshot (`R/src/virgl_renderer.rs:883-894`). This is not proof of a new hardware regression.

ANV can request WC for scanout or external BOs (`M/src/intel/vulkan/i915/anv_kmd_backend.c:163-190,225-286`). Mesa queues the mode command without flushing it (`M/src/intel/dev/virtio/i915_virtio_ccmd.c:502-516`). The packaged Intel library calls `vdrm_send_req` with sync false at `0x54427a`. `M/src/intel/dev/virtio/intel_virtio_bo.c:8-23` maps directly. Even a mode command processed before the map cannot update the cached reply today. `D/tests/i915.rs:812-829` requests WB, not a transition.

Fix: use one authoritative resource cache mode for mapping and export, preserve the access bits and freeze the mode of a live mapping. Ensure the guest flushes its mode request before relying on it. Check a cached-to-WC change through the public map reply, including the deferred-map path, and a conflicting late request.

### MEDIUM 5. Sync-file export errors are indistinguishable from unsupported export

`D/mod.rs:575-613`, `D/sys.rs:125-133`, `R/src/rutabaga_core.rs:349-356,1172-1188`.

The final `.ok()` converts every error to an absent fence, including descriptor exhaustion and allocation failure. On Linux a successful export of an idle buffer still returns a sync file with a stub fence (`K/drivers/dma-buf/dma-buf.c:454-480`). All three export tests use a memfd and expect `None` (`D/tests/amdgpu.rs:1241-1251`, `D/tests/i915.rs:889-897`, `D/tests/nouveau.rs:1055-1065`). None proves a successful fence export or distinguishes an operational error.

Fix: reserve `None` for documented unsupported cases with a defined fallback. Propagate other errors and drop the partial export. Check a pending write, an idle buffer, an unsupported ioctl and failed descriptor allocation. The separate Track 2 exporter already returns `ExportFailed` on a requested fence failure (`qubes-dmabuf-export/src/server.rs:215-241` in the neighboring Track 2 source archive). I found no call from this server to the new public method. This is an API defect, not a demonstrated stale frame.

Keep the two layers distinct. The public method looks up a GEM owner or live importer. It does not itself check the original share flags. The PRIME helper requests read-write access (`D/sys.rs:247-254`). Keep the shareability, real size and access checks at the export boundary. Linux can reuse an earlier export (`K/drivers/gpu/drm/drm_prime.c:437-464`), so do not infer read-only access from a new descriptor.

### MEDIUM 6. A failed poll can strand all jobs of a context

`D/fence.rs:228-231,240-277,309-316`, `D/limits.rs:175-205,248-262,284-301,306-323`.

The only watcher returns after a non-interrupt poll error. Its handle stays present, so future timelines do not restart it. Pending jobs retain their guards and counts. No one advances their fences or makes their closing contexts eligible for release. A wake write error is also only logged. This is an error-path finding, not a poll error observed on hardware.

Fix: retry interruptible wakes and recoverable poll failures. On a terminal watcher failure, notify the session owner, prevent more submissions and enter bounded shutdown. Do not pretend unfinished GPU work has completed. Test the failure with an outstanding job and a closing context.

### MEDIUM 7. The shipped AMD VMID request loses its response offset

`M/src/amd/common/virtio/amdgpu_virtio.c:474-484`, `amdgpu_virtio_proto.h:58-61`, `amdgpu_virtio_private.h:144-159`, `M/src/virtio/vdrm/vdrm.c:65-87`.

This is a guest issue, not a Rust layout change. `vdrm_alloc_rsp` sets `rsp_off`, then the whole header is reassigned with just command and length. The host answers slot zero while the caller reads the previously allocated slot. The status can be stale if that slot was nonzero. The packaged RADV library confirms the order: allocation at `0x2974d0`, clearing header bytes 8-15 at `0x2974e4`, send at `0x297506`, result read from the saved pointer at `0x29750f`. The allocator writes offset 12 at `0x30c81f`.

Fix the guest by initializing the header before allocating the response. Test reserve and unreserve after a previous query, with a nonzero slot and distinct return values. Do not special-case offset zero in Rust. The server test at `D/tests/amdgpu.rs:1116-1149` checks operations, not the guest allocator. This affects the optional VMID path, not necessarily ordinary drawing.

### MEDIUM 8. Four ignored AMD tests expect an impossible success reply

`S/tests/vhost_user.rs:156,697-719,877-887,1285-1290,1652-1669,1707-1708,1732-1737`; `D/amdgpu.rs:214-246,356,744-769`.

The test's positive control asks for `AMDGPU_INFO_ACCEL_WORKING` (0). The host probe uses it, but the guest query filter returns `-EINVAL` and the payload stays zero. For a 12-byte reply the fields are `(12, -22, 0)`, not `(12, 0, 1)`. The reset check and two global-fence checks are in the native configuration. A fourth mixed-capset fence check is in the default configuration. The C filter at `C/amdgpu/amdgpu_renderer.c:166-235` also omits this query.

Fix the controls, not the policy. Use a supported device-info or GFX IP query with a known nonzero field and keep both the untouched marker and successful reply assertions. `S/tests/vhost_user.rs:1944-1950` also looks for an obsolete C log message. Assert no PRIME export was attempted instead. Run these on the actual native server. They did not run in either reported green suite.

### LOW 9. ABI tests miss two union alignments and one signed field

`D/uapi.rs:325-333,431-436`, `C/drm-uapi/amdgpu_drm.h:286-340`, `D/tests/layout.rs:30-34,525-541`. The Rust AMD context and VM inputs have 4-byte alignment. The C unions have 8-byte alignment. Sizes are 16 and 8 respectively. Member offsets and request words still match. These are single ioctl buffers, not arrays of embedded C unions. I found no wrong copy on x86-64 from the alignment alone.

`D/i915.rs:136-140` models `busy` as `u32` where `M/src/intel/dev/virtio/i915_proto.h:207-213` uses `int32_t`. Bits are preserved and the vpipe consumer tests nonzero. AMD's combined priority/id field is different: the C union has both signs and Rust casts to `i32` for creation (`D/amdgpu.rs:152,968,975`).

Fix: express the two union alignments, assert `align_of` for C argument types, and check scalar signedness. Match the signed busy reply with an explicit bit-preserving conversion. Keep byte-coded wire records independent of Rust struct layout.

### LOW 10. Intel rejects a lower priority as if it were a raise

`D/i915.rs:516-525,827-831`, `D/tests/i915.rs:406-414`. Both comparisons are unsigned. Linux validates a signed value (`K/drivers/gpu/drm/i915/gem/i915_gem_context.c:173-190`). ANV probes LOW first and stops on failure (`M/src/intel/vulkan/i915/anv_device.c:33-65,130-143`). This deliberately follows the old C comparison. Normal queue creation need not fail.

Fix: if the rule is “no raises”, range-check signed set values and reject positive priorities. Do not treat GETPARAM's output as a proposed priority. If only the default is permitted, document that narrower policy and its effect on ANV.

### LOW 11. AMD blob ID handling differs between allocation and consumption

`D/amdgpu.rs:772-799,1448-1469`, `D/context.rs:181-184`. Allocation narrows the 64-bit ID before checking it. Consumption rejects high bits. An unconsumable full ID can leave a BO held under a different key until it is taken or the context ends. Normal Mesa generates 32-bit IDs.

Fix: apply the same checked conversion before allocating and before consuming. Check that a rejected ID creates no handle or pending blob.

### LOW 12. Several test claims are broader than the assertions

`HANDOFF.md:102-104`, `D/tests/amdgpu.rs:1408-1416`, `D/tests/i915.rs:864-873`, `D/tests/nouveau.rs:951-957`, `D/tests/fuzz.rs:185-231,512-538,634-640`. The deterministic loops cover aligned prefixes, not every byte length. AMD uses two fills. The 1,500 iterations include valid templates, fences and batches. The Intel oracle remembers a single engine-map flag per file, not per GEM context. The nouveau fuzz oracle consults the production class table.

Fix: use per-context expectations, keep an independent class oracle and state the tested length and fill sets accurately. Add captured guest records or independently serialized C cases: `D/tests/mock.rs:1045-1106` builds most requests with the code under test. `logs/mutants.py:21-23,60-63,78-80` no longer matches formatted i915 and exits successfully even if an edit was missing. Fold in `logs/mutant-i915.py:10-19` and fail the run on a missing edit, build error or survivor.

## Wire and runtime checks

I compared little-endian x86-64 records. Clang evaluated `D/tests/testdata/layout.c` against the r10 C headers, the staged libdrm 2.4.124 and Linux DMA-BUF/sync_file headers. I recovered the constants from `clang -std=gnu11 -O1 -S -emit-llvm -o -` output. All 916 rows matched `layout-c.txt`: 129 size/alignment rows, 523 fields and 264 constants. I independently checked 129 named fields across 41 wire descriptions and 178 across 48 typed kernel mappings, plus the ZCULL array. The two implicit padding ranges of note are `drm_version` bytes 12-15 and AMD GEM metadata bytes 284-287. The wire writer starts with zeroes and writes fields, not raw Rust memory.

All 50 fixed request words used by Rust match that fixture, including direction and size. The 47 DRM macro definitions also agree with the kernel base, but two of the structure sizes have changed.

| Request | Direction | Rust and r10 | Linux 7.3.7 |
|---|---|---|---|
| GEM_CLOSE | W | `0x40086409` | Same |
| I915_GEM_GET_APERTURE | R | `0x80106463` | Same |
| I915_GEM_EXECBUFFER2_WR | RW | `0xc0406469` | Same |
| SYNCOBJ_EVENTFD | RW | `0xc01864cf` | Same |
| AMDGPU_GEM_VA | W | `0x40286448` (40 bytes) | `0x40406448` (64 bytes) |
| AMDGPU_GEM_OP | RW | `0xc0106450` (16 bytes) | `0xc0186450` (24 bytes) |

Linux copies the supplied prefix and zero-fills the tail (`K/drivers/gpu/drm/drm_ioctl.c:874-915`). The old AMD fields retain their offsets (`K/include/uapi/drm/amdgpu_drm.h:827-838,906-933`). `INFO_HW_IP` reads the 32-byte prefix including the ring mask at 24. The newer `userq_num_slots` is not required by the examined guest.

The sync-file export request is `0xc0086202`. NVIF uses read/write command `0x6447` plus direction and variable size: 24, 56, 72, 136 or 544 bytes (`D/sys.rs:823-836`, `D/uapi.rs:1034-1040`, `C/nouveau/nouveau_channel.c:118-123`). Nouveau still requires the project-specific kernel response, not just stock 7.3.7 (`D/nouveau.rs:417-433`).

| Client | Wire check | Limit of the result |
|---|---|---|
| RADV and radeonsi | Mesa and host `amdgpu_virtio_proto.h` match byte for byte. The 88-byte shared header, 8-byte command alignment, BO table, 8-byte chunk descriptors, IB layout, byte fence offsets and signed returns agree. `M/src/amd/common/virtio/amdgpu_virtio.c:215-426` moves syncobjs to the guest virtgpu ioctl. | Normal graphics and DMA framing looks compatible. Entity limits and the optional VMID path need corrections. |
| iris and ANV | Shared header 16, command alignment 4. Host adds v2 and v3 after v1. Mesa uses command 7, 48-byte prefix, 56-byte objects, 32-byte relocations and ring `1 + (flags & 63)` (`M/src/intel/dev/virtio/i915_virtio_ccmd_execbuf.c:24-105`). Simple replies place errno at 4; query replies place it at 8. | The original execbuffer path is present. Map-mode propagation is not correct. |
| NVK and Zink | The saved guest `nouveau_proto.h` and host header match (`f8eb0b96fc58d00e3b40ae1c2028dd03e2e9d29ad1e827137c047b9a3ed9ee04`). Type 7, version 1, 32-byte shared header, 40-byte bind ops, 16-byte pushes, two jobs per channel, rings 2-63 and zero-push synchronization agree. Zink selects NVK, not a fourth wire format. | The packaged NVK capset reader uses offsets 16, 52, 56 and 120 as expected. I did not establish source identity for the entire NVIDIA backport. |

The common guest page is 16 KiB. Mesa aligns response reservations to 8. Rust reads the slot length once, bounds the copy, stores the returned length and then exchanges the sequence number (`D/context.rs:214-299`, `D/sys.rs:919-957`). Ring zero retires immediately. Other rings retire from the front, with multiple fences allowed on the last job. A syncobj event registered before submission can wait for fence installation (`K/drivers/gpu/drm/drm_syncobj.c:315-322,370-393,1387-1425`). The shipped configuration does not advertise input-fence passing. The guest handles its syncobj dependencies before submission (`K/drivers/gpu/drm/virtio/virtgpu_submit.c:48-74,91-160,506-540`).

`S/src/renderer.rs:99-160,692-745` drops the server fence-state lock before entering the renderer and accounts for inline completion. `S/src/device.rs:947-974` releases the vring guard before dispatch. I found no reverse lock acquisition there. `V/src/handler.rs:289-319` disables rings and waits for workers before resetting. `S/src/renderer.rs:583-630` destroys contexts, drops resources and advances the generation. Closing timelines suppress later callbacks. This does not free jobs still on the GPU. Native reset, context-ID reuse under load and real PRIME imports remain hardware checks.

## Test and source evidence

The Mesa release archive matched SHA-256 `58878dbad3a4bf7ec29639f5db8e2905631a52169729282a2f2614adf3cecbcf`. I compared the project RADV patch, saved NVIDIA guest sources and `26.2.8-1.fc44.gpuvirtio4` RPM payloads. The Vulkan Intel, Radeon and nouveau libraries and Gallium matched their RPM file digests. The mini debug symbols include all three Gallium probes. The RPM database reported `NOKEY`, so this was not a signature verification. The original NVIDIA checkout was unreachable. Context7 was over quota. I checked the source files directly.

I used offline containers with read-only source mounts or disposable memory. I did not install an RPM, run Xen or drive a physical GPU. The available render node was on virtio-pci. Nothing in this review proves an r11 frame on AMD, Intel or NVIDIA.

| Check | Evidence and result |
|---|---|
| Engine | Replayed all four retained binaries from `logs/test-pin-dn.log:9`, `test-new-dn.log:12`, `test-new-dncd-final.log:12`, `clippy-f41/rut-test-final.log:19`. Each passed 90/90. Same names: 29 AMD, 16 Intel, 17 nouveau, 8 component, 8 layout, 3 fuzz and 9 existing tests. The earlier `logs/verify/final-test-dn*.log` runs have 88, without two export tests. |
| Engine mutations | For each of the 11 `logs/mut-*.log` files, all 90 names matched the baseline and all failures matched `logs/mutants.json`, exit 101. The last Intel class binary was retained and replayed: 85 passed, the same five failed. The other ten are log checks, not independent rebuilds. |
| Server, `native-contexts,xen` | Replayed 33 passed, 16 ignored. `logs/srv-test-prod.log:94-195` and RPM `logs/rpmbuild.log:218-350` have the same successes. All 14 native vhost tests in that configuration were ignored. |
| Server, default features | `logs/srv-test-def.log:32-217` records 114 passed, 19 ignored. My replay confirmed 78 library, 2 frontend, 6 backing, 10 memory-entry and 3 startup passes. Two readiness tests failed with OS error 13 at `S/tests/startup.rs:170` while stopping the child. The separate vhost test run timed out. `S/tests/vhost_user.rs:787-792` ignores a kill error then waits. I did not establish the exact blocking call. The timed-out container was stopped and removed. This was not a successful 114-test replay. |

Do not call the whole tree lint-clean. The retained all-target logs show the same rutabaga failures as the bases in `rutabaga_gralloc/formats.rs:15,272,277` and `rutabaga_2d.rs:356`, depending on compiler. The Fedora 41 server base and production logs each report 15 errors. See `logs/clippy-rut-base.log:35-63`, `logs/clippy-base-new.log:29-51` and `logs/clippy-f41/{base-cd,srv-prod}.log:83-305`. The separate `logs/clippy-f41/rut-clippy-final.log` finished successfully.

| Mutant | Number of failing tests | One decisive assertion in `D/tests` |
|---|---:|---|
| amdgpu-allows-vcn-dec | 7 | `amdgpu.rs:749` |
| amdgpu-shows-vce | 1 | `amdgpu.rs:353` |
| amdgpu-raised-priority | 1 | `amdgpu.rs:840` |
| i915-allows-video-class | 5 | `i915.rs:339` |
| i915-allows-bsd-ring | 1 | `i915.rs:436` |
| i915-persistent-contexts | 2 | `i915.rs:362` |
| nouveau-allows-nvdec | 1 | `nouveau.rs:196` |
| nouveau-video-bit-not-eperm | 1 | `nouveau.rs:305` |
| nouveau-kernel-half | 2 | `nouveau.rs:754` |
| core-trusts-guest-rsp-len | 7 | `component.rs:257` |
| limits-17-jobs | 1 | `amdgpu.rs:787` |

## Track 8a: upstream INIT guard

`track8a/rutabaga-fix-double-cross-domain-init.patch:22-35` checks `self.state` before consuming a path, removing a socket UUID, allocating events or starting a worker. The combined patch SHA-256 is `0e6116089e957d06911eff08194e6e56d33e28ecec3200864a93be1292c745cd`. It passes `git apply --check` on `481477db08f02c1067011393c43551ee469a5eee`. The combined commit, both application trees and the split fix have the same tree and context file.

`X/src/cross_domain/context.rs:817-835` routes legacy, v1 and current INIT to the same `&mut self` method. The guard at lines 139-144 also covers a first initialization without a worker. A second ordinary Wayland connection already lost its path. The regression test uses a named internal socket. Without the guard, replacing the worker loses the original join handle. Replacing only the state sends `Finish` to the wrong queue (`context.rs:951-970`, `common.rs:119-135`, `worker.rs:287-348`). The guard fixes both without any wire change.

| Check | Result |
|---|---|
| Original base | `track8a/logs/full-base.log:61` records 11 passes. |
| Test only | I built a clean archive of `97f6e548616db4589d386b16f8d70a2940c7eb48` using `cargo test --frozen --offline -j 3 -p rutabaga_gfx --lib`. Only `initialize_only_once` failed: 11 passed, 1 failed, exit 101. The compositor did not report EOF at `context.rs:1079`, matching `track8a/logs/full-prefix.log:19-36`. |
| Fixed | Replayed the 1.100.1 and 1.88 binaries plus the combined and split application binaries. All four passed 12/12. `track8a/logs/loop-postfix.log:1-2` records 300/300 whole-binary runs. |
| Guard removed | Confirmed only lines 142-144 were removed. The retained mutant failed the named test on replay. The matching binary hash and EOF assertion are at `track8a/logs/mutant.log:55-68`; `loop-mutant.log:2-7` records five failures at `context.rs:1082`. |
| No channel on second INIT | The separate scratch logs show acceptance then timeout at 30 seconds before the fix, refusal and completed destroy after (`track8a/logs/scratch-drop-hang-unfixed.log:50-53`, `scratch-drop-hang-fixed.log:50-58`). This is not a committed test or a new live run. |
| 0.1.85 | `logs/verify/8a-prefix.log:106-114` and `8a-postfix.log:106-114` both fail creating the ring with `InvalidCrossDomainItemId`, before INIT. `R/src/cross_domain/context.rs:546-560` looks up an item, unlike `X/src/cross_domain/context.rs:749-764`. Do not credit the upstream test to that branch. |

### LOW X1. The test cleans up its socket only on success

`X/src/cross_domain/context.rs:1001-1003,1084-1091`. A failing EOF assertion skips unlinking the PID-based path. Use a private temporary directory or a cleanup guard. Add a bounded channel-zero regression alongside the socket test so a future change cannot protect only worker replacement.

### LOW X2. First initialization can still panic on thread-creation failure

`X/src/cross_domain/context.rs:201-216`. The pre-existing `worker_result.unwrap()` is unchanged. The new guard prevents a second spawn but does not make a failed first spawn recoverable. Map the spawn error into a `RutabagaResult` before publishing state in a separate change. Test that no worker or event handles are installed on failure.

Written with AI assistance: GPT 6.3 Astra reviewed the source, headers, binary evidence and test results. No human or hardware verification is claimed.
