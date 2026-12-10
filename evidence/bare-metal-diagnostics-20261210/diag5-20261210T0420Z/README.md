<!-- Published copy of the orchestrator's live record live/diag5-20261210T0420Z/README.md (sha256 ab350f9e5ffc5507af3906e3c40b97639aae94787d057da6f5be1d57d0423b03): copy as written; the AMD host's alias replaced by `<build host>` (1); the second build host's alias replaced by `<second build host>` (3) and by `second-build-host` in file names (0); nothing else is changed. -->
# live-diag5: dry run of live-b's memory cases on the bare-metal candidate - DIAGNOSTIC, NOT EVIDENCE

Brief: `research-20261209/phase3/live-diag5.md`, plus the orchestrator's note on S09 (probe-lender borrowers).
Run 2026-12-10 04:36-06:12 UTC on dom0 `<build host>-qubes`, candidate Qubes R4.3.2, boot d0b5cd55-a5ad-4200-9e82-6a10eb6583f3.
Xen 4.19.6 (`/boot/xen-4.19.6.config`: `# CONFIG_TRACEBUFFER is not set`), dom0 kernel 7.3.7-1.qubes.virtgpulab3.
lend-qa ee19d00 (lending-r5-s01b) and the art-r4 probes from the <second build host> live kit, sha256-checked in dom0 (01-check.txt).
Verdicts printed here are provisional: lend-qa's verifiers are still being tightened.

## Result

`DIAG5 DONE`: S09, S05, S07, S08, S10 and S06 ran. The stop rule did not fire. Nothing on the lend path pinned a page,
and no borrower, dom0 or hypercall access reached a lent page. Two real failures and several harness or setup failures
were found (below).

## Three run ids

| Run id | Borrower setup | Cases |
|---|---|---|
| diag5-20261210T0420Z | as packaged: the frontend holds each window | S09 (every OPEN EEXIST, then EBADF) |
| diag5b-20261210T0459Z | frontend stopped after start | S09 (dom0 side valid; guests hung, so the guest side is invalid) |
| diag5c-20261210T0531Z | frontend replaced by a no-op (runtime drop-in) before start | S05, S07, S08, S10, S06, S09 |

## Per case (diag5c unless named)

| Case | Probes' results | Provisional verdict | Kernel / Xen lines |
|---|---|---|---|
| S09 | restricted OPEN of another qube EPERM; overlap EEXIST; misaligned EINVAL; child mm EPERM; ro-write, loss, no-slot writes each crashed the borrower; races 50 rounds, max 0.579 ms, guest `stale=0`; OOM unit `Result=oom-kill` | FAIL: 4 Xen-trace, 2 KUnit-log, authorized-rw (`READBACK gen 6 pages=64 bad=48 first_bad=16`: the 16 lent pages are correct) | 0 kernel; 3 expected `lender replied 0x2, crashing domain` |
| S05 | pageout: 64 resident, `resident=0` after PAGEOUT, guest refault gen 2 `bad=0`, readback `bad=0`; truncate: borrower write crashed; move-pages: `ENODEV` (one NUMA node) | FAIL: 5 Xen-trace, move-distinct-nodes (single node, not a failure per live-b) | 0 kernel; 1 expected crash |
| S07 | 1000 refault rounds and 1000 helper rounds; 1 GiB sweep 81501 ns; guest `stale=0` | FAIL: 10 Xen-trace, guest-no-stale (16011/16520 `gen=-1` torn reads, 0 real), round-revokes 813/1000, guest-before-rounds | 0 / 0 |
| S08 | borrower cells on the window: copy-in and copy-out `rc=-14`, grant-copy `status=-9`, decrease/populate did nothing; collect then crashed (harness), so dom0 and IOMMU cells were not collected; dom0 foreign map run by hand (14-s08-dom0-manual.txt): window `frame_err=-22` present and revoked, RAM control `frame_err=0` | FAIL: 12, all from the collector crash | 0 / 0 |
| S10 | del, munmap, exec, close and borrower-death all ran; each borrower crashed on its next access | FAIL: 31 Xen-trace, invocation (subset), KUnit log | 0 kernel; 8 expected crashes |
| S06 | 1 MiB VRAM BO lent (256 pages); guest reads `bad=0` after VRAM evict, GTT evict and GPU use; readback `bad=0`; pin trace 309 entries, 0 with a lend frame | FAIL: 3 Xen-trace only; no-lend-path-pins and pin-tracer-control PASS | 0 / 0 |

