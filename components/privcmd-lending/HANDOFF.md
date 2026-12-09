# HANDOFF: privcmd lane (Linux side of Xen memory lending)

Lane directory: `/srv/qubes-lab/runs/lending.QfgOPc8i/privcmd` on the AMD build host.
Round 3 is on top. Round 2 follows as it was handed off (also kept unchanged in
`HANDOFF-round2.md`), and round 1 is in `HANDOFF-round1.md`.

## Round 3 (2026-12-09)

Result: **PASS PRIVCMD-R3**

Input: the orchestrator's Gemini review of round 2,
`research-20261209/review-series-privcmd-r2.md` (REJECT), with F1 (BLOCKER: `-ESRCH`
reported before Xen's teardown finished) and F2 (MINOR: the event channel port closed twice
when binding it to an IRQ failed). Both are handled as the orchestrator decided:

- F1 is fixed on the Xen side by xen round 2 (PASS XEN-R2, branch `lending`, head
  `6f214c921f09e14b8f42fd46215a6937b4def263`). privcmd keeps "`-ESRCH` means done"
  (PLAN.md section 6, A21). It re-syncs its copy of the Xen interface from that head, states
  the contract in its comments and pins it with a new test, `lend_test_revoke_contract`.
- F2 is fixed in `lend_bind_vcpu()`: privcmd closes the port only on the failure paths on
  which `events_base.c` left it open. New test: `lend_test_bind_close`.

Scope of every result here: built and tested **without a hypervisor**. KUnit replaces every
hypercall and the IRQ binding with a recording **test double**; nothing ran on Xen.

Round 2 is kept: branch `lending-r2` (= `6ced75c76b17`), `patches-round2/`, `art-round2/`
and `evidence/r2/`. Round-3 evidence is in `evidence/r3/` (the dry run on the uncommitted
tree is in `evidence/r3/dryrun/`), and the scripts are in `scratch/r3/`.

### Commits

Branch `lending` in `linux/`, on Linux master `b83b037f934ea2bca81cc159e11e6814bb435ac7`
(7.4-rc6). Same 3 commits, rebuilt with `scratch/r3/commit.sh`; author
`sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com>`, trailer `Co-authored-by`, no
`Signed-off-by` (lane rule). Each commit's message is in `scratch/r3/msg{1,2,3}.txt`.

| # | SHA | Subject | Round 3 |
|---|---|---|---|
| 1 | `20243117089e8e1af741c48de1bae72f43fb7b89` | xen: add memory lending interface definitions | Mirror re-synced from the xen round-2 head: the `dm_op.h` comment on dying domains, 12 lines added and 5 removed, all comment lines (`evidence/r3/xen-header-sync.log`) |
| 2 | `7a3a82474d2e959e6f5d7e73c2f2df0a11d61470` | xen/privcmd: add memory lending | F2 fix (`lend_close_port()`, wrappers `lend_evtchn_op()` and `lend_bind_irq()`); the `-ESRCH` contract in the `lend_revoke()` comments; one sentence on `-ESRCH` in the message |
| 3 | `de92b31720a6628c2a275dbb89212c2134835c94` | xen/privcmd: add KUnit tests for memory lending | 2 new tests (25 in all); 14 static-stub hooks (12 in round 2); one sentence on the new tests in the message |

`git diff lending-r2 lending`: 3 files, 283 lines added, 16 removed
(`evidence/r3/commit-r3.log`). Commit 2 is generated from the final sources with the 14
hooks removed (`scratch/r3/split.py 14`).

An earlier round-3 HEAD, `436b1a16e77e`, passed every check except checkpatch `--strict`
on the test patch: an ERROR (a `?:` split across lines inside a KUnit macro call) and a
WARNING (`-ENOSYS` in a test double). The final HEAD changes only those 7 lines of the test
file (the expected port state moved into the case table; `-EOPNOTSUPP`), and every check
below was rerun on it. The earlier runs are kept in `evidence/r3/run-436b1a16e/`.

### F1 (BLOCKER): `-ESRCH` before Xen's teardown had finished

- The Xen change that resolves it (xen round 2, `6f214c921f09`):
  `mem_lending_domain_teardown()` (from line 957) sets `d->arch.hvm.lend_torn_down` under
  the borrower's IOREQ Server lock once it has torn every window down
  (`xen/arch/x86/mm/mem_lending.c` lines 1006-1016; the accessor `mem_lending_torn_down()`
  and its contract are at lines 104-113). `XEN_DMOP_lend_revoke` (`xen/common/ioreq.c`
  lines 1247-1253), unmapping a
  `XEN_DMOP_IO_RANGE_LEND` range (lines 1085-1088) and `XEN_DMOP_destroy_ioreq_server`
  (lines 762-769) return `-ESRCH` only once the flag is set; until then they do their usual
  work. The fix is in Xen commits `94f17d867c` (x86/hvm: memory lending servers and lending
  windows: unmap and destroy) and `effbf9261d` (x86/mm: revoke frames lent into a lending
  window: revoke). The xen lane's checks "dying, before teardown: ..." fail on xen round 1
  and pass on round 2, and its mutants `r1-revoke`, `r1-unmap`, `r1-destroy` and `r1-flag`
  are killed (xen `HANDOFF.md`, "Round 2", row R1 of the findings table).
- privcmd changes, no change in behaviour:
  - the Xen interface mirror, re-synced from `6f214c921f09` (comment lines only);
  - the comments that state the contract: the comment above `lend_revoke()` (a revoke
    returns 0 also while Xen tears a dying domain's window down; `-ESRCH` only once that
    teardown is complete, which ends the window; any other error may leave a frame lent),
    the comment at its `-ESRCH` branch, and one comment in `lend_test_revoke_errors`;
  - the test `lend_test_revoke_contract`. It pins the contract as privcmd relies on it, on
    the invalidation path (the round-2 test `lend_test_revoke_errors` covers slot deletion):
    1. a revoke that returns 0 leaves the window open: a later fault is lent again, and a
       later invalidation of 299 frames is revoked through Xen again, in 2 batches;
    2. `-ESRCH` clears the frames without stopping the domain (no `remote_shutdown`) and
       ends the window: a later fault gets FAIL and ADD gets `-ESRCH`;
    3. each of `-ENOENT`, `-EINVAL`, `-EBUSY` and `-EIO` stops the domain
       (`remote_shutdown(SHUTDOWN_crash)`) and marks the window dead.
- Round 2 + seams: passes, as expected: privcmd's revoke handling did not change (the
  decision), so this test cannot fail on `6ced75c76`; the failing half of F1 is the xen
  lane's. Final: passes. Mutants, one clause each, all killed by
  `lend_test_revoke_contract`: `M17-zero-ends-window` (a 0 ends the window),
  `M18-esrch-quarantines` (`-ESRCH` taken as a failed revoke), `M19-any-error-done` (every
  error taken as done), `M20-esrch-keeps-window` (`-ESRCH` leaves the window open).
  `M13-enoent-is-done` (round 2) is killed by both revoke tests.

