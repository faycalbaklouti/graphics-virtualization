# Testing ISO and signed update repository for GPU acceleration on Qubes OS R4.3.2 (`r11`)

This testing ISO installs Qubes OS R4.3.2 with opt-in GPU acceleration ready to try. After Initial Setup, it creates a GPU template, an example GPU qube and a GPU disposable template. A settings app in dom0 turns GPU features on or off for each qube. Updates come from a signed package repository on GitHub, with a mirror on Radicle.

Install it only on a dedicated test machine. The ISO replaces the Xen hypervisor, the dom0 kernel, libvirt, `qubes-core-dom0` and the Qubes GUI daemon with builds signed by this project's lab keys. None of these patches is merged upstream.

Every other qube keeps its stock settings and gets no GPU access. That covers the sys qubes, vault, default-dvm and every qube you create yourself.

## What changed since `r10.2`

- The GPU server runs the AMD, Intel and NVIDIA native contexts in Rust and no longer links virglrenderer.
- GPU windows reach the dom0 X server without a CPU copy, through GUI protocol 1.10 and DRI3. This is the default, and it doesn't need the Wayland agent.
- When the kernel blames a qube for a GPU hang, dom0 blocks only that qube, even when other GPU qubes run on the same GPU.
- A separate GPU driver domain, `sys-gpu`, can be set up as an opt-in. It doesn't render yet (see below).
- Repository metadata is signed on every channel, and the ISO and its checksum files carry PGP signatures.
- `qubes-virtgpu-ctl check-upstream` and a daily timer warn when official Qubes security updates are waiting behind the lab builds.

## What the ISO installs

The ISO is built from the official Qubes OS R4.3.2 ISO, whose signature checks out with the Qubes OS Release 4.3 Signing Key. The testing ISO adds these signed dom0 packages:

| Package | Version | What it does |
|---|---|---|
| `xen-hypervisor` | `4.19.6-9.virtgpulab4.fc41` | Xen 4.19.6 with the memory-lending patches for GPU buffers, including lending from a driver domain |
| `kernel-latest` | `7.3.7-2.qubes.virtgpulab5.fc41` | dom0 kernel with the lending changes in privcmd and gntdev and the GPU hang blame changes |
| `libvirt` | `10.5.0-3.virtgpulab4.fc41` | Qubes libvirt that passes the virtio GPU to a PVH qube |
| `qubes-core-dom0` | `4.3.53-1.virtgpulab6.fc41` | gives opted-in PVH qubes a virtio GPU, adds the disposable opt-in and the GPU backend domain setting |
| `qubes-gui-daemon`, `qubes-gui-dom0` | `4.4.0-2.t2zc2` | GUI daemon that imports GPU buffers with DRI3 |
| `qubes-virtgpu-dom0` | `0^20261221.0728-1.r11.virtgpulab1.fc41` | the sandboxed Rust GPU server and frontend that run for each GPU qube |
| `qubes-virtgpu-vm-kernel` | `7.4.0~rc4^next20261127-6.virtgpulab1.fc41` | guest kernel with the virtio-GPU driver, used only by GPU qubes |
| `qubes-video-host` | `0^20261218.1800-1.r11.virtgpulab1.fc41` | sandboxed AV1 and VP9 hardware video decoder service |
| `qubes-video-va-radeonsi`, `qubes-video-va-intel` | `25.0.7-2.fc41`, `1.0-2.fc41` | the private AMD and Intel VA-API drivers of that service |
| `qubes-virtgpu-manager` | `1.1-4.fc41` | the GPU & Video Acceleration app and the `qubes-virtgpu-ctl` command |
| `qubes-virtgpu-lab-repo` | `1.0-19.fc41` on the ISO, `1.0-20.fc41` after the first online update | repository settings, the two lab keys with their first-boot import, and `qubes-virtgpu-setup-template` |
| `qubes-virtgpu-lab-offline-vm-repo` | `1.0-4.fc41` | signed Fedora 44 GPU packages for offline setup, and the first-boot service |

The CI-only software renderer package, `qubes-virtgpu-ci-llvmpipe`, is not on the ISO.

