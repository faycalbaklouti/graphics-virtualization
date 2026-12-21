Verdict: REJECT

# Track 4, Round 2: GPU hang attribution and desktop notification

An incomplete Intel capture can still single out one qube. AMD records who submitted a job, but the record does not establish that the job alone held up the GPU. The observer can also put a block back after the user clears it.

Keep automatic killing and blocking off for records that lack positive evidence of exclusive responsibility. The safer fallback already exists for xe and nouveau: log the record and count it toward an alarm. Fix delivery and notification before relying on either as the user's recovery path.

I found 3 BLOCKER, 8 HIGH, 11 MEDIUM, 5 LOW and 1 NIT items. Two HIGH items are inherited kernel defects, not regressions in this series. The verdict does not depend on them. These are review severities, not claims of a demonstrated cross-qube attack.

## What I checked

Independent review, 18 December 2026. I checked the 32 closure rows and all 29 findings from my earlier review. I read patches 0122 through 0126, their applied sources and callers, the units, tests, fixtures, mutation runner and build records. I did not change sources or commits.

| Input | Revision or SHA-256 |
|---|---|
| Linux 7.3.7 head | `887446f8e246c5e93a93f213eb8acc4a76a5addf` |
| Kernel tree | `d6b899e7a24fc1ae23f6c6163248157738dec586` |
| Lab base | `97f58d61efc957e2d0b99b920ffaccb3ab3362f6` |
| `HANDOFF.md` | `642b31b8876ff7466446d2ee49ecea01bf5c4915ba132ab1897b94d5cea35d3f` |
| `patches/kernel/SHA256SUMS` | `e68779198d20770ba4fcc258a30ddc2c86496977c76790548e54802158eca025` |
| `units/SHA256SUMS` | `580217f2c36525828d33e232088ef73ccf1ae19a7f06cc5f53fddbf98e493f43` |
| `tests/mutants.py` | `1a4f59233f1b807acb7f7daf2e72cf77dd97b0440f84dce1044c714754f3e64c` |

Paths are relative to this run. `launch` means `units/qubes-virtgpu-launch`. `notify` means `units/qubes-virtgpu-notify`. Kernel paths start at `src/linux-7.3.7/`. Driver paths start at `drivers/gpu/drm/`. I use `amdgpu/` for `amd/amdgpu/`. A test filename alone is under `tests/`.

I distinguish source traces from observed results. The additional cases below ran the real Python code with synthetic records, service properties, clocks, I/O failures and notification doubles. A block in these cases means a feature write to the fixture. No guest, GPU, real qubesd, systemd service lifecycle or desktop was involved.

## Answers to the ten questions

1. **Unit identity.** I found no way for an ordinary task in another restricted unit to choose both fields on the stated x86-64, cgroup v2 setup. The kernel samples the task's real UID in the initial user namespace and its default cgroup. Passing a descriptor does not transfer either. The host has no capabilities, cannot gain privileges on exec, restricts new namespaces and has no writable delegated cgroup tree. This assumes a trusted service manager, no privileged migration and a separate cgroup per invocation. RCU protects lifetime, not a transaction across UID, group membership and an external move. A retained cgroup is not an invocation ID. A generic assertion about all tasks, helpers or kernel work would be too strong. See K5, O2 and O4.

   `drm_drv.c:625-661`, `include/linux/cred.h:364-373`, `include/linux/cgroup.h:398-401,602-605`, `fs/kernfs/dir.c:669-681`, `include/linux/kernfs.h:352-358,370-373`, `fs/kernfs/inode.c:246-252`, `units/qubes-virtgpu-host@.service:66-85,94-110`, `launch:732-739,751-809,827-871`.

2. **Which submissions are covered?** AMD takes a fresh identity for every CS job, including gang members. It does not call the sharing helper or mark a shared VM. Both i915 submission backends use the common context selection path. Xe notes the file on exec, and nouveau notes the channel on exec and legacy pushbuf. These are conservative uses: a later validation failure can still set the bit. Xe VM bind is a separate operation on a file with no such note. Kernel-created work is not in general attributed to the client that occasioned it. Do not promote these diagnostics to proof about all users of a file.

   `amdgpu/amdgpu_cs.c:308-334,1311-1330`, `i915/gem/i915_gem_context.c:1721-1747,2317-2366`, `i915/gem/i915_gem_execbuffer.c:823-837,3435,3600`, `xe/xe_exec.c:133-157`, `xe/xe_vm.c:3911-3953,4070-4111`, `nouveau/nouveau_exec.c:362-383`, `nouveau/nouveau_gem.c:772-795`.

