# Native contexts over the Xen device on a real AMD GPU (Xen, not Qubes)

On a rented server running Debian 13 as dom0 of Xen 4.20, a PVH guest got the Qubes virtio-GPU device through Xen, with the native profile of the Qubes GPU server running on the host's AMD Radeon GPU. With [host-visible memory](../../components/xen-hostmem/README.md) on the device, the guest's Mesa drew a frame on that GPU. A checker outside the guest compared all 32,768 pixels that the guest read back and found none different, and it found 3 GPU command submissions that the host accepted. Without host-visible memory, the same guest stopped at its first buffer and fell back to software rendering. A guest without the device had no GPU.

This is Xen, not Qubes: there is no qubesd, no `qvm-features` and no Qubes package here.

## Result with host-visible memory (run `20261208T0855Z-shm-native-final`)

| Check | Result | Evidence |
|---|---|---|
| The guest got the virtio GPU through Xen | PASS by the checker: the guest's only DRM nodes were the virtio GPU's `card0` and `renderD128`, and it had no other display device. XenBus reached Connected | `native/verify-native.json`, `native/summary.txt` |
| A 1 GiB window for the device | libxl wrote `shm_base = "0x140000000"` and `shm_size = "0x40000000"` to the device's backend directory, and the guest's memory map has `0x140000000-0x17fffffff device reserved`. The guest's `virtio_gpu` driver reports `host visible region : 0x140000000 +0x40000000` and `HOST_VISIBLE=1` | `native/xenstore-backend.txt`, `native/console.log` |
| The device offered only the DRM and cross-domain capsets | PASS by the checker: capset mask `0x60` | `native/verify-native.json` |
| Mesa's AMD driver | PASS by the checker: Mesa driver `virtio_gpu`, GL vendor `AMD`, renderer `radeonsi` (`raphael_mendocino`, ACO) | `native/verify-native.json`, `native/console.log` |
| The frame | PASS by the checker: 0 of 32,768 pixels differ (131,072 bytes read back, FNV-1a `828a0a72358dae25` as expected), and the shader's pixels match | `native/verify-native.json` |
| GPU work accepted by the host | PASS by the checker: 3 command submissions | `native/verify-native.json`, `native/server-at-end.log` |
| How the buffers reached the guest | Recorded with kprobes in dom0: the frontend's device thread mapped 16 DMA-BUF attachments (GPU buffer objects) and pinned memfd pages twice through the new privcmd ioctl | `native/privcmd-kprobes.txt` |
| Cleanup | `CLEANUP done bad=0`: no domain, backend directory or frontend unit was left. dom0 logged no privcmd leak, and Xen's log tail has no error line | `native/summary.txt`, `native/dom0-privcmd.txt`, `native/xl-dmesg-tail.txt` |

## The same guest without a window (run `20261208T0855Z-noshm-native-final`)

| Check | Result | Evidence |
|---|---|---|
| The device | Still there: `virtio0`, XenBus Connected, capsets `0x60`. XenStore has no `shm_base` or `shm_size` | `native/summary.txt`, `native/xenstore-backend.txt`, `native/console.log` |
| Host-visible memory | None: `HOST_VISIBLE=0`, `host visible region : 0x0 +0xffffffffffffffff` | `native/console.log` |
| Mesa | Stopped at its first buffer (`failed to allocate shmem buffer: Invalid argument`, `vdrm_device_connect failed`) and fell back to `llvmpipe`. The checker reports FAIL, as it must: no `virtio_gpu` Mesa driver, no AMD renderer, no GPU submission | `native/console.log`, `native/verify-native.json` |
| Cleanup | `CLEANUP done bad=0` | `native/summary.txt` |

## A guest without the device (run `20261208T0855Z-shm-control-final`)

The guest had no virtio device and no `/dev/dri`, `guest-pci| none`, and XenStore had no backend directory for it. Cleanup reported `bad=0` (`control/console.log`, `control/xenstore-backend.txt`, `control/summary.txt`).

