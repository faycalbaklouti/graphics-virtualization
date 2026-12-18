# Testing ISO, GPU settings app and signed update repository (`r10.2`, 2026-12-18)

These records back the testing ISO of 18 December 2026. They cover the ISO build and its checks, the signed update repository, a clean install in a virtual machine and GPU tests on bare-metal AMD. The user guide is [`docs/testing-iso-and-rpm-repo.md`](../../docs/testing-iso-and-rpm-repo.md), and the release text is [`RELEASE-NOTES.md`](RELEASE-NOTES.md).

Scope: the build, package and repository checks ran in containers on the build host. The clean install ran in a nested UEFI KVM virtual machine with no GPU. The GPU tests ran on bare-metal Qubes OS R4.3.2 with the integrated AMD Radeon GPU of a Ryzen 7 9700X (`1002:13c0`), before the fixes from the first review. KSM was off on that machine for the benchmark and timing numbers.

## Artifacts and pins

| Artifact | SHA-256 or commit | Notes |
|---|---|---|
| Stock `Qubes-R4.3.2-x86_64.iso` | `13bc750b4635939acf68e37994c57e200e2a0035e6ad43fc917d239fdc726776` | good signature from the Qubes OS Release 4.3 Signing Key ([`iso-provenance.txt`](../../components/r43-dom0-packages/evidence/iso-provenance.txt)) |
| `Qubes-R4.3.2-virtgpu-r10.2-testing-x86_64.iso` | `b7aa4dc1863eab3b493378b5384e80dc0a663f9206978ec4f2ea1082d741caa4` | 8,962,754,560 bytes, BIOS and UEFI, published as six parts |
| Its `.iso.sha256` file | `0a5b4d45f6be6ea6f9f952fa2fd7748372102548e0f1b184c33f1216da37d496` | listed in [`SHA256SUMS.parts`](SHA256SUMS.parts) with the parts and the key files |
| `RPM-GPG-KEY-virtgpu-lab` | `cda36e425a9db9762ef5fe683741cdec5f900ffef950db561d7466c253079121` | keys `F4520614` (r9 and `r10-rc5` packages) and `30E4355C` (repository metadata and r10.2 packages) |
| GitHub repository [`qubes-virtgpu-rpm`](https://github.com/faycalbaklouti/qubes-virtgpu-rpm) | `ce3358664356c04d33e596d98a4debab0cc44dbe` | 63 packages: 39 dom0, 17 Fedora 44 template, 7 stock Fedora 44 |
| Radicle `rad:z2oKbtLCdwgWpZMHynqjsjGujsjj9` | `7c61cb47c39772a1d58d4b2ddf5ab4f6e7b3305a` | same 89-entry `SHA256SUMS`, plain git objects without LFS |
| qubes-core-admin base | `v4.3.53`, `16d5a7333423497c0dcfd4ced50a69e958b0743b` | plus the six `r10-rc5` files and [`core-dom0-dispvm-optin.patch`](core-dom0-dispvm-optin.patch), SHA-256 `b456fdfa4c9e7711e6e56b1ad450e2492b5dd31879f59365177373f6d9bef0ff` |

| Package | SHA-256 |
|---|---|
| `qubes-core-dom0-4.3.53-1.virtgpulab5.fc41.noarch.rpm` | `9f67eac7372d0d0c45cbc625d32e05fb5a990f9da4e75128b62e1480fc1af4b9` |
| `qubes-virtgpu-manager-1.0-5.fc41.noarch.rpm` | `49c2c64d0a187203d4cb819990197ff8b5f4b5362cec6b9ac2d5fab34862e3fb` |
| `qubes-virtgpu-lab-repo-1.0-13.fc41.noarch.rpm` (on the ISO) | `6b485b84336e566f8baee82d2074a0bfd397a078015ab998c7080a0a81e7002f` |
| `qubes-virtgpu-lab-repo-1.0-14.fc41.noarch.rpm` (in the repository) | `b97f6be2c031703eb3b5acc9adbb54b9cf7d732bb3cebcd14bafa3d56fb90ed6` |
| `qubes-virtgpu-lab-offline-vm-repo-1.0-3.fc41.noarch.rpm` | `9bfcc8f09d2ee76fc0111c0dbbad7ff0c39603233cb1fec0908deb7b289a57b1` |
| `qubes-virtgpu-test-tools-10.2-3.fc44.x86_64.rpm` | `baa109b3a8b7f49858497c1808c4af3ba93f16718fdc46036d02bc9797893366` |

## Results

| Check | Result | Evidence |
|---|---|---|
| Install closure of the ISO | dnf5 resolved 1,326 packages from the ISO alone, with the r10.2 dom0 packages (`REPACK_DNF5_GATE_R10_2=PASS`) | [`repack-dnf5-gate-r10.2.txt`](repack-dnf5-gate-r10.2.txt) |
| Boot menus | UEFI from a raw USB disk image and legacy BIOS show the same menu and default entry, and the EFI image matches the GPT ESP (`BIOS_AND_UEFI_DEFAULT_AND_MENU_PARITY=PASS`, `EFIBOOT_AND_GPT_ESP_MATCH_ISO=PASS`) | [`PRIVACY-SCAN.txt`](PRIVACY-SCAN.txt), [`uefi-usb-grub-r10.2.png`](screens/uefi-usb-grub-r10.2.png), [`bios-grub-r10.2.png`](screens/bios-grub-r10.2.png) |
| Media checksum and parts | `checkisomd5`: "The media check is complete, the result is: PASS." All six parts, the `.iso.sha256` file and both key files check OK | build log on the build host (not copied here), [`SHA256SUMS.parts`](SHA256SUMS.parts) |
| Privacy and safety scan | 1,712 ISO entries, 0 bad paths, no kickstart besides the stock OEM one; the 10 custom RPMs have valid digests and signatures and 0 hits (`PRIVACY_SCAN_VERDICT=PASS (0 findings)`) | [`PRIVACY-SCAN.txt`](PRIVACY-SCAN.txt) |
| `qubes-core-dom0` disposable opt-in | 99 tests (OK, skipped=1), all 13 `TC_90` disposable tests run with 0 failures; same file list as `r10-rc5` (631 of 631) | [`core-dom0-dispvm-tests.txt`](core-dom0-dispvm-tests.txt), [`core-dom0-dispvm-optin.patch`](core-dom0-dispvm-optin.patch) |
| Settings app 1.0-5 | 15 of 15 backend unit tests under `-W error` on Fedora 41 (Python 3.13.9), `py_compile` 3 of 3 | [`packaging-build-and-behaviour-tests-r10.2-final.txt`](packaging-build-and-behaviour-tests-r10.2-final.txt) |
| GPU Acceleration Check (test tools 10.2-3) | 7 of 7 cases; the 10.2-2 script exited 0 when Vulkan or video failed, 10.2-3 exits 1 | same file |
| Template setup (lab-repo 1.0-13 and 1.0-14) | 11 of 11 with a `qvm-run` stub that feeds stdin the way `qubes.VMShell` does; the shipped 1.0-11 script fails 7 of 11 there with "gzip: stdin: not in gzip format", the error a real dom0 showed | same file |
| Signed offline metadata | signed metadata accepted, tampered metadata rejected ("Bad PGP signature"), unsigned metadata rejected ("GPG signature is not available") | same file |
| First-boot service | 6 of 6 cases: it waits for Initial Setup, `sys-firewall` and `fedora-44-xfce`, and leaves no stamp when setup fails; `systemd-analyze verify` rc 0 | same file |
| Repository tree | 39 dom0, 17 template and 7 Fedora packages with 89 `SHA256SUMS` entries; `rpmkeys -K` OK for all; signed `repomd.xml` for both enabled channels (key `30E4355C`) | same file |
| Live repository | a git clone from `iris.radicle.network`, without GitHub, matched 89 of 89 `SHA256SUMS` entries; with a dead first URL, dnf fell back to Radicle and fetched 4 signed RPMs with `gpgcheck=1` and `repo_gpgcheck=1`; the 73 MB offline bundle came from GitHub with a valid signature (`LIVE_VERIFY_R102_R13=OK`) | [`live-https-and-radicle-clone-r10.2.txt`](live-https-and-radicle-clone-r10.2.txt) |
| Clean install and first boot (nested UEFI KVM, no GPU) | both first-boot services are enabled by preset, the key import had already run (its stamp exists) and both lab keys are in the RPM database; first boot created `fedora-44-gpu`, `gpu-test` and `default-dvm-gpu`, with menus under the desktop user's home; the template has the Mesa `gpuvirtio4` Vulkan drivers, test tools 10.2-3, guest video 1.0-1, lab-vm-repo 1.0-3 and the Wayland agent; no other qube got a GPU (`ZERO_SENSITIVE_OPTIN_PASS=OK`, `R102_V6_CLEAN_INSTALL_FIRSTBOOT_ALL_PASS=YES`) | [`clean-install-firstboot-and-updates.txt`](clean-install-firstboot-and-updates.txt), [`r102-is-hub.png`](screens/r102-is-hub.png) |
| Live updates in the clean install | `qubes-dom0-update` through `sys-firewall` upgraded lab-repo 1.0-13 to 1.0-14 from GitHub, then reinstalled 1.0-14 from Radicle; the verify check after each returned 0 (`RPM_VERIFY_GITHUB_OK=0`, `RPM_VERIFY_RADICLE_OK=0`, `RADICLE_LIVE_REINSTALL_R10_2_PASS=OK`) | same file |
| Bare-metal AMD: example setup | `setup-examples` built the three qubes from the offline bundle and turned video on; `qubes-virtgpu-ctl status` found the Radeon (`1002:13c0`, `amdgpu`) with 3D and video available | [`part1.log`](baremetal-amd/logs/part1.log) |
| Bare-metal AMD: `gpu-test` | OpenGL on `radeonsi` (`RGBA8: ff0000ff 00ff00ff`), Vulkan on RADV (nonce shown 10.7 ms after the GPU finished), AV1 and VP9 with 3 of 3 pictures bit-exact each; the video service runs as uid 65514 with no capabilities, `NoNewPrivs: 1` and `Seccomp: 2` | [`part1.log`](baremetal-amd/logs/part1.log), [`part1c.log`](baremetal-amd/logs/part1c.log) |
| Bare-metal AMD: disposable | an unnamed disposable of `default-dvm-gpu` got its own render node and `/dev/video0` and passed the same checks (nonce in 13.8 ms, AV1 and VP9 bit-exact) | [`part1c.log`](baremetal-amd/logs/part1c.log) |
| Bare-metal AMD: video off | after `qubes-virtgpu-ctl` turned video off, `gpu-test` kept OpenGL and lost `/dev/video0` (`VIDEO_TOGGLE_OFF_PASS=OK`) | same file |
| Bare-metal AMD: negative controls | the tool refused to change dom0 (`SENSITIVE_DOM0_REFUSED=OK`), and `stock-a`, a qube without the opt-in, had no GPU and no video device (`CONTROL_STOCK_A_NO_GPU_NO_VIDEO=OK`) | same file |
| Bare-metal AMD: benchmark | glmark2 2023.01 at 640x480: build 1076, shading 1118, texture 1135 FPS, score 1108; its build scene at 480x360: 1,200 FPS, score 1199 | [`gpu-test-benchmarks.txt`](baremetal-amd/logs/gpu-test-benchmarks.txt), screenshot 02 |
| Bare-metal AMD: apps on screen | six captures of the full `:0` display, each looked at (table below) | [`part2c-clean-screens.log`](baremetal-amd/logs/part2c-clean-screens.log) |
| Video service, built and tested off hardware | the AMD worker is byte-identical to `r10-rc5` (`3e6d7d7c...`); 412 Rust tests passed in 4 runs with 0 failures; 53 malformed and 1,999 crash-corpus streams with 0 failures and no VA-API call in a refused unit; 10,000 fuzzed AV1 and 10,000 fuzzed VP9 inputs with 0 differences; the dispatcher passed 59 unit and 12 end-to-end checks and killed 5 of 5 mutants; 6 of 6 sandbox checks under systemd 256.17; the Intel build exits 78 on a non-Intel render node without loading a VA driver; the guest tool passed 201 of 201 mock tests; `ldd` finds every library on Fedora 41 and 44 | [`35-verify.log`](video-multi/35-verify.log), [`42-final-worker-tests.log`](video-multi/42-final-worker-tests.log), [`45-guest-tests.log`](video-multi/45-guest-tests.log), [`46-corpus.log`](video-multi/46-corpus.log), [`46-fuzz-av1.log`](video-multi/46-fuzz-av1.log), [`46-fuzz-vp9.log`](video-multi/46-fuzz-vp9.log), [`46-dispatcher.log`](video-multi/46-dispatcher.log), [`46-unit-sandbox.log`](video-multi/46-unit-sandbox.log), [`46-intel-refusal.log`](video-multi/46-intel-refusal.log) |
| Independent review, round 1 | `REJECT` (0 BLOCKER, 4 HIGH, 7 MEDIUM, 6 LOW, 4 NIT) | [`REVIEW-round1.md`](REVIEW-round1.md) |
| Independent review, round 2 | `PASS-WITH-FINDINGS` (0 BLOCKER, 0 HIGH, 0 MEDIUM, 3 LOW, 3 NIT); all 20 round 1 findings resolved | [`REVIEW.md`](REVIEW.md) |

| Screenshot | What it shows |
|---|---|
| [`01-gpu-manager-dom0.png`](baremetal-amd/screens/01-gpu-manager-dom0.png) | the settings app (1.0-4) with GPU and video on for `default-dvm-gpu` and `gpu-test`, 1 of 2 video slots in use |
| [`02-alacritty-vkcube-glmark2.png`](baremetal-amd/screens/02-alacritty-vkcube-glmark2.png) | Alacritty running the check and glmark2 (1,200 FPS, score 1199), with vkcube beside it |
| [`03-firefox-webrender-webgl.png`](baremetal-amd/screens/03-firefox-webrender-webgl.png) | Firefox drawing a WebGL2 triangle, vendor AMD, renderer shown by Firefox as "Radeon HD 3200 Graphics, or similar" |
| [`04-vscodium-electron-gpu.png`](baremetal-amd/screens/04-vscodium-electron-gpu.png) | VSCodium open on the profile script, with the keyring prompt that its first start opens |
| [`05-supertuxkart-3d-gaming.png`](baremetal-amd/screens/05-supertuxkart-3d-gaming.png) | a SuperTuxKart race in `gpu-test` |
| [`06-default-dvm-gpu-disposable.png`](baremetal-amd/screens/06-default-dvm-gpu-disposable.png) | the disposable `disp7618` (purple border) running vkcube and the check, with AV1 and VP9 bit-exact |

## What this does not show

- No machine with a GPU booted this ISO. The clean install ran in a virtual machine without a GPU, so first boot left video off there and no GPU drew anything.
- The bare-metal GPU tests ran on an R4.3.2 install upgraded from the live repository, before the fixes from the first review. The settings app was 1.0-4 (screenshot 01), and the test tools and offline bundle were earlier builds. The template kept Mesa `amdvirtio2` instead of the shipped `gpuvirtio4`. Its base template already had that build from an earlier test, as `part1.log` shows.
- The disposable test on that machine used the earlier `qubes-core-dom0`. The checks that `virtgpulab5` adds for named and non-PVH disposables have unit tests only (`TC_90` tests 070, 071, 080 and 081).
- The 1.0-5 changes to the settings app have unit tests and `py_compile` only, with no new screenshot. On bare metal, the earlier app failed to create menu entries (`qvm-appmenus: error: refusing to run as root` in `part1.log`). 1.0-5 runs that step as the desktop user, and the clean install shows it working.
- Line 18 of `part1c.log` reads `DISP_HOST=dom0` because dom0 expanded the hostname before the command reached the disposable. Screenshot 06 shows the disposable `disp7618` passing the same checks on screen.
- The Firefox screenshot shows WebGL2 drawing with AMD as the vendor. It doesn't show which compositor Firefox used, because `about:support` wasn't captured, and Firefox was started with `MOZ_X11_EGL=1` by hand. The VSCodium screenshot shows the app running, and `chrome://gpu` wasn't captured either.
- Each Vulkan run in `part1c.log` starts with two lines from Mesa's Asahi driver (`could not connect vdrm`). They probably come from that driver probing a device it doesn't drive, since the next lines select RADV.
- The AMD worker binary keeps one comment line with a short internal host name. It holds no secret, address, account or serial (`35-verify.log` lines 64 and 65, the NOTE line in `PRIVACY-SCAN.txt`). Removing it would break the byte identity with the `r10-rc5` binary that passed on bare metal.
- Intel video decoding hasn't run with an Intel GPU. The video service's own review left Intel findings open in its first round:
  - The i915 hang check allows too short a reset time, and it fails open when it can't read a root-only kernel parameter.
  - The Intel seccomp list allows 78 ioctls, including `I915_GEM_USERPTR` and `I915_REG_READ`. It comes from reading the source, not from traces on hardware, and it lacks `clock_getres`.
  - Five more first-round findings and one low second-round finding are open.
  - The new `virtio-media` decoder state machine and the `vhost-device` changes in the Intel build haven't had an independent review.
- Those video review records aren't in this folder. The AMD worker is the unchanged `r10-rc5` binary.
- NVIDIA video decoding doesn't run in dom0. The passthrough helper of the app has unit tests only, and video in a passthrough qube hasn't been tested.
- Browsers can't use `/dev/video0` yet, because nothing connects VA-API to it.
- Public Radicle seeds serve files of up to about 10 MiB over HTTPS, and 12 of the 63 packages are larger. Only `iris.radicle.network` was tested. The repository file lists three more seeds, seed.cielago.xyz, radicle.jarg.io and radicle.jobby.work, and none of them was tested.
- The update step of the clean install ended with status 1, because `rpm -V` reported one mode difference, on the runtime directory `/var/run/qubes`. The upgrade itself finished, and the verify check of the next step returned 0.
- The test harness stopped the first boot of the clean install after 15 minutes, while the examples service was still installing packages. The service finished on the next boot, which `clean-install-firstboot-and-updates.txt` records. The log of the first boot is on the build host.
- The skipped `qubes-core-dom0` test is `test_007_template_change`, which the test suite marks as broken. `black -l 80` passes on the extension and fails on its test file, the same result as on `r10-rc5`.

## Reviews

Round 1 ([`REVIEW-round1.md`](REVIEW-round1.md)) rejected the release with 4 high, 7 medium, 6 low and 4 NIT findings. Its header counts four NITs, but its text names three, so the closure table in round 2 lists 20 findings.

Round 2 ([`REVIEW.md`](REVIEW.md)) gave `PASS-WITH-FINDINGS` and marked all 20 resolved. Two of its own findings stay open for app version 1.0-6:

- The window doesn't destroy old rows when it refreshes (LOW-R2-1).
- `qubes-virtgpu-ctl` opens its qubesd connection outside its error handling (NIT-R2-1).

It lists its other four findings as resolved before the commit.

Written with AI assistance: Gemini 4 Neon and Claude Opus 5.5 built and tested the release, Claude Opus 5.5 wrote this page from the logs, and Gemini 4 Neon ran both reviews.
