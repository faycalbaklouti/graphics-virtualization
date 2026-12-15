<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

# Independent Re-Review (Round 2): Candidate r10-rc5 (unsigned)

Verdict: PASS-WITH-FINDINGS

Round 2 of candidate `r10-rc5` (`<build-host>:<build-workspace>` commit `964a749ec6a63ac969e6c38e354516846544acf6`, tree `53a0e7d5dc5dce104bc01635fe9d4e03172cb9b8`, `dirty_tracked=0`) closes all four findings from Round 1 (`F1 [BLOCKER]`, `F2 [MAJOR]`, `F3 [MINOR]`, and `F4 [LOW]`). Every candidate RPM and reused binary stays byte-identical to Round 1 (`36/36` candidate RPMs unsigned across all four RPM signature tags, `19/19` `repo-r9` RPMs byte-identical to `<archive-host>:lending-r9-offhost`, `15` distinct `video-rc4` RPMs byte-identical to `video-rc4/out/rpms`, `3/3` `qubes-virtgpu-dom0*` and `3/3` `kernel-latest*` and `13/13` `mesa-*` matching their builds, `1/1` `qubes-gui-agent-wayland` matching `r10-rc3`, `allgpu-vm-r10-rc5` `0/35` files changed). Only the four dom0 script/extras files (`install-rc.sh`, `revert-r9.sh`, `rc-common.sh`, `rc5-extras.tsv`) changed in the two dom0 bundles.

The verdict is `PASS-WITH-FINDINGS` for two non-blocking `LOW` documentation precision gaps in `<internal-record>` (`R2-F1`: Window 2 Part A Step 6 says to install all 13 Mesa RPMs offline instead of the 6 core runtime Mesa packages; `R2-F2`: Window 2 still labels `<internal-record>` as `PARTIAL` although it is now `PASS` while `REVIEW-9.md` remains `PENDING`, Step 3 should note that `/root/r9-dom0-fc41` needs the full signed `dom0-fc41/` directory including `repodata/repomd.xml.asc` under `repo_gpgcheck=1`, and Window 1 Step 15 cites the Fedora 44 container stand-in's 1,905 package count rather than `<amd-host>`'s 1,909). Neither finding blocks orchestrator signing on `<archive-host>` or Window 1 on `<amd-host>`, and no further assembly round is needed for `r10-rc5`.

All verification ran strictly read-only on canonical `r10-rc5` artifacts across `<build-host>` (`boot_id` `eabbd401-4f94-406b-8682-6afc77350be9`), `<build-host>` (`boot_id` `5e6384ad-944f-4e81-9cb6-f6743021a317`), `<build-host>` (`boot_id` `b09c74d7-8e85-44e6-8f77-eae7f8c6831a`), and `<archive-host>` (`boot_id` `4dbd51d9-8c1c-46a5-88a0-5e36cbfc7725`). All scratch work ran under `<build-workspace>` on those build hosts and was removed afterwards (`scratch_exists=0`, `rev_containers=0`, `rev_procs=0` on `<build-host>`, `<build-host>`, and `<build-host>`; local `<local-scratch>` removed). Pre- and post-review artifact manifests matched byte-for-byte on every host (`<build-host>`: `266aa441de5190a7db16d594ed39cc411e5e99b69b84db4e804d809e898e9bfb`; `<build-host>`: `8d1f751c6e055c8cb738d380d6ed9a1290a83b51019f1e41d536690029ff8803`; `<build-host>`: `03b53d8a8256bcb5c62ec3d476d2864ef0d855a5fd530ba5bb777994fb68e658`). Nothing was signed, pushed, or committed, and nothing ran on `<amd-host>`, NVIDIA hardware, or cloud accounts.

---

## Closure of Round 1 Findings (`REVIEW-RC5.md` F1-F4)