`run.sh` records a run and does not turn the checker's verdict into its exit status; the verdict is the `CHECK verify-native` line of `native/summary.txt`. The `RUNNER` line covers startup and cleanup.

## What ran

| Part | Source | SHA-256 |
|---|---|---|
| Hypervisor | Debian 13's Xen 4.20 source (`4.20.4+63-g7abfd2bce2-0+deb13u1`) with [xen-hostmem](../../components/xen-hostmem/) `xen/0001`, built as `4.20.5-pre-shm5`. credit2 scheduler, PV dom0 (Xen's default) | `xen.gz` `38b83a628b9e1722...` |
| dom0 kernel | Debian `7.3.4+deb13-amd64` (trixie-backports), with `xen-privcmd` built from xen-hostmem `linux/0001`. The GPU is bound to `amdgpu` in dom0 | module `e53f2dd4249ecb2b...` |
| libxl for `xl create` | Debian's 4.20.4 source with [xen-pvh-layout](../../components/xen-pvh-layout/) 0001 and the 4.20 port of 0002, built by `libxl-build.sh` and then in place for `tools/libs` and `tools/xl`. Used for `xl create` only | `libxenlight.so.4.20.0` `61acaca539663f73...`, `xl` `161fa68137caa186...` |
| Frontend | `xen-vhost-frontend` from upstream `3c14c57` with [xen-routing 0001](../../components/xen-routing/), [xen-events 0001 to 0006](../../components/xen-events/), and xen-hostmem `frontend/` 0001 to 0003 on the vhost-user-frontend crate with xen-hostmem `vhost/` 0001 to 0004. Run as root with `--per-domain-sockets --userspace-queue-notify` | `fd6d41cd9ef3fa32...` |
| GPU server | [components/virtgpu-host](../../components/virtgpu-host/), `PROFILE=native TRANSPORT=xen`, in a rootless podman container with `--network=none`, `/dev/xen/gntdev` and the host's `renderD128`; capsets `cross-domain,drm` | `qubes-virtgpu-host` `4d4947ec...`, `libvirglrenderer.so.1.11.0` `83ef820a...` |
| Guest kernel | [components/guest-kernel](../../components/guest-kernel/), `7.4.0-rc4-next-20261127-virtgpu-guest` | `vmlinuz` `d74bd0a2...` |
| Guest root | The [KVM harness](../kvm/README.md)'s native guest root (Fedora 44, Mesa 26.2.8 rebuilt with `amdgpu-virtio`), followed by a second archive with the guest kernel's modules and `/init.xen` ([guest-image.sh](guest-image.sh)), which since the first run also prints the guest's memory map | `xen-guest-native-root.img` `f1716c8e...` |

`native/versions.txt` of each run holds the full hashes. The host and its firmware change are in [the host record](../../evidence/rented-gpu-hosts.txt) (Host A).

## The first run, without host-visible memory (run `20261208T0458Z-xen-amd4`)

This run used Debian's hypervisor and privcmd, libxl with 0001 only (`libxenlight.so.4.20.0` `76075af9...`), the frontend of the [lifecycle runs](../../components/gpu-lifecycle/README.md) (`24c886f3...`, without the xen-hostmem patches) and guest root `95e4cd2b...`. It confirmed on real hardware what [the source reading](../../evidence/native-context-host-visible.txt) predicted: without host-visible memory, a native context stops at its first buffer.

