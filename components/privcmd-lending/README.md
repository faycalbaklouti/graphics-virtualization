# Linux privcmd: memory lending (round 4)

**Outcome:** three patches on Linux master `b83b037f` (7.4-rc6) let a dom0 process lend memory that the kernel may move or free, such as a memfd or the CPU mapping of a device buffer, to a Xen guest without pinning it. Round 4 is the final round. It changes only the KUnit test: patches 1 and 2 are byte-identical to round 3, and the shipped code is unchanged. The series was built and tested **without a hypervisor**: KUnit runs the real driver with test doubles for every hypercall, and 25 of 25 tests pass. Round 3's code, which round 4 ships unchanged, also ran in nested Xen inside KVM with the Xen lending series round 3, except for the one failure path that round 3 changed. The last independent review (Gemini, direct route) accepted round 3 with one minor open risk; round 4 had no review of its own. Nothing here ran in Qubes or on bare metal.

The lane's handoff (`receipt.tar.xz: HANDOFF.md`) has every check with its command line; its newest section, Round 4 (`receipt.tar.xz: HANDOFF.md`, section "Round 4 (2026-12-09)"), comes first. The patches are in [`patches/`](patches/) (round 3's in `receipt.tar.xz: patches-round3/`), the files that the round-4 results cite in [`evidence/`](evidence/), and round 4's scripts in `receipt.tar.xz: scratch/`.

## Round 4: the test fix

