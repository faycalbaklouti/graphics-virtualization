# Upstream sync: the frontend's crates on today's Qubes branches (2026-12-11)

On 2026-12-11 two crates that the frontend builds against moved. vhost now lives in QubesOS/vhost, branch `xen-frontend`, and rust-vmm-xen's branch `virtio-pvh` was force-pushed. This directory holds our vhost and rust-vmm-xen series rebased onto both, and one new frontend patch that builds against them. The shipped packages r8 and r9, and every live run, use the series in [`../patches/`](../patches/). The rebased series here are checked by builds and unit tests only.

| Series | Base (read 2026-12-11) | Head (not pushed) | Patches |
|---|---|---|---|
| vhost | https://github.com/QubesOS/vhost, branch `xen-frontend`, `4c3ab320fafc7f9654d32813d01aa2971c1b0dea` | `611724a7ff2c8393df7a4291e7bbaac0accd4c9f` | [`patches/vhost/`](patches/vhost/): 24, a rename commit and 23 of ours. Our first patch is dropped, because the new base already has it |
| rust-vmm-xen | https://github.com/QubesOS/rust-vmm-xen, branch `virtio-pvh`, `a521dc7f11d6ffeda73ab1e04a0dc70e97cb82a8` | `5d357fb0f84adac0c43eef119e86f594fd036d69` | [`patches/rust-vmm-xen/`](patches/rust-vmm-xen/): 8 |
| frontend | https://github.com/QubesOS/xen-vhost-frontend, branch `xenbus`, `3c14c57b16212d9c722d40b24cc9ad788ed2be03` (unchanged) | `24ec5ef9d4edb868839965519c5fb3aa0f67f2bd` | the published [`0001`-`0046`](../patches/frontend/), then [`patches/frontend/`](patches/frontend/): `0047` |

`0047` points the frontend's `vhost` and `vhost-user-frontend` dependencies at the rebased vhost tree, so both use one vhost crate, and follows the renamed types and the test backend's new trait signature. Build the frontend, vhost and rust-vmm-xen side by side as path dependencies, as the packages do. For Qubes R4.3, build with `--features xen-ioctls/xen_domctl_interface_version_0x17`: rust-vmm-xen now defaults to Xen's domctl interface 0x18, and Xen 4.19.6 speaks 0x17. The frontend's `get_dom_size()` uses that interface.

## Results

| Check | Result | Evidence |
|---|---|---|
| Every other series this repository ships for Qubes, against today's heads | applies unchanged. Only the Xen patch-1011 fix needs a port for qubes-vmm-xen `main`, which builds Xen 4.22; `release4.3` takes it as it is | [`apply-summary.txt`](evidence/apply-summary.txt), [`prep-summary.txt`](evidence/prep-summary.txt) |
| Each rebased commit builds | vhost 24 of 24, rust-vmm-xen 8 of 8 | [`vhost-check-summary.txt`](evidence/vhost-check-summary.txt), [`rust-vmm-xen-check-summary.txt`](evidence/rust-vmm-xen-check-summary.txt) |
| The frontend, r9's sources against the rebased stack | both build (0 warnings rebased, 5 for r9); S12's test command passes 117, 24 and 6 tests on both; lint findings drop from 8 to 5, none new in any tree | [`build-r9/`](evidence/build-r9/), [`build-sync/`](evidence/build-sync/) |
| The crates' own suites | vhost-user-frontend 24 and 24 (with `xen`), vhost 95, rust-vmm-xen 68 (62 at the base). vhost-user-backend's tests do not compile at the new base, with or without our series | [`build-suites/`](evidence/build-suites/) |
| rust-vmm-xen's test literals | three xen-store test literals no longer trip clippy's `octal_escapes` (the bytes are the same), and one assert is rustfmt-wrapped. xen-store's 6 tests pass. The numbers above come from `28b560e6`, before this fix, which touches only those tests | [`../evidence/octal-fix/`](../evidence/octal-fix/) |
| guest-blob's vm-memory pin | QubesOS/rust-vmm `os-handle` moved to `f811a5d05cef9c483b822960f82fd4dee334ad01`, which builds with the `xen` feature but breaks every build without it (`RawFd` is not imported in `vm-memory/src/mmap/mod.rs`). guest-blob keeps `22ad377cdf4324b8bee8d84e11a37a16f1e52752` | [`guest-blob-probe/`](evidence/guest-blob-probe/) |

## What this does not show

- No package was built, and nothing ran under Xen or on Qubes. An r10 frontend package from these series would need a live re-check of S02 and S03, which cover device setup, the vhost-user handshake, the memory table and the queues.
- The vhost workspace's own tests need rustc 1.93.1, so they ran in the official rust 1.93.1 image. Everything a package builds was checked with Fedora 41's rustc 1.91.1.
- The domctl version finding comes from reading the source (Xen 4.19.6's `domctl.h`, rust-vmm-xen's feature chain and the frontend's `get_dom_size()`) and from the build's feature tree. It was not observed live.

## Reviews

No review has run on these rebased series yet.

## Receipt

[`receipt.tar.xz`](receipt.tar.xz) holds the two lanes' handoffs as marked copies and the full clippy output of the octal fix. [`SHA256SUMS`](SHA256SUMS) lists every other file here, and `receipt.SHA256SUMS` every receipt member.
