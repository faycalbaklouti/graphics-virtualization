# Adversarial Code Review: Guest Memory-Lending Series

VERDICT: ACCEPT-WITH-FIXES

## Findings

### F1 — MAJOR — `client/src/vk-nonce-present.c:885-887`
- **Severity:** MAJOR
- **Location:** `client/src/vk-nonce-present.c:885-887` (also `client/src/vk-nonce-present.c:1038-1040, 1060-1066`)
- **Failing sequence:**
  1. Main thread runs `vk-nonce-present N N` (two adjacent identical nonces, permitted by `main()` at `client/src/vk-nonce-present.c:1038-1040`).
  2. For frame 0 (`i = 0`), `present(&a, N)` calls `render_and_queue(&a, N)`; Mesa's X11 WSI FIFO pthread (`x11_manage_fifo_queues` -> `x11_present_to_x11_sw` in `wsi_common_x11.c:1885`) sends `xcb_put_image` to the X server; `window_mismatch(&a, N)` reads back 32,768 matching pixels via `xcb_get_image`; `main()` prints `PRESENTED nonce=N` (`line 1063`) and receives `ACK` (`line 1065`). The X11 window pixmap still holds `N`'s pixels.
  3. For frame 1 (`i = 1`), `present(&a, N)` calls `render_and_queue(&a, N)` (`line 885`), which waits only for the GPU fence `a->done` (`line 844`) after `x11_queue_present` (`wsi_common_x11.c:2253`) pushes `image_index` onto `chain->present_queue` for the background WSI pthread, returning before the WSI pthread sends frame 1's `xcb_put_image`.
  4. Main thread immediately evaluates `while (!exposed && (wrong = window_mismatch(a, nonce)) != 0)` (`line 887`). `xcb_get_image` reads frame 0's stale pixels from `a->window`, returns `wrong == 0`, exits `present()`, and prints `PRESENTED nonce=N` (`line 1063`) before frame 1 reaches the X server (and even if frame 1's WSI presentation stalls or never arrives).
- **Why existing code does not prevent it:** `main()` (`client/src/vk-nonce-present.c:1038-1040`) does not reject adjacent equal nonces, and `present()` (`client/src/vk-nonce-present.c:885`) never clears `a->window` before `render_and_queue(a, nonce)`, so `window_mismatch()` (`client/src/vk-nonce-present.c:849-874`) cannot distinguish a newly presented frame of `nonce` from the previous frame's stale pixels.
- **Smallest fix:** Before `render_and_queue(a, nonce)` at `client/src/vk-nonce-present.c:885`, clear the window without generating an `Expose` event (`xcb_clear_area(a->conn, 0, a->window, 0, 0, WIDTH, HEIGHT);`) and synchronize with the X server (e.g. `free(xcb_get_input_focus_reply(a->conn, xcb_get_input_focus(a->conn), NULL));`). Because `mix32` is a bijection on `uint32_t`, `s->black_pixel` (`0x000000`) matches at most 256 of 32,768 pixels for any `uint32_t` nonce, forcing `window_mismatch()` to remain nonzero until the new `PutImage` lands.

### F2 — MAJOR — `client/src/present_capture.py:31-39`
- **Severity:** MAJOR
- **Location:** `client/src/present_capture.py:31-39` (also `client/src/present_capture.py:21, 49`)
- **Failing sequence:**
  1. Test runner invokes `present_capture.py OUTDIR CLIENT 1 3141592653` (`client/src/tests/present-checks.sh:14, 50`).
  2. A defective or regressed client renders nonce `1` on frame 0, prints `PRESENTED nonce=1`, receives `ACK\n`, and on frame 1 fails to advance (rendering or leaving nonce `1` in the window and printing `PRESENTED nonce=1` a second time instead of `PRESENTED nonce=3141592653`).
  3. On frame 1, `present_capture.py` parses `nonce = int(line.split("=", 1)[1])` (`line 32`) from the client's stdout (`1`), overwrites `capture-nonce-1.ppm` (`line 35`), and compares the X11 capture against `nonce_oracle.rgb(nonce)` (`line 39`) — i.e., against `1` rather than `nonces[1]` (`3141592653`).
  4. `right == 0 and wrong > 0` evaluates `True` (`line 45`), `len(results) == len(nonces)` (`2 == 2`) and `all(results)` evaluate `True` (`line 49`), and `present_capture.py` prints `2 of 2 frames matched; PASS` and exits `0` even though `3141592653` was never rendered or presented. (In addition, if `PRESENTED` is printed before `WINDOW id=`, `window` is `None` at `line 33`, raising an unhandled `TypeError` without terminating `proc`.)
