# Testing Clean-Install ISO and Custom RPM Repository Verification (2026-12-17)

This directory holds the verification records for the clean-install Qubes OS R4.3.2 testing ISO and the GPG-signed GitHub and Radicle package repositories.

## Source pins and artifact hashes

| Artifact | Identifier / SHA-256 | Notes |
|---|---|---|
| Stock base ISO | `13bc750b423bf92059c3944566899038e73eb72fc7680297600729098c934e4cf` | Official `Qubes-R4.3.2-x86_64.iso` (GPG `VALIDSIG` by Qubes R4.3 release key) |
| Final testing ISO | `60115914f3d1db06ee93e256b8ebcca2529ee95ec2c94837faae4199b01b3df2` | Hybrid BIOS+UEFI, 8.3 GiB, label `QUBES-R4-3-2-VIRTGPU`, `checkisomd5: PASS`, bakes signed `r10-rc5` + `qubes-virtgpu-lab-repo-1.0-3.fc41` |
| Combined public GPG keyring | `cda36e425a9db9762ef5fe683741cdec5f900ffef950db561d7466c253079121` | `RPM-GPG-KEY-virtgpu-lab` (`F4520614` + `30E4355C`) |
| GitHub custom RPM repo | `01c290ce8c7e62a45e7469c53646117d5199bca1` | `https://github.com/faycalbaklouti/qubes-virtgpu-rpm` (`dom0-fc41`, `vm-fc44`, `fedora-fc44-agent-deps`; Git LFS only on 140.4 MB `qubes-virtgpu-vm-kernel`) |
| Radicle custom RPM repo | `cff069b8989237ae11434bdfb1749e7b04f0ffc2` | `rad:z2oKbtLCdwgWpZMHynqjsjGujsjj9` (plain Git blobs, no LFS, synced to 13 seeds; identical tree payloads to GitHub `01c290ce`, differing commit hash only because of LFS pointer vs blob) |

## Verification results

