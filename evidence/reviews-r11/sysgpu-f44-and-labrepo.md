# Independent Adversarial Cross-Family Review (Round 1)

Reviewer: Google Gemini 4 Carbon (`google/gemini-4-carbon`)
Author under review: Claude Opus 5.5
Run directory: `/srv/qubes-lab/runs/r11/sysgpu-f44-and-labrepo`
Date: 2026-12-21
Mode: Read-only code, binary, SRPM, test, mutant, and privacy audit across all four staged deliverables in risk-ranked order.

---

## Executive Summary

All four staged `r11` deliverables were audited independently from source patches, git trees, unpacked SRPMs and binary RPMs, ELF dynamic/program headers, libxcb disassembly, test harnesses, mutant logs, and privacy scan artifacts on the build host:

1. Deliverable 4 (`qubes-gui-daemon-4.4.0-2.t2zc2.qbs4.3` and `qubes-dmabuf-zc-dom0-tests-0.1-2.t2zc2.qbs4.3`): DRI3 1.0 `PixmapFromBuffer` import in dom0 `qubes-guid` (`+36/-8` across 4 files) and lab unit/e2e/mutant coverage (`+184/-1` across 3 files).
2. Deliverable 2 (`qubes-virtgpu-lab-repo-1.0-17.fc41` ISO and `1.0-18.fc41` live): `qubes-virtgpu-setup-template` installation of Track 2 zero-copy guest packages, strict `--with-wayland` opt-in in `--offline-first` mode, and `repo_gpgcheck=1` enforcement on `[virtgpu-offline-deps]`.
3. Deliverable 1 (`qubes-virtgpu-driver-domain-bins-1.0-1.fc44` and `kernel-latest-qubes-vm-7.3.7-2.qubes.virtgpulab5.fc41` verification): native Fedora 44 binary companion package for `qubes-virtgpu-driver-domain-1.0-2.fc44` in `sys-gpu`, built from byte-identical accepted sources (`0^20261221.0728` and `0^20261218.1800`) with zero `libvirglrenderer` linkage.
4. Deliverable 3 (`qubes-core-admin-client` / `python3-qubesadmin` `4.3.36-1.virtgpulab1.fc41`): clean port of Track 2's accepted 1-line `allow_gpu_buffers` option and unit test onto upstream tag `v4.3.36`.

No `BLOCKER` or `HIGH` defects were found. One non-blocking `MEDIUM` release-tracking finding and four non-blocking `LOW` defensive/packaging observations are recorded below for downstream `r11` release assembly. None require rebuilding or holding back the staged patches or the 21 staged RPMs.

---

## 1. Deliverable 4 Audit (`qubes-gui-daemon` DRI3 1.0 `PixmapFromBuffer` + `track2-lab-tests`)

Reviewed artifacts:
- `patches/qubes-gui-daemon/0001-xside-import-GPU-buffers-on-DRI3-1.0-X-servers.patch` (SHA-256 `b7217f8a...`, verified identical to `git format-patch -1 f437afd` on `a7f883e`, and unpacked `qubes-gui-daemon-4.4.0-2.t2zc2.qbs4.3.src.rpm` tarball verified file-for-file identical to `git archive HEAD`, tree `9c0badbb4f71`).
- `patches/track2-lab-tests/0001-Cover-DRI3-1.0-imports-in-the-qubes-guid-tests.patch` (`6ab5d82`, tree `30177ac854cc`) and `qubes-dmabuf-zc-dom0-tests.spec.diff`, matched against `qubes-dmabuf-zc-dom0-tests-0.1-2.t2zc2.qbs4.3.src.rpm`.
- Full surrounding source context in `gui-daemon/dmabuf.h`, `gui-daemon/dmabuf.c`, `gui-daemon/xside.h`, `gui-daemon/xside.c`, `/gui-common/include/qubes-gui-protocol.h`, `/usr/include/xcb/dri3.h`, and `objdump -d` disassembly of `/usr/lib64/libxcb-dri3.so.0` and `/usr/lib64/libxcb.so.1`.