3. **AMD isolation.** The three fields do not exclude other work. Gang switching serializes assembly. Jobs on the same ring can be pipelined, different tasks sharing a DRM VM share its scheduler owner, and other submission paths have different rules. The user-queue flag indicates available operations, not the number of live queues. K2 and K3 explain what remains unproved.

4. **AMD busy bitmap.** It records a per-ring comparison of software fence progress. It no longer depends on ring-content allocation. It does not show a single instant, a job-specific unfinished fence or all work on the device. See K2.

5. **Intel skipped engines.** Known requests and contexts omitted for privacy or failed capture now veto blame. Unknown is still treated as idle on the GuC path. A missing complete engine or a partial topology can still pass. See K1 and K4.

6. **Nouveau.** Owner initialization now precedes event enablement. The IRQ path takes an IRQ-safe lock and defers allocation. Both normal and failed-probe teardown cancel work synchronously and put the dump. I found no remaining instance of the original failed-probe lifetime bug. The running-worker race, deadline and overflow accounting still matter to the alarm. See K5-K7.

7. **Run windows.** The lock fixes a stop that has already committed its exit. A replaced open invocation is rejected. An exited process with the same invocation can still pass before its stop hook commits. Startup exclusions also depend on discovery and successful clearing rather than capture time. See O1-O4 and O9.

8. **Durable requests.** Yes, a cleared block can be reapplied. I reproduced this after a failed readback, after a lost reply and after a split write. A refused request can also disappear without a block. These differ from the documented choice to give up on an interrupted request. See O5-O8.

9. **Notification.** Yes to both questions. Matching text is not proof of who wrote it. A legitimate fifth notification can expire while four earlier actions wait. A retry can outlive the block. The five-minute limit does not survive a restart for a different value or an alarm. See D1-D6. I did not demonstrate a guest writing an admin feature.

10. **No-fork filter.** The native x86-64 branches are correct for the stated interface. The filter kills callers using other audit architectures and returns `ENOSYS` for x32 numbers. Fork and vfork get `EPERM`. Clone requires `CLONE_THREAD`. The kernel uses that low word and keeps the same TGID. Clone3 always gets `ENOSYS`, including thread requests. Glibc fallback and eight Rust threads worked here. A clone3-only caller without fallback would fail. This is not a test of every linked library or a prohibition on replacing the current process by exec.

    `units/qubes-virtgpu-nofork.c:30-79`, `units/qubes-virtgpu-host@.service:30-42,83-115`, `arch/x86/entry/syscalls/syscall_64.tbl:68-70,362`, `kernel/fork.c:2058-2060,2408-2415,2884-2946`, `kernel/seccomp.c:404-432`.

## Round 1 closure

Ten closed, 17 partial, two deferred. Closed means the specified fault was removed in this tree, not that hardware acceptance passed. Partial means a narrower fix works but an original invariant still fails or remains unsupported. The last column points to the evidence or open finding below.

