Verdict: REJECT

# Track 4: GPU hang attribution and desktop notification

An incomplete capture can make one qube look solely responsible. The observer can then kill its server and request a persistent block. In the other direction, it can record a verdict but lose the block. Nouveau also leaves delayed work live on two probe failure paths.

Do not enable automatic blocking on this evidence. Keep ambiguous reports for diagnostics and the alarm. Require a complete, job-specific kernel record and a way to recover pending requests to qubesd.

## Scope and evidence

Independent read-only review, 2026-12-18. I reviewed `HANDOFF.md`, patches 0122 through 0126, their applied Linux 7.3.7 sources, the launcher, units, notifier, fixtures, tests, mutation runner and logs. This is the proposed stack, not a packaged kernel or an installed desktop.

| Input | Revision or SHA-256 |
|---|---|
| Kernel head | `872e17d7c40aa94c66f3597c51bc73e5fdd902f5` |
| Kernel tree | `711ee956d37c29b1f444fda9d68fe130ca56f0cf` |
| Lab base | `97f58d61efc957e2d0b99b920ffaccb3ab3362f6` |
| Launcher | `0f1e8f685fc67757aad4af2c55ab04b54c492e34eda8c289f245f3fcb1ba3324` |
| Notifier | `1adbdafe88a2e05a62a3c144bb696e1a7a6e10001e5e8ea46cfb9679b3bd1883` |
| Manager comparison, graphics-virtualization | `33bd46f1270b384de7e354ab3c4100e04dce5f0a` |

All three checksum lists passed. The kernel diff covers 21 files, 191 insertions and 6 deletions. The older commit in `logs/contract.out:1` has the same tree as the reviewed head. The host and observer directives match the baseline, excluding comments.

Paths below are relative to this run. Line numbers refer to the applied sources, not the patch files. I group references where a decision crosses files.

| Short name | Path |
|---|---|
| Kernel | `src/linux-7.3.7/` |
| Driver | `drivers/gpu/drm/` in that kernel |
| `amdgpu/` | `amd/amdgpu/` under the driver directory |
| `launch` | `units/qubes-virtgpu-launch` |
| `notify` | `units/qubes-virtgpu-notify` |
| Tests | `tests/` |
| Manager | `components/qubes-virtgpu-manager/` in the comparison checkout |

## Answers to HANDOFF.md:97-104

1. **Process identity is not proof of submission.** I found no way for an unrelated task with a separate DRM file to select another live server's exact triple through its command name or a reused thread ID. A shared file changes the answer. An opener, creator or allocator can remain on work another process submits. On AMD even a later failed submission can replace the reported identity. I did not establish a descriptor transfer between isolated qubes. See H1, M1 and M3.

   `drm_drv.c:624-632` reads the initial-namespace TGID and real UID. `include/linux/pid.h:250-253`, `include/linux/cred.h:364-373` and `kernel/user_namespace.c:452-478` confirm the field, the credential read under RCU and the initial namespace mapping. RCU covers the leader dereference. A non-leader exec inherits the leader's start time before taking its identity (`fs/exec.c:965-1036`). These callers use `current` or the opener's referenced leader. A reference to an arbitrary already-reaped thread would not by itself protect a stale leader pointer (`include/linux/pid.h:255-268`).

   i915 sets the owner before publishing the context (`i915/gem/i915_gem_context.c:1721-1748`). `i915/i915_gpu_error.c:1457-1486` takes a context reference under RCU. It uses `pid_task()` only under RCU for the old name and PID. The owner copy uses the held context, not the borrowed task. Xe reads the pinned file PID during open (`drm_file.c:145,175-179`, `xe/xe_device.c:113-124`). `get_pid_task()` takes a reference under RCU and the put follows the copy (`kernel/pid.c:518-527`). The job holds the queue, the queue holds the VM and the VM holds the xe file (`xe/xe_sched_job.c:112-115,183`, `xe/xe_exec_queue.c:155-158,256-257`, `xe/xe_vm.c:1678-1679,2051-2054`). The snapshot copies values. A later file PID update does not update those values (`drm_file.c:452-482`).