### 1.1 Security Boundaries, Integer Truncation, and FD Ownership

Every parameter passed to `xcb_dri3_pixmap_from_buffer_checked(c, pixmap, drawable, size, width, height, stride, depth, bpp, pixmap_fd)` was traced from untrusted guest vchan input (`MSG_WINDOW_DMABUF`) and untrusted GPU server export response (`qubes_dmabuf_export`):

1. `layout->offset == 0`:
   DRI3 1.0 `PixmapFromBuffer` has no plane-offset field on the X11 wire. `qubes_dmabuf_fits_dri3_1_0(image)` enforces `image->layout.offset == 0` before entering the DRI3 branch at `g->have_dri3 == 1`. Any non-zero offset bypasses XID allocation and `fcntl(F_DUPFD_CLOEXEC)` altogether and falls through to MIT-SHM, where `xcb_shm_put_image(..., layout->offset)` passes the `uint32_t` byte offset explicitly.
2. `layout->stride <= UINT16_MAX`:
   `qubes_dmabuf_validate()` checks `untrusted_stride % 4 == 0`, `untrusted_stride >= untrusted_msg->width * 4`, and `layout_end(&checked) <= UINT32_MAX`, leaving `layout->stride` as a `uint32_t` that can exceed `65535` (for example `width = 16384` gives `stride >= 65536`, or a padded stride such as `65600`). `qubes_dmabuf_fits_dri3_1_0(image)` enforces `image->layout.stride <= UINT16_MAX` (`65535`), making the `(uint16_t)layout->stride` cast in `xcb_dri3_pixmap_from_buffer_checked` strictly lossless.
3. `image->size <= UINT32_MAX`:
   In `qubes_dmabuf_export()`, `image->size` comes from `lseek(fds[0], 0, SEEK_END)` on the DMA-BUF returned by the per-qube GPU server (treated as untrusted if a guest compromises its server) and is checked for `size >= 0 && (uint64_t)size >= layout_end(layout)`. A compromised GPU server could return a DMA-BUF larger than `4 GiB` (`> UINT32_MAX`) whose truncated 32-bit value would be smaller than `layout_end(layout)`. `qubes_dmabuf_fits_dri3_1_0(image)` enforces `image->size <= UINT32_MAX`, making `(uint32_t)image->size` lossless while preserving `(uint32_t)image->size >= layout_end(layout)`.
4. `width` and `height` bounds:
   `qubes_dmabuf_validate()` rejects `width < 1 || width > MAX_WINDOW_WIDTH` (`16384`) and `height < 1 || height > MAX_WINDOW_HEIGHT` (`6144`). Both bounds fit strictly within `uint16_t` (and signed `int16_t`, `<= 32767`), so passing `layout->width` and `layout->height` to `uint16_t` parameters cannot truncate or wrap.
5. `depth = 24`, `bpp = 32`, and linear modifier invariant:
   - `offer_gpu_buffers()` requires `DefaultDepth(g->display, g->screen) == 24`; otherwise `offer.max_buffers` stays `0` and `handle_window_dmabuf()` rejects every `MSG_WINDOW_DMABUF` with `QUBES_DMABUF_ERR_NOT_OFFERED` before export or import.
   - Only `XRGB8888` and `ARGB8888` (both 32 bpp) are offered and accepted (`g->dmabuf_offer.formats & qubes_dmabuf_format_bit(layout.fourcc)`). Importing at `depth = 24, bpp = 32` matches DRI3 1.2 `PixmapFromBuffers` and MIT-SHM `Z_PIXMAP` depth 24: `vm_window->local_winid` is depth 24 (required by `xcb_copy_area`), and guest alpha bits are ignored so a guest cannot render transparent windows to spoof dom0 UI.
   - `PixmapFromBuffer` carries no modifier, which is sound because `qubes_dmabuf_validate()` already enforces `modifier_hi == 0 && modifier_lo == 0` (`DRM_FORMAT_MOD_LINEAR`) and `num_planes == 1`.
