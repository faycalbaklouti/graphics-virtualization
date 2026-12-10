<!-- Published copy of the orchestrator's live record live/vk-20261210T0629Z/README.md (sha256 e645667bd6cbf5c27ca85f93d24d5b6d4f393d7c7db74a100db159dd95d020ce): copy as written; the AMD host's alias replaced by `<build host>` (1); the second build host's alias replaced by `<second build host>` (4) and by `second-build-host` in file names (3); nothing else is changed. -->
# live-vk: patched RADV and patched GPU server on the bare-metal candidate - DIAGNOSTIC, NOT EVIDENCE

Brief: `research-20261209/phase3/live-vk.md`, launched by `phase3/live-vk-launch.md`.
Run 2026-12-10 06:29-06:33 UTC on dom0 `<build host>-qubes`. The host ran the candidate Qubes R4.3.2 on boot
d0b5cd55-a5ad-4200-9e82-6a10eb6583f3, the same boot as live-diag2 to live-diag5. It had qubes-virtgpu-dom0
0^20261209.2203-1.virtgpulab1. The qube was gpu-diag2 (VM kernel 7.4.0-rc4-next-20261127-virtgpu-guest, template fedora-44-xfce).
Inputs: round 2's live script, round 1's stage (patched `libvulkan_radeon.so`, patched `qubes-virtgpu-host`) and
vk-nonce-present round 3.

## Result

FAIL: 4 of 5 verdicts passed. The client worked. The patched RADV created its swapchain, opened its 256x128 window and
presented both nonces, and the guest got no error response. The patched server still failed to export 5 blobs as dma-bufs,
so `server_exported_every_blob_it_needed` fails. The run and the verdicts command both exited 1.

```
VERDICT driver_is_the_patched_radv PASS
VERDICT client_window_and_both_nonces_presented PASS
VERDICT server_exported_every_blob_it_needed FAIL (5 export errors, 56 journal lines)
VERDICT guest_blob_create_and_map_answered_ok PASS (0 error responses, 15 dmesg lines)
VERDICT server_runs_the_patched_binary PASS
```

First error, in the journal of qubes-virtgpu-host@45 at 06:30:19.006215 UTC, 37 ms before the first `PRESENTED` line:
`drm: amdgpu_renderer_export_opaque_handle:301: [3|Err(data provided is not nul terminated)]: failed to get dmabuf fd: Operation not permitted`.
Four identical lines followed, the last at 06:30:19.016052. The server logs no resource id or flags with them. So this run
does not show which blobs failed, or whether the client needed them.

Client lines from the transcript (dom0 UTC; the masked value is the Vulkan conformance version):

```
06:30:18.999 < DRIVER id=3 name="radv" info="Mesa 26.2.8 (git-26b7104b6f)" conformance=<ipv4-masked>
06:30:19.023 < WINDOW id=0x00e00000 width=256 height=128
06:30:19.043 < PRESENTED nonce=143091399
06:30:19.057 < PRESENTED nonce=3055880737
06:30:19.064 < CLIENT_EXIT=0
06:30:19.079 < QVM_RUN_EXIT=0
```

Server journal lines matching dmabuf, export, ERROR or panic: 8. Five are the export errors above. Three are known lines:
`Invalid ring_idx value: 10 (must be in [0, 9] range)` at server start (06:30:11), then
`amdgpu_cs_ctx_create2(prio=512) failed (Permission denied)` and the same with `prio=1023` as the client started (06:30:18.99).
There was no panic line.

Guest dmesg: `[drm] Initialized virtio_gpu 0.1.0 for virtio-mmio.0.auto on minor 0`. It had 0 drm error lines and 0
`response 0x12.. (command 0x10c|0x208)` lines. The other two `virtio_gpu` matches are the kernel command line (`virtio_gpu.modeset=1`).

Compared with live-diag4 (same qube and client, stock server and stock RADV): there, 2 export errors made blob creation and
mapping fail (guest 0x1205 and 0x1203), and `vkCreateSwapchainKHR` returned -5. Here, with both patches, blob creation and
mapping were answered without error and the client exited 0. Export errors still occur, 5 this time.

## Checks

