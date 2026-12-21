# Unified r11 qubes-virtgpu-dom0: integration review, round 1

Verdict: REJECT

The shared-page guard is fixed. The new service unit introduces a different blocker: systemd takes configuration for privileged hooks from a directory the GPU server can write. Keep the name handoff out of that directory before shipping this RPM.

This is a read-only review of the 21 December 2026 build. I checked the package bytes, code paths and saved runs, and repeated the checks identified below. I did not install an RPM, boot Xen, run on a native GPU or change a service.

## Findings

### High, blocking: the name file is not protected for the life of the unit

`virtgpu-units` commit `f799922`, `units/qubes-virtgpu-host@.service:35-56,87-98` and `units/qubes-virtgpu-launch:713-725,2761-2792`.

The launcher checks the domain UUID, validates the name and writes `qube.env` with `O_NOFOLLOW`. Those checks protect the initial write. They do not protect the directory entry afterward.

The unit puts `EnvironmentFile=` in its own `RuntimeDirectory=qubes-virtgpu/%i`. The dynamic server user owns that directory, mode `0750`, and gets a writable bind of it. The file is an input to the whole service, not just the `--qube-name` argument. systemd reads environment files when starting commands. The `+` commands in `ExecStartPost=` and `ExecStopPost=` run with elevated privileges. They must not take their environment from a path the server controls, even if the original file belongs to root.

Evidence: I compared the service, launcher and socket directly with the binary RPM payload. In case C, `e2e/standin-server.py:29-35` records its own UID and writes `standin.json` in that same directory. `e2e/in-container.sh:73-97` reads it from the manager side. `logs/e2e/e2e.txt:15-26` confirms the dynamic user and the shared directory. The stand-in launcher returns immediately for the post hooks. This test proves the normal handoff, not the integrity of later hook inputs.

The relevant systemd 256 references are `systemd.exec(5)` under `RuntimeDirectory=`, `DynamicUser=` and `EnvironmentFile=`, and `systemd.service(5)` under command prefixes (`+`). This is a configuration invariant failure. It is not a claim of demonstrated code execution or a guest-to-dom0 compromise.

Keep manager configuration under a separate, root-controlled parent throughout startup, failure, stop and restart, or give only the unprivileged server the validated name without a unit-wide environment file. Retest with PID 1 and the packaged unit. Verify the server cannot change the input used by either hook, and that two successive starts with different names get the right HELLO. Merely making the file read-only does not protect its parent directory.

### Medium: an oversized layout reaches the renderer before rejection

`vhost-device-gpu/src/export.rs:221-275`, `src/renderer.rs:1016-1032` in that crate, and `qubes-dmabuf-export/src/server.rs:215-242`. Track 2 `DESIGN.md` section 4.1 puts the recorded-size check before export.

The crate checks the shape, then calls `lookup`. The adapter already calls `Blobs::export` there for a shareable blob. The crate compares the layout with the recorded size only after `lookup` returns. A well-formed request that cannot fit can therefore do native export work before the server returns `BadLayout`.

The existing test at `export.rs:475-522` asks for 1,024 bytes from a 512-byte blob after two successful exports. It expects **three** export calls. I replayed it under `strace`: the test double duplicated the small blob's fd, sent a reply with no rights and closed the duplicate. This is an ordering defect, not a buffer disclosure.

Separate metadata lookup from acquiring the buffer. Check the recorded bound first, retain the real fd size check, and expect two calls in that test. The native path also produces a sync file when supported, drops it in `Blobs::export`, then asks for another if requested. Avoid that duplicate work when revising the interface. Keep the Track 2 artifact and its vendored copy in step.

### Low: the first send is still on a blocking socket

`qubes-dmabuf-export/src/sys.rs:212-222,259-298`, `src/server.rs:96-117,155-157` in that crate and `vhost-device-gpu/src/export.rs:169-175,185-212`.

The listener is nonblocking, but Linux does not inherit that flag on accept (`accept(2)`). `ExportServer::accept()` sends HELLO before returning the connection to the caller. I recorded the following order in both traced tests:

```text
accept4(3, NULL, NULL, SOCK_CLOEXEC) = 6
sendmsg(6, ... "QDBH" ... iov_len=48 ..., MSG_NOSIGNAL) = 48
fcntl(6, F_GETFL) = 0x2 (flags O_RDWR)
fcntl(6, F_SETFL, O_RDWR|O_NONBLOCK) = 0
```

