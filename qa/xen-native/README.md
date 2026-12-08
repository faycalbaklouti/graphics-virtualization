# Native contexts over the Xen device on a real AMD GPU (Xen, not Qubes)

On a rented server running Debian 13 as dom0 of Xen 4.20, a PVH guest got the Qubes virtio-GPU device through Xen, with the native profile of the Qubes GPU server running on the host's AMD Radeon GPU. The guest created a native context on that GPU. Mesa then stopped at the context's first shared buffer, because the Xen device has no host-visible memory, and fell back to software rendering. The same guest started without the device had no GPU.

This is Xen, not Qubes: there is no qubesd, no `qvm-features` and no Qubes package here. It is the only run in this repository of a native context over the Xen device with a GPU behind it. It confirms on real hardware what [the source reading](../../evidence/native-context-host-visible.txt) predicted: on the current Xen device, a native context stops at its first buffer.

## Result (run `20261208T0458Z-xen-amd4`)

| Check | Result | Evidence |
|---|---|---|
| The guest got the virtio GPU through Xen | PASS by the checker's device checks: the guest's only DRM nodes were the virtio GPU's `card0` and `renderD128`, and it had no PCI device. Recorded: XenBus reached Connected on both ends 1.46 s after the guest was unpaused, and the device used grant mappings (`grant_usage = "1"`, frontend without `--foreign-mapping`) | `native/verify-native.json`, `native/timeline.txt`, `native/xenstore-backend.txt`, `native/frontend.log` |
| The device offered only the DRM and cross-domain capsets | PASS by the checker: capset mask `0x60`. Recorded: DRM `GET_CAPS` answered | `native/verify-native.json`, `native/console.log` |
| A native context opened the AMD GPU | Recorded. The probe's `CONTEXT_INIT` on the DRM capset succeeded. The server received 4 `CtxCreate`, and virglrenderer's amdgpu context logged `amdgpu_renderer_create` 4 times | `native/console.log`, `native/server.log` |
| Host-visible memory on the device | None. `HOST_VISIBLE=0`, and the guest's debugfs reads `host visible region : 0x0 +0xffffffffffffffff` (no region) | `native/console.log` |
| Mesa's AMD driver | Stopped at its first buffer: `failed to allocate shmem buffer: Invalid argument`, then `vdrm_device_connect failed` and `amdvgpu_device_initialize failed`. Mesa fell back to `llvmpipe`. The server had created 3 mappable blobs of 16 KiB (`blob_flags=0x1`); it received no `ResourceMapBlob` and no command submission | `native/console.log`, `native/server.log` |
| Checker outside the guest ([verify_native.py](../kvm/remote/verify_native.py)) | FAIL, as expected: Mesa driver, renderer, GL vendor, shader pixels, the guest's own verdicts, and accepted submissions (0). The readback pixels themselves matched: `llvmpipe` drew them, which is why the checker also requires the vendor's driver and the GPU's accepted submissions | `native/verify-native.json` |
| The same guest without the device | Recorded, not checked by `run.sh`: an empty virtio device list, no `/dev/dri`, `guest-pci\| none`, and no backend directory in XenStore | `control/console.log`, `control/xenstore-backend.txt` |

`run.sh` records a run and does not turn the checker's verdict into its exit status; the verdict is the `CHECK verify-native` line of `native/summary.txt`. The `RUNNER` line covers startup and cleanup: `RUNNER mode=native status=1` stands for the device's XenStore backend directory, still there 15 s after `xl destroy` (`run.sh` removed it).

Drawing a frame through the Xen device needs host-visible memory on the device, or a way for the guest to share its own buffers with the server ([guest buffers](../../components/guest-blob/STATUS.md)). Neither exists yet.

## What ran