2. **The fixed owner fields agree. The rest of the text is not a complete record protocol.** `include/drm/drm_device.h:58-72` uses signed TGID, unsigned 64-bit start and unsigned UID. AMD and xe match from byte zero through the owner and the next label. Nouveau checks every line, the exact count and end of input (`launch:869-986`). `%ptSp` prints nine fractional digits (`lib/vsprintf.c:1990-2009`). Eight maximum-width nouveau entries and their header take at most 914 bytes of 4096. A count of nine with eight entries is rejected. Saturating the count at nine would also make theoretical unsigned wrap immaterial.

   i915 searches the stream, not just its beginning (`launch:1042-1106`). The error message and active-process lines precede the owner (`i915/i915_gpu_error.c:881-921,2045-2055`). A 15-byte command name cannot supply the 35-byte minimum engine marker or 28-byte time marker, and fixed suffixes separate names. The VMA encoder emits no embedded newline (`include/linux/sched.h:325`, `include/linux/ascii85.h:22-37`, `i915/i915_gpu_error.c:631-644`). The maximum normal owner marker fits in 138 bytes, below the 512-byte carry. All 948 two-part splits of the two-engine fixture and one-byte reads preserved both owners. No false owner from a name was demonstrated. See B1, B2 and L1 for omissions and false exclusions.

3. **No unconditional one-client guarantee.** Ordinary scheduled gfx and compute jobs use the VM as fence owner, per partition. Gang members take the same ownership check. The leader waits for the other members to be scheduled (`amdgpu/amdgpu_cs.c:307-332,1309-1328`, `amdgpu/amdgpu_job.c:398-406`, `amdgpu/amdgpu_device.c:6644-6760`). Same-ring pipelining waits for scheduling, not completion, with hardware pipeline synchronization on context changes (`amdgpu/amdgpu_sync.c:323-346`, `amdgpu/amdgpu_ib.c:208-240`). I found no ordinary gang exception that lets a second file skip the check.

   On this tree auto mode disables user queues on the reviewed gfx11/12 and SDMA6/7 paths (`amdgpu/gfx_v11_0.c:5382-5396`, `gfx_v12_0.c:3980-3994`, `gfx_v12_1.c:3259-3269`, `sdma_v6_0.c:1278-1293`, `sdma_v7_0.c:1261-1276`, `sdma_v7_1.c:1254-1264`, all under `amdgpu/`). That is not a portable meaning of -1. KFD's direct compute submission does not pass through scheduler preparation (`amdgpu/amdgpu_amdkfd.c:692-744`). The host device list does not grant `/dev/kfd` (`units/qubes-virtgpu-host@.service:90-94`). This distinction matters for other dom0 clients. Modes 2 and 3 do not provide mode 1's KFD/MES behavior. See B3 and M2.

4. **A busy ring can be absent.** The timed-out ring is included even at equal sequence numbers. With a stable set it is counted on both passes and does not displace another ring. With changing membership or allocation failure the list is not reliable. See B2.

5. **There is no one-second recovery guarantee.** The work item groups arrivals, not a firmware or runlist transaction. One recovery can straddle a window even if its callbacks are close together. See B4.

6. **The reporting operations fit interrupt context. Teardown is incomplete.** The new IRQ path takes an IRQ-safe spinlock, timestamps and copies scalar data, then queues work. Allocation and publishing happen in the worker (`nouveau/nouveau_chan.c:51-82,99-126`). No borrowed task or channel pointer goes in the batch. Normal removal shuts down the channel schedulers and event subscriptions before synchronous cancellation (`nouveau/nouveau_abi16.c:177-205`, `nouveau/nouveau_chan.c:167-180`, `nouveau/nvkm/core/event.c:82-86,131-142,170-188`, `nouveau/nouveau_drm.c:606-633`). See B5 and M1 for the failure path and publication race.

7. **Yes, the startup write affects other clients and can miss devices.** The regular gfx10 probe creates the attribute during initialization before DRM registration (`amdgpu/gfx_v10_0.c:4992`, `amdgpu/amdgpu_drv.c:2452-2457`). That does not cover a later probe or failed attribute creation. No display outage or performance cost was measured. See B3 and M2.

8. **Yes, notices can be missed, duplicated or accepted for other reasons.** The same live notifier suppresses a repeat at 299.999 seconds and accepts one at 300. It uses a monotonic clock, not the UTC text. It neither authenticates the writer nor establishes delivery. See M8-M10 and L2.

