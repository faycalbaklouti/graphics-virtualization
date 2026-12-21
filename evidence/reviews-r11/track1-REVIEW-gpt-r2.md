# Round 2: native DRM contexts and the upstream INIT fix

Verdict: REJECT

The AMD size check rejects a valid allocation from the shipped RADV driver. Intel can change the reported cache mode of a resource after the VMM has frozen it. I reproduced both with the committed engines and their DRM stand-ins. The ordinary 132 tests and all 73 mutation checks miss these two cases.

| Scope | Verdict | Hardware decision |
|---|---|---|
| Track 1, including the server and guest patches | REJECT | Fix the AMD size regression before the acceptance run. Fix the resource-lifetime and accounting issues before testing with untrusted workloads. |
| Track 8a v2 on upstream 0.1.90 | PASS-WITH-FINDINGS | The guard works. Two LOW items remain. Neither is on the native-only RPM's execution path. |

This is a correctness review dated 18 December 2026. I did not boot Xen, install packages, exercise a physical GPU or observe a rendered frame. The test machine's render device was virtio-pci. No result below is a claim of a live guest failure, a cross-qube compromise or compliance with all upstream GPU requirements.

## Revision and path key

I read `HANDOFF.md`, `round2/CLOSURE.md` and both Round 1 reviews. I compared the two branch tips directly, not by following the rewritten commits' parents.

| Tree | Round 1 | Round 2 code, then tests | Reviewed tree |
|---|---|---|---|
| `R` = `src/rutabaga_gfx` | `03bd3d22d71969e2455436dc8e5c08402929547d` | `6ee4ee31ed427d13c01c499c421524afb6d86262`, `6525eacd21fe83161e8eddfdbd038faefc7ae5bf` | `b5ff3cda2d00ecf5b61ad52850fade32a439c197` |
| `src/qubes-virtgpu-host` | `01e8d4046079775819388c5f9b8228443c6c0752` | `dcd180d053dbb6856c8b150a4651af777740ad76`, `5bdc56b2e8d7b0eb7398ad1fa46512234f777e60` | `a853b22bc9a87db781701deb29e5c2e447dc1cc6` |
| `X` = `track8a/rutabaga` | base `481477db08f02c1067011393c43551ee469a5eee` | `1c66dedffd247113388a06972995c56c9057a1bc`, `341b576ee7757279f897efff1df92c3ff1224365` | `7457b5734efd46bc5963ee9d0415b1d143eb6451` |

`D` = `R/src/drm_native`, `T` = `D/tests`, `S` = `src/qubes-virtgpu-host/vhost-device-gpu`, `M` = `src/mesa/full/mesa-26.2.8/src`, `P` = `round2/mesa/repo/src`. `K` denotes Linux stable v7.3.7, relative to `drivers/gpu/drm/`. I checked the relevant packaged module instructions separately. The testing VM kernel is **7.4.0-rc4-next-20261127-virtgpu-guest**, not dom0's 7.3.7.

Both branch diffs passed `git diff --check`. The four Track 1 patch files matched their manifest and the two complete `git format-patch --stdout` streams. The server's production diff from Round 1 only reformats an error attribute. Its other changes are tests. The engine therefore has to keep the existing server's response and lifetime contracts.

## Findings that prevent acceptance

### 1. HIGH: AMD compares the raw allocation request to a page-rounded blob (F-11)

`D/amdgpu.rs:787-831,1538-1550`. The engine records `r.alloc_size` before it knows the size of the GEM allocation. The new equality check takes the pending object, releases its handle and returns `EINVAL` when the two sizes differ. Mesa does pass the same number to both operations, but Linux changes one of them.

| Stage | Evidence | Size |
|---|---|---:|
| Vulkan event | `M/amd/vulkan/radv_event.c:32-67,75-82`, `radv_buffer.c:265-285` | 8 |
| AMD allocation | `M/amd/vulkan/winsys/amdgpu/radv_amdgpu_bo.c:522-569,640`, `M/amd/common/ac_linux_drm.c:904-911` | 8 |
| Guest command and blob ioctl | `M/amd/common/virtio/amdgpu_virtio_bo.c:74-83,156-188`, `M/virtio/vdrm/vdrm.c:42-62`, `vdrm_virtgpu.c:155-179` | 8 each |
| Guest driver, HOST3D | `K/virtio/virtgpu_ioctl.c:537-587`, `virtgpu_vram.c:213-226`, `virtgpu_vq.c:1539-1546` | Command unchanged, blob 4096 |
| Normal GTT or VRAM backing | `K/amd/amdgpu/amdgpu_gem.c:425-433,479-514`, `amdgpu_object.c:643-669,768-782` | 4096 |

