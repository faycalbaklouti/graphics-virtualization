# Xen staging: the libxl series for memory lending (round 3, with 0003 revised by PF-1b)

**Outcome:** three libxl patches on upstream Xen staging give an x86 PVH guest a virtio-mmio device and, on request, a shared memory window: guest address space into which a backend can later lend memory. They also refuse what such a guest cannot do, such as being saved, migrated or restored. The tests run the real libxl sources against in-memory stand-ins for the hypervisor and XenStore. No Xen host ran, no domain was created and no memory was lent.

This is the upstream-staging form of [patches 0001 and 0002 of this component](../README.md), which target Qubes R4.3's Xen 4.19.6. It went through three rounds, two of them after independent reviews. The direct review of round 3 accepted it with three minor findings, kept as known issues for the next version ([Reviews](#reviews)). It has not been submitted upstream.

## The patches

| Patch | Commit | SHA-256 |
|---|---|---|
| [`0001-tools-libxl-Fail-domain-creation-when-adding-a-virti.patch`](0001-tools-libxl-Fail-domain-creation-when-adding-a-virti.patch) | `dfdccb509a9de92728aee4a5dd863562f015aacc` | `28f7f52700860f72b60ac3525387d0793707f8192c4d4dfc3b8f5f2f3e73dc45` |
| [`0002-tools-libxl-Set-up-virtio-mmio-devices-for-x86-PVH-g.patch`](0002-tools-libxl-Set-up-virtio-mmio-devices-for-x86-PVH-g.patch) | `c130e9ed6b7fa6b6801d425bfc760179d6e7adf7` | `cf9ecce48b3e277e1cc3dcc6d75a0abf59dbb58c23049492743e8d8e6f15b502` |
| [`0003-tools-libxl-Give-x86-PVH-virtio-devices-a-shared-mem.patch`](0003-tools-libxl-Give-x86-PVH-virtio-devices-a-shared-mem.patch) | `e4df7e60c23eb3021a3a1a6e747784513e772ebb` | `bdccf05384d343bb4d55deca3ec5521363bbbd82a1ce4d31a4f6c6dbcf147497` |

[`series`](series) gives the order and [`series-sha256.txt`](series-sha256.txt) the hashes.

- **0001** fixes an upstream bug. `domcreate_launch_dm()` ignored the return value of `libxl__device_add()` for virtio devices, so a domain whose device could not be added was still created, and the caller was told that it succeeded (since `43ba5202e2ee`).
- **0002** sets up each `virtio` entry with `transport=mmio` of an x86 PVH guest:
  - one 4 KiB page in the MMIO hole below 4 GiB, avoiding RAM, reserved device memory, the ACPI tables, the special pages, the local APIC, the guest's `iomem` ranges and other virtio devices, marked `Reserved` in the guest's memory map;
  - the frontend directory `device/virtio-mmio/<devid>`, device IDs from one sequence for both virtio kinds, and `size` next to `base` in the backend directory;
  - libxl reads every key of a device back from its own copy under `/libxl`, which the backend cannot write, and its device list finds PVH devices under `virtio_mmio`.

  It refuses with `ERROR_INVAL` a guest other than PVH with `transport=mmio`, a PVH virtio entry with another transport, and saving, suspending, migrating (Remus and COLO included) or restoring a guest with such devices, because a restore does not rebuild the memory map. `LIBXL_HAVE_PVH_VIRTIO_MMIO` tells callers such as libvirt that this exists.
