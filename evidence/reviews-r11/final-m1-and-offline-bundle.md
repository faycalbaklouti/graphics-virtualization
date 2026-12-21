# Cross-Family Code Review (Round 1): `qubes-virtgpu-manager-1.1-4` and `qubes-virtgpu-lab-offline-vm-repo-1.0-4`

Reviewer: Google Gemini 4 Carbon (`gemini/gemini-4-carbon`), independent cross-family review of Claude-authored code, tests, specs, and handoff.
Run directory: `/srv/qubes-lab/runs/r11/final-m1-and-offline-bundle` (inspected strictly read-only across all RPMs, patches, and sources).
Date: 2026-12-21

## 1. Artifact Checksums (`rpms/SHA256SUMS` and `patches/SHA256SUMS`)

All 4 RPM/SRPM files and all 6 patch files verified cleanly via `sha256sum -c`:

| Artifact | SHA-256 | Status |
|---|---|---|
| `rpms/manager/qubes-virtgpu-manager-1.1-4.fc41.noarch.rpm` | `afde47c80dc06858bcde56a47e952e82e20674ecb1ad5ea62cc1bfcbf4c7b3a8` | PASS |
| `rpms/manager/qubes-virtgpu-manager-1.1-4.fc41.src.rpm` | `2396fbf838261f65da550c41f009a74267f35432686893ba42cc8cb4f3bfb8af` | PASS |
| `rpms/offline-vm-repo/qubes-virtgpu-lab-offline-vm-repo-1.0-4.fc41.noarch.rpm` | `9501aa05da155f3ab91580e87f209c6c4355520538d69ccec135db93c84b5a66` | PASS |
| `rpms/offline-vm-repo/qubes-virtgpu-lab-offline-vm-repo-1.0-4.fc41.src.rpm` | `9eadc22d88305bcc9b5fa52baec2a1c7c91be10f0debd2fdf9c82535dfdc9a94` | PASS |
| `patches/qubes-virtgpu-manager/0001-check-upstream-list-every-build-compare-the-full-EVR.patch` | `6b2a7258c122ef0cd8ad28566f42458ebfe5bb6ef402b63383b4148b824b0a87` | PASS |
| `patches/qubes-virtgpu-manager/0002-manager-add-the-security-banner-style-once-per-scree.patch` | `3a6eaa96656b6c1e26e946a93c2b7d3cb0ce836efa1fb0f61c6967c35d43887f` | PASS |
| `patches/qubes-virtgpu-manager/0003-tests-cover-duplicate-lists-and-release-only-updates.patch` | `667cc08c15c69544643ec38eceff836ec3ffacee54fd69e4f6677e1507a75d86` | PASS |
| `patches/qubes-virtgpu-manager/0004-tests-cover-the-banner-style-once-per-screen.patch` | `00e6f7859af0aa34452c4b4b89fadaad1afb9d8c48b1d9d11ea6ed4a054942ba` | PASS |
| `patches/qubes-virtgpu-manager/0005-Release-qubes-virtgpu-manager-1.1-4.patch` | `3dcd100cc0c0aa6891ef6389ca078a321434d392ca22985d254f3f7216fc5bd6` | PASS |
| `patches/qubes-virtgpu-lab-offline-vm-repo/0001-spec-1.0-4-r11-bundle.patch` | `48558a8c84d995b449efc377cd4063f385b41ab02ed13a08a6a8fc1f864fd829` | PASS |

Replaying `patches/qubes-virtgpu-manager/0001..0005` via `git am` onto `1.1-3` (`bfbaa2764b34ccd9661b1268efa581e960564c14`) reproduces the exact `work/manager` final tree `240884e3e91afaf87cf7a1cd3471e68d87e386ab` (`HEAD` `ec0e15a14d89b4b2b17deac7cda18eb8058c69b5`). All five commits carry author `faycalbaklouti <133955468+faycalbaklouti@users.noreply.github.com>` with zero co-author or tool trailers, and the extracted `.noarch.rpm` and `.src.rpm` payloads match the git tree byte-for-byte.

## 2. Deliverable 1: `qubes-virtgpu-manager-1.1-4.fc41`

