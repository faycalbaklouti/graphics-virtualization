# Round 3: native DRM contexts and Track 8a v3

Verdict: REJECT

One acquired shared-page guard can still be shared between host threads. The lock excludes another acquisition, but not another user of the same guard. Rust 1.88 accepted that use. This leaves Round 2 #4 open even though all eight sanitizer runs passed.

| Scope | Decision |
|---|---|
| Track 1, including the r11pre3 server | REJECT. Fix the guard contract before accepting this tree. The original AMD allocation regression is fixed. I also found a stale GPU startup test and limits in the evidence checks. |
| Track 8a v3 | PASS-WITH-FINDINGS. The duplicate-INIT fix and X1 pass. X2 is an existing first-initialization failure path, separate from this patch and absent from the native-only RPM. |

Review date: 21 December 2026. I compared the commits, replayed retained binaries and verified the recorded evidence. I did not install the RPM, boot Xen or Qubes, use a physical GPU, or run a Mesa guest. No production race, guest failure or cross-qube impact is claimed.

## Findings

### MEDIUM, blocking: #4 still permits concurrent use of a single guard

`D/sys.rs:969-986,1031-1053,1088-1184`. `SharedMemory` is explicitly `Sync`. `ShmemAccess` contains `&SharedMemory` and `MutexGuard<'_, ()>`. Both fields are `Sync`, so the guard is too. Its methods, including `write`, `store_u32`, `store_u64` and `swap_u32`, take `&self`.

One thread can acquire the lock and lend a shared reference to the guard to a scoped thread. Neither thread needs to acquire the lock again. The API then permits overlapping, differently sized atomic accesses with a write and no ordering between the two threads. Rust's `std::sync::atomic` documentation, “Memory model for atomic accesses”, forbids that combination. Being unable to move the guard does not prevent lending it.

I type-checked the committed declarations at `D/sys.rs:973-986,1089-1092` with the retained Rust 1.88.0 compiler. I used stdin and `--edition=2021 --crate-type=lib --emit=mir=-`, not a modified checkout.

| Compile-only check | Result |
|---|---|
| Require `ShmemAccess<'static>: Sync` | Accepted, exit 0 |
| Require `&'static ShmemAccess<'static>: Send` | Accepted, exit 0 |
| Require `ShmemAccess<'static>: Send` | Rejected, exit 1, E0277 on `MutexGuard<'static, ()>` |
| Include the real `lock()` and accessor bodies. Borrow one local guard in `thread::scope`, with a child reading a word and the parent reading a double word. | Accepted, exit 0. The emitted MIR contains both calls. No `'static` borrow was needed. |

These were type checks, not a race experiment. The isolated excerpts emitted dead-code warnings. I executed no conflicting accesses. The reviewed callers use local guards. `D/context.rs:319-345` takes the lock after the handler and publishes the body, length and sequence in that order.

`T/sys.rs:214-254` tests two independent lock acquisitions. `c28` breaks that exclusion. `c11` additionally replaces byte stores. Neither tests sharing a guard that is already held. Make the access guard non-`Sync`, or require exclusive access for every operation that can write. Add a compile-time regression check against the real type or borrowing API. Keep the contention tests and publication order.

### MEDIUM, test: the ignored startup failure case still assumes virglrenderer

`S/tests/startup.rs:53-77,111-127` bind-mounts the same working AMD device as `renderD128` and then `renderD200`. It expects the first server to listen and the second to exit 1 without a socket. This file is identical to the server base. The second expectation relied on the old renderer searching a limited range of device names.

`S/src/lib.rs:277-283` opens the requested device. `S/src/render_node.rs:106-136` checks the `renderD` prefix and device number, not a numeric suffix range. `S/src/renderer.rs:389-399,414-452` supplies `/proc/self/fd/N`. `rutabaga_core.rs:1515-1539,1607-1621` selects `DrmNative`, and `D/mod.rs:248-253,263-323` opens that descriptor path and probes the driver. Renaming the same node supplies no reason for the second startup to fail.

This is a source-level prediction, not a failed GPU run. The test was ignored in both feature sets and in `%check`. Keep the working-device control. Test an actual renderer initialization failure before the listener starts, not failure to rediscover a device by name. Do not add a filename restriction to production to satisfy the test.

### LOW: #12 rejects bad selectors but does not verify both access stacks

