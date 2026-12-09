# Linux privcmd: memory lending (round 3)

**Outcome:** three patches on Linux master `b83b037f` (7.4-rc6) let a dom0 process lend memory that the kernel may move or free, such as a memfd or the CPU mapping of a device buffer, to a Xen guest without pinning it. Round 3 is the final round of this pass. It was built and tested **without a hypervisor**: KUnit runs the real driver with test doubles for every hypercall, 25 of 25 tests pass, and 19 one-change mutants are each killed by the test named for them. The last independent review (Gemini, direct route) accepted round 3 with one minor open risk. Nothing here ran in Qubes or on bare metal.

The [lane's handoff](HANDOFF.md) has every check with its command line. The patches are in [`patches/`](patches/), the evidence in [`evidence/`](evidence/).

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
- The header has 0 changed lines since round 1 ([`grep-forbidden-apis.txt`](evidence/grep-forbidden-apis.txt)), so round 1's layout check still applies: both structs have the same layout for x86_64 and i386 callers, and a copy of the i386 header with `__u64` instead of `__aligned_u64` fails it ([`uapi-compat-layout.log`](evidence/uapi-compat-layout.log)).

## Results (final head `de92b31720a6`)

| Check | Result | Evidence |
|---|---|---|
| KUnit: `kunit.py run --kunitconfig=drivers/xen --arch=x86_64`, x86_64 QEMU with KVM; lockdep, KASAN, UBSAN and the atomic-sleep check from `drivers/xen/.kunitconfig` | 25 of 25 pass; no `BUG:`, `WARNING:`, lockdep, KASAN, UBSAN or sleeping-function line | [`kunit-final.log`](evidence/kunit-final.log), [`kunit-final-console.log`](evidence/kunit-final-console.log) |
| Failing baseline: the final tests on round 2 (`6ced75c76b17`) plus the two call wrappers they hook | 24 pass, 1 fails: `lend_test_bind_close`, cases 1-3 (the port closed a second time; in cases 2 and 3 another user's binding closed) | [`kunit-round2-seams.log`](evidence/kunit-round2-seams.log), [`round2-seams.diff`](evidence/round2-seams.diff) |
| Mutants: round 2's M01-M14 rerun, and M16-M20 | 19 of 19 killed, each by the test named for it | [`mutants-summary.txt`](evidence/mutants-summary.txt), table [`mutants.py`](evidence/mutants.py) |
| The exported patches are the tested code | applied to `b83b037f` in a scratch index, they give the tree of `de92b31720a6`; every gate ran on that head (0 diff lines) | [`export-reproduces-branch.txt`](evidence/export-reproduces-branch.txt) (made by the publication pass), [`final-vs-verified.txt`](evidence/final-vs-verified.txt) |
| Xen interface copy against the Xen lending series round 2 (`6f214c921f09`) | 11 blocks the same, 0 differences. Controls: round 2's copy shows 1 difference against Xen round 2 and 0 against Xen round 1, its source | [`xen-interface-mirror.log`](evidence/xen-interface-mirror.log), [`mirror-check-r2mirror-vs-xen-r2.log`](evidence/mirror-check-r2mirror-vs-xen-r2.log), [`mirror-check-r2mirror-vs-xen-r1.log`](evidence/mirror-check-r2mirror-vs-xen-r1.log), [`xen-header-sync.log`](evidence/xen-header-sync.log) |
| `make W=1 drivers/xen/`: unpatched, final, and the series without its test patch | all exit 0 with the same single pre-existing warning, `manage.c:357` format truncation | [`w1-drivers-xen-base.log`](evidence/w1-drivers-xen-base.log), [`w1-drivers-xen-final.log`](evidence/w1-drivers-xen-final.log), [`w1-drivers-xen-commit2.log`](evidence/w1-drivers-xen-commit2.log), [`w1-final.warnings-diff.txt`](evidence/w1-final.warnings-diff.txt), [`w1-commit2.warnings-diff.txt`](evidence/w1-commit2.warnings-diff.txt) |
| Full kernel build at the final head, `CONFIG_WERROR=y` | exit 0, 0 warnings | [`full-build-final.log`](evidence/full-build-final.log) |
| sparse on `drivers/xen/`, unpatched and final | 52 and 53 files checked; the same 5 pre-existing warnings | [`sparse-drivers-xen-base.log`](evidence/sparse-drivers-xen-base.log), [`sparse-drivers-xen-lend.log`](evidence/sparse-drivers-xen-lend.log), [`sparse-final.warnings-diff.txt`](evidence/sparse-final.warnings-diff.txt) |
| sparse negative control: `__user` dropped from the ioctl argument | `different address spaces` at `privcmd-lend.c:1314`; no warning after the restore | [`sparse-negative-control.log`](evidence/sparse-negative-control.log) |
| `checkpatch.pl --strict` | 1 error per patch, the missing `Signed-off-by` that the submitter adds; 0 errors with `--no-signoff` | [`checkpatch-0001.log`](evidence/checkpatch-0001.log) to [`checkpatch-0003-nosignoff.log`](evidence/checkpatch-0003-nosignoff.log) |
| No pin and no page reference on the lending path | no match for the pin and page-reference calls (`pin_user_pages`, `get_user_pages` and the others the handoff lists) in `privcmd-lend.c` | [`grep-forbidden-apis.txt`](evidence/grep-forbidden-apis.txt) |
| Round 2's empty-bracket fix compiles to identical code (its equivalent mutant M15) | 4564 instructions compared, identical | [`xn1-object-equivalence.log`](evidence/xn1-object-equivalence.log) |
| PV dom0 kernel for nested testing, built from the final head | release `7.4.0-rc6-privcmd-lending-gde92b31720a6`, KUnit off; `xen-privcmd.ko` byte-identical across a rebuild | [`art-config-check.txt`](evidence/art-config-check.txt), [`art-noop-rebuild.log`](evidence/art-noop-rebuild.log), [`art-BUILD-INFO.txt`](evidence/art-BUILD-INFO.txt) |

**Test doubles.** Every hypercall (`lend_dm_op`, `lend_hyp_map`, `lend_mmu_update`, `lend_evtchn_op`), the ioreq page mapping, the IRQ binding, the work queue and, in single tests, `lend_resolve`, `lend_classify`, `lend_slot_index` and `lend_slot_publish` are KUnit static stubs. The memory, the VMAs, the page tables, the MMU notifiers and the invalidations are the real core memory management of the test kernel. None of these results is a Xen result.

## What this does not show

- No Xen run of round 3 is recorded here, and no boot of its kernel. The round-3 changes (the port-close fix, the contract comments and the re-synced Xen interface) were checked only against test doubles and by reading `drivers/xen/events/events_base.c` and Xen round 2. `EVTCHNOP_status` on a real port, the failure paths inside `events_base.c` and `-ESRCH` from a torn-down guest never ran.
- Round 2 of this series (`6ced75c76b17`) ran end to end in nested Xen inside KVM on the AMD build host, not in Qubes: [qa/xen-nested](../../qa/xen-nested/README.md).
- Nothing ran in Qubes or on bare metal, and no GPU driver's memory has been lent.
- `lend_test_revoke_contract` cannot fail on round 2, because privcmd's revoke handling did not change. Mutants M17-M20 show that it can fail.
- The interface numbers are a draft: Xen has not merged the lending series.
- This series and the [gntdev domain restriction series](../gntdev-restrict/README.md) each add a new `drivers/xen/.kunitconfig`. A tree that carries both needs one merged file.

## Reviews

All reviews ran on the direct Gemini route (`google/gemini-4-carbon`), as the [ledger excerpt](evidence/reviews/review-ledger-excerpt.md) records. No Fable review was run: the provider refused Fable reviews of this subject twice, and they are not retried (ledger, line 5).

| Round | Task | Scope | Verdict | Findings | Outcome | Review |
|---|---|---|---|---|---|---|
| 1 | `st_01a259be` | memory-management slice | REJECT | 6 (2 BLOCKER) | fixed in round 2 (handoff, round 2, section 4) | [`review-round1-mm.md`](evidence/reviews/review-round1-mm.md) |
| 1 | `st_01a259bf` | Xen interface and lifetimes slice | REJECT | 9 (5 BLOCKER) | fixed in round 2; the Xen-side items went to the Xen lane | [`review-round1-xen.md`](evidence/reviews/review-round1-xen.md) |
| 2 | `st_01a25a19` | whole series | REJECT | 2: 1 BLOCKER (Xen reported `-ESRCH` before its teardown had finished), 1 MINOR (the port closed twice when binding it to an IRQ failed) | BLOCKER fixed in Xen round 2 (`6f214c921f09`); MINOR fixed in round 3 with the new test `lend_test_bind_close` | [`review-round2.md`](evidence/reviews/review-round2.md) |
| 3 | `st_01a25ac1` | whole series, with Xen round 2 | ACCEPT | 1 MINOR (the race below) | accepted as a documented open risk | [`review-round3.md`](evidence/reviews/review-round3.md) |

## Open risks

- **Race on a failed IRQ bind (round-3 review, MINOR; found by reading, not run).** It needs `IOCTL_PRIVCMD_LEND_OPEN` against a guest that is already running, and an IRQ bind that fails inside `events_base.c`, which then closes dom0's port. The guest can read its own now-unbound port number with `EVTCHNOP_status` and hand it to a dom0 backend through XenStore. If that backend binds it before privcmd's status check, it gets the same local port number. privcmd then sees a matching binding and closes the backend's live channel, and the backend's later unbind hits `BUG()`. The handoff assumed that only privcmd learns the port number; the review shows the guest can. The review's fix belongs upstream: a bind helper in `events_base.c` that closes the port on its two early failures, called from `lend_bind_vcpu()` instead of `lend_close_port()`.
- If Xen refuses `EVTCHNOP_status` (under FLASK dom0 needs `event:status` on its own ports), or the guest closed its end between the bind and the status query, privcmd leaves the port open: a leaked port on a path that is already an allocation failure, never a wrong close.
- Upstream may prefer that `bind_evtchn_to_irq_chip()` close the port on its two early failures, so that no caller has to; upstream's own `bind_interdomain_evtchn_to_irq_chip()` leaks the port on those paths today. Not done, by decision (privcmd-only fix).
- A device driver whose fault handler invalidates its own range on every fault makes each request end in RETRY, so the guest can retry indefinitely. Each request is bounded (4 resolutions, 3 faults each).
- The cache class compares the page-table entry with the kernel's canonical encoding of each mode (`cachemode2protval()`); a non-canonical encoding is refused (`cache-unknown`, FAIL), never lent with a guessed type.
- privcmd relies on Xen returning `-ESRCH` for a dying guest only after its teardown, and `-EBUSY` for enabling a server before all its ports are bound; both are in Xen round 2.
- The `frame` field of the `privcmd_lend_resolve` tracepoint is the machine frame (PV) or the guest's own frame number: salt it before publishing a trace.

These are the open risks of the [handoff](HANDOFF.md) ("Open risks (round 3)" and round 2's section 8), with the review's race added.

## Builds

The PV dom0 kernel for nested testing, built from the final head with `x86_64_defconfig` plus [`dom0.config`](dom0.config), then `olddefconfig`; `CONFIG_XEN_PRIVCMD=m`, `CONFIG_XEN_PRIVCMD_LEND=y`, KUnit off. The binaries are not published; they are named by SHA-256 ([`art-SHA256SUMS.txt`](evidence/art-SHA256SUMS.txt), [`art-BUILD-INFO.txt`](evidence/art-BUILD-INFO.txt)):

| File | SHA-256 | Build ID |
|---|---|---|
| `bzImage-7.4.0-rc6-privcmd-lending-gde92b31720a6` | `b90516d9bfe2858e0193efbba82e69310d5e029b62003606961f7afea54be40a` | vmlinux `b72cac9e1dd30dc9576e4537cfba601a70583e37` |
| `modules-7.4.0-rc6-privcmd-lending-gde92b31720a6.tar.xz` (21 modules) | `8efce02230df8258240a0b9bb60831d96a5495eb8cd4d6add8f18cd9f6da9d6c` | `xen-privcmd.ko` `f3079f3e64f88365ee83b2a8cc76cfee1eeddc18` |
| `config-7.4.0-rc6-privcmd-lending-gde92b31720a6` | `3e3c630f4ad3e7702b9a227da06d908f6c9882523b4908cedf8c05626d777245` | |
| `System.map-7.4.0-rc6-privcmd-lending-gde92b31720a6` | `f6e560b20c8c44176f7983cdcc6889a6380b12a38e7097da1f05bf302939c53a` | |

## Reproduce

```sh
git clone https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git
cd linux
git checkout b83b037f934ea2bca81cc159e11e6814bb435ac7
git am ../components/privcmd-lending/patches/000[123]-*.patch
./tools/testing/kunit/kunit.py run --kunitconfig=drivers/xen --arch=x86_64
```

The lane ran the same command in its build container with `--build_dir=../build/kunit --jobs=6` ([`kunit-final.log`](evidence/kunit-final.log), first lines).

## Source pins

| | |
|---|---|
| Linux | master `b83b037f934ea2bca81cc159e11e6814bb435ac7` (7.4-rc6, committed 2026-12-08; [`export-reproduces-branch.txt`](evidence/export-reproduces-branch.txt)) |
| Series | `20243117089e8e1af741c48de1bae72f43fb7b89` (patch 1), `7a3a82474d2e959e6f5d7e73c2f2df0a11d61470` (patch 2), `de92b31720a6628c2a275dbb89212c2134835c94` (patch 3), branch `lending` in the lane's clone, not pushed |
| Xen interface source | the Xen lending series round 2, `6f214c921f09e14b8f42fd46215a6937b4def263` (not published in this pass) |
| Patch SHA-256 | [`patches/SHA256SUMS`](patches/SHA256SUMS) |
