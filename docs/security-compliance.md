# Qubes security requirements for GPU virtualization: what this lab meets

The requirements below come from the maintainers' issues under [#8552](https://github.com/QubesOS/qubes-issues/issues/8552), read on 2026-12-03. The device-process limits come from valpackett's comment on #8552. Each row says what this lab enforces, how that was tested, and what is still missing. "Tested" means a run in this repository, not a design document.

All live results come from one private Qubes R4.3.2 lab at the ISO baseline (Xen `4.19.5-2`), with a hand-started server for one disposable. None of this is a production package. No GPU was available: GPU instance quota is 0 and the increase request was denied, so nothing here touches real GPU hardware.

## The device process (valpackett, #8552)

The comment lists everything the virtio-GPU device process may have: `/dev/xen/gntdev`, the render node (when a GPU is enabled), the Wayland socket, and the vhost socket from xen-vhost-frontend. It also says that the scarier interfaces, such as `/dev/xen/privcmd`, belong only to xen-vhost-frontend, and that seccomp should restrict the grant device to the qube's domain ID.

| Requirement | Status | Evidence |
|---|---|---|
| Only the grant device among the Xen devices | **Tested.** Before the server starts, a probe unit with exactly the server's settings opens `/dev/xen/gntdev` and is denied `privcmd`, `evtchn`, `xenbus` and `gntalloc`. As root, all five open. | [run](../evidence/private-xen-frame-least-privilege.txt), lines `server sandbox|` and `dom0 root|` |
| Only the Wayland socket among the host's sockets | **Tested for 10 sockets.** The same probe reaches Weston's socket and none of qubesd's three sockets, xenstored, qubesdb, qmemman, the qrexec policy socket, libvirt's virtxend or the system D-Bus. As root, all ten accept connections. The server gets its own empty `/run` and a group made for the run. | same |
| No Qubes group membership | **Tested.** The running server's groups are checked, and the run stops if they include `qubes`. | same, line `Groups:` |
| The earlier sandbox | **Corrected.** The first published frame runs gave the server the `qubes` group and the host's `/run`. With those settings the probe reached all nine dom0 services. No frame depends on this, but those runs did not have the separation they implied. | same, lines `earlier server sandbox|`; [correction](../qa/xen-frame/README.md#what-this-does-not-show) |
| No capabilities, no new privileges, a non-root user | **Tested** in each run: `CapEff: 0000000000000000`, `NoNewPrivs: 1`, a dynamic user ID. The unit also has a private network namespace (`PrivateNetwork=yes`), which was set but not tested. | same, lines `Uid:`, `CapEff:`, `NoNewPrivs:` |
| Restrict the grant device to the qube's domain ID | **Not met.** seccomp-bpf cannot do this: the domain ID is inside the structure that `IOCTL_GNTDEV_MAP_GRANT_REF` points to, and [BPF programs may not dereference pointers](https://docs.kernel.org/userspace-api/seccomp_filter.html). A user-space supervisor that reads the structure would race with the process changing it. It needs a kernel change, a per-domain device, or a trusted broker that maps grants for the server. | `struct ioctl_gntdev_grant_ref` in `include/uapi/xen/gntdev.h` holds `domid` |
| Separate the render node from the Wayland socket (one process per context type) | **Not met.** One server process holds both when the native profile is used. The cross-domain-only profile has no render node at all. | [cross-domain-only build](../evidence/cross-domain-only-build.txt) |
| The render node | **Not tested.** No GPU hardware was available. | - |

## The upstream issues