`L/mutants-r3.py:580-585` separates reports and drops the summary. It then searches the entire remaining text for both substrings. In a read-only replay of `races()` on each real log, removing the header, removing either access, using the old frame names, splitting the accesses across two reports, or passing empty input all returned false. Two more negative controls returned **true**: both names in one access stack, and the second name only in the thread-creation trace. I changed only strings in memory.

Match frame lines in the two distinct conflicting access sections of one report, in either order. Stop before thread-creation or allocation traces. Require the intended test and sanitizer termination. This defect does not invalidate the retained `c11` result: both real access stacks match independently.

`L/mutants-r3.py:588-624,682-687` separates a selected run's JSON but not its raw logs. A valid selected run opens the full run's `mut/<name>.log` for writing. Keep selected logs separate too. The general kill rule accepts any nonzero status except 124 after a named failure and a build/start marker. It does not require a complete ordinary test summary or the expected exit code. The two retained runs do have the expected outcomes.

### LOW, evidence: 931 matching C rows are not 931 independent Rust assertions

The fresh and retained C probes both reproduce the entire fixture. The Rust reader parses all rows, but its tests request selected keys. I counted distinct keys referenced by the wire declarations, kernel macros, explicit lookups and test tables in `T/layout.rs`. A lookup may check only part of a row, such as an offset.

| Fixture key | Rows reproduced | Distinct keys looked up |
|---|---:|---:|
| Structure | 129 | 116 |
| Field | 523 | 479 |
| Constant | 264 | 235 |
| Serialized C record | 15 | 15 |
| Total | 931 | 845 |

The distinction matters for #3. `T/layout.rs:466-467` checks the size of `drm_amdgpu_cs_chunk_dep` and the offset of `ip_type`. It does not check the four other field offsets used by the new logic. I checked the C output at `T/testdata/layout-c.txt:534-539`: size 24, `ip_instance` 4, `ring` 8, `ctx_id` 12 and `handle` 16. They match `D/amdgpu.rs:1190-1196,1259-1272`. Add those comparisons so the Rust test catches drift. I found no mismatch in these values.

## Round 2 dispositions

Paths are relative to the review directory. `D` is `src/rutabaga_gfx/src/drm_native`, `T` is `D/tests`, `S` is `src/qubes-virtgpu-host/vhost-device-gpu`, `X` is `track8a/rutabaga/src/cross_domain`, `L` is `logs/r3`. `rutabaga_core.rs` is in `src/rutabaga_gfx/src`. Mutant names below are prefixes in `L/mutants-r3.json`.