I verified the split in the actual `26.2.8-1.fc44.gpuvirtio4` Radeon payload. `radv_create_event` passes 8 at `0x1119f8` to the call at `0x111a03`. The winsys keeps that value at `0x17a805` and stores it in the allocation request at `0x17a921`. The rounding nearby is for VA placement. `amdvgpu_bo_alloc` puts the original size into GEM_NEW at `0x297852` and passes it to the blob helper at `0x2978c5`. In the packaged `virtio-gpu.ko`, `0x20cd-0x20df` rounds and writes back the size. `0x21cb` calls the blob encoder, and `0x675f-0x6765` writes the rounded size to the wire.

I ran the same supplemental component check on both revisions. I used a mappable GTT allocation with alignment 8, flags `0x81`, then the matching HOST3D blob with the size the VM kernel sends. A whole-page request was the control.

```text
Round 1
AMD requested=4096 blob=4096 component=Ok(4096)
AMD requested=8 blob=4096 component=Ok(4096)
Round 2
AMD requested=4096 blob=4096 component=Ok(4096)
AMD requested=8 blob=4096 component=Err(ComponentError(-22))
```

This proves a component regression, not the precise Vulkan error a running guest would see. `T/amdgpu.rs:1801-1822` starts with an aligned allocation. It tests wrong blob sizes but not a correctly rounded one.

Fix: compare against the backing size, not the logical request. For ordinary GTT and VRAM, use checked page rounding or query the GEM size when the sizes differ. The existing `gem_create_info` path reads `bo_size` at `D/amdgpu.rs:956-969`. Linux supplies the backing size at `K/amd/amdgpu/amdgpu_gem.c:1071-1081`. Account separately for special domains. Keep exact bounds, overflow checks, handle cleanup and `S/src/renderer.rs:229-245,891-900`. Test 8, 4095, 4096 and 4097 bytes against their matching backing sizes and adjacent wrong sizes. Include Vulkan event creation in the AMD run.

### 2. MEDIUM: the Intel mode lock belongs to a disposable handle (MEDIUM 4, F-04)

`D/mod.rs:149-160,542-553,725-738`, `D/i915.rs:293-300,1175-1208,1383-1413,1454-1464`. The public lookup now uses the component, and a direct change after the first read is refused. But the frozen bit is on `Object`, not `Record`. Detach drops that object. Reattaching the same shared resource to the same owner constructs an unfrozen object. Its next mode change updates the surviving record.

`S/src/renderer.rs:632-655,923-995` does not unmap on detach. `R/src/rutabaga_core.rs:1156-1174,1260-1289` keeps the shareable descriptor available. I checked an 8192-byte shared, mappable Intel resource using the component's map-info hook. I read the mode, requested WC, detached and reattached the owner, requested WC again and exported the metadata.

```text
INTEL initial=1 direct=1 reattached=3 metadata=Some(3)
```

`1` is cached, `3` is WC. The probe did not create a physical mapping. The result contradicts the frozen-map contract in `R/src/rutabaga_core.rs:349-353`. `T/i915.rs:1304-1336` only covers a continuously attached object.

Fix: freeze the authoritative cache mode on the resource for its lifetime. Preserve the lock on reimport and context-ID reuse. Never overwrite a frozen record from a fresh context object. Check both `map_info` and export after detach, reattach and creator exit.

### 3. MEDIUM: AMD accounts for IBs, but not all entity-creating lookups (HIGH 1, F-02)

`D/amdgpu.rs:1161-1170,1192-1229,1361-1405`, `D/sys.rs:426-440,498-500`. The old indefinite wait at the entity cap is gone. The remaining problem is what the cap measures. A dependency or a nonzero fence wait can cause the kernel to initialize an entity for a context and ring that have no charged IB yet. The dependency path checks the IP type but does not account for its target. The wait calls the kernel without checking whether that entity already exists.

`K/amd/amdgpu/amdgpu_cs.c:433-461,1521-1541` calls `amdgpu_ctx_get_entity` on both paths. `amdgpu_ctx.c:441-471` initializes missing entries, before the fence lookup. The packaged dom0 `amdgpu.ko` has the corresponding relocations at `0x30c52` and `0x31737`, the initialization call at `0x4f055` and scheduler initialization at `0x4e850`. `T/mock.rs:575-613` records these calls but does not model that allocation. `T/amdgpu.rs:992-1044` even exercises a wait before any IB.

Fix: use a single per-context ring-accounting rule for all three operations. For fence lookups that can only refer to prior work, verify the target already has a charged ring or return the appropriate protocol result without allocating. Where creation is legitimate, reserve it before entering the kernel. Check the 8/32 caps with a stand-in that models lazy creation. I did not measure resource exhaustion.

### 4. MEDIUM: mixed-width access still invalidates the unconditional Sync argument (F-10)