6. File-descriptor ownership and zero-leak verification across all paths:
   - When `g->have_dri3 == 1 && !qubes_dmabuf_fits_dri3_1_0(image)`: neither `xcb_generate_id` nor `fcntl(image->fd, F_DUPFD_CLOEXEC, 3)` is called; execution logs (at `g->log_level > 0`) and enters MIT-SHM directly.
   - When `g->have_dri3 == 2` or `(g->have_dri3 == 1 && qubes_dmabuf_fits_dri3_1_0(image))`: `image->fd` is duplicated once (`fd = fcntl(image->fd, F_DUPFD_CLOEXEC, 3)`, fatal `err(1, ...)` if `< 3`) and passed either as `&fd` (`PixmapFromBuffers`) or `fd` (`PixmapFromBuffer`). Disassembly of `xcb_dri3_pixmap_from_buffer_checked` in `libxcb-dri3.so.0` and `xcb_send_request_with_fds64` in `libxcb.so.1` confirms that `pixmap_fd` is placed into a 1-element stack slot and handed to `xcb_send_request_with_fds`, which calls `close()` on the descriptor both after queueing and on every early failure branch (`c->has_error`, missing extension, oversized request).
   - On X error from `xcb_request_check(g->cb_connection, cookie)`: `error` is logged and freed (`free(error)`), `vm_window->dmabuf_pixmap` remains `XCB_NONE` (no server pixmap exists to free after a failed `PixmapFromBuffer`), `image->fd` remains open in `vm_window->dmabuf.fd`, and execution falls through to MIT-SHM.
   - In MIT-SHM (`xside.c:4462-4483`): `(uint64_t)layout->offset + (uint64_t)layout->stride * layout->height` cannot overflow 64 bits (`UINT32_MAX * 6144 + UINT32_MAX << UINT64_MAX`), and `layout->stride / 4 <= UINT16_MAX` checks MIT-SHM's 16-bit pixel width (`total_width`), allowing byte strides up to `262140` (`65535 * 4`, such as `65600`) to succeed via MIT-SHM even when DRI3 1.0's 16-bit byte stride rejected them. If MIT-SHM is unavailable, out of bounds, or fails with an X error, `free(error)` runs, `vm_window->shmseg` resets to `QUBES_NO_SHM_SEGMENT`, `qubes_dmabuf_release(image)` closes both `image->fd` and `image->sync_fd`, and `QUBES_DMABUF_ERR_IMPORT` is returned without incrementing `g->dmabuf_windows`.
   - Window re-attachment (`handle_window_dmabuf` calling `release_mapped_mfns` first) cleanly tears down whichever path (`dmabuf_pixmap` via `xcb_free_pixmap` or `shmseg` via `xcb_shm_detach`) the previous buffer used before importing the next buffer, so switching a window between DRI3 1.0 and MIT-SHM buffers leaves no stale `dmabuf_pixmap` or `shmseg`.

### 1.2 DRI3 1.2 Preservation, Unit/E2E Tests, and Mutants

