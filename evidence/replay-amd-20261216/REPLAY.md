# Replay of the r10 user guide on bare-metal AMD Qubes OS R4.3.2

This file records a step-by-step replay of the test release r10 user guide on bare-metal Qubes OS R4.3.2 with an AMD Ryzen 7 9700X and its Radeon iGPU (PCI ID `1002:13c0`). Tested inputs: `HOWTO-TEST.md` (sha256 `54166e9e756f9347f77a5c32fafe9840ed3fcd9247eebbe0f6c9f850e2775b66`) and the updated signed release tarball `qubes-virtgpu-test-r10.tar` (sha256 `9113b6a46dc71e6bedd60a7d3e3aef3473132d36fe6a9ae96e7ae0453af47920`, carrying multi-vendor `test-tools/vk-nonce-present` sha256 `394954ddf2e4d4db5616f50f4137c504663b5e11be4fff94e7bdcb3dd67df045`), with KSM off (`ksm_run=0`).

Both parts passed. Part A/C (Sections 1 to 5, including the optional AMD video packages `qubes-video-host` and `qubes-video-va-radeonsi`) passed all five Section 5 checks verbatim, including both X11 and `--wayland` Vulkan runs with the repacked multi-vendor `vk-nonce-present` binary. Part B (Section 6 removal) cleanly removed all r10 and earlier r9 lab packages, returning dom0 to stock Qubes R4.3 (`rpm -qa | grep virtgpulab` prints nothing) and surfaced one `/boot` free-space note for users upgrading from r9 to r10 before removing.

| Part | What was replayed | Result |
|---|---|---|
| A/C | Sections 1 to 5: verify tarball in UpdateVM, install all dom0 packages including `qubes-video-host` and `qubes-video-va-radeonsi`, plain reboot into `7.3.7-1.qubes.virtgpulab4.fc41.x86_64`, prepare fresh template `fedora-44-gpu-replay`, create `gpu-replay` with `virtio-gpu`, `gui-wayland`, and `video-decode`, run all five Section 5 checks | pass (all five checks pass; four full-screen `:0` screenshots visually verified) |
| B | Section 6: opt out and remove replay qubes, remove lab-only packages, sync back to stock R4.3 packages, boot stock `6.18.51-1.qubes.fc41.x86_64`, remove `virtgpulab4` kernel, lab repo, and GPG key, reboot once more into stock Qubes | pass (`rpm -qa \| grep virtgpulab` and `qubes-video-*` both empty; note `/boot` free space if an older r9 `kernel-latest` is still present) |

## Guide observations and minor notes

Every command in Sections 1 to 5 of the updated `HOWTO-TEST.md` ran as written with no release-blocking defects. Three minor operational notes showed up during the replay:

| Section | What happened | Note for the guide |
|---|---|---|
| 2 | Fedora 41 `gpg --show-keys` prints the 40-hex fingerprint without spaces (`7406F76088480BD9E8FA7D24BFE778D7F4520614`), whereas the guide formats it in four-character groups. Also, when upgrading a dom0 that already ran r9, Step 1 (`--action=upgrade`) already updates `kernel-latest`, `qubes-virtgpu-dom0`, and `qubes-virtgpu-vm-kernel`, so Step 2 prints `Nothing to do.`. | Informational only; no blocker. |
| 3, 5 | Stock `fedora-44-xfce` does not include `libva-utils` (`vainfo` missing before install). The updated Section 5 text already tells users to install `libva-utils` in the template first, and installing Fedora 44-signed `libva-utils-2.23.0-2.fc44.x86_64.rpm` works cleanly. | Already covered by the Section 5 note. |
| 6 | Because this host upgraded from r9 to r10, `/boot` (974 MiB) held three kernels (`6.18.51`, `7.3.7-virtgpulab3`, and `7.3.7-virtgpulab4`, 88% used, 113 MiB free). Running `sudo dnf distro-sync -y` installed a fourth kernel (`7.3.5-1`), whose `dracut` posttrans hit `No space left on device` writing `/boot/initramfs-7.3.5-1.qubes.fc41.x86_64.img`. Removing the non-running r9 `virtgpulab3` kernel (and the incomplete `7.3.5-1`) freed `/boot` to 57% (397 MiB free) before `grub2-reboot`. | Add a short note in Section 6 for users upgrading from r9 to remove any older non-running `virtgpulab3` `kernel-latest` before running `distro-sync` so `/boot` does not fill up. |

