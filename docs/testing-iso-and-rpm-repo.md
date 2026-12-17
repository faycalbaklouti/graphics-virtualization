# Qubes OS R4.3.2 virtio-GPU Testing ISO and Custom RPM Repository

This guide explains how to download, verify, install, and update the clean-install Qubes OS R4.3.2 virtio-GPU testing image using its GPG-signed GitHub and Radicle package repositories.

Use this ISO on a dedicated test machine only. It replaces dom0's Xen, kernel, libvirt, and `qubes-core-dom0` with builds signed by this project's lab keys, and it adds a preconfigured testing update repository (`virtgpu-lab`). It never enables virtio-GPU on any qube by default, and its installer boots into the standard interactive Qubes OS Anaconda installer (`set default="1"`) without any embedded kickstart, automatic disk wipe, SSH key, or lab account (stock Qubes' optional `QUBES_OEM` GRUB entry remains untouched and triggers only if a separate `QUBES_OEM`-labeled volume is attached at boot).

## What is included

The ISO (`Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso`) starts from the official GPG-verified `Qubes-R4.3.2-x86_64.iso` (SHA-256 `13bc750b423bf92059c3944566899038e73eb72fc7680297600729098c934e4cf`) and replaces 21 stock dom0 RPMs with the signed `r10-rc5` package set tested on bare-metal AMD, Intel Gen9.5, and NVIDIA Tesla T4 hardware. It adds `qubes-virtgpu-dom0`, `qubes-virtgpu-vm-kernel`, and `qubes-virtgpu-lab-repo-1.0-5.fc41` as mandatory packages in the Qubes `comps.xml` group alongside `kernel-latest` (`7.3.7-1.qubes.virtgpulab4.fc41`). The optional AMD validated video decode packages (`qubes-video-host` and `qubes-video-va-radeonsi`) remain inside the ISO's `Packages/` directory and in `virtgpu-lab` for explicit installation on AMD systems.

The custom RPM repository mirrors all 56 signed RPMs from `r10-rc5` byte-for-byte (49 lab-signed RPMs + 7 stock Fedora-44-signed Wayland dependencies) plus the lab repo and test-tool packages across three channels:

| Channel | Contents | Default state & signature enforcement |
|---|---|---|
| `r4.3/dom0-fc41/` | 35 lab-signed `r10-rc5` dom0 RPMs + `qubes-virtgpu-lab-repo-1.0-6.fc41` | `enabled=1`, `priority=10`, `gpgcheck=1`, `repo_gpgcheck=1` (`repomd.xml.asc` signed by `30E4355C`) |
| `r4.3/vm-fc44/` | 14 lab-signed `r10-rc5` Fedora 44 Mesa and Wayland agent RPMs + `qubes-virtgpu-lab-vm-repo-1.0-3.fc44` + `qubes-virtgpu-test-tools-10.1-1.fc44` (`render-check`, `vk-nonce-present`) | `enabled=1`, `priority=10`, `gpgcheck=1`, `repo_gpgcheck=1` (`repomd.xml.asc` signed by `30E4355C`) |
| `r4.3/fedora-fc44-agent-deps/` | 7 unmodified stock Fedora 44 Wayland dependency RPMs | `enabled=0` (opt-in via `--with-wayland`), `gpgcheck=1` (`RPM-GPG-KEY-fedora-44-primary`), `repo_gpgcheck=0` |

Note on `virtgpu-lab-agent-deps`: this channel is disabled by default (`enabled=0`, `skip_if_unavailable=1`) and enabled only if you explicitly pass `--with-wayland` to `qubes-virtgpu-setup-template`. Its 7 RPMs are unmodified stock Fedora 44 packages signed by Fedora's official release key (`RPM-GPG-KEY-fedora-44-primary`), so `dnf` enforces `gpgcheck=1` on every package while `repo_gpgcheck=0` is set (Fedora's private key cannot sign our repository metadata). Because metadata is unsigned on that opt-in channel, any compromised mirror or Radicle seed reached while that channel is enabled could serve crafted repodata (such as downgrading to older packages signed by `RPM-GPG-KEY-fedora-44-primary`, crafted `Obsoletes`/`Provides` metadata interacting with `--allowerasing`, or repodata parser DoS). For online Fedora 44 templates, stock `fedora`/`updates` already provide those 7 dependencies with authenticated metalink repodata. Both enabled channels (`virtgpu-lab` in dom0 and `virtgpu-lab-vm` in Fedora 44 templates) enforce both `gpgcheck=1` and `repo_gpgcheck=1`.