S07 refault rounds (probe `elapsed_ns`): min 1.317 ms, median 1.447 ms, p99 1.579 ms, max 3.016 ms, 0 over 250 ms.
Helper rounds max 2.985 ms. The 1 GiB sweep took 0.0815 ms with 64 pages resident; sweep-bound itself needs the Xen trace.

Not run, with the reason:
- S10 lender-death: gpu-diag2's VM kernel has no lending ioctl (`OPEN ... errno=ENOTTY`, 0 `lend_` symbols; 05-lender-check.txt).
  Xen's policy was never reached.
- S10 XID reuse: Qubes cannot recreate a qube with a chosen XID; it needs a reboot or a domid wrap.
- S08 IOMMU part (brief); S08 peer cells (no peer tool in lend-qa's context).

## Findings

Real, for the rebuild:
1. The candidate Xen is built without `CONFIG_TRACEBUFFER`. xentrace fails with "Function not implemented" (ENOSYS),
   so every Xen-trace check in S05-S10 fails. Enable it in the lab Xen build.
2. Stopping xen-vhost-frontend@<xid> while its qube runs hung all 6 such qubes. One vCPU never ran again, and CPU0
   soft-locked (`BUG: soft lockup - CPU#0 stuck for 1013s! [rcu_exp_gp_kthr:18]`). qrexec timed out after one call,
   and qvm-shutdown failed (qvm-kill needed). The cause is unverified; a vCPU waiting on the dead frontend's ioreq
   server fits (09-confirm-mask.txt).

Harness and context (lend-qa lane):
3. With automatic services on, the frontend holds each opted-in qube's lend session from start (`anon_inode:[privcmd-lend]`
   in xen-vhost-frontend@26; the probe's OPEN gets EEXIST: 09-confirm-mask.txt). A probe-lender case (S05-S10) needs a
   borrower whose window has no other lender. Stopping the frontend hangs the guest (finding 2), and a runtime mask makes
   qubesd refuse the start ("Unit ... is masked"). Only a no-op frontend worked (11-noop-frontend.txt).
4. S08 collect crashes on its first dom0 cell: `stdin=` gets a str (`TypeError: memoryview: a bytes-like object is required`).
5. S07 guest-no-stale counts `gen=-1` torn reads as decreasing (0 real lower generations; stale_split.py on <second build host>).
6. S09 authorized-rw reads back all 64 memfd pages while the guest fills only the 16 lent ones.
7. KUnit logs were not staged in dom0 (S09, S10).
8. Likely, unverified: S07 round-revokes and guest-before-rounds may come from tracefs ring-buffer overwrite (7 KB per CPU).

## Changes and undo

- Runtime drop-ins 90-diag.conf (live-diag3's DeviceAllow and `--userspace-queue-notify`) and 91-diag-noop.conf
  (frontend `Type=simple`, `ExecStart=/usr/bin/sleep infinity`). The frontend was stopped once on 7 qubes (05, 07).
  A runtime mask was applied and removed (09, 10). All removed: 0 drop-ins, mask link absent (16-revert.txt).
- Qubes created: diag5-borrower (4 vCPUs) and diag5-throwaway-1..5 (2 vCPUs), each with `module_blacklist=virtio_gpu`,
  maxmem 0 and a UUID-bound opt-in (03-qubes.txt). All are halted and kept; lend-probe-a and gpu-diag2 are halted.
- tracefs restored to the survey's state. /run/diag5 removed. /proc/mdstat unchanged.
- The lease unit and xen-watchdog were never touched; /run/lab-deadman-ok was only read.
- dom0 keeps /root/diag5 (101 MB: lend-qa case dirs, records, full `xl dmesg` before and after each case).

## Files

- records/: every step's output, numbered; scripts/: every script as run, plus analyze.py, stale_split.py, timing.py.
- dom0/: each case's copy without files over 2 MB. The full per-case tarballs are on <second build host>:
  `/srv/qubes-lab/runs/live-diag5-20261210T0420Z/dom0/<run id>-<case>.tar.gz`.
- Scans: 0 IPv4-like strings, 0 audit lines and 0 serial values in all copies. The only sshd text is the sshd daemon's
  name in S10's thread list.
