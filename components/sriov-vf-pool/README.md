# SR-IOV virtual-function pool for qubes: design and prototype

This component lets a qube get an SR-IOV virtual function (VF) of a GPU from a pool when it starts.
It extends qubes-core-admin pull request #1013.
It is a design and a prototype, not a shipped feature.
It has never run with a GPU, a real VF or real hardware.

The pool's unit tests use fake hardware.
On a nested Qubes R4.3 test bed, with QEMU's emulated IOMMU and emulated network VFs, the pool also ran on real Xen and a real qubesd: it leased VFs to qubes and refused the assigns and attaches that were tried ([the pool on the bed](#the-pool-on-the-bed)).
Before that, the same bed showed the Qubes steps that the pool builds on: Qubes' own tools created VFs and gave one to an HVM qube.
[The study of dynamic memory](../../docs/vgpu-dynamic-memory.md) covers a related question: whether a qube that holds a VF can balloon its memory.
The same bed later ran four of the study's experiments, with the records in [`evidence/bed/mem/`](evidence/bed/mem/); [the study's section on them](../../docs/vgpu-dynamic-memory.md#experiments-run-after-the-review) gives the results.

## What v1 does, and its limits

- A qube with the `sriov-pool` feature gets a VF of the pool when it starts, and gives it back when it stops. An unnamed disposable gets its VF when it is created, as in PR #1013.
- The pool is the only route for a pool VF. Every other route, such as `qvm-pci assign` or an Admin API call, is refused before anything is attached ([design 2.2](design.md#22-one-route-for-a-pool-vf)).

v1 has two limits, and both follow from one fact: Linux v7.3 gives dom0 no reliable way to see that the GPU driver has cleaned a VF ([design 3](design.md#3-why-v1-never-hands-a-used-vf-to-another-qube)).

- No cross-qube reuse. A VF counts as used from the moment it is leased until dom0's next cold boot, and a used VF goes to no other qube. Only an AppVM or a StandaloneVM gets back the VF that it used last.
- The pool drains until a cold boot. With N VFs, at most N different qubes get a VF between two cold boots of dom0, and every disposable run counts as a different qube.

[Design section 4](design.md#4-kernel-interface-needed-for-reuse-proposal-not-implemented) proposes the kernel interface that reuse would need.
Each pool PF is named by its PCI address and has a profile.
The `xe` profile takes integrated Intel GPUs with the upstream `xe` driver and checks them.
The `generic` profile takes any other SR-IOV PF, with no device checks and no reset guarantee.
A qube with a VF has a fixed amount of memory, as every Qubes qube with a PCI device has ([design 2.15](design.md#215-memory-virtualization-mode-and-passthrough-at-domain-creation)).

## Status

| Where | What ran | Result |
|---|---|---|
| Unit tests: fake sysfs, kernel, libvirt and qubes, with the real core-admin event dispatcher and a real `qubes.Qubes` save and load | the pool, round 6 | 209 tests pass and 1 is skipped; 168 of 168 one-site mutants are killed by a named test |
| Nested Qubes R4.3 with Xen 4.19.5, on QEMU's emulated Intel IOMMU and QEMU's emulated 82576 network card with SR-IOV | Qubes' own tools, without the pool | With the emulated IOMMU's snoop control on, Qubes created two VFs and passed one to an HVM qube, which used it. With snoop control off, that qube did not boot in 3 attempts. |
| The same bed, with the pool | the pool, round 6, on the bed's dom0, whose core-admin is 4.3.51 | Every round-6 case passed after a dom0 cold boot: a fresh VF for each of two qubes, never one qube's VF for another, the empty-pool refusal for a qube and for a disposable, a qube's own VF back, the record unchanged across qubesd restarts, no VF without the feature, and the refusal of Admin API assigns and attaches and of a PF on pciback |
| Hardware with GPU VFs, for example an Intel iGPU with `xe` | nothing | Not run: no such machine is available to this project. |

## Apply the patches

The patches apply to PR #1013's head, `b4f3f4ceef9b7e8627eeb17a5d2eabfb41232828`.
That is one commit on qubes-core-admin `release4.3` at `16d5a7333423497c0dcfd4ced50a69e958b0743b` ("version 4.3.53"), both read on 2026-12-11.

```sh
git clone https://github.com/QubesOS/qubes-core-admin
cd qubes-core-admin
git fetch origin pull/1013/head
git checkout -b sriov-pool b4f3f4ceef9b7e8627eeb17a5d2eabfb41232828
git am /path/to/this/repository/components/sriov-vf-pool/patches/*.patch
git rev-parse 'HEAD^{tree}'    # 1efd8cddd1f4d880bd8dd82cd15bf4c313cdf602
```

| Patch | What it does |
|---|---|
| [`0001`](patches/0001-pci-move-the-attached-device-XML-parsing-into-a-func.patch) | moves the parsing of a qube's attached devices out of `on_device_list_attached()` into `attached_libvirt_names()`, with a test |
| [`0002`](patches/0002-qubesd-fire-qubesd-start-after-loading-qubes.xml.patch) | adds the `qubesd-start` event, which qubesd fires after it loads `qubes.xml`, and documents it |
| [`0003`](patches/0003-sriov-lease-pool-VFs-to-qubes-and-refuse-every-other.patch) | the pool in `qubes/ext/sriov.py`, its tests, and an asynchronous raising handler in PR #1013's dispvm test |

## Results

### The prototype

The tests ran in a rootless podman container without network, on the pinned Fedora 41 image that is the Qubes R4.3 dom0 build root.
`receipt.tar.xz: prototype/README.md` gives the commands, the test of each review finding before and after its fix, and every mutant.

| Check | Result | Evidence |
|---|---|---|
| `qubes.tests.ext_sriov`, `qubes.tests.devices`, `qubes.tests.devices_pci` and `qubes.tests.vm.dispvm` | 209 tests pass and 1 is skipped | [`r6.log`](evidence/tests/r6.log), [`r6-test.txt`](evidence/tests/r6-test.txt) |
| The 121 `ext_sriov` tests against round 5's `sriov.py` | 112 pass; the 9 that fail are the tests of round 6's three fixes | [`r6-baseline.log`](evidence/tests/r6-baseline.log) |
| Those 9 tests against round 5's code | each fails for its finding's reason | [`r6-before.log`](evidence/tests/r6-before.log) |
| One-site mutants written with the prototype, each run against its named test | 168 of 168 killed | [`mutants-summary.txt`](evidence/tests/mutants-summary.txt); the full log is `receipt.tar.xz: prototype/logs/r6-mutants.log` |
| One-site mutants written by an independent checker, one for each of round 6's three fixes | 3 of 3 killed by name | [`orch-r6.log`](evidence/tests/orch-r6.log) |
| pylint with the repository's `.pylintrc`, on the 7 changed files | 10.00/10 | [`pylint.log`](evidence/tests/pylint.log) |
| black with 80 columns, the repository's setting | 7 files left unchanged | [`black-80.log`](evidence/tests/black-80.log) |
| `git am` of the 3 patches onto `b4f3f4ce`, repeated for this publication | applies; the tree equals that of the prototype's final commit, `1efd8cdd` | [`git-am.txt`](evidence/tests/git-am.txt) |

### The test bed, without the pool

The bed is a nested Qubes R4.3 with Xen 4.19.5, inside QEMU 8.2.2 with KVM on the build host.
QEMU emulates an Intel IOMMU and an Intel 82576 network card (`igb`) with SR-IOV.
Run 1 used QEMU's default IOMMU settings, in which snoop control is off; run 2 turned snoop control on.
`receipt.tar.xz: bed/` holds this run's report (`REPORT.md`), its two boot scripts and its saved Xen logs.
The records below come from the run directory `sriov-bed-20261212`.
Each is a published copy whose first line gives the original's SHA-256 and what was replaced: MAC addresses, and the build host's name.

| Check | Result | Evidence |
|---|---|---|
| Xen finds the emulated IOMMU | yes, in both runs: queued invalidation, interrupt remapping and shared EPT/VT-d tables on; posted interrupts off | [`step5-dom0.txt`](evidence/bed/step5-dom0.txt) (run 1), [`step7-vtd-snoop.txt`](evidence/bed/step7-vtd-snoop.txt) (run 2) |
| Snoop control | off in run 1, on in run 2 | the same two records |
| `xl info` virt_caps | gains `hvm_directio`, `pv_directio` and `iommu_hap_pt_share` | [`inventory.txt`](evidence/bed/inventory.txt), [`step5-dom0.txt`](evidence/bed/step5-dom0.txt), [`step7-vtd-snoop.txt`](evidence/bed/step7-vtd-snoop.txt) |
| VFs while Qubes holds the network card on pciback | refused: the write to `sriov_numvfs` fails with "No such file or directory", because pciback cannot configure SR-IOV | [`step5-dom0.txt`](evidence/bed/step5-dom0.txt), [`step5b-dom0.txt`](evidence/bed/step5b-dom0.txt) |
| VFs after the card goes back to its `igb` driver | 2 VFs, 01:10.0 and 01:10.2, in both runs; Xen logs "PCI add virtual function"; `qvm-pci` lists both | [`step5b-dom0.txt`](evidence/bed/step5b-dom0.txt), [`step5b-dom0-snoop.txt`](evidence/bed/step5b-dom0-snoop.txt) |
| Assign VF 01:10.0 to the HVM qube sriov-vf1 | `qvm-pci assign --required` stores the assignment | [`step7-setup.txt`](evidence/bed/step7-setup.txt), [`step7-check.txt`](evidence/bed/step7-check.txt) |
| sriov-vf1 starts, run 1 (snoop control off) | no: 3 attempts, each stopped at a different point | [`step7-startvf.txt`](evidence/bed/step7-startvf.txt), [`step7-diagvf.txt`](evidence/bed/step7-diagvf.txt) to [`step7-diagvf4.txt`](evidence/bed/step7-diagvf4.txt), [`step7-retryvf-attempt2.txt`](evidence/bed/step7-retryvf-attempt2.txt), [`step7-retryvf-attempt3.txt`](evidence/bed/step7-retryvf-attempt3.txt) |
| sriov-vf1 starts, run 2 (snoop control on) | yes, in one attempt, within the 600 s qrexec wait | [`step7-snoopvf-snoop.txt`](evidence/bed/step7-snoopvf-snoop.txt) |
| The VF inside sriov-vf1, run 2 | `lspci` shows "82576 Virtual Function [8086:10ca]" on `igbvf`; after `ip link set ens6 up` the link reports "LOWER_UP"; the VF took MSI-X interrupts and sent one packet | [`step7-guestvf-snoop.txt`](evidence/bed/step7-guestvf-snoop.txt), [`step7-vfup-snoop.txt`](evidence/bed/step7-vfup-snoop.txt) |
| IOMMU faults | none: the saved Xen logs of both runs have 0 DMAR, DMA or IOMMU fault lines; by the end of run 1 the console ring had dropped its oldest lines | [`iommu-faults.txt`](evidence/bed/iommu-faults.txt) |
| Negative control: the HVM qube sriov-ctl1, same template, no VF (run 1) | boots; its `lspci` shows 7 emulated devices and no 8086:10ca device, and `igbvf` is not loaded | [`step7-startctl.txt`](evidence/bed/step7-startctl.txt), [`step7-ctlpci.txt`](evidence/bed/step7-ctlpci.txt), [`step7-guestctl.txt`](evidence/bed/step7-guestctl.txt) |
| The VF after sriov-vf1 stops | assignable again, in both runs | [`step7-finalstate.txt`](evidence/bed/step7-finalstate.txt), [`step7-finalstate-snoop.txt`](evidence/bed/step7-finalstate-snoop.txt), [`step7-stopvf-snoop.txt`](evidence/bed/step7-stopvf-snoop.txt) |
| Hot-attach of a VF to a running qube | refused, both by `qvm-pci attach` and by `xl pci-attach` | [`step7-hotplugctl.txt`](evidence/bed/step7-hotplugctl.txt), [`step7-xlattachctl.txt`](evidence/bed/step7-xlattachctl.txt) |

### The pool on the bed

The pool then ran on the same bed: Xen 4.19.5 and the bed's real qubesd, with the network card's two emulated VFs as the pool and the `generic` profile (`sriov-vfs.00_03.0-00_00.0=generic:2` on dom0; [`p1-inventory.txt`](evidence/bed/proto/p1-inventory.txt)).
Four test qubes had the `sriov-pool` feature: three HVM AppVMs with 800 MiB of memory and no network, and a disposable template set up the same way.
A fifth HVM qube had no feature.
Round 5 ran first, after the PF went back from pciback to its `igb` driver ([`p6-rebind.txt`](evidence/bed/proto/p6-rebind.txt)).
Then round 6 was installed and dom0 was cold-booted, and every case with a letter below ran on round 6.
The records come from the same run directory, subdirectory `proto/`, and are published as masked copies in the same way as the records above.

The bed's dom0 runs qubes-core-dom0 4.3.51, two releases older than 4.3.53, the base of PR #1013.
PR #1013 and the three patches went onto dom0's 4.3.51 files: three modules with `patch -F0`, the new `qubes/ext/sriov.py` as a whole file, and one entry-point line.
In `qubes/vm/dispvm.py`, PR #1013's 20 lines were placed by the lines around them, because a later upstream change rewrote the two lines after them and `patch` refused that hunk.
Nothing else went into dom0.
The unit tests pass on both trees: 209 on the tag's 4.3.53 base and 205 on upstream 4.3.51 with the series, each with 1 skipped.
The four tests missing on 4.3.51 are three upstream tests from 4.3.52 and 4.3.53, and one test of patch 1 whose hunk sits among them.
After the run, dom0's original files were restored, and `rpm -V` matched the state before the install.

| Check | Result | Evidence |
|---|---|---|
| Install of round 5, and of round 6 with a dom0 cold boot | the installed files matched their manifests; after the reboot there was no record, no marker and no VF | [`p4-install.txt`](evidence/bed/proto/p4-install.txt), [`r6-install.txt`](evidence/bed/proto/r6-install.txt), [`r6-boot.txt`](evidence/bed/proto/r6-boot.txt) |
| a: a qube gets a fresh VF | `qvm-start sriov-a` returned 0; qubesd logged "Assigning SR-IOV virtual function 00_03.0-00_10.0", the record marked that VF used by sriov-a, and the qube's `lspci` showed the 82576 VF on `igbvf` | [`r6-case-a.txt`](evidence/bed/proto/r6-case-a.txt) |
| b: a second qube gets the other fresh VF, never the first one's | sriov-b got 00_10.2, and its guest showed it on `igbvf`; after sriov-b stopped, both VFs were used, one by each qube | [`r6-case-b.txt`](evidence/bed/proto/r6-case-b.txt) |
| c: a third qube, with no fresh VF left | refused: "No usable SR-IOV virtual function 8086:10ca for qube sriov-c; held by: none; used, dirty until dom0 cold boot: 2; unknown history: 0" | [`r6-case-ce.txt`](evidence/bed/proto/r6-case-ce.txt) |
| d: a qube gets its own VF back | sriov-a got 00_10.0 again while both VFs were used, and its guest showed it on `igbvf` | [`r6-case-d.txt`](evidence/bed/proto/r6-case-d.txt) |
| e: a disposable of an opted-in template | refused with the same error; the disposable was created on disk, then removed, and no qube was left behind | [`r6-case-ce.txt`](evidence/bed/proto/r6-case-ce.txt) |
| f: qubesd restarts while a lease is held | the record was byte-identical before and after, and the qube kept its VF; a restart after the qube stopped also left the record unchanged | [`r6-case-f.txt`](evidence/bed/proto/r6-case-f.txt), [`r6-stop-a1.txt`](evidence/bed/proto/r6-stop-a1.txt) |
| g1: a qube without the feature | got no VF: no lease, and its `lspci` showed no 8086:10ca device | [`r6-case-g.txt`](evidence/bed/proto/r6-case-g.txt), [`r6-case-g3.txt`](evidence/bed/proto/r6-case-g3.txt) |
| g2: `qvm-pci assign` of a pool VF or of the PF, and a raw `admin.vm.device.pci.Attach` of a pool VF | refused: qubesd logged "permission denied" for each call; stock code had accepted the same assign on this bed | [`r6-case-g.txt`](evidence/bed/proto/r6-case-g.txt), [`r6-case-g2.txt`](evidence/bed/proto/r6-case-g2.txt), [`step7-setup.txt`](evidence/bed/step7-setup.txt) |
| g3: a PF on pciback | refused in 2 s, "it is bound to pciback, not to its own driver", and nothing was written | [`r6-boot.txt`](evidence/bed/proto/r6-boot.txt); round 5: [`p5-pciback.txt`](evidence/bed/proto/p5-pciback.txt) |
| A used VF stays used until a cold boot | round 5 left 00_10.0 used by sriov-a; after the cold boot the record was gone and both VFs were created fresh | [`case-a.txt`](evidence/bed/proto/case-a.txt), [`r6-boot.txt`](evidence/bed/proto/r6-boot.txt), [`r6-case-a.txt`](evidence/bed/proto/r6-case-a.txt) |
| IOMMU faults | 0 fault lines in Xen's log, in 19 checks in 13 records of both rounds | [`iommu-faults.txt`](evidence/bed/iommu-faults.txt) |
| The unit tests on both trees | 209 tests on 4.3.53 and 205 on 4.3.51, `OK (skipped=1)` each | [`test-r6-ref-4.3.53.log`](evidence/bed/proto/test-r6-ref-4.3.53.log), [`test-r6-on-4.3.51.log`](evidence/bed/proto/test-r6-on-4.3.51.log) |
| Restore | all 13 original files matched their backup hashes, and `rpm -V qubes-core-dom0` showed the same as before the install | [`restore.txt`](evidence/bed/proto/restore.txt) |

Round 5's first pool qube stalled early in its boot, after "APIC: Switch to symmetric I/O mode setup", while the host was heavily loaded.
qrexec timed out after 600 s, the lease was released, and the VF stayed used, as the rules say ([`case-a.txt`](evidence/bed/proto/case-a.txt), [`peek-a.txt`](evidence/bed/proto/peek-a.txt)).
In round 6, the qube without a VF stalled early in its first boot for 469 s, so the stall happened with and without a VF, and every start of a VF qube reached qrexec, in 87 to 231 s.
The run's report reads this as a limit of the nested bed under host load, not of the pool. Each condition was seen once or twice, so this is a reading, not a proof.

A refused assign or attach shows the user only "Got empty response from qubesd", because qubesd does not pass on why it refused a call.
That may matter for how the pool reports a refusal.
[`steps.log`](evidence/bed/proto/steps.log) gives the time and exit status of every step, and `receipt.tar.xz: bed/` holds the run's report (`REPORT-proto.md`) and its exact commands.

## What this does not show

- No GPU and no real VF. The bed's VFs are QEMU's emulated 82576 network VFs. Nothing ran with a GPU, with the `xe` driver or with GPU firmware, and the `xe` profile is tested only with fakes.
- No hardware IOMMU. The bed's IOMMU is QEMU's emulation. How a real IOMMU, PCIe ACS, ATS and GPU firmware behave is left to the hardware tests in [design section 5](design.md#5-what-only-hardware-can-show).
- The pool ran on one nested bed whose dom0 has core-admin 4.3.51, not PR #1013's 4.3.53 base, and each case ran once. That run had no VF reset or PF recycle, one dom0 cold boot, and no `qvm-clone`, backup restore, preload or named-disposable case.
- The unit tests do not run a real `QubesVM.start()`, a real disposable's creation, a real libvirt or real udev timing; the bed run did, for its cases only. `receipt.tar.xz: prototype/README.md`, section "What was not tested", lists every gap of the unit tests.
- Nothing about what a VF keeps between owners or after a cold boot. That is why v1 never gives a used VF to another qube.
- Why the bed's VF qube needed snoop control, and why guests stall early in boot under host load, is not known. Both may be specific to nested emulation.
- No security claim. The reviews read the design and the code; no attack was run against the pool.

## Files

| Path | What |
|---|---|
| [`design.md`](design.md) | the design, round 6; sections 11 to 15 list every review finding |
| [`patches/`](patches/) | the three patches, made with `git format-patch` against `b4f3f4ce`, and their `SHA256SUMS` |
| [`evidence/tests/`](evidence/tests/) | the prototype's round-6 test, lint and mutant records, and the publication's `git am` check |
| [`evidence/bed/`](evidence/bed/) | the records of the bed's first run, cited above; `proto/`, the records of the pool's run; `mem/`, the records of the memory experiments, which the study cites; and `iommu-faults.txt` |
| [`receipt.tar.xz`](receipt.tar.xz) | `prototype/`: the prototype's README, test runner, image, mutant tool, round 5's `sriov.py` and its logs; `bed/`: the reports of the bed's three runs, the boot scripts, the saved Xen logs, the pool run's commands, scripts and round-5 test logs, and the memory run's commands, scripts and build files; `reviews/`: copies of the five design reviews and of the three reviews of the memory study |
| [`receipt.SHA256SUMS`](receipt.SHA256SUMS) | every member of the receipt |
| [`SHA256SUMS`](SHA256SUMS) | every file here except this README and the files named `SHA256SUMS` |

## Reviews

Each round of the design was reviewed by an adversarial reviewer, who tried to refute it.
Design sections 11 to 15 list every finding, the code that confirms it, and what changed.

| Round | What was reviewed | Reviewer | Verdict | Findings | What happened |
|---|---|---|---|---|---|
| 1 | the design | Gemini (`google/gemini-4-carbon`), direct | REJECT | 9: 3 BLOCKER, 4 MAJOR, 2 MINOR | changed in round 2 ([section 15](design.md#15-review-of-round-1-findings-and-changes)) |
| 2 | the design | Gemini (`google/gemini-4-carbon`), direct | REJECT | 8: 3 BLOCKER, 3 MAJOR, 2 MINOR | changed in round 3 ([section 14](design.md#14-review-of-round-2-findings-and-changes)) |
| 3 | the design | Gemini (`google/gemini-4-carbon`), direct | REJECT | 8: 3 BLOCKER, 4 MAJOR, 1 MINOR | changed in round 4 ([section 13](design.md#13-review-of-round-3-findings-evidence-and-changes)) |
| 4 | the design | Gemini (`google/gemini-4-carbon`), direct | REJECT | 5: 2 BLOCKER, 2 MAJOR, 1 MINOR | changed in round 5 ([section 12](design.md#12-review-of-round-4-findings-evidence-and-changes)) |
| 5 | the design and the prototype | Gemini (`google/gemini-4-carbon`), direct | ACCEPT-WITH-FIXES | 3: 2 MAJOR, 1 MINOR | round 6 makes the three fixes ([section 11](design.md#11-review-of-round-5-findings-and-fixes)) |
| 6 | round 6's three fixes | no new review | - | - | one one-site mutant per fix, written by an independent checker; each is killed by name ([`orch-r6.log`](evidence/tests/orch-r6.log)) |
| 1 to 6 | | Fable | not launched (incomplete) | - | - |