| ID | Handoff | Status | Verification |
|---|---|---|---|
| B1 | C10 | Partial | Known suppressed contexts count. GuC omissions and incomplete reads remain, K1/K4. |
| B2 | C07 | Partial | Allocation-independent bitmap and timed-out membership work. No coherent job-specific snapshot, K2. |
| B3 | C08 | Partial | Job flag and first scan replace the global lookup. Actual enforcement and delayed publication remain, K3/O1. |
| B4 | C01 | Closed | Nouveau always returns a diagnostic, even for one owner or a split recovery. `launch:1132-1151`, F05/F06, N01. |
| B5 | C02 | Closed | Both display failures reach synchronous cancellation. `nouveau/nouveau_drm.c:630-651,674-720`, `nouveau/nouveau_chan.c:101-107`. No probe fault injection. |
| H1 | C05 | Closed | The CS job owns immutable submitter fields. The later VM task name does not decide blame. `amdgpu/amdgpu_cs.c:308-334`, `amdgpu/amdgpu_dev_coredump.c:587-611`. See K5 for other objects. |
| H2 | C14 | Partial | Xe only informs. Missing and empty i915 lists fail, but a partial list passes, K4. |
| H3 | C18 | Partial | Persisting before free and normal restart recovery work. O3/O5/O6 remain. |
| H4 | C19 | Partial | A deleted destination no longer stops the next request. Error classification and blocking waits remain, O7. |
| H5 | C20 | Partial | Per-source read retries work. Clear, release, unavailable sources and service lookup errors remain, O1/O3. |
| H6 | C09 | Deferred | Unchanged AMD task-info failure, still reached in the dump path, K8. |
| H7 | C12 | Closed | Missing name keeps the fallback. `xe/xe_device.c:93-124`, `xe/xe_devcoredump.c:333-347`. |
| H8 | C13 | Deferred | Unchanged xe registration failure and self-wait, K9. |
| M1 | C03 | Closed | Channel preparation records the owner before event setup. `nouveau/nouveau_chan.c:272-281,490-502`. |
| M2 | C08 | Partial | Only the selected GPU changes at each start. Explicit modes survive. Live transition and partition scope remain, K3. |
| M3 | C15 | Closed | One proc directory and a live pidfd span the checks. Systemd path, invocation and main PID must match. `launch:751-809,827-871`. Numeric ID fallback noted below. |
| M4 | C16 | Partial | Match and commit now share the lock. An exit not yet written can pass, O2. |
| M5 | C17 | Partial | Versioned readiness protects new starts. Late old writers, migration failure and rollback remain, O4. |
| M6 | C11 | Closed | i915 emits a monotonic capture time. No offset from the time of reading. Xe cannot trigger blame. See clock check. |
| M7 | C21 | Partial | Dated events and restart history work in order. Late events, undated records and coalescing remain, O8. |
| M8 | C25 | Partial | Positive ID required and shown values saved. Busy slots, stale retries, partial reconnects and restarts remain, D1-D3. |
| M9 | C23 | Partial | Four active senders and capped success maps. Pending timers are not bounded, D1. |
| M10 | C27 | Closed | `notify:167-175` specifies `--kind gpu`. The backend left a simultaneous video block in place. |
| M11 | C30 | Partial | A12, S01, S06 and clock fixtures improved. Readiness order and kernel-generated omissions are not proved, T2. |
| M12 | C31 | Partial | All 62 real kills checked. A setup assertion still qualifies and the baseline is not pinned, T1. |
| L1 | C06 | Closed | AMD matches the anchored head before names. `amdgpu/amdgpu_dev_coredump.c:358-385`, `launch:1043-1094`, A02. |
| L2 | C26 | Partial | Subject and event checks improved. The accepted language is wider than the producer's, D5. |
| L3 | C22 | Partial | Ended runs age out. Stale open records and failed source entries need retirement, O9. |
| N1 | C32 | Closed | `test_observer.py:696-705` closes the files. S07 passed with resource warnings enabled. |

The other closure rows are covered too. C04 improves process attribution and blocks ordinary forks. C24 launches the manager in a transient user service, subject to D6. C28 imports the display environment but did not run in a desktop. C29 has the stated author in the three new or revised program headers.

## Kernel findings

### K1 | BLOCKER | GuC can omit an engine without increasing the skip count

`i915/gt/uc/intel_guc_submission.c:5180-5217,5388-5445`, `i915/gt/intel_engine_cs.c:2514-2539`, `i915/i915_gpu_error.c:1461-1490,1627-1651,1707-1777,2192-2219`, `launch:1548-1570`.

The GuC capture path marks the reported context or matching physical engines. For an unmarked engine, the lookup returns without the execlist search. Both output pointers can remain NULL. The capture code treats this as idle and counts only error pointers. A different active engine need not be represented. The record is for the triggering GT, not an inventory of every GT.

The new handling of a known `NO_ERROR_CAPTURE` context is correct: it returns no VMAs, the non-null request or context becomes an error, and the GT counts the omission. It cannot fix a context that was never selected.

Require an authoritative idle, captured or unavailable result for each relevant engine. Count unknown as incomplete without exposing disabled context data. Until then refuse automatic attribution on GuC or other unsupported capture modes. Test the producer with an unmarked active sibling, not only a fixture that already says one was skipped.

### K2 | BLOCKER | AMD can see a busy ring without proving the selected job is still responsible

`scheduler/sched_main.c:332-367`, `amdgpu/amdgpu_job.c:36-80,105-140`, `amdgpu/amdgpu_dev_coredump.c:366-378,604-668`, `amdgpu/amdgpu_fence.c:101-118,207-225,330-340`, `amdgpu/amdgpu_sync.c:323-343`, `launch:1078-1094`.

The timer selects a pending job. The driver collects IP state before sampling the rings and before the later scheduler stop. Emission advances one sequence and completion advances the other. Neither freezes the whole scan. The timestamp comes after a second pass over optional ring contents. A ring can change between the timeout, its sample and that timestamp.

The bitmap correctly survives allocation failure. It still cannot say which fence is outstanding. The same ring may have a later job scheduled. Another ring may finish before its sample. A set of names also discards duplicates. For a multi-device hive the same job is passed to each device, but the busy list belongs to the current device. A matching name does not establish a matching device.

Tie the capture to the originating device, numeric ring and timed-out fence. Verify that fence is still outstanding. Capture all relevant engines under a consistent generation or veto if the state changed. Reject peer dumps, missing or duplicate identities and incomplete snapshots. A single marked load of the sequence alone would not fix this. I did not observe a live wrong-job timeout.