| Finding | Result and evidence |
|---|---|
| 1 HIGH, AMD blob rounding | Fixed for the reviewed 4 KiB GTT/VRAM path. `D/amdgpu.rs:796-850` keeps the original ioctl request and records a checked page multiple. Rounding overflow returns EINVAL before allocation. `:1620-1659` consumes the object and releases its handle on mismatch. `T/amdgpu.rs:1858-1878,2059-2106` checks cleanup and 8, 4095, 4096 and 4097 bytes, including adjacent wrong sizes and a stand-in export. `c18`, `c25`. The positive test uses 4096 alignment and a shareable blob, not RADV's exact mappable event. |
| 2 MEDIUM, Intel map stability | Fixed after the VMM's first read and on creator exit. The resource record survives detach. The component lock serializes lookup, updates and creator removal. `D/mod.rs:554-576,645-658,735-755,845-847,890-906`. An imported object can have its own local mode, but cannot overwrite a frozen record. `rutabaga_core.rs:1116-1130` prefers the component. `T/i915.rs:1309-1341,1371-1416` checks reattachment, export, creator-ID reuse and an unread resource. `c12`, `c26`, `c35`. |
| 3 MEDIUM, AMD entities | Original lookup gap fixed. `D/amdgpu.rs:1186-1245,1253-1354,1427-1494` validates rings and accounts for new IB rings together. Only charged or same-submit reserved rings reach dependency lookup. On unused rings the null/latest dependencies are omitted; other fences are refused. Waits answer locally. Pre-ioctl failures roll back, while an entered ioctl can have created entities even on failure. `D/limits.rs:244-323` retains the 8/32 caps. `T/mock.rs:630-687`, `T/amdgpu.rs:1630-1802,2111-2188`, `c2`, `c27`. |
| 4 MEDIUM, shared memory | Open. The lock works for independent acquisitions, not shared references to the same guard. See the compiler evidence above. |
| 5 MEDIUM, blob status | Fixed for `CheckedRange`. Mismatches free the object in `D/amdgpu.rs:1625-1634`, `D/i915.rs:1379-1386` and `D/nouveau.rs:2152-2158`. `D/mod.rs:502-509` distinguishes `BlobError::Size`. `S/src/renderer.rs:230-235,877-890` translates it to `ErrInvalidParameter`. `S/src/protocol.rs:1217-1224,1321,1329-1347` encodes that type. Other component errors remain unspecified. The new test at `renderer.rs:1058` checks `get_type()`, not encoded bytes or the call site. `c29` covers the engine and helper separately. The GPU test did not run. |
| 6 MEDIUM, resource cap | Batch ordering fixed. I enumerated `S/tests/vhost_user.rs:2134-2192`: 256 batches, peak 256 pending, 65,535 claimed objects plus shared page 1. Only 65,537 is pending at refusal. `S/src/renderer.rs:846-852` refuses before consuming it. Unref of 2 makes the retry possible. The 14,336-byte command body fits; both ring indices wrap explicitly at `:296,330`. This is a schedule check, not a GPU run. The test raises its descriptor limit and requires a hard limit of at least 140,000. The carried unit sets 65,536. |
| 7 MEDIUM, i915 VM IDs | Fixed per open DRM file. `D/i915.rs:574-581,607-651,1322-1331` checks both creation and GETPARAM(VM) before calling the driver. Only success adds an ID or removes one on destroy. Both calls use the same set under the component lock. The kernel returns 32-bit IDs. `D/sys.rs:219-226` reopens the device for each context. `T/i915.rs:1424-1470` checks the context-zero probe, failed create, mixed cap, no calls at capacity, repeated destroy, refill and an independent file. Four `c30` mutants. No live reset with 64 Intel IDs was tested. |
| 8 LOW, engine-map boundary | Fixed. `D/uapi.rs:636-648` checks 8 to 128 bytes, complete four-byte entries and a zero extensions word. Both `D/i915.rs:1010-1019` and `D/sys.rs:729-799` check the structure. The wrapper also checks the declared length. `T/sys.rs:43-110` distinguishes EINVAL from the `/dev/null` ENOTTY control. `T/i915.rs:347-387`, both `c31` mutants. |
| 9 LOW, synchronous AMD refusal | Fixed for a valid capacity refusal. `D/amdgpu.rs:1076-1094,1284-1354` returns a response with negative errno and increments the asynchronous error count. `D/context.rs:319-345` publishes the sequence. Invalid framing still stops dispatch. `T/mock.rs:1456-1493` reads the actual shared word. `T/amdgpu.rs:2195-2211` checks it before any later command, then checks an invalid submission. `c32`. |
| 10 LOW, nouveau probe | Fixed. `D/nouveau.rs:689-707,736-749,2433-2453,2475-2495` signals worker completion and final release separately. Both waits share one deadline and the weak-reference check remains. `T/nouveau.rs:1200-1248` covers an empty queue and a close still owed. Only the two `c6` controls failed these tests in either mutation run. |
| 11 LOW, server oracles | Substantively fixed. Reset retains the immediate no-request checks, waits up to 10 seconds for release, then reuses the IDs and checks a GFX answer. `S/tests/vhost_user.rs:735-767,1308-1336,1964-2002`. The descriptor test compares a private object with a shareable control. It counts retained descriptors, not attempts. The comment at `:1984-1985` still overstates what success proves: `D/mod.rs:542-545` can discard an export error. `T/mock.rs:430-435` records attempts before failure injection. `T/amdgpu.rs:2216-2248` and `c33` supply the missing attempt check. Both hardware tests remain ignored. |
| 12 LOW, mutant runner | Partly fixed. Unknown, empty-string, duplicate and mixed valid/unknown selections returned 2 in an isolated replay of `L/mutants-r3.py:627-638`. A single valid name selected one; no arguments selected all 91 by design. The retained selector files and `mutants-r3-check-run2.out` agree. The access matcher and raw-log isolation remain incomplete. |
| 13 NIT, package and handoff | Partly fixed. The RPM description correctly names pre3. The handoff lists open items. The older changelog entries and carried unit comments remain inaccurate. See below. |
| X1 LOW, timeout cleanup | Fixed. The parent owns the directory, passes only a path to the worker, joins on success, drops the directory and checks absence before asserting the timeout result. `X/context.rs:1007-1021,1147-1172`. Both controls leave zero entries. |
| X2 LOW, first spawn | Deferred, unchanged from upstream `context.rs:207`. `X/context.rs:201-216` still unwraps the first worker spawn. Handle that failure separately. It does not weaken the duplicate-INIT guard. |