### Code Audit (`0001..0005`)
- M1 (`qubes_virtgpu_manager/upstream.py:65-72, 229-238, 277`; `tests/test_upstream.py:42-48, 268-276`):
  - `LIST_COMMAND` adds `--showduplicates` alongside `--action=list --available --disablerepo=virtgpu-lab* --enablerepo=qubes-dom0-security-testing`.
  - Without `--showduplicates`, DNF 4 (`dnf-3` in Debian/Whonix UpdateVMs) filters `--available` to versions strictly newer than installed packages and exits 1 (`Error: No matching Packages to list`) when `qubes-gui-daemon-4.4.0-2.t2zc2` is installed. With `--showduplicates`, both `dnf-3` and `dnf5` exit 0 and emit every available build per enabled repository.
  - `newest_per_package()` reduces parsed updates to a single `Update` per package name using `evr_compare(update.evr, best.evr) > 0`, keeping first-appearance order and retaining strictly the highest EVR across `qubes-dom0-current`, `qubes-dom0-security-testing`, and any other enabled official repo, yielding zero duplicate `HeldBack` entries.
  - Independent UpdateVM script check: this review also audited upstream `qubes-dom0-update` and `qubes-download-dom0-updates.sh` and replayed the exact translated UpdateVM command (`$UPDATE_CMD list --noplugins -y [--best --allowerasing --color=never --downloadonly] --setopt=... --exclude=qubes-template-* --available --showduplicates --disablerepo=virtgpu-lab* --enablerepo=qubes-dom0-security-testing qubes-gui-daemon`) with `[virtgpu-lab]` and `[virtgpu-lab-only]` defined and `qubes-gui-daemon-4.4.0-2.t2zc2.qbs4.3` installed against real `dnf-3` and `dnf5`. Both exited 0 and parsed to a single held-back entry `('4.3.23-1.fc41', 'qubes-dom0-security-testing')`.
- L3 (`qubes_virtgpu_manager/upstream.py:52, 359`; `tests/test_upstream.py:151-157`):
  - `OVERRIDES` is set to `{"qubes-gui-daemon": "0:4.3.21-1"}` and compared via `evr_compare(DIST_TAG.sub("", update.evr), OVERRIDES[update.name]) > 0`.
  - `DIST_TAG.sub("", "4.3.21-2.fc41")` produces `"4.3.21-2"` (`(0, "4.3.21", "2") > (0, "4.3.21", "1")` -> `True`, held back), while `"4.3.21-1.fc41"` produces `"4.3.21-1"` (`== (0, "4.3.21", "1")` -> `False`, not held back). Epoch, version, and release comparisons all go through `split_evr` + `rpmvercmp`.
- L4 (`bin/qubes-virtgpu-manager:53-62, 81`; `tests/test_frontends.py:121-130`):
  - `add_security_banner_style(screen)` guards `Gtk.StyleContext.add_provider_for_screen(screen, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)` with module-level `_STYLED_SCREENS`.
  - Independently exercised under real GTK 3 + PyGObject (`Xvfb` in `localhost/r11-gtk-test:f41`): `Gdk.Screen.get_default()` returns a hashable singleton `X11Screen` with stable `__hash__` and `__eq__`, keeping `len(_STYLED_SCREENS) == 1` across repeated calls.

### Evidence & Test Verification
- Unit tests: `127/127` pass under `-W error` on final tree (`logs/suite-final.log` and RPM `%check` in `logs/rpmbuild-a.log:235`); per-commit progression `124, 124, 126, 127, 127` (`logs/suite-c-*.log`); new tests fail `3/127` on `1.1-3` (`logs/suite-old-code-new-tests.log`).
- Mutants: `169/169` killed (`survived=0 missed=0 invalid=0`, `rc=0` in `logs/mm-mutants-final.log`), including all 8 new mutants (`U25`-`U29`, `G11`-`G13`) and relocated `U17`/`G10`.
- Real `dnf-3` / `dnf5`: `logs/dnf-real.log` and `logs/dnf-real-raw.log` confirm `1.1-3` fails under `dnf-3` 4.24.0 (`ok=False`, rc=1) while `1.1-4` succeeds (`ok=True`, single held-back `4.3.23-1.fc41`) under both `dnf-3` 4.24.0 and `dnf5` 5.2.17.
- RPM & install/upgrade checks: `13/13` RPM structure and two-build digest reproducibility checks pass (`logs/verify-a/results.txt`); `40/40` fresh install, erase, and upgrade (`1.0-4`, `1.0-5`, `1.1-2`, `1.1-3`) checks pass and `4/4` spec mutants (`K1`..`K4`) are killed (`logs/install-a.out`).

## 3. Deliverable 2: `qubes-virtgpu-lab-offline-vm-repo-1.0-4.fc41`

