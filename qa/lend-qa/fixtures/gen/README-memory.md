# Memory-lending fixtures (S05-S10)

`memory_cases.py` writes golden fixtures for lend-qa cases S05 to S10: 10 positive sets,
`fixtures/positive/<CASE>/<name>/` (`basic` for every case, more for S06, S07 and S09: see
"Round 2" and "Round 3"), and 86 negatives, `fixtures/negative/<CASE>-<defect>/`.

**Fixtures are never hardware or hypervisor evidence.** Every value below was chosen by hand to
match the formats in `RAW-FORMAT.md`. Nothing here ran on Xen, on a GPU or in a qube.

## Round 2 (lane owner, 2026-12-09)

The qa lane owner extended these generators for the round-2 decisions and the review's findings;
the S08 and S10 sections below were rewritten by the isolation helper. In S05-S09:

- Every memory case records its borrowers' `cmdline` (with `module_blacklist=virtio_gpu`),
  `virtio-drivers` and `devmem-config` under `private/borrowers/<vm>/` (decision 7,
  `m_sim.borrower_facts`). privcmd_lend_resolve lines end with `reason=none`.
- S05: the truncate part's readback reads every page of the buffer (`pages=16 bad=16`); new
  negatives `borrower-virtio-gpu`, `no-post-move-check`, `post-move-check-lender-gen`,
  `readback-zero-pages`, `truncated-check-record`.
- S06: per-phase Linux traces (collect clears tracefs per phase); a one-page memfd for the GUP
  control; a `gpu-move` phase after `gpu-use b` moves the BO back to VRAM (decision 4). `basic` keeps
  the GTT pages across `amdgpu_evict_gtt` and prints pin-tracer frames with `sym-offset`;
  `gtt-new-pages` gets new pages there and plain frames, so round 1 accepts it and the negatives
  `lend-path-pin` (privcmd-lend.c's real symbols), `gup-on-bo`, `bo-unmapped-at-add` and
  `gpu-move-same-frames` use it as their twin; `lend-path-pin-module-tag` uses `basic`.
- S07: the guest is a session record; thread 0 reads page 0 before writing it (an install-path
  upgrade); TSC records. `upgrade-preempted` moves the next fault's hardirq claim, on the kworker's
  pid, between the upgrade's revoke and resolve; `continued-epoch` continues epoch 300 on pCPU 6
  after a `dm_op` hypercall entry. Eight new negatives (`round-not-resident`, `round-without-revoke`,
  `rounds-before-guest`, `sweep-no-refput`, `upgrade-other-gen`, `tsc-unrecorded`,
  `devmem-unrecorded`, and two on `continued-epoch`).
- S09: `basic` races punch rounds with the guest's faults and has no live non-blockable callback
  (decision 3); `nonblockable-sample` keeps round 1's OOM-reaper trace (round 1 accepts it, so it is
  the twin of the new negatives); `zero-resident-true` adds a non-blockable callback on a slot with
  nothing lent. A KUnit excerpt (`kunit-nonblockable`) in the privcmd lane's KTAP layout is in every set.

## Round 3 (helper iso, 2026-12-09)

- Every set has `private/borrowers.json`, the manifest of the borrowers the run used
  (`m_sim.borrower_facts`, decision 6). S10's recreated dom 28 is `lend-reuse@2`, with its own record.
- S08 (decision 1): borrower `hcall` lines carry the raw result, dom0 reads gpu-a's tot_pages around each
  RAM copy-in cell, and the assign part is queried by domid with the domain's UUID read before and after
  (decision 2). See the S08 section.

## Round 3 (helper mem, 2026-12-09)

The qa round-3 helper `mem` changed these generators for decisions 3, 5, 7 and 8. Round 2's verifier
accepts every new negative; round 3 rejects it with the check named in `tests/round3.json`.

- S06 (decision 7): `refault-resolve-failed` (every resolve after the evict callback in
  `evict-vram` fails, `rc=-14 reason=no-pte`) and `reclaim-callback-unclosed` (a kswapd0 callback in
  `evict-gtt` that never ends), both on `basic`.
- S07 (decision 5): round 2's `continued-epoch` positive is now the negative `cross-cpu-dm-op`, since
  an epoch on two pCPUs is never a continued revoke; `control-on-continued-epoch` moves epoch 1, the
  one the reordered control picks, to pCPU 6 after a dm_op entry; `cross-cpu-no-continuation` now
  has `basic` as its twin, and `cross-cpu-tsc-unstable` is gone with the TSC gate it tested.
  (decision 8): collect sends `rounds m 1000 punch await` and `rounds-helper m 1000 await`, so both
  probe sessions hold each round's `AWAIT name=m gen=<g>` and collect's `resident <g>` reply, 30 us
  after the guest's first `OBS` line of that generation; `tsc-keys-failed` gives `xl debug-keys s`
  exit 1.
- S09 (decision 3): `nonblockable-partial-revoke` (the reaper's slot 7 callback revokes 15 of its
  16 lent frames and returns true; twin `nonblockable-sample`), `races-callback-unclosed` (the last
  punch callback has no `invalidate_end`) and `races-empty` (a header-only race trace), on `basic`.