Two scope limits are worth keeping explicit. The Intel freeze is a contract from the first VMM read or creator exit, not from the first guest request. Reimport constructs a fresh local object (`D/i915.rs:295-303,1212-1247,1425-1448`). Also, a zero-sized HOST3D blob takes the earlier generic EINVAL path at `D/mod.rs:434-436`, not the `CheckedRange` path. The new size test excludes zero.

I checked the AMD split against Mesa 26.2.8 (`amd/vulkan/radv_event.c:46-67`, `radv_buffer.c:264-292`, `winsys/amdgpu/radv_amdgpu_bo.c:553-640`, `amd/common/virtio/amdgpu_virtio_bo.c:74-98,156-199`, `virtio/vdrm/vdrm_virtgpu.c:155-179`). The event requests eight bytes with alignment eight. The command carries the raw size. Linux rounds the HOST3D blob before encoding it.

My Linux source cross-check was the available 7.3.7 tree `8fb6baf060c5449d379a72f2bcb5fd6203971506`, not a boot of the guest kernel. Under `drivers/gpu/drm`, see `virtio/virtgpu_ioctl.c:537-587`, `virtgpu_vram.c:213-226`, `virtgpu_vq.c:1539-1546`, `amd/amdgpu/amdgpu_object.c:646-671`, `amdgpu_ctx.c:35-46,215-222,441-480,765-792`, `amdgpu_cs.c:435-486,1523-1563` and `i915/gem/i915_gem_context.c:1792-1911,2581-2583`. The AMD special domains GDS, GWS and OA count units differently. I do not claim that the page calculation measures their actual backing.

Gemini NC-01 and NC-02 correspond to X2 and #7. N-01 is fixed: `D/nouveau.rs:1393-1407,1477-1519` polls and rechecks the rounded size, and closes the handle if it still does not fit. `T/nouveau.rs:1319-1380` and `c34` cover released buffers. For N-02, `rutabaga_core.rs:1797-1818` and `c35` check current, fallback, missing and invalid-ID cases. Signing remains pending.

## Verification

I ran retained test executables as an unprivileged user in private mount and network namespaces. Temporary test files lived on a private tmpfs. These are independent executions of existing binaries, not new Rust builds. I read the original logs separately. I did not run the scripts that replace work directories or ledgers.

| Check | Result |
|---|---|
| Engine, Rust 1.88.0, 1.100.1 and Fedora 1.91.1 | 141 passed, 0 failed, 0 ignored on each replay with eight test threads. All three `--list` rosters matched all three `L/test-final-{pin,new,f41}.log` rosters. 131 native tests, 4 core, 6 gralloc. |
| TSan, fixed engine | 8/8 replays passed both `tests::sys::shared_memory` tests, one test thread. `L/v-tsan-1.log` through `v-tsan-8.log` agree, 139 filtered each. Same `logs/tsan.supp` rule for `std::sync::mpmc` as the recorded run. Not an unsuppressed or whole-server result. |
| Reaper and full suite | 300/300 runs of the pair with two test threads; 20/20 runs of all 141 with eight. I required the expected passing counts. The first `verify.status` showed 0/300 and 0/20: its path expression expected `debug/deps`, not the actual `debug/build/.../out` path. `verify2.status` and `v2-repeat.log` use the right executable. |
| Shipped server features | 34 passed, 0 failed, 16 ignored across eight executable targets. The RPM `%check` log has the exact same target rosters and outcomes. No hardware tests ran. |
| Default server features | 115 passed, 0 failed, 19 ignored across eight executable targets. Both `ready_once_the_socket_accepts_connections` and `ready_through_an_abstract_notification_socket` passed here. |
| Track 8a v3 | 13/13 on both retained fixed binaries. The two isolated controls in `track8a/logs/v3/without-fix.log` failed with missing compositor EOF and a 30-second timeout, exit 101. `with-fix.log` passes both. Both logs record zero leftover entries. I read the negative log, not a fresh negative run. |
| C ABI | I compiled unchanged `T/testdata/layout.c` with GCC 13.3.0, `-std=gnu11 -Wall -Wextra -Werror`, r10-rc5 headers and libdrm 2.4.124's `amdgpu.h`. Its output and the retained GCC 14.3.1 probe each matched the committed 931-line file by `cmp`. SHA-256 `8e7aaf8eeb644e2c1611f0161269cc9ee308a92bd604d8fb39d2151dbe3e7cd1`. |
| Layout tests | Nine pass. I independently matched 41 wire sizes and 129 declared fields, including width and signedness. There are 48 typed kernel layout macros with 178 field entries. The fixed ioctl table has 50 requests, 47 with the `DRM_IOCTL_` prefix. |
| Mutations | 91/91 supported by the final evidence. I checked all edits in memory and both sets of 91 raw logs. I did not rebuild the mutants or run an intentionally racing binary. |

