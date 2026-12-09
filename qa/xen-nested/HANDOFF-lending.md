# HANDOFF: nested lane (lending.QfgOPc8i): memory lending end to end in nested Xen

**Status: PASS NESTED** on the xen lane's final round-2 hypervisor (`6f214c921f09`, `xen.gz` sha256 `bc0b33ac32ee8b7a049bb488a2a64cdf32b0bbaad290c5f46df39f796e93c6f4`, build ID `7c52da69e1554567ade09ed58376e668ce0c4d55`), with the privcmd lane's round-2 dom0 kernel and the libxl lane's round-3 tools, inside the nested-prep KVM test bed on the AMD build host.

Lane directory: `/srv/qubes-lab/runs/lending.QfgOPc8i/nested`. The test bed is described in `HANDOFF-prep.md` (same directory). Every evidence file starts with its command line and ends with `# exit=N` (`bin/rec`). Every run directory's `*/versions.txt` and `boot-facts.txt` carry the sha256 of the `xen.gz` that was booted.

## What ran, on which hypervisor

| Hypervisor | Use | Evidence |
|---|---|---|
| Round 1, `b8c34285628a`, sha256 `61e2622a...` (debug=y) | Live confirmation of review finding F1 on NPT; negative UAPI cases on a paused borrower; first set of the three controls | `evidence/r1-20261209T0948Z/` |
| Round-2 interim, `643336cb5622`, sha256 `bd226c47...` (F1-F3 only) | First successful lends; superseded, no result is claimed from it (see "Superseded records") | `evidence/superseded/r2i-20261209T1125Z-probe-slot-index-collision/`, `evidence/r2i-20261209T1129Z/` |
| **Round-2 final, `6f214c921f09`, sha256 `bc0b33ac...`** | **The whole matrix: positive path, movement, revoke ordering, teardown, FAIL policy, negative cases, the three controls; plus one repeat of the main case for timing** | **`evidence/r2-20261209T1150Z/`** |

## Inputs (copied read-only, proven by sha256)

| Input | File in the lane | sha256 | Build ID |
|---|---|---|---|
| Xen round 2 final (debug=y), `art/debug-y/xen.gz` | `inputs/xen-r2/xen.gz` | `bc0b33ac32ee8b7a049bb488a2a64cdf32b0bbaad290c5f46df39f796e93c6f4` | `7c52da69e1554567ade09ed58376e668ce0c4d55` |
| Xen round 2 interim (superseded) | `inputs/xen-r2-interim/xen.gz` | `bd226c47b65f4048501378b6d2d6e0a0409e63b6f70df92f095b3ef24c692ebf` | `379b265dfcb6f32851a586e8ff453f311d72d444` |
| Xen round 1 (the F1 evidence build) | `inputs/xen-r1/xen.gz` | `61e2622adc5dbff7a33f0963449884af09448d683201f9bfccd418e24af0f4d5` | `55dfd0443d71abce16fffff29cef1a18d2dd3815` |
| dom0 kernel, privcmd round 2 (`6ced75c76b17`) | `inputs/privcmd-r2/bzImage-7.4.0-rc6-privcmd-lending-g6ced75c76b17` | `deae20d621efef1781470c8fc917bd1e7326b4601b2acb47109c8d674e58c75f` | vmlinux `6cebc6b5a261f2350105107f7d3f4833a0d41d4f` |
| its modules | `inputs/privcmd-r2/modules-...tar.xz` | `fd6b476cc7af55e1cbe5e6b0d697676899c78a7dadef957942b07b808ef5f79e` | running `xen-privcmd` `1d667a7f848ee88fc35e58d0e9d2cc02a466b2d8` (read from `/sys/module/xen_privcmd/notes` in dom0) |
| its config | `inputs/privcmd-r2/config-...` | `3e3c630f4ad3e7702b9a227da06d908f6c9882523b4908cedf8c05626d777245` | |

The round-2 kernel config has every option the test bed needs (RD_ZSTD, EXT4_FS, VIRTIO_PCI, VIRTIO_BLK, VIRTIO_CONSOLE, HVC_XEN, the Xen device modules) and the ones the tests need (SWAP, COMPACTION, MIGRATION, MEMFD_CREATE, FTRACE, EVENT_TRACING, MMU_NOTIFIER, HMM_MIRROR): `evidence/inputs/copy-inputs.txt`. Copies of the two round-2 builds: `evidence/r2-20261209T1150Z/copy-xen-r2.txt`, `evidence/inputs/copy-xen-r2-interim.txt`.

