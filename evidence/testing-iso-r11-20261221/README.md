# Testing ISO and signed update repository (`r11`, 2026-12-21)

These records back the r11 testing ISO, published as a prerelease on 21 December 2026. They cover the ISO build and its checks, a clean install in a virtual machine, first boot, per-qube rollback and live updates from GitHub and Radicle. The user guide is [`docs/testing-iso-and-rpm-repo.md`](../../docs/testing-iso-and-rpm-repo.md). GPU results on real hardware are in [`live-r11-amd-20261221`](../live-r11-amd-20261221/).

Scope: the ISO build and its checks ran in containers on the build host. The clean install ran in a nested UEFI virtual machine. So it checks installation, first boot, configuration and updates, not GPU rendering.

## Artifacts and pins

| Artifact | SHA-256, commit or fingerprint | Notes |
|---|---|---|
| `Qubes-R4.3.2-virtgpu-r11-testing-x86_64.iso` | `3326554568b210555c51f4c276cb63f4971482ddcd840752b023334d9ad650a8` | 8,965,079,040 bytes, BIOS and UEFI, published as six parts |
| Its `.iso.sha256` file | `e82ff0edf3024013477a60b065bfa53dfd868e08f0210a830f3434e795c12a68` | [`.iso.sha256`](release-iso/Qubes-R4.3.2-virtgpu-r11-testing-x86_64.iso.sha256), signed in [`.iso.sha256.asc`](release-iso/Qubes-R4.3.2-virtgpu-r11-testing-x86_64.iso.sha256.asc) |
| ISO signature | key `30E4355C` | [`.iso.asc`](release-iso/Qubes-R4.3.2-virtgpu-r11-testing-x86_64.iso.asc) |
| Parts list | key `30E4355C` | [`SHA256SUMS.parts`](release-iso/SHA256SUMS.parts) lists the six parts, the `.iso.sha256` file, both key files and the dnf5 gate log; signed in [`SHA256SUMS.parts.asc`](release-iso/SHA256SUMS.parts.asc) |
| `RPM-GPG-KEY-virtgpu-lab` | `cda36e425a9db9762ef5fe683741cdec5f900ffef950db561d7466c253079121` | [key file](release-iso/RPM-GPG-KEY-virtgpu-lab), [fingerprints](release-iso/RPM-GPG-KEY-virtgpu-lab.fingerprint) |
| Package key | `7406 F760 8848 0BD9 E8FA  7D24 BFE7 78D7 F452 0614` | r9 and `r10-rc5` packages |
| Repository and ISO key | `DCC9 B959 0A63 C23A A334  D414 D7C2 2BBA 30E4 355C` | repository metadata, updates and the ISO signatures |
| GitHub [`qubes-virtgpu-rpm`](https://github.com/faycalbaklouti/qubes-virtgpu-rpm) | `7afd5654bd037ffebfd968643e24d400a4f96cf9` | `main` |
| Radicle `rad:z2oKbtLCdwgWpZMHynqjsjGujsjj9` | `cbdd2ba8361d558c57a42165638ca4fcdd94d183` | `HEAD` |
| dom0 GPU package on the ISO | `qubes-virtgpu-dom0-0^20261221.0728-1.r11.virtgpulab1.fc41` | the version first boot found installed |

## Results

| Check | Result | Evidence |
|---|---|---|
| Install closure of the ISO | dnf5 resolved 1,326 packages from the ISO alone (`REPACK_DNF5_GATE_R11=PASS`) | [`repack-dnf5-gate-r11.txt`](release-iso/repack-dnf5-gate-r11.txt) |
| Signatures | `gpg --verify` gives a good signature from key `30E4355C` on `SHA256SUMS.parts` and on the `.iso.sha256` file; all three `.asc` files carry that key ID | [`SHA256SUMS.parts.asc`](release-iso/SHA256SUMS.parts.asc), [`.iso.sha256.asc`](release-iso/Qubes-R4.3.2-virtgpu-r11-testing-x86_64.iso.sha256.asc) |
| Boot menus | legacy BIOS and UEFI show the same menu and default entry with the r11 name, and the EFI image matches the GPT ESP (`BIOS_AND_UEFI_DEFAULT_AND_MENU_PARITY=PASS`, `R11_GRUB_BRANDING_VERIFIED=PASS`, `EFIBOOT_AND_GPT_ESP_MATCH_ISO=PASS`) | [`PRIVACY-SCAN.txt`](release-iso/PRIVACY-SCAN.txt), screenshots below |
| Privacy and safety scan | 1,712 ISO entries, 0 bad paths, no kickstart besides the stock OEM one (`PRIVACY_SCAN_VERDICT=PASS`) | [`PRIVACY-SCAN.txt`](release-iso/PRIVACY-SCAN.txt) |
| CI package kept off the ISO | the llvmpipe CI package isn't on the ISO (`CI_LLVMP_EXCLUSION_GATE=PASS`), and the installed system has no CI package (`ZERO_CI_LLVMP_RPM=OK`) | [`PRIVACY-SCAN.txt`](release-iso/PRIVACY-SCAN.txt), [`clean-install-firstboot-and-updates.txt`](e2e-r11/logs/clean-install-firstboot-and-updates.txt) |
| Clean install (nested UEFI) | the unattended install finished at 15:07:26 UTC (`R11_INSTALL_COMPLETE=YES`); Initial Setup ran with the existing pool | [`install-status.txt`](e2e-r11/logs/install-status.txt), [`install-serial.log`](e2e-r11/logs/install-serial.log) |
| Lab keys at first boot | the key import unit is enabled by preset and ran (`AUTO_KEY_IMPORT_PRESET_UNIT_OK=YES`) | [`clean-install-firstboot-and-updates.txt`](e2e-r11/logs/clean-install-firstboot-and-updates.txt), [`firstboot-serial.log`](e2e-r11/logs/firstboot-serial.log) |
| Automatic GPU qubes | first boot created `fedora-44-gpu`, `gpu-test` and `default-dvm-gpu` with no user action (`FIRSTBOOT_EXAMPLES_AUTO_CREATED_AUTOMATICALLY=OK`), with menus owned by the desktop user (`USER_APPMENUS_NOT_ROOT_PASS=OK`) | same file |
| Window path in the template | the offline template uses zero-copy X11 and doesn't turn on the Wayland agent (`OFFLINE_TEMPLATE_R11_ZEROCOPY_NO_WAYLAND_VERIFIED=OK`) | same file |
| No GPU for other qubes | no sensitive or unrelated qube got the opt-in (`ZERO_SENSITIVE_OPTIN_PASS=OK`) | same file |
| GPU server without virglrenderer | the installed server needs no virglrenderer library (`SERVER_VIRGL_NEEDED=0`) | same file |
| Per-qube rollback | turning the GPU off for one qube and on again both passed (`PER_QUBE_ROLLBACK_AND_REENABLE_PASS=OK`) | same file |
| Live update from GitHub | a live upgrade from the GitHub repository passed, and the package check after it returned 0 (`GITHUB_LIVE_UPGRADE_R11_PASS=OK`, `RPM_VERIFY_GITHUB_R11_OK=0`) | same file |
| Live reinstall from Radicle | a reinstall from Radicle passed, and the package check after it returned 0 (`RADICLE_LIVE_REINSTALL_R11_PASS=OK`, `RPM_VERIFY_RADICLE_R11_OK=0`) | same file |
| Whole run | `R11_CLEAN_INSTALL_FIRSTBOOT_AND_UPDATES_ALL_PASS=YES` | same file |

## Screenshots

Each image is a capture of the whole display of the virtual machine.

| Screenshot | What it shows |
|---|---|
| ![UEFI boot menu](screens-boot/uefi-grub-r11.png) | the UEFI boot menu of the r11 ISO |
| ![BIOS boot menu](screens-boot/bios-grub-r11.png) | the legacy BIOS boot menu, with the same entries |
| ![Initial Setup hub](e2e-r11/screens/r11-is-hub.png) | Initial Setup after the first reboot, with the Qubes OS item still to configure |
| ![Initial Setup page](e2e-r11/screens/r11-is-spoke.png) | the Qubes OS page of Initial Setup with Fedora 44 Xfce and "Use existing LVM thin pool" selected |
| ![Initial Setup progress](e2e-r11/screens/r11-is-progress.png) | Initial Setup installing the `fedora-44-xfce` template |
| ![After updates](e2e-r11/screens/r11-clean-install-post-update.png) | the dom0 login screen at the end of the update run |

## What this does not show

- No machine with a GPU booted this ISO. The bare-metal AMD tests in [`live-r11-amd-20261221`](../live-r11-amd-20261221/) ran on an R4.3.2 install upgraded with the `r11-rc1` packages from the signed repository, not on an install from this ISO.
- The clean install ran in a nested virtual machine. It shows that the ISO installs, that first boot creates the GPU qubes and that updates work. It doesn't show any frame drawn by a GPU.
- The `.iso.asc` signature wasn't checked again against the joined ISO for this page, because the ISO isn't stored here. The checksum and part signatures above were.
- `PRIVACY-SCAN.txt` isn't covered by `SHA256SUMS.parts` or by its own signature.
- Intel, NVIDIA and the `sys-gpu` driver domain weren't tested with this ISO.

Written with AI assistance: Claude Opus 5.5 wrote this page from the linked logs, and every result line was compared with its log.