`D/sys.rs:965-977,1017-1090`. Byte accesses are now atomic. The safe methods still accept arbitrary offsets for byte, 32-bit and 64-bit operations on the same mapping. Alignment and bounds do not prevent conflicting, unsynchronized, partly overlapping accesses of different widths. Rust's `std::sync::atomic` documentation, “Memory model for atomic accesses”, rules those out even if every individual operation is atomic.

`T/sys.rs:199-217` accesses bytes at 64 and words at 0. It proves the old plain-store race is gone for that pattern, not the broader `Sync` claim. Current host dispatches hold the component lock (`D/mod.rs:715-745`). I did not observe a production race.

Fix: make the synchronization requirement enforceable for all safe host callers. Serialize overlapping access inside the owner, or expose only disjoint, fixed-width regions with an enforced ownership rule. Preserve the sequence publication ordering. Test that a conflicting access cannot proceed unsynchronized, rather than deliberately executing undefined behavior.

### 5. MEDIUM: a size error now returns a different virtio status (F-11, MEDIUM 8)

`S/tests/vhost_user.rs:1906-1925` requires `ERR_INVALID_PARAMETER`. In Round 1 the exported-size check at `S/src/renderer.rs:891-900` supplied it. In Round 2 `D/amdgpu.rs:1543-1549` returns earlier. `D/mod.rs:76-77,486-499` converts the error to `ComponentError(-22)`. The `?` at `S/src/renderer.rs:867-879` and `S/src/protocol.rs:1078-1082,1339-1346` turn this into `ERR_UNSPEC`. The request decoder does not reject this HOST3D size first.

Fix: preserve the invalid-parameter response for an actual declared-size mismatch when translating the creation error. Keep unrelated errors distinct. Add a non-GPU test through the response encoder. The current test was ignored at `logs/rpmbuild.log:331`. This is a source trace, not a live failure.

### 6. MEDIUM: the resource-limit test cannot get past the new pending limit (F-06)

`S/tests/vhost_user.rs:2106-2136` requests all 65,536 GEM objects in batches of 256 before claiming even one. Batch two now fails at `D/amdgpu.rs:803-807`, before the check of the 65,536th resource. `T/amdgpu.rs:1764-1782` confirms this exact pending-object boundary. The larger test was ignored at `logs/rpmbuild.log:330`.

Fix: claim each batch before creating the next one. Keep the shared page, full resource table, extra-object refusal, unref and successful retry. Do not raise the pending limit or reduce the number of live resources tested.

### 7. MEDIUM: deferred Intel VM handle cap (C29)

`D/i915.rs:562-613`, `D/kernel.rs:83-84,115-116`, `D/sys.rs:555-587`. Neither successful VM creation nor a VM query consumes a server-side VM slot. This is not a per-process file descriptor limit. `VM_CREATE` allocates an address space and a handle. `GETPARAM(VM)` takes another reference to an existing VM and allocates a new handle, not another address space. Both persist until destroy or DRM file close.

See `K/i915/gem/i915_gem_context.c:1791-1811,1813-1909,2580-2582`. The packaged `i915.ko` calls `i915_ppgtt_create` and `__xa_alloc` at `0x66536` and `0x66598`. The GETPARAM path calls `__xa_alloc` at `0x674f7`. The unit's `LimitNOFILE` and `TasksMax` at lines 52-53 do not count these IDs.

An isolated Intel smoke run with a trusted guest can proceed. I would not sign off untrusted Intel workloads with this deferral. Cap outstanding VM IDs per DRM file across both calls. Reserve before the ioctl, release on failure or successful destroy, and clear on file close. Keep ANV's ordinary probe and setup working (`M/intel/vulkan/i915/anv_device.c:144-145,274-275,402-420`). Test both allocation paths, failure, repeated destroy and reset.

## Other findings

### 8. LOW: the Intel ioctl wrapper still relies on its caller for an engine-map invariant (F-01)

`D/i915.rs:166-174,908-934,973-982` checks the nested extensions word, record stride and maximum size. `D/sys.rs:726-738,752-792` checks the engine buffer's minimum and declared length but not its nested extensions word. Linux reads that word at `K/i915/gem/i915_gem_context.c:798-802`. `D/kernel.rs:139-142` permits a raw byte vector. The current caller protects the guest path. The wrapper's independent safety argument is incomplete.

Fix: use a shared structural validator or a validated engine-map type at the safe boundary. Add a direct negative control at `T/sys.rs:43-96` for a nonempty nested chain. Keep the `/dev/null` positive control.

### 9. LOW: synchronous AMD submit can still wait for an unpublished sequence (HIGH 1)