- **0003** adds `shm_size` and `shm_base` to `libxl_device_virtio` (in `xl`: `shm_size=1G`, a multiple of 2 MiB). libxl reserves the window at the lowest 1 GiB boundary at or above 4 GiB that lies above every memory-map entry, earlier window and `iomem` range, and refuses it unless it ends within the physical address width of the guest's CPUs. It writes `shm_base` and `shm_size` to the backend directory and grows the default paging pool by the window's page tables. A window needs an x86 PVH guest with HAP and `transport=mmio`. `xl.cfg` says that a memory-lending backend accepts windows of at most 1 GiB. `LIBXL_HAVE_DEVICE_VIRTIO_SHM` names the new fields. Since [PF-1b](#pf-1b-the-windows-page-tables-in-the-paging-pool), libxl adds each window's page tables on top of the caller's `shadow_memkb` where it sizes the paging pool and in `libxl_domain_need_memory()`, and leaves `shadow_memkb` itself unchanged.

Without such entries nothing changes: those guests get the same memory map and XenStore entries as on unpatched staging (the comparisons in the table below).

## Results

Every row comes from one run of `receipt.tar.xz: bin/final-pass` from clean trees on 2026-12-09, except the export and the comparison with round 2. These rows describe round 3, tested with round 3's harness (477 checks, 58 mutants). [PF-1b](#pf-1b-the-windows-page-tables-in-the-paging-pool) revised `0003` on 2026-12-11, and the receipt's `test/` now holds PF-1b's harness (506 checks, 63 mutants). Each evidence file starts with its command line and ends with `# exit=N`.

| Check | Result | Evidence |
|---|---|---|
| Build six trees from clean checkouts: staging, staging with 0001, staging with 0001 and 0002, round 1, round 2 and round 3 (Fedora 41 builder, 6 CPUs, 12 GiB, no network) | Exit 0 each. All six give the same warning list: one configure warning (`cannot find wget or ftp`) and no compiler warning | [`evidence/warnings-diff.txt`](evidence/warnings-diff.txt); build logs in the receipt |
| `receipt.tar.xz: test/ci.sh`: the series must pass every check, each other tree must fail exactly its listed scenarios, all other result sections must be identical, and every mutant must be caught | `CI PASS`. Round 3 passes 477 of 477 checks. Staging fails 264, exactly in its 52 named scenarios, and staging with 0001 gives identical results. Staging with 0001 and 0002 fails 75, exactly in the 24 window scenarios. Round 1 fails 69 in its 26 scenarios, round 2 fails 20 in the 5 scenarios of the round-3 fixes. 58 of 58 mutants are caught, each by named scenarios | `receipt.tar.xz: evidence/harness-r3-ci.txt` |
| `receipt.tar.xz: test/selftest.sh`: the CI's checks against real results and fakes | `SELFTEST PASS`: 12 real results accepted, 26 fakes rejected | [`evidence/harness-r3-selftest.txt`](evidence/harness-r3-selftest.txt) |
| Exported symbols (`receipt.tar.xz: bin/abi.sh`) | All 22 installed libraries export the same symbols as staging (libxenlight: 1226), and libxenlight keeps the SONAME `libxenlight.so.4.23`. `abidiff` exits 4: `libxl_device_virtio` grows from 384 to 512 bits | [`evidence/abi-check.txt`](evidence/abi-check.txt) |
| Comparison with round 2 | Same warning lists; all 22 libraries export the same symbols with the same SONAMEs | [`evidence/compare-round2.txt`](evidence/compare-round2.txt) |
| Golang bindings | The regenerated files equal the committed ones | [`evidence/golang-regen.txt`](evidence/golang-regen.txt) |
| Non-x86 lines of `libxl_virtio.c` | Compile with `-Werror` with the 4 x86 blocks disabled; a control with an unused variable is rejected. This is not an Arm build | [`evidence/nonx86-compile.txt`](evidence/nonx86-compile.txt) |
| Whitespace (`git diff --check`) | No output | [`evidence/diff-check.txt`](evidence/diff-check.txt) |
| Export | `git am` of the three files on pristine staging reproduces the series tree; 0 `Signed-off-by` lines | [`evidence/export-check.txt`](evidence/export-check.txt) |
| Files changed | 13 files, +595/-17 | [`evidence/series-files.txt`](evidence/series-files.txt) |
| What round 3 changed (`git range-diff` against round 2) | 0001 is unchanged, 0002 carries both fixes, 0003 is only rebased | [`evidence/range-diff.txt`](evidence/range-diff.txt) |

**Test doubles.** `receipt.tar.xz: test/pvh_virtio_test.c` builds the real libxl sources with AddressSanitizer and UndefinedBehaviorSanitizer and replaces the hypercalls and the XenStore transport with in-memory stand-ins through the linker's `--wrap`. These are not Xen results.

## PF-1b: the window's page tables in the paging pool

Xen keeps a guest's page tables in a paging pool, which libxl sizes from `shadow_memkb`. Round 3 added a window's page tables (2060 KiB for a 1 GiB window) only when the caller left `shadow_memkb` at its default. Qubes' libvirt sets `shadow_memkb` for every domain, so on Qubes the window was never counted. A first fix added the window to the caller's `shadow_memkb`. Its review found that `libxl_domain_need_memory()` fills in the caller's configuration in place, so the window was counted twice and grew on every restart, and that fix was rejected.

PF-1b (`0003` at `e4df7e60c23eb3021a3a1a6e747784513e772ebb`) leaves `shadow_memkb` at the caller's value. libxl adds each window's tables on top of it, with an overflow-checked sum, where it sizes the paging pool, in `libxl_domain_need_memory()`'s total and in the NUMA placement estimate. A sum that overflows fails with `ERROR_INVAL` and one logged error. `0001` and `0002` are unchanged. The R4.3 port `1312` (SHA-256 `8410c9ba2def68fe473a827117cae74139db95e61552f7547f967846bcb4b2b5`) has the same change and commit message.

| Check | Result | Evidence |
|---|---|---|
| PF-1b's harness on round 3, before the fix | 11 of 506 checks fail, in the 9 window scenarios | [`harness-pre-r3.txt`](evidence/pf1b/harness-pre-r3.txt), [`expect-pre-r3.txt`](evidence/pf1b/expect-pre-r3.txt) |
| The same on the rejected first fix | 15 of 506 fail; the window is counted twice, grows on restart, and an overflowing sum reaches Xen | [`harness-pre-r4.txt`](evidence/pf1b/harness-pre-r4.txt), [`expect-pre-r4.txt`](evidence/pf1b/expect-pre-r4.txt) |
| PF-1b | 506 of 506 pass. With a 1 GiB window and a caller's 8192 KiB, `shadow_memkb` stays 8192 KiB and the pool is 10252 KiB, also after a restart | [`harness-post.txt`](evidence/pf1b/harness-post.txt), [`expect-post.txt`](evidence/pf1b/expect-post.txt) |
| Full gate (`receipt.tar.xz: test/ci.sh` and `test/selftest.sh`) | `CI PASS`: 506 checks pass, and every other tree fails exactly its listed scenarios; 63 of 63 mutants caught; `SELFTEST PASS`, 12 accepted and 26 rejected | [`gate-driver.txt`](evidence/pf1b/gate-driver.txt), [`gate-mutants-named-failures.txt`](evidence/pf1b/gate-mutants-named-failures.txt), [`gate-harness-selftest.txt`](evidence/pf1b/gate-harness-selftest.txt) |
| Golang bindings and build warnings | the regenerated files are equal; the warnings equal round 3's | [`golang-regen.txt`](evidence/pf1b/golang-regen.txt), [`warnings-r3-vs-dist.txt`](evidence/pf1b/warnings-r3-vs-dist.txt) |
| The change (`git range-diff`) | against round 3, and against the rejected first fix | [`range-diff-0003.txt`](evidence/pf1b/range-diff-0003.txt), [`range-diff-0003-from-round4.txt`](evidence/pf1b/range-diff-0003-from-round4.txt) |

**The published r9 packages predate PF-1b.** r9's Xen `4.19.6-7.virtgpulab3` was built from the earlier `1312`, so under Qubes' libvirt it sizes the pool from `shadow_memkb` alone. That was harmless on the tested qubes. Xen allocates all of a window's page tables when the window opens, so a pool that is too small can only make the open fail with an error. Every live open of a 1 GiB window succeeded, on qubes with 2 to 4 vCPUs, whose pool has room to spare. A qube with 1 vCPU and less than about 130 MiB of maximum memory could fail that open. PF-1b goes into a Xen package with the next change that needs a new one.

What PF-1b's tests do not show: they run the real libxl sources with stand-ins for Xen and XenStore, so no domain was created and no pool was allocated. The NUMA placement change is compiled but not run. No xl or libvirt ran; their behaviour comes from reading their code.

## Reviews

| Round reviewed | Reviewer and route | Verdict | Findings | What happened |
|---|---|---|---|---|
| Round 1 (`dedf8c3055209a6a2f4f27c09db476e00889aeff`) | Gemini (`gemini-4-carbon`) through a gateway (`ai-gateway-google`) | REJECT | 6: 1 BLOCKER, 4 MAJOR, 1 MINOR | Round 2 confirmed and fixed five, refuted two sub-claims (the soft-reset path, which staging already refuses for PVH guests, and 32-bit `strtoul` on x86_64) and changed no code for the ABI finding. The reviewer's final write never ran; its text was recovered from the task log: `receipt.tar.xz: evidence/review-round1-gateway.md` |
| Round 2 (`57daac5e38798cc54eb9c641ab5f1fc478f0072f`) | Gemini (`google/gemini-4-carbon`), direct | ACCEPT-WITH-FIXES | 3: 1 MAJOR, 2 MINOR | Round 3 fixed F1 (the page search wrapped at the top of the 64-bit address space) and F2 (the device list and the read-back) in 0002. Each fix has checks that fail on round 2 and mutants that undo it (m51 to m58). F3 (the ABI) needs no code: packages must carry versioned dependencies. `receipt.tar.xz: evidence/review-round2-direct.md` |
| Round 3 (`5b6baa52f2e4fee4359c6168468456e144606faf`) | Gemini (`google/gemini-4-carbon`), direct | ACCEPT | 3 MINOR | It found round 2's F1 and F2 fixed and kept round 2's F3 as its own F3. Round 3 stays the final round; the three findings are known issues for the series' next version, [listed below](#known-issues-for-the-next-version). `receipt.tar.xz: evidence/review-round3-direct.md` |
| PF-1, a first fix (`0003` `ca1a3bf2`, R4.3 `1312` `5078d932`) | Gemini (`google/gemini-4-carbon`), direct | REJECT | 4: 1 BLOCKER, 1 MAJOR, 2 MINOR | All four were confirmed. `libxl_domain_need_memory()` fills in the caller's configuration in place, so the window was counted twice and grew on every restart (F1); no test ran the need calculation or the defaults twice (F2); an unchecked addition could wrap (F3); the docs misstated the units and what the deprecated call sees (F4). PF-1b replaced the design ([copy](evidence/pf1b/review-pf1-libxl.md)) |
| PF-1b (`0003` `e4df7e60`, R4.3 `1312` `78d40915`) | Gemini (`google/gemini-4-carbon`), direct | ACCEPT | 0 | The published `0003` and `1312` ([copy](evidence/pf1b/review-pf1b-libxl.md)) |

A gateway route does not count as the required direct review, so the next round was reviewed directly. PF-1 and PF-1b: Fable: incomplete (not launched; stopped by a provider safeguard on this subject). The published review copies differ from the originals only by the build host's name.

### Known issues for the next version

The round-3 review found these by reading the code; none of them was run.

- **(a) The virtio type string is not checked on x86 PVH.** For an x86 PVH guest, `libxl__virtio_check_config()` does not look at `virtio->type`. A NULL type reaches a `%s` format, and a malformed type is written to XenStore and makes a later step fail. The unchecked format is upstream code that predates the series: line 62 of staging's `libxl_virtio.c`, which serves upstream's virtio devices on Arm (`receipt.tar.xz: evidence/review-round3-type-format.txt`). The series makes it reachable on x86 PVH.
- **(b) The address-width check ignores a 32-bit guest without PAE.** The window's address width comes from CPUID leaf `0x80000008`, which overrides the 32-bit limit of a `pae=0` guest. Such a guest could get a window above 4 GiB that it cannot reach. Its GPU device is then unusable; isolation is not affected, because the window is only address space of that guest.
- **(c) `libxl_device_virtio` grows from 48 to 64 bytes on x86-64.** Upstream's SONAME changes with every release (`libxenlight.so.4.23` here), so upstream builds are not affected. The R4.3 backport keeps 4.19's SONAME and pairs its packages through the virtual provide `libxenlight(pvh-virtio-shm)`, which the patched libvirt requires (`../../qubes-lending/receipt.tar.xz: evidence/r2/libvirt/b4-spec-checks.log`). So the package manager refuses patched libvirt with stock xen-libs; that install check is in the records of the R4.3 package lanes, which a later pass publishes.

## What this does not show

- No Xen host ran this round, and no domain was created. Round 1 of the tools did run in the [nested test bed](../../../qa/xen-nested/README.md) on unpatched staging: a PVH borrower got its 1 GiB window in its memory map and in XenStore. The window is reserved address space only; nothing was lent into it. The lending hypervisor and dom0 kernel are separate series.
- Arm was not built.
- 0001 has no check or mutant: `domcreate_launch_dm()` runs only after a domain is built, which the harness does not reach.
- The save, suspend, Remus and restore checks stop at the first call that would change state. They show that the refusal comes first, not that a whole save or restore works.
- Unmodified staging already refuses a soft reset of a PVH guest, before the series' code, and logs nothing.
- No libxl caller lists virtio devices today. The list works for the day one does.
- `libxl_device_virtio` grows from 48 to 64 bytes with an unchanged SONAME. Every program that allocates it, libvirt included, must be rebuilt against the new `libxl.h`, and packages need versioned dependencies.

**Open risks.** The width comes from the guest's CPUID policy; reviewers may prefer another source. A window goes above every `iomem` range, so a guest with a high `iomem` range may find no room below its address width and fail to build. One of the two wrap sites fixed in round 3, a memory-map entry that ends inside the last page, is reachable only with a hand-made memory map.

## Reproduce

On the build host, in `/srv/qubes-lab/runs/lending.QfgOPc8i/libxl` (the scripts use that path, and read the staging clone `../src/xen-staging`):

Build the image `localhost/lending-libxl-builder` from `receipt.tar.xz: builder/Containerfile`, then run the gate. The lane's image build was not logged, so the first line is an example:

```sh
podman build --cpu-period=100000 --cpu-quota=600000 --memory=12g -t localhost/lending-libxl-builder builder
bin/final-pass        # builds the six trees below, then runs test/ci.sh, test/selftest.sh and the other checks
```

| Tree | Commit |
|---|---|
| `xen-base` | staging `2886b63d36d2f51884bd70c3d6af10740657988f` |
| `xen-s1` | 0001, `dfdccb509a9de92728aee4a5dd863562f015aacc` |
| `xen-s2` | 0001 and 0002, `c130e9ed6b7fa6b6801d425bfc760179d6e7adf7` |
| `xen-r1` | round 1, `dedf8c3055209a6a2f4f27c09db476e00889aeff` (tree `acce089403a8ca5bc4e7f2b91b1be3ebc22de7e2`) |
| `xen-r2` | round 2, `57daac5e38798cc54eb9c641ab5f1fc478f0072f` (tree `02aed253eda62761bd568cdfb00f95f70e4dd927`) |
| `xen` | round 3, branch `lending` at `5b6baa52f2e4fee4359c6168468456e144606faf` |
| `xen` with PF-1b | `0003` revised, `e4df7e60c23eb3021a3a1a6e747784513e772ebb`, in the PF-1 lane's clone (`/srv/qubes-lab/runs/pf1-paging-pool`) |

Rounds 1 and 2 are not upstream. Their patch files are in `receipt.tar.xz: evidence/receipt.tar.xz` (`receipt/patches-round1/`, `receipt/patches-round2/`); applied to staging they give exactly the two trees above (checked with `git apply --cached` on 2026-12-09). The harness in `receipt.tar.xz: test/` works like the one [one directory up](../README.md#reproduce): `test/run.sh TREE NAME` exits 0 if every check passed, 1 if checks failed, 2 if the build failed and 3 if a sanitizer stopped it; `receipt.tar.xz: test/mutate.sh` applies each `test/mutants/*.json` to scratch copies only. That inner receipt also holds the raw build logs, the harness outputs and the lane's handoff; it is not needed for review.

## Source pins

| | |
|---|---|
| Xen base | upstream staging `2886b63d36d2f51884bd70c3d6af10740657988f` (committed 2026-12-08, read 2026-12-09), 4.23.0-unreleased |
| Series | branch `lending` of the build-host clone `/srv/qubes-lab/runs/lending.QfgOPc8i/libxl/xen`, not pushed; `git format-patch --base=2886b63d36d2f51884bd70c3d6af10740657988f`; the three files applied with `git am` give tree `927f7561cd032c1dda375da22c21aa174a11df20` |
| Built library | `libxenlight.so.4.23.0` SHA-256 `57f72e5ece1585a7d2fe15dfc68623208a2043534274ff2f429a70e3b0685add`, build ID `e131d47623604bfe667d3c90baabe77f87712987`; `xl` SHA-256 `42c992288a83094f107ea82ca6d940741058d14cc3599ca8af460a3f6ea95c80` (`receipt.tar.xz: evidence/dist-info.txt`); kept on the build host, not published |
| Toolchain | Fedora 41 (`fedora@sha256:893f7eef...`), the Qubes R4.3 dom0 build root, plus libabigail: `receipt.tar.xz: builder/Containerfile` |
| PF-1b | `0003` at `e4df7e60c23eb3021a3a1a6e747784513e772ebb`, round 3 plus the PF-1b change; the R4.3 port `1312` at `78d40915d115889deda96a3893fe4aab448458a6`; in the PF-1 lane's clones, not pushed (read 2026-12-11) |

## Receipt

[`receipt.tar.xz`](receipt.tar.xz) is optional and not needed for review. It holds the builder (`builder/`), the helper scripts (`bin/`), the test harness and its mutants (`test/`), the full harness output, the reviews, and the earlier receipt (`evidence/receipt.tar.xz`), unchanged. A file cited as `receipt.tar.xz: <path>` is the member at `<path>`. `SHA256SUMS` lists the receipt, and `receipt.SHA256SUMS` lists every member with its SHA-256. To unpack and check it: Since PF-1b, `test/` is PF-1b's harness, and `evidence/pf1b/gate-harness-ci.txt` is the output of its full gate's `ci.sh`.

```sh
sha256sum -c SHA256SUMS
mkdir receipt && tar -xJf receipt.tar.xz -C receipt
(cd receipt && sha256sum -c ../receipt.SHA256SUMS)
```
