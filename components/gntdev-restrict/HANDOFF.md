IOCTL_GNTDEV_RESTRICT_DOMID = _IOC(_IOC_NONE, 'G', 13, sizeof(struct ioctl_gntdev_restrict_domid)) = 0x2470d; 'G' 13 was free, so the brief's number stands. Round-3 commits: 4e96f23ad6b072139617f2e66e7de2588c3f45d1 (tests) on 004fdbb7f1734a8464c8477511d4f8ebc5bb09fa (feature); round 1's were 58f1590194d0 and 2d052d4ed52f.

# HANDOFF: gntdev-restrict lane

Rounds 2 and 3 (2026-12-09): see "Round 2" and "Round 3" at the end. Round 3 supersedes the commits, patches, artifacts and evidence paths of every section above it, round 2's included.

Lane directory: `/srv/qubes-lab/runs/lending.QfgOPc8i/gntdev` on the AMD build host. All paths below are relative to it.

The Linux grant device (`/dev/xen/gntdev`) gets a per-file domain restriction, `IOCTL_GNTDEV_RESTRICT_DOMID`, modelled on `IOCTL_EVTCHN_RESTRICT_DOMID`. A restricted file can only map, copy or convert grant references of one domain. Builds, checkpatch, KUnit and mutation checks are recorded below. Nothing here ran against Xen: the runtime test belongs to the nested lane.

## Commits

Clone: `linux/` (`git clone --shared` of `src/linux-master`), branch `gntdev-restrict`, base `b83b037f934ea2bca81cc159e11e6814bb435ac7` (Linux 7.4.0-rc6, "Merge branch 'ternary-nospec'", 2026-12-08). Author and committer `sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com>`, trailer `Co-authored-by: sisyphus-dev-ai <...>`, no Signed-off-by.

| Commit | Subject | Files |
|---|---|---|
| `2d052d4ed52fb42c0c0582770c816c944b3be5c8` | xen/gntdev: add ioctl to restrict a file to one domain | `include/uapi/xen/gntdev.h`, `drivers/xen/gntdev-common.h`, `drivers/xen/gntdev.c`, `drivers/xen/gntdev-dmabuf.c` (+128 -2) |
| `58f1590194d084f224fc0a4580f56a5a128984ce` | xen/gntdev: add KUnit tests for IOCTL_GNTDEV_RESTRICT_DOMID | `drivers/xen/tests/gntdev_kunit.c` (new), `drivers/xen/.kunitconfig` (new), `drivers/xen/Kconfig`, `drivers/xen/gntdev.c` (+583) |

## Exported patches

`patches/` (from `git format-patch b83b037f9..gntdev-restrict`; sums also in `patches/SHA256SUMS`):

| File | sha256 |
|---|---|
| `0001-xen-gntdev-add-ioctl-to-restrict-a-file-to-one-domai.patch` | `bff6ee0f0ca1f9b843427461333ca34893dd961c7f8a9d19a67a93ddf3d262ca` |
| `0002-xen-gntdev-add-KUnit-tests-for-IOCTL_GNTDEV_RESTRICT.patch` | `0de900237cf59f7338b497dca1b149267fc1d3bd50ad190c747e782d0267a65c` |

Both apply to the base with `git apply --check` (`evidence/patches-apply-check-on-base.log`, exit 0). Patch 1 does not depend on patch 2. Patch 2 is the test and can be dropped without touching patch 1.

## Interface and semantics (patch 1)