- DRI3 1.2 behavior (`g->have_dri3 == 2`): `offer_gpu_buffers()` sets `g->have_dri3 = 2` whenever `version->major_version > 1 || version->minor_version >= 2` (with `static Ghandles ghandles` zero-initializing `have_dri3 = 0`). `import_dmabuf()` enters `if (g->have_dri3 == 2 || ...)` without calling `qubes_dmabuf_fits_dri3_1_0()`, preserving support for non-zero offsets, 32-bit strides, and >4 GiB buffers via `xcb_dri3_pixmap_from_buffers_checked`. Confirmed by `case_dri3_12_request` (`1` `PixmapFromBuffers`, `0` `PixmapFromBuffer`, `path=dri3`, `cpu_copy_bytes=0`, `0` bad pixels).
- Unit tests (`logs/suite/guid-unit.out`): `61/61` pass under `-Wall -Wextra -Werror -fsanitize=address,undefined` with `detect_leaks=1`, covering both sides of all three `qubes_dmabuf_fits_dri3_1_0()` limits (`offset` `0`/`1`, `stride` `65535`/`65536`, `size` `UINT32_MAX`/`UINT32_MAX + 1`).
- E2E tests (`logs/suite/e2e-xvfb-*.out`, `logs/suite/e2e-dri3-*.out`, `logs/suite/prefix-t2zc1.out`): `56/56` on Xvfb (ASan and release) and `71/71` on the DRI3 Xorg server (ASan and release). Under `dri3-version-shim.c` (`T2ZC_DRI3_MINOR=0`), `case_dri3_10_pixels` proves 1 `PixmapFromBuffer` (`path=dri3`, `cpu_copy_bytes=0`, `0` bad pixels), `case_dri3_10_offset` proves 1-row offset falls back to MIT-SHM with 0 DRI3 requests and `0` bad pixels, and `case_dri3_10_stride` (`stride=65600`) proves oversized stride falls back to MIT-SHM with 0 DRI3 requests and `0` bad pixels. The pre-fix `t2zc1` binary fails 4 of the 8 checks as expected.
- Mutants (`logs/suite/mutants-c.txt`, `guid-mutants-rerun.out`, `mutants-x.txt`): `21/21` C mutants killed (control `61/61` PASS, including all 5 new `dri3-*` boundary/drop mutants; an initial `20/21` score in `summary.txt` was caused by the verdict regex requiring `fail=[1-9]` when the `nonblock` mutant exited `rc=1` on timeout before `SUMMARY`, fixed and verified `21/21` on rerun) and `4/4` `xside.c` e2e mutants killed (`level-1-dropped`, `level-1-as-2`, `fits-ignored`, `request-1.2-for-1.0`, control `10/10` PASS).

---

## 2. Deliverable 2 Audit (`qubes-virtgpu-lab-repo` `1.0-17` ISO & `1.0-18` Live)

Reviewed artifacts:
- `patches/qubes-virtgpu-lab-repo/0001-setup-template-install-the-zero-copy-GUI-agent.patch` (`f25eb94`), `0002-tests-check-setup-template-with-stubs-and-with-real-.patch` (`0f7eab5`), `src/labrepo/*` (tree `a7e71ed1f1c8`), unpacked `1.0-17.fc41.noarch.rpm`, `1.0-18.fc41.noarch.rpm`, `1.0-18.fc41.src.rpm`, and `logs/50/*`..`logs/53-*`.

Verification results:
1. `--offline-first` metadata GPG verification on `[virtgpu-offline-deps]`:
   `qubes-virtgpu-setup-template:88` configures `[virtgpu-offline-deps]` with `gpgcheck=1`, `repo_gpgcheck=1`, `skip_if_unavailable=0`, and `gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-fedora-44-primary file:///etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab`, matching `[virtgpu-lab-agent-deps]` in `virtgpu-lab-vm.repo`. Because the template already trusts `RPM-GPG-KEY-virtgpu-lab` for `virtgpu-offline-vm` / `virtgpu-lab-vm` and Fedora's key for base packages, listing both keys extends zero new key trust while blocking unsigned or tampered `repomd.xml` metadata. Real Fedora 44 `dnf` tests (`logs/50/dnf-cases.out`) confirm `offline-wayland-unsigned` and `offline-wayland-tampered` both fail (`rc=1`) on metadata signature check with zero packages altered, whereas `1.0-16` (`old-offline-unsigned`) exited `0` and installed from unsigned metadata.
2. Strict `--with-wayland` opt-in across both offline and online paths:
   Without `--with-wayland`, `OFFLINE_PKGS=$LAB_PKGS` and `OFFLINE_REPOS=virtgpu-offline-vm` (under `--disablerepo="*"`), so neither `qubes-gui-agent-wayland` nor `[virtgpu-offline-deps]` is touched (`offline-tampered` passes `7/7` even when `fedora-fc44-agent-deps` metadata is corrupted). Online mode likewise gates `qubes-gui-agent-wayland` and `--enablerepo=virtgpu-lab-agent-deps` strictly behind `[ "$WITH_WAYLAND" -eq 1 ]`. Confirmed by `24/24` stub tests (`1.0-16` fails all 5 new offline checks) and `8/8` real-`dnf` cases.
