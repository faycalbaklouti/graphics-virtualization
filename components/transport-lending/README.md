# Memory lending: the virtio-GPU transport (frontend and GPU server)

This component holds the userspace half of memory lending for the Qubes virtio GPU. The Xen virtio frontend lends the GPU server's buffers into a window of the guest's memory instead of pinning them, and the Qubes GPU server runs the guest's commands. There are seven patch series on seven upstream bases: the 137 patches of the final rounds (`receipt.tar.xz: HANDOFF-r8-server.md`, section "Sums and scan"), 3 of the Vulkan export fix and 3 of the frontend lifecycle fix. The frontend part is final at round 6, the server part at round 8; the Vulkan export fix (server 0050 and 0051, rutabaga_gfx) and the frontend lifecycle fix (frontend 0044-0046) came later. Gemini reviewed both final rounds and gave ACCEPT, with minor findings that are listed under "Known issues"; it accepted round 3 of the frontend lifecycle fix with no findings. No Fable review exists. None of the results here ran on Xen or in a qube; the packaged frontend and server ran on the bare-metal candidate Qubes R4.3.2 only in diagnostic runs (DIAGNOSTIC, NOT EVIDENCE).

**Outcome:** with test doubles in place of Xen, the frontend's three crates pass 92, 24 and 6 tests. The server's workspace passes 128 tests, including the GPU tests on the build host's AMD Radeon iGPU (AMD host, Debian 13, no Xen). The real server binary and the frontend's final code pass 6 of 6 end-to-end cases on that host. In each final round, every fix has a one-line mutant that a named test kills: 7 of 7 in the frontend's round 6 and 37 of 37 in the server's round 8. The later frontend lifecycle fix ends the hang of a qube whose frontend was stopped or killed, in nested Xen on an Intel build host.

The hypervisor side is [xen-lending](../xen-lending/README.md), the dom0 kernel side is [privcmd-lending](../privcmd-lending/README.md), and the Qubes side that starts these programs for an opted-in qube is [qubes-lending](../qubes-lending/README.md). This series replaces the frontend part of [xen-hostmem](../xen-hostmem/README.md), whose pinned mappings it no longer uses.

## What each part does

| Series | Upstream base | Patches | What it changes |
|---|---|---|---|
| `frontend` | QubesOS/xen-vhost-frontend, branch `xenbus` | 46 | **Maps the lent window.** The frontend opens `/dev/xen/privcmd`, restricts it to the guest's domain and opens a lending window with `IOCTL_PRIVCMD_LEND_OPEN` over the shared-memory window that libxl reserved (`shm_base` and `shm_size`, read from XenStore). Each `SHMEM_MAP` request of the GPU server is checked first, then mapped into the frontend's own address space and registered as one lending slot with `IOCTL_PRIVCMD_LEND_SLOT`. Nothing on this path pins memory, and there is no fallback to foreign mapping. `SHMEM_UNMAP`, a new backend connection and closing the device delete the slots (`receipt.tar.xz: HANDOFF.md`, section "What this lane changed"). Patches 0001-0007 carry [xen-events](../xen-events/README.md) 0001-0006 and [xen-routing](../xen-routing/README.md) 0001, and 0008 carries xen-hostmem's frontend 0001. Patch 0009 folds xen-hostmem's frontend 0002 and 0003 into the lending change (`receipt.tar.xz: HANDOFF-r5-hygiene.md`). Later patches add a single-domain mode, XenBus Closing, device reset and refusals of wrong queue setups, and they unmap the rings' grants when a device cannot start. Patches 0044-0046 are the [frontend lifecycle fix](#the-frontend-lifecycle-fix-frontend-0044-0046-and-the-units-patch). |
| `vhost` | valpackett/vhost, crate `vhost-user-frontend` | 24 | The vhost-user frontend crate that the frontend uses. Patches 0001-0004 carry xen-hostmem's vhost 0001-0004. From 0005 on, the crate answers backend requests that vhost refuses and gives each backend connection a new request channel. It resets the device with `RESET_DEVICE`, gives the backend's own requests a deadline, and unmaps the guest's memory when an activation ends or fails. When a thread of an activation cannot be stopped, it ends the process (see "Known issues"). |
| `rust-vmm-xen` | QubesOS/rust-vmm-xen, branch `virtio-pvh` | 8 | `xen-ioctls` and `xen-store` accept device files and Xen Store connections that are already open (the units pass them in). They also gain Xen Store transactions, `remove_watch` and a shutdown, and every waiter fails once the connection ends. |
| `server` | QubesOS/qubes-virtgpu-host, branch `main` | 51 | **Renders through virglrenderer native contexts.** The Qubes GPU server hands a guest's commands to virglrenderer's native contexts through rutabaga_gfx. It refuses a render node whose driver is not `amdgpu` (`evidence/r8-server/live-release-binary.txt`). Patches 0001-0003 carry [virtgpu-host](../virtgpu-host/README.md) 0001-0003. From 0004 on, the server maps blobs with the least rights and fails instead of panicking on guest input. It offers only the chosen capsets and reads requests in bounded chunks. Before a command runs, it maps the command's response room and checks the command's fence. Guest and host blobs, contexts, resources and attachments are all bounded. The server's workspace takes `vhost` from `../server-vhost` and `vm-memory` from `../vm-memory`. |
| `server-vhost` | rust-vmm/vhost, at the source of the crates.io releases vhost 0.17.0 and vhost-user-backend 0.23.0 | 10 | The backend crates that the server uses. Patches add a receive timeout on the backend's request socket and run only vrings that are enabled and ready. The backend is told when a worker thread ends or a vring stops, and the shutdown handle is handed out before the connection. On `RESET_DEVICE`, the guest's memory is forgotten and every vring returns to its initial state. |
| `vm-memory` | rust-vmm/vm-memory, tag `v0.18.0` | 3 | **Patched so a failed grant mapping is an error.** A grant map whose `mmap()` fails is released. An on-demand mapping that fails returns an error instead of `unwrap()`, and a copy maps only the bytes that it reaches. The server takes its guards with `try_ptr_guard_mut()` and reads and writes guest memory only through these fallible paths (`receipt.tar.xz: HANDOFF-r8-server.md`, section "Decisions and results", row V). |
| `rutabaga_gfx` | crate rutabaga_gfx 0.1.85 from crates.io (upstream magma-gpu/rutabaga_gfx) | 1 | **Exports only what the guest can map or share.** At blob creation, rutabaga_gfx exports a virgl blob only if the guest created it with `USE_MAPPABLE`, `USE_SHAREABLE` or `USE_CROSS_DEVICE`. Server patch 0051 takes this tree from `../rutabaga_gfx`. |

Each series applies with `git am` on its base. The server's patches 0038 on also need `../vm-memory` beside `server/` at vm-memory's `lending` tip, as they need `../server-vhost`; patch 0051 also needs `../rutabaga_gfx` at the rutabaga_gfx series' tip ([`patches/series.tsv`](patches/series.tsv) gives every base and tip).

## Results (final heads)

The Vulkan export fix (server 0050 and 0051, rutabaga_gfx) and the frontend lifecycle fix (frontend 0044-0046) came after these heads; their results are in their own sections below.

The final heads are the frontend `af8aec1`, vhost `88c2fdb` and rust-vmm-xen `0809a48` of round 6, and the server `e7ad943` and vm-memory `4a91fe4` of round 8. server-vhost `b5f221b` is unchanged since round 5. Unless a row says otherwise, the tests use test doubles: a vhost-user backend, a xenstored, privcmd's lending ioctls, the grant device, and memfds in place of the guest's grants.