- **Why existing code does not prevent it:** `present_capture.py:21` parses `nonces`, passes them to `Popen` (`line 23`), and afterwards checks only `len(results) == len(nonces)` (`line 49`); `nonces[len(results)]` is never compared against the `nonce` reported on stdout at `line 32`.
- **Smallest fix:** Track `idx = len(results)` at `client/src/present_capture.py:31`, require `window is not None and idx < len(nonces) and nonce == nonces[idx]`, compare `pixels` against `nonce_oracle.rgb(nonces[idx])`, write `capture-%d-nonce-%d.ppm` (`idx, nonces[idx]`), and terminate `proc` in a `try`/`finally` block.

### F3 — MAJOR — `kernel/7.4.0-rc4-next-20261127-virtgpu-guest/default-kernelopts-common.txt:1`
- **Severity:** MAJOR
- **Location:** `kernel/7.4.0-rc4-next-20261127-virtgpu-guest/default-kernelopts-common.txt:1` (with `kernel/build/config:9494, 11528` and `kernel/verify/kernel-requirements.sh:34-36`)
- **Failing sequence:**
  1. Dom0 boots the opted-in borrower PVH app qube with `7.4.0-rc4-next-20261127-virtgpu-guest` and the bundle's `default-kernelopts-common.txt:1`, which includes `xen_privcmd.unrestricted` and no `lockdown=` option.
  2. The built guest kernel sets `CONFIG_XEN_PRIVCMD=m` (`kernel/build/config:9494`) and `CONFIG_LSM="landlock,yama,loadpin,safesetid,integrity"` (`kernel/build/config:11528`, omitting `lockdown`).
  3. When `xen-privcmd` is loaded inside the borrower qube, Linux `param_set_bool` sets `unrestricted = true` from bare `xen_privcmd.unrestricted`. In `drivers/xen/privcmd.c:1757-1762` (`restrict_driver`), `security_locked_down(LOCKDOWN_XEN_USER_ACTIONS)` is false, so `restrict_driver()` returns early without setting `restrict_wait = true` or registering `xenstore_notifier`, leaving `target_domain = DOMID_INVALID`.
  4. Root inside the borrower GPU qube opening `/dev/xen/privcmd` bypasses Linux's CVE-2026-31788 domU target-domain restriction, violating `PLAN.md` D3 (`PLAN.md:13`: "Preserve domU restriction and lockdown; no `unrestricted=1`"; `PLAN.md:90`).
- **Why existing code does not prevent it:** The bundle recipe copies `default-kernelopts-common.txt` verbatim from Qubes' general VM `kernel.spec.in` (where `xen_privcmd.unrestricted` exists for stubdomains/driver domains) and appends `virtio_gpu.modeset=1`, while `kernel/verify/kernel-requirements.sh:34-36` checks only for `virtio_gpu.modeset=1` and never rejects `xen_privcmd.unrestricted` on this app-qube-only kernel bundle.
- **Smallest fix:** Remove `xen_privcmd.unrestricted` from `default-kernelopts-common.txt` in the `-virtgpu-guest` bundle (after confirming on a booted `fedora-44-xfce` app qube that stock guest agents do not open unrestricted `/dev/xen/privcmd`; see Unverified Items) and check `! grep -qw 'xen_privcmd\.unrestricted'` in `kernel/verify/kernel-requirements.sh`.