`D/amdgpu.rs:1058-1065,1220-1228` sets the asynchronous error on entity exhaustion and returns an error. `D/context.rs:303-305,326` then skips sequence publication. The server can still complete the virtio fence at `S/src/device.rs:847-909`. The optional synchronous Mesa submit waits for the sequence too (`M/amd/common/virtio/amdgpu_virtio.c:245,409-419`, `M/virtio/vdrm/vdrm.c:194-199`). That wait has no timeout. A later command could advance the sequence, but none is guaranteed. This is not the default: `amdgpu_virtio_device.c:194` defaults the debug mask to zero.

Fix: give a well-formed, capacity-refused synchronous command a defined error completion and sequence publication, without accepting invalid framing or losing the asynchronous error. Test a refusal with no subsequent command.

### 10. LOW: the nouveau exit probe races the last owner (MEDIUM 3, LOW 12)

`D/nouveau.rs:715-726,832-869,2387-2395,2409-2410`. The thread signals after dropping its own reference. That is not a guarantee that `Closing` or the qube has dropped its reference. The probe immediately requires `Weak::upgrade()` to fail. Outside the two reaper-lifetime mutants, 15 recorded logs contain 16 additional exit-test failures. Examples: `logs/mut/c24-amdgpu-wide-blob-id.log:158-159` and `logs/mut/c8-i915-any-exec-flag.log:160-166`.

Both tests passed together 64/64 times on my freshly built clean binary. The full suite passed 32/32 repeats with eight test threads. The code admits the race, but I did not reproduce a persistent production leak or establish that every recorded failure has the same cause.

Fix: signal final release from the last owner or wait separately, with a deadline, for thread exit and final reference release. Report failures outside the intended mutation separately. Do not drop the last-reference assertion.

### 11. LOW: two server test oracles remain weak (MEDIUM 8)

`S/tests/vhost_user.rs:1281-1303` samples the server's mappings immediately after reset. Context drop can still be pending on the closer (`D/mod.rs:873-894`, `D/limits.rs:327-341,363-384`). Keep the immediate no-new-requests assertion, then check for release with a bounded quiescence wait.

`S/tests/vhost_user.rs:1933-1953` no longer checks an obsolete log message. Successful creation does not alone prove that no export was attempted. `D/mod.rs:524-534` can discard an export error for an opaque object. Check the attempted PRIME calls for a flags-zero blob and a shareable control. Count attempts before an injected error, unlike `T/mock.rs:390-393`.

### 12. LOW: a misspelled mutant selection can succeed with no work (LOW 12)

`logs/mutants-r2.py:477-493,497-512` filters by name without rejecting unknown names. An empty selection can produce `0/0` and replace the results file. At lines 455-459 a race warning and the string `SharedMemory` anywhere in the log suffice, even if unrelated. Reject unknown, empty or duplicate selections before opening the ledger. For the sanitizer, require the relevant access stacks in the same report. These gaps did not invalidate the full run I checked.

### 13. NIT: the package and handoff overstate the result

`rpm/build/SPECS/qubes-virtgpu-dom0.spec:1,12,164,239-241` still describes the package as `r11-pre1`. I confirmed the stale text with `rpm -qp --qf '%{DESCRIPTION}'`. Correct the spec template before the next build. The carried `qubes-virtgpu-host@.service:10-11,50-53,83` still describes an AMD-only device and one thread per channel. Update its source when renewing the carried files, not the recorded RPM. Replace the blanket closure claim at `HANDOFF.md:6-9` with the open items and the scope of each test.

## Round 1 disposition

Numbers in the last column refer to the findings above. “Fixed” describes the reviewed code path, not hardware validation.

