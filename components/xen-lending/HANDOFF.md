# Xen lane HANDOFF: memory lending, hypervisor side

## Round 3 (2026-12-09)

Branch `lending` in `xen/`, final head `4de49e4944dc9d17f983ae4d2c7702280830f449`: the same 8 commits on Xen staging `2886b63d36d2`, with the round-3 fixes folded into commits 1, 2 and 4 (44 files, +2639/-22 against staging; 10 files, +166/-33 against round 2). Round 2 stays on branch `lending-r2` (`6f214c921f09`), with its patches in `patches-round2/`, its artifacts in `art-round2/`, its build, tools, trace and apply evidence in `evidence-round2/` (copied at 13:00 UTC), and its harness and mutant evidence in `evidence/r2/`. Round-3 evidence is under `evidence/r3/`; `evidence/r3/final-status.txt` lists every verification step with its time and result.

Inputs: the brief (`research-20261209/phase1/xen-r3.md`), the nested lane's timing report, the orchestrator's re-review of round 2 (`review-series-xen-r2.md`, three findings) with its decisions, and the orchestrator's decision GR9.

Correction: `evidence/layout/` was overwritten at 12:37:06 UTC by the r43-xen lane's rerun of the same test (`evidence/layout/CORRECTION.txt`); this lane's 11:35:46 UTC round-2 run is lost, and the copy in `evidence-round2/layout/` holds the other lane's files too. The round-3 layout evidence is `evidence/layout-r3/`.

Still true: nothing in this round was booted on bare metal. The bed runs below are nested (Xen in KVM on the AMD build host); every other result is a build, a harness run (real hypervisor objects with test doubles around them) or a source review.

### The revoke slowdown is not a hypervisor regression

The brief's premise does not hold: the same `lendtest` (`a9979a34`) on the interim build (`643336cb5622`, `bd226c47...`) is as slow as on the final round-2 build (`6f214c921f09`, `bc0b33ac...`). Both vary by a factor of 40 from run to run. The nested lane's "30 times slower" compared the final build with one interim run that used an older `lendtest` (`522c40d4`, a superseded run). Nothing in the revoke path changed between the two heads, and nothing in this round changes it.

