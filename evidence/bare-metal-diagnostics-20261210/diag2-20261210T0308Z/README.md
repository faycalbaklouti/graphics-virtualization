<!-- Published copy of the orchestrator's live record live/diag2-20261210T0308Z/README.md (sha256 615ba3b644b6f49022c2af4197fd737f1e1b7e1142ef35cae405493570487cf7): copy as written; the AMD host's alias replaced by `<build host>` (1); the second build host's alias replaced by `<second build host>` (1) and by `second-build-host` in file names (1); nothing else is changed. -->
# live-diag2: the per-qube GPU pipeline on the bare-metal candidate - DIAGNOSTIC, NOT EVIDENCE

Brief: `research-20261209/phase3/live-diag2.md`, plus one orchestrator add-on during the run (frontend trace, attempt 2).
Run 2026-12-10 03:08-03:28 UTC on dom0 `<build host>-qubes`: candidate Qubes R4.3.2, boot 5 (boot_id d0b5cd55-a5ad-4200-9e82-6a10eb6583f3),
Xen 4.19.6, dom0 kernel 7.3.7-1.qubes.virtgpulab3, qubes-virtgpu-dom0 0^20261209.2203-1.virtgpulab1,
VM kernel 7.4.0-rc4-next-20261127-virtgpu-guest (qubes-virtgpu-vm-kernel 7.4.0~rc4^next20261127-2.virtgpulab1).

## Result

Two failures, in pipeline order. With the step-2 drop-ins no device-cgroup denial occurred, so none of the three
step-7 additions was used. The qube starts, but its GPU device never connects, so step 5 did not apply.

| # | Unit | Exact error line | Allowed to go further |
|---|---|---|---|
| 1 | qubes-virtgpu-host@ (GPU server) | `ERROR rutabaga_gfx::virgl_renderer] drm: amdgpu_renderer_submit_fence:1173: [1\|ring count]: Invalid ring_idx value: 10 (must be in [0, 9] range)` | nothing needed: not fatal, the unit was marked started 1 ms later |
| 2 | xen-vhost-frontend@ (device setup) | `Failed to set up device 4 / 0: Xen foreign memory failure: Os { code: 95, kind: Unsupported, message: "Operation not supported" }`, preceded by `Failed to remove the ioeventfds of device 0: ...` with the same error | nothing: not a cgroup denial, so the lane stopped here |

