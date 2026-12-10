# Qubes integration of memory lending: a per-qube virtio GPU (round 5)

**Outcome:** patches to qubes-core-admin and libvirt, and the units, launcher and XenStore filter that run a qube's virtio GPU, so that one qube that opts in gets a virtio GPU whose memory window the GPU server can lend memory into. Round 4 is the final round of the code. Round 5 changes only the three units, after the first runs on the bare-metal candidate Qubes R4.3.2 ("Round 5: what changed"). Its tests pass: 172 core-admin tests, 438 tests of the launcher and the filter, `systemd-analyze verify`, and 28 of 28 checks of the units under systemd 256. Each of 10 mutants is killed by the test named for it. **Everything ran against test doubles on a build host without Xen: nothing here ran on Xen or in Qubes.** The last independent review (Gemini, direct route) accepted round 4 with no findings.

This component replaces the extension of [components/gpu-lifecycle](../gpu-lifecycle/README.md), from the earlier xen-hostmem design. Both are the qubesd extension that runs the GPU server of an opted-in qube while its domain exists. gpu-lifecycle's starts the server alone, for a qube with the lab feature `lab.virtgpu`. This one also starts the XenStore filter and the frontend, binds the opt-in to the qube's UUID, and does not read `lab.virtgpu`: a test of patch `0001` checks that it selects nothing. The `0001` patch of each libvirt tree is the libvirt patch of [components/pvh-config](../pvh-config/README.md), carried.