### F4 — MAJOR — `client/src/vk-nonce-present.c:746`
- **Severity:** MAJOR
- **Location:** `client/src/vk-nonce-present.c:746` (also `client/src/vk-nonce-present.c:199, 296, 830-845`)
- **Failing sequence:**
  1. `create_swapchain()` (`client/src/vk-nonce-present.c:520-542`) creates `a->image_count` swapchain images (4 on Mesa X11 WSI), whereas `create_commands()` (`line 746`) creates only one binary semaphore `a->rendered`.
  2. On frame 0 (`index = 0`), `render_and_queue()` submits `a->cmd` signaling `a->rendered` and `a->done` (`lines 830-832`), calls `vkQueuePresentKHR` waiting on `a->rendered` (`lines 836-841`), and waits only on `a->done` (`line 844`).
  3. On frame 1 (`index = 1`), `vkAcquireNextImageKHR` returns a different swapchain image (`1`), and `vkQueueSubmit` re-signals the same `a->rendered` semaphore (`line 830`).
  4. Because `a->done` was signaled by `vkQueueSubmit` *before* `vkQueuePresentKHR`'s semaphore wait, `vkWaitForFences(..., &a->done, ...)` does not guarantee under Vulkan 1.2 (`VUID-vkQueueSubmit-pSignalSemaphores-00067`) that presentation finished waiting on `a->rendered`: validation layers fail on frame 1, and whenever `vk-nonce-present` is run without `MESA_VK_WSI_DEBUG=sw` against a DRI3-capable X server (allowed because `print_device` at `line 296` only logs `MESA_VK_WSI_DEBUG`), Mesa's `wsi_common_queue_present` (`wsi_common.c:2888`) skips its synchronous `if (wsi->sw) WaitForFences` and dispatches an asynchronous prime SDMA blit (`radv_wsi.c:106`, `wsi_common.c:2778, 2837`), racing `vkQueueSubmit` on `a->rendered`.
- **Why existing code does not prevent it:** `struct app` (`client/src/vk-nonce-present.c:199`) holds a single `VkSemaphore rendered` rather than `a->image_count` per-swapchain-image semaphores, `render_and_queue()` (`line 844`) waits on a pre-present fence, and startup (`line 296`) does not reject missing `MESA_VK_WSI_DEBUG=sw`.
- **Smallest fix:** Allocate `VkSemaphore *rendered` of size `a->image_count` in `create_commands()` (`line 746`), index `a->rendered[index]` in `render_and_queue()` (`lines 830, 836`), and destroy all `a->image_count` semaphores in `destroy()` (`line 977`).

### F5 — MINOR — `client/src/vk-nonce-present.c:432-439`
- **Severity:** MINOR
- **Location:** `client/src/vk-nonce-present.c:432-439`
- **Failing sequence:**
  1. `create_window()` maps `a->window` with `XCB_EVENT_MASK_EXPOSURE | XCB_EVENT_MASK_STRUCTURE_NOTIFY` (`line 408`) and loops with `for (int waited_ms = 0;; waited_ms += 100)` calling `ev = next_event(a, 100)`.
  2. Premature timeout path: if a window manager delivers 100 non-terminal events before the final `Expose(count=0)` (e.g. `ReparentNotify`, `ConfigureNotify`, partial `Expose` with `count > 0`), each `next_event(a, 100)` returns immediately (~0 ms) while `waited_ms += 100` reaches `10000` in milliseconds; the next idle 100 ms poll hits `if (!ev && waited_ms >= 10000)` (`line 437`) and aborts in ~0.1 s instead of 10 s.
  3. Non-termination / UB path: if non-terminal events continue arriving every <100 ms without `Expose(count=0)`, `ev` is never `NULL`, `if (!ev && waited_ms >= 10000)` is never true, `waited_ms` overflows `INT_MAX` (signed overflow UB), and the client hangs indefinitely.
- **Why existing code does not prevent it:** `client/src/vk-nonce-present.c:432, 437` increments `waited_ms` by 100 ms per event instead of measuring wall time and skips the timeout check whenever `ev != NULL`.
- **Smallest fix:** Capture `const uint64_t start = monotonic_ns();` before the loop in `create_window()` and check `if (monotonic_ns() - start > TIMEOUT_NS) die(RC_WINDOW, ...);` on every iteration when no terminal `Expose` was seen.