| Check | Result | Record |
|---|---|---|
| Inputs on <second build host> and the workstation | Script `0b8482fc...`, server `3f19584d...` (the script's EXP_SRV), client `066cb3fe...5c99`. The client was re-extracted from set B 20261209T2315Z, as live-diag4 did. `sha256sum -c SHA256SUMS` passed for the 3 stage files on both hosts | 00-second-build-host-extract, 01-ws-stage |
| Inputs in dom0 `/run/vk-export` | 8 files, each matching; `sha256sum -c` exit 0 | 03-dom0-stage |
| State before (step 1) | Boot d0b5cd55, marker 33 s, 0 virtgpu or frontend drop-ins, 0 mask links, only Domain-0 running, gpu-diag2 halted with opt-in `native:9aa5e1ee-922b-4380-931a-e1be39d52c11`, lease and xen-watchdog active | 02-state-before |
| live-diag4 `02-dropins.sh` | Exit 0, three `90-diag.conf`, `daemon-reload` exit 0 | 04-dropins |
| `bash vk-export-live.sh run gpu-diag2` | Exit 1 (`failed_verdicts=1`), 06:30:09-06:30:27. `qvm-start` exit 0, xid 45, all three units active. Server exe sha256 = EXP_SRV. The 3 files had the same sha256 in the qube as in dom0, with 0 unresolved libraries. 2 ACKs sent | 05-launch, 05-live-run |
| live-diag4 `08-revert.sh` | Exit 0: drop-ins left 0, dirs left 0, `daemon-reload` exit 0 | 06-revert |
| State after | As in step 1, apart from the copied files. Units @45 inactive, `Result=success`; gpu-diag2 halted, opt-in unchanged | 07-state-after |
| Verdicts (step 4) | 4 PASS, 1 FAIL, exit 1 | 08-verdicts, 09-lines |
| Cleanup (step 5) | `/run/vk-export` and the run directory removed by name (17 commands, all exit 0); <second build host> scratch removed | 11-cleanup, 12-second-build-host-cleanup |

## What this does not show

- Pixels were not judged, and this is not S04's capture (dom0 has no `xwd`).
- The server binary and RADV are round 1's diagnostic builds, not the packages.
- Which blobs failed to export, their flags, and whether the client used them.
- It is one run of one client in one qube.

## Changes and undo

- dom0 units: live-diag4's runtime drop-ins (`90-diag.conf` on the three unit templates), plus the script's server drop-in
  `91-vk-export.conf` (`BindReadOnlyPaths` of the patched server). The script removed its own drop-in, and `08-revert.sh` removed
  the rest; 0 were left (07-state-after).
- dom0 files: `/run/vk-export` (8 staged files, `live-run.out`, `live-run.done`) and the script's run directory
  `/run/vk-export-run-20261210T063009Z`. Both were removed by name (11-cleanup).
- gpu-diag2 was started once (xid 45), then shut down by the script (`qvm-shutdown` exit 0). Its copies in `/tmp/vk-export`
  were on tmpfs and are gone. Its opt-in, kernel and memory settings did not change.
- <second build host>: the scratch directory `lending-live-kit/live-vk-client.GpNnzB` was removed (12-second-build-host-cleanup).
- The lease unit and xen-watchdog were never touched. `/run/lab-deadman-ok` was only read; its age was at most 38 s at every
  step. There was no reboot.
- Five old unit instances for domains 1-3 (failed or dead, from this boot's first starts) were present before and after.
  They were not touched.

## How it was run

- `scripts/driver.py` ran each dom0 step over ssh and kept ssh's own exit status. It filtered the output before writing it.
- The live run was started detached (`scripts/launch-live.sh`: `bash -n` and sha256 gate, then `setsid`). It was watched for its
  done marker (`scripts/wait-live.sh`), so an ssh drop could not end it halfway.
- Each helper was tested first. Verdicts on an empty transcript gave 5 FAIL and exit 5. The launcher passed a fake script's
  arguments and exit status and refused a relaunch. The wait loop was tested for done, deadline and ssh failure. extract.sh was
  tested on positive and must-not-match lines.
- extract.sh ran twice. The first run's summary header named the filtered words, so the filter dropped it. The header was
  reworded and the journal lines widened, and 09-lines is the second run.
- dom0's two transcript copies (`transcript.txt` and `live-run.out`) were identical (`cmp` exit 0). 05-live-run is that transcript.
- `scripts/`: every script as run. `vk-export-live.sh` is round 2's checkpoint 1. `diag4-02-dropins.sh` and
  `diag4-08-revert.sh` are live-diag4's scripts, byte for byte.

## Filters and scans

- Before anything was stored, lines naming audit, sshd, `addr=` or RemoteHost were dropped, and valid IPv4 shapes were masked.
  This dropped 13 guest dmesg lines (10-qube-dmesg). It masked the Vulkan conformance version in 05-live-run and 09-lines.
- Scan of records/ (17 files): 0 IPv4 shapes, 0 <second build host> addresses or instance ids, 0 sshd, audit, `addr=` or RemoteHost lines,
  0 private-key headers, 0 workstation host names. The 4 `serial` matches in 10-qube-dmesg are driver and unit names
  (`Serial: 8250/16550 driver`, `usbserial`, `serial-getty`), not disk serials. No command in this lane read a disk serial.
  scripts/ and this README name the filter words only in filter code and in this section.
