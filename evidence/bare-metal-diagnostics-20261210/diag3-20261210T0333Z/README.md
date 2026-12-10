<!-- Published copy of the orchestrator's live record live/diag3-20261210T0333Z/README.md (sha256 1d52f568b4cf6dcacd4b53a5631a931a129b4a610f95c2a74e06110b70aef756): copy as written; the AMD host's alias replaced by `<build host>` (1); nothing else is changed. -->
# live-diag3: the frontend with --userspace-queue-notify on the bare-metal candidate - DIAGNOSTIC, NOT EVIDENCE

Brief: `research-20261209/phase3/live-diag3.md`. It continues live-diag2 (`live/diag2-20261210T0308Z/README.md`).
Run 2026-12-10 03:34-03:41 UTC on dom0 `<build host>-qubes`: candidate Qubes R4.3.2, the same boot as live-diag2
(boot_id d0b5cd55-a5ad-4200-9e82-6a10eb6583f3), Xen 4.19.6, dom0 kernel 7.3.7-1.qubes.virtgpulab3,
qubes-virtgpu-dom0 0^20261209.2203-1.virtgpulab1, VM kernel 7.4.0-rc4-next-20261127-virtgpu-guest.

## Result

`--userspace-queue-notify` got the frontend past device setup. The frontend logged `Created device 6 / 0` at
03:37:45.306, where live-diag2 attempt 1 failed with EOPNOTSUPP. Nothing else changed from that attempt: the
DeviceAllow drop-ins are the same. By the source, the flag skips IOCTL_PRIVCMD_IOEVENTFD, so this confirms the
ioeventfd reading. The running dom0 kernel lacks that ioctl because CONFIG_XEN_VIRTIO is unset.

| Check | Result | Record |
|---|---|---|
| Frontend argv in force | `... --per-domain-sockets --domid 6 --userspace-queue-notify` (pid 14411) | 03-start.txt |
| Device setup | `Created device 6 / 0`; XenStore backend and frontend both state 4 | 03-start.txt |
| Guest driver | `[drm] Initialized virtio_gpu 0.1.0 for virtio-mmio.0.auto on minor 0`; 1 capset, id 6 | 03-start.txt |
| Guest nodes | /dev/dri/card0 and /dev/dri/renderD128; `lspci -nn` printed no device | 03-start.txt |
| render-check --native, once, root, `timeout 120` | exit 0 (output below) | 04-render.txt |
| RGBA file | 8 bytes, sha256 8e56467a23ff16f4059b738417081abf48600e4d0d9958217178f2d5d4ca93f8 | 04-render.txt |
| Teardown | `Removed device 6 / 0`, `Closed device 6 / 0`; all three units Result=success | 08-revert.txt |

render-check printed, verbatim:

```
virtio capset mask: 0x40
Mesa driver: virtio_gpu
GL renderer: AMD Radeon Graphics (radeonsi, raphael_mendocino, ACO, DRM 3.64, 7.4.0-rc4-next-20261127-virtgpu-guest)
RGBA8: ff0000ff 00ff00ff
```

Pixels were not judged here; the S03 harness does that later.

## Failures

One failure recorded, and none after device setup.

| # | Unit | Exact line | When |
|---|---|---|---|
| 1 | qubes-virtgpu-host@6 | `ERROR rutabaga_gfx::virgl_renderer] drm: amdgpu_renderer_submit_fence:1173: [1\|ring count]: Invalid ring_idx value: 10 (must be in [0, 9] range)` | 03:37:41.453, at server start, before the frontend started; not fatal (known from live-diag2) |

Not counted, as in live-diag2: the frontend's `Invalidate Ioreq type is Not implemented` (4 lines at start, 18 during
render-check, 3 at shutdown; it kept running) and qubesd's WARNING for `admin.vm.device.webcam.Attached`.
The server logged nothing during render-check, and dom0's kernel log had no new lines in that window.
No device-cgroup denial occurred, so the step 5 exception was not used.

## Changes and revert

- Runtime drop-ins `90-diag.conf` for qubes-virtgpu-xenstore@ and qubes-virtgpu-host@ (DeviceAllow privcmd and
  hypercall) and for xen-vhost-frontend@ (DeviceAllow hypercall, plus the ExecStart override). The installed line, read
  from `systemctl cat`: `ExecStart=/usr/bin/xen-vhost-frontend --socket-path /run/qubes-virtgpu --per-domain-sockets --domid %i`.
  The override is an empty `ExecStart=`, then that line with ` --userspace-queue-notify` appended (02-dropins.txt).
- All three drop-ins were removed with their directories, and `daemon-reload` exited 0. 0 are left, and the template
  units show the installed ExecStart and DeviceAllow again (08-revert.txt).
- dom0's runtime work directory /run/diag3 (5 scripts and the render-check copy) was removed file by file.
- In the qube, render-check and native.rgba were in /tmp/diag3, which is tmpfs (`findmnt`), so the shutdown discarded them.
- gpu-diag2 is kept and halted, with its UUID opt-in and lab kernel unchanged. lend-probe-a was not touched.
- The lease unit and xen-watchdog were never touched (both active at the end). /run/lab-deadman-ok was only read
  (age at most 44 s at every step).
- /proc/mdstat is identical before and after (14 lines). The host is left in the candidate Qubes, same boot.

## Files

records/: 00-survey (read only), 02-dropins (steps 1-2), 03-start (step 3), 04-render (step 4), 08-revert (step 6).
scripts/: every script as run. run.sh refuses a script unless `bash -n` passes, then copies it into /run/diag3 and runs it.
render-check came from live-diag2's kit/ (sha256 71fcf8cbed1e891f04406596f47714286261884343a11f361a5c2c1e5b21658e),
checked in dom0 and in the qube. Records hold 0 sshd lines, 0 `addr=` fields, 0 IPv4-like strings and 0 serial
patterns; the 5 lines containing "audit" are section headers.
