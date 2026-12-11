# Xen: memory lending (round 3)

**Outcome:** eight patches on Xen staging `2886b63d` let a domain that runs a guest's device model lend frames of its own memory into a window of that guest's physical address space, and take them back at any time, without pinning them. Round 3 is the final round of this series. It was built and tested **without booting it**: a harness links the real hypervisor objects, puts test doubles around them, and runs as a Linux process and inside a small KVM guest. Round 2 of the series ran end to end in [nested Xen inside KVM](../../qa/xen-nested/README.md), and round 3 [ran the same 191 checks there](../../qa/xen-nested/README.md#round-3-rerun-run-r3-20261209t1502z) with the same results. Nothing ran in Qubes or on bare metal.

The lane's handoff (`receipt.tar.xz: HANDOFF.md`) has every check with its command and evidence path; its paths are relative to the lane's directory on the build host ([Files](#files) says where they are here). The patches are in [`patches/`](patches/), the harness in `receipt.tar.xz: harness/`, the records that the results cite in [`evidence/`](evidence/) and the other records in `receipt.tar.xz: evidence/`.

## What the series does

A GPU driver moves its memory between VRAM and system RAM, and the kernel writes back and reclaims pages of shared files. Such memory cannot be shared with a guest through grants, because the grantee decides when a grant mapping goes away. Linux lets the owner take the memory back with MMU notifiers: KVM then removes the guest's mapping and faults the memory back in on the next access. This series gives Xen the same primitive ([cover letter](patches/0000-cover-letter.patch)).

- **Lending window.** The lender, a domain with device-model rights over an HVM or PVH guest (the borrower), creates a private lending IOREQ Server and registers one window: a range of the borrower's physical address space with nothing in it.
- **Lent frames.** The lender maps frames of its own memory into the window. Each entry gets a new p2m type: `p2m_lent_ro` (16) or `p2m_lent_rw` (17), each also write-combining (19, 20) or uncachable (21, 22), and `p2m_lent_absent` (18) for a window frame with nothing lent. Only the borrower's CPU instructions reach a lent frame. It is absent to Xen's frame lookups, and so to hypercall buffers, grants, foreign mappings and resource acquisition, and to emulation, software page walks and the IOMMU.
- **Faults.** When the borrower touches a window frame with nothing lent, Xen sends the fault to the lender as an `IOREQ_TYPE_FAULT` request through the lending server. The lender lends a frame and replies RETRY, and the borrower repeats the access in hardware. Any other reply crashes the borrower.
- **Revoke.** The lender can take frames back at any time with `XEN_DMOP_lend_revoke`; window teardown uses the same path. Xen clears the entries, completes the TLB flush on every CPU, drops its page references, and only then returns: the order XSA-535 requires. It works in chunks of at most 256 frames, with one flush per chunk.

| Patch | Subject | Adds |
|---|---|---|
| [`0001`](patches/0001-xen-public-memory-lending-interface.patch) | xen/public: memory lending interface | the public interface and the design document `docs/designs/memory-lending.md`; no functional change |
| [`0002`](patches/0002-xsm-add-a-mem_lending-hook.patch) | xsm: add a mem_lending hook | the XSM hook and the FLASK permission |
| [`0003`](patches/0003-x86-p2m-introduce-memory-lending-types.patch) | x86/p2m: introduce memory lending types | the lent p2m types, absent to everything but CPU instructions |
| [`0004`](patches/0004-x86-hvm-memory-lending-servers-and-lending-windows.patch) | x86/hvm: memory lending servers and lending windows | creation, admission checks and teardown of lending servers and windows |
| [`0005`](patches/0005-x86-mm-revoke-frames-lent-into-a-lending-window.patch) | x86/mm: revoke frames lent into a lending window | revocation, also used by window teardown |
| [`0006`](patches/0006-x86-mm-lend-frames-with-XENMAPSPACE_lend.patch) | x86/mm: lend frames with XENMAPSPACE_lend | lending frames |
| [`0007`](patches/0007-x86-hvm-forward-faults-on-lending-windows-to-the-len.patch) | x86/hvm: forward faults on lending windows to the lender | fault forwarding, and server teardown with requests in flight |
| [`0008`](patches/0008-xen-trace-trace-memory-lending.patch) | xen/trace: trace memory lending | trace records |

## Interface

The numbers are a draft: Xen has not allocated them. The public headers and the design document are in [patch 0001](patches/0001-xen-public-memory-lending-interface.patch).

| Interface | What it does | Number |
|---|---|---|
| `XEN_DMOP_create_ioreq_server` with the flag `XEN_DMOP_IOREQ_SERVER_LENDING` in its former `pad[0]` | creates a private lending IOREQ Server; it must be unbuffered | `1u << 0` |
| `XEN_DMOP_map_io_range_to_ioreq_server` with the type `XEN_DMOP_IO_RANGE_LEND` | registers the window, as inclusive borrower frame numbers; unmapping it tears the window down | 3 |
| `XENMEM_add_to_physmap_batch` with the space `XENMAPSPACE_lend`, flags `XEN_LEND_F_WRITABLE` and `XEN_LEND_F_CACHE_MASK` | lends frames into the window | 6 |
| `XEN_DMOP_lend_revoke` | revokes a range of the window | 21 |
| `IOREQ_TYPE_FAULT`, replies `IOREQ_FAULT_INVALID`, `IOREQ_FAULT_RETRY`, `IOREQ_FAULT_FAIL` | forwards a fault to the lender | 9; 0, 1, 2 |
| XSM hook `xsm_mem_lending()`, FLASK permission `hvm:lend` | requires device-model rights over the borrower; refuses a borrower that is itself the lender's device model (default policy) or that holds any `domain`, `domain2`, `hvm` or `shadow` permission over the lender (FLASK) | - |
| Trace records `TRC_MEM_LEND_*` | window open and close, map, each revoke step, faults | `TRC_MEM` + 32 to 41 |

The p2m types (16 to 22) are internal to Xen, not interface.

## Results (final head `4de49e4944dc`)

The harness (`receipt.tar.xz: harness/`) links the real `p2m-pt.o`, `p2m-ept.o`, `p2m.o`, `hap.o`, `mem_lending.o`, `ioreq.o` and `memory.o` of the tree under test and drives them through their real entry points. Everything else they call is a test double, labelled `TEST DOUBLE` in `receipt.tar.xz: harness/env.c`. It runs twice: as a Linux process, and with each group of checks in its own small KVM guest, because some of the real code reads Xen's direct map and machine-to-phys table, which a process cannot map. 11 groups need the guest and are skipped in the process run. These are not Xen boots.

| Check | Result | Evidence |
|---|---|---|
| Harness, final debug=y objects | `RESULT: PASS (0 failing groups, 11 skipped)` as a process, 485 checks; `RESULT: PASS (0 failing groups, KVM guest)`, 606 checks | `r3/harness-final-y.log` (`receipt.tar.xz: evidence/r3/harness-final-y.log`), [`harness-check-counts.txt`](evidence/harness-check-counts.txt) |
| Harness, final objects of the full configuration | PASS in both runs; 485 and 609 checks | `r3/harness-final-full.log` (`receipt.tar.xz: evidence/r3/harness-final-full.log`), [`harness-check-counts.txt`](evidence/harness-check-counts.txt) |
| Failing controls: the same harness on the objects of earlier heads | round 3 before the GR9 change (`31a688c036`): 2 failing groups in each run; round 2 (`6f214c921f09`): 7 and 8 failing groups (debug=y), 6 and 7 (full); round 1: 25 and 33 | [`r3/final-status.txt`](evidence/r3/final-status.txt), `r3/harness-r3a-y.log` (`receipt.tar.xz: evidence/r3/harness-r3a-y.log`), `r3/harness-r2-y.log` (`receipt.tar.xz: evidence/r3/harness-r2-y.log`), `r3/harness-r1-y.log` (`receipt.tar.xz: evidence/r3/harness-r1-y.log`) |
| Mutants: round 2's 35 (5 of them ported to the GR9 code) and round 3's 11 | 46 of 46 killed by a named check (43 on debug=y objects, 3 on full objects) | [`r3/mutants-kills.txt`](evidence/r3/mutants-kills.txt), [`r3/mutants-summary.txt`](evidence/r3/mutants-summary.txt) |
| Cost of a revoke, counted instead of timed (group `COST.`) | one p2m lookup per frame in the range (64 of 64), one p2m update per lent frame (4 of 4), one p2m write lock and one TLB flush per 256-frame chunk; it passes on round 2 as on round 3, and the two mutants that add per-frame work (`cost-lookup`, `cost-update`) are killed | `r3/harness-final-y.log` (`receipt.tar.xz: evidence/r3/harness-final-y.log`), `r3/harness-r2-y.log` (`receipt.tar.xz: evidence/r3/harness-r2-y.log`), [`r3/mutants-kills.txt`](evidence/r3/mutants-kills.txt) |
| Builds: debug=y, debug=n and the full configuration (XSM and FLASK, memory sharing, paging, altp2m) | exit 0, 0 warnings each | [`build/lend-status.txt`](evidence/build/lend-status.txt), the empty `build/lend-debug-*.warnings`, [`r3/final-status.txt`](evidence/r3/final-status.txt) |
| No new warning against staging | `RESULT: no new warning` | [`build/warnings-diff.txt`](evidence/build/warnings-diff.txt) |
| Every commit builds on its own, debug=y and debug=n | 16 of 16 clean | [`build/per-commit.log`](evidence/build/per-commit.log), [`r3/final-status.txt`](evidence/r3/final-status.txt) |
| Lending compiled out; HVM compiled out | exit 0, 0 warnings, no `mem_lending.o` | [`r3/final-status.txt`](evidence/r3/final-status.txt) |
| arm64: defconfig and with IOREQ and XSM, base and lending | 4 builds, exit 0, 0 warnings | [`r3/arm64-summary.txt`](evidence/r3/arm64-summary.txt) |
| Public struct layouts, -m64 and -m32, with negative controls | `RESULT: PASS` | [`layout-r3/layout.log`](evidence/layout-r3/layout.log) |
| Trace decode | `RESULT: PASS` | [`trace/trace-decode.log`](evidence/trace/trace-decode.log) |
| Tools: `tools/include`, the FLASK policy, xenalyze | 4 steps exit 0 | [`tools/tools-lending.log`](evidence/tools/tools-lending.log) |
| The exported patches are the tested code | `git am` on staging gives the tree of `4de49e4944dc` (`4c1588bd38212b2b27635eb63b54154f42d481ee`) | [`series-apply.log`](evidence/series-apply.log) |

## The orchestrator's independent check

The orchestrator repeated the key steps in its own directory, from the exported patches: `receipt.tar.xz: evidence/orchestrator/verify-xen-r3.sh`, its output `receipt.tar.xz: evidence/orchestrator/verify-xen-r3.out` (ends `# exit=0`) and its mutants `receipt.tar.xz: evidence/orchestrator/verify-xen-r3.mutants`.

| Check | Result |
|---|---|
| Patch checksums | 9 OK, 0 not OK |
| `git am` of patches 0001-0008 on a fresh clone of staging `2886b63d` | applied; the tree equals the lane's head `4de49e4944dc` |
| debug=y build | exit 0, 0 warnings, `mem_lending.o` built |
| Harness on these objects | `RESULT: PASS (0 failing groups, 11 skipped)` as a process; `RESULT: PASS (0 failing groups, KVM guest)` |
| Three one-line mutants, each rebuilt and run | each killed by a named check: `gr9-lending-always` by "GR9, ordinary server, dying: acquire its page" (got -3, want 0); `rr2-apic-allowed` by "RR2: a window over the default xAPIC page, APICs at base 0" (got 0, want -16); `r1-esrch-when-dying` by "dying, before teardown: unmap XEN_DMOP_IO_RANGE_LEND" and "dying, before teardown: XEN_DMOP_lend_revoke" (got -3, want -2) |
| The tree after the mutants | restored, 0 dirty entries |

## What this does not show

- Nothing ran on bare metal or in Qubes. Round 3 booted only in [nested Xen inside KVM](../../qa/xen-nested/README.md#round-3-rerun-run-r3-20261209t1502z), which does not reach RR1, RR2's refusal or GR9.
- The harness is a model of the hypervisor around its real objects. Its second mode is a KVM guest, not Xen.
- The FLASK fixes have no test: the harness cannot link FLASK, and Qubes uses the default XSM policy, not FLASK. The full configuration compiles `flask/hooks.c` with 0 warnings; that is all.
- Revoke timing has not been measured meaningfully. In the nested test bed, Xen runs inside KVM, and the host's KVM decides how long a revoke takes: in one 0.75 s stall it made the revoking CPU take 55 000 nested page-fault exits at Xen's write of a p2m leaf, and the same build ranged over a factor of 6-40 from run to run (handoff, round 3 (`receipt.tar.xz: HANDOFF.md`, section "The revoke slowdown is not a hypervisor regression")). On bare metal no hypervisor runs under Xen; the bare-metal timing check (S07) has not run.
- No GPU memory has been lent.
- S10's notes come from nested Xen inside KVM on an Intel build host, with busybox guests that `xl` created, one pinned vCPU each, and no qubesd or libvirt. The reuse sequence ran on the upstream staging series, not on R4.3. The R4.3 hypervisor has `CONFIG_TRACEBUFFER` off, so leaves and references were judged from domain and memory state, not from Xen's lending trace. None of it ran on bare-metal Qubes, and it is not acceptance evidence for S10.
- The patch 1011 fix ran only in nested Xen inside KVM on an Intel build host, with the R4.3 dom0 kernel and domains created by `xl`, not by qubesd. The runs reach the `-EINVAL` refusal with a helper that names a domain ID; the `-ENOMEM` refusal (IDs used up) was not reached.

## Reviews

Every completed review ran on the direct Gemini route (`google/gemini-4-carbon`), as the ledger excerpt (`receipt.tar.xz: evidence/reviews/review-ledger-excerpt.md`) records. The table quotes each verdict and finding title; the full reviews are not published. Fable (`anthropic/claude-fable-5-2`) reviews of this subject were stopped by the provider's safeguards and stay incomplete; they were not retried.

| Round | Task | Scope | Verdict | Findings | Outcome |
|---|---|---|---|---|---|
| design | `st_01a25930` | the Xen design | REJECT | 12 (8 BLOCKER) | taken into the lanes' plan before round 1 (amendments A1-A10, A17, A18; the plan is not published) |
| 1, lane | `st_01a259a3` | whole series, Fable | incomplete: refused by the provider | none | not retried |
| 1, lane | `st_01a259a2` | whole series | incomplete: connection reset after 22 min | none | relaunched as `st_01a259bc` |
| 1, lane | `st_01a259bc` | items 1-6, on `457e5371bb` | findings | 11 (F1-F3, G1-G8) | 9 fixed (7 build-only), G4 kept, G7 fails closed; G4 and G7 fixed in round 2 |
| 1 | `st_01a25a0a` | `b8c34285628a`, p2m slice | REJECT | 5: F1 BLOCKER "On AMD NPT, `p2m_pt_get_entry()` reports `p2m_mmio_dm` instead of `p2m_lent_absent` for every unmapped window leaf"; F2 BLOCKER "On AMD NPT, `p2m_pt_get_entry()` returns `INVALID_MFN` for all present lent leaves"; F3 BLOCKER "`P2M_INVALID_MFN_TYPES` omits `P2M_LENT_WC_TYPES \| P2M_LENT_UC_TYPES`"; F4 MAJOR "Unlocked `p2m_lend_overlaps()` in `xenmem_add_to_physmap_one()` ..."; F5 MINOR "Lending setup/control operations ... do not check `d->is_dying` before server lookup" | all five fixed in round 2, each with a check that fails on round 1 and a mutant (handoff, round 2 (`receipt.tar.xz: HANDOFF.md`, section "Findings: fix, check, mutant")) |
| 1 | `st_01a25a14` | `b8c34285628a`, revoke slice | REJECT | 4: F1 BLOCKER "... return `-ESRCH` on `d->is_dying` before `mem_lending_domain_teardown()` has revoked, flushed, or released lent frames"; F2 BLOCKER "`XEN_DMOP_destroy_ioreq_server` self-inflicts an infinite `-ERESTART` hypercall continuation loop ..."; F3 MAJOR "`mem_lending_window_unmap()` tears down the window without failing in-flight `IOREQ_TYPE_FAULT` requests ..."; F4 MINOR "`ioreq_server_get_frame()` sets `s->lend_acquired = true` irreversibly before `do_acquire_resource()` finishes ..." | fixed in round 2 as R1-R4, each with a check and a mutant |
| 2, lane | `st_01a25a6a` | whole series | findings | 9 | 8 fixed, 1 kept as an open risk (handoff, round 2 (`receipt.tar.xz: HANDOFF.md`, section "Own Gemini review of round 2")) |
| 2 | `st_01a25a9f` | `6f214c921f09`, both slices | ACCEPT-WITH-FIXES | 3: F1 MAJOR "Under FLASK policies, destroying a lender domain from its own borrower (`XEN_DOMCTL_destroydomain`) acquires `current->domain->ioreq_server.lock` and calls `domain_pause(current->domain)` ..."; F2 MINOR "`lend_overlaps_internal_mmio()` checks only each vCPU's current `vlapic_base_address()` instead of `APIC_DEFAULT_PHYS_BASE` ..."; F3 MINOR "`mem_lending_domain_teardown(d)` drops `d->ioreq_server.lock` after tearing down `d`'s incoming window before setting `d->arch.hvm.lend_torn_down = true` ..." | fixed in round 3 as RR1-RR3, each with a check that fails on round 2 and a mutant (handoff, round 3 (`receipt.tar.xz: HANDOFF.md`, section "Re-review findings (`review-series-xen-r2.md`, ACCEPT-WITH-FIXES): fix, check, mutant")) |
| 3, lane | `st_01a25ae4` | the round-3 changes, on `31a688c036` | findings | 5 (GE1-GE5) | the three FLASK findings fixed, without a test; GE3 kept as an open risk; GE5 (documentation) fixed (handoff, round 3 (`receipt.tar.xz: HANDOFF.md`, section "Own Gemini review of round 3")) |
| 3 | `st_01a25b3f` | `4de49e4944dc`, the round-3 changes | **ACCEPT** | 1: MINOR "`ioreq_server_destroy()` keys the post-reap `-ESRCH` reply off sticky per-domain `mem_lending_had_window(d)` ..." | kept as documented behaviour (below); the orchestrator read the code: existing ordinary servers are unaffected |

## Documented behaviour and open risks

**Documented behaviour** (round-3 review, MINOR, kept): after a dying domain's lending teardown, destroying an IOREQ Server id that no longer exists returns `-ESRCH` instead of `-ENOENT` if the domain had a lending window. Ordinary servers that exist, and domains that never had a window, get what stock Xen returns (handoff, GR9 (`receipt.tar.xz: HANDOFF.md`, section "GR9 closed: F5, R1 and the size query scoped to lending (orchestrator decision)")).

Open risks, from the handoff (round 3 (`receipt.tar.xz: HANDOFF.md`, section "Not done, open risks (round 3)"), round 2 (`receipt.tar.xz: HANDOFF.md`, section "Not covered, open risks (round 2)"), round 1 (`receipt.tar.xz: HANDOFF.md`, section "Open risks")):

- A target or policy change made after a window exists is not re-checked: a later `XEN_DOMCTL_set_target`, FLASK relabel, boolean change or policy load can create the relation that window setup refuses (lane review GE3, kept). The same mutual-pause hazard exists upstream for ordinary IOREQ Servers.
- With lending compiled out, 33 functions still differ in code from staging outside GR9's paths (`r3/lending-off-vs-staging.txt` (`receipt.tar.xz: evidence/r3/lending-off-vs-staging.txt`)).
- A borrower that destroys its own lender relies on the destroy domctl holding the borrower's `hypercall_deadlock_mutex`; debug builds assert it. A future caller outside a domctl would need `domain_pause_except_self()`.
- Windows over the default xAPIC page are refused even for a borrower that moved its APIC away for good. Qubes windows sit above guest RAM, far from that page.
- The `COST.` group counts the NPT path only; EPT runs the same loop but is not counted.
- A vCPU whose retried access succeeded, and which later faults in that range after the window has gone, is crashed (round 2, R3). Closing this exactly needs the retried instruction to be seen retiring.
- While the borrower starts dying, acquire, set state, window registration and `XENMAPSPACE_lend` can pass their unlocked dying check and then return `-ENOENT` or `-EBUSY` instead of `-ESRCH`, or lend into a window that Xen's teardown revokes. Nothing is leaked (round 2, GR6).
- For 32-bit PV callers, a failure of the last copy to the guest after the page was marked acquired is not covered (round 2, R4). 32-bit PV lenders are not a target.
- `p2m_add_foreign()`'s recheck is not exercised (round 2).
- Lookups are masked after the first read in `p2m_get_gfn_type_access()`; the two re-reads are safe only because a fork or a sharing domain cannot be a borrower (round 1).
- When the lender dies, the window is torn down and requests in flight fail, but the private server object stays until the borrower dies (round 1).
- The log-dirty, sharing and paging checks are not atomic with window setup; that combination is not exercised (round 1).
- A machine check on a lent frame is handled for the lender; the borrower's entry stays until revoke or teardown. Not tested (round 1).
- Save, restore and migration of a borrower are not designed for (round 1).
- `CONFIG_TRACEBUFFER`: the lending trace points (patch 0008) need it. Upstream's default turns it on, and so do this series' harness builds and the lab's R4.3 Xen packages (the R4.3 packaging lane's handoff; they are published with the R4.3 packages). Qubes' R4.3 Xen configuration leaves it off. On the bare-metal candidate, built with Qubes' configuration, `xentrace` failed with `ENOSYS`, so every Xen-trace check of the S05-S10 dry run failed ([diag5](../../evidence/bare-metal-diagnostics-20261210/README.md), DIAGNOSTIC, NOT EVIDENCE). The lending code itself does not depend on it.
- `CONFIG_MEM_LENDING` defaults to `y` in this lab; upstream will likely want `n` or `EXPERT`. FLASK policies without `hvm:lend` deny lending (round 1).

## R4.3 backport

The lab's Qubes R4.3 Xen packages carry this series as a backport to Qubes' Xen 4.19.6: [`patches/qubes-vmm-xen-r4.3/`](patches/qubes-vmm-xen-r4.3/), 12 patches named for their spec entries in qubes-vmm-xen (`Patch1300`-`Patch1308` and `Patch1310`-`Patch1312`), with [`SHA256SUMS`](patches/qubes-vmm-xen-r4.3/SHA256SUMS). The r43-xen lane made them in its round 2. Its handoff is `receipt.tar.xz: r43/HANDOFF.md`.

**Base.** qubes-vmm-xen tag `v4.19.6-7` (`9a0e6ec386ae`), the stock R4.3 package. Its `%prep` applies Qubes' 80 patches to Xen's tag `RELEASE-4.19.6` (`54ee7c511ae7`). The 12 patches follow Qubes' `Patch1202` in the spec, so rpmbuild applies them last.

**How it differs from round 3, and why.** Where Xen 4.19.6 differs from staging, the patches differ from round 3. Each change is named in its commit message and in the lane's handoff (sections "Adaptations" and "How the round-3 delta was ported").

- `1300` and `1305` are round 3's `0001` and `0006` unchanged. `1302` differs only in 4.19's context lines.
- `1301`: 4.19 has no list of XSM hooks to extend, so the hook is an explicit `struct xsm_ops` field with an inline wrapper, a `cf_check` dummy, and entries in the dummy and FLASK ops tables.
- `1303`: `MEM_LENDING` moves to 4.19's `arch/x86/Kconfig`, and `mem_lending.c` includes `asm/mem_paging.h`, where 4.19 keeps `mem_paging_enabled()`.
- `1306`: staging's `domain_shutting_down()` does not exist in 4.19, so the fault path reads `is_shutting_down`, which 4.19 sets and clears at the same points. The `CHANGELOG.md` entry is left out.
- `1304` and `1307` still carry round 1's first fix for the NPT flush, an explicit flush and its trace point. `1308` replaces it, so the commits in between were not built one by one.
- `1308` is new. Xen 4.19's NPT page tables flush the TLB each time a present entry is replaced, while staging defers the flush. Without a change, a revoke issued up to 257 flushes per 256-frame chunk. `1308` gives NPT staging's `tlb_flush` hook and defers only the revoke's own clears of lent entries, to one flush per chunk. That flush runs with the p2m lock held and before any reference is put, the XSA-535 order. Every other NPT change still flushes at once. In the final tree, `mem_lending.c` differs from round 3 in 3 lines: the include above and the two lines that mark a revoke in progress.
- `1310`-`1312` are the libxl series of [`xen-pvh-layout/staging/`](../xen-pvh-layout/staging/). `1310` and `1311` are unchanged. `1312` is staging's `0003` with the same change lines and commit message. Since 2026-12-11 it is the [PF-1b](../xen-pvh-layout/staging/README.md#pf-1b-the-windows-page-tables-in-the-paging-pool) version, commit `78d40915d115889deda96a3893fe4aab448458a6`, SHA-256 `8410c9ba2def68fe473a827117cae74139db95e61552f7547f967846bcb4b2b5`. The published r9 packages were built from the earlier `1312`.

| Check | Result | Evidence |
|---|---|---|
| The port against round 3 | `git range-diff` shows `=` for `1300`, `1305` and the three libxl patches; 35 files have round 3's changed lines exactly, and the other 13 differ only by the changes above | `receipt.tar.xz: r43/HANDOFF.md`, section "Verifications" |
| Builds | all 6 hypervisor configurations, Qubes' own among them, with lending on and off: exit 0, no new warning against stock 4.19.6-7 | the same |
| PF-1b's `1312` (2026-12-11) | PF-1b's harness on R4.3's libxl: the published `1312` fails 11 of 506 checks, in the 9 window scenarios; PF-1b's `1312` passes 506 of 506 | [`evidence/r43-pf1b/`](evidence/r43-pf1b/) |
| Harness: the real hypervisor objects among test doubles, in a KVM guest, not a Xen boot | 700 checks with debug=y, 662 with debug=n and 703 with the full config, 0 failing; 1 TLB flush per revoke chunk on NPT and on EPT, where round 1's objects gave 2, 3 and 257 | the same |
| Lending compiled out | every request a stock device model can make gets stock 4.19.6-7's result: 332 checks identical | the same, section "Lending compiled out" |
| Mutants | 20 mutants in two seeds: 39 of 40 runs killed by a named check, none by a crash; the 40th is equivalent, its `ASSERT` compiled out | the same |
| Package | rpmbuild's log names each of the 12 files, and the package's patch files equal the export (`cmp`) | [`evidence/r43/package-contents-check.txt`](evidence/r43/package-contents-check.txt) |
| Applies to its base (this publication) | the stock `%prep` tree, rebuilt from public sources, takes all 12 with `patch -p1 --fuzz=0`, and `git am` gives the same tree; a `1303` with one changed context line is refused | [`evidence/r43/apply-xen.txt`](evidence/r43/apply-xen.txt) |
| The shipped files (this publication) | the 320 xen-debugsource files that exist in the tree, and xen-devel's lending headers, equal the base plus the 12 patches; against the base alone, 8 of those files and the headers differ | the same |

**Reviews.** Both ran on the direct Gemini route (`google/gemini-4-carbon`). `receipt.tar.xz: r43/review-ledger-excerpt.md` has the ledger's rows.

| Round | Task | Scope | Verdict | Findings | Outcome |
|---|---|---|---|---|---|
| R1, lane | `st_01a25add` | round 1 of the backport (`958abd9395cb`) and its 4.19 changes | no BLOCKER or MAJOR | 2 MINOR, both pre-existing and reached by lending paths: stock 4.19.6-7's `ioreq_server_init()` keeps the emulator's domain reference when a rangeset allocation fails; Qubes patch 1200's `XENMEM_get_mfn_from_pfn` keeps the p2m lock on a GFN without a frame | follow-ups for upstream and Qubes, in the lane's handoff; reviewed again after the round-3 delta |
| R2 | `st_01a25b78` | round 2 (`6044524eb5`), with `1308` | ACCEPT | 1 MINOR: round 3's documented behaviour, carried as it is (`-ESRCH` for a gone server ID on a dying domain with lending history; see [Documented behaviour and open risks](#documented-behaviour-and-open-risks)) | final for the virtgpulab2 build |
| PF-1 | `st_01a26547` | `1312` `5078d932`, with staging `0003` | REJECT | 4: 1 BLOCKER, 1 MAJOR, 2 MINOR, all confirmed | replaced by PF-1b ([staging reviews](../xen-pvh-layout/staging/README.md#reviews)) |
| PF-1b | `st_01a26588` | `1312` `78d40915`, with staging `0003` | ACCEPT | 0 | the published `1312`; r9's packages predate it |
| Fable | - | - | incomplete | the Fable review of this subject was stopped by a provider safeguard; not relaunched, not reworded; none was launched for the backport | - |

**The shipped package.** Update r8 of the lab packages (bundle `virtgpu-lab-inputs-r8-20261210T134002Z.tar`, SHA-256 `efcf2b0e9ca7146f650e9ab73bfa8c81b664f103d42a9c77702593dcc4b8f115`) ships `xen-hypervisor-2001:4.19.6-7.virtgpulab3.fc41`, Xen build ID `70f66f72714ccc0eee18e502dd4445450da07ba3`. It is the reviewed R2 series, rebuilt with one lab change, `CONFIG_TRACEBUFFER=y` (see the limits below). The rebuild kept qubes-vmm-xen's base `33b319846be1` and the backport head `6044524eb54b` of round 2, which was built as virtgpulab2 with build ID `9162e7093139c5d784228022ffe2928ccb5edcc4`; the orchestrator's record of the rebuild is quoted at the top of [`evidence/r43/virtgpulab2-vs-virtgpulab3.txt`](evidence/r43/virtgpulab2-vs-virtgpulab3.txt). The two signed bundles agree with it:

- The shipped hypervisor's config differs in one setting: virtgpulab3 has `CONFIG_TRACEBUFFER=y`, which virtgpulab2 and Qubes' own config at `v4.19.6-7` leave unset.
- The debug hypervisor's config is the same in both builds and has `CONFIG_MEM_LENDING=y`. Its code is the same in all 4672 functions, and its data differs only in the 13 bytes of the build date and time.
- libxenlight, libxenctrl and libxenguest differ only in their build ID and debug-link sections, and all 340 files of xen-debugsource are the same.
- virtgpulab2's hypervisor, its symbol file and libxenlight equal the lane's records.

**Provenance.** The 12 files are the lane's export, byte for byte. Each SHA-256 equals the lane's handoff table and its `series-sha256.txt`, and the lane's package check found the package's patch files equal to the export ([`evidence/r43/package-contents-check.txt`](evidence/r43/package-contents-check.txt)). A copy with one changed byte fails the same comparison ([`evidence/r43/provenance-xen.txt`](evidence/r43/provenance-xen.txt)).

**What this does not show.** The lane's checks run the real hypervisor objects among test doubles, as a process and in a KVM guest; none of them boots these packages on Qubes. S07's timing (a 1 GiB sweep within 5 s) is not measured: the lane counts flushes, it does not time them. `1308` is code that upstream does not have, and only the lane's checks and the R2 review have seen it. The shipped hypervisor has one lab deviation from Qubes' configuration: `CONFIG_TRACEBUFFER=y`, which the acceptance harness's xentrace checks (S05-S10) need. Qubes' R4.3 config leaves it unset, and the lending code does not need it.

## S10: a domU lender, and domain ID reuse

S10 is the acceptance case for lender death and domain ID reuse. On Qubes the lender is the GPU frontend in dom0, which cannot die alone, so S10's lender-death part uses a throwaway PVH qube as the lender. These notes come from the s10-lender lane (`receipt.tar.xz: s10-lender/HANDOFF.md`) and its nested runs. The plan that applies them to S10 (its amendments A34 and A35) is not published. Nothing here is acceptance evidence for S10.

**The mechanism.** A PVH qube can lend its own RAM to another PVH qube once dom0 sets the lender's Xen `target` to the borrower with `XEN_DOMCTL_set_target` (`xc_domain_set_target`), as libxl does for device-model stubdomains. The R4.3 lending packages did this in the nested lab with no further change: Xen 4.19.6-7.virtgpulab2, and the dom0 and VM kernels 7.3.7-1.qubes.virtgpulab3. No Qubes or `xl` command sets a target for a running qube, so the lane's dom0 helper `s10-domctl set-target LENDER BORROWER` does it.

**Its authority.** `set_target` gives the lender a device model's authority over the borrower: every lending check (`XSM_DM_PRIV`) passes, and so do Xen's checks for mapping any of the borrower's memory (`XSM_TARGET`). Xen sets it once, cannot undo it, and keeps a reference on the borrower until the lender is destroyed. So S10 may set it only between two throwaway qubes that the case creates and destroys. The plan requires a helper built with the set-target operation only, which reads both domains' names from XenStore just before the call and refuses unless they are the case's own lender and borrower (review findings F1 and F5).

| Check | Result | Evidence |
|---|---|---|
| A PVH qube lends on the R4.3 binaries (r16-rpm) | `SET_TARGET lender=1 target=2`; in the lender `RESTRICT dom=2 result=ok`, `OPEN dom=2 first_gfn=0x100000 nr=512 result=ok`, `SLOT op=add slot=1 gfn=0x100000 nr=128 prot=rw result=ok`; the borrower read the pages back: `CHECK first=0 pages=64 gen=1 bad=0` | `receipt.tar.xz: s10-lender/records/r16-rpm/dom0-out/steps.jsonl` |
| Lender death with a fault that the lender had claimed (r8-rpm) | the lender was destroyed while the borrower waited; Xen logged `lender replied 0x2, crashing domain` and crashed the borrower | [`serial-excerpt.log`](evidence/s10-lender/records/r8-rpm/serial-excerpt.log) |
| Lender death, then the borrower's next access (r16-rpm) | with the lender destroyed, free memory was 4141 MB: the 4543 MB baseline less the live 400 MB borrower, so the dead lender kept no RAM. The borrower's next access logged `retried after its window went, crashing domain`. At the end 0 domains were dying and 4543 MB were free | [`xl-dmesg.txt`](evidence/s10-lender/records/r16-rpm/dom0-out/xl-dmesg.txt), `receipt.tar.xz: s10-lender/records/r16-rpm/dom0-out/run.log` |
| Domain ID reuse on the upstream staging series (r19-staging; not R4.3) | the sequence below | [`run.log`](evidence/s10-lender/records/r19-staging/dom0-out/run.log), [`dom0-stale-probe.log`](evidence/s10-lender/records/r19-staging/dom0-out/consoles/dom0-stale-probe.log) |

**Reuse (r19-staging).** The borrower `s10-b-reuse` (domid 3) got 16 pages from dom0's lending probe P1 (`CHECK first=0 pages=16 gen=1 bad=0`). It was destroyed while P1's lending descriptor was still open, and the helper's request for domid 3 failed with `File exists`. P1's stale commands on the dead window: `slot-del` ok, `slot-add` `ESRCH`, and its foreign map `frame_err=-22`. `close-lending` released the ID (`old-xid-released`). The helper then created domid 3 again (`CREATED domid=3 want=3 name=s10-b-reuse`), a fresh probe lent to it (`CHECK first=0 pages=16 gen=3 bad=0`), P1's lending commands failed with `EBADF`, and the new instance's data stayed intact. At the end 0 domains were dying and 4543 MB were free. On the R4.3 target, reuse is not applicable: patch 1011 refuses a named domain ID and never hands out an ID twice in one boot, so S10 runs no reuse probe there.

**Correction (borrowers with more than one vCPU).** The lane's results show the borrower crashing at its next access after lender death (r8-rpm, r16-rpm), and its handoff sums lender death up that way: "any later access by a vCPU that used the window also crashes the borrower with a logged reason" (`receipt.tar.xz: s10-lender/HANDOFF.md`, section "Result"). That holds in the lab, where every guest had one pinned vCPU, which had faulted in the window. Xen's crash-on-retry mark is per vCPU (review finding F4, and the handoff's own section "What Xen does when the lender dies"): a vCPU with a pending or retried lending fault crashes the borrower with a logged reason, but another vCPU that later touches the former window's addresses reads all ones and its writes are dropped, as for any address with nothing behind it. So a 2-vCPU borrower's other vCPU reads all ones after lender death instead of crashing. No lent data is reachable either way. The plan for S10 on the target checks both on a 2-vCPU borrower, one access pinned to the vCPU that faulted and one to another vCPU, and fails on any lent data read back, a lent page left mapped, a hang or a vCPU left paused. The handoff in the receipt is unchanged.

**Known limitation: a restricted privcmd descriptor is bound to a domain ID number.** A privcmd descriptor restricted with `IOCTL_PRIVCMD_RESTRICT` names a domain ID, not a domain instance. In r19-staging, the old instance's restricted descriptor passed that check against the reused domid 3: its foreign map returned rc=0, with `frame_err=-22` for the old window's address, which is not RAM in the new instance (`receipt.tar.xz: s10-lender/records/r19-staging/dom0-out/steps.jsonl`, lines 66 and 86). A map of the new instance's ordinary RAM was not tried. This is upstream privcmd's behaviour, shared by every device model, not introduced by the lending series (review finding F3). Qubes R4.3 never reuses a domain ID within a boot (patch 1011), and the frontend's descriptors end with its domain. S10's reuse verdict covers lending handles only (lending descriptors, windows and slots) and claims nothing about other descriptors.

| Review | Task | Verdict | Findings | Where they went |
|---|---|---|---|---|
| Gemini, direct route (`google/gemini-4-carbon`) | `st_01a25f42` | ACCEPT-WITH-FIXES | F1 BLOCKER: the target's helper was not a set-target-only build and did not check the domains' names; F2 BLOCKER: the lab-test kernel package can switch the default VM kernel during its install; F3 MAJOR: r19-staging shows that a lending descriptor holds the old domain, not that a restricted privcmd descriptor cannot reach a reused ID; F4 MAJOR: the crash-on-retry mark is per vCPU; F5 MINOR: document set-target's authority; F6 MINOR: the verifier must also read the reason lines kept only in `serial.log` | F1, F2 and F6: S10's plan; F3: the known limitation above; F4: the correction above; F5: "Its authority" above ([copy](evidence/s10-lender/review-series-s10-lender.md)) |
| Fable | - | incomplete | - | not launched, since the provider stopped earlier reviews of this subject |

## Outside the GPU path: a domctl lock leak in Qubes Xen patch 1011

Found while building S10's test. It is not part of the lending series: it is a proposed fix for Qubes' own Xen package.

**What breaks.** Qubes' Xen patch 1011 (qubes-vmm-xen `v4.19.6-7`) makes Xen refuse a domain ID that the caller names, and hand out each automatic ID only once per boot. Its three refusals in `XEN_DOMCTL_createdomain` return while Xen still holds the domctl lock. After one refused request, dom0 can no longer create, pause, unpause or destroy any domain until the host restarts.

**Why.** `do_domctl` takes the lock at R4.3's `xen/common/domctl.c:572` and releases it after the switch, at line 955. Patch 1011's `return -EINVAL` (the caller named an ID), `return -ENOMEM` (the IDs are used up) and `return -EEXIST` (the next ID is still in use) skip that release, so every later domctl fails to take the lock and is retried forever.

**Who can reach it.** Only the control domain: `do_domctl` checks `xsm_domctl` at line 568, before it takes the lock, and Qubes builds Xen without XSM, where creating a domain is for the control domain only. The `-EINVAL` refusal needs a tool that names a domain ID, which Qubes' toolstack never does. The `-ENOMEM` refusal needs none: automatic IDs run from 1 to 32751, so on a host that starts that many qubes and disposables in one boot, the next creation takes it. Patch 1011's counter does not produce the `-EEXIST` case. This is a robustness bug, outside the Qubes threat model.

**The fix.** [`patches/qubes-vmm-xen/0001-Release-the-domctl-lock-when-createdomain-refuses-a-domid.patch`](patches/qubes-vmm-xen/0001-Release-the-domctl-lock-when-createdomain-refuses-a-domid.patch), on qubes-vmm-xen `v4.19.6-7`, rewrites the one hunk of patch 1011 so that each refusal sets the error and leaves the switch, where the lock is released. The regenerated patch 1011 keeps its original author, date and subject. Its sum is in [`patches/qubes-vmm-xen/SHA256SUMS`](patches/qubes-vmm-xen/SHA256SUMS).

| Check | Result | Evidence |
|---|---|---|
| The package's patch series with the fix | all 80 patches apply with fuzz 0; the resulting `xen/common/domctl.c` is the file that r22-fix built and ran; early returns left in the `createdomain` case: 0, against 3 in the shipped tree | [`vmmxen-patch.log`](evidence/s10-lender/vmm-xen-1011/vmmxen-patch.log) |
| Before: the shipped R4.3 hypervisor (r20-rpm) | `xl pause && xl unpause` returned 0; then the helper's request for a named ID was refused (`CREATE_FAILED want=1`, `Invalid argument`), and the next `xl pause` had not returned after 60.3 s | [`steps.jsonl`](evidence/s10-lender/records/r20-rpm/dom0-out/steps.jsonl), lines 13-15 |
| Before: the same hypervisor (r18-rpm) | after a refused request (`CREATE_FAILED want=2`) the serial log ends: the next command, an `xl destroy` (as the lane's handoff says), never logged a result, and the host stopped the VM with signal 15 (the run went from 08:53:19Z to 09:02:44Z) | [`serial-excerpt.log`](evidence/s10-lender/records/r18-rpm/serial-excerpt.log), [`host.log`](evidence/s10-lender/records/r18-rpm/host.log) |
| After: the same tree with the fix (r22-fix) | the refusal is unchanged (`Invalid argument`); the next `xl pause` returned 0 after 1.0 s, and `xl unpause; xl destroy` returned 0 | [`steps.jsonl`](evidence/s10-lender/records/r22-fix/dom0-out/steps.jsonl), lines 14-16 |
| Control: upstream Xen staging with the lending series (r21-staging) | after a refused request (`CREATE_FAILED want=1`), the next `xl pause` returned 0 after 1.0 s | `receipt.tar.xz: s10-lender/records/r21-staging/dom0-out/steps.jsonl` |

r18-rpm and r20-rpm ran the R4.3 package's hypervisor unchanged (sha256 `844e7599bfb4633764e4bc366d9174d9182965a8a5f71cb3ca39a563a8cdb8c4`), and r22-fix ran the same tree with the fix, built with Qubes' configuration (sha256 `ab5b145d74a549382889101c57b6d60706230b9bffce3a90a38a56347fa8a836`); each run's `host.log` names its hypervisor ([r18-rpm](evidence/s10-lender/records/r18-rpm/host.log), [r20-rpm](evidence/s10-lender/records/r20-rpm/host.log), [r22-fix](evidence/s10-lender/records/r22-fix/host.log)). The source pins are in [`source-pins.txt`](evidence/s10-lender/source-pins.txt).

| Review | Task | Verdict | Findings on this fix |
|---|---|---|---|
| Gemini, direct route (`google/gemini-4-carbon`), of the s10-lender lane as a whole | `st_01a25f42` | ACCEPT-WITH-FIXES | none: it found that every exit of the `createdomain` case releases the lock, that patch 1011 has no other early return, and that the records above agree ([copy](evidence/s10-lender/review-series-s10-lender.md), "Checked and Found Correct"); its findings F1-F6 concern S10's test |
| Fable | - | incomplete: not launched, since the provider stopped earlier reviews of this subject | - |

## Builds

Built from the final head; the binaries are not published.

| File | SHA-256 | Build ID |
|---|---|---|
| `debug-y/xen.gz` | `a58f7d70a589f86483c647b857c268b0e054a9e0056ece5aa07899cd4c572b8e` | `4f54da2ec60db41a3465a8e233db845324719421` |
| `debug-y/xen-syms` | `476e57ecd055ea01777f62b82308ea469d887da28dc8987ab1db4931681c8aff` | `4f54da2ec60db41a3465a8e233db845324719421` |
| `debug-n/xen.gz` | `bfd61f3ef68ec7cf2e47f69c344a8cf44520628a8f7cb73fcab1ac7c3399b2b0` | `921a830d664534cfc4b166a8cbc8c9d6f6faa5b4` |
| `debug-n/xen-syms` | `3da73bbb9c973072a57635344d85a5bec05c15e60e26c66e7ee87a7ffbe81a93` | `921a830d664534cfc4b166a8cbc8c9d6f6faa5b4` |

All sums and build IDs: `receipt.tar.xz: evidence/art-SHA256SUMS-and-build-ids.txt`.

## Reproduce

```sh
git clone https://github.com/xen-project/xen.git
cd xen
git checkout 2886b63d36d2f51884bd70c3d6af10740657988f
git am ../components/xen-lending/patches/000[1-8]-*.patch
B=$PWD/../build-y && mkdir -p "$B"
printf 'CONFIG_DEBUG=y\n' > "$B/.config"
make -C xen O="$B" olddefconfig
make -C xen O="$B" -j12
```

Then `bash build.sh "$B" - final-y` in `receipt.tar.xz: harness/` builds the harness against that tree's objects and runs it as a process and in the KVM guest, which needs `/dev/kvm`. `receipt.tar.xz: harness/build.sh` sets `L` to the lane's directory on its line 7 and writes into `$L/work/tests/harness/out-<label>`: copy `receipt.tar.xz: harness/` to `<dir>/work/tests/harness/` and set `L=<dir>` first.

## Files

- [`patches/`](patches/): the cover letter and patches 0001-0008 from `git format-patch`, with the lane's [`series-sha256.txt`](patches/series-sha256.txt).
- `receipt.tar.xz: harness/`: the harness sources, the handoff's `work/tests/harness/`. Their version `363227f126c24718` (the first 16 hex digits of the sha256 over the sources, printed in every harness log) is the same for the published files.
- [`evidence/`](evidence/) and `receipt.tar.xz: evidence/`: the lane's round-3 records at the lane's own paths, so each of the handoff's `evidence/...` paths resolves in one of the two: `r3/` (harness logs of the final head and of the failing controls, mutant tables, status files), `layout-r3/`, `build/` (warning lists, status files, per-commit builds), `trace/trace-decode.log`, `tools/tools-lending.log` and `series-apply.log`; `art-SHA256SUMS-and-build-ids.txt` is the lane's `art/SHA256SUMS-and-build-ids.txt`. Only records that the results cite stay in `evidence/`; the larger ones, such as the full harness logs, are in the receipt. The orchestrator's check is in `receipt.tar.xz: evidence/orchestrator/`.
- Made by the publication pass: [`evidence/harness-check-counts.txt`](evidence/harness-check-counts.txt) and `receipt.tar.xz: evidence/reviews/review-ledger-excerpt.md`.
- [`patches/qubes-vmm-xen/`](patches/qubes-vmm-xen/): the proposed fix for Qubes Xen patch 1011 (outside the GPU path). [`evidence/s10-lender/`](evidence/s10-lender/): the s10-lender lane's records that the sections on S10 and on patch 1011 cite, at the lane's paths, with two marked excerpts of serial logs, the review copy and `source-pins.txt` (made by the publication pass); the lane's other records are in `receipt.tar.xz: s10-lender/`.
- [`patches/qubes-vmm-xen-r4.3/`](patches/qubes-vmm-xen-r4.3/) and [`evidence/r43/`](evidence/r43/): the R4.3 backport and the records that its section cites. `receipt.tar.xz: r43/HANDOFF.md`: the r43-xen lane's handoff; the receipt's `r43/` also has the ledger rows of its reviews and this publication's scripts with their full output.
- Left out: the lane's `evidence/layout/`, which another lane's rerun overwrote (its `CORRECTION.txt` says so); round 3's layout result is [`evidence/layout-r3/`](evidence/layout-r3/).
- Also left out: the per-mutant diffs and logs, the full build logs, the nested timing runs and every binary. [`SHA256SUMS`](SHA256SUMS) lists every file here except this README, and `receipt.SHA256SUMS` every member of the receipt.

## Source pins

| | |
|---|---|
| Xen | staging `2886b63d36d2f51884bd70c3d6af10740657988f` (https://github.com/xen-project/xen, committed 2026-12-08, read 2026-12-09) |
| Series, round 3 | `bb62c783bc07bae17ea69d4dec79bb3787d1d4e0` (patch 1), `7446cc64764a1554d22fe5f3e8e3ad67e314e61e` (2), `996dde13637952ba96e533d36fd54fe21f04f28b` (3), `8e99f83a80f9eaeeb7f5218031299486adf7b45b` (4), `788620051fa2edbfb5d6828e82d8b230608a464f` (5), `37476d5802f3c78531ca7d52c032410757725fd3` (6), `52844f6a1fca77a57d987a040de022d3ea7bc89b` (7), `4de49e4944dc9d17f983ae4d2c7702280830f449` (8); branch `lending` in the lane's clone, not pushed; read 2026-12-09 |
| Round 2 | `6f214c921f09e14b8f42fd46215a6937b4def263` (branch `lending-r2`, not published) |
| Patch SHA-256 | [`patches/series-sha256.txt`](patches/series-sha256.txt) |
| Patch 1011 fix (proposed) | qubes-vmm-xen tag `v4.19.6-7` = `9a0e6ec386ae5e0960a63c665147bf8c67abe0b7` (https://github.com/QubesOS/qubes-vmm-xen, read 2026-12-10); fix `57a350a867572f3f775fae1041598ed1d30b1031` in the s10-lender lane's clone, not pushed ([`evidence/s10-lender/source-pins.txt`](evidence/s10-lender/source-pins.txt)) |
| R4.3 backport | qubes-vmm-xen tag `v4.19.6-7` = `9a0e6ec386ae5e0960a63c665147bf8c67abe0b7` (https://github.com/QubesOS/qubes-vmm-xen) and Xen tag `RELEASE-4.19.6` = `54ee7c511ae7f5cac195cce271564a1a339ae99a` (https://xenbits.xenproject.org/git-http/xen.git), read 2026-12-10; the lane's base `cc6c7ba24b54d65f8bd3bec23cbd68d953694343`, its head `6044524eb54b78c99b57702a3ee22f675b8f8f97` and qubes-vmm-xen commit `33b319846be14a5eeb9a2bc484091a9c47e1bf0e`, on the build host, not pushed |
| R4.3 patch SHA-256 | [`patches/qubes-vmm-xen-r4.3/SHA256SUMS`](patches/qubes-vmm-xen-r4.3/SHA256SUMS) |

## Receipt

[`receipt.tar.xz`](receipt.tar.xz) is optional and not needed for review. It holds the lane's handoff (`HANDOFF.md`); the harness sources (`harness/`); the full harness logs; the review and the orchestrator's check; and the other records of the build, layout and round-3 runs, each at its lane path. A file cited as `receipt.tar.xz: <path>` is the member at `<path>`. `SHA256SUMS` lists the receipt, and `receipt.SHA256SUMS` lists every member with its SHA-256. To unpack and check it:

The s10-lender lane's records are under `s10-lender/`: its `HANDOFF.md`, the lab scripts, the full serial logs and the runs that the sections above do not cite. `s10-lender/NOT-IN-RECEIPT.txt` lists the files published outside the receipt and names the lane's two helper binaries by SHA-256.

The R4.3 backport's records are under `r43/`: the r43-xen lane's handoff as a marked copy (`HANDOFF.md`), the ledger rows of its two reviews (`review-ledger-excerpt.md`), and this publication's scripts with their full output (`tools/`, `pkgcheck9.out`).

```sh
sha256sum -c SHA256SUMS
mkdir receipt && tar -xJf receipt.tar.xz -C receipt
(cd receipt && sha256sum -c ../receipt.SHA256SUMS)
```
