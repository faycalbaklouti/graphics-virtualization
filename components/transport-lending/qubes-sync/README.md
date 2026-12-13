# Upstream sync: the frontend's crates on today's Qubes branches (2026-12-11)

On 2026-12-11 two crates that the frontend builds against moved. vhost now lives in QubesOS/vhost, branch `xen-frontend`, and rust-vmm-xen's branch `virtio-pvh` was force-pushed. This directory holds our vhost and rust-vmm-xen series rebased onto both, one new frontend patch that builds against them, and the fixes for the review of the rebased series. The shipped packages r8 and r9, and every live run, use the series in [`../patches/`](../patches/). The rebased series here are checked by builds and unit tests only.

| Series | Base (read 2026-12-11) | Head (not pushed) | Patches |
|---|---|---|---|
| vhost | https://github.com/QubesOS/vhost, branch `xen-frontend`, `4c3ab320fafc7f9654d32813d01aa2971c1b0dea` | `a2d8e93f85344a9c0b3c9db886f1f7e6d7386d67` | [`patches/vhost/`](patches/vhost/): 26, a rename commit, 23 of ours and two fixes for upstream (`0025`, `0026`). Our first patch is dropped, because the new base already has it |
| rust-vmm-xen | https://github.com/QubesOS/rust-vmm-xen, branch `virtio-pvh`, `a521dc7f11d6ffeda73ab1e04a0dc70e97cb82a8` | `5deb74f3fb9c79c8907af4998577d7e426f25c3e` | [`patches/rust-vmm-xen/`](patches/rust-vmm-xen/): 9, the 8 rebased ones and `0009`, which exports the domctl interface version |
| frontend | https://github.com/QubesOS/xen-vhost-frontend, branch `xenbus`, `3c14c57b16212d9c722d40b24cc9ad788ed2be03` (unchanged) | `e80065714cbc224cebf6246e214b0694480762b1` | the published [`0001`-`0046`](../patches/frontend/), then [`patches/frontend/`](patches/frontend/): `0047` and `0048` |

`0047` points the frontend's `vhost` and `vhost-user-frontend` dependencies at the rebased vhost tree, so both use one vhost crate, and follows the renamed types and the test backend's new trait signature. Build the frontend, vhost and rust-vmm-xen side by side as path dependencies, as the packages do.