## Findings and required changes

### Blockers

**B1 | BLOCKER | i915 drops the evidence that should veto blame.** `i915/i915_gpu_error.c:1483,1623-1625,1645-1647,1724-1741,1759-1766,2209,2243-2245`, `launch:1281-1297`, `HANDOFF.md:28`. With `NO_ERROR_CAPTURE`, adding the context returns NULL. The engine is freed and skipped before its simulated flag reaches the GT. Missing context references and allocation failures can also remove an engine. This is not the same as a printed engine without an owner. My two-owner control blocked nobody. Omitting the second engine left B blocked. This shows the observer's decision, not a live cross-engine hang. Carry an explicit incomplete or suppressed state out of capture before freeing the engine. Distinguish idle from unavailable, preserve capture privacy and veto blame on incomplete evidence.

**B2 | BLOCKER | AMD treats an incomplete ring list as exclusive work.** `amdgpu/amdgpu_dev_coredump.c:419-424,445-471,598-634`, `launch:913-926,1230-1240`. A failed ring-array allocation leaves zero entries but still prints the timed-out ring in the header. A failed per-ring data allocation alone keeps the name. The second pass retests changing fences and stops at the first pass's count. An earlier newly busy ring can therefore displace a later busy ring. No single snapshot covers both passes (`amdgpu/amdgpu_fence.c:112,213-217,334-340`). The observer subtracts names from a set without requiring a complete list or even the timed-out entry. A synthetic dump with no ring entries blocked B. The 64 MiB cap rejects oversize input, not a short incomplete dump. Record stable numeric ring membership and a completeness flag at timeout, independent of optional ring contents. Require that proof and the timed-out ring exactly once.

**B3 | BLOCKER | The observer applies a new isolation setting to an old dump.** `launch:993-1010,1437-1479`, `amdgpu/amdgpu_cs.c:313-331`. The observer enables isolation before reading existing dumps. I queued a dump with mode 0, then ran `observe` with zero loop ticks. Startup changed the mode to 1 and blocked B. The job took its setting at submission.

A nonzero setting does not certify enforcement. Failure to retain a fence only logs a warning (`amdgpu/amdgpu_device.c:6751-6755`). The setter ignores the MES result (`amdgpu/amdgpu_gfx.c:2028-2032`, `amdgpu/amdgpu_mes.c:911-925`). Bind the effective isolation state and any failed tracking to the job and recovery. Reject reports with unknown state or work that spans a mode change. Merely reversing the two startup calls does not cover work already queued.

**B4 | BLOCKER | Nouveau has no proof that a recovery is complete.** `nouveau/nouveau_chan.c:62-82,105-124`, `launch:965-986`. The timer starts with the first kill of any kind. The worker resets the count before publishing. A timeout and an error for one channel race for the first transition. GSP reports one CHID at a time and discards the cause and scope for this consumer (`nouveau/nvkm/subdev/gsp/rm/r535/fifo.c:345-374`, `gsp.c:49-76`, `rpc.c:494-515` in the same directory). Older paths mix direct notifications and separately scheduled runlist work (`nouveau/nvkm/engine/fifo/gf100.c:333-344,546-555,600-604`, `gv100.c:145-163,455-464`, `ga100.c:197-207,235-246`, `runl.c:68-84,131-178`). A second dump can also be discarded while the first exists (`drivers/base/devcoredump.c:354-378`). A mixed batch blocked nobody. Two separately delivered single-owner batches blocked B and A. This is not a measurement of firmware timing. Require a recovery identifier, end marker and reliable culprit reason. Otherwise report the kill without blocking. A longer timer cannot prove completeness.

**B5 | BLOCKER | Nouveau probe failure can leave work using a freed device.** `nouveau/nouveau_drm.c:356-357,385,543-544,647,674-683,708-735,904-923`, `nouveau/nouveau_chan.c:54-67,82,93-96,108,451-464`. Internal channels can already deliver kills when display creation or initialization fails. Both unwind paths destroy the scheduler queue but skip cancellation of the separate delayed work. The caller can free `drm` while its worker still needs it. `include/linux/workqueue.h:854-857` puts that work on the system queue. Cancel synchronously after stopping all producers on every initialized unwind path, including `fail_wq`. Check both display failures with work pending. This is a source trace, not an observed kernel crash.