After Initial Setup, the first-boot service creates three qubes from packages stored on the ISO:

| Qube | Kind | Setup |
|---|---|---|
| `fedora-44-gpu` | template | clone of `fedora-44-xfce` with the GPU build of Mesa (`26.2.8-1.fc44.gpuvirtio4`), the zero-copy GUI agent, the test tools, the guest video tools and the repository settings |
| `gpu-test` | app qube | GPU on, default net qube, listed in the Qubes menu |
| `default-dvm-gpu` | disposable template | GPU on for its unnamed disposables, listed as `Disposable: default-dvm-gpu` in the Qubes menu |

On an AMD GPU, first boot also turns on hardware video decoding for `gpu-test` and `default-dvm-gpu`. The Intel decoder is off by default because it hasn't run on Intel hardware yet.

## Download and check the ISO

GitHub limits release files to 2 GiB, so the ISO comes in six parts. Download these files from the prerelease [`virtgpu-test-r11-iso`](https://github.com/faycalbaklouti/graphics-virtualization/releases/tag/virtgpu-test-r11-iso) into one folder:

- the six parts, from `.part.00` to `.part.05`
- `SHA256SUMS.parts` and `SHA256SUMS.parts.asc`
- `Qubes-R4.3.2-virtgpu-r11-testing-x86_64.iso.sha256` and its `.asc`
- `Qubes-R4.3.2-virtgpu-r11-testing-x86_64.iso.asc`
- `RPM-GPG-KEY-virtgpu-lab` and `RPM-GPG-KEY-virtgpu-lab.fingerprint`

Check the keys first. `gpg --show-keys RPM-GPG-KEY-virtgpu-lab` should show these fingerprints:

```text
7406 F760 8848 0BD9 E8FA  7D24 BFE7 78D7 F452 0614  Qubes virtio-GPU lab packages (r9/r10-rc5)
DCC9 B959 0A63 C23A A334  D414 D7C2 2BBA 30E4 355C  Qubes virtio-GPU Lab Repo Signing Key (repo metadata and updates)
```

Then import them into a separate keyring, check the signatures, check the parts, join them and check the result:

```sh
mkdir -m 700 gnupg-virtgpu
gpg --homedir gnupg-virtgpu --import RPM-GPG-KEY-virtgpu-lab
gpg --homedir gnupg-virtgpu --verify SHA256SUMS.parts.asc SHA256SUMS.parts
gpg --homedir gnupg-virtgpu --verify Qubes-R4.3.2-virtgpu-r11-testing-x86_64.iso.sha256.asc Qubes-R4.3.2-virtgpu-r11-testing-x86_64.iso.sha256
sha256sum -c SHA256SUMS.parts
cat Qubes-R4.3.2-virtgpu-r11-testing-x86_64.iso.part.* > Qubes-R4.3.2-virtgpu-r11-testing-x86_64.iso
sha256sum -c Qubes-R4.3.2-virtgpu-r11-testing-x86_64.iso.sha256
gpg --homedir gnupg-virtgpu --verify Qubes-R4.3.2-virtgpu-r11-testing-x86_64.iso.asc Qubes-R4.3.2-virtgpu-r11-testing-x86_64.iso
```

Each `gpg --verify` must report a good signature from the lab signing key `30E4355C`, and every `sha256sum` line must end in `OK`. The joined ISO is 8,965,079,040 bytes with this SHA-256:

```text
3326554568b210555c51f4c276cb63f4971482ddcd840752b023334d9ad650a8  Qubes-R4.3.2-virtgpu-r11-testing-x86_64.iso
```

The image needs a USB stick of at least 16 GB. Replace `/dev/sdX` with the stick and check it twice, because `dd` overwrites whatever it gets:

```sh
sudo dd if=Qubes-R4.3.2-virtgpu-r11-testing-x86_64.iso of=/dev/sdX bs=1M status=progress conv=fsync
```

## Install and first boot

Boot the test machine from the stick in UEFI or legacy BIOS mode. Both modes show the same menu, and its default entry checks the stick before the installer starts. Install as usual, then go through Initial Setup.

The ISO adds no automatic install script. Stock Qubes OS can still run an OEM install, but only when a separate disk labelled `QUBES_OEM` is attached.

On first boot, two one-shot services run by themselves:

1. `qubes-virtgpu-lab-key-import.service` imports the two lab keys into the dom0 RPM database once and leaves a stamp file, so it doesn't run again.
2. `qubes-virtgpu-firstboot-examples.service` runs after Initial Setup. It builds the three GPU qubes from the packages on the ISO, without downloading anything, and adds their menu entries for your desktop user. If the fedora-44-xfce template or sys-firewall is missing, it does nothing and tries again on the next boot.

The second service can take a while. It leaves no stamp until it succeeds, so an interrupted run starts again on the next boot. The "Setup / Repair Example Qubes" button in the app runs the same setup by hand.

## Turn GPU features on and off

Open GPU & Video Acceleration from the Qubes menu, or run `qubes-virtgpu-manager` in a dom0 terminal. Its window shows the GPU that dom0 found, its driver, how many hardware video slots are in use, and whether the check for official security updates has run. Each qube has three switches: GPU 3D, HW Video and Wayland.

Changes take effect the next time the qube starts. The GPU switch works only for PVH qubes.

GPU windows use the zero-copy X11 path by default, set by the qube feature `gui-allow-gpu-buffers=1`. Dom0 imports the qube's GPU buffer with DRI3 and the GUI daemon makes no CPU copy. Leave the Wayland switch off unless you want to test the experimental agent. With Wayland on, frames are copied as before, because the dom0 side of a Wayland import waits on Qubes' own dom0 Wayland work.

Some switches open a warning before they change anything:

| Switch | What the warning says |
|---|---|
| GPU 3D on a sensitive qube | the qube gets access to the host GPU driver and firmware attack surface |
| HW Video | dom0 runs a sandboxed decoder that checks AV1 and VP9 data before the dom0 VA-API driver sees it, which still adds driver attack surface, and at most 2 qubes decode at once by default |
| Wayland | a Wayland compositor runs inside the qube, dom0 parses no Wayland, and the agent is a testing component that may change window or clipboard behavior |
| NVIDIA Passthrough | one HVM qube gets the whole NVIDIA GPU, no other qube can use it, and a GPU without PCIe FLR needs `no-strict-reset=true` |

Sensitive qubes are hidden until you tick "Sensitive qubes", and changing one shows an extra warning first. The app counts these as sensitive:

- dom0, templates, the sys qubes, vault and default-dvm
- Whonix qubes, qubes that provide network, and the update proxy
- the qubes set as the default disposable, update, clock or management qube

The same controls work on the command line:

```sh
qubes-virtgpu-ctl status
qubes-virtgpu-ctl list --all
qubes-virtgpu-ctl enable QUBE --video --wayland
qubes-virtgpu-ctl disable QUBE
qubes-virtgpu-ctl unblock QUBE
qubes-virtgpu-ctl setup-examples
```

Turning off the last GPU feature of a qube restores its kernel setting: the kernel it had before, or the default kernel if it used the default.

When the kernel blames a qube for a GPU hang, dom0 stops that qube's GPU server and blocks the qube from the GPU. Other GPU qubes keep running. The blocked qube then starts without the GPU until you press Unblock in the app or run `qubes-virtgpu-ctl unblock`.

## Disposables

Unnamed disposables started from `default-dvm-gpu` get the GPU, and hardware video decoding when the template has it on. Named disposables, disposables that aren't PVH, clones and restored backups get nothing. Only dom0 can set these features, so a qube can't opt itself in.

## GPU driver domain (`sys-gpu`, opt-in, doesn't render yet)

By default, the GPU driver and the GPU servers run in dom0. `r11` adds the parts that move them into a separate qube, `sys-gpu`, which gets the GPU by PCI passthrough. Dom0 then loads no GPU driver. This setup is off unless you run it:

```sh
sudo qubes-virtgpu-ctl setup-sys-gpu --set-default
```

It keeps the GPU driver off in dom0's boot settings, hides the GPU from dom0, creates `sys-gpu` from a template with `qubes-virtgpu-driver-domain` 1.0-3, and makes `sys-gpu` the GPU backend of the GPU qubes. Reboot afterwards.

On the AMD test machine, dom0 came up with no GPU driver loaded and `sys-gpu` booted with the GPU and the Xen devices it needs. No render node appeared inside it. The integrated GPU has no option ROM inside an HVM qube, and that is still the blocker. That machine ran the earlier libvirt `virtgpulab3` and `qubes-virtgpu-driver-domain` `1.0-2`: a GPU qube backed by `sys-gpu` failed at a libvirt check that refused a non-empty `video-decode` setting, and `/proc/xen` wasn't mounted. This ISO ships `virtgpulab4` and `1.0-3` with unit-tested fixes for both, not yet run on hardware. A discrete GPU wasn't tested, so try `sys-gpu` only if you want to help debug it. Undoing it by hand hasn't been tested; reinstalling is the clean way back.

## Security updates

This repository holds back official updates. It sets `priority=10`, so dnf prefers its builds of Xen, the dom0 kernel, libvirt and `qubes-core-dom0` over newer official ones. An official Qubes security fix for any of them reaches this machine only after this project publishes a signed rebuild.

To see what is waiting, run:

```sh
sudo qubes-virtgpu-ctl check-upstream
```

It runs `qubes-dom0-update` against the official Qubes repositories, through the update qube, and reports newer versions of the held-back packages. `qubes-virtgpu-upstream-check.timer` runs the same check once a day, and the app and `qubes-virtgpu-ctl status` show the result. If the check fails, for example because the update qube isn't running, they say so instead of reporting that nothing is waiting.

To run normal Qubes updates without the lab repository, add `--disablerepo=virtgpu-lab` to `qubes-dom0-update`.

## Try it out

Start `gpu-test` and open GPU Acceleration Check from its menu, or run `qubes-virtgpu-check` there. The check tests OpenGL and Vulkan on the GPU. When video decoding is on, it also decodes AV1 and VP9 test streams on `/dev/video0` and compares every picture with the reference. It exits with an error if any enabled check fails. A disposable from `Disposable: default-dvm-gpu` runs the same check.

Install test apps in the template, then restart the qubes that use it:

```sh
# in a terminal of fedora-44-gpu
sudo dnf install alacritty glmark2 vulkan-tools supertuxkart
# then in dom0
qvm-shutdown --wait fedora-44-gpu
```

Firefox comes with the template, with WebRender and WebGL on in qubes that have a GPU render node. Hardware video decoding shows up in the qube as `/dev/video0`. So far only the check tool uses it. Browsers need VA-API, and nothing connects VA-API to `/dev/video0` yet.

## Updates from GitHub and Radicle

Try a signed dom0 update:

```sh
sudo qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab --action=upgrade
rpm -q qubes-virtgpu-lab-repo
```

The download goes through the update qube. dnf checks the package signatures and the signed repository metadata (`repo_gpgcheck=1`) on every channel, including the Fedora 44 dependencies of the Wayland agent. Templates update the usual way, with `sudo dnf upgrade` in `fedora-44-gpu` or with the Qubes update tool.

Both mirrors fail closed. If neither GitHub nor a Radicle seed in the list answers, the update stops.

To test the Radicle mirror alone, set the `baseurl=` line in `/etc/yum.repos.d/virtgpu-lab.repo` to a Radicle seed and reinstall the package:

```sh
# baseurl=https://iris.radicle.network/raw/z2oKbtLCdwgWpZMHynqjsjGujsjj9/head/r4.3/dom0-fc41/
sudo qubes-dom0-update --clean --disablerepo='*' --enablerepo=virtgpu-lab --action=reinstall qubes-virtgpu-lab-repo
```

Edit the file instead of passing the address with `--setopt`. The tool forwards that option to the local dom0 step, where this repository doesn't exist.

Public Radicle seeds serve single files of up to about 10 MiB over HTTPS, so the large packages come from GitHub. A git clone from Radicle gets everything:

```sh
git -c http.version=HTTP/1.1 clone https://iris.radicle.network/z2oKbtLCdwgWpZMHynqjsjGujsjj9.git qubes-virtgpu-rpm
cd qubes-virtgpu-rpm
sha256sum --strict -c SHA256SUMS
```

| Mirror | Address | Commit tested |
|---|---|---|
| GitHub | https://github.com/faycalbaklouti/qubes-virtgpu-rpm | `7afd5654bd037ffebfd968643e24d400a4f96cf9` |
| Radicle | `rad:z2oKbtLCdwgWpZMHynqjsjGujsjj9` | `cbdd2ba8361d558c57a42165638ca4fcdd94d183` |

Both mirrors carry the same files. The commit hashes differ because GitHub stores its files over 100 MB in Git LFS.

## GPU support by vendor

| Vendor | 3D (OpenGL and Vulkan) | Hardware video decoding |
|---|---|---|
| AMD (`amdgpu`) | `r11` tested on bare metal with one GPU, the integrated Radeon of a Ryzen 7 9700X (`1002:13c0`) | AV1 and VP9, tested on the same GPU |
| Intel (`i915`, `xe`) | `r11` built and unit-tested, not run on hardware; `r10-rc5` ran on a Gen9.5 UHD Graphics P630 (`8086:3e9a`) | off by default, unit, corpus and fuzz tests only, never run on Intel hardware |
| NVIDIA (`nouveau`) | `r11` built and unit-tested, not run on hardware; `r10-rc5` ran on a Tesla T4 (`10de:1eb8`) | not in dom0, because `nouveau` has no NVDEC decoding on Turing and newer and proprietary NVIDIA drivers never run in dom0 |

For NVIDIA video decoding, NVIDIA Passthrough in the app gives one dedicated HVM qube the whole GPU. The same helper runs as `qubes-virtgpu-ctl nvidia-passthrough`. It has unit tests only.

## Go back to stock Qubes OS

Reinstall from the official Qubes OS R4.3.2 ISO. It's the clean way back from a test machine.

To go back for one qube, turn its GPU features off in the app or with `qubes-virtgpu-ctl disable QUBE`. The clean-install test did this and turned the features on again. Removing the packages by hand hasn't been tested on a system installed from this ISO. The r10 removal steps in [`evidence/replay-amd-20261216/REPLAY.md`](../evidence/replay-amd-20261216/REPLAY.md) show the order. On this ISO, also remove the lab keys and the stamp directory of the first-boot services:

```sh
sudo rpm -e gpg-pubkey-f4520614 gpg-pubkey-30e4355c
sudo rm -rf /var/lib/qubes-virtgpu-lab
```

## What was tested

The clean install from this ISO ran in a nested UEFI KVM virtual machine without a GPU. First boot imported the keys and created the three qubes and their menu entries for the desktop user. The template had the zero-copy GUI agent and no Wayland agent, no sensitive qube got the GPU, and turning a qube's features off and on again worked. Live updates from GitHub and Radicle installed with good signatures. Records: [`evidence/testing-iso-r11-20261221/`](../evidence/testing-iso-r11-20261221/e2e-r11/logs/clean-install-firstboot-and-updates.txt).

The GPU tests ran on bare-metal AMD with KSM off, on the `r11` dom0 packages before the last fixes (libvirt `virtgpulab3`, `qubes-virtgpu-driver-domain` `1.0-2`, `qubes-virtgpu-manager` `1.1-2`): OpenGL and Vulkan through the Rust server, zero-copy windows, GPU hang blame with two GPU qubes, AV1 and VP9 decoding, memory lending, and the `sys-gpu` boot. Results and screenshots: [`evidence/live-r11-amd-20261221/`](../evidence/live-r11-amd-20261221/README.md).

Not tested: this ISO on a machine with a GPU, `r11` on Intel or NVIDIA hardware, a rendering `sys-gpu`, the NVIDIA passthrough helper, manual removal, and Radicle seeds other than `iris.radicle.network`.

Written with AI assistance: the release was built and tested by AI agents, Claude Opus 5.5 wrote this guide, and the packages were reviewed by Gemini 4 Neon, Gemini 4 Carbon and GPT 6.3 Astra.