3. Track 2 zero-copy guest packages and Track 7's narrowed `priority=10` split:
   `LAB_PKGS` adds `qubes-gui-agent`, `qubes-gui-agent-xfce`, and `zc-nonce-present` to both `install --allowerasing` and `upgrade`. `virtgpu-lab-vm.repo` and `virtgpu-lab.repo` are unchanged, preserving Track 7's narrowed `priority=10` (`includepkgs=mesa-*` in templates; `xen*`, `kernel-latest*`, `libvirt*`, `qubes-core-dom0*` in dom0). In real `dnf` online tests, `qubes-gui-agent-4.4.2-3.fc44.t2zc1` and `zc-nonce-present-1.0-3.fc44.t2zc1` install from unpinned `virtgpu-lab-vm-only` while Mesa installs from `virtgpu-lab-vm`. See Finding `M1` below regarding `4.4.x` vs R4.3 `4.3.x` EVR monitoring.
4. `1.0-17` / `1.0-18` payload parity and upgrade matrix:
   Unpacked `1.0-17.fc41.noarch.rpm` and `1.0-18.fc41.noarch.rpm` differ solely by `/usr/share/qubes-virtgpu-lab/UPDATE-CHANNEL.txt` (absent in ISO `1.0-17`, present in live `1.0-18`), and both carry `src/labrepo/qubes-virtgpu-setup-template` byte-for-byte. Upgrade tests in `host-fc41` (`logs/50/rpm-upgrade.out`, `11/11`) confirm `1.0-15 -> 1.0-17 -> 1.0-18`, `1.0-16 -> 1.0-18`, `rpm -V` clean, and that `1.0-17` does not replace `1.0-18`.

---

## 3. Deliverable 1 Audit (`qubes-virtgpu-driver-domain-bins-1.0-1.fc44` & `kernel-latest-qubes-vm`)

Reviewed artifacts:
- `patches/qubes-virtgpu-driver-domain-bins/0001-Add-qubes-virtgpu-driver-domain-bins-for-sys-gpu.patch` (`22aee48`, tree `3c14b9a99ec0`).
- Unpacked `qubes-virtgpu-driver-domain-bins-1.0-1.fc44.src.rpm`, `qubes-virtgpu-driver-domain-bins-1.0-1.fc44.x86_64.rpm`, `qubes-virtgpu-dom0-0^20261221.0728-1.r11.virtgpulab1.fc41.src.rpm`, `qubes-video-host-0^20261218.1800-1.r11.virtgpulab1.fc41.src.rpm`, and `qubes-virtgpu-driver-domain-1.0-2.fc44.noarch.rpm`.
- Build, `%check`, install, VA-API, and `modules.img` logs (`logs/12-bins-sources.txt`, `logs/13-bins/`, `logs/18/`, `logs/18b-bins-full-test.log`, `logs/18c-bins-va-facts.log`, `logs/19-kernel-img.out`).

Verification results:
1. 19/19 SRPM sources byte-for-byte parity:
   Independent unpacking and SHA-256 + SHA-512 comparison confirmed all 19 non-spec members of `qubes-virtgpu-driver-domain-bins-1.0-1.fc44.src.rpm` match `sources` and are byte-for-byte identical to the 9 members from `qubes-virtgpu-dom0-0^20261221.0728-1.r11` (`qubes-virtgpu-host` `dec68d7ca3db`, `rutabaga_gfx` `e5a645ee4d9e`, `vhost` `4fd621251800`, `vm-memory` `b4b5a636635d`, `vendor`, `r10rc5-carried.tar.gz`/`.sha256`, `dom0-units` `838fe1ff7a85`, `LICENSE.dependencies`) and the 10 members from `qubes-video-host-0^20261218.1800-1.r11` (`LICENSE.dependencies` renamed to `qubes-video-host-LICENSE.dependencies` with identical bytes). `%prep` enforces `sha256sum --strict -c` on `r10rc5-carried.sha256`, `dom0-units/SHA256SUMS`, and `SOURCES.sha256` before building `server/` and `video/` in separate directories, and `%check` runs 51 server cargo tests, 84 dispatcher unit checks, `--help` smoke checks on all 3 video binaries, and strict SHA-256 checks that `qubes-vhost-frontend`, `qubes-virtgpu-launch`, and `qubes-virtgpu-xenstore` landed in `%{buildroot}` unchanged.
