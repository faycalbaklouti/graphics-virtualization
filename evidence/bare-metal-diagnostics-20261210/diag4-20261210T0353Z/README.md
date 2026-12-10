<!-- Published copy of the orchestrator's live record live/diag4-20261210T0353Z/README.md (sha256 31ff54dd5b6950726a73ad19e5be70ebb20e2f522bd9cb05770e70fe96af935f): copy as written; the AMD host's alias replaced by `<build host>` (1); the second build host's alias replaced by `<second build host>` (5) and by `second-build-host` in file names (2); nothing else is changed. -->
# live-diag4: S04's path on the bare-metal candidate (Vulkan client in a GPU qube, its window in dom0, dom0's capture) - DIAGNOSTIC, NOT EVIDENCE

Brief: `research-20261209/phase3/live-diag4.md`. It continues live-diag3 (`live/diag3-20261210T0333Z/README.md`) and reuses its scripts.
Run 2026-12-10 03:54-04:12 UTC on dom0 `<build host>-qubes`: candidate Qubes R4.3.2, the same boot as live-diag2 and live-diag3
(boot_id d0b5cd55-a5ad-4200-9e82-6a10eb6583f3), Xen 4.19.6, dom0 kernel 7.3.7-1.qubes.virtgpulab3, qubes-virtgpu-dom0
0^20261209.2203-1.virtgpulab1, VM kernel 7.4.0-rc4-next-20261127-virtgpu-guest, template fedora-44-xfce with the lab Mesa
26.2.8-1.fc44.amdvirtio1.

## Result

The Vulkan client never drew a frame. vk-nonce-present selected the RADV device, then failed to create its swapchain. The GPU
server could not export the buffer as a dma-buf ("Operation not permitted"), the guest's blob creation and mapping were refused,
and Mesa returned VK_ERROR_MEMORY_MAP_FAILED. The client exited 1 before its first frame: no `PRESENTED` line, no ACK, and no
window of gpu-diag2 was seen in dom0. dom0 already has an X session S04 can use, but it lacks `xwd` and `xwininfo`, and its
screensaver is active.