| Check | Result | Evidence |
|---|---|---|
| The guest got the virtio GPU through Xen | PASS by the checker's device checks: the guest's only DRM nodes were the virtio GPU's `card0` and `renderD128`, and it had no PCI device. Recorded: XenBus reached Connected on both ends 1.46 s after the guest was unpaused, and the device used grant mappings (`grant_usage = "1"`, frontend without `--foreign-mapping`) | `native/verify-native.json`, `native/timeline.txt`, `native/xenstore-backend.txt`, `native/frontend.log` |
| The device offered only the DRM and cross-domain capsets | PASS by the checker: capset mask `0x60`. Recorded: DRM `GET_CAPS` answered | `native/verify-native.json`, `native/console.log` |
| A native context opened the AMD GPU | Recorded. The probe's `CONTEXT_INIT` on the DRM capset succeeded. The server received 4 `CtxCreate`, and virglrenderer's amdgpu context logged `amdgpu_renderer_create` 4 times | `native/console.log`, `native/server.log` |
| Host-visible memory on the device | None. `HOST_VISIBLE=0`, and the guest's debugfs reads `host visible region : 0x0 +0xffffffffffffffff` (no region) | `native/console.log` |
| Mesa's AMD driver | Stopped at its first buffer: `failed to allocate shmem buffer: Invalid argument`, then `vdrm_device_connect failed` and `amdvgpu_device_initialize failed`. Mesa fell back to `llvmpipe`. The server had created 3 mappable blobs of 16 KiB (`blob_flags=0x1`); it received no `ResourceMapBlob` and no command submission | `native/console.log`, `native/server.log` |
| Checker outside the guest ([verify_native.py](../kvm/remote/verify_native.py)) | FAIL, as expected: Mesa driver, renderer, GL vendor, shader pixels, the guest's own verdicts, and accepted submissions (0). The readback pixels themselves matched: `llvmpipe` drew them, which is why the checker also requires the vendor's driver and the GPU's accepted submissions | `native/verify-native.json` |
| The same guest without the device | Recorded, not checked by `run.sh`: an empty virtio device list, no `/dev/dri`, `guest-pci\| none`, and no backend directory in XenStore | `control/console.log`, `control/xenstore-backend.txt` |

Its `RUNNER mode=native status=1` stands for the device's XenStore backend directory, still there 15 s after `xl destroy` (`run.sh` removed it). In the final runs, the runner found the directory gone (`status=0`).

## What this does not show

- **Not Qubes.** No qubesd, Qubes libvirt or `qvm-features` decided anything: `xl` created the guests from `guest.cfg`. The control is a guest without a `virtio` line, not a Qubes opt-out.
- **One GPU.** An AMD integrated GPU, whose buffers are in system RAM, on one host. A discrete GPU's own memory (a PCIe BAR) cannot be mapped this way.
- **A test frame only.** A 256x128 readback and a shader check: no compositor, no application (browser, editor), no video decoding, and no performance numbers.
- **No sandbox for the device processes.** The frontend ran as root. The server ran rootless in a container, not in the Qubes systemd sandbox of the [lifecycle hook](../../components/gpu-lifecycle/README.md).
- **Lab builds.** The hypervisor, the privcmd module, libxl and the frontend are patched lab builds; none of the patches is upstream or packaged. The run used Debian's Xen 4.20, not Qubes' Xen 4.19.

## Frontend observations

- **A second setup thread panics.** The frontend starts `add_device` in a new thread for every XenStore event on a device directory (`src/main.rs`), and `native/xenstore-watch.txt` shows two events for the device's backend directory. One thread connected the device. Another returned `XBInvalidState` from the XenBus state checks in `connect_dom` (`src/xs.rs`) and panicked, at `src/main.rs:87` in the first run and at `src/main.rs:91` in the final runs, right after `Created device` (`native/frontend.log`). The device kept working. Which of the checks failed was not traced. A fix would ignore events for a device the frontend already handles.

## Files