2. Zero `libvirglrenderer` linkage and ELF hardening:
   `readelf -d` across all 5 installed ELF binaries in `qubes-virtgpu-driver-domain-bins-1.0-1.fc44.x86_64.rpm` shows zero `libvirglrenderer` `NEEDED` entries (and zero `virgl` RPM `Requires:`): `/usr/bin/qubes-virtgpu-host` and `/usr/bin/qubes-vhost-frontend` link only `libgcc_s.so.1`, `libc.so.6`, and `ld-linux-x86-64.so.2`; `/usr/bin/qubes-video-host` links only `libc.so.6`; `qubes-video-host-{amd,intel}` link `libva.so.2`, `libva-drm.so.2`, `libseccomp.so.2`, `libgcc_s.so.1`, `libm.so.6`, `libc.so.6`, and `ld-linux-x86-64.so.2`. All 5 ELFs carry `PIE` (`DYN`), non-executable `GNU_STACK` (`RW`), `GNU_RELRO`, and `BIND_NOW`.
3. Zero file conflicts, clean virtual dependencies, and unit compatibility with `qubes-virtgpu-driver-domain-1.0-2.fc44.noarch.rpm`:
   - `comm -12` over `rpm -qlp` of both packages confirms `0` shared paths (13 and 29 paths).
   - Metadata provides `Conflicts: qubes-virtgpu-dom0`, `Requires: python3 >= 3.12`, `Recommends: qubes-video-va-intel(x86-64)` and `qubes-video-va-radeonsi(x86-64)` (both fc41 VA packages install and pass `ldd -r` on Fedora 44, radeonsi via Fedora 44's `llvm19-libs-19.1.7-18.fc44`), versioned `Provides:` for all 4 virtual names required by `qubes-virtgpu-driver-domain-1.0-2` (`qubes-vhost-frontend = 0^20261221.0728`, `qubes-virtgpu-host = 0^20261221.0728`, `qubes-virtgpu-launch = 0^20261221.0728`, `qubes-video-host = 0^20261218.1800`), and 118 `bundled(crate(...))` entries.
   - Inspection of `qubes-virtgpu-host@.service` and `qubes-video-host@.service` inside `qubes-virtgpu-driver-domain-1.0-2.fc44.noarch.rpm` confirms exact path and CLI flag compatibility (note that in `sys-gpu`, `qubes-virtgpu-host@.service` does not pass `--dmabuf-export-socket` because `qubes-guid` runs in dom0, and `qubes-virtgpu-host` `dec68d7ca3db` accepts those arguments cleanly). Clean Fedora 44 + Qubes R4.3 VM install test passes `44/44` checks (`logs/18b-bins-full-test.log`) alongside `4/4` negative controls (`logs/18/control.out`) and the r10-rc5 `libvirglrenderer` positive control. (Note: `logs/18-bins-install-test.log` retains an earlier combined run where `full` hit `timeout` `rc=137` during dnf download/install under the shorter 1800s budget for all three modes, cleanly superseded by `18b-bins-full-test.sh` at `44/44`.)
4. `kernel-latest-qubes-vm-7.3.7-2.qubes.virtgpulab5.fc41` verification (`10/10`):
   Running the package's `%post` (`qubes-prepare-vm-kernel --modules-only --include-devel`) with `qubes-kernel-vm-support-4.3.20-1.fc41` produces an ext3 `modules.img` (5105 modules) containing `xen-privcmd.ko`, `xen-gntdev.ko`, `amdgpu.ko`, `i915.ko`, and `nouveau.ko` at `vermagic` `7.3.7-2.qubes.virtgpulab5.fc41.x86_64`, plus the `--include-devel` build directory (`logs/19-kernel-img.out`).

---

## 4. Deliverable 3 Audit (`qubes-core-admin-client` / `python3-qubesadmin` `4.3.36-1.virtgpulab1.fc41`)

Reviewed artifacts:
- `patches/qubes-core-admin-client/0001-qvm-start-daemon-pass-gui-allow-gpu-buffers-to-qubes.patch` (`8dceb6a`), `0002-tests-cover-gui-allow-gpu-buffers-in-qvm-start-daemo.patch` (`0800841`), `work/cac-build/logs/spec.diff`, unpacked `4.3.36-1.virtgpulab1.fc41` RPMs/SRPM, and `logs/30-d3-build.log`.

Verification results:
- `Patch1` is byte-for-byte identical in code (`("allow_gpu_buffers", "bool", (lambda x: isinstance(x, bool))),` in `GUI_DAEMON_OPTIONS`) to Track 2's accepted `qubes-core-admin-client-0001` patch, applied cleanly to upstream tag `v4.3.36` (`57a4b6c6baff`).
- `Patch2` ports Track 2's `test_014_common_args_gpu_buffers` with identical assertions (`gui-allow-gpu-buffers` set to `1` on `test-vm` emits `allow_gpu_buffers = true;` in `qubes-guid` config without querying `gui-vm` for `gui-default-allow-gpu-buffers`), formatted in `v4.3.36`'s single-quoted test style.
- Pre-fix / post-fix determinism: without `Patch1`, `test_014_common_args_gpu_buffers` fails with `KeyError: ('gui-vm', 'admin.vm.feature.Get', 'gui-default-allow-gpu-buffers', None)`. With both patches, full-suite pytest advances `720 -> 721` passed (with the same 23 container-environment failures and 69 skips as pristine `v4.3.36`), and `tests/tools/qvm_start_daemon.py` passes `26/26` (2 skipped, 0 failed).
- Stock upgrade and rollback (`10/10` in `logs/30-d3-build.log`): upgrades signed Qubes R4.3 `4.3.36-1.fc41` cleanly, `rpm -V` is clean, `qvm-start-daemon --help` runs, and `dnf downgrade` restores stock `4.3.36-1.fc41`.

---

## 5. Digest, Commit Hygiene, and Privacy Verification

- All 21 RPMs in `rpms/SHA256SUMS` and all 8 patch exports in `patches/SHA256SUMS` passed `sha256sum -c` verification.
- All commits across the 5 repositories use author `faycalbaklouti <133955468+faycalbaklouti@users.noreply.github.com>` with zero `Co-authored-by` trailers and zero legacy tool-identity strings.
- `logs/70-privacy.log` (`sh/70-privacy.sh` + `sh/72-privacy-verdict.py` with 6/6 active controls and 34 workstation SSH alias hashes) verified `0` host names, `0` cloud IDs/ARNs/keys/tokens, and `324/324` pattern matches accounted for by byte-verified upstream `v4.3.36` test fixtures, unchanged reviewed SRPM members, or version strings (`VERDICT allowed=324 real=0`).

---

## 6. Severity-Ranked Findings

- `BLOCKER`: None (0).
- `HIGH`: None (0).

### `MEDIUM` (1 — Non-Blocking for Staged Artifacts; Track for `r11` Release Assembly)

- `M1` (Unpinned `4.4.x` lab GUI packages outrank future R4.3 `4.3.x` point updates without `check-upstream` coverage, and repo comments call them "lab-only"):
  Keeping `qubes-gui-daemon` (`4.4.0-2.t2zc2`) and `qubes-gui-agent` (`4.4.2-3.fc44.t2zc1`) out of `virtgpu-lab` / `virtgpu-lab-vm` `priority=10` `includepkgs` preserves Track 7's narrowed pin. However, because Track 2 based both packages on Qubes `main` (`4.4.x`) while Qubes R4.3 ships `4.3.x` (`4.3.21`), their `4.4.x` EVR outranks future R4.3 `4.3.22+` security updates in the unpinned `virtgpu-lab-only` and `virtgpu-lab-vm-only` sections by version comparison alone. Today nothing is shadowed (`logs/52-gui-421-check.log` confirms `cd07ead` already contains all fixes from `v4.3.20` and `v4.3.21`), and `HANDOFF.md` Open Item 4 explicitly flags this. Before or alongside the public `r11` user release:
  1. extend `qubes-virtgpu-manager`'s `check-upstream` to alert when R4.3's official `qubes-gui-daemon` / `qubes-gui-dom0` / `qubes-audio-*` moves past the `4.3.21` baseline that `4.4.0` incorporates; and
  2. update the header comments in `virtgpu-lab.repo`, `virtgpu-lab-vm.repo`, and `README.txt` that still describe `virtgpu-lab-only` and `virtgpu-lab-vm-only` as *"packages that only the lab ships"*.

### `LOW` (4 — Non-Blocking Defensive / Packaging Observations)

- `L1` (`gui-daemon/xside.c:4738` `minor_version >= 2` check omits `major_version == 1`):
  In `offer_gpu_buffers()`, `else if (version->major_version > 1 || version->minor_version >= 2)` (inherited from `t2zc1`) would classify a hypothetical `0.2` reply as `have_dri3 = 2`. Because `g->cb_connection` is dom0's trusted local X server and the X11 DRI3 extension started at `1.0`, `major_version == 0` never occurs in practice; tightening to `version->major_version > 1 || (version->major_version == 1 && version->minor_version >= 2)` in a future touch makes the version check self-contained.
- `L2` (`guid-e2e/e2e.py` has no dedicated shimmed `dri3_minor=0` X-error fallback test case):
  `e2e.py` tests DRI3 1.0 happy-path `PixmapFromBuffer` (`case_dri3_10_pixels`) and pre-request MIT-SHM fallbacks (`offset != 0` and `stride > 65535`), while X-error fallback after a rejected DRI3 request is exercised under DRI3 1.2 (`udmabuf` on the DRI3 X server). Because `have_dri3 == 2` and `have_dri3 == 1` converge on the exact same `error = xcb_request_check(g->cb_connection, cookie)` error handler at `xside.c:4445-4454`, code coverage of the fallback branch is shared; adding a `udmabuf` case under `dri3_minor=0` would exercise `PixmapFromBuffer` -> X error -> MIT-SHM end-to-end as well.
- `L3` (Fedora 44 `rpm 6.0.2` `rpmkeys --import` exits `1` if `dnf` imported the lab key before `qubes-virtgpu-setup-template` ever ran):
  As documented in `HANDOFF.md` Open Item 1 (`sh/key-reimport-in.sh`), templates initialized via `qubes-virtgpu-setup-template` (`rpmkeys --import` first) re-import cleanly on repeat runs, whereas a template where `dnf` imported the lab key prior to any `rpmkeys --import` causes `rpmkeys --import` on the 2-key `RPM-GPG-KEY-virtgpu-lab` bundle to return `rc=1` at line 59. Checking `rpmkeys --list` fingerprints when `rpmkeys --import` returns non-zero can close that manual-preimport corner case in a follow-up revision.
- `L4` (`qubes-virtgpu-driver-domain-bins.spec:233` overwrites `RUSTFLAGS` for `qubes-video-host`):
  Line 229 builds `qubes-virtgpu-host` with `RUSTFLAGS="%{build_rustflags}"`, while line 233 copies Track 5's `export RUSTFLAGS="--remap-path-prefix=..."` for `qubes-video-host`, replacing `%{build_rustflags}`. `readelf` confirms Fedora 44 `rustc` defaults still enforce PIE, full RELRO (`BIND_NOW`), and non-executable `GNU_STACK` on `qubes-video-host-{amd,intel}`, so binary hardening is unaffected; appending `--remap-path-prefix=...` to `%{build_rustflags}` in future builds will preserve Fedora's debuginfo and frame-pointer flags on the video workers.

VERDICT: ACCEPT