| Original review | Round 2 decision | Evidence |
|---|---|---|
| HIGH 1 | Original worker deadlock fixed. Remaining accounting and optional sync issues: 3, 9. | `D/limits.rs:244-324,371-383`, `D/amdgpu.rs:1192-1287`. Whole-request reservation, independent freeing work, deadline and rollback before submission. An ioctl error may follow kernel allocation, so retaining that charge is justified. `T/amdgpu.rs:1581-1746`. |
| HIGH 2 | Fixed for queued and in-flight frees. | `D/nouveau.rs:628-664,752-793,832-868`. File-free completions. `T/nouveau.rs:1154-1193`, `T/mock.rs:910-923` observe the final owner and thread, not just counts. |
| MEDIUM 3 | Runtime lifetime fixed. Probe issue 10. | `D/nouveau.rs:736-748,808-825,1396-1402,2357-2367`. Exit requires an empty queue, dropped qube and no owed close. `T/nouveau.rs:1199-1247`. |
| MEDIUM 4 | Ordinary first map fixed. Reattachment not fixed: 2. | `R/src/rutabaga_core.rs:1116-1130`, `S/src/renderer.rs:944-975`, `P/intel/dev/virtio/i915_virtio_ccmd.c:502-516`. |
| MEDIUM 5 | Fixed. Only ENOTTY means no sync file. | `D/mod.rs:665-689`, `D/sys.rs:138-145`, `T/amdgpu.rs:1939-1971`. Operational errors drop the partial descriptor. The stand-in returns an eventfd, not a kernel sync file. |
| MEDIUM 6 | Transient poll failure fixed, not a guarantee of recovery from a permanent failure. | `D/fence.rs:236-255,264-318,399-414`. EINTR retries, other poll errors back off to 100 ms. `T/amdgpu.rs:1978-1995` injects three failures and checks retirement. |
| MEDIUM 7 | Fixed in the guest patch only. | `P/amd/common/virtio/amdgpu_virtio.c:474-485` assigns the header before `M/virtio/vdrm/vdrm.c:66-86` sets `rsp_off`. The existing guest RPM was not rebuilt. |
| MEDIUM 8 | Four GFX controls corrected. Other GPU-test failures: 5, 6, 11. | `S/tests/vhost_user.rs:699-732,893-907,1303,1660-1674,1683-1718,1729-1742`. Query 2, GFX 0, four output bytes. `D/amdgpu.rs:229-261,743-784` and `K/amd/amdgpu/amdgpu_kms.c:594-598,695-702` agree. |
| LOW 9 | Fixed. | `D/uapi.rs:324,430`, `D/i915.rs:139,1222`, `T/layout.rs:607-620,676,696,1326-1328`. Both alignments and signed busy were mutation-tested. |
| LOW 10 | Fixed, including GETPARAM. | `D/i915.rs:562-577,936-941`, `T/i915.rs:389-424,1068-1089`. |
| LOW 11 | Fixed before allocation and at consumption. | `D/amdgpu.rs:791-806,1520-1522`, `D/context.rs:191-209`, `T/amdgpu.rs:1786-1797`. |
| LOW 12 | Main coverage corrections verified. See 10, 12. | `T/amdgpu.rs:1418-1445`, `T/i915.rs:860-891`, `T/nouveau.rs:945-976`, `T/mock.rs:1321-1327,1394-1396`. Every declared byte length, three fills, outer padding to four. These are no-panic checks, not blanket rejection. `T/fuzz.rs:172-236,513-546,637-649` uses per-context maps and an independent class check. |
| X1 | Partial. | The two new tests work, but timeout cleanup is incomplete. See Track 8a below. |
| X2 | Deferred, still LOW. | Upstream only in this review. See Track 8a below. |

