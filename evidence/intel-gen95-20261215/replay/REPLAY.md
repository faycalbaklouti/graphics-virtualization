# Replay of the r10 user guide on bare-metal Intel Qubes OS R4.3.2

This file records a step-by-step replay of the test release r10 user guide on bare-metal Qubes OS R4.3.2 with an Intel Xeon E-2288G and its UHD Graphics P630 iGPU (PCI ID 8086:3e9a, Gen9.5). Tested inputs: `HOWTO-TEST.md` (sha256 `3027d15036cf839a01b94eee2d92944e6761701fbd1642fe156d5c4e7be06def`) and the signed release tarball `qubes-virtgpu-test-r10.tar` (sha256 `3c525393d31dc46a8e370511ace772caaae283a00edb4000582da8dde8da2c45`), with KSM off (`ksm_run=0`).

Part B (full removal to stock Qubes) passed as written. Part C (fresh install from stock dom0, template setup, opt-in qube, OpenGL, Wayland, and native-context video block) proved that the r10 packages work on Intel, and caught one release-blocking tarball packaging bug plus three guide gaps that must be fixed before publishing the release.

| Part | What was replayed | Result |
|---|---|---|
| B | Section 6: remove r10 and return dom0 to stock R4.3.2 packages, with two Qubes reboots | pass (`rpm -qa \| grep virtgpulab` prints nothing) |
| C | Sections 1 to 5: fresh install from `qubes-virtgpu-test-r10.tar` (omitting AMD-only video packages), new template, new opted-in qube with `gui-wayland` | stack passes; fails as shipped on Section 5 Vulkan (tarball ships RADV-only `vk-nonce-present`) and `vainfo` (`libva-utils` missing from stock template); both pass after correcting the binary/flag and installing Fedora-signed `libva-utils` |

## Release-tarball and guide discrepancies found

| Area | What happened | Required fix |
|---|---|---|
| Tarball `test-tools/vk-nonce-present` | `qubes-virtgpu-test-r10.tar` packages the older RADV-only binary (`b1cf3c8ee43f57e99ba89fcf86e5b5eaed39af4444a64177b56fac987efd47e1`). It has no `--driver` option and exits 3 on Intel (`device 0: "Intel(R) UHD Graphics P630 (CFL GT2)" driverID 6 "Intel open-source Mesa driver": rejected`). | Replace `test-tools/vk-nonce-present` in the release tarball with the multi-vendor build (`394954ddf2e4d4db5616f50f4137c504663b5e11be4fff94e7bdcb3dd67df045`) and regenerate `SHA256SUMS` and `qubes-virtgpu-test-r10.tar.sha256`. |
| Section 5 (`vk-nonce-present` on Intel) | Even with the multi-vendor binary (`394954dd...`), running `vk-nonce-present 1111 2222` without `--driver anv` rejects Intel and exits 3. With `--driver anv` first, `DRIVER` prints `id=6 name="Intel open-source Mesa driver"`, not `"intel"`. | Update Section 5 to show `MESA_VK_WSI_DEBUG=sw vk-nonce-present --driver anv 1111 2222` on Intel (and optional `--wayland` under `gui-wayland`), and state that `DRIVER` prints `Intel open-source Mesa driver` (`id=6`). |
| Section 3 and 5 (`vainfo` / `libva-utils`) | Stock `fedora-44-xfce` does not include `libva-utils`, and the tarball does not carry it, so Section 5's `vainfo` command fails with exit 127 (`vainfo: command not found`). | Tell users to install `libva-utils` in the template (or bundle Fedora 44-signed `libva-utils` in `fedora-fc44-agent-deps`) before running `vainfo`. |
| Section 3 (`qvm-copy-to-vm` dialog) | `qvm-copy-to-vm fedora-44-gpu ...` prints Qubes R4.3's hint suggesting `qvm-copy` and opens the `Operation execution` dialog with an empty Target field and a disabled OK button. | Add a note in Section 3 that if Target opens empty, type the template name and press Enter (or switch the command to `qvm-copy`). |
| Section 2 (Intel install block and fingerprint formatting) | The copy-paste `qubes-dom0-update` block includes `qubes-video-host qubes-video-va-radeonsi` inline while the prose says to add them on AMD. Also Fedora 41 `gpg --show-keys` prints the 40-hex fingerprint without spaces (`7406F76088480BD9E8FA7D24BFE778D7F4520614`), and on UHD P630 `render-check` prints `GL renderer: Mesa Intel(R) UHD Graphics P630 (CFL GT2)` without the literal word `iris`. | Keep the base dom0 install command AMD/Intel-neutral and list the two optional AMD video packages on a separate note; note that `GL renderer:` starts with `Mesa Intel(R)` on Intel. |