### F6 — MINOR — `work/mesa-spec/mesa.spec:94`
- **Severity:** MINOR
- **Location:** `work/mesa-spec/mesa.spec:94` (`series/guest/mesa/0001-Build-with-Damdgpu-virtio-true.patch:23` and `mesa/recipe/edit-spec.py:10`)
- **Failing sequence:**
  1. Fedora's SRPM `mesa.spec` defines `%autorelease` (`work/mesa-spec/mesa.spec:4-8`) carrying the SRPM's `release_number`.
  2. `mesa/recipe/edit-spec.py:10` replaces `Release: %autorelease` with hardcoded `Release: 1%{?dist}.amdvirtio1`.
  3. Applied to any Fedora revision with `release_number >= 2` (e.g. `mesa-26.2.8-2.fc44.src.rpm`), the rebuilt packages get EVR `26.2.8-1.fc44.amdvirtio1 < 26.2.8-2.fc44`, so `dnf` in the template treats the rebuilt packages as older than stock Fedora Mesa and refuses or overwrites them.
- **Why existing code does not prevent it:** `edit-spec.py:10` discards `%autorelease` instead of appending `.amdvirtio1` to it, and `mesa/verify/install.sh` tests only against `26.2.8-1.fc44`.
- **Smallest fix:** Set `Release: %autorelease.amdvirtio1` at `work/mesa-spec/mesa.spec:94` and `mesa/recipe/edit-spec.py:10`.

## Checked and Found Correct

- `series/guest/SHA256SUMS`: all five exported patch digests match the local patch files, `HANDOFF.md`, and the `client` (`lending` branch, 4 commits) and `work/mesa-spec` (`lending` branch, 1 patch commit) trees on the build host.
- `client/src/vk-nonce-present.c:216-283`: physical-device selection requires `driverID == VK_DRIVER_ID_MESA_RADV` and rejects device names matching `llvmpipe` or `lavapipe` (case-insensitive), refusing lavapipe (`driverID=13`), Venus (`driverID=22`), and non-RADV ICDs with exit status 3 (`RC_NO_RADV`).
- `client/src/nonce.vert:1-7`, `client/src/nonce.frag:1-27`, `client/src/vk-nonce-present.c:112-141`, `client/src/nonce_oracle.py:17-37`: GPU and CPU nonce formulas are bit-for-bit identical across all 32,768 pixels (`mix32(mix32((y << 8) | x) ^ nonce)` in 32-bit unsigned modulo-$2^{32}$ arithmetic, full-screen triangle covering all `(x+0.5, y+0.5)` centers, `VK_FORMAT_R8G8B8A8_UINT` attachment copied byte-for-byte via `vkCmdCopyImage` into 8-bit `BGRA`/`RGBA` swapchain images with no float or sRGB conversion).
- `client/src/vk-nonce-present.c:364-387, 849-874, 905-910`: window readback requires a 32-bpp TrueColor visual with 8-bit contiguous RGB masks, checks `xcb_get_image_data_length(img) == 256 * 128 * 4` (preventing partial readback), decodes `image_byte_order` and channel shifts, requires 0/32,768 differing RGB pixels on `a->window` (preventing wrong-window IDs), and verifies `256x128` geometry via `GetGeometry` after confirmation.
- `client/src/vk-nonce-present.c:914-929, 964-970`: stdin protocol rejects any bytes queued or readable before `PRESENTED` (`RC_STDIN = 6`) and fails closed on EOF before `ACK`.
- `client/src/vk-nonce-present.c:625-641, 763-800`: render-pass dependencies and pipeline barriers properly order `COLOR_ATTACHMENT_WRITE_BIT -> TRANSFER_READ_BIT` on `a->target` and acquire-wait `TRANSFER_BIT -> TRANSFER_WRITE_BIT -> PRESENT_SRC_KHR` on `a->images[index]`.
- `work/mesa-spec/mesa.spec` (`series/guest/mesa/0001-Build-with-Damdgpu-virtio-true.patch`): adds only `-Damdgpu-virtio=true`, the `Release:` tag, and `%changelog`; across all Mesa 26.2.8 `meson.build` files, `with_amdgpu_virtio` only compiles `src/amd/common/virtio/*` and sets `-DHAVE_AMDGPU_VIRTIO` / `-DENABLE_DRM_AMDGPU` in `libvdrm`, `amd_common`, `radv`, `amdgpuwinsys`, `radeonsi`, and `dril`, changing no other driver or meson option.
- `work/mesa/rpmbuild/BUILD/mesa-26.2.8-build/mesa-26.2.8/src/amd/vulkan/radv_physical_device.c:2555-2557, 2886-2889` and `src/vulkan/wsi/wsi_common_x11.c:1851-1934`: `-Damdgpu-virtio=true` enables `DRM_BUS_PLATFORM` (`virtio-mmio`) probing for `"virtio_gpu"`, disables `has_userptr` (`VK_EXT_external_memory_host`), and takes `x11_present_to_x11_sw` (`xcb_put_image`) under `MESA_VK_WSI_DEBUG=sw`.
- `kernel/build/config:480, 7193-7194, 9424-9426, 9505-9507` and `kernel/7.4.0-rc4-next-20261127-virtgpu-guest/default-kernelopts-common.txt:1`: `CONFIG_XEN_PVH=y`, `CONFIG_XEN_VIRTIO=y`, `CONFIG_XEN_VIRTIO_FORCE_GRANT=y`, `CONFIG_XEN_GRANT_DMA_OPS=y`, `CONFIG_VIRTIO_MMIO=m`, `CONFIG_VIRTIO_MMIO_XENBUS=m`, `CONFIG_DRM_VIRTIO_GPU=m`, and `virtio_gpu.modeset=1` (which overrides `nomodeset` at `drivers/gpu/drm/virtio/virtgpu_drv.c:69-75` solely for `virtio_gpu`) are all present.