- **What changed.** Only the KUnit test patch, `0003`. At its end, `lend_test_pfnmap_admission()` now unmaps its two special mappings with `vm_munmap()`: 1 file changed, 7 insertions, in `drivers/xen/privcmd-lend-test.c` ([orchestrator's check](evidence/orchestrator/verify-privcmd-r4.out)). Patches `0001` and `0002` are byte-identical to round 3 ([`export.log`](evidence/r4/export.log)).
- **Why.** The two special mappings use a descriptor inside the test's device structure, which KUnit frees at cleanup. KUnit could free it before the test thread's address space was torn down, and closing the mappings then read freed memory. On 1 of 26 plain boots of the merged gntdev and privcmd KUnit suite, KASAN reported a slab-use-after-free in `special_mapping_close` on that object. The R4.3 kernel lane saw it; the handoff (`receipt.tar.xz: HANDOFF.md`, section "Round 4 (2026-12-09)") quotes the finding, and that lane's own records are not published yet. A lab-only harness that forces this order made KASAN report it on every boot of round 3: 5 of 5.
- **After the fix.** Under the same harness, round 4 gave no report on any of its 5 boots: 0 of 5. Its 20 plain boots gave none either. Round 4 without the two `vm_munmap()` calls gave the report again on all 5 boots.
- **The shipped code is unchanged.** `drivers/xen/` built with the dom0 kernel's config for round 3 and for round 4 gives 58 objects, all identical after `objcopy --strip-debug` ([`art-objects-compare.txt`](evidence/r4/art-objects-compare.txt), [`art-objects-verify.txt`](evidence/r4/art-objects-verify.txt)). The kernel under [Builds](#builds), built from round 3, therefore carries round 4's shipped code.

## What the series does

| Patch | Subject | Adds |
|---|---|---|
| [`0001`](patches/0001-xen-add-memory-lending-interface-definitions.patch) | xen: add memory lending interface definitions | Xen's draft lending interface in Linux's copy of the Xen headers: the lending flag of `XEN_DMOP_create_ioreq_server`, the window range type `XEN_DMOP_IO_RANGE_LEND`, `XENMAPSPACE_lend` with its `XEN_LEND_F_*` flags, `XEN_DMOP_lend_revoke`, and `IOREQ_TYPE_FAULT` with the replies `IOREQ_FAULT_INVALID`, `IOREQ_FAULT_RETRY` and `IOREQ_FAULT_FAIL`. Xen has not allocated these numbers. |
| [`0002`](patches/0002-xen-privcmd-add-memory-lending.patch) | xen/privcmd: add memory lending | the two ioctls below, the fault and revoke paths, and tracepoints |
| [`0003`](patches/0003-xen-privcmd-add-KUnit-tests-for-memory-lending.patch) | xen/privcmd: add KUnit tests for memory lending | 25 KUnit tests and the static-stub hooks they use |

How lending works, as the message of patch 2 states it:

- **Lending window.** `IOCTL_PRIVCMD_LEND_OPEN`, on a privcmd file restricted to one guest, creates a memory-lending IOREQ server for that guest, maps the server's ioreq page into the kernel only, binds the event channels that Xen wrote into the page, registers the window and enables the server last. It returns a new close-on-exec file. A disabled server gets no request.
- **Slots.** `IOCTL_PRIVCMD_LEND_SLOT` on that file adds or deletes a slot. A slot backs frames of the window with the caller's pages of one shared shmem or memfd mapping, or of one shared `VM_PFNMAP` mapping of a device file. The first slot binds the file to the caller's address space.
- **Faults resolved without pins.** When the guest touches a frame of the window that is not lent, Xen sends a fault request. A work item finds the slot in a maple tree in RCU mode and resolves the frame with `hmm_range_fault()` for shmem, or with `follow_pfnmap_start()` and `fixup_user_fault()` for a `VM_PFNMAP` mapping. It lends the frame under the slot mutex, and only if `mmu_interval_read_retry()` shows that no invalidation ran since the resolution started. No page reference or pin is taken. A read fault lends the frame read-only, so the first write faults again and dirties the page.
- **Revoke from the MMU notifier.** The slot's `mmu_interval_notifier` takes the same mutex and revokes the lent frames of the invalidated range with `XEN_DMOP_lend_revoke`, in batches of at most 256 frames, before it returns. A non-blockable invalidation returns false without side effects unless the mutex is free and one batch is enough.
- **Failure policy.** A fault that cannot be resolved is answered `IOREQ_FAULT_FAIL`, on which Xen crashes the guest. If Xen fails to revoke a frame, the guest is crashed too. Xen fails a revocation with `-ESRCH` only once it has torn down the window of a dying guest itself, which ends the window.
- **Cache types and PV.** RAM and MMIO are lent with the cache type of the mapping: write-back, write-combining or uncached. Write-through and write-protected mappings are refused. In a PV dom0 a RAM page is lent by its machine frame from the p2m and an identity-mapped (MMIO) frame as it is; foreign and invalid frames are refused.
- **Tracepoints** for windows, faults, resolutions (with the reason for a refused frame), replies, invalidations and revocations.

## Interface

UAPI, `include/uapi/xen/privcmd.h` (patch 2):

```c
struct privcmd_lend_open {
	domid_t dom;
	__u16 flags;
	__u32 reserved;
	__aligned_u64 first_gfn;
	__aligned_u64 nr;
};

/* For privcmd_lend_slot::op */
#define PRIVCMD_LEND_SLOT_ADD		1
#define PRIVCMD_LEND_SLOT_DELETE	2

/* For privcmd_lend_slot::flags */
#define PRIVCMD_LEND_F_WRITE		(1U << 0)

struct privcmd_lend_slot {
	__u32 op;
	__u32 slot;
	__u32 flags;
	__u32 reserved;
	__aligned_u64 gfn;
	__aligned_u64 nr;
	__aligned_u64 userspace_addr;
};

#define IOCTL_PRIVCMD_LEND_OPEN _IOW('P', 11, struct privcmd_lend_open)
#define IOCTL_PRIVCMD_LEND_SLOT _IOW('P', 12, struct privcmd_lend_slot)
```

- `IOCTL_PRIVCMD_LEND_OPEN` returns a new file descriptor for the window of domain `dom`: `nr` frames from guest frame `first_gfn`. The privcmd file must first be restricted to `dom` with `IOCTL_PRIVCMD_RESTRICT`. `flags` and `reserved` must be 0.
- `IOCTL_PRIVCMD_LEND_SLOT` is valid only on that descriptor. `PRIVCMD_LEND_SLOT_ADD` creates slot `slot`, which backs the `nr` window frames at `gfn` with the `nr` pages at `userspace_addr`. Frames are lent read-only unless `flags` contains `PRIVCMD_LEND_F_WRITE`. `PRIVCMD_LEND_SLOT_DELETE` removes the slot; its other fields must be 0.
- The header has 0 changed lines since round 1 (`receipt.tar.xz: evidence/grep-forbidden-apis.txt`), so round 1's layout check still applies: both structs have the same layout for x86_64 and i386 callers, and a copy of the i386 header with `__u64` instead of `__aligned_u64` fails it (`receipt.tar.xz: evidence/uapi-compat-layout.log`).

## Results of round 4 (final head `6a28b5578e0d`)

| Check | Result | Evidence |
|---|---|---|
| KUnit at the final head: `kunit.py run --kunitconfig=drivers/xen --arch=x86_64`, x86_64 QEMU with KVM; `PROVE_LOCKING`, `KASAN`, `UBSAN`, `UBSAN_BOOL` and `DEBUG_ATOMIC_SLEEP` from `drivers/xen/.kunitconfig` | exit 0, 25 of 25, 0 report lines | [`kunit-r4.log`](evidence/r4/kunit-r4.log), [`kunit-r4.raw.log`](evidence/r4/kunit-r4.raw.log), [`kunit-r4-debug-options.txt`](evidence/r4/kunit-r4-debug-options.txt) |
| 20 plain boots of that kernel (`kunit.py exec`) | all 20: exit 0, 25 of 25, 0 report lines, 0 KASAN reports | `receipt.tar.xz: evidence/r4/plain/`, [`summary.tsv`](evidence/r4/summary.tsv) |
| Forced-order harness, round 3 | all 5 boots: one KASAN "slab-use-after-free in special_mapping_close", attributed to `lend_test_pfnmap_admission`; 18 delayed teardowns per boot, so the harness acted. KUnit still reports 25 of 25, because the report comes during the harness's final pause | `receipt.tar.xz: evidence/r4/harness/` `r3-boot-1` to `r3-boot-5`, [`summary.tsv`](evidence/r4/summary.tsv) |
| Forced-order harness, round 4 | all 5 boots: 25 of 25, 0 report lines, 0 KASAN reports, 18 delayed teardowns per boot | `receipt.tar.xz: evidence/r4/harness/` `r4-boot-1` to `r4-boot-5` |
| Mutant: round 4 without the two `vm_munmap()` calls, on the harness kernel | killed on all 5 boots by the named check: each boot has one KASAN report that `kasan-attr.py` attributes to `lend_test_pfnmap_admission`. `kunit.py` exits 0 with 25 of 25 on every boot, so no exit status killed it | `receipt.tar.xz: evidence/r4/mutant-munmap.diff`, `receipt.tar.xz: evidence/r4/harness/` `mut-boot-1` to `mut-boot-5` |
| The attribution check can fail | `receipt.tar.xz: scratch/r4/kasan-attr.py` exits 0 on the natural failure and on a forced-order report, 1 on a clean harness log and on a wrong test name, 2 on an empty log | [`kasan-attr-selftest.txt`](evidence/r4/kasan-attr-selftest.txt) |
| The report pattern matches reports | 15 of 15 report samples match; 0 of 6 banner lines match | [`reports-selftest.txt`](evidence/r4/reports-selftest.txt) |
| The shipped code is unchanged | 58 objects, 0 differ, 0 `objcopy` failures; a control pair of two different objects compares as different | [`art-objects-compare.txt`](evidence/r4/art-objects-compare.txt), [`art-objects-verify.txt`](evidence/r4/art-objects-verify.txt) |
| The exported patches are the tested code | `0001` and `0002` byte-identical to round 3; `git am` of the three patches onto `b83b037f9` gives the tree of the branch (`93bf503999d0`), with the same author and message for every commit | [`export.log`](evidence/r4/export.log) |
| `checkpatch.pl --strict` | the same findings as round 3: 1 error per patch, the missing `Signed-off-by`; 0 errors with `--no-signoff` | [`checkpatch-0001.log`](evidence/r4/checkpatch-0001.log) to [`checkpatch-0003-nosignoff.log`](evidence/r4/checkpatch-0003-nosignoff.log) |
| The orchestrator's own check | patch sums 3 OK; `0001` and `0002` byte-identical to round 3; round 3 to round 4: 1 file changed, 7 insertions; the patches apply and give the lane's tree (`6a28b5578e0d`); the 8 mirrored interface constants are the same in Xen round 3 (`4de49e4944dc`); KUnit 25 of 25 plain and with `slab_debug=P`, 0 console problem lines; the lane's forced-order logs recounted: 5, 0 and 5 reports for round 3, round 4 and the mutant | [`verify-privcmd-r4.out`](evidence/orchestrator/verify-privcmd-r4.out), script `receipt.tar.xz: evidence/orchestrator/verify-privcmd-r4.sh` |

The orchestrator's output ends with three lines about the R4.3 kernel package's copy of patch 3. Those packages are not part of this component; a later pass publishes them.

**The forced-order harness** (`receipt.tar.xz: scratch/r4/setup.sh`; the diffs it applies are `receipt.tar.xz: evidence/r4/harness-linux-r4h-r3.diff`, `-r4.diff` (`receipt.tar.xz: evidence/r4/harness-linux-r4h-r4.diff`) and `-mut.diff` (`receipt.tar.xz: evidence/r4/harness-linux-r4h-mut.diff`)) is lab-only fault injection in throwaway trees, not part of the series. A KUnit test thread that has an mm sleeps 200 ms in `exit_mm()` after KUnit's wait for it has ended and before `mmput()`, so KUnit's cleanup always runs first. KUnit then pauses 3 s before shutdown, so that the delayed teardowns happen while the kernel is up. Each part prints a `lab-harness:` line when it acts.

Not rerun in round 4, because the driver, the headers and the UAPI are byte-identical to round 3: sparse, W=1, the full build, the mirror check and round 3's 19 mutants (handoff, round 4, "Not done, and why"). Their round-3 results follow.

## Results of round 3 (head `de92b31720a6`)

| Check | Result | Evidence |
|---|---|---|
| KUnit: `kunit.py run --kunitconfig=drivers/xen --arch=x86_64`, x86_64 QEMU with KVM; lockdep, KASAN, UBSAN and the atomic-sleep check from `drivers/xen/.kunitconfig` | 25 of 25 pass; no `BUG:`, `WARNING:`, lockdep, KASAN, UBSAN or sleeping-function line | `receipt.tar.xz: evidence/kunit-final.log`, `receipt.tar.xz: evidence/kunit-final-console.log` |
| Failing baseline: the final tests on round 2 (`6ced75c76b17`) plus the two call wrappers they hook | 24 pass, 1 fails: `lend_test_bind_close`, cases 1-3 (the port closed a second time; in cases 2 and 3 another user's binding closed) | `receipt.tar.xz: evidence/kunit-round2-seams.log`, `receipt.tar.xz: evidence/round2-seams.diff` |
| Mutants: round 2's M01-M14 rerun, and M16-M20 | 19 of 19 killed, each by the test named for it | `receipt.tar.xz: evidence/mutants-summary.txt`, table `receipt.tar.xz: evidence/mutants.py` |
| The exported patches are the tested code | applied to `b83b037f` in a scratch index, they give the tree of `de92b31720a6`; every gate ran on that head (0 diff lines) | `receipt.tar.xz: evidence/export-reproduces-branch.txt` (made by the publication pass), `receipt.tar.xz: evidence/final-vs-verified.txt` |
| Xen interface copy against the Xen lending series round 2 (`6f214c921f09`) | 11 blocks the same, 0 differences. Controls: round 2's copy shows 1 difference against Xen round 2 and 0 against Xen round 1, its source | `receipt.tar.xz: evidence/xen-interface-mirror.log`, `receipt.tar.xz: evidence/mirror-check-r2mirror-vs-xen-r2.log`, `receipt.tar.xz: evidence/mirror-check-r2mirror-vs-xen-r1.log`, `receipt.tar.xz: evidence/xen-header-sync.log` |
| `make W=1 drivers/xen/`: unpatched, final, and the series without its test patch | all exit 0 with the same single pre-existing warning, `manage.c:357` format truncation | `receipt.tar.xz: evidence/w1-drivers-xen-base.log`, `receipt.tar.xz: evidence/w1-drivers-xen-final.log`, `receipt.tar.xz: evidence/w1-drivers-xen-commit2.log`, `receipt.tar.xz: evidence/w1-final.warnings-diff.txt`, `receipt.tar.xz: evidence/w1-commit2.warnings-diff.txt` |
| Full kernel build at the final head, `CONFIG_WERROR=y` | exit 0, 0 warnings | `receipt.tar.xz: evidence/full-build-final.log` |
| sparse on `drivers/xen/`, unpatched and final | 52 and 53 files checked; the same 5 pre-existing warnings | `receipt.tar.xz: evidence/sparse-drivers-xen-base.log`, `receipt.tar.xz: evidence/sparse-drivers-xen-lend.log`, `receipt.tar.xz: evidence/sparse-final.warnings-diff.txt` |
| sparse negative control: `__user` dropped from the ioctl argument | `different address spaces` at `privcmd-lend.c:1314`; no warning after the restore | `receipt.tar.xz: evidence/sparse-negative-control.log` |
| `checkpatch.pl --strict` | 1 error per patch, the missing `Signed-off-by` that the submitter adds; 0 errors with `--no-signoff` | `receipt.tar.xz: evidence/checkpatch-0001.log` to `receipt.tar.xz: evidence/checkpatch-0003-nosignoff.log` |
| No pin and no page reference on the lending path | no match for the pin and page-reference calls (`pin_user_pages`, `get_user_pages` and the others the handoff lists) in `privcmd-lend.c` | `receipt.tar.xz: evidence/grep-forbidden-apis.txt` |
| Round 2's empty-bracket fix compiles to identical code (its equivalent mutant M15) | 4564 instructions compared, identical | `receipt.tar.xz: evidence/xn1-object-equivalence.log` |
| PV dom0 kernel for nested testing, built from the final head | release `7.4.0-rc6-privcmd-lending-gde92b31720a6`, KUnit off; `xen-privcmd.ko` byte-identical across a rebuild | `receipt.tar.xz: evidence/art-config-check.txt`, `receipt.tar.xz: evidence/art-noop-rebuild.log`, `receipt.tar.xz: evidence/art-BUILD-INFO.txt` |

**Test doubles.** Every hypercall (`lend_dm_op`, `lend_hyp_map`, `lend_mmu_update`, `lend_evtchn_op`), the ioreq page mapping, the IRQ binding, the work queue and, in single tests, `lend_resolve`, `lend_classify`, `lend_slot_index` and `lend_slot_publish` are KUnit static stubs. The memory, the VMAs, the page tables, the MMU notifiers and the invalidations are the real core memory management of the test kernel. None of these results is a Xen result.

## What this does not show

- Round 4 ran only under KUnit, in QEMU with KVM and without a hypervisor. Its shipped code is round 3's.
- Round 3 ran in nested Xen inside a KVM VM on the AMD build host, with the Xen lending series round 3: [qa/xen-nested, round-3 rerun](../../qa/xen-nested/README.md#round-3-rerun-run-r3-20261209t1502z). That is not Qubes and not bare metal. The round-3 module ran every lending path of that matrix, and after `xl destroy` its revokes and slot deletions got `-ESRCH` and counted as done. The one path that round 3 changed, closing the port after its event channel failed to bind to an IRQ, has not run: nothing in that run makes a binding fail. So `EVTCHNOP_status` on a real port and the failure paths inside `drivers/xen/events/events_base.c` are still checked only against test doubles and by reading.
- Round 2 of this series (`6ced75c76b17`) ran end to end in nested Xen inside KVM on the AMD build host, not in Qubes: [qa/xen-nested](../../qa/xen-nested/README.md).
- Nothing ran in Qubes or on bare metal, and no GPU driver's memory has been lent.
- `lend_test_revoke_contract` cannot fail on round 2, because privcmd's revoke handling did not change. Mutants M17-M20 show that it can fail.
- The interface numbers are a draft: Xen has not merged the lending series.
- This series and the [gntdev domain restriction series](../gntdev-restrict/README.md) each add a new `drivers/xen/.kunitconfig`. A tree that carries both needs one merged file.

## Reviews

All reviews ran on the direct Gemini route (`google/gemini-4-carbon`), as the ledger excerpt (`receipt.tar.xz: evidence/reviews/review-ledger-excerpt.md`) records. No Fable review exists: the provider's safeguards stopped Fable reviews of this subject twice, so they are recorded as incomplete and are not retried (ledger, line 5).

| Round | Task | Scope | Verdict | Findings | Outcome | Review |
|---|---|---|---|---|---|---|
| 1 | `st_01a259be` | memory-management slice | REJECT | 6 (2 BLOCKER) | fixed in round 2 (handoff, round 2, section 4) | `receipt.tar.xz: evidence/reviews/review-round1-mm.md` |
| 1 | `st_01a259bf` | Xen interface and lifetimes slice | REJECT | 9 (5 BLOCKER) | fixed in round 2; the Xen-side items went to the Xen lane | `receipt.tar.xz: evidence/reviews/review-round1-xen.md` |
| 2 | `st_01a25a19` | whole series | REJECT | 2: 1 BLOCKER (Xen reported `-ESRCH` before its teardown had finished), 1 MINOR (the port closed twice when binding it to an IRQ failed) | BLOCKER fixed in Xen round 2 (`6f214c921f09`); MINOR fixed in round 3 with the new test `lend_test_bind_close` | `receipt.tar.xz: evidence/reviews/review-round2.md` |
| 3 | `st_01a25ac1` | whole series, with Xen round 2 | ACCEPT | 1 MINOR (the race below) | accepted as a documented open risk | `receipt.tar.xz: evidence/reviews/review-round3.md` |

Round 4 changes only the test and had no review of its own.

## Open risks

- **Race on a failed IRQ bind (round-3 review, MINOR; found by reading, not run).** It needs `IOCTL_PRIVCMD_LEND_OPEN` against a guest that is already running, and an IRQ bind that fails inside `events_base.c`, which then closes dom0's port. The guest can read its own now-unbound port number with `EVTCHNOP_status` and hand it to a dom0 backend through XenStore. If that backend binds it before privcmd's status check, it gets the same local port number. privcmd then sees a matching binding and closes the backend's live channel, and the backend's later unbind hits `BUG()`. The handoff assumed that only privcmd learns the port number; the review shows the guest can. The review's fix belongs upstream: a bind helper in `events_base.c` that closes the port on its two early failures, called from `lend_bind_vcpu()` instead of `lend_close_port()`.
- If Xen refuses `EVTCHNOP_status` (under FLASK dom0 needs `event:status` on its own ports), or the guest closed its end between the bind and the status query, privcmd leaves the port open: a leaked port on a path that is already an allocation failure, never a wrong close.
- Upstream may prefer that `bind_evtchn_to_irq_chip()` close the port on its two early failures, so that no caller has to; upstream's own `bind_interdomain_evtchn_to_irq_chip()` leaks the port on those paths today. Not done, by decision (privcmd-only fix).
- A device driver whose fault handler invalidates its own range on every fault makes each request end in RETRY, so the guest can retry indefinitely. Each request is bounded (4 resolutions, 3 faults each).
- The cache class compares the page-table entry with the kernel's canonical encoding of each mode (`cachemode2protval()`); a non-canonical encoding is refused (`cache-unknown`, FAIL), never lent with a guessed type.
- privcmd relies on Xen returning `-ESRCH` for a dying guest only after its teardown, and `-EBUSY` for enabling a server before all its ports are bound; both are in Xen round 2.
- The `frame` field of the `privcmd_lend_resolve` tracepoint is the machine frame (PV) or the guest's own frame number: salt it before publishing a trace.

- **Round 4's residual.** A test that fails an assertion while its special mappings are being created can still leave one behind. That happens only in a test that has already failed; it cannot affect a passing run.

These are the open risks of the handoff (`receipt.tar.xz: HANDOFF.md`) ("Open risks" of rounds 4 and 3, and round 2's section 8), with the review's race added.

## R4.3 backport

The lab's Qubes R4.3 dom0 kernel carries this series and [gntdev-restrict](../gntdev-restrict/README.md)'s round 5 as a backport to Qubes' kernel-latest 7.3.7: [`patches/qubes-linux-kernel-r4.3/`](patches/qubes-linux-kernel-r4.3/), six patches named for their spec entries in qubes-linux-kernel (`Patch101`-`Patch106`), with [`SHA256SUMS`](patches/qubes-linux-kernel-r4.3/SHA256SUMS). `0101`-`0103` are this series' round 4 and `0104`-`0106` are gntdev-restrict's round 5. The r43-kernel lane made them in its round 3. Its handoff is `receipt.tar.xz: r43/HANDOFF.md`.

**Base.** qubes-linux-kernel tag `v7.3.7-1-latest` (`44b9a3c532aa`). Its `%prep` applies Qubes' 13 patches to `linux-7.3.7.tar.xz`, and `%autopatch` applies the six patches last. The shipped config has `CONFIG_XEN_PRIVCMD_LEND=y`, with `XEN_PRIVCMD` a module.

**How it differs from upstream.** Only by 7.3.7's own drift. Each of the six commits adds and removes exactly upstream's lines and keeps upstream's message, and the 19 files they touch differ from upstream only where 7.3.7 does. `0101`-`0104` equal upstream's patches with their context; `0105` differs in one context line and `0106` in the `.kunitconfig` it extends ([`evidence/r43/trace-r3.log`](evidence/r43/trace-r3.log)).

**Known limitation.** The shipped dom0 kernel has no `XEN_PRIVCMD_EVENTFD`. That option depends on `CONFIG_XEN_VIRTIO`, which Qubes' kernel config leaves unset, so privcmd offers no ioeventfd and the frontend uses userspace queue notification (`--userspace-queue-notify`). The bare-metal diagnostics show it on the target ([diag2](../../evidence/bare-metal-diagnostics-20261210/diag2-20261210T0308Z/README.md)); the shipped package's config and Kconfig lines are in [`evidence/r43/shipped-kernel.txt`](evidence/r43/shipped-kernel.txt).

| Check | Result | Evidence |
|---|---|---|
| The backport against upstream | 6 of 6 commits add and remove exactly upstream's lines; 19 of 19 touched files differ only by 7.3.7's drift | `receipt.tar.xz: r43/HANDOFF.md`, section "Verification (round 3)" |
| KUnit with test doubles for every hypercall, not Xen, merged `.kunitconfig` | 42 of 42 under `slab_debug=P` and on each of 20 plain boots, 0 report lines | the same |
| Forced-order harness | 5 of 5 boots pass 42 of 42 with 0 KASAN reports | the same |
| Named mutants, merged config | 6 of 6 killed | the same |
| W=1 of `drivers/xen`, Qubes' and the KUnit config | 0 new warnings against the stock tree | the same |
| Package | `%autopatch` applies Qubes' 13 patches, then `0101`-`0106` | [`evidence/r43/patch-order.txt`](evidence/r43/patch-order.txt) |
| Applies to its base (this publication) | Qubes' 7.3.7 tree, rebuilt from public sources, takes all six with `git am` and with `patch -p1 --fuzz=0`, and both give the lane's tree `d004904937f7`; a `0102` with one changed context line is refused, and `0101`-`0105` alone give another tree | [`evidence/r43/apply-kernel.txt`](evidence/r43/apply-kernel.txt) |
| The shipped files (this publication) | update r8's `xen-privcmd.ko` and `xen-gntdev.ko` equal the lane's round-3 build; the 8 kernel-latest-devel files that the series changes equal the base plus the series, and 7 of them differ from the base alone | [`evidence/r43/shipped-kernel.txt`](evidence/r43/shipped-kernel.txt), [`evidence/r43/apply-kernel.txt`](evidence/r43/apply-kernel.txt) |

**Reviews.** The R3 review ran on the direct Gemini route (`google/gemini-4-carbon`). `receipt.tar.xz: r43/review-ledger-excerpt.md` has the ledger's rows. The ledger has no row for round 2, which round 3 replaced.

| Round | Task | Scope | Verdict | Findings | Outcome |
|---|---|---|---|---|---|
| R1 | - | round 1 (`eb70243a51b4`) | no review run | - | superseded by round 2, after the lane's round 1 failed on KUnit report lines |
| R3 | `st_01a25b95` | round 3 (virtgpulab3): privcmd round 4 and gntdev round 5 on 7.3.7 | ACCEPT | 1 MINOR: the lane's `trace.tsv`, row 6 (`Patch106`), names `Patch105` in its adaptations text, left from round 1's numbering | not corrected here: `trace.tsv` is not in the off-host copy of the lane's records, so it is not published yet; it is to be published with a visible correction |
| Fable | - | - | incomplete | the Fable review of this subject was stopped by a provider safeguard; not relaunched, not reworded; none was launched for the backport | - |

**The shipped package.** Update r8 of the lab packages (bundle `virtgpu-lab-inputs-r8-20261210T134002Z.tar`, SHA-256 `efcf2b0e9ca7146f650e9ab73bfa8c81b664f103d42a9c77702593dcc4b8f115`) ships `kernel-latest-1000:7.3.7-1.qubes.virtgpulab3.fc41`, the lane's round-3 build: its `xen-privcmd.ko` (build ID `e951b1276f9e904720a7fc9f2711657855dfd03b`) and `xen-gntdev.ko` are byte for byte the files in the lane's records.

**Provenance.** The six files are the lane's export, byte for byte. Each SHA-256 equals the lane's handoff table and its `SHA256SUMS`, the lane's trace names each one by the first 12 hex digits of its SHA-256, and rpmbuild's log shows `%autopatch` applying them after Qubes' 13 ([`evidence/r43/patch-order.txt`](evidence/r43/patch-order.txt)). A copy with one changed byte fails the same comparison ([`evidence/r43/provenance-kernel.txt`](evidence/r43/provenance-kernel.txt)).

**What this does not show.** No result here comes from Xen or a dom0: the KUnit tests use test doubles for every hypercall. Round 1's open risks still hold (the lane's handoff, "Open risks (round 3)").

## Builds

The PV dom0 kernel for nested testing, built from round 3's head (`de92b31720a6`) with `x86_64_defconfig` plus `receipt.tar.xz: dom0.config`, then `olddefconfig`; `CONFIG_XEN_PRIVCMD=m`, `CONFIG_XEN_PRIVCMD_LEND=y`, KUnit off. The binaries are not published; they are named by SHA-256 (`receipt.tar.xz: evidence/art-SHA256SUMS.txt`, `receipt.tar.xz: evidence/art-BUILD-INFO.txt`):

| File | SHA-256 | Build ID |
|---|---|---|
| `bzImage-7.4.0-rc6-privcmd-lending-gde92b31720a6` | `b90516d9bfe2858e0193efbba82e69310d5e029b62003606961f7afea54be40a` | vmlinux `b72cac9e1dd30dc9576e4537cfba601a70583e37` |
| `modules-7.4.0-rc6-privcmd-lending-gde92b31720a6.tar.xz` (21 modules) | `8efce02230df8258240a0b9bb60831d96a5495eb8cd4d6add8f18cd9f6da9d6c` | `xen-privcmd.ko` `f3079f3e64f88365ee83b2a8cc76cfee1eeddc18` |
| `config-7.4.0-rc6-privcmd-lending-gde92b31720a6` | `3e3c630f4ad3e7702b9a227da06d908f6c9882523b4908cedf8c05626d777245` | |
| `System.map-7.4.0-rc6-privcmd-lending-gde92b31720a6` | `f6e560b20c8c44176f7983cdcc6889a6380b12a38e7097da1f05bf302939c53a` | |

It was not rebuilt for round 4. Round 4 changes only `drivers/xen/privcmd-lend-test.c`, which this config does not build (`# CONFIG_KUNIT is not set`), and the 58 objects of `drivers/xen/` are identical for both rounds ([`art-objects-compare.txt`](evidence/r4/art-objects-compare.txt)). The release string names round 3's commit.

## Reproduce

```sh
git clone https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git
cd linux
git checkout b83b037f934ea2bca81cc159e11e6814bb435ac7
git am ../components/privcmd-lending/patches/000[123]-*.patch
./tools/testing/kunit/kunit.py run --kunitconfig=drivers/xen --arch=x86_64
```

The lane ran the same command in its build container with `--build_dir=../build/kunit --jobs=6` (`receipt.tar.xz: evidence/kunit-final.log`, first lines). Round 4's KUnit run used the same command ([`kunit-r4.log`](evidence/r4/kunit-r4.log), second line).

## Source pins

| | |
|---|---|
| Linux | master `b83b037f934ea2bca81cc159e11e6814bb435ac7` (7.4-rc6, committed 2026-12-08; `receipt.tar.xz: evidence/export-reproduces-branch.txt`) |
| Series, round 4 | `20243117089e8e1af741c48de1bae72f43fb7b89` (patch 1), `7a3a82474d2e959e6f5d7e73c2f2df0a11d61470` (patch 2), `6a28b5578e0d5816eccb53aa6f02277c9ae71bdd` (patch 3), branch `lending` in the lane's clone, not pushed |
| Series, round 3 | patch 3 `de92b31720a6628c2a275dbb89212c2134835c94`, kept as branch `lending-r3`; its patches are in `receipt.tar.xz: patches-round3/` |
| Xen interface source | the Xen lending series round 2, `6f214c921f09e14b8f42fd46215a6937b4def263`; the orchestrator's round-4 check finds the 8 mirrored constants the same in Xen round 3 (`4de49e4944dc`), published in [components/xen-lending](../xen-lending/README.md) |
| Patch SHA-256 | [`patches/SHA256SUMS`](patches/SHA256SUMS) |
| R4.3 backport | qubes-linux-kernel tag `v7.3.7-1-latest` = `44b9a3c532aadc492b245012dcd0446eb99e7677` (https://github.com/QubesOS/qubes-linux-kernel, read 2026-12-10); `linux-7.3.7.tar` SHA-256 `4a12ea1fa8309e0e8f9d2e6366ba437fcaef062a414e2a57ebc09ae13178f0c5` (https://cdn.kernel.org/pub/linux/kernel/v7.x/); the lane's lending tree `d004904937f7eb927f8ddc90e73bf5e316c059d1` |
| R4.3 patch SHA-256 | [`patches/qubes-linux-kernel-r4.3/SHA256SUMS`](patches/qubes-linux-kernel-r4.3/SHA256SUMS) |

## Receipt

[`receipt.tar.xz`](receipt.tar.xz) is optional and not needed for review. It holds round 3's patches (`patches-round3/`); the lane's handoff (`HANDOFF.md`) and its published round-3 version (`HANDOFF-round3.md`); `dom0.config`; the reviews; the scripts (`scratch/`), the mutation diff, the orchestrator's check script and the other records of rounds 3 and 4, each at its lane path. A file cited as `receipt.tar.xz: <path>` is the member at `<path>`. `SHA256SUMS` lists the receipt, and `receipt.SHA256SUMS` lists every member with its SHA-256. To unpack and check it:

The R4.3 backport's records are under `r43/`: the r43-kernel lane's handoff as a marked copy (`HANDOFF.md`), the ledger rows of its review (`review-ledger-excerpt.md`), and this publication's scripts with their full output (`tools/`, `pkgcheck9.out`).

```sh
sha256sum -c SHA256SUMS
mkdir receipt && tar -xJf receipt.tar.xz -C receipt
(cd receipt && sha256sum -c ../receipt.SHA256SUMS)
```