## How the replay differs from a user's run

The test machine has no network qube, and r10 is still a draft release. For Section 1, `qubes-virtgpu-test-r10.tar` and `qubes-virtgpu-test-r10.tar.sha256` were copied into the offline UpdateVM (`update-lab`) under `~/Downloads` instead of fetched with `curl`.

For Section 6, a local repository of 20 Qubes-signed stock R4.3.2 ISO packages (`xen*` `4.19.5-2.fc41`, `libvirt*` `10.5.0-3.fc41`, `qubes-core-dom0-4.3.51-1.fc41`, and the two stock `xen-hvm-stubdom-linux*` packages, all verified with `rpmkeys -K`: 20 of 20 `digests signatures OK`) sat in `update-lab`'s `/var/tmp/stock-r432-rpms` and stood in for Qubes' online repositories via `--disablerepo='*' --enablerepo=r43-stock-standin`.

dom0 commands ran as root over ssh with `sudo` kept where the guide writes it. UpdateVM, template, and AppVM commands ran through `qvm-run -p` as the normal `user` account. Qubes' `Operation execution` confirmation dialog was answered with real keyboard input on dom0's `:0` display and captured with `xwd -root`.

The host boots Qubes R4.3.2 via UEFI one-shot `BootNext` (`Boot000B`) with a kernel-command-line watchdog timer that returns to Debian 13 if dom0 stops answering. Every GRUB regeneration kept that command line (checked before every reboot), and each dom0 reboot into Qubes set one-shot `BootNext: 000B` so a failed boot still fell back to Debian 13.

## Part B: Section 6 removal to stock Qubes

Starting state in dom0 (`boot_id=f8d433ed-a461-4620-8d2e-16ffa7026c70`, `ksm_run=0`): Qubes R4.3.2 running `7.3.7-1.qubes.virtgpulab4.fc41.x86_64` on Xen `4.19.6`, with 22 `virtgpulab` packages installed (`kernel-latest`, `kernel-latest-modules`, 11 `libvirt-*`, 6 `xen*`/`python3-xen`, `qubes-core-dom0`, `qubes-virtgpu-dom0`, `qubes-virtgpu-vm-kernel`; AMD-only video packages not installed) and the lab GPG key `gpg-pubkey-f4520614-6b1b80d8`.

### Opt-out, package removal, and distro-sync

All 15 halted test qubes carrying `virtio-gpu` or the `7.4.0-rc4-next-20261127-virtgpu-guest` kernel had their feature unset and default kernel restored before package removal. Then Section 6 ran as written (with the offline stand-in repo enabled for `qubes-dom0-update`):

```
sudo dnf remove -y qubes-virtgpu-dom0 qubes-virtgpu-vm-kernel qubes-video-host qubes-video-va-radeonsi
sudo qubes-dom0-update --action=distro-sync --disablerepo='*' --enablerepo=r43-stock-standin
sudo dnf distro-sync -y
```

`dnf remove` removed `qubes-virtgpu-dom0` and `qubes-virtgpu-vm-kernel`, printed `No packages to remove for argument: qubes-video-host` and `No packages to remove for argument: qubes-video-va-radeonsi`, and exited 0 (`Complete!`).

