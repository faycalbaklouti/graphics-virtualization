# Linux gntdev: restrict a file to one domain (round 5)

**Outcome:** three patches on Linux master `b83b037f` (7.4-rc6). Patch 1, new in round 5, fixes a bug in existing upstream code: `gntdev_ioctl_grant_copy()` reads the uninitialized `writeable` flag of a new copy batch. Under `slab_debug=P`, UBSAN reports "load of value 107 is not a valid value for type '_Bool'"; the patch carries `Fixes: d6bbc2ff68fd` and `Cc: stable@vger.kernel.org`. Patches 2 and 3 are round 4's two patches, unchanged. They add `IOCTL_GNTDEV_RESTRICT_DOMID`, modelled on `IOCTL_EVTCHN_RESTRICT_DOMID`: once set, an open `/dev/xen/gntdev` file can only map, copy, export or import grant references of that one domain. Round 5 is the final round. With `slab_debug=P`, KUnit passes 17 of 17 tests, where round 4 failed 1 with the UBSAN report, and 20 plain boots pass 17 of 17 (QEMU with KVM, no Xen). Round 4's results for the restriction stand, because its two patches are unchanged: 17 of 17 on a uniprocessor and on a four-vCPU SMP kernel, a boot as a Xen PV dom0 that passes the 2 domain-check tests and skips the 15 ioctl tests, and 37 mutants killed. The independent Gemini review of round 5 accepted it with no findings. Nothing here used real grants, Qubes or bare metal.

The lane's handoff (`receipt.tar.xz: HANDOFF.md`) has every round with its commands; its newest section, Round 5 (`receipt.tar.xz: HANDOFF.md`, section "Round 5"), comes first. The patches are in [`patches/`](patches/) (round 4's in `receipt.tar.xz: patches-round4/`), the files that the round-5 results cite in [`evidence/`](evidence/), and round 5's scripts in `receipt.tar.xz: scratch/`.

## Round 5: a fix to existing gntdev code

- **The bug.** `gntdev_ioctl_grant_copy()` allocates a copy batch and does not set its `writeable` flag. On some paths the batch is released before any page was pinned, and `unpin_user_pages_dirty_lock()` then gets the uninitialized flag with 0 pages. Nothing is unpinned or dirtied, so nothing breaks today, but loading the flag is undefined behaviour. The series' own test `gntdev_test_copy_killed` reaches it: under `slab_debug=P`, UBSAN reports "load of value 107 is not a valid value for type '_Bool'" (107 is 0x6b, the slab poison byte).
- **Who found it.** The R4.3 kernel lane found it and proposed the one-line fix; this lane wrote the commit message for upstream. That lane's records are not published yet; the handoff (`receipt.tar.xz: HANDOFF.md`, section "Round 5") cites them.
- **The fix**, patch [`0001`](patches/0001-xen-gntdev-initialize-the-writeable-flag-of-a-new-co.patch), initializes the flag in one line. Its message names the stock paths that load the flag, says why nothing breaks today, and carries `Fixes: d6bbc2ff68fd ("xen/gntdev.c: Convert get_user_pages*() to pin_user_pages*()")` and `Cc: stable@vger.kernel.org` (`receipt.tar.xz: evidence/round5/fix-commit.txt`).
- **The Fixes tag.** In a blobless clone of the upstream history, `git blame` of the line and `git log -S` both give `d6bbc2ff68fd` (v5.10-rc1). The earlier commit that added the flag, `779055842da5`, read it only inside the loop over the batch's pages (`receipt.tar.xz: evidence/round5/fixes-commit.txt`). checkpatch run against that history accepts the tag, and a copy with one word of the subject changed gets 1 `BAD_FIXES_TAG` ([`checkpatch-fixes-tag-summary.txt`](evidence/round5/checkpatch-fixes-tag-summary.txt)). The round-5 review checked the tag against the history too.
- **Round 4's two patches follow unchanged.** `git range-diff` gives `=` for both, and the tree differs from round 4 by the one fix line (`receipt.tar.xz: evidence/round5/range-diff-round4-vs-round5.txt`).
- **No stock-kernel reproduction.** User space can reach the read on stock kernels, but the only observed report comes from the series' KUnit test, which runs the stock path on a new batch.