### K3 | BLOCKER | The AMD flag records requested policy, not successful isolation

`amdgpu/amdgpu_cs.c:308-334,1311-1330`, `amdgpu/amdgpu_job.c:386-415`, `amdgpu/amdgpu_device.c:6683-6762`, `amdgpu/amdgpu_gfx.c:2007-2032,2532-2569,2690-2756`, `amdgpu/amdgpu_mes.c:886-925`, `amdgpu/amdgpu_userq.c:883-914,1438-1469`, `amdgpu/amdgpu_amdkfd.c:924-949`, `launch:1079-1084,1834-1869`.

Modes 1, 2 and 3 all set the same job bit. The isolation helper covers GFX and compute and keys ownership on the scheduler owner, which is the VM for CS. It is not the cgroup. Same-ring pipelining is deliberate. The new counter catches a failed fence insertion, not every failure to exclude work.

The setter ignores the MES result. The scheduler control path marks queues inactive without checking the stop results. Ring begin and end independently sample the current mode and require mode 1 and cleaner support. Switching a live GPU can unbalance that pair. The launcher changes every zero partition on the selected GPU, not just a selected partition. It preserves 2 and 3.

The queue predicate tests for any installed user-queue operations. A true value vetoes even with no live queues. False does not attest that KFD is idle. I found no direct KFD device grant to the sandboxed server. This is a missing device-wide guarantee, not evidence that the service used KFD.

Establish supported policy before admission at a quiescent boundary. Pair begin and end on the same acquired state. Propagate failed transitions and invalidate jobs spanning them. Report the actual mode, coverage and effective isolation for that job. Refuse unknown modes, unverified external queues or unsupported engines. Do not infer success from sysfs readback.

### K4 | HIGH | Partial Intel topology and a short error state can pass

`i915/gt/sysfs_engines.c:506-536`, `i915/i915_gpu_error.c:863-890,922-927,2566-2599`, `launch:1154-1172,1184-1245,1548-1565`.

An individual engine can fail registration while others remain. A nonempty directory without a `ccs` entry is not positive proof of no compute engine. The parser also counts only the records it finds. It requires neither an expected number of engines nor an end marker. The sysfs reader expressly warns that another clear can change the record between offset reads.

The complete two-owner fixture blocked nobody. A prefix ending before the second engine blocked one qube, even though the header still listed both. A directory listing only `rcs0` passed. These show the decisions, not a hardware topology failure.

Include eligibility, an engine count, a capture ID and a completion marker in a kernel-owned summary. Verify that all entries belong to that capture and all counts match. Otherwise only inform. Keep task names out of the decision.

### K5 | MEDIUM | A shared flag is copied without a synchronized source read

`drm_drv.c:651-661`, `include/drm/drm_device.h:60-86`, `i915/i915_gpu_error.c:1477`, `xe/xe_devcoredump.c:339-345`, `nouveau/nouveau_chan.c:134-144`.

The note helper writes the mutable bit with `WRITE_ONCE`. The snapshots copy the whole live structure by ordinary assignment. Reading the copied bit with `READ_ONCE` at formatting time does not protect the original read. Nouveau reads it again but first performs the same whole-structure copy. The kill batch lock is not the submission lock.

Copy the immutable fields separately and sample the live bit once with the matching primitive. Order the note before publishing work to the scheduler. If the snapshot cannot establish that ordering, treat the owner as uncertain. I did not observe a lost update on hardware.

### K6 | MEDIUM | Nouveau can queue a second report for an already consumed kill

`nouveau/nouveau_chan.c:47-48,57-92,126-152`, `kernel/workqueue.c:2679-2709,3352-3358,3394-3397`, `launch:1132-1147`.

The workqueue clears pending before calling the worker. A kill can take the batch lock first, add an entry and rearm the work. The running worker then takes that entry and resets the count. The queued callback can publish zero owners with stale times. If the first dump has already been freed, this can count twice. Also, a last rearm just before 30 seconds adds the full three seconds.

Recheck count and deadline under the lock in the worker. Skip an empty batch. Use the earlier of the quiet deadline and the absolute batch deadline, allowing for scheduling latency. Exercise a concurrent rearm and immediate consumption. This is a source interleaving, not a reproduced IRQ race.

### K7 | LOW | Nouveau does not count distinct owners beyond eight

`nouveau/nouveau_drv.h:281-293`, `nouveau/nouveau_chan.c:81-89,133-148`, `launch:1137-1146`. After eight stored entries the search cannot find an unlisted ninth owner again. Another kill for that owner increments the count again. Report a bounded count with an explicit overflow indicator, or distinguish unlisted kills from distinct owners. This cannot block a qube.