Repository mirrors (identical files verified by `SHA256SUMS`; commit hashes differ because GitHub stores the 140.4 MiB `qubes-virtgpu-vm-kernel` RPM via Git LFS while Radicle stores all files as plain Git blobs):

- GitHub: `https://github.com/faycalbaklouti/qubes-virtgpu-rpm` (commit `b67500739476f4032e6ed0231215e4ed6724f9ce`)
- Radicle: `rad:z2oKbtLCdwgWpZMHynqjsjGujsjj9` (commit `89ef84b9d2ca63e2f1e54dd85e9043c078202064`, announced to public seeds including `iris.radicle.network`, `seed.cielago.xyz`, `radicle.jarg.io`, and `radicle.jobby.work`)

Combined public GPG keyring (`/etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab`, SHA-256 `cda36e425a9db9762ef5fe683741cdec5f900ffef950db561d7466c253079121`):

```text
7406 F760 8848 0BD9 E8FA  7D24 BFE7 78D7 F452 0614  Qubes virtio-GPU lab packages (r9/r10-rc5)
DCC9 B959 0A63 C23A A334  D414 D7C2 2BBA 30E4 355C  Qubes virtio-GPU Lab Repo Signing Key (repo metadata and updates)
```

## 1. Download, verify, and reassemble the ISO

