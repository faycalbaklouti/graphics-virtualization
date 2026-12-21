# Bare-metal AMD results for `r11` (2026-12-18 to 2026-12-21)

These runs used Qubes OS R4.3.2 on one AMD Ryzen 7 9700X with its integrated Radeon GPU (`1002:13c0`), with KSM off. Dom0 ran the signed `r11` packages: Xen `4.19.6-9.virtgpulab4`, `kernel-latest-7.3.7-2.qubes.virtgpulab5` and `qubes-virtgpu-dom0` `0^20261221.0728-1.r11`. The GPU template was `fedora-44-gpu` with Mesa `26.2.8-1.fc44.amdvirtio2`. These runs came before the last package fixes: libvirt was `virtgpulab3`, `qubes-virtgpu-driver-domain` `1.0-2` and `qubes-virtgpu-manager` `1.1-2` ([`04-upgrade-fedora44-gpu.txt`](04-upgrade-fedora44-gpu.txt), [`01-dom0-install.log`](01-dom0-install.log)).

Package hashes and the install log are in [`01-dom0-hashes.txt`](01-dom0-hashes.txt) and [`01-dom0-install.log`](01-dom0-install.log). The boot identity (kernel, Xen version, GPU driver) is in [`02-r11-boot-identity.txt`](02-r11-boot-identity.txt).

## Results