### K8 | HIGH | Inherited AMD task-information allocation failure remains

`amdgpu/amdgpu_vm.c:2525-2535,2547-2571,2678-2685,2837-2845`, `amdgpu/amdgpu_job.c:126-130`, `amdgpu/amdgpu_dev_coredump.c:587-594`. Initialization can succeed with no task information. The getter takes its reference before checking for NULL. The teardown diagnostic assumes the pointer exists too. The new owner no longer depends on that data, but the existing dump still calls the getter. Handle absence in the getter and diagnostics or fail initialization consistently. Follow up separately against the base.

### K9 | HIGH | Inherited xe registration failure can wait for its own worker

`xe/xe_devcoredump.c:255-275,277-305,388-402`, `drivers/base/devcoredump.c:371-386,441-444`. The worker registers the snapshot. Registration can invoke the free callback synchronously. With capture set, the callback waits for that same work. The worker also expects to continue using the snapshot after registration. Finish preparing it before transfer and separate failed handoff from external teardown. Diagnostic-only blame does not repair this path. Neither K8 nor K9 was fault-injected.

## Observer and service findings

### O1 | HIGH | Discovery order and failed cleanup can turn old evidence into a new block

`launch:1407-1462,1478-1499,1501-1538,1566-1570,1872-1885`, `amdgpu/amdgpu_dev_coredump.c:530-555,661-668`, `drivers/base/devcoredump.c:354-378`.

The startup set contains names visible on the first scan. A dump captured before startup but published by a later worker escapes it. With the first scan at 1010, a newly visible AMD dump dated 1005 blocked once.

An i915 clear error is logged and the startup exclusion is discarded anyway. The same pre-start capture blocked on the next step. Three reads of one uncleared, ownerless capture raised the three-record alarm. In the other direction, one failed AMD free left the dump marked seen even when free worked again. An outstanding dump can prevent publication of a successor.

Record a monotonic startup boundary before scanning and compare it with capture time. Keep a per-record handled state separate from cleanup. Retry only cleanup until the exact record disappears or changes. Never reevaluate or recount an already handled capture. Treat missing generations conservatively.

### O2 | HIGH | An open run can match after its actual exit

`launch:920-946,1261-1266,1572-1597,1617-1630`, `test_observer.py:156-180`.

The lock serializes file updates, not process death. An open record checks only the invocation. My fixture retained that invocation with main PID zero, exit at 1000 and a record at 1005. The observer issued one block. The stored window with that exit would have rejected it, including the one-second margin. Changing the invocation did prevent the match.

Read the invocation, main process state and exit timestamp together under the lock. Apply a known exit before deciding. Otherwise require a confirmed live matching process or defer the decision. Do not replace a missing historical exit with the current time when that widens the window.

### O3 | HIGH | Lookup failures can abort the scan or silently remove coverage

`launch:656-676,812-824,1227-1245,1417-1456,1464-1476,1504-1527,1603-1607,1623-1629,1670-1683,1877-1885`, `i915/i915_gpu_error.c:2303-2323,2566-2589`, `units/qubes-virtgpu-observer.service:9-22`.

The five-second subprocess timeout is not an `OSError` or `LaunchError`. An injected timeout during invocation lookup escaped the step. On restart the dump was freed as old, with no block. A nonzero command exit instead becomes a final no-blame decision. Some directory and driver lookups also sit outside per-device error handling.

An absent error file looks like no error. A disabled i915 source can retain `-ENODEV` across clears. Forty attempts then repeat without restoring coverage. Readiness says the first step ran, not that a required source works.

Handle timeouts at the service boundary. Keep a pending decision across restart on transient lookup failure. Isolate discovery errors per source. Distinguish absent, disabled and healthy sources, report degraded coverage once, and gate admission on the promised service level.

### O4 | MEDIUM | The version handshake only protects one direction

`launch:732-738,812-849,864-871,1356-1379,1877-1885`, `baseline-rc5/qubes-virtgpu/qubes-virtgpu-launch:665-709,1138-1155`, `units/qubes-virtgpu-host@.service:14-17,30-46`.

The new hook checks the observer version. The old hook checks only activity. A baseline record written after the one migration pass stayed unversioned and produced no block in my replay. A temporary migration error also leaves the record ignored. On rollback an empty worker list avoids a key error but cannot identify an i915 worker. Reloading definitions does not replace an existing process or install a filter in it.

Serialize upgrades and rollback with admission. Drain incompatible starts or re-register and verify every live run before declaring coverage. Retry transient migration failures. Test an in-flight old hook and an observer replacement with servers still running.

### O5 | HIGH | Failed readback or a lost reply can undo a user's unblock

`launch:603-625,633-642,1695-1747`, `test_observer.py:462-479`.