## Commits and patches

None. This lane changes no upstream project; it builds and runs tests. Its own sources are listed under "Lane sources".

## Build artifacts

| Artifact | sha256 | Build ID / notes |
|---|---|---|
| Tools: `make dist-tools` of libxl round 3 (`5b6baa52f2`, tree `927f7561`), prep container, `--cpus 6 --memory 12g --network=none`, 0 compiler warnings: `tools-r3/tools-dist.tar.gz` | `351bc172c6f09badc2c07ce2ca5f99f7b3e79282e5a5400b05933df9d1f3bd43` | `evidence/tools/source-check.txt`, `evidence/tools/build-tools.txt` |
| `libxenlight.so.4.23.0` (installed in dom0, equal by sha256) | `e3a36af86f7db394c4ae842c70c0593e07d8091f328272e5dafd4b45afaea2ae` | `691a98cae03a574c1a9e976ef396968753fb3896` |
| `xl` | `1cb6639cd6ffcadf7ca0e0e37a349ff331c24be8b8bb95155d87106bda70611c` | `4adef351c2874342e07e361f71e0c90fd7587b9d` |
| `xentrace` | `d52659d08011544eb8d437039d30e60f5bb2d61f2627c6c32735d2288f8d8ef5` | `9f5682d3bb1a6824a8feec520f58f3b77f225e7b` |
| Lender test `lender/lendtest` (C, `-O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -fno-sanitize-recover=all`, sanitizer runtimes static, against the privcmd lane's `include/uapi/xen/privcmd.h` processed by that tree's `scripts/headers_install.sh`) | `a9979a34fd9ebee1b4245b9bc7e835c684c673fd94f022b17e7ddaf6f3aa0360` | `b8ba5972c162aa3d7c018ac996567f27d053c427`; `evidence/build/lender-build-9.txt`, `evidence/build/uapi-fetch.txt` |
| Borrower reader `reader/lendread` (static, `-Wall -Wextra -Werror`) | `74d608c6e0ca0e100d96604a794548703b1c813c8b17492b26c9e94760f41ac4` | `d863a616896c6bc26f5fc52846ab2df93b86b832`; `evidence/build/reader-build.txt` |
| Borrower initrd `reader/initrd-lend.cpio.gz` (prep busybox + `reader/init` + lendread) | `bbd1e0d2bd4ff1aaf7c82528c910db70e16f3c1f453156054003a524c413a222` | the borrower kernel is the prep's `borrower/vmlinuz` (`29118d16...`) |
| Trace analysis `analysis/lendtrace.py` | `ac5d1aa6e45c33a2fd471c610c984884c81f8d94e44fcb3fb5bf60071d94ebc1` | self-test `evidence/build/lendtrace-selftest-4.txt` |

The userspace shim `lender/include/xen/interface/xen.h` (`dbf82c4f...`) defines only `domid_t` and `xen_pfn_t`, which the UAPI header takes from a kernel-internal header; it is labelled as a shim.

## How the test works