| What was measured | Result | Evidence |
|---|---|---|
| Same `lendtest`, interim vs final, 3 runs each, one boot each (the nested lane's `scripts/dom0/lend-run.sh main`, xentrace and ftrace on) | interim MADV_DONTNEED 1759 / 407 / 5313 ms, DELETE 131 / 2640 / 5337 ms; final MADV_DONTNEED 157 / 1174 / 3212 ms, DELETE 1605 / 677 / 1545 ms; all 6 runs `RESULT PASS (62 checks, 0 failed)` and LENDTRACE PASS | `evidence/r3/bed/ab-20261209T1220Z/{interim,final}/`, `table.md` |
| Work per revoked frame (xentrace of 3 earlier runs: the nested lane's interim run and both final runs) | 256 `TRC_MEM_SET_P2M_ENTRY` records per 256-frame chunk in every chunk of every run, nothing else; median chunk 0.25-0.39 ms in all three (about 1-1.5 us per frame) | `work/slot64-trace.py`, `work/slot64-outliers.py` (output in this section) |
| Where the time goes | a few chunks stall for 0.03-1.1 s between REVOKE_BEGIN and LEAF_CLEAR; between chunks there is no gap (at most 0.13 ms). 60 of 60 stalls (interim) and 39 of 45 (final) start at an even chunk index, the first chunk of a new leaf-table page (512 entries) | `evidence/r3/bed/ab-20261209T1220Z/*/main-*-analysis.txt` |
| What the stalled CPU does (host side, 50 ms samples of the vCPU thread and KVM's counters, aligned through KVM's TSC offset) | the vCPU thread is on the CPU the whole stall (about 40 % in guest mode, 60 % in the host kernel, no run-queue wait); about 300 000 KVM exits and 100 000 KVM remote TLB flushes per second; KVM's shadow counters (`mmu_pte_write`, `mmu_shadow_zapped`, `mmu_flooded`) do not move | same files; `work/r3/bed/sampler.py`, `analyze-case.py` |
| Which instruction exits (host `kvm_exit` histograms of two stalls, one traced run on the final build) | storm 1 (0.75 s): 55 000 nested page-fault exits of the revoking CPU at `write_p2m_entry+0x30b` (Xen's write of the p2m leaf), error code `0x100000007` (write to a present page), on 8 guest pages (the borrower's NPT leaf tables, up to 12 830 exits on one page of 512 entries), and 54 700 interrupt exits at the same instruction; two other CPUs spin in `queue_read_lock_slowpath` waiting for the p2m lock the revoke holds. Storm 2 alike | `evidence/r3/bed/ab-20261209T1220Z/final-traced/main-t2-kvmhist/diff.txt` (`main-t1` is superseded: only one histogram was recorded) |

Cause: the host's KVM (kernel `7.3.4+deb13-amd64`) retries Xen's write into a nested page-table page that it write-protects, tens of thousands of times, until the write goes through. The pause depends on what the nested guest did before, not on the Xen build. On bare metal there is no host hypervisor under Xen, so this mechanism cannot occur there.

Not done from the brief, and why:
- Item 2 (fix): there is no hypervisor cause to fix; nothing was changed for the slowdown.
- Item 3 (a deterministic check that fails on `6f214c921f09`): impossible without a regression. The cost is now counted instead of timed (group "COST. a revocation, counted instead of timed": one p2m lookup per frame in the range, one p2m update per lent frame, one p2m write lock and one TLB flush per 256-frame chunk). It passes on `6f214c921f09` as on the final head. Two mutants that add per-frame work (`cost-lookup`: a second lookup per frame; `cost-update`: a second update per lent frame) are killed by it.

### Nested measurements: the 64 MiB slot, before and after

The nested lane's `main` scenario (`scripts/dom0/lend-run.sh`, `lendtest a9979a34`, xentrace and the privcmd tracepoints on), one boot per build, run by `work/r3/bed/ab-run.sh`. Each row is one run; "in Xen" is the time between the first REVOKE_BEGIN and the last REVOKE_END of the slot in xentrace. `fixed` is the round-3 head before GR9 (`31a688c036`), `final-r3` the final head; `final-control` is one run of the round-2 build right after `fixed`, under the same host load. All evidence: `evidence/r3/bed/ab-20261209T1220Z/<build>/main-N/`, the table in `.../table.md`.

| Build | Case | xen.gz sha256 | MADV_DONTNEED ms | in Xen ms | DELETE ms | in Xen ms | lendtest | lendtrace | host load (1 min) |
|---|---|---|---|---|---|---|---|---|---|
| interim | main-1 | `bd226c47b65f...` | 1759 | 1747 | 131 | 130 | PASS 62/0 | PASS | 4.63 |
| interim | main-2 | `bd226c47b65f...` | 407 | 395 | 2640 | 2639 | PASS 62/0 | PASS | 2.05 |
| interim | main-3 | `bd226c47b65f...` | 5313 | 5302 | 5337 | 5336 | PASS 62/0 | PASS | 1.32 |
| final | main-1 | `bc0b33ac32ee...` | 157 | 131 | 1605 | 1603 | PASS 62/0 | PASS | 2.07 |
| final | main-2 | `bc0b33ac32ee...` | 1174 | 1162 | 677 | 676 | PASS 62/0 | PASS | 6.08 |
| final | main-3 | `bc0b33ac32ee...` | 3212 | 3200 | 1545 | 1544 | PASS 62/0 | PASS | 3.34 |
| final-control | main-1 | `bc0b33ac32ee...` | 1202 | 1164 | 1521 | 1517 | PASS 62/0 | PASS | 5.33 |
| fixed | main-1 | `18f30df44e71...` | 913 | 901 | 690 | 689 | PASS 62/0 | PASS | 11.28 |
| fixed | main-2 | `18f30df44e71...` | 977 | 959 | 1330 | 1329 | PASS 62/0 | PASS | 7.41 |
| fixed | main-3 | `18f30df44e71...` | 895 | 881 | 1090 | 1088 | PASS 62/0 | PASS | 6.59 |
| final-r3 | main-1 | `a58f7d70a589...` | 306 | 277 | 92 | 89 | PASS 62/0 | PASS | 20.42 |
| final-r3 | main-2 | `a58f7d70a589...` | 693 | 679 | 872 | 871 | PASS 62/0 | PASS | 17.89 |
| final-r3 | main-3 | `a58f7d70a589...` | 1056 | 1041 | 302 | 301 | PASS 62/0 | PASS | 13.22 |

- No build is faster or slower than another: every build ranges over a factor of 6-40 (MADV_DONTNEED 157-5313 ms, DELETE 92-5337 ms), and host load (1.3 to 20) does not order the results either.
- Interim against final, as the brief asked: interim median 1759 ms (MADV_DONTNEED) and 2640 ms (DELETE); final 1174 ms and 1545 ms; round 3 (final head) 693 ms and 302 ms.
- 1 GiB, extrapolated honestly: in chunks without a stall, leaf clearing costs 0.25-0.39 ms per 256 frames on this bed (about 1-1.5 us per frame), so 1 GiB (262 144 frames, 1024 chunks) would need about 0.26-0.40 s plus 1024 flushes of 7-10 us. With this bed's stalls, a single 64 MiB revoke took up to 5.3 s, so a 1 GiB sweep here could take minutes. Neither number says anything about bare metal, where no host hypervisor exists: the bare-metal S07 run decides.

### Re-review findings (`review-series-xen-r2.md`, ACCEPT-WITH-FIXES): fix, check, mutant

Each check fails on the objects of the round-2 head `6f214c921f09` (built from a worktree of branch `lending-r2`; `evidence/r3/harness-r2-{y,full}.log`, value in brackets) and passes on the final objects (`evidence/r3/harness-final-{y,full}.log`). Each mutant removes one fix from the final tree (`evidence/r3/mut-<name>.diff`) and is killed by the check named after the arrow (`evidence/r3/mut-<name>-harness.log`; all in `evidence/r3/mutants-kills.txt`).

| Finding | Fix (commit) | Check failing on round 2 (value) | Mutant -> killed by |
|---|---|---|---|
| F1 MAJOR: a borrower destroying its own lender (FLASK) paused itself and spun on its own IOREQ Server lock | `lend_borrower_sync()`: when the borrower is the current domain, only its other vCPUs are paused (`vcpu_pause()`), never the current one (4). Its IOREQ Server lock is only tried then: the destroy returns `-ERESTART`, a continuation, while another CPU holds it (4) | "RR1: the current domain or vCPU is not paused" (1), "RR1: its other vCPU is paused" (0), "RR1: and unpaused" (0), "RR1: its own IOREQ Server lock is only tried" (1), "RR1, lock busy: the destroy is restarted" (0, want -85), "RR1, lock busy: nothing is paused" (1), "RR1, lock busy: the window stays" (0); guest: the reference balance after it | rr1-sync -> "RR1: the current domain or vCPU is not paused"; rr1-trylock -> "RR1: its own IOREQ Server lock is only tried" |
| F1: the combinations that fix cannot make safe (a mutual pause: the borrower pauses its lender while the lender's DMOP pauses the borrower, e.g. `domain_kill()` pausing the lender first) | XSM refuses them at window registration, server creation and `XENMAPSPACE_lend`: the dummy policy refuses a borrower which is the lender's device model (`d->target == current->domain`); FLASK refuses a borrower which holds any `domain`, `domain2`, `hvm` or `shadow` permission over the lender, seen through the lender's target SID, asking the policy directly (`security_compute_av()`; an error refuses) (2; reworked after the own Gemini review, below) | "RR1: a borrower which is its lender's DM: map a window" (0, want -1); debug=y objects only, the full objects use a test double of the hook | rr1-xsm -> that check. FLASK: build only (the harness does not link FLASK) |
| F2 MINOR: a window could cover the default xAPIC page while every vCPU had moved its APIC away | `lend_overlaps_internal_mmio()` also refuses `APIC_DEFAULT_PHYS_BASE` whenever the borrower has a vLAPIC, besides each vCPU's current base (4) | "RR2: a window over the default xAPIC page, APICs at base 0" (0, want -16); control "RR2: a window next to the xAPIC page" passes on both | rr2-xapic -> it |
| F3 MINOR: an unmap racing Xen's teardown got `-ENOENT` | `lend_torn_down` is set right after the window lent into the dying domain is torn down, before that domain's IOREQ Server lock is released; the flag at the end stays for domains without a window (4) | "RR3: the lender's unmap as the borrower's lock is released" (-2, want -3) | rr3-flag -> it |

Why not `domain_pause_except_self()`, as the decision suggested: `do_domctl()` holds the calling domain's `hypercall_deadlock_mutex` (`domctl_lock_acquire()`, `xen/common/domctl.c:120-145`, taken at `:595`, released at `:955`, around `XEN_DOMCTL_destroydomain` at `:757`). `domain_pause_except_self()` (`xen/common/domain.c:1747`) only trylocks that mutex, so inside the destroy it would return `-ERESTART` forever. With the mutex already held, pausing the other vCPUs directly is what it does after its trylock: no other vCPU of the borrower can be pausing this one, and none of them can spin on a lock this vCPU holds while it waits (DMOPs and `XENMEM_acquire_resource` look the target up with `rcu_lock_remote_domain_by_id()`, so a domain never takes its own IOREQ Server lock; `domctl_lock` and the mutex are only ever tried). Debug builds assert that the mutex is held.

Since the flag is now also set where the window goes, round 2's `r1-flag` mutant (the flag at the end) is killed through borrowers without a window; the new group "R1. dying borrower without a window" makes that explicit.

### GR9 closed: F5, R1 and the size query scoped to lending (orchestrator decision)

An ordinary IOREQ Server, and a domain which never had a lending window, now get what stock Xen gives, with lending compiled in and out. Lending servers, and domains which had a lending window, keep F5's and R1's `-ESRCH` and the one-frame size reply. All changes are in commit 4 (comments in commit 1).

| Path | Round 3 before GR9 (`31a688c036`) | Now | Check (value on `31a688c036` objects, `evidence/r3/harness-r3a-{y,full}.log`) | Mutant -> killed by |
|---|---|---|---|---|
| `ioreq_server_get_frame()` on a dying domain | `-ESRCH` for every server, before the lookup | `-ESRCH` only for a lending server (after the lookup and the emulator check); ordinary servers as stock | "GR9, ordinary server, dying: acquire its page" (-3, want 0) | gr9-f5-get-frame (the unconditional check back) -> it; f5-get-frame (ported: no check for lending servers) -> "dying: acquire the page" |
| `ioreq_server_set_state()` on a dying domain | the same | the same | "GR9, ordinary server, dying: enable it" (-3, want 0) | gr9-f5-set-state -> it; f5-set-state (ported) -> "dying: enable the server" |
| Destroy of a server which is gone, after Xen's teardown | `-ESRCH` for every domain | `-ESRCH` only if the domain had a lending window (new internal `lend_had_window`, set when a window is published); otherwise stock `-ENOENT` | "GR9, ordinary server, dying: destroy it again" (-3, want -2); round 2's "dying borrower: destroy ioreq server" now expects `-ENOENT` (no server, no window), as the decision requires (-3 on `31a688c036`) | gr9-r1-gone (R1's `-ESRCH` for every gone server back) -> it; gr9-had-window (the record never set) -> "GR9, had a window: destroy the server which is gone" |
| Resource size query | stock value for ordinary servers and unknown ids already; one frame for a lending server | unchanged; the lending branch now starts with `IS_ENABLED(CONFIG_MEM_LENDING)` | "GR9, ordinary server, dying: frames (stock)" (2) and "GR9, unknown id, dying: frames (stock)" (2) pass on both | r4-frames (ported) -> "size query: frames of a lending server" |

Lending compiled out: every changed condition is false at compile time then (`ioreq_server_lending(s)` is `IS_ENABLED(CONFIG_MEM_LENDING) && s->lending`; `mem_lending_torn_down()` and the new `mem_lending_had_window()` are `false` stubs; the size query's lending branch starts with `IS_ENABLED`), so the compiler drops them. Binary comparison of the lending-off build with staging (the r43-xen lane's `fn-class.py`, copied to `work/r3/`): of 5132 functions in staging and 5136 in the lending-off build, 76 differ (43 only in offsets and constants, 33 in code), and 4 exist only in the lending-off build (`evidence/r3/lending-off-vs-staging.txt`). `ioreq_server_get_frame` is identical to staging and holds no `-ESRCH` constant (round 2 had one). `ioreq_server_set_state()` and `ioreq_server_destroy()` are inlined into `ioreq_server_dm_op`, and the size query into `do_memory_op`; both still differ from staging through other unconditional parts of the series (the lending creation flag, the `XEN_DMOP_IO_RANGE_LEND` type, `XENMAPSPACE_lend`, the lending skip in `ioreq_server_select`/`ioreq_broadcast`), so for those paths the evidence is the compile-time-false conditions above and the harness, not a binary diff.

### Own Gemini review of round 3

Task `st_01a25ae4`, category `gemini-carbon` (direct Google Gemini 4 Carbon, 31 min), on the round-3 delta at `31a688c036` (report `work/r3/gemini-review-r3.md`, sha256 `0c04fe08e0f01a70288d7cc4ffdb9d167f131380ea9a024e6e4d8c07a5197f2e`). It confirmed RR1 (including the `domctl_lock_acquire()` claim and that no other borrower vCPU can spin on a lock held during the pause), RR2, RR3 and the revoke order, reference and lock-order invariants. Its five findings are all in the XSM refusal and its wording:

| # | Finding | Disposition (commit) |
|---|---|---|
| GE1 MAJOR | FLASK compared against the lender's own SID, missing the target SID that a device-model borrower holds | fixed: `domain_target_sid(d, current->domain)` (2) |
| GE2 MAJOR | many more permissions pause the lender (hvm `setparam`, domain `resume`, `max_vcpus`, `setvcpucontext`, domain2 `soft_reset`, `vm_event`, shadow ...) | fixed: a borrower holding any `domain`, `domain2`, `hvm` or `shadow` permission over the lender is refused (2) |
| GE3 MAJOR | `XEN_DOMCTL_set_target`, a FLASK relabel or policy load after the window was set up can create the refused relation | kept, open risk: these control-domain or policy changes are not checked after setup (documented in the design doc) |
| GE4 MINOR | `avc_has_perm_noaudit()` changes the AVC cache, refuses everything in permissive mode and fails open on errors | fixed: the policy is asked with `security_compute_av()`, no side effects, an error refuses (2) |
| GE5 NIT | the doc said a borrower may destroy its lender under FLASK, which the check now refuses | fixed: docs and comments say it is possible only after a FLASK policy or label change (1, 4) |

GE1, GE2 and GE4 are build-only: the full configuration compiles `flask/hooks.c` (exit 0, 0 warnings), but the harness does not link FLASK, so they have no harness check or mutant.

Fable: not launched (COMMON.md, REVIEWS).

### The harness in round 3 (`work/tests/harness/`, version `363227f126c24718`)

- New test doubles (labelled TEST DOUBLE in `env.c`): `vcpu_pause()`/`vcpu_unpause()`; `domain_pause()` and `vcpu_pause()` count a pause of the current domain or vCPU as an error; `_rspin_trylock()`, with the borrower's IOREQ Server lock held by "another CPU" on request; `_rspin_lock()` counts the borrower taking its own IOREQ Server lock; the lender's unmap can be run at the moment the borrower's IOREQ Server lock is released; the borrower's p2m write locks and the calls through its p2m `get_entry`/`set_entry` hooks are counted (the harness's own lookups are not).
- New groups: "RR1. the borrower destroys its lender", "... lock busy", "RR1. reference balance after the borrower destroyed its lender" (guest), "RR1. a borrower which is its lender's device model" (debug=y objects), "RR2. a window over the default xAPIC page", "RR3. unmap as Xen's teardown releases the lock", "R1. dying borrower without a window", "GR9. an ordinary server on a dying domain", "GR9. a domain which had a lending window", "COST. a revocation, counted instead of timed". Doubles for GR9: the same static server set up as an ordinary IOREQ Server, and a size query for any id.
- One round-2 expectation changed with the GR9 decision: "dying borrower: destroy ioreq server" (no server, no window ever) now wants stock `-ENOENT` instead of `-ESRCH`.
- Final head: debug=y objects 485 checks in the process and 606 in the guest; full objects 485 and 609. All pass.

### Verification on the final head (`work/r3/final-r3.sh`)

| Check | Result | Evidence |
|---|---|---|
| Builds debug=y, debug=n, full (`work/final.sh`) | exit 0, 0 warnings; the public header checks ran in all three | `evidence/build/lend-debug-{y,n,full}.log` |
| Lending compiled out; HVM compiled out | exit 0, 0 warnings, no `mem_lending.o` | `evidence/build/lend-mem_lending-off.log`, `lend-hvm-off.log` |
| No new warning against staging | `RESULT: no new warning` | `evidence/build/warnings-diff.txt` |
| Every commit builds (debug=y and n) | 16 of 16 exit 0, 0 warnings | `evidence/build/per-commit.log` |
| arm64, defconfig and +IOREQ/XSM, base and lending | 4 of 4 exit 0, 0 warnings | `evidence/build/arm64-*.log`, `evidence/r3/arm64-summary.txt` |
| tools/include, FLASK policy, xenalyze, on the final head | 4 steps exit 0 | `evidence/tools/tools-lending.log` |
| Struct layouts -m64 and -m32, with the negative controls (a planted wrong size and the base tree both fail) | `RESULT: PASS` | `evidence/layout-r3/layout.log` (the status file's "layout:" line read the overwritten `evidence/layout/layout.log`; this file is the round-3 result) |
| Trace decode | `RESULT: PASS` | `evidence/trace/trace-decode.log` |
| Harness, final debug=y and full objects | PASS in both runs | `evidence/r3/harness-final-{y,full}.log` |
| Harness, objects of the round-3 head before GR9 (`31a688c036`, worktree `r3a-tree`; control for GR9) | FAIL in exactly the two GR9-affected groups, 8 checks each config, by name | `evidence/r3/harness-r3a-{y,full}.log` |
| Harness, round-2 objects (control for this round's fixes) | FAIL in exactly the RR and GR9 groups: 7 and 8 groups (debug=y), 6 and 7 (full), 32 and 30 checks, by name | `evidence/r3/harness-r2-{y,full}.log` |
| Harness, round-1 objects (control) | FAIL: 25 groups (process), 33 (guest) | `evidence/r3/harness-r1-y.log` |
| Mutants: round 2's 35 (5 of them ported to the GR9 code) and this round's 11 | 46 of 46 killed by a named check (43 on debug=y objects, 3 on full objects), one harness version; a round-2 mutant counts only if a check that killed it in round 2 fails again | `evidence/r3/mutants-kills.txt`, `mutants-summary.txt`, `mut-*.diff`, `mut-*-harness.log` |
| Lending compiled out against staging, per function | see GR9 above | `evidence/r3/lending-off-vs-staging.txt` |
| Series applies to staging | `git am` exit 0, identical trees | `evidence/series-apply.log` |

### Delta for the r43-xen backport (`git diff lending-r2 lending`: 10 files, +166/-33; `work/r3/round3-delta.diff`, sha256 `dea7d151d0222cd8e75f7809cf30a70bcc3754e81b405c312673c69c95735829`)

1. `xen/arch/x86/mm/mem_lending.c`, `lend_overlaps_internal_mmio()`: also refuse `APIC_DEFAULT_PHYS_BASE` (one page) when `has_vlapic(d)` (RR2).
2. `mem_lending.c`: new `lend_borrower_sync(d)`; `lend_window_teardown()` calls it instead of `domain_pause(d); domain_unpause(d);` (RR1).
3. `mem_lending.c`, `mem_lending_domain_teardown()`: `rspin_trylock()` and `-ERESTART` when the borrower is the current domain (RR1); `d->arch.hvm.lend_torn_down` set right after `lend_window_teardown(w, LEND_CLOSE_BORROWER)` succeeds, under the same lock hold (RR3). Commit 7's `ioreq_server_lend_quiesce()` branch is unchanged.
4. `mem_lending.c`: `mem_lending_had_window()`, and `d->arch.hvm.lend_had_window = true` where a window is published; `asm/hvm/domain.h`: the new internal bool; `xen/mem_lending.h`: its declaration and a `false` stub (GR9).
5. `xen/include/xen/ioreq.h`: `ioreq_server_lending(s)` = `IS_ENABLED(CONFIG_MEM_LENDING) && s->lending` (GR9).
6. `xen/common/ioreq.c`: in `ioreq_server_get_frame()` and `ioreq_server_set_state()` the dying check moves after the lookup and the emulator check and applies to lending servers only; the claim logic of `get_frame`, the port check of `set_state` and the acquisition and lending branches of destroy use the helper; destroy's R1 test becomes `mem_lending_torn_down(d) && (s ? ioreq_server_lending(s) : mem_lending_had_window(d))` (GR9).
7. `xen/common/memory.c`: the size query's lending branch starts with `IS_ENABLED(CONFIG_MEM_LENDING)` (GR9).
8. `xen/include/xsm/dummy.h`, `xsm_mem_lending()`: `-EPERM` when `d->target == current->domain` (RR1).
9. `xen/xsm/flask/hooks.c`, `flask_mem_lending()`: `-EPERM` when the borrower holds any `domain`, `domain2`, `hvm` or `shadow` permission over the lender's target SID (`security_compute_av()`, an error refuses) (RR1, own review GE1, GE2, GE4).
10. `xen/include/public/hvm/dm_op.h` (comment only) and `docs/designs/memory-lending.md` (Exclusions paragraph, Teardown bullet) (commit 1).

No number, structure or layout of the interface changed (layout test PASS); the internal `struct hvm_domain` gains one bool.

### Note for the R4.3 backport: the deferred NPT flush

This round has no revoke fix. The revoke loop of rounds 1-3 does rely on staging's deferred NPT flush: `lend_revoke_chunk()` clears the leaves with the p2m lock held (`p2m->defer_flush`), so `hap_write_p2m_entry_post()` only sets `p2m->need_flush`; the loop asserts that a flush is pending and runs one `p2m_tlb_flush_sync()` per 256-frame chunk before any reference is dropped. On Xen 4.19, NPT flushes as each present entry is replaced, and the backport adds one explicit flush per chunk (its adaptation 3). The order still holds there, but the COST group's "one TLB flush per chunk" is a staging fact: on 4.19 the count is one per lent frame plus one per chunk, each a flush on the borrower's dirty CPUs. That cost is part of what the bare-metal S07 run on the backport measures.

### Commits

| # | Commit | Subject |
|---|---|---|
| 1 | `bb62c783bc07bae17ea69d4dec79bb3787d1d4e0` | xen/public: memory lending interface |
| 2 | `7446cc64764a1554d22fe5f3e8e3ad67e314e61e` | xsm: add a mem_lending hook |
| 3 | `996dde13637952ba96e533d36fd54fe21f04f28b` | x86/p2m: introduce memory lending types |
| 4 | `8e99f83a80f9eaeeb7f5218031299486adf7b45b` | x86/hvm: memory lending servers and lending windows |
| 5 | `788620051fa2edbfb5d6828e82d8b230608a464f` | x86/mm: revoke frames lent into a lending window |
| 6 | `37476d5802f3c78531ca7d52c032410757725fd3` | x86/mm: lend frames with XENMAPSPACE_lend |
| 7 | `52844f6a1fca77a57d987a040de022d3ea7bc89b` | x86/hvm: forward faults on lending windows to the lender |
| 8 | `4de49e4944dc9d17f983ae4d2c7702280830f449` | xen/trace: trace memory lending |

Same author and trailers as before, no `Signed-off-by`. Commits 3 and 5-8 have the same content as in round 2 apart from context; their hashes changed because their parents did. The messages of commits 2 and 4 describe the new refusals, the self-teardown and GR9.

### Patches (`patches/`, round 2 in `patches-round2/`)

| Patch | sha256 |
|---|---|
| `0000-cover-letter.patch` | `e6f21596aeaa38f4c339279297ccd8729a39d9cc6d7f6410d8991a378733a26c` |
| `0001-xen-public-memory-lending-interface.patch` | `8954f89c79d4acf8d99e58dd9cc34af78f6b20e73a31557b0696ac283dbb7dcd` |
| `0002-xsm-add-a-mem_lending-hook.patch` | `aa628f228803b10db5338ce128c59b08190a8e5975afee39a63628fee687bf91` |
| `0003-x86-p2m-introduce-memory-lending-types.patch` | `51f79a1ca3a96ad7e1010ff16c1362139ad0fe95178174563c9679e59fe87b82` |
| `0004-x86-hvm-memory-lending-servers-and-lending-windows.patch` | `943fd835aea7fc2cb7131d58e80f84273aef16b9eafa267ec943eb65e527c24a` |
| `0005-x86-mm-revoke-frames-lent-into-a-lending-window.patch` | `43dd563eb454a8e12b48b678cf7f436e477ec889a6b8894f0438619b9916f278` |
| `0006-x86-mm-lend-frames-with-XENMAPSPACE_lend.patch` | `77b69864d29f6da14b032e4935a2c033310b78a14f598a5f0344ed1e4eb6aaa3` |
| `0007-x86-hvm-forward-faults-on-lending-windows-to-the-len.patch` | `579e25f8a6c0101b719f4701babf39acedc7706a3e0e12a341e8400ad25b99b3` |
| `0008-xen-trace-trace-memory-lending.patch` | `33f6ab1cbb4cd4a9ebef7f16ac74f526c4e22afaa367d8e8f112af7aaa31860d` |

### Artifacts (`art/`, round 2 in `art-round2/`)

| File | sha256 | Build ID |
|---|---|---|
| `art/debug-y/xen.gz` | `a58f7d70a589f86483c647b857c268b0e054a9e0056ece5aa07899cd4c572b8e` | `4f54da2ec60db41a3465a8e233db845324719421` |
| `art/debug-y/xen-syms` | `476e57ecd055ea01777f62b82308ea469d887da28dc8987ab1db4931681c8aff` | `4f54da2ec60db41a3465a8e233db845324719421` |
| `art/debug-n/xen.gz` | `bfd61f3ef68ec7cf2e47f69c344a8cf44520628a8f7cb73fcab1ac7c3399b2b0` | `921a830d664534cfc4b166a8cbc8c9d6f6faa5b4` |
| `art/debug-n/xen-syms` | `3da73bbb9c973072a57635344d85a5bec05c15e60e26c66e7ee87a7ffbe81a93` | `921a830d664534cfc4b166a8cbc8c9d6f6faa5b4` |

All sums: `art/SHA256SUMS-and-build-ids.txt`. The bed's `fixed` runs used the intermediate build `18f30df4...` of `31a688c036`; `final-r3` used `art/debug-y/xen.gz` above.

### Not done, open risks (round 3)

- Brief item 2 (fix the slowdown) and item 3 (a check that fails on `6f214c921f09`) are not done as written: there is no hypervisor regression. The cost is counted instead (group "COST."), which passes on round 2 as on round 3.
- S07 cannot be judged on this nested bed: the host's KVM, not Xen, decides how long a revoke takes there. The bare-metal S07 run decides the real number.
- The FLASK refusal (any `domain`, `domain2`, `hvm` or `shadow` permission of the borrower over the lender) is build-only: the harness does not link FLASK. It is checked only when lending is set up: a later `XEN_DOMCTL_set_target`, FLASK relabel, boolean change or policy load can create the refused relation (own review GE3, kept). The same mutual-pause hazard exists upstream for ordinary IOREQ Servers, whose destroy and set_state also pause the target under its IOREQ Server lock.
- Lending compiled out still differs from staging in 33 functions (code) outside GR9's paths: the lending creation flag, the `XEN_DMOP_IO_RANGE_LEND` type, `XENMAPSPACE_lend`, the lending skip in `ioreq_server_select`/`ioreq_broadcast` and others (`evidence/r3/lending-off-vs-staging.txt`). GR9's four paths are scoped; only `get_frame` can be shown identical in the binary.
- GR9 changes round 2's R1 for one case: a lender whose lending server Xen already destroyed, on a borrower which never had a window, now gets `-ENOENT`.
- The self-teardown path relies on the destroy domctl holding the borrower's `hypercall_deadlock_mutex`; debug builds assert it. A future caller that reaches the lender's teardown on a borrower vCPU outside a domctl would need `domain_pause_except_self()` instead.
- RR2 also refuses windows over the default xAPIC page for borrowers which moved their APIC away for good (x2APIC). Qubes windows sit above guest RAM, far from that page.
- `lend_torn_down` is now set in two places: after the window lent into the dying domain goes (under that lock hold, RR3) and at the end of the teardown (domains without a window). Both only when `is_dying == DOMDYING_dying` (GR1).
- The COST group counts the NPT path only; EPT runs the same loop but is not counted.
- The bed runs of round 3 ran at a higher host load (7-20) than the A/B runs (1.3-6); the spread is the same.
- Round 2's open risks still apply, except GR9, which is closed; the re-review's three findings are fixed.

## Round 2 (2026-12-09)

Branch `lending` in `xen/`, final head `6f214c921f09e14b8f42fd46215a6937b4def263`:
the same 8 commits on Xen staging `2886b63d36d2`, with every fix folded into the
commit it belongs to (44 files, +2506/-22 against staging; +315/-79 against round 1).
Round 1 stays on branch `lending-r1` (`b8c34285628a`), with its patches in
`patches-round1/`, its artifacts in `art-round1/` and its evidence in
`evidence-round1/`. Round-2 evidence is under `evidence/r2/` unless a row says
otherwise; `evidence/r2/final-status.txt` and `evidence/r2/tests-status.txt` list
every step with its time and result.

Inputs: the orchestrator's Gemini reviews of `b8c34285628a`,
`review-series-xen-p2m.md` (F1-F5) and `review-series-xen-revoke.md` (its F1-F4,
called R1-R4 here), and the orchestrator's decisions on both.

Interim build (F1-F3 only), sent to the nested lane: `art-r2-interim/xen.gz`
sha256 `bd226c47b65f4048501378b6d2d6e0a0409e63b6f70df92f095b3ef24c692ebf`, build ID
`379b265dfcb6f32851a586e8ff453f311d72d444`, head `643336cb5622`. `art/` supersedes it.

Still true: nothing was booted. Every result is a build, a harness run (the real
hypervisor objects with test doubles around them, see "The harness") or a source
review.

### Findings: fix, check, mutant

Each check fails on the objects of round 1 (`evidence/r2/harness-r1-y.log`, value in
brackets) and passes on the final objects (`evidence/r2/harness-final-y.log` and
`harness-final-full.log`). Each mutant removes one fix from the final tree
(`evidence/r2/mut-<name>.diff`) and is killed by the check named after the arrow
(`evidence/r2/mut-<name>-harness.log`; all of them in `evidence/r2/mutants-summary.txt`).
"Guest" marks checks that only run in the KVM guest.

| Finding | Fix (commit) | Check failing on round 1 | Mutant → killed by |
|---|---|---|---|
| F1 NPT reports `p2m_mmio_dm` for an absent window leaf | `p2m_pt_get_entry()` reports `p2m_lent_absent` for a non-present L1 leaf (3) | "NPT absent type 18: get_entry type" (4) and "...: lookup type" (4). Round 1 also fails every NPT lend: "NPT: lend RAM frame 0" (-17, `-EEXIST`) | f1-absent-type → "NPT absent type 18: get_entry type" |
| F2 NPT hides the frame of a present lent leaf | `p2m_pt_get_entry()` returns it; external lookups stay masked by `p2m_get_gfn_type_access()` (3) | "NPT RAM type 17: get_entry frame" (-1) | f2-raw-mfn → "NPT RAM type 16: get_entry frame"; also "revoke: page references put" (0 of 2) and the other NPT balance checks (guest) |
| F3 lent MMIO without `page_info` is never installed | WC and UC lent types in `P2M_INVALID_MFN_TYPES`; `ASSERT` in `p2m_type_to_flags()` (3) | "EPT MMIO type 19: leaf present" (0), NPT alike; "NPT encoder asserts on lent type 17 without a frame" | f3-invalid-mfn-types → "EPT MMIO type 19: get_entry type" (and NPT); f3-assert → "NPT encoder asserts on lent type 17 without a frame" |
| F4 unlocked window check before the source is removed | the window is checked with the p2m lock held in `xenmem_add_to_physmap_one()` and `p2m_add_foreign()`, before anything is removed; the unlocked early checks are gone, so no reader without the lock is left (4) | "the page stays mapped where it was (p2m_ram_rw)" (4: round 1 unmapped the borrower's page; guest) | f4-recheck → "the page stays mapped where it was"; gr8-lockless (below) |
| F5 acquire and enable on a dying domain | `-ESRCH` before any lookup in `ioreq_server_get_frame()` and `ioreq_server_set_state()` (4) | "dying: enable the server" (-16), "dying: acquire the page" (0) | f5-set-state → "dying: enable the server"; f5-get-frame → "dying: acquire the page" |
| R1 `-ESRCH` before Xen's teardown | flag `d->arch.hvm.lend_torn_down`, set at the end of `mem_lending_domain_teardown()` under the borrower's IOREQ Server lock; unmap and destroy (4) and `lend_revoke` (5) return `-ESRCH` only once it is set | "dying, before teardown: XEN_DMOP_lend_revoke" (-3, want -2: no server), the same for unmap and destroy; guest, NPT and EPT: "dying, before teardown: revoke the window", the frames absent, the flush, and every reference put | r1-revoke, r1-unmap, r1-destroy → the matching "dying, before teardown: ..." check; r1-flag → "after teardown: revoke", "...: unmap", "...: destroy" |
| R2 destroy restarts forever | the quiesce waits only for vCPUs which can run (`vcpu_runnable()`) (7) | "destroy completes" (-85, `-ERESTART`; two vCPUs with faults in flight, FAIL to the first crashed the borrower), "destroy, borrower paused, completes" | r2-runnable → both |
| R3 unmap strands requests; late RETRY | unmap fails the requests in flight; RETRY needs the open window; a retried access which faults after its window went crashes the borrower (7) | "unmap: the request in flight is answered" (1: still waiting), "RETRY after unmap: the borrower crashed" (0), "the retried access faults: lending code" (-2: MMIO emulation) | r3-unmap-quiesce → "unmap: the request in flight is answered"; r3-retry-window → "RETRY after unmap: the borrower crashed"; r3-retry-record → "the retried access faults: lending code" |
| R4 a failed acquisition bricks the server | the page is claimed in `ioreq_server_get_frame()` and acquired or released from `common/memory.c` once the copy-out or mapping is done; one frame for a lending server (4) | "size query: frames of a lending server" (2), "acquire again" (-16) | r4-claim → "acquire again"; r4-frames → "size query: frames of a lending server"; r4-abort → "acquire, copy-out fails" |

### Checks for the seven build-only fixes of round 1

All seven are reached by the harness now. They do not fail on round 1, which has
them; each has a mutant instead.

| Round-1 fix | Check | Mutant → killed by | Objects |
|---|---|---|---|
| Gemini F1: set_entry hooks gated | "NPT set_entry on a window frame, not lending" (-16), EPT alike | gf1-gate-npt, gf1-gate-ept → those checks | debug=y |
| Gemini F1: a fork cannot borrow | "a fork as borrower: map a window" (-16) | gf1-fork → it | full (`CONFIG_MEM_SHARING`); skipped with debug=y |
| Gemini F2: altp2m | "altp2m borrower: map a window" (-95) | gf2-altp2m → it | debug=y |
| Gemini F3: dying recheck under `lend_lock` | "borrower dies during registration: map a window" (-3), "...: no window" | gf3-dying → both | debug=y |
| G1: `xsm_iomem_mapping(..., true)` | "XSM asked to allow a mapping" (1, read-only MMIO lend) | g1-xsm → it | full (`CONFIG_XSM`); skipped with debug=y |
| G2: translated lender's MMIO access | "lend MMIO the lender maps read-only" (-1) | g2-access → it | debug=y |
| G5: `vio->suspended` cleared before the send | "stale suspended: the vCPU waits for it", "...: lending completion" | g5-suspended → both | debug=y |
| G8: the p2m audit skips lent entries | "p2m audit: no mismatch" | g8-audit → it (the audit hits `BUG()`, reported as "crashed FAIL") | debug=y (`P2M_AUDIT`) |

### The harness in round 2 (`work/tests/harness/`, `bash build.sh <build-dir> - <label>`)

- It links the real `p2m-pt.o`, `p2m-ept.o`, `p2m.o`, `hap/hap.o`, `mem_lending.o`,
  `common/ioreq.o` and `common/memory.o` of the tree under test. `env.c` is built
  with that tree's flags and headers.
- Round trips go through the real `p2m_set_entry()`, the NPT or EPT `get_entry` hook
  and `p2m_get_gfn_type_access()`, and read the leaf back from the page tables.
- Lending flows go through the real entry points: `ioreq_server_dm_op()` (window map
  and unmap, `XEN_DMOP_lend_revoke`, destroy, set state), `mem_lending_map()`,
  `mem_lending_npf()` and `vcpu_ioreq_handle_completion()` (fault and reply),
  `mem_lending_domain_teardown()`, `do_memory_op(XENMEM_acquire_resource)` and
  `xenmem_add_to_physmap_one()`.
- It runs twice: as a Linux process (one child per group), and with each group in
  its own small KVM guest (`vm/kvmrun.c`, `vm/crt0.S`, `vm/vmlib.c`). The guest is
  needed because the real `lend_put_frame()` compares `page_get_owner()`, which is
  always a directmap address, and the physmap code reads the machine-to-phys table;
  a Linux process can map neither. 10 groups need the guest and are reported as
  skipped in the process run.
- Test doubles (`env.c`, labelled TEST DOUBLE): a 256-frame machine whose
  `page_info` array is reached through Xen's own PDX offset tables; the paging pool;
  `map_domain_page()`; `__mfn_valid()`; one-CPU locks that keep the mm lock order
  checks working; an allocation arena; reference counting of the lent RAM frames,
  which at every release also checks that the frame is no longer mapped and that a
  TLB flush happened since the operation began (A1); TLB flush counting
  (`guest_flush_tlb_mask()`, `on_selected_cpus()`); `__domain_crash()` as a model of
  `domain_shutdown()` (every vCPU paused); `vcpu_wake()`, `domain_pause()`;
  rangesets (empty, except the emulator's I/O memory rights); guest copies with an
  injected failure; three XSM hooks for the full objects; and no-op stand-ins for
  the remaining calls. Any other call traps and fails its group.
- Final head: debug=y objects, 433 checks in the process and 539 in the guest; full
  objects, 437 and 546. All pass. Harness sources sha256 `c2aa3678008efe6b` (printed
  in every log).

### Own Gemini review of round 2

Task `st_01a25a6a`, category `gemini-carbon` (direct Google Gemini 4 Carbon, 28 min),
on the round-2 diff and tree at `ca8559a11143`: nine findings. Each was checked
against the code. Eight are fixed below, each with a check that fails on the
objects of the previous round-2 head `c882c3191ac9` (`evidence/r2/harness-c882-y.log`,
`harness-c882-full.log`) and a mutant killed by that check; one is kept as an open
risk.

| # | Finding | Disposition and fix (commit) | Check (value on `c882c3191ac9`) | Mutant |
|---|---|---|---|---|
| GR1 | R1's flag takes the IOREQ Server lock in a teardown after a failed `domain_create()`, where that lock is still zeroed (on CPU 0 it reads as held) | real, introduced by round 2: the flag is set only in `domain_kill()`'s teardown (`DOMDYING_dying`) (4) | "failed creation: IOREQ Server lock taken by teardown" (1) | gr1-flag-dying |
| GR2 | the retry record ends with any fault, so a fault of an interrupt handler run first lets the retried access reach MMIO emulation | real: only a fault inside the recorded window ends it (7) | "the retried access after another fault: lending code" (-2) | gr2-retry-clear |
| GR3 | a window registered before vCPU 0 exists: revocation gets no flush request, `ASSERT_UNREACHABLE()` or leaked references | real (round 1): registering a window needs vCPU 0 (4) | "no vCPU 0: map a window" (0) | gr3-vcpu0 |
| GR4 | destroy still waits for a vCPU deferring a (non-crash) shutdown | real, against the R2 decision: a shutting-down borrower is not waited for (7) | "destroy, borrower shutting down, completes" (-85) | gr4-shutdown |
| GR5 | destroy and re-create during an acquisition: the end of the acquisition lands on the new server | real: destroy refuses while an acquisition is under way (4) | "destroy during the acquisition" (0) | gr5-acquiring |
| GR6 | dying checks outside the lock: a lending server created as the borrower starts dying is never destroyed (leak) | real for create: rechecked under the lock (4). The other sites only return `-ENOENT`/`-EBUSY` instead of `-ESRCH` in that race, or lend into a window that teardown revokes anyway: kept, open risk | "create while the borrower starts dying" (0) and "no server created on the dying borrower" (1) | gr6-create |
| GR7 | a borrower lending into itself (FLASK policies only) takes its own IOREQ Server lock and can deadlock with `domain_pause()` | real: refused before the lock (6). Runs with XSM objects in the guest | "refused before the IOREQ Server lock" (1) | gr7-self (full objects) |
| GR8 | the unlocked window check can pair one window's `nr` with the next window's `first_gfn` and refuse an ordinary frame | real: the unlocked checks are removed (4) | "move a page where a window was seen without the lock" (-16; guest) | gr8-lockless |
| GR9 | ordinary device models see `-ESRCH` on dying domains; a size query depends on the server and reports 1 frame at index 1 | kept: open risk (the decisions ask for `-ESRCH` and one frame) | - | - |

### Decisions and how they were applied

- R1: the flag is set only by the teardown that `domain_kill()` runs
  (`DOMDYING_dying`), never after a failed `domain_create()`, whose IOREQ Server
  lock may not be initialised (GR1). Only the operations which take something away
  wait for the flag: unmap of the
  window, `XEN_DMOP_lend_revoke` and destroy. The operations which would set
  something up (create, map of the window, `XENMAPSPACE_lend`, acquire, set state)
  keep `-ESRCH` as soon as the domain is dying: they create nothing to revoke.
  Destroy returns `-ESRCH` after the flag only for a lending server or for a server
  which is already gone; an existing non-lending server is destroyed as upstream does.
- R2: `ioreq_server_lend_quiesce()` still fails and wakes every request in flight,
  but counts a vCPU as pending only while `vcpu_runnable()` and the borrower is not
  shutting down (a vCPU deferring its shutdown stays runnable; GR4). A paused vCPU references
  neither the page nor its record; should it run after the server is freed, it finds
  no server and fails its own request (`IOREQ_FAULT_INVALID`, crash).
- R3: unmap fails and wakes the requests in flight but does not wait, because it frees
  neither the page nor the vCPU records (destroy, which follows, still waits).
  `mem_lending_fault_done()` accepts RETRY only while the window is open and holds
  the address; it then records the window's range in the vCPU (`lend_retry`). The
  vCPU's nested page faults go to `mem_lending_npf()` (through
  `mem_lending_npf_needed()`); the first one inside the recorded window crashes the
  borrower if that window is gone, and ends the record. Faults elsewhere, such as
  those of an interrupt handler which the guest runs first, leave it (GR2).
- R4: as decided, a size query reports one frame for a lending server. That frame is
  `XENMEM_resource_ioreq_server_frame_ioreq(0)`, index 1: a caller mapping
  [0, size) gets `-ENOENT` for index 0 (no buffered ring), as before. The lender's
  kernel asks for index 1. Destroying the server fails with `-EBUSY` while an
  acquisition is under way, so that its end cannot land on a new server with the
  same id (GR5).
- F1 at superpage levels: no lent entry above 4K can exist. Every write of a lent type
  is `PAGE_ORDER_4K` (`mem_lending.c:199`, `:291`, `:601`), `p2m_lend_write_refused()`
  refuses every other writer inside a window (`p2m-pt.c:621`, `p2m-ept.c:851`), and the
  NPT encoder asserts level 0 for present lent types (`p2m-pt.c:79`). The superpage
  branches of `p2m_pt_get_entry()` are unchanged; `ept_get_entry()` likewise reports
  no type for a non-present superpage entry.
- F1, the A10 consumers on NPT: `map_domain_gfn()` (`guest_walk.c:576`),
  `hap_p2m_ga_to_gfn()` (`hap/guest_walk.c:68`) and `hvmemul_lent_range()`
  (`emulate.c:224`) take the type from `p2m_get_gfn_type_access()`, which now reports
  `p2m_lent_absent` on NPT ("NPT absent type 18: lookup type"; round 1: 4).
- F2: revoke and teardown put every reference on NPT; the guest checks map, revoke and
  unmap, borrower death and lender death on NPT, and the first two on EPT.
- F4: both callers that used to check the window without the p2m lock
  (`xenmem_add_to_physmap_one()`, `p2m_add_foreign()`) now check it only after
  `get_gfn_unshare()` has taken the lock, before anything is removed. With no reader
  left outside the lock, `first_gfn` and `nr` are written under the lock as in
  round 1 (the decision's "or do both under the lock"); an interim version that
  ordered the writes for unlocked readers could still pair the `nr` of one window
  with the `first_gfn` of the next (own Gemini review, GR8). `p2m_add_foreign()`'s
  check is not reached by the harness (it needs a foreign domain lookup and XSM
  target rights: `rcu_lock_domain_by_any_id()`, `xsm_map_gmfn_foreign()`): build and
  review only.
- Public header: comment-only change in `xen/include/public/hvm/dm_op.h` (commit 1)
  to describe R1, R4 and F5. No number, structure or layout changed (layout test PASS).
  `docs/designs/memory-lending.md` (commit 1) is updated the same way.

### Verification on the final head

| Check | Result | Evidence |
|---|---|---|
| Builds debug=y, debug=n, full (`work/final.sh`) | exit 0, 0 warnings; header checks ran | `evidence/build/lend-debug-{y,n,full}.log` |
| Lending compiled out; HVM compiled out | exit 0, 0 warnings, no `mem_lending.o` | `evidence/build/lend-mem_lending-off.log`, `lend-hvm-off.log` |
| No new warning against staging | `RESULT: no new warning` | `evidence/build/warnings-diff.txt` |
| Every commit builds (debug=y and n) | 16 of 16 exit 0, 0 warnings | `evidence/build/per-commit.log` |
| arm64, defconfig and +IOREQ/XSM, base and lending | 4 of 4 exit 0, 0 warnings | `evidence/build/arm64-*.log` |
| tools/include, FLASK policy, xenalyze | 4 steps exit 0 | `evidence/tools/tools-lending.log` |
| Struct layouts -m64 and -m32 | `RESULT: PASS` | `evidence/layout/layout.log` (overwritten at 12:37:06 UTC by another lane's rerun, the original is lost: `evidence/layout/CORRECTION.txt`; round 3: `evidence/layout-r3/`) |
| Trace decode | `RESULT: PASS` | `evidence/trace/trace-decode.log` |
| Harness, final debug=y and full objects | PASS in both runs | `evidence/r2/harness-final-{y,full}.log` |
| Harness, round-1 objects (control) | FAIL: 18 groups (process), 25 (guest), by name | `evidence/r2/harness-r1-y.log` |
| Harness, objects of the previous round-2 head `c882c3191ac9` (control for the own review's fixes) | FAIL: 6 and 7 groups (debug=y), 6 and 8 (full), by name | `evidence/r2/harness-c882-{y,full}.log` |
| Mutants | 35 of 35 killed by their named check (32 on debug=y objects, 3 on full objects), one harness version (`c2aa3678008efe6b`) | `evidence/r2/mutants-summary.txt` |
| Series applies to staging | `git am` exit 0, identical trees | `evidence/series-apply.log` |

### Commits

| # | Commit | Subject |
|---|---|---|
| 1 | `4ce800acf13f120bcd1b2a0c161a843b281b83df` | xen/public: memory lending interface |
| 2 | `4315aa596637f271d27f8aadf3cbdddbe5411775` | xsm: add a mem_lending hook |
| 3 | `da5fdcf011307e5ae8b664da16a9b217b1925b78` | x86/p2m: introduce memory lending types |
| 4 | `94f17d867c1ec37aacdf42a27fcfeb5bba59afbe` | x86/hvm: memory lending servers and lending windows |
| 5 | `effbf9261d9d851919fbc7f09e6dbe13b5bbe809` | x86/mm: revoke frames lent into a lending window |
| 6 | `fa3d447efb1c9c6dba0264c63636a67fdc801702` | x86/mm: lend frames with XENMAPSPACE_lend |
| 7 | `f64c3eff4a6834ad1661f2046462cac7ffdd2ae1` | x86/hvm: forward faults on lending windows to the lender |
| 8 | `6f214c921f09e14b8f42fd46215a6937b4def263` | xen/trace: trace memory lending |

Same author, `Assisted-by` and `Co-authored-by` trailers as round 1, no `Signed-off-by`.

### Patches (`patches/`, round 1 in `patches-round1/`)

| Patch | sha256 |
|---|---|
| `0000-cover-letter.patch` | `edb1cd4485990373c1ecf1c7fbdc384af4f19f97ebc9c2605f5aa0abbe4a2be4` |
| `0001-xen-public-memory-lending-interface.patch` | `d53ece577de30ac20c91bceb14299deef09e8e2afbdb60cd7677e856bb3e7bfd` |
| `0002-xsm-add-a-mem_lending-hook.patch` | `5a595bec8b0c4bc7341d4d857bb2146e50ff6b900953f35d51853ef301a7d701` |
| `0003-x86-p2m-introduce-memory-lending-types.patch` | `3af3086f15f65d044d4c0ced77465822291db569ae329e495dd5d2b4749df26c` |
| `0004-x86-hvm-memory-lending-servers-and-lending-windows.patch` | `48158f6b4ab2997f8b634dd22d5832f721f8fab9584442ed21084321fcd93528` |
| `0005-x86-mm-revoke-frames-lent-into-a-lending-window.patch` | `61fdac9590f04fcc29790a02dbd2f765f6bb7fbe37259e893666d04db52d504d` |
| `0006-x86-mm-lend-frames-with-XENMAPSPACE_lend.patch` | `acea9894ad581d116dd0591b9eec4422a214c55418058421fd43f6acbcec4de3` |
| `0007-x86-hvm-forward-faults-on-lending-windows-to-the-len.patch` | `3e9705a51b57e0257d4f73c85c8d6976cf96e753888a4130eb7a9f3c33023b43` |
| `0008-xen-trace-trace-memory-lending.patch` | `5a55b10a86fcae515bdbfaace660a11b44c4995d1c8f7cbd14aaa2fd0a7919b0` |

### Artifacts (`art/`, round 1 in `art-round1/`)

| File | sha256 | Build ID |
|---|---|---|
| `art/debug-y/xen.gz` | `bc0b33ac32ee8b7a049bb488a2a64cdf32b0bbaad290c5f46df39f796e93c6f4` | `7c52da69e1554567ade09ed58376e668ce0c4d55` |
| `art/debug-y/xen-syms` | `11c566ad9c1ed1da98f3b813e2a5b5c90e4f14048c4620da91c5c959f815e1a8` | `7c52da69e1554567ade09ed58376e668ce0c4d55` |
| `art/debug-n/xen.gz` | `a6c7fe4007100141b880a50096667ab5ea362dd585cea0f15b463f7d05e5f8f7` | `14bd7734cd700bacf96d621c577f716012f164eb` |
| `art/debug-n/xen-syms` | `f1ce0056e9911c2c965c481790eb6666922c03c179d24e5eece91149c44ca11a` | `14bd7734cd700bacf96d621c577f716012f164eb` |

All sums: `art/SHA256SUMS-and-build-ids.txt`.

### Reviews

- Fable: not launched (COMMON.md, REVIEWS). The round-1 Fable review stays incomplete.
- Own Gemini review of the round-2 diff: task `st_01a25a6a`, category `gemini-carbon`
  (direct Google Gemini 4 Carbon): nine findings, see "Own Gemini review of round 2".

### Not covered, open risks (round 2)

- Nothing was booted; runtime behaviour belongs to the nested lane.
- The harness is a model of the hypervisor around the real objects (doubles above).
  The KVM guest is not Xen.
- R3: the retry record ends with the vCPU's next nested page fault inside the
  recorded window. A vCPU whose retried access succeeded, and which later faults in
  that range after the window has gone, is crashed (without the record it would get
  emulated MMIO). Closing this exactly needs the retried instruction to be seen
  retiring (single-step), which this series does not do.
- GR6: while the borrower starts dying, acquire, set state, window registration
  and `XENMAPSPACE_lend` may still pass their unlocked dying check: they then
  return `-ENOENT` or `-EBUSY` instead of `-ESRCH`, or lend into a window that
  Xen's teardown revokes. Nothing is leaked.
- F5 and R1 are visible to ordinary device models (GR9): acquire and set state on a dying
  domain fail with `-ESRCH` for every server, and destroying a server that is already
  gone returns `-ESRCH` instead of `-ENOENT` once the lending teardown has run (every
  dying HVM domain passes through it).
- R4 for 32-bit PV callers: `compat_memory_op()` copies the frames to the guest after the
  native call has marked the page acquired, so a failure of that last copy is not
  covered. 32-bit PV lenders are not a target here (dom0 and stubdomains are 64-bit).
- `p2m_add_foreign()`'s recheck is not exercised (see Decisions).
- Round 1's open risks below still apply, except Gemini G4 (fixed by R2) and G7
  (fixed by R4).

## Round 1 (as handed off; Round 2 supersedes what it changes)

Lane directory: `/srv/qubes-lab/runs/lending.QfgOPc8i/xen` on the AMD build host.
Tree: `xen/` is a `git clone --shared` of `src/xen-staging`, branch `lending`, 8 commits
on Xen staging `2886b63d36d2f51884bd70c3d6af10740657988f` (2026-12-08). Final head
`b8c34285628aee4ffd4890e1be519715318c0952`: 44 files, +2262/-14 lines.

Binding design: PLAN.md section 6, amendments A1-A10, A17, A18 (they replace the
original brief's `XENMEM_lending` = 30 and its 48-byte struct, which were never
committed), and the three orchestrator requirements of 2026-12-09 (below). Nothing was
booted: every result is a build, compile-time, decode, harness or source-review check.
Runtime behaviour belongs to the nested lane.

## Changes since the first export (`c0b440145cc1`)

Three rounds changed the series after the first export. Each change was folded into the
commit it belongs to, and every check below was run again on the final head
(`work/rerun.sh`, 08:49-08:54 UTC, log `work/rerun.out`). The earlier runs' evidence,
patches and artifacts are kept in `superseded/c0b440145cc1/`, `superseded/e96b07f5632b/`
and `superseded/457e5371bb/`.

1. The lane's own GFN-lookup inventory found that the HAP walker read a guest's top-level
   page table directly, so a lent top-level table was reported not present instead of
   crashing the borrower (A10). Fixed in commit 3.
2. The Gemini review's first round (F1-F3), each checked against the code and real:
   - a memory sharing fork could become a borrower, and fork and sharing code writes the
     p2m through `p2m->set_entry()` directly, past the only window gate. Forks are refused
     at OPEN, and the EPT and NPT set_entry hooks now refuse every write into a window
     unless the writer holds the p2m lock with `lend.updating` set;
   - enabling altp2m set `altp2m_active` before checking for a window, so altp2m
     operations could run in between. A borrower must now have altp2m disabled at
     creation (`HVM_PARAM_ALTP2M` is read-only afterwards), so no altp2m operation can run
     on it; the handshake, its post-publish recheck and the `change_gfn` check are gone;
   - OPEN could register a window after `domain_kill()`'s teardown had looked for one,
     and the window would then outlive the borrower. Registration rechecks `is_dying`
     under the lock that the teardown searches with. The device-assignment check was
     removed: assignment needs the IOMMU, which a borrower cannot have.
3. The three orchestrator requirements, and the Gemini review's second round (G1-G8):
   G1, G2, G3, G5, G6 and G8 fixed, G4 and G7 recorded as open risks (see "Adversarial
   reviews").

## Requirements from the privcmd reviews (orchestrator, 2026-12-09)

| # | Requirement | Implementation at the final head | Test | Result |
|---|---|---|---|---|
| 1 | `XENMAPSPACE_lend` accepts write-combining and uncachable for RAM as for MMIO, and applies the type in the lent leaf; write-back stays the default (cache field 0) | four more lent types carry the type (`xen/arch/x86/include/asm/p2m.h:73`); type selection `p2m_lent_type()` (`xen/arch/x86/include/asm/p2m.h:226`); the MAP rule (`xen/arch/x86/mm/mem_lending.c:546`, was "RAM is lent write-back, MMIO write-combining or uncachable"); NPT leaf: Xen PAT entry 0, 4 (`_PAGE_WC`) or 3 (`_PAGE_UC`) (`xen/arch/x86/mm/p2m-pt.c:88`); EPT leaf: EMT WB/WC/UC (`xen/arch/x86/mm/p2m-ept.c:522`); public header comment (`xen/include/public/memory.h:302`) | harness group 1 on the real `p2m-pt.o` and `p2m-ept.o`: 14 flag combinations through `p2m_lent_type()`; for each of the six present types the NPT leaf (present, RW, NX, type field, Xen PAT entry) and the EPT leaf (EMT, ignore-PAT, r/w/x); the absent type | final objects: all pass. RAM WB, WC, UC and MMIO WC, UC are accepted; MMIO WB and cache value 3 are refused. Pre-fix objects: types 19-22 give a non-present NPT entry |
| 2 | Every lending operation on a dying borrower returns `-ESRCH`, checked before the server lookup | create (`xen/common/ioreq.c:684`), map `xen/common/ioreq.c:958`, unmap `xen/common/ioreq.c:1027`, `XEN_DMOP_lend_revoke` (`xen/common/ioreq.c:1183`), destroy (`xen/common/ioreq.c:751`, for any server), `XENMAPSPACE_lend` (`xen/arch/x86/mm/mem_lending.c:530`), window registration (`xen/arch/x86/mm/mem_lending.c:671`) | harness group 2 on the real `ioreq.o` and `mem_lending.o`, called through `ioreq_server_dm_op()` and `mem_lending_map()`: a dying borrower whose servers are all destroyed, and the same calls on a live borrower as controls | final objects: all seven return `-ESRCH`; the controls return `-ENOMEM`, `-ENOENT` (4) and `-EINVAL`. Pre-fix objects: create `-ENOMEM`, map, unmap, revoke and destroy `-ENOENT`, and `XENMAPSPACE_lend` went on into the frame lookup (trapped) |
| 3 | The setup order in the public header: create the server, acquire frame 0, bind every vp_eport, map_io_range(LEND), then enable | `xen/include/public/hvm/dm_op.h` (`xen/include/public/hvm/dm_op.h:56`) and the design document's life cycle. Acquiring frame 0 also needs every vCPU to exist (`xen/common/ioreq.c:892`, Gemini G6); enabling needs the acquisition and every port bound (`xen/common/ioreq.c:1153`) | harness group 3: enable before acquisition; acquisition with a vCPU missing; control with every vCPU | final: `-EBUSY`, `-EBUSY`, and `-ENOMEM` for the control (past the check; the harness allocator fails). Pre-fix: the acquisition with a vCPU missing got as far as allocation (`-ENOMEM`) |

Ignore-PAT (requirement 1). Write-back sets it: that is what Xen does for the ordinary
RAM of a domain without an IOMMU (`xen/arch/x86/mm/p2m-ept.c:545`), so the borrower gets
exactly write-back. Uncachable sets it too: with it clear, an EMT of UC combined with a
guest PAT of WC gives WC on Intel, and an uncachable lend (typically device registers)
must stay uncachable. Write-combining clears it, so the borrower's PAT can make the frame
uncachable but nothing it chooses makes it cacheable. NPT has no ignore-PAT: the
processor combines the guest's PAT with the host type. The leaf uses Xen's strict UC entry
(PCD and PWT), not UC- (PCD alone), which Xen uses for MMIO that a guest may make
write-combining. How AMD combines a host UC with a guest WC was not checked, so the public
header states the "uncachable stays uncachable" property for Intel only.

The harness (`work/tests/harness/`) is a test double around real objects. `env.c` is
compiled with the hypervisor's own compiler command (taken from
`build/lend-y/arch/x86/mm/.mem_lending.o.cmd`) and provides a fake borrower and emulator
domain, a fake current vCPU (a `struct cpu_info` at the top of a 32 KiB-aligned stack,
where Xen looks for it), no-op locks and failing allocators. The code under test is the
debug=y objects of the final build: `p2m-pt.o` and `p2m-ept.o`, whose static leaf
encoders `objcopy` makes global, plus `mem_lending.o` and `ioreq.o`. Every other
hypervisor function they reference is a generated trap (92), and their data is zero-filled
storage (19), so a call off the tested path ends the case as "unexpected call into the
hypervisor". `main.c` is C11 with `-Wall -Wextra -Werror -fsanitize=undefined` and runs
each group in its own process. AddressSanitizer is not used, because the cases run on a
switched stack, which it does not follow. The same harness linked against the objects of
`457e5371bb` (before these changes) is the control. Logs:
`evidence/tests/lend-harness-post.log` (80 checks, `RESULT: PASS`) and
`evidence/tests/lend-harness-pre.log` (16 failing checks and one trapped call,
`RESULT: FAIL`, as expected).

## Commits

| # | Commit | Subject |
|---|---|---|
| 1 | `c7a3cdef5aee38abffbe687536eff8366fe088da` | xen/public: memory lending interface |
| 2 | `acdf72b031a2a057385bed976034d96a802e305b` | xsm: add a mem_lending hook |
| 3 | `8bcd88acd147b74e564ce30aaa3b5820731741bb` | x86/p2m: introduce memory lending types |
| 4 | `cfdac1d94a3ad0fceceb0bdb775b7de2cea67b88` | x86/hvm: memory lending servers and lending windows |
| 5 | `ee77d9180592f5e8b7c9b49531d84b4d895a771f` | x86/mm: revoke frames lent into a lending window |
| 6 | `a1b6ca1ce68ae2c305381830d56ac6fde30c2cf5` | x86/mm: lend frames with XENMAPSPACE_lend |
| 7 | `0fdc99f0c22b933b22ae8c14121ae9afaf99d718` | x86/hvm: forward faults on lending windows to the lender |
| 8 | `b8c34285628aee4ffd4890e1be519715318c0952` | xen/trace: trace memory lending |

Author `sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com>` on all 8; each carries
`Assisted-by: OmO:claude-opus-5-5` (Xen's AGENTS.md convention) and the
`Co-authored-by: sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com>` trailer; no
`Signed-off-by` (`git log --format=%B`: 8, 8 and 0). REVOKE (5) comes before MAP (6) so
the ordered retirement path exists before anything can be lent; A8 (fail in-flight
requests on destroy) comes with the fault path (7) because nothing can be in flight
before it.

## Exported patches (`patches/`)

| File | sha256 |
|---|---|
| `0000-cover-letter.patch` | `d7a1961be0122d0fefeb2d29be33c3ba29cefa3485ac452753e6625107d780b2` |
| `0001-xen-public-memory-lending-interface.patch` | `c1c5b60ff1edfd2dec1985e08207161c9ac743756aba3cbaf5a4614aa453733e` |
| `0002-xsm-add-a-mem_lending-hook.patch` | `0c8629c24c1bc1d359ed62cc8944394d763cecbcbe794e8763fa8506cab42252` |
| `0003-x86-p2m-introduce-memory-lending-types.patch` | `3bc92ff84d3e176aa1b4f392f8f6d40038c47cf1c35a163a7d0cef0753c194ba` |
| `0004-x86-hvm-memory-lending-servers-and-lending-windows.patch` | `c2bdf93e0be1dc9e2889ec6fcdc4213fcf5ea0e3f4f5c73b9f37d5d770de9b1e` |
| `0005-x86-mm-revoke-frames-lent-into-a-lending-window.patch` | `03fdcf0683ac67323b8b50bf7a7feef56210734b607bf7d669880782b64e811d` |
| `0006-x86-mm-lend-frames-with-XENMAPSPACE_lend.patch` | `06a99ff7b757ec932669da040605e1a54612a59bcf7fd080e5e1f1aeffff2ce0` |
| `0007-x86-hvm-forward-faults-on-lending-windows-to-the-len.patch` | `391042c8a655003d605697a3d589ec826bc1ffba476be61ba0397ae7c13c3585` |
| `0008-xen-trace-trace-memory-lending.patch` | `405c1b798d001938bb24c41d5d973e21b133eef41a3f4ab00fef47873ae98717` |

Made by `work/export.py`: `git format-patch --cover-letter --cover-from-description=subject
-o patches 2886b63d36d2..lending` (the cover text is the branch description), then
`sha256sum` into `patches/series-sha256.txt`. `work/apply-check.sh` checks the sums and
runs `git am patches/000[1-8]-*.patch` on a fresh clone at `2886b63d36d2`: exit 0, tree
`b3c275cb0d0ef65d71146530149879edb67ddf17`, identical to branch `lending`
(`evidence/series-apply.log`).

## Build artifacts (`art/`)

| File | sha256 | Build ID |
|---|---|---|
| `art/debug-y/xen.gz` | `61e2622adc5dbff7a33f0963449884af09448d683201f9bfccd418e24af0f4d5` | `55dfd0443d71abce16fffff29cef1a18d2dd3815` |
| `art/debug-y/xen-syms` | `bce63729e010e90768076bc809b03a56e91b18ad42ae97054db8109aa8f40790` | `55dfd0443d71abce16fffff29cef1a18d2dd3815` |
| `art/debug-n/xen.gz` | `bbc05c50aeea0dfdd4b53b199204a5a933357bafe3d5aac0dc02e270b8d09b20` | `73c3b774415be5afad2fdf3a609e08e3ff4efba7` |
| `art/debug-n/xen-syms` | `c55512e49d3cbfa9ebf6a9f7392ab8b352c5c59f3539f0309d09f388dc642531` | `73c3b774415be5afad2fdf3a609e08e3ff4efba7` |

Both are built from the final head by `work/build-xen.sh` (seed `.config` with only
`CONFIG_DEBUG=y` or `# CONFIG_DEBUG is not set`, `make -C xen O=... olddefconfig`,
`make -C xen O=... -j12`) and copied by `work/collect-art.sh`. Both have
`CONFIG_MEM_LENDING=y`, `CONFIG_HVM=y`, `CONFIG_IOREQ_SERVER=y`, `CONFIG_TRACEBUFFER=y`.
The decompressed `xen.gz` is identical to `art/debug-*/xen` (same build ID);
`art/debug-*/config` is the `.config`. All sums: `art/SHA256SUMS-and-build-ids.txt`.

## Verification (on the AMD build host at the final head unless marked; paths relative to the lane directory)

| Check | Command | Result | Evidence |
|---|---|---|---|
| Unpatched staging builds (first run; base tree unchanged) | `work/build-xen.sh base build/base-$d $d ...` for `y`, `n`, `full` | exit 0, 0 warnings | `evidence/build/base-debug-{y,n,full}.log` |
| Patched builds | `work/final.sh` (`build-xen.sh xen build/lend-$d $d ...` for `y`, `n`, `full`; `full` adds EXPERT, XSM_FLASK, MEM_SHARING, MEM_PAGING, ALTP2M) | exit 0, 0 warnings, `mem_lending.o` built, `CONFIG_MEM_LENDING=y` in all three | `evidence/build/lend-debug-{y,n,full}.log` |
| Lending compiled out | `build-xen.sh` modes `off` (`# CONFIG_MEM_LENDING is not set`) and `pv` (`# CONFIG_HVM is not set`) on the lending tree, `pv` on base | exit 0, 0 warnings, no `mem_lending.o` | `evidence/build/lend-mem_lending-off.log`, `lend-hvm-off.log`, `base-hvm-off.log` |
| Public header checks | part of every hypervisor build: `CHK include/headers.chk`, `headers99.chk`, `headers++.chk` | all three ran and passed in lend y, n and full | `evidence/build/lend-debug-{y,n,full}.log` |
| No new warning | `work/warnings-diff.sh` (normalised `warning:` lists, base vs lending) | identical (0 vs 0) for y, n and full: `RESULT: no new warning` | `evidence/build/warnings-diff.txt` |
| Every patch builds on its own | `work/per-commit-build.sh` (8 commits x debug=y/n) | 16/16 exit 0, 0 warnings | `evidence/build/per-commit.log` |
| Compat/xlat | `?	dm_op_lend_revoke` in `xlat.lst`; `CHECK_dm_op_lend_revoke`, `CHECK_dm_op_create_ioreq_server`; layout `BUILD_BUG_ON`s in `dm.c` and `memory.c` | compiled in every build above | build logs |
| arm64 (common code) | `work/arm64-build.sh` (container `localhost/lending-xen-arm`, defconfig and +EXPERT/IOREQ_SERVER/XSM_FLASK), base and lending | 4/4 exit 0, 0 warnings | `evidence/build/arm64-{base,lend}-{def,ioreq}.log` |
| tools/include, FLASK policy, xenalyze | `work/tools-checks.sh tools-lend lending` (container `localhost/lending-xen-tools`, `--network=none --cpus 6 --memory 12g`) | 4 steps exit 0; policy 11024 bytes (base 11012) | `evidence/tools/tools-lending.log`; base: `tools-base.log` (first run) |
| Struct layouts, -m64 and -m32 | `work/layout-test.sh` (`_Static_assert` on every size, offset and number) | `RESULT: PASS`, including the negative control and the 12 unchanged existing layouts | `evidence/layout/layout.log` (since overwritten: `evidence/layout/CORRECTION.txt`; round 3: `evidence/layout-r3/`) |
| Trace events decode | `work/trace-test.sh`: a synthetic trace (test double, written by `gen-lend-trace.py` in xentrace's on-disk layout), historical `xentrace_format` with `formats-lending`, xenalyze of both trees | `RESULT: PASS`, with the three controls | `evidence/trace/trace-decode.log` |
| Requirements 1-3 on the real objects | `work/tests/harness/build.sh build/lend-y - post` | 80/80 checks, `RESULT: PASS` | `evidence/tests/lend-harness-post.log` |
| Same harness, pre-fix objects (control) | `work/tests/harness/build.sh build/lend-y work/tests/prefix-y pre --pre` (objects of `457e5371bb`) | `RESULT: FAIL` as expected: 16 checks fail and one call is trapped (see the requirements table) | `evidence/tests/lend-harness-pre.log` |
| Series applies | `work/apply-check.sh` | `sha256sum -c` and `git am` exit 0, identical trees | `evidence/series-apply.log` |
| Every GFN lookup classified (source review, not a test) | `work/inventory/list2.py`, then reading each site | 209 sites; none hands out a lent page | `evidence/gfn-callers.md`, `work/inventory/sites2.tsv` |
| Invariant anchors current | `work/anchors.py` at the final head | 118/118 anchors resolve exactly once; every other line cited here was read at the final head | this file |

`tools/xentrace/formats` and `xentrace_format` were removed upstream by `2a40b106e9`
("tools/xentrace: Remove xentrace_format", 2024-04-26); xenalyze is the in-tree decoder,
so the series teaches xenalyze the events, and the `formats` lines the brief asked for
live out of tree in `evidence/trace/formats-lending`. No pre-existing upstream failure
was seen. Environment note: the arm64 container has no `hostname`, so make prints
`make: hostname: No such file or directory` in base and lending logs alike; those builds
exit 0.

## Adversarial reviews

| Review | Model | Outcome |
|---|---|---|
| Whole series (task `st_01a259a3`) | `anthropic/claude-fable-5-2` (`architect`) | Refused by the provider after 9 min 50 s ("This request was blocked as it seems to violate Anthropic's Terms of Service"); no report. **Incomplete**; not retried or reworded. |
| Whole series (task `st_01a259a2`) | `google/gemini-4-carbon` | Connection reset (`ECONNRESET`) after 21 min 56 s; no report. **Incomplete.** |
| Whole series, items 1-6, with small outputs (task `st_01a259bc`) | `google/gemini-4-carbon` | Completed (41 min, 68 tool calls). Report `evidence/review-gemini.md`; two rounds of findings, each checked against the code here (below). |
| GFN-caller inventory helper (task `st_01a259a1`) | `anthropic/claude-opus-5-5` | Refused by the provider; this lane did the inventory itself. |

The Gemini review completed; the Fable review did not. A refusal is not a review, so the
Fable + Gemini pair that the workspace rules require is incomplete.

| Gemini finding | Checked here | Disposition | Code | Covered by |
|---|---|---|---|---|
| F1: forks can be borrowers; fork and sharing code writes window entries through `->set_entry()` | real | fixed: forks refused, set_entry hooks gated | `xen/arch/x86/mm/mem_lending.c:118`, `xen/arch/x86/mm/p2m-ept.c:851`, `xen/arch/x86/mm/p2m-pt.c:620` | builds only |
| F2: altp2m can be activated next to a window | real | fixed: altp2m must be disabled at creation; handshake removed | `xen/arch/x86/mm/mem_lending.c:114` | builds only |
| F3: a window registered after a dying borrower's teardown outlives it | real | fixed: `is_dying` rechecked under `lend_lock`, `-ESRCH` | `xen/arch/x86/mm/mem_lending.c:671` | builds only |
| G1: the last argument of `xsm_iomem_mapping()` is add/remove, not writable | real | fixed: passes `true` | `xen/arch/x86/mm/mem_lending.c:512` | builds only (the harness uses the dummy XSM) |
| G2: a translated lender's p2m access is ignored for MMIO | real but narrow (`mmio_ro_ranges` was already refused) | fixed: full access required | `xen/arch/x86/mm/mem_lending.c:478` | builds only |
| G3: `XEN_LEND_F_CACHE_UC` is not applied; the guest's PAT can make a UC lend WC | real | fixed by requirement 1 (strict UC) | `xen/arch/x86/mm/p2m-ept.c:522`, `xen/arch/x86/mm/p2m-pt.c:88` | harness group 1 |
| G4: destroy keeps restarting while a crashed or paused borrower has pending faults | real; the behaviour is what A8 prescribes | kept; ends with `-ESRCH` once the borrower is dying; open risk | `xen/common/ioreq.c:1351` | harness group 2 (destroy on a dying borrower) |
| G5: a stale `vio->suspended` makes a sent fault look unsent | real | fixed: cleared before each send | `xen/arch/x86/mm/mem_lending.c:811` | builds only |
| G6: vCPUs created after acquisition or enable have unpublished, unbound ports | real (`XEN_DOMCTL_max_vcpus` creates the vCPUs after createdomain) | fixed: acquisition needs every vCPU | `xen/common/ioreq.c:892` | harness group 3 |
| G7: `lend_acquired` is set before the whole acquisition has succeeded | real (robustness only) | not fixed: it fails closed, and the emulator recovers by destroying and recreating the server | `xen/common/ioreq.c:882` | - |
| G8: the debug p2m audit hits `BUG()` on lent RAM | real (debug builds, privileged trigger) | fixed: the audit skips lent entries | `xen/arch/x86/mm/p2m-pt.c:1151` | builds only |

What Gemini tried to refute and could not, on `457e5371bb`: the GFN masking and the
set_entry gates, RAM page and type reference balance, the A1 flush-before-put order, the
A2 teardown order, `ioreq_needs_completion()` for faults, and the lending server's
isolation from select, broadcast, `get_info` and other range types.

## Not done, and why

- Nothing was booted and no hypercall ran on Xen: OPEN, MAP, REVOKE, teardown, the fault
  round trip, A1 under concurrency and A8 liveness are untested at runtime (nested lane).
- The harness runs the real leaf encoders and lending entry points, but not
  `ept_set_entry()`/`p2m_pt_set_entry()` themselves, the window gates, MAP's frame
  lookup, the fault path or the p2m audit; the fixes for F1-F3, G1, G2, G5 and G8 are
  checked by builds and review only.
- How AMD combines a strict host UC with a guest WC was not checked (see requirement 1).
- A lent MMIO frame is checked at MAP time only: if the hardware domain later loses I/O
  memory permission or the BAR moves, the lent entry stays until revoke or teardown.
- MMIO lending only from the hardware domain (A3).
- No toolstack authorization of a window: the authority is device-model privilege over
  the borrower plus the XSM `mem_lending` check.
- `xentrace_format` support is out of tree (removed upstream; see Verification).
- Gemini G7 is not fixed (see the review table).
- The Fable review is incomplete (refused).

## Open risks

- A8 liveness (Gemini G4): destroy keeps returning `-ERESTART` until every waiting vCPU has
  picked up its failure reply. With a borrower that crashed with `on_crash=preserve`, or
  is paused, that does not happen, and the emulator's vCPU keeps re-entering the
  continuation until the borrower runs again or starts dying (then `-ESRCH`).
- Lender death tears the window down and fails in-flight requests, but the private server
  object stays until the borrower dies, since its emulator is gone.
- `XEN_DMOP_destroy_ioreq_server` now returns `-ESRCH` for any server of a dying domain,
  where an ordinary device model used to get `0` or `-ENOENT`.
- The log-dirty, sharing and paging checks are not atomic with OPEN's. A race can leave
  such a mode enabled next to a window; masked lookups and the set_entry gates keep lent
  frames out of its reach, but that combination is not exercised.
- The lookup mask sits after the first read in `p2m_get_gfn_type_access()` (`p2m.c:315`);
  the two re-reads are safe only because a fork or a sharing domain cannot be a borrower.
- Machine checks: a broken RAM frame is handled for its owner, found through M2P
  (`mcaction.c:86`); for a lent frame that is the lender, and the borrower's lent entry
  stays until revoke or teardown. Not tested.
- Save, restore and migration of a borrower are not designed for: window GFNs are absent
  to every toolstack lookup.
- Draft numbers (DMOP 21, `XENMAPSPACE_lend` 6, `XEN_DMOP_IO_RANGE_LEND` 3,
  `IOREQ_TYPE_FAULT` 9, p2m types 16-22, `TRC_MEM` 32-41) are not allocated upstream.
- `CONFIG_MEM_LENDING` defaults to `y` in this lab; upstream will likely want `n` or
  `EXPERT`. FLASK policies without the new `hvm:lend` permission deny lending.

## Invariant table: PLAN.md section 2 Xen requirements (as amended by section 6) -> code at the final head

| Requirement | Enforced at | Notes |
|---|---|---|
| Typed operation with device-model authority; no `DOMID_SELF` foreign map (D1, A17) | Lending server via DMOP `xen/common/ioreq.c:679`; XSM `xen/include/xsm/hooks.h:157`, `xen/include/xsm/dummy.h:740`, FLASK `xen/xsm/flask/hooks.c:1824` | DMOPs are remote-only (`rcu_lock_remote_domain_by_id`), so borrower = caller is impossible; control/hardware-domain borrower refused `xen/arch/x86/mm/mem_lending.c:108` |
| Private server created through `ioreq.c`'s allocator, marked before it is visible | `xen/common/ioreq.c:701` | set before `set_ioreq_server()` publishes it |
| Private server invisible to generic DMOP, select, broadcast (A10) | select `xen/common/ioreq.c:1304`, broadcast `xen/common/ioreq.c:1573`, get_info `xen/common/ioreq.c:829`, map_mem_type `xen/common/ioreq.c:1110`, non-LEND range types `xen/common/ioreq.c:977` / `xen/common/ioreq.c:1045` | destroy/set_state still require `s->emulator == current->domain` |
| Only the first acquisition of frame 0 succeeds (A10/A17), and only once every vCPU exists (Gemini G6) | `xen/common/ioreq.c:882`, `xen/common/ioreq.c:892`; ports published `xen/common/ioreq.c:927` | `XEN_DOMCTL_max_vcpus` creates exactly `d->max_vcpus` vCPUs, so the port set is final at acquisition; harness group 3 |
| Fault routing live only with every vCPU port bound (setup order step 5) | `xen/common/ioreq.c:1153`, `xen/common/ioreq.c:1157` | harness group 3: enable before acquisition is `-EBUSY` |
| Window admission: at most 1 GiB, below PA width (A17) | `xen/arch/x86/mm/mem_lending.c:632`, `xen/arch/x86/mm/mem_lending.c:637` | `min(domain_max_paddr_bits, maxphysaddr)` |
| Window admission: unpopulated, not RAM (A17, A20) | `xen/arch/x86/mm/mem_lending.c:175` | only `p2m_invalid`/`p2m_mmio_dm` with `INVALID_MFN`; checked frame by frame with the gate already closed |
| Window admission: no overlap with any server's range or Xen-internal MMIO (A10, A20) | `xen/arch/x86/mm/mem_lending.c:651`; reverse direction `xen/common/ioreq.c:983` | internal MMIO = LAPIC (each vCPU's current base), IO-APICs, HPET, VGA |
| One window per borrower and per server | `xen/arch/x86/mm/mem_lending.c:648` | a second registration on the same server only continues a preempted fill |
| Borrower exclusions at OPEN: control/hardware domain, no HAP, nested, altp2m configured, IOMMU, log-dirty, sharing, sharing fork, paging (A5, A6) | `xen/arch/x86/mm/mem_lending.c:108` (`xen/arch/x86/mm/mem_lending.c:114`, `xen/arch/x86/mm/mem_lending.c:118`) | HAP, nesting, altp2m mode and IOMMU are fixed at creation |
| Leaf tables allocated at OPEN; every window frame `p2m_lent_absent` (A4) | `xen/arch/x86/mm/mem_lending.c:183` | 4k writes, 512 per p2m lock hold, preemptible; `-ENOMEM` from the paging pool fails OPEN |
| Lent types 16-22 (read-only/writable x write-back/write-combining/uncachable, and absent), special, in no RAM/hole/MMIO/grant/foreign/changeable/pageable/sharable/RO set (A4) | `xen/arch/x86/include/asm/p2m.h:70`, `xen/arch/x86/include/asm/p2m.h:73`, `xen/arch/x86/include/asm/p2m.h:180`, `xen/arch/x86/include/asm/p2m.h:186` |  |
| Encodings fit EPT `sa_p2mt` (6 bits) and NPT type field (7 bits) (A5) | `xen/arch/x86/mm/p2m-ept.c:1486`, `xen/arch/x86/mm/p2m-pt.c:1197` | build-time, on the largest type (22); harness group 1 reads the NPT type field back |
| Read-only really read-only, always NX, on EPT and NPT | EPT `xen/arch/x86/mm/p2m-ept.c:97`; NPT `xen/arch/x86/mm/p2m-pt.c:78` | harness group 1: r/w/x and RW/NX of all six present types; present entries use `p2m_access_rwx` |
| Memory type of every lent leaf is the requested one (requirement 1) | EPT `xen/arch/x86/mm/p2m-ept.c:522`; NPT `xen/arch/x86/mm/p2m-pt.c:88` | EPT: EMT WB/WC/UC, ignore-PAT set for WB and UC, clear for WC. NPT: Xen PAT entry 0/4 (`_PAGE_WC`)/3 (`_PAGE_UC`). Recalc paths recompute from the type. Harness group 1 |
| Lent entries get IOMMU flags 0 (A5) | `xen/arch/x86/include/asm/p2m.h:1129` | all seven types; IOMMU-enabled borrowers are refused anyway |
| Absent to every GFN-to-page/MFN lookup (section 2) | `xen/arch/x86/mm/p2m.c:315` | `p2m_get_gfn_type_access()` returns `INVALID_MFN` for lent types; all 209 lookup sites are classified below |
| `HVMOP_get_mem_type` reports `HVMMEM_mmio_dm` (A5) | `xen/arch/x86/hvm/hvm.c:5082` | lent types fall to the final `else` |
| Emulation touching a lent page: `X86EMUL_UNHANDLEABLE`, no COPY request (A10) | `xen/arch/x86/hvm/emulate.c:318` | MMIO address and the memory side of string ops |
| A guest page-table walk through a lent page crashes the borrower (A10) | levels read through `map_domain_gfn()` `xen/arch/x86/mm/guest_walk.c:576`; top-level table `xen/arch/x86/mm/hap/guest_walk.c:74`; PAE PDPTRs `xen/arch/x86/hvm/vmx/vmx.c:1659` (upstream crash on a missing page); hardware walks `xen/arch/x86/mm/mem_lending.c:790` |  |
| Only the lending code writes window entries (A4) | whole range `xen/arch/x86/mm/p2m.c:444`; every write through the hooks `xen/arch/x86/mm/p2m-ept.c:851`, `xen/arch/x86/mm/p2m-pt.c:620` (macro `xen/arch/x86/include/asm/p2m.h:265`); up front `xen/arch/x86/mm/p2m.c:671`, `xen/arch/x86/mm/p2m.c:633`, `xen/arch/x86/mm/p2m.c:1104`, `xen/arch/x86/mm/p2m.c:1954`, `xen/arch/x86/mm/p2m.c:2083`; `set_mem_access` `xen/arch/x86/mm/mem_access.c:295` | a write passes only if the writer holds the p2m lock with `lend.updating` set, so direct `->set_entry()` callers (sharing/forks, mem_access) are refused too (Gemini F1) |
| No altp2m on a borrower (A6, Gemini F2) | `xen/arch/x86/mm/mem_lending.c:114`; mode read-only after creation `xen/arch/x86/hvm/hvm.c:4163`; every altp2m operation refused when disabled `xen/arch/x86/hvm/hvm.c:4641` | replaces the earlier enable-time handshake, which had a window where altp2m operations could run |
| Log-dirty, sharing, paging refused while a window exists (A5 list) | `xen/arch/x86/mm/paging.c:222`, `xen/arch/x86/mm/mem_sharing.c:1523`, `xen/common/vm_event.c:667` | not atomic with OPEN's checks; a mode enabled through a race can neither read a lent frame (masked) nor write a window entry (set_entry gates) |
| No device can reach a window (A5) | `xen/arch/x86/mm/mem_lending.c:108` (IOMMU off, fixed at creation) | assignment needs the IOMMU (`iommu_do_domctl()`, `xen/drivers/passthrough/iommu.c:634`) |
| MAP only by the emulator of the window's server, only into an absent leaf, never replacing (A17) | `xen/arch/x86/mm/mem_lending.c:560`, `xen/arch/x86/mm/mem_lending.c:576` | window must be open |
| RAM source: lender's own GFN (translated) or MFN (PV); Xen reference, `PGT_writable_page` for writable PV RAM, before the entry is visible (A18) | `xen/arch/x86/mm/mem_lending.c:444`, `xen/arch/x86/mm/mem_lending.c:460`, `xen/arch/x86/mm/mem_lending.c:489` | grant, foreign, shared, special and lent frames refused; references dropped on every failure path |
| MMIO only from the hardware domain, with current I/O memory permission, not RAM or read-only MMIO, full access in a translated lender's p2m, XSM add-mapping check (A3) | `xen/arch/x86/mm/mem_lending.c:502`, `xen/arch/x86/mm/mem_lending.c:505`, `xen/arch/x86/mm/mem_lending.c:478`, `xen/arch/x86/mm/mem_lending.c:512` | Gemini G2 (lender p2m access) and G1 (`xsm_iomem_mapping()` takes add/remove, not writable) |
| Memory types accepted: RAM write-back/write-combining/uncachable, MMIO write-combining/uncachable, cache value 3 rejected (requirement 1) | `xen/arch/x86/mm/mem_lending.c:546`, selection `xen/arch/x86/include/asm/p2m.h:226` | harness group 1: 14 flag combinations |
| References to drop derived from the frame (A18) | `xen/arch/x86/mm/mem_lending.c:223` | RAM iff a valid page owned by the lender; typed iff writable and lender PV |
| A1: window lock across clear, synchronous flush under the p2m lock, then reference put | `xen/arch/x86/mm/mem_lending.c:248` (`xen/arch/x86/mm/mem_lending.c:256`, clear `xen/arch/x86/mm/mem_lending.c:276`, `xen/arch/x86/mm/mem_lending.c:303`, `xen/arch/x86/mm/mem_lending.c:312`, puts `xen/arch/x86/mm/mem_lending.c:324`) | a revoke of an absent leaf takes the same lock, so it cannot return before another CPU's retirement completed |
| REVOKE idempotent, no allocation, chunks of at most 256, monotonic continuation, epoch returned | `xen/arch/x86/mm/mem_lending.c:716`, `xen/arch/x86/mm/mem_lending.c:730`; DMOP `xen/common/ioreq.c:1688`, copy-back `xen/common/ioreq.c:1692`; op size `xen/arch/x86/hvm/dm.c:353` |  |
| A2: teardown first fences, revokes, restores holes, then frees, before IOREQ server or p2m teardown, on CLOSE and on death of either domain | `xen/arch/x86/mm/mem_lending.c:346` (fence `xen/arch/x86/mm/mem_lending.c:353`, revoke `xen/arch/x86/mm/mem_lending.c:361`, holes `xen/arch/x86/mm/mem_lending.c:383`, grace pause `xen/arch/x86/mm/mem_lending.c:422`); death `xen/arch/x86/domain.c:977` -> `xen/arch/x86/mm/mem_lending.c:889`; destroy `xen/common/ioreq.c:771`; no window registered for a dying borrower `xen/arch/x86/mm/mem_lending.c:671` | the registration recheck runs under the lock the death teardown searches with (Gemini F3) |
| A8: destroy fails in-flight requests and frees nothing before the waiters saw it | `xen/common/ioreq.c:780`, `xen/common/ioreq.c:1351`; lender death `xen/arch/x86/mm/mem_lending.c:928` | continued with -ERESTART (`do_dm_op()` creates the continuation, `xen/common/dm.c:44`); ends with -ESRCH once the borrower is dying |
| Every lending operation on a dying borrower returns -ESRCH before the server lookup (requirement 2, A21) | create `xen/common/ioreq.c:684`, map `xen/common/ioreq.c:958`, unmap `xen/common/ioreq.c:1027`, revoke `xen/common/ioreq.c:1183`, destroy `xen/common/ioreq.c:751`, XENMAPSPACE_lend `xen/arch/x86/mm/mem_lending.c:530`, registration `xen/arch/x86/mm/mem_lending.c:671` | destroy returns -ESRCH for any server: after relinquish nothing can tell it was a lending server. Harness group 2 |
| Setup order in the public header (requirement 3) | `xen/include/public/hvm/dm_op.h:56` | enforced by acquire-once with every vCPU and by enable needing acquisition and bound ports (rows above) |
| Fault wire (A7): `IOREQ_TYPE_FAULT`, GPA, dir, size 0, count 1, data 0; `curr->io.req` set before `ioreq_send`; `vio->suspended` cleared before each send | `xen/arch/x86/mm/mem_lending.c:774`, `xen/arch/x86/mm/mem_lending.c:807`, `xen/arch/x86/mm/mem_lending.c:811`; `ioreq_needs_completion()` true for type 9 `xen/include/xen/ioreq.h:84` | Gemini G5: a stale `suspended` made a sent fault look unsent |
| Intercept in `hvm_hap_nested_page_fault` before mem_access and MMIO handling, no p2m lock held | `xen/arch/x86/hvm/hvm.c:1871` |  |
| Execute and page-table-walk faults denied without a request (A9, A10) | `xen/arch/x86/mm/mem_lending.c:790` | also faults without a linear address and while the window is not open |
| RETRY re-executes in hardware, no emulation, no RIP move; anything else crashes, no injected exception (A9) | `xen/arch/x86/mm/mem_lending.c:851`, `xen/arch/x86/mm/mem_lending.c:861`; dispatch `xen/arch/x86/hvm/ioreq.c:51` |  |
| Debug p2m audit does not trip over lent entries (Gemini G8) | `xen/arch/x86/mm/p2m-pt.c:1151` | their frames are the lender's (M2P) or MMIO |
| Frozen ABI layouts and compat checks (A17) | `xen/arch/x86/hvm/dm.c:666`, `xen/arch/x86/hvm/dm.c:657`, `xen/common/memory.c:1097`; batch-only `xen/common/memory.c:966` | plus the -m64/-m32 test |

Section 2 items superseded by the amendments: the `#PF`/`#GP` injection for a
permanent denial (replaced by A9, borrower crash); `IOREQ_PAGE`/`ARM` (replaced by
`XENMEM_acquire_resource` once plus enable with bound ports, A17); the multiplexed
`XENMEM_lending` struct with copy-out rollback (replaced by the DMOP-based interface;
a lost `create_ioreq_server` reply leaves the server until destroy or domain death,
as for any IOREQ Server).

## Interface for the other lanes (draft numbers, not allocated upstream)

Frozen by A17; layouts checked above. Semantics that other lanes must rely on:

- Setup order (public `hvm/dm_op.h`): create the server, acquire frame 0, bind every
  `vp_eport`, register the window, enable. Once the target domain is dying, creating a
  lending server, mapping or unmapping a `XEN_DMOP_IO_RANGE_LEND` range,
  `XEN_DMOP_lend_revoke`, `XEN_DMOP_destroy_ioreq_server` (for any server) and every
  `XENMAPSPACE_lend` entry fail with `-ESRCH` before a server is looked up: Xen tears the
  servers and the window down itself.
- `XEN_DMOP_create_ioreq_server` (1): `flags` is the former `pad[0]`;
  `XEN_DMOP_IOREQ_SERVER_LENDING` = 1. Requires `handle_bufioreq` =
  `HVM_IOREQSRV_BUFIOREQ_OFF`, else `-EINVAL`; `-EOPNOTSUPP` without
  `CONFIG_MEM_LENDING`; XSM `mem_lending` (DM_PRIV on the target).
- `XENMEM_acquire_resource` of the lending server's ioreq page (frame index
  `XENMEM_resource_ioreq_server_frame_ioreq(0)` = 1): `-EBUSY` until every vCPU of the
  domain exists; only the first successful acquisition works, later ones `-EBUSY`. The
  page carries every vCPU's `vp_eport` from then on. `XEN_DMOP_get_ioreq_server_info`
  returns `-EOPNOTSUPP`.
- `XEN_DMOP_map_io_range_to_ioreq_server` type `XEN_DMOP_IO_RANGE_LEND` (3): `start`/`end`
  are borrower FRAME numbers, inclusive (not byte addresses). At most 262144 frames; below
  `min(domain_max_paddr_bits, guest MAXPHYADDR)`; every frame unpopulated (`-EBUSY`
  otherwise); no overlap with any server's MMIO range or with the LAPIC (each vCPU's
  current base), IO-APIC, HPET or VGA ranges (`-EBUSY`); one window per server and per
  borrower (`-EEXIST`). Borrower checks give `-EPERM` (control or hardware domain),
  `-EOPNOTSUPP` (no HAP, nested virtualization, altp2m configured, IOMMU) or `-EBUSY`
  (log-dirty, sharing, sharing fork, paging). The call can take a while (4k write per
  frame) and is continued by Xen.
- `XEN_DMOP_set_ioreq_server_state` enable on a lending server: `-EBUSY` until the page
  was acquired and every vCPU's port is bound (interdomain) to the emulator.
- `XENMEM_add_to_physmap_batch`, `space` = `XENMAPSPACE_lend` (6), `u.lend_flags`:
  `XEN_LEND_F_WRITABLE` (bit 0), `XEN_LEND_F_CACHE_MASK` (bits 1-2: 0 write-back, 1
  write-combining, 2 uncachable, 3 `-EINVAL`). RAM (a page owned by the caller) may be
  lent with any of the three, MMIO only write-combining or uncachable. The leaf gets the
  type: EPT EMT WB, WC or UC, with ignore-PAT set for write-back and uncachable; NPT Xen
  PAT entry 0, 4 or 3. Per-entry errors in `errs`: `-ESRCH` borrower dying, `-ENOENT` no
  window, `-EPERM` not the window's emulator, MMIO from a non-hardware domain or MMIO the
  translated lender does not map with full access, `-EINVAL` outside the window or bad
  frame or flags, `-EBUSY` window not open, `-EEXIST` frame not absent.
  `XENMEM_add_to_physmap` (non-batch) refuses the space with `-EOPNOTSUPP`.
- `XEN_DMOP_lend_revoke` (21), 24 bytes: chunks of at most 256 frames; `first_gfn`/`nr`
  are copied back as chunks complete and Xen continues preempted calls; `epoch` = epoch of
  the last chunk (0 and `nr` = 0 if the window is gone). Range must lie in the window
  (`-EINVAL`). `-EIO` only if an entry could not be cleared (cannot happen while the
  window exists): the borrower is crashed and the frame keeps its reference, so the
  lender must not reuse it.
- `XEN_DMOP_unmap_io_range_from_ioreq_server` type LEND with the exact window range tears
  the window down (revoke everything, restore holes); `XEN_DMOP_destroy_ioreq_server`
  does the same, then fails in-flight faults with `IOREQ_FAULT_FAIL` and is continued
  until every waiting vCPU has picked its reply up.
- `IOREQ_TYPE_FAULT` (9): `addr` = faulting GPA, `dir` = `IOREQ_READ`/`IOREQ_WRITE`,
  `size` 0, `count` 1, `data_is_ptr` = `df` = 0, `data` = 0 on request. Reply in `data`:
  `IOREQ_FAULT_RETRY` (1) re-executes in hardware; `IOREQ_FAULT_FAIL` (2),
  `IOREQ_FAULT_INVALID` (0) or anything else crashes the borrower. Fetches, page-table
  walks and faults without a linear address are never sent; they crash the borrower, as
  does a software page-table walk through a lent frame. Lending servers never receive
  `IOREQ_TYPE_INVALIDATE` or `TIMEOFFSET` broadcasts (skipped by `ioreq_broadcast()`).
- Trace: `TRC_MEM_LEND_*` = `TRC_MEM` + 32..41 (OPEN, CLOSE, MAP, REVOKE_BEGIN,
  LEAF_CLEAR, FLUSH_DONE, REF_PUT, REVOKE_END, FAULT, FAULT_DONE); payloads in
  `xen/include/public/trace.h`; `lease` is the low word of the window incarnation.
- A18 choice: no per-frame side table. A window is one range held in a small object
  (range, incarnation id, lock, state, fill/revoke cursors, epoch, request counter, a
  256-entry retirement buffer); RAM vs MMIO and the references to drop are derived from
  the frame, and the memory type is part of the p2m type.

## GFN-to-page/MFN callers (`xen/` at the final head)

Every call in `xen/` of `get_page_from_gfn`, `p2m_get_page_from_gfn`, `check_get_page_from_gfn`,
`get_gfn`, `get_gfn_query`, `get_gfn_query_unlocked`, `get_gfn_unshare`, `get_gfn_type`,
`get_gfn_type_access`, `_get_gfn_type_access`, `p2m_get_gfn_type_access`, `map_domain_gfn`,
`gfn_to_mfn`, `get_two_gfns` and of the raw `p2m->get_entry()` hook: 209 sites from
`work/inventory/list2.py` (`git grep`, comments dropped, enclosing function by a backward scan;
raw list `work/inventory/sites2.tsv`). `__get_gfn_type_access` and `get_gfn_untyped` no
longer exist in staging. Wrapper families (`hvm_copy_*`, `copy_from_guest` for HVM,
`hvm_map_guest_frame_*`, `paging_gva_to_gfn`) are covered at their funnel rows. Paths are
relative to `xen/` (`arch/x86/` dropped where it would repeat). This is a source review, not
a test: nothing below was executed.

Classes:
- **MASK**: the masking point. `p2m_get_gfn_type_access()` returns `INVALID_MFN` for every lent
  type right after its first read (mm/p2m.c:315); the two re-reads run only after fork
  population or unsharing, and neither a fork nor a domain with sharing can be a borrower.
- **M**: the lookup goes through the masking point, so the caller gets `INVALID_MFN`, no page or
  `-EINVAL` and never holds the lent frame; the note says what is known about the caller.
- **W**: a page-table read: masked, and the borrower is crashed (mm/guest_walk.c:577 for levels
  read through `map_domain_gfn()`, mm/hap/guest_walk.c:70 for the top-level table,
  hvm/vmx/vmx.c:1659 for PAE PDPTRs).
- **R**: reads the raw entry (and so could see the MFN) but acts only on the types named; the
  lent types belong to none of them (A4). A write into a window is refused anyway: by
  `p2m_set_entry()` (mm/p2m.c:444) and by the set_entry hooks themselves
  (mm/p2m-ept.c:851, mm/p2m-pt.c:620) unless the writer holds the p2m lock with `lend.updating` set, which only the
  lending code does.
- **GATE**: a lending gate refuses the operation for a window GFN (anchor in the note).
- **MODE**: runs only in a mode a borrower cannot have. OPEN refuses it
  (mm/mem_lending.c:108); HAP, nested virtualization, altp2m and the IOMMU are fixed at
  creation; log-dirty (mm/paging.c:222), sharing (mm/mem_sharing.c:1523) and paging
  (common/vm_event.c:667) refuse to start while a window exists. Those last checks are not
  atomic with OPEN's, but a mode enabled through a race can still neither read a lent frame
  (masked) nor write a window entry (set_entry gates).
- **LEND**: the lending code itself.
- **NX**: not built on x86, and lending exists only on x86 (`config MEM_LENDING`,
  arch/x86/hvm/Kconfig:95).
- **D**: a definition, declaration or wrapper macro, not a caller.

| # | Site | Function | Lookup | Class | Why it cannot hand out a lent page |
|---|---|---|---|---|---|
| 1 | `arch/arm/guestcopy.c:42` | `translate_get_page` | `get_page_from_gfn()` | NX | Arm/RISC-V code |
| 2 | `arch/arm/include/asm/p2m.h:355` | `guest_physmap_add_pages` | `gfn_to_mfn()` | D | definition or wrapper body |
| 3 | `arch/arm/include/asm/p2m.h:362` | `p2m_get_page_from_gfn` | `p2m_get_page_from_gfn()` | D | definition or wrapper body |
| 4 | `arch/arm/include/asm/p2m.h:365` | `get_page_from_gfn` | `get_page_from_gfn()` | D | definition or wrapper body |
| 5 | `arch/arm/include/asm/p2m.h:377` | `get_page_from_gfn` | `p2m_get_page_from_gfn()` | D | definition or wrapper body |
| 6 | `arch/arm/mm.c:218` | `xenmem_add_to_physmap_one` | `get_page_from_gfn()` | NX | Arm/RISC-V code |
| 7 | `arch/arm/p2m.c:53` | `p2m_get_page_from_gfn` | `p2m_get_page_from_gfn()` | D | definition or wrapper body |
| 8 | `arch/arm/p2m.c:485` | `gfn_to_mfn` | `gfn_to_mfn()` | D | definition or wrapper body |
| 9 | `arch/arm/tee/ffa_rxtx.c:106` | `ffa_handle_rxtx_map` | `get_page_from_gfn()` | NX | Arm/RISC-V code |
| 10 | `arch/arm/tee/ffa_rxtx.c:114` | `ffa_handle_rxtx_map` | `get_page_from_gfn()` | NX | Arm/RISC-V code |
| 11 | `arch/arm/tee/ffa_shm.c:191` | `get_shm_pages` | `get_page_from_gfn()` | NX | Arm/RISC-V code |
| 12 | `arch/arm/tee/optee.c:281` | `get_domain_ram_page` | `get_page_from_gfn()` | NX | Arm/RISC-V code |
| 13 | `arch/ppc/include/asm/p2m.h:37` | `get_page_from_gfn` | `get_page_from_gfn()` | D | definition or wrapper body |
| 14 | `arch/ppc/include/asm/p2m.h:75` | `gfn_to_mfn` | `gfn_to_mfn()` | D | definition or wrapper body |
| 15 | `arch/riscv/guestcopy.c:46` | `translate_get_page` | `get_page_from_gfn()` | NX | Arm/RISC-V code |
| 16 | `arch/riscv/include/asm/p2m.h:175` | `get_page_from_gfn` | `get_page_from_gfn()` | D | definition or wrapper body |
| 17 | `arch/riscv/include/asm/p2m.h:209` | `gfn_to_mfn` | `gfn_to_mfn()` | D | definition or wrapper body |
| 18 | `arch/riscv/include/asm/p2m.h:260` | `p2m_get_page_from_gfn` | `p2m_get_page_from_gfn()` | D | definition or wrapper body |
| 19 | `arch/riscv/p2m.c:1436` | `p2m_get_page_from_gfn` | `p2m_get_page_from_gfn()` | D | definition or wrapper body |
| 20 | `arch/riscv/p2m.c:1586` | `get_page_from_gfn` | `get_page_from_gfn()` | D | definition or wrapper body |
| 21 | `arch/riscv/p2m.c:1596` | `get_page_from_gfn` | `p2m_get_page_from_gfn()` | D | definition or wrapper body |
| 22 | `arch/x86/cpu/mcheck/mce.c:1512` | `do_mca` | `get_gfn()` | M | `INVALID_MFN` -> `-EINVAL` |
| 23 | `arch/x86/cpu/mcheck/vmce.c:531` | `unmmap_broken_page` | `get_gfn_query()` | M | runs on the owner of a broken frame, found through M2P (cpu/mcheck/mcaction.c:86); see Open risks |
| 24 | `arch/x86/cpu/vpmu.c:580` | `pvpmu_init` | `get_page_from_gfn()` | M | masked: no page (`NULL`) |
| 25 | `arch/x86/domain.c:1071` | `arch_domain_soft_reset` | `get_gfn_query()` | M | masked: `INVALID_MFN` |
| 26 | `arch/x86/domctl.c:358` | `arch_do_domctl` | `get_page_from_gfn()` | M | masked: no page (`NULL`) |
| 27 | `arch/x86/domctl.c:434` | `arch_do_domctl` | `get_page_from_gfn()` | M | masked: no page (`NULL`) |
| 28 | `arch/x86/domctl.c:1132` | `arch_do_domctl` | `get_gfn_query()` | M | masked: `INVALID_MFN` |
| 29 | `arch/x86/gdbsx.c:41` | `dbg_hvm_va2mfn` | `get_gfn()` | M | `INVALID_MFN` -> error |
| 30 | `arch/x86/hvm/dm.c:175` | `modified_memory` | `get_page_from_gfn()` | M | masked: no page (`NULL`) |
| 31 | `arch/x86/hvm/dm.c:262` | `set_mem_type` | `get_gfn_unshare()` | M | masked; a type change in a window is refused by the gate (mm/p2m.c:444) |
| 32 | `arch/x86/hvm/dom0_build.c:309` | `pvh_setup_vmx_realmode_helpers` | `map_domain_gfn()` | MODE | hardware domain only; it cannot be a borrower |
| 33 | `arch/x86/hvm/dom0_build.c:458` | `pvh_populate_p2m` | `get_gfn_query()` | MODE | hardware domain only; it cannot be a borrower |
| 34 | `arch/x86/hvm/domain.c:296` | `arch_set_info_hvm_guest` | `get_page_from_gfn()` | M | masked: no page (`NULL`) |
| 35 | `arch/x86/hvm/emulate.c:202` | `hwdom_fixup_p2m` | `get_gfn()` | MODE | hardware domain only; it cannot be a borrower |
| 36 | `arch/x86/hvm/emulate.c:224` | `hvmemul_lent_range` | `get_gfn_query_unlocked()` | LEND | lending code; reads the type only |
| 37 | `arch/x86/hvm/emulate.c:389` | `hvmemul_do_io` | `get_gfn_query_unlocked()` | M | type only; lent addresses are refused before this point (hvm/emulate.c:318) |
| 38 | `arch/x86/hvm/emulate.c:532` | `hvmemul_acquire_page` | `check_get_page_from_gfn()` | M | masked: `-EINVAL`, no page |
| 39 | `arch/x86/hvm/emulate.c:1891` | `hvmemul_rep_ins` | `get_gfn_query_unlocked()` | M | type only; the memory side is refused in `hvmemul_do_io()` (hvm/emulate.c:318) |
| 40 | `arch/x86/hvm/emulate.c:1973` | `hvmemul_rep_outs` | `get_gfn_query_unlocked()` | M | type only; the memory side is refused in `hvmemul_do_io()` (hvm/emulate.c:318) |
| 41 | `arch/x86/hvm/emulate.c:2052` | `hvmemul_rep_movs` | `get_gfn_query_unlocked()` | M | type only; an MMIO side is refused at hvm/emulate.c:318, a RAM-to-RAM copy fails through the masked copy (`X86EMUL_UNHANDLEABLE`) |
| 42 | `arch/x86/hvm/emulate.c:2053` | `hvmemul_rep_movs` | `get_gfn_query_unlocked()` | M | type only; an MMIO side is refused at hvm/emulate.c:318, a RAM-to-RAM copy fails through the masked copy (`X86EMUL_UNHANDLEABLE`) |
| 43 | `arch/x86/hvm/emulate.c:2193` | `hvmemul_rep_stos` | `get_gfn_query_unlocked()` | M | type only; the memory side is refused in `hvmemul_do_io()` (hvm/emulate.c:318) |
| 44 | `arch/x86/hvm/grant_table.c:49` | `replace_grant_p2m_mapping` | `get_gfn_query()` | M | masked: `INVALID_MFN` |
| 45 | `arch/x86/hvm/hvm.c:1881` | `hvm_hap_nested_page_fault` | `get_gfn_type_access()` | M | lent faults are taken before this lookup by the lending intercept (hvm/hvm.c:1871) |
| 46 | `arch/x86/hvm/hvm.c:1968` | `hvm_hap_nested_page_fault` | `->get_entry()` | MODE | altp2m only; a borrower has altp2m disabled from creation, and every altp2m operation is then refused (hvm/hvm.c:4641) |
| 47 | `arch/x86/hvm/hvm.c:2338` | `hvm_set_cr0` | `get_page_from_gfn()` | M | masked: no page (`NULL`) |
| 48 | `arch/x86/hvm/hvm.c:2448` | `hvm_set_cr3` | `get_page_from_gfn()` | M | masked: no page (`NULL`) |
| 49 | `arch/x86/hvm/hvm.c:2720` | `_hvm_map_guest_frame` | `check_get_page_from_gfn()` | M | funnel of `hvm_map_guest_frame_rw/ro()`: no page |
| 50 | `arch/x86/hvm/hvm.c:3300` | `hvm_translate_get_page` | `get_page_from_gfn()` | M | funnel of `hvm_copy_*()`: `HVMTRANS_bad_gfn_to_mfn`, so hypercall buffers fail and emulation reaches the refusal at hvm/emulate.c:318 |
| 51 | `arch/x86/hvm/hvm.c:5069` | `hvmop_get_mem_type` | `get_gfn_query_unlocked()` | M | type only; reports `HVMMEM_mmio_dm` (hvm/hvm.c:5082) |
| 52 | `arch/x86/hvm/mmio.c:17` | `subpage_mmio_accept` | `get_gfn_query_unlocked()` | M | masked: `INVALID_MFN` |
| 53 | `arch/x86/hvm/mmio.c:47` | `subpage_mmio_read` | `get_gfn_query()` | M | masked: `INVALID_MFN` |
| 54 | `arch/x86/hvm/mmio.c:92` | `subpage_mmio_write` | `get_gfn_query()` | M | masked: `INVALID_MFN` |
| 55 | `arch/x86/hvm/mtrr.c:350` | `get_pat_flags` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 56 | `arch/x86/hvm/svm/svm.c:397` | `svm_vmcb_restore` | `get_page_from_gfn()` | M | masked: no page (`NULL`) |
| 57 | `arch/x86/hvm/svm/svm.c:1607` | `svm_do_nested_pgfault` | `p2m_get_gfn_type_access()` | M | masked: `INVALID_MFN` |
| 58 | `arch/x86/hvm/svm/svm.c:1632` | `svm_do_nested_pgfault` | `p2m_get_gfn_type_access()` | M | masked: `INVALID_MFN` |
| 59 | `arch/x86/hvm/svm/svm.c:2151` | `nsvm_get_nvmcb_page` | `get_page_from_gfn()` | MODE | nested virtualization only; refused for a borrower |
| 60 | `arch/x86/hvm/viridian/viridian.c:278` | `enable_hypercall_page` | `get_page_from_gfn()` | M | masked: no page (`NULL`) |
| 61 | `arch/x86/hvm/viridian/viridian.c:1058` | `viridian_map_guest_page` | `get_page_from_gfn()` | M | masked: no page (`NULL`) |
| 62 | `arch/x86/hvm/vmx/vmx.c:1002` | `vmx_restore_cr0_cr3` | `get_page_from_gfn()` | M | masked: no page (`NULL`) |
| 63 | `arch/x86/hvm/vmx/vmx.c:1650` | `vmx_load_pdptrs` | `get_page_from_gfn()` | W | page-table read: masked, and the borrower is crashed |
| 64 | `arch/x86/hvm/vmx/vmx.c:3903` | `ept_handle_violation` | `get_gfn_query_unlocked()` | M | masked: `INVALID_MFN` |
| 65 | `arch/x86/hvm/vmx/vmx.c:3933` | `ept_handle_violation` | `get_gfn_query_unlocked()` | M | masked: `INVALID_MFN` |
| 66 | `arch/x86/hvm/vmx/vvmx.c:718` | `nvmx_update_apic_access_address` | `get_page_from_gfn()` | MODE | nested virtualization only; refused for a borrower |
| 67 | `arch/x86/hvm/vmx/vvmx.c:739` | `nvmx_update_virtual_apic_address` | `get_page_from_gfn()` | MODE | nested virtualization only; refused for a borrower |
| 68 | `arch/x86/include/asm/guest_pt.h:25` | `#define` | `get_gfn()` | D | macro |
| 69 | `arch/x86/include/asm/p2m.h:561` | `p2m_get_gfn_type_access` | `p2m_get_gfn_type_access()` | D | definition or wrapper body |
| 70 | `arch/x86/include/asm/p2m.h:565` | `_get_gfn_type_access` | `_get_gfn_type_access()` | D | definition or wrapper body |
| 71 | `arch/x86/include/asm/p2m.h:579` | `_get_gfn_type_access` | `p2m_get_gfn_type_access()` | D | definition or wrapper body |
| 72 | `arch/x86/include/asm/p2m.h:591` | `get_gfn_type_access` | `get_gfn_type_access()` | D | definition or wrapper body |
| 73 | `arch/x86/include/asm/p2m.h:595` | `get_gfn_type_access` | `_get_gfn_type_access()` | D | definition or wrapper body |
| 74 | `arch/x86/include/asm/p2m.h:599` | `get_gfn_type` | `get_gfn_type()` | D | definition or wrapper body |
| 75 | `arch/x86/include/asm/p2m.h:603` | `get_gfn_type` | `get_gfn_type_access()` | D | definition or wrapper body |
| 76 | `arch/x86/include/asm/p2m.h:607` | `#define` | `get_gfn()` | D | macro |
| 77 | `arch/x86/include/asm/p2m.h:608` | `#define` | `get_gfn_query()` | D | macro |
| 78 | `arch/x86/include/asm/p2m.h:609` | `#define` | `get_gfn_unshare()` | D | macro |
| 79 | `arch/x86/include/asm/p2m.h:639` | `get_gfn_query_unlocked` | `get_gfn_query_unlocked()` | D | definition or wrapper body |
| 80 | `arch/x86/include/asm/p2m.h:644` | `get_gfn_query_unlocked` | `_get_gfn_type_access()` | D | definition or wrapper body |
| 81 | `arch/x86/include/asm/p2m.h:655` | `p2m_get_page_from_gfn` | `p2m_get_page_from_gfn()` | D | definition or wrapper body |
| 82 | `arch/x86/include/asm/p2m.h:659` | `get_page_from_gfn` | `get_page_from_gfn()` | D | definition or wrapper body |
| 83 | `arch/x86/include/asm/p2m.h:665` | `get_page_from_gfn` | `p2m_get_page_from_gfn()` | D | definition or wrapper body |
| 84 | `arch/x86/include/asm/p2m.h:904` | `map_domain_gfn` | `map_domain_gfn()` | D | definition or wrapper body |
| 85 | `arch/x86/mm.c:2229` | `mod_l1_entry` | `get_page_from_gfn()` | M | PV mapping of a foreign HVM domain's GFN: no page |
| 86 | `arch/x86/mm.c:3589` | `do_mmuext_op` | `get_page_from_gfn()` | M | foreign page owner: no page |
| 87 | `arch/x86/mm.c:3655` | `do_mmuext_op` | `get_page_from_gfn()` | M | foreign page owner: no page |
| 88 | `arch/x86/mm.c:3878` | `do_mmuext_op` | `get_page_from_gfn()` | M | foreign page owner: no page |
| 89 | `arch/x86/mm.c:3906` | `do_mmuext_op` | `get_page_from_gfn()` | M | foreign page owner: no page |
| 90 | `arch/x86/mm.c:3922` | `do_mmuext_op` | `get_page_from_gfn()` | M | foreign page owner: no page |
| 91 | `arch/x86/mm.c:4125` | `do_mmu_update` | `get_page_from_gfn()` | M | PV mapping of a foreign HVM domain's GFN: no page |
| 92 | `arch/x86/mm/altp2m.c:69` | `altp2m_vcpu_enable_ve` | `check_get_page_from_gfn()` | MODE | altp2m only; a borrower has altp2m disabled from creation, and every altp2m operation is then refused (hvm/hvm.c:4641) |
| 93 | `arch/x86/mm/altp2m.c:267` | `p2m_altp2m_get_or_propagate` | `get_gfn_type_access()` | MODE | altp2m only; a borrower has altp2m disabled from creation, and every altp2m operation is then refused (hvm/hvm.c:4641) |
| 94 | `arch/x86/mm/altp2m.c:541` | `p2m_change_altp2m_gfn` | `->get_entry()` | MODE | altp2m only; a borrower has altp2m disabled from creation, and every altp2m operation is then refused (hvm/hvm.c:4641) |
| 95 | `arch/x86/mm/altp2m.c:626` | `p2m_altp2m_propagate_change` | `get_gfn_type_access()` | MODE | altp2m only; a borrower has altp2m disabled from creation, and every altp2m operation is then refused (hvm/hvm.c:4641) |
| 96 | `arch/x86/mm/altp2m.c:758` | `p2m_get_suppress_ve` | `->get_entry()` | MODE | altp2m only; a borrower has altp2m disabled from creation, and every altp2m operation is then refused (hvm/hvm.c:4641) |
| 97 | `arch/x86/mm/guest_walk.c:153` | `guest_walk_tables` | `map_domain_gfn()` | W | page-table read: masked, and the borrower is crashed |
| 98 | `arch/x86/mm/guest_walk.c:246` | `guest_walk_tables` | `map_domain_gfn()` | W | page-table read: masked, and the borrower is crashed |
| 99 | `arch/x86/mm/guest_walk.c:347` | `guest_walk_tables` | `map_domain_gfn()` | W | page-table read: masked, and the borrower is crashed |
| 100 | `arch/x86/mm/guest_walk.c:542` | `map_domain_gfn` | `map_domain_gfn()` | D | definition or wrapper body |
| 101 | `arch/x86/mm/guest_walk.c:556` | `map_domain_gfn` | `p2m_get_page_from_gfn()` | W | page-table read: masked, and the borrower is crashed |
| 102 | `arch/x86/mm/guest_walk.c:557` | `map_domain_gfn` | `get_page_from_gfn()` | W | page-table read: masked, and the borrower is crashed |
| 103 | `arch/x86/mm/hap/guest_walk.c:49` | `hap_p2m_ga_to_gfn` | `p2m_get_page_from_gfn()` | W | page-table read: masked, and the borrower is crashed |
| 104 | `arch/x86/mm/hap/guest_walk.c:99` | `hap_p2m_ga_to_gfn` | `p2m_get_page_from_gfn()` | M | final GFN of a translation only; the access itself goes through the masked lookups |
| 105 | `arch/x86/mm/hap/hap.c:790` | `hap_update_paging_modes` | `get_gfn()` | M | masked: `INVALID_MFN` |
| 106 | `arch/x86/mm/hap/nested_ept.c:153` | `nept_walk_tables` | `map_domain_gfn()` | MODE | nested virtualization only; refused for a borrower |
| 107 | `arch/x86/mm/hap/nested_hap.c:115` | `nestedhap_walk_L0_p2m` | `get_gfn_type_access()` | MODE | nested virtualization only; refused for a borrower |
| 108 | `arch/x86/mm/mem_access.c:60` | `_p2m_get_mem_access` | `->get_entry()` | R | returns the access value only (`-ESRCH` for `p2m_lent_absent`) |
| 109 | `arch/x86/mm/mem_access.c:155` | `p2m_mem_access_check` | `->get_entry()` | R | reached only from the NPF access check, which needs a valid MFN from the masked lookup (hvm/hvm.c:1881); lent faults are taken earlier (hvm/hvm.c:1871) |
| 110 | `arch/x86/mm/mem_access.c:188` | `p2m_mem_access_check` | `->get_entry()` | R | reached only from the NPF access check, which needs a valid MFN from the masked lookup (hvm/hvm.c:1881); lent faults are taken earlier (hvm/hvm.c:1871) |
| 111 | `arch/x86/mm/mem_access.c:292` | `set_mem_access` | `p2m_get_gfn_type_access()` | GATE | lent GFNs refused (mm/mem_access.c:295) |
| 112 | `arch/x86/mm/mem_lending.c:173` | `lend_window_fill` | `->get_entry()` | LEND | lending code; needs the raw entry |
| 113 | `arch/x86/mm/mem_lending.c:271` | `lend_revoke_chunk` | `->get_entry()` | LEND | lending code; needs the raw entry |
| 114 | `arch/x86/mm/mem_lending.c:456` | `lend_get_frame` | `get_page_from_gfn()` | LEND | masked lookup in the lender's own p2m: a frame lent to the lender cannot be lent on |
| 115 | `arch/x86/mm/mem_lending.c:577` | `mem_lending_map` | `->get_entry()` | LEND | lending code; needs the raw entry |
| 116 | `arch/x86/mm/mem_paging.c:110` | `p2m_mem_paging_populate` | `->get_entry()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 117 | `arch/x86/mm/mem_paging.c:174` | `p2m_mem_paging_resume` | `->get_entry()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 118 | `arch/x86/mm/mem_paging.c:220` | `nominate` | `->get_entry()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 119 | `arch/x86/mm/mem_paging.c:281` | `evict` | `->get_entry()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 120 | `arch/x86/mm/mem_paging.c:347` | `prepare` | `->get_entry()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 121 | `arch/x86/mm/mem_sharing.c:428` | `get_two_gfns` | `get_two_gfns()` | MODE | sharing/fork only: forks cannot be borrowers (mm/mem_lending.c:118) and sharing cannot start with a window (mm/mem_sharing.c:1523); a direct write into a window fails at the set_entry gates (mm/p2m-ept.c:851, mm/p2m-pt.c:620) |
| 122 | `arch/x86/mm/mem_sharing.c:593` | `audit` | `get_gfn_query_unlocked()` | MODE | sharing/fork only: forks cannot be borrowers (mm/mem_lending.c:118) and sharing cannot start with a window (mm/mem_sharing.c:1523); a direct write into a window fails at the set_entry gates (mm/p2m-ept.c:851, mm/p2m-pt.c:620) |
| 123 | `arch/x86/mm/mem_sharing.c:836` | `debug_gfn` | `get_gfn_query()` | MODE | sharing/fork only: forks cannot be borrowers (mm/mem_lending.c:118) and sharing cannot start with a window (mm/mem_sharing.c:1523); a direct write into a window fails at the set_entry gates (mm/p2m-ept.c:851, mm/p2m-pt.c:620) |
| 124 | `arch/x86/mm/mem_sharing.c:880` | `nominate_page` | `get_gfn_type_access()` | MODE | sharing/fork only: forks cannot be borrowers (mm/mem_lending.c:118) and sharing cannot start with a window (mm/mem_sharing.c:1523); a direct write into a window fails at the set_entry gates (mm/p2m-ept.c:851, mm/p2m-pt.c:620) |
| 125 | `arch/x86/mm/mem_sharing.c:926` | `nominate_page` | `p2m_get_gfn_type_access()` | MODE | sharing/fork only: forks cannot be borrowers (mm/mem_lending.c:118) and sharing cannot start with a window (mm/mem_sharing.c:1523); a direct write into a window fails at the set_entry gates (mm/p2m-ept.c:851, mm/p2m-pt.c:620) |
| 126 | `arch/x86/mm/mem_sharing.c:1005` | `share_pages` | `get_two_gfns()` | MODE | sharing/fork only: forks cannot be borrowers (mm/mem_lending.c:118) and sharing cannot start with a window (mm/mem_sharing.c:1523); a direct write into a window fails at the set_entry gates (mm/p2m-ept.c:851, mm/p2m-pt.c:620) |
| 127 | `arch/x86/mm/mem_sharing.c:1158` | `add_to_physmap` | `get_two_gfns()` | MODE | sharing/fork only: forks cannot be borrowers (mm/mem_lending.c:118) and sharing cannot start with a window (mm/mem_sharing.c:1523); a direct write into a window fails at the set_entry gates (mm/p2m-ept.c:851, mm/p2m-pt.c:620) |
| 128 | `arch/x86/mm/mem_sharing.c:1269` | `int __mem_sharing_unshare_page(struct do` | `get_gfn()` | MODE | sharing/fork only: forks cannot be borrowers (mm/mem_lending.c:118) and sharing cannot start with a window (mm/mem_sharing.c:1523); a direct write into a window fails at the set_entry gates (mm/p2m-ept.c:851, mm/p2m-pt.c:620) |
| 129 | `arch/x86/mm/mem_sharing.c:1422` | `relinquish_shared_pages` | `->get_entry()` | MODE | sharing/fork only: forks cannot be borrowers (mm/mem_lending.c:118) and sharing cannot start with a window (mm/mem_sharing.c:1523); a direct write into a window fails at the set_entry gates (mm/p2m-ept.c:851, mm/p2m-pt.c:620) |
| 130 | `arch/x86/mm/mem_sharing.c:1588` | `mem_sharing_fork_page` | `get_gfn_query()` | MODE | sharing/fork only: forks cannot be borrowers (mm/mem_lending.c:118) and sharing cannot start with a window (mm/mem_sharing.c:1523); a direct write into a window fails at the set_entry gates (mm/p2m-ept.c:851, mm/p2m-pt.c:620) |
| 131 | `arch/x86/mm/mem_sharing.c:1807` | `copy_special_pages` | `get_gfn_query_unlocked()` | MODE | sharing/fork only: forks cannot be borrowers (mm/mem_lending.c:118) and sharing cannot start with a window (mm/mem_sharing.c:1523); a direct write into a window fails at the set_entry gates (mm/p2m-ept.c:851, mm/p2m-pt.c:620) |
| 132 | `arch/x86/mm/mem_sharing.c:1808` | `copy_special_pages` | `get_gfn_query_unlocked()` | MODE | sharing/fork only: forks cannot be borrowers (mm/mem_lending.c:118) and sharing cannot start with a window (mm/mem_sharing.c:1523); a direct write into a window fails at the set_entry gates (mm/p2m-ept.c:851, mm/p2m-pt.c:620) |
| 133 | `arch/x86/mm/p2m-pod.c:539` | `decrease_reservation` | `->get_entry()` | R | PoD types only |
| 134 | `arch/x86/mm/p2m-pod.c:614` | `decrease_reservation` | `->get_entry()` | R | PoD types only |
| 135 | `arch/x86/mm/p2m-pod.c:758` | `p2m_pod_zero_check_superpage` | `->get_entry()` | R | pageable RAM only |
| 136 | `arch/x86/mm/p2m-pod.c:923` | `p2m_pod_zero_check` | `->get_entry()` | R | pageable RAM only |
| 137 | `arch/x86/mm/p2m-pod.c:1065` | `p2m_pod_emergency_sweep` | `->get_entry()` | R | pageable RAM only |
| 138 | `arch/x86/mm/p2m-pod.c:1329` | `mark_populate_on_demand` | `->get_entry()` | R | refuses anything but `p2m_invalid`/`p2m_mmio_dm` (`-EBUSY`) |
| 139 | `arch/x86/mm/p2m.c:296` | `p2m_get_gfn_type_access` | `p2m_get_gfn_type_access()` | D | definition or wrapper body |
| 140 | `arch/x86/mm/p2m.c:309` | `p2m_get_gfn_type_access` | `->get_entry()` | MASK | the masked read |
| 141 | `arch/x86/mm/p2m.c:321` | `p2m_get_gfn_type_access` | `->get_entry()` | MASK | re-read after fork population or unsharing; neither can happen in a borrower |
| 142 | `arch/x86/mm/p2m.c:333` | `p2m_get_gfn_type_access` | `->get_entry()` | MASK | re-read after fork population or unsharing; neither can happen in a borrower |
| 143 | `arch/x86/mm/p2m.c:389` | `p2m_get_page_from_gfn` | `p2m_get_page_from_gfn()` | D | definition or wrapper body |
| 144 | `arch/x86/mm/p2m.c:406` | `p2m_get_page_from_gfn` | `p2m_get_gfn_type_access()` | M | both paths call the masking function |
| 145 | `arch/x86/mm/p2m.c:422` | `p2m_get_page_from_gfn` | `get_gfn_type_access()` | M | both paths call the masking function |
| 146 | `arch/x86/mm/p2m.c:568` | `p2m_remove_entry` | `->get_entry()` | R | callers: `p2m_remove_page()` refuses window GFNs (mm/p2m.c:633); `p2m_add_page()` old-GFN removal (RAM only, mm/p2m.c:671); altp2m |
| 147 | `arch/x86/mm/p2m.c:584` | `p2m_remove_entry` | `->get_entry()` | R | callers: `p2m_remove_page()` refuses window GFNs (mm/p2m.c:633); `p2m_add_page()` old-GFN removal (RAM only, mm/p2m.c:671); altp2m |
| 148 | `arch/x86/mm/p2m.c:608` | `p2m_remove_entry` | `->get_entry()` | R | callers: `p2m_remove_page()` refuses window GFNs (mm/p2m.c:633); `p2m_add_page()` old-GFN removal (RAM only, mm/p2m.c:671); altp2m |
| 149 | `arch/x86/mm/p2m.c:683` | `p2m_add_page` | `->get_entry()` | GATE | window GFNs refused up front (mm/p2m.c:671) |
| 150 | `arch/x86/mm/p2m.c:708` | `p2m_add_page` | `->get_entry()` | GATE | window GFNs refused up front (mm/p2m.c:671) |
| 151 | `arch/x86/mm/p2m.c:769` | `p2m_add_page` | `->get_entry()` | GATE | window GFNs refused up front (mm/p2m.c:671) |
| 152 | `arch/x86/mm/p2m.c:805` | `p2m_add_page` | `->get_entry()` | GATE | window GFNs refused up front (mm/p2m.c:671) |
| 153 | `arch/x86/mm/p2m.c:858` | `p2m_change_type_one` | `->get_entry()` | R | changes only an entry of the caller's expected type; no caller passes a lent type; write gate mm/p2m.c:444 |
| 154 | `arch/x86/mm/p2m.c:1111` | `set_typed_p2m_entry` | `->get_entry()` | GATE | window GFNs refused up front (mm/p2m.c:1104) |
| 155 | `arch/x86/mm/p2m.c:1157` | `set_typed_p2m_entry` | `->get_entry()` | GATE | window GFNs refused up front (mm/p2m.c:1104) |
| 156 | `arch/x86/mm/p2m.c:1251` | `clear_mmio_p2m_entry` | `->get_entry()` | R | acts only on `p2m_mmio_direct` |
| 157 | `arch/x86/mm/p2m.c:1296` | `p2m_add_identity_entry` | `->get_entry()` | R | acts only on `p2m_invalid`/`p2m_mmio_dm`/identity `p2m_mmio_direct` |
| 158 | `arch/x86/mm/p2m.c:1336` | `p2m_remove_identity_entry` | `->get_entry()` | R | acts only on `p2m_invalid`/`p2m_mmio_dm`/identity `p2m_mmio_direct` |
| 159 | `arch/x86/mm/p2m.c:1375` | `set_shared_p2m_entry` | `->get_entry()` | MODE | sharing/fork only: forks cannot be borrowers (mm/mem_lending.c:118) and sharing cannot start with a window (mm/mem_sharing.c:1523); a direct write into a window fails at the set_entry gates (mm/p2m-ept.c:851, mm/p2m-pt.c:620) |
| 160 | `arch/x86/mm/p2m.c:1395` | `set_shared_p2m_entry` | `get_gfn_query_unlocked()` | MODE | sharing/fork only: forks cannot be borrowers (mm/mem_lending.c:118) and sharing cannot start with a window (mm/mem_sharing.c:1523); a direct write into a window fails at the set_entry gates (mm/p2m-ept.c:851, mm/p2m-pt.c:620) |
| 161 | `arch/x86/mm/p2m.c:1882` | `audit_p2m` | `get_gfn_type_access()` | M | masked: `INVALID_MFN` |
| 162 | `arch/x86/mm/p2m.c:1978` | `p2m_add_foreign` | `get_page_from_gfn()` | M | source frame of a foreign map: no page |
| 163 | `arch/x86/mm/p2m.c:1993` | `p2m_add_foreign` | `get_gfn_unshare()` | GATE | destination refused up front (mm/p2m.c:1954) |
| 164 | `arch/x86/mm/p2m.c:2102` | `xenmem_add_to_physmap_one` | `get_gfn_unshare()` | M | source GFN: `INVALID_MFN` |
| 165 | `arch/x86/mm/p2m.c:2144` | `xenmem_add_to_physmap_one` | `get_gfn_unshare()` | GATE | destination refused up front (mm/p2m.c:2083) |
| 166 | `arch/x86/mm/p2m.c:2257` | `relinquish_p2m_mapping` | `_get_gfn_type_access()` | M | masked: `INVALID_MFN` |
| 167 | `arch/x86/mm/shadow/hvm.c:417` | `emulate_gva_to_mfn` | `get_page_from_gfn()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 168 | `arch/x86/mm/shadow/hvm.c:1086` | `shadow_track_dirty_vram` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 169 | `arch/x86/mm/shadow/hvm.c:1178` | `shadow_track_dirty_vram` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 170 | `arch/x86/mm/shadow/multi.c:1452` | `validate_gl4e` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 171 | `arch/x86/mm/shadow/multi.c:1512` | `validate_gl3e` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 172 | `arch/x86/mm/shadow/multi.c:1564` | `validate_gl2e` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 173 | `arch/x86/mm/shadow/multi.c:1599` | `validate_gl1e` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 174 | `arch/x86/mm/shadow/multi.c:1663` | `sh_resync_l1` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 175 | `arch/x86/mm/shadow/multi.c:1933` | `sh_prefetch` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 176 | `arch/x86/mm/shadow/multi.c:2375` | `sh_page_fault` | `get_gfn()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 177 | `arch/x86/mm/shadow/multi.c:3293` | `sh_update_cr3` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 178 | `arch/x86/mm/shadow/multi.c:3306` | `sh_update_cr3` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 179 | `arch/x86/mm/shadow/multi.c:3722` | `sh_pagetable_dying` | `get_gfn_query()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 180 | `arch/x86/mm/shadow/multi.c:3751` | `sh_pagetable_dying` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 181 | `arch/x86/mm/shadow/multi.c:3792` | `sh_pagetable_dying` | `get_gfn_query()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 182 | `arch/x86/mm/shadow/multi.c:3946` | `sh_audit_l1_table` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 183 | `arch/x86/mm/shadow/multi.c:4019` | `sh_audit_l2_table` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 184 | `arch/x86/mm/shadow/multi.c:4027` | `sh_audit_l2_table` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 185 | `arch/x86/mm/shadow/multi.c:4081` | `sh_audit_l3_table` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 186 | `arch/x86/mm/shadow/multi.c:4123` | `sh_audit_l4_table` | `get_gfn_query_unlocked()` | MODE | paging only, refused with a window (common/vm_event.c:667); raw read, acts only on paging types |
| 187 | `arch/x86/mm/shadow/types.h:174` | `#define` | `get_gfn_query()` | D | macro |
| 188 | `arch/x86/msr.c:86` | `guest_wrmsr_xen` | `get_page_from_gfn()` | M | masked: no page (`NULL`) |
| 189 | `arch/x86/physdev.c:248` | `do_physdev_op` | `get_page_from_gfn()` | M | masked: no page (`NULL`) |
| 190 | `arch/x86/pv/descriptor-tables.c:302` | `do_update_descriptor` | `get_page_from_gfn()` | MODE | PV guest only; a borrower is HVM |
| 191 | `arch/x86/pv/emul-priv-op.c:828` | `write_cr` | `get_page_from_gfn()` | MODE | PV guest only; a borrower is HVM |
| 192 | `arch/x86/pv/mm.c:80` | `pv_map_ldt_shadow_page` | `get_page_from_gfn()` | MODE | PV guest only; a borrower is HVM |
| 193 | `common/argo.c:1428` | `find_ring_mfn` | `check_get_page_from_gfn()` | M | masked: `-EINVAL`, no page |
| 194 | `common/domain.c:1881` | `map_guest_area` | `check_get_page_from_gfn()` | M | masked: `-EINVAL`, no page |
| 195 | `common/event_fifo.c:441` | `map_guest_page` | `get_page_from_gfn()` | M | masked: no page (`NULL`) |
| 196 | `common/grant_table.c:505` | `get_paged_frame` | `check_get_page_from_gfn()` | M | grant map and grant copy of a lent GFN get no page |
| 197 | `common/grant_table.c:2332` | `gnttab_transfer` | `get_gfn_unshare()` | M | masked: `INVALID_MFN` |
| 198 | `common/grant_table.c:2337` | `gnttab_transfer` | `gfn_to_mfn()` | NX | `#else` branch of `#ifdef CONFIG_X86` |
| 199 | `common/memory.c:422` | `guest_remove_page` | `get_gfn_query()` | M | masked; a removal is also refused by the gate (mm/p2m.c:633) |
| 200 | `common/memory.c:458` | `guest_remove_page` | `gfn_to_mfn()` | NX | `#else` branch of `#ifdef CONFIG_X86` |
| 201 | `common/memory.c:486` | `guest_remove_page` | `get_gfn_query_unlocked()` | M | masked; a removal is also refused by the gate (mm/p2m.c:633) |
| 202 | `common/memory.c:780` | `memory_exchange` | `get_gfn_unshare()` | M | masked: `INVALID_MFN` |
| 203 | `common/memory.c:788` | `memory_exchange` | `gfn_to_mfn()` | NX | `#else` branch of `#ifdef CONFIG_X86` |
| 204 | `common/memory.c:1794` | `do_memory_op` | `get_page_from_gfn()` | M | masked: no page (`NULL`) |
| 205 | `common/memory.c:2077` | `check_get_page_from_gfn` | `check_get_page_from_gfn()` | D | definition or wrapper body |
| 206 | `common/memory.c:2084` | `check_get_page_from_gfn` | `get_page_from_gfn()` | M | no page -> `-EINVAL` for every caller of `check_get_page_from_gfn()` |
| 207 | `common/memory.c:2132` | `prepare_ring_for_helper` | `check_get_page_from_gfn()` | M | masked: `-EINVAL`, no page |
| 208 | `drivers/vpci/msix.c:614` | `vpci_make_msix_hole` | `get_gfn_query()` | MODE | device assignment only; that needs the IOMMU, which a borrower cannot have (`iommu_do_domctl()`, drivers/passthrough/iommu.c:634); also masked |
| 209 | `include/xen/p2m-common.h:42` | `check_get_page_from_gfn` | `check_get_page_from_gfn()` | D | definition or wrapper body |
