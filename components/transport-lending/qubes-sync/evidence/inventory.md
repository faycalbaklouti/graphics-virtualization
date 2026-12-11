<!-- Published copy of the upstream-sync lane's inventory.md (sha256 881a282055ecfda047a2725daf2a80142cceaa69223c45b555fdf7c4ada2eb67): copy as written; a host alias replaced by `<second build host>` (2); nothing else is changed. -->
# Inventory (upstream-sync, step 1)

Upstream heads read with `git ls-remote` on <second build host> at 2026-12-11T08:24:12Z to 08:24:22Z (`heads/*.refs`, `heads/read-at.txt`); linux-qclaptops at ~08:31Z.
Our series: public repo `main` f18afca36bd9 (components/*), transport heads in the frontend-death lane clones (frontend `lending-r3` 567c8943, tree 1cd3b5c9ba33 = r8; vhost 88c2fdb0; rust-vmm-xen 0809a482).
Out of scope by the brief: Xen staging 2886b63d series (xen-lending patches/, xen-pvh-layout staging/ and xen-4.20/), Linux master b83b037f series (privcmd-lending patches/, gntdev-restrict). guest-mesa targets Mesa and Fedora, not Qubes.

| ID | Series | Target repo and branch | Our base | Today's head | Step 2 result | Action |
|---|---|---|---|---|---|---|
| T1 | transport `frontend` (46) | QubesOS/xen-vhost-frontend `xenbus` | 3c14c57b | 3c14c57b (unchanged) | clean: 46/46 `git am`, no 3-way; tree 1cd3b5c9ba33 = r8 frontend tree | apply check |
| T2 | transport `vhost` (24) | QubesOS/vhost `xen-frontend` (new home; was valpackett/vhost `val/luuuukvzunpo`) | 800061f7 | 4c3ab320 | conflict: 24/24 fail on 4c3ab320 (crate moved to `vhost-user-frontend/`); on old base 800061f7: clean, tree c7f93f41f701 = 88c2fdb0 | apply check, then rebase (step 3) |
| T3 | transport `rust-vmm-xen` (8) | QubesOS/rust-vmm-xen `virtio-pvh` | 008c3b6f | a521dc7f (force-pushed) | conflict: 0001-0006 clean, 0007 and 0008 conflict in `xen-store/src/xs.rs`; on old base 008c3b6f: clean, tree c3acfdc6dff7 = 0809a482 | apply check, then rebase (step 3) |
| T4 | transport `server` (51) | QubesOS/qubes-virtgpu-host `main` | b81683f9 | b81683f9 (unchanged) | clean: 51/51 `git am`; tree not compared (lane tip 3256f8c8 is not on <second build host>) | apply check |
| V1 | virtgpu-host 0001-0004 | QubesOS/qubes-virtgpu-host `main` | b81683f9 | b81683f9 (unchanged) | clean: 4/4 | apply check |
| E1 | xen-events 0001-0006 | QubesOS/xen-vhost-frontend `xenbus` | 3c14c57b | 3c14c57b (unchanged) | clean: 6/6 | apply check |
| R1 | xen-routing 0001 | QubesOS/xen-vhost-frontend `xenbus` | 3c14c57b | 3c14c57b (unchanged) | clean: 1/1 | apply check |
| Q1 | qubes-lending core-admin 0001-0003 | QubesOS/qubes-core-admin `main` | cbc49fc8 | e27c86b6 (moved) | clean: 3/3 on moved `main` | apply check |
| Q2 | qubes-lending core-admin-v4.3.53 0001-0003 | QubesOS/qubes-core-admin `release4.3` (tag v4.3.53) | 16d5a733 | 16d5a733 (unchanged) | clean: 3/3 | apply check |
| Q3 | pvh-config 0001 + gpu-lifecycle 0002 | QubesOS/qubes-core-admin `main` | afb19463 | e27c86b6 (moved) | clean: 2/2 on moved `main` | apply check |
| Q4 | qubes-lending qubes-core-libvirt-main 0001-0003 | QubesOS/qubes-core-libvirt `main` (12.8.0-2) | 7f449469 | 7f449469 (unchanged) | clean: 3/3; `%prep` (libvirt 12.8.0, `git am` of 20 Qubes + 2 ours): 22/22 clean | apply check (git am + spec %prep) |
| Q5 | qubes-lending qubes-core-libvirt-v10.5.0-3 0001-0004 | QubesOS/qubes-core-libvirt `release4.3` (tag v10.5.0-3) | 6075db6b | 6075db6b (unchanged) | clean: 4/4; `%prep` (libvirt 10.5.0, 19 Qubes + 3 ours): 22/22 clean | apply check (git am + spec %prep) |
| Q6 | pvh-config 0021 (libvirt 12.8.0, Patch0021) and 10.5.0-3/0020 (Patch0020) | QubesOS/qubes-core-libvirt `main` / `release4.3` | 7f449469 / 6075db6b | unchanged | `%prep` clean: 0021 after main's 20 (21/21), 0020 after release4.3's 19 (20/20) | spec %prep check |
| X1 | xen-lending qubes-vmm-xen-r4.3 1300-1312 | QubesOS/qubes-vmm-xen `release4.3` (tag v4.19.6-7) | 9a0e6ec3 | 9a0e6ec3 (unchanged; `main` moved to 9b0525df) | `%prep` clean: 80 Qubes + 12 ours, `patch -p1 --fuzz=0` (31 hunks at an offset) | spec %prep check |
| X2 | xen-lending qubes-vmm-xen 0001 (patch 1011 fix) | QubesOS/qubes-vmm-xen `release4.3`; also `main` | 9a0e6ec3 | 9a0e6ec3 / main 9b0525df | release4.3: clean 1/1; `main`: conflict in `1011-Always-allocate-domid-sequentially-and-do-not-reuse-.patch` | apply check |
| X3 | xen-pvh-layout 0001-0002 (Qubes Xen 4.19.6 tree) | QubesOS/qubes-vmm-xen `release4.3` %prep tree | 4.19.6-6 tree 1e04cd7c | v4.19.6-7 9a0e6ec3 | `%prep` clean: 80 Qubes + 2 ours, `--fuzz=0` | spec %prep check |
| K1 | privcmd-lending qubes-linux-kernel-r4.3 0101-0106 (carries the gntdev-restrict backport) | QubesOS/qubes-linux-kernel `main` (kernel-latest) | 44b9a3c5 (v7.3.7-1-latest) | e5a69ec5 (v7.3.7-2-latest, moved) | `%prep` clean on today's main: 16 Qubes (incl. xsa544-linux-1/2, xsa546-linux) + 6 ours = 22, `--fuzz=0` (12 hunks at an offset); control on v7.3.7-1-latest gives the lane's tree d004904937f7 exactly | spec %prep check |
| B1 | guest-blob vm-memory pin | QubesOS/rust-vmm `os-handle` | 22ad377c | f811a5d0 (fast-forward) | step 6 | step 6 |
| G1 | guest-kernel recipe pin (no patches) | valpackett/linux-qclaptops (default branch `uwu-next`) | d447dae5 | b97bcfe6 (moved) | n/a | none: no patch series; a pin refresh is a separate rebuild |
| D1 | r43-dom0-packages recipe (no patches) | qubes-vmm-xen v4.19.6-7, qubes-linux-kernel v7.3.7-1-latest, qubes-core-libvirt v10.5.0-3, qubes-core-admin v4.3.53, qubes-builderv2 12fc331b | as listed | only qubes-linux-kernel moved (v7.3.7-2-latest); builderv2 `main` 12fc331b unchanged | see Q2, Q5, X1, K1: all clean | covered by Q2, Q5, X1, K1 |
| N1 | gpu-selection (withdrawn, no patches) | QubesOS/qubes-virtgpu-host `main` | b81683f9 | b81683f9 | n/a | none |
| N2 | xen-hostmem (superseded by memory lending) | - | - | - | n/a | none: not for submission |
| N3 | r43-vm-packages spec + 0001, units 0001 | our own spec and units (no Qubes upstream) | - | - | n/a | none: not Qubes-targeted |
| N4 | transport server-vhost (10), vm-memory (3), rutabaga_gfx (1) | rust-vmm/vhost `main`, rust-vmm/vm-memory tag v0.18.0, crate 0.1.85 | 4cc2d89c / b6404d24 / 0.1.85 | 2a8b867a / tag unchanged / - | not checked (not Qubes) | none: rust-vmm and crates.io, not Qubes |

## Conflicts and the minimal fix for each

- T2 vhost on QubesOS/vhost `xen-frontend`: every patch fails because the crate moved from `crates/vhost-user-frontend/` to `vhost-user-frontend/`, and Val's 09ebdce ("Fix rebase, do not require vm-memory RFC PR 108, simplify") and 4c3ab32 (queue sizes per type) rewrote the same files. Fix: rebase with rename detection (step 3, branch `qubes-sync`).
- T3 rust-vmm-xen on `virtio-pvh`: upstream 12404fd ("xen-ioctls, xen-store: use Error::other()") rewrote error lines inside the two blocks that our 0007 replaces; 0008 fails only because 0007 did. Fix: keep 0007's blocks (step 3, branch `qubes-sync`).
- X2 patch-1011 fix on qubes-vmm-xen `main`: `main` builds Xen 4.22.0 and its commit 735109b ("Update to 4.22") refreshed patch 1011 (46+/47-). Fix: port the same change into main's 4.22 version of 1011 (not done here; the R4.3 target `release4.3` takes the export unchanged).

## How the checks ran

- `git am` checks: `apply-git.sh`, fresh clone per series from bare mirrors fetched 08:3xZ, each patch tried plain, then `--3way`; results in `apply/*.result`, summary `apply/summary.txt`.
- `%prep` checks: `prep-check.sh` reproduces each spec's own patch step from public sources: kernel `%autosetup -N -c -T -a 0` + `%autopatch -p1` (our patches as Patch101-106), Xen `%autosetup -p1` (ours as Patch1300-1312 after Patch1202), libvirt `%autosetup -S git_am`. Sources: linux-7.3.7.tar matches the SHA-256 in privcmd-lending's README; xen-4.19.6.tar.gz and both libvirt tarballs pass `gpgv` with the keys in the packaging repos. Results in `prep/*.result`, summary `prep/summary.txt`.