| Second review | Round 2 decision | Evidence |
|---|---|---|
| F-01 | Original caller fixed. Wrapper follow-up 8. | `D/i915.rs:870-1009`, `D/sys.rs:726-795`, `T/i915.rs:991-1033`, `T/sys.rs:43-96`. SETPARAM identity, reserved words, context ID, scalar size, SSEU and buffers checked. |
| F-02 | Wait fixed, accounting incomplete: 3. | `D/amdgpu.rs:213-223,1161-1229`, `D/limits.rs:244-287`. GFX 1 and DMA 2 match `K/amd/amdgpu/amdgpu_ctx.c:35-39`. |
| F-03 | Meets the actual Track 2 contract, not unconditional read-only access. | `D/sys.rs:159-161,265-275`, `D/context.rs:35-45`, `D/mod.rs:666-687,801-804`, `T/amdgpu.rs:1856-1887`. Read-only requests use CLOEXEC. Mappable creation asks for RW. PRIME can reuse the first file, so metadata reports actual access. See `K/drm_prime.c:431-466,510-548`. |
| F-04 | Public export gate fixed. Scope differs for in-qube imports. See 2. | `D/mod.rs:620-665,750-825`. Track 2 `../track2-zerocopy-dmabuf/DESIGN.md:178-195` allows SHAREABLE or CROSS_DEVICE. AMD successful metadata enables lazy internal sharing, not public export. Nouveau uses its domain rule, not a universal flag requirement (`D/nouveau.rs:1476-1481,2170-2197`, r10 `nouveau_bo.c:297-363`). |
| F-05 | Fixed. | `D/nouveau.rs:652-664,761-793,844-867,1190-1218,2387-2395`. The two c5 controls catch both file retention and redundant frees. |
| F-06 | Four pending-object paths capped. New mismatch with server test: 6. | `D/context.rs:28,197-199`, `D/amdgpu.rs:803`, `D/i915.rs:754,783`, `D/nouveau.rs:1441`. This is an object count, not a byte quota. |
| F-07 | Fence and extension flags fixed. | `D/i915.rs:144-151,1091-1106`, `D/sys.rs:817-869`, `T/i915.rs:1039-1063`, `T/sys.rs:146-169`. The host adds its own output fence only. Mesa separates syncobjs at `M/intel/dev/virtio/i915_virtio_ccmd_execbuf.c:70-105,121-178`. |
| F-08 | Fixed. | `D/i915.rs:565-577,937-941`. Signed comparison on SET only. Linux checks the lower bound at `K/i915/gem/i915_gem_context.c:173-192`. |
| F-09 | Flag parsing and domain checks fixed. End-to-end UUID support not shown. | `D/nouveau.rs:2123-2159`, `T/nouveau.rs:1087-1117`, `S/src/renderer.rs:85-87`. `S/src/device.rs:1085-1098` does not offer resource UUID. Linux checks it at `K/virtio/virtgpu_ioctl.c:499-501,600-603`. SHAREABLE remains distinct. |
| F-10 | Plain-store race fixed. Safe API incomplete: 4. | `D/context.rs:310-327`, `D/sys.rs:1021-1102`. Body, then length, then SeqCst sequence swap. |
| F-11 | Rejects mismatches and frees handles, but regresses valid buffers: 1, 5. | `D/amdgpu.rs:1538-1550`, `T/amdgpu.rs:1801-1822`. |
| F-12 | Fixed. Only GET_STABLE_PSTATE reaches the kernel. | `D/amdgpu.rs:1313-1358`, `T/amdgpu.rs:905-986`. SET returns EPERM and the other operations EINVAL. |
| F-13 | Fixed. | `D/i915.rs:692-741`, `T/i915.rs:1144-1152`. A grown second reply becomes a negative item length, not an invalid slice. |
| F-14 | Default context restrictions narrowed for Mesa. Not a blanket ban. | `D/i915.rs:500-508,562-592,1077-1088`. Destroy, reset stats and exec reject zero. Nonpositive priority SET and scalar GETs remain possible, including priority and recoverable GETs. See `M/intel/dev/i915/intel_device_info.c:615`, `M/intel/vulkan/i915/anv_device.c:64,144`. |
| F-15 | Three original changes verified. See 8 for the nested field. | `D/uapi.rs:182-194`, `D/sys.rs:119-135,528-535,608-648,659-721,764-787`. No `Plain` for pointer-bearing sync info. Absent query buffer requires zero length. Both chains link in reverse after their payload writes. |
| F-16 | Fixed for transient errors. | `D/fence.rs:285-305`. The c14 mutant fails on the missing fence at `T/amdgpu.rs:1993`. |
| F-17 | Fixed. | `D/i915.rs:334-351,758-760,844-846,1398-1412,1483-1489`, `T/i915.rs:1158-1192`. Two imports of one handle close it exactly once. |
| F-18 | Code corrections verified. Package remains unsigned, comment retained. | `D/amdgpu.rs:791-806,911-920,1143-1146` covers wide IDs, metadata and duplicate fences. `D/nouveau.rs:462-482,1462-1482,2357-2359` covers the default versus override, push conversion, rounded quota and conditional close. `T/nouveau.rs:1252-1285`. See 13. |
| F-19 | Both regressions are now committed. Timeout cleanup remains partial. | `X/src/cross_domain/context.rs:1006-1036,1104-1162`. |

## Independent checks

### ABI and guest drivers

I rebuilt `T/testdata/layout.c` under Fedora 41 with GCC 14.3.1, `-std=gnu11 -O2 -Wall -Wextra -Werror`, r10-rc5's DRM, UAPI and protocol headers, and libdrm 2.4.124. Output was byte-identical to the committed fixture, SHA-256 `8e7aaf8eeb644e2c1611f0161269cc9ee308a92bd604d8fb39d2151dbe3e7cd1`. This covers 129 structure rows, 523 field rows, 264 constants and 15 serialized C records.

The nine layout tests passed in a fresh build. My independent parse matched all 129 named fields in 41 wire records. Wire records use explicit byte offsets, not the layout of Rust structs. `T/layout.rs:607-749` checks 48 typed kernel layouts and 178 named fields, plus the separate ZCULL size. The AMD context and VM inputs now have size/alignment 16/8 and 8/8. Intel busy is signed at wire offset 12, unsigned in the kernel struct at 4. `T/layout.rs:752-867` checked 50 fixed request words: 8 write, 2 read, 40 read/write. The fixture also contains two requests not used by this engine.

This is exactness against the pinned headers on little-endian x86-64, not every newer kernel struct. The Round 1 AMD GEM_VA and GEM_OP prefix differences remain. The dynamic NVIF word is not one of the 50 fixed requests. I also checked the new Intel exec flag constants against `drm-uapi/i915_drm.h:1444-1549`. Nine are outside the fixture. The two masks are not literally identical: Mesa line 75 shifts the already shifted BSD mask again. I found no resulting difference for the render and copy paths in scope. Do not add video flags to chase that difference.