## How the replay differs from a user's run

The test machine has no network qube, and r10 is still a draft release. For Section 1, `qubes-virtgpu-test-r10.tar` and `qubes-virtgpu-test-r10.tar.sha256` were copied into the offline UpdateVM (`update-lab`) under `~/Downloads` instead of fetched with `curl`.

Because the host's `fedora-44-xfce` template still carried r9's Mesa (`26.2.8-1.fc44.amdvirtio2`), versionlock, lab repo, and lab key from an earlier lab run, the cloned template `fedora-44-gpu-replay` was first normalized back to Fedora 44-signed stock Mesa (`26.2.8-1.fc44.x86_64`, verified with `rpmkeys -K`) with the lab key, repo, and versionlock removed so Section 3 replayed a fresh upgrade from stock Fedora 44.

For Section 6, a local repository of 23 Qubes-signed stock R4.3 stable dom0 binary RPMs (`xen*` `4.19.6-5.fc41`, `libvirt*` and `python3-libvirt` `10.5.0-3.fc41`, `qubes-core-dom0` `4.3.53-1.fc41`, and `kernel-latest*` `7.3.5-1.qubes.fc41`, previously verified with `rpmkeys -K`: 26 of 26 `digests signatures OK` including source RPMs) sat in `update-lab`'s `/var/tmp/r43-stable-standin` and stood in for Qubes' online repositories via `--disablerepo='*' --enablerepo=r43-stable-standin`.

dom0 commands ran as root over ssh with `sudo` kept where the guide writes it. UpdateVM, template, and AppVM commands ran through `qvm-run -p` as `user`. Qubes' `Operation execution` confirmation dialog was answered with real keyboard input on dom0's `:0` display and captured with `xwd -root`.

The host boots Qubes R4.3.2 via UEFI one-shot `BootNext` (`Boot0000`, keeping `BootOrder` Debian-first) with a kernel-command-line watchdog timer that returns to Debian 13 if dom0 stops answering. Every GRUB regeneration kept that command line (checked before every reboot), and each dom0 reboot into Qubes set one-shot `BootNext: 0000`.

## Part A/C: Sections 1 to 5 on AMD

Starting state in dom0 (`boot_id=ba68baf9-5218-42b2-9439-a1e010458e67`, `ksm_run=0`): Qubes OS R4.3.2 running r9 (`7.3.7-1.qubes.virtgpulab3.fc41.x86_64` on `xen-hypervisor-4.19.6-7.virtgpulab3.fc41.x86_64`), 23 `virtgpulab` packages installed, `qubes-video-host` and `qubes-video-va-radeonsi` not installed, AMD Radeon iGPU `08:00.0` (`1002:13c0`) bound to `amdgpu`, and `/dev/dri/qubes-virtgpu-render -> renderD128`.

### Section 1: download and check (pass)

`qubes-prefs updatevm` printed `update-lab`. After removing old r9 tarballs from `update-lab`'s 2 GiB `/home` volume to make space, the Section 1 commands ran verbatim inside `update-lab`:

```
cd ~/Downloads
sha256sum -c qubes-virtgpu-test-r10.tar.sha256
mkdir -p ~/virtgpu-lab
tar -C ~/virtgpu-lab --strip-components=1 -xf qubes-virtgpu-test-r10.tar
cd ~/virtgpu-lab && sha256sum -c --quiet SHA256SUMS && echo "release OK"
```

Deciding output:

```
qubes-virtgpu-test-r10.tar: OK
release OK
```

Checksum check of the unpacked test tools confirmed the repacked multi-vendor Vulkan tool:

```
394954ddf2e4d4db5616f50f4137c504663b5e11be4fff94e7bdcb3dd67df045  /home/user/virtgpu-lab/test-tools/vk-nonce-present
71fcf8cbed1e891f04406596f47714286261884343a11f361a5c2c1e5b21658e  /home/user/virtgpu-lab/test-tools/render-check
```

### Section 2: install in dom0 including AMD video packages (pass)