## Interface

- UAPI, `include/uapi/xen/gntdev.h` (patch 1): `struct ioctl_gntdev_restrict_domid { domid_t domid; };` and `#define IOCTL_GNTDEV_RESTRICT_DOMID _IOC(_IOC_NONE, 'G', 13, sizeof(struct ioctl_gntdev_restrict_domid))`, value `0x2470d` on x86 and Arm ([`ioctl-number-probe.log`](evidence/ioctl-number-probe.log)). `'G'` 13 is a draft number, free on master.
- The restriction is set once per open file and never lifted. An already restricted file gets `-EACCES` (before the argument is read), a bad pointer `-EFAULT`, and domain 0 or a reserved ID (`DOMID_SELF` included) `-EINVAL`.
- On a restricted file, `MAP_GRANT_REF`, `GRANT_COPY`, `DMABUF_EXP_FROM_REFS` and `DMABUF_IMP_TO_REFS` fail with `-EPERM` before changing anything when they name another domain. `SET_UNMAP_NOTIFY` fails with `-EPERM` for every action.
- Ordering: those five requests hold a per-file `restrict_sem` for reading, and the restriction takes it for writing (killably). Once `IOCTL_GNTDEV_RESTRICT_DOMID` has returned 0, every request that was running has finished and every later one sees the restriction. The other requests (`UNMAP_GRANT_REF`, `GET_OFFSET_FOR_VADDR`, `DMABUF_EXP_WAIT_RELEASED`, `DMABUF_IMP_RELEASE` and unknown ones) take no semaphore; none of them creates grant access.
- Unrestricted files behave as before. Grant references inserted and dma-bufs created before the restriction stay usable, as bound event channels do after `IOCTL_EVTCHN_RESTRICT_DOMID`.
- Patch 2 adds the KUnit tests and their switch `XEN_GNTDEV_KUNIT_TEST`, which needs the driver built in (`XEN_GNTDEV=y`).

## Results of round 5 (final head `8b843308a196`)

