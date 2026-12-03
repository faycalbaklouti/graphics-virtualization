# `--gpu-device` does not choose the GPU

**Source finding, no fix here (checked 2026-12-03).** The pinned `qubes-virtgpu-host` opens `--gpu-device PATH` but does not pass that device to the native renderer. Passing the path on did not provide a strict selection guarantee in the dependent libraries, so the proposed patch was withdrawn. No security impact was demonstrated. The selector was never exercised on a real GPU: the lab host has no render node (`/dev/dri/renderD*`, the device file a program opens to use a GPU).

This concerns an administrator trying to constrain an experimental native-context server to a particular GPU. It is not an observed device-selection failure on a stock Qubes installation.

## What happens today

At upstream commit `b81683f9` the server opens `PATH` once at start-up and stores the file descriptor. Nothing reads it afterwards. Any file that can be opened for reading and writing passes, `/dev/null` included, and the flag is accepted even without the `drm` capset, where there are no native contexts at all. The renderer is given a Wayland socket path and no GPU, so virglrenderer picks the device itself: it asks libdrm for a render node by kernel driver name, for example `amdgpu` or `i915`.

## Why passing the path on is not enough

rutabaga_gfx has a "GPU path" setting, and the withdrawn patch used it. Four things then go wrong, all inside the libraries:

1. **A failed open turns into "pick one yourself".** rutabaga_gfx reopens the path each time virglrenderer asks for the device: when the renderer starts, and again for every new guest context. If that open fails, for example because the device was removed, it logs an error and returns `-1`. virglrenderer then opens a render node by driver name. On a machine with two GPUs of the same driver, the guest could end up on the other one. This follows from the code; it was not reproduced.
2. **Other paths are ignored.** A path that does not resolve to `/dev/dri/renderD*` is skipped, which also ends in `-1`.
3. **An unusable device does not stop the server.** If virglrenderer cannot start on the device, rutabaga_gfx logs "falling back to 2d" and carries on without native contexts.
4. **The path shows up on the Wayland side.** rutabaga_gfx hands the same list of paths to its cross-domain part, which then advertises one more channel type (number 2) to the guest.

The server cannot repair this alone. The reopen and the `-1` are in rutabaga_gfx. When a context is created, virglrenderer treats every negative answer as "choose for me", so there is no answer that means "fail". Keeping one descriptor open and handing out duplicates does not help either: virglrenderer takes one descriptor per guest context and closes it with the context, and duplicates would make every context share a single open of the device.

Choosing a device is also not isolation. Even a working selector would not stop the server process from opening other devices it has permission for.

## What would fix it

- virglrenderer: a way to say "use exactly this device or fail".
- rutabaga_gfx: report a failed open instead of returning `-1`, and take the GPU separately from the cross-domain paths.
- qubes-virtgpu-host: then pass the device on, and refuse to start when it cannot be honoured.

Until then it would be better for the server to reject `--gpu-device` than to accept and ignore it. If you need a particular GPU now, arrange it outside the server: start it where the process can open only one render node, for example an unprivileged container that is given a single `/dev/dri/renderD*`. This repository does not provide or test that.

## Check it yourself

Everything above comes from reading the three source trees in the table at the end, not from a test run. Each command block prints exactly the lines shown under it.

The server stores the opened device, nothing calls the accessor, and the only path it passes on is the Wayland one:

```sh
git clone -q https://github.com/QubesOS/qubes-virtgpu-host
git -C qubes-virtgpu-host checkout -q b81683f9b12d2e6aa3713da060af6aea92660d7b
git -C qubes-virtgpu-host grep -n -e gpu_device_fd -e RUTABAGA_PATH_TYPE
```