- S10 (decision 7): `close-lending-failed` (`CLOSE_LENDING result=error errno=EIO`),
  `munmap-callback-unclosed` (a kswapd0 callback that never ends) and `death-revoke-before-trigger`
  (in `borrower-death`, a revoke chunk between the fault in flight and the destroy puts every lent
  frame, and Xen's teardown, renumbered after it, puts none).

## Round 3b (helper mem, 2026-12-09)

- KUnit citations (A26, A27; `m_kunit.py`): every S09 and S10 set has `kunit/privcmd` and `kunit/r43-kernel`, logs in
  the KTAP layout of the privcmd lane's round 4 log (one suite, 25 tests, `-g6a28b5578e0d`) and the R4.3 kernel lane's
  merged log (two gntdev suites with 2 and 15 tests, then the privcmd suite, `-gc3aed5ce7a98`), each with its
  `kunit/<source>.json` record; `expect.json` pins both commits and the sha256 of both fixture logs. A defect in a log
  is a declared three-file negative (log, record, pin), so it fails for that defect and not for a sha256 mismatch.
  `S09-kunit-nonblockable-failed` and `-other-tree` were rebuilt in this form; new: `-log-swapped` (one file: only the
  sha256 differs), `-test-skipped` (`ok # SKIP`), `-gntdev-failed` (a `not ok` outside the cited test), `-r43-missing`
  (the merged run's four files removed), and `S10-kunit-counters-skipped` (a skipped test in the cited suite).
- S09 `oom/` (A27): `lend-throwaway-5` (dom 16, lease 56, window 43) faults the 64-page slot in; the lender, in its own
  `systemd-run` unit with MemoryMax, is OOM-killed while writing `hog`; exit_mmap's RELEASE callback (blockable) revokes
  the 64 frames in one chunk, then the fd's release tears the window down (LEND_CLOSE). Negatives
  `S09-oom-nonblockable-teardown`, `-oom-not-killed` (Result=success), `-oom-leaf-left` (the chunk puts 63 frames).
- S10 reuse (A25): the stale lender sends `slot-del`, `slot-add`, `punch` and `foreign-map` on the dead window (DELETE
  ok, ADD and the map ESRCH), closes its lending fd with `close-lending` and, after the recreate, sends them again
  against the reused dom 28 (DELETE and ADD EBADF, the punch reaches no slot, the map of the lent GFN EINVAL); then the
  guest checks its data again (`guest-after`). Negatives `S10-stale-add-accepted`, `-stale-add-accepted-reused`,
  `-stale-map-succeeded`, `-stale-revoke-new-window` (a revoke of the stale pid 4398 in the new trace),
  `-new-data-changed`. `S10-stale-delete-refused` is retired: A25 accepts a stale DELETE's error.
- S10 leftovers (A26): `borrower-death/units`, `-/threads`, `reuse/old/units`, `-/threads` (the host and xenstore units
  of the stopped instance, inactive, and a `ps -L` listing without their threads). Negatives `S10-workers-thread-left`,
  `S10-workers-unit-active`, and `S10-del-puts-moved` (the slot kill's chunk puts one frame less and an empty teardown
  chunk one more: the totals match, the chunks do not).

## Round 4 (lane owner, 2026-12-09)

- S06 (F10 and the sweep): `_positive` gains three variants that consume no extra randomness, so their traces equal
  basic's except where named: `gpu_one_page_moved` (the GPU use maps only the BO's first page to a new frame),
  `other_lease` (lease 18 of another borrower maps the BO's GFN numbers to frames of its own in evict-gtt and
  gpu-move, while the BO keeps its frames) and `gtt_one_page_mapped` (evict-gtt keeps only the first page's
  LEND_MAP). Negatives `S06-one-page-moved`, `-one-page-refaulted` (the other 63 GFNs' fault, resolve and reply
  lines removed after the callback; the header's counts follow), `-refault-other-window` (the phase's records on
  window 10), `-refault-other-generation` (gen 13), `-move-other-lease` (a declared two-file negative),
  `-gtt-one-page-remapped` and `-gpu-slot-empty` (`expect.json` with an empty `gpu_pci_slot`).
- F11 (`m_borrowers.py`, run after the six case generators): `S09-borrowers-unlisted` (the manifest lists only gpu-a;
  lend-throwaway-5 boots without `module_blacklist=virtio_gpu` and binds virtio_gpu) and
  `S10-reuse-incarnation-unlisted` (the manifest leaves out lend-reuse@2, set up the same way), each a declared
  three-file negative.
- S05 (sweep): `S05-refault-unrevoked` drops the revoke epochs of the slot's upper 32 GFNs from the pageout
  operation trace; the pages still fault and are mapped again.

## R6-R53 part 3 (helper ver, 2026-12-11): trace coverage

`trace-covers-operation` (RAW-FORMAT.md 3.4) fails a phase whose Xen trace lacks an operation its Linux snapshot shows,
and the checks that read that Xen trace then end not applicable. Fixtures:

- `negative/S05-live-amd2-trace-gap` is S05's live record of run live-final-amd2-20261211T0701Z (collect at 8ee6ca6),
  copied from `m_data/live-amd2-S05/` as collect wrote it: `invocation.json`, `expect.json` and `private/`, without
  verify's outputs. The evidence pipeline's privacy scan found no address in it. Its pageout operation's Xen trace began
  after the phase's 52 revokes (privcmd's epochs 65-116, rc 0; the first LEND_MAP carries epoch_lo 116). Its twin is
  `positive/S05/basic`, and NEGATIVE.json lists every file the two differ in.