| Check | Result | Record |
|---|---|---|
| Display manager | lightdm.service active (running), enabled | 01-display |
| X session | session 1: user `user`, seat0, tty1, Type=x11, Class=user, Display :0, active; lab autologin drop-in | 01-display |
| X server | one: `/usr/bin/X -core -noreset :0 -seat seat0 -auth /run/lightdm/root/:0 -nolisten tcp vt1 -novtswitch`; socket X0 | 01-display |
| Output | DP-1 of card0 (`ast`, the BMC's VGA, boot_vga=1), connected, primary, 1024x768 at 60 Hz; amdgpu card1 has only Writeback-1 | 01-display |
| Capture test, step 1 | `env: 'xwd': Permission denied`, exit 126, 0 bytes: `xwd` and `xwininfo` are not installed; `xprop` and `xrandr` are | 01-display, 01b-tools |
| Blanking | `The screensaver is active`, not inhibited; xss-lock (xflock4), xfce4-power-manager; DPMS on, `Monitor is Off`; LockedHint=no | 09-blanking, 09b-lockstate |
| Start | diag3's drop-ins and override; frontend argv ends `--domid 7 --userspace-queue-notify`; `Created device 7 / 0`; XenStore state 4 on both sides; one qubes-guid for gpu-diag2 | 03-start |
| Guest device | `Initialized virtio_gpu 0.1.0 ... on minor 0`; 1 capset, id 6; host memory window 1 GiB; `-blob_guest_shareable` | 03-start |
| Vulkan in the qube | no vulkaninfo (vulkan-tools not installed); 12 ICD files, including radeon (RADV), lvp and virtio | 04-vulkan |
| Client binary | sha256 066cb3fe...5c99 matched on <second build host>, in the workstation stream, in dom0 and in the qube | 04a, 04b, 05a |
| Client run | exit 1 at `vkCreateSwapchainKHR`, VkResult -5 | 05b-client |
| Window in dom0 | 0 windows of gpu-diag2 before the run and 2 s after it | 05b-client |
| Capture, step 4 | not taken: no `PRESENTED` line, and `xwd` is absent | 05b-client |

Command, in S04's form (default user `user`, which got `DISPLAY=:0`; no Vulkan driver variable), under dom0's `timeout 300`:
`qvm-run --no-autostart -p gpu-diag2 'cd /tmp/diag4 && MESA_VK_WSI_DEBUG=sw timeout 120 ./vk-nonce-present 94442574 1725632833 2>&1; echo CLIENT_EXIT=$?'`.
Its whole output, in order (the masked value is a Vulkan conformance version, see Files):

```
could not connect vdrm
Error opening virtio-gpu device for Asahi native context
vk-nonce-present: device 0: "AMD Radeon Graphics (RADV RAPHAEL_MENDOCINO)" driverID 3 "radv": selected
vk-nonce-present: device 1: "llvmpipe (LLVM 22.1.8, 256 bits)" driverID 13 "llvmpipe": rejected
DEVICE name="AMD Radeon Graphics (RADV RAPHAEL_MENDOCINO)" vendorID=0x1002 deviceID=0x13c0 apiVersion=1.4.354 driverVersion=0x06802008
DRIVER id=3 name="radv" info="Mesa 26.2.8" conformance=<ipv4-masked>
vk-nonce-present: MESA_VK_WSI_DEBUG=sw
MESA: error: failed to map handle: Invalid argument
vk-nonce-present: vkCreateSwapchainKHR(a->device, &ci, NULL, &a->swapchain): VkResult (-5)
CLIENT_EXIT=1
```

Window limit: the client maps its X window (`create_window`, vk-nonce-present.c:429) before the swapchain call and prints
`WINDOW` only after it. It ended within 50 ms of its first line. A window that reached dom0 that briefly would not show in lists
taken before and 2 s after. The qubes-guid log of gpu-diag2 holds one line, `Icon size: 128x128`.

## Failures

Four recorded, in order. Number 4 is the first failure of the client's path; the lane stopped there (step 5).

| # | Where | Exact line | When, effect |
|---|---|---|---|
| 1 | dom0, step 1 capture test | `env: 'xwd': Permission denied`, then `xwd_exit=126 bytes=0` | 03:54:17. `rpm -q`: `package xwd is not installed`, same for xwininfo. S04's collector calls `xwd -root -silent`, `xwininfo -root -tree` and `xprop -id` (lendqa/collectors/gpu.py:37-41). The lane went on: step 1 changes nothing and step 4 makes the capture conditional |
| 2 | qubes-virtgpu-host@7 | `drm: amdgpu_renderer_submit_fence:1173: [1\|ring count]: Invalid ring_idx value: 10 (must be in [0, 9] range)` | 03:57:37, at server start; not fatal (known from live-diag2 and live-diag3) |
| 3 | qubes-virtgpu-host@7 | `drm: amdgpu_ccmd_create_ctx:762: [3\|Err(data provided is not nul terminated)]: amdgpu_cs_ctx_create2(prio=512) failed (Permission denied)`, then the same with `prio=1023` | 04:06:54.318, as the client started; not fatal: the client went on to create its device |
| 4 | server, guest kernel, client | server, twice: `drm: amdgpu_renderer_export_opaque_handle:301: [3\|Err(data provided is not nul terminated)]: failed to get dmabuf fd: Operation not permitted`; then three times each (res_id 20, 21, 20; op 1, 1, 2): `Couldn't find res_id: 20 [amdgpu_ccmd_bo_va_op]`, `amdgpu_bo_va_op_raw failed: op: 1 res_id: 20 offset: 0x0 size: 0x20000 ...`, `BO_VA_OP: dispatch failed: -22 (Invalid argument)`. Guest: `*ERROR* response 0x1205 (command 0x10c)`, `response 0x1203 (command 0x208)`. Client: `MESA: error: failed to map handle: Invalid argument`, VkResult -5, exit 1 | 04:06:54.36; fatal: no swapchain, no frame |

Decoding and a likely cause, not verified on this kernel. Per upstream `include/uapi/linux/virtio_gpu.h`: 0x10c is
RESOURCE_CREATE_BLOB and 0x1205 ERR_INVALID_PARAMETER; 0x208 is RESOURCE_MAP_BLOB and 0x1203 ERR_INVALID_RESOURCE_ID. The later
0x1200 (ERR_UNSPEC) replies answer 0x202 CTX_ATTACH_RESOURCE, 0x207 SUBMIT_3D and 0x203 CTX_DETACH_RESOURCE. Upstream amdgpu
(master, read 2026-12-10) refuses dma-buf export with -EPERM for userptr buffers and for buffers created with
AMDGPU_GEM_CREATE_VM_ALWAYS_VALID (`amdgpu_dma_buf.c:429-431`). It refuses context priorities above normal without CAP_SYS_NICE
or DRM master with -EACCES (`amdgpu_ctx.c:105-114`); that fits failure 3 for a server without capabilities. Which flags the
swapchain buffer carried was not observed. live-diag3's render-check (radeonsi) did not hit this path.

Not counted, as in live-diag2 and live-diag3: the frontend's `Invalidate Ioreq type is Not implemented` (4 at start, 9 in the
client window, 3 at shutdown; it kept running); qubesd's WARNING for `admin.vm.device.webcam.Attached`; the client's two Asahi
probe lines (Mesa's Asahi driver found no Asahi context; the client then chose RADV). No device-cgroup denial occurred, so the
step 5 exception was not used. dom0's kernel log had no entries in the client window. All three units stayed active.

## What S04 needs in dom0

- Nothing for the session: lightdm logs `user` in to xfce (`/etc/lightdm/lightdm.conf.d/50-lab-autologin.conf`: autologin-user=user,
  autologin-user-timeout=0, autologin-session=xfce). X clients need `DISPLAY=:0` and a cookie: the session's
  `XAUTHORITY=/run/lightdm/user/xauthority` (read from xfce4-session's environment), or the server's `/run/lightdm/root/:0`.
- Nothing for the screen: X already drives the BMC's VGA at 1024x768, so live-c's `video=` fallback is not needed. The amdgpu
  has no display connector.
- Install `xwd` and `xwininfo` (Fedora 41 packages). Neither is in the lab's local dom0 repo (23 files), and no qube has a
  NetVM (`qvm-ls`, 00-survey), so they must be staged.
- Deactivate and inhibit the screensaver and DPMS for the run, then restore them: saver timeout 600 s, DPMS standby 600 s and
  off 900 s. Not tested here; a root capture taken while the saver is active would show the saver, not the qube's window.
- Unchecked, because no window appeared: S04's window match (`"[gpu-diag2] vk-nonce-present"` with ` 256x128+` in
  `xwininfo -root -tree`).

## Changes and revert

- dom0: diag3's runtime drop-ins `90-diag.conf` (DeviceAllow privcmd and hypercall for xenstore@ and host@; hypercall and the
  ExecStart override for frontend@). The installed line, read from `systemctl cat`:
  `ExecStart=/usr/bin/xen-vhost-frontend --socket-path /run/qubes-virtgpu --per-domain-sockets --domid %i`; the override appends
  ` --userspace-queue-notify` (02-dropins). Removed with their directories; `daemon-reload` exit 0; 0 left; the template units
  show the installed ExecStart and DeviceAllow again (08-revert).
