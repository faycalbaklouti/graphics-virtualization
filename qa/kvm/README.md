# KVM guest smoke harness: qubes-virtgpu-host (cross-domain) under crosvm

This directory boots a real KVM guest with crosvm and drives the pinned
`QubesOS/qubes-virtgpu-host` backend (commit `b81683f9`) through its cross-domain capset, the way
the backend's README describes for KVM. A second, separate track runs crosvm's own built-in
virtio-gpu (virgl and Venus) on host software renderers, as a non-native reference workload.

Everything heavy runs on the `aws` build host in rootless podman containers (Fedora 44). Nothing
here runs on Xen, in dom0 or on a Qubes system.

## Results

Run `20261203T152252Z-final`. All files referenced below are in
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

## What this does not show

- **Nothing about Xen or Qubes integration.** The backend's own README says Xen support is in
  early development. The parent run's binary was built with the `xen` feature, and that build
  cannot talk to crosvm: in the vhost crate, `xen` adds two fields to every
  `VhostUserMemoryRegion`, changing the wire format. Track 1 therefore uses a default-features
  build of the same commit.
- **Not the DRM (native context) capset.** It needs a host GPU render node, and the build host
  has none.
- **Not dmabuf.** The capset reports `supports_dmabuf=0`, and the proxy offered no
  `zwp_linux_dmabuf_v1`. Only wl_shm was exercised.
- **No sandboxing and no performance.** crosvm ran with `--disable-sandbox`, the backend ran
  unconfined, and only a single frame per client was checked.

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

A pass means: the guest's only DRM device is the virtio GPU; it offers the DRM capset and no
legacy capset; Mesa loads the GPU vendor's driver on it without a software fallback; the GL
renderer names that vendor, although the guest has no device of that vendor; and both readbacks
match (the 2-pixel image of `render-check`, then all 32768 pixels of the test image). It says
nothing about Xen: there the device has no host-visible memory, which a native context needs for
its first buffer ([source record](../../evidence/native-context-host-visible.txt)).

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
  `amdgpu`; only their containers get it. Paths must be absolute and use only `A-Za-z0-9._/-`, without `..`. Every
  value is checked locally and again on the build host, and is single-quoted for the remote shell.
- **Exit status:** nonzero if any stage fails, any requested mode fails, or a requested mode was
  not built. A failed `crosvm-gpu` build never blocks the cross-domain build, but a later `virgl`
  or `venus` request then fails. A native mode on a host without a supported render node fails
  with `reason=no-supported-gpu`. After a failure the remaining stages are skipped except
  `fetch`, which still copies that run's evidence back.
- **Verdict:** each mode writes `evidence/<run>/<mode>/summary.txt`, ending in
  `RUNNER mode=... status=0` only if every `SMOKE_RESULT` and capture check passed.
  `run-summary.txt` collects these lines for the whole run.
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
| `remote/Containerfile.host`, `remote/Containerfile.guest` | Host toolchain + Weston, and the throwaway guest root |
| `remote/guest/init` | Guest PID 1: runs the steps for the mode given on the kernel command line |
| `remote/guest/virtgpu-capset-probe.c` | DRM `GETPARAM`, `GET_CAPS` and `CONTEXT_INIT` probe for any capset |
| `remote/guest/shm-pattern-client.c` | xdg-shell client that draws the test image via wl_shm or EGL |
| `remote/guest/gl-readback-probe.c` | Offscreen GLES render plus readback check (virgl workload) |
| `remote/guest/pattern.h` | The test image shared by the guest tools (mirrored in `verify_capture.py`) |
| `tests/harness-negative.sh` | Control-flow test with a fake `ssh` and `podman`: failure propagation, fetch on failure, ownership checks, input validation, teardown scope, and the native modes without inputs, without a supported GPU and with a fixture i915 node |
| `evidence/20261203T152252Z-final/` | Console logs, capset traces, captures, verdicts and versions for each mode |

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