Both patches applied in check mode to the complete 26.2.8 release. Their hunks match guest commits `9bdcb374011fe4adb63d16a3976853887ef6d4ee` and `f50b34b198b4a34381f73b0a99a3ca438b454da6`. The two originals match the source tarball. Fedora 41 reproduced the same three missing libdrm declarations on AMD, before and after. On Fedora 44 with GCC 16.2.1 and libdrm-devel 2.4.134 I compiled **all four objects**, using the generated headers and include definitions of `round2/mesa/check-patches.sh`, with `-std=gnu11 -O1 -fno-inline -g0 -c`.

The AMD header assignment precedes allocation. The Intel object now passes `1` rather than `0` to `vdrm_send_req`. This flushes and waits before mapping (`M/virtio/vdrm/vdrm.c:136-164`, `M/intel/vulkan/i915/anv_kmd_backend.c:163-190`, `M/gallium/drivers/iris/i915/iris_kmd_backend.c:201-226`). I did not link a new Mesa RPM or test a VMID reservation on a GPU.

For the size and cache probes I used temporary test entry points in separate memory-backed exports. The engine and mock source digests matched the reviewed Git blobs. The test module declarations matched each original revision. The probes are observations outside the 132-test count. In particular, the size probe does not model a kernel export or measure the size of a real GEM allocation.

### Engine, sanitizer and mutations

| Check | Result |
|---|---|
| `cargo test --offline --frozen --lib --no-default-features --features drm_native -- --test-threads=8` | Fresh Rust 1.100.1 build: 132 passed. Also 32 complete repeats with no failures. The 1.88.0, 1.91.1 and 1.100.1 recorded suites have the same names: 123 engine and 9 existing tests. |
| Ordinary mutants | Rebuilt 72 in two independent disposable shards. Clean baseline in each. I used the runner's original edits, cleaned `rutabaga_gfx` before each build, required a new compilation, all 132 names, exit 101 and a declared failing test. Both shards passed 36/36. |
| Sanitizer mutant | Replayed the retained fixed and c11 binaries. The negative control reported the one-byte `SharedMemory::read` versus `SharedMemory::write` / `write_volatile` race. The fixed test passed with the documented harness suppression. |
| Final ledger | **73/73 supported**, 11 original and 62 new. The 72 ordinary raw logs each match the clean case roster, named failures and `logs/mutants-r2.json`. The c11 stack is at `logs/mut/c11-shmem-plain-stores.log:16-20,46-49,92`. |

The earlier `logs/mutants-r2-full.json` is not the final ledger. It recorded a busy-field build error and a response-length failure outside its then-named tests. Both final mutants compiled and failed on the intended assertions in my replays. The run does not prove every changed line or every guest or server path has a mutant.

ThreadSanitizer scope matters. The clean result in `logs/r2-tsan-final.log` is one test, 131 filtered out. `logs/tsan.supp:1-3` names `std::sync::mpmc`. My default sandbox often could not start TSan because of address placement. I did not disable ASLR or loosen the sandbox. A fresh fixed-address build reached an unsuppressed eight-byte report. I then classified a fixed 16 launches of each archived configuration:

| Configuration | Failed before test | Reached test |
|---|---:|---|
| Fixed, no suppression | 13 | 3 reports in the standard test harness's `Channel<CompletedTest>` |
| Fixed, recorded suppression | 12 | 4 passed |
| Plain-store mutant, recorded suppression | 15 | 1 reported the expected one-byte race |

I counted no startup failure as a pass or a killed mutant. The suppressed fixed/mutant comparison is a replay of the retained binaries, not a claim that an unsuppressed build is clean. The sample does not cover overlapping widths or whole-server races.

### RPM and server

I verified all four RPM digests against `HANDOFF.md:50-55`, matched all ten SRPM members to the staged inputs, and byte-compared the four source archives against `git archive` followed by `gzip -n -9`. That includes vhost `4fd62125180073a6b5145d5e454c50a16e365601` and vm-memory `b4b5a636635d565996852b0e787e478a52072824`. All twelve carried-file checksums matched. This is an unsigned lab candidate.

| Artifact | SHA-256 |
|---|---|
| `qubes-virtgpu-dom0-0^20261218.1642-1.r11pre2.virtgpulab1.fc41.x86_64.rpm` | `775eefbfcda1b755576ecc4892bc9b6c9c859117b16676d39b36935c0448448d` |
| Corresponding SRPM | `2fc81d795c1917579703daa6cf813de8f1e21c5b4eab15f70265c5fab5e499a2` |
| `/usr/bin/qubes-virtgpu-host`, supplied and independently rebuilt | `d6a0899c49d511b203ecfd54bc4a88ff4517803ddb7d96b5a2c69c4f16bd3b8a` |
| `libvulkan_radeon.so` from the gpuvirtio4 RPM | `62c3e8c927842d8d69514a77613b2421426ffd834512b24d03833e5428f269cd` |
| `virtio-gpu.ko` from the VM kernel's `modules.img` | `7ae8cfd10a62a67ac36418777db16880c8f5e0deca89648a070686fd66357605` |