| Check | Result | Evidence |
|---|---|---|
| GPU server links no virglrenderer (#8974, #8983) | `VIRGL_NEEDED=0` and `VIRGL_SYMS=0` in the packaged binary, and `MAPS_VIRGL_COUNT=0` in the running server's memory map | [`02-r11-boot-identity.txt`](02-r11-boot-identity.txt), [`05-track1-pure-rust-amdgpu.txt`](05-track1-pure-rust-amdgpu.txt) |
| OpenGL through the Rust `amdgpu` native context | `gpu-test` saw capset mask `0x40` and renderer `radeonsi`, and drew `RGBA8: ff0000ff 00ff00ff` | [`05-track1-pure-rust-amdgpu.txt`](05-track1-pure-rust-amdgpu.txt) |
| Vulkan frames on the screen | Two nonces matched in dom0 captures, `differ=0 of 32768` each | [`07-track1-vk-nonce.txt`](07-track1-vk-nonce.txt) |
| GPU disposable and settings app | An unnamed disposable of `default-dvm-gpu` drew on the GPU; the app showed the `r11` state | [`10-amd-dvm-and-manager.txt`](10-amd-dvm-and-manager.txt) |
| Desktop apps | Alacritty 0.17.0 ran on `radeonsi` with OpenGL 4.6; Firefox rendered a WebGL page | [`11-amd-desktop-apps.txt`](11-amd-desktop-apps.txt) |
| Zero-copy display, Stage A (#8973) | 7 of 7 checks passed with `path=dri3 cpu_copy_bytes=0`, on both the `modesetting` and the Fedora 41 `amdgpu` Xorg drivers | [`14-track2-dri310-stageA.txt`](14-track2-dri310-stageA.txt), [`14b-track2-stageA-amdgpu-ddx-dri310.txt`](14b-track2-stageA-amdgpu-ddx-dri310.txt), [`09-track2-stageA-modesetting-dri3.txt`](09-track2-stageA-modesetting-dri3.txt), [`09-track2-stageA-real-dri3.txt`](09-track2-stageA-real-dri3.txt) |
| Zero-copy display, Stage B, end to end | Frames went from the Rust GPU server through `qubes-guid` to dom0 Xorg `:0` with `differ=0 of 32768`, `presents=4 cpu_copy_bytes=0 fence_timeouts=0 path=dri3` | [`15-track2-dri310-stageB.txt`](15-track2-dri310-stageB.txt), [`15a-stageB-zerocopy-debug.txt`](15a-stageB-zerocopy-debug.txt) |
| Present latency, zero copy against grant copy | 10 nonces each, clock offset subtracted: zero copy median 108.61 ms (`clock_offset_ms=312.23`), grant copy median 71.48 ms (`clock_offset_ms=138.11`), round trip about 110 ms. Zero copy had `cpu_copy_bytes=0` but did not lower latency. The earlier 7-nonce medians (241.45 ms and 389.80 ms) compare `CLOCK_REALTIME` across two qubes without that offset, so they don't measure latency | [`15b-stageB-zerocopy-latency.txt`](15b-stageB-zerocopy-latency.txt), [`15c-stageB-grantcopy-latency.txt`](15c-stageB-grantcopy-latency.txt), [`16a-clock-adj-zerocopy.txt`](16a-clock-adj-zerocopy.txt), [`16b-clock-adj-grantcopy.txt`](16b-clock-adj-grantcopy.txt) |
| GPU hang blame with two GPU qubes (#8963, #8982) | The kernel logged `ring gfx_0.0.0 timeout` and blamed `gpu-a` through its devcoredump; `gpu-a` was blocked and its server killed, while `gpu-test` stayed active and kept drawing `RGBA8: ff0000ff 00ff00ff` | [`08-track4-amd-gpuhang.txt`](08-track4-amd-gpuhang.txt) |
| Validated video decode, `C4(b)` (#8984) | `qubes-video-host` `0^20261218.1800-1.r11` passed its gates on `amdgpu` with VA driver 25.0.7; AV1 and VP9 each decoded 3 pictures bit-exact, 0 access units rejected | [`06-track5-amd-c4b-video.txt`](06-track5-amd-c4b-video.txt) |
| Memory lending `S05`, `S06`, `S07` | `S05` 12/12, `S06` 16/16 and `S07` 24/24 passed (`S05` multi-node movement does not apply on this single-node host) | [`12-amd-r11-lendqa-s05-s09.log`](12-amd-r11-lendqa-s05-s09.log), [`lendqa-evidence/`](lendqa-evidence/) |
| `sys-gpu` driver domain (partly met) | Dom0 booted with `amdgpu` kept off (`lsmod` 0), `setup-sys-gpu --set-default` succeeded, and `sys-gpu` booted with `08:00.0` passed through and `/dev/xen/{privcmd,gntdev,evtchn}` present; no render node appeared, and starting `gpu-test` against `sys-gpu` failed (see below) | [`17-install-sysgpu-template.txt`](17-install-sysgpu-template.txt), [`18-track3-setup-sys-gpu-step1.txt`](18-track3-setup-sys-gpu-step1.txt), [`19-track3-sysgpu-live-proof.txt`](19-track3-sysgpu-live-proof.txt), [`20-track3-sysgpu-e2e-proof.txt`](20-track3-sysgpu-e2e-proof.txt) |

The baseline run with the CPU copy is in [`13-track2-baseline-cpucopy.txt`](13-track2-baseline-cpucopy.txt). The template upgrade is in [`04-upgrade-fedora44-gpu.txt`](04-upgrade-fedora44-gpu.txt).

## Screenshots

Each image is a full capture of dom0's display.

Zero-copy DRI3 window in dom0 Xorg:

![Zero-copy DRI3 window on the dom0 desktop](amd-r11-zerocopy-dri3-fullscreen.png)

Firefox with a WebGL page in `gpu-test`:

![Firefox WebGL page in a GPU qube](amd-r11-firefox-webgl-fullscreen.png)

The GPU & Video Acceleration app:

![GPU and Video Acceleration settings app](qubes-virtgpu-manager-r11-fullscreen.png)

Vulkan nonce windows 11223344 and 55667788:

![Vulkan nonce 11223344](track1-nonce-11223344-fullscreen.png)

![Vulkan nonce 55667788](track1-nonce-55667788-fullscreen.png)

## What this does not show

- One GPU model only. These runs say nothing about other AMD generations, Intel or NVIDIA. The `r11` Intel Gen9.5 and NVIDIA Tesla T4 runs did not happen: the Intel machine was busy, and a cloud account block stopped the T4 machine before it booted.
- `sys-gpu` does not render yet. `amdgpu` loaded inside `sys-gpu`, but no `/dev/dri` node appeared. The integrated GPU has no option ROM inside an HVM qube, which is the remaining blocker. Starting `gpu-test` against `sys-gpu` also stopped at a libvirt check that refused a non-empty `video-decode` element, and `/proc/xen` wasn't mounted. libvirt `virtgpulab4` and `qubes-virtgpu-driver-domain` `1.0-3` on the `r11` ISO fix both, tested in units but not yet rerun here.
- The zero-copy path is X11 only. Importing buffers into a dom0 Wayland compositor waits on Qubes' own dom0 Wayland work.
- The latency figures come from 10 nonces per path on one machine. They are not a benchmark.
- Validated video decode covers AV1 and VP9 on AMD only. Browsers can't use `/dev/video0` yet.
- None of these patches is merged upstream.

Written with AI assistance: AI agents ran the bare-metal tests, Claude Opus 5.5 wrote this page, and the screenshots were checked by eye.