| File | Purpose |
|---|---|
| `host-xen-install.sh` | Debian's Xen 4.20 next to the plain Debian boot entries, Xen as GRUB default, guest console logs |
| `libxl-build.sh` | Debian's Xen 4.20 tool libraries with the PVH virtio-mmio patch |
| `guest-image.sh` | The guest ramdisks: KVM harness root plus modules and `/init.xen` |
| `run.sh` | One guest run (`native` or `control`): frontend, paused guest, server, unpause, console, checker, cleanup. `FRONTEND`, `XEN_TOOLS` and `SHM_SIZE` select the patched frontend, libxl and window |
| `traced-native.sh` | `run.sh` in `native` mode with kprobes on the two privcmd input paths, memfd and DMA-BUF |
| `evidence/20261208T0855Z-*-final/` | The final runs above |
| `evidence/20261208T0458Z-xen-amd4/` | The first run |

## How to run

On the host (Debian 13, an AMD GPU bound to `amdgpu`, rootless podman with user lingering and `dbus-user-session`, as in the [KVM harness bring-up notes](../kvm/README.md#bring-up-notes)):

1. `sudo bash host-xen-install.sh`, then reboot into Xen.
2. Create `WORK` with an `.owner` file and `art/`, `src/` and `logs/`. Copy `components/virtgpu-host`, `components/xen-pvh-layout` and `qa/kvm/remote` from this repository into `WORK/src`, keeping their paths. Put the guest kernel's `vmlinuz`, `modules.tar.zst` and `kernelrelease` into `WORK/art` as `vmlinuz-virtgpu-guest`, `guest-modules.tar.zst` and `kernelrelease`.
3. `bash libxl-build.sh WORK`, and build the server: `podman build --build-arg PROFILE=native --build-arg TRANSPORT=xen -t localhost/xen-native-server:SUFFIX WORK/src/components/virtgpu-host`, where `SUFFIX` is what follows the last dot in `WORK`.
4. Build the KVM harness guest roots on this host (`SMOKE_HOST=host MODES="native native-control" qa/kvm/run-kvm-smoke.sh build guest-image initramfs`; building needs no KVM), then `bash guest-image.sh WORK KVM_WORK`.
5. For host-visible memory, follow [xen-hostmem](../../components/xen-hostmem/README.md#reproduce): boot the patched hypervisor and load the patched `xen-privcmd`. In the libxl tree that step 3 built, apply `components/xen-pvh-layout/xen-4.20/0002-*.patch`, run `make -C tools/include`, `make -C tools/libs` and `make -C tools/xl`, and copy `libxenlight.so.4.20.0`, `libxlutil.so.4.20.0` and `xl` into one directory. Build the frontend with the xen-routing, xen-events and xen-hostmem patches.
6. `sudo env FRONTEND=FE XEN_TOOLS=DIR SHM_SIZE=1G bash run.sh WORK RUN_ID native` (or `traced-native.sh WORK RUN_ID` with the same variables, for the kprobe counts), the same without `SHM_SIZE`, and `sudo env FRONTEND=FE XEN_TOOLS=DIR bash run.sh WORK RUN_ID control`.

## Bring-up notes

- Three early native attempts of the first run, kept on the lab host only, failed in the harness, not in the device. In the first, `setfacl` was missing: the copy of `host-xen-install.sh` that set up the host did not install `acl`, which was then installed by hand. In the next two, no virtio device appeared: the guest's minimal init loaded `virtio_mmio_xenbus` but not the `virtio_mmio` driver, which nothing loads without udev. The second-thread panic above was first mistaken for the cause. `guest-image.sh` now loads both modules, and the next run had `virtio0`.
- Two early attempts with a window, also kept on the lab host only, failed in the harness. In the first, the frontend binary lacked the xen-routing patch and exited on `--per-domain-sockets`, so no device appeared. In the second, the guest drew the frame, but the host's copy of the checker was an outdated version whose regular expression could not read the server's submission lines; the published checker accepts that run's logs.
- The scripts here are the run's copies, renamed. Since the first run, `host-xen-install.sh` also installs `acl` and creates the guest console directory, `run.sh` lists `/dev/dri` with a glob instead of `ls`, and `libxl-build.sh` groups its `sudo apt-get` call for the log redirect.