| Check | Result | Evidence |
|---|---|---|
| Failing baseline: KUnit on round 4 with `--kernel_args slab_debug=P` | exit 1, 16 of 17: `gntdev_test_copy_killed` fails; the console shows "UBSAN: invalid-load in" `drivers/xen/gntdev.c:858:2` and "load of value 107 is not a valid value for type '_Bool'"; 2 report lines | [`kunit-r4-slab_debug_P.log`](evidence/round5/kunit-r4-slab_debug_P.log), [`kunit-r4-slab_debug_P.raw.log`](evidence/round5/kunit-r4-slab_debug_P.raw.log) |
| KUnit on round 5 with `slab_debug=P` | exit 0, 17 of 17, 0 report lines | [`kunit-r5-slab_debug_P.log`](evidence/round5/kunit-r5-slab_debug_P.log), [`kunit-r5-slab_debug_P.raw.log`](evidence/round5/kunit-r5-slab_debug_P.raw.log) |
| 20 plain boots of the same kernel (`kunit.py exec`; every log names bzImage `57d1a7de2a48`) | all 20 pass 17 of 17, with no failed test and 0 report lines | `receipt.tar.xz: evidence/round5/plain/`, [`kunit-summary.tsv`](evidence/round5/kunit-summary.tsv), [`plain-boots-count.txt`](evidence/round5/plain-boots-count.txt) |
| Mutant: round 5 without the fix line (its tree is round 4's) | killed by `gntdev_test_copy_killed`: exit 1, 16 of 17, the same UBSAN report and value 107 | [`mutant-setup.log`](evidence/round5/mutant-setup.log), `receipt.tar.xz: evidence/round5/mutant-no-fix.diff`, [`kunit-mutant-no-fix-slab_debug_P.log`](evidence/round5/kunit-mutant-no-fix-slab_debug_P.log) |
| The report pattern matches reports (round 3's `receipt.tar.xz: scratch/r3-reports.sh`, unchanged) | 15 of 15 report samples match; 0 of 6 banner lines match | [`reports-selftest.txt`](evidence/round5/reports-selftest.txt) |
| `checkpatch.pl --strict`, with and without `--no-signoff` | patches 2 and 3: the same findings as round 4's patches 1 and 2. Patch 1, run with the upstream history available: "1 errors, 1 warnings, 0 checks", only `MISSING_SIGN_OFF` and `BAD_SIGN_OFF` (the `Co-authored-by` line). In the shallow lane clone checkpatch cannot find `d6bbc2ff68fd` and adds `UNKNOWN_COMMIT_ID` | [`checkpatch-compare.txt`](evidence/round5/checkpatch-compare.txt), [`checkpatch-strict-0001.log`](evidence/round5/checkpatch-strict-0001.log) to [`checkpatch-strict-no-signoff-0003.log`](evidence/round5/checkpatch-strict-no-signoff-0003.log), [`checkpatch-fixes-tag-history.log`](evidence/round5/checkpatch-fixes-tag-history.log) |
| The Fixes tag check can fail | the subject with one word changed: 1 `BAD_FIXES_TAG` against the history, 0 in the shallow clone | [`checkpatch-fixes-tag-summary.txt`](evidence/round5/checkpatch-fixes-tag-summary.txt), [`checkpatch-fixes-tag-negative-control-history.log`](evidence/round5/checkpatch-fixes-tag-negative-control-history.log), [`checkpatch-fixes-tag-negative-control-shallow.log`](evidence/round5/checkpatch-fixes-tag-negative-control-shallow.log) |
| `make W=1 drivers/xen/`, base and round 5, module and built-in configs, `CONFIG_WERROR` off | all 4 builds exit 0 and compile `gntdev.o`, each with the same single pre-existing warning, `manage.c:357:60` `-Wformat-truncation`; the base-vs-round-5 and round-4-vs-round-5 warning diffs are empty | [`w1-base.log`](evidence/round5/w1-base.log), [`w1-final.log`](evidence/round5/w1-final.log), [`builtin-w1-base.log`](evidence/round5/builtin-w1-base.log), [`builtin-w1-final.log`](evidence/round5/builtin-w1-final.log), [`w1-warnings-round4-vs-round5.diff`](evidence/round5/w1-warnings-round4-vs-round5.diff) |
| The exported patches are the tested code | `git am` of the three patches onto `b83b037f9` gives the tree of the branch, each commit with the same author and message; 0 `Signed-off-by` lines and one `Co-authored-by` per patch | [`export-reproduces-branch.log`](evidence/round5/export-reproduces-branch.log) |
| The orchestrator's own check | patch sums 3 OK; round 4's export kept; the patches apply and give the lane's tree; the `Fixes:` and `Cc:` lines present; KUnit 17 of 17 plain and with `slab_debug=P`, 0 console problem lines; its own one-site mutant (no initialization of the flag) fails `gntdev_test_copy_killed` with the UBSAN report and value 107 | [`verify-gntdev-r5.out`](evidence/orchestrator/verify-gntdev-r5.out), script `receipt.tar.xz: evidence/orchestrator/verify-gntdev-r5.sh` |

Not rerun in round 5, because the series' code is unchanged and only the fix line is new: sparse, the WERROR and full builds, the SMP run, the PV dom0 run, the stall harness and round 4's 37 mutants (handoff, round 5, "Not done, and open risks"). Their round-4 results follow.

## Results of round 4 (head `af3d1158edb3`)

| Check | Result | Evidence |
|---|---|---|
| KUnit: `kunit.py run --arch=x86_64 --kunitconfig=drivers/xen`, QEMU with KVM; lockdep, KASAN, UBSAN, `DEBUG_RWSEMS` and `DEBUG_ATOMIC_SLEEP` on | 17 of 17 pass; 0 report lines in the raw kernel log (the report pattern first passed its self-test: 15 of 15 report samples, 0 of 6 banner lines) | [`kunit-final.log`](evidence/kunit-final.log), [`kunit-final.raw.log`](evidence/kunit-final.raw.log), [`kunit-reports.txt`](evidence/kunit-reports.txt) |
| The same on an SMP kernel with four vCPUs (`--kconfig_add CONFIG_SMP=y`, QEMU `-smp 4`) | 17 of 17 pass | [`kunit-final-smp.log`](evidence/kunit-final-smp.log), [`kunit-final-smp.raw.log`](evidence/kunit-final-smp.raw.log) |
| Failing baseline: the round-4 tests on the round-3 code (`4e96f23ad6b0`) | 16 pass, 1 fails: `gntdev_test_unlocked_requests`, on its deadline for each of the five requests that round 3 made wait | [`kunit-r3-code-r4-tests.log`](evidence/kunit-r3-code-r4-tests.log), [`r3-code-r4-tests.diff`](evidence/r3-code-r4-tests.diff) |
| Booted as a PV dom0 with two vCPUs under Debian 13's Xen 4.20, in QEMU | `xen_gntdev_restrict_check`: 2 of 2 pass; the 15 tests of `xen_gntdev_restrict_ioctl` are skipped with "kunit_vm_mmap() does not work in a Xen PV domain" | [`pv-final.log`](evidence/pv-final.log), [`pv-final.ktap.log`](evidence/pv-final.ktap.log), [`pv-final.build.log`](evidence/pv-final.build.log) |
| Mutants, KUnit | 32 of 32 killed, each by a test named for it; the unmutated tree passes 17 of 17 before and after | [`mutation-summary.txt`](evidence/mutation-summary.txt), table [`mutants-round4.json`](evidence/mutants-round4.json) |
| Mutants, stall harness (fault injection that makes the test's second thread late) | m39-m41 killed by a KASAN use-after-free report; the round-3 code reproduces the MINOR finding of the round-3 review | [`stall-summary.txt`](evidence/stall-summary.txt), table [`mutants-round4-stall.json`](evidence/mutants-round4-stall.json) |
| Kconfig check, m26, and m27 in the PV dom0 | the test is dropped with `XEN_GNTDEV=m` and kept with `=y`; m26 killed by the check; m27 (PV skip removed) killed by `gntdev_test_dmabuf_exp` | [`kconfig-check-final.log`](evidence/kconfig-check-final.log), [`kconfig-check-mut-m26.log`](evidence/kconfig-check-mut-m26.log), [`mutation-f4-summary.txt`](evidence/mutation-f4-summary.txt), [`pv-mut-m27.log`](evidence/pv-mut-m27.log), table [`mutants-round4-f4.json`](evidence/mutants-round4-f4.json) |
| `make W=1 drivers/xen/`, unpatched and final, module and built-in configs; patch 1 alone | all exit 0 with the same single pre-existing warning, `manage.c:357:60` `-Wformat-truncation`; the warning diffs are empty | [`w1-base.log`](evidence/w1-base.log), [`w1-final.log`](evidence/w1-final.log), [`builtin-w1-base.log`](evidence/builtin-w1-base.log), [`builtin-w1-final.log`](evidence/builtin-w1-final.log), [`patch1-alone-w1.log`](evidence/patch1-alone-w1.log), `*-vs-*.diff` |
| The same W=1 build with `CONFIG_WERROR=y` | unpatched and final both stop with exit 2 at the same pre-existing `manage.c:357` error | [`w1-werror-base.log`](evidence/w1-werror-base.log), [`w1-werror-final.log`](evidence/w1-werror-final.log) |
| `drivers/xen/` built in with `CONFIG_WERROR=y`; full x86_64 build with `CONFIG_WERROR=y` | both exit 0, no warning | [`builtin-werror-final.log`](evidence/builtin-werror-final.log), [`full-build-final.log`](evidence/full-build-final.log), [`full-build-final.warnings.txt`](evidence/full-build-final.warnings.txt) |
| sparse on `drivers/xen/`, unpatched and final | 53 files checked in each, the same 5 pre-existing warnings | [`sparse-upstream-base.log`](evidence/sparse-upstream-base.log), [`sparse-upstream-final.log`](evidence/sparse-upstream-final.log), [`sparse-upstream-warnings-base-vs-final.diff`](evidence/sparse-upstream-warnings-base-vs-final.diff) |
| `checkpatch.pl --strict` | per patch the missing `Signed-off-by` that the submitter adds and the non-standard `Co-authored-by`; in patch 2 the MAINTAINERS question; 0 errors with `--no-signoff` | [`checkpatch-strict-0001.log`](evidence/checkpatch-strict-0001.log), [`checkpatch-strict-0002.log`](evidence/checkpatch-strict-0002.log), `checkpatch-strict-no-signoff-*.log` |
| The exported patches are the tested code | they apply to the base and give the tree of the branch | [`patches-apply-check-on-base.log`](evidence/patches-apply-check-on-base.log), [`export-reproduces-branch.log`](evidence/export-reproduces-branch.log) |

**Test doubles.** The KUnit kernel runs without Xen. The open file is a zeroed `struct file`, the misc device a `kunit_device_register()` device, and `gntdev_alloc_map()` is replaced through a KUnit static stub with a map that has no pages. Three tests start a second thread that borrows the test's address space and, when asked, has `SIGKILL` pending. The stall harness's delay and linger test are fault injection, used only in those runs. No hypercall is made or simulated in any run, the PV dom0 run included: none of these results is a grant or hypervisor result.

## What this does not show

- No test with real grants: no Xen with a second domain ran this series, and the nested lending run does not use it.
- Round 5's fix ran only under KUnit, on kunit.py's uniprocessor kernel in QEMU with KVM, without Xen. No stock kernel was shown to load the flag from user space.
- In a Xen PV domain the ioctl tests are skipped, because KUnit's `kunit_vm_mmap()` does not work there, and the PV dom0 kernel has neither KASAN nor lockdep.
- The mutants and the stall harness used kunit.py's uniprocessor kernel; only the final tree also ran on SMP.
- The check of the round-3 MINOR finding is a fault-injection harness, not a committed test. Its verdicts rest on 25 s and 40 s margins against 10 s deadlines.
- No arm64 build, nothing in Qubes, nothing on bare metal. The cost of `restrict_sem` on the five read-side requests was not measured.
- This series and the [privcmd lending series](../privcmd-lending/README.md) each add a new `drivers/xen/.kunitconfig`. A tree that carries both needs one merged file; applying the second series fails on that path (handoff, round 2).

## Reviews

| Round | Reviewer | Task | Route | Verdict | Findings | Outcome | Review |
|---|---|---|---|---|---|---|---|
| 2 | orchestrator | `st_01a25a1c` | direct Gemini (`google/gemini-4-carbon`) | REJECT | 4: 1 BLOCKER (a restricted file could arm `UNMAP_NOTIFY_CLEAR_BYTE`, which can make dom0 write through an unmapped or read-only kernel mapping), 1 MAJOR (a request that had read the restriction could use another domain after the restriction returned), 2 MINOR | fixed in round 3, each with a test that fails on the round-2 code | [`review-round2.md`](evidence/reviews/review-round2.md) |
| 3 | the lane | `st_01a25a4f`, `st_01a25a6b` | direct Gemini | incomplete: connection resets and an empty turn | none | - | [ledger excerpt](evidence/reviews/review-ledger-excerpt.md) |
| 3 | orchestrator | `st_01a25a86` | direct Gemini | ACCEPT-WITH-FIXES | 2: 1 MAJOR (`restrict_sem` held across dma-buf waits could deadlock with a queued restriction), 1 MINOR (test thread lifetime) | fixed in round 4 | [`review-round3.md`](evidence/reviews/review-round3.md) |
| 4 | the lane | `st_01a25ab0` | `gemini-carbon` category, `google/gemini-4-carbon` | ACCEPT, no findings | its note that the KUnit kernel was uniprocessor led to the SMP run | no orchestrator review of round 4 exists | [`review-round4-lane.txt`](evidence/reviews/review-round4-lane.txt) |
| 5 | orchestrator | `st_01a25b64` | direct Gemini (`gemini-carbon`) | ACCEPT | 0 | it checked the `Fixes:` tag against the history and confirmed the upstream follow-up below by reading | `receipt.tar.xz: evidence/reviews/review-round5.md`, ledger excerpt (`receipt.tar.xz: evidence/reviews/review-ledger-excerpt-r5.md`) |

No Fable review exists: the provider's safeguards stopped Fable reviews of this subject twice, so they are recorded as incomplete and are not retried ([ledger excerpt](evidence/reviews/review-ledger-excerpt.md), line 5).

## Upstream follow-up: unmap notification on an unrestricted file (not fixed here)

The handoff (round 3) states it like this. By reading the base code (`b83b037f9`, `drivers/xen/gntdev.c`), the dom0 fault of the round-2 BLOCKER is reachable from an unrestricted file, such as one opened by dom0 root; neither path depends on the restriction, and this series does not change them:

- **Read-only mapping after the notification:** `MAP_GRANT_REF`, `SET_UNMAP_NOTIFY` with `CLEAR_BYTE`, then `mmap(PROT_READ)` and `munmap()` make the kernel write to a page that a PV dom0 maps read-only in its linear map.
- **Partly failed mapping:** `gntdev_mmap()` unmaps the whole range after a partial failure, and `__unmap_grant_pages()` clears the byte in a page whose grant never mapped.

Any process that can open `/dev/xen/gntdev` can do this. The lane did not check who can open it on Qubes OS and did not run either sequence, because no Xen with a second domain was available. It is found by reading, not demonstrated. The handoff's possible fix: refuse a read-only mapping of a map with `CLEAR_BYTE` armed in `gntdev_mmap()`, and clear the byte in `__unmap_grant_pages()` only if that page's grant was mapped.

A second reader confirmed it, again by reading: the round-5 review found that on `b83b037f` in a PV dom0 an unrestricted file reaches the write in `__unmap_grant_pages()` (`drivers/xen/gntdev.c:446-456`). It needs a separate upstream fix: this series only makes restricted files refuse `SET_UNMAP_NOTIFY` and leaves unrestricted files as they are. Found by reading, not run.

A second follow-up for KUnit itself: `kunit_attach_mm()` does not work in a Xen PV domain (seen in dom0).

## Open risks

- `IOCTL_GNTDEV_RESTRICT_DOMID` can still wait for one of the five read-side requests parked in a user-space fault (userfaultfd, FUSE); that wait is killable.
- Draft ABI (`'G'` 13), domain-ID reuse, domain 0 refused, grant references inserted before the restriction stay usable, and possible objections to patch 2's test hooks. Three tests start a kernel thread that borrows the test's address space, and two of them send it a fatal signal.

These are the handoff's round-4 open risks, which keep those of rounds 2 and 3. Its round-5 section adds no new open risk.

## Builds

Not published; named by SHA-256 ([`full-build-final.artifacts.txt`](evidence/full-build-final.artifacts.txt), [`kunit-final.artifacts.txt`](evidence/kunit-final.artifacts.txt)). Full x86_64 build of round 4's tree, release `7.4.0-rc6-gaf3d1158edb3`, GCC 16.2.1 (round 5 made no full build):

| File | SHA-256 | Build ID |
|---|---|---|
| `arch/x86/boot/bzImage` | `0799023b942a24953fc9f42c38334a9fe3fc05b0797f039dd78969b85c955992` | |
| `vmlinux` | `c3b0cadf528a2887149dfb4e11dde31c350572dff61819fbb473ddb72f3b2240` | `d44494602badc8bab63d1f07743c2f3b5f643578` |
| `drivers/xen/xen-gntdev.ko` (0 KUnit suites) | `8fc3ae908e8bf1f84cbba949f071f38c949a67ea413414bafdfb4a21afee53c0` | `ef63c8028268ef20dca880fa343d4602df1207c5` |
| KUnit kernel `bzImage` (driver built in, lockdep, KASAN, UBSAN) | `26976269c04f2cd09553dfca9741da53aa75e0a12336bf4083d5ea82d47e4a89` | vmlinux `c82ad57b1664a35e237367fe2a878f775c7e96e2` |
| Round 5's KUnit kernel `bzImage` (the `slab_debug=P` run and the 20 plain boots; `receipt.tar.xz: evidence/round5/kunit-artifacts.txt`) | `57d1a7de2a482ed4f527fc16bfcf5d35f5271ea53e35f5530fc7ad7b9340ecd7` | vmlinux `a1d815675e0d8d36ee931cf3d20e87623c47494f` |

## Reproduce

```sh
git clone https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git
cd linux
git checkout b83b037f934ea2bca81cc159e11e6814bb435ac7
git am ../components/gntdev-restrict/patches/000[123]-*.patch
./tools/testing/kunit/kunit.py run --arch=x86_64 --kunitconfig=drivers/xen
./tools/testing/kunit/kunit.py run --arch=x86_64 --kunitconfig=drivers/xen --kconfig_add CONFIG_SMP=y --qemu_args='-smp 4'
./tools/testing/kunit/kunit.py run --arch=x86_64 --kunitconfig=drivers/xen --kernel_args slab_debug=P
```

The lane's exact command lines are at the top of each log. The PV dom0 run boots Xen and the dom0 kernel in QEMU with multiboot; the handoff ("PV dom0 harness") describes it.

## Source pins

| | |
|---|---|
| Linux | master `b83b037f934ea2bca81cc159e11e6814bb435ac7` (7.4-rc6, committed 2026-12-08; [`../privcmd-lending/evidence/export-reproduces-branch.txt`](../privcmd-lending/evidence/export-reproduces-branch.txt)) |
| Series, round 5 | `416e87d478955127e6a8c9b621aed06f1ea97061` (patch 1), `5a8b5d469ddec32b190877a753376ea7bdcfe749` (patch 2), `8b843308a196b4df9515312614c68e3b32890eae` (patch 3), branch `gntdev-restrict` in the lane's clone, not pushed |
| Series, round 4 | `bfc4a255923389ac3c785f4b55a3952994ded5b3` (patch 1), `af3d1158edb32ed7e42a9acdcc57fd1c6d3bd46e` (patch 2), kept as branch `gntdev-restrict-r4`; its patches are in `receipt.tar.xz: patches-round4/` |
| Xen for the PV dom0 run | Debian 13's `xen-hypervisor-4.20-amd64` `4.20.4+63-g7abfd2bce2-0+deb13u1`, unpacked ELF SHA-256 `ae1a6330c458d07877a160fa06ec8be8072f2603e129d3a71f025ff6e20ae7de` (handoff, round 3) |
| Patch SHA-256 | [`patches/SHA256SUMS`](patches/SHA256SUMS) |

## Receipt

[`receipt.tar.xz`](receipt.tar.xz) is optional and not needed for review. It holds round 4's patches (`patches-round4/`); the lane's handoff, updated for round 5 (`HANDOFF.md`), and its published round-4 version (`HANDOFF-round4.md`); the round-5 review and ledger excerpt; round 5's scripts and their outputs (`scratch/`), its mutation diff, the orchestrator's check script and round 5's other records. A file cited as `receipt.tar.xz: <path>` is the member at `<path>`. `SHA256SUMS` lists the receipt, and `receipt.SHA256SUMS` lists every member with its SHA-256. To unpack and check it:

```sh
sha256sum -c SHA256SUMS
mkdir receipt && tar -xJf receipt.tar.xz -C receipt
(cd receipt && sha256sum -c ../receipt.SHA256SUMS)
```
