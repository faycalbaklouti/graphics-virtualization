# KVM guest smoke harness: qubes-virtgpu-host under crosvm

This directory boots a real KVM guest with crosvm and drives the pinned
`QubesOS/qubes-virtgpu-host` backend (commit `b81683f9`) through its cross-domain capset, the way
the backend's README describes for KVM. A second, separate track runs crosvm's own built-in
virtio-gpu (virgl and Venus) on host software renderers, as a non-native reference workload. A
third track runs the server's native profile on a host with a real AMD GPU.

Everything heavy runs in rootless podman containers (Fedora 44) on the host named by
`SMOKE_HOST`: the `aws` build host for Tracks 1 and 2, a rented server with an AMD GPU for Track 3.
Nothing here runs on Xen, in dom0 or on a Qubes system.

## Results

Tracks 1 and 2: run `20261203T152252Z-final`; the files referenced in those two sections are in
`evidence/20261203T152252Z-final/`.

### Track 1: Qubes backend, cross-domain capset (passes)

KVM guest -> crosvm `--vhost-user gpu` -> `qubes-virtgpu-host --capset cross-domain` (built
without the `xen` feature) -> headless Weston on the host.

| Check | Result | Evidence |
|---|---|---|
| The guest sees only the cross-domain capset | PASS. `SUPPORTED_CAPSET_IDs=0x20`. `GET_CAPS` returns version 1, `supported_channels=0x2` (Wayland), `supports_dmabuf=0`. Cross-domain `CONTEXT_INIT` succeeds. | `crossdomain/guest-capset-trace.txt` |
| The backend served those requests | PASS. `GetCapsetInfo` and `GetCapset` once each, 3 `CtxCreate`, 6 `ResourceCreateBlob`, 2 `ResourceMapBlob` and `ResourceUnmapBlob` (vhost-user `SHMEM_MAP` into crosvm's 8 GiB host-visible region), 57 cross-domain `CmdSubmit3d`. | `crossdomain/host-capset-trace.txt`, `backend-commands.txt` |
| A guest wl_shm buffer reaches the host compositor | PASS. The host screenshot contains the guest's 256x128 test image, and all 32768 pixels match (0 differ). | `crossdomain/capture-shm.png`, `verify-shm.json` |
| A guest llvmpipe EGL frame reaches the host compositor | PASS, also pixel-exact. Guest Mesa reports `llvmpipe (LLVM 22.1.8, 256 bits)`. Its swrast path sends the frame as a wl_shm buffer: `create_pool`, `create_buffer(... 808669784 = XRGB8888)`, `attach`. | `crossdomain/capture-egl.png`, `verify-egl.json`, `console.log` |

The two clients draw the same image with different marker colours (`123456` and `c0ffee`). The
host checks each capture against the marker that guest reported, so a frame left on screen by the
previous client cannot pass.

### Track 2: non-native GPU workload, crosvm `--gpu` (passes; not the Qubes backend)

This track does not use qubes-virtgpu-host. It uses crosvm's in-process virtio-gpu (rutabaga +
virglrenderer 1.3.0). The host container has no `/dev/dri` at all, so rendering happens in host
Mesa llvmpipe/lavapipe. virgl and Venus forward the guest's OpenGL or Vulkan calls to the host.
They are the "legacy" context types that qubes-virtgpu-host deliberately does not implement, so
this track says nothing about the production cross-domain/DRM capsets.

| Check | Result | Evidence |
|---|---|---|
| virgl: guest capsets | PASS. `SUPPORTED_CAPSET_IDs=0x6` (virgl, virgl2). virgl2 `GET_CAPS` and `CONTEXT_INIT` succeed. | `virgl/guest-capset-trace.txt` |
| virgl: GL workload | PASS. Guest GL renderer is `virgl (LLVMPIPE (LLVM 22.1.8, 256 bits))`. The guest renders the test image offscreen through virgl and reads it back with 0 of 32768 pixels wrong. | `virgl/console.log` |
| Venus: guest capsets | PASS. `SUPPORTED_CAPSET_IDs=0x10` (venus). `GET_CAPS` and `CONTEXT_INIT` succeed. | `venus/guest-capset-trace.txt` |
| Venus: Vulkan device | PASS. Only the guest's virtio ICD is loaded. The device is `Virtio-GPU Venus (llvmpipe (LLVM 22.1.8, 256 bits))`, `DRIVER_ID_MESA_VENUS`. This checks device enumeration only; no Vulkan rendering was run. | `venus/console.log` |