```
vhost-device-gpu/src/lib.rs:81:    gpu_device_fd: Option<OwnedFd>,
vhost-device-gpu/src/lib.rs:104:        let gpu_device_fd = if let Some(gpu_device) = self.gpu_device {
vhost-device-gpu/src/lib.rs:124:            gpu_device_fd,
vhost-device-gpu/src/lib.rs:140:    pub fn gpu_device_fd(&self) -> Option<&OwnedFd> {
vhost-device-gpu/src/lib.rs:141:        self.gpu_device_fd.as_ref()
vhost-device-gpu/src/renderer.rs:22:    RUTABAGA_MAP_CACHE_MASK, RUTABAGA_PATH_TYPE_WAYLAND,
vhost-device-gpu/src/renderer.rs:158:            path_type: RUTABAGA_PATH_TYPE_WAYLAND,
```

rutabaga_gfx 0.1.85 returns `-1` when the open fails (line 316) and when no usable path was given (line 320):

```sh
curl -sL https://static.crates.io/crates/rutabaga_gfx/rutabaga_gfx-0.1.85.crate -o rutabaga_gfx-0.1.85.crate
sha256sum rutabaga_gfx-0.1.85.crate
tar -xzOf rutabaga_gfx-0.1.85.crate rutabaga_gfx-0.1.85/src/virgl_renderer.rs |
    grep -n -e 'Default drm fd' -e 'find an available GPU' -e DEFAULT_DRM_FD
```

```
52e4747a81e5e40e8f4b0d74bab0cadf675c9a470a3d75bad5989cd7c3a64fbe  rutabaga_gfx-0.1.85.crate
76:/// Default drm fd, returning this indicates that virglrenderer should
77:/// find an available GPU itself.
78:const DEFAULT_DRM_FD: i32 = -1;
316:                    .unwrap_or(DEFAULT_DRM_FD)
320:                DEFAULT_DRM_FD
```

virglrenderer 1.3.0 answers `-1` at start, and any negative value when a context is created, by opening a render node by driver name:

```sh
git -c advice.detachedHead=false clone -q --depth 1 --branch virglrenderer-1.3.0 \
    https://gitlab.freedesktop.org/virgl/virglrenderer.git
sed -n '98,101p;176,178p' virglrenderer/src/drm/drm_renderer.c
```

```
      if (drm_fd != -1) {
         fd = drm_fd;
      } else {
         fd = drmOpenWithType(b->name, NULL, DRM_NODE_RENDER);
      int fd = drm_fd;
      if (fd < 0)
         fd = drmOpenWithType(b->name, NULL, DRM_NODE_RENDER);
```

The other statements are at these places:

- qubes-virtgpu-host: `vhost-device-gpu/src/lib.rs:104-117` (the open) and `vhost-device-gpu/src/renderer.rs:156-159` (the only path passed on).
- rutabaga_gfx 0.1.85: `src/virgl_renderer.rs:81-94` (only `/dev/dri/renderD*` counts) and `303-322` (reopen, error, `-1`); `src/rutabaga_core.rs:1503-1518` ("falling back to 2d"); `src/rutabaga_core.rs:1545-1549` and `src/cross_domain/component.rs:69-72` (every path becomes a channel; the GPU path type is 2, `src/rutabaga_utils.rs:616`).
- virglrenderer 1.3.0: `src/virglrenderer.c:944-947` and `249-250` (the two moments it asks for the device); `src/drm/drm_context.c:249` and `310` (one descriptor per context, closed with it).

| Source | Version read | Upstream on 2026-12-03 |
|---|---|---|
| [qubes-virtgpu-host](https://github.com/QubesOS/qubes-virtgpu-host) | `b81683f9b12d2e6aa3713da060af6aea92660d7b` | `main` is this commit |
| [rutabaga_gfx](https://github.com/magma-gpu/rutabaga_gfx) | 0.1.85, the version in the server's `Cargo.lock` | `main` at `e294901e49f54e95984788336062e3cdfb371bf2` behaves the same |
| [virglrenderer](https://gitlab.freedesktop.org/virgl/virglrenderer) | tag `virglrenderer-1.3.0`, `ca50e008863837e094747a69974dde3ae148aeaa` | `main` at `7b0f9d6ad3a8aca067f086fd9999a37a167d3a6e` has the same `drm_renderer.c` |