An interrupted send is initially checked with Get. If Get fails, the common error handler changes the request back to pending. A Set that applied but lost its reply also becomes pending. The same handler covers failure to remove a completed file.

I tested failed Get and lost Set reply separately. Both left `pending`. After an explicit clear and recovery, each run had two Sets and the block was present again. This is not just the interrupted-send loss documented at `HANDOFF.md:147`.

Separate definitely unsent, outcome unknown, acknowledged and cleanup-only states. Once a write might have applied, retry readback only. Retain uncertainty across read failures. Use an operation identity or an acknowledged generation if qubesd must distinguish never applied from later cleared.

### O6 | HIGH | The request can be delivered without the matching verdict

`launch:679-685,1337-1353,1407-1415,1464-1476,1593-1597,1707-1747`, `test_observer.py:260-276`.

The queue file and run record are separate replacements. Failing the second write left the dump present and the verdict unset, but the same step flushed the first file. After a clear, a successful reread sent a second Set. The supplied no-space test fails the first write, not the second.

Commit one recoverable decision keyed by run and capture, including the intended feature. Derive the run verdict and dispatch state from it. Never publish a request that the next scan can mistake for a new decision. Test both write boundaries, successful delivery followed by unlink failure, and restart.

### O7 | MEDIUM | Delivery is still serial and every explicit exception is terminal

`launch:269-272,599-625,1407-1415,1695-1747,1877-1885`, `units/qubes-virtgpu-host@.service:47`. The deleted-destination control let its sibling through. A generic exception also dropped the request. A missing answer can occupy the loop for each due destination. Startup ignores backoff and waits for the entire queue before readiness. The backlog has no global bound.

Distinguish confirmed removal from retryable or ambiguous failures. Keep undeliverable decisions visible. Bound work per pass and give each destination a fair retry schedule. Do not make the first scan wait for an entire unavailable backlog. A definitely unsent refusal to connect is different from O5.

### O8 | MEDIUM | Alarm history loses late events and different alarm kinds

`launch:1108-1115,1337-1353,1407-1415,1632-1668,1685-1693`. Processing blames at 1000, 900 and 1020 for different qubes raised no alarm. The middle event discarded the first, although the first and third were only 20 seconds apart. Xe supplies no monotonic time to this path. Undated records use the handling clock. Two alarm kinds before one flush produced one request and one write.

Keep a bounded, ordered history with a defined lateness allowance. Check the interval around each insertion and deduplicate records. Separate undated observations from capture-time claims. Preserve outstanding alarm kinds separately or combine them explicitly in the delivered value.

### O9 | LOW | Stale open records and failure counters need retirement

`launch:721-738,1356-1379,1431-1458,1580-1586,1670-1683,1749-1760`. Only known exits age out. Failed hooks or migrations leave open records in every lookup. Failure keys can survive a disappearing source. Reconcile stale starts against systemd, retire confirmed dead records after a safe late-report horizon and drop counters when the exact source disappears. Preserve unresolved decisions independently.

### O10 | NIT | Unit comments describe the previous policy

`units/qubes-virtgpu-observer.service:1-6,18-23,35-36`, `units/qubes-virtgpu-host@.service:36-42`, `launch:214-219,1749-1760,1922-1923`. Update the comments for diagnostic-only drivers, cgroup-based attribution, retention and isolation in the server pre-start hook.

## Desktop findings

### D1 | MEDIUM | A fifth notice can be lost while retry timers grow without a bound

`notify:50-61,125-134,209-219,238-279`, `test_notify.py:135-145,162-169,270-278`.

Four outstanding actions can occupy the slots for 600 seconds. The fifth send consumes all three retries in 90 seconds without launching a child. Freeing a slot then delivered nothing. With immediate send failure, 1,200 identical events scheduled 1,200 timers in the timer double. I did not start that many threads.

Use one bounded queue with a pending entry per key and a single retry scheduler. Slot contention is not a failed display. Wake the queue on release. Keep action waits separate from the ability to report a new block. Release reservations on thread-start failure.

### D2 | MEDIUM | A retry can outlive a block and one lookup failure can cancel reconciliation

`notify:150-180,209-229,298-315,336-341`, `tests/vendor/qubesadmin/features.py:91-106,132-139`, `tests/vendor/qubesadmin/events/__init__.py:259-288,351-357`.

The retry holds the old value. Neither removal nor an empty reconciliation cancels it. A failed send followed by a reconnect with no blocks still showed the old block on retry. At login the entire list is built before any entry is processed. One lookup exception outside the missing-feature case loses the whole pass. Alarms are not reconciled.