`L/verify.status` names the final engine but an earlier server, `5a96cb2d...`, with only 33 shipped passes. I used `L/verify2.status`, `v2-srv-prod.log`, `v2-srv-def.log` and `rpmbuild.log` for the final server. The new status test runs in both configurations and `%check`.

The lint gate is not wholly green. `L/lint.status` records engine Clippy failures on 1.88.0 and 1.100.1, and a pass on 1.91.1. The diagnostics are in `rutabaga_gralloc/formats.rs` and `rutabaga_2d.rs`. The final server Clippy run exits 101 on 13 existing `needless_return` sites in `device.rs` and the existing nine-argument `resource_create_blob`. Stable rustfmt reports unsupported nightly settings. `L/rpmbuild.log:168` records a debug auto-load warning.

### Mutation ledger

The saved `mutants-r3-run1-to-run2.diff` equals the actual difference. The edits did not change. The first run failed at 89/91. Both runs have the same ordinary failed-test sets. The VCN mutation failed six tests, not the original submission test: the second ring check still refuses that engine. The final declaration names four of those six failures. The `c11` declaration now uses the actual demangled frame spelling.

I matched every edit exactly once against its committed input in memory, checked every named test against the clean rosters, and checked each log's crate compilation path, target and results. All 89 engine mutants ran 141 tests each. The one server mutant ran the 32-case shipped library target. All 90 ordinary entries record exit 101 and at least one named failure. The final ledger also records 25 additional failed-test occurrences across 15 mutants. I counted none as a substitute for a named failure.

The sanitizer case records exit 66. `L/mut/c11-shmem-plain-stores-unlocked.log:15-48,92-97` shows a one-byte atomic read and a previous one-byte write at the same address on different threads. The `read` and `write` frames are at lines 37 and 48. The write-first order in the handoff is from `mut-run1`, not the final log. Both are real matches. The final runner SHA-256 is `c9c03842aa77b031c5226c159e6e5b92ebaa8668c1dca903fad5723e8e9d3344`; the ledger is `74757429441874b96166a62f3947aad7dc40dc32b66cf6e30a8b4d6d3abec204`.

### Package and changelog

`qubes-virtgpu-dom0-0^20261219.1326-1.r11pre3.virtgpulab1.fc41.x86_64` is an unsigned Fedora 41 lab build. All four `rpm -K` digest checks passed. Digests do not authenticate the publisher.

| Artifact | SHA-256 |
|---|---|
| Main RPM | `b9d649a7bf71bf6d523d38c99289469562ff1a34be8e030313c2812fbfd89002` |
| `/usr/bin/qubes-virtgpu-host`, 3,138,280 bytes | `a36d10da148de0c0a047aed476d8879eb03a7e45094c0bd357877ae58f8001d6` |
| Source RPM | `ae2aae0ce3ec311d2359c379dbf2547de686c8f94048947ce2b9da0f708ef3b1` |
| Debuginfo RPM | `c92db268256e62186f9b05536663c8b929086b24f0991606a9b82b37418cd5b1` |
| Debugsource RPM | `3cb630456c5ce2ae9c3a0f0538d73fe6f2de5067835372496527ab9c3039a02d` |

I compared the executable and debuginfo directly with their RPM payloads. Both have build ID `c05b553b66505b945a33974817da5bc0f95a9937`. The packaging note identifies Fedora 41. DWARF identifies rustc 1.91.1. `readelf -dW` lists only `libgcc_s.so.1`, `libc.so.6` and `ld-linux-x86-64.so.2`, with no RPATH or RUNPATH. The loader's list agrees. `--help` exits 0 and offers only `drm`.