### High

**H1 | HIGH | AMD reports the latest VM writer, not the timed-out job.** `amdgpu/amdgpu_cs.c:344-347,1463-1496`, `amdgpu/amdgpu_vm.c:2548-2561,2579-2595`, `amdgpu/amdgpu_dev_coredump.c:575-583`. Pass one writes the identity before later validation can fail. The PASID lock and reference protect lifetime, not concurrent field updates. A shared file can yield another submitter or mixed fields. Threads of a normal single-identity server write the same values. Post-close clears the PASID owner before delayed release (`amdgpu/amdgpu_ids.c:119-129,182-221`). Store an immutable identity on each accepted job and copy that job's identity at timeout. For i915, xe and nouveau, require exclusive use of the creator's file or reject work submitted under a different identity. Do not treat a file owner as proof of who submitted.

**H2 | HIGH | Missing Intel topology passes the compute veto.** `launch:933-948,1013-1035,1232-1240,1293-1297`. An empty xe glob is treated as no compute engine. i915 refuses an unreadable directory but accepts an empty or partially populated one (`i915/gt/sysfs_engines.c:506-536`). The xe path and `ccs` spelling are correct (`xe/xe_tile_sysfs.c:35-50`, `xe/xe_gt_sysfs.c:46`, `xe/xe_hw_engine_class_sysfs.c:638-655`, `xe/xe_hw_engine.c:1206-1207`). The parser also accepts the schedule-disable failure as if it were a proven job timeout (`xe/xe_guc_submit.c:1621-1632,1649-1654`). Missing topology and a schedule-disable record each blocked B in separate fixtures. Require positive, complete topology and a qualifying kernel reason. If no supported xe configuration qualifies, keep xe diagnostic only.

**H3 | HIGH | A recorded verdict can permanently lose its block.** `launch:817-818,1096-1101,1134-1143,1146-1168,1183-1191,1299-1323,1354-1363`. The observer consumes the record before delivery. It saves the verdict before the kill and the in-memory queue append. An injected kill failure left a verdict and zero requests. A failed feature write left one pending request, then a new observer had none. The new observer ignored even another record for the same run. The stop hook calls this blocked without an acknowledgement. Persist the intended feature and event identity before consuming the record. Isolate kill failures, recover pending work at startup and record acknowledgement separately. Reconcile an uncertain acknowledgement without undoing a later explicit unblock.

**H4 | HIGH | One bad destination stops unrelated blocks.** `launch:573-590,1321-1323,1348-1363`. A refusal for a deleted disposable can stay at the head indefinitely. Three flush attempts reached A three times and B zero times. Two blocks and the alarm remained queued. Retry independently per destination, distinguish a missing destination from a temporary outage, coalesce duplicates, bound the backlog and surface undeliverable requests.

**H5 | HIGH | One unreadable source can restart the whole observer indefinitely.** `i915/i915_gpu_error.c:2267-2273,2297-2304,2573-2589`, `launch:1091-1101,1186-1191,1216-1224,1269-1275,1475-1484,1530-1534`, `units/qubes-virtgpu-observer.service:10-22`. i915 can retain an error pointer that makes each read fail. The loop catches a parse error but not this I/O error. It never reaches the clearing write or the pending flush. A simulated read failure after a valid AMD dump left one undelivered request. A restart repeats the scan before readiness. Isolate failures per device, bound retries and drain other destinations. Distinguish a permanently disabled source from a recoverable error. Do not silently admit a server whose required source is unavailable.

The next three findings are in the supplied kernel base, not new defects in the owner field additions. They matter to the requested error-path review.

**H6 | HIGH | Optional AMD task information is dereferenced unconditionally.** `amdgpu/amdgpu_vm.c:2530-2533,2564-2571,2681-2688,2840-2846`, `amdgpu/amdgpu_kms.c:1498-1507`. VM initialization can succeed without task information. The setter checks for NULL, but the getter takes the reference before its caller can check. The teardown diagnostic also assumes the pointer exists. Handle missing information consistently, emit no owner and retain safe diagnostics.