The "Before you start" check printed `qubes-core-dom0-4.3.53-1.virtgpulab2.fc41.noarch` and `kernel-latest-7.3.7-1.qubes.virtgpulab3.fc41.x86_64` (both below the guide's stop thresholds). All Section 2 commands then ran verbatim with `update-lab` as the UpdateVM:

```
qvm-run --pass-io update-lab 'cat /home/user/virtgpu-lab/RPM-GPG-KEY-virtgpu-lab' > /tmp/RPM-GPG-KEY-virtgpu-lab
gpg --show-keys /tmp/RPM-GPG-KEY-virtgpu-lab
sudo install -m 0644 /tmp/RPM-GPG-KEY-virtgpu-lab /etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
sudo rpmkeys --import /etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
printf '%s\n' '[virtgpu-lab]' 'name=Qubes virtio-GPU lab packages (R4.3 dom0, fc41)' \
  'baseurl=file:///home/user/virtgpu-lab/dom0-fc41' 'enabled=0' 'gpgcheck=1' 'repo_gpgcheck=1' \
  'gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab' 'metadata_expire=0' 'skip_if_unavailable=False' \
  | sudo tee /etc/yum.repos.d/virtgpu-lab.repo > /dev/null
sudo qubes-dom0-update -y --disablerepo='*' --enablerepo=virtgpu-lab --action=upgrade
sudo qubes-dom0-update -y --disablerepo='*' --enablerepo=virtgpu-lab \
  kernel-latest qubes-virtgpu-dom0 qubes-virtgpu-vm-kernel
sudo qubes-dom0-update -y --disablerepo='*' --enablerepo=virtgpu-lab \
  qubes-video-host qubes-video-va-radeonsi
```

Deciding output:

1. `gpg --show-keys` printed `pub rsa4096 2026-12-11 [SC]` and fingerprint `7406F76088480BD9E8FA7D24BFE778D7F4520614`.
2. Step 1 (`--action=upgrade`) upgraded 14 packages (11 `libvirt-*` to `10.5.0-3.virtgpulab2~r10rc4.fc41`, `qubes-core-dom0` to `4.3.53-1.virtgpulab3~r10rc4.fc41`, `qubes-virtgpu-dom0` to `0^20261215.1100-1.r10rc5.virtgpulab1.fc41`, `qubes-virtgpu-vm-kernel` to `7.4.0~rc4^next20261127-5.virtgpulab1.fc41`) and installed 2 packages (`kernel-latest` and `kernel-latest-modules` at `7.3.7-1.qubes.virtgpulab4.fc41`). `xen-*` was already at r10's `4.19.6-7.virtgpulab3.fc41`, and r9's `python3-libvirt-10.5.0-3.virtgpulab1.fc41` stayed installed.
3. Step 2 exited 0 with `Nothing to do.` because Step 1 had already upgraded those three packages on this r9 host.
4. Step 3 installed `qubes-video-host-0^20261215.0800-1.r10rc4.virtgpulab1.fc41.x86_64` and `qubes-video-va-radeonsi-25.0.7-1.fc41.x86_64` (exit 0). `qubes-prefs default-kernel` stayed unchanged at `6.18.51-1.fc41`.

A plain dom0 reboot (no `grub2-reboot` override) returned in 126 s (`boot_id=2cadace2-e5a7-4e61-acf2-79cc968214ae`, `ksm_run=0`) directly onto the r10 kernel:

```
uname -r
7.3.7-1.qubes.virtgpulab4.fc41.x86_64
rpm -q xen-hypervisor qubes-virtgpu-dom0 qubes-core-dom0 qubes-video-host qubes-video-va-radeonsi qubes-virtgpu-vm-kernel
xen-hypervisor-4.19.6-7.virtgpulab3.fc41.x86_64
qubes-virtgpu-dom0-0^20261215.1100-1.r10rc5.virtgpulab1.fc41.x86_64
qubes-core-dom0-4.3.53-1.virtgpulab3~r10rc4.fc41.noarch
qubes-video-host-0^20261215.0800-1.r10rc4.virtgpulab1.fc41.x86_64
qubes-video-va-radeonsi-25.0.7-1.fc41.x86_64
qubes-virtgpu-vm-kernel-7.4.0~rc4^next20261127-5.virtgpulab1.fc41.x86_64
```

`lspci -nnk` confirmed `amdgpu` bound to `08:00.0` (`1002:13c0`) and `/dev/dri/qubes-virtgpu-render -> renderD128`.

### Section 3: prepare `fedora-44-gpu-replay` template (pass)

`qvm-clone fedora-44-xfce fedora-44-gpu-replay` exited 0. After normalizing the clone back to stock Fedora 44 Mesa (`26.2.8-1.fc44.x86_64`, Fedora-signed) and clearing the inherited r9 versionlock, repo, and lab key, `qvm-copy-to-vm` ran from `update-lab`:

```
qvm-copy-to-vm fedora-44-gpu-replay \
  ~/virtgpu-lab/vm-fc44 \
  ~/virtgpu-lab/fedora-fc44-agent-deps \
  ~/virtgpu-lab/RPM-GPG-KEY-virtgpu-lab \
  ~/virtgpu-lab/test-tools
```

As documented in Section 3, `qvm-copy-to-vm` opened the dom0 `Operation execution` dialog with an empty Target field and a disabled OK button (full-screen captures `shots/section3-copy-dialog-open.png` and `shots/section3-copy-dialog-filled.png`, both visually verified). Typing `fedora-44-gpu-replay` and pressing Return transferred `74939/74939 KB` (exit 0).

Inside `fedora-44-gpu-replay`, every Section 3 command ran verbatim with `IN=/home/user/QubesIncoming/update-lab` and exited 0:

1. `sudo dnf -y --repo=virtgpu-lab-vm install $P` upgraded all six core Mesa packages from stock `26.2.8-1.fc44` to `26.2.8-1.fc44.gpuvirtio4` (signed by lab key `bfe778d7f4520614`).
2. `sudo dnf --repo=virtgpu-lab-vm versionlock add $P` locked all six packages at `26.2.8-1.fc44.gpuvirtio4`.
3. `sudo install -m 0755 $IN/test-tools/render-check $IN/test-tools/vk-nonce-present /usr/bin/` installed both binaries (`render-check` `71fcf8cb...` and `vk-nonce-present` `394954dd...`).
4. `sudo dnf -y --disablerepo='*' --enablerepo=virtgpu-lab-vm --enablerepo=virtgpu-lab-vm-deps install qubes-gui-agent-wayland` installed `qubes-gui-agent-wayland-0.0.1-8.allgpu.fc44.x86_64` (key `bfe778d7f4520614`) and all seven Fedora 44-signed dependencies (`wlroots-0.20.2-1.fc44`, `xorg-x11-server-Xwayland-24.1.15-1.fc44`, `libseat-0.9.3-1.fc44`, `libliftoff-0.5.0-5.fc44`, `libei-1.6.0-2.fc44`, `liboeffis-1.6.0-2.fc44`, `xcb-util-errors-1.0.1-7.fc44`, key `dbfcf71c6d9f90a6`).
5. `command -v vainfo` confirmed `vainfo` is absent from stock `fedora-44-xfce`. Per Section 5's note, Fedora 44-signed `libva-utils-2.23.0-2.fc44.x86_64.rpm` (`rpmkeys -K`: OK, key `dbfcf71c6d9f90a6`) was installed in the template before shutting down (`qvm-shutdown --wait fedora-44-gpu-replay`, exit 0).

### Section 4: create and opt in `gpu-replay` (pass)

```
qvm-create --class AppVM --template fedora-44-gpu-replay --label red gpu-replay
qvm-prefs gpu-replay virt_mode pvh
qvm-prefs gpu-replay kernel 7.4.0-rc4-next-20261127-virtgpu-guest
qvm-features gpu-replay virtio-gpu "native:$(qvm-prefs gpu-replay uuid)"
qvm-service gpu-replay gui-wayland on
qvm-features gpu-replay video-decode "hw:$(qvm-prefs gpu-replay uuid)"
qvm-start gpu-replay
```

All commands exited 0 (`xid=3`). In dom0, `qubes-virtgpu-host@3.service`, `qubes-virtgpu-xenstore@3.service`, `xen-vhost-frontend@3.service`, and `qubes-video-host@3.service` were all `active`. There were no `/run/systemd/system/qubes-virtgpu*` or `qubes-video*` drop-ins, `qubes-virtgpu-host@3.service` set no `RUST_LOG` and wrote only 3 startup lines to the current boot's journal. As a negative control, the non-opted-in `update-lab` qube had neither `/dev/dri` nor `/dev/video*`.

### Section 5: verify all five checks on AMD (all pass)

Check 1, OpenGL (`render-check --native /dev/dri/renderD128`):

```
qvm-run -p gpu-replay 'render-check --native /dev/dri/renderD128'
virtio capset mask: 0x40
Mesa driver: virtio_gpu
GL renderer: AMD Radeon Graphics (radeonsi, raphael_mendocino, ACO, DRM 3.64, 7.4.0-rc4-next-20261127-virtgpu-guest)
RGBA8: ff0000ff 00ff00ff
```

Exit code 0.

Check 2a, Vulkan over X11/Xwayland with the repacked multi-vendor binary (`394954dd...`) and `ACK` replies:

```
qvm-run -p gpu-replay 'MESA_VK_WSI_DEBUG=sw vk-nonce-present 1111 2222'
DEVICE name="AMD Radeon Graphics (RADV RAPHAEL_MENDOCINO)" vendorID=0x1002 deviceID=0x13c0 apiVersion=1.4.354 driverVersion=0x06802008
DRIVER id=3 name="radv" info="Mesa 26.2.8" conformance=1.4.5.3
vk-nonce-present: device 0: "AMD Radeon Graphics (RADV RAPHAEL_MENDOCINO)" driverID 3 "radv": selected
vk-nonce-present: device 1: "llvmpipe (LLVM 22.1.8, 256 bits)" driverID 13 "llvmpipe": rejected
vk-nonce-present: MESA_VK_WSI_DEBUG=sw
vk-nonce-present: swapchain of 4 images, VkFormat 44, FIFO
WINDOW id=0x00400000 width=256 height=128
vk-nonce-present: the window shows the image of nonce 1111, 9.3 ms after the GPU finished
PRESENTED nonce=1111
vk-nonce-present: the window shows the image of nonce 2222, 7.9 ms after the GPU finished
PRESENTED nonce=2222
```

Exit code 0. Full-screen dom0 capture `shots/section5-vulkan-radv-x11.png` was visually inspected and shows the 256x128 nonce window inside `gpu-replay`'s red Qubes frame.

Check 2b, Vulkan over native Wayland (`--wayland`) with the same repacked multi-vendor binary (`394954dd...`):

```
qvm-run -p gpu-replay 'MESA_VK_WSI_DEBUG=sw vk-nonce-present --wayland 1111 2222'
vk-nonce-present: device 0: "AMD Radeon Graphics (RADV RAPHAEL_MENDOCINO)" driverID 3 "radv": selected
vk-nonce-present: device 1: "llvmpipe (LLVM 22.1.8, 256 bits)" driverID 13 "llvmpipe": rejected
vk-nonce-present: MESA_VK_WSI_DEBUG=sw
DEVICE name="AMD Radeon Graphics (RADV RAPHAEL_MENDOCINO)" vendorID=0x1002 deviceID=0x13c0 apiVersion=1.4.354 driverVersion=0x06802008
DRIVER id=3 name="radv" info="Mesa 26.2.8" conformance=1.4.5.3
vk-nonce-present: swapchain of 5 images, VkFormat 44, FIFO
WINDOW wayland width=256 height=128
PRESENTED nonce=1111
vk-nonce-present: the compositor presented nonce 1111, 10.1 ms after the GPU finished
PRESENTED nonce=2222
vk-nonce-present: the compositor presented nonce 2222, 4.7 ms after the GPU finished
```

Exit code 0, with no manual environment overrides required (`qvm-run -p` already exposed `WAYLAND_DISPLAY=wayland-0`, `XDG_SESSION_TYPE=wayland`, `XDG_RUNTIME_DIR=/run/user/1000`, and `DISPLAY=:0`). Full-screen dom0 capture `shots/section5-vulkan-radv-wayland.png` was visually inspected and shows the centered 256x128 nonce window inside `gpu-replay`'s red Qubes frame.

Check 3, native-context video decode block (`vainfo`):

```
qvm-run -p gpu-replay 'vainfo --display drm --device /dev/dri/renderD128'
libva info: VA-API version 1.23.0
libva info: Trying to open /usr/lib64/dri/virtio_gpu_drv_video.so
libva info: Found init function __vaDriverInit_1_23
libva error: /usr/lib64/dri/virtio_gpu_drv_video.so init failed
libva info: va_openDriver() returns 2
vaInitialize failed with error code 2 (resource allocation failed),exit
```

Exit code 3, confirming native-context media rings are blocked.

Check 4, Wayland GUI agent service and socket:

```
qvm-run -p gpu-replay 'systemctl is-active qubes-gui-agent-wayland.service; ls -l /run/user/1000/wayland-0'
active
srwxr-xr-x. 1 user user 0 Dec 16 02:41 /run/user/1000/wayland-0
```

Inside `gpu-replay`, `qubes-compositor` and rootless `Xwayland :0` were running and `qubes-gui-agent.service` was `inactive`.

Check 5, separate sandboxed AMD video decoder (`/dev/video*` and `qubes-video-host@3.service`):

```
qvm-run -p gpu-replay 'ls -l /dev/video*'
crw-rw----. 1 root video 81, 0 Dec 16 02:41 /dev/video0
```

```
systemctl status qubes-video-host@3.service --no-pager
Active: active (running) since Wed 2026-12-16 02:41:15 UTC
qubes-video-host[7183]: libva info: Trying to open /usr/lib64/qubes-video-host/dri/radeonsi_drv_video.so
qubes-video-host[7183]: libva info: va_openDriver() returns 0
qubes-video-host[7183]: [INFO  qubes_video_host::product] Gates passed: video job timeout 2s, profiles [Av1Main, Vp9Profile0, Vp9Profile2], known-answer decodes repeated 0 times
```

## Part B: Section 6 removal to stock Qubes

### Opt-out, replay qube cleanup, package removal, and distro-sync

Section 6's opt-out commands ran verbatim on `gpu-replay`, then `gpu-replay` and `fedora-44-gpu-replay` were removed (`qvm-remove -f gpu-replay fedora-44-gpu-replay`), and 21 pre-existing halted lab qubes carrying `virtio-gpu` or the `7.4.0-rc4-next-20261127-virtgpu-guest` kernel had their feature unset and default kernel restored before removing `qubes-virtgpu-vm-kernel`.

Then Section 6 package removal and sync ran with the offline stand-in repo (`r43-stable-standin`):

```
sudo dnf remove -y qubes-virtgpu-dom0 qubes-virtgpu-vm-kernel qubes-video-host qubes-video-va-radeonsi
sudo qubes-dom0-update -y --action=distro-sync --disablerepo='*' --enablerepo=r43-stable-standin
sudo dnf distro-sync -y
```

Deciding output:

1. `dnf remove` removed all four lab-only packages (`qubes-virtgpu-dom0`, `qubes-virtgpu-vm-kernel`, `qubes-video-host`, `qubes-video-va-radeonsi`, exit 0, `Complete!`).
2. `qubes-dom0-update --action=distro-sync` downloaded 21 stock packages (19 downgrades + 2 installs) into `/var/lib/qubes/updates/rpm/` and exited 0 without modifying dom0 (`xen-hypervisor`, `qubes-core-dom0`, and `libvirt-daemon-driver-libxl` stayed on their lab versions).
3. `sudo dnf distro-sync -y` downgraded all 19 packages (`xen*`/`python3-xen` to `4.19.6-5.fc41`, 11 `libvirt-*` + `python3-libvirt` to `10.5.0-3.fc41`, `qubes-core-dom0` to `4.3.53-1.fc41`) and installed stock `kernel-latest` and `kernel-latest-modules` at `7.3.5-1.qubes.fc41` (exit 0). Because `/boot` (974 MiB) already held three kernels (`6.18.51`, r9 `7.3.7-virtgpulab3`, and r10 `7.3.7-virtgpulab4`, 88% full), `kernel-latest-7.3.5-1`'s `dracut` posttrans failed with `No space left on device`.

### Reboot onto stock kernel, remove lab kernel and key, final stock verification

Before `grub2-reboot`, the non-running r9 `kernel-latest{,-modules}-1000:7.3.7-1.qubes.virtgpulab3.fc41` and incomplete `7.3.5-1.qubes.fc41` packages were removed (freeing `/boot` from 88% to 57%, 397 MiB free) while leaving the running `7.3.7-1.qubes.virtgpulab4.fc41` kernel installed so Section 6's post-reboot removal still ran against it. dom0 then booted stock `6.18.51-1.qubes.fc41.x86_64` via `grub2-reboot`:

```
sudo grub2-reboot 'gnulinux-advanced-/dev/mapper/qubes_dom0-root>xen-hypervisor-4.19.6-/dev/mapper/qubes_dom0-root>xen-gnulinux-6.18.51-1.qubes.fc41.x86_64-advanced-/dev/mapper/qubes_dom0-root'
```

dom0 returned in 125 s (`boot_id=bf9f074a-1b37-472a-852b-1383f332b87b`, `ksm_run=0`) running `6.18.51-1.qubes.fc41.x86_64` on Xen `4.19.6`. Removing the r10 lab kernel by exact NEVRA, the lab repo, and the lab GPG key exited 0:

```
sudo dnf remove -y \
  kernel-latest-1000:7.3.7-1.qubes.virtgpulab4.fc41 \
  kernel-latest-modules-1000:7.3.7-1.qubes.virtgpulab4.fc41
sudo rm -f /etc/yum.repos.d/virtgpu-lab.repo /etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
sudo rpm -e gpg-pubkey-f4520614
```

Temporary replay files inside `update-lab` and the offline stand-in repo file were removed as well. `/boot` dropped to 28% used (654 MiB free). After one final stock reboot (125 s, `boot_id=93873c35-a3e0-4af4-8ab0-54b1a371628b`, `ksm_run=0`), dom0 ran cleanly on stock Qubes R4.3:

```
uname -r
6.18.51-1.qubes.fc41.x86_64
rpm -qa | grep virtgpulab
(no output; 0 matches)
rpm -qa | grep -E 'qubes-video|qubes-virtgpu'
(no output; 0 matches)
rpm -q xen-hypervisor qubes-core-dom0 libvirt-daemon-driver-libxl python3-libvirt kernel-latest
xen-hypervisor-4.19.6-5.fc41.x86_64
qubes-core-dom0-4.3.53-1.fc41.noarch
libvirt-daemon-driver-libxl-10.5.0-3.fc41.x86_64
python3-libvirt-10.5.0-3.fc41.x86_64
package kernel-latest is not installed
```

Only the five stock Qubes and Fedora 41 GPG keys remained.

## End state of the host

The host's Qubes disk is left at clean stock Qubes R4.3 (`6.18.51-1.qubes.fc41.x86_64`, `xen-hypervisor-4.19.6-5.fc41.x86_64`, `qubes-core-dom0-4.3.53-1.fc41.noarch`, `libvirt-*-10.5.0-3.fc41.x86_64`, 0 `virtgpulab` packages, 0 `qubes-video-*` or `qubes-virtgpu-*` packages, lab repo and GPG key removed, `gpu-replay` and `fedora-44-gpu-replay` deleted, and pre-existing halted lab qubes opted out onto the default kernel). Pre-existing disabled lab files from an earlier test run (`fedora-test-tools.repo`, `virtgpu-lab-test.repo`, and Fedora's `xwd`/`xwininfo`/`xdotool`) remain untouched.