No virglrenderer implementation symbols in 116 dynamic entries or 5,904 debuginfo symbols; 226 debug symbols name `drm_native`. No libvirglrenderer or libdrm dependency or bundled renderer provide. The r10-rc5 control has `libvirglrenderer.so.1` and a private RUNPATH. This establishes the linkage difference, not hardware rendering.

All ten SRPM members matched `rpm/build/SOURCES` and `SPECS`. The four `git archive` streams with the recipe's prefixes and `gzip -n -9` matched the SRPM digests, including vhost `4fd62125180073a6b5145d5e454c50a16e365601` and vm-memory `b4b5a636635d565996852b0e787e478a52072824`. All 33 server and rutabaga Rust files in the debugsource inventory matched Git. All twelve carried payloads matched the baseline. `rpm/build-rpm.sh:13-16` used `rpmbuild -ba` to produce the binary and source packages together. This is not an independent rebuild from the SRPM.

`rpm/qubes-virtgpu-dom0.spec.in:125-148` repeats the live version and short-ID placeholders in every preview entry. `rpm/prep-sources.sh:92-105` substitutes globally. The generated spec at `:239-263` and `rpm -qp --changelog` both show the pre3 values for pre2 and pre1. The release suffixes still differ. This is a history error, not a wrong pre3 payload. Keep only the newest entry dynamic. Freeze each earlier entry when adding the next one.

| Entry | Version | rutabaga_gfx | Server |
|---|---|---|---|
| pre1 | `0^20261218.1316` | `03bd3d22d719` | `01e8d4046079` |
| pre2 | `0^20261218.1642` | `6525eacd21fe` | `5bdc56b2e8d7` |
| pre3 | `0^20261219.1326` | `6614b5cbfd15` | `0b165475d09c` |

The preserved pre2 spec and the six commit times agree with these values. Fixing the history in the next integrated build is appropriate. The carried `qubes-virtgpu-host@.service:10-11,50-53,83` still mentions AMD only and one timeline thread per channel. Correct the source when renewing the carried units, not the archived package.

### Revision and evidence identity

| Repository | Round 2 tip | Round 3 code and tests | Reviewed tree |
|---|---|---|---|
| rutabaga_gfx | `6525eacd21fe83161e8eddfdbd038faefc7ae5bf` | `8a548cc8c92cdffdaea8c88f7683fbecdb46eb8d`, `6614b5cbfd158e6e707e32acc2729c9071b6a8d6` | `ce04444a87768ff87ae880cab8a2b92661d01ae2` |
| qubes-virtgpu-host | `5bdc56b2e8d7b0eb7398ad1fa46512234f777e60` | `5adc0ccd2031ee210c105930bf21458f65df19bf`, `0b165475d09c3efaa77f2947d43d4dbf183f9cef` | `52d66a8beed76057f9f0a7a3abaf64c3d245081c` |
| Track 8a | `341b576ee7757279f897efff1df92c3ff1224365` | `1c66dedffd247113388a06972995c56c9057a1bc`, `0cc5ab97d9703d36914e4647403fec05cef67604` | `7de20d4e4e70ec146eadd552c3154463b69936f0` |

Both Track 1 tip-to-tip diffs and Track 8a passed `git diff --check`. The exported pairs exactly reproduce `git format-patch --stdout` with the mail separator. Track 8a's combined commit `f96d97142fd75a7230a2ee891a53ba789ea51027` has the same tree. The unfixed control `6b0439ae66e7e7931714fe0903a206fa1252a529` differs by only the six guard/comment lines. All three INIT forms reach `X/context.rs:139-144` before consuming a connection. Drop still signals and joins the original worker (`:817-835,952-970`). The tests exercise the current form, not each legacy encoding.

I inspected `privacy/stream-r3.sh` and `L/privacy-r3.log`. The full scan recorded 383 files and 37,125,723 bytes with the preserved Round 2 handoff. The final Round 3 handoff's separate stream digest matched my calculation. The script lists the vendor archive but does not inspect vendored source contents, and scans strings for binary payloads. I did not rerun its directory-replacing extraction or certify all package bytes free of private data.

GPT 6.3 Astra performed this internal review. No human verification is implied. No source, exported patch, original evidence or commit was changed.