Cancel or supersede pending values on deletion and replacement. Revalidate before retry. Reconcile each qube independently, retry incomplete scans and define catch-up for alarms. Associate a pending notice with a stable qube and block identity.

### D3 | MEDIUM | The five-minute limit does not survive a restart or a full map

`notify:89-148,157-163,182-193,221-229`, `test_notify.py:96-105,147-169`. Only exact shown block values persist. A different block value and the same alarm kind were both shown again one second after restart. After 1,025 distinct keys at one clock value, the first key was immediately eligible again. A name plus a second-resolution timestamp is not a qube generation.

Persist recent per-identity and per-kind deadlines on the same boot's monotonic clock. Keep exact-event deduplication separate. Bound excess traffic without evicting a live deadline into immediate eligibility. Test restart, name reuse and a full window.

### D4 | MEDIUM | An unreadable device is reported as repeated GPU hangs

`launch:1670-1693`, `notify:67-71,182-205`, `test_notify.py:121-133`. A single persistently unreadable source produced the summary "The GPU hung more than once". No hang count is established. Give unreadable sources their own message saying monitoring is unavailable. Test the text and distinguish it from the two actual hang alarms.

### D5 | LOW | Valid-looking text is not an observer identity

`notify:63-83,150-163,182-194,221-229,303-315`. Missing subjects and mismatched events are now rejected. A non-padded date, a zero-count alarm, arbitrary text in the qube list and a future block still passed separate checks. The message bodies are fixed or escaped. I did not find an untrusted writer in these tests.

Require canonical UTC spelling, valid qube identifiers and the actual count and interval for each alarm. Define permissible clock skew at reconciliation. If writer identity is required, use a trusted source of provenance rather than a text match.

### D6 | LOW | The action result is not bound to the offer

`notify:241-255,257-289`, `test_notify.py:246-268`. The sender drops the offer flag before interpreting the result. A simulated positive ID and `open` line on an alarm launched the manager double despite no action option. I did not observe this output from real libnotify. Pass the offer flag through and require it before acting. Keep the argument vector, option terminator and transient user unit.

## Test and build findings

### T1 | MEDIUM | An assertion outside the target body can still count as a kill

`mutants.py:281-345`, `run-tests.sh:15-35`. The matcher looks for a short test name and an assertion anywhere in the output. A real unittest with `self.fail()` in setup and an unexecuted body returned `killed`. A runtime error and a skip correctly returned check errors. The baseline accepts any positive number of matching failures. It does not require six names or check why each failed.

Require the exact test identity, execution of the intended assertion and no fixture, collection or cleanup failure. Pin F01-F06 and their wrong-qube assertion, with only the five expected G-case skips on the baseline. Sanitize inherited source overrides. This is a gate defect, not a claim that the 62 current kills are false.

### T2 | MEDIUM | Some checks assume the result they are supposed to prove

`test_observer.py:201-213,333-360,740-760`, `test_framing.py:150-171`, `fixtures.py:184-195,317-334,412-452`, `mutants.py:205-208`, `contract/run.sh:17-45,68-99,115-146`, `nofork/run.sh:11-18`, `nofork/nofork-test.c:34-73`.

S11 passed with the READY callback delivered before the scan. Its mutant deletes the scan instead of reordering it. The skip and shared-owner cases supply those values. The AMD half of G04 supplies a shared bit that per-job initialization never sets. The C contract copies format strings, substitutes timestamps and checks selected call sequences. It does not execute capture code. The nofork control accepts any nonzero exit, and the relative-path check alone cannot distinguish refusal from a failed exec.

Assert cleanup and readiness state inside the callback. Exercise actual producer omissions, sharing, allocation, rearm and transition paths. Keep the parser tests as separate consumer tests. Check exact control outcomes and the relative-path status. A12, S01 and S06 now check order, fresh records and distinct identity mismatches.

### T3 | LOW | The build wrapper can report success after a check fails

`build/kbuild-inner.sh:40-60`, `logs/r2/kbuild-run.log:11-27`, `out/kbuild-r2-clean/.config:6896`. The script tries to stat a missing `drm.ko` even though DRM is built in. It only prints a failed W=1 make and continues. Test the configured built-in or module artifact and propagate make failures independently of warning counts. Both recorded W=1 logs did compile the 15 listed objects.

## Clock, lifetime and independent verification

The kernel stores the leader start in boot nanoseconds. Proc field 22 converts it to user ticks after any time-namespace adjustment. Here `USER_HZ` is 100, not the configured kernel timer frequency of 1000. In the initial time namespace the divisor is 10,000,000. Round 2 never equates the printed nanoseconds with ticks. Blame uses cgroup and UID. The pidfd kill compares a fresh proc tick with a stored proc tick.

