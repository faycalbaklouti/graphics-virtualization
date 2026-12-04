# Frames through the virtio GPU on Qubes Xen

This harness shows a guest's Wayland surface on a host compositor **through the opted-in virtio-GPU device**. It uses the cross-domain-only Qubes server, the grant-only Xen frontend and the pinned upstream guest proxy. It runs only on a private test hypervisor installed from the R4.3.2 ISO.

**What the pixels are.** The guest client uses no shared memory: it asks the compositor for a one-pixel buffer of one colour (`wp_single_pixel_buffer_manager_v1`) and scales it to 256x128 (`wp_viewporter`). Its Wayland requests travel through the guest proxy, the virtio-GPU cross-domain rings, the Xen frontend and the Qubes server to a headless Weston in the test dom0. **Weston draws every pixel on the CPU** with its pixman renderer. The guest does no rendering, and no buffer, GPU or DMA-BUF crosses the device. A capture therefore shows that the device carried a working Wayland session, not that anything was rendered on a GPU.

## Files

| File | Runs in | Purpose |
|---|---|---|
| `Containerfile.weston` | build host | Weston 14.0.1 from Fedora 41's signed source package, headless backend, pixman renderer, kiosk shell and `weston-screenshooter` only, installed into `/opt/virtgpu-lab-weston` |
| `Containerfile.guest` | build host | the pinned `wl-cross-domain-proxy` and `solid-surface-client` for a Fedora 44 template |
| `solid-surface-client.c` | guest | one xdg-toplevel in one colour; prints `SMOKE_SURFACE_PRESENTED` after the frame callback and waits for `ACK` |
| `guest-frame` | guest | starts the proxy on the device, then the client |
| `lab-toolstack` | test dom0 | `apply` or `restore` the capability libvirt module and patched libxenlight ([procedure](../../components/pvh-config/lab/README.md)) |
| `lab-frame` | test dom0 | the run: opt-in guest, server, buffer-mapping check, frames, captures, cleanup |
| `verify_frames.py` | anywhere but the lab | checks each capture's hash and pixels; the colours are its arguments, not read from the log |

## Measured on the private R4.3.2 lab

One input directory (manifest SHA-256 `9491986857...`, every file hashed), Xen `4.19.5-2`, guest kernel `7.4.0-rc4-next-20261127-virtgpu-guest`, an opted-in, networkless PVH disposable. The only difference between the first two runs is the server binary, built from the same [recipe](../../components/virtgpu-host/Containerfile) with and without the first version of [patch 0003](../../components/virtgpu-host/0003-keep-guest-memory-mapped.patch). A later run used the final patch and the least-privilege sandbox described below.

| Check | Without 0003 | With 0003 | Evidence |
|---|---|---|---|
| Server grant mappings: idle, while one guest buffer exists, after release | 6, **6**, 6 | 6, **7**, 6 | [before](../../evidence/private-xen-frame-before-0003.txt), [after](../../evidence/private-xen-frame.txt) |
| Mappings while a frame is shown (proxy's two rings) | not run | 8 for both frames | [after](../../evidence/private-xen-frame.txt) |
| Frame `2e8b57`, checked outside the lab | not run | 32768 of 32768 pixels in one 256x128 rectangle, rest `000000` | [verdict](../../evidence/private-xen-frame-verify.json) |
| Frame `6a5acd`, a second client | not run | same | [verdict](../../evidence/private-xen-frame-verify.json) |
| Opted-out disposable, same toolstack and kernel | | no libvirt video model, no XenBus device, zero virtio GPUs | [control](../../evidence/private-xen-frame-control.txt) |
| Revision 3 of the patch, least-privilege sandbox: mappings, and frames `8a2be2` and `ffa500` checked outside the lab | | 6, 7, 6; 8 while each frame is shown; 32768 of 32768 pixels for each frame | [run](../../evidence/private-xen-frame-least-privilege.txt), [verdict](../../evidence/private-xen-frame-least-privilege-verify.json) |
| Final patch (server `be688bcf`), same sandbox: frames `4682b4` and `daa520` | | the same: 6, 7, 6; 8 per frame; 32768 of 32768 pixels each | [run](../../evidence/private-xen-frame-final.txt), [verdict](../../evidence/private-xen-frame-final-verify.json) |

Without the patch, the guest buffer exists but the server holds no mapping for it: the pointer rutabaga keeps is already unmapped, so a ring message from the host would be written through it. The harness stops there and does not run frames on that server. The checker rejects a colour one step off and the pre-fix log, which has no capture.

## What this does not show

- **No GPU rendering, native context or vendor driver.** The capset is CROSS_DOMAIN only; Weston drew with pixman on the CPU.
- **No buffer sharing.** No wl_shm pool, DMA-BUF or host-visible memory crossed the device. Clients that draw their own buffers, including guest llvmpipe, still need the buffer path in [guest-blob](../../components/guest-blob/STATUS.md).
- **No automatic lifecycle.** The harness starts the frontend and server for one domain ID by hand and stops them before the guest is destroyed. The [lifecycle extension](../../components/gpu-lifecycle/README.md), tested separately, starts and stops the server automatically; this harness does not use it.
- **The sandbox was weaker than this README first said.** The first published runs gave every unit, the server included, the `qubes` supplementary group and the host's `/run`. With exactly those settings, a probe unit [could connect to qubesd, its internal and misc sockets, xenstored, qubesdb, qmemman, the qrexec policy socket, libvirt's virtxend and the system D-Bus](../../evidence/private-xen-frame-least-privilege.txt) (lines starting `earlier server sandbox|`). No captured frame depends on this, but those runs did not have the separation the earlier wording implied. They are kept as captured.
- **What the least-privilege run shows.** Each unit is its own dynamic user with no capabilities, an empty `/run` apart from the paths it needs, and groups made for this run instead of `qubes`. Before starting the server, a probe unit with the server's settings reached Weston's socket and opened `/dev/xen/gntdev`, and nothing else in the probe's list; the run stops otherwise. The server also gets the directory of vhost sockets, which the probe does not, because it exists only once the server starts. As root, the same probe reached all of them, so the endpoints existed. The probe lists 10 sockets and 5 Xen devices; it is not a proof that nothing else is reachable, and it does not test the kernel boundary.
- **One private lab on the ISO baseline**, not an updated Qubes installation.

## Run it

On the build host: build the two images, extract the guest tools and the Weston prefix, and build the server from `components/virtgpu-host/Containerfile` with `--build-arg FEDORA=41 --build-arg PROFILE=cross-domain`. Put them, the frontend, the toolstack files and these scripts in one directory of the lab share with a `SHA256SUMS` of every file. Then, as root in the test dom0, with the guest kernel staged by [`stage-guest-kernel`](../qubes/stage-guest-kernel):

```sh
bash lab-toolstack --private-lab apply  SHARE_DIR
bash lab-frame --private-lab SHARE_DIR qubes-virtgpu-host default-dvm KERNEL --frames 8a2be2 ffa500 > frame.log
bash lab-toolstack --private-lab restore SHARE_DIR
python3 verify_frames.py frame.log 8a2be2 ffa500    # outside dom0 and the guest
```

`lab-frame` exits 0 only if the server's sandbox probe passes, the buffer stays mapped, both frames are presented and captured, and its cleanup removed the disposable, its XenStore entries, the units, the two run groups, the device ACL and every file it installed. `--hold-only` runs only the mapping check and exits 3 when the server drops the mapping.