- Byte-for-byte payload match: independently extracted `qubes-virtgpu-lab-offline-vm-repo-1.0-4.fc41.noarch.rpm` and compared `usr/share/qubes-virtgpu-lab/offline-vm-repo/{vm-fc44,fedora-fc44-agent-deps}` against `/srv/qubes-lab/runs/r11/repo-rc2/r4.3/{vm-fc44,fedora-fc44-agent-deps}` using `diff -r --no-dereference` and sorted per-file SHA-256 tree hashing (`dd579692b030aa0ececb121d801892ae1f775971dca03ce3455613a9682278d4` on both). Zero differences across all 25 `vm-fc44` RPMs, all 7 `fedora-fc44-agent-deps` RPMs, and all `repodata/` files including both `repomd.xml.asc` signatures.
- Zero `ci-llvmpipe` and zero unsigned metadata: 0 `llvmpipe` filenames or RPM package headers; exactly two `repodata/` directories exist, both carrying valid detached signatures (`VALIDSIG DCC9B9590A63C23AA334D...30E4355C`), a tampered `repomd.xml` control fails verification, all 32 RPMs pass `rpmkeys -K` (rpm 6.0.2), and `primary.xml.gz` matches the exact bundled RPM sets (`11/11` in `logs/offline-bundle-checks.log`).
- Offline Fedora 44 `dnf` 5.4.10 tests (`work/offline/tst/dnf-test.sh` + `qubes-virtgpu-setup-template`):
  - Default `--offline-first`: `6/6` PASS (`qubes-gui-agent` `4.4.2-3.fc44.t2zc1` replaces `4.3.21-1.fc44`, `zc-nonce-present` `1.0-3.fc44.t2zc1`, lab Mesa `26.2.8-1.fc44.gpuvirtio4`, `qubes-virtgpu-test-tools`, and `qubes-virtgpu-video-guest` installed; `qubes-gui-agent-wayland` absent; `/root/virtgpu-offline.*` removed).
  - `--offline-first --with-wayland` (`repo_gpgcheck=1` on `virtgpu-offline-deps`): `7/7` PASS (`qubes-gui-agent-wayland` `0.0.1-8.allgpu.fc44` from `virtgpu-offline-vm` and `wlroots` from `virtgpu-offline-deps`).
  - Negative controls (`offline-wayland-unsigned` and `offline-wayland-tampered`): `5/5` PASS each (rejected on metadata GPG signature verification with exit status 1 and zero package changes).
- First-boot unit, upgrade, and erase (`logs/offline-firstboot.log`): `10/10` PASS (`1.0-3` -> `1.0-4` upgrade, `rpm -V` clean, preset `enable qubes-virtgpu-firstboot-examples.service`, `bash -n`, `systemd-analyze verify` `rc=0 lines=0`, two negative controls fail as expected, clean erase).
- Privacy scan (`logs/privacy.out`, `scripts/privacy-scan.py`, `scripts/pv-verdict.py`): clean control `rc=0`, seeded control `rc=1` (3/3 findings caught), main scan across 116 files + 4 RPMs + 71 RPM payload files reports 0 real findings (`PRIVACY status=0`; 4 benign regex hits in compressed `repo-rc2`-identical Mesa payloads and four-field `dnf5` version lines verified and documented).

## 4. Findings (Severity-Ranked)

Zero CRITICAL, HIGH, or MEDIUM findings.

1. `[LOW]` `qubes_virtgpu_manager/upstream.py:273-277`: `run_check()` deduplicates `LIST_COMMAND` results with `newest_per_package()` before appending them to `CHECK_COMMAND`'s `updates` list, rather than deduplicating the combined `updates` list (or filtering `OVERRIDES` out of `CHECK_COMMAND`). In Qubes R4.3 this cannot trigger because installed `qubes-gui-daemon` `0:4.4.0-2.t2zc2` outranks all `0:4.3.*` official builds so `CHECK_COMMAND` never lists `qubes-gui-daemon`. If an official R4.3 `qubes-gui-daemon` build ever overtook the lab build (for example via an epoch bump), both commands would emit `qubes-gui-daemon` and yield two `HeldBack` entries. Wrapping the combined list in `newest_per_package()` in a future touch makes the single-entry invariant unconditional.
2. `[LOW]` `work/manager/README.md:3, 40-42, 46` (`patches/qubes-virtgpu-manager/0005-Release-qubes-virtgpu-manager-1.1-4.patch`): Patch 5 updated the mutant row (`169 of 169` for `1.1-4`) and live walkthrough row (`1.1-4`), while leaving line 3 (`qubes-virtgpu-manager-1.1-3.fc41.noarch`) and the unit/`%check` test count rows (`124/124`, `123/124`, `54/124`) at `1.1-3` counts instead of `127`. `README.md` is not packaged in `qubes-virtgpu-manager-1.1-4.fc41.noarch.rpm`, so the binary RPM is unaffected.
3. `[INFO]` Live UpdateVM and Initial Setup execution scope: as accurately disclosed in `HANDOFF.md`, `check-upstream` has not yet been executed through a live UpdateVM on Xen/Qubes and `qubes-virtgpu-firstboot-examples.service` has not run through live Qubes Initial Setup; both remain covered by bare-metal r11 integration testing.

VERDICT: ACCEPT