`fs/proc/array.c:585-586,611`, `kernel/time/time.c:745-748`, `include/uapi/asm-generic/param.h:5-7`, `include/asm-generic/param.h:7-10`, `launch:751-809,1277-1299`, `fixtures.py:21-24,184-195`.

The proc parser uses the final closing parenthesis. The pidfd spans the systemd and proc reads, including the final signal-zero check. The path must match the unit. Missing, empty or zero numeric cgroup properties fall back to the inode, so C15 overstates that numeric check. The target's full-width inode matches the kernfs ID. The UID range is a sanity check, not proof of dynamic allocation by itself.

The i915 lookup holds the context reference, and `pid_task` is inside RCU for display fields. Xe holds a task reference at open and the VM references the file. The copied scalar fields do not need a live process at report time. Exec transfers the old leader's time. The mutable sharing flag is the exception in K5.

`i915/i915_gpu_error.c:1461-1490`, `xe/xe_device.c:93-124`, `xe/xe_vm.c:1679,1868,2052`, `fs/exec.c:997-1019`.

Intel prints the direct monotonic capture in seconds and microseconds. AMD and nouveau use monotonic timespecs with nine fractional digits. The Intel parser keeps a 512-byte overlap and deduplicates by offset. The task-name limit is 16 bytes including termination. The full timing and engine patterns cannot fit in one name. AMD consumes the head before any task name. None of that proves completeness at EOF.

`i915/i915_gpu_error.c:907-918,2105-2108`, `amdgpu/amdgpu_dev_coredump.c:661`, `nouveau/nouveau_chan.c:126-132`, `lib/vsprintf.c:1990-2008`, `include/linux/sched.h:325`, `launch:1043-1054,1175-1245`.

| Independent check | Observed result |
|---|---|
| Integrity | All four checksum manifests passed. All 26 changed kernel files matched the reviewed tree. The five exported patches passed reverse application checks. The earlier build head `37d66c979` resolves to the same tree. |
| Tests | Fedora 41, Python 3.13.9. `LOGS=/tmp/review-logs bash run-tests.sh` from `tests/` in a networkless container with read-only inputs. 58 observer, 11 framing, 14 notification tests passed. No skips or resource warnings on the candidate. |
| Baseline | F01-F06 each failed because the innocent fixture qube was blocked. Exactly five Round 2-only cases skipped. No errors. |
| Mutation replay | 52 distinct unmodified targets passed. All 45 launcher and 17 notifier mutants failed in the named body. A second check of the tracebacks found 79 assertion lines including subtests, no missing target frame, and no setup or teardown error. No kernel or service-file mutants. |
| C contract | Compiled from a private scratch copy of `tests/contract` against the reviewed source. All 10 checks passed. This is a format check, not a live kernel read. |
| Filter | `bash nofork/run.sh` passed with its unfiltered control. Separate checks showed a working raw fork and libc vfork without the wrapper and `EPERM` under it. Rust 1.91.1 started and joined eight threads, sum 36. Relative executable returned 2. |
| Units | `bash /build/verify-units.sh` in the Fedora 41 unit image. Systemd 256.17 verified both system services and the user unit. Desktop validation passed. The script uses stand-ins, including a wrapper that only execs. |
| Recovery command | The exact manager backend function at `components/qubes-virtgpu-manager/qubes_virtgpu_manager/backend.py:479-490` with both flags left only `video-blocked` for kind GPU. Default cleared both. CLI parsing and forwarding: `bin/qubes-virtgpu-ctl:45-47,133-136` in that component, checkout `33bd46f1270b384de7e354ab3c4100e04dce5f0a`. |

I checked the existing build, not a fresh build or a boot. The clean log has 32,545 lines, zero compiler `warning:` or `error:` lines and three nonfatal missing-rustfmt messages. The image is 14,033,408 bytes. All four driver modules exist. The build host reported KSM enabled at review time. I made no timing or memory-performance claim.

`logs/r2-clean/run.log:1-3`, `logs/r2-clean/build.log:1178-1181,6853,24661,28088-28101`, `logs/r2/w1-base.log:8-29`, `logs/r2/w1-series.log:21-44`. The configuration comparison also shows GCC plugin and pahole differences, not just the local version. Checkpatch records five missing sign-offs and two macro diagnostics. `logs/r2/config-vs-virtgpulab4.diff:1-11`, `logs/r2/checkpatch.log:1-42`.

No packaged RPM, restored earlier nouveau series, real hardware fault injection, systemd upgrade, suspend, or XFCE notification test was performed. The build and parser passes do not establish those results. Before reconsidering automatic blocking, require the missing producer evidence and repeat the failure cases above with the shipped services.

Written with AI assistance (independent source review, test replay, fixture checks and report by GPT-6.3 Astra).