`qubes-dom0-update --action=distro-sync` downloaded all 18 stock packages (`Downgrading: 18 packages`, `Complete!`) into `/var/lib/qubes/updates/rpm/` and exited 0 without applying them (`rpm -q xen-hypervisor` still printed `xen-hypervisor-4.19.6-7.virtgpulab3.fc41.x86_64`), matching the behavior documented in Section 6.

`sudo dnf distro-sync -y` applied all 18 downgrades from `qubes-dom0-cached` and exited 0 (`Complete!`): 11 `libvirt-*` to `10.5.0-3.fc41`, 6 `xen*`/`python3-xen` to `4.19.5-2.fc41`, and `qubes-core-dom0` to `4.3.51-1.fc41`. Only `kernel-latest-7.3.7-1.qubes.virtgpulab4.fc41.x86_64` and `kernel-latest-modules-7.3.7-1.qubes.virtgpulab4.fc41.x86_64` remained.

### Reboot into stock kernel, remove lab kernel and key, final stock boot

After the downgrade, GRUB's menuentry for the stock kernel sat under Xen `4.19.5`. dom0 booted it once via `grub2-reboot`:

```
sudo grub2-reboot 'gnulinux-advanced-/dev/mapper/qubes_dom0-root>xen-hypervisor-4.19.5-/dev/mapper/qubes_dom0-root>xen-gnulinux-6.18.51-1.qubes.fc41.x86_64-advanced-/dev/mapper/qubes_dom0-root'
```

dom0 returned in 152 s (`boot_id=5af17725-7754-4dba-b23e-a576dd24a4c9`) running `6.18.51-1.qubes.fc41.x86_64` on Xen `4.19.5` (`ksm_run=0`). Removing the lab kernel, repository, and GPG key exited 0:

```
sudo dnf remove -y \
  kernel-latest-1000:7.3.7-1.qubes.virtgpulab4.fc41 \
  kernel-latest-modules-1000:7.3.7-1.qubes.virtgpulab4.fc41
sudo rm -f /etc/yum.repos.d/virtgpu-lab.repo /etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
sudo rpm -e gpg-pubkey-f4520614
```

After one more reboot (`boot_id=7737c447-abd5-4aa8-a635-22018b6a0303`, 137 s, `ksm_run=0`), dom0 ran stock `6.18.51-1.qubes.fc41.x86_64` on `xen-hypervisor-4.19.5-2.fc41.x86_64`:

```
uname -r
6.18.51-1.qubes.fc41.x86_64
rpm -qa | grep virtgpulab
(no output; 0 matches)
rpm -q qubes-core-dom0 kernel-latest
qubes-core-dom0-4.3.51-1.fc41.noarch
package kernel-latest is not installed
```

Only the five stock Qubes/Fedora GPG keys and four stock repository files remained. Comparing the full installed NEVRA list (1,367 packages) against the host's original R4.3.2 ISO baseline (1,365 packages) showed only two additions, Fedora 41-signed `xwd-0:1.0.8-8.fc41.x86_64` and `xwininfo-0:1.1.5-9.fc41.x86_64` kept for screen capture. Part B passed.

## Part C: Sections 1 to 5 fresh install and verification

Part C started from the stock Qubes dom0 left by Part B (`boot_id=7737c447-abd5-4aa8-a635-22018b6a0303`).

### Section 1: download and check (pass)

`qubes-prefs updatevm` printed `update-lab`. Inside `update-lab`:

```
cd ~/Downloads
sha256sum -c qubes-virtgpu-test-r10.tar.sha256
mkdir -p ~/virtgpu-lab
tar -C ~/virtgpu-lab --strip-components=1 -xf qubes-virtgpu-test-r10.tar
cd ~/virtgpu-lab && sha256sum -c --quiet SHA256SUMS && echo "release OK"
```