| ID | Round 1 Severity | Round 2 Status | Evidence |
|---|---|---|---|
| F1 | BLOCKER | CLOSED | `rc5-extras.tsv:15-17` models `kernel-latest`, `kernel-latest-modules`, and `kernel-latest-devel` as `inst`. `rc-common.sh` (`964a749e`) adds exact NEVRA/arch/header/signature helpers (`:211-393`), `--setopt=installonly_limit=0` on `dnf_from` when `inst` entries exist while retaining `protect_running_kernel=1`, `gpgcheck=1`, and `repo_gpgcheck=1` (`:657-674`), and pre-mutation running-kernel refusal + missing baseline kernel restoration in `revert_to_r9()` (`:970-1044`). `install-rc.sh:122-240` co-installs baseline-present `inst` packages via `DNF_INSTALLONLY=1 dnf_from ... install`, verifies headers/signatures/`rpm -V --nomtime`, and enforces exact kernel delta via `before-kernels.txt`/`after-kernels.txt`. Independently verified in offline rootless Fedora 41 `systemd` PID 1 + `dnf5 5.2.17.0` containers (`Suite A2` `10/10 PASS`, author driver `Case A8` `14/14 PASS`, isolated original `15-dom0-test.sh` `Suite B` `5,603 PASS, 0 FAIL`). `LIVE-REQUEST.md` Window 1 Steps 4 and 15 now specify `grubby --set-default` + reboot into `virtgpulab4` and reboot back into `7.3.7-1.qubes.virtgpulab3.fc41.x86_64` before `revert-r9.sh`. |
| F2 | MAJOR | CLOSED (see non-blocking `R2-F1`, `R2-F2`) | `LIVE-REQUEST.md` Window 2 separates Part A (runnable stock-R4.3.2 baseline/cache/install/boot/rollback, exact `nv-getparam-gsp` source path on `<build-host>` with verified parameter IDs `0x51554201 -> 0x51554231` and `21 -> 1` matching `nvt.h:16-21` and `nv-getparam-gsp.c:35-50`, opt-in/control/N5/hang-blame checks), Part B (actual existing `harness-r9` `126bbed5` paths, `probe_nouveau.c` `bo-nouveau`/`hold-nouveau`, `native-console.sh NVIDIA` -> `gl-readback-probe zink NVK`, `context.nvidia.template.json` `b45b56db`, S06 retaining `--amdgpu-bo --evict vram,gtt --keep-slot` under `"vendor": "nvidia"`), and Part C (unimplemented/pending prerequisites: `REVIEW-9`, `vk-nonce-present --driver nvk`, `G8` client). Window 1 C4(b) is updated to reviewed `live-kit-r6` (`4812bcaf3a39add4...`, `81/81` verified on `<archive-host>`, `48/48` checks required, never r5), and S07/S11/S12 stay explicitly open per `<internal-record>`. |
| F3 | MINOR | CLOSED | `LIVE-REQUEST.md` Window 1 documents the exact `rp-tpl.sh:22` `awk ... \| sed 's/26\.2\.8-1\.fc44\.gpuvirtio3/26.2.8-1.fc44.gpuvirtio4/g'` extraction, exact 1-line `R10V` diff, extracted `r10-template-rc5.sh` (`139879094ec1b4fd`), and 6-package `versionlock-r10-rc5.toml` (`b98332d0`). Independently verified in `Suite C` on `<build-host>` (`localhost/allgpu-pkgvm-f44:1`): independent extraction matches the archive byte-for-byte, raw `gpuvirtio3` fails, unsigned refused, `DRY_RUN=1` passes, real run passes with 6 `gpuvirtio4` locks, and `TARGET=r9` undo + live3 restore reproduces exact 1,905-package `s0`. |
| F4 | LOW | CLOSED | `grep -rn 'rc5-extras' R/repo/dom0/` returns `0` hits; `RC5_EXTRAS_FILE` is derived from `candidate.env` across `install-rc.sh`, `finish()`, `revert-r9.sh`, `take_lock()`, and `release_lock()`. Independently proven in `Case A6b` with `alt-extras-r2.tsv` and cross-bundle `revert-r9.sh` from a bundle without `RC5_EXTRAS_FILE`. `HANDOFF.md` documents the `qubes-virtgpu-dom0.spec.in:53-58` §11.5 runtime-gate rationale and accurate `nouveau.ko` KUnit hook wording (`CONFIG_DRM_NOUVEAU_KUNIT_TEST` unset, 0 KUnit test-suite syms, 0 `kunit.ko` deps, 2 `vmlinux` static-stub refs `U kunit_hooks` and `U kunit_running` under Qubes' `CONFIG_KUNIT=m`, identical to `xen-gntdev.ko`). Stray files removed (`R/src/units` `git status` empty; `<build-host>:R/tpl-check/bundle/`, `R/work/f1-probe`, and superseded `allgpu-pkg-r10-rc3-rc5dom0*` removed; remaining 18 untracked `R/repo` entries verified to be 13 `r10-assembly` symlinks + 5 build/gate dirs). |

---

## New Round 2 Findings (All Non-Blocking)

### R2-F1 [LOW] `LIVE-REQUEST.md` Window 2 Part A Step 6 says to install all 13 Mesa RPMs offline instead of the 6 core runtime Mesa packages

Location: `<internal-record>` (Window 2 Part A Step 6) and `<build-host>:<build-workspace>`

Detail:
Window 2 Part A Step 6 instructs the operator inside `fedora-44-gpu` (cloned from stock `fedora-44-xfce`) to `"upgrade/install all 13 Mesa 26.2.8-1.fc44.gpuvirtio4 RPMs + qubes-gui-agent-wayland-0.0.1-8.allgpu.fc44 + 7 Fedora deps from /home/user/QubesIncoming/dom0"`. Checking `rpm -qp --requires` across all 13 Mesa RPMs in `allgpu-vm-r10-rc5/vm-fc44/` shows that 7 of the 13 are optional `-devel`, OpenCL, and Teflon subpackages (`mesa-dxil-devel`, `mesa-libEGL-devel`, `mesa-libGL-devel`, `mesa-libOpenCL`, `mesa-libOpenCL-devel`, `mesa-libTeflon`, `mesa-libgbm-devel`) whose requirements (`libglvnd-devel`, `mesa-khr-devel`, `pkgconfig(libdrm)`, `libSPIRV-Tools`, `libLLVMSPIRVLib`, `libclc`, `ocl-icd`, `opencl-filesystem`) are not present in `allgpu-vm-r10-rc5/` or in a stock offline `fedora-44-xfce` template. Attempting an offline `dnf install` of all 13 fails with missing OpenCL/LLVM/devel providers, whereas the 6 core runtime Mesa packages (`mesa-dri-drivers`, `mesa-filesystem`, `mesa-libEGL`, `mesa-libGL`, `mesa-libgbm`, `mesa-vulkan-drivers`) match Window 1's `r10-template-rc5.sh` and the 6-entry `versionlock.toml` stanza.

Smallest correction:
In Window 2 Part A Step 6, replace `"all 13 Mesa 26.2.8-1.fc44.gpuvirtio4 RPMs"` with `"the 6 core runtime Mesa 26.2.8-1.fc44.gpuvirtio4 packages (mesa-dri-drivers, mesa-filesystem, mesa-libEGL, mesa-libGL, mesa-libgbm, mesa-vulkan-drivers), as in Window 1's r10-template-rc5.sh"`.

### R2-F2 [LOW] Three minor documentation details in `LIVE-REQUEST.md` (`harness-r9` handoff status, `r9-dom0-fc41` signed repodata note, and `<amd-host>` template package count)

Locations:
- `<internal-record>` (Window 2 Part A Step 3, Part B intro, Part C item 1; Window 1 Step 15)

Detail:
1. Window 2 Part B and Part C item 1 describe `<internal-record>` as `PARTIAL`, whereas `<internal-record>` is now `Result: PASS for the round 9 harness`. `<internal-record>` is still `Verdict: PENDING`, so the review gate itself remains accurate.
2. Window 2 Part A Step 3 sets `repo_gpgcheck=1` on `baseurl=file:///root/r9-dom0-fc41` while listing the 6 `r9` Xen RPMs to stage. Copying only those 6 RPMs without `repodata/repomd.xml.asc` from `<archive-host>:<lab-workspace>` will cause `dnf` to fail `repo_gpgcheck=1`; the operator must copy the complete signed `dom0-fc41/` directory (verified intact with `repomd.xml.asc` on `<archive-host>`).
3. Window 1 Step 15 notes `rp-l3restore.sh (restores agent 55022a93 and 1,905 packages)`; 1,905 is the Fedora 44 container stand-in baseline (`s0`), while `<amd-host>`'s real `fedora-44-gpu` baseline recorded in `<internal-record>` is 1,909 packages (`dda94629`).

Smallest correction:
Update Window 2 Part B/C to say `<internal-record>` is `PASS` with `REVIEW-9.md` `PENDING`; clarify in Window 2 Part A Step 3 to copy the complete signed `dom0-fc41/` directory (including `repodata/repomd.xml.asc`) to `/root/r9-dom0-fc41`; and note 1,909 packages (from `<amd-host>`'s pre-window snapshot) in Window 1 Step 15.

---

## Independent Verification Record

### 1. Static Audit, Git Hygiene, Doc Parity, Manifests, and Binary Byte Identity

| Check | Result | Tier |
|---|---|---|
| Git state & commit trailer (`<build-host>:R/repo`) | `HEAD` `964a749ec6a63ac969e6c38e354516846544acf6`, tree `53a0e7d5dc5dce104bc01635fe9d4e03172cb9b8`, `dirty_tracked=0`, author `faycalbaklouti <133955468+faycalbaklouti@users.noreply.github.com>`, `Co-authored-by` trailer present, no `Signed-off-by`. `git diff abb89637..964a749e` (`052ce66d5ecbd7ac...`, 3 files, `+316/-46`) matches `R/patches/f1-f4-dom0.patch` byte-for-byte. `R/src/units` `git status` empty (`0` untracked/modified). Remaining 18 untracked entries in `R/repo` are 13 `r10-assembly` input symlinks + 5 build/gate dirs (`builds/`, `logs/`, `compare/`, `product/`, `dom0test/`). | static |
| Workstation vs `<build-host>` doc parity | `HANDOFF.md` (`8,143` B, `b9373dab278640ff`), `LIVE-REQUEST.md` (`30,845` B, `85861ab8c6aa43de`), and `REVIEW-REQUEST.md` (`15,593` B, `bbfb8d19b77aa4f9`) are byte-identical on workstation and `<build-host>`. | static |
| Script lint & syntax | `bash -n` OK on all 4 dom0 scripts; offline `docker.io/koalaman/shellcheck:stable -x -S warning -P /src` passes with 0 warnings; `grep -rn 'rc5-extras' R/repo/dom0/` = 0 hits. `R/repo/dom0/{install-rc,rc-common,revert-r9,record-r9-baseline}.sh` match both dom0 bundles byte-for-byte (`5697e2d1`, `6dc831ad`, `0d624015`, `8324501e`). | static / container |
| Bundle diffs vs Round 1 (`baseline-abb89637`) & checksums | `allgpu-pkg-r10-rc5-<amd-host>` (`59/59` OK, `SHA256SUMS` `d856f939...`) and `allgpu-pkg-r10-rc5-standin` (`59/59` OK, `ae2a361d...`) differ from `baseline-abb89637` in exactly 4 files (`install-rc.sh`, `revert-r9.sh`, `rc-common.sh`, `rc5-extras.tsv`); all 21 `repo-r10-rc5` RPMs, 19 `repo-r9` RPMs, and repodata are byte-identical (`<amd-host> == standin`). `allgpu-vm-r10-rc5` (`35/35` OK, `2337a848...`) has 0/35 files changed. `UNSIGNED.txt` present and `0` `.asc` files across all 3 bundles. | static |
| Unsigned status & reused binary byte identity | All `36/36` candidate RPMs (`21` dom0 + `14` `vm-fc44` + `1` `dom0-vmkernel`) report `(none)\|(none)\|(none)\|(none)` across `SIGPGP`, `SIGGPG`, `RSAHEADER`, and `DSAHEADER`. All `7/7` `fedora-fc44-agent-deps` carry Fedora `RSAHEADER` (`Key ID dbfcf71c6d9f90a6`); all `19/19` `repo-r9` RPMs carry lab signatures (`Key ID bfe778d7f4520614`) and match `<archive-host>:lending-r9-offhost` `19/19` byte-for-byte. Rebuilt/reused candidate matches: `3/3` `qubes-virtgpu-dom0*` match `R/repo/builds/r10-rc5/RPMS/`, `15` distinct `video-rc4` RPMs (`qubes-core-dom0`, `qubes-video-host`, `qubes-video-va-radeonsi`, `11` `libvirt-*`, `qubes-virtgpu-vm-kernel` present in both dom0 and vm bundles) match `<build-host>:video-rc4/out/rpms/` byte-for-byte, `3/3` `kernel-latest*` match `<build-host>:R/kernel`, `13/13` `mesa-*` match `<build-host>:R/mesa`, and `1/1` `qubes-gui-agent-wayland` (`228a8f1e`) matches `r10-assembly/vm-rc3`. | static |
| Manifests, source-vs-heads, EVR, key scan, external pins | `python3 recipe/make-manifests.py` leaves `git status --porcelain recipe/manifests` empty (`0` prior-manifest diffs). `18-key-scan.sh` reports `key material found: 0`. `55-source-vs-heads-f1fix.log` confirms `8/8` `SOURCE-VS-HEADS PASS`; `evr-check-f1fix.log` confirms `23/23` `EVR_ORDER_PASS`. External kits verified: `<archive-host>:video-rc4-signed/live-kit-r6/SHA256SUMS` (`4812bcaf3a39add4...`, `81/81` OK, exact `C4B-QUBES`/`C4B-RUN`/`C4B VERDICT` strings), `<build-host>:pkg-vm/R10-TEMPLATE-STEPS.md` (`c624ee7c...`), `<build-host>:nv-kernel/src/.../qa/nouveau-kernel/{nv-getparam-gsp.c,nvt.h,nvt.c,run.sh}`, `<build-host>:nv-guest/qa-stage/nouveau-guest/src/`, and `<build-host>:harness-r9` (`126bbed5...`, `SHA256SUMS` `ddb3b1b1...`, `context.nvidia.template.json` `b45b56db...`). | static |
| Evidence tier discipline | Every check in `HANDOFF.md`, `REVIEW-REQUEST.md`, and `LIVE-REQUEST.md` keeps tiers separated (`container`, `unit`, `QEMU`, `static`); `HANDOFF.md` and `LIVE-REQUEST.md` explicitly state nothing ran on bare-metal Qubes (`<amd-host>`) or NVIDIA hardware (`<cloud-account>`/`<cloud-account>` account hold; Window 2 Part C prerequisites pending). | static |

### 2. Independent Offline Rootless Container Verification (`Suite A2`, `Case A8`, `Suite B`, `Suite C`)

All `Suite A2` cases ran on `<build-host>` in fresh throwaway offline (`--network=none`) rootless Fedora 41 containers (`localhost/video-rc4-dom0test:r9`, real `systemd` PID 1, real `dnf5 5.2.17.0` with `installonly_limit = 3` and `protect_running_kernel = 1`), using an ephemeral container-tmpfs RSA-2048 test key destroyed on build-container exit (`18-key-scan.sh` = `0` on review scratch), minimal stub RPMs for the 6 container-absent kernel packaging dependencies (`qubes-core-dom0-linux-kernel-install`, `dracut`, `binutils`, `/usr/bin/make`, `/usr/bin/perl`, `elfutils-libelf-devel`) plus 3 older stub kernels (`kernel-6.18.51`, `kernel-latest-7.3.5`, `kernel-latest-7.3.6`), real `r9` (`virtgpulab3`) and `rc5` (`virtgpulab4`) `kernel-latest`, `kernel-latest-modules`, and `kernel-latest-devel` RPMs, and a `-Wall -Wextra -Werror` `libfake_uname.so` `LD_PRELOAD` shim to test exact `uname -r` transitions. Every setup step asserted `rpm -q` on the installed baseline kernel RPMs before running the test.

| Case | What was actually run | Observed result | Tier |
|---|---|---|---|
| `A0` | Unmodified shipped `install-rc.sh` from `:ro` `allgpu-pkg-r10-rc5-standin` and `allgpu-pkg-r10-rc5-<amd-host>` | PASS: both refused (`rc=1`), `0` rpmdb mutations, `/root/e2e/LOCK` absent | container PID 1 |
| `A1` | Pre-fix `abb89637` scripts + pre-fix `upg` `rc5-extras.tsv` on real `r9` `kernel-latest` + `kernel-latest-modules` (`virtgpulab3`) | PASS (F1 bug reproduced): `install-rc.sh` exits `1`, auto-rollback fails, `revert-r9.sh` exits `1` (`FAIL: rpm -q kernel-latest: exit 0: kernel-latest-7.3.7-1.qubes.virtgpulab3.fc41.x86_64; kernel-latest-7.3.7-1.qubes.virtgpulab4.fc41.x86_64`), `/root/e2e/LOCK` left held with 2 versions of both packages | container PID 1 |
| `A2` | Fixed `964a749e` lifecycle with 4 pre-existing kernels (`kernel-6.18.51`, `kernel-latest-7.3.5`, `7.3.6`, real `r9` `virtgpulab3` kernel+modules; `devel` absent): install on `virtgpulab3`, attempt revert on `virtgpulab4`, test raw `dnf5 remove` on `virtgpulab4`, manual revert on `virtgpulab3` | PASS: install `rc=0` co-installs `kernel-latest` + `kernel-latest-modules` `virtgpulab4` (`5 -> 7` kernel entries, `0` pre-existing kernel headers lost, `devel` skipped, video/libvirt/core/vgpu installed/upgraded); `revert-r9.sh` on `virtgpulab4` refuses (`rc=1`, `0` new `CHANGE dnf` lines, rpmdb unchanged, lock held); raw `dnf5` refuses (`Problem: The operation would result in removing of running kernel: kernel-latest-1000:7.3.7-1.qubes.virtgpulab4.fc41.x86_64`); `revert-r9.sh` on `virtgpulab3` succeeds (`rc=0`, `END STATE PASS`, `266` packages and all 5 kernel headers byte-identical to before, `LOCK released`, `$STATE/{candidate.env,rc5-extras.tsv}` cleaned) | container PID 1 |
| `A3` | Optional `kernel-latest-devel` (`virtgpulab3`) present alongside `kernel-latest` + `kernel-latest-modules` | PASS: all 3 `virtgpulab4` packages co-installed (`2/2/2`), running-kernel refusal `rc=1`, manual revert on `virtgpulab3` `rc=0`, exact `265`-package baseline restored, lock released | container PID 1 |
| `A4a` | Automatic rollback on mid-upgrade `dnf` failure injected right after `virtgpulab4` kernel+modules co-install (before `qubes-video-host` install) | PASS: `install-rc.sh` exits `1`, `finish()` rolls back co-installed `virtgpulab4` + upgraded packages (`END STATE PASS`, `FAILED after a package change (exit 1); r9 restored with rpm -V clean`, `LOCK released`), exact `264`-package baseline restored | container PID 1 |
| `A4b` | Automatic rollback on post-install `rpm -V --nomtime kernel-latest-modules-7.3.7-1.qubes.virtgpulab4.fc41.x86_64` failure after all packages installed | PASS: `install-rc.sh` exits `1`, `finish()` removes co-installed `virtgpulab4` + added video packages and downgrades libvirt/core/vgpu/vm-kernel (`END STATE PASS`, `r9 restored with rpm -V clean`, `LOCK released`), exact `264`-package baseline restored | container PID 1 |
| `A5` | Missing baseline fallback kernel recovery: remove `virtgpulab3` after install while running `6.18.51`, then run `revert-r9.sh` | PASS: `revert-r9.sh` reinstalls `kernel-latest-1000:7.3.7-1.qubes.virtgpulab3.fc41.x86_64` from `repo-r9` before removing `virtgpulab4`, `END STATE PASS`, exact `264`-package baseline restored, lock released | container PID 1 |
| `A6a` | Fail-closed unsigned canonical `kernel-latest-virtgpulab4` RPM under a valid `repomd.xml.asc` | PASS: refused at `rpmkeys -K` (`digests OK`, missing signature) before any package change (`ABORT before any package change (exit 1)`, `LOCK released`), rpmdb unchanged | container PID 1 |
| `A6b` | Custom `RC5_EXTRAS_FILE=alt-extras-r2.tsv` install + cross-bundle `revert-r9.sh` invoked from a second bundle with no `RC5_EXTRAS_FILE` or `.tsv` | PASS: `alt-extras-r2.tsv` co-installed real kernels (`k=2`) and copied to `$STATE`; cross-bundle `revert-r9.sh` loaded `$STATE/alt-extras-r2.tsv` via `$STATE/candidate.env`, reverted all extras to exact `264`-package baseline, released lock, and removed `$STATE/{candidate.env,alt-extras-r2.tsv}` | container PID 1 |
| `A7` | Modules-only baseline (`kernel-latest-modules` `virtgpulab3` installed, `kernel-latest` absent) | PASS: co-installs `kernel-latest-modules` `virtgpulab4`, refuses `revert-r9.sh` on `uname -r = 7.3.7-1.qubes.virtgpulab4.fc41.x86_64` (`rc=1`), reverts cleanly on `virtgpulab3` (`rc=0`, exact `263`-package baseline restored) | container PID 1 |
| `A8` | Independent rerun of author's `R/scripts/verify-rc5-f1-f4.sh` into fresh review scratch | PASS: `SUMMARY: PASS=14 FAIL=0`, canonical hashes identical pre/post | container PID 1 |
| `Suite B` | Isolated full original `15-dom0-test.sh` matrix (copied into scratch lane with `964a749e` `dom0/*.sh`, zero writes to `R/repo`): `main` + 6 fault groups | PASS: `5,603 PASS, 0 FAIL` (`main` `943/0`, `fm-es-install` `654/0`, `fm-es-rollback` `800/0`, `fm-es-revert` `582/0`, `fm-ir` `1287/0`, `fm-post` `570/0`, `fm-rev` `767/0`), `record-r9-baseline.sh` exact match | container PID 1 |
| `Suite C` | Independent F3 Mesa extraction + `<build-host>:R/scripts/verify-f3-mesa-extract.sh` into fresh `<build-host>` review scratch (`localhost/allgpu-pkgvm-f44:1`) + offline 13-vs-6 Mesa dependency check | PASS (with `R2-F1` doc note): independent `awk \| sed` extraction equals archived `r10-template-rc5.sh` (`139879094ec1b4fd`), `NEG1_UNSIGNED_REFUSED=PASS`, `NEG2_RAW_GPUVIRTIO3_FAIL_CONFIRMED=PASS`, `POS1_EXTRACTED_DRYRUN=PASS`, `POS2_EXTRACTED_RUN_AND_LOCK=PASS`, `POS3_UNDO_AND_RESTORE=PASS pkgs=1905` | container |

### 3. Selected Verbatim Before/After Check Outputs (`Suite A2`)

Pre-fix `abb89637` (`A1`):
```text
revert-r9.sh: exit 1 while holding /root/e2e/LOCK
FAIL: rpm -q kernel-latest: exit 0: kernel-latest-7.3.7-1.qubes.virtgpulab3.fc41.x86_64; kernel-latest-7.3.7-1.qubes.virtgpulab4.fc41.x86_64
SWAP.log: REVERT FAILED (exit 1): the lock stays
```

Fixed `964a749e` co-install, running-kernel refusal, `dnf5` protection, and manual revert (`A2`):
```text
SWAP.log: COINSTALLED kernel-latest kernel-latest-1000:7.3.7-1.qubes.virtgpulab4.fc41.x86_64 (preserved kernel-latest-1000:7.3.7-1.qubes.virtgpulab3.fc41.x86_64)
SWAP.log: COINSTALLED kernel-latest-modules kernel-latest-modules-1000:7.3.7-1.qubes.virtgpulab4.fc41.x86_64 (preserved kernel-latest-modules-1000:7.3.7-1.qubes.virtgpulab3.fc41.x86_64)
PASS install-rc.sh: qubes-virtgpu-dom0-0^20261215.1100-1.r10rc5.virtgpulab1.fc41.x86_64 and qubes-core-dom0-4.3.53-1.virtgpulab3~r10rc4.fc41.noarch
FAIL: refusing to remove running kernel package kernel-latest-1000:7.3.7-1.qubes.virtgpulab4.fc41.x86_64 (uname -r is 7.3.7-1.qubes.virtgpulab4.fc41.x86_64); reboot into the baseline kernel (7.3.7-1.qubes.virtgpulab3.fc41.x86_64) first and re-run revert-r9.sh
Problem: The operation would result in removing of running kernel: kernel-latest-1000:7.3.7-1.qubes.virtgpulab4.fc41.x86_64
END STATE PASS: r9's baseline (266 packages, sha256 c865af46c576266e44b5e73110f210dffe4e8868c71d8706c8c8515f18f0694d), r9's builds of qubes-virtgpu-dom0 qubes-core-dom0 with rpm -V clean, the 9 watched files as in r9
SWAP.log: LOCK released
PASS revert-r9.sh: qubes-virtgpu-dom0-0^20261210.1319-1.virtgpulab1.fc41.x86_64 and qubes-core-dom0-4.3.53-1.virtgpulab2.fc41.noarch
```

Automatic rollbacks (`A4a` mid-upgrade, `A4b` post-install) and custom-extras cross-bundle revert (`A6b`):
```text
SWAP.log: FAILED after a package change (exit 1); r9 restored with rpm -V clean
SWAP.log: LOCK released
extras (/w/b-a6b/alt-extras-r2.tsv): 2 added, 12 upgraded-if-installed, 3 installonly-if-installed
extras (/var/lib/allgpu-pkg/alt-extras-r2.tsv): 2 added, 12 upgraded-if-installed, 3 installonly-if-installed
PASS revert-r9.sh: qubes-virtgpu-dom0-0^20261210.1319-1.virtgpulab1.fc41.x86_64 and qubes-core-dom0-4.3.53-1.virtgpulab2.fc41.noarch
```

---

## Scratch Cleanup & Read-Only Immutability Confirmation

- `<build-host>`: `<build-workspace>` removed (`scratch_exists=0`, `rev_containers=0`, `rev_procs=0`); pre/post artifact manifest matched (`266aa441de5190a7db16d594ed39cc411e5e99b69b84db4e804d809e898e9bfb`); final `SHA256SUMS` confirmed (`allgpu-pkg-r10-rc5-<amd-host>`: `d856f939...`, `allgpu-pkg-r10-rc5-standin`: `ae2a361d...`, `allgpu-vm-r10-rc5`: `2337a848...`).
- `<build-host>`: `<build-workspace>` removed (`scratch_exists=0`, `rev_containers=0`, `rev_procs=0`); pre/post manifest matched (`8d1f751c6e055c8cb738d380d6ed9a1290a83b51019f1e41d536690029ff8803`).
- `<build-host>`: `<build-workspace>` removed (`scratch_exists=0`, `rev_containers=0`, `rev_procs=0`); pre/post manifest matched (`03b53d8a8256bcb5c62ec3d476d2864ef0d855a5fd530ba5bb777994fb68e658`).
- Workstation: `<local-scratch>` removed (`exists=False`).