### F2 (MINOR): the port closed twice when binding it to an IRQ failed

Which failures of `bind_evtchn_to_irqhandler_lateeoi()` close the port, read in
`drivers/xen/events/events_base.c` at the base `b83b037f9` (the series does not touch
`drivers/xen/events/`). Excerpts with line numbers: `evidence/r3/events-base-close-paths.txt`.

| Failure | Lines | Port closed by events_base.c? | Error |
|---|---|---|---|
| Port number beyond what the event channel code tracks (`xen_evtchn_max_channels()`) | 1193-1194 | no | `-ENOMEM` |
| No IRQ descriptor: `xen_allocate_irq_dynamic()` (lines 733-745: `irq_alloc_desc_from()` or the `irq_info` allocation) fails | 1200-1203 | no | `-ENOMEM` |
| `xen_irq_info_evtchn_setup()` fails (the `evtchn_to_irq` row allocation, or the FIFO port setup) | 1208-1211, then `__unbind_from_irq()` (951-1000): `info->evtchn` was set at line 339, `refcnt` is -1 (line 722), so `close_evtchn` (974) and `xen_evtchn_close()` (996) | yes | `-ENOMEM`, or the port setup's error |
| `request_irq()` fails | 1444-1447, then `unbind_from_irq()` (1422-1430) and `__unbind_from_irq()` | yes | `request_irq()`'s error, such as `-ENOMEM` |

The first two paths and the last two share `-ENOMEM`, so the error code cannot tell
privcmd whether the port is still open. Round 2 closed it on every error. On the last two
paths that closes a port number which Xen may already have given to another user in dom0:
that user's channel stops working, and its own later `xen_evtchn_close()` fails, which is a
`BUG()` (`include/xen/events.h` lines 138-145).

- Fix: `lend_close_port()` asks Xen for the port's state (`EVTCHNOP_status`) and closes it
  only while it is still bound to the borrower's port that privcmd bound (the first two
  paths). If `events_base.c` closed it, Xen reports it closed or bound to someone else, and
  privcmd leaves it alone. The hypercall and `bind_evtchn_to_irqhandler_lateeoi()` are
  called through the new wrappers `lend_evtchn_op()` and `lend_bind_irq()`, which carry the
  KUnit stub hooks.
- Test `lend_test_bind_close` runs the real `lend_bind_vcpu()` with test doubles for the
  event channel hypercalls (a model of the one local port) and for
  `bind_evtchn_to_irqhandler_lateeoi()`. Four failures: (0) the port is still bound, so
  privcmd closes it once; (1) the double closed it as `events_base.c` does, so privcmd must
  not close it; (2) and (3) as (1), after which another user bound the port number to
  another domain, or to another port of the same domain: privcmd must leave that binding
  alone. Then a successful bind keeps the port and the IRQ.
- Round 2 + seams: fails, cases 1-3: a second close in each, and in cases 2 and 3 the other
  user's binding closed (`evidence/r3/kunit-round2-seams.log`). Final: passes.
- Mutant `M16-bind-close-unconditional` (still asks Xen, but closes whatever the answer,
  as round 2): killed by `lend_test_bind_close`.

### Interface for other lanes: what changed since round 2

- Nothing in the Linux UAPI (`include/uapi/xen/privcmd.h`: 0 diff lines against round 1 and
  round 2), the frozen numbers, the open and close order, or the hypercalls of a normal
  OPEN and close.
- The Xen interface mirror now carries xen round 2's comment: until Xen has torn a dying
  borrower's window down, unmap, `XEN_DMOP_lend_revoke` and destroy work as usual; after
  that they fail with `-ESRCH`, which means that nothing lent can be reached. privcmd's
  handling is unchanged: `-ESRCH` means done, every other error crashes the borrower.
- Only when an OPEN fails to bind a vCPU's event channel to an IRQ, privcmd now sends
  `EVTCHNOP_status` (`DOMID_SELF`, its local port) before a possible `EVTCHNOP_close`.
  Under the default (dummy) XSM policy dom0 may query its own ports; under FLASK, dom0
  needs `event:status` on them, or the port is left open (never closed wrongly).

### Verification (final HEAD `de92b31720a6`)