- dom0's work directory /run/diag4: the scripts and the client copy were removed by name (08-revert), then the revert script and
  the directory (08c-workdir). The two read-only follow-ups after the revert (09, 09b) ran over ssh stdin and left no file.
- The qube: the client sat in /tmp/diag4 on tmpfs (05a), discarded at shutdown. gpu-diag2 is kept, halted, with its opt-in
  `native:9aa5e1ee-922b-4380-931a-e1be39d52c11` and lab kernel unchanged. lend-probe-a was not touched.
- <second build host>: scratch /srv/qubes-lab/runs/lending-live-kit/diag4-client.rwKmWL held only `guest/client/vk-nonce-present`, extracted
  from 20261209T2315Z's set B (04a). It was removed by name, and 0 diag4 directories are left (08b). qubes-4.3.2-live was not
  touched. The workstation held the client only in memory (04b).
- No package was installed in dom0 or the template. The lease unit and xen-watchdog were never touched (both active at the
  end). /run/lab-deadman-ok was only read (age at most 60 s at every step).
- /proc/mdstat is identical before and after (14 lines). The host is left in the candidate Qubes, same boot.

## Files

records/: 00-survey, 01-display, 01b-tools, 01c-lendqa (step 1, read only), 02-dropins and 03-start (step 2), 04-vulkan
(step 3), 04a-second-build-host-extract, 04b-stream, 05a-prep, 05b-client (step 4), 08-revert, 08b-second-build-host-cleanup, 08c-workdir (step 6),
09-blanking and 09b-lockstate (read only, after the revert).
scripts/: every script as run. run.sh refuses a script unless `bash -n` passes, copies it into /run/diag4 and runs it there;
<second build host> scripts and the follow-ups went over ssh stdin after the same `bash -n` gate. The ACK loop of 05b-client was dry-run
locally first against three fake clients (normal, exit 3, silent); each ended as expected.
Filters: before anything is stored, lines naming audit, sshd, `addr=` or RemoteHost are dropped and IPv4 shapes are masked.
Records up to 05a used a broader mask that also hid four-part version numbers (04-vulkan's vulkan-loader version). From 05b on,
only valid IPv4 octets are masked, which still hides 05b's conformance version. Scan of all records: 0 sshd, `addr=`,
RemoteHost or audit lines, 0 IPv4 shapes, 0 serial or by-id patterns, 0 private-key headers, 0 <second build host> instance IDs, 0 <second build host> or
workstation addresses. No command in this lane read a disk serial.
