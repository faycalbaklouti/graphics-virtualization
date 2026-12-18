# Testing ISO and signed update repository for GPU acceleration on Qubes OS R4.3.2 (`r10.2`)

This testing ISO installs Qubes OS R4.3.2 with opt-in GPU acceleration ready to try. After Initial Setup, it creates a GPU template, an example GPU qube and a GPU disposable template. A settings app in dom0 turns GPU features on or off for each qube. Updates come from a signed package repository on GitHub, with a mirror on Radicle.

Install it only on a dedicated test machine. The ISO replaces the Xen hypervisor, the dom0 kernel, libvirt and `qubes-core-dom0` with builds signed by this project's lab keys. None of these patches is merged upstream.

Every other qube keeps its stock settings and gets no GPU access. That covers the sys qubes, vault, default-dvm and every qube you create yourself.

## What the ISO installs

The ISO is built from the official Qubes OS R4.3.2 ISO, whose signature checks out with the Qubes OS Release 4.3 Signing Key. The testing ISO adds these signed dom0 packages:

| Package | Version | What it does |
|---|---|---|
| `xen-hypervisor` | `4.19.6-7.virtgpulab3.fc41` | Xen 4.19.6 with the memory-lending patches for GPU buffers |
| `kernel-latest` | `7.3.7-1.qubes.virtgpulab4.fc41` | dom0 kernel with the lending changes in privcmd and gntdev, and the NVIDIA native-context changes |
| `libvirt` | `10.5.0-3.virtgpulab2~r10rc4.fc41` | Qubes libvirt that passes the virtio GPU to a PVH qube |
| `qubes-core-dom0` | `4.3.53-1.virtgpulab5.fc41` | gives opted-in PVH qubes a virtio GPU and adds the disposable opt-in |
| `qubes-virtgpu-dom0` | `0^20261215.1100-1.r10rc5.virtgpulab1.fc41` | the sandboxed GPU server and frontend that run for each GPU qube |
| `qubes-virtgpu-vm-kernel` | `7.4.0~rc4^next20261127-5.virtgpulab1.fc41` | guest kernel with the virtio-GPU driver, used only by GPU qubes |
| `qubes-video-host` | `0^20261217.0100-1.r10.2.virtgpulab1.fc41` | sandboxed AV1 and VP9 hardware video decoder service |
| `qubes-video-va-radeonsi`, `qubes-video-va-intel` | `25.0.7-1.fc41`, `1.0-1.fc41` | the private AMD and Intel VA-API drivers of that service |
| `qubes-virtgpu-manager` | `1.0-5.fc41` | the GPU & Video Acceleration app and the `qubes-virtgpu-ctl` command |
| `qubes-virtgpu-lab-repo` | `1.0-13.fc41` | repository settings, the two lab keys with their first-boot import, and `qubes-virtgpu-setup-template` |
| `qubes-virtgpu-lab-offline-vm-repo` | `1.0-3.fc41` | signed Fedora 44 GPU packages for offline setup, and the first-boot service |

After Initial Setup, the first-boot service creates three qubes from packages stored on the ISO:

| Qube | Kind | Setup |
|---|---|---|
| `fedora-44-gpu` | template | clone of `fedora-44-xfce` with the GPU build of Mesa (`26.2.8-1.fc44.gpuvirtio4`), the test tools, the guest video tools, the optional Wayland agent and the repository settings |
| `gpu-test` | app qube | GPU on, default net qube, listed in the Qubes menu |
| `default-dvm-gpu` | disposable template | GPU on for its unnamed disposables, listed as `Disposable: default-dvm-gpu` in the Qubes menu |

On an AMD or Intel GPU, first boot also turns on hardware video decoding for `gpu-test` and `default-dvm-gpu`. The Intel decoder is experimental and hasn't been tested with a real Intel GPU. Turn it off in the app unless you want to test it.

## Download and check the ISO