Host-side traces for this track are limited to virglrenderer startup lines
(`no valid GPU path provided`, `gl_version 32 - es profile enabled`, `GLSL feature level 430`).
crosvm's GPU device does not log individual capset requests, even at debug level.

### Track 3: native contexts on a real AMD GPU (passes; reference only)

Run `20261208T0506Z-amd-native-final`; files in `evidence/20261208T0506Z-amd-native-final/`.
The host was a rented bare-metal server: AMD Ryzen 7 9700X with its integrated Radeon GPU
(Granite Ridge, PCI ID `1002:13c0`), Debian 13 with the backports kernel `7.3.4+deb13-amd64`, and
`amdgpu` driving render node `renderD128`. The GPU came switched off in the board's firmware and
was switched on there ([host record](../../evidence/rented-gpu-hosts.txt), Host A).

KVM guest (Fedora kernel 7.3.7, Mesa 26.2.8 rebuilt with `amdgpu-virtio`) -> crosvm
`--vhost-user gpu` -> `qubes-virtgpu-host`, native profile of
[components/virtgpu-host](../../components/virtgpu-host/README.md) (`TRANSPORT=kvm`, patches
0001-0003, virglrenderer with only the amdgpu and i915 native contexts) -> the host's `amdgpu`
render node.

| Check | Result | Evidence |
|---|---|---|
| The guest's GPU is the virtio device, with the DRM capset and no legacy one | PASS. The guest's DRM nodes are `card0` and `renderD128` of `virtio_gpu`, and its PCI list has no display device other than virtio. `SUPPORTED_CAPSET_IDs=0x60` (cross-domain, DRM). DRM `GET_CAPS` and `CONTEXT_INIT` succeed. The device offers an 8 GiB host-visible region. | `native/guest-capset-trace.txt`, `native/console.log` |
| Mesa drives the host's AMD GPU through it | PASS. Mesa driver `virtio_gpu`; GL_VENDOR `AMD`; GL renderer `AMD Ryzen 7 9700X 8-Core Processor (radeonsi, raphael_mendocino, ACO, DRM 3.64, ...)`, which names the radeonsi driver. | `native/console.log` |
| The GPU accepted the guest's work | PASS. The server log shows 3 command submissions accepted by the host's amdgpu driver (`amdgpu_ccmd_cs_submit ... r=0`), among 3 `CtxCreate`, 21 `ResourceCreateBlob`, 18 `ResourceMapBlob` and 131 `CmdSubmit3d`. The control and the 6.12 run below have 0 such submissions. | `native/backend.log`, `native/backend-commands.txt` |
| The pixels it drew are right, checked outside the guest | PASS. `render-check --native` read back `ff0000ff00ff00ff`. The readback probe drew the 256x128 test image, read it back and sent the 131072 RGBA bytes out over the serial console; `remote/verify_native.py` decoded them on the host and compared every pixel, alpha included, with the image of `guest/pattern.h`: 0 of 32768 differ. | `native/verify-native.json`, `native/console.log` |
| Negative control: Fedora's own Mesa | PASS. Same server, GPU and device; the guest root has Fedora's Mesa, which has no virtio backend for native contexts. With it the device gives only `llvmpipe`, which both checks reject: `render-check --native` refused it, and the probe reported `renderer lacks 'AMD'`. | `native-control/console.log`, `native-control/summary.txt` |

The checker's [own negative cases](evidence/20261208T0506Z-amd-native-final/native/verify-native-negative.txt):
the same console fails with the control's or the 6.12 run's server log, and with one wrong pixel,
a wrong alpha byte, a cut or missing export, another vendor, a software renderer, a legacy capset,
a second driver line or an extra DRM node.