On Qubes R4.3, every cargo command for the frontend must pass `--features domctl-0x17`. That includes `cargo build`, `cargo test` (an RPM's `%check`) and `cargo clippy`. Commands that check rust-vmm-xen on its own must pass `--features xen-ioctls/xen_domctl_interface_version_0x17`. Xen 4.19.6, which R4.3 ships, speaks domctl interface 0x17. rust-vmm-xen now defaults to 0x18, the interface of Xen 4.22, and Xen 4.19.6 refuses it. The frontend's `get_dom_size()` sends that domctl on every device setup. A command without the feature still compiles 0x18, with no warning. `0048` adds the feature and a compile-time check. A build that sets the feature but ends up with another interface version stops with an error.

## Results

| Check | Result | Evidence |
|---|---|---|
| Every other series this repository ships for Qubes, against today's heads | applies unchanged. Only the Xen patch-1011 fix needs a port for qubes-vmm-xen `main`, which builds Xen 4.22; `release4.3` takes it as it is | [`apply-summary.txt`](evidence/apply-summary.txt), [`prep-summary.txt`](evidence/prep-summary.txt) |
| Each rebased commit builds | vhost 26 of 26, rust-vmm-xen 9 of 9. The first 24 and 8 were checked when they were rebased. This round checked the new ones and rebuilt every rust-vmm-xen commit with domctl 0x17 | [`vhost-check-summary.txt`](evidence/vhost-check-summary.txt), [`rust-vmm-xen-check-summary.txt`](evidence/rust-vmm-xen-check-summary.txt), `PERCOMMIT` lines in [`summary.txt`](evidence/review-fixes/summary.txt) and [`rvx-percommit.txt`](evidence/review-fixes/rvx-percommit.txt) |
| Each series reapplies | `git am` of each series onto a fresh clone of its base gives the head's tree exactly. Without the 4 new patches it gives the previous head's tree. The 33 patches published before are unchanged byte for byte | [`export.txt`](evidence/review-fixes/export.txt) |
| The frontend for R4.3, with `--features domctl-0x17` | builds with 0 warnings. S12's test command passes 117, 25 and 6 tests (25: the new `0026` test). Clippy's 2 findings and rustfmt's 3 files are the 5 recorded before, none new | `r43-build`, `s12-test` and `s12-lint` in [`summary.txt`](evidence/review-fixes/summary.txt) |
| The frontend, r9's sources against the rebased stack | both build (0 warnings rebased, 5 for r9); S12's test command passes 117, 24 and 6 tests on both; lint findings drop from 8 to 5, none new in any tree. For the rebased stack, only the build used 0x17 (see Correction) | [`build-r9/`](evidence/build-r9/), [`build-sync/`](evidence/build-sync/) |
| The crates' own suites | vhost-user-frontend 25 and 25 (with `xen`), vhost 96, rust-vmm-xen 68 with domctl 0x17 and 68 with 0x18. Before the fixes: 24, 24, 95 and 68 (62 at the base). vhost-user-backend's tests do not compile at the new base, with or without our series | [`build-suites/`](evidence/build-suites/), `CHECK` lines in [`summary.txt`](evidence/review-fixes/summary.txt) |
| Clippy and rustfmt on the changed crates | no new findings. vhost and vhost-user-frontend (rustc 1.93.1 with clippy): the same 5 findings in 2 kinds at the head and at its parent `611724a`. rust-vmm-xen with domctl 0x17: 0 findings at the head and at its parent. rustfmt flags one `use vm_memory::{...}` in vhost's `message.rs`, already at upstream's base `4c3ab320`; `0025` and `0026` leave rustfmt's diff as it was. rust-vmm-xen's head passes rustfmt | `vhost-clippy` and `vhost-fmt-percommit` in [`recheck-lint.txt`](evidence/review-fixes/recheck-lint.txt), `rvx-clippy` and `PERCOMMIT rust-vmm-xen` in [`summary.txt`](evidence/review-fixes/summary.txt) |
| rust-vmm-xen's test literals | three xen-store test literals no longer trip clippy's `octal_escapes` (the bytes are the same), and one assert is rustfmt-wrapped. xen-store's 6 tests pass. The first round's numbers come from `28b560e6`, before this fix, which touches only those tests | [`../evidence/octal-fix/`](../evidence/octal-fix/) |
| guest-blob's vm-memory pin | QubesOS/rust-vmm `os-handle` moved to `f811a5d05cef9c483b822960f82fd4dee334ad01`, which builds with the `xen` feature but breaks every build without it (`RawFd` is not imported in `vm-memory/src/mmap/mod.rs`). guest-blob keeps `22ad377cdf4324b8bee8d84e11a37a16f1e52752` | [`guest-blob-probe/`](evidence/guest-blob-probe/) |

Some FAIL lines in [`summary.txt`](evidence/review-fixes/summary.txt) are check errors, not results:

- `r43-build`, `s12-test` and `rvx-tests-0x17` exited 0 with 0x17. The script wanted rustc's feature list for xen-ioctls to hold only the 0x17 feature, and cargo also passes `default`. [`recheck.txt`](evidence/review-fixes/recheck.txt) judges the same logs again, comparing only the version features: all three pass.
- The rust 1.93.1 image has no clippy and no rustfmt. So `vhost-clippy`, `vhost-fmt` and the `fmt=1` of the vhost `PERCOMMIT` lines did not run, and the `LINT` lines re-ran them with Rust's clippy and rustfmt components added.
- `LINT vhost-clippy` FAIL counted only cargo's `Checking` lines, and cargo prints `Compiling vhost`. The `LINT percommit-fmt` FAIL lines are upstream's rustfmt hunk, which the parent has too. [`recheck-lint.txt`](evidence/review-fixes/recheck-lint.txt) judges both again from the same logs: both pass.

### Correction

The first version of this README cited three results for the rebased stack that compiled domctl 0x18, not R4.3's 0x17. They are S12's test command ([`build-sync/test.txt`](evidence/build-sync/test.txt)), its lint command ([`build-sync/lint.txt`](evidence/build-sync/lint.txt)), and rust-vmm-xen's tests and rustc 1.91.1 per-commit checks ([`rust-vmm-xen-check-summary.txt`](evidence/rust-vmm-xen-check-summary.txt), [`build-suites/rvx-sync.log`](evidence/build-suites/rvx-sync.log)). Those commands passed no interface version feature. On `0047`'s tree, `cargo tree` resolves no version feature for them, so xen-ioctls took its default, 0x18 ([`p-readme-test-tree.log`](evidence/review-fixes/logs/p-readme-test-tree.log)). Only the release build got 0x17 ([`p-readme-build-tree.log`](evidence/review-fixes/logs/p-readme-build-tree.log)). This round re-ran each of them with 0x17, and the counts are the same apart from the new tests. The first round's files stay as recorded.

## Review fixes

A review of the rebased series returned three findings (see Reviews). All three are confirmed in the code. [`code-evidence.txt`](evidence/review-fixes/code-evidence.txt) gives each one's file and line at the exact commit.

| Finding | Where the code comes from | Resolution |
|---|---|---|
| QS-F1 (MAJOR): nothing made an R4.3 build use domctl 0x17 | rust-vmm-xen's additive features (upstream `54b4350`, default 0x18 since `b137317`) and our `0047`, which took xen-ioctls without a feature | fixed: rust-vmm-xen `0009`, frontend `0048` |
| QS-F2 (MINOR): unknown `xen_mmap_flags` bits passed `VhostUserMemoryRegion::is_valid()` | upstream `d3d6c33` on QubesOS/vhost `xen-frontend`, in our base and in neither vhost 0.18 release | fixed for upstream (QubesOS/vhost): vhost `0025` |
| QS-F3 (MINOR): `add_memory_region()` dropped the error of a new memory table | upstream `09ebdce` on QubesOS/vhost `xen-frontend`, in our base and in neither vhost 0.18 release | fixed for upstream (QubesOS/vhost): vhost `0026` |

### QS-F1: domctl 0x17 for Qubes R4.3

xen-ioctls picks its domctl interface version from features, and when two are on, the newest wins (`xen-ioctls/src/domctl/types.rs:19-31`). The frontend took xen-ioctls without a feature, so only a build that passed the right flag got 0x17, and nothing failed when a build did not. The recorded test and lint runs did not pass it (see Correction).

The fix keeps rust-vmm-xen's features as they are and puts the check in the frontend. Upstream made the features additive on purpose (`54b4350`, so that `--all-features` keeps working). A `compile_error!` for two versions there would undo that decision. In the frontend, the feature `domctl-0x17` says that a build is for Xen 4.19. It selects 0x17, and the frontend asserts at compile time that the selection took effect. The feature is off by default, because qubes-vmm-xen's `main` branch builds Xen 4.22, which speaks 0x18. A packaging branch only for R4.3 could turn it on by default instead. Otherwise every R4.3 build, test and lint command has to pass it.

- rust-vmm-xen `0009` exports `XEN_DOMCTL_INTERFACE_VERSION`, which sat in a `pub(crate)` module. It adds one line.
- frontend `0048` adds `domctl-0x17 = ["xen-ioctls/xen_domctl_interface_version_0x17"]` and a `const` assertion in `src/mmio.rs` that the version is 0x17 whenever the feature is on. xen-ioctls has no default features, so it needs no `default-features = false`.

| Check | Result | Evidence |
|---|---|---|
| R4.3 build, `cargo build --locked --release --features domctl-0x17` | exit 0; `cargo tree` and the flags that rustc got both show `xen_domctl_interface_version_0x17` | `r43-build` in [`summary.txt`](evidence/review-fixes/summary.txt), [`recheck.txt`](evidence/review-fixes/recheck.txt) |
| The same build when another crate also turns on 0x18 (`--features domctl-0x17,xen-ioctls/xen_domctl_interface_version_0x18`) | exit 101 with the assertion's message | `unified-0x18-refused` |
| Before the fix: `0047` with both version features | exit 0, compiled with 0x18 | `PREFIX f1-unified` |
| A build without the feature | no version feature is set, so xen-ioctls uses 0x18; `cargo check` passes with 0 warnings, because the assertion is compiled only with the feature | `plain-build-gets-0x18`, `plain-build-compiles` |
| Mutant: the assertion's `==` becomes `>=` | killed: the build with both features no longer fails | `MUTANT m-f1a`; the diff is `qubes-sync-fix/diffs/m-f1a.diff` in the receipt |
| Mutant: the feature turns on nothing | killed: the R4.3 build stops at the assertion, because it now has 0x18 | `MUTANT m-f1b`; `qubes-sync-fix/diffs/m-f1b.diff` in the receipt |

### QS-F2: unknown Xen flags in a memory region

`d3d6c33` ("fix: make xen and non-xen worlds compatible") replaced vhost 0.17.0's `None => false` with `is_none_or(|flags| flags.is_valid())`. `MmapXenFlags::from_bits()` returns `None` for an undefined bit, so a region with such a bit counted as valid. vhost `0025` writes `is_some_and` instead, one line, and adds the test `check_user_memory_region_unknown_xen_flags`.

| Check | Result | Evidence |
|---|---|---|
| The new test on the code before the fix | fails: `assertion failed: !msg.is_valid()` at `message.rs:1335` | `PREFIX f2` in [`summary.txt`](evidence/review-fixes/summary.txt), [`d1-prefix-f2.key`](evidence/review-fixes/logs/d1-prefix-f2.key) |
| The new test with the fix | passes. vhost's suite with the frontend's features passes 96 tests, 95 before and this one | `vhost-tests` |
| Mutant: `is_some_and` becomes `map_or(true, ...)` | killed by `check_user_memory_region_unknown_xen_flags` | `MUTANT m-f2`, [`m-f2.key`](evidence/review-fixes/logs/m-f2.key) |

The review also said that qubes-virtgpu-host, on vhost 0.17.0, refuses `xen_mmap_flags` 0, so the frontend's test backend (`src/fake_vu.rs`) accepts regions that the real server refuses. The server does refuse them, but vhost 0.17.0 is not the reason. vhost 0.17.0 accepts flags 0, because vm-memory's `MmapXenFlags::is_valid()` counts 0 as a Unix mapping (vm-memory 0.18.0, `src/mmap/xen.rs:445-459`). The refusal comes from our server patch [`0018`](../patches/server/0018-Refuse-guest-memory-other-than-grants-before-mapping.patch): when the service manager passes the grant device, `memory_region_file()` maps only grant regions. QubesOS/vhost accepts a region whose flags and data are both 0 as a non-Xen region (`is_xen()`, `message.rs:550-559`), and `0025` keeps that upstream design. The frontend never sends such a region: its regions carry GRANT (`src/device.rs:400`) or FOREIGN (`src/mmio.rs:749`).

### QS-F3: the error of a new memory table

Without `CONFIGURE_MEM_SLOTS`, `add_memory_region()` sends the whole memory table again. `09ebdce` changed the function's return type and replaced `return ...update_mem_table(...)` with `let _ = ...; return Ok(None);`, so a table that could not be sent counted as sent. vhost `0026` passes the error on with `?` and adds the test `a_memory_table_that_cannot_be_sent_makes_add_memory_region_fail`.

| Check | Result | Evidence |
|---|---|---|
| The new test on the code before the fix | fails: the call returned `Ok(None)` (`mod.rs:1139`) | `PREFIX f3` in [`summary.txt`](evidence/review-fixes/summary.txt), [`d2-prefix-f3.key`](evidence/review-fixes/logs/d2-prefix-f3.key) |
| The new test with the fix | passes. vhost-user-frontend passes 25 tests with and without `xen`, 24 before and this one, and S12's test command counts it too | `vuf-tests`, `vuf-xen-tests`, `s12-test` |
| Mutant: `?` becomes `.ok()` | killed by `a_memory_table_that_cannot_be_sent_makes_add_memory_region_fail` | `MUTANT m-f3`, [`m-f3.key`](evidence/review-fixes/logs/m-f3.key) |

`Error::MissingRegionFd` stays out. `VhostUserMemoryRegionInfo::try_from()` fails only for a region without a file (`vhost/src/backend.rs:108-114`), and the call fails the same way whichever variant reports it. `NoMemoryRegion` is what this code has returned for that case since it was imported from cloud-hypervisor (`8e74443`). The private `GM` alias and the removed `MmapRegion` alias also stay as upstream has them. Rust expands a type alias, so callers of the public functions that use `GM` pass `GuestMemoryAtomic<GuestRegionCollection>`. The frontend names neither alias, and its `MmapRegion` is vm-memory's.

## What this does not show

- No package was built, and nothing ran under Xen or on Qubes. An r10 frontend package from these series would need `--features domctl-0x17` on every cargo command in its spec, in `%build` and `%check` alike. It would also need a live re-check of S02 and S03, which cover device setup, the vhost-user handshake, the memory table and the queues.
- The domctl proof is from the build: cargo's feature resolution, the flags rustc got, and a compile-time assertion. No Xen 4.19.6 accepted or refused a domctl from these binaries.
- The two vhost fixes are checked by unit tests. The frontend sends FOREIGN or GRANT flags on every region and never calls `add_memory_region()`, so neither fix changes a message that the frontend sends.
- The vhost workspace's own tests need rustc 1.93.1, so they ran in the official rust 1.93.1 image. That image has no clippy and no rustfmt, so vhost's clippy and rustfmt checks ran in a copy of it with Rust's clippy and rustfmt components added ([`lintprep.txt`](evidence/review-fixes/lintprep.txt)). Everything a package builds was checked with Fedora 41's rustc 1.91.1.
- `vhost-user-backend`'s own tests do not compile at the new base, with or without our series.

## Reviews

| Review | Provider | Verdict | Findings and how they were resolved |
|---|---|---|---|
| The rebased series and `0047` (2026-12-11) | Gemini | ACCEPT-WITH-FIXES | QS-F1 (MAJOR): fixed by rust-vmm-xen `0009` and frontend `0048`. QS-F2 (MINOR): fixed for upstream by vhost `0025`. The real server refuses `xen_mmap_flags` 0 through our server patch `0018`, not through vhost 0.17.0; the test backend's acceptance of (0, 0) is upstream's design and stays. QS-F3 (MINOR): fixed for upstream by vhost `0026`; the error variant and the type aliases stay as upstream has them |
| The same | Fable | not launched (incomplete) | - |
| The fixes in `0009`, `0025`, `0026` and `0048`, and the README (2026-12-11) | Gemini | ACCEPT | QS2-F1 (MINOR): the README named the feature only for the R4.3 build, while a test or lint command without it still compiles 0x18 with no warning. Fixed in this README: it now says that every R4.3 cargo command for the frontend passes `--features domctl-0x17`, and that standalone rust-vmm-xen commands pass `--features xen-ioctls/xen_domctl_interface_version_0x17` |
| The same | Fable | not launched (incomplete) | - |

## Receipt

[`receipt.tar.xz`](receipt.tar.xz) holds the two rebase lanes' handoffs as marked copies and the full clippy output of the octal fix. Under `qubes-sync-fix/` it also holds this round's full logs, the mutant diffs, the code before each fix, the commit messages and the scripts that ran the checks. [`evidence/review-fixes/`](evidence/review-fixes/) holds this round's results and the shorter logs that they cite. [`SHA256SUMS`](SHA256SUMS) lists every file here except this README, and `receipt.SHA256SUMS` every receipt member.
