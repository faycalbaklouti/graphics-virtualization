# Qubes OS R4.3.2 virtio-GPU Testing ISO and Custom RPM Repository

This guide explains how to download, verify, install, and update the clean-install Qubes OS R4.3.2 virtio-GPU testing image using its GPG-signed GitHub and Radicle package repositories.

Use this ISO on a dedicated test machine only. It replaces dom0's Xen, kernel, libvirt, and `qubes-core-dom0` with builds signed by this project's lab keys, and it adds a preconfigured testing update repository (`virtgpu-lab`). It never enables virtio-GPU on any qube by default, and its installer boots into the standard interactive Qubes OS Anaconda installer without any automatic disk wipe, kickstart, SSH key, or lab account.

## What is included

The ISO (`Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso`) starts from the official GPG-verified `Qubes-R4.3.2-x86_64.iso` (SHA-256 `13bc750b423bf92059c3944566899038e73eb72fc7680297600729098c934e4cf`) and replaces 21 stock dom0 RPMs with the signed `r10-rc5` package set tested on bare-metal AMD, Intel Gen9.5, and NVIDIA Tesla T4 hardware. It adds `qubes-virtgpu-dom0`, `qubes-virtgpu-vm-kernel`, and `qubes-virtgpu-lab-repo-1.0-3.fc41` as mandatory packages in the Qubes `comps.xml` group alongside `kernel-latest` (`7.3.7-1.qubes.virtgpulab4.fc41`). The optional AMD validated video decode packages (`qubes-video-host`, `qubes-video-dom0`, `qubes-video-policy`) remain inside the ISO's `Packages/` directory and in `virtgpu-lab` for explicit installation on AMD systems.

The custom RPM repository mirrors all 56 signed `r10-rc5` RPMs byte-for-byte plus the lab repo and test-tool packages across three channels:

| Channel | Contents | Signature enforcement |
|---|---|---|
| `r4.3/dom0-fc41/` | 35 signed `r10-rc5` dom0 RPMs + `qubes-virtgpu-lab-repo-1.0-4.fc41` | `gpgcheck=1`, `repo_gpgcheck=1` (`repomd.xml.asc` signed by lab key `30E4355C`) |
| `r4.3/vm-fc44/` | 14 signed `r10-rc5` Fedora 44 Mesa and Wayland agent RPMs + `qubes-virtgpu-lab-vm-repo-1.0-2.fc44` + `qubes-virtgpu-test-tools-10.1-1.fc44` (`render-check`, `vk-nonce-present`) | `gpgcheck=1`, `repo_gpgcheck=1` (`repomd.xml.asc` signed by lab key `30E4355C`) |
| `r4.3/fedora-fc44-agent-deps/` | 7 unmodified stock Fedora 44 Wayland dependency RPMs | `gpgcheck=1` (`RPM-GPG-KEY-fedora-44-primary`), `repo_gpgcheck=0` |

Note on `virtgpu-lab-agent-deps`: because those 7 RPMs are unmodified stock Fedora 44 packages signed by Fedora's official release key (`RPM-GPG-KEY-fedora-44-primary`), `dnf` enforces `gpgcheck=1` on every package while `repo_gpgcheck=0` is set on that channel (Fedora's private key cannot sign our repository metadata, so metadata freeze or mix-and-match checks do not cover those 7 dependency RPMs). Both lab-signed channels (`virtgpu-lab` in dom0 and `virtgpu-lab-vm` in Fedora 44 templates) enforce both `gpgcheck=1` and `repo_gpgcheck=1`.

Repository mirrors (same files verified by `SHA256SUMS`; commit hashes differ because GitHub stores the 140.4 MB `qubes-virtgpu-vm-kernel` RPM via Git LFS while Radicle stores all files as plain Git blobs):

- GitHub: `https://github.com/faycalbaklouti/qubes-virtgpu-rpm` (commit `01c290ce8c7e62a45e7469c53646117d5199bca1`)
- Radicle: `rad:z2oKbtLCdwgWpZMHynqjsjGujsjj9` (commit `cff069b8989237ae11434bdfb1749e7b04f0ffc2`, announced to 13 public seeds including `iris.radicle.network`, `seed.cielago.xyz`, `radicle.jarg.io`, and `radicle.jobby.work`)

Combined public GPG keyring (`/etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab`, SHA-256 `cda36e425a9db9762ef5fe683741cdec5f900ffef950db561d7466c253079121`):

```text
7406 F760 8848 0BD9 E8FA  7D24 BFE7 78D7 F452 0614  Qubes virtio-GPU lab packages (r9/r10-rc5)
DCC9 B959 0A63 C23A A334  D414 D7C2 2BBA 30E4 355C  Qubes virtio-GPU Lab Repo Signing Key (repo metadata and updates)
```