The trace is abbreviated. These were `only_blobs_that_the_guest_created_shareable_are_exported` and `a_blob_that_the_renderer_cannot_export_is_answered_export_failed` in the shipped-feature library test binary `qubes_virtgpu_host-17021bb836fc07ad`. No send stalled. This was the first small packet on a new connection. Set nonblocking mode before the first send, or make that send explicitly nonblocking. The slow-reader test starts after HELLO.

The listener is edge-triggered. Its accept loop has no per-turn quota and breaks on a non-peer error even if it has not drained to `WouldBlock`. I found no demonstrated starvation or stuck listener. The normal finite-backlog tests do not establish progress after a transient accept error.

### Low: the TSan matcher still checks the test name globally

`scripts/mutants.py:693-700,747-769,816-833,855-860`. The two stacks and log isolation are fixed. The test filter runs two tests serially. `races()` requires the intended test name somewhere in the log, not necessarily as the test in progress at the warning.

I ran the unchanged matcher and verdict function on three in-memory inputs with the same exit status and compile marker:

| Input | Result |
|---|---|
| Retained `c11` log | `True`, killed |
| Only the other test named | `False`, survived |
| Intended test already `ok`, other test starts immediately before the same warning | `True`, killed |

Use the exact test for the mutant or bind the warning to its active test. Add the third case to the self-test. The real `c11` evidence remains valid: the intended test starts at line 42, the warning follows at 43, the write and read are in separate T2/T1 stacks at 47 and 82, the summary is at 119 and exit 66 at 124.

## Round 3 follow-up

Paths here use `D = src/rutabaga_gfx/src/drm_native`, `S = src/qubes-virtgpu-host/vhost-device-gpu`, `V = src/qubes-virtgpu-host/qubes-dmabuf-export`. Logs and package paths are relative to this review directory.

### Shared-page guard, #4: closed

I compiled the committed `SharedMemory` and `ShmemAccess` declarations, `lock()` and guard accessors from each revision over stdin. I used the retained `rustc 1.88.0 (6b00bc388)` with `--edition=2021 --crate-type=lib --crate-name=probe --emit=mir=-`. This was a type check, not an execution of overlapping accesses. The scoped body was:

```rust
let guard = page.lock();
std::thread::scope(|scope| {
    scope.spawn(|| guard.load_u32(0));
    guard.load_u64(0);
});
```

| Probe | `6614b5c` | `e5a645e` |
|---|---|---|
| Lend that one guard | Compiled, both calls in MIR | E0277, `Cell<()>` is not `Sync` |
| Require `ShmemAccess<'a>: Sync` | Compiled | E0277 |
| Require `&'a ShmemAccess<'a>: Send` | Compiled | E0277 |
| Require `ShmemAccess<'a>: Send` | E0277, `MutexGuard` | Same E0277 |
| Share the page, lock separately | Compiled | Compiled |

`D/sys.rs:1036-1056,1095-1100` keeps the mutex guard and initializes `PhantomData<Cell<()>>` in both constructors. The marker prevents sharing. The mutex guard prevents moving the access to another thread. `D/context.rs:331-344` still holds one lock through body, length and sequence publication. `D/tests/sys.rs:257-271` and mutant `n1` catch a return to `Sync` with E0283. The recorded full-crate probes in `logs/shmem-not-sync/{base,head}/summary.txt` cover 1.88.0 and 1.100.1. My independent probes were excerpts on 1.88.0 only. I counted only clean compiler outcomes, not an initial excerpt-boundary error or a temporary-directory error.

### Startup: corrected at source, hardware case not run

`S/tests/startup.rs:57-76,110-137` uses the same `renderD128` in both cases. The positive control requires the server socket. The negative case hides `/proc` and requires exit 1, the descriptor-reopen diagnostic, the renderer-start diagnostic and no socket. It no longer depends on a filename limit.

The initial open and driver checks are in `S/src/lib.rs:306-318`. `S/src/renderer.rs:392-403,417-444` passes the descriptor path and checks the resulting capsets. `D/mod.rs:304-315` logs the failed reopen. The 2D fallback in `rutabaga_core.rs:1607-1621` cannot satisfy the requested DRM capset. The worker reports the failure before `Listener::new` at `S/src/lib.rs:648-661`. This test was ignored in both configurations and `%check`. The required AMD device was not available.

### TSan and raw logs, #12: requested fixes verified, attribution caveat above