| Check | Result | Evidence |
|---|---|---|
| Frontend crates, Debian 13 | `xen-vhost-frontend` 92, `vhost-user-frontend` 24, `xen-store` 6 passed; 5 more runs pass | [`evidence/r6-frontend/final/deb13-test.txt`](evidence/r6-frontend/final/deb13-test.txt), `receipt.tar.xz: evidence/r6-frontend/final/deb13-test-repeat.txt` |
| Frontend crates, Fedora 41 container | 92, 24 and 6 passed | [`evidence/r6-frontend/final/f41-build-test.txt`](evidence/r6-frontend/final/f41-build-test.txt) |
| Each round-6 commit on its own | all exit 0: `vhost-user-frontend` 21, 21, 22, 23, 24; frontend 88, 89, 90, 92, 92 | [`evidence/r6-frontend/final/series-check.txt`](evidence/r6-frontend/final/series-check.txt) |
| Frontend mutants of round 6 | 7 of 7 one-line mutants killed by named tests | [`evidence/r6-frontend/mutants/summary.tsv`](evidence/r6-frontend/mutants/summary.tsv) |
| clippy and rustfmt, frontend | the same upstream warnings and rustfmt hunks as round 5, and one warning fewer | [`evidence/r6-frontend/lint/summary.txt`](evidence/r6-frontend/lint/summary.txt) |
| Server workspace, Debian 13, final tip | release build exits 0. Without the GPU tests, 113 passed and 15 ignored. With the GPU tests (`--include-ignored`, AMD host, Debian 13, no Xen), 128 passed. clippy and `cargo fmt --check` exit 0 | [`evidence/r8-server/final-deb13.txt.summary`](evidence/r8-server/final-deb13.txt.summary) |
| Server workspace, Fedora 41 container | 113 passed and 15 ignored; with the GPU tests on one thread, 128 passed | `receipt.tar.xz: evidence/r8-server/f41-server.txt` |
| Server, each round-8 commit (`cargo fmt --check`, tests with the GPU tests) | all 12 commits pass: 104 tests at the first, 128 at the last | [`evidence/r8-server/per-commit-gate.txt.summary`](evidence/r8-server/per-commit-gate.txt.summary) |
| Server mutants of round 8 | 37 of 37 one-line mutants killed by their named tests | [`evidence/r8-server/mutants/summary.tsv`](evidence/r8-server/mutants/summary.tsv) |
| vm-memory, v0.18.0 and each of the 3 commits | tests pass: 332, 333, 334 and 335. clippy shows 0 warnings. `cargo fmt --check` exits 1 on all four, v0.18.0 included, on one upstream line | [`evidence/r8-server/vm-memory-per-commit-gate.txt.summary`](evidence/r8-server/vm-memory-per-commit-gate.txt.summary), `receipt.tar.xz: HANDOFF-r8-server.md`, section "Verification on the final commits" |
| server-vhost, each round-5 commit | `vhost-user-backend` and `vhost` tests, with and without `xen`, exit 0: 228, 230, 232, 234 and 236 results passed | [`evidence/r5-server/per-commit-gate.txt.summary`](evidence/r5-server/per-commit-gate.txt.summary) |
| Release server binary on the host's DRM devices (AMD host, Debian 13, no Xen) | on the AMD GPU's render node: `READY=1`, the probe connected, exit 0. On the board's display controller (driver `ast`): refused, exit 1 | [`evidence/r8-server/live-release-binary.txt`](evidence/r8-server/live-release-binary.txt) |
| End to end: the release server binary (sha256 `05c0dc8ae666...`) on the AMD GPU's render node, and the frontend's final code in one test binary, with a guest double and memfds for grants (AMD host, Debian 13, no Xen) | 6 of 6 cases exit 0. They cover a reset and a new probe, a reset under a full queue, a request left half sent, no guest page left mapped after a reset, three hundred requests with global fences, and a thread that cannot be stopped, which ends the frontend | [`evidence/r8-server/e2e/summary.tsv`](evidence/r8-server/e2e/summary.tsv), [the sixth case's log](evidence/r8-server/e2e/e2e_r6_a_thread_that_cannot_be_stopped_after_the_gpu_server_went_away_ends_the_frontend.txt), [`evidence/r8-server/e2e/binaries.txt`](evidence/r8-server/e2e/binaries.txt), [`evidence/r8-server/e2e-frontend-art.txt`](evidence/r8-server/e2e-frontend-art.txt) |

Release binaries (not published): server `05c0dc8ae66633f81917d3e8790fd59ffb3f6f97d12f40075a6886f745ee5ec7` (Debian 13), frontend `e778440ab4586e03a655ace26b779a90bbe61e4d70a4f9b6f804cf7263cc2931` (Debian 13).

## The Vulkan export fix (server 0050 and 0051, rutabaga_gfx)

**What broke.** In a GPU qube, RADV could not create a swapchain ([diag4](../../evidence/bare-metal-diagnostics-20261210/README.md), DIAGNOSTIC, NOT EVIDENCE). RADV makes ordinary memory "local" (`AMDGPU_GEM_CREATE_VM_ALWAYS_VALID`), amdgpu refuses to export such a buffer as a dma-buf, and this server exported every host blob as soon as it created it, then refused the blob when the export failed. rutabaga_gfx also exports every virgl blob once at creation, and virglrenderer logs the kernel's refusal. The guest side is the RADV patch in [guest-mesa](../guest-mesa/README.md#the-vulkan-export-fix-release-amdvirtio2). Neither side fixes the swapchain alone.

**The change.**

- Server [`0050`](patches/server/0050-Export-only-the-host-blobs-that-the-guest-can-map-or.patch): `resource_create_blob` exports a host blob only if the guest created it with `USE_MAPPABLE`, `USE_SHAREABLE` or `USE_CROSS_DEVICE`, and `RESOURCE_MAP_BLOB` refuses a blob created without `USE_MAPPABLE`. This also fixes round 8's review F1 ("Known issues", item 4).
- [`rutabaga_gfx/0001`](patches/rutabaga_gfx/0001-rutabaga_gfx-virgl-export-a-blob-only-if-the-guest-c.patch): `create_blob()` exports a virgl blob at creation only under the same three flags.
- Server [`0051`](patches/server/0051-Take-rutabaga_gfx-that-exports-only-blobs-the-guest-.patch) takes rutabaga_gfx from `../rutabaga_gfx` through `[patch.crates-io]`, as the server already takes vhost and vm-memory, and extends round 1's GPU test. A package must ship that tree: rutabaga_gfx 0.1.85 plus the rutabaga_gfx patch.
- The diagnostic run ck3 showed where the last 5 refused exports came from: rutabaga's own export at the creation of 128 KiB VRAM objects that the guest can neither map nor share ([ck3](../../evidence/bare-metal-diagnostics-20261210/README.md)). With the change, fewer blobs hold a dma-buf in the server, which also lowers round 8's open-files pressure.

| Check | Result | Evidence |
|---|---|---|
| Server tests with 0050, 0051 and the patched rutabaga_gfx, `cargo test --locked --offline --features xen` (Fedora 41 image, rustc 1.91.1, no GPU) | 114 passed, 18 ignored (the GPU tests), 0 failed | [`cargo-test-server-ck3.log`](evidence/vk-export/cargo-test-server-ck3.log) |
| GPU tests with 0050, 0051 and the patched rutabaga_gfx: `cargo test --locked --features xen -- --include-ignored` on the AMD host's render node (Debian 13, no Xen; update r6 of the R4.3 packages) | 132 passed, 0 failed, 0 ignored, in 9 suites; server tree `46b1bc36` | [`gpu-test-full.txt`](evidence/vk-export/update-r6/gpu-test-full.txt), `receipt.tar.xz: vk-export/update-r6/HANDOFF-update-r6-excerpt.md` |
| Control: 0050 with stock rutabaga_gfx 0.1.85 from crates.io and 0051's test file | exit 101: 131 passed, 1 failed: `a_host_blob_that_is_neither_mappable_nor_shareable_is_not_exported_on_the_gpu` at `vhost_user.rs:1896`, after rutabaga logged `failed to get dmabuf fd: Operation not permitted` | [`gpu-test-no0051.txt`](evidence/vk-export/update-r6/gpu-test-no0051.txt) |
| Control: 0051 and all tests, with `renderer.rs` from before 0050 | exit 101: 128 passed, 4 failed, exactly the 4 tests that 0050 adds | [`gpu-test-no0050.txt`](evidence/vk-export/update-r6/gpu-test-no0050.txt) |
| Round 2's 0050 alone | 114 passed, 18 ignored | `receipt.tar.xz: vk-export/out-r2/logs/cargo-test-server.log` |
| Control: 0050's parent with round 2's test file | 113 passed; the new offline test fails: the unfixed server tried to map a blob created without flags, and the request ended `ERR_UNSPEC` (4608) instead of `ERR_INVALID_PARAMETER` | [`cargo-test-server-pre0050.log`](evidence/vk-export/cargo-test-server-pre0050.log) |
| `cargo fmt --check`, `cargo clippy --all-targets` | fmt clean; 17 warnings, as without the change | `receipt.tar.xz: vk-export/out-r2/logs/clippy-server-ck3.log` |
| The rutabaga_gfx change | 16 lines added, 1 removed; `rustfmt --check` clean before and after; `Cargo.lock` loses only rutabaga_gfx's `source` and `checksum` lines | [`r2-ck3-fix.log`](evidence/vk-export/r2-ck3-fix.log) |
| Release build with 0050, 0051 and the patched rutabaga_gfx | sha256 `8b4ec79f9e7f923ed154357231c5f270b28d1dbcba807e90d87be8ae9f2dc50d`, 0 warnings | [`srv-ck3-release.log`](evidence/vk-export/srv-ck3-release.log) |
| Exports | `git am` of each patch on a fresh clone of its base gives the round-2 tree; the base's tree differs | [`verify-exports.log`](evidence/vk-export/verify-exports.log) |
| The rutabaga_gfx base | the crate's SHA-256 equals the `Cargo.lock` checksum that 0051 removes; its files equal the lane's base except `Cargo.lock` and `.cargo-ok`; the patch applies to the crate's own files | [`crate-provenance.txt`](evidence/vk-export/crate-provenance.txt) |
| On the bare-metal candidate Qubes R4.3.2: round 1's server (0050 alone) as a diagnostic build | with round 1's RADV, the client presented both nonces; the server still logged 5 failed exports, all from rutabaga's export at creation (DIAGNOSTIC, NOT EVIDENCE) | [vk and ck3](../../evidence/bare-metal-diagnostics-20261210/README.md) |

Since then, update r6 of the R4.3 packages ran the GPU tests in the three configurations that round 2's review asks for (the rows above). They ran with the transport lane's toolchain (rustc 1.100.1) and its native-only virglrenderer, not in the package's Fedora 41 build root (`receipt.tar.xz: vk-export/update-r6/HANDOFF-update-r6-excerpt.md`). Not run yet: checkpoint 4's live run with round 2's binaries, and any run of round 2's server in a qube.

**Reviews.** Gemini, direct route (`google/gemini-4-carbon`), as the ledger records (`receipt.tar.xz: vk-export/review-ledger-excerpt.md`). Round 1 (`st_01a25e68`) gave ACCEPT-WITH-FIXES with 2 MAJOR and 2 MINOR findings, handled in round 2 ([copy](evidence/reviews/review-series-vk-export.md)). Round 2 (`st_01a25ee4`) gave ACCEPT-WITH-FIXES with no blocker: F1 (MAJOR) is the runs above, and F2-F4 (MINOR) are under "Known issues", item 7 ([copy](evidence/reviews/review-series-vk-export-r2.md)). Fable: incomplete. The lane's handoffs are `receipt.tar.xz: vk-export/out/HANDOFF.md` and `receipt.tar.xz: vk-export/out-r2/HANDOFF.md`.

## The frontend lifecycle fix (frontend 0044-0046 and the units patch)

**What broke.** On the bare-metal candidate, stopping a running qube's GPU frontend (`systemctl stop xen-vhost-frontend@<xid>`) hung the qube: one vCPU never ran again, and only `qvm-kill` recovered ([diag5](../../evidence/bare-metal-diagnostics-20261210/README.md), DIAGNOSTIC, NOT EVIDENCE). The frontend handled no signal, so SIGTERM ended it without any teardown, and its IOREQ server stayed enabled. Xen does not answer for an IOREQ server whose emulator is gone, so a vCPU that had sent it a request, or that touched the device later, waited forever. A killed or crashed frontend left the same state.

**The change.**

- [`0044`](patches/frontend/0044-xdm-Return-an-error-for-an-IOREQ-server-that-is-gone.patch): mapping a range of an IOREQ server that is gone returns `ENOENT` instead of panicking.
- [`0045`](patches/frontend/0045-guest-Answer-what-vCPUs-wait-for-before-the-IOREQ-se.patch): the frontend stops serving a guest in a fixed order. It disables the server (Xen then answers device reads with all ones itself), stops the serving thread, answers each request that a vCPU still waits for, wakes again each vCPU that has an answer it has not taken, waits at most 1 s until every vCPU took its answer, and then destroys the server, or leaves it to Xen if a vCPU does not run in time.
- [`0046`](patches/frontend/0046-main-Stop-serving-the-guests-at-a-termination-signal.patch): SIGTERM, SIGINT, SIGHUP and a panic in any thread make the frontend stop serving its guests before it ends. Its exit status says what is left: 0 after a normal end or a signal, 1 after an error or a panic, 3 if a guest could not stop being served.
- The units patch, in [qubes-lending](../qubes-lending/README.md#the-frontend-lifecycle-fix-units-patch-0001): after any other end of the frontend (SIGKILL, a crash, a stop timeout, status 3), the unit's `ExecStopPost=+` hook destroys the domain that this start of the unit served, and says why in the journal.

So a stopped frontend leaves its qube running with a device that reads all ones, and a frontend that could not stop cleanly takes its qube down instead of hanging it.

| Check | Result | Evidence |
|---|---|---|
| Frontend tests at the final commit `567c894` | 117 passed, 0 failed | `receipt.tar.xz: frontend-death/out-r3/logs/r3-test-567c894.log` |
| The round-3 tests against round 2's behaviour | exactly the 6 new tests fail; 111 pass | `receipt.tar.xz: frontend-death/out-r3/logs/r3-tests-on-round2-behaviour.log` |
| One-line mutants of rounds 2 and 3 | 51 of 51 killed, each by a named test: 40 in the frontend, 11 in the launcher | [`RESULTS-frontend.txt`](evidence/frontend-death/RESULTS-frontend.txt), [`RESULTS-units.txt`](../qubes-lending/evidence/frontend-death/RESULTS-units.txt) |
| `cargo fmt --check`, `cargo clippy --all-targets` | the same upstream findings at the same places as at round 6's `af8aec1`; no new finding | `receipt.tar.xz: frontend-death/out-r3/logs/r3-fmt.log`, `receipt.tar.xz: frontend-death/out-r3/logs/r3-clippy.log` |
| Exports | each series applies with `git am` to its base and gives the lane's tree; the units patch has no binary hunk, and GNU `patch -p1` applies it too | [`patch-replay.log`](evidence/frontend-death/patch-replay.log) |
| Nested Xen, `losewake` (a LAB ONLY fault build): the serving thread answers a request without waking the vCPU, then `systemctl stop` | round 2 (before): HANG; it left the server to Xen after 1 s and exited 0, vCPU 0 stayed blocked and no probe was answered. Round 3 (after): NO_HANG_ALL_ONES; it woke vCPU 0 again, the vCPU took its answer, then 22 probes read `0xFFFFFFFF`, and the server was destroyed | [before](evidence/frontend-death/nested/b3-r2lab2-losewake-t1/case.log), [after](evidence/frontend-death/nested/b3-r3lab-losewake-t1/case.log) |
| Nested Xen, `pause`: a request in flight, the domain paused, then SIGTERM, which forces the 1 s timeout | rounds 2 and 3: NO_HANG_ALL_ONES; round 3 logged "Left the IOREQ server of domain 3 to Xen", exited 0 and spared the domain; after the unpause, 1 answer, then 15 probes read all ones | `receipt.tar.xz: frontend-death/out-r3/nested/records/b3-r3-pause-t1/` |
| Nested Xen, in flight: SIGSTOP, 3 s, SIGTERM, SIGCONT | rounds 2 and 3: NO_HANG_ALL_ONES | `receipt.tar.xz: frontend-death/out-r3/nested/records/b3-r3-inflight-t1/` |
| Nested Xen, `teardown` (LAB ONLY): disable and destroy fail with EIO, then `systemctl stop` | rounds 2 and 3: exit 3, and the hook destroyed the domain and logged why | `receipt.tar.xz: frontend-death/out-r3/nested/records/b3f-r3lab-teardown-b-t2/` |
| Nested Xen, `panic` (LAB ONLY): the serving thread panics at its next request | rounds 2 and 3: NO_HANG_ALL_ONES; round 3 answered the waiting request, exited 1 and spared the domain | `receipt.tar.xz: frontend-death/out-r3/nested/records/b3-r3lab-panic-t1/` |
| Nested Xen, SIGKILL | rounds 2 and 3: the hook destroyed the domain and logged why | `receipt.tar.xz: frontend-death/out-r3/nested/records/b3-r3-sigkill-t2/` |
| Nested Xen, `hostfirst`: the server unit SIGKILLed first, the frontend's termination thread held | rounds 2 and 3: the frontend was aborted after `TimeoutStopSec=`, and the hook destroyed the domain | `receipt.tar.xz: frontend-death/out-r3/nested/records/b3f-r3-hostfirst-c-t1/` |

The nested bed is a KVM guest on an Intel build host that runs the candidate's Xen (4.19.6-7.virtgpulab2). Its guests are created with `xl`, with no qubesd or libvirt, and the GPU server is the frontend's test double. Each case waits for 3 answered probes of a 2-vCPU guest, applies its method and watches 25 s. Six more runs, in which the guest stalled while it booted, before any device use, gave no result; the receipt keeps them (`receipt.tar.xz: frontend-death/out-r3/HANDOFF.md`, the section on the nested runs). The `losewake`, `teardown` and `panic` runs used LAB ONLY fault builds, which are never shipped.

The reviews ran on the direct Gemini route (`google/gemini-4-carbon`), as the ledger records (`receipt.tar.xz: frontend-death/review-ledger-excerpt.md`). The copies of rounds 1 and 2 are in `receipt.tar.xz: frontend-death/reviews/`.

| Round | Task | Verdict | Findings | Outcome | Fable |
|---|---|---|---|---|---|
| 1 | `st_01a25eff` | REJECT | 9: F1-F4 BLOCKER (the hook could destroy a same-UUID restart on a reused domain ID; `BindPaths=` without `-` aborted the hook when the server unit ended first; teardown errors were swallowed, so the hook spared a stuck domain; no shutdown guard in `reserve()`), F5-F7 MAJOR, F8-F9 MINOR | all fixed in round 2 | incomplete |
| 2 | `st_01a25f95` | ACCEPT-WITH-FIXES | F1, F2 and F4-F9 fixed, F3 partly; 5 new: NF1 and NF2 MAJOR (the end could race a release in progress; a vCPU whose wake was lost was not woken again, and the 1 s timeout branch had not run on Xen), NF3-NF5 MINOR | fixed in round 3 | incomplete |
| 3 | `st_01a26014` | **ACCEPT** | NF1-NF5 fixed, 0 regressions, 0 new findings | final ([copy](evidence/reviews/review-series-frontend-death-r3.md)) | incomplete |

What stays open is "Known issues", item 8.

## Review history, rounds 2 to 8

Each round fixed the findings of the review before it. Round 7 instead did two items that its brief set. The verdicts are those of the Gemini reviews (`google/gemini-4-carbon`, direct route), as the orchestrator's review ledger records them (`receipt.tar.xz: evidence/reviews/review-ledger-transport.md`). Round 1's review gave REJECT with 12 findings, 4 of them BLOCKER. **Fable:** no Fable review exists for this work. The provider's safeguards stopped Fable reviews of this subject, so each row records Fable as "incomplete".

| Round | Part | What the round fixed (its handoff in the receipt) | Mutants killed | Gemini review | Fable |
|---|---|---|---|---|---|
| 2 | frontend, vhost, rust-vmm-xen | the round-1 findings that this part owns (`HANDOFF-r2-frontend.md`) | 31 of 32; the survivor is explained | REJECT, 8 findings, 1 BLOCKER (a guest reset killed the server through a second `SET_OWNER`), both parts | incomplete |
| 2 | server | its round-1 findings and N2, with three documented deviations (`HANDOFF-r2-server.md`) | 16 of 16 | (the same review) | incomplete |
| 3 | frontend, vhost, rust-vmm-xen | round 2's F1 (frontend side), F2, F3, F4, F5 and F8, and Xen Store transactions (`HANDOFF-r3-frontend.md`) | 30 of 30 | REJECT, 9 findings, 2 BLOCKER (a ring stop or reset raced with processing; a worker that died on guest input was acknowledged as a reset), both parts | incomplete |
| 3 | server, server-vhost (new) | the server part of the reset contract (F1), F6 and F7 (`HANDOFF-r3-server.md`) | 15 of 15 | (the same review) | incomplete |
| 4 | frontend | the findings 3, 4, 5, 6 and 9 of round 3's review (`HANDOFF-r4-frontend.md`) | 19 of 19 runs of 18 mutants | ACCEPT-WITH-FIXES, 4 findings | incomplete |
| 4 | server | the findings 1, 2, 7 and 8 (`HANDOFF-r4-server.md`) | 12 of 13; the 13th survives as predicted | REJECT, 8 findings (B1: guest-sized allocations in decoding abort the server) | incomplete |
| 5 | frontend | M1, M2, m1 and m2 (`HANDOFF-r5-frontend.md`); then a hygiene pass merged frontend 0009-0011 into one commit with the same tree (`HANDOFF-r5-hygiene.md`) | 10 of 10 | ACCEPT-WITH-FIXES, 5 findings | incomplete |
| 5 | server, server-vhost | all seven findings of round 4's server review (`HANDOFF-r5-server.md`) | 20 of 21; the 21st survives as expected | ACCEPT-WITH-FIXES, 3 findings | incomplete |
| 6 | frontend, vhost, rust-vmm-xen: **final** | M1, M2, m1, m2 and m3 (`HANDOFF-r6-frontend.md`) | 7 of 7 | **ACCEPT**, 3 MINOR ([copy](evidence/reviews/review-series-transport-r6-frontend.md)) | incomplete |
| 6 | server | M1, M2 and m1 of round 5's server review (`HANDOFF-r6-server.md`) | 6 of 6 | reviewed together with round 7 | incomplete |
| 7 | server | G1, the global ring's fences on asynchronous work, and U1, the guest-declared lengths of memory entries (`HANDOFF-r7-server.md`) | 7 of 7 | rounds 6 and 7: REJECT, 4 findings, 2 BLOCKER (descriptor-declared lengths were trusted, up to 64 GiB allocations; the entry bound used the guest-chosen blob size) | incomplete |
| 8 | server and vm-memory (new): **final** | the four findings, six gaps of its own audit, and a race in round 5's code (`HANDOFF-r8-server.md`) | 37 of 37 | **ACCEPT**, 2 MINOR ([copy](evidence/reviews/review-series-transport-r8-server.md)) | incomplete |

The older review copies are in the receipt under `evidence/reviews/`.

PF-2 was a fix for [the slow shutdown after the GPU server dies](#known-limitation-slow-shutdown-after-the-gpu-server-dies): the frontend would close its devices' XenStore state when it exits. All three rounds were rejected, so no PF-2 patch ships, and the rejected patches are not published. Gemini (`google/gemini-4-carbon`) reviewed each round over the direct route; the copies are as written.

| Round | Commit on the frontend branch (not published) | Gemini review | Findings | Fable |
|---|---|---|---|---|
| PF-2, round 1 | `7f5722d` | REJECT ([copy](evidence/reviews/review-pf2-frontend.md)) | 5: 2 BLOCKER, 2 MAJOR, 1 MINOR. Devices that the frontend forgot before XenStore reached Closed could stay open at exit, and the exit path could close devices that another frontend or the toolstack still owned. It unplugged the devices of a guest whose serving thread had already gone, and a lock that panics when poisoned could stop the cleanup. It moved to Closing and to Closed in two separate XenStore transactions. | incomplete |
| PF-2b, round 2 | `af95671` | REJECT ([copy](evidence/reviews/review-pf2b-frontend.md)) | 4: 1 BLOCKER, 2 MAJOR, 1 MINOR. A stale entry could write Closed over a device that had just been added again, and so unplug the frontend's own new device. On two paths libxl still waited 10 s, and the frontend reported itself ready even when it had not claimed the device. Locks held across XenStore round trips could keep the exit from disabling the guests' IOREQ servers. A close that failed once was never retried. | incomplete |
| PF-2c, round 3 | `76d78ca` | REJECT ([copy](evidence/reviews/review-pf2c-frontend.md)) | 4: 2 BLOCKER, 1 MAJOR, 1 MINOR. Set-up could map the device onto an IOREQ server that had exited or was not disabled, or close the device of a guest that was not released. A removed device stayed marked as taken, and a failed set-up could overwrite the state of a directory that had been created again. An error path for a closed device also caught other failures and skipped the close. Closed was written a second time after the device was forgotten. | incomplete |

Fable: incomplete for all three rounds (not launched; stopped by a provider safeguard on this subject).

## Known issues

These are open in the final heads. They are for the next version.

1. **The frontend's round-6 review: 3 MINOR findings** ([copy](evidence/reviews/review-series-transport-r6-frontend.md)):
   - F1: if the backend goes away or a reply times out inside `reset_vhost_user()`, the epoll thread wakes on the hang-up before the kill event is written and sends a spurious configuration interrupt (`generic.rs:276`).
   - F2: `Drop for XenFrontend` does not tear down devices that are up. Their `Arc` cycles keep `Drop for Generic` from running when the frontend unwinds on a Xen Store error (`frontend.rs:251`).
   - F3: `join_within()` always spawns a joiner thread. It exits with status 1 when that spawn fails, even if the thread it waits for already ended, and it calls `std::process::exit(1)` inside the library (`generic.rs:368`).
2. **The library's stall policy (`join_within`).** When a thread of an activation cannot be stopped within its deadline, `vhost-user-frontend` ends the whole process (patch 0021). That is round 6's fail-closed decision. A library user that wants another policy would need a hook. The exit also skips the destructors of the process's other devices; the process exit still unmaps their grants and closes their files (`receipt.tar.xz: HANDOFF-r6-frontend.md`, section "Open risks", 1 and 4).
3. **Liveness gap: a thread stuck in a lending ioctl.** Such a thread holds `ShmemHandler`'s lock, so a Status 0 write blocks in `ShmemHandler::stop()` before it reaches the bounded join. The device hangs and fails closed, with no second activation, but the process does not end by itself (same section, 2).
4. **What round 8 leaves open** (`receipt.tar.xz: HANDOFF-r8-server.md`, sections "Not done" and "Open risks"; [review copy](evidence/reviews/review-series-transport-r8-server.md)):
   - review F1: the server keeps an exported file descriptor for `HOST3D` blobs that are neither mappable nor shareable, and `resource_map_blob()` does not enforce `USE_MAPPABLE` (`renderer.rs:852`, `:889`). Fixed since by server patch 0050 ("The Vulkan export fix");
   - review F2: vm-memory's new fallible paths fail with `EINVAL`, or map an untouched grant page, on 0-byte `NO_ADVANCE_MAP` slices, and its CHANGELOG overstates how much of `Bytes` became fallible, because `load` and `store` still dereference the unmapped address;
   - each host blob holds one or two file descriptors in the server, so with the default limit of 1024 open files a guest gets about 500 shareable host blobs. The Qubes unit should set `LimitNOFILE`;
   - the server assumes that the frontend maps the virtqueues in advance, which it does. A ring mapped only when used would crash the server instead of failing;
   - the renderer's own allocations are bounded only by the renderer and the GPU driver. A `MemoryMax` on the server's unit bounds all of them;
   - the ring count is found with fences on a scratch context, and virglrenderer logs its refusal of the first ring beyond the count as an error line;
   - unchanged from earlier rounds: a refused request's fence still signals in a Linux guest. A global fence after a synchronous command completes at once, even while an earlier SUBMIT_3D without a fence still runs. A fenced request on the cursor queue gets a response without the fence flag. Round 5's open risks 1 to 5 also stay (`receipt.tar.xz: HANDOFF-r5-server.md`, section "Open risks");
   - not done: refusing a second `ATTACH_BACKING` until `DETACH_BACKING` (the overlap is bounded at 16 MiB instead), and a change to virtio-queue's `Reader` and `Writer`, which the server no longer uses on guest data.
5. **Inherited by the frontend:** a failed activation still leaves the device in DEVICE_NEEDS_RESET until the guest resets it, and Linux does not reset it by itself. The thread tests need a user that `RLIMIT_NPROC` binds, so they fail as root (`receipt.tar.xz: HANDOFF-r6-frontend.md`, section "Open risks", 3 and 5).
6. **Not checked: the frontend's own vm-memory.** The frontend (xen-vhost-frontend) vendors stock vm-memory 0.18.0. Round 8 patched vm-memory only for the GPU server, so that a failed grant mapping is an error there instead of a panic. Whether the frontend's own use of vm-memory can reach the same panic has not been checked. For the shipped package, the orchestrator ran the %prep stage (`rpmbuild -bp`) of the R4.3 source RPM and compared the result with the vm-memory branches: the server's prepared `vm-memory/src/volatile_memory.rs` is byte-identical to vm-memory's `lending` tip `4a91fe4`, and the frontend's `vendor-frontend/vm-memory-0.18.0` is identical to `v0.18.0`. That comparison is the orchestrator's; its record is not in this component.

7. **The Vulkan export fix's round-2 review: 3 MINOR findings** ([copy](evidence/reviews/review-series-vk-export-r2.md)):
   - F2, provenance: the `../rutabaga_gfx` tree is the published crate rutabaga_gfx 0.1.85, `rutabaga_gfx-0.1.85.crate` with SHA-256 `52e4747a81e5e40e8f4b0d74bab0cadf675c9a470a3d75bad5989cd7c3a64fbe`, made from upstream magma-gpu/rutabaga_gfx commit `0090af0cad5d360a93a4521b5b61c9d8bc38c6a6`. The lane imported cargo's unpacked copy as a local commit, `2f704d14`, the base in [`patches/series.tsv`](patches/series.tsv), which exists nowhere else. Its tree is the crate's files without the crate's `Cargo.lock` and with cargo's marker file `.cargo-ok`, and the patch applies to the crate's own files as well ([`crate-provenance.txt`](evidence/vk-export/crate-provenance.txt), made by this publication pass). The R4.3 packaging must ship the crate by its SHA-256 plus the patch, and its tools, which know vm-memory as the only patched crate, must learn rutabaga_gfx. A submission to crosvm needs the `rutabaga_gfx/` path prefix and crosvm's `BUG=` and `TEST=` lines.
   - F3: the server still accepts the vrend-only blob type `HOST3D_GUEST`, which skips 0050's size check against the exported buffer. The frontend's `check_backing` still refuses to lend beyond the buffer, so this does not reach out of bounds. The smallest fix rejects `HOST3D_GUEST` in `resource_create_blob`.
   - F4: the rutabaga_gfx patch still calls the export for guest-RAM blobs that are mappable or shareable. The call fails without a log line or a leak, so it is harmless, but it should be skipped before the patch goes to crosvm.

8. **The frontend lifecycle fix: what stays open.** Stopping or killing a running qube's GPU frontend hung the qube on the bare-metal candidate ([diag5](../../evidence/bare-metal-diagnostics-20261210/README.md), DIAGNOSTIC, NOT EVIDENCE); [the frontend lifecycle fix](#the-frontend-lifecycle-fix-frontend-0044-0046-and-the-units-patch) ends that hang. Its limits:
   - it ran only in nested Xen inside KVM on an Intel build host, with the frontend's test double as the GPU server; not on bare-metal Qubes, and not on AMD;
   - the race between `forget()` and `exit_guests()` (review finding NF1) is shown by a unit test only;
   - a release that times out (a vCPU that does not run for 1 s, as in a paused domain) leaves the IOREQ server to Xen, and it holds one of the domain's 8 IOREQ server slots until the domain is destroyed. After 8 such releases of one domain (7 for an HVM qube, whose device model holds one), a new start of its frontend cannot create its server, and the qube runs on without the GPU. Only dom0 can cause such releases. This follows from the Xen source; it was not run;
   - Xen 4.19 has no domain generation counter: between the hook's last read and its destroy, a toolstack that reused a domain ID at once could put a new domain there. Qubes R4.3 never reuses an ID before a reboot;
   - stop timeouts still end in SIGABRT with a core dump. Round 2's other side finding, Qubes Xen's domctl lock leak, is in [xen-lending](../xen-lending/README.md#outside-the-gpu-path-a-domctl-lock-leak-in-qubes-xen-patch-1011).
9. **The server's `Invalid ring_idx value: 10` line at start (benign).** At every start on the bare-metal candidate, virglrenderer's amdgpu native context logs `ERROR rutabaga_gfx::virgl_renderer] drm: amdgpu_renderer_submit_fence:1173: [1|ring count]: Invalid ring_idx value: 10 (must be in [0, 9] range)` (diag2, diag3 and the vk run in [the bare-metal diagnostics](../../evidence/bare-metal-diagnostics-20261210/README.md)). It is the refusal that the server's ring-count probe causes (item 4), and the server keeps running.
10. **The frontend's frequent `Invalidate Ioreq type is Not implemented`.** In diag3 the frontend logged it 4 times at start, 18 times during one `render-check --native` run and 3 times at shutdown, and kept serving. The diagnostic records count it as not a failure; what the frontend should do with these requests is open.
11. **Slow shutdown after the GPU server dies: a known limitation of this release.** In the measured case, a qube whose GPU server had died took 36 s instead of 8 s to shut down, and libxl logged `unable to remove device ... - rc -9`. No fix ships; see [the section below](#known-limitation-slow-shutdown-after-the-gpu-server-dies).

## Known limitation: slow shutdown after the GPU server dies

When a qube's GPU server dies while the qube runs, the qube takes much longer to shut down. In the measured case, `qvm-shutdown --wait` took 36.4 s instead of 8.0 s, and libxl logged:

```
libxl: libxl_device.c:1232:device_backend_callback: Domain 99:unable to remove device with path /local/domain/0/backend/virtio/99/0 - rc -9
```

The qube still shuts down. This is a delay, not a security or isolation issue, and no acceptance check depends on it. It is a limitation of the frontend series published here (0001-0046) and of the r9 packages, which the measurement used.

The cause: the frontend's unit is bound to the GPU server's unit (`BindsTo=`), so systemd stops the frontend when its vhost-user peer, the server, dies. The frontend releases the qube's IOREQ server and exits, but it leaves the backend state of its devices in XenStore at Connected (4). At shutdown, libxl writes Closing (5) and waits for Closed (6) until its removal timeout, `LIBXL_DESTROY_TIMEOUT`, ends after 10 s. It then logs the line above and `libxl__devices_destroy failed`, and destroys the domain anyway.

One control run with the server alive and one test run with the server killed (`systemctl kill --signal=SIGKILL`) measured this. Both used the reproducer below, on the bare-metal Qubes R4.3.2 candidate during the live run, between 14:23 and 14:25 UTC on 2026-12-11.

| Part | Control: server alive | Test: server killed | Source |
|---|---|---|---|
| From `qvm-shutdown` to libxl's device removal (the guest shuts down; libvirt sees it) | about 6.7 s (estimate) | 25.0 s | libxl's removal started at 14:23:46.537 in the control ("Removed device 98 / 0") and at 14:24:23.85 in the test (its error at 14:24:33.853, minus 10 s) |
| libxl removes the virtio device | 0.01 s: the frontend answered Closing with Closed | 10.0 s, then rc -9 | the libxl log and the frontend's journal |
| Domain destroy, libvirt cleanup, qubesd events, `qvm-shutdown` returns | about 1.35 s (assumed equal) | 1.35 s | the live run's timeline |
| Total, `time qvm-shutdown --wait` | 8.021 s | 36.395 s | the reproducer's output |

The test took 28.4 s longer. libxl's wait is exactly 10 s of that. The other 18.4 s pass before libxl starts the removal, and they were not measured: libxl logs only errors, and the qubesd and libvirt journals have no line in that window. The test killed the server 1.6 s after the guest created the device, while the guest was still starting. The guest kept the dead device bound, because its driver unplugs a device only when the backend state goes to Closing or Closed. So the 18.4 s are probably the guest's own shutdown waiting on that device. This is inferred, not measured.

No fix ships. Three rounds of a fix, PF-2, were rejected in review ([review history](#review-history-rounds-2-to-8)), and the rejected patches are not published. A safe close must write Closed only into a device directory that the frontend still serves. The toolstack can remove a device directory and create it again, and XenStore has no generation number that would show the sandboxed frontend that the directory is new. So a safe close needs an ownership token that the frontend can check, or help from the toolstack. That needs a design discussion with upstream.

The reproducer is [`evidence/slow-shutdown/scripts/d0-diag-pf2.sh`](evidence/slow-shutdown/scripts/d0-diag-pf2.sh), with the library it sources, [`d0-lib.sh`](evidence/slow-shutdown/scripts/d0-lib.sh). Both are unchanged from the live run. In dom0, put both files into a directory named `scripts/` and run `sudo bash scripts/d0-diag-pf2.sh`. It needs an opted-in qube named `gpu-a` that is halted, and it checks both. It starts the qube twice and kills the server in the second run. For each run it prints the time of each step, the backend state just before the shutdown and the new libxl lines, and it writes its records under the directory that holds `scripts/`. On an affected system the test run's backend state before the shutdown is still 4 although the server is dead, its libxl lines include the `rc -9` line, and its shutdown takes at least 10 s longer than the control's.

## Upstream candidates

Read on 2026-12-09 with `git ls-remote` and from the files at each main ([`evidence/upstream-main-check.txt`](evidence/upstream-main-check.txt), made by this publication pass; its script is `receipt.tar.xz: evidence/upstream-main-check.sh`). Rows marked "round N" rest on that round's handoff, section "Upstream". Each named head still equals the head that the round read.

| Upstream project and main | Candidate | Commits (patch) | Does upstream main still have it? |
|---|---|---|---|
| QubesOS/qubes-virtgpu-host, `main` `b81683f9`, the series base | every server fix below, in this project's own copy of the vhost-device-gpu code | server 0004-0049 | yes: main is the base |
| rust-vmm/vhost-device, vhost-device-gpu, `main` `50c73d0a` | SUBMIT_3D's guest-declared size and fence count are unchecked (round 5, B1) | `ed2922d` (0025) | yes (round 5) |
| (same) | a refused fence keeps its request waiting; a descriptor made available again while its command waits is taken (round 5, M1) | `930c909` (0026), `63e45d1` (0028) | not checked at vhost-device main (round 5); yes at qubes-virtgpu-host main |
| (same) | a capset response is written with `write()` and counted whole (rounds 5 and 6) | `5f5480b` (0029), `ce4dba7` (0035) | yes (rounds 5 and 6) |
| (same) | a fenced command on the cursor queue returns its index to the control queue (round 6, M1) | `833c590` (0033), its fence half | yes (round 6) |
| (same) | memory entries are not bounded by their resource (round 7, U1) | `ccb05e0` (0037) | yes (round 7) |
| (same) | descriptors are mapped whole; the response room, fences, cursor-queue commands, blob sizes, empty entries and the numbers of contexts, resources and attachments are unchecked (round 8) | `0d01928` (0040) to `e7ad943` (0049) | yes (round 8) |
| rust-vmm/vhost, vhost-user-backend, `main` `2a8b867a`, 30 commits after the base `4cc2d89c` | `read_kick()`: EAGAIN ends the worker, and a kick is judged by the vring's enabled flag alone (round 5, M3) | `a66dbf4` (0006) | yes: `vring.rs` is unchanged since the base |
| (same) | `RESET_DEVICE` keeps the vrings' state (round 5, m3) | `b5f221b` (0010) | yes: `reset_device()` at main (`handler.rs:318-330`) is the base's (`handler.rs:279-291`) |
| (same) | API that the server needs: `worker_ended()`, `vring_stopped()`, `shutdown_handle()` before `start()` | `8c31328` (0007), `82d05a5` (0008), `cd0ac89` (0009) | proposals, not bug fixes |
| rust-vmm/vm-memory, `main` `4837300`, 6 commits after v0.18.0 | a grant map stays when `mmap()` fails; a failed on-demand mapping is unwrapped, so every accessor panics; a copy maps the whole slice (round 8) | `886245d` (0001), `86c868c` (0002), `4a91fe4` (0003) | yes for the first two: `src/mmap/xen.rs` is unchanged since v0.18.0, and line 1012 still unwraps. For the third, round 8 found none of main's 6 commits on it ([round 8's check](evidence/r8-server/vm-memory-upstream-check.txt)) |
| rust-vmm/vm-virtio, virtio-queue, `main` `87bf4247` | `Reader::read()` and `Writer::write()` map each whole slice with `ptr_guard()`, which panics when the mapping fails (round 8) | none: not this series' to write | yes: `descriptor_utils.rs:242` and `:338` |
| valpackett/vhost, vhost-user-frontend, `main` `bc63e49d` (the base `800061f7` is not on main; main's crate differs from it by vhost's older Master and Slave names, `&Arc<GuestRegionMmap>` for `&GuestRegionMmap` in four lines, and one import path) | the guest's memory stays mapped after a reset (round 5, M1) and after a failed activation (round 6, M1); `Drop` only writes the kill event (round 6, m3) | `d43a67c` (0018), `f37719f` (0020), `88c2fdb` (0024) | yes: main's `generic.rs` sets `guest_memory` in `activate()` (line 231), and neither `reset()` nor `Drop` clears it |
| (same) | the backend's own requests are read without a deadline (round 5, M2); a broken request channel ends the thread but leaves the connection open (round 6, m2, in part) | `7b61e82` (0019), `ea794ee` (0023) | yes: apart from those names, types and import, main's crate equals the base, so rounds 5 and 6's reading of the base applies |
| QubesOS/xen-vhost-frontend, `xenbus` `3c14c57b`, the series base | none: round 5 found its Status bugs in this series' own code | - | - |
| QubesOS/rust-vmm-xen, `virtio-pvh` `008c3b6f`, the series base | none named by the handoffs | - | - |

Round 8 notes that vm-memory upstream needs a DCO `Signed-off-by`, which these exports do not carry. Whoever submits them adds their own.

## Upstream sync (2026-12-11)

QubesOS moved vhost to QubesOS/vhost `xen-frontend` and force-pushed rust-vmm-xen's `virtio-pvh`. [`qubes-sync/`](qubes-sync/README.md) holds our vhost and rust-vmm-xen series rebased onto both, with their review fixes (vhost `0025` and `0026`, rust-vmm-xen `0009`), and frontend patches `0047`, which builds the published frontend series against them, and `0048`, which adds the `domctl-0x17` feature that Qubes R4.3 builds need. They are checked by builds and unit tests only; the shipped packages and the live runs use the series in `patches/`.

The shipped rust-vmm-xen series was refreshed the same day: in `0005` and `0006`, three xen-store test literals now spell their bytes so that clippy's `octal_escapes` check passes, and one test assert is rustfmt-wrapped. Nothing outside xen-store's tests changes; `0007` and `0008` differ only in their line numbers and blob hashes, and `0001`-`0004` are byte-identical. [`evidence/octal-fix/`](evidence/octal-fix/) has the range-diff, the lint counts before and after, the format check of every commit and the test run.

## What this does not show

- Except the frontend lifecycle fix's nested runs, none of the results above ran on Xen, in a qube or on bare-metal Qubes. The packaged frontend and server ran on the bare-metal candidate Qubes R4.3.2 only in diagnostic runs ([records](../../evidence/bare-metal-diagnostics-20261210/README.md), DIAGNOSTIC, NOT EVIDENCE), and so did round 1 of the Vulkan export fix's server, as a diagnostic build. In the tests, no grant, privcmd, event channel or Xen Store took part. The grant device is a test double everywhere (`/dev/null`, vm-memory's own `ioctl()` double, a preloaded gntdev double), and memfds stand in for the guest's grants.
- The frontend lifecycle fix's nested runs ran in nested Xen inside KVM on an Intel build host, with guests that `xl` created, no qubesd or libvirt, and the frontend's test double as the GPU server. The `losewake`, `teardown` and `panic` runs used LAB ONLY fault builds.
- The release of a failed grant map was not seen on a real gntdev.
- No Linux or Mesa guest sent these requests: the guest is the tests' own memory and descriptors. That Mesa's native-context drivers stay within the server's maximums comes from reading Mesa 26.2.8's source, not from a run.
- The GPU tests and the end-to-end cases ran on the build host's AMD Radeon iGPU, under Debian 13 without Xen. Nothing measured rendering. The ring count was seen for this GPU only (10 rings).
- The frontend's log output was not seen at run time: without Xen, the release binary stops when it opens the Xen device.
- Round 8's race fix is tested one order at a time on one thread. Two threads racing for real is round 5's test, run 50 times on the build host, never on a real Qubes reset.
- The memory figures that round 8's handoff marks as "estimate" are not measured.
- No Fable review exists (see "Review history").

## Files

- `patches/<series>/`: the final series, exported with `git format-patch` from each base, each with its `SHA256SUMS`. `patches/SHA256SUMS` covers every patch, and [`patches/series.tsv`](patches/series.tsv) names each base's upstream repository, its full SHA, the date it was read and the lane tip that the series reproduces.
- `evidence/`: only the files that the results above cite, plus the two final reviews as marked copies ("copy as written; host alias replaced") and `upstream-main-check.txt`.
- `evidence/frontend-death/` and `evidence/reviews/review-series-frontend-death-r3.md`: the files that the frontend lifecycle fix's results cite, and the copy of its round-3 review.
- `evidence/slow-shutdown/scripts/` and `evidence/reviews/review-pf2-frontend.md`, `review-pf2b-frontend.md` and `review-pf2c-frontend.md`: the reproducer of [the slow shutdown](#known-limitation-slow-shutdown-after-the-gpu-server-dies) with the library it sources, unchanged from the live run, and the copies of PF-2's three rejected reviews.
- `SHA256SUMS`: every file here except `README.md` and the files named `SHA256SUMS`.

## Source pins

| Series | Upstream | Base (read 2026-12-09) | Lane tip, branch `lending` (not pushed) |
|---|---|---|---|
| `frontend` | https://github.com/QubesOS/xen-vhost-frontend, branch `xenbus` | `3c14c57b16212d9c722d40b24cc9ad788ed2be03` | `567c8943f37e0957936d2593e8151c500b3f533b` on branch `lending-r3`: patches 0044-0046 on round 6's `af8aec17cc75daf04f6a22257b4caf9ab8511d78` |
| `vhost` | https://github.com/valpackett/vhost | `800061f7496f3792a3bf6f3f1be6622192216899` | `88c2fdb04999ac94089c8f42f5d09019d9934527` |
| `rust-vmm-xen` | https://github.com/QubesOS/rust-vmm-xen, branch `virtio-pvh` | `008c3b6f42c5dd341bb44757dead0739f5f43b42` | `1b4bf8c65e4851a7f57fb502c77e0de2de763412`. Until 2026-12-11 it was `0809a482fee6211cded4d48a4f921c4a92290e0f`, which r8 and r9 were built from; the two differ only in xen-store's tests ([octal fix](evidence/octal-fix/)) |
| `server` | https://github.com/QubesOS/qubes-virtgpu-host, branch `main` | `b81683f9b12d2e6aa3713da060af6aea92660d7b` | `3256f8c8d59a6c4c2384b3826985741049b6645d`: patches 0050 and 0051 on `ab1413c6419bdac188dc0aa5e60c4fd3f6d3131f`, which has the tree of round 8's `e7ad94303aa022044ff9f0931876660cded192df` (branch `vk-export-r2` in the vk-export lane) |
| `server-vhost` | https://github.com/rust-vmm/vhost | `4cc2d89ce4897fd90c4bbaf920a5f89a4420547c` | `b5f221bde301b7ea11861f2bc2e3bfa5b34a2c00` |
| `vm-memory` | https://github.com/rust-vmm/vm-memory, tag `v0.18.0` | `b6404d240d639a231abcd2b2db5a4b79ca43059c` | `4a91fe449901c495e5952b819738f03c443414dd` |
| `rutabaga_gfx` | crate rutabaga_gfx 0.1.85, https://crates.io/crates/rutabaga_gfx (`.crate` SHA-256 `52e4747a81e5e40e8f4b0d74bab0cadf675c9a470a3d75bad5989cd7c3a64fbe`), made from https://github.com/magma-gpu/rutabaga_gfx commit `0090af0cad5d360a93a4521b5b61c9d8bc38c6a6` | `2f704d14a6d8b7fc4b016c8536a1c08e90238727`, the vk-export lane's import of cargo's unpacked crate: the crate's files without `Cargo.lock`, plus `.cargo-ok` (read 2026-12-10) | `879ea6c3da271e78585d0ba522f7daf4323588be` (branch `vk-export-r2`) |

## Receipt

[`receipt.tar.xz`](receipt.tar.xz) is optional and not needed for review. The Vulkan export fix's records are under `vk-export/`: both rounds of the vk-export lane without the staged binaries, which `vk-export/NOT-IN-RECEIPT.txt` names by SHA-256. Otherwise it holds the transport lane's records at the lane's paths, so the handoffs' paths resolve once it is unpacked here. It contains all 14 handoffs (`HANDOFF.md` for round 1, then `HANDOFF-r<round>-<part>.md`), every run record of `evidence/` that is not in the tree, the earlier rounds' patches (`patches-round2/` to `patches-round7/` and `patches-round5-pre-hygiene/`), the lane's scripts (`bin/`, the `build/r*-frontend-tools/` directories and two end-to-end harnesses), the carried inputs (`inputs/`), the older reviews and the ledger excerpt (`evidence/reviews/`), and the upstream check's script. A file cited as `receipt.tar.xz: <path>` is that member. Two handoffs that name the provider are marked copies, and their first line says what was replaced. Twelve lane files are left out, and `LEFT-OUT.txt` in the receipt names each with its SHA-256 and the reason: four scan scripts and three check scripts whose own search pattern holds the provider's name, three scan logs that repeat such patterns, and two scratch copies of upstream source. The lane's binaries, build trees and containers are also left out.

Update r6's GPU test records are under `vk-export/update-r6/`: the first attempt of the full run, whose record ends with exit status 1 after the same test summary, the test script, the excerpt of the r43-repo lane's handoff, and `SOURCES.txt`, which names each file's source.

The frontend lifecycle fix's records are under `frontend-death/`: the lane's three rounds (`out/`, `out-r2/` and `out-r3/`) with their handoffs, tests, mutant logs and nested records, and the copies of the round-1 and round-2 reviews. `frontend-death/NOT-IN-RECEIPT.txt` lists what is published outside the receipt and what is left out.

```sh
sha256sum -c SHA256SUMS
mkdir receipt && tar -xJf receipt.tar.xz -C receipt
(cd receipt && sha256sum -c ../receipt.SHA256SUMS)
```