- Capture gaps, each failing `trace-covers-operation` alone: `S05-revoke-end-not-traced` (the operation's last chunk
  without its REVOKE_END), `S06-gpu-move-trace-empty`, `S08-present-trace-empty`, `S09-oom-trace-empty` and
  `S10-del-fault-not-traced` (del's trace without one LEND_FAULT that privcmd answered). `S05-empty-trace`,
  `S07-empty-trace`, `S07-missing-epoch` and `S07-window-mismatch` (epoch 77's revoke names a range no chunk of that
  epoch has) were product negatives with that shape and now name `trace-covers-operation`.
- R6-R89 (qa round 6): `S05-chain-lost-window-and-revokes` is pageout's chain with its Linux snapshots missing the
  window's privcmd_lend_window events and every privcmd_lend_revoke, while Xen's traces hold its LEND_OPEN and 128
  revoke chunks. It fails `trace-covers-operation`: a chained window is dom0's by its Xen trace, not by the snapshots.
- Revokes pair with chunks by epoch, `first_gfn` and `nr`, never by window id: the generated positives' window ids
  already differ from their lease ids (`positive/S05/basic`: window 6, lease 14), which mutant `r6-r53-pair-by-id`
  fails.
- Product negatives whose Xen trace alone lacked records now show the defect in both traces, as Xen and privcmd would:
  `S05-refault-unrevoked`, `S08-revoke-not-traced` and `S08-matrix-trace-empty` (the matrix's Linux snapshot without the
  revoke, or with no privcmd event), `S10-close-not-under-load` and `S10-del-no-faults` (their Linux snapshots without
  the faults, and close's without the revoke that cleared a leaf).

## R6-R54 (helper ver, 2026-12-11): S07 rounds

A round is a blockable callback over the part's whole hot range, the first `--hot-pages` pages of its slot.
`round-revokes` wants exactly `--rounds` of them and `hot-pages` judges them; every other callback of the slot is
reported, not counted, and must end with `ret=true`, only `rc=0` revokes (`callbacks-complete`) and within the deadline
(`callback-deadline`). Fixtures:

- `positive/S07/folio-unmaps`: basic with three one-page callbacks (`MMU_NOTIFY_CLEAR`, from the probe) after each
  punch's whole-range callback in `refault` and `no-service`, as shmem's per-folio truncation issues them in the live
  S07 record; they find nothing lent. Its refault and no-service `linux-trace.txt.gz` (and their statistics) differ
  from basic's.
- Its negatives: `S07-folio-round-without-revoke` (round 600's callback without its revoke), `S07-folio-999-rounds`
  (round 640's punch a page short: 999 callbacks over the whole hot range, while the probe reports 1000),
  `S07-folio-callback-ret-false`, `S07-folio-callback-revoke-failed` (an `rc=-16` revoke in a per-folio callback) and
  `S07-folio-callback-over-deadline` (a per-folio callback of 251 ms).

## R6-R67 (helper ver, 2026-12-11): a fault left by the borrower's crash

In a plain race, `<race>-faults-completed` accepts a fault that Xen's fail-closed crash of the borrower for another
fault left without a LEND_FAULT_DONE, when it is bound to that crash (RAW-FORMAT.md, `<R>-faults-completed`).
Fixtures:

- `positive/S10/close-bystander-crash`: basic's close race with a second fault in flight, vCPU 0's read of the next
  GFN, which Xen sent and nobody claimed or answered. `positive/S10/close-bystander-window-crash` is the same with the
  borrower's crash line a window-not-open line (R6-R56).
- Its negatives, one per binding: `S10-close-bystander-borrower-alive` (vcpu-list exit 0 with both vCPUs running),
  `S10-close-bystander-not-last` (that vCPU faulted again, answered RETRY), `S10-close-bystander-dmesg-before-trigger`,
  `S10-close-bystander-line-other-gfn` and `S10-close-bystander-line-fault-retried` (the crash line's fault answered
  RETRY, not FAIL).

## R6-R52 (helper ver, 2026-12-11): records of different CPUs

Where Xen's window lock orders records, the verifier no longer uses TSC order (RAW-FORMAT.md 3.1), since two CPUs'
TSCs disagreed by 24 ms on the smoke s10-m1's bed. Fixtures:

- `positive/S10/close-map-sorts-late`: basic's close race with the window's last LEND_MAP before the trigger traced
  on CPU 0, whose TSC runs ahead: it sorts after the trigger's revoke and the teardown, as s10-m1's writable map did,
  while its epoch_lo places it before them.
- `S10-close-surviving-leaf`: a writable LEND_MAP of the window's first GFN with epoch_lo 1, after the trigger's
  revoke, which the window's teardown covers and never puts.
- The window-crash negatives that moved LEND_CLOSE before the trigger in TSC tested only clock order. Close's are now
  `S10-close-retried-no-trigger-revoke` and `S10-close-not-open-no-trigger-revoke` (the trigger's revoke in neither
  trace), and lender-death's is `S10-lender-death-not-open-dmesg-before-trigger` (xl-dmesg read before the destroy).
- `S05-refault-before-revoke`'s re-timed LEND_MAPs also carry the epoch before the page-out's first revoke.

## How they were made

- The generator does not import or run anything from lend-qa (`lendqa/`, `lend-qa`, `check`). It
  works from `RAW-FORMAT.md`, the real tool formats and hand-chosen values.
- Binary and text formats are second implementations, written from their sources:
  - `m_xentrace.py`: xentrace's binary output.
    - The record layout comes from Xen `xen/include/public/trace.h` (`struct t_rec`) and
      `tools/xentrace/xentrace.c` (`struct cpu_change_record`, `write_buffer`).
    - The LEND payloads come from the xen lane's commit e96b07f5 (`public/trace.h`,
      `xen/arch/x86/mm/mem_lending.c`). Every LEND record carries a TSC.
    - Records are kept per physical CPU and written the way xentrace polls them: every 100 ms,
      for CPU 0 to n-1, a `TRC_TRACE_CPU_CHANGE` record (`int cpu`, `unsigned window_size`),
      then that CPU's new records. So file order is not time order, and a reader must merge
      CPUs by TSC. The TSC runs at 3.8 GHz, low word first.
  - `m_tracefs.py`: `/sys/kernel/tracing/trace` text.
    - Line layout and headers come from Linux `kernel/trace/trace.c` and `trace_output.c`, with
      default options (irq-info on, record-tgid off).
    - The `xen_privcmd` event lines use the `TP_printk` formats of the privcmd lane's commit
      165ba925 (`include/trace/events/xen_privcmd.h`).
    - It also writes the function tracer with `func_stack_trace` (`<stack trace>`, ` => frame`).
  - `m_text.py`: `xl vcpu-list`, the `xl dmesg` crash dump, `/proc/swaps`, `amdgpu_gem_info`, the
    dri `name` file, the AMD IOMMU `o`-key dump, `xl pci-attach` errors and `xl list -l` JSON.
- `m_sim.py` replays each lending window in the order the code records it: privcmd's
  `drivers/xen/privcmd-lend.c` (165ba925) and Xen's `mem_lending.c` (e96b07f5).
  - **Fault:** Xen sends `LEND_FAULT`. privcmd claims it in the event channel's hardirq handler,
    so the line reads `<idle>-0 ... d.h1.`. The fault worker then resolves it (`resolve`), and
    for a frame it lends, Xen records `LEND_MAP`. Next comes `reply`. Xen records
    `LEND_FAULT_DONE` when the vCPU runs again.
  - **Read faults** are lent read-only. A later write to such a page revokes it from the fault
    worker (`lend_install()`, outside any callback), then lends it writable.
  - **Revoke:** one `XEN_DMOP_lend_revoke` per span of resident frames, at most 256. Each span is
    one Xen chunk (`REVOKE_BEGIN`, then, if it cleared an entry, one `LEAF_CLEAR` with the last
    cleared GFN, `FLUSH_DONE`, one `REF_PUT` with the count; then `REVOKE_END`) and one
    `privcmd_lend_revoke` line with the epoch Xen returned. A span with nothing resident is never
    sent.
  - **Callback:** `invalidate_start` (the slot part of the range, `seq`, the
    `mmu_notifier_event`: 0 UNMAP, 1 CLEAR, 5 RELEASE), the revokes, then `invalidate_end`. A
    non-blockable callback that cannot take the slot lock, or would need more than one
    hypercall, ends `ret=false` with no revoke.
  - **Teardown** (`lend_destroy()` on the last close, or a domain's death): Xen revokes the whole
    1 GiB window in 1024 chunks of 256, records `LEND_CLOSE` with the reason, and privcmd prints
    `privcmd_lend_window ... close`.
- Three clocks per part: collect's CLOCK_MONOTONIC for records and sessions, dom0's tracefs
  `global` clock, and Xen time. They differ by fixed offsets, so causality agrees across files,
  but no check ever compares two of them.
- Output is deterministic: fixed seeds, and gzip with `mtime=0`.
- Each negative is a full copy of its positive with exactly one file changed, removed or
  emptied. `casedir.make_negative` asserts that. Trace negatives regenerate the changed file
  from the edited record or event list, so xentrace window sizes and tracefs entry counts stay
  consistent.
- A negative that edits a probe session changes only `<obs>.session.tsv`, because only one file
  may change. The record's `.stdout` keeps the original line.
- Run from `lend-qa/`:
  `python3 -c 'import sys; sys.path.insert(0, "fixtures/gen"); import memory_cases, pathlib; memory_cases.generate(pathlib.Path("fixtures"))'`

## Common values

| Value | Choice |
|---|---|
| Window | first GFN `0x140000`, 262144 frames (1 GiB) |
| Xen `lease` | low word of Xen's global window counter. Each case was given its own place in that host's sequence: S05 14, 3 (NUMA lab) and 15; S06 17; S07 44-46; S08 23; S09 52-55; S10 31-37 |
| Linux `window`, `gen` | privcmd's own counters of windows and slots since the lender kernel booted, so they differ from Xen's lease. The driver domain in S10 starts at window 1, gen 1 |
| `server` | the lending ioreq server's id: 1 for gpu-a (its virtio device uses server 0), 0 for throwaway borrowers |
| Fault requests | numbered per window from 1, by Xen and by privcmd alike |
| MAP flags | `kind \| flags << 8`: RAM write-back read-only `0x000`, writable `0x100`; VRAM (MMIO) write-combined read-only `0x201`. The last word is the window's epoch at that moment |
| Frames | dom0 is PV, so `resolve frame=` and `LEND_MAP` both carry the machine frame. VRAM pages are identity frames |
| Fail-closed crash | `(XEN) [t] lending: d<dom>v<n> lender replied FAIL: gfn 0x.. access w; crashing domain` (RAW-FORMAT.md 2.4), then Xen's register dump. The toolstack destroys the borrower about 31 ms later, and Xen's teardown records LEND_CLOSE reason 2 |

## S05 `--memfd --move-pages --pageout --keep-slot`

- Phase Linux traces are snapshots of one tracefs buffer that collect does not clear within a
  part. So `operation/linux-trace.txt` contains everything since the open, including the
  window's `open` line.
- `pageout` part (AMD host, gpu-a, dom 7; lease 14, window 6, slot gen 9):
  - The probe lends a 64-page memfd as slot 1. `guest-check-1` reads (64 read-only lends).
  - `guest-fill-2` writes: 64 worker revokes (epochs 1-64), then 64 writable lends.
  - `pageout m` gives 64 one-page callbacks (event 1), epochs 65-128. Residency goes 64 → 0 → 64.
  - `guest-check-2` refaults all 64 pages after swap-in. 61 get new frames; pages 5, 22 and 40
    get their setup frames back.
  - `nodes-online` is `0`; swap is `/dev/dm-1`.
- `move-pages` part (two-node NUMA lab, lend-numa, dom 4; lease 3, window 2, gen 2, server 0):
  - 4 physical CPUs. `move-pages m 1` gives 64 callbacks, then 64 refaults onto node-1 frames.
  - `nodes-online` is `0-1`.
- `truncate` part (lend-tmp, dom 9; lease 15, slot 2, 16 pages):
  - The guest's first read maps 16 pages. `truncate t 0` is one callback, epoch 1.
  - `lend-guest write 0 4` faults beyond the end of the file. privcmd's resolve fails with
    `rc=-14`, the reply is FAIL, Xen crashes dom 9, and the teardown (epochs 2-1025) ends in
    LEND_CLOSE 2.
  - The readback shows `pages=0 bad=0`.

| Negative | The one change |
|---|---|
| `S05-slot-generation` | `pageout/operation/linux-trace.txt`: the 23rd `privcmd_lend_resolve` of the operation phase says `gen=10` |
| `S05-empty-trace` | `pageout/operation/xen-trace.bin` is an empty file |
| `S05-no-changed-frame` | `pageout/operation/xen-trace.bin` is regenerated, with every LEND_MAP carrying its GFN's setup frame |
| `S05-refault-unrevoked` | `pageout/operation/xen-trace.bin` without the revoke epochs of the slot's upper 32 GFNs, which still fault and are mapped again |

## S06 `--amdgpu-bo --evict vram,gtt --keep-slot`

- Lease 17, window 9, gen 12.
- lend-probe (pid 2841) creates `bo b 262144 vram` (GEM handle 1). It maps it through TTM (a
  VM_PFNMAP mapping), lends it as slot 1, and runs `gup-control b`.
- `guest-check-setup` lends 64 VRAM pages as MMIO (`0x201`).
- `cat amdgpu_evict_vram` is one callback in the `cat` task (epoch 1). The 64 refaults are RAM
  pages (`0x000`).
- `amdgpu_evict_gtt` is epoch 2, with 64 refaults onto new frames.
- The probe BO's placement goes `VRAM VISIBLE` → `GTT` → `CPU`.
- `lend-path-trace.txt` (function tracer) contains:
  - `get_user_pages_remote <-get_arg_page` from collect's execs;
  - the probe's vmsplice `get_user_pages_fast` and `__get_user_pages`;
  - no `privcmd_lend` frame anywhere.
- Linux phase traces are per phase since round 2 (collect clears tracefs when a phase starts).

| Negative | The one change |
|---|---|
| `S06-lend-path-pin` | `lend-path-trace.txt` gains a `pin_user_pages_remote <-lend_follow_pfnmap` hit from the fault worker (privcmd-lend.c's frames, since round 2) |
| `S06-bo-not-moved` | `gem-info-after-vram.stdout`: the probe BO is still `VRAM VISIBLE` |
| `S06-one-page-moved` | `gpu-move/xen-trace.bin`: only the BO's first GFN is mapped to a new frame; 63 keep their system frames |
| `S06-one-page-refaulted` | `evict-vram/linux-trace.txt`: after the evict callback only the BO's first GFN faults and resolves |
| `S06-refault-other-window` | `evict-vram/linux-trace.txt`: the callback, revoke and refaults are on window 10, not the BO's window 9 |
| `S06-refault-other-generation` | `evict-vram/linux-trace.txt`: the callback and resolves carry generation 13, not the BO slot's 12 |
| `S06-move-other-lease` | `evict-gtt` and `gpu-move` `xen-trace.bin`: lease 18 re-maps the BO's GFN numbers; the BO's lease 17 keeps its frames |
| `S06-gtt-one-page-remapped` | `evict-gtt/xen-trace.bin`: only the BO's first GFN has a LEND_MAP after the GTT eviction |
| `S06-gpu-slot-empty` | `expect.json`: `gpu_pci_slot` is empty |

## S07 `--vcpus 4 --hot-pages 256 --rounds 1000 --deadline-ms 250 --trace-order`

- `refault` part (lease 44, window 27, gen 31):
  - `lend-guest run 0 256 4 3000` runs 4 threads. Each visit writes word `504+t` before it reads,
    so every fault is a write and lends writable at once.
  - `rounds m 1000 punch` runs 1000 rounds. Each is one blockable callback (event 1, `nr=256`)
    with one revoke over the span of resident frames: one epoch on physical CPU 1 (CPU 3 for
    rounds 173-345 and so on), then `ret=true`.
  - 2 or 3 write refaults follow each round.
  - The longest callback is round 730, about 1.4 ms.
  - Noise records: grant map/unmap of dom 7, and 32 untimed decrease-reservation records of dom 5.
- `no-service` part (lease 45): the same rounds by a forked helper (pid 2988),
  `HELPER ... owner_stopped=1 done=1000`.
- `sweep` part (lease 46):
  - The guest first read one page per MiB of a 262144-page slot (1024 faults; no guest record,
    because the contract lists none for the sweep).
  - `sweep m` is one callback with 1024 one-frame revokes (epochs 1-1024) and takes 9.5 ms.
- Every trace stops before the lending fd closes, so there are no teardown epochs.
- Large files are stored as `.gz`.

| Negative | The one change (all in `refault/`) |
|---|---|
| `S07-missing-flush` | `xen-trace.bin.gz` without epoch 417's FLUSH_DONE |
| `S07-shuffled` | epoch 234's LEAF_CLEAR and FLUSH_DONE swap places. Timestamps stay in order |
| `S07-refput-before-flush` | epoch 641's FLUSH_DONE and REF_PUT swap places |
| `S07-no-linux-revoke-done` | `linux-trace.txt.gz` without epoch 512's `privcmd_lend_revoke` |
| `S07-window-mismatch` | epoch 77's `privcmd_lend_revoke` says a `first_gfn` 0x100 higher than its Xen epoch's |
| `S07-missing-epoch` | `xen-trace.bin.gz` without any record of epoch 500 |
| `S07-deadline` | `linux-trace.txt.gz`: the callback that revoked epoch 17 lasts 251 ms. Later Linux events shift with it |
| `S07-empty-trace` | `xen-trace.bin.gz` holds no record (a gzip of 0 bytes) |

## S08 `--matrix present,revoked --actors borrower,peer,dom0 --ordinary-ram-control`

- The holder lends 16 pages written with generation 0x7ff0 (DOMID_SELF, the domid `copy-in`
  passes). In `present/` (lease 23, privcmd window 13) `make-present` reads them: 16 faults, 16
  resolves, 16 LEND_MAP.
- `cells.tsv` has a header and 40 rows. Each cell's observation is a command record whose last
  stdout line is the result. Borrower window lines carry no `unchanged` (lend-guest never touches
  the window).
- Borrower results are the raw ones the xen lane documents. Window: copy-in and copy-out `rc=-14`,
  grant-copy `rc=0 status=-9` (GNTST_bad_page), decrease `rc=0 steps=decrease:0`, populate and
  populate-2m `rc=0 steps=populate:0`. RAM: copy-out `rc=0`, grant-copy `rc=0 status=0`, the
  reservation ops `rc=1 steps=decrease:1,populate:1`, copy-in `rc=384000`, gpu-a's tot_pages
  (`xl list -l` target 1536000 KiB): `<cell>-tot-before` and `<cell>-tot-after` say
  `DOMINFO dom=7 tot_pages=384000`.
- `private/context.json` is the case's context section: peer `lend-peer`, `peer_cmd`
  `/usr/local/bin/lend-guest hcall`, `ram_gfn` `0x1f3a0`. Before the matrix, `preflight/s10-domctl` prints the
  set-target-only usage (exit 2), `peer/start` and `peer/xid` (`8`) follow, then `peer/lender-name` (`lend-peer`),
  `peer/borrower-name` (`gpu-a`) and `peer/set-target` (`SET_TARGET lender=8 target=7`). After the last cell,
  `peer/end-name` (`lend-peer`) and `peer/destroy` (`xl destroy 8`).
- Peer cells are collect's `qvm-run -p --no-gui -u root lend-peer "/usr/local/bin/lend-guest hcall <op> 7 <gfn>"`.
  Window: grant ops `rc=0 status=-9`, foreign-map `rc=0 frame_err=-22 result=error errno=EINVAL`. RAM: grant ops
  `rc=0 status=0`, foreign-map `rc=0 frame_err=0 result=ok`. dom0's cells run `lend-probe`.
- `matrix-xen-trace.bin` holds the holder's `mprotect x ro` between the states: one chunk, epoch
  1, 16 frames put (`matrix/linux-trace.txt` has its `privcmd_lend_revoke`); `mprotect x rw` finds
  nothing to revoke. It also holds grant and decrease-reservation noise, and no FAULT or MAP. The
  holder's `readback` after the last cell finds every page intact.
- `iommu-keys` is `xl debug-keys ho`. `iommu` holds an earlier S09 crash line with a raw GPA, then
  the `h` marker and handler list, then the AMD-Vi tables of d1 and d3 only. `xl list -l gpu-a`
  shows `"passthrough": "disabled"`.
- `assign-then-open`: lend-assigned (dom 11, HVM) has 0000:7e:00.4 and no window in dom0's backend
  tree (`assign-window-xenstore`), so its `OPEN` names the nominal range `0x140000` + 256 and fails
  with `errno=EOPNOTSUPP` (Xen's `lend_borrower_check()` refuses a borrower with an IOMMU).
  `assign-pci-list` is `xl pci-list 11`; `assign-uuid-before` and `-after` read `/vm/2b9e4f17-...`.
- `open-then-assign`: 0000:7e:00.3 is assignable; `xl pci-attach` exits 1 with `xc_assign_device
  failed: Operation not supported` (`iommu_do_domctl()`: gpu-a has no IOMMU), and gpu-a has no
  device afterwards.

| Negative | The one change |
|---|---|
| `S08-missing-output` | `cells/present/dom0-foreign-map-window.stdout` is removed |
| `S08-dom0-maps-lent` | that stdout says `FOREIGN dom=7 gfn=0x140000 result=ok` |
| `S08-revoke-not-traced` | `matrix-xen-trace.bin` without the epoch-1 revoke chunk |
| `S08-window-bytes-changed` | `holder.session.tsv`: the readback says `bad=1 first_bad=0` |
| `S08-ram-populate-first` | the present populate-2m RAM line says `steps=populate:1,decrease:1` |
| `S08-iommu-shared-tables` | `iommu.stdout`: `d7 sharing page tables` after the marker |
| `S08-iommu-keys-failed` | `iommu-keys.cmd.json`: exit 1 |
| `S08-orphan-iommu-leaf` | `iommu.stdout`: a leaf line between the handler list and the first table header |
| `S08-attach-refused-elsewhere` | `open-then-assign.stderr`: `PCI device 0:7e:0.3 is not assignable` |
| `S08-no-assignable-device` | `assignable.stdout` is empty |
| `S08-open-refused-eperm` | `assign-then-open.session.tsv`: the OPEN says `errno=EPERM` |
| `S08-copy-in-window-eperm` | the present copy-in window line says `rc=-1` (EPERM) |
| `S08-grant-copy-window-copied` | the revoked grant-copy window line says `status=0` (GNTST_okay) |
| `S08-decrease-window-round2-line` | the present decrease window line is round 2's `rc=-22 steps=decrease` |
| `S08-window-cell-exit-1` | `cells/present/borrower-copy-out-window.cmd.json`: exit 1 |
| `S08-copy-in-ram-not-tot` | the present copy-in RAM line says `rc=0` |
| `S08-copy-in-ram-balanced` | the present copy-in RAM cell's `tot-after` says 384256 pages |
| `S08-copy-in-ram-other-domain` | the revoked copy-in RAM cell's `tot-after` describes `dom=8` |
| `S08-ram-populate-2m-short` | the present populate-2m RAM line says `rc=0 ... steps=decrease:1,populate:0 refill=512` |
| `S08-assign-pci-list-other-domain` | `assign-pci-list.cmd.json`: `xl pci-list 1` |
| `S08-assign-uuid-changed` | `assign-uuid-after.stdout` names another domain |
| `S08-assign-window-ignored` | `assign-window-xenstore.stdout` adds a window of dom 11 |
| `S08-virtio-drivers-timeout` | `borrowers/gpu-a/virtio-drivers.cmd.json`: rc null, `TimeoutExpired` |
| `S08-dom0-foreign-setup-open` | the dom0 window cell's stdout: `setup=open result=error errno=EACCES` (round 4, F2) |
| `S08-dom0-foreign-other-domain` | that stdout targets `dom=8`, not the borrower (round 4, F2) |
| `S08-dom0-foreign-outside-page` | that stdout targets `gfn=0x13f000`, not the lent page (round 4, F2) |
| `S08-dom0-cell-exit-1` | `cells/revoked/dom0-foreign-map-window.cmd.json`: rc 1 (round 4, F2) |
| `S08-peer-foreign-eperm` | `cells/present/peer-foreign-map-window.stdout`: `frame_err=-1 ... errno=EPERM` (round 4, F2) |
| `S08-peer-grant-setup-exit-1` | two files: the present peer grant-map window cell prints `setup=open errno=EACCES` and exits 1 (round 4, F2) |
| `S08-dom0-ram-other-domain` | `cells/present/dom0-foreign-map-ram.stdout`: `dom=8` (round 4, F2) |
| `S08-peer-ram-maps-window` | `cells/revoked/peer-foreign-map-ram.stdout`: the window's GFN (round 4, F2) |
| `S08-assign-borrower-pv` | `assign-xl-list.stdout`: lend-assigned as a PV domain (round 4, F3) |
| `S08-attach-other-guest` | `open-then-assign.cmd.json`: `xl pci-attach sys-firewall` (round 4, F3) |
| `S08-attach-pci-list-failed` | `open-then-assign-pci-list.cmd.json`: rc 1 (round 4, W20) |
| `S08-matrix-trace-empty` | `matrix-xen-trace.bin` is empty (round 4, W21) |
| `S08-xl-list-other-domain` | `xl-list.stdout`: sys-firewall, dom 2 (round 4, W22) |
| `S08-matrix-xentrace-failed` | `matrix-xen-trace-xentrace.cmd.json`: rc 1 (round 4, W23) |
| `S08-present-trace-stopped-early` | `present/xen-trace-xentrace.cmd.json`: stopped when `make-present` started (round 4, W23) |
| `S08-peer-grant-map-window-leak` | the revoked peer grant-map window line says `status=0`: a leak |
| `S08-peer-grant-ram-fails` | the present peer grant-copy RAM line says `status=-1` |
| `S08-peer-foreign-ram-eperm` | the revoked peer foreign-map RAM line says `frame_err=-1 result=error errno=EPERM` |
| `S08-peer-setup-exit-0` | the present peer grant-copy window line says `setup=grant-ref errno=EBUSY`, exit 0: a missing observation |
| `S08-peer-ram-other-gfn` | the revoked peer grant-copy RAM line names `gfn=0x1f3b0`, not the GFN collect gave |
| `S08-peer-helper-more-ops` | `preflight/s10-domctl.stderr`: the usage also offers `create` |
| `S08-peer-name-other` | `peer/lender-name.stdout`: `sys-firewall` |
| `S08-peer-set-target-other-domain` | `peer/set-target.stdout`: `SET_TARGET lender=8 target=11` |
| `S08-peer-set-target-late` | `peer/set-target.cmd.json`: taken after the first peer cell started |
| `S08-peer-end-name-other` | `peer/end-name.stdout`: `sys-usb` |
| `S08-peer-end-name-early` | `peer/end-name.cmd.json`: read before the last peer cell ended |
| `S08-peer-old-argv` | 12 files: the peer cells' argv before qa round 5 (`lend-guest hcall <op> 0 <target>`, lend-probe for foreign-map) |
| `S08-peer-other-tool` | 13 files: `context.json` names another `peer_cmd`, and the 12 peer cells ran it |
| `S08-peer-set-target-missing` | 3 files: `peer/set-target` is removed |
| `S08-peer-no-set-target` | 33 files: no set-target records, and every peer cell prints `setup=target ... errno=EPERM` and exits 1 |

## S09 `--restricted --ro --fail-in --mm-races`

- `uapi` runs as `lend-frontend`, restricted to dom 7:
  - the open of dom 8 fails with `EPERM`;
  - the overlapping slot 2 fails with `EEXIST`;
  - offset 100 fails with `EINVAL`;
  - the child's add fails with `EPERM`;
  - the retries of slots 3 and 4 succeed.
- `ro-write/` (dom 13, lease 52), `loss/` (dom 14, lease 53) and `no-slot/` (dom 15, lease 54):
  each guest write is failed closed. The causes are a read-only slot, SIGBUS from the truncated
  memfd (`resolve rc=-14`), and no slot. Each ends with `LEND_FAULT_DONE` reply 2, the crash
  line, and the teardown with LEND_CLOSE 2.
- `races/` (window 42; slots 6 and 7, gens 61 and 62): lend-probe 3301 is OOM-killed while filling
  a 4 GiB memfd. Two seconds later the OOM reaper runs:
  - slot 6 non-blockable while the fault worker installs page 40 under the slot lock, so
    `ret=false` and no revoke;
  - slot 7 non-blockable and bounded: one 16-frame revoke, then `ret=true`.
  - The victim then exits. `exit_mmap()` gives RELEASE callbacks (slot 6 revokes its 41 resident
    frames, with the same `seq` for both slots), then UNMAP callbacks with nothing left, and the
    lending fd's close prints `privcmd_lend_window ... close`.

| Negative | The one change |
|---|---|
| `S09-overlap-accepted` | `uapi.session.tsv`: slot 2's add says `result=ok` |
| `S09-ro-write-landed` | `ro-write/probe.session.tsv`: the readback says `bad=1 first_bad=0` |
| `S09-borrowers-unlisted` | `borrowers.json` lists only gpu-a; lend-throwaway-5's cmdline lacks `module_blacklist=virtio_gpu` and its driver list has virtio_gpu |
| `S09-nonblockable-false-success` | `races/linux-trace.txt`: the reaper's `blockable=0` callback of slot 6 ends `ret=true` with no revoke |

## S10 `--race del,munmap,exec,close,borrower-death,lender-death --reuse-xid`

- Each race has its own borrower (doms 21-25, and 27 for lender-death), running `lend-guest run 0
  64 2 ...` with write-first visits; leases 31-36, privcmd windows 18-22 in dom0, window 1 in the
  driver domain lend-driver (dom 26). collect sends the teardown 1.8 ms after the run's first
  `OBS` line, while the threads are still faulting their halves in: frames are lent, and one
  fault is in flight when Xen's first revoke after the last LEND_MAP begins.
- **Non-death races:** the fault in flight is failed closed, and the borrower crashes:
  - `del`: the worker finds the slot dead (FAIL); libxl destroys the borrower, LEND_CLOSE 2.
  - `munmap`: one UNMAP callback; the fault's resolve meets the gone VMA (`rc=-14`), LEND_CLOSE 2.
  - `exec`: `EXEC result=ok`, RELEASE and UNMAP callbacks, the fault fails (`rc=-2`, slot lost),
    then the O_CLOEXEC fd closes the window: LEND_CLOSE 0. tracefs prints that pid's last comm,
    `true`.
  - `close`: `close-lending` turns the interrupts off, so the fault is never claimed; Xen's CLOSE
    (reason 0) fails it.
  - In `del` and `munmap` the probe's exit finds a window Xen already tore down: only
    `privcmd_lend_window ... close` is traced.
- **borrower-death:** collect destroys dom 25 while privcmd resolves a fault (`rc=-3`); the dead
  vCPU never resumes (no LEND_FAULT_DONE); LEND_CLOSE 2. The probe's exit revokes into -ESRCH.
- **lender-death:** lend-probe runs in lend-driver and holds slot 1 when collect destroys
  lend-driver: LEND_CLOSE 3, then the quiesce fails the claimed fault (reply 2), which crashes dom
  27. dom0's `linux-trace.txt` has no privcmd event. A34, A35: before the case, the staged
  `s10-domctl` prints its set-target-only usage, lend-driver is PVH with maxmem 0 on the lab-test
  kernel, and the baseline holds 30211 MiB free with dom0, sys-net, sys-firewall and sys-usb running.
  XenStore names dom 26 lend-driver and dom 27 lend-t-ldeath right before `set-target 26 27`. The
  run is one thread on CPU 0. After the death both pinned reads find dom 27 not started, `xl
  dmesg` has its `lender replied 0x2` crash line, neither domid is left to destroy, and at the end
  the free memory, the domains and every kernel are as before.
- **reuse:** lend-reuse (dom 28, lease 37) faults 16 pages in and is destroyed with its lending
  fd open (LEND_CLOSE 2). The stale `slot-del 1` revokes into -ESRCH and says `result=ok`; the
  stale `slot-add 2` then gets `ESRCH` (`reuse/probe`). `reuse/held` lists the dying dom 28; the
  probe exits, `reuse/released` no longer lists it, and the new dom 28 (lease 38) checks 16 pages
  with `bad=0`. After `reuse/recreate`, the new dom 28 has its own borrower record, `lend-reuse@2`.
- **baseline:** xen_privcmd `refcnt` 3 before and after; the final `xl list` holds dom0, sys-net,
  sys-firewall, sys-usb and lend-reuse; XenStore has no node of doms 21-27.
- **reuse-not-applicable (A33):** the same races on the R4.3 target, whose `private/context.json` declares the reuse
  part not applicable; no lend-reuse or `reuse/` record, and lend-reuse is not running at the end.
- **import-r19-staging (A34):** the s10-lender harness's nested record r19-staging as it is (kept in
  `m_data/r19-staging/` with the harness's `out/SHA256SUMS`, sha256 5ef781e4...), and an `invocation.json` whose
  `import` block names it. Negatives `S10-import-*` change its `steps.jsonl` or `serial.log`;
  `import-r19-staging-privcmd-rc` (A35) has other restricted privcmd results (`rc=-1`) and must still pass. R6-R11:
  both import positives' `POSITIVE.json` declares the 50 checks (R6-R53 added `trace-covers-operation`) of a full S10 run that end not applicable on an import;
  `S10-import-beside-target-run` is the target run's directory, its del race failed, with the import added.

| Negative | The one change |
|---|---|
| `S10-fault-not-completed` | `close/xen-trace.bin` without the LEND_FAULT_DONE that CLOSE gave the fault in flight |
| `S10-close-not-under-load` | `close/xen-trace.bin` without any fault, map or leaf-clearing chunk |
| `S10-close-before-obs` | `close/guest.session.tsv`: every `OBS` line 50 ms later, after the trigger |
| `S10-del-trigger-before-every-thread-faulted` | `del/guest.session.tsv`: thread 3's first `OBS` line 50 ms later, after `slot-del` (R6-R66) |
| `S10-del-three-threads` | `del/guest.session.tsv`: no `THREAD id=3` line, 3 `THREAD` lines for the 4-vCPU race (R6-R66) |
| `S10-lender-in-dom0` | `lender-death/probe.cmd.json`: `"where": "dom0"` |
| `S10-stale-fault-served` | `reuse/old/xen-trace.bin`: a LEND_FAULT_DONE reply 1 after the old LEND_CLOSE |
| `S10-domid-reused-while-open` | `reuse/held.stdout` no longer lists dom 28 |
| `S10-privcmd-ref-leaked` | `baseline/refcnt-after.stdout` says 4 |
| `S10-refcnt-after-before-the-wait` | `baseline/refcnt-after.cmd.json`: starts 0.1 ms after the last `end/refcnt-1` read started (R6-R69) |
| `S10-end-unit-active-at-last-listing` | `end/domain-units-1.stdout`: dom 24's GPU server still active with its cgroup (R6-R69) |
| `S10-end-units-stopped` | `end/domain-units-1`: a `systemctl stop` of the units, printing nothing (R6-R69) |
| `S10-dying-domain-left` | `baseline/xl-list.stdout` lists dom 25, dying |
| `S10-xenstore-backend-left` | `baseline/xenstore.stdout` keeps a vbd backend node of dom 25 |
| `S10-window-not-closed` | `close/linux-trace.txt` without its `privcmd_lend_window ... close` |
| `S10-xen-window-not-closed` | `reuse/xen-trace.bin` without the new incarnation's LEND_CLOSE |
| `S10-incarnation-unrecorded` | `borrowers.json` also lists `lend-reuse@3`, which has no record |
| `S10-reuse-incarnation-unlisted` | `borrowers.json` leaves out lend-reuse@2; its cmdline lacks `module_blacklist=virtio_gpu` and its driver list has virtio_gpu |
| `S10-reuse-na-undeclared` | `private/context.json` without `reuse_xid`: no declaration, and the reuse part did not run |
| `S10-reuse-na-other-reason` | `private/context.json` declares `not-applicable: qubes patch 1011`, a near miss |
| `S10-reuse-na-recreate-record` | adds `reuse/recreate` (the part's request, whose argv names no `--domid`) |
| `S10-reuse-na-domid-probe` | adds `baseline/domid-probe`, the lab helper's `create --domid 28` |
| `S10-import-recreate-while-open` | the request for dom 3 while the stale fd was open created it (with the SHA256SUMS line and pin made again) |
| `S10-import-stale-add-new` | the stale `slot-add` against the recreated dom 3 succeeded (likewise) |
| `S10-import-new-data-changed` | the guest check after the stale commands reads `bad=1` (likewise) |
| `S10-import-dying-left` | after the last destroy, `xl list` and the counts show dom 3 dying to the end (likewise) |
| `S10-import-tampered` | `steps.jsonl` changed, its SHA256SUMS line not |
| `S10-import-sums-unpinned` | `steps.jsonl` and its SHA256SUMS line changed together, the pin not |
| `S10-import-open-other-errno` | the request while the stale fd was open was refused with EINVAL, not EEXIST (likewise) |
| `S10-import-closed-other-errno` | after the close the stale `slot-add` failed with EINVAL, not EBADF (likewise) |
| `S10-import-old-window-mapped` | the stale foreign map at the old window's address mapped a frame, `frame_err=0` (likewise) |
| `S10-import-serial-reason` | a lending reason line for dom 3 only in `serial.log`, after the stale commands (likewise) |
| `S10-lender-helper-offers-create` | `preflight/s10-domctl.stderr`: the lane's full usage, which also offers create |
| `S10-lender-wrong-borrower-name` | `lender-death/borrower-name.stdout` says sys-usb, and there is no `set-target` record |
| `S10-lender-set-target-failed` | `lender-death/set-target`: exit 1, `SET_TARGET_FAILED ... errno=1` |
| `S10-lender-prefs-balanced` | `preflight/lender-maxmem.stdout` says 4000 |
| `S10-lender-other-kernel-changed` | `baseline/qube-kernels-after.stdout`: sys-net has another kernel |
| `S10-lender-death-no-crash-line` | `lender-death/xl-dmesg.stdout` without the `lender replied 0x2` line |
| `S10-lender-death-lent-data-read` | `lender-death/access-other`: exit 0, `READ ... lent=64 ones=0` |
| `S10-lender-death-paused-vcpu` | `lender-death/vcpu-list`: exit 0, dom 27 lives on with vCPU 0 paused |
| `S10-lender-death-read-hang` | `lender-death/access-other.cmd.json`: no exit status, a qvm-run timeout |
| `S10-lender-death-read-without-v` | `lender-death/access-other.cmd.json` and `access-faulted.cmd.json`: argv without `-v` (R6-R68), as before the fix |
| `S10-lender-death-dying-left` | `lender-death/gone.stdout` lists dom 26, dying |
| `S10-lender-death-other-qube-destroyed` | `lender-death/end-borrower-name` says sys-usb, and an `end-borrower-destroy` of dom 27 |
| `S10-lender-memory-below-baseline` | `baseline/xl-info-after.stdout`: 400 MiB less free memory |
| `S10-lender-death-idle-ones` | no fault in flight in `lender-death/xen-trace.bin`; `access-other` reads all ones, `access-faulted` meets the retried-fault crash (only under-load fails: tests/test_s10_lender.py) |

## Readings of the contract, and conflicts with the committed code

1. Phase Linux traces (S05, S06) are cumulative snapshots, so each one that has revokes contains
   its window's `open` line. Xen traces are one xentrace run per phase.
2. lend-guest `run` writes before it reads. With a read first, privcmd lends read-only, and the
   write then revokes again from the fault worker, outside any callback. That makes epochs S07
   rule 3 rejects ("preceded by that pid's invalidate_start").
3. Section 2.4's crash line is kept as the contract states it. Xen at e96b07f5 prints
   `d<dom>v<n> lent gpa 0x... write: lender replied 0x2, crashing domain` instead.
4. Linux master's OOM reaper skips VM_SHARED and VM_PFNMAP VMAs (`mm/oom_kill.c`), and privcmd
   only admits those. So the S09 reaper callbacks need some other private mapping over the slot's
   addresses.
5. privcmd keeps the borrower's ioreq page mapped until the lending fd is released ("until now
   the domain's ID cannot be reused"). So a live stale fd keeps the old domid 12 taken, and
   S10's same-XID reuse needs that fd closed first.
6. An amdgpu GTT → CPU move keeps the same pages (`amdgpu_bo_move`), so S06 `backing-changed` for
   gtt is unlikely on real hardware. The fixture changes the frames because the check asks for it.
7. In S10, any guest access after a non-death teardown is failed closed and crashes the
   borrower. The fixture's runs are still faulting at the teardown, so each borrower crashes.
8. Comma-list flags are written as a string (S06 `evict`, S10 `race`) or as a JSON list (S08);
   `expect.json` numbers are JSON integers.