- The borrower is the prep's PVH borrower (`scripts/dom0/lend-borrower.cfg`: 1 GiB RAM, 2 vCPUs, `virtio = [...shm_size=1G...]`, `on_crash = "destroy"`). Its init runs `lendread`, which maps the window through `/dev/mem`, prints word A (read-only slot) and word B (writable slot) once a second with a sequence number (`LR seq=N a=0x... b=0x...`), and runs commands that dom0 writes into a lent control page (touch a range, write a word).
- `scripts/dom0/lend-run.sh` creates the borrower paused, starts `xentrace -D -e 0x0010f000 -S 2048 -s 20` (the TRC_MEM class, which holds the xen lane's lending events) and the `xen_privcmd` tracepoints (ftrace, per-CPU buffers, mono clock), then runs `lendtest` pinned to CPU 0, which unpauses the borrower and follows its console log.
- `analysis/lendtrace.py` decodes `xentrace.bin` and the per-CPU ftrace text. It matches the window by (domain, first gfn, frames) between Xen's OPEN and `privcmd_lend_window`, a revoke by (window, epoch), and an invalidate by (window, gen, task). Order comes from the record order inside one CPU buffer; timestamps only give durations.
- Its self-test passes: a synthetic positive fixture passes and eight planted defects fail (flush before leaf clear, missing reference put, wrong epoch, notifier end before the revoke, leaf clear on another CPU, fewer than 100 revokes, lost records, a truncated file). The decoder reproduces the values of the xen lane's independently written synthetic trace and refuses its malformed one (`evidence/build/lendtrace-selftest-4.txt`). The fixtures are test doubles, never hypervisor results.
- Both sanitizers are live in the final binary in dom0: `asan-probe` reports `heap-use-after-free`, `ubsan-probe` reports the signed overflow (`evidence/r2-20261209T1150Z/{asan,ubsan}-probe.txt`).

## Results on the final round-2 build (`evidence/r2-20261209T1150Z/`)

| Check | Result | Evidence |
|---|---|---|
| Boot: lab entry runs `xen_changeset git:6f214c921f`, kernel `7.4.0-rc6-privcmd-lending-g6ced75c76b17`, running `xen-privcmd` `1d667a7f...`, libxenlight `e3a36af8...` | `xl info`: `xen_version 4.23-unstable`, `virt_caps pv hvm hap gnttab-v1 gnttab-v2`, `nr_nodes 2`, `cpu_mhz 3792.867` | `boot-lab.txt`, `boot-facts.txt` |
| main (borrower 1): `lendtest main` | **62 checks, 0 failed**; guest lines a 26 good / 0 bad, b 26 / 0 | `main/lendtest.log`, `main/console.log`, `case-main.txt` |
| main: trace analysis | **12 checks PASS** | `main/lendtrace-report.txt`, `main/lendtrace.json` |
| teardown (borrower 2): `lendtest teardown` | **16 checks, 0 failed**; trace 6 checks PASS | `teardown/` |
| rofault (borrower 3): `lendtest rofault` | **11 checks, 0 failed**; trace 5 checks PASS | `rofault/` |
| Control `stock-xen-lab-kernel` (unpatched staging Xen `git:2886b63d36` + patched kernel) | `LEND_OPEN` fails with **EINVAL**; 2/2 | `control-stock-xen-lab-kernel/`, `controls/boot-stock-xen-lab-kernel.txt` |
| Control `lab-xen-stock-kernel` (final Xen + stock Debian `6.12.121+deb13-amd64`) | `LEND_OPEN` and `LEND_SLOT` fail with **ENOTTY**; 3/3 | `control-lab-xen-stock-kernel/`, `controls/boot-lab-xen-stock-kernel.txt` |
| Control `control` entry | boots `git:2886b63d36` with `6.12.121`; `/boot/control/{xen.gz,vmlinuz,initrd.img}` and `/boot/grub/grub.cfg` equal the prep's record (checked before every reboot) | `controls/boot-control.txt`, `controls/facts-control.txt` |
| Repeat of main for timing | 62/0, trace 12 PASS | `main-timing-2/` |
| Clean shutdown | `reboot: Power down`, `(XEN) Entering ACPI S5 state.`, QEMU exited | `vm-poweroff-final.txt` |
| No addresses or IDs in the lane | 7 values (this host's and this workstation's addresses, the AWS address and instance IDs) and 4 patterns: 0 matches in 1255 files | `evidence/identifier-scan-final.txt` |

### The brief's steps, as observed (main unless named)

1. A privcmd fd restricted to the borrower (`IOCTL_PRIVCMD_RESTRICT`), then `IOCTL_PRIVCMD_LEND_OPEN` over gfn `0x100000`, 0x40000 frames (from XenStore `shm_base`/`shm_size`) returns a fd; Xen traces OPEN and privcmd traces `privcmd_lend_window ... open`.
2. memfds filled with a pattern and mapped shared; `LEND_SLOT ADD` of the control page and region A without `PRIVCMD_LEND_F_WRITE`, then region B with it.
3. The guest prints the lent pattern; dom0 rewrites A and B in place and the guest prints the new values; a guest write through the writable slot reaches dom0's memfd (`0x4c57524954455321`).
4. Movement, with 4 GiB of swap active in dom0:
   - With the borrower paused: `MADV_PAGEOUT` on region A, then proactive reclaim on node 0 (`/sys/devices/system/node/node0/reclaim`; the kernel has no memcg) until `mincore` shows 0 of 16 pages (3 passes): **backing released while lent**; smaps of region A: **Rss 0 kB, Swap 64 kB**; `pswpout` +831.
   - After unpausing, the guest's next read re-faults and prints the right bytes. The lender's frame number moved `0x12bda6` -> `0x107ddb` (pagemap). In the trace: the pageout's invalidate and revoke (epoch 2), then `privcmd_lend_fault` and `privcmd_lend_resolve` with a new frame: Xen MAP frames for the word-A gfn `0x254259` (epoch 0) -> `0x278224` (epoch 2); the resolve frames equal Xen's MAP frames.
   - `/proc/sys/vm/compact_memory` migrated 294 pages (91 failed) but **not the lent page**: frame unchanged, no revoke of that gfn during compaction. Recorded, not a failure.
   - dom0 is a PV dom0 with one NUMA node (`numactl -H`: 1 node; Xen sees 2), so `move_pages` across nodes was not used.
5. The guest kept printing the correct pattern after every re-fault: 26 of 26 lines for each word, 0 wrong, in main; 0 wrong in every run.
6. Teardown while lent (second borrower instance, after the FAIL step used the first): `xl destroy` with slots lent and the lending fd open exits 0. The domain stays in `xl list` as `(null) --p--d` (dying) while the fd is open. libxl removes `/local/domain/2` from XenStore during `xl destroy` itself, before the fd is closed. Revokes after death (MMU notifier and `LEND_SLOT DELETE`) complete, the trace shows 3 revokes with rc -3 (-ESRCH, counted as done), `DELETE` returns 0, a new `ADD` returns ESRCH, Xen's CLOSE reason is 2 (borrower died), and no xl dmesg line warns or crashes. After the fd is closed the domain is gone from `xl list`.
7. FAIL policy: `LEND_SLOT DELETE` of word A's slot while the guest reads it every second. The guest's next read is answered FAIL and Xen crashes the borrower: `(XEN) d1v0 lent gpa 0x00000100013018 read: lender replied 0x2, crashing domain` (`domain_crash called from .../mem_lending.c:935`). No guest line follows the one in flight. After the lending fd is closed the domain is gone from `xl list` and XenStore. The run has exactly one FAIL reply (the trace check).

### Negative cases (main, live borrower; "nothing changed" checked after each group)

| Case | Result |
|---|---|
| dom0 foreign map (`IOCTL_PRIVCMD_MMAPBATCH_V2`, unrestricted fd) of the **lent and present** word-A gfn `0x100013` | refused: `err[0] = -22` (EINVAL); the lender's page and the guest's words unchanged |
| foreign map of a window gfn without a slot (`0x130000`) | refused, EINVAL |
| control: foreign map of ordinary borrower RAM (`0x1000`) | maps |
| `LEND_OPEN` on a fd restricted to another domain; on an unrestricted fd | EPERM; EPERM |
| `LEND_OPEN` with flags=1, nr=0, 1 GiB + 1 frame; a second window over the open one | EINVAL, EINVAL, EINVAL; EEXIST |
| `ADD` with a slot index in use; overlapping slot A's frames | EEXIST; EEXIST |
| `ADD` with an unaligned address; past the window; nr=0; flags=2; reserved=1; index 4096 | EINVAL each |
| writable `ADD` over a read-only mapping; `ADD` over private anonymous memory; `ADD` from another process (other mm) | EACCES; EOPNOTSUPP; EPERM |
| `DELETE` of a missing slot; `DELETE` with gfn set | ENOENT; EINVAL |
| no partial slot left behind | the probe index and frames are free afterwards (`ADD` 0, `DELETE` 0) |
| guest write to a read-only slot (rofault) | the borrower crashes: `(XEN) d3v0 lent gpa 0x00000100013018 write: lender replied 0x2, crashing domain`; the guest never reports the write; the lender's page is unchanged |

### Revoke ordering and timing (one run with xentrace and the privcmd tracepoints)

- **193 revokes** show the full order, each correlated by window, gen and epoch: leaf clear (LEAF_CLEAR) < flush complete (FLUSH_DONE) < reference put (REF_PUT, recorded after the flush and before the puts; REVOKE_END follows the puts) < hypercall return (`privcmd_lend_revoke`, which carries the epoch the hypercall returned) < notifier success (`privcmd_lend_invalidate_end ret=true` of the same task and gen). 0 out of order, 0 failed. The order sweep gives each of 128 slots its own invalidate: 128 revokes, 128 full chains, 128 distinct gens. The other 196 revokes come from `LEND_SLOT DELETE` and close, which have no notifier; their Xen chains are complete.
- **Longest invalidate callback: 901.5 ms** (the 64 MiB slot, 16384 frames); the longest for a 128-page slot was 0.23 ms (repeat run: 949.6 ms and 69 ms).
- **Revoking a fully faulted-in 64 MiB slot:** `MADV_DONTNEED` over it gives one invalidate of 901.5 ms, 64 revoke hypercalls, 900.7 ms of it in Xen (per 256-frame chunk: leaf clearing 14.1 ms, flush 7.2 us, to reference put 0.3 us, puts 2.9 us). `LEND_SLOT DELETE` of the same slot takes 3.05 s (leaf clearing 47.7 ms per chunk). Repeat run: 949.6 ms and 3.10 s.
- All 389 revoke chunks: median 124.6 us, p99 351.6 ms, max 1.09 s; in the slowest, 1.09 s was leaf clearing and 9 us the flush.

### STRICT_DEVMEM

The guest kernel has `CONFIG_DEVMEM=y`, `CONFIG_STRICT_DEVMEM=y`, `CONFIG_IO_STRICT_DEVMEM=y` and does not claim the window in `/proc/iomem`. `/dev/mem` opens and maps the window, and the guest's PAT memtype for the window pages is write-back (`LR devmem open ok`, `LR devmem mmap ok`, `LR memtype PAT: [mem 0x0000000100013000-0x0000000100014000] write-back` in every console log). The C reader is used regardless.

## Round 1: live confirmation of review finding F1 on AMD NPT

On round 1 (`b8c34285628a`), the borrower's first read of the window faults into the lender, privcmd resolves the frame and `XENMAPSPACE_lend` fails: `privcmd_lend_resolve ... kind=ram frame=0x275fcc rc=-17 reason=none` (-EEXIST), `privcmd_lend_reply ... reply=fail`, and Xen crashes the borrower: `(XEN) d5v0 lent gpa 0x00000100013018 read: lender replied 0x2, crashing domain`. The trace has one window, one fault, no MAP record, FAULT_DONE reply 2, and 1024 REVOKE_BEGIN/END pairs at teardown with nothing cleared (`evidence/r1-20261209T0948Z/f1/`, and `f1-console/` with the guest console; both `lendtrace --expect f1` PASS 7/7). The negative UAPI cases passed 31/31 on a paused borrower (`negative/`), and the three controls passed on round 1 as well (`controls/`).

## Not done, and why

- **Grant of a lent page by the borrower:** skipped. Writing a grant entry needs code in the guest kernel, and the guest lane kept no module build tree for its kernel (`guest/kernel/build/` holds only the config). The borrower-side hypercall and grant-copy probes through the guest's privcmd were considered but not built. dom0-side foreign maps of a lent, present frame were tested (refused).
- **`move_pages` across NUMA nodes:** not possible here; the PV dom0 sees one node.
- **Compaction-driven movement:** tried once per run; the lent page was not migrated, so only swap-driven movement is shown.
- **Lender death during a lend, destroy with faults in flight, unmap while faults wait:** not in this brief's matrix and not run. The existing driver could add lender death cheaply (close every copy of the fd by killing the lender while the guest reads).
- No independent review was run by this lane (COMMON: the orchestrator runs the Gemini reviews).

## Superseded records (kept as they are)

- `evidence/superseded/r2i-20261209T1125Z-probe-slot-index-collision/`: interim build. The positive path, movement and ordering passed there (trace 12/12), but lendtest `522c40d4` reused slot indices 50-59 and 99 for its negative probes, which collided with that run's ordering slots 10-137. Four negative checks and the paused teardown failed for that test reason. Fixed in `a9979a34` (indices 1050 and up). `SUPERSEDED.txt` says so.
- `evidence/r2i-20261209T1129Z/`: interim rerun that stopped at the reboot (relay stall, below); no case ran.
- `evidence/r1-20261209T0948Z/superseded/`: earlier lendtest binaries' probes and two negative attempts (a driver that held the ssh session open; a memcg write on a kernel without memcg), and the first controls attempt that lost ssh.

## Open risks and findings for other lanes

- **xen lane: revoke cost on the final build.** Leaf clearing (`p2m_set_entry` of each lent leaf under the p2m lock) dominates revoke time on this nested host and is about 30 times slower on the final build than on the interim build: 64 MiB slot via `MADV_DONTNEED` 56 ms on `643336cb5622` vs 901 ms and 950 ms (two runs) on `6f214c921f09`; DELETE 0.32 s vs 3.05 s and 3.10 s. `lend_revoke_chunk` is identical between the two heads (`git diff 643336cb5622 6f214c921f09`: no hunk in it; `p2m.c` only moves overlap checks under the lock), so the cause is outside the loop or in the environment. The TLB flush stays at 7-10 us per chunk and the reference drop under 3 us, so the XSA-535 order holds; the bound on the leaf-clearing step is what needs measuring on bare metal (S07 asks for at most 250 ms per blockable callback; 64 MiB slots here take 0.9 s, and single 256-frame chunks reach 1.09 s).
- **Test bed relay (`vport-sshd`, prep lane):** it can stall when a host client connects right after a session ends. `stop-vm.sh` closes the ssh master and reconnects at once for the poweroff; at 11:29 that left the relay starting no sshd for 17 minutes (`evidence/recovery/journal-boot-1-1129.txt`: the master session ends at 11:29:24.78, then no sshd entry until 11:46:40). Earlier a failed first session also left stale bytes in both directions of the port. The lane's `scripts/vmlib.sh` avoids the reconnect (poweroff through the existing master), puts a timeout on every ssh call and restarts QEMU over QMP when contact is lost; two control boots in the final run needed that restart and then passed. The prep's scripts and image were not changed.
- **Tools install and `/etc`:** extracting the tools tarball over `/` reverted the prep's `XENCONSOLED_TRACE=guest`, so the first round-1 runs have no guest console log. `scripts/install-lab.sh` now excludes `./etc` (its 37 files equal the prep's own build) and checks the setting; dom0 was fixed in place and the F1 run was repeated with the console (`f1-console/`).
- `xl destroy` waits 10 s and prints `unable to remove device ... virtio/N/0 - rc -9` because no virtio backend runs; pre-existing in the prep's evidence, exit status 0.
- Cosmetic, in two lendtest check lines: C may evaluate a call's format arguments before the checked expression, so the printed number is the value before the call. The FAIL step's line prints `faulting address 0x0` (the check compared the parsed address; Xen's line in the same log gives `0x00000100013018`), and the pageout line prints `0 reclaim passes` (the log line before it gives the real count, 3).
- dom0 changes inside the test bed overlay (not the image): persistent journald (`/var/log/journal`), the lane's files under `/root/lend`, the round-2 hypervisor in `/boot/lab/xen.gz`, the privcmd kernel in `/boot/lab/`. The `control` entry and the GRUB menu are unchanged.

## Lane sources

`lender/lendtest.c` (`6aa6679f...`), `reader/lendread.c` (`9cba340d...`), `reader/init` (`4e81ad25...`), `analysis/lendtrace.py` (`ac5d1aa6...`), `scripts/dom0/lend-run.sh` (`c3e17385...`), `scripts/dom0/lend-borrower.cfg` (`d3290412...`), `scripts/{final-run,run-case,boot-entry,boot-facts,install-lab,copy-inputs,copy-xen-r2,copy-xen-r2-interim,interim-run,identifier-scan}.sh`, `scripts/vmlib.sh`, `scripts/{qmp-quit,qmp-query,qmp-recover,drain-ssh-port}.py`, `tools-r3/{build-tools,run-build,source-check}.sh`, `lender/{build,run-build,fetch-uapi}.sh`, `reader/{build,run-build}.sh`. Full command: `scripts/final-run.sh RUN` (detached), then `python3 analysis/lendtrace.py report evidence/RUN/CASE --expect CASE`.