**H7 | HIGH | Xe can copy a missing process name.** `xe/xe_device.c:93-124`, `xe/xe_devcoredump.c:333-345`. A failed name allocation leaves a NULL pointer even with a valid owner. A missing task also leaves the pointer NULL. The file path overwrites the fallback and passes the pointer to `strscpy`. Keep the fallback unless a name exists, or store a fixed-size name. Leave missing identity unattributable.

**H8 | HIGH | Xe registration failure can wait for its own worker.** `xe/xe_devcoredump.c:260-270,277-299,388-400`, `drivers/base/devcoredump.c:371-386,441-444`, `kernel/workqueue.c:4368-4378,4448,4552-4568`. Registration can call the release callback synchronously. With `captured` set, that callback cancels the same work synchronously. The worker cannot finish while waiting for itself. Finish constructing the snapshot before transferring ownership. Separate failed publication cleanup from external teardown and do not touch transferred state afterward. This and H6-H7 were not fault-injected.

### Medium

**M1 | MEDIUM | Nouveau publishes the kill callback before the owner.** `nouveau/nouveau_chan.c:237-243,451-469,584-601,110-116`, `nouveau/nouveau_abi16.c:440-445`. The IRQ can read zeros or a partial owner while allocation writes the fields. The batch lock does not guard the writer. Initialize the immutable owner before allowing events. Explicitly leave internal channels unowned.

**M2 | MEDIUM | Startup rewrites unrelated GPU settings and can miss later probes.** `launch:1437-1479`, `amdgpu/amdgpu_gfx.c:1977-2032,2193-2199,2253-2259,2542-2565,2696-2718,2736-2755`. A mixed `2 0 3` became `1 1 1` in my fixture. No rescan follows a missing attribute. With cleaner support and KFD active, begin and end independently sample mode 1. A change between them can unbalance the scheduler count. Restrict configuration to the opted-in GPU, preserve explicit modes and establish policy before work or at a synchronized transition. Verify readback, probe changes and effective status before admission.

**M3 | MEDIUM | Startup does not bind both proc reads to one service process.** `launch:79-89,676-698,708-739,1146-1168,1245-1255`. Separate lookups use the numeric PID. The UID range alone does not prove membership in this invocation. The later kill uses a pidfd and checks invocation, MainPID and tick, but those checks do not validate the earlier record. Pin the process and proc directory across both reads. Verify liveness and the service invocation before publishing. Use an exact kernel generation token if claiming uniqueness. The tick comparison loses sub-tick information. I did not demonstrate PID and UID reuse within one tick on a real system.

**M4 | MEDIUM | A stop can invalidate a match before the verdict.** `launch:788-814,1109-1114,1247-1256,1301-1313`. The observer checks the window outside the writer lock. The locked reread checks only the verdict. I inserted an exit at 1000 between lookup and commit for a record at 1005. The updated window rejected it, but the observer still requested a block for B without a kill. Recheck identity, uniqueness and window under the lock. Reconcile an absent stop timestamp against the invocation before accepting an open-ended record.

**M5 | MEDIUM | Mixed versions lose coverage.** `launch:693-699,727-739`, `baseline-rc5/qubes-virtgpu/qubes-virtgpu-launch:690-699,1109-1112,1148-1155`, `units/qubes-virtgpu-host@.service:16-17,38-42`, `units/qubes-virtgpu-observer.service:13-22`. The new reader ignored a baseline record. The baseline i915 reader raised `KeyError` on a new record without workers. Reloading unit definitions does not replace a running Python process. `Wants` and `After` order startup but do not stop existing servers when observation stops. Version the records and readiness protocol. Drain or safely re-register active runs across rollback or upgrade. Switch the observer and hooks together and test stop, failure, restart and reload separately.

**M6 | MEDIUM | A suspend after capture shifts Intel events backward.** `launch:882-885,947-948,1102-1114`, `i915/i915_gpu_error.c:909-914,2097`, `xe/xe_devcoredump.c:336-337`. Subtracting today's boot-minus-monotonic offset from an earlier boot timestamp includes sleep after the event. A capture at 1000 read after 200 seconds of added sleep became 800 and missed a run starting at 950. Emit monotonic capture time in the kernel or compare event and stored boundaries on the same boot clock. Keep this separate from the correct start-tick conversion.