## 1. Download, verify, and reassemble the ISO

GitHub Releases limits each asset to 2 GiB, so the 8.3 GiB ISO is published under prerelease [`virtgpu-test-r10.1-iso`](https://github.com/faycalbaklouti/graphics-virtualization/releases/tag/virtgpu-test-r10.1-iso) as six split parts (`part.00` through `part.05`, each at most 1.5 GiB) alongside `SHA256SUMS.parts` and `Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso.sha256`.

Download all six parts, both checksum files, and `RPM-GPG-KEY-virtgpu-lab` into one directory, verify each part, reassemble the ISO, and check the final SHA-256 and embedded media checksum:

```sh
sha256sum -c SHA256SUMS.parts
cat Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso.part.* > Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso
sha256sum -c Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso.sha256
```

Expected reassembled ISO SHA-256:

```text
60115914f3d1db06ee93e256b8ebcca2529ee95ec2c94837faae4199b01b3df2  Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso
```

If `checkisomd5` is installed on your machine, you can also verify the embedded ISO fragment checksums before flashing:

```sh
checkisomd5 Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso
```

Write the verified ISO to a USB flash drive on a Linux host (replace `/dev/sdX` with your target USB block device):

```sh
sudo dd if=Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso of=/dev/sdX status=progress bs=1048576 conv=fsync
```

## 2. Clean install and first boot

Boot the test machine from the USB drive in UEFI or BIOS mode. The GRUB menu defaults to `Test media and install Qubes OS R4.3.2 (virtgpu-lab r10.1 testing)`. Follow the standard interactive Qubes OS Anaconda installer and first-boot Qubes OS Initial Setup wizard.

After first boot, confirm in dom0 that the lab packages, GPG keys, and repository definition are in place and that no qube has virtio-GPU enabled by default:

```sh
uname -r
rpm -q kernel-latest xen-hypervisor qubes-core-dom0 qubes-virtgpu-dom0 qubes-virtgpu-vm-kernel qubes-virtgpu-lab-repo
rpm -q gpg-pubkey-f4520614 gpg-pubkey-30e4355c
cat /etc/yum.repos.d/virtgpu-lab.repo
```

On first boot, `qubes-virtgpu-lab-key-import.service` imports both lab public keys (`f4520614` and `30e4355c`) into dom0's RPM database once and writes `/var/lib/qubes-virtgpu-lab/.keys-imported` so `qubes-dom0-update` works without a manual `rpmkeys --import`. Because of that marker, future updates never silently import a new key on boot; any future key rotation requires explicit manual `rpmkeys --import`.

## 3. Test live dom0 updates from GitHub and Radicle

The ISO ships `qubes-virtgpu-lab-repo-1.0-3.fc41`, while the published GitHub and Radicle repositories carry `qubes-virtgpu-lab-repo-1.0-4.fc41` (which adds `/usr/share/qubes-virtgpu-lab/UPDATE-CHANNEL.txt`).

Run a signed dom0 update against the custom repository:

```sh
sudo qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab --action=upgrade
rpm -q qubes-virtgpu-lab-repo
cat /usr/share/qubes-virtgpu-lab/UPDATE-CHANNEL.txt
```

`virtgpu-lab.repo` lists GitHub first and four Radicle HTTP seeds as automatic `libdnf5` fallbacks (`baseurl=https://github.com/...,https://iris.radicle.network/...,...`) with `gpgcheck=1`, `repo_gpgcheck=1`, and `priority=10`.

To pull directly from a Radicle HTTP seed instead of GitHub, edit `baseurl=` in `/etc/yum.repos.d/virtgpu-lab.repo` to the seed URL (do not pass `--setopt=virtgpu-lab.baseurl=...` on the `qubes-dom0-update` command line, because `qubes-dom0-update` forwards `--setopt` to dom0's local `qubes-dom0-cached` DNF call where repo ID `virtgpu-lab` does not exist):

```sh
# In /etc/yum.repos.d/virtgpu-lab.repo, set:
# baseurl=https://iris.radicle.network/raw/z2oKbtLCdwgWpZMHynqjsjGujsjj9/head/r4.3/dom0-fc41/
sudo qubes-dom0-update --clean --disablerepo='*' --enablerepo=virtgpu-lab --action=reinstall qubes-virtgpu-lab-repo
```

Radicle HTTP size limit caveat: `radicle-httpd` on public seeds caps single `/raw/` object responses around 10 MiB and returns HTTP 413 on larger RPMs (`qubes-virtgpu-vm-kernel` at 140.4 MB, `mesa-vulkan-drivers` at 27.8 MB, `mesa-dri-drivers` at 20.6 MB, and `kernel-latest-modules` at 55.3 MB). Over HTTPS, `libdnf5` fetches small RPMs and signed repodata from either GitHub or Radicle seeds, and fetches >10 MiB RPMs from GitHub. For a complete GitHub-free update mirror including all >10 MiB RPMs, clone the Radicle repository over Git (`rad clone rad:z2oKbtLCdwgWpZMHynqjsjGujsjj9` or `git clone https://iris.radicle.network/z2oKbtLCdwgWpZMHynqjsjGujsjj9.git`), verify `sha256sum --strict -c SHA256SUMS`, and point `baseurl=file:///...` at the local clone.

## 4. Configure a Fedora 44 GPU template and opt in one test qube

Clone `fedora-44-xfce` into a dedicated GPU template and run the shipped dom0 helper script:

```sh
qvm-clone fedora-44-xfce fedora-44-gpu
qubes-virtgpu-setup-template fedora-44-gpu
```

Add `--with-wayland` to also install `qubes-gui-agent-wayland`. The helper copies `RPM-GPG-KEY-virtgpu-lab` and `virtgpu-lab-vm.repo` into the template, imports the lab keys, and installs `qubes-virtgpu-lab-vm-repo`, `qubes-virtgpu-test-tools` (`/usr/bin/render-check` and `/usr/bin/vk-nonce-present`), and the native-context `mesa-*-26.2.8-1.fc44.gpuvirtio4` packages over HTTPS with `gpgcheck=1` and `repo_gpgcheck=1` on `virtgpu-lab-vm` (`gpgcheck=1`, `repo_gpgcheck=0` on `virtgpu-lab-agent-deps`). Future template updates run via `sudo dnf upgrade` inside `fedora-44-gpu`.

Shut down the template, create an opt-in AppVM, and enable virtio-GPU explicitly for that one qube:

```sh
qvm-shutdown --wait fedora-44-gpu
qvm-create --class AppVM --template fedora-44-gpu --label blue gpu-test
UUID=$(qvm-prefs gpu-test uuid)
qvm-features gpu-test virtio-gpu "native:$UUID"
qvm-prefs gpu-test kernel 7.4.0-rc4-next-20261127-virtgpu-guest
```

Inside `gpu-test` on supported bare-metal GPU hardware (AMD RDNA/GCN, Intel Gen9.5 `i915`, or NVIDIA Turing `nouveau`), run:

```sh
render-check --native /dev/dri/renderD128
vk-nonce-present --driver radv --nonce 0x11223344   # use --driver anv on Intel, --driver nvk on NVIDIA nouveau
```

On AMD systems where you also want validated AV1/VP9 hardware decode, the optional packages are present in both the ISO's `Packages/` directory and `virtgpu-lab`:

```sh
sudo qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab --action=install qubes-video-host qubes-video-dom0 qubes-video-policy
```

See `evidence/video-c4b-amd-20261215/` and the `virtgpu-test-r10` guide for AMD validated video decode setup and verification steps.

## 5. Roll back to stock Qubes R4.3.2

Because this ISO is for test machines, the cleanest return to stock Qubes OS R4.3.2 is reinstalling from the official Qubes OS R4.3.2 ISO. On an installed system you can also disable `/etc/yum.repos.d/virtgpu-lab.repo` (`enabled=0`), remove `qubes-virtgpu-lab-repo`, `qubes-virtgpu-dom0`, and `qubes-virtgpu-vm-kernel`, and follow the stock downgrade steps in `evidence/replay-amd-20261216/REPLAY.md`.

## Verification scope and limits

Clean installation, graphical first-boot setup, automatic GPG key import, live `qubes-dom0-update` from both GitHub and Radicle (`iris.radicle.network`), and `qubes-virtgpu-setup-template fedora-44-gpu` were verified end to end in a nested UEFI KVM Qubes OS R4.3.2 virtual machine without a physical GPU attached. Raw UEFI USB-disk boot from GPT partition 2 ESP was verified on the final ISO (`60115914...`).

Hardware GPU rendering, memory lending (`S01`-`S12`), Wayland GUI agent (`C5`), media-engine refusal (`C4(a)`), and AMD validated video decode (`C4(b)`) were verified separately on bare-metal AMD (`1002:13c0`), Intel Gen9.5 (`8086:3e9a`), and NVIDIA Tesla T4 (`10de:1eb8`) hardware using the exact same byte-identical 56 signed `r10-rc5` RPMs (recorded in `evidence/live-r10-rc5-amd-20261216/`, `evidence/intel-gen95-20261215/`, and `evidence/nvidia-t4-20261216/`). The testing ISO itself has not been booted on bare-metal physical GPU hardware.

Written with AI assistance: Claude Opus 5.5 built the packages, ISO repack, live verification harnesses, and guide, and Gemini 4 Neon performed the independent adversarial review recorded in `evidence/testing-iso-r10.1-20261217/REVIEW.md`; all checksums, signatures, and command outputs were verified directly against live runs.