GitHub Releases limits each asset to 2 GiB, so the 8.3 GiB ISO is published under prerelease [`virtgpu-test-r10.1-iso`](https://github.com/faycalbaklouti/graphics-virtualization/releases/tag/virtgpu-test-r10.1-iso) as six split parts (`part.00` through `part.05`, each at most 1.5 GiB) alongside `SHA256SUMS.parts`, `Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso.sha256`, `RPM-GPG-KEY-virtgpu-lab`, and `RPM-GPG-KEY-virtgpu-lab.fingerprint`.

Download all nine files listed in `SHA256SUMS.parts` (`part.00` through `part.05`, `Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso.sha256`, `RPM-GPG-KEY-virtgpu-lab`, and `RPM-GPG-KEY-virtgpu-lab.fingerprint`) plus `SHA256SUMS.parts` itself into one directory, verify each file, reassemble the ISO, and check the final SHA-256 and embedded media checksum:

```sh
sha256sum -c SHA256SUMS.parts
cat Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso.part.* > Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso
sha256sum -c Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso.sha256
```

Expected reassembled ISO SHA-256:

```text
f465cbd9f7d85bc8899643cf68f3b919365598a12fc126e6599c324be9cf4e38  Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso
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

On first boot, `qubes-virtgpu-lab-key-import.service` (enabled via `/usr/lib/systemd/system-preset/80-qubes-virtgpu-lab-repo.preset` so administrators can still disable it with `systemctl disable`) imports both lab public keys (`f4520614` and `30e4355c`) into dom0's RPM database once and writes `/var/lib/qubes-virtgpu-lab/.keys-imported` so `qubes-dom0-update` works without a manual `rpmkeys --import`. Because of that marker, future updates never silently import a new key on boot; any future key rotation requires explicit manual `rpmkeys --import`.

## 3. Test live dom0 updates from GitHub and Radicle

The ISO ships `qubes-virtgpu-lab-repo-1.0-5.fc41`, while the published GitHub and Radicle repositories carry `qubes-virtgpu-lab-repo-1.0-6.fc41` (which adds `/usr/share/qubes-virtgpu-lab/UPDATE-CHANNEL.txt`).

Run a signed dom0 update against the custom repository:

```sh
sudo qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab --action=upgrade
rpm -q qubes-virtgpu-lab-repo
cat /usr/share/qubes-virtgpu-lab/UPDATE-CHANNEL.txt
```

`virtgpu-lab.repo` lists GitHub first and four Radicle HTTP seeds as automatic `libdnf5` fallbacks (`baseurl=https://github.com/...,https://iris.radicle.network/...,...`) with `enabled=1`, `priority=10`, `skip_if_unavailable=0`, `gpgcheck=1`, and `repo_gpgcheck=1`.

Pinning and outage note: because `virtgpu-lab` sets `enabled=1` and `priority=10` (stock Qubes repositories default to `priority=99`), ordinary `qubes-dom0-update` runs prefer lab builds of `xen-hypervisor`, `kernel-latest`, `libvirt`, and `qubes-core-dom0` over newer official Qubes security updates (QSBs) until rebased packages publish in `virtgpu-lab`. In addition, `skip_if_unavailable=0` fails closed if GitHub and all four Radicle seeds are unreachable; pass `--disablerepo=virtgpu-lab` to `qubes-dom0-update` to run standard Qubes updates without `virtgpu-lab`.

To pull directly from a Radicle HTTP seed instead of GitHub, edit `baseurl=` in `/etc/yum.repos.d/virtgpu-lab.repo` to the seed URL (do not pass `--setopt=virtgpu-lab.baseurl=...` on the `qubes-dom0-update` command line, because `qubes-dom0-update` forwards `--setopt` to dom0's local `qubes-dom0-cached` DNF call where repo ID `virtgpu-lab` does not exist; ignore the older `--setopt` example inside `/usr/share/qubes-virtgpu-lab/README.txt` and `qubes-virtgpu-rpm/README.md`):

```sh
# In /etc/yum.repos.d/virtgpu-lab.repo, set:
# baseurl=https://iris.radicle.network/raw/z2oKbtLCdwgWpZMHynqjsjGujsjj9/head/r4.3/dom0-fc41/
sudo qubes-dom0-update --clean --disablerepo='*' --enablerepo=virtgpu-lab --action=reinstall qubes-virtgpu-lab-repo
```

Radicle HTTP size limit caveat: `radicle-httpd` on public seeds caps single `/raw/` object responses around 10 MiB and returns HTTP 413 on larger RPMs (11 of the 59 RPMs exceed 10 MiB, including `qubes-virtgpu-vm-kernel` at 140.4 MiB, `kernel-latest-modules` at 94.1 MiB, `xen-hypervisor` at 34.7 MiB, `mesa-vulkan-drivers` at 27.8 MiB, `kernel-latest` at 15.6 MiB, and `mesa-dri-drivers` at 13.9 MiB). Over HTTPS, `libdnf5` fetches small RPMs and signed repodata from either GitHub or Radicle seeds, and fetches >10 MiB RPMs from GitHub. For a complete GitHub-free update mirror including all >10 MiB RPMs, clone the Radicle repository over Git (`rad clone rad:z2oKbtLCdwgWpZMHynqjsjGujsjj9` or `git clone https://iris.radicle.network/z2oKbtLCdwgWpZMHynqjsjGujsjj9.git`), verify `sha256sum --strict -c SHA256SUMS`, and point `baseurl=file:///...` at the local clone.

## 4. Configure a Fedora 44 GPU template and opt in one test qube

Clone `fedora-44-xfce` into a dedicated GPU template and run the shipped dom0 helper script:

```sh
qvm-clone fedora-44-xfce fedora-44-gpu
qubes-virtgpu-setup-template -- fedora-44-gpu
```

The helper verifies that the target qube is a `TemplateVM` or `StandaloneVM` running Fedora 44 (`/etc/os-release` `ID=fedora`, `VERSION_ID=44`), filters untrusted escape characters on `qvm-run`, copies `RPM-GPG-KEY-virtgpu-lab` and `virtgpu-lab-vm.repo` into the template, imports the lab keys, and installs `qubes-virtgpu-lab-vm-repo`, `qubes-virtgpu-test-tools` (`/usr/bin/render-check` and `/usr/bin/vk-nonce-present`), and the native-context `mesa-*-26.2.8-1.fc44.gpuvirtio4` packages over HTTPS with `gpgcheck=1` and `repo_gpgcheck=1`. Run `qubes-virtgpu-setup-template` once on a freshly cloned template, then use `sudo dnf upgrade` inside the template for future updates (re-running the helper on an already-configured template overwrites `/etc/yum.repos.d/virtgpu-lab-vm.repo` without upgrading an older `qubes-virtgpu-lab-vm-repo` RPM). For the opt-in Wayland GUI agent on an online Fedora 44 template, run `sudo dnf install qubes-gui-agent-wayland` inside `fedora-44-gpu` after setup so Fedora's authenticated repositories satisfy dependencies without enabling `virtgpu-lab-agent-deps`; passing `--with-wayland` to the helper enables `virtgpu-lab-agent-deps` (`repo_gpgcheck=0`) across the helper's `dnf install --allowerasing` transaction.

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

On AMD systems where you also want validated AV1/VP9 hardware decode, the optional packages (`qubes-video-host` and `qubes-video-va-radeonsi`) are present in both the ISO's `Packages/` directory and `virtgpu-lab`:

```sh
sudo qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab --action=install qubes-video-host qubes-video-va-radeonsi
```

See `evidence/video-c4b-amd-20261215/` and the `virtgpu-test-r10` guide for AMD validated video decode setup and verification steps.

## 5. Roll back to stock Qubes R4.3.2

Because this ISO is for test machines, the cleanest return to stock Qubes OS R4.3.2 is reinstalling from the official Qubes OS R4.3.2 ISO. On an installed system you can also disable `/etc/yum.repos.d/virtgpu-lab.repo` (`enabled=0`), remove `qubes-virtgpu-lab-repo`, `qubes-virtgpu-dom0`, and `qubes-virtgpu-vm-kernel`, remove BOTH lab GPG keys and the key-import state directory from dom0, and follow the stock package downgrade steps in `evidence/replay-amd-20261216/REPLAY.md`:

```sh
sudo rpm -e gpg-pubkey-f4520614 gpg-pubkey-30e4355c
sudo rm -rf /var/lib/qubes-virtgpu-lab
```

## Verification scope and limits

Clean installation, graphical first-boot setup, automatic GPG key import, live `qubes-dom0-update` from both GitHub and Radicle (`iris.radicle.network`), live Fedora 44 template upgrade (`1.0-2 -> 1.0-3`), and fresh `qubes-virtgpu-setup-template -- fedora-44-gpu-v5` ran end to end in a nested UEFI KVM Qubes OS R4.3.2 virtual machine without a physical GPU attached. The clean-install run installed earlier ISO revision `a9d237e5` (`qubes-virtgpu-lab-repo-1.0-1`), which then upgraded live through `1.0-2 -> 1.0-4 -> 1.0-6` while fixes landed; the final ISO (`f465cbd9...`, carrying `qubes-virtgpu-lab-repo-1.0-5`) passed offline `comps.xml`/`dnf5` resolution (`876` packages), `checkisomd5`, byte-exact UEFI + BIOS + GPT partition 2 ESP parity, both raw UEFI USB-disk boot and legacy BIOS boot checks, 6-part reassembly, and privacy scan (`0` findings), without re-running the full 10-minute Anaconda install a second time.

Not directly exercised live: a second 10-minute Anaconda clean install on `f465cbd9...` (so the rewritten `1.0-5` preset + `StateDirectory=`/`ExecStart=` `qubes-virtgpu-lab-key-import.service` was verified by RPM inspection rather than first-boot execution; clean install ran `1.0-1`'s unit), a non-Fedora-44 `TemplateVM` negative control against `qubes-virtgpu-setup-template` (negative controls tested empty arg, `--bogus`, and AppVM), the `--with-wayland` flag of `qubes-virtgpu-setup-template`, and the three secondary Radicle HTTP seeds (`seed.cielago.xyz`, `radicle.jarg.io`, `radicle.jobby.work`; primary seed `iris.radicle.network` and GitHub were tested live).

Hardware GPU rendering, memory lending (`S01`-`S12`), Wayland GUI agent (`C5`), media-engine refusal (`C4(a)`), and AMD validated video decode (`C4(b)`) were verified separately on bare-metal AMD (`1002:13c0`), Intel Gen9.5 (`8086:3e9a`), and NVIDIA Tesla T4 (`10de:1eb8`) hardware using the exact same byte-identical 56 signed RPMs from `r10-rc5` (recorded in `evidence/live-r10-rc5-amd-20261216/`, `evidence/intel-gen95-20261215/`, and `evidence/nvidia-t4-20261216/`). The testing ISO itself has not been booted on bare-metal physical GPU hardware.

Written with AI assistance: Claude Opus 5.5 built the packages, ISO repack, live verification harnesses, and guide, and Gemini 4 Neon performed independent adversarial reviews recorded in `evidence/testing-iso-r10.1-20261217/REVIEW.md`; all checksums, signatures, and command outputs were verified directly against live runs.