The lane's handoff (`receipt.tar.xz: HANDOFF.md`) has every check with its command line, newest round first. The patches are in [`patches/`](patches/) (round 3's in `receipt.tar.xz: patches-round3/`), the units, launcher and filter in [`units/`](units/) (round 3's in `receipt.tar.xz: build/r3/units/`), the scripts and the systemd harness in `receipt.tar.xz: build/`, and the files that the round-4 results cite in [`evidence/r4/`](evidence/r4/).

The [frontend lifecycle fix](#the-frontend-lifecycle-fix-units-patch-0001) adds one patch to round 5's units, [`patches/units/0001`](patches/units/0001-Destroy-a-domain-whose-GPU-frontend-was-killed-or-cr.patch): the frontend unit destroys its qube when the frontend ended without stopping to serve it. `units/` holds round 5's files; apply the patch with `patch -p1 -d units`.

## What it does

- **Opt-in, per qube, bound to its UUID** (core-admin patch [`0001`](patches/core-admin/0001-templates-add-a-virtio-GPU-to-a-PVH-qube-that-opts-i.patch)). A PVH qube gets a virtio GPU with blob resources in its libvirt XML only when its own feature `virtio-gpu` is `native:<uuid>`, with the qube's own UUID in lowercase. Disposables and clones copy the features of the qube they are made from, so a copied value names another qube and selects nothing. Only dom0 sets or removes the feature, through the Admin API. A qube without the feature gets nothing new.
- **Lifecycle** (core-admin patch [`0002`](patches/core-admin/0002-ext-virtio_gpu-run-the-virtio-GPU-units-of-a-qube-wi.patch), `qubes/ext/virtio_gpu.py`). While the new domain is paused, qubesd checks in XenStore that libxl really created the virtio GPU with its 1 GiB memory window. Then it starts three units in order, each start returning once that unit is ready. If a check or a start fails, or the start is cancelled, qubesd stops all three, logs a failed stop, and the qube does not start. When the domain stops, the units stop too.
- **The launcher** ([`units/qubes-virtgpu-launch`](units/qubes-virtgpu-launch)). It runs as root before each unit's process. It opens the device files that the unit needs, restricts each one to the qube's domain (`IOCTL_PRIVCMD_RESTRICT`, `IOCTL_EVTCHN_RESTRICT_DOMID`, `IOCTL_GNTDEV_RESTRICT_DOMID` from [components/gntdev-restrict](../gntdev-restrict/README.md)) and hands them over by name. It refuses to start a unit when a restriction fails. After the filter stops, `xenstore-stopped <xid>` removes the filter's socket and its directory.
- **The XenStore filter** ([`units/qubes-virtgpu-xenstore`](units/qubes-virtgpu-xenstore)). The frontend gets no XenStore connection of its own; it talks to this filter, which allows only the paths of its own qube and answers everything else with an error. XenStore has at most one request of the frontend at a time. Requests that arrive meanwhile wait in the filter, at most 16 of them and 64 KiB; replies reach the frontend in request order. At most 256 KiB wait for a frontend that does not read, while the filter keeps reading XenStore. Beyond those bounds the filter exits with a logged reason, which stops all three units.
- **Three systemd units** ([`units/`](units/)): `qubes-virtgpu-xenstore@.service` (the filter), `qubes-virtgpu-host@.service` (the GPU server) and `xen-vhost-frontend@.service` (the frontend). All three run as a `DynamicUser=yes` user of their own. The frontend unit binds the other two, so stopping or losing any of them stops all three. The filter's socket lives in `/run/qubes-virtgpu-xs/<xid>/`, owned by root with mode 0700, and its `ExecStopPost=` removes it after a stop or a failed start. A udev rule and a sysusers file come with them.
- **libvirt.** On x86 PVH, a virtio video device with blob resources becomes a libxl virtio GPU with a shared memory window ([components/xen-pvh-layout](../xen-pvh-layout/README.md) has the libxl side). The 10.5.0 driver refuses the GVT-g video settings for such a device, and the RPM requires a libxenlight that provides the window, `libxenlight(pvh-virtio-shm)`.

| Tree | Patches |
|---|---|
| qubes-core-admin | [`core-admin/`](patches/core-admin/): `0001` template, `0002` lifecycle extension, `0003` no software-rendering default with the virtio GPU |
| libvirt 12.8.0 | [`libvirt-12.8.0/`](patches/libvirt-12.8.0/): `0001` virtio GPU for PVH, `0002` memory window for blob resources |
| libvirt 10.5.0 | [`libvirt-10.5.0-3/`](patches/libvirt-10.5.0-3/): the same two, `0003` refuses the GVT-g settings |
| qubes-core-libvirt, main (12.8.0-2) | [`qubes-core-libvirt-main/`](patches/qubes-core-libvirt-main/): the same two, `0003` RPM requirement |
| qubes-core-libvirt, v10.5.0-3 | [`qubes-core-libvirt-v10.5.0-3/`](patches/qubes-core-libvirt-v10.5.0-3/): the same three, `0004` RPM requirement |
| round 5's `units/` | [`units/`](patches/units/): `0001` destroys a qube whose GPU frontend was killed or crashed (the frontend lifecycle fix) |
| qubes-core-admin, v4.3.53 (R4.3) | [`core-admin-v4.3.53/`](patches/core-admin-v4.3.53/): the R4.3 backports of `0001` and `0002`, and `0003` |

Patch sums: [`patches/SHA256SUMS`](patches/SHA256SUMS), 19 patches; unit sums: [`units/SHA256SUMS`](units/SHA256SUMS), 9 files.

## The frontend lifecycle fix: units patch 0001

Stopping or killing a running qube's GPU frontend hung the qube ([diag5](../../evidence/bare-metal-diagnostics-20261210/README.md), DIAGNOSTIC, NOT EVIDENCE). The fix has two halves: the frontend stops serving its guests before it ends ([transport-lending, frontend 0044-0046](../transport-lending/README.md#the-frontend-lifecycle-fix-frontend-0044-0046-and-the-units-patch)), and this units patch handles the ends where the frontend cannot do that.

- The launcher marks the domain that this start of the frontend unit serves: it writes the unit's `INVOCATION_ID` and the qube's UUID to `/local/domain/<xid>/qubes-virtgpu-frontend`, which only dom0 may read. libxl removes that directory when it destroys a domain and when it creates one with that ID.
- The frontend unit runs `qubes-virtgpu-launch frontend-stopped` as `ExecStopPost=+`. After an end with status 0 or 1, the frontend stopped serving by itself, and the hook leaves the qube alone. After any other end (SIGKILL, a crash, a stop timeout, status 3), it destroys the marked domain and says why in the journal. It reads the domain's UUID before the mark, changes nothing in XenStore, and does nothing when the frontend never ran.
- The units' `/run` bind mounts are now optional, so the hook's namespace setup no longer fails when the server unit removed its socket directory first. A `.gitignore` keeps `__pycache__/` out of the units.

| Check | Result | Evidence |
|---|---|---|
| Launcher tests, round-3 units | 81 passed; XenStore filter tests 381 passed | [`units-test-r3.log`](evidence/frontend-death/units-test-r3.log), [`units-xenstore-test-r3.log`](evidence/frontend-death/units-xenstore-test-r3.log) |
| The round-3 launcher tests against round 2's launcher | exactly the 9 cases of review finding NF4 fail; 72 pass | [`units-test-r2-newtests.log`](evidence/frontend-death/units-test-r2-newtests.log) |
| One-line mutants of the launcher, rounds 2 and 3 | 11 of 11 killed, each by a named test | [`RESULTS-units.txt`](evidence/frontend-death/RESULTS-units.txt) |
| The patch | text only (0 binary hunks); it applies with `git am` and with GNU `patch -p1` and gives the lane's tree; its base equals `units/` without `SHA256SUMS` | [`patch-replay.log`](../transport-lending/evidence/frontend-death/patch-replay.log), [`source-pins.txt`](evidence/frontend-death/source-pins.txt) |
| The killed, crashed and stuck cases in nested Xen | the hook destroyed the domain after SIGKILL, after an exit 3 and after a stop timeout | [transport-lending, "The frontend lifecycle fix"](../transport-lending/README.md#the-frontend-lifecycle-fix-frontend-0044-0046-and-the-units-patch) |

Reviews: Gemini, direct route, round 1 REJECT, round 2 ACCEPT-WITH-FIXES, round 3 ACCEPT with no findings; Fable incomplete. The table is in [transport-lending](../transport-lending/README.md#the-frontend-lifecycle-fix-frontend-0044-0046-and-the-units-patch).

## core-admin patch 0003: no software-rendering default with the virtio GPU

**What it fixes.** GL apps in an opted-in qube drew with llvmpipe: the Qubes agent in the qube turns its `software-rendering` service on by default, and its login shells then export `LIBGL_ALWAYS_SOFTWARE=1`. [`0003`](patches/core-admin/0003-ext-virtio_gpu-turn-off-the-software-rendering-defau.patch) changes dom0 only. When QubesDB is filled for a qube whose libvirt domain has the template's virtio GPU, the extension writes `/qubes-service/software-rendering` = `0`, and the agent's stock `qubes-sysinit` drops its default. A `service.software-rendering` feature that the qube sets itself, on or off, still wins. The guest agent is unchanged. QubesDB is filled before the qube first runs, so the agent reads the value at its first boot.

The handler returns unless the qube's own `virtio-gpu` feature is set, returns if the qube sets `service.software-rendering` itself, returns unless the domain XML has the template's GPU (`<model type="virtio" blob="on"/>`), and then writes the `0`. A libvirt error while it reads the XML is logged and leaves the default on.

This is round 2. It answers the review of round 1: a new test fires `domain-qdb-create` through core-admin's own event dispatch, so a decorator that names another event now fails a test. `qubes/ext/virtio_gpu.py` is byte-identical to round 1 on both trees; only the test file and the commit message changed (`receipt.tar.xz: core-admin-0003/out-r2/evidence/export/r2-01-amend.log`).

R4.3: [`patches/core-admin-v4.3.53/`](patches/core-admin-v4.3.53/) is the series on qubes-core-admin `v4.3.53`. Its `0001` and `0002` are the R4.3 packaging lane's backports of the published `0001` and `0002`, and `0003` applied to them unchanged ([`trace-qubes-core-admin.tsv`](evidence/core-admin-0003/trace-qubes-core-admin.tsv)).

| Check | Result | Evidence |
|---|---|---|
| Unit tests: `./run-tests qubes.tests.ext_virtio_gpu/ qubes.tests.ext_services/` on main, `qubes.tests.ext_virtio_gpu/ qubes.tests.ext/` on the R4.3 backport | main: 57 OK, 51 without the patch. R4.3: 123 OK, 117 without the patch | [`r2-03-tests.log`](evidence/core-admin-0003/tests/r2-03-tests.log) |
| The patch's 6 tests on the code without the handler | they fail on both trees: 37 run, 7 errors in tests 110 to 114 (two of them have two subtests each), and test 115 fails | same |
| One-site mutants: round 1's 5 and one on the event name, on both trees | 12 of 12 killed, each by its own named test. The event-name mutant is killed by test 115 only. The unmutated controls run 37 tests OK | [`r2-06-verdicts.log`](evidence/core-admin-0003/mutants/r2-06-verdicts.log) |
| pylint with CI's command | no new message: main 5 with and without the patch, R4.3 4 and 4, none in the changed files. The stock trees already exit 8 below pylint's fail-under threshold: that failure is the stock trees' own | [`main-new.msgs`](evidence/core-admin-0003/pylint/main-new.msgs), [`r43-new.msgs`](evidence/core-admin-0003/pylint/r43-new.msgs), same verdict log |
| black 24.4.2 `-l 80` on the two changed files | unchanged on both trees | `receipt.tar.xz: core-admin-0003/out-r2/evidence/pylint/black.log` |
| Exports | `0001`-`0003` apply with `git am` at core-admin `cbc49fc8` and give the lane's tree; without `0003` the tree differs, and `0003` alone is refused. The R4.3 series applies at `v4.3.53` and gives the lane's tree, with the same two negative controls | [`main-git-am-proof.txt`](evidence/core-admin-0003/export/main-git-am-proof.txt), [`r43-git-am-proof.txt`](evidence/core-admin-0003/export/r43-git-am-proof.txt) |
| Bed, round 1 (not rerun, since the product code is unchanged): QEMU/KVM, a virtio GPU over virtio-mmio, the template's stock agent 4.3.47 and Qubes' 4.3.48 | QubesDB `software-rendering` absent: service on, `LIBGL_ALWAYS_SOFTWARE=1`, renderer llvmpipe. `0`: service off, variable unset, renderer `virgl (LLVMPIPE ...)`. `1`: on, llvmpipe | [`s10-bed-run.log`](evidence/core-admin-0003/bed/s10-bed-run.log), `receipt.tar.xz: core-admin-0003/out-r2/evidence/bed/mmio-console.log` |

What this does not show: the bed's renderer is virgl over the host's llvmpipe on QEMU/KVM, not amdgpu, not a native context and not Xen; its QubesDB is a file-backed stand-in, and core-admin did not run in it. The full core-admin suite was not run, only the extension's module and the services module(s); it runs in the R4.3 rebuild r9, which has not run yet. The handler ran only in unit tests; no real qube started with it.

Known limitations, from the lane's handoff (`receipt.tar.xz: core-admin-0003/out-r2/HANDOFF.md`):

- A qube whose user unsets `service.software-rendering` while it runs gets the `0` back only at its next start (review finding F3). Writing it back at that moment would depend on the order of two extensions' handlers for the same event.
- The default goes off whenever the domain XML has the template's GPU, even if the GPU server fails later in a way the start does not catch. The qube then runs with a broken GPU instead of llvmpipe, until `qvm-service --enable <qube> software-rendering`.

| Round | Review | Task | Verdict | Findings and what became of them |
|---|---|---|---|---|
| 1 | Gemini, direct route (`google/gemini-4-carbon`), [copy](evidence/core-admin-0003/review-series-swr-default.md) | `st_01a26055` | ACCEPT-WITH-FIXES | F1 (MAJOR): the tests called the handler directly, so the `domain-qdb-create` registration was untested; fixed in round 2 by test 115 and the event-name mutant. F2 (MINOR): a disposable or clone with a copied `virtio-gpu` value costs one `XMLDesc()` call at start; declined, because the domain XML stays the single source of truth for "has the GPU", as in the extension's start handler, and such a qube gets no write. F3 (MINOR): kept as the known limitation above |
| 2 | not reviewed again | - | - | round 2 changed only the tests and the commit message (`receipt.tar.xz: core-admin-0003/review-ledger-excerpt.md`) |
| - | Fable | - | incomplete | not launched, since the provider stopped earlier reviews of this subject |

## Round 5: what changed

The first runs on the AMD GPU host booted into the candidate Qubes R4.3.2 found that no opted-in qube could start ([diagnostic runs](../../evidence/bare-metal-diagnostics-20261210/README.md), DIAGNOSTIC, NOT EVIDENCE). Round 5 changes only the three units. The launcher, the filter, their tests and the patches are byte-identical to round 4 ([`units-r4-to-r5.diff`](evidence/r5/units-r4-to-r5.diff)). The round-5 lane's handoff is `receipt.tar.xz: r5/HANDOFF.md`.

**The launcher's devices.** Each unit runs the root launcher with `ExecStartPre=+`. The `+` lifts `User=`, the capability limits and `PrivateDevices=`, but not the unit's device cgroup (`DevicePolicy=closed` and its `DeviceAllow=` lines), which applies to every process of the unit. The launcher calls `xen.lowlevel.xc.xc()`, and libxencall opens `/dev/xen/privcmd` and then `/dev/xen/hypercall`. Round 4's units allowed neither node in the XenStore and server units, and not `hypercall` in the frontend unit. So on the candidate dom0 the launcher was refused (`EPERM`), and no opted-in qube could start. Round 5 adds five `DeviceAllow=` lines:

| Unit | Added |
|---|---|
| `qubes-virtgpu-xenstore@.service` | `DeviceAllow=/dev/xen/privcmd rw`, `DeviceAllow=/dev/xen/hypercall rw` |
| `qubes-virtgpu-host@.service` | `DeviceAllow=/dev/xen/privcmd rw`, `DeviceAllow=/dev/xen/hypercall rw` |
| `xen-vhost-frontend@.service` | `DeviceAllow=/dev/xen/hypercall rw`, and `--userspace-queue-notify` at the end of `ExecStart=` |

The daemons still cannot open these nodes. In R4.3.2 dom0 every `/dev/xen` node is `0660 root:qubes`, and none of the units' dynamic users is in group `qubes`; the filter and the frontend also run with `PrivateDevices=yes`.

**The frontend's `--userspace-queue-notify`.** The dom0 kernel of Qubes R4.3.2 leaves `CONFIG_XEN_VIRTIO` unset, so `CONFIG_XEN_PRIVCMD_EVENTFD` is off and privcmd offers no ioeventfds. Without the flag, the frontend asks privcmd for them, and device setup fails with `EOPNOTSUPP`. With the flag, the frontend handles each queue notification itself, at the cost of one round trip through the frontend. If Qubes enables `CONFIG_XEN_PRIVCMD_EVENTFD` later, the kernel's ioeventfds could take that over; the unit's comment says so.

## Round 4: what changed

The Gemini review of round 3 asked for three fixes, F1-F3, and one scheduled item, S11, was due. Only core-admin patch `0002`, the filter, the launcher, the filter's unit and the tests changed; the libvirt patches are unchanged since round 2.

- **F1, pipelined requests.** The filter sends XenStore one request of the frontend at a time and queues the rest, within the bounds above. A dom0 process that pipelines requests on `/dev/xen/xenbus` can block dom0's XenStore thread (see "Upstream follow-ups"); the frontend now cannot do that through the filter.
- **F2, a frontend that stops reading.** The filter never waits for the frontend: what it has not read waits in the filter, at most 256 KiB, while the filter keeps reading XenStore.
- **F3, the error of a failed rollback.** The stop that undoes a failed start now always logs its error, also when the start is cancelled again while the stop fails.
- **S11, the filter's socket directory.** It is removed after a stop and after a failed start.
- **Transport round 4.** The filter's tests replay the requests of the frontend at transport round 4 (`57a04f4`) for 1 and for 8 devices.

## What was tested, and how

Round 5, in a throwaway Fedora 41 KVM VM on the second build host, which runs the R4.3.2 ISO's own systemd 256.17 as PID 1 on cgroup v2. The `/dev/xen` nodes there are STAND-INS that no driver serves, `0660 root:qubes` like dom0's, and `xc` and the ioctls are test doubles (see "What this does not show"). An open that the cgroup and the file mode let through fails with `ENXIO`, a cgroup refusal gives `EPERM`, and a file-mode refusal `EACCES`.

| Check | Result | Evidence |
|---|---|---|
| Round 5's flow on round 4's units | exit 1: 12 pass, 31 fail; the XenStore and server launchers get `EPERM` on `privcmd`, with the journal lines of the candidate dom0 | [`r4units-flow_r5.log`](evidence/r5/r4units-flow_r5.log) |
| Round 5's flow on round 5's units | exit 0: 48 of 48 (round 4's 28 and 20 new) | [`r5units-flow_r5.log`](evidence/r5/r5units-flow_r5.log) |
| Round 4's own flow | 28 of 28 on round 4's units, so it cannot see the bug, and 28 of 28 on round 5's | [`r4units-flow_r4.log`](evidence/r5/r4units-flow_r4.log), [`r5units-flow_r4.log`](evidence/r5/r5units-flow_r4.log) |
| This systemd enforces `DevicePolicy=` (`R5-env-*`, in every run) | root in a unit with `DevicePolicy=closed`: `EPERM`; with `DeviceAllow=/dev/xen/privcmd rw`: `ENXIO` | the same logs |
| Negative control: the server's own sandbox | `privcmd` and `hypercall` refused with `EACCES`; the same sandbox in group `qubes` gets `ENXIO`, so the group is what keeps them out | [`r5units-flow_r5.log`](evidence/r5/r5units-flow_r5.log) |
| Mutants, one per added line | 6 of 6 killed, each by its named check | `receipt.tar.xz: r5/evidence/` (`m1-xenstore-privcmd.log` to `m6-frontend-no-userspace-notify.log`) |
| Launcher and filter tests, `pytest` | 438 passed, as in round 4 | `receipt.tar.xz: r5/evidence/units-pytest.log` |
| `black`, `pylint` | 4 files unchanged; 10.00/10 | [`units-lint.log`](evidence/r5/units-lint.log) |
| `systemd-analyze verify` of the three `@42` instances; `systemd-analyze security --offline` | verify exit 0 for round 4's and round 5's units; exposure 2.3, 2.5 and 2.3 before and after | [`units-verify-r4.log`](evidence/r5/units-verify-r4.log), [`units-verify-r5.log`](evidence/r5/units-verify-r5.log) |
| What `xc_interface_open()` opens | libxencall opens `privcmd`, then `hypercall` (Xen 4.19 `tools/libs/call/linux.c:37-70`); the ISO's library holds both paths | [`xencall-source.log`](evidence/r5/xencall-source.log), [`xencall-binary.log`](evidence/r5/xencall-binary.log) |
| Who sets the nodes' mode in R4.3.2 dom0 | only `99-qubes-misc.rules` of qubes-utils 4.3.19 | [`iso-udev-rules.log`](evidence/r5/iso-udev-rules.log) |
| Does the frontend open `hypercall` itself? | only with `--foreign-mapping`, which `--domid` refuses (source reading) | [`frontend-hypercall-source.log`](evidence/r5/frontend-hypercall-source.log) |

[`RESULTS.txt`](evidence/r5/RESULTS.txt) lists every run of round 5 with its exit status.

Round 4, on the build host, with test doubles (see "What this does not show"):

| Check | Result | Evidence |
|---|---|---|
| core-admin modules `qubes.tests.vm.qubesvm`, `qubes.tests.vm.dispvm` and `qubes.tests.ext_virtio_gpu` on `3a14e08d` | 172 tests OK, 7 skipped (round 3: 171) | [`core-admin-modules-postfix.log`](evidence/r4/core-admin-modules-postfix.log) |
| Launcher and filter tests, `pytest` in a Fedora 41 container | 438 passed: 57 launcher and 381 filter tests (round 3: 52 and 372) | `receipt.tar.xz: evidence/r4/units-pytest-postfix.log` |
| `systemd-analyze verify` of the three units; `systemd-analyze security` | verify exit 0; exposure 2.3, 2.5 and 2.3, "OK" | [`units-systemd-analyze-verify.log`](evidence/r4/units-systemd-analyze-verify.log) |
| The units under systemd 256 as PID 1, in a container with Xen test doubles | 28 of 28 checks pass, round 3's 24 and four S11 checks | [`units-systemd256-postfix.log`](evidence/r4/units-systemd256-postfix.log), harness `receipt.tar.xz: build/systemd-r4/` |
| Mutants, one per fix site (`receipt.tar.xz: build/scripts/r4/mutate-r4.py`, `receipt.tar.xz: build/scripts/r4/mutants-r4.json`) | 10 of 10 killed, each by its named test or check; 0 survived; the three control runs pass | [`mutations-r4.log`](evidence/r4/mutations-r4.log), `receipt.tar.xz: evidence/r4/mutations/` |
| Failing baselines: round 4's tests on round 3's code | core-admin: 31 tests, 1 failure (`test_086`); filter: 8 failed, 5 passed; launcher: 5 failed; units under systemd 256: 25 pass, 3 fail (the S11 checks) | [`core-admin-ext-prefix-r3.log`](evidence/r4/core-admin-ext-prefix-r3.log), [`filter-pytest-prefix-r3.log`](evidence/r4/filter-pytest-prefix-r3.log), [`launcher-pytest-prefix-r3.log`](evidence/r4/launcher-pytest-prefix-r3.log), [`units-systemd256-prefix-r3.log`](evidence/r4/units-systemd256-prefix-r3.log) |
| Control for `test_086`: the event loop does report an exception that nobody retrieved | `CONTROL PASS` | [`never-retrieved-control.log`](evidence/r4/never-retrieved-control.log) |
| Style | `black` unchanged; `pylint` 10.00/10 for core-admin and for the units | [`core-admin-black.log`](evidence/r4/core-admin-black.log), [`core-admin-pylint.log`](evidence/r4/core-admin-pylint.log), [`units-lint.log`](evidence/r4/units-lint.log) |
| Export | only `core-admin/0002` differs from round 3 | [`export.log`](evidence/r4/export.log) |

**The orchestrator's own check** (`receipt.tar.xz: evidence/orchestrator/verify-qubes-r4.out`, script `receipt.tar.xz: evidence/orchestrator/verify-qubes-r4.sh`): patch sums 14 OK and unit sums 9 OK; the patches apply and give the lane's core-admin tree; 172 tests OK (7 skipped) and 438 passed. Its own 4 one-site mutants are each killed by named tests:

| Mutant | Killed by |
|---|---|
| F3: the rollback's done callback does nothing | `test_085_failed_rollback_is_logged_and_the_cancel_goes_on`, `test_086_rollback_failing_as_the_start_is_cancelled_again` |
| F1: a forwarded request never marks XenStore busy | 6 filter tests, among them `test_relay_forwards_a_watch_only_after_the_read_before_it_is_answered` |
| F1: no bound on waiting requests | `test_main_fails_when_more_requests_wait[17-requests]`, `[65552-bytes]` |
| F2: no bound on bytes waiting for the frontend | `test_main_fails_when_the_frontend_stops_reading`, `test_relay_keeps_reading_when_the_frontend_took_part_of_a_write` |

Earlier rounds' results, the libvirt builds and tests of round 2 included, are in the handoff's sections "Round 3" and "Round 2" and under [`evidence/`](evidence/).

## What this does not show

- Everything ran against test doubles: the filter talked to socket pairs and to a xenstored test double, qubesd to a systemctl test double, and the units ran under systemd 256 in a container with Xen test doubles.
- core-admin `0003` ran only in unit tests and in a QEMU/KVM bed whose renderer is virgl over the host's llvmpipe, not amdgpu and not Xen; no real qube started with it. The full core-admin suite runs in the R4.3 rebuild r9, which has not run yet.
- The units patch of the frontend lifecycle fix ran in nested Xen inside KVM on an Intel build host, with guests that `xl` created and the units started in qubesd's order by the test bed, not by qubesd. It has not run on bare-metal Qubes.
- Round 5's units did not run in dom0. Their test ran in a KVM VM with Fedora 41's kernel 6.11.4, not dom0's 7.3.7, with STAND-IN `/dev/xen` nodes and test doubles for `xc` and the restricting ioctls. On the bare-metal candidate, the same five lines and the flag ran only as runtime drop-ins over the packaged units, which are older than round 5, in diagnostic runs (DIAGNOSTIC, NOT EVIDENCE). No RPM was built from round 5's units.
- That `--userspace-queue-notify` delivers queue notifications comes from those diagnostic runs, in which `render-check --native` passed in an opted-in qube. Round 5's harness checks only that the unit passes the flag.
- None of round 4's results ran on Xen or in Qubes. In round 4's tests the filter never met a real `/dev/xen/xenbus` or xenstored, and qubesd never handled a real domain. The packaged extension, units, launcher and filter ran on the bare-metal candidate only in the diagnostic runs.
- The second half of F3 did not reproduce. The review expected round 3 to leave the stop's exception unretrieved; with Python 3.13.9 it does not. The missing log did reproduce, and the control above shows that the test can fail.
- Round 4 did not rerun the libvirt checks or round 3's mutants. The libvirt patches are unchanged since round 2; several round-3 mutants edit code that round 4 rewrote.

## Reviews

All reviews ran on the direct Gemini route (`google/gemini-4-carbon`), as the ledger excerpt (`receipt.tar.xz: evidence/reviews/review-ledger-excerpt.md`) records. The Fable review is incomplete: Fable reviews of this subject were stopped by the provider's safeguards, and they are not retried (ledger, line 5).

| Round | Task | Verdict | Findings | Outcome | Review |
|---|---|---|---|---|---|
| 1 | `st_01a2598e` | REJECT | 14 (4 BLOCKER) | addressed in round 2 and by the gntdev restriction series | `receipt.tar.xz: evidence/reviews/review-round1.md` |
| 2 | `st_01a25a28` | ACCEPT-WITH-FIXES | 5 (2 MAJOR: the rollback left the domain-ID lock early; the filter had no watch or transaction limits) | fixed in round 3 | `receipt.tar.xz: evidence/reviews/review-round2.md` |
| 3 | `st_01a25af9` | ACCEPT-WITH-FIXES | 3: F1 (MAJOR) pipelined requests could deadlock dom0's XenStore thread, and two transactions could overlap; F2 (MAJOR) blocking writes to the frontend let the kernel's read buffers grow without bound; F3 (MINOR) the exception of a failed rollback stop was not retrieved | fixed in round 4, with S11 | `receipt.tar.xz: evidence/reviews/review-round3.md` |
| 4 | `st_01a25b58` | ACCEPT | 0 | final for the code | `receipt.tar.xz: evidence/reviews/review-round4.md` |
| 5 | `st_01a25e28` | ACCEPT | 0 (13 points checked and found correct) | final for the units | [copy](evidence/r5/review-series-qubes-r5.md) |

The copies of rounds 1, 2 and 4 differ from the originals only by the build host's name, replaced by `<build-host>`; round 3's copy is unchanged. Round 5's copy begins with a marker line; it names no host, so nothing else is changed. Its ledger line is in `receipt.tar.xz: r5/review-ledger-excerpt.md`.

## Upstream follow-ups (found by reading, not run)

Both concern dom0's `/dev/xen/xenbus` in Linux, `drivers/xen/xenbus/xenbus_dev_frontend.c`, and are for the Linux Xen maintainers. Nothing was run, and neither must be tried in a real dom0.

- **Deadlock with pipelined requests.** In Linux `b83b037f`, `xenbus_file_write()` (`xenbus_dev_frontend.c:574-645`) holds `u->msgbuffer_mutex` while an `XS_WATCH` or `XS_UNWATCH` waits for xenstored (`:628`, `:524`). The reply to an earlier request of the same open file reaches `xenbus_dev_queue_reply()` from `xenbus_thread` (`xenbus_xs.c:306`, `xenbus_comms.c:311`), which takes the same mutex (`:372`). So a dom0 process that writes a request and then a watch without waiting for the first reply can block `xenbus_thread`, and with it every XenStore reply of dom0. The orchestrator confirmed these lines by reading the source (handoff (`receipt.tar.xz: HANDOFF.md`, section "Upstream follow-up: a lock inversion in Linux's /dev/xen/xenbus (found by reading, not run)")).
- **Unbounded read buffers.** While a process does not read its `/dev/xen/xenbus` file, the kernel keeps queueing replies and watch events for it in kernel memory, with no limit (round-3 review, F2: `xenbus_dev_frontend.c:189-211` and `:266-304`).

The filter avoids both. It keeps at most one request of the frontend outstanding at XenStore, and it keeps reading `/dev/xen/xenbus` when the frontend does not read. Any other dom0 process with `/dev/xen/xenbus` open could still cause the deadlock (handoff).

## Known issues

- **The frontend lifecycle fix has run only in nested Xen.** Stopping or killing a running qube's GPU frontend hung the qube on the bare-metal candidate ([diag5](../../evidence/bare-metal-diagnostics-20261210/README.md), DIAGNOSTIC, NOT EVIDENCE). Units patch `0001` and frontend 0044-0046 end that hang in nested Xen on an Intel build host ([above](#the-frontend-lifecycle-fix-units-patch-0001)); they have not run on bare-metal Qubes. [transport-lending, "Known issues"](../transport-lending/README.md#known-issues), item 8, lists what stays open.
- **GL apps in an opted-in qube render in software.** The Qubes agent turns the `software-rendering` service on by default, so the qube's login shells export `LIBGL_ALWAYS_SOFTWARE=1`, and Mesa's EGL and GL draw with llvmpipe instead of the virtio GPU. This comes from the agent's source and a reproduction outside Qubes, not from a capture in a qube. Fixed by core-admin 0003 ([above](#core-admin-patch-0003-no-software-rendering-default-with-the-virtio-gpu)); not yet shown on the target.
- **`qvm-start` reports success when the GPU pipeline failed.** In diag2 on the bare-metal candidate, the frontend failed device setup 3.7 s after the qube was unpaused, and systemd stopped the three units; `qvm-start` exited 0, and the qube kept running without a GPU ([diag2](../../evidence/bare-metal-diagnostics-20261210/README.md), DIAGNOSTIC, NOT EVIDENCE). The extension's checks end when the units are ready, before the guest uses the device, so a later failure is not reported to `qvm-start`.
- **`MemoryMax=` and `LimitNOFILE=` are still not set.** Transport round 8 asks the server's unit for both: a `MemoryMax=` bounds the renderer's own allocations, and with the default limit of 1024 open files a guest gets about 500 shareable host blobs ([transport-lending, "Known issues"](../transport-lending/README.md#known-issues), item 4). The units here set neither.

## Open risks

- The kernel's side was read, not run: that `/dev/xen/xenbus` never needs `msgbuffer_mutex` twice with one request in flight was read in the source, not observed.
- While the filter waits in `write()` for a watch or an unwatch, it reads neither side; events wait in the kernel for that time, which xenstored bounds.
- A frontend that legitimately had more than 16 requests waiting would be stopped. The frontend at `57a04f4` has one request in flight per connection.
- The filter's memory per domain is bounded: at most 64 KiB of waiting requests, 256 KiB for the frontend, one read of 64 KiB and one incomplete message.
- `ExecStopPost=` runs as root. It removes one fixed name and one directory below `/run/qubes-virtgpu-xs`, named by a domain ID that the launcher parsed as a plain decimal number.
- Round 5: for a process that is root or has `CAP_DAC_OVERRIDE`, the device cgroup no longer blocks `privcmd` in the XenStore and server units, nor `hypercall` in all three. The only such process is the launcher, which needs them; the negative control shows that the file mode and the daemons' identities keep the daemons out.
- Round 5: the `xc` double encodes what Xen 4.19's `xc_interface_open()` opens today. If a later Xen opens another node there, the harness would not notice; a live run would.
- Round 5: a `DeviceAllow=` path that does not exist does not stop a unit, so a dom0 kernel without `/dev/xen/hypercall` still works, and xencall accepts its absence (`ENOENT`).
- Round 3's open risks 3, 4 and 5 stand (handoff (`receipt.tar.xz: HANDOFF.md`), "Open risks (round 4)").

## Not published here

The libvirt module that round 2 built (`art/`, binaries), the lane's build trees, containers and work trees, its draft handoff text, its check script `build/scripts/r4/final-check.sh` (its own search pattern contains a provider name that the publication scan blocks), and round 2's patch export (`patches-round2/`; the handoff lists its sums).

Round 5's check script `tests/bin/finalize.sh` is left out as well: its own search pattern holds the private-key marker that the publication scan blocks. `receipt.tar.xz: r5/NOT-IN-RECEIPT.txt` names it with its SHA-256.

## Source pins

Read 2026-12-09 in the lane's checkouts (`receipt.tar.xz: evidence/source-pins.txt`):

| | |
|---|---|
| qubes-core-admin | base `cbc49fc8033bfa8bc15f89bb7ec3ebd5f91942aa` (committed 2026-12-08); series `8caa269f61343542d07f69b449010691d20af079` (patch 1), `3a14e08d39dd73cfc3f2a1e94e00c4cd0ec526da` (patch 2), branch `lending` in the lane's clone, not pushed; round 3's patch 2 was `958f5281` |
| libvirt 12.8.0 source | the lane's tree at `302e02ae6c7f0ca1be202a4258358c3de31881ad` (committed 2026-12-09) |
| libvirt 10.5.0 source | the lane's tree at `777a049b1250d1ca7d04310541801913a06eed17` (committed 2026-12-09) |
| qubes-core-libvirt | main at `7f449469129cf52cea946e9bde23bd582232e9fd` ("version 12.8.0-2", 2026-11-26); `v10.5.0-3` at `6075db6be6e742790b767891ac7233937d904a87` ("version 10.5.0-3", 2026-04-29) |
| Frontend whose requests the filter's tests replay | xen-vhost-frontend transport round 4, `57a04f4ddb50f1b4aaddbe91ebd37243526bdb40` (not published in this pass) |
| Units, round 5 | not committed by the round-5 lane; its [`units/SHA256SUMS`](units/SHA256SUMS) has SHA-256 `e0b78f5bb2f8687b0c99064dbd84b605390f42bd7e82fb44d58c6483e210878f` (read 2026-12-10) |
| Units patch `0001` (frontend lifecycle fix) | `ab863c7b342c024ef9fe8750273b19e9c7dcc448` on `a04f8a9003c43e22014d189417d0ee86a47f1318` (round 5's `units/` without `SHA256SUMS`), branch `lending-r3` in the lifecycle lane's units clone, not pushed ([`source-pins.txt`](evidence/frontend-death/source-pins.txt), read 2026-12-10) |
| qubes-core-admin `0003`, round 2 | `74937f2bef57ec4d13a4a68aa5f2b3189f9e17c9` on the series (`cbc49fc8` with `0001` and `0002`; round 1 was `f7635106bf83a1b83e4fbfd01cf77cdbbb56e824`); R4.3: `a2550f75ee8bbfc262db80cecffc89e7fed22ade` on `895f71d254df498db6662ce18d5ef2009dfb0be8` (the R4.3 backport of `0001` and `0002`) on `v4.3.53` = `16d5a7333423497c0dcfd4ced50a69e958b0743b`; in the swr-default lane's clones, not pushed (read 2026-12-10) |

## Receipt

[`receipt.tar.xz`](receipt.tar.xz) is optional and not needed for review. Round 5's records are under `r5/`: the round-5 lane's handoff, its harness and mutants, the logs that `evidence/r5/` does not hold, and `r5/NOT-IN-RECEIPT.txt`, which lists the files published elsewhere or left out. Round 4's units are under `units-round4/`. For rounds 1 to 4 it holds the lane's handoff (`HANDOFF.md`); round 3's patches (`patches-round3/`); the build and test scripts, the systemd harness and round 3's units (`build/`); the reviews; and the other records of rounds 2 to 4, each at its lane path. A file cited as `receipt.tar.xz: <path>` is the member at `<path>`. `SHA256SUMS` lists the receipt, and `receipt.SHA256SUMS` lists every member with its SHA-256. To unpack and check it:

core-admin 0003's records are under `core-admin-0003/`: round 2's lane output in `out-r2/` (its handoff, scripts, the full test, mutant and pylint logs, the bed files copied from round 1, and its pinned copy of the units and patches in `qubes-round9/`) and round 1's in `out/`, kept as the record of round 1. `core-admin-0003/review-ledger-excerpt.md` holds the two review-ledger lines, and `core-admin-0003/NOT-IN-RECEIPT.txt` names the files published outside the receipt and the binary left out (round 8's pinned libvirt module, one copy in each round), by SHA-256.

The frontend lifecycle fix's records, the units patch's included, are in [transport-lending's receipt](../transport-lending/README.md#receipt), under `frontend-death/`.

```sh
sha256sum -c SHA256SUMS
mkdir receipt && tar -xJf receipt.tar.xz -C receipt
(cd receipt && sha256sum -c ../receipt.SHA256SUMS)
```