`python3 -I -B scripts/mutants.py --self-test-races` returned 0 and `RACES_SELFTEST 11/11`, byte-identical to `logs/races-selftest.out`. Both names in one stack, a name only in creation frames, split reports and same-thread reports are refused. The ordinary failure path now requires exit 101, a failed summary and a named failure.

`scripts/mutants.py:836-861,865-933` creates separate raw-log directories and ledgers. The full and selected directories contain 121 and 21 logs, with no shared hard links. `logs/mutants/mutants.json` equals the full ledger. This isolates evidence; the temporary mutant trees and build slots are still shared across invocations. Do not infer simultaneous-run isolation.

### Layout: closed

The retained C probe reproduced the 931-line fixture byte for byte. All ten retained Rust layout tests passed. I counted 931 unique keys: 129 structures, 523 fields, 264 constants and 15 records. The audit reads 877 keys and lists 54 distinct exceptions, all present. That is not 931 independent assertions of every field property.

`D/tests/layout.rs:552-562,1535-1660`, `D/tests/testdata/layout-c.txt:534-539` and `D/uapi.rs:377-383` agree on size 24. Offsets/widths are `ip_type 0/4`, `ip_instance 4/4`, `ring 8/4`, `ctx_id 12/4`, `handle 16/8`. Both dependency passes use those constants. Mutants `n2` through `n5` fail the kernel-offset test; `n9` and `n10` fail the row audit.

### Other prior dispositions

I checked the delta from the reviewed bases, not a new investigation of every driver. The earlier fixes for #1-3, #5, #7-10 and N-01/N-02 remain in the reviewed baseline or have equivalent named-offset checks. The old resource-cap test (#6) still needs a hard fd limit of 140,000, versus 65,536 in the unit. It was ignored. The comment at `S/tests/vhost_user.rs:2009-2010` still overstates #11: retained descriptors do not count export attempts. `D/mod.rs:542-545` can discard an export error; the engine test and `c33` cover attempts.