| Check | Result | Evidence |
|---|---|---|
| Live GitHub (`01c290ce`) and Radicle (`cff069b8`) clone + HTTPS failover (`1.0-4`, `gpgcheck=1`, `repo_gpgcheck=1`) | PASS (`RAD_CLONE_SHA256SUMS=85/85 OK`, `GITHUB_MAIN_HEAD=01c290ce...`, automatic failover from dead URL to `iris.radicle.network` verified `qubes-virtgpu-lab-repo-1.0-4.fc41.noarch.rpm`) | `live-https-and-radicle-clone-v3.txt` |
| Earlier full HTTPS `dnf5` matrix on revision `78e6a488` / `1a095754` (`1.0-1 -> 1.0-2`, 140.4 MB GitHub LFS `qubes-virtgpu-vm-kernel`, 27.8 MB `mesa-vulkan-drivers`, Wayland agent, Radicle clone) | PASS (`PACKAGED_VMKERNEL_140MB=OK`, `F44_PACKAGED_MESA_VULKAN_28MB=OK`, `RAD_GIT_CLONE_SHA256_ALL=85/OK`) | `live-https-dnf5-matrix.txt` |
| ISO `comps.xml` + offline `dnf5` resolution (`@qubes` + `kernel-latest` + `qubes-virtgpu-dom0` + `qubes-virtgpu-vm-kernel` + `qubes-virtgpu-lab-repo-1.0-3`) | PASS (`876 packages`, `REPACK_DNF5_GATE_V3=PASS`) | `PRIVACY-SCAN.txt` |
| Embedded media checksum and 6-part GitHub Releases split reassembly | PASS (`checkisomd5: PASS`, 6 parts <=1.5 GiB, `cat ...part.* \| sha256sum` matches `60115914...`) | `SHA256SUMS.parts`, `Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso.sha256` |
| Hybrid UEFI USB raw-disk boot from GPT partition 2 ESP (`virtio-blk`) | PASS (0 diffs across ISO `/EFI/BOOT`, `/images/efiboot.img`, and GPT partition 2 ESP; interactive menu verified visually) | `screens/uefi-usb-grub-v3.png`, `PRIVACY-SCAN.txt` |
| Clean UEFI install + graphical Qubes OS Initial Setup + automatic first-boot GPG key import | PASS (`7.3.7-1.qubes.virtgpulab4.fc41`, `Xen 4.19.6.6`, `AUTO_KEY_IMPORT_ON_FIRSTBOOT=OK` for `f4520614` + `30e4355c`, `NO_DOM0_GPU_OPTIN=OK`) | `clean-install-github-upgrade.txt`, `screens/firstboot-initial-setup.png` |
| Zero-touch live `qubes-dom0-update` from GitHub (no manual `rpmkeys --import`) | PASS (`1.0-1 -> 1.0-2` transaction completed cleanly, see caveat below on test script path exit 1; follow-up `1.0-2 -> 1.0-4` + `UPDATE-CHANNEL.txt` + `rpm -V` passed `rc=0`) | `clean-install-github-upgrade.txt`, `radicle-and-template-helper.txt` |
| Live `qubes-dom0-update --clean` directly from Radicle HTTP seed (`iris.radicle.network`) | PASS (`1.0-4` reinstalled with `gpgcheck=1` and `repo_gpgcheck=1`, `RADICLE_QUBES_DOM0_UPDATE_PASS=OK`) | `radicle-and-template-helper.txt` |
| Live `qubes-virtgpu-setup-template fedora-44-gpu` on real Fedora 44 template | PASS (`qubes-virtgpu-lab-vm-repo-1.0-2`, `qubes-virtgpu-test-tools-10.1-1`, `mesa-vulkan-drivers-26.2.8-1.fc44.gpuvirtio4`, `render-check` `71fcf8cb...`, `vk-nonce-present` `84246883...`, `TEMPLATE_HELPER_PASS=OK`) | `radicle-and-template-helper.txt` |
| Opt-in GPU safety check after clean install and live updates | PASS (`ZERO_OPTIN_AFTER_UPDATE=OK`; LightDM post-update screen captured) | `radicle-and-template-helper.txt`, `screens/clean-install-post-update.png` |
| Privacy, GPG signature, and zero-backdoor scan across ISO (`1,720` entries, `9` boot configs), 4 custom RPMs, and repo text files | PASS (`0` findings; `4/4` custom RPM `digests signatures OK`; `0` non-OEM kickstarts) | `PRIVACY-SCAN.txt` |
| Independent adversarial review | PASS-WITH-FINDINGS (0 security/ISO blockers; Findings #1-#3 and #5-#7 addressed here and in `docs/testing-iso-and-rpm-repo.md`) | `REVIEW.md` |

## What this does not establish

Clean installation, `qubes-dom0-update`, and `qubes-virtgpu-setup-template` ran inside a nested UEFI KVM Qubes OS R4.3.2 VM with no physical GPU attached. The clean-install run installed the earlier revision carrying `qubes-virtgpu-lab-repo-1.0-1` (`a9d237e5...`), which then upgraded live through `1.0-2` to `1.0-4` and caught two real defects fixed in the final ISO (`60115914...`): stale stock volume labels in `images/efiboot.img` and GPT partition 2 ESP, and `dnf5` option ordering (`--allowerasing` before `install`) in `qubes-virtgpu-setup-template`. The final ISO (`60115914...`) re-verified `comps.xml` + `dnf5` resolution (`876` packages with `1.0-3`), `checkisomd5`, byte-exact GPT ESP parity, raw UEFI USB-disk boot (`uefi-usb-grub-v3.png`), 6-part reassembly, and privacy scan, while the fixed `qubes-virtgpu-setup-template` (`1.0-4`) ran live on the clean-installed system; the full 10-minute Anaconda install was not re-run a second time solely for the 1-line helper fix and ESP sync.

In `clean-install-github-upgrade.txt`, the `qubes-virtgpu-lab-repo` upgrade transaction (`1.0-1 -> 1.0-2`) completed cleanly (`Complete!`, `AFTER_VER=qubes-virtgpu-lab-repo-1.0-2.fc41.noarch`), after which the test harness looked for `UPDATE-CHANNEL.txt` at `/etc/qubes/virtgpu-lab/` instead of `/usr/share/qubes-virtgpu-lab/` and exited 1. The follow-up run (`radicle-and-template-helper.txt`) verified `/usr/share/qubes-virtgpu-lab/UPDATE-CHANNEL.txt`, `rpm -V`, the `1.0-2 -> 1.0-4` GitHub upgrade, the Radicle reinstall, and `qubes-virtgpu-setup-template` with exit code `0`.

In `virtgpu-lab-vm.repo`, `[virtgpu-lab-agent-deps]` holds 7 unmodified stock Fedora 44 RPMs verified by `gpgcheck=1` against `RPM-GPG-KEY-fedora-44-primary` with `repo_gpgcheck=0` (because Fedora's private key cannot sign our metadata); `[virtgpu-lab]` and `[virtgpu-lab-vm]` both enforce `gpgcheck=1` and `repo_gpgcheck=1`.

Bare-metal GPU acceleration on AMD (`1002:13c0`), Intel Gen9.5 (`8086:3e9a`), and NVIDIA Tesla T4 (`10de:1eb8`) was verified separately with the exact same byte-identical 56 signed `r10-rc5` RPMs (`evidence/live-r10-rc5-amd-20261216/`, `evidence/intel-gen95-20261215/`, `evidence/nvidia-t4-20261216/`), not by booting this testing ISO on bare-metal GPU hardware.

Public `radicle-httpd` nodes reject single `/raw/` HTTP responses larger than roughly 10 MiB (HTTP 413). Larger RPMs (`qubes-virtgpu-vm-kernel` 140.4 MB, `mesa-vulkan-drivers` 27.8 MB, `mesa-dri-drivers` 20.6 MB, `kernel-latest-modules` 55.3 MB) are fetched from GitHub over HTTPS or from a full Radicle `git clone` (`85/85` `SHA256SUMS` verified on `cff069b8`).

Written with AI assistance: Claude Opus 5.5 built the custom packages, ISO repack, live tests, and documentation, and Gemini 4 Neon conducted the independent adversarial review (`REVIEW.md`); every checksum, signature, and log was verified against live runs.