**On this host the result followed the host kernel.** The same server and library failed on
Debian 13's stable kernel 6.12.118 and passed on the backports kernel 7.3.4; no version in between
was tried. On 6.12.118 the probe passed and Mesa started the AMD driver, then crosvm's virtual CPU
stopped with `Bad address (os error 14)` right after the server mapped the sixth buffer into the
guest (2 MiB, `res_id=8`), at the same point in both 6.12 runs. No command submission reached the
GPU, so nothing was drawn (run `20261208T0405Z-amd-native-k612`; the first 6.12 run and the
earlier 7.3.4 runs are in `evidence/track3-earlier-runs.tar.xz`). The likely cause, not bisected
here: before Linux 6.13, KVM refused guest access to host memory whose pages exist but hold no
reference count, and amdgpu's larger buffers contain such pages. The
[KVM series](https://lwn.net/Articles/993684/) that lifted this went into 6.13.

## What this does not show

- **Nothing about Xen or Qubes integration.** The backend's own README says Xen support is in
  early development. The parent run's binary was built with the `xen` feature, and that build
  cannot talk to crosvm: in the vhost crate, `xen` adds two fields to every
  `VhostUserMemoryRegion`, changing the wire format. Track 1 therefore uses a default-features
  build of the same commit.
- **Native contexts only on KVM, and on one GPU.** Tracks 1 and 2 never use the DRM capset.
  Track 3 does, on one AMD integrated GPU, with crosvm's host-visible memory. The Xen device has
  such memory only with the [xen-hostmem](../../components/xen-hostmem/README.md) lab patches: on
  the same host under Xen, a native context stopped at its first buffer without them and drew
  with them ([qa/xen-native](../xen-native/README.md)). No Intel GPU was tested (only `amdgpu` has run).
  The server's container was given a single render node, so GPU selection was not exercised.
- **Not dmabuf.** The capset reports `supports_dmabuf=0`, and the proxy offered no
  `zwp_linux_dmabuf_v1`. Only wl_shm was exercised.
- **No sandboxing and no performance.** crosvm ran with `--disable-sandbox`, the backend ran
  unconfined (in Track 3 with the host's render node in its container), and only a single frame
  per client was checked. Track 3 drew one image per check; no Vulkan, video or GPU fault was
  tried.

## How Track 1 is wired

```text
guest client (shm-pattern-client: wl_shm, or Mesa llvmpipe EGL)
  -> wl-cross-domain-proxy c6ce1ca8 in the guest ($XDG_RUNTIME_DIR/wayland-proxy)
  -> /dev/dri/renderD128 (virtio_gpu, cross-domain context, host-visible blobs)
  -> crosvm 4f7ef557 on KVM, generic vhost-user frontend (SHMEM flag 0x0040_0000)
  -> qubes-virtgpu-host b81683f9 (rutabaga cross-domain)
  -> Weston 15.0.1 headless (pixman renderer, kiosk shell, 640x480)
  -> weston-screenshooter PNG -> remote/verify_capture.py (pixel-exact check)
```

The guest prints `SMOKE_SURFACE_PRESENTED` only after Weston's frame callback has fired. It then
keeps the surface mapped until the host has taken the screenshot and written `ACK` to the guest's
serial console.

## How Track 3 is wired

```text
guest: render-check --native, gl-readback-probe  (Mesa 26.2.8 rebuilt with the AMD and Intel virtio backends)
  -> /dev/dri/renderD128 (virtio_gpu, DRM native-context capset, host-visible blobs)
  -> crosvm 4f7ef557 on KVM, generic vhost-user frontend
  -> qubes-virtgpu-host, native profile of components/virtgpu-host (TRANSPORT=kvm;
     virglrenderer 7b0f9d6a with the AMD and Intel DRM native contexts only)
  -> the host's i915 or amdgpu render node
```

A pass means, as `remote/verify_native.py` checks outside the guest (`verify-native.json`): the
guest's DRM nodes are the virtio GPU's `card0` and `renderD128`, and its PCI list has no display
device other than virtio; the device offers the DRM capset, with at most CROSS_DOMAIN beside it;
Mesa uses its `virtio_gpu` driver, with GL_VENDOR and the GL renderer naming the GPU's vendor and
no software rasterizer; `render-check` read back its 2 shader pixels; the guest exported the RGBA
bytes of the 256x128 test image it read back, and every pixel matches `guest/pattern.h`; the
guest's own verdicts pass; and the server log shows the host GPU driver accepting at least two
command submissions, one per drawing program. Only amdgpu's log line is known, so an Intel run
fails that last check until its line is added. It says nothing about Xen;
[qa/xen-native](../xen-native/README.md) runs the same checker there.

`native-control` is its negative control: the same server and host GPU, but the guest root with
Fedora's own Mesa, which has no virtio backend for these native contexts
([record](../../evidence/guest-mesa-native-context-options.txt)). It passes only if the DRM
capset is offered and both `render-check --native` and the readback probe refuse the device.

## Run it

From this directory (requires `ssh aws` reaching a host with podman and `/dev/kvm`):

```sh
./run-kvm-smoke.sh                     # all stages in a new work dir; prints SMOKE_WORK=... RUN_ID=...
SMOKE_HOST=gpuhost MODES="native native-control" ./run-kvm-smoke.sh   # Track 3 and its control on a host with an AMD or Intel GPU
export SMOKE_WORK=/srv/qubes-lab/runs/qa-kvm.AbC123   # the value printed above
./run-kvm-smoke.sh run fetch           # rerun the guests on the existing builds
MODES=crossdomain ./run-kvm-smoke.sh run fetch
RUN_ID=<earlier id> ./run-kvm-smoke.sh fetch
./run-kvm-smoke.sh teardown
tests/harness-negative.sh              # control-flow test with fixtures, no KVM or network
```

- **Work dirs:** without `SMOKE_WORK`, each invocation creates a fresh `qa-kvm.XXXXXX` under
  `SMOKE_BASE` (default `/srv/qubes-lab/runs`) and writes an owner marker `.qa-kvm-owner`
  (`qa-kvm-` plus 8 random hex digits). Image, container and label names derive from that
  marker, so separate work dirs never share names. Both scripts refuse a work dir without the
  marker, so cleanup cannot touch a directory the harness did not create. Do not run two
  invocations in the same work dir at once.
- **Inputs:** `SMOKE_HOST` (default `aws`), `SMOKE_BASE`, `SMOKE_WORK`, `CARGO_SEED` (an existing
  cargo `registry` directory to copy instead of downloading), `MODES` (any of
  `crossdomain virgl venus native native-control`; default the first three) and `RUN_ID`
  (default: timestamp plus a random suffix; an existing run id is refused). Only the requested
  modes' parts are built. The two native modes need a host render node bound to `i915` or
  `amdgpu`; only their containers get it. With `amdgpu`, use a host kernel newer than 6.12:
  Debian 13's 6.12.118 failed (see Track 3). Paths must be absolute and use only `A-Za-z0-9._/-`, without `..`. Every
  value is checked locally and again on the build host, and is single-quoted for the remote shell.
- **Exit status:** nonzero if any stage fails, any requested mode fails, or a requested mode was
  not built. A failed `crosvm-gpu` build never blocks the cross-domain build, but a later `virgl`
  or `venus` request then fails. A native mode on a host without a supported render node fails
  with `reason=no-supported-gpu`. After a failure the remaining stages are skipped except
  `fetch`, which still copies that run's evidence back.
- **Verdict:** each mode writes `evidence/<run>/<mode>/summary.txt`, ending in
  `RUNNER mode=... status=0` only if every `SMOKE_RESULT` and `CHECK` line passed and the mode's
  outside checks exist (`verify-shm` and `verify-egl` for `crossdomain`, `verify-native` for
  `native`). `run-summary.txt` collects these lines for the whole run. The 20261203 evidence
  shows the earlier label `CAPTURE` for the `CHECK` lines.
- **Failures keep their evidence:** the runner writes console, captures and guest/host capset
  traces on every exit path, so a failing mode keeps whatever it collected.
- **Teardown** removes this work dir's containers, the images labelled
  `qa.kvm.harness=<marker>` and its build trees. It keeps `harness/`, `runs/` and `logs/`.
- **Time:** the first build takes about 15 minutes (crosvm is built twice). The three guest runs
  take under 30 seconds together.

Commands as run inside the host container (from `remote/run-smoke.sh`):

```sh
# Track 1
weston --backend=headless --renderer=pixman --shell=kiosk --socket=wayland-host \
    --width=640 --height=480 --idle-time=0 --debug
WAYLAND_DISPLAY=wayland-host qubes-virtgpu-host --socket-path "$XDG_RUNTIME_DIR/gpu.sock" --capset cross-domain
crosvm run --disable-sandbox --cpus 2 --mem 4096 \
    --serial type=stdout,hardware=serial,num=1,console=true,stdin=true \
    --vhost-user "gpu,max-queue-size=1024,socket=$XDG_RUNTIME_DIR/gpu.sock" \
    --initrd guest-root.cpio.zst -p "console=ttyS0 panic=-1 loglevel=4 rdinit=/init smoke.mode=crossdomain" vmlinuz
# Track 2 (host env: LIBGL_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe VK_DRIVER_FILES=.../lvp_icd.x86_64.json)
crosvm-gpu run ... --gpu backend=virglrenderer,context-types=virgl:virgl2,egl=true,surfaceless=true,gles=true ...
crosvm-gpu run ... --gpu backend=virglrenderer,context-types=venus,vulkan=true,egl=true,surfaceless=true \
    --gpu-render-server path=/usr/libexec/virgl_render_server ...
```

## Files

| Path | Purpose |
|---|---|
| `run-kvm-smoke.sh` | Local entry point: syncs `remote/`, `qa/render/render-check.c` and the server recipe (`components/virtgpu-host`), runs stages on the build host, fetches evidence |
| `remote/stages.sh` | Build-host stages: pinned sources, images (with `native`: the native server image and the native guest root), builds, initramfs, runs, teardown |
| `remote/build.sh` | In-container builds: backend (no `xen`), crosvm (vhost-user only, and `gpu,virgl_renderer`), proxy, guest tools including `render-check` |
| `remote/run-smoke.sh` | One guest run per mode (`crossdomain`, `virgl`, `venus`, `native`, `native-control`), screenshots, traces, verdict |
| `remote/mkinitramfs.sh` | Packs a guest root (Fedora 44 kernel 7.3.6-200.fc44, Mesa 26.2.8) as a zstd initramfs |
| `remote/Containerfile.guest-native` | The guest root with Mesa 26.2.8 rebuilt with `amdgpu-virtio` and `intel-virtio-experimental` |
| `remote/verify_capture.py` | Pixel-exact pattern check of a capture (Pillow, `python3-pillow` in the host image) |
| `remote/verify_native.py` | Check of a native run outside the guest, from its console and the server log: the guest's DRM nodes and PCI list, the capsets, `virtio_gpu`, GL vendor and renderer, the shader bytes, the exported readback pixels against `pattern.h`, the guest's verdicts, and the GPU's accepted submissions |
| `remote/Containerfile.host`, `remote/Containerfile.guest` | Host toolchain + Weston, and the throwaway guest root |
| `remote/guest/init` | Guest PID 1: runs the steps for the mode given on the kernel command line |
| `remote/guest/virtgpu-capset-probe.c` | DRM `GETPARAM`, `GET_CAPS` and `CONTEXT_INIT` probe for any capset |
| `remote/guest/shm-pattern-client.c` | xdg-shell client that draws the test image via wl_shm or EGL |
| `remote/guest/gl-readback-probe.c` | Offscreen GLES render plus readback check (virgl and native workloads); prints the hash of the pixels it read and, with `GLPROBE_RGBA_FILE`, writes them out |
| `remote/guest/pattern.h` | The test image shared by the guest tools (mirrored in `verify_capture.py`) |
| `tests/harness-negative.sh` | Control-flow test with a fake `ssh` and `podman`: failure propagation, fetch on failure, ownership checks, input validation, teardown scope, and the native modes without inputs, without a supported GPU and with a fixture i915 node |
| `evidence/20261203T152252Z-final/` | Tracks 1 and 2: console logs, capset traces, captures, verdicts and versions for each mode |
| `evidence/20261208T0506Z-amd-native-final/` | Track 3 and its control, the checker's verdict, and the checker's negative cases (`native/verify-native-negative.txt`) |
| `evidence/20261208T0405Z-amd-native-k612/` | Track 3 on the host kernel 6.12.118: crosvm's virtual CPU stopped and nothing was drawn |
| `evidence/track3-earlier-runs.tar.xz` | Four earlier Track 3 runs, as captured (see Bring-up notes) |

## Bring-up notes

- crosvm's `minijail-sys` needs libclang for bindgen. `clang-devel` is therefore in the host
  image.
- Host packages: Fedora 44 `cargo` 1.100 builds crosvm, which pins Rust 1.88. Weston 15.0.1,
  virglrenderer 1.3.0, Mesa 26.2.8.
- Guest and VM: crosvm boots the Fedora kernel directly, with the whole guest root as the
  initramfs (252 MB zstd, 2 vCPUs, 4 GiB).
- Images get their label from a build argument right after `FROM`. A fixture build showed that
  the one unlabelled `ARG` layer is removed together with its labelled children (0 leftovers).
  No full image rebuild with these Containerfiles has been run since the evidence run.
- The evidence run used the harness from before the review fixes: the old `stages.sh`, fixed
  image names, and a built-in PNG decoder. `run-smoke.sh`, the guest code and the run commands
  are unchanged since, so the captures still stand. `crossdomain/reverify-pillow.txt` rechecks
  them with the Pillow checker: both pass, and a wrong marker or a single changed pixel fails.
  `tests/harness-negative.sh` covers the new control flow (42 checks, all passing).
- Earlier development runs remain on the build host under
  `/srv/qubes-lab/runs/virtgpu.9xi0drYu/kvm/runs/`, with build logs in `logs/`, separate from the
  final evidence. That directory predates the owner marker and is not a harness work dir:
  - `20261203T151732Z-cd1`: Track 1 passed, but both clients drew identical images. That is why
    the marker colours were added.
  - `20261203T152008Z-all1`: the first virgl readback failed inside my probe, which asked EGL for
    window configs on the surfaceless platform. It was fixed by requesting pbuffer configs.
- Track 3 host: Debian 13 with `podman`, `firmware-amd-graphics` and no `nomodeset` on the kernel
  command line (the provider's default had it). Rootless podman also needed lingering for the
  user (`loginctl enable-linger`) and `dbus-user-session`; without them `podman build` failed at
  its first `RUN` step with `sd-bus call: Interactive authentication required`.
- The native guest Mesa builds `iris` too, which needs `mesa-clc` at build time, and that needs
  clang, libclc, the SPIR-V LLVM translator and SPIR-V tools. `Containerfile.guest-native`
  installs them, as Fedora's `mesa.spec` does.
- `evidence/track3-earlier-runs.tar.xz` holds the Track 3 runs before the final one:
  - `20261208T0341Z-amd-native`: the first attempt, on kernel 6.12.118. `guest/init` read
    `smoke.mode=` with `[a-z]*`, so `native-control` ran the native steps on Fedora's Mesa: its
    control result is a native failure, not a control result. The init now reads its command line
    word by word.
  - `20261208T0354Z-amd-native-k73`: the first pass, on kernel 7.3.4.
  - `20261208T0359Z-amd-native-verified`: the Track 3 result published first. The probe printed
    only the hash of the pixels it read, and the checker compared that hash.
  - `20261208T0504Z-amd-native-pixels`: the guest exported its pixels, and the checker failed this
    good run: its pattern for an accepted submission wanted `seqno=` followed by no space, but
    virglrenderer logs `seqno={v=59 a=1}`. The fixed pattern was tried on this run's server log
    (pass) and on the control's and the 6.12 run's (fail) before the final run.
- One line of `remote/run-smoke.sh` changed after the final run, so its `versions.txt` records the
  earlier file. Bash dropped the quotes of the fallback for a check file without a verdict
  (`verdict: MISSING`), so such a file failed a mode only through its list of required checks.
  All check files of the final run had verdicts.