| Part | Source | SHA-256 |
|---|---|---|
| Hypervisor and tools | Debian 13 `xen-hypervisor-4.20-amd64` and `xen-utils-4.20` `4.20.4+63-g7abfd2bce2-0+deb13u1` (`xl info`: `4.20.5-pre`), credit2 scheduler, PV dom0 (Xen's default: the Xen command line has no `dom0=pvh`) | packages |
| dom0 kernel | Debian `7.3.4+deb13-amd64` (trixie-backports); the GPU is bound to `amdgpu` in dom0 | package |
| libxl for `xl create` | Debian's 4.20.4 source with [xen-pvh-layout 0001](../../components/xen-pvh-layout/) (written for 4.19.6; it applied with one 3-line offset, in the `xl.cfg` manual page), built by [libxl-build.sh](libxl-build.sh) and preloaded for `xl create` only | `libxenlight.so.4.20.0` `76075af9...` |
| Frontend | `xen-vhost-frontend` from upstream `3c14c57` with [xen-routing 0001](../../components/xen-routing/) and [xen-events 0001 to 0006](../../components/xen-events/): the binary of the [lifecycle runs](../../components/gpu-lifecycle/README.md), run as root with `--per-domain-sockets --userspace-queue-notify`. The second flag carries queue notifications in userspace, not through the kernel `ioeventfd` path that [the PV dom0 privcmd bug](../../docs/xen-integration.md#do-not-start-the-prototype-in-an-ordinary-dom0) affects | `24c886f3...` |
| GPU server | [components/virtgpu-host](../../components/virtgpu-host/), `PROFILE=native TRANSPORT=xen`, in a rootless podman container with `--network=none`, `/dev/xen/gntdev` and the host's `renderD128`; capsets `cross-domain,drm` | `qubes-virtgpu-host` `4d4947ec...`, `libvirglrenderer.so.1.11.0` `83ef820a...` (the library of the KVM Track 3 runs) |
| Guest kernel | [components/guest-kernel](../../components/guest-kernel/), `7.4.0-rc4-next-20261127-virtgpu-guest` | `vmlinuz` `d74bd0a2...` |
| Guest root | The [KVM harness](../kvm/README.md)'s native guest root (Fedora 44, Mesa 26.2.8 rebuilt with `amdgpu-virtio`), followed by a second archive with the guest kernel's modules and `/init.xen`, which loads `virtio_mmio` and `virtio_mmio_xenbus` and then runs the harness init ([guest-image.sh](guest-image.sh)) | `xen-guest-native-root.img` `95e4cd2b...` |

`native/versions.txt` and `control/versions.txt` hold the full hashes. The host and its firmware change are in [the host record](../../evidence/rented-gpu-hosts.txt) (Host A).

## What this does not show

- **Not Qubes.** No qubesd, Qubes libvirt or `qvm-features` decided anything: `xl` created the guest from `native/guest.cfg`. The control is a guest without a `virtio` line, not a Qubes opt-out.
- **No frame drawn by the GPU on Xen.** The GPU accepted no command from the guest.
- **No sandbox for the device processes.** The frontend ran as root. The server ran rootless in a container, not in the Qubes systemd sandbox of the [lifecycle hook](../../components/gpu-lifecycle/README.md).
- **One GPU, one run.** An AMD integrated GPU, PV dom0, Debian's Xen 4.20 rather than Qubes' Xen 4.19.

## Frontend observations

- **A second setup thread panics.** The frontend starts `add_device` in a new thread for every XenStore event on a device directory (`src/main.rs`), and `native/xenstore-watch.txt` shows two events for `/local/domain/0/backend/virtio/5/0`. One thread connected the device. Another returned `XBInvalidState` from the XenBus state checks in `connect_dom` (`src/xs.rs`) and panicked at `src/main.rs:87`, right after `Created device 5 / 0` (`native/frontend.log`). The device kept working. Which of the checks failed was not traced. A fix would ignore events for a device the frontend already handles.
- **The backend directory stays after `xl destroy`.** See the status note above.

## Files

| File | Purpose |
|---|---|
| `host-xen-install.sh` | Debian's Xen 4.20 next to the plain Debian boot entries, Xen as GRUB default, guest console logs |
| `libxl-build.sh` | Debian's Xen 4.20 tool libraries with the PVH virtio-mmio patch |
| `guest-image.sh` | The guest ramdisks: KVM harness root plus modules and `/init.xen` |
| `run.sh` | One guest run (`native` or `control`): frontend, paused guest, server, unpause, console, checker, cleanup |
| `evidence/20261208T0458Z-xen-amd4/` | The run above |

## How to run

On the host (Debian 13, an AMD GPU bound to `amdgpu`, rootless podman with user lingering and `dbus-user-session`, as in the [KVM harness bring-up notes](../kvm/README.md#bring-up-notes)):

1. `sudo bash host-xen-install.sh`, then reboot into Xen.
2. Create `WORK` with an `.owner` file and `art/`, `src/` and `logs/`. Copy `components/virtgpu-host`, `components/xen-pvh-layout` and `qa/kvm/remote` from this repository into `WORK/src`, keeping their paths. Put the guest kernel's `vmlinuz`, `modules.tar.zst` and `kernelrelease` into `WORK/art` as `vmlinuz-virtgpu-guest`, `guest-modules.tar.zst` and `kernelrelease`, and the frontend as `WORK/art/xen-vhost-frontend`.
3. `bash libxl-build.sh WORK`, and build the server: `podman build --build-arg PROFILE=native --build-arg TRANSPORT=xen -t localhost/xen-native-server:SUFFIX WORK/src/components/virtgpu-host`, where `SUFFIX` is what follows the last dot in `WORK`.
4. Build the KVM harness guest roots on this host (`SMOKE_HOST=host MODES="native native-control" qa/kvm/run-kvm-smoke.sh build guest-image initramfs`; building needs no KVM), then `bash guest-image.sh WORK KVM_WORK`.
5. `sudo bash run.sh WORK RUN_ID native`, then `sudo bash run.sh WORK RUN_ID control`.

## Bring-up notes

- Three earlier native attempts, kept on the lab host only, failed in the harness, not in the device. In the first, `setfacl` was missing: the copy of `host-xen-install.sh` that set up the host did not install `acl`, which was then installed by hand. In the next two, no virtio device appeared: the guest's minimal init loaded `virtio_mmio_xenbus` but not the `virtio_mmio` driver, which nothing loads without udev. The second-thread panic above was first mistaken for the cause. `guest-image.sh` now loads both modules, and the next run had `virtio0`.
- The scripts here are the run's copies, renamed. Since the run, `host-xen-install.sh` also installs `acl` and creates the guest console directory, `run.sh` lists `/dev/dri` with a glob instead of `ls`, and `libxl-build.sh` groups its `sudo apt-get` call for the log redirect.