- UAPI, `include/uapi/xen/gntdev.h`: `struct ioctl_gntdev_restrict_domid { domid_t domid; };` (2 bytes) and `#define IOCTL_GNTDEV_RESTRICT_DOMID _IOC(_IOC_NONE, 'G', 13, sizeof(struct ioctl_gntdev_restrict_domid))`. The 'G' numbers on master were 0-3 and 7-12 in `gntdev.h` and 5-7 in `gntalloc.h`; `Documentation/userspace-api/ioctl/ioctl-number.rst` already reserves 'G' 00-0F for these two headers, so it needs no change. Value on x86 and Arm: `0x2470d`, built from the installed UAPI header (`evidence/ioctl-number-probe.log`).
- Set once per open file and never lifted, with the event channel device's error codes and order: an already restricted file gets `-EACCES` (checked before the argument is read), a bad pointer `-EFAULT`, and domain 0 or any reserved ID (`>= DOMID_FIRST_RESERVED`, which includes `DOMID_SELF`) `-EINVAL`. The value is set with `cmpxchg()`, so two racing calls cannot both succeed. `priv->lock` is not held across `copy_from_user()`, because mmap takes it under the mmap lock.
- On a restricted file, these fail with `-EPERM` before changing anything when they name another domain. The check is one predicate, `gntdev_domid_allowed(restrict_domid, domid)` in `gntdev-common.h`, which compares all 32 bits of the domain IDs that map and dma-buf requests carry. Each call site applies it to every domain the request names:
  - `IOCTL_GNTDEV_MAP_GRANT_REF`: every entry is checked after the array is copied in and before the map is inserted. A refused map is freed and `index` is not written back.
  - `IOCTL_GNTDEV_GRANT_COPY`: on a restricted file, a first pass reads every segment and checks the grant-reference sides (`gntdev_copy_seg_allowed()`, which reads a side's domain only when its `GNTCOPY_*_gref` flag is set) before any segment is processed or any status is written. `gntdev_grant_copy_seg()` checks its own kernel copy of each segment again, because user space can change the array between the two passes. If another thread does that, earlier segments may already have been copied, but a refused segment never is; the UAPI comment says so.
  - `IOCTL_GNTDEV_DMABUF_EXP_FROM_REFS` and `IOCTL_GNTDEV_DMABUF_IMP_TO_REFS`: `op.domid` is checked before anything is allocated or looked up.
- Unrestricted files behave as before: the predicate accepts every domain while the file holds `GNTDEV_UNRESTRICTED_DOMID` (`(domid_t)-1`, set in `gntdev_open()`), and the first copy pass runs only on restricted files.
- Grant references inserted and dma-bufs created before the restriction stay usable, as bound event channels do after `IOCTL_EVTCHN_RESTRICT_DOMID`. Requests already running when the restriction is set use the value they read at their start.
- No new Kconfig in patch 1. Patch 2 adds only the KUnit switch `XEN_GNTDEV_KUNIT_TEST` (bool, `depends on XEN_GNTDEV && KUNIT=y`, default `KUNIT_ALL_TESTS`), following DAMON's included-test pattern.

## Build artifacts

Full x86_64 build of the final tree (`build/full-final`, config `evidence/config-full-x86_64.config`: `x86_64_defconfig` + `xen.config`, `CONFIG_XEN_GNTDEV=m`, `CONFIG_XEN_GRANT_DMA_ALLOC=y` (required by DMABUF), `CONFIG_XEN_GNTDEV_DMABUF=y`, `CONFIG_KUNIT=y`, `CONFIG_XEN_GNTDEV_KUNIT_TEST=y`, `CONFIG_WERROR=y`), GCC 16.2.1 in `localhost/lending-gntdev-build` (Fedora 44, `build/Containerfile`), kernel release `7.4.0-rc6-g58f1590194d0`:

| Artifact | sha256 | Build ID |
|---|---|---|
| `arch/x86/boot/bzImage` | `f2ec1b5acfc2ab8a3f7f6c1d260545502dcf8cdd149f247db38807ca4cc13c84` | - |
| `vmlinux` | `20dc4e520034d45e09cf88cc5172ff364d2f2cb3e3e6ab1697e244f8fb460a63` | `649305f0b125d96d4d465ab3e45e7bf1af2d34b2` |
| `drivers/xen/xen-gntdev.ko` | `9ae56d5319f4b9d17b1fafd3c50f47a24e478eed79c9e7e3ac2b8f67eae7c818` | `bee7547513121e7a7df86861c21bf2a4b27d69bf` |

The module contains both KUnit suites (`evidence/full-build-final.artifacts.txt`). The KUnit kernel (built-in driver, `build/kunit-final`): bzImage `8e0006eb80e8842c8d601b16c50e82c6580507b18ea04154f63e1545b5cabed7`, vmlinux Build ID `03d934a8fe60c37e08a133d75df3f338ecaca406`, `gntdev.o` `0933946470c8a5c0dfd599aa9380c6bd0db50548a101a7167cd5fd494f3bba60` (`evidence/kunit-final.artifacts.txt`).

## Verification

Every log under `evidence/` starts with the exact command and ends with `exit_status=`.

| Check | Result | Evidence |
|---|---|---|
| `make W=1 drivers/xen/`, base vs final, same config with `CONFIG_WERROR` off | Both exit 0. Base and final each have exactly 1 warning, the same one: `drivers/xen/manage.c:357:60` `-Wformat-truncation`, in a file this series does not touch. Warning diff is empty, so 0 new warnings. The final tree compiles the test into the module; the only config difference is `CONFIG_XEN_GNTDEV_KUNIT_TEST=y`. | `evidence/w1-base.log`, `evidence/w1-final.log`, `evidence/w1-*.warnings.txt`, `evidence/w1-warnings-base-vs-final.diff` (empty), `evidence/config-w1-base-vs-final.diff` |
| The same W=1 build with `CONFIG_WERROR=y` (defconfig's value) | Base and final both stop with exit 2 at the same pre-existing `manage.c:357` error. This is a pre-existing upstream failure with GCC 16 and W=1, which is why the comparison above turns WERROR off. | `evidence/w1-werror-base.log`, `evidence/w1-werror-final.log` |
| Full x86_64 build, `XEN_GNTDEV=m`, `XEN_GNTDEV_DMABUF=y`, KUnit test in the module, `CONFIG_WERROR=y` | Exit 0, 0 warnings, modpost clean. | `evidence/full-build-final.log`, `evidence/full-build-final.warnings.txt` (empty), `evidence/full-build-final.artifacts.txt` |
| Sparse, `make W=1 C=2 CHECK=<sparse> drivers/xen/`, base vs final | Upstream sparse `0d159c10fe7d` (2026-11-16) checks 53 files in each tree, including `gntdev.c` and `gntdev-dmabuf.c`. Base and final have the same 5 warnings, all pre-existing in `privcmd.c` (3) and `xen-pciback/pci_stub.c` (2). Diff is empty; 0 warnings in gntdev files. C=2 checks every file, a superset of C=1. The first attempt used Fedora's sparse 0.6.4, which the kernel refused ("sparse is not available or not up to date"), so no file was checked; those logs are kept under `distro-sparse-0.6.4-refused-by-kernel.*`. | `evidence/sparse-upstream-base.log`, `evidence/sparse-upstream-final.log`, `evidence/sparse-upstream-*.warnings.txt`, `evidence/sparse-upstream-warnings-base-vs-final.diff` (empty), `evidence/sparse-upstream-commit.txt` |
| `scripts/checkpatch.pl --strict` on both patches | No code findings: 0 checks and no code-style warnings. Remaining items are all process items: `ERROR: Missing Signed-off-by` (COMMON forbids Signed-off-by; the human submitter adds their DCO sign-off), `WARNING: Non-standard signature: Co-authored-by` (COMMON's required trailer), and in patch 2 `WARNING: ... does MAINTAINERS need updating?` (the new files fall under the existing XEN HYPERVISOR INTERFACE entry `F: drivers/xen/`, confirmed with `get_maintainer.pl`). With `--no-signoff`: 0 errors. | `evidence/checkpatch-strict-0001.log`, `evidence/checkpatch-strict-0002.log`, `evidence/checkpatch-strict-no-signoff-000{1,2}.log` |
| KUnit, final tree: `kunit.py run --arch=x86_64 --kunitconfig=drivers/xen` (QEMU with KVM, clean build dir) | 11 of 11 pass: `xen_gntdev_restrict_check` (2) and `xen_gntdev_restrict_ioctl` (9). Raw kernel log has no WARNING, BUG, Oops or call trace. | `evidence/kunit-final.log`, `evidence/kunit-final.raw.log`, `evidence/kunit-final.artifacts.txt` |
| KUnit without the change (P0): base plus patch 2 only | Build fails (exit 1) with 20 compile errors, all missing restriction symbols: `IOCTL_GNTDEV_RESTRICT_DOMID`, `struct ioctl_gntdev_restrict_domid`, `GNTDEV_UNRESTRICTED_DOMID`, `restrict_domid`, `gntdev_domid_allowed`, `gntdev_copy_seg_allowed`, and the new `gntdev_grant_copy_seg()` argument. | `evidence/kunit-p0-base-plus-tests.log`, `evidence/kunit-p0-base-plus-tests.errors.txt` |
| KUnit with the enforcement removed (P1): final tree with the predicate returning true and the RESTRICT case removed from the dispatch, so the interface exists but enforces nothing | 1 pass, 10 fail. Only `gntdev_test_copy_unrestricted` passes, which is right because unrestricted copies do not depend on the change. The removed dispatch leaves `gntdev_ioctl_restrict_domid` unused (one `-Wunused-function` warning, expected for this variant). | `evidence/kunit-p1-enforcement-removed.log`, `evidence/kunit-p1-enforcement-removed.raw.log`, `evidence/p1-enforcement-removed.diff` |
| Mutation check | 16 of 16 one-line mutants are killed, each by a named test. Every mutant changed exactly one line and rebuilt the object it touches (object sha256 differs from the unmutated build). The unmutated tree passes 11 of 11 before and after the run, and its objects are byte-identical after restoring. | `evidence/mutation-summary.txt`, `evidence/mutants/*.diff`, `evidence/mutants/*.log` |
| UAPI value | `IOCTL_GNTDEV_RESTRICT_DOMID=0x2470d`, struct size 2, from `make headers_install` and a `gcc -Wall -Wextra -Werror` probe. `xen/gntdev.h` was already in `usr/include/Makefile`'s `no-header-test` list before this change. | `evidence/ioctl-number-probe.log`, `evidence/ioctl-number-probe.c` |

### What the KUnit tests cover

- `gntdev_test_domid_allowed`: the predicate for unrestricted and restricted files, including domain 0, `DOMID_SELF`, `0xffff` and 32-bit IDs whose low 16 bits match.
- `gntdev_test_copy_seg_allowed`: both grant-reference sides, a refused source or destination, local buffers whose bytes alias a domain ID, and local-to-local copies.
- `gntdev_test_restrict_once`: set once, later calls fail with `-EACCES` before the argument is read or validated, and the value does not change.
- `gntdev_test_restrict_invalid`: domain 0, `DOMID_SELF`/`DOMID_FIRST_RESERVED`, `DOMID_IO`, `DOMID_XEN`, `DOMID_COW`, `DOMID_INVALID`, `DOMID_IDLE` and `0xffff` get `-EINVAL`, a bad pointer gets `-EFAULT`, none of them restricts the file, and `DOMID_FIRST_RESERVED - 1` is accepted.
- `gntdev_test_map_restricted`: three-entry arrays naming another domain first, in the middle, last, with high bits set, or as `DOMID_SELF`. Each fails with `-EPERM`, inserts nothing and writes back nothing. An all-allowed array is inserted with its grants intact.
- `gntdev_test_map_unrestricted`: any domain is accepted, and maps inserted before a later restriction stay.
- `gntdev_test_copy_restricted`: an allowed source or destination is processed (status written, then `-EFAULT` from an inaccessible page). A refused source or destination gets `-EPERM` with its status untouched. Two-segment arrays with the refused segment first or second fail with `-EPERM` and leave every status untouched.
- `gntdev_test_copy_unrestricted`: any domain is processed as before.
- `gntdev_test_copy_seg_recheck`: the second check in `gntdev_grant_copy_seg()` refuses a segment and queues nothing.
- `gntdev_test_dmabuf_exp` and `gntdev_test_dmabuf_imp`: unrestricted and allowed requests get past the check (`-EFAULT` or `-EBADF` from the next step), and another domain gets `-EPERM`.

### Test doubles (not Xen results)

The KUnit kernel runs under QEMU/KVM without Xen (`xen_domain()` is false), so these stand in for Xen. Every one is labelled in `drivers/xen/tests/gntdev_kunit.c`:

- The open file is a zeroed `struct file`; the driver only uses `private_data`.
- The misc device is a `kunit_device_register()` device, used only while `gntdev_miscdev.this_device` is NULL, because `gntdev_open()` needs a struct device for DMA when `CONFIG_XEN_GRANT_DMA_ALLOC` is set.
- `gntdev_alloc_map()` is replaced through a KUnit static stub with a map that has no pages, because the real one takes pages from the Xen balloon. `KUNIT_STATIC_STUB_REDIRECT` sits at the top of `gntdev_alloc_map()` (patch 2) and compiles to nothing without `CONFIG_KUNIT`.
- No hypercall is made or simulated. Copy and dma-buf requests are built to stop before any hypercall: an inaccessible user page gives `-EFAULT`, descriptor -1 gives `-EBADF`, and the queued copy batch is never sent.

## Mutation check

`scratch/mutate.py` applies each mutant from `scratch/mutants.json` to a clean worktree of the final commit (`linux-mut`), runs both suites with `kunit.py` in `build/kunit-mut`, and restores the file. A mutant counts as killed only if the kernel built, the tests ran, `kunit.py` failed, one of the tests named for that mutant failed, the touched object was rebuilt, and exactly one source line changed.

| Mutant | Line | Change | Result |
|---|---|---|---|
| `m01-restrict-no-early-eacces` | `gntdev.c:1078` | `if (READ_ONCE(priv->restrict_domid) != GNTDEV_UNRESTRICTED_DOMID)` -> `if (0)` | KILLED by `gntdev_test_restrict_once` |
| `m02-restrict-accepts-domid-self` | `gntdev.c:1084` | `op.domid >= DOMID_FIRST_RESERVED` -> `op.domid > DOMID_FIRST_RESERVED` | KILLED by `gntdev_test_restrict_invalid` |
| `m03-restrict-accepts-dom0` | `gntdev.c:1084` | `if (op.domid == 0 \|\| op.domid >= DOMID_FIRST_RESERVED)` -> `if (op.domid >= DOMID_FIRST_RESERVED)` | KILLED by `gntdev_test_restrict_invalid` |
| `m04-restrict-cmpxchg-result-inverted` | `gntdev.c:1089` | `op.domid) != GNTDEV_UNRESTRICTED_DOMID)` -> `op.domid) == GNTDEV_UNRESTRICTED_DOMID)` | KILLED by `gntdev_test_restrict_once` |
| `m05-open-leaves-restriction-unset` | `gntdev.c:596` | `priv->restrict_domid = GNTDEV_UNRESTRICTED_DOMID;` -> `(line deleted)` | KILLED by `gntdev_test_copy_unrestricted`, `gntdev_test_dmabuf_exp`, `gntdev_test_dmabuf_imp`, `gntdev_test_map_unrestricted`, `gntdev_test_restrict_once` |
| `m06-map-checks-first-entry-only` | `gntdev.c:677` | `for (i = 0; i < op.count; i++) {` -> `for (i = 0; i < 1; i++) {` | KILLED by `gntdev_test_map_restricted` |
| `m07-map-check-skipped` | `gntdev.c:678` | `if (!gntdev_domid_allowed(restrict_domid,` -> `if (0 && !gntdev_domid_allowed(restrict_domid,` | KILLED by `gntdev_test_map_restricted` |
| `m08-copy-first-pass-skipped` | `gntdev.c:1016` | `if (restrict_domid != GNTDEV_UNRESTRICTED_DOMID) {` -> `if (0) {` | KILLED by `gntdev_test_copy_restricted` |
| `m09-copy-first-pass-first-segment-only` | `gntdev.c:1017` | `for (i = 0; i < copy.count; i++) {` -> `for (i = 0; i < 1 && i < copy.count; i++) {` | KILLED by `gntdev_test_copy_restricted` |
| `m10-copy-second-check-skipped` | `gntdev.c:912` | `if (!gntdev_copy_seg_allowed(restrict_domid, seg))` -> `if (0)` | KILLED by `gntdev_test_copy_seg_recheck` |
| `m11-copy-dest-side-ignored` | `gntdev.c:896` | `if ((seg->flags & GNTCOPY_dest_gref) &&` -> `if (0 &&` | KILLED by `gntdev_test_copy_restricted`, `gntdev_test_copy_seg_allowed`, `gntdev_test_copy_seg_recheck` |
| `m12-copy-source-flag-ignored` | `gntdev.c:893` | `if ((seg->flags & GNTCOPY_source_gref) &&` -> `if (1 &&` | KILLED by `gntdev_test_copy_restricted`, `gntdev_test_copy_seg_allowed` |
| `m13-dmabuf-export-check-skipped` | `gntdev-dmabuf.c:741` | `if (!gntdev_domid_allowed(READ_ONCE(priv->restrict_domid), op.domid))` -> `if (0)` | KILLED by `gntdev_test_dmabuf_exp` |
| `m14-dmabuf-import-check-skipped` | `gntdev-dmabuf.c:791` | `if (!gntdev_domid_allowed(READ_ONCE(priv->restrict_domid), op.domid))` -> `if (0)` | KILLED by `gntdev_test_dmabuf_imp` |
| `m15-check-allows-every-domain` | `gntdev-common.h:113` | `return restrict_domid == GNTDEV_UNRESTRICTED_DOMID \|\|` -> `return true \|\|` | KILLED by `gntdev_test_domid_allowed` |
| `m16-check-compares-16-bits` | `gntdev-common.h:114` | `domid == restrict_domid;` -> `(domid_t)domid == restrict_domid;` | KILLED by `gntdev_test_dmabuf_exp`, `gntdev_test_domid_allowed`, `gntdev_test_map_restricted` |

The two set-once guards are independent: a second restriction is refused both by the early `-EACCES` check and by `cmpxchg()`. So no single-line mutant can let a second restriction succeed. m01 and m04 each remove one guard and are killed by the error-order and first-call checks. The race between two concurrent calls is argued from the code and not tested (see below).

## Not done, and why

- **No runtime test against Xen.** The brief assigns it to the nested lane. Nothing here mapped a real grant, called `mmap()`, made a hypercall, or exported or imported a real dma-buf. The KUnit tests reach the domain check and stop there, with the test doubles listed above.
- **No concurrency test.** The race between two `IOCTL_GNTDEV_RESTRICT_DOMID` calls (`cmpxchg()`) and a segment array changed between the two `GRANT_COPY` passes are argued from the code. The second check itself is tested directly (`gntdev_test_copy_seg_recheck`, mutant m10).
- **x86_64 only.** No arm64 build was run.
- **No independent adversarial review** was run in this lane.

## Open risks

- **Draft ABI.** 'G' 13 and `struct ioctl_gntdev_restrict_domid` are not accepted upstream yet. The qubes lane builds against `0x2470d`.
- **Domain IDs are reused.** A file restricted to domain N keeps that access when a later guest gets the ID N. The service must close its descriptor when its guest dies, as with event channels.
- **Unmap notification is not covered.** `IOCTL_GNTDEV_SET_UNMAP_NOTIFY` names an event channel port, not a domain, so it is outside the brief's list. A restricted file can still ask for one event, sent when one of its maps is unmapped, on any port that `evtchn_get()` accepts, which means any port a `/dev/xen/evtchn` user in dom0 has bound. Possible follow-up: refuse `UNMAP_NOTIFY_SEND_EVENT` on restricted files, or check the port's remote domain.
- **Earlier grants stay usable.** Maps inserted and dma-bufs created before the restriction stay usable, by design and as with event channels, and requests already running keep the value they read at their start. The launcher must restrict the file before it inserts anything or hands the descriptor on.
- **Restricted copies read each segment twice**, once in the check pass and once when processing it. This was not measured.
- **Possible upstream objections to patch 2.** Reviewers may object to the `KUNIT_STATIC_STUB_REDIRECT` line in `gntdev_alloc_map()` or to the misc-device test double. Patch 2 can be reworked or dropped without touching patch 1.
- **Domain 0 is refused, as evtchn does**, so a backend in a driver domain cannot restrict a grant device file to dom0's grants.
- **Pre-existing GCC 16 failure.** `drivers/xen/manage.c:357` breaks `make W=1` with `CONFIG_WERROR=y` on base and patched alike. This is an upstream bug, not caused by this series.

## Deviations from the brief or COMMON.md, with reasons

- **Branch name.** The branch is `gntdev-restrict`, as this lane's brief says. COMMON.md's generic name is `lending`.
- **No Signed-off-by**, per COMMON.md. That makes `checkpatch.pl --strict` report one ERROR per patch, and `--no-signoff` runs are recorded next to them.
- **"No new Kconfig"** holds for the feature, patch 1. Patch 2 adds the conventional `XEN_GNTDEV_KUNIT_TEST` switch, which KUnit needs to build the test.
- **"One helper that takes the restricted domid and the domids named by a request"** is implemented as one predicate, `gntdev_domid_allowed()`. Each call site applies it to every domain the request names, and `gntdev_copy_seg_allowed()` applies it to the two sides of a copy segment. KUnit tests both helpers directly and every call site through `gntdev_ioctl()`, including mixed arrays.
- **WERROR off for the W=1 comparison.** The base fails W=1 with `CONFIG_WERROR=y` on the pre-existing `manage.c` warning. The comparison therefore turns WERROR off, and the WERROR runs are recorded separately.
- **Sparse built from source.** Fedora 44's sparse 0.6.4 is too old for this kernel, so upstream sparse was built from source in `build/sparse-src` (no host packages installed).

## Reproduce

- Container: `podman build -t localhost/lending-gntdev-build -f build/Containerfile build/`. `build/crun` runs one command in it with `--cpus 6 --memory 12g --network=none`.
- Evidence: `build/crun bash scratch/streamA.sh` covers patches, checkpatch, W=1, the full build and the first sparse attempt. The upstream sparse rerun is recorded in `evidence/sparse-upstream-*.log`. `build/crun bash scratch/streamB.sh` covers KUnit final, P0, P1 and the mutants.
- Worktrees: `linux-base` (base), `linux-p0` (base plus patch 2), `linux-p1` (final with the enforcement removed, uncommitted, diff in `evidence/p1-enforcement-removed.diff`), and `linux-mut` (final, clean after the mutation run).


## Round 2

**Status: PASS GNTDEV-R2.** Brief: `research-20261209/phase1/small-fixes.md`, Part B. Patch 1 now refuses unmap-notification events on a restricted file, and patch 2 tests that. The new test fails on the round-1 code and passes now. Three mutants of the new check are each killed by a named test, and round 1's 16 still are. Round 1's other checks were rerun with the same results. `patches/` holds the round-2 export; round 1's is in `patches-round1/`, and round 1 stays on branch `gntdev-restrict-r1` (`58f1590194d0`). Evidence of this round is in `evidence/round2/`; each log starts with the exact command and ends with `exit_status=`. Build outputs of this round are in `build/r2-*`; round 1's are unchanged.

### What changed

- Patch 1: on a restricted file, `IOCTL_GNTDEV_SET_UNMAP_NOTIFY` with `UNMAP_NOTIFY_SEND_EVENT`, alone or with `UNMAP_NOTIFY_CLEAR_BYTE`, fails with `-EPERM` (`gntdev.c:779-781`). The check runs before `evtchn_get()`, so a refused request takes no event channel reference and changes no map. The event channel port is a port of the caller's own domain and names no foreign domain, so the restriction cannot check it.
- `UNMAP_NOTIFY_CLEAR_BYTE` alone stays allowed, because it only writes to the caller's own mapping. Unrestricted files behave as before. A bad pointer still gets `-EFAULT` and unknown action bits `-EINVAL`, both checked first.
- The UAPI comment of `IOCTL_GNTDEV_RESTRICT_DOMID` says so, and also that unmap notifications set before restricting remain in effect. Patch 1's message says the same. This closes round 1's open risk "Unmap notification is not covered".
- Patch 2 adds two KUnit cases, `gntdev_test_notify_restricted` and `gntdev_test_notify_unrestricted`, and a test double for `evtchn_get()`. Without Xen, `evtchn_get()` calls `evtchn_ops->max_channels()` while `evtchn_ops` is still NULL (`events/events_internal.h:42`), so an unrestricted request would crash the KUnit kernel.
- Patch 2 therefore adds `#include <kunit/static_stub.h>` and the line `KUNIT_STATIC_STUB_REDIRECT(evtchn_get, evtchn);` to `drivers/xen/events/events_base.c` (`:1602`). Without `CONFIG_KUNIT` the line compiles to nothing. The double (`tests/gntdev_kunit.c:54`) counts calls, records the port and returns `-EINVAL`, as `evtchn_get()` does for a port that is not bound. No test stores an event notification on a map, so releasing a test file never sends an event.
- Restricted file (`gntdev_test_notify_restricted`): `SEND_EVENT` and `SEND_EVENT|CLEAR_BYTE` fail with `-EPERM`, `evtchn_get()` is not called, and the map's notification is unchanged. `CLEAR_BYTE` succeeds and sets the notification to clear byte 3 of the map, still without a call to `evtchn_get()`.
- Unrestricted file (`gntdev_test_notify_unrestricted`): `SEND_EVENT` reaches `evtchn_get()` once, with the requested port, and returns the double's `-EINVAL`; the map is unchanged. `CLEAR_BYTE` succeeds.

### Commits (round 2)

| Commit | Subject | Files |
|---|---|---|
| `6bb4f4217a44e7c2b909c9fcad05a173234ec84e` | xen/gntdev: add ioctl to restrict a file to one domain | `include/uapi/xen/gntdev.h`, `drivers/xen/gntdev-common.h`, `drivers/xen/gntdev.c`, `drivers/xen/gntdev-dmabuf.c` (+142 -2) |
| `2e932607bcef496c369f1fd94c214830b7833cfb` | xen/gntdev: add KUnit tests for IOCTL_GNTDEV_RESTRICT_DOMID | `drivers/xen/tests/gntdev_kunit.c` (new), `drivers/xen/.kunitconfig` (new), `drivers/xen/Kconfig`, `drivers/xen/gntdev.c`, `drivers/xen/events/events_base.c` (+690) |

The change is folded into patch 1 and the test into patch 2 (amend! commits, autosquashed onto the same base, with both messages updated). Against round 1 the series changes 4 files, +128/-7. Author, trailer and the absence of Signed-off-by are as in round 1.

### Exported patches (round 2)

`patches/` (`git format-patch b83b037f9..gntdev-restrict`; sums also in `patches/SHA256SUMS`):

| File | sha256 |
|---|---|
| `0001-xen-gntdev-add-ioctl-to-restrict-a-file-to-one-domai.patch` | `e8f0f09016f6c0933630afcdc93edf7780d90fdfae4219407fc41aa321976bc6` |
| `0002-xen-gntdev-add-KUnit-tests-for-IOCTL_GNTDEV_RESTRICT.patch` | `92ab26af311603dbd5a47e7e7a719f840c1af0347124d946be764bb6e3b3d434` |

Both apply to the base with `git apply --check` (`patches-apply-check-on-base.log`, exit 0). `git am` of both onto the base gives tree `d71e32a71c8741d493f52c15d30b28a49d3db003`, the tree of `gntdev-restrict`, with 0 Signed-off-by lines and one Co-authored-by per patch (`export-reproduces-branch.log`). Patch 1 still does not depend on patch 2.

### Build artifacts (round 2)

Full x86_64 build of the final tree (`build/r2-full-final`) with round 1's configuration (`evidence/round2/config-full-x86_64.config`, identical to round 1's), kernel release `7.4.0-rc6-g2e932607bcef`, GCC 16.2.1 in `localhost/lending-gntdev-build`:

| Artifact | sha256 | Build ID |
|---|---|---|
| `arch/x86/boot/bzImage` | `0672edb72c956788fa54e5db867a75908a65ffc292eaefcbc36a89896520afe6` | - |
| `vmlinux` | `db38be32412db04843aa8742b24c297494b2eb0228247fae403e71d73e690636` | `1126d3a1525c086f8db536e228cd1f8b94318a10` |
| `drivers/xen/xen-gntdev.ko` | `31ddb22d0333a50ab0abd90f4c3110e261a00c3b3e3f36fc3639e2e1cb0180cf` | `9aa45d14b0f955213c1124d05fbef18bf66102f7` |

The module contains both KUnit suites (`full-build-final.artifacts.txt`). The KUnit kernel (`build/r2-kunit-final`, driver built in): bzImage `4d89d456c01d9d41ee35c894f29629621483c911a67f5dc66f1a243246feba1c`, vmlinux Build ID `26e52c71954adf7cf86d3362f4fa029054066ab6`, `gntdev.o` `081c1a81abdda4130d58f10c7928d106a963c1475cee8c4d1d157bd05dc5f33e`, `events_base.o` `408f24083bd487086164d1b47f08e4387899ed8e64f2505b316ec75a10b0156d` (`kunit-final.artifacts.txt`).

### Verification (round 2)

All paths are under `evidence/round2/`. The commands are round 1's, run with `build/crun` from `scratch/r2-streamA.sh`, `scratch/r2-streamB.sh` and `scratch/r2-mutate.py`.

| Check | Result | Evidence |
|---|---|---|
| KUnit, final tree: `kunit.py run --arch=x86_64 --kunitconfig=drivers/xen` (QEMU with KVM, clean build dir) | 13 of 13 pass. The raw kernel log has no WARNING, BUG, Oops or call trace | `kunit-final.log`, `kunit-final.raw.log`, `kunit-final.artifacts.txt` |
| KUnit, round-1 code with the round-2 tests (`linux-r1t`: `58f1590194d0` plus the two test files, `r1-code-r2-tests.diff`) | 12 pass and 1 fails: `gntdev_test_notify_restricted`. Its restricted `SEND_EVENT` requests return -22 (the double's `-EINVAL`) instead of -1 (`-EPERM`), and `evtchn_get()` is called twice; its `CLEAR_BYTE` checks pass. `gntdev_test_notify_unrestricted` passes there too, as it should: unrestricted files do not change | `kunit-r1-code-r2-tests.log`, `kunit-r1-code-r2-tests.raw.log` |
| Mutation check | 19 of 19 one-line mutants killed, each by a named test: round 1's 16, and three of the new check. m17 (check removed, `gntdev.c:779`) and m18 (`CLEAR_BYTE` refused too) are killed by `gntdev_test_notify_restricted`; m19 (events refused on unrestricted files, `gntdev.c:780`) by `gntdev_test_notify_unrestricted`. The unmutated tree passes 13 of 13 before and after the run, and its objects are byte-identical after restoring | `mutation-summary.txt`, `mutants/*.diff`, `mutants/*.log` |
| `make W=1 drivers/xen/`, base vs final, same config with `CONFIG_WERROR` off | Both exit 0 with exactly 1 warning, the same `drivers/xen/manage.c:357:60` `-Wformat-truncation`, in a file this series does not touch. The diff is empty, so 0 new warnings, and the final list equals round 1's. The only config difference is `CONFIG_XEN_GNTDEV_KUNIT_TEST=y` | `w1-*.log`, `w1-*.warnings.txt`, `w1-warnings-base-vs-final.diff` (empty), `w1-warnings-round1-vs-round2.diff` (empty), `config-w1-base-vs-final.diff` |
| The same W=1 build with `CONFIG_WERROR=y` | Base and final both stop with exit 2 at the same pre-existing `manage.c:357` error (upstream, with GCC 16), as in round 1 | `w1-werror-base.log`, `w1-werror-final.log` |
| Full x86_64 build, `XEN_GNTDEV=m`, `XEN_GNTDEV_DMABUF=y`, KUnit test in the module, `CONFIG_WERROR=y` | Exit 0, 0 warnings, modpost clean | `full-build-final.log`, `full-build-final.warnings.txt` (empty), `full-build-final.artifacts.txt` |
| Sparse, `make W=1 C=2 CHECK=build/sparse-src/sparse drivers/xen/` (the upstream sparse built in round 1), base vs final | 53 files checked in each tree, with the same 5 pre-existing warnings; the diff is empty, and the final list equals round 1's | `sparse-upstream-*.log`, `sparse-upstream-*.warnings.txt`, `sparse-upstream-warnings-base-vs-final.diff` (empty), `sparse-upstream-warnings-round1-vs-round2.diff` (empty) |
| `scripts/checkpatch.pl --strict` on both patches | The same findings as round 1, all process items: per patch `ERROR: Missing Signed-off-by` and `WARNING: Non-standard signature: Co-authored-by`, and in patch 2 the MAINTAINERS question. 0 checks and no code-style finding (249 and 723 lines checked). With `--no-signoff`: 0 errors | `checkpatch-strict-000{1,2}.log`, `checkpatch-strict-no-signoff-000{1,2}.log` |

**Test doubles.** Round 1's (the open file, the misc device, `gntdev_alloc_map()`) and the new `evtchn_get()` double, all labelled in `drivers/xen/tests/gntdev_kunit.c`. No hypercall is made or simulated: these are not Xen results.

### drivers/xen/.kunitconfig with the privcmd lending series

This series and the privcmd lending series (lane `privcmd`, branch `lending`) each add a new `drivers/xen/.kunitconfig`. A kernel tree that carries both series needs one merged file; applying the second series fails on that path. The two option lists do not contradict each other, so the merged file is their union. Not run here:

```
CONFIG_KUNIT=y
CONFIG_HYPERVISOR_GUEST=y
CONFIG_PARAVIRT=y
CONFIG_XEN=y
CONFIG_XEN_PV=y
CONFIG_XEN_PRIVCMD=y
CONFIG_XEN_PRIVCMD_LEND=y
CONFIG_XEN_PRIVCMD_LEND_KUNIT_TEST=y
CONFIG_XEN_GNTDEV=y
CONFIG_XEN_GRANT_DMA_ALLOC=y
CONFIG_XEN_GNTDEV_DMABUF=y
CONFIG_XEN_GNTDEV_KUNIT_TEST=y
CONFIG_TRANSPARENT_HUGEPAGE=y
CONFIG_DEBUG_KERNEL=y
CONFIG_PROVE_LOCKING=y
CONFIG_DEBUG_ATOMIC_SLEEP=y
CONFIG_KASAN=y
CONFIG_UBSAN=y
```

No change is needed upstream: each series is submitted on its own.

### Not done and open risks, changes from round 1

- Still no runtime test against Xen (the nested lane's), no concurrency test, no arm64 build, and no independent review of round 2.
- Patch 2 now also touches `drivers/xen/events/events_base.c` with the static-stub line. Reviewers may prefer another way to test this; patch 1 does not depend on it.
- Without Xen no test can complete an event request, because a stored event would be sent when the file is released. "Allowed on an unrestricted file" is shown by the request reaching `evtchn_get()`.
- Unmap notifications set before the restriction stay in effect, like maps and dma-bufs created before it. As round 1 said, the launcher must restrict the file before it inserts anything or hands the descriptor on.
- Round 1's open risk "Unmap notification is not covered" is closed by patch 1.


## Round 3

**Status: PASS GNTDEV-R3.** Brief: `research-20261209/phase1/gntdev-r3.md`. Input: the Gemini review of round 2 (`research-20261209/review-series-gntdev.md`), verdict REJECT, with one BLOCKER, one MAJOR and two MINORs. Each finding is fixed in patch 1 or patch 2. For each one, a test fails on the round-2 code and passes now, and a mutant that removes the fix is killed by that named test. The test is a KUnit test, except for the Kconfig part of F4, which has a config check. Rounds 1 and 2's checks were rerun. Round 2 stays on branch `gntdev-restrict-r2` (`2e932607bcef`), and its export is kept in `patches-round2/`. Evidence of this round is in `evidence/round3/`. Each log starts with the exact command and ends with `exit_status=`. Build outputs are in `build/r3-*`.

### The four findings

| Finding | Fix | Test | Round-2 code | Round 3 | Mutant |
|---|---|---|---|---|---|
| F1 BLOCKER: a restricted file could arm `UNMAP_NOTIFY_CLEAR_BYTE`, which can make dom0 write through an unmapped or read-only kernel mapping | Patch 1: `IOCTL_GNTDEV_SET_UNMAP_NOTIFY` fails with `-EPERM` on a restricted file, for every action, before it reads its argument (`gntdev.c:775-776`). The UAPI comment of `IOCTL_GNTDEV_RESTRICT_DOMID` says so | `gntdev_test_notify_restricted`: actions 0, `CLEAR_BYTE`, `SEND_EVENT` and both, and a bad pointer, all get `-EPERM`; `evtchn_get()` is not called; the map's notification stays unset | FAILS: action 0 and `CLEAR_BYTE` return 0, the bad pointer returns `-EFAULT`, and the map ends with `notify.flags=1`, `notify.addr=3` | PASSES | m20 (check removed) killed by it; m21 (check inverted) killed by `gntdev_test_notify_unrestricted` |
| F2 MAJOR: a request that read the restriction before `copy_from_user()` could use another domain after `IOCTL_GNTDEV_RESTRICT_DOMID` returned 0 | Patch 1: a new per-file `rw_semaphore restrict_sem`. `gntdev_ioctl()` runs every request except the restriction with it held for reading (`gntdev.c:1176-1179`). `IOCTL_GNTDEV_RESTRICT_DOMID` reads and checks its argument, then sets the restriction with it held for writing (`gntdev.c:1104-1111`) | `gntdev_test_restrict_waits`: a test double of `gntdev_alloc_map()` runs after the map request has read its header and before it reads its grant references. It has a second thread restrict the file. That thread has a fatal signal pending, so it gets `-EINTR` instead of waiting | FAILS: the restriction returned 0 in the middle of the request, and the request still added its map of domain 6 (`r->ret == 0 && ret != -EPERM`) | PASSES: the restriction gets `-EINTR`, the file stays unrestricted and the map is added. After the request, the restriction succeeds and the same request gets `-EPERM` | m22 (read lock removed) and m23 (write lock removed) both killed by it, first on the line-486 assertion above |
| F3 MINOR: the restricted copy pre-check could run through `UINT_MAX` segments with a fatal signal pending | Patch 1: the pre-check loop returns `-EINTR` when `fatal_signal_pending()` (`gntdev.c:1033-1034`), and keeps its `cond_resched()` | `gntdev_test_copy_killed`: a restricted copy of two local-to-local segments, sent with `SIGKILL` pending, gets `-EINTR` and writes no status. Without the signal the same request gets `-EINVAL` | FAILS: `-EINVAL` (-22) instead of `-EINTR` (-4) | PASSES | m24 (signal check removed) killed by it |
| F4 MINOR: built into a module, the tests never ran without Xen (module init fails with `-ENODEV`), and in a PV domain the dma-buf export test failed | Patch 2: `XEN_GNTDEV_KUNIT_TEST` depends on `XEN_GNTDEV=y` (`Kconfig:158`). In a Xen PV domain, `gntdev_test_init()` skips every ioctl test with the reason "kunit_vm_mmap() does not work in a Xen PV domain" (`tests/gntdev_kunit.c:130-131`); see "F4 in a PV domain" below | (a) `scratch/r3-kconfig-check.sh`; (b) KUnit booted as the PV dom0 of Xen 4.20 (`scratch/r3-pv.sh`) | (a) FAILS: with `XEN_GNTDEV=m` the test stays enabled inside the module. (b) FAILS: in a two-vCPU PV dom0, `gntdev_test_dmabuf_exp`, the test the review named and the only one selected, never reports a result. Dom0 warns twice in `xen_mc_flush()` and then stalls, and the run ends at the 900 s limit, without reaching the `-EINVAL` the review expected | (a) PASSES: the test is dropped from a modular build and kept when built in. (b) PASSES: the 13 ioctl tests are skipped with the stated reason, the 2 domain-check tests pass, and the log has 0 report lines | m26 (Kconfig back to `XEN_GNTDEV`) killed by the config check; m27 (PV skip removed) killed by `gntdev_test_dmabuf_exp`, which again reported no result in a PV dom0 (2 `xen_mc_flush()` warnings, 300 s limit) |

### F4 in a PV domain

The round-2 review said that in a PV domain the dma-buf export test fails, because export returns `-EINVAL` before the domain check. The brief's fix was to skip that one test there. A real PV dom0 run showed that the problem is wider, and in KUnit rather than in this series:

- `gntdev_test_init()` gets user memory from `kunit_vm_mmap()`. In a Xen PV domain, the address space that KUnit creates for that (`kunit_attach_mm()`: `mm_alloc()` then `kthread_use_mm()`) cannot be loaded. Xen refuses the hypercall that loads its page tables: `__xen_write_cr3()` is in the call trace, the multicall is `op=26` (`mmuext_op`), the result is -22, and `xen_mc_flush()` warns (`arch/x86/xen/multicalls.c:190`). After that, dom0 printed nothing more while QEMU used a full CPU, with one dom0 CPU and with two. By reading the code: nothing pins those page tables, as `exec()` and `fork()` do for a normal process. KUnit's per-test timeout cannot end the stuck test either, because after it `kunit_try_catch_run()` waits in `kthread_stop()` for the test thread (`lib/kunit/try-catch.c:63-67`). So no ioctl test, the export test included, can run in a PV domain, and none reaches `-EINVAL`.
- Round 3 therefore applies the brief's rule "skipped with a stated reason where it cannot run" at the level where it holds: `gntdev_test_init()` calls `kunit_skip()` in a Xen PV domain, before it touches `kunit_vm_mmap()`. The per-test skip in `gntdev_test_dmabuf_exp()` would no longer be reachable, so it is gone. The tests of the domain checks (`xen_gntdev_restrict_check`) use no user memory and still run in PV.
- Evidence: the untouched round-2 tree in a two-vCPU PV dom0 (`pv-round2-tree.*`, the selected `gntdev_test_dmabuf_exp` never reported a result after 2 `xen_mc_flush()` warnings, and the run ended at the 900 s limit); the same with one vCPU (`pv-diag/pv-round2-tree-up-hang.*`, stopped by hand); and the first sighting, on the round-2 code with an earlier round-3 test file (`pv-diag/killed-pv-r2-code-kunit-vm-mmap-spin.serial.log`, warning at line 428, then no output, stopped by hand).
- Upstream follow-up, not for this series: KUnit's `kunit_attach_mm()` does not work in a Xen PV domain (seen in dom0). Other KUnit tests that use `kunit_vm_mmap()` would meet the same refusal, but only this suite was run.

### PV dom0 harness (`scratch/r3-pv.sh`)

- Hypervisor: `/boot/xen-4.20-amd64.gz` of Debian 13's installed `xen-hypervisor-4.20-amd64` package (4.20.4+63-g7abfd2bce2-0+deb13u1, reports 4.20.5-pre), copied and unpacked into `scratch/xen/` (sha256 of the unpacked ELF `ae1a6330c458d07877a160fa06ec8be8072f2603e129d3a71f025ff6e20ae7de`). The host does not run Xen. QEMU/KVM boots it with multiboot (`-kernel xen -initrd "bzImage args"`), with a 3 GiB, two-CPU machine and a 2 GiB, two-vCPU dom0. `kunit_shutdown=reboot` and `-no-reboot` end a normal run. A test that never returns ends the run at the QEMU time limit: 900 s, or 300 s for m27.
- The dom0 kernel is built with kunit.py from `drivers/xen/.kunitconfig` plus `CONFIG_PCI`, `CONFIG_XEN_DOM0` and `CONFIG_SMP`. `scratch/r3-pv-parse.sh` parses a copy of the serial log without CR characters, because the Xen console ends dom0's lines with `\r\r\n`, which kunit.py's parser rejects. The serial logs stay as captured. KASAN and lockdep are left out, and the QEMU runs cover them. With KASAN, dom0 crashed on its first shadow access (`pv-kasan-dom0-crash.serial.log`: `#PF` at `cr2 fffffbfff0540fba`). With `PROVE_LOCKING`, the boot stopped in `rcu_init_tasks_generic()`, the RCU Tasks Trace self-test (`pv-diag/initcall-debug.serial.log`; `pv-lockdep-dom0-hang.serial.log`). Neither involves this series.
- These are Xen PV results only in the sense stated: the kernel ran as a real PV dom0 under a real hypervisor, so `xen_pv_domain()` was true. The tests still use their doubles and make no grant hypercall.

### How the restriction is ordered against running requests (F2)

- `gntdev_ioctl()` takes `restrict_sem` for reading around every request except `IOCTL_GNTDEV_RESTRICT_DOMID`. The restriction a request reads therefore cannot change while the request runs, however long it waits in `copy_from_user()`.
- `IOCTL_GNTDEV_RESTRICT_DOMID` first checks for an earlier restriction (`-EACCES`, before it reads its argument, as before). It then reads and checks the domain, and takes `restrict_sem` for writing. It sets the domain only if the file is still unrestricted, so of two racing calls one gets `-EACCES`. The `cmpxchg()` of round 2 is gone.
- Once it has returned 0, every request that was running has finished and every later request reads the restriction. So no request maps, copies or exports a grant of another domain after that point. Maps inserted before the restriction can still be mapped with `mmap()` afterwards, as in rounds 1 and 2.
- `gntdev_mmap()` and everything under the mmap lock never take `restrict_sem`. Requests take it first and only then fault, pin pages or take `priv->lock`, so no lock order is reversed. The KUnit runs have lockdep on and report nothing.
- Both waits are killable: a request waiting behind a restriction, and a restriction waiting behind a request parked in a user-space fault.

### Unmap notification on an unrestricted file (upstream follow-up, not fixed here)

The brief asked whether the same oops is reachable from an unrestricted file, such as one opened by dom0 root. By reading the base code (`b83b037f9`, `drivers/xen/gntdev.c`), it is. Neither path depends on the restriction, and this series does not change them.

- `__unmap_grant_pages()` clears the byte with `tmp = pfn_to_kaddr(page_to_pfn(map->pages[pgno])); tmp[...] = 0;` (`:451-453`). It does not check that the page's grant was mapped, or that the mapping is writable.
- Read-only mapping after the notification: `gntdev_ioctl_notify()` refuses `CLEAR_BYTE` only if the map is already read-only (`:786-787`). `gntdev_mmap()` makes a map read-only for a read-only VMA (`:1107`) without looking at an armed notification. So `MAP_GRANT_REF`, `SET_UNMAP_NOTIFY` with `CLEAR_BYTE`, then `mmap(PROT_READ)` and `munmap()` make the kernel write to a page that a PV dom0 maps read-only in its linear map.
- Partly failed mapping: `gntdev_map_grant_pages()` counts the grants that did map and returns `-EINVAL` for the rest (`:378`, `:388`). `gntdev_mmap()` then unmaps the whole range (`:1163-1165`), and `__unmap_grant_pages()` clears the byte in a page whose grant never mapped.
- Any process that can open `/dev/xen/gntdev` can do this. This lane did not check who can open it on Qubes OS, and did not run either sequence, because there is no Xen with a second domain here. It is found by reading, not demonstrated.
- Possible upstream fix: in `gntdev_mmap()`, refuse a read-only mapping of a map with `CLEAR_BYTE` armed. In `__unmap_grant_pages()`, clear the byte only if that page's grant was mapped (its unmap handle is valid; on PV, its kernel unmap handle too).

### Commits (round 3)

| Commit | Subject | Files |
|---|---|---|
| `004fdbb7f1734a8464c8477511d4f8ebc5bb09fa` | xen/gntdev: add ioctl to restrict a file to one domain | `include/uapi/xen/gntdev.h`, `drivers/xen/gntdev-common.h`, `drivers/xen/gntdev.c`, `drivers/xen/gntdev-dmabuf.c` (+190 -6) |
| `4e96f23ad6b072139617f2e66e7de2588c3f45d1` | xen/gntdev: add KUnit tests for IOCTL_GNTDEV_RESTRICT_DOMID | `drivers/xen/tests/gntdev_kunit.c`, `drivers/xen/.kunitconfig`, `drivers/xen/Kconfig`, `drivers/xen/gntdev.c`, `drivers/xen/events/events_base.c` (+850) |

The fixes are folded into patch 1 and the tests into patch 2 (amend! commits, autosquashed onto the same base, with both messages updated). Against round 2 the series changes 6 files, +256/-52. In the UAPI header, round 3 changes only comments; the ioctl number and the struct are unchanged. Patch 2 first went out as `4a13d832206c`. It was replaced when the PV dom0 run showed the `kunit_vm_mmap()` problem (F4 above). Its evidence is kept in `evidence/round3/superseded-4a13d832/`, and is cited below only for the first version of the Kconfig check. Author, trailer and the absence of Signed-off-by are as in rounds 1 and 2.

### Exported patches (round 3)

`patches/` (`git format-patch b83b037f9..gntdev-restrict`; sums also in `patches/SHA256SUMS`). Round 2's export is in `patches-round2/`, its sums still check.

| File | sha256 |
|---|---|
| `0001-xen-gntdev-add-ioctl-to-restrict-a-file-to-one-domai.patch` | `19d423110530a944d3d5f45de50e1ed34574ded1f674cdd11a19e1bec412c29e` |
| `0002-xen-gntdev-add-KUnit-tests-for-IOCTL_GNTDEV_RESTRICT.patch` | `3c8770a5bc59a3297b549710be6ba850c2887072589b325db13a49ca7d106234` |

Both apply to the base with `git apply --check` (`patches-apply-check-on-base.log`, exit 0). Applied to the base tree in a scratch index, they give the tree of `gntdev-restrict`, with 0 Signed-off-by lines and one Co-authored-by per patch (`export-reproduces-branch.log`). Patch 1 does not depend on patch 2. Applied alone to the base, it builds `drivers/xen/` with W=1 (exit 0) with the same single warning as the base (`patch1-alone-w1.log`; `patch1-alone-w1-vs-base.diff` is empty).

### Build artifacts (round 3)

Full x86_64 build of the final tree (`build/r3-full-final`) with the rounds 1-2 config (`evidence/round3/config-full-x86_64.config`: `x86_64_defconfig` + `xen.config`, `CONFIG_XEN_GNTDEV=m`, `CONFIG_XEN_GRANT_DMA_ALLOC=y`, `CONFIG_XEN_GNTDEV_DMABUF=y`, `CONFIG_KUNIT=y`, `CONFIG_WERROR=y`; the KUnit test is requested but Kconfig now drops it for a module). Kernel release `7.4.0-rc6-g4e96f23ad6b0`, GCC 16.2.1 in `localhost/lending-gntdev-build`:

| Artifact | sha256 | Build ID |
|---|---|---|
| `arch/x86/boot/bzImage` | `e678b56e56f96132339a083a9d7700cb8c2ee230c33a98b8e2f77e9d81771629` | - |
| `vmlinux` | `67c002965025d908f513edfcae6e6ce843baa6903e985a7f268d4f13922db9d1` | `65210063c292321041079c2446f2a678738aeb01` |
| `drivers/xen/xen-gntdev.ko` | `9d2e943e00da951519f80b5c3253bbeec7da4a2d0ef00bdaf37adc82fa551cbb` | `51a7c01283c536c33af7f1249121a2b91f896f7a` |

The module has 0 KUnit suites (`full-build-final.artifacts.txt`). The KUnit kernel (`build/r3-kunit-final`, driver built in, lockdep, KASAN and UBSAN on): bzImage `e3f79868672d34f04e685c7bb00743d82bae0a296a05af6efcd13e4eeb0aad0b`, vmlinux Build ID `83fbd0218d64a9cbea845be29b105cc9de4f4c11`, `gntdev.o` `4d0d4e4a5f99694defd16e26cd117ff8343b143b3a38e210183e4ba925a34969`, `gntdev-dmabuf.o` `6b9b5f39c81a79da65f06d478a525ebf78d58e4be5cebea3e58b3d8813edc0ca`, `events_base.o` `651bec1f43e4eda8170dd03c4edf62a987245e0a4b139d01c88a94911628e30c` (`kunit-final.artifacts.txt`). The PV dom0 kernel of the final run (`build/r3-pv-final`; `drivers/xen/.kunitconfig` without KASAN and lockdep, plus `CONFIG_PCI`, `CONFIG_XEN_DOM0` and `CONFIG_SMP`): bzImage sha256 `59564265c4e3fe75a91ca0b5cc0c7d5eff8eeadff5d7c76df8e6a76cce3f0b29`. Xen: `ae1a6330c458d07877a160fa06ec8be8072f2603e129d3a71f025ff6e20ae7de`.

### Verification (round 3)

All paths are under `evidence/round3/`. Scripts: `scratch/r3-streamA.sh` (export, checkpatch, W=1, sparse, builds), `scratch/r3-streamB2.sh` (Kconfig checks, KUnit, report scan, mutants), `scratch/r3-pv.sh` with `scratch/r3-pv-parse.sh` (PV dom0 runs), each run with `build/crun`.

| Check | Result | Evidence |
|---|---|---|
| KUnit, final tree: `kunit.py run --arch=x86_64 --kunitconfig=drivers/xen` (QEMU with KVM; lockdep, KASAN, UBSAN, `DEBUG_RWSEMS` and `DEBUG_ATOMIC_SLEEP` on) | 15 of 15 pass. 0 report lines in the raw kernel log. The report pattern was first checked: it matches 15 of 15 sample report lines (KASAN, lockdep, UBSAN, warnings, oopses) and 0 of 6 boot-banner lines | `kunit-final.log`, `kunit-final.raw.log`, `kunit-reports.txt`, `kunit-final.artifacts.txt` |
| KUnit, round-2 code with the round-3 tests (`linux-r2t`: `2e932607bcef` plus the three test-side files, `r2-code-r3-tests.diff`) | 12 pass and 3 fail: `gntdev_test_restrict_waits`, `gntdev_test_copy_killed`, `gntdev_test_notify_restricted`, each on the assertion of its finding (see the table above). 0 report lines | `kunit-r2-code-r3-tests.log`, `kunit-r2-code-r3-tests.raw.log`, `kunit-reports.txt` |
| PV dom0 under Xen 4.20, untouched round-2 tree (`linux-r2`, `2e932607bcef`) | Booted as a PV dom0 with two vCPUs (`Linux version 7.4.0-rc6-g2e932607bcef`, "Hypervisor detected: Xen PV"). Only `gntdev_test_dmabuf_exp` was selected (`kunit.filter_glob`), and it never reports a result. After the suite header the log shows two `xen_mc_flush()` warnings (6 report lines) and nothing more, and QEMU stops at the 900 s limit (`exit_status=124`). kunit.py parses this as 1 crashed test | `pv-round2-tree.serial.log`, `pv-round2-tree.log` |
| PV dom0 under Xen 4.20, final tree, every test | Booted as a PV dom0 with two vCPUs (`Linux version 7.4.0-rc6-g4e96f23ad6b0`, "Hypervisor detected: Xen PV", "smp: Brought up 1 node, 2 CPUs"). `xen_gntdev_restrict_check`: 2 of 2 pass. All 13 tests of `xen_gntdev_restrict_ioctl` are skipped with "kunit_vm_mmap() does not work in a Xen PV domain". 0 warnings and 0 report lines | `pv-final.serial.log`, `pv-final.ktap.log`, `pv-final.log` |
| PV dom0 under Xen 4.20 with one vCPU (the harness before `CONFIG_SMP`), round-2 code with the round-3 tests | 2 pass and 13 skipped, 0 report lines, the same as the final tree. This is expected, because the F4 fix is in the test file | `pv-r2-code-r3-tests.*` |
| Kconfig check (`scratch/r3-kconfig-check.sh`) | Round-2 tree: FAIL, the test stays enabled with `XEN_GNTDEV=m`. Final tree: PASS, it is dropped with `=m` and kept with `=y`. The first version of the check wrongly required an explicit "is not set" line, which Kconfig does not write for an option whose dependencies fail; it was fixed and checked on both trees before use | `kconfig-check-round2.log`, `kconfig-check-final.log`, `superseded-4a13d832/kconfig-check-*.checker-v1.log` |
| Mutation check | On the final commit, 21 of 21 KUnit mutants are killed, each by a test named for it: round 1's m01-m03 and m05-m16, and m20-m25 for the round-3 fixes (table above). m01 now targets the second of two identical lines. Round 2's m04 mutated the `cmpxchg()` that round 3 removed; m25 inverts the set-once check that replaced it. Round 2's m17-m19 mutated the partial notification check that m20 and m21 now replace. The lock mutants m22 and m23 each delete a lock, its error return and its unlock (3 lines). m26 (Kconfig) is killed by the config check, and m27 (PV skip) is killed by `gntdev_test_dmabuf_exp`, which again reported no result in a PV dom0 (2 `xen_mc_flush()` warnings, 300 s limit). The unmutated tree passes 15 of 15 before and after the run, and its objects are byte-identical after restoring | `mutation-summary.txt`, `mutation-f4-summary.txt`, `mutants/*.diff`, `mutants/*.log` |
| `make W=1 drivers/xen/`, base vs final, `CONFIG_WERROR` off: the rounds 1-2 config (`XEN_GNTDEV=m`) and a built-in config that compiles the tests | All four builds exit 0 with the same single warning, the pre-existing `drivers/xen/manage.c:357:60` `-Wformat-truncation`. The base-vs-final diffs are empty for both configs, and the final module-config list equals round 2's. The built-in final build compiles both test suites into `gntdev.o` (2 suite symbols). The only config difference is the test option itself, which the base does not have | `w1-*.log`, `w1-*.warnings.txt`, `w1-warnings-base-vs-final.diff`, `builtin-w1-*.log`, `builtin-w1-*.warnings.txt`, `builtin-w1-warnings-base-vs-final.diff`, `w1-warnings-round2-vs-round3.diff`, `config-*-base-vs-final.diff` |
| The same W=1 build with `CONFIG_WERROR=y` | Base and final both stop with exit 2 at the same pre-existing `manage.c:357` error (GCC 16 with W=1), as in rounds 1 and 2 | `w1-werror-base.log`, `w1-werror-final.log` |
| `make drivers/xen/` with the built-in config and `CONFIG_WERROR=y` | Exit 0, 0 warnings; `gntdev.o` contains both KUnit suites, so the test code builds with `-Werror` | `builtin-werror-final.log`, `builtin-werror-final.warnings.txt` |
| Full x86_64 build, rounds 1-2 config (`XEN_GNTDEV=m`, `XEN_GNTDEV_DMABUF=y`, `CONFIG_WERROR=y`) | Exit 0 and no warning of any kind: the log's only case-insensitive "warning"/"error" matches are 10 compile lines of files named `*error*`, and modpost ran. Against round 2 the config differs in one line: `CONFIG_XEN_GNTDEV_KUNIT_TEST=y` is dropped with `XEN_GNTDEV=m`, so `xen-gntdev.ko` has 0 KUnit suites (F4) | `full-build-final.log`, `full-build-final.warnings.txt`, `full-build-final.artifacts.txt`, `config-full-round2-vs-round3.diff` |
| Sparse, `make W=1 C=2 CHECK=build/sparse-src/sparse drivers/xen/` (built-in config), base vs final | 53 files checked in each tree, including `gntdev.c` and `gntdev-dmabuf.c`, with the same 5 pre-existing warnings (`privcmd.c` 3, `xen-pciback/pci_stub.c` 2). The diff is empty, and the final list equals round 2's | `sparse-upstream-*.log`, `sparse-upstream-*.warnings.txt`, `sparse-upstream-warnings-base-vs-final.diff`, `sparse-upstream-warnings-round2-vs-round3.diff` |
| `scripts/checkpatch.pl --strict` on both patches | The same findings as rounds 1 and 2, all process items: per patch `ERROR: Missing Signed-off-by` and `WARNING: Non-standard signature: Co-authored-by`, and in patch 2 the MAINTAINERS question. 0 checks and no code-style finding (309 and 883 lines checked). With `--no-signoff`: 0 errors | `checkpatch-strict-000{1,2}.log`, `checkpatch-strict-no-signoff-000{1,2}.log` |

**Test doubles.** Round 2's (the open file, the misc device, `gntdev_alloc_map()`, `evtchn_get()`) and two new ones, both labelled in `drivers/xen/tests/gntdev_kunit.c`. The first is a second thread that a test double of `gntdev_alloc_map()` starts: it borrows the test's address space with `kthread_use_mm()` and has `SIGKILL` pending. The second is `SIGKILL` sent to the test thread itself in `gntdev_test_copy_killed()` and flushed afterwards. No hypercall is made or simulated in any run, the PV dom0 runs included: they are not grant or hypervisor results.

### Gemini review of round 3 (this lane's own)

Not obtained, so this lane's own review is incomplete. Two sessions on the direct `gemini-carbon` route (`google/gemini-4-carbon`, Gemini 4 Carbon) produced no review. `st_01a25a4f` read the files and ended three times without one: twice after provider connection resets, and once when the harness tried a fallback route, which was never started. The fresh session `st_01a25a6b` ended with an empty turn. The orchestrator's independent Gemini review of round 3 is still needed. No Fable review was launched (COMMON.md).

### Not done and open risks, changes from round 2

- Still no runtime test with real grants (the nested lane's job), and no arm64 build. No Fable review, per COMMON.md.
- In a Xen PV domain, the ioctl tests are skipped (KUnit limitation above), so only the domain-check tests run there. The PV dom0 kernel has neither KASAN nor lockdep.
- `IOCTL_GNTDEV_RESTRICT_DOMID` can now block. It waits for every request running on the file, for example `IOCTL_GNTDEV_DMABUF_EXP_WAIT_RELEASED` up to its timeout, or a request parked in a user-space fault. The wait is killable, and the launcher normally restricts the file before handing it on.
- Every request now takes the read side of `restrict_sem`: one uncontended atomic pair per ioctl, not measured. A request returns `-EINTR` only if a fatal signal arrives while it waits behind a restriction that is being set.
- The unmap-notification oops on unrestricted files and KUnit's `kunit_vm_mmap()` in Xen PV are upstream follow-ups (above); neither is fixed here.
- Round 2's other open risks still hold: draft ABI ('G' 13), domain-ID reuse, domain 0 refused, grants inserted before the restriction stay usable, and possible objections to patch 2's test hooks. Patch 2 now also uses signals and `kthread_use_mm()` in its tests.

### Deviations from the brief, with reasons

- **F2: an `rw_semaphore`, not `priv->lock` or a re-check.** `priv->lock` cannot be held across `copy_from_user()` or the copy and dma-buf grant operations, because `gntdev_mmap()` takes it under the mmap lock. A re-check without exclusion leaves a window between the check and the grant operation. The brief's example test (a stub at the copy point) is used. It needs a second thread, because the restriction now waits for the request.
- **F4 in a PV domain: the ioctl suite is skipped in `gntdev_test_init()`, not only the export test.** In a real PV dom0 no ioctl test can run, because of `kunit_vm_mmap()`, so a skip in the export test alone would never be reached.
- **`.kunitconfig` enables `DEBUG_KERNEL`, `PROVE_LOCKING`, `DEBUG_ATOMIC_SLEEP`, `KASAN` and `UBSAN`**, which the brief's KUnit runs require; rounds 1 and 2 ran without them. These are the privcmd lane's options, so the merged `drivers/xen/.kunitconfig` of round 2's note is still the union of both files.
- **Two process slips, caught before any result was used.** The first Kconfig check (above). And one helper script that I overwrote on the host while a run was still executing it. That run's shell then executed garbage and started a second QEMU, which I stopped; the hang that run had recorded is `pv-lockdep-dom0-hang.*`, and the stray QEMU's output went to a scratch file that was later overwritten. Scripts are now replaced by rename.

### Reproduce

- `build/crun bash scratch/r3-streamA.sh`; `build/crun bash scratch/r3-streamB2.sh`. `scratch/r3-mkmutants.py` writes `scratch/mutants-round3.json` and `scratch/mutants-round3-f4.json`. The KUnit mutants run with `scratch/r3-mutate.py`, the F4 mutants with `scratch/r3-mutate-f4.py m26` and `scratch/r3-mutate-f4.py m27`.
- PV dom0: `build/crun bash scratch/r3-pv-f4.sh` runs the round-2 tree, the final tree and m27. `scratch/r3-pv.sh NAME SRC BUILD_DIR` runs one kernel, and `scratch/r3-pv-parse.sh NAME SRC` re-parses a serial log. The Xen binary is `scratch/xen/xen-4.20-amd64`.
- Harness development runs, kept in `evidence/round3/pv-diag/` and each named for what happened: `initcall-debug` (the lockdep hang located), `killed-pv-final-2vcpu` and `killed-pv-r2-code-1vcpu` (lockdep kernels, stopped), `killed-pv-r2-code-kunit-vm-mmap-spin` (the first `kunit_vm_mmap()` hang), `pv-round2-tree-up-hang` (round-2 tree, one vCPU), and `pv-final-up` (final tree, one vCPU: 2 pass, 13 skipped).
- Worktrees: `linux` (final), `linux-r2` (round-2 head, for the Kconfig check and the round-2 PV run), `linux-r2t` (round-2 code plus the round-3 test files, uncommitted, diff in `r2-code-r3-tests.diff`), `linux-mut` (final, clean after the mutation runs).

## Round 4

**Status: PASS GNTDEV-R4.** Brief: `research-20261209/phase1/gntdev-r4.md`. Input: the Gemini re-review of round 3 (`research-20261209/review-series-gntdev-r3.md`), verdict ACCEPT-WITH-FIXES, with one MAJOR and one MINOR. Both are fixed as the brief decided; the fix is folded into patch 1 and the tests into patch 2. Each finding has a check that fails on the round-3 code and passes now, and every mutant that undoes a fix is killed. Rounds 1-3's checks were rerun on the final commit `af3d1158edb3`. Round 3 stays on branch `gntdev-restrict-r3` (`4e96f23ad6b0`), and its export is kept in `patches-round3/` (its sums still check). Evidence of this round is in `evidence/round4/`; each log starts with the exact command and ends with `exit_status=`. Build outputs are in `build/r4-*`.

### The two findings

| Finding | Fix | Check | Round-3 code | Round 4 | Mutants |
|---|---|---|---|---|---|
| MAJOR: `gntdev_ioctl()` held `restrict_sem` for reading around every request. `IOCTL_GNTDEV_DMABUF_EXP_WAIT_RELEASED` waits, uninterruptibly and up to its timeout, for a release that `IOCTL_GNTDEV_DMABUF_IMP_RELEASE` on the same file or another one can make. With `IOCTL_GNTDEV_RESTRICT_DOMID` queued as a writer, the release request queued behind it, and none of the three could finish | Patch 1: `gntdev_ioctl()` takes `restrict_sem` for reading only around `MAP_GRANT_REF`, `SET_UNMAP_NOTIFY`, `GRANT_COPY`, `DMABUF_EXP_FROM_REFS` and `DMABUF_IMP_TO_REFS` (`gntdev.c:1184-1195`). Every other request, unknown ones included, goes to `__gntdev_ioctl()` without it (`gntdev.c:1206-1207`). The comments in `gntdev_ioctl()`, at the `restrict_sem` field and in `gntdev_ioctl_restrict_domid()`, the UAPI comment of `IOCTL_GNTDEV_RESTRICT_DOMID` and patch 1's message say which requests take it and why | `gntdev_test_unlocked_requests`: the test holds `restrict_sem` for writing, standing in for a restriction that waits, and a second thread makes each of `UNMAP_GRANT_REF`, `GET_OFFSET_FOR_VADDR`, `SET_MAX_GRANTS`, `DMABUF_EXP_WAIT_RELEASED` and `DMABUF_IMP_RELEASE` with all-zero arguments, which name no map, no grant mapping and no dma-buf of the file (an unknown fd) and so end each request at once. Each must end within a 10 s deadline, detected with a completion (no sleep), with its usual error | FAILS: each of the five requests "waited for restrict_sem" (`0x104701`, `0x184702`, `0x44703`, `0x8470a`, `0x8470c`); once the test released the semaphore, each returned its usual error | PASSES (17 of 17, 0 report lines) | m28 (`EXP_WAIT_RELEASED` takes the semaphore) and m29 (`IMP_RELEASE` takes it) each killed by it, failing on exactly that request; m30 (every request takes it, round 3's behaviour) killed on all five; m31-m33 (`UNMAP_GRANT_REF`, `GET_OFFSET_FOR_VADDR`, `SET_MAX_GRANTS`) each killed on exactly that request |
| MINOR: `gntdev_test_restrict_waits()` ended with a bounded wait for its second thread. After a timeout the test could return, and KUnit then freed the file, `priv` and the test state, and the test's address space died with the test thread, while the thread still used them | Patch 2: one helper for the second thread (`struct gntdev_test_thread`, `gntdev_test_thread_start()`, `gntdev_test_thread_join()`, `tests/gntdev_kunit.c:35-126`). The thread ends with `complete_all()`, so a bounded wait and the join both see its end. Every test that starts it joins it without a time limit once the test no longer holds anything the thread can wait for, and nothing can end the test in between: there is no KUnit assertion between start and join. Bounded waits remain only where the test or its request holds `restrict_sem`, which the thread may need. The two new tests use the same helper | Stall harness `scratch/r4-stall.py` (fault injection, never committed): the second thread sleeps 25 s before it does anything, standing in for a thread that is not scheduled, and an extra last test keeps the kernel up 40 s longer, so that a thread that outlives its test runs while KASAN watches | FAILS: `gntdev_test_restrict_waits` returned after its two 10 s waits (20.3 s); then KASAN "slab-use-after-free in gntdev_test_restrictor_fn", 64 bytes into the test state that `kunit_cleanup()` had freed, which by the struct layout is the thread's read of `r->mm` | PASSES: 0 report lines; every thread ended before its test did | m39 (the join waits for nothing), m40 (no join in `gntdev_test_restrict_waits`) and m41 (no join in the restriction helper of the two new tests) each killed: KASAN "slab-use-after-free in gntdev_test_thread_fn", one line removed each |

### Which requests take `restrict_sem`, and what they can wait for while holding it

- Read side (`gntdev.c:1184-1195`): `MAP_GRANT_REF`, `SET_UNMAP_NOTIFY`, `GRANT_COPY` and, with `CONFIG_XEN_GNTDEV_DMABUF`, `DMABUF_EXP_FROM_REFS` and `DMABUF_IMP_TO_REFS`. Each reads `restrict_domid` to decide whether it may map, copy, export or import a grant; `SET_UNMAP_NOTIFY` refuses any restricted file. Without dma-buf support the two dma-buf requests are unknown requests and take nothing.
- No semaphore (`gntdev.c:1206-1207`): `UNMAP_GRANT_REF`, `GET_OFFSET_FOR_VADDR`, `DMABUF_EXP_WAIT_RELEASED`, `DMABUF_IMP_RELEASE` and every unknown request. `SET_MAX_GRANTS` is one of those: upstream has no handler for it, and it gets `-ENOIOCTLCMD` from `__gntdev_ioctl()`. None of them creates grant access: unmap removes a map, get-offset reads one, the release requests end foreign access or wait for a release.
- `IOCTL_GNTDEV_RESTRICT_DOMID` still takes it for writing, killably (`gntdev.c:1107-1114`).
- By reading the final code, the five can wait, while holding `restrict_sem`, only for: the gntdev file's mutexes `priv->lock` and `priv->batch_lock` (`gntdev.c:686,692,799,1044,1080`; `gntdev-dmabuf.c:445`) and the dma-buf list mutex (`gntdev-dmabuf.c:399,644`), none of which is held while waiting for a request; `evtchn_get()` (`gntdev.c:792`); memory allocation; user-memory faults in `copy_from_user()`, `copy_to_user()` and `pin_user_pages_fast()` (`gntdev.c:844`); the reservation lock of an imported dma-buf in `dma_buf_map_attachment_unlocked()` (`gntdev-dmabuf.c:590`), which others hold only while they map or unmap an attachment; and the grant hypercalls. Unmapping on their error paths is asynchronous (`gnttab_unmap_refs_async()`, `gntdev.c:469`). The driver's only completion wait is `dmabuf_exp_wait_obj_wait()` (`gntdev-dmabuf.c:127`), reached only from `DMABUF_EXP_WAIT_RELEASED`, which no longer takes `restrict_sem`. So none of the five waits for another request on this file or on another gntdev file.
- One indirect case remains, as round 3 noted: user memory whose faults user space serves (userfaultfd, FUSE) can make one of the five wait for a process that is itself waiting for a gntdev request. That wait is killable, unlike the dma-buf release wait, which ignored `SIGKILL`.

### The guard for the five read-side requests: `gntdev_test_locked_requests` (beyond the brief)

The five read-side requests are now listed by name, and before this round only `MAP_GRANT_REF` had a test that needs the semaphore (`gntdev_test_restrict_waits`). A label dropped from the list would reopen round 2's F2 for that request. So a second new test holds `restrict_sem` for writing and makes each of the five from a thread with a fatal signal pending: each must get `-EINTR`, because it had to wait. Without the semaphore, the same all-zero arguments end each request with another result. The fatal signal ends the wait at once, so no deadline decides the result. Mutants m34-m38 each drop one label and are each killed on exactly that request, which then returns `-EINVAL` (map, export, import), `-ENOENT` (notify) or 0 (copy) instead of `-EINTR`; m34 is also killed by `gntdev_test_restrict_waits`, and m22 (no read lock at all) by both tests on all five.

### Commits (round 4)

| Commit | Subject | Files |
|---|---|---|
| `bfc4a255923389ac3c785f4b55a3952994ded5b3` | xen/gntdev: add ioctl to restrict a file to one domain | `include/uapi/xen/gntdev.h`, `drivers/xen/gntdev-common.h`, `drivers/xen/gntdev.c`, `drivers/xen/gntdev-dmabuf.c` (+220 -6) |
| `af3d1158edb32ed7e42a9acdcc57fd1c6d3bd46e` | xen/gntdev: add KUnit tests for IOCTL_GNTDEV_RESTRICT_DOMID | `drivers/xen/tests/gntdev_kunit.c`, `drivers/xen/.kunitconfig`, `drivers/xen/Kconfig`, `drivers/xen/gntdev.c`, `drivers/xen/events/events_base.c` (+978) |

`scratch/r4-commit.sh` made two `amend!` commits on round 3's head and autosquashed them onto the same base; the tree was the same before and after the rebase (`commit.log`). Against round 3 the series changes 4 files, +218/-60: patch 1 changes `gntdev.c`, `gntdev-common.h` and the UAPI header (+49/-19; only comments in the UAPI header, the ioctl number and struct are unchanged), and patch 2 changes only `tests/gntdev_kunit.c`. Both messages were updated. Author, the single Co-authored-by trailer and the absence of Signed-off-by are as in rounds 1-3.

### Exported patches (round 4)

`patches/` (`git format-patch b83b037f9..gntdev-restrict`; sums also in `patches/SHA256SUMS`). Round 3's export is in `patches-round3/` and round 2's in `patches-round2/`; both still check (`sha256sum -c`, start of `scratch/r4-streamA.out`).

| File | sha256 |
|---|---|
| `0001-xen-gntdev-add-ioctl-to-restrict-a-file-to-one-domai.patch` | `8f3396c29594a579fb04d1b69378cc9a05e539da01eb545dbf0c23704c3358f4` |
| `0002-xen-gntdev-add-KUnit-tests-for-IOCTL_GNTDEV_RESTRICT.patch` | `8848db35f9695439709b7d2873d50e47c933a7d4e0a3491804f9f209dab69c35` |

Both apply to the base with `git apply --check` (`patches-apply-check-on-base.log`, exit 0). Applied to the base in a scratch index they give the tree of `gntdev-restrict`, with 0 Signed-off-by lines and one Co-authored-by per patch (`export-reproduces-branch.log`). Patch 1 applied alone to the base builds `drivers/xen/` with W=1 (exit 0) with the same single warning as the base (`patch1-alone-w1.log`; `patch1-alone-w1-vs-base.diff` is empty).

### Build artifacts (round 4)

Full x86_64 build of the final tree (`build/r4-full-final`) with the rounds 1-3 config (`evidence/round4/config-full-x86_64.config`, the same as round 3's: `config-full-x86_64-round3-vs-round4.diff` is empty). Kernel release `7.4.0-rc6-gaf3d1158edb3`, GCC 16.2.1 in `localhost/lending-gntdev-build`:

| Artifact | sha256 | Build ID |
|---|---|---|
| `arch/x86/boot/bzImage` | `0799023b942a24953fc9f42c38334a9fe3fc05b0797f039dd78969b85c955992` | - |
| `vmlinux` | `c3b0cadf528a2887149dfb4e11dde31c350572dff61819fbb473ddb72f3b2240` | `d44494602badc8bab63d1f07743c2f3b5f643578` |
| `drivers/xen/xen-gntdev.ko` | `8fc3ae908e8bf1f84cbba949f071f38c949a67ea413414bafdfb4a21afee53c0` | `ef63c8028268ef20dca880fa343d4602df1207c5` |

The module has 0 KUnit suites (`full-build-final.artifacts.txt`). The KUnit kernel (`build/r4-kunit-final`, driver built in, lockdep, KASAN and UBSAN on): bzImage `26976269c04f2cd09553dfca9741da53aa75e0a12336bf4083d5ea82d47e4a89`, vmlinux Build ID `c82ad57b1664a35e237367fe2a878f775c7e96e2`, `gntdev.o` `e92d18eccf57ce80f00848771da43a59e2a2a63eff8005388c9c7470b8da3a8e`; `gntdev-dmabuf.o` (`6b9b5f39…`) and `events_base.o` (`651bec1f…`) are byte-identical to round 3's, as their sources did not change (`kunit-final.artifacts.txt`). The SMP KUnit kernel (`build/r4-kunit-smp`, the same plus `CONFIG_SMP=y`) is recorded in `kunit-final-smp.log`. The PV dom0 kernel of the final run (`build/r4-pv-final`; `drivers/xen/.kunitconfig` without KASAN and lockdep, plus `CONFIG_PCI`, `CONFIG_XEN_DOM0` and `CONFIG_SMP`): bzImage sha256 `1dd8aa4e4e92e5e805079494f904a8079cf781768dec37944b4375c337338b59`, under the same unpacked Xen 4.20 ELF as round 3 (`ae1a6330c458d07877a160fa06ec8be8072f2603e129d3a71f025ff6e20ae7de`; `pv-final.serial.log` header).

### Verification (round 4)

All paths are under `evidence/round4/`. Scripts: `scratch/r4-streamA.sh`, `scratch/r4-streamB.sh` and `scratch/r4-streamC.sh` (stall harness, then PV dom0), each run with `build/crun`.

| Check | Result | Evidence |
|---|---|---|
| KUnit, final tree: `kunit.py run --arch=x86_64 --kunitconfig=drivers/xen` (QEMU with KVM; lockdep, KASAN, UBSAN, `DEBUG_RWSEMS` and `DEBUG_ATOMIC_SLEEP` on) | 17 of 17 pass: round 3's 15 and the two new tests. The tests ran in 0.56 s, with no slow-test notice. 0 report lines in the raw kernel log; the report pattern (round 3's `r3-reports.sh`, unchanged) first passed its self-test: 15 of 15 sample report lines, 0 of 6 boot-banner lines | `kunit-final.log`, `kunit-final.raw.log`, `kunit-reports.txt`, `kunit-final.artifacts.txt` |
| KUnit, round-3 code with the round-4 test file (`linux-r3t`: `4e96f23ad6b0` plus `tests/gntdev_kunit.c`, `r3-code-r4-tests.diff`) | 16 pass and 1 fails: `gntdev_test_unlocked_requests`, on its deadline for each of the five requests (table above). `gntdev_test_locked_requests` passes there, as it should: round 3 locked every request. 0 report lines | `kunit-r3-code-r4-tests.log`, `kunit-r3-code-r4-tests.raw.log`, `kunit-reports.txt` |
| Stall harness, round-3 code and tests (`s1-round3`) | `gntdev_test_restrict_waits` fails and returns after 20.3 s while its thread still sleeps. During the linger test KASAN reports "slab-use-after-free in gntdev_test_restrictor_fn": the object was allocated by the test (`kunit_kmalloc_array`) and freed by `kunit_cleanup()`. The MINOR is reproduced | `stall/s1-round3.log`, `.raw.log`, `.diff`, `stall-summary.txt` |
| Stall harness, final tree (`s2-final`) | 0 report lines, no KASAN report. The three tests with a second thread fail because the thread is 25 s late: their 10 s deadline checks fail; in `gntdev_test_locked_requests` each late request then finds `restrict_sem` free and returns its usual result instead of `-EINTR`; in `gntdev_test_restrict_waits` the late restriction comes after the map request, so the test's own restriction gets `-EACCES`. `gntdev_test_unlocked_requests` fails only on its deadlines. Both new tests ran 133 s, joining five late threads each. The linger test passes | `stall/s2-final.*` |
| Mutation check, KUnit | 32 of 32 killed, each by a test named for it: rounds 1-3's 21 (m22 re-anchored to the new read-side arm) and m28-m38 (the tables above). The unmutated tree passes 17 of 17 before and after the run, and its objects are byte-identical after restoring | `mutation-summary.txt`, `mutants/*.diff`, `mutants/*.log` |
| Mutation check, stall harness | m39, m40 and m41 killed: each removes one line, and KASAN reports a slab-use-after-free in `gntdev_test_thread_fn`. With m26 and m27 below, all 37 mutants of this round are killed | `stall-summary.txt`, `stall/m39-*`, `stall/m40-*`, `stall/m41-*` |
| Kconfig check, and m26 | Final tree: PASS, the test is dropped with `XEN_GNTDEV=m` and kept with `=y`. m26 (`depends on XEN_GNTDEV` without `=y`): killed by the check | `kconfig-check-final.log`, `kconfig-check-mut-m26.log`, `mutation-f4-summary.txt` |
| KUnit, final tree, on an SMP kernel with four vCPUs (`scratch/r4-kunit-smp.sh`: `--kconfig_add CONFIG_SMP=y`, QEMU `-smp 4`; added after the Gemini review below noted that kunit.py's x86_64 kernel is uniprocessor) | 17 of 17 pass, "smp: Brought up 1 node, 4 CPUs", lockdep, KASAN and UBSAN on, 0 report lines | `kunit-final-smp.log`, `kunit-final-smp.raw.log` |
| PV dom0 under Xen 4.20, final tree, every test (`scratch/r4-pv.sh`) | Booted as a PV dom0 with two vCPUs (`Linux version 7.4.0-rc6-gaf3d1158edb3`, "Hypervisor detected: Xen PV", "smp: Brought up 1 node, 2 CPUs"). `xen_gntdev_restrict_check`: 2 of 2 pass. All 15 tests of `xen_gntdev_restrict_ioctl`, the two new ones included, are skipped with "kunit_vm_mmap() does not work in a Xen PV domain". 0 report lines and 0 `xen_mc_flush()` warnings | `pv-final.serial.log`, `pv-final.ktap.log`, `pv-final.log` |
| m27 (PV skip removed), PV dom0 with only `gntdev_test_dmabuf_exp` selected, in its own worktree (`MUT_SRC=linux-mut-pv`) | Killed by `gntdev_test_dmabuf_exp`, as in round 3: the log shows 2 `xen_mc_flush()` warnings and no result for the test, and QEMU stops at the 300 s limit (`exit_status=124`); kunit.py parses it as 1 crashed test. One line removed | `mutation-f4-summary.txt`, `pv-mut-m27.serial.log`, `pv-mut-m27.ktap.log`, `pv-mut-m27.log`, `mutants/m27-ioctl-tests-not-skipped-in-pv.diff` |
| `make W=1 drivers/xen/`, base vs final, `CONFIG_WERROR` off: the rounds 1-3 config (`XEN_GNTDEV=m`) and the built-in config that compiles the tests | All four builds exit 0 with the same single warning, the pre-existing `drivers/xen/manage.c:357:60` `-Wformat-truncation`. The base-vs-final and round-3-vs-round-4 warning diffs are empty for both configs, and all four configs equal round 3's. The built-in final build compiles both test suites into `gntdev.o` (2 suite symbols) | `w1-*.log`, `builtin-w1-*.log`, `*-warnings-base-vs-final.diff`, `*-warnings-round3-vs-round4.diff`, `config-*-round3-vs-round4.diff` |
| The same W=1 build with `CONFIG_WERROR=y` | Base and final both stop with exit 2 at the same pre-existing `manage.c:357` error, as in rounds 1-3 | `w1-werror-base.log`, `w1-werror-final.log` |
| `make drivers/xen/` with the built-in config and `CONFIG_WERROR=y` | Exit 0, 0 warnings; `gntdev.o` contains both KUnit suites | `builtin-werror-final.log`, `builtin-werror-final.warnings.txt` |
| Full x86_64 build, rounds 1-3 config (`CONFIG_WERROR=y`) | Exit 0 and no warning: the log's only case-insensitive "warning"/"error" matches are 10 compile lines of files named `*error*`, and modpost ran | `full-build-final.log`, `full-build-final.warnings.txt`, `full-build-final.artifacts.txt` |
| Sparse, `make W=1 C=2 CHECK=build/sparse-src/sparse drivers/xen/` (built-in config), base vs final | 53 files checked in each tree, `gntdev.c` and `gntdev-dmabuf.c` included, with the same 5 pre-existing warnings (`privcmd.c` 3, `xen-pciback/pci_stub.c` 2). The base-vs-final and round-3-vs-round-4 diffs are empty | `sparse-upstream-*.log`, `sparse-upstream-*.warnings.txt`, `sparse-upstream-warnings-*.diff` |
| `scripts/checkpatch.pl --strict` on both patches | The same findings as rounds 1-3, all process items: per patch `ERROR: Missing Signed-off-by` and `WARNING: Non-standard signature: Co-authored-by`, and in patch 2 the MAINTAINERS question. 0 checks and no code-style finding (339 and 1011 lines checked). With `--no-signoff`: 0 errors | `checkpatch-strict-000{1,2}.log`, `checkpatch-strict-no-signoff-000{1,2}.log` |

**Test doubles.** As in round 3 (the open file, the misc device, `gntdev_alloc_map()`, `evtchn_get()`), and the second thread, now one helper used by three tests: it borrows the test's address space with `kthread_use_mm()` and, when asked, has `SIGKILL` pending. The stall harness's delay and linger test are fault injection, used only in those runs. No hypercall is made or simulated in any run, the PV dom0 runs included: none of this is a grant or hypervisor result.

### Gemini review of round 4 (this lane's own)

Task `st_01a25ab0`, category `gemini-carbon`, model route `google/gemini-4-carbon` (Gemini 4 Carbon, reasoning high), read-only, 14 min. Verdict **ACCEPT, no findings**. It checked the dispatcher, the comments, the wait paths of the five read-side requests (an import of a dma-buf that another gntdev file exported included), the mutation sensitivity of both new tests and the thread lifetime in the tests. Its one note, that the KUnit runs used a uniprocessor kernel, led to the SMP run above. The review is saved verbatim in `evidence/round4/gemini-review-round4.txt`. It is not the orchestrator's independent review of round 4, which is still needed. No Fable review was launched (COMMON.md).

### Not done and open risks, changes from round 3

- Still no runtime test with real grants (the nested lane's job), no arm64 build, and no Fable review (COMMON.md).
- In a Xen PV domain the ioctl tests, the two new ones included, are skipped (the `kunit_vm_mmap()` limitation of round 3), and the PV dom0 kernel has neither KASAN nor lockdep.
- The KUnit runs, the mutants and the stall harness used kunit.py's uniprocessor x86_64 kernel; only the final tree also ran on an SMP kernel (four vCPUs, 17 of 17).
- `IOCTL_GNTDEV_RESTRICT_DOMID` now waits only for the five read-side requests. It can still wait for one of them parked in a user-space fault; that wait is killable.
- Only the five read-side requests pay for `restrict_sem` now: one uncontended atomic pair each, not measured.
- The unmap-notification oops on unrestricted files and KUnit's `kunit_vm_mmap()` in Xen PV are still upstream follow-ups, not fixed here.
- Rounds 2-3's other open risks still hold: draft ABI (`'G'` 13), domain-ID reuse, domain 0 refused, grants inserted before the restriction stay usable, and possible objections to patch 2's test hooks. Three tests now start a kthread that borrows the test's address space, and two of them send it a fatal signal.
- The MINOR's check is a fault-injection harness, not a committed test: a committed test cannot make the thread late without sleeping. Its verdicts rest on 25 s and 40 s margins against 10 s deadlines (a late thread is the behaviour it checks).

### Deviations from the brief, with reasons

- **`gntdev_test_unlocked_requests` covers all five requests without the semaphore**, not only the two dma-buf release requests the brief named. The brief's decision lists all five, and the dispatcher names the read-side requests, so a request moved into that list by mistake must fail a test (m31-m33).
- **A second new test, `gntdev_test_locked_requests`**, which the brief did not ask for (above; m34-m38).
- **The MINOR is checked with a harness, not a committed test** (above). The harness uses `msleep()` because a late thread is the behaviour under test there; the committed tests use no sleep.
- `scratch/r3-reports.sh` (the report pattern and its self-test) is reused unchanged. The other `scratch/r4-*` scripts are copies of round 3's with round-4 paths, plus `r4-stall.py`, `r4-commit.sh` and `r4-watch.sh`.

### Reproduce

- `scratch/r4-commit.sh` made the commits. `build/crun bash scratch/r4-streamA.sh` (export, checkpatch, W=1, sparse, WERROR builds, full build, patch 1 alone); `build/crun bash scratch/r4-streamB.sh` (Kconfig check, KUnit, the round-3-code run, report scan, m26, KUnit mutants); `build/crun bash scratch/r4-streamC.sh` (stall harness, then PV dom0 and m27).
- `scratch/r4-mkmutants.py` writes `scratch/mutants-round4.json` (32 KUnit mutants), `scratch/mutants-round4-f4.json` (m26, m27) and `scratch/mutants-round4-stall.json` (m39-m41), and checks every anchor on the final tree. `scratch/r4-mutate.py` runs the KUnit mutants, `scratch/r4-mutate-f4.py m26|m27` the F4 ones (`MUT_SRC` selects the worktree), and `scratch/r4-stall.py` the stall runs; `scratch/r4-stall.py check` checks the harness and its KASAN pattern without building.
- Worktrees: `linux` (final), `linux-r3t` (round-3 code with the round-4 test file, uncommitted; `r3-code-r4-tests.diff`), `linux-mut` (final, clean after the mutation runs), `linux-mut-pv` (final, for m27), `linux-stall` (detached at the final commit, clean after the stall runs).
- Development runs before the commits, not used as results: `evidence/round4/dev/` (the uncommitted candidate, 17 of 17; round-3 code with the round-4 tests, 16 of 17).