## Unverified Items

- **UNVERIFIED — Whether stock Qubes guest agents in `fedora-44-xfce` use `/dev/xen/privcmd` without target restriction (relates to F3):** Confirming that removing `xen_privcmd.unrestricted` from `default-kernelopts-common.txt` breaks no stock service in an opted-in PVH app qube requires booting `fedora-44-xfce` on this kernel bundle without `xen_privcmd.unrestricted` and checking `qrexec-agent` and `qubes-gui-agent`.
- **UNVERIFIED — Guest Xorg (`xorg-qubes.conf`) and Composite redirection behavior with `virtio_gpu.modeset=1` and `GetImage`:** `virtio_gpu.modeset=1` creates `/dev/dri/card0` in a guest that also has `virtio_gpu_dri.so` built with `radeonsi` `amdgpu-virtio`. Confirming that Qubes' guest Xorg does not auto-attach `/dev/dri/card0` (`AutoAddGPU`) and that `xcb_get_image` succeeds on Composite-redirected windows under `qubes-gui-agent` requires inspecting `/etc/X11/xorg-qubes.conf` in `qubes-template-fedora-44-xfce` and running S04 in a live Qubes qube.
- **UNVERIFIED — Upstream Mesa 26.2.8 `radv_amdgpu_winsys_bo_map` / `bo_unmap` residency under a 1 GiB lending window (`src/amd/vulkan/winsys/amdgpu/radv_amdgpu_bo.c:727-781`):** Upstream Mesa's `is_virtio` branch in `radv_amdgpu_winsys_bo_map` (`line 740`) returns `data` without storing `bo->cpu_map = data`, causing `radv_amdgpu_winsys_bo_unmap` (`line 766`) to return early without calling `ac_drm_bo_cpu_unmap` until BO destruction (`destroy_host_blob`). Confirming that this upstream behavior does not exhaust the 1 GiB host-visible window during RADV-over-virtio swapchain runs requires a live RADV-over-virtio execution (S03/S04).