Known before this run and allowed in advance by step 2 (live-a's records, not re-observed): the launcher's EPERM on
/dev/xen/privcmd and /dev/xen/hypercall (xenstore@, host@) and on /dev/xen/hypercall (frontend@).

## Failure 1: ring_idx (step 6)

- The server logs only this ERROR line and one blank continuation line, in both attempts.
- It appears at server start: host@4 Starting 03:15:19.962, error 03:15:20.070, Started 03:15:20.071; frontend@4 Starting
  03:15:20.083; qubesd "Activating qube" (unpause) 03:15:20.230. Attempt 2 has the same order (host@5, error 03:23:53.834).
  live-a's diagnostic shows it too (02:58:52, domain 3). No guest context creation or submission had happened yet.
- Command line (systemd's ExecStart): `/usr/bin/qubes-virtgpu-host --socket-path /run/qubes-virtgpu/4/gpu.sock0 --capset drm
  --gpu-device /dev/dri/qubes-virtgpu-render`, after `ExecStartPre=+ qubes-virtgpu-launch server 4`. Environment:
  SYSTEMD_SLEEP_FREEZE_USER_SESSIONS=0 only. /proc/PID/cmdline was not captured: the server had exited when read.

## Failure 2: frontend EOPNOTSUPP

- Attempt 1 (domain 4): the three units start, "Host side of domain 4 ready", the qube is unpaused, the frontend logs
  "Invalidate Ioreq type is Not implemented", and 3.7 s later both EOPNOTSUPP lines. host@4 exits 0 and systemd stops
  frontend@4 and xenstore@4. `qvm-start` exits 0 and the qube keeps running without a GPU.
- XenStore after the failure: backend `/local/domain/0/backend/virtio/4/0` state 2, type virtio,device16, transport mmio,
  base 0xfc007000, size 0x1000, irq 0, shm_base 0x100000000, shm_size 0x40000000, grant_usage 1. Guest side
  `/local/domain/4/device/virtio-mmio/0` state 3, event-channel 26.
- In the qube: the lab kernel, command line `... nomodeset ... virtio_gpu.modeset=1 ...`, virtio_mmio_xenbus loaded,
  no /dev/dri, /sys/bus/virtio/devices empty, no PCI devices.
- dom0 is PV; its kernel config has `# CONFIG_XEN_VIRTIO is not set`, and CONFIG_XEN_PRIVCMD_EVENTFD is absent.
  `xen-vhost-frontend --help` offers `--userspace-queue-notify`, which the unit's ExecStart does not pass.
- Orchestrator add-on (attempt 2, domain 5): strace is not installed in dom0, so there was no ExecStart override and no
  live ioctl numbers. `RUST_LOG=trace` was in force, but the frontend logged the same 5 lines (it prints with println!).
  Its lines before the failure: "Connecting to gpu device backend over /run/qubes-virtgpu/5/gpu.sock0 socket..",
  "Host side of domain 5 ready", "Invalidate Ioreq type is Not implemented", then the two EOPNOTSUPP lines.
- Source reading, not observed: in the published frontend patch 0023, device creation ends with `set_ioeventfds(true)`
  (IOCTL_PRIVCMD_IOEVENTFD per queue) unless `--userspace-queue-notify` is set. Its Drop calls `set_ioeventfds(false)`,
  which prints the cleanup line before the setup error propagates. Patch 0001 notifies x86_64 guests with
  IOCTL_EVTCHN_NOTIFY instead of an irqfd, so IOCTL_PRIVCMD_IRQFD is not called. components/xen-events/README.md:
  on a PV dom0 the privcmd ioeventfd path is a known crash case when compiled in; use `--userspace-queue-notify`.
- Verdict: consistent with the setup failure being IOCTL_PRIVCMD_IOEVENTFD (assign), with IRQFD not involved. Not
  confirmed live: an EOPNOTSUPP from an earlier creation step would print the same two lines. The decisive check is one
  start with `--userspace-queue-notify` in a runtime ExecStart override; it was beyond this brief.

## Not done

- Step 5: no render node in the qube. render-check was staged in the <second build host> live kit (diag2-20261210T0308Z) and in kit/,
  sha256 71fcf8cbed1e891f04406596f47714286261884343a11f361a5c2c1e5b21658e (equal to r43-baseline's HANDOFF), and was
  never copied into dom0 or the qube.

## Changes and revert

- Runtime drop-ins `90-diag.conf` (xenstore@, host@: privcmd and hypercall; frontend@: hypercall) and `91-diag-trace.conf`
  (frontend@: RUST_LOG=trace): removed with their directories, `daemon-reload` exit 0, 0 left (08-revert.txt).
- gpu-diag2 kept and halted: AppVM of fedora-44-xfce, pvh, no netvm, kernel 7.4.0-rc4-next-20261127-virtgpu-guest,
  `virtio-gpu native:9aa5e1ee-922b-4380-931a-e1be39d52c11`. lend-probe-a unchanged.
- The runtime work directory /run/diag2 (script copies) was removed. No packages, nothing under /etc or /usr.
- The lease unit and xen-watchdog were never touched (active at the end); /run/lab-deadman-ok was only read.
- /proc/mdstat is identical before and after (14 lines). The host is left in the candidate Qubes.

## Notes

- Attempt 1's XenStore watcher wrote no snapshot (my bug: a pipefail status gated its `mv`) and read a wrong frontend
  path. The post-failure snapshot and 04b-more.txt cover it; the fix was tested before attempt 2.
- 04-start-1.txt holds 14 sshd audit lines with the ssh client address: private, scrub before any publication.
- No command in this lane read a disk serial; the records hold 0 by-id or serial patterns.
- Not failures: qubesd's WARNING for admin.vm.device.webcam.Attached (unrelated) and the frontend's
  "Invalidate Ioreq type is Not implemented" (it kept running).

## Files

records/: 00-survey, 01-records (step 1), 02-dropins (step 2), 02b-trace and 02c-trace-precheck (add-on), 03-create
(step 3), 04-start-1 and 04b-more (attempt 1), 04-start-2 and 05-frontend-lines-attempt2 (attempt 2), 08-revert (step 8),
second-build-host-kit. scripts/: every script as run (run.sh copies each into /run/diag2 after `bash -n`). kit/: render-check.