**M7 | MEDIUM | Alarm windows measure handling time.** `launch:1176-1184,1324-1352`. Three records captured 899 seconds apart in total raised the ten-minute alarm when handled together. Restart also loses partial counts. Use capture times for dated events, reconcile out-of-order reports and retain the bounded recent history across observer restarts. Identify undated records as observations rather than asserting a hang interval.

**M8 | MEDIUM | Notification attempts count as deliveries.** `notify:56-81,93-103,120-146,149-170`, `vendor/qubesadmin/events/__init__.py:163-180,285-288` under `tests/`. A failed send suppressed a retry ten seconds later. A new notifier allowed an immediate repeat. Reconnect resumes the stream but does not look up existing blocks. Track pending and confirmed notices separately, allow bounded retries, and reconcile current feature values at login and reconnect. Persist recent delivery IDs across process restarts and distinguish name reuse from a repeat for the same qube.

**M9 | MEDIUM | Notification resources have no bound across qubes.** `notify:60-69,107-146`. After 4096 distinct disposable names, a further notice 600 seconds later left 4097 entries. Each offer also starts a thread and a `notify-send` process waiting for an action without a timeout. Expire and cap the history. Bound outstanding actions, handle child failures and reap children. Keep the desktop action conditional on having offered one.

**M10 | MEDIUM | The suggested command can clear a separate video block.** `notify:85-89`, `test_notify.py:29-35`, manager `bin/qubes-virtgpu-ctl:45-47,133-136` and `qubes_virtgpu_manager/backend.py:479-490`. The default is `all`. Recommend `qubes-virtgpu-ctl unblock <qube> --kind gpu` instead. Test that a simultaneous video block remains.

**M11 | MEDIUM | Some tests cannot detect the error they name.** `test_observer.py:12-13,65-69,145-152,346-362,397-412`, `test_framing.py:13-16,38-40,71-93`, `fixtures.py:44-47,114-129,269-279`. With a simulated 250 Hz lookup instead of the actual 100 Hz, both sides used 4 ms and all 55 tests passed. A12 passed with `Observer.dump` receiving devcd10 down to devcd1. S01 reuses one already-closed record, and S06 never varies the invocation or MainPID. F04 skips startup and F05 supplies the grouping it should establish. Add independently calculated clock fixtures, ordered effects, fresh stop records and identifier mismatches. Test startup with an existing dump, the real capture omission paths and split recoveries.

**M12 | MEDIUM | The mutation gate accepts errors as kills.** `mutants.py:102-130`, `run-tests.sh:19-26`. A named unittest error qualifies even without a failed assertion. The baseline comparison accepts any positive number of matching failures. Require a passing unmodified control, the exact expected tests, intended assertion failures and zero errors or skips. Treat collection, setup, import and runtime errors as check failures. All 20 present mutations did fail on assertions in my independent replay.

### Lower priority

**L1 | LOW | AMD command bytes still affect ring parsing.** `launch:900-925`, `amdgpu/amdgpu_dev_coredump.c:365-373,445-451`. A short command name containing a newline-delimited ring label suppressed a valid single-owner report. This did not change the owner. Take the ring summary from fixed kernel fields before names, not a search over the entire dump.

**L2 | LOW | Feature syntax does not establish provenance.** `notify:45-47,75-80,93-95,153-157`, `test_notify.py:49-65,124-135`. Invalid dates and eight colons pass. Any nonempty dom0 alarm consumes its slot. A missing subject became a qube called `None` in a synthetic dispatcher call. Require a real subject, consistent event and feature, strict UTC parsing and a recognized alarm form. If writer identity matters, use a trusted event identity, not text alone. No guest ability to write these features was demonstrated. The current fixed argv, option terminator and lack of a shell are good.

**L3 | LOW | All historical runs stay on the hot path.** `launch:202-205,665-673,1247-1249`, `units/qubes-virtgpu-observer.service:18-22`. Each eligible record reads and sorts the entire boot history. Retain live runs and unresolved work, retire completed records after a defined late-report horizon and reject older reports. Bound memory and disk use without making old IDs eligible again.

**N1 | NIT | The isolation test leaks three file handles until collection.** `test_observer.py:421-422`, `logs/tests-new.log:97-105`. The replay emitted the same three `ResourceWarning` messages. Use a context manager or `Path.read_bytes()`.

## Clock check and test coverage