Deciding output: `qubes-virtgpu-test-r10.tar: OK`, then `release OK` (exit 0).

### Section 2: install in dom0 omitting AMD-only video packages (pass)

In dom0:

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
```

`gpg --show-keys` printed fingerprint `7406F76088480BD9E8FA7D24BFE778D7F4520614`. The first `qubes-dom0-update` upgraded 18 packages (6 Xen, 11 libvirt, `qubes-core-dom0`) and exited 0. The second installed 4 packages (`kernel-latest`, `kernel-latest-modules`, `qubes-virtgpu-dom0`, `qubes-virtgpu-vm-kernel`) and exited 0. Neither `qubes-video-host` nor `qubes-video-va-radeonsi` was installed. `qubes-prefs default-kernel` stayed at `6.18.51-1.fc41`.

A plain dom0 reboot (no `grub2-reboot` selection) returned in 135 s (`boot_id=0f48719a-3874-42e3-a3e4-bd50af9cd874`, `ksm_run=0`) directly on the lab kernel:

```
uname -r
7.3.7-1.qubes.virtgpulab4.fc41.x86_64
rpm -q xen-hypervisor qubes-virtgpu-dom0 qubes-core-dom0
xen-hypervisor-4.19.6-7.virtgpulab3.fc41.x86_64
qubes-virtgpu-dom0-0^20261215.1100-1.r10rc5.virtgpulab1.fc41.x86_64
qubes-core-dom0-4.3.53-1.virtgpulab3~r10rc4.fc41.noarch
```

`lspci -nnk -s 00:02.0` confirmed `i915` bound to UHD Graphics P630 (`8086:3e9a`), and `/dev/dri/qubes-virtgpu-render -> renderD128` was present.

### Section 3: prepare Fedora 44 template (pass, with dialog and `vainfo` notes)

`qvm-clone fedora-44-xfce fedora-44-gpu-replay` cloned the stock Fedora 44 template (`mesa-26.1.8-1.fc44`, exit 0). Running `qvm-copy-to-vm fedora-44-gpu-replay ~/virtgpu-lab/vm-fc44 ~/virtgpu-lab/fedora-fc44-agent-deps ~/virtgpu-lab/RPM-GPG-KEY-virtgpu-lab ~/virtgpu-lab/test-tools` inside `update-lab` printed Qubes' `qvm-copy` hint and opened the dom0 `Operation execution` dialog with an empty Target field and a disabled OK button (full-screen captures `shots/section3-copy-dialog-open.png` and `shots/section3-copy-dialog-filled.png`). Typing `fedora-44-gpu-replay` and pressing Return transferred `74939/74939 KB` (exit 0).

Inside `fedora-44-gpu-replay`, every command in Section 3 ran verbatim with `IN=/home/user/QubesIncoming/update-lab` and exited 0:

1. `sudo dnf -y --repo=virtgpu-lab-vm install $P` upgraded all six core Mesa packages from `26.1.8-1.fc44` to `26.2.8-1.fc44.gpuvirtio4` (signed by key `bfe778d7f4520614`).
2. `sudo dnf --repo=virtgpu-lab-vm versionlock add $P` locked all six packages at `26.2.8-1.fc44.gpuvirtio4`.
3. `sudo install -m 0755 $IN/test-tools/render-check $IN/test-tools/vk-nonce-present /usr/bin/` placed both tools in `/usr/bin/`.
4. `sudo dnf -y --disablerepo='*' --enablerepo=virtgpu-lab-vm --enablerepo=virtgpu-lab-vm-deps install qubes-gui-agent-wayland` installed `qubes-gui-agent-wayland-0.0.1-8.allgpu.fc44` (lab-signed) and its seven Fedora 44-signed dependencies (`wlroots-0.20.2-1.fc44`, `xorg-x11-server-Xwayland-24.1.15-1.fc44`, `libseat-0.9.3-1.fc44`, `libliftoff-0.5.0-5.fc44`, `libei-1.6.0-2.fc44`, `liboeffis-1.6.0-2.fc44`, `xcb-util-errors-1.0.1-7.fc44`, key `dbfcf71c6d9f90a6`).

Stock `fedora-44-xfce` does not include `vainfo` (`which vainfo` returned not found). `qvm-shutdown --wait fedora-44-gpu-replay` exited 0.

### Section 4: create and opt in `gpu-replay` (pass)

```
qvm-create --class AppVM --template fedora-44-gpu-replay --label red gpu-replay
qvm-prefs gpu-replay virt_mode pvh
qvm-prefs gpu-replay kernel 7.4.0-rc4-next-20261127-virtgpu-guest
qvm-features gpu-replay virtio-gpu "native:$(qvm-prefs gpu-replay uuid)"
qvm-service gpu-replay gui-wayland on
qvm-start gpu-replay
```

All commands exited 0 (`xid=3`). In dom0, `qubes-virtgpu-host@3.service`, `qubes-virtgpu-xenstore@3.service`, and `xen-vhost-frontend@3.service` were `active`, `qubes-video-host@3.service` was `inactive`, `/run/systemd/system/qubes-virtgpu*` had no drop-ins, and `qubes-virtgpu-host@3.service` had no `RUST_LOG` setting and logged zero per-frame lines. As a negative control, the non-opted-in `update-lab` qube had no `/dev/dri` directory.

### Section 5: verify OpenGL, Vulkan, native-context video block, and Wayland

Wayland GUI agent (pass as written):

```
qvm-run -p gpu-replay 'systemctl is-active qubes-gui-agent-wayland.service; ls -l /run/user/1000/wayland-0'
active
srwxr-xr-x. 1 user user 0 Dec 15 22:33 /run/user/1000/wayland-0
```

Inside `gpu-replay`, `XDG_SESSION_TYPE=wayland`, `WAYLAND_DISPLAY=wayland-0`, `DISPLAY=:0` (rootless `Xwayland :0`), `qubes-compositor` was running, and `qubes-gui-agent.service` was skipped by `ConditionPathExists=!/run/qubes-service/gui-wayland`.

OpenGL on Intel `iris` (pass as written):

```
qvm-run -p gpu-replay 'render-check --native /dev/dri/renderD128'
virtio capset mask: 0x40
Mesa driver: virtio_gpu
GL renderer: Mesa Intel(R) UHD Graphics P630 (CFL GT2)
RGBA8: ff0000ff 00ff00ff
```

Exit code 0.

Vulkan on Intel `ANV` (fails as shipped; passes with multi-vendor binary and `--driver anv`):

Running the shipped `/usr/bin/vk-nonce-present` (`b1cf3c8ee43f57e99ba89fcf86e5b5eaed39af4444a64177b56fac987efd47e1`) from `qubes-virtgpu-test-r10.tar` failed with exit code 3:

```
vk-nonce-present: device 0: "Intel(R) UHD Graphics P630 (CFL GT2)" driverID 6 "Intel open-source Mesa driver": rejected
vk-nonce-present: device 1: "llvmpipe (LLVM 22.1.8, 256 bits)" driverID 13 "llvmpipe": rejected
vk-nonce-present: no Vulkan device has driverID VK_DRIVER_ID_MESA_RADV and a name without "llvmpipe" or "lavapipe"; refusing every other driver
```

Inspection showed that the tarball bundled the older RADV-only `vk-nonce-present` (`usage: vk-nonce-present [--wayland] NONCE...`). Testing the same fresh r10 install with the multi-vendor `vk-nonce-present` (`394954ddf2e4d4db5616f50f4137c504663b5e11be4fff94e7bdcb3dd67df045`, `usage: vk-nonce-present [--driver anv] [--wayland] NONCE...`) and replying `ACK` to each `PRESENTED` line passed in both X11 (Xwayland) and native Wayland modes:

```
qvm-run -p gpu-replay 'MESA_VK_WSI_DEBUG=sw /tmp/vk-nonce-present-multivendor --driver anv 1111 2222'
vk-nonce-present: device 0: "Intel(R) UHD Graphics P630 (CFL GT2)" driverID 6 "Intel open-source Mesa driver": selected
DEVICE name="Intel(R) UHD Graphics P630 (CFL GT2)" vendorID=0x8086 deviceID=0x3e9a apiVersion=1.4.354 driverVersion=0x06802008
DRIVER id=6 name="Intel open-source Mesa driver" info="Mesa 26.2.8" conformance=1.4.0.0
WINDOW id=0x00400000 width=256 height=128
vk-nonce-present: the window shows the image of nonce 1111, 8.8 ms after the GPU finished
PRESENTED nonce=1111
PRESENTED nonce=2222
vk-nonce-present: the window shows the image of nonce 2222, 11.8 ms after the GPU finished
```

Exit code 0. With `--driver anv --wayland 1111 2222`, both nonces presented via the Wayland compositor (7.6 ms and 5.8 ms, exit 0). Full-screen dom0 captures showing the 256x128 nonce window inside `gpu-replay`'s red Qubes frame were visually verified (`shots/section5-vulkan-anv-x11.png` and `shots/section5-vulkan-anv-wayland.png`).

Native-context video block (`vainfo`, fails as written due to missing package; passes after installing `libva-utils`):

Running Section 5 as written failed with exit code 127 (`/bin/bash: line 1: vainfo: command not found`). After copying Fedora 44-signed `libva-utils-2.23.0-2.fc44.x86_64.rpm` (`rpmkeys -K`: `digests signatures OK`) into `gpu-replay` and installing it:

```
qvm-run -p gpu-replay 'vainfo --display drm --device /dev/dri/renderD128'
libva info: VA-API version 1.23.0
libva info: Trying to open /usr/lib64/dri/virtio_gpu_drv_video.so
libva info: Found init function __vaDriverInit_1_23
libva error: /usr/lib64/dri/virtio_gpu_drv_video.so init failed
libva info: va_openDriver() returns 2
vaInitialize failed with error code 2 (resource allocation failed),exit
```

Exit code 3, confirming native-context media decode is blocked. `/dev/video*` did not exist inside `gpu-replay`.

## Cleanup and end state

`gpu-replay` and `fedora-44-gpu-replay` were removed, temporary files inside `update-lab` were cleaned up, and the pre-existing halted test qubes had their prior prefs restored. dom0 remained cleanly at r10 (22 `virtgpulab` packages, `7.3.7-1.qubes.virtgpulab4.fc41.x86_64`, AMD-only video packages absent, `running_vms=dom0`).

The host then rebooted cleanly back into Debian 13 (`boot_id=c4d3523f-bbd5-406a-a8d8-5382a9aaf6ce`, `os=trixie`, `6.12.121+deb13-amd64`, `xen=absent`, `BootNext` empty, `BootCurrent=0004`, RAID1 arrays `[2/2] [UU]`, `dmsetup ls` empty).

## What this replay does not show

- The network `curl` download in Section 1 and online Qubes repositories in Section 6: both used offline stand-ins on a host without a network qube.
- Intel Gen12+ iGPUs: this hardware is Coffee Lake UHD P630 (Gen9.5, `8086:3e9a`).
- AMD `qubes-video-host` and `qubes-video-va-radeonsi`: those packages are AMD-only and were omitted on Intel.
- Re-testing after fixing the tarball: `qubes-virtgpu-test-r10.tar` was tested as staged; replacing `test-tools/vk-nonce-present` and updating `HOWTO-TEST.md` require a rebuild of the release tarball and re-check of `SHA256SUMS`.
- A dom0 already upgraded to `current-testing`: the guide tells those users to stop, and that path was not tested.
