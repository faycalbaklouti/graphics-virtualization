# Testing ISO for GPU acceleration on Qubes OS R4.3.2 (`virtgpu-test-r10.2-iso`)

This prerelease installs Qubes OS R4.3.2 with opt-in GPU acceleration ready to try. After Initial Setup, it creates a GPU template, an example GPU qube and a GPU disposable template. A settings app turns GPU features on or off for each qube, and updates come from a signed package repository on GitHub and Radicle.

Use it only on a dedicated test machine. It replaces the Xen hypervisor, the dom0 kernel, libvirt and `qubes-core-dom0` with builds signed by this project's lab keys. Its update repository also holds back official updates of those packages.

## Download and check

GitHub limits release files to 2 GiB, so the 8.35 GiB ISO comes in six parts. Download the nine files listed in `SHA256SUMS.parts` and `SHA256SUMS.parts` itself, then run:

```sh
sha256sum -c SHA256SUMS.parts
cat Qubes-R4.3.2-virtgpu-r10.2-testing-x86_64.iso.part.* > Qubes-R4.3.2-virtgpu-r10.2-testing-x86_64.iso
sha256sum -c Qubes-R4.3.2-virtgpu-r10.2-testing-x86_64.iso.sha256
```

The joined ISO must have this SHA-256:

```text
b7aa4dc1863eab3b493378b5384e80dc0a663f9206978ec4f2ea1082d741caa4  Qubes-R4.3.2-virtgpu-r10.2-testing-x86_64.iso
```

The ISO boots in UEFI and legacy BIOS mode into the normal Qubes installer, with a media check as the default entry. It adds no automatic install script, SSH key or lab account.

## What's new

- First boot builds the template `fedora-44-gpu` from packages on the ISO, without downloading anything. On it, it creates the app qube `gpu-test` and the disposable template `default-dvm-gpu`, with menu entries for your desktop user. Every other qube keeps its stock settings and gets no GPU.
- Unnamed disposables from `default-dvm-gpu` get the GPU, and video decoding when the template has it. Named disposables, clones and restored backups get nothing, and only dom0 can set these features. The rules live in `qubes-core-dom0` 4.3.53-1.virtgpulab5.
- The GPU & Video Acceleration app (`qubes-virtgpu-manager` 1.0-5) turns GPU 3D, hardware video decoding and the Wayland agent on or off for each qube. The `qubes-virtgpu-ctl` command does the same from a terminal.
- The app warns before each feature that has a security trade-off. It hides sensitive qubes such as the sys qubes and vault until you ask for them.
- Turning GPU features off restores the kernel setting of the qube. A qube that dom0 blocked after a GPU hang gets an Unblock button.
- Hardware video decoding now picks its decoder by GPU driver. AMD decodes AV1 and VP9, tested on bare metal. Intel has an experimental decoder that hasn't run on Intel hardware.
- NVIDIA gets no video decoding in dom0, because `nouveau` has no NVDEC decoding for Turing and newer GPUs. The app can set up a dedicated HVM passthrough qube for NVIDIA instead.
- A GPU Acceleration Check menu entry tests OpenGL, Vulkan and, when it's on, video decoding, and fails if any of them fails. In `fedora-44-gpu`, Firefox gets WebRender and WebGL turned on.

## Package repository

| Mirror | Address | Commit |
|---|---|---|
| GitHub | https://github.com/faycalbaklouti/qubes-virtgpu-rpm | `ce3358664356c04d33e596d98a4debab0cc44dbe` |
| Radicle | `rad:z2oKbtLCdwgWpZMHynqjsjGujsjj9` | `7c61cb47c39772a1d58d4b2ddf5ab4f6e7b3305a` |

The repository holds 63 packages: 39 for dom0, 17 for Fedora 44 templates and 7 unmodified Fedora 44 packages for the Wayland agent. The dom0 and template channels are on by default, and dnf checks both their package signatures and their signed metadata. The channel of Fedora packages is off by default.

The keyring `RPM-GPG-KEY-virtgpu-lab` has SHA-256 `cda36e425a9db9762ef5fe683741cdec5f900ffef950db561d7466c253079121` and holds two keys:

```text
7406 F760 8848 0BD9 E8FA  7D24 BFE7 78D7 F452 0614  Qubes virtio-GPU lab packages (r9 off-host)
DCC9 B959 0A63 C23A A334  D414 D7C2 2BBA 30E4 355C  Qubes virtio-GPU Lab Repo Signing Key
```

The repository sets `priority=10`, so dnf prefers its Xen, kernel, libvirt and `qubes-core-dom0` builds over newer official ones. An official security fix for any of these reaches a test machine only after this project publishes a signed rebuild. Add `--disablerepo=virtgpu-lab` to `qubes-dom0-update` to run normal Qubes updates without it.

Radicle seeds serve files of up to about 10 MiB over HTTPS, and 12 of the 63 packages are larger. Those come from GitHub, or from a git clone of the Radicle repository.

## What was tested

In a nested UEFI KVM virtual machine without a GPU, a clean install from this ISO passed its first boot. It created the three GPU qubes with their menu entries and gave no GPU to any other qube. Live updates then installed from GitHub and from Radicle and verified with `rpm -V`.

On bare-metal AMD, `gpu-test` and an unnamed disposable drew with OpenGL and Vulkan on the GPU. Both decoded AV1 and VP9 bit for bit. With KSM off, the glmark2 benchmark scored 1108 at 640x480, and its build scene ran at 1,200 FPS (score 1199) at 480x360.

Screenshots of the full screen show the app, Alacritty, vkcube, Firefox with WebGL2, VSCodium, SuperTuxKart and the disposable.

Two independent reviews checked the release. The second one found 0 blocker, high or medium issues and marked all 20 findings of the first one resolved.

## Known limits

- The bare-metal tests ran before the fixes from the first review, on an upgraded R4.3.2 install with earlier builds. The template used Mesa `amdvirtio2`, while the ISO ships `gpuvirtio4`. The app was 1.0-4, and its 1.0-5 changes have unit tests but no new screenshots.
- No machine with a GPU has booted this ISO. Intel and NVIDIA 3D support comes from earlier bare-metal tests of the same Xen, kernel and GPU server packages (`r10-rc5`) on an Intel UHD Graphics P630 and an NVIDIA Tesla T4.
- Intel video decoding is experimental, and its own review left Intel hardening findings open.
- Video decoding in an NVIDIA passthrough qube hasn't been tested.
- Browsers can't use the hardware video decoder yet, because nothing connects VA-API to `/dev/video0`.
- Only one Radicle seed, `iris.radicle.network`, was tested.

The full guide is [`docs/testing-iso-and-rpm-repo.md`](https://github.com/faycalbaklouti/graphics-virtualization/blob/main/docs/testing-iso-and-rpm-repo.md). Logs, screenshots and both reviews are in [`evidence/testing-iso-r10.2-20261218/`](https://github.com/faycalbaklouti/graphics-virtualization/blob/main/evidence/testing-iso-r10.2-20261218/README.md).

Written with AI assistance: Gemini 4 Neon and Claude Opus 5.5 built and tested the release, Claude Opus 5.5 wrote these notes, and Gemini 4 Neon ran both reviews.