GitHub limits release files to 2 GiB, so the 8.35 GiB ISO comes in six parts. Download these files from the prerelease [`virtgpu-test-r10.2-iso`](https://github.com/faycalbaklouti/graphics-virtualization/releases/tag/virtgpu-test-r10.2-iso) into one folder:

- the six parts, from `.part.00` to `.part.05`
- `Qubes-R4.3.2-virtgpu-r10.2-testing-x86_64.iso.sha256`
- `RPM-GPG-KEY-virtgpu-lab` and `RPM-GPG-KEY-virtgpu-lab.fingerprint`
- `SHA256SUMS.parts`

Then check the parts, join them and check the result:

```sh
sha256sum -c SHA256SUMS.parts
cat Qubes-R4.3.2-virtgpu-r10.2-testing-x86_64.iso.part.* > Qubes-R4.3.2-virtgpu-r10.2-testing-x86_64.iso
sha256sum -c Qubes-R4.3.2-virtgpu-r10.2-testing-x86_64.iso.sha256
```

Every line must end in `OK`. The joined ISO has this SHA-256:

```text
b7aa4dc1863eab3b493378b5384e80dc0a663f9206978ec4f2ea1082d741caa4  Qubes-R4.3.2-virtgpu-r10.2-testing-x86_64.iso
```

The keyring holds the two lab keys. `gpg --show-keys RPM-GPG-KEY-virtgpu-lab` should show these fingerprints:

```text
7406 F760 8848 0BD9 E8FA  7D24 BFE7 78D7 F452 0614  Qubes virtio-GPU lab packages (r9 off-host)
DCC9 B959 0A63 C23A A334  D414 D7C2 2BBA 30E4 355C  Qubes virtio-GPU Lab Repo Signing Key
```

The image is about 9 GB, so it needs a USB stick of at least 16 GB. Replace `/dev/sdX` with the stick and check it twice, because `dd` overwrites whatever it gets:

```sh
sudo dd if=Qubes-R4.3.2-virtgpu-r10.2-testing-x86_64.iso of=/dev/sdX bs=1M status=progress conv=fsync
```

If your system has `checkisomd5`, it can also check the ISO file before you write it.

## Install and first boot

Boot the test machine from the stick in UEFI or legacy BIOS mode. Both modes show the same menu, and its default entry, "Test media and install Qubes OS R4.3.2 (virtgpu-lab r10.2 testing)", checks the stick before the installer starts. Install as usual, then go through Initial Setup.

The ISO adds no automatic install script. Stock Qubes OS can still run an OEM install, but only when a separate disk labelled `QUBES_OEM` is attached.

On first boot, two one-shot services run by themselves:

1. `qubes-virtgpu-lab-key-import.service` imports the two lab keys into the dom0 RPM database once and leaves a stamp file, so it doesn't run again.
2. `qubes-virtgpu-firstboot-examples.service` runs after Initial Setup. It builds the three GPU qubes from the packages on the ISO, without downloading anything, and adds their menu entries for your desktop user. If the fedora-44-xfce template or sys-firewall is missing, it does nothing and tries again on the next boot.

The second service can take a while. In the test virtual machine, the test harness gave it 15 minutes after Initial Setup and stopped that boot while dnf was still installing packages. The service leaves no stamp until it succeeds, so it ran again on the next boot and finished there. The "Setup / Repair Example Qubes" button in the app runs the same setup by hand.

## Turn GPU features on and off

Open GPU & Video Acceleration from the Qubes menu, or run `qubes-virtgpu-manager` in a dom0 terminal. Its window shows the GPU that dom0 found, its driver and how many hardware video slots are in use. Each qube has three switches: GPU 3D, HW Video and Wayland.

Changes take effect the next time the qube starts. The GPU switch works only for PVH qubes.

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

A qube with GPU access can try to attack the host GPU driver. These qubes hold your network, your secrets or your updates, so the app keeps them off.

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

When dom0 blames a qube for a GPU hang, it blocks that qube from the GPU. The qube then starts without the GPU until you press Unblock in the app or run `qubes-virtgpu-ctl unblock`.

## Disposables

Unnamed disposables started from `default-dvm-gpu` get the GPU, and hardware video decoding when the template has it on. Named disposables, disposables that aren't PVH, clones and restored backups get nothing. Only dom0 can set these features, so a qube can't opt itself in.

## Try it out

Start `gpu-test` and open GPU Acceleration Check from its menu, or run `qubes-virtgpu-check` there. The check tests OpenGL and Vulkan on the GPU. When video decoding is on, it also decodes AV1 and VP9 test streams on `/dev/video0` and compares every picture with the reference. It exits with an error if any enabled check fails. A disposable from `Disposable: default-dvm-gpu` runs the same check.

Install test apps in the template, then restart the qubes that use it:

```sh
# in a terminal of fedora-44-gpu
sudo dnf install alacritty glmark2 vulkan-tools supertuxkart
# then in dom0
qvm-shutdown --wait fedora-44-gpu
```

Firefox comes with the template. A policy file there turns on WebRender and WebGL, and a profile script sets `MOZ_X11_EGL=1` in qubes that have a GPU render node. Under Wayland it also sets `MOZ_ENABLE_WAYLAND=1`. VSCodium isn't in Fedora, so get it from the RPM repository of the VSCodium project if you want to test an Electron app.

Hardware video decoding shows up in the qube as `/dev/video0`. So far only the check tool uses it. Browsers need VA-API, and nothing connects VA-API to `/dev/video0` yet.

## Updates from GitHub and Radicle

The ISO ships version 1.0-13 of `qubes-virtgpu-lab-repo`, and the live repository has 1.0-14, which adds one text file. Try a signed dom0 update:

```sh
sudo qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab --action=upgrade
rpm -q qubes-virtgpu-lab-repo
cat /usr/share/qubes-virtgpu-lab/UPDATE-CHANNEL.txt
```

The download goes through the update qube, and dnf checks both the package signatures and the signed repository metadata. Templates update the usual way, with `sudo dnf upgrade` in `fedora-44-gpu` or with the Qubes update tool.

This repository holds back official updates. It sets `priority=10`, so dnf prefers its builds of Xen, the dom0 kernel, libvirt and `qubes-core-dom0` over newer official ones. An official Qubes security fix for any of them reaches this machine only after this project publishes a signed rebuild.

Both enabled channels also fail closed. If neither GitHub nor a Radicle seed in the list answers, the update stops. To run normal Qubes updates without it, add `--disablerepo=virtgpu-lab` to `qubes-dom0-update`.

To test the Radicle mirror alone, set the `baseurl=` line in `/etc/yum.repos.d/virtgpu-lab.repo` to a Radicle seed and reinstall the package:

```sh
# baseurl=https://iris.radicle.network/raw/z2oKbtLCdwgWpZMHynqjsjGujsjj9/head/r4.3/dom0-fc41/
sudo qubes-dom0-update --clean --disablerepo='*' --enablerepo=virtgpu-lab --action=reinstall qubes-virtgpu-lab-repo
```

Edit the file instead of passing the address with `--setopt`. The tool forwards that option to the local dom0 step, where this repository doesn't exist.

Public Radicle seeds serve single files of up to about 10 MiB over HTTPS, and 12 of the 63 packages are larger. Metadata and small packages load from either mirror, but the large packages come from GitHub. A git clone from Radicle gets everything:

```sh
git -c http.version=HTTP/1.1 clone https://iris.radicle.network/z2oKbtLCdwgWpZMHynqjsjGujsjj9.git qubes-virtgpu-rpm
cd qubes-virtgpu-rpm
sha256sum --strict -c SHA256SUMS
```

The test clone matched all 89 checksum entries. Its first try over HTTP/2 failed when the seed reset the stream, so the test uses HTTP/1.1.

| Mirror | Address | Commit tested |
|---|---|---|
| GitHub | https://github.com/faycalbaklouti/qubes-virtgpu-rpm | `ce3358664356c04d33e596d98a4debab0cc44dbe` |
| Radicle | `rad:z2oKbtLCdwgWpZMHynqjsjGujsjj9` | `7c61cb47c39772a1d58d4b2ddf5ab4f6e7b3305a` |

Both mirrors carry the same files. The commit hashes differ because GitHub stores the guest kernel package, its one file over 100 MB, in Git LFS.

| Channel | Packages | Default |
|---|---|---|
| `r4.3/dom0-fc41/` | 39 signed dom0 packages | on, package and metadata signatures checked |
| `r4.3/vm-fc44/` | 17 signed Fedora 44 template packages | on, package and metadata signatures checked |
| `r4.3/fedora-fc44-agent-deps/` | 7 unmodified Fedora 44 packages for the Wayland agent | off, package signatures checked with the Fedora 44 key, metadata unsigned |

## GPU support by vendor

| Vendor | 3D (OpenGL and Vulkan) | Hardware video decoding |
|---|---|---|
| AMD (`amdgpu`) | tested on bare metal with one GPU, the integrated Radeon of a Ryzen 7 9700X (`1002:13c0`) | AV1 and VP9, tested on the same GPU |
| Intel (`i915`, `xe`) | tested on bare metal with a Gen9.5 UHD Graphics P630 (`8086:3e9a`) using `r10-rc5`, Gen12 and newer untested | experimental, with unit, corpus and fuzz tests only, never run on Intel hardware |
| NVIDIA (`nouveau`) | tested on bare metal with a Tesla T4 (`10de:1eb8`) using `r10-rc5` | not in dom0, because `nouveau` has no NVDEC decoding on Turing and newer and proprietary NVIDIA drivers never run in dom0 |

For NVIDIA video decoding, NVIDIA Passthrough in the app gives one dedicated HVM qube the whole GPU. The same helper runs as `qubes-virtgpu-ctl nvidia-passthrough`. It accepts only a detected NVIDIA display device that doesn't show the dom0 boot display. It refuses disposables, sets `maxmem` to 0 and undoes its changes if the attach fails.

On the Tesla T4, a passthrough qube with NVIDIA's own driver drew the Vulkan test images, set up by hand before this helper existed. The helper itself has unit tests only, and video decoding in a passthrough qube hasn't been tested.

## Go back to stock Qubes OS

Reinstall from the official Qubes OS R4.3.2 ISO. It's the clean way back from a test machine.

Removing the packages by hand hasn't been tested on a system installed from this ISO. Section 6 of the r10 guide did it for the r10 packages, and the replay in [`evidence/replay-amd-20261216/REPLAY.md`](../evidence/replay-amd-20261216/REPLAY.md) shows each step. It turns GPU features off, removes the lab-only packages and syncs back to the stock Qubes packages. Then it boots the stock kernel and removes the lab kernel, the repository and the lab keys.

On this ISO, the app, the Intel video driver, the offline bundle and the three example qubes come on top of that. The last step also removes the stamp directory of the first-boot services:

```sh
sudo rpm -e gpg-pubkey-f4520614 gpg-pubkey-30e4355c
sudo rm -rf /var/lib/qubes-virtgpu-lab
```

## What was tested

The clean install from this ISO ran in a nested UEFI KVM virtual machine without a GPU. First boot created the three qubes and their menu entries for the desktop user. Every other qube stayed without GPU access, and live updates from GitHub and Radicle installed and verified.

The GPU tests ran on bare-metal AMD, on an existing R4.3.2 install upgraded from the live repository. They ran before the fixes from the first review, on earlier builds: the screenshots show manager 1.0-4, and the template still had Mesa `amdvirtio2` instead of the shipped `gpuvirtio4`. The disposable test also used the earlier `qubes-core-dom0`, without the checks that `virtgpulab5` adds for named and non-PVH disposables.

On that machine, `gpu-test` and an unnamed disposable both drew with OpenGL and Vulkan on the GPU and decoded AV1 and VP9 bit for bit. With KSM off, the glmark2 2023.01 benchmark scored 1108 at 640x480 over three scenes, and its build scene ran at 1,200 FPS (score 1199) at 480x360. Screenshots show the app, Alacritty with vkcube and glmark2, Firefox with a WebGL2 page, VSCodium, SuperTuxKart and the disposable.

Not tested: this ISO on a machine with a GPU, Intel video decoding with a real Intel GPU, the NVIDIA passthrough helper, manual removal, and the Radicle seeds other than `iris.radicle.network`. The manager 1.0-5 changes have unit tests but no new screenshots. Results, logs and screenshots: [`evidence/testing-iso-r10.2-20261218/`](../evidence/testing-iso-r10.2-20261218/README.md).

Written with AI assistance: Gemini 4 Neon and Claude Opus 5.5 built and tested the release, Claude Opus 5.5 wrote this guide, and Gemini 4 Neon ran both reviews.
