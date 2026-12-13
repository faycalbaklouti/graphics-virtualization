# Wayland apps in a GPU qube, each in its own Qubes window: bare-metal Qubes R4.3.2 on AMD, 2026-12-13

On one bare-metal Qubes R4.3.2 host with an AMD Radeon iGPU (PCI ID `1002:13c0`, host alias amd2), a qube opted in to the GPU ran its apps under a Wayland compositor inside the qube: round 3 of this project's GPU-capable qubes-gui-agent-wayland, on wlroots, with Xwayland for X11 apps. Each app appeared in dom0 as its own window, with a Qubes border and the qube's name. The compositor sends each window over the existing Qubes GUI protocol, so dom0 parsed no Wayland. In the qube, OpenGL ran on radeonsi and Vulkan on RADV through the native context, and a Vulkan client's two test frames reached dom0's screen with all 32,768 pixels right. The qube's GPU device offered only the DRM capset, and the GPU server in dom0 ran with `--capset drm`.

This is a step towards qubes-issues [#3366](https://github.com/QubesOS/qubes-issues/issues/3366): a qube's Wayland apps reach dom0 only through a validated path, with borders drawn by Qubes. The capset lines check bar item 8 of the [security ledger](../../docs/security-compliance.md): the render node and a Wayland socket are never in one process.

Scope: bare-metal Qubes R4.3.2 on amd2, r9, Wayland agent round 3 (agent 55022a93).

dom0 ran the r9 test packages (Xen `4.19.6-7.virtgpulab3`, `kernel-latest-7.3.7-1.qubes.virtgpulab3`, `qubes-virtgpu-dom0-0^20261210.1319-1.virtgpulab1`) with KSM off (`ksm run=0`). Nothing was installed in dom0: [`dom0-before.txt`](dom0-before.txt) and [`dom0-after.txt`](dom0-after.txt) show the same package list (`rpm -qa count=1373 sha256=3eaef3e7...`, `rpm -V qubes-virtgpu-dom0: clean`). The template `fedora-44-gpu` got the agent and the packages it needs from an offline package stage. `55022a93` is the sha256 of the agent's RPM file, `qubes-gui-agent-wayland-0.0.1-1.fc44.x86_64.rpm`. In the qube, [`agent.txt`](agent.txt) names the installed package by its RPM header digest (`1a1ca8d8...`) and gives the compositor binary's sha256 (`cf21f568...`). The agent's own patches are not published yet.

## The run

Two qubes started from that template: `wl-gpu`, opted in to the GPU with the Wayland agent enabled, and `wl-control`, where the agent was not enabled. In `wl-gpu` the session started a native Wayland client (`simple-egl`), GTK 4's demo, Firefox and Chromium on a local page that puts its WebGL renderer string in the window title, and three X11 clients through Xwayland (`xterm`, `xeyes`, `glxgears`). Then `vk-nonce-present`, a Vulkan client, presented two frames of random pixels with the nonces `2718281828` and `1234567891`, and dom0 compared its own root window with the expected pixels.

| Check | Result | Evidence |
|---|---|---|
| The agent in each qube | `wl-gpu`: `qubes-gui-agent-wayland: active`, with the compositor and Xwayland; `wl-control`: `qubes-gui-agent: active`, with Xorg | [`agent.txt`](agent.txt) |
| The session | software rendering is off in the compositor's login environment (`LIBGL_ALWAYS_SOFTWARE=1: 0`); 6 session checks pass, `session-check exit 0` | [`session.txt`](session.txt) |
| The compositor draws on the GPU | `GL renderer: AMD Radeon Graphics (radeonsi, raphael_mendocino, ...)`, `Rendering with the GPU renderer` | [`agent-journal-renderer.txt`](agent-journal-renderer.txt) |
| The apps' renderers | OpenGL: `AMD Radeon Graphics (radeonsi, ...)`; Vulkan: RADV first, and `llvmpipe` too (see below) | [`clients.txt`](clients.txt) |
| X11 apps go through Xwayland | Xwayland manages `xterm`, `xeyes` and `glxgears`, and no browser | [`clients.txt`](clients.txt) |
| Each app in its own Qubes window | 8 windows of `wl-gpu` (7 apps and Chromium's keyring prompt) and 1 of `wl-control`, each with its qube's label; in the screenshot each has a Qubes border and a `[wl-gpu]` or `[wl-control]` title | [`arranged2-windows.txt`](arranged2-windows.txt), [`dom0-root-arranged2.png`](dom0-root-arranged2.png) |
| WebGL on the GPU | Firefox's title: `WebGL renderer: AMD Radeon Graphics (radeonsi, ...)`; Chromium's: `WebGL renderer: ANGLE (AMD, AMD Radeon Graphics (radeonsi ...)` | [`arranged2-windows.txt`](arranged2-windows.txt) |
| Vulkan frames reach dom0 intact | `NONCE 2718281828 PASS: window 256x128 at 384,345, 0 of 32768 pixels wrong in the dom0 root-window crop`, and the same for `1234567891`; the client ran on `RADV RAPHAEL_MENDOCINO` | [`nonce.txt`](nonce.txt), [`dom0-root-nonce-2718281828.png`](dom0-root-nonce-2718281828.png) |
| Only the DRM capset | the server ran with `--capset drm`; in the qube, `virtio capset mask: 0x40 (/dev/dri/renderD128; ids [6] = ['DRM'])` and `CAPSET_DRM_ONLY yes`, and the kernel logged `number of cap sets: 1` | [`capset.txt`](capset.txt), [`capset-probe-2.txt`](capset-probe-2.txt) |

The client logs in `clients.txt` are kept as captured: they include the GTK demo's lines about an Asahi native context, a `restorecon` note from Firefox and a D-Bus error from Chromium. Every client's window still appears in the window list and the screenshot.

## Screenshots

Both are dom0's whole root window, 1024x768, converted to PNG from `xwd` captures. The windows were tiled through the X server.

![dom0's screen with the windows of wl-gpu and wl-control tiled](dom0-root-arranged2.png)

![dom0's screen with the first Vulkan nonce frame in the vk-nonce-present window](dom0-root-nonce-2718281828.png)

## Differences from the plan that matter

- `vulkaninfo` also lists `llvmpipe (LLVM 22.1.8, 256 bits)`, because the template has Fedora's lavapipe Vulkan driver. RADV is listed first and the nonce client chose it, but an app that picks the software device would render on the CPU.
- Chromium opened its keyring prompt ("Choose password for new keyring"), the `wl-gpu` window with an empty title. It was left open and shows in the screenshot.
- The Qubes GUI protocol carries at most 128 bytes of a window title, so the browsers' long titles are cut: Chromium's loses its ` - Chromium` suffix. dom0 shows the em dash in Firefox's title as `___`. The xterm's title is its shell prompt.
- The first capset probe failed on its own lookup: it expected the render node's device to be driven by `virtio_gpu`, and on virtio-mmio that driver is `virtio-mmio` (`CAPSET_FAIL no virtio_gpu render node` in [`capset.txt`](capset.txt)). The probe was fixed and run again: [`capset-probe-2.txt`](capset-probe-2.txt) finds the drivers `virtio-mmio` and `virtio_gpu` for the node and reads its capsets. The server and kernel lines in `capset.txt` are from the same session.

## Files

- `agent.txt`, `session.txt`, `clients.txt`, `nonce.txt`, `capset.txt` and `arranged2-windows.txt`: the outputs of the run's scripts in dom0.
- `capset-probe-2.txt` and `agent-journal-renderer.txt`: the second capset probe, and the compositor's renderer lines from the qube's boot journal.
- `dom0-before.txt` and `dom0-after.txt`: dom0's state before and after the session.
- The two screenshots. `SHA256SUMS` covers every file but this README.

## What this does not show

- The final run for this criterion. It comes with the r10 packages and round 4 of the agent, which is in progress. Round 3's review found an abort of the compositor when a focused window unmaps (R3-F1), no redraw when a window is unmapped and mapped again at the same size (R3-F2), and two Low findings. The abort didn't occur here: the compositor kept pid 616 from boot to the session check.
- The agent's code. Its patches on qubes-gui-agent-wayland and its nested-Qubes records are not published yet; this run names the agent by hash only.
- A hostile qube. Nothing here sends malformed GUI protocol messages. dom0's side of the path is Qubes' own GUI daemon (`qubes-gui-daemon-4.3.18-1.fc41` in `dom0-before.txt`).
- Video playback, Electron apps, Intel or NVIDIA GPUs, other hosts and repeated runs: one host, one iGPU, one run.