The identity conversion is correct on this x86-64 target in dom0's initial time namespace. `kernel/fork.c:2474-2475` records boot nanoseconds. `fs/proc/array.c:584-611,677-680` applies the reader's time-namespace offset, then `kernel/time/time.c:745-759` divides by nanoseconds per user tick. Here `USER_HZ` is 100, not the configured timer rate of 1000 (`include/asm-generic/param.h:7-10`, `include/uapi/asm-generic/param.h:5-7`, `out/kbuild/include/config/auto.conf:3559`). The build host also returned 100 for `getconf CLK_TCK`.

`launch:215,676-689,1247` correctly finds field 22 at index 19 after the final right parenthesis, takes the real UID and uses integer floor division by 10,000,000. The last nanosecond of tick 50000 matched. The first nanosecond of 50001 did not. Escaped status names cannot supply a second UID line (`fs/proc/array.c:100-118,188-191,444`).

I ran the supplied Fedora 41 image without network access, with the run directory mounted read-only and scratch data on private tmpfs. Python was 3.13.9. I did not run the log-writing wrapper in the shared directory.

| Check | Result | What it establishes |
|---|---|---|
| `python3 -B -m unittest -q test_observer test_framing test_notify` | 55 passed, three warnings | 42 observer, 6 framing, 7 notifier cases |
| Baseline launcher with `test_framing` | 6 failures | All six assertions saw the wrong qube in the requested block list |
| `mutants.main()` with each child result inspected | 20/20 named assertion failures, 0 errors | 19 distinct observer tests, not kernel or notifier mutations |
| `contract/run.sh` in private scratch | 4/4 | Extreme integer values and selected format fragments, not kernel execution |

| Tests and source lines | Effective coverage |
|---|---|
| A01-A13 including A06b/A07b, `test_observer.py:50-159` | 15 cases. Owner, names, tick and UID mismatch, policy, ring vetoes, window, duplicate keys, length and writes. A12 does not prove order. |
| N01-N06, X01-X03, I01-I07, `test_observer.py:169-294` | 16 cases. Listed channels, timeout and count, Intel owners, missing lines, compute engines and a fixed clock offset. Not missing whole engines, changing offsets or kernel recovery membership. |
| O01-O03 and S01-S08, `test_observer.py:300-432` | 11 cases. Deduplication, positive alarm thresholds, hook decisions, one stale start and sysfs writes. Not service recovery, concurrent updates or actual signal delivery. |
| F01-F06, `test_framing.py:42-106` | Six negative controls with version-dependent synthetic inputs. Not six GPU reproductions. |
| U01-U07, `test_notify.py:29-135` | Seven cases. Strings, per-key timing, mocked command arguments and the vendored dispatcher with a fake app. No actual desktop, action selection or reconnection. |

Each mutation below failed the named test. The columns correspond in order. A06 covers two distinct changes. See `logs/run-tests.out:19-39`.

| `mutants.py` lines | Rule removed or changed | Detecting test |
|---|---|---|
| 14-29 | Start tick, real UID, unique match, time window | A03, A04, A09, A08 |
| 30-49 | Isolation, user queue, other rings, kernel rings, maximum length | A06, A06, A07, A07b, A11 |
| 50-61 | Single owner, timeout only, reported channel count | N02, N03, N04 |
| 62-77 | xe compute, all i915 owners, missing i915 owner, clock offset | X02, I02, I05, I07 |
| 78-93 | Kill start check, dynamic UID, isolation write, PID logging | S06, S03, S07, S08 |

The format check reconstructs three regexes (`contract/check.py:19-35`). It substitutes a timestamp for `%ptSp` (`contract/run.sh:12-38`). Only nouveau passes through the full dump parser there.

The existing unit validation used stand-ins (`build/verify-units.sh:7-21`, `logs/verify-units.out:1-6`). The kernel log records clean compilation, not a clean checkpatch run (`logs/final-kernel-checks.log:1-6`). I did not rebuild, boot or fault a GPU, exercise a real systemd manager, contact qubesd or show a desktop notification. Packaging and the missing prior nouveau series remain outside this review (`HANDOFF.md:42,59,77-93`). The extra replays test decisions on controlled inputs, not whether hardware will produce those inputs.

Written with AI assistance (GPT 6.3 Astra reviewed the sources, replayed the tests and wrote this internal report).