The service comments now name all three native drivers and the context threads. The preview changelog history is fixed (#13). The separate Track 8a v3 tests and X1 cleanup are not part of this diff. `src/cross_domain` is unchanged from `track1-r3`, not the Track 8a v3 tree. Its first worker spawn still unwraps at `context.rs:199` (X2). The shipped feature set excludes that code.

## Export and lifecycle checks

- All 11 regular files, paths and modes in Track 2's `artifacts/qubes-dmabuf-export-src.tar.gz` match the vendored Git subtree. I hashed each streamed member as a Git blob. Archive SHA-256: `217dc7ff9e8230d7ce8f6e08997fd7cba99dde9ee9092b53e5b6eacc40970a45`.
- `S/src/device.rs:12-38,107-125,458-470,502-540,1057-1137,1311-1385` uses one epoll worker and one thread-local renderer. Queues use 0 and 1, exit 2, poll/start/reset 3-5, listener 6 and connection slots 7-8. The backend lock is released after cloning the state. The export mutex covers connection handling, not queue processing. I found no reverse lock path from the native component to the export mutex.
- `S/src/renderer.rs:471-506,596-643,834-937,1016-1032` retains size and creation flags. Guest-backed blobs expose zero flags. Unknown and private IDs return `NoSuchResource` and `NotShareable`. Only shareable or cross-device HOST3D blobs reach native export. `D/mod.rs:623-700` checks GEM kind and flags again, then uses a live creator or importer under the component lock. A reset runs on that worker, drops contexts and resources and advances the fence generation. An existing connection consults the new table on its next request.
- One `Table` and `OnceCell<OwnedFd>` live for one request. `V/src/server.rs:146-243` borrows the export, duplicates it, checks the real size and sends owned reply fds. They drop on success or error. The two successful memfd replies in my trace closed both server-side temporaries. A failed renderer export uses the non-DRM placeholder and returned `ExportFailed` without an fd. Unexpected received rights are owned and dropped. A closed peer, send failure or failed watch registration releases its slot. `MAX_CONNECTIONS` is two.
- Read-only is requested, not guaranteed. `D/context.rs:35-44` allows a first read-write export for a mappable buffer. Track 2 section 4.1 expressly permits reuse of that file. `V/src/server.rs:229-241` reports actual access in flag bit 1. `dmabuf.c:315-331` does not require that bit. Qualify the unconditional wording in the RPM description and current changelog. I did not measure an actual GPU fd.
- `S/src/main.rs:182-215`, `listen_fds.rs:34-112` and `lib.rs:297-304,631-673` take unique recognized names in either order and set close-on-exec. An export socket needs a listening Unix seqpacket socket and both identity arguments. With none, no export service is registered. Three default-build startup tests replayed successfully: no socket, missing identity, and invalid or duplicate socket.
- The launcher checks the restricted device and UUID before reading the name in dom0, and does not write it in a driver domain. The client and server agree on the 48-byte little-endian `QDBH` v1 HELLO: domid at 8, reserved zero at 12, NUL-padded name at 16, at most 31 bytes. `xside.c:4693-4730` uses the target domain. Track 2's working `dmabuf.c` and header match its exported patch, not just the base commit. The C file's SHA-256 is `2c14091e91ed62d9973ec095adca33808102507871cf3b124005664082788d7c`.
- `S/src/lib.rs:502-534,673-756` shuts down the frontend connection and waiting listener on SIGTERM. The first ending thread drains counted GPU jobs for up to 35 seconds. This is process exit, not a join of the export worker. There is no separate export cutoff before drain. The kernel closes the process fds; systemd owns path removal through `BindsTo=` and `RemoveOnStop=yes`. The recorded tests demonstrate cleanup after exit, not that no request can run during drain.

## Verification ledger

| Check | Result and scope |
|---|---|
| Engine | `logs/verify/rut-test-{pin,new,f41}.log`: identical 143 names (133 native, 4 core, 6 gralloc). I replayed all three retained binaries with eight threads: 143 passed, zero failed or ignored on each. Compilers recorded: 1.88.0, 1.100.1, Fedora 1.91.1. |
| TSan | `logs/verify/tsan-{1..8}.log`: two shared-memory tests per run, 141 filtered, no race or fatal diagnostics. All eight independent replays passed with the recorded `race:std::sync::mpmc` suppression. Not a whole-server or unsuppressed result. |
| Shipped server | `logs/verify-srv/srv-prod-{new,f41}.log`: 47 passed, 16 ignored, zero failed on each. Both independent nine-target replays gave the same counts. The release `%check` roster in `logs/rpmbuild.log` matches. |
| Default server | `logs/verify-srv/srv-def-{new,f41}.log`: 135 passed, 19 ignored on each. This includes 300 export refusals alongside 300 commands, then an absent ID after reset. My full default replays stopped at the denied user-namespace UID mapping before tests ran. Only the targeted cases above are independent replays. The combined Xen plus cross-domain grant-startup test is in neither standard roster. |
| Vendored crate | `logs/verify-srv/crate-test.log`: 28 reported passes. Not evidence of a successful native export through the packaged server. |
| Mutation evidence | `logs/mutants/full-20261221T040045Z`: 119 ordinary kills with named failures and exit 101, one compile failure (E0283), one TSan kill (66). The full run preceded the final test-only type alias change from `08ebda8` to `1dc9688`. `selected-20261221T041337Z-ab5545f7` reran exactly the 21 server mutants. All 21 entries agree. I checked all 142 logs, edit matches, clean test names and ledger outcomes, not new mutant builds. |
| Units | `logs/t3-integrate/`: 561 passes each on Fedora 41 and 44, 131 controls, 58/58 and 43/43 mutants, identical 57 launcher and 381 XenStore regression results. `logs/t4-integrate/`: 113 named passes, 107/107 mutants, 13/13 contract checks. The six framing failures are r10-rc5 controls. All five filtered nofork checks pass. The unfiltered `clone3(NULL, 0)` gives EINVAL, not a successful process creation despite the summary wording. |
| systemd | `logs/jobs/systemd-e2e4.log`, `logs/e2e/{e2e.txt,journal.txt,binaries.sha256}`: 50 distinct expected observations, each present exactly once, status 0. Fedora 41 container, systemd 256.17 as PID 1. Not 50 native GPU tests. See below. |
| Lint | Format checks report success. Engine Clippy exits 101 on 1.88.0 and 1.100.1, 0 on Fedora. Server Clippy exits 101 in both configurations on both compilers. `logs/verify-srv/clippy-blame.txt` attributes the 14/15 server source diagnostics to earlier lines. The manifest warnings remain. |

The Fedora run used `rpm -i --nodeps`. It replaced the launcher, masked the observer and used a grant-device double. The five cases have different scopes:

| Case | What ran |
|---|---|
| A | The packaged binary passed descriptor setup and stopped at the absent GPU, before sending HELLO. |
| B | The pre3 binary refused the two descriptor names. |
| C | A stand-in recorded `--domid 5 --qube-name work-gpu`, `LISTEN_FDNAMES=dmabuf-export:gntdev`, listening fd 3 and character fd 4. Stop, kill and refused start removed the socket. |
| D | The cross-domain-capable build of `1dc9688` completed HELLO and the unknown-resource refusal with the Track 2 C client. Wrong names and IDs gave `EPROTO`. A group member connected, a nonmember was denied and a restart picked up `personal`. |
| E | The packaged server rejected an empty name. |

No display, live Xen grant or successful native buffer transfer was demonstrated.

## Artifact identity

| Repository | Base | HEAD | Tree |
|---|---|---|---|
| rutabaga_gfx | `6614b5c` | `e5a645ee4d9e694c0f421dacc3d4353dc16916a8` | `1fbae85e67354e10fa1eef815c3545229b9494cb` |
| qubes-virtgpu-host | `0b16547` | `1dc9688d854ee7a8d672ff3c950171b845c1f5f9` | `23064962e0c0d06882e3745494543d5f80511468` |
| virtgpu-units | `50e719c` | `01cda84c67f66f58ff6fbe1e211d6b89eeab9f71` | `2924fd38bebfdd945fe07921f9a35cef971ba5af` |

`HANDOFF.md` SHA-256 `7a52cd8fa270e8ecd594fbd9250559583969fdf2f6d83355fb8288b577340cfe`. Prior report `../track1-rust-drm-native/REVIEW-gpt-r3.md` SHA-256 `1adbd9fe700b87482cdb2954aa5f3e75e3841d633c0b4445ad9d286ec6fc5005`. All ten patches and four RPMs passed their manifests. `rpms/SHA256SUMS` SHA-256 `68251ae8725f9e561d8f800a046546bd31da19b3ec580a14d8bf7975126e7279`.

`qubes-virtgpu-dom0-0^20261221.0412-1.r11.virtgpulab1.fc41.x86_64.rpm` SHA-256 `bf657b4a0a7bbbbd9da7efa07b2d8b763e0cfba8cd0e1d77946bbfebbcb7c0f2`. Server: 3,197,264 bytes, SHA-256 `2d55d7b401210c493b97b4dd52c00ee922f14b282e79f25209054d5050f8a470`. All four RPM digest checks passed. The packages are unsigned.

I compared the ELF and debuginfo against the payloads. Both have build ID `248f954bd329e31c1714915af947e7a1fa6bf312`. `readelf -dW` names only `libgcc_s.so.1`, `libc.so.6` and `ld-linux-x86-64.so.2`, no RPATH or RUNPATH. No virglrenderer implementation match in 116 dynamic or 6,013 debug symbols. The debug symbols include 226 `drm_native`, 25 `qubes_dmabuf_export` and 14 server export entries. `--help` offers only `drm`.

All ten SRPM members matched the prepared sources. The four Git archive streams and the unit bundle reproduced the SRPM hashes. All 40 Rust files from the server and engine in the debugsource inventory matched, as did the 14 installed unit files and modes. This is not an independent RPM rebuild. `logs/install/` records fresh install and upgrades from r10-rc5 and r11pre3 with `rpm -V` successful.

`rpm -qp --changelog` agrees with the saved output. The earlier entries use their own versions and commits again:

| Preview | Version | Engine | Server |
|---|---|---|---|
| pre1 | `0^20261218.1316` | `03bd3d22d719` | `01e8d4046079` |
| pre2 | `0^20261218.1642` | `6525eacd21fe` | `5bdc56b2e8d7` |
| pre3 | `0^20261219.1326` | `6614b5cbfd15` | `0b165475d09c` |

## Privacy and scope

`logs/jobs/privacy5.log` records zero findings over 608 files, four RPMs and 557 payload files. The five controls behaved as expected. The subsequent tail check covered the handoff and seven more inputs. I compared all three scanned histories with Git and all 92 cached crate archives with `Cargo.lock`.

I replayed `scripts/privacy-integrate.py` offline over the current target list, with the lane mounted read-only and temporary extraction in private memory. Result: 616 files, four RPMs, 557 payload files, seven compressed archives containing 8,440 files, **zero reportable matches**. The replay allowed 79 fixture timestamps, 44 scanner-output lines and 378 matches in byte-identical published crate files. This is the result of the configured scanner, not a guarantee that no sensitive value of any kind exists.

Internal review by GPT 6.3 Astra. No source edits, fixes, commits, rebuilt packages or changes to existing evidence were requested or made.