| Issue | Requirement | Status | Evidence |
|---|---|---|---|
| [#8962](https://github.com/QubesOS/qubes-issues/issues/8962) | GPU access per qube, controlled through the Admin API | **Tested for selection.** The opt-in names the qube's own UUID, so a disposable does not inherit it from its template. A qube without it gets no device. | [UUID selection](../evidence/qubes-uuid-selection.txt), [opted-out control](../evidence/private-xen-frame-control.txt) |
| | Starting and stopping the backend for the right qube | **Not met.** The server is started by hand for one domain ID. | [virtgpu-host](../components/virtgpu-host/README.md) |
| [#8969](https://github.com/QubesOS/qubes-issues/issues/8969) | Non-native contexts disabled at build time | **Built and checked.** The cross-domain profile links no virglrenderer. The native profile now builds virglrenderer from source with the OpenGL renderer, Venus and video decoding left out, and links that. The build fails if a legacy source file was compiled or a legacy renderer string is in the library. The same check rejects Fedora's own virglrenderer 1.3.0, which has 51 such strings. The native profile was built and its unit tests passed; it was not run against a GPU. | [native-only virglrenderer](../evidence/native-only-virglrenderer.txt), [recipe](../components/virtgpu-host/Containerfile) |
| | No legacy capsets offered to the guest | **Tested live** for the cross-domain profile: the guest sees capset mask `0x20`, CROSS_DOMAIN only. | [run](../evidence/private-xen-frame-least-privilege.txt) |
| [#8984](https://github.com/QubesOS/qubes-issues/issues/8984) | Guests cannot reach the GPU's media engines | **Not met upstream.** At the pinned virglrenderer `7b0f9d6a`, neither the AMD nor the Intel native context filters which engine a guest submits to. AMD's submit handler passes the guest's IB chunk, which names the engine, to the kernel; Intel's lets the guest choose the ring and define its own engine map. There is no match for UVD, VCE, VCN, JPEG or the Intel video engines in either context. A filter belongs in virglrenderer or the kernel driver. | source read in the build image; not run on hardware |
| [#8974](https://github.com/QubesOS/qubes-issues/issues/8974) | Host side of native contexts in Rust | **Not met.** virglrenderer's native contexts are C. The server and rutabaga are Rust. | - |
| [#8972](https://github.com/QubesOS/qubes-issues/issues/8972) | dom0 kernel updates treated as security updates when GPU access is on | **Out of scope here.** It is a release-process requirement. | - |
| [#8973](https://github.com/QubesOS/qubes-issues/issues/8973) | GPU buffers reach the compositor without CPU copies | **Not met.** A guest page exported as a DMA-BUF in a guest only; nothing imported it. The frames above were drawn by Weston from single-pixel buffers. | [DMA-BUF export](../evidence/private-dmabuf-guest-kernel-receiver.txt) |
| [#8554](https://github.com/QubesOS/qubes-issues/issues/8554), [#8968](https://github.com/QubesOS/qubes-issues/issues/8968) | Testing, including a fake llvmpipe-backed device | **Partly.** A frame test through the Xen device, with a negative control and an outside checker, runs on the lab. It is not the requested fake backend. | [qa/xen-frame](../qa/xen-frame/README.md) |
| [#8963](https://github.com/QubesOS/qubes-issues/issues/8963), [#8982](https://github.com/QubesOS/qubes-issues/issues/8982) | Tell the user which qube crashed the GPU, and block it until allowed again | **Not met.** Needs GPU hardware and a lifecycle hook. | - |

## Memory the server maps

| Requirement | Status | Evidence |
|---|---|---|
| The server maps only granted pages (no foreign mapping) | **Tested.** The frontend runs without `--foreign-mapping`. The server's grant mappings rise by one for a guest buffer and fall back when it is released. | [run](../evidence/private-xen-frame-least-privilege.txt), lines `Server grant mappings` |
| Guest pages stay mapped while the server can use them | **Fixed and tested.** Before [patch 0003](../components/virtgpu-host/0003-keep-guest-memory-mapped.patch), the server unmapped a guest buffer while rutabaga still pointed into it. | [unit tests on every revision and four breakages](../evidence/guest-memory-mapped-tests.txt), [live run before the fix](../evidence/private-xen-frame-before-0003.txt) |
| A guest cannot make the server keep earlier mappings without bound | **Met for replaced backing.** The server refuses new backing while a context can see the old one. There is no overall limit on how much one qube can make the server map. | same |
| A less trusted backend cannot hang the frontend | **One case fixed.** The interrupt forwarder that this lab's xen-events patch 0001 adds read a blocking eventfd that the backend shares; a backend that read it first left the forwarder blocked, and device removal then waited for it. [Patch 0004](../components/xen-events/README.md) reads without blocking; its test times out on the old code and passes on the new. | [results](../components/xen-events/fixes-results.txt) |
| A guest cannot make a dom0 process panic | **One case fixed, others open.** In xen-vhost-frontend, a guest that selected a queue the device does not have, then read or wrote a queue register, crashed the thread that serves that guest. The [xen-events](../components/xen-events/README.md) patch 0003 now ignores those registers. Still open, found by reading the code and not run: in xen-vhost-frontend, enabling a queue with a zero descriptor address (`init_vq`); in the GPU server, a blob with `VIRTIO_GPU_BLOB_FLAG_CREATE_GUEST_HANDLE` (`todo!()`, reachable on Xen since patch 0001), a zero-length or read-only grant, or a grant that cannot be mapped (vm-memory unwraps the result). The server runs once per qube, so its panics stop only that qube's device. | [results](../components/xen-events/fixes-results.txt) |

## Defects found by review, not fixed yet

- **rutabaga_gfx, double CROSS_DOMAIN_CMD_INIT.** In 0.1.85 and 0.1.90, a guest can initialize one context twice. The second call replaces the context's state while the first worker may still run. Depending on the channel type, that worker is left running without being joined, or destroying the context waits for it forever. Found by reading the source; not run.
- **rutabaga_gfx with virglrenderer (native profile).** virglrenderer keeps the iovec array that rutabaga passed at blob creation. A cross-domain context that takes the resource's iovecs on attach frees that array when it is detached. The pinned DRM native contexts did not read the array in the code read. Found by reading the source; not run.
- **Weston's debug option, in this lab's harness.** With `--debug`, which the harness passes, Weston lets every client capture the screen. In the logged runs the guest proxy hid `weston_capture_v1` and `weston_debug_v1` (proxy lines `Hiding global`), but a guest that does not run the proxy could bind them. The headless Weston showed only the test surface. A real compositor must not be run this way.

## The Wayland side

The cross-domain channel connects a guest's Wayland client to a compositor in dom0. In the runs above, the guest proxy (`wl-cross-domain-proxy`, pinned) filtered the globals it did not know, and Weston was headless and alone. Two gaps remain for a real desktop:

- The filter runs in the guest, so a compromised guest can skip it. Filtering must happen on the host side, before the compositor. The [security-context protocol](https://wayland.app/protocols/security-context-v1) lets a compositor hide privileged globals from a tagged connection; KWin 6.7, Sway 1.11 and others list support, Weston 15.0.1 does not.
- What a guest's surface may claim (titles, decorations, positions) is not checked. For X11 windows, the Qubes GUI daemon draws the qube's coloured border and puts its name in the title; a Wayland path needs the same.

A Wayland port of the Qubes GUI is therefore not needed to show that frames cross the device, and these runs did not need it. It is needed before this channel can be used on a real desktop.