| Check | Command | Result | Evidence |
|---|---|---|---|
| KUnit at the final HEAD (x86_64 QEMU with KVM; lockdep, KASAN, UBSAN, atomic-sleep from `drivers/xen/.kunitconfig`) | `scratch/r3/kunit.sh linux kunit ...` = `./tools/testing/kunit/kunit.py run --kunitconfig=drivers/xen --arch=x86_64 --build_dir=../build/kunit --jobs=6` in the build container | 25/25 passed; 0 `BUG:`/`WARNING:`/circular-locking/`KASAN:`/`UBSAN:`/sleeping-function lines | `evidence/r3/kunit-final.log`, `evidence/r3/kunit-final-console.log` |
| Round 2 + seams, with the final tests (pre-fix run) | `scratch/r3/verify.sh`: `linux-r2` = `6ced75c76` + `scratch/r3/seams.py` (the two wrappers, called where and in the order round 2 calls them) | 25 run: 24 pass, 1 fails (`lend_test_bind_close`, cases 1-3); 0 splat lines | `evidence/r3/kunit-round2-seams.log`, `evidence/r3/kunit-round2-seams-console.log`, `evidence/r3/round2-seams.diff` |
| Mutants: round 2's M01-M14 rerun, and M16-M20 | `scratch/r3/mutate.py` (table `scratch/r3/mutants.py`) on `de92b31720a6` | 19/19 killed by the named test; the file restored clean after each; each new mutant is one hunk | `evidence/r3/mutation-M*.log`, `evidence/r3/mutants-summary.txt` |
| Code under test unchanged since verify.sh | `git diff --stat de92b31720a6 HEAD` | 0 diff lines: every gate ran on the HEAD that verify.sh tested | `evidence/r3/final-vs-verified.txt` |
| Xen interface mirror vs the xen round-2 head | `scratch/r3/mirror_check.py ../xen/xen linux 6f214c921f09 HEAD` | 11 blocks SAME, 0 differences, exit 0 | `evidence/r3/xen-interface-mirror.log` |
| Mirror check controls | the same check on round 2's mirror (`6ced75c76`) | against xen round 2: 1 DIFF (the `create_ioreq_server` comment), exit 1; against xen round 1 (`b8c34285628a`, its source): 0 differences, exit 0 | `evidence/r3/mirror-check-r2mirror-vs-xen-r2.log`, `evidence/r3/mirror-check-r2mirror-vs-xen-r1.log` |
| Mirror re-sync is comments only | `HOOKS=12 bash scratch/r3/sync.sh 6f214c921f09`, then `git diff lending-r2 HEAD` filtered to non-comment lines | `dm_op.h` only, 12 lines added and 5 removed; no non-comment line (`grep` exit 1) | `evidence/r3/xen-header-sync.log` |
| X-N1 brackets are empty on this kernel (round 2's equivalent mutant M15, rerun) | `scratch/r3/xn1-equiv.sh` | identical code, 4564 instructions compared, `diff` exit 0 | `evidence/r3/xn1-object-equivalence.log` |
| W=1 `drivers/xen`: unpatched, final, and commit 2 alone | `make -j6 O=... W=1 CONFIG_WERROR= drivers/xen/` (objects removed first) | all exit 0; lists identical: 1 = 1 = 1 (`manage.c:357` format-truncation, pre-existing upstream) | `evidence/r3/w1-drivers-xen-{base,final,commit2}.log`, `evidence/r3/w1-final.warnings-diff.txt`, `evidence/r3/w1-commit2.warnings-diff.txt` |
| Full kernel at the final HEAD (`CONFIG_WERROR=y`) | `make -j6 -s O=build/lend bzImage modules` | exit 0, 0 warnings | `evidence/r3/full-build-final.log` |
| sparse, unpatched vs final | `make -j6 O=... C=2 drivers/xen/`, sparse from git `0d159c10fe7d`, image `localhost/lending-privcmd-sparse` | 52 / 53 files checked; lists identical: 5 = 5 pre-existing (`privcmd.c:587` twice, `:715`, `xen-pciback/pci_stub.c:757`, `:802`) | `evidence/r3/sparse-drivers-xen-{base,lend}.log`, `evidence/r3/sparse-final.warnings-diff.txt` |
| sparse negative control | drop `__user` from the ioctl cast, `C=1`, restore | `different address spaces` at `privcmd-lend.c:1314`; after the restore the file is checked again without a warning | `evidence/r3/sparse-negative-control.log` |
| checkpatch `--strict` | `scripts/checkpatch.pl --strict <patch>`, and with `--no-signoff` | 1 ERROR per patch: missing `Signed-off-by` (lane rule); 0 errors with `--no-signoff`; warnings/checks 2/20, 1/21, 2/0, the same counts as round 2 (trailer, new-file MAINTAINERS note, trace-macro style, Xen header types) | `evidence/r3/checkpatch-000N.log`, `evidence/r3/checkpatch-000N-nosignoff.log` |
| No pin or page reference; UAPI unchanged | `git show HEAD:drivers/xen/privcmd-lend.c \| grep -nE 'pin_user_pages\|get_user_pages\|...'`; `git diff <round> HEAD -- include/uapi/xen/privcmd.h` | no match (exit 1); 0 diff lines against round 1 (`165ba9259`) and round 2 (`6ced75c76`), so round 1's compat layout check (`evidence/uapi-compat-layout.log`) still holds | `evidence/r3/grep-forbidden-apis.txt` |
| Artifacts rebuilt from the final HEAD | `scratch/r3/art.sh` (round-2 `art/` copied to `art-round2/` first) | exit 0; release `7.4.0-rc6-privcmd-lending-gde92b31720a6`; 21 modules; the option check is identical to round 2's (KUnit off); `xen-privcmd.ko` byte-identical across the rebuild, vmlinux relinked (container hostname, see round 2 section 3) | `evidence/r3/art-noop-rebuild.log`, `evidence/r3/art-config-check.txt`, `art/BUILD-INFO` |

Test doubles, labelled: every hypercall (`lend_dm_op`, `lend_hyp_map`, `lend_mmu_update`,
`lend_evtchn_op`), the ioreq page mapping, the IRQ binding (`lend_bind_vcpu`, or
`lend_bind_irq` in `lend_test_bind_close`), the work queue and, in single tests,
`lend_resolve`, `lend_classify`, `lend_slot_index` and `lend_slot_publish` are KUnit static
stubs. The memory, the VMAs, the page tables, the MMU notifiers and the invalidations are the
real core MM of the test kernel. `events_base.c`'s failure paths were read, not run: they
need allocation failures inside it.

### Patches (`patches/`, round 2 in `patches-round2/`)

| File | sha256 |
|---|---|
| `0001-xen-add-memory-lending-interface-definitions.patch` | `79c95a34fa7b6f3bbe81f96e1b2d780e21ebf58ebd9ff6f260e642e030f97e34` |
| `0002-xen-privcmd-add-memory-lending.patch` | `27f17093c3da42ba7b1c11d9dbea4ed585e05f2be3f96dfeacff5387ac5263b7` |
| `0003-xen-privcmd-add-KUnit-tests-for-memory-lending.patch` | `9405ddb74009cff73f7e13fb3cbe32dda4061a4ae44a8e47a28a31a103c5281a` |

Sums in `patches/SHA256SUMS`; checkpatch logs in `evidence/r3/checkpatch-000N*.log`.

### Artifacts (`art/`, round 2 in `art-round2/`)

Kernel for nested testing as a Xen PV dom0, built from the final HEAD: `x86_64_defconfig` +
`art/dom0.config` (unchanged), then `olddefconfig`; `CONFIG_XEN_PRIVCMD=m`,
`CONFIG_XEN_PRIVCMD_LEND=y`, KUnit off (`evidence/r3/art-config-check.txt`).

| File | sha256 |
|---|---|
| `bzImage-7.4.0-rc6-privcmd-lending-gde92b31720a6` | `b90516d9bfe2858e0193efbba82e69310d5e029b62003606961f7afea54be40a` |
| `modules-7.4.0-rc6-privcmd-lending-gde92b31720a6.tar.xz` (21 modules, stripped, depmod run) | `8efce02230df8258240a0b9bb60831d96a5495eb8cd4d6add8f18cd9f6da9d6c` |
| `config-7.4.0-rc6-privcmd-lending-gde92b31720a6` | `3e3c630f4ad3e7702b9a227da06d908f6c9882523b4908cedf8c05626d777245` |
| `System.map-7.4.0-rc6-privcmd-lending-gde92b31720a6` | `f6e560b20c8c44176f7983cdcc6889a6380b12a38e7097da1f05bf302939c53a` |
| `BUILD-INFO` | `0c4d1115fa351f644a6ff0d23b043a26c7b08c94831bc97d6ee2f21f37b9275e` |
| `dom0.config` (the fragment, unchanged) | `2d9211d5af833d3158d493bcb0a1818f344fb2835a9892d2326151c8bb6534f5` |

Build IDs (`art/BUILD-INFO`): vmlinux `b72cac9e1dd30dc9576e4537cfba601a70583e37` (vmlinux sha256
`4c8e784bfdc1c7bac880c7e0cb6ad12f09f597337ecd1540294089dd4514c9e5`), `xen-privcmd.ko`
`f3079f3e64f88365ee83b2a8cc76cfee1eeddc18` (unstripped build-tree sha256
`18bd5ea3db8a12c202857d9fcb63a3b0ac4c530d02aa00c3ae61056346a84c02`). `config-*` and `System.map-*`
are byte-identical to round 2's, as in round 2: the lending code is in the `xen-privcmd`
module.

### Not done, and why

- No run on Xen: the nested lane owns it. `EVTCHNOP_status` on a real port, the real
  `events_base.c` failure paths, and `-ESRCH` from a torn-down borrower were checked only
  against test doubles and the source of `events_base.c` and of xen round 2.
- `lend_test_revoke_contract` does not fail on round 2: privcmd's behaviour did not change
  (decision), so the failing half of F1 is the xen lane's. Four mutants show that the test
  can fail, one per clause.
- No review launched by this lane: the orchestrator runs the Gemini reviews (COMMON.md,
  REVIEWS). Fable was not used.

### Open risks (round 3)

- If Xen refuses `EVTCHNOP_status`, or the borrower closed its end of the channel between
  the bind and the status query (the port is then unbound), privcmd leaves the port open: a
  leaked port on a path that is already an allocation failure, never a wrong close.
- privcmd would close another user's port only if that user bound the very same borrower
  port between `events_base.c`'s close and the status query. Binding it needs the port's
  number, which is in the borrower's ioreq page, and only privcmd acquires that page.
- Upstream may prefer Gemini's alternative: make `bind_evtchn_to_irq_chip()` close the port
  on its two early failures, so that no caller has to close it. Upstream's own
  `bind_interdomain_evtchn_to_irq_chip()` leaks the port on those two paths today. Not done,
  by decision (privcmd-only fix).
- Unchanged from round 2: section 8 below.


## Round 2 (as handed off; round 3 supersedes what it changes)

Lane directory: `/srv/qubes-lab/runs/lending.QfgOPc8i/privcmd` on the AMD build host.
Result: **PASS PRIVCMD-R2**

Every finding of the two Gemini reviews (`review-series-privcmd-xen.md`: X-B1..X-B5,
X-M1..X-M3, X-N1; `review-series-privcmd-mm.md`: M-B1, M-B2, M-M1..M-M3, M-N1) is fixed as
the orchestrator decided. Each fix has a KUnit test that fails on round 1 and passes now,
and a mutant that removes the fix and is killed by that test. Two findings differ:
X-M3 is fixed on the Xen side (the Linux test pins the contract and passes on both), and
X-N1 is applied but refuted as a runtime issue on this kernel, where the brackets compile to
nothing (identical object code shown). KUnit, builds, sparse and checkpatch pass on the
final HEAD, and `art/` and `patches/` were rebuilt from it.

Scope of every result here: built and tested **without a hypervisor**. KUnit replaces
every hypercall with a recording **test double**; nothing ran on Xen. Runtime behaviour
against Xen belongs to the nested lane.

Round 1 is kept: `HANDOFF-round1.md` (the previous version of this file), `evidence/`
(unchanged), `patches-round1/`, `art-round1/`, and branch `lending-round1` (= `165ba9259`).
Round-2 evidence is in `evidence/r2/`; runs on an earlier HEAD are kept in
`evidence/r2/dryrun-b9fd2d4f4/`.

## 1. Commits

Branch `lending` in `linux/`, on Linux master `b83b037f934ea2bca81cc159e11e6814bb435ac7`
(7.4-rc6). The 3-commit structure is kept; the fixes went into the commits they belong to.
Author `sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com>`, trailer
`Co-authored-by`, no `Signed-off-by` (lane rule).

| # | SHA | Subject | Round 2 |
|---|---|---|---|
| 1 | `1c9f1a31f5ec97f533944264d1c32d583e95cfc6` | xen: add memory lending interface definitions | Xen mirror re-synced to the xen lane's final head `b8c34285628a` (verified PASS XEN by the orchestrator): comments only, the setup order, `-ESRCH` for a dying borrower, and the cache types (`evidence/r2/xen-header-sync.log`: 0 non-comment lines) |
| 2 | `487744bcfa8624fefee83a872c6f9bbf8949f74b` | xen/privcmd: add memory lending | every fix in section 4; message updated |
| 3 | `6ced75c76b17e230059535e64cd789a539e8301f` | xen/privcmd: add KUnit tests for memory lending | 11 new tests, a VM_PFNMAP test device, 12 static-stub hooks (8 in round 1), `CONFIG_TRANSPARENT_HUGEPAGE=y` in `.kunitconfig` |

Each commit builds: commit 2 alone passes W=1 (`evidence/r2/w1-drivers-xen-commit2.log`),
and is generated from the final sources with the 12 hooks removed (`scratch/r2/split.py`,
`scratch/r2/commit.sh`). `include/uapi/xen/privcmd.h` is byte-identical to round 1
(`evidence/r2/grep-forbidden-apis.txt`, last line).

## 2. Exported patches (`patches/`, sums in `patches/SHA256SUMS`)

| File | sha256 |
|---|---|
| `0001-xen-add-memory-lending-interface-definitions.patch` | `eb68985ba38eb2d7c7b9749f641d80ed486e1834a7794864d4265067f310149e` |
| `0002-xen-privcmd-add-memory-lending.patch` | `3daa16795608d133f42218c9cb2e3f80920a8827042332da9ff00b4b17a4a7f9` |
| `0003-xen-privcmd-add-KUnit-tests-for-memory-lending.patch` | `54a1fe7d542d3b258ca79a91b13951093f676fea477e227ca759fea8c4eb6503` |

Round 1's export is kept unchanged in `patches-round1/` with its own `SHA256SUMS`.

## 3. Build artifacts (`art/`, sums in `art/SHA256SUMS`)

Kernel for nested testing as a Xen PV dom0, built from the final HEAD: `x86_64_defconfig` +
`art/dom0.config` (unchanged), then `olddefconfig`. `CONFIG_XEN_PRIVCMD=m`,
`CONFIG_XEN_PRIVCMD_LEND=y`, KUnit off. Option check: `evidence/r2/art-config-check.txt`.

| File | sha256 |
|---|---|
| `bzImage-7.4.0-rc6-privcmd-lending-g6ced75c76b17` | `deae20d621efef1781470c8fc917bd1e7326b4601b2acb47109c8d674e58c75f` |
| `modules-7.4.0-rc6-privcmd-lending-g6ced75c76b17.tar.xz` (21 modules, stripped, depmod run) | `fd6b476cc7af55e1cbe5e6b0d697676899c78a7dadef957942b07b808ef5f79e` |
| `config-7.4.0-rc6-privcmd-lending-g6ced75c76b17` | `3e3c630f4ad3e7702b9a227da06d908f6c9882523b4908cedf8c05626d777245` |
| `System.map-7.4.0-rc6-privcmd-lending-g6ced75c76b17` | `f6e560b20c8c44176f7983cdcc6889a6380b12a38e7097da1f05bf302939c53a` |
| `BUILD-INFO` | `9f9d434fb03ad3a0fbdba22a0d04b9ce7f1b41381b66ed16b6607da27b3b8440` |
| `dom0.config` (the fragment, unchanged) | `2d9211d5af833d3158d493bcb0a1818f344fb2835a9892d2326151c8bb6534f5` |

Build IDs (`art/BUILD-INFO`): vmlinux `6cebc6b5a261f2350105107f7d3f4833a0d41d4f`
(vmlinux sha256 `8e14c684cf650b90727bf9cc8ecb525b971716601af8170277c5a051998ede72`),
`xen-privcmd.ko` `1d667a7f848ee88fc35e58d0e9d2cc02a466b2d8` (unstripped build-tree sha256
`f9352ecf378892d1d0de33930098212c5ad12a46607a8a777f35a056d800b76f`). Match the running module with
`readelf -n /lib/modules/$(uname -r)/kernel/drivers/xen/xen-privcmd.ko`.

`config-*` and `System.map-*` are byte-identical to round 1's: the config fragment did not change,
and the lending code is in the `xen-privcmd` module, not in vmlinux. The rebuild check in
`evidence/r2/art-noop-rebuild.log` leaves `xen-privcmd.ko` byte-identical but relinks vmlinux:
`include/generated/compile.h` carries `LINUX_COMPILE_HOST`, the random hostname of each build
container. `art/` holds the outputs of that last link, as `BUILD-INFO` records.

## 4. Findings, one section each

Every test named here is in `drivers/xen/privcmd-lend-test.c`. "Round 1" means
`evidence/r2/kunit-round1-seams.log`: round 1's driver (`165ba9259`) plus test seams only
(`evidence/r2/round1-seams.diff`: one stub hook in `lend_classify()`, and wrappers with stub
hooks around `HYPERVISOR_mmu_update()`, `xa_insert()` and `mtree_store_range()`, called where
and in the order round 1 calls them), run with the final test file. That run fails 10 of 22
tests; `lend_test_refusal_trace` is left out of it because round 1's tracepoint has no
`reason` argument. "Mutant" means `evidence/r2/mutation-<name>.log`: one change to the
final `privcmd-lend.c` that removes the fix, the full KUnit suite, then the restore.
Mutants are killed only by the named failing test, never by a bare non-zero exit.

### X-B1 (BLOCKER, confirmed): OPEN enabled the server before binding its ports

- Fix (commit 2, `lend_start()`): create the server, acquire and map the ioreq page, bind
  every `vp_eport` (lateeoi), `map_io_range(LEND)`, then `set_ioreq_server_state(enabled=1)`.
  The pre-enable claim scan is gone: a disabled server posts no request. Long DMOPs use
  `lend_dm_op_preemptible()` (see X-N1).
- Test `lend_test_open_order`: the test double now refuses `enabled=1` with `-EBUSY` until
  every vCPU's port is bound, as the xen lane's `ioreq_server_set_state()` does (`xen/common/ioreq.c:1148-1159` at `b8c34285628a`),
  and the recorded order must be NR_VCPUS, CREATE, ACQUIRE, BIND, BIND, RANGE_MAP, ENABLE,
  with the reverse teardown on success and on an enable failure.
- Round 1: fails, `lend_create()` returns `-16` (`-EBUSY`) at `privcmd-lend-test.c:335`.
  Final: passes.
- Mutant `M01-open-order` (round 1's order: map range, enable, then bind): killed by
  `lend_test_open_order`.

### X-B2 (BLOCKER, confirmed): the GFN maple tree was not in RCU mode

- Fix (commit 2, `lend_create()`): `mt_init_flags(&lend->gfns, MT_FLAGS_USE_RCU)`. The
  lifetime rule stays "erase from the tree, drain the workers, then free", now written in the
  file comment and next to the lockless `mtree_load()` in `lend_fault()`.
- Test `lend_test_lookup_rcu`: `mt_in_rcu(&lend->gfns)` on an opened window.
- Round 1: fails at `privcmd-lend-test.c:705` (false). Final: passes.
- Mutant `M02-gfns-rcu` (`mt_init_flags(..., 0)`): killed by `lend_test_lookup_rcu`.
- Limit: the test checks the tree mode the fix sets. A concurrent reader/writer race is not
  reproduced deterministically in KUnit.

### X-B3 = M-B1 (BLOCKER, confirmed): a slot was visible to faults before ADD could still fail

- Fix (commit 2, `lend_slot_add()`): index the slot in `lend->slots` first
  (`lend_slot_index()`, `xa_insert`), publish it in `lend->gfns` last
  (`lend_slot_publish()`, `mtree_store_range`); if publishing fails, `xa_erase()` it under
  `lend->lock`. A slot a fault worker can find is never freed on an error path.
- Test `lend_test_add_unwind`: static stubs make indexing fail, then publishing fail; each
  stub first runs a fault on the slot's GFN, as a worker would while ADD runs. The fault must
  FAIL with no MAP, both trees must stay empty, and the slot ID must be free afterwards.
- Round 1: fails at `privcmd-lend-test.c:1085`: the fault during the failing ADD was
  answered RETRY (`1`) after a MAP of the slot that ADD then freed unrevoked.
  Final: passes.
- Mutants `M03-publish-order` (round 1's order) and `M14-keep-index-on-failure` (no
  `xa_erase` when publishing fails): both killed by `lend_test_add_unwind`. M14's log also
  holds the KASAN report of the dangling slot it leaves, as expected for that mutant.

### X-B4 (BLOCKER, confirmed): the PV ioreq page was mapped as a borrower GFN

- Fix (commit 2, `lend_pv_map()`): `MMU_PT_UPDATE_NO_TRANSLATE` with `foreigndom` = the
  borrower, as `xen_remap_domain_mfn_array()` maps acquired resource frames. The hypercall
  goes through `lend_mmu_update()` (static stub hook in commit 3).
- Test `lend_test_pv_map` (CONFIG_XEN_PV): the recorded `mmu_update` must carry command
  `MMU_PT_UPDATE_NO_TRANSLATE` (3) in the low bits of `ptr`, the machine address of the
  page's 4 KiB PTE, `pte_val_ma(mfn_pte(mfn, PAGE_KERNEL))` and the borrower's domid.
- Round 1: fails at `privcmd-lend-test.c:748` (command bits 0, `MMU_NORMAL_PT_UPDATE`).
  Final: passes.
- Mutant `M04-pv-translate`: killed by `lend_test_pv_map`.
- Limit: the hypercall is a test double. The test does not show that Xen accepts the update.

### X-B5 = M-B2 (BLOCKER, confirmed): RAM mapped WC or UC was refused

- Fix (commit 2, `lend_classify()`): the cache class comes from the lender's PTE for RAM and
  MMIO alike: WB to `XEN_LEND_F_CACHE_WB`, WC to `CACHE_WC`, UC and UC- to `CACHE_UC`.
  WT and WP are refused (FAIL) with the reason `cache-wt` or `cache-wp` in
  `privcmd_lend_resolve`, other encodings with `cache-unknown`. shmem must still be RAM.
  The xen lane changed Xen to accept WC and UC for RAM (`xen/arch/x86/mm/mem_lending.c:533-536` and `:546-550` at `b8c34285628a`: any type for RAM, MMIO never write-back); the
  `XEN_LEND_F_CACHE_*` values did not change.
- Test `lend_test_cache_class`: the six PAT modes against a RAM frame and the local APIC's
  MMIO frame, read and write (24 cases), plus shmem.
- Round 1: fails for RAM mapped WC, UC- and UC, and for MMIO mapped WB
  (`-95` at `privcmd-lend-test.c:1137`, messages `RAM mode 1/2/3`, `MMIO mode 0`).
  Final: passes.
- Mutant `M05-cache-ram-wb-only` (round 1's rule: RAM only WB, MMIO never WB): killed by
  `lend_test_cache_class` (also by `lend_test_pmd_leaf`, whose WC RAM PMD it refuses).
- Note: MMIO that the lender maps WB is passed as `CACHE_WB`, as decided. The xen lane's
  header says Xen lends MMIO only WC or UC, so such a fault fails with Xen's error.

### X-M1 (MAJOR, confirmed): PMD/PUD leaves kept PSE where 4 KiB PTEs have PAT

- Fix (commit 2, `lend_follow_pfnmap()`): for `args.addr_mask != PAGE_MASK`, classify
  `pgprot_large_2_4k(args.pgprot)`.
- Test `lend_test_pmd_leaf` (needs CONFIG_TRANSPARENT_HUGEPAGE, now in `.kunitconfig`): a
  test device's `.huge_fault` maps 2 MiB of WC RAM as one PMD leaf; a fault inside it must be
  lent `CACHE_WC` with the right frame. The test also checks that the fixture really made a
  PMD leaf whose pgprot has `_PAGE_PSE` set.
- Round 1: fails at `privcmd-lend-test.c:1184` (FAIL: WC RAM refused, and PSE read as PAT).
  Final: passes.
- Mutant `M06-large-leaf` (no conversion, WC RAM still allowed): killed by
  `lend_test_pmd_leaf` (PSE turns WC into WP, `cache-wp`).

### X-M2 = M-M1 (MAJOR, confirmed): private and file-less VM_PFNMAP mappings were admitted

- Fix (commit 2, `lend_vma_class()`): every slot needs `vma->vm_file` and `VM_SHARED`;
  `-EOPNOTSUPP` at ADD, and FAIL at fault time (the class check in `lend_check_vma()`).
- Test `lend_test_pfnmap_admission`: a shared mapping of the test device (accepted), a
  private one, a file-less special mapping like `[vvar_vclock]`
  (`_install_special_mapping`), and a file-less one with `VM_SHARED`. ADD must be
  `-EOPNOTSUPP` for the last three, their faults FAIL with no MAP, and `lend_check_vma()` on
  each must refuse them at fault time.
- Round 1: fails at `privcmd-lend-test.c:1225` (all four admitted). Final: passes.
- Mutant `M07-pfnmap-file-shared` (round 1's checks): killed by `lend_test_pfnmap_admission`.

### X-M3 (MAJOR): `-ENOENT` after the borrower's servers were torn down

- Decision: keep "`-ESRCH` means done", never treat `-ENOENT` as done; the xen lane returns
  `-ESRCH` for every lending operation on a dying borrower before the server lookup.
  Recorded as fixed on the Xen side: at `b8c34285628a`, `xen/common/ioreq.c:684-686` (create), `:750-755` (destroy), `:957-959` and `:1026-1028` (map and unmap a LEND range), `:1183-1185` (lend_revoke), `xen/arch/x86/hvm/dm.c:54-55`, and `xen/arch/x86/mm/mem_lending.c:530-532` (lend).
- No Linux code change. Test `lend_test_revoke_errors` pins the contract: a revoke that
  returns `-ESRCH` deletes the slot without a shutdown and marks the window dead; one that
  returns `-ENOENT` quarantines the borrower (`remote_shutdown(SHUTDOWN_crash)`).
- Round 1: passes (the contract is round 1's behaviour). Final: passes.
- Mutant `M13-enoent-is-done` (the review's suggested change): killed by
  `lend_test_revoke_errors`.

### X-N1 (MINOR): long hypercalls not bracketed as preemptible

- Fix as decided (commit 2): `lend_dm_op_preemptible()` brackets with
  `xen_preemptible_hcall_begin()/end()` the DMOPs from process context (nr_vcpus, create,
  map/unmap range, enable, destroy, blockable revoke batches); `XENMEM_acquire_resource` is
  bracketed too. The non-blockable revoke is not.
- Refuted as a runtime issue on this kernel: on Linux 7.4 x86_64 the brackets are empty.
  `kernel/Kconfig.preempt:22-25` makes `PREEMPT_NONE` depend on `ARCH_NO_PREEMPT`,
  `:38-40` makes `PREEMPT_VOLUNTARY` depend on `!ARCH_HAS_PREEMPT_LAZY`, and
  `arch/x86/Kconfig:98` selects `ARCH_HAS_PREEMPT_LAZY`, so every x86 build has
  `CONFIG_PREEMPTION=y`. `include/xen/xen-ops.h:174-193` defines the brackets as empty
  inline functions in that case. The review's premise ("`!CONFIG_PREEMPTION`, standard on
  x86_64_defconfig") does not hold for this tree. The brackets matter only on a kernel where
  x86 still offers `PREEMPT_NONE` or `PREEMPT_VOLUNTARY`.
- Therefore no test can fail without them: `evidence/r2/xn1-object-equivalence.log` builds
  `privcmd-lend.o` (dom0 config, `CONFIG_PREEMPTION=y`, `CONFIG_XEN_PV=y`) with and without
  the brackets (mutant M15, line numbers kept): the disassembly is identical (4550
  instructions, `diff` exit 0). M15 is an equivalent mutant, not a killed one.

### M-M2 (MAJOR, confirmed): a driver that never maps a usable PTE made the borrower retry forever

- Fix (commit 2, `lend_follow_pfnmap()`): `fixup_user_fault()` with `FAULT_FLAG_REMOTE`
  (plus `FAULT_FLAG_WRITE` for writes); after each successful fixup the PTE is looked up
  again in the same request, at most `LEND_FIXUP_ROUNDS` (3) fixups. If the VMA lock was
  dropped, the VMA is looked up and checked again. If the PTE is still missing or read-only,
  the reply is FAIL with the reason `no-pte` or `read-only-pte` in `privcmd_lend_resolve` and
  one `pr_warn_ratelimited()` line ("domain N: cannot lend gfn 0x...: <reason>"). Only when
  the notifier sequence moved meanwhile is the reply RETRY (the M-M3 rule).
- Tests: `lend_test_pfnmap_fixup` (the device's fault handler must see `FAULT_FLAG_REMOTE`; a
  driver that maps nothing, or keeps the PTE read-only for a write, makes the access FAIL
  after 1 to 3 faults; once the driver maps a writable PTE the frame is lent writable) and
  `lend_test_refusal_trace` (the probe on `privcmd_lend_resolve` sees `no-pte`,
  `read-only-pte`, `none`, `cache-wt`, `cache-wp`).
- Round 1: `lend_test_pfnmap_fixup` fails at `privcmd-lend-test.c:1265` (no
  `FAULT_FLAG_REMOTE`), then RETRY instead of FAIL after 4 faults. Final: both pass.
- Mutants: `M08-fixup-unbounded` (RETRY instead of FAIL) killed by `lend_test_pfnmap_fixup`;
  `M09-fixup-not-remote` killed by `lend_test_pfnmap_fixup`; `M10-refusal-reason` (no reason
  recorded) killed by `lend_test_refusal_trace`.

### M-M3 (MAJOR): confirmed, frames were classified before the sequence check

- Confirmed with citations: `include/linux/hmm.h:60-66` says `hmm_pfn_to_page()` "must be
  called under the caller 'user_lock'", and a freed page's PV P2M entry changes when the
  balloon driver takes it (`drivers/xen/balloon.c:473` via
  `drivers/xen/mem-reservation.c:79`, `INVALID_P2M_ENTRY`) or a grant maps over it
  (`arch/x86/xen/p2m.c:720`, `FOREIGN_FRAME`). Round 1 ran `lend_classify()` (and
  `hmm_pfn_to_page()`) before `slot->lock` and `mmu_interval_read_retry()`, so a benign race
  could turn into FAIL.
- Fix (commit 2): `lend_fault_shmem()` keeps only the raw PFN (`hmm_pfn_to_phys()`), and
  `lend_fault_slot()` calls `lend_classify()` under `slot->lock` after
  `mmu_interval_read_retry()` passed. If the sequence moved, nothing is classified and the
  request is retried (RETRY after `LEND_FAULT_TRIES`), never FAILed.
- Test `lend_test_classify_locked`: the core MM frees the page right after it was looked up
  (real `madvise(MADV_DONTNEED)`), and the `lend_classify` double counts every call made
  outside `slot->lock` or with a moved sequence (and answers it as an invalid P2M entry would).
  The fault must end RETRY after one MAP from the second resolution, with no stale call.
- Round 1: fails at `privcmd-lend-test.c:1313` (FAIL, one stale classification).
  Final: passes.
- Mutant `M11-classify-unlocked` (classify in `lend_resolve()` again): killed by
  `lend_test_classify_locked`.

### M-N1 (MINOR, confirmed): a write fault did not need VM_READ

- Fix (commit 2, `lend_check_vma()`): every lend needs `VM_READ`, a write also `VM_WRITE`,
  as ADD already required.
- Test `lend_test_read_required`: a writable slot whose VMA lost `VM_READ` (as
  `mprotect(PROT_WRITE)` leaves it) must FAIL read and write faults with no MAP.
- Round 1: fails at `privcmd-lend-test.c:1338` (the write was lent). Final: passes.
- Mutant `M12-write-without-read` (round 1's check): killed by `lend_test_read_required`.

## 5. Interface for other lanes: what changed since round 1

Unchanged: the Linux UAPI (`include/uapi/xen/privcmd.h`, structs, ioctl numbers and the
errno table of `HANDOFF-round1.md` section 4), the `XEN_LEND_F_*` values and every frozen
number.

- Open order (xen lane, nested lane): DMOP `nr_vcpus`, `create_ioreq_server`
  (`XEN_DMOP_IOREQ_SERVER_LENDING`), `XENMEM_acquire_resource` (ioreq server, frame
  `ioreq(0)`, 1 frame), `EVTCHNOP_bind_interdomain` to every `vp_eport` (lateeoi handler),
  DMOP `map_io_range` (`XEN_DMOP_IO_RANGE_LEND`), then `set_ioreq_server_state(enabled=1)`.
  No claim scan after enabling. Close order unchanged. Xen refuses to acquire frame 0 until
  every vCPU of the borrower exists, and OPEN returns that error: open the window after the
  domain's vCPUs are created.
- PV ioreq page: `mmu_update` with `MMU_PT_UPDATE_NO_TRANSLATE` and `foreigndom` = the
  borrower, on the empty 4 KiB linear-map PTE of an unpopulated page.
- `XENMAPSPACE_lend` cache flags come from the lender's PTE for RAM and MMIO alike:
  WB to `CACHE_WB`, WC to `CACHE_WC`, UC and UC- to `CACHE_UC`. WT and WP (and any other
  encoding) are refused with FAIL. MMIO mapped WB is passed as `CACHE_WB`; Xen refuses it.
- Slot admission: every slot needs a shared file mapping (`vm_file` and `VM_SHARED`):
  shmem/memfd, or `VM_PFNMAP` of a device file. Private and file-less `VM_PFNMAP` mappings
  (such as `[vvar_vclock]`) get `EOPNOTSUPP` at ADD and FAIL at fault time.
- Fault replies: every lend needs `VM_READ`, a write also `VM_WRITE`. For `VM_PFNMAP`, a
  missing or read-only PTE is faulted in with `fixup_user_fault(FAULT_FLAG_REMOTE ...)` at
  most 3 times per request; then FAIL with reason `no-pte` or `read-only-pte`, unless the
  notifier sequence moved, which gives RETRY. Frames are classified under the slot mutex
  after the sequence check, so a classification failure is FAIL only for an unchanged
  mapping.
- Revoke: `-ESRCH` means done (window marked dead); every other error, including `-ENOENT`,
  crashes the borrower (`remote_shutdown(SHUTDOWN_crash)`) and marks the window dead.
- Trace event `privcmd_lend_resolve` (qa lane) has a new last field `reason`: `none`,
  `no-pte`, `read-only-pte`, `cache-wt`, `cache-wp` or `cache-unknown`. A refused frame also
  logs one rate-limited line: `xen:xen_privcmd: domain N: cannot lend gfn 0x...: <reason>`.
  `qa/lend-qa/lendqa/ftrace.py` checks only that its listed fields are present, so the
  extra field does not break it.
- Long DMOPs and `XENMEM_acquire_resource` are bracketed with
  `xen_preemptible_hcall_begin()/end()`, which are empty on this kernel (X-N1).

## 6. Verification (final HEAD `6ced75c76b17`)

| Check | Command | Result | Evidence |
|---|---|---|---|
| KUnit at the final HEAD (x86_64 QEMU with KVM; lockdep, KASAN, UBSAN, atomic-sleep from `drivers/xen/.kunitconfig`) | `scratch/r2/kunit.sh` = `./tools/testing/kunit/kunit.py run --kunitconfig=drivers/xen --arch=x86_64 --build_dir=../build/kunit --jobs=6` in the build container | 23/23 passed; 0 `BUG:`/`WARNING:`/circular-locking/`KASAN:`/`UBSAN:`/sleeping-function lines | `evidence/r2/kunit-final.log`, `evidence/r2/kunit-final-console.log` |
| Round 1 + seams, with the final tests (pre-fix run) | `scratch/r2/verify.sh` (`linux-r1` = `165ba9259` + `scratch/r2/seams.py`) | 22 run: 10 fail (`open_order`, `lookup_rcu`, `pv_map`, `add_unwind`, `classify_locked`, `cache_class`, `pmd_leaf`, `pfnmap_admission`, `pfnmap_fixup`, `read_required`), 12 pass; 0 splat lines | `evidence/r2/kunit-round1-seams.log`, `evidence/r2/kunit-round1-seams-console.log`, `evidence/r2/round1-seams.diff` |
| Mutants M01-M14 (one per fix, see section 4) | `scratch/r2/mutate.py` (table `mutants.py`) on `de425b167` | 14/14 killed by the named test; file restored clean after each | `evidence/r2/mutation-M*.log`, `evidence/r2/verify-summary.txt` |
| Code under test unchanged since the mutants and the round-1 run | `git diff de425b167 HEAD -- drivers/ include/trace include/uapi` | 0 lines (only the Xen mirror comments changed) | `evidence/r2/final-vs-verified.txt` |
| X-N1 brackets are empty on this kernel (equivalent mutant M15) | `scratch/r2/xn1-equiv.sh`: `privcmd-lend.o` with and without the brackets, `objdump -d` diff | identical code, 4550 instructions, `diff` exit 0 | `evidence/r2/xn1-object-equivalence.log` |
| Xen interface mirror vs the xen lane's final headers | `scratch/r2/sync.sh b8c34285628a`, then `scratch/mirror_check.py` | 11 blocks SAME, 0 differences, exit 0 | `evidence/r2/xen-header-sync.log`, `evidence/r2/xen-interface-mirror.log` |
| W=1 `drivers/xen`: unpatched, final, and commit 2 alone | `make -j6 O=... W=1 CONFIG_WERROR= drivers/xen/` (objects removed first) | all exit 0; lists identical: 1 = 1 = 1 (`manage.c:357` format-truncation, pre-existing upstream) | `evidence/r2/w1-drivers-xen-{base,final,commit2}.log`, `evidence/r2/w1-final.warnings-diff.txt`, `evidence/r2/w1-commit2.warnings-diff.txt` |
| Full kernel at the final HEAD (`CONFIG_WERROR=y`) | `make -j6 -s O=build/lend bzImage modules` | exit 0, 0 warnings | `evidence/r2/full-build-final.log` |
| sparse, unpatched vs final | `make -j6 O=... C=2 drivers/xen/`, sparse from git `0d159c10fe7d` (2026-11-16), image `localhost/lending-privcmd-sparse` | 52 / 53 files checked; lists identical: 5 = 5 pre-existing (`privcmd.c:587`, `:715`, `xen-pciback/pci_stub.c:757`, `:802`) | `evidence/r2/sparse-drivers-xen-{base,lend}.log`, `evidence/r2/sparse-final.warnings-diff.txt` |
| sparse negative control | drop `__user` from the ioctl cast, `C=1`, restore | `different address spaces` at `privcmd-lend.c`, gone after the restore | `evidence/r2/sparse-negative-control.log` |
| checkpatch `--strict` | `scripts/checkpatch.pl --strict <patch>`, and with `--no-signoff` | 1 ERROR per patch: missing `Signed-off-by` (lane rule); 0 errors with `--no-signoff`; warnings/checks 2/20, 1/21, 2/0, the same counts as round 1 (trailer, trace-macro style, Xen header types) | `evidence/r2/checkpatch-000N.log`, `evidence/r2/checkpatch-000N-nosignoff.log` |
| No pin or page reference; UAPI unchanged | `git show HEAD:drivers/xen/privcmd-lend.c | grep -nE 'pin_user_pages|get_user_pages|...'`; `git diff 165ba9259 HEAD -- include/uapi/xen/privcmd.h` | no match (exit 1); 0 diff lines. Round 1's compat layout check (`evidence/uapi-compat-layout.log`) therefore still holds | `evidence/r2/grep-forbidden-apis.txt` |
| Artifacts rebuilt from the final HEAD | `scratch/r2/art.sh` (round-1 `art/` copied to `art-round1/` first) | exit 0; release `7.4.0-rc6-privcmd-lending-g6ced75c76b17`; 21 modules; requested options set, KUnit off; `xen-privcmd.ko` byte-identical across the rebuild (vmlinux relinks for the container hostname, section 3) | `evidence/r2/art-noop-rebuild.log`, `evidence/r2/art-config-check.txt`, `art/BUILD-INFO` |

Test doubles, labelled: every hypercall (`lend_dm_op`, `lend_hyp_map`, `lend_mmu_update`,
the ioreq page mapping, the event channel binding), the work queue, and, in single tests,
`lend_resolve`, `lend_classify`, `lend_slot_index` and `lend_slot_publish` are KUnit static
stubs. The memory, the VMAs, the page tables, the MMU notifiers and the invalidations
(`madvise`, `munmap`, `mprotect`-like flag changes) are the real core MM of the test kernel.
The `VM_PFNMAP` tests use a test device file over system RAM pages; the MMIO cases use the
local APIC's frame for classification only.

## 7. Not done, and why

- No run on Xen: the nested lane owns it. The PV `mmu_update` with
  `MMU_PT_UPDATE_NO_TRANSLATE`, the new open order against the real `-EBUSY` rule, real
  `add_to_physmap_batch` with WC/UC RAM, and `-ESRCH` from a dying borrower are checked only
  against test doubles and the xen lane's source.
- X-N1 has no failing test and no killed mutant: on Linux 7.4 x86_64 the brackets are empty,
  so no test can observe them (section 4, X-N1). It is refuted as a runtime issue with
  citations, and the code is applied as decided.
- X-M3 needed no Linux change, so its test passes on round 1 too; the fix is Xen's.
- `lend_test_refusal_trace` (the trace half of M-M2) was not run on round 1, whose
  tracepoint has no `reason` argument; `lend_test_pfnmap_fixup` is M-M2's failing test.
- X-B2's race itself (lockless `mtree_load()` against a node rewrite) is not reproduced; the
  test checks the RCU mode that removes it.
- No `tools/testing/selftests`: they would need Xen.
- No review was launched by this lane: the orchestrator runs the Gemini reviews (COMMON.md,
  REVIEWS).

## 8. Open risks and requirements on other lanes

- A driver whose fault handler invalidates its own range on every fault would make each
  request end in RETRY (the sequence moved), so the borrower could retry indefinitely. Each
  request is bounded (4 resolutions, 3 faults each); the decided M-M3 rule makes a moved
  sequence RETRY, not FAIL.
- The cache class compares the PTE with the kernel's canonical encoding of each mode
  (`cachemode2protval()`); `pgprot2cachemode()` is not exported to modules. A
  non-canonical encoding is refused as `cache-unknown` (FAIL), never lent with a guessed type.
- nested lane: OPEN now fails with Xen's error if any port cannot be bound before enabling;
  check `privcmd_lend_window ... open` appears only after all binds.
- xen lane: privcmd relies on `-ESRCH` for every lending operation on a dying borrower
  (lend_revoke, unmap_io_range, destroy) and on `-EBUSY` for enabling before all ports are
  bound; both are in the xen lane's final source (section 4, X-B1 and X-M3).
- qa lane: `privcmd_lend_resolve` gained the field `reason` (section 5). `frame` remains the
  machine frame (PV) or own GFN (translated): salt it before publishing.
- Build-host paths in evidence logs are lab paths, not secrets.