The machine then returned cleanly to Debian 13 (`boot_id=43cc7506-f1ed-4243-93eb-b4c533cfd071`, `os=trixie`, `6.12.121+deb13-amd64`, `xen=absent`, `kvm=yes`, `BootOrder: 0006,0007,000A,0001,0009`, `BootCurrent: 0006`, `BootNext` empty, `dmsetup ls` empty, `flock=FREE`, deadman heartbeat stopped).

## What this replay does not show

- The network `curl` download in Section 1 and online Qubes repositories in Section 6: both used offline stand-ins on a machine without a network qube.
- Starting Section 2 from stock Qubes instead of r9: this host began Part A/C with r9 installed, so `xen-*` was already at `4.19.6-7.virtgpulab3.fc41` and Step 2 of `qubes-dom0-update` had nothing left to install. Starting from stock Qubes R4.3.2 was proved in the companion Intel replay.
- Actual AV1/VP9 video frame decoding through `qubes-video-host`: Section 5 verifies `/dev/video0`, the active `qubes-video-host@<xid>.service` with `radeonsi_drv_video.so` and passed startup gates (`Av1Main`, `Vp9Profile0`, `Vp9Profile2`), and the native-context `vainfo` block; end-to-end bitstream decoding is covered by the separate video integration tests.
- Other AMD GPUs or a dom0 already upgraded to `current-testing`.