I rebuilt from the SRPM contents in the Fedora 41 RPM image as `mockbuild`, offline, in disposable memory with three build CPUs and Rust 1.91.1. The extracted executable was byte-identical, not merely the same version. `readelf -dW` showed only libgcc_s, libc and the loader, with no RPATH or RUNPATH. `ldd` and `--help` worked. No legacy renderer symbols in 116 dynamic entries or 5,898 matching debuginfo entries. There were 223 `drm_native` symbols. Both ELF files had build ID `372a1949e6734e4c27d71cf000fe7fcfa68d81d4`. No libvirglrenderer dependency or implementation found.

`%check` ran the release tests with `--no-default-features --features native-contexts,xen`. The fresh build matched `logs/rpmbuild.log:192-218,251-350,389-402`: **33 passed, 16 ignored**, including all 14 native vhost tests. The build emitted the same debug auto-load warning, not a test failure. I did not run any ignored hardware tests.

The separate default-feature log `logs/r2-srv-test-def.log:27-212` records 114 passed, 19 ignored. My unprivileged Fedora 41 replay from the vendored sources gave **112 passed, 2 failed, 19 ignored** across targets. That includes the separate vhost target, 13 passed and 15 ignored. `ready_once_the_socket_accepts_connections` and `ready_through_an_abstract_notification_socket` both reached `child.kill().unwrap()` at `S/tests/startup.rs:170` and failed with OS error 13. This file is unchanged. The edit to `S/tests/vhost_user.rs:800-808` avoids waiting after a failed kill in a different helper. It does not fix these two failures. Recheck them in the normal test environment before claiming an independent 114/114.

The recorded engine lint succeeded on Fedora 41. The pinned and newer all-target lint runs still fail in unchanged files (`logs/r2-clippy-pin.log:18-46`, `logs/r2-clippy-new.log:2-26`). The server lint also fails (`logs/r2-srv-clippy.log:172-216`). I did not treat the tree as lint-clean. For the existing guest and dom0 driver packages I checked file digests, not signatures. The local RPM database reported `NOKEY`.

## Track 8a v2

The mailed series and combined patch match their exported commits byte for byte. Both individual patches passed `git apply --check` against their respective parents. The one-commit patch passed against the upstream base. Combined commit `1539653e4c1f3342b4158afff1910e9cabcc1ae0` has the same tree as the series.

`X/src/cross_domain/context.rs:139-145,817-835` rejects another INIT before taking a path, consuming an internal socket or replacing worker state. All three supported request sizes use that method. Drop now addresses the original queue and worker (`context.rs:951-970`, `common.rs:119-135`, `worker.rs:287-348`). No ABI change. The tests cover the internal-socket and no-channel cases, not a separate execution of every legacy encoding.

| Clean archive, `cargo test --offline --frozen -p rutabaga_gfx --lib` | Result |
|---|---|
| Tests without guard, `203b88b2c0b13a8648b93a0adbd5a5f42cd14b60` | 11 passed, 2 failed, exit 101. Compositor did not reach EOF at line 1133. No-channel destroy timed out at line 1155 after 30 seconds. Only the six guard/comment lines differ from the fixed tree. |
| Series tip | 13 passed, 0 failed, no leftover test directory. The fixed-only 11 passes and the 1.88.0 series 13 passes are also recorded in `track8a/logs/v2/fix-full.log:20` and `series-full-1.88.log:22`. |

### X1. LOW: the timeout path still leaves the directory behind

`X/src/cross_domain/context.rs:1006-1036,1147-1162`. The private directory and drop guard fix normal unwinding. In the no-channel case the thread that owns the guard can block in `drop(init.rutabaga)`. The parent times out, but the blocked thread cannot run the guard. My test-only build left `rutabaga-cross-domain-no-channel-1613` inside the disposable filesystem. Keep the guard in the parent and pass the worker its socket path. Join a completed worker, and check cleanup on the timed-out control too. This does not invalidate the INIT guard.

### X2. LOW: first worker creation still unwraps the spawn result

The upstream base at `src/cross_domain/context.rs:207` and v2 at `X/src/cross_domain/context.rs:201-216` both unwrap. This is an existing first-initialization failure path. Handle the spawn error before installing worker state in a separate upstream change. Test failed spawn and define whether a consumed connection can be retried. The duplicate-INIT guard is not a general retry fix.

This deferral does **not** gate native-only GPU testing. The RPM uses 0.1.85 with cross-domain disabled (`S/Cargo.toml:16-18,26`, spec lines 195 and 213). Its separate source at `R/src/cross_domain/context.rs:199` is unchanged. Do not count the upstream test as a backport or as a result on the native RPM.

Written with AI assistance: GPT 6.3 Astra performed the independent source review, binary comparisons and isolated test replays. No human or live GPU verification is claimed.
