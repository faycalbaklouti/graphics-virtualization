# Nested Xen test bed: memory lending end to end

**Round 3 rerun (2026-12-09): PASS.** The lending matrix ran again on the final round of every series: the [Xen lending series](../../components/xen-lending/README.md) round 3 (`4de49e4944dc`), the [privcmd lending series](../../components/privcmd-lending/README.md) round 3 (`de92b31720a6`) and the same libxl round-3 tools. Each of round 2's 191 checks gave the same result in round 3: 0 differ, 0 are missing and 0 are new ([round 3 rerun](#round-3-rerun-run-r3-20261209t1502z)). This is nested Xen inside a KVM VM on the AMD build host, not Qubes and not bare metal.

**Outcome of round 2 (2026-12-09):** memory lending works end to end in **nested Xen inside a KVM VM on the AMD build host. This is not Qubes and not bare metal.** The VM runs the Xen lending series round 2 (`6f214c921f09`), a Debian 13 PV dom0 with the [privcmd lending series](../../components/privcmd-lending/README.md) round 2 kernel and the libxl round-3 tools. A PVH guest read and wrote memory that dom0 lent to it from memfds through its 1 GiB window. In the main case 65,541 guest faults were resolved by lending the frame, and `lendtest` passed 62 of 62 checks. A lent page was swapped out while lent and came back on the guest's next read with a new frame and the right bytes. 193 revokes kept the XSA-535 order. A destroyed guest, a FAIL reply and a write to a read-only slot were handled as designed, and dom0's foreign maps of lent frames were refused. **Revoke timing does not meet the project's S07 bound** of 250 ms per blockable callback here: the longest callback took 901.5 ms, and revoking a 64 MiB slot took 0.9 s to 3.10 s. The Xen lane's round 3 found no such slowdown in Xen: on this bed the host's KVM sets revoke time (see the correction under [Revoke order and timing](#revoke-order-and-timing)). No GPU memory was lent, no GPU frame was drawn, and no acceptance criterion has run.

The [lane's handoff](HANDOFF-lending.md) has every step, check and command. The run records are in [`evidence/lending/`](evidence/lending/), the lane's scripts and tools in [`lending/`](lending/). The round-1 test bed is described [below](#the-round-1-test-bed).

## Round 3 rerun (run `r3-20261209T1502Z`)

Round 2's matrix ran again, case for case, on the final round of every series. It is still nested Xen inside a KVM VM on the AMD build host: **not Qubes and not bare metal**. The [lane's handoff](HANDOFF-lending.md#round-3-rerun-2026-12-09) has every step; the records are in [`evidence/lending/r3-20261209T1502Z/`](evidence/lending/r3-20261209T1502Z/). The driver [`r3-run.sh`](lending/scripts/r3-run.sh) ran detached and ended with `R3-RUN 15:27:27 DONE fail=0` and `# exit=0` ([`r3-run.txt`](evidence/lending/r3-20261209T1502Z/r3-run.txt)).

### Builds the rerun used

| Piece | What | SHA-256 | Build ID | Evidence |
|---|---|---|---|---|
| Xen | lending series round 3, `4de49e4944dc`, `debug=y` | `xen.gz` `a58f7d70a589f86483c647b857c268b0e054a9e0056ece5aa07899cd4c572b8e` | `4f54da2ec60db41a3465a8e233db845324719421` | [`copy-inputs-r3.txt`](evidence/lending/r3-20261209T1502Z/copy-inputs-r3.txt), [`booted-r3.txt`](evidence/lending/r3-20261209T1502Z/booted-r3.txt) |
| dom0 kernel | privcmd lending round 3 (`de92b31720a6`), release `7.4.0-rc6-privcmd-lending-gde92b31720a6` | `bzImage` `b90516d9bfe2858e0193efbba82e69310d5e029b62003606961f7afea54be40a`, modules (21 `.ko`) `8efce02230df8258240a0b9bb60831d96a5495eb8cd4d6add8f18cd9f6da9d6c`, config `3e3c630f4ad3e7702b9a227da06d908f6c9882523b4908cedf8c05626d777245` (the same as round 2's) | vmlinux `b72cac9e1dd30dc9576e4537cfba601a70583e37`, `xen-privcmd.ko` `f3079f3e64f88365ee83b2a8cc76cfee1eeddc18` | [`copy-inputs-r3.txt`](evidence/lending/r3-20261209T1502Z/copy-inputs-r3.txt), [`install-lab-r3.txt`](evidence/lending/r3-20261209T1502Z/install-lab-r3.txt), [`booted-r3.txt`](evidence/lending/r3-20261209T1502Z/booted-r3.txt) |
| Tools | the same build as round 2: libxl round 3 (`5b6baa52f2`) | `tools-dist.tar.gz` `351bc172c6f09badc2c07ce2ca5f99f7b3e79282e5a5400b05933df9d1f3bd43` | - | [`copy-inputs-r3.txt`](evidence/lending/r3-20261209T1502Z/copy-inputs-r3.txt), [`install-lab-r3.txt`](evidence/lending/r3-20261209T1502Z/install-lab-r3.txt) |
| Lender test and guest | the same files as round 2 | `lendtest` `a9979a34fd9ebee1b4245b9bc7e835c684c673fd94f022b17e7ddaf6f3aa0360` | - | [`install-lab-r3.txt`](evidence/lending/r3-20261209T1502Z/install-lab-r3.txt) |
| Round comparison | [`compare-rounds.py`](lending/analysis/compare-rounds.py) | `bb51fb6a8f65d5b3a60f2690117fb3d44aadebfe6804221fc9ce6778b39bf188` | - | [`SHA256SUMS-lending.txt`](SHA256SUMS-lending.txt), [`comparison/selftest.txt`](evidence/lending/r3-20261209T1502Z/comparison/selftest.txt) |

All sums of the round-3 inputs: [`inputs/SHA256SUMS-r3`](evidence/lending/inputs/SHA256SUMS-r3). The binaries are not published; the raw records of this run are named by SHA-256 in [`raw-SHA256SUMS.txt`](evidence/lending/raw-SHA256SUMS.txt).

### What booted

| Check | Result | Evidence |
|---|---|---|
| Staged files, by SHA-256 inside dom0 | `xen.gz`, `vmlinuz`, config and `System.map` equal the inputs; 21 of 21 `.ko` files equal the tarball's; `xl`, libxenlight and `xentrace` equal the round-2 tools; the five test files equal round 2's | [`install-lab-r3.txt`](evidence/lending/r3-20261209T1502Z/install-lab-r3.txt) |
| What booted, read from the running system | `xl info`: `git:4de49e4944` and build ID `4f54da2ec60db41a3465a8e233db845324719421`; `uname -r` `7.4.0-rc6-privcmd-lending-gde92b31720a6`; the vmlinux and running `xen-privcmd` build IDs: 10 of 10 lines PASS | [`booted-r3.txt`](evidence/lending/r3-20261209T1502Z/booted-r3.txt) |
| Negative control for that check: the round-2 kernel, before the install | fails by name: the 6 kernel lines and the total; the 3 Xen lines pass | [`booted-before-install.txt`](evidence/lending/r3-20261209T1502Z/booted-before-install.txt) |
| Both sanitizers live in `lendtest` | ASan: heap-use-after-free; UBSan: signed integer overflow | [`asan-probe.txt`](evidence/lending/r3-20261209T1502Z/asan-probe.txt), [`ubsan-probe.txt`](evidence/lending/r3-20261209T1502Z/ubsan-probe.txt) |

### Round 2 next to round 3

| Case | Round 2 | Round 3 | Evidence (round 3) |
|---|---|---|---|
| main: positive path, live rewrite, movement, negative cases, ordering sweep, FAIL policy | 62 checks, 0 failed; trace 12 PASS | **62 checks, 0 failed; trace 12 PASS** | [`main/`](evidence/lending/r3-20261209T1502Z/main/) |
| teardown: `xl destroy` while lent | 16 checks, 0 failed; trace 6 PASS | **16 checks, 0 failed; trace 6 PASS** | [`teardown/`](evidence/lending/r3-20261209T1502Z/teardown/) |
| rofault: guest write to a read-only slot | 11 checks, 0 failed; trace 5 PASS | **11 checks, 0 failed; trace 5 PASS** | [`rofault/`](evidence/lending/r3-20261209T1502Z/rofault/) |
| Repeat of main | 62 checks, 0 failed; trace 12 PASS | **62 checks, 0 failed; trace 12 PASS** | [`main-timing-2/`](evidence/lending/r3-20261209T1502Z/main-timing-2/) |
| Revoke order (xentrace and privcmd tracepoints, main) | 193 full chains, 0 out of order or failed | **193 full chains (100 needed), 0 out of order or failed**; the sweep: 128 revokes, 128 full, 128 generations, 128 invalidates | [`main/lendtrace-report.txt`](evidence/lending/r3-20261209T1502Z/main/lendtrace-report.txt) |
| Movement (main) | the word-A frame changed after the page-out; compaction did not move the lent page | **the same**: pagemap `0x109b39` -> `0x10a214`, Xen's MAP frame `2581702` -> `2579947`; `compact_memory` migrated 691 pages (15 failed), not the lent page | [`main/lendtest.log`](evidence/lending/r3-20261209T1502Z/main/lendtest.log) |
| FAIL policy (main) | `(XEN) d1v0 lent gpa 0x00000100013018 read: lender replied 0x2, crashing domain` | **the same line** | [`main/lendtest.log`](evidence/lending/r3-20261209T1502Z/main/lendtest.log) |
| Control: unpatched Xen staging with the round-3 kernel | `LEND_OPEN` EINVAL; 2/2 | **`LEND_OPEN` -22 EINVAL; 2/2** | [`control-stock-xen-lab-kernel/`](evidence/lending/r3-20261209T1502Z/control-stock-xen-lab-kernel/) |
| Control: round-3 Xen with Debian's stock kernel `6.12.121+deb13-amd64` | `LEND_OPEN`, `LEND_SLOT` ENOTTY; 3/3 | **`LEND_OPEN` -25 ENOTTY, `LEND_SLOT` ENOTTY; 3/3** | [`control-lab-xen-stock-kernel/`](evidence/lending/r3-20261209T1502Z/control-lab-xen-stock-kernel/) |
| Clean shutdown | `reboot: Power down`, `(XEN) Entering ACPI S5 state.` | **the same; QEMU exited** | [`vm-poweroff-final.txt`](evidence/lending/r3-20261209T1502Z/vm-poweroff-final.txt) |

[`compare-rounds.py`](lending/analysis/compare-rounds.py) pairs every check of the two rounds by its text, with numbers replaced by `#`, one row each in [`comparison/compare.md`](evidence/lending/r3-20261209T1502Z/comparison/compare.md): `COMPARE checks=191 same=168 RESULT DIFFERS=0 ONLY IN A=0 ONLY IN B=0 values differ=23` ([`comparison/compare.txt`](evidence/lending/r3-20261209T1502Z/comparison/compare.txt)). The 23 checks with different numbers pass in both rounds: run-to-run values (swap-out deltas, the frames before and after the page-out, guest sequence numbers, timings), and in the repeat run the borrower vCPU that took the FAIL read (`d1v1` in round 2, `d1v0` in round 3). Its self-test passes: two identical copies of round 2 compare as 191 "same", and planted defects are each reported ([`comparison/selftest.txt`](evidence/lending/r3-20261209T1502Z/comparison/selftest.txt)).

### Timing (recorded, not judged against S07)

| | Round 2 main | Round 2 repeat | Round 3 main | Round 3 repeat |
|---|---|---|---|---|
| Longest invalidate callback (the 64 MiB slot, 16384 frames) | 901.5 ms | 949.6 ms | 42.5 ms | 1388.4 ms |
| All 389 revoke chunks: median / p99 / max | 124.6 us / 351.6 ms / 1.09 s | 123.6 us / 487.7 ms / 801.8 ms | 378.9 us / 6.78 ms / 13.5 ms | 171.9 us / 107.1 ms / 703.1 ms |

Each run's `lendtrace-report.txt` gives these in microseconds (round 3: [`main`](evidence/lending/r3-20261209T1502Z/main/lendtrace-report.txt), [`repeat`](evidence/lending/r3-20261209T1502Z/main-timing-2/lendtrace-report.txt)); the [handoff](HANDOFF-lending.md#timing-recorded-not-judged-against-s07) has more rows. The same 64 MiB revoke took 42.5 ms in one round-3 run and 1388.4 ms in the next, a factor of 33 on one build. On this bed the host's KVM, not Xen, decides how long a revoke takes ([Xen series](../../components/xen-lending/README.md#what-this-does-not-show)), so these numbers say nothing about S07; that needs the bare-metal run. The order held in every revoke of both runs in both rounds (`CHECK no revoke out of order or failed (bad 0, error 0) PASS`).

### What the rerun reaches, and what it does not show

- It drives the teardown path that Xen round 3 changed (RR3): after `xl destroy`, revokes and `LEND_SLOT DELETE` answer `-ESRCH` and count as done, as in round 2. It does not provoke the race that RR3 closes.
- It does not reach Xen round 3's other changes: RR1 (no borrower here destroys its lender), RR2's refusal (the window starts at 4 GiB, far from the xAPIC page, and was admitted) or GR9 (stock answers for ordinary IOREQ Servers).
- GR9 cannot run on this bed: dom0 has no QEMU, so no ordinary IOREQ Server can exist next to a lending window. `xl -vvv create` of a minimal HVM guest stops with exit status 6 before any domain exists (`qemu-xen is unavailable`) ([`gr9/`](evidence/lending/r3-20261209T1502Z/gr9/)).
- privcmd round 3 changed code only on the failure path of an OPEN whose event channel cannot be bound to an IRQ. Nothing here makes a binding fail, so this run gives no evidence on that change. The round-3 module ran every lending path of the matrix.
- Not shown, as in round 2: Qubes, bare metal, a GPU, any acceptance criterion S01-S12, a grant of a lent page by the guest, `move_pages` across NUMA nodes, lender death. No review of this run.

### Source pins of the rerun (read 2026-12-09)

| | |
|---|---|
| Xen | the [Xen lending series](../../components/xen-lending/README.md) round 3, `4de49e4944dc9d17f983ae4d2c7702280830f449`, on staging `2886b63d36d2f51884bd70c3d6af10740657988f` |
| dom0 kernel | the [privcmd lending series](../../components/privcmd-lending/README.md) round 3, `de92b31720a6628c2a275dbb89212c2134835c94` (branch `lending-r3`; the lane's `lending` branch has moved since), on Linux master `b83b037f934ea2bca81cc159e11e6814bb435ac7` |
| Tools | libxl round 3, `5b6baa52f2e4fee4359c6168468456e144606faf`, the same build as round 2 |
| Controls | unpatched Xen staging `2886b63d36d2f51884bd70c3d6af10740657988f`; Debian 13's stock kernel `6.12.121+deb13-amd64` |

## Builds the lending run used

| Piece | What | SHA-256 | Build ID | Evidence |
|---|---|---|---|---|
| Xen | lending series round 2, `6f214c921f09`, `debug=y` | `xen.gz` `bc0b33ac32ee8b7a049bb488a2a64cdf32b0bbaad290c5f46df39f796e93c6f4` | `7c52da69e1554567ade09ed58376e668ce0c4d55` | [`copy-xen-r2.txt`](evidence/lending/r2-20261209T1150Z/copy-xen-r2.txt), [`install-xen.txt`](evidence/lending/r2-20261209T1150Z/install-xen.txt), [`boot-facts.txt`](evidence/lending/r2-20261209T1150Z/boot-facts.txt) |
| dom0 kernel | privcmd lending round 2 (`6ced75c76b17`), release `7.4.0-rc6-privcmd-lending-g6ced75c76b17` | `bzImage` `deae20d621efef1781470c8fc917bd1e7326b4601b2acb47109c8d674e58c75f`, modules `fd6b476cc7af55e1cbe5e6b0d697676899c78a7dadef957942b07b808ef5f79e`, config `3e3c630f4ad3e7702b9a227da06d908f6c9882523b4908cedf8c05626d777245` | vmlinux `6cebc6b5a261f2350105107f7d3f4833a0d41d4f`; running `xen-privcmd` `1d667a7f848ee88fc35e58d0e9d2cc02a466b2d8` | [`copy-inputs.txt`](evidence/lending/inputs/copy-inputs.txt), [`main/versions.txt`](evidence/lending/r2-20261209T1150Z/main/versions.txt) |
| Tools | libxl round 3 (`5b6baa52f2`), `make dist-tools` | `tools-dist.tar.gz` `351bc172c6f09badc2c07ce2ca5f99f7b3e79282e5a5400b05933df9d1f3bd43`; `libxenlight.so.4.23.0` `e3a36af86f7db394c4ae842c70c0593e07d8091f328272e5dafd4b45afaea2ae`; `xl` `1cb6639cd6ffcadf7ca0e0e37a349ff331c24be8b8bb95155d87106bda70611c`; `xentrace` `d52659d08011544eb8d437039d30e60f5bb2d61f2627c6c32735d2288f8d8ef5` | `libxenlight` `691a98cae03a574c1a9e976ef396968753fb3896` | [`source-check.txt`](evidence/lending/tools/source-check.txt), [`BUILD-INFO.txt`](lending/tools-r3/BUILD-INFO.txt), [`main/versions.txt`](evidence/lending/r2-20261209T1150Z/main/versions.txt) |
| Lender test | [`lendtest.c`](lending/lender/lendtest.c), `-Wall -Wextra -Werror`, ASan and UBSan, against privcmd round 2's UAPI header | `lendtest` `a9979a34fd9ebee1b4245b9bc7e835c684c673fd94f022b17e7ddaf6f3aa0360` | `b8ba5972c162aa3d7c018ac996567f27d053c427` | [`lender-build-9.txt`](evidence/lending/build/lender-build-9.txt), [`asan-probe.txt`](evidence/lending/r2-20261209T1150Z/asan-probe.txt), [`ubsan-probe.txt`](evidence/lending/r2-20261209T1150Z/ubsan-probe.txt) |
| Guest | the prep's PVH borrower kernel; an initrd with [`lendread.c`](lending/reader/lendread.c) | `vmlinuz` `29118d16db22fb8fa17e64e83fbbc8269ee88a2b6de28d64baf12a7022b64105`, initrd `bbd1e0d2bd4ff1aaf7c82528c910db70e16f3c1f453156054003a524c413a222`, `lendread` `74d608c6e0ca0e100d96604a794548703b1c813c8b17492b26c9e94760f41ac4` | `lendread` `d863a616896c6bc26f5fc52846ab2df93b86b832` | [`reader-build.txt`](evidence/lending/build/reader-build.txt) |
| Trace analysis | [`lendtrace.py`](lending/analysis/lendtrace.py) | `ac5d1aa6e45c33a2fd471c610c984884c81f8d94e44fcb3fb5bf60071d94ebc1` | - | [`lendtrace-selftest-4.txt`](evidence/lending/build/lendtrace-selftest-4.txt) |

The binaries, the VM image and the raw traces are not published. The raw records of the published runs are named by SHA-256 in [`raw-SHA256SUMS.txt`](evidence/lending/raw-SHA256SUMS.txt).

## Source pins of the lending run

| | |
|---|---|
| Xen | the Xen lending series round 2, `6f214c921f09e14b8f42fd46215a6937b4def263` (the Xen lane's branch, not published; [round 3 is published](../../components/xen-lending/README.md)) |
| dom0 kernel | the privcmd lending series round 2, `6ced75c76b17e230059535e64cd789a539e8301f`, 3 commits on Linux master `b83b037f934ea2bca81cc159e11e6814bb435ac7` ([round 3 is published](../../components/privcmd-lending/README.md)) |
| Tools | libxl round 3, `5b6baa52f2e4fee4359c6168468456e144606faf` (the [staging series](../../components/xen-pvh-layout/staging/README.md)) |
| Controls | unpatched Xen staging `2886b63d36d2f51884bd70c3d6af10740657988f` (the round-1 test bed's); Debian 13's stock kernel `6.12.121+deb13-amd64` |

## How the test works

- The guest is the prep's PVH borrower ([`lend-borrower.cfg`](lending/scripts/dom0/lend-borrower.cfg): 1 GiB RAM, 2 vCPUs, a virtio entry with `shm_size=1G`, `on_crash = "destroy"`). Its init runs `lendread`, which maps the window through `/dev/mem`, prints word A (read-only slot) and word B (writable slot) once a second, and runs commands that dom0 writes into a lent control page.
- [`lend-run.sh`](lending/scripts/dom0/lend-run.sh) creates the guest paused, starts `xentrace` for the Xen lane's lending events and the `xen_privcmd` tracepoints, then runs `lendtest`, which unpauses the guest and follows its console log.
- `lendtest` prints each check and, after each step, the `xl dmesg` lines that are new since its last call (`xl-dmesg|` lines; the first call prints the whole ring). These are the published Xen console excerpts.
- `lendtrace.py` decodes the Xen trace and the per-CPU ftrace text, matches the window, each revoke and each invalidate, and checks the order. Its self-test passes a synthetic positive and fails eight planted defects; those fixtures are test doubles, never hypervisor results.

## Results (run `r2-20261209T1150Z`)

| Check | Result | Evidence |
|---|---|---|
| Boot of the lab entry | `xen_version 4.23-unstable`, changeset `git:6f214c921f`, kernel `7.4.0-rc6-privcmd-lending-g6ced75c76b17`, running `xen-privcmd` `1d667a7f...` | [`boot-facts.txt`](evidence/lending/r2-20261209T1150Z/boot-facts.txt), [`boot-lab.txt`](evidence/lending/r2-20261209T1150Z/boot-lab.txt) |
| main: `lendtest main` | `RESULT PASS (62 checks, 0 failed)`; guest lines: word A 26 good, 0 bad; word B 26 good, 0 bad | [`main/lendtest.log`](evidence/lending/r2-20261209T1150Z/main/lendtest.log), [`main/console.log`](evidence/lending/r2-20261209T1150Z/main/console.log) |
| main: trace analysis | 12 of 12 checks PASS; 65,541 faults resolved (`resolve_rc`), exactly one FAIL reply | [`main/lendtrace-report.txt`](evidence/lending/r2-20261209T1150Z/main/lendtrace-report.txt) |
| teardown: `lendtest teardown` (second guest) | 16 checks, 0 failed; trace 6 of 6 PASS | [`teardown/`](evidence/lending/r2-20261209T1150Z/teardown/) |
| rofault: `lendtest rofault` (third guest) | 11 checks, 0 failed; trace 5 of 5 PASS | [`rofault/`](evidence/lending/r2-20261209T1150Z/rofault/) |
| Control: unpatched Xen staging `2886b63d36` with the lending kernel | `IOCTL_PRIVCMD_LEND_OPEN` fails with EINVAL; 2 of 2 checks | [`control-stock-xen-lab-kernel/lendtest.log`](evidence/lending/r2-20261209T1150Z/control-stock-xen-lab-kernel/lendtest.log), [`controls/`](evidence/lending/r2-20261209T1150Z/controls/) |
| Control: lending Xen with the stock Debian kernel `6.12.121+deb13-amd64` | `IOCTL_PRIVCMD_LEND_OPEN` and `IOCTL_PRIVCMD_LEND_SLOT` fail with ENOTTY; 3 of 3 checks | [`control-lab-xen-stock-kernel/lendtest.log`](evidence/lending/r2-20261209T1150Z/control-lab-xen-stock-kernel/lendtest.log), [`controls/`](evidence/lending/r2-20261209T1150Z/controls/) |
| Control: the `control` boot entry | boots `git:2886b63d36` with `6.12.121`; its files equal the prep's record, checked before every reboot | [`controls/boot-control.txt`](evidence/lending/r2-20261209T1150Z/controls/boot-control.txt), [`controls/facts-control.txt`](evidence/lending/r2-20261209T1150Z/controls/facts-control.txt) |
| Repeat of main, for timing | 62 of 62, trace 12 of 12 | [`main-timing-2/`](evidence/lending/r2-20261209T1150Z/main-timing-2/) |
| Clean shutdown | `reboot: Power down`, `(XEN) Entering ACPI S5 state.` | [`vm-poweroff-final.txt`](evidence/lending/r2-20261209T1150Z/vm-poweroff-final.txt) |

What the main case did, in order (details in the handoff, "The brief's steps, as observed"):

1. A privcmd file restricted to the guest, then `IOCTL_PRIVCMD_LEND_OPEN` over guest frame `0x100000`, `0x40000` frames (from XenStore `shm_base` and `shm_size`).
2. memfds filled with a pattern and mapped shared; slots for the control page and region A without `PRIVCMD_LEND_F_WRITE`, then region B with it.
3. The guest prints the lent pattern. dom0 rewrites A and B in place and the guest prints the new values. A guest write through the writable slot reaches dom0's memfd (`0x4c57524954455321`).
4. Movement, with 4 GiB of swap in dom0: with the guest paused, `MADV_PAGEOUT` and proactive reclaim until `mincore` shows 0 of 16 pages, then `Rss 0 kB, Swap 64 kB` and `pswpout` up by 831. The guest's next read faults again and prints the right bytes; the page's frame moved `0x12bda6` to `0x107ddb`, and the resolved frames equal Xen's MAP frames. Compaction moved other pages but not the lent one; that is recorded, not a failure.
5. The FAIL policy: deleting word A's slot while the guest reads it. The guest's next read is answered FAIL and Xen crashes the guest: `(XEN) d1v0 lent gpa 0x00000100013018 read: lender replied 0x2, crashing domain`.
6. Teardown while lent (teardown case): `xl destroy` with slots lent and the lending file open exits 0. Revokes after the guest's death complete with `-ESRCH`, which counts as done; `LEND_SLOT DELETE` returns 0 and a new ADD gets ESRCH. No `xl dmesg` line warns or crashes, and the domain is gone once the file is closed.

## Negative cases (main, live guest)

| Case | Result |
|---|---|
| dom0 foreign map (`IOCTL_PRIVCMD_MMAPBATCH_V2`, unrestricted file) of the **lent and present** word-A frame `0x100013` | refused, EINVAL; the lender's page and the guest's words unchanged |
| foreign map of a window frame without a slot (`0x130000`) | refused, EINVAL |
| control: foreign map of ordinary guest RAM (`0x1000`) | maps |
| `LEND_OPEN` on a file restricted to another domain; on an unrestricted file | EPERM; EPERM |
| `LEND_OPEN` with flags 1, nr 0, 1 GiB + 1 frame; a second window over the open one | EINVAL, EINVAL, EINVAL; EEXIST |
| `ADD` with a slot index in use; overlapping slot A's frames | EEXIST; EEXIST |
| `ADD` with an unaligned address, past the window, nr 0, flags 2, reserved 1, index 4096 | EINVAL each |
| writable `ADD` over a read-only mapping; `ADD` over private anonymous memory; `ADD` from another process | EACCES; EOPNOTSUPP; EPERM |
| `DELETE` of a missing slot; `DELETE` with `gfn` set | ENOENT; EINVAL |
| guest write to a read-only slot (rofault case) | the guest crashes (`lender replied 0x2, crashing domain`); the lender's page is unchanged |

Evidence: [`main/lendtest.log`](evidence/lending/r2-20261209T1150Z/main/lendtest.log), [`rofault/lendtest.log`](evidence/lending/r2-20261209T1150Z/rofault/lendtest.log).

## Revoke order and timing

- **Order:** 193 revokes show the full order, each matched by window, generation and epoch: leaf clear, then the flush complete on all CPUs, then the reference put, then the hypercall's return, then the notifier's success. 0 out of order, 0 failed. The order sweep gave each of 128 slots its own invalidate: 128 full chains ([`main/lendtrace-report.txt`](evidence/lending/r2-20261209T1150Z/main/lendtrace-report.txt)).
- **Longest invalidate callback:** 901.5 ms, the 64 MiB slot (16384 frames). Repeat run: 949.6 ms ([`main-timing-2/lendtrace-report.txt`](evidence/lending/r2-20261209T1150Z/main-timing-2/lendtrace-report.txt)).
- **A 64 MiB slot:** `MADV_DONTNEED` over it gives one invalidate of 901.5 ms with 64 revoke hypercalls and 900.7 ms in Xen; per 256-frame chunk, leaf clearing takes 14.1 ms, the flush 7.2 us, the reference put 0.3 us and the puts 2.9 us. `LEND_SLOT DELETE` of the same slot takes 3.05 s (leaf clearing 47.7 ms per chunk); repeat run 3.10 s.
- **All 389 revoke chunks:** median 124.6 us, p99 351.6 ms, maximum 1.09 s.
- **S07 is not met here.** It asks for at most 250 ms per blockable callback. The flush and the reference drop stay in microseconds, so the XSA-535 order holds; leaf clearing dominates. On this nested host leaf clearing is about 30 times slower on the final round-2 build than on the interim one (64 MiB slot: 56 ms on `643336cb5622` against 901 ms and 950 ms; DELETE 0.32 s against 3.05 s and 3.10 s), while the revoke loop is the same code in both. The interim numbers come from a superseded run ([handoff](HANDOFF-lending.md), "Open risks"). **Correction (round 3):** the Xen lane found no such slowdown in Xen. With the same `lendtest`, the interim and the final round-2 builds are equally slow, and both vary by a factor of 40 from run to run; the 30x compared the final build with one superseded interim run that used an older `lendtest`. On this bed the host's KVM decides how long a revoke takes ([Xen series](../../components/xen-lending/README.md#what-this-does-not-show)). The bound needs measuring on bare metal.

## What this does not show

- Qubes or bare metal: Xen ran nested inside a KVM VM on the AMD build host, with a Debian 13 PV dom0, no qubesd and no Qubes opt-in.
- A GPU: only memfd memory was lent. No GPU buffer, no virtio-GPU device, no frame, and none of the acceptance criteria S01-S12 has run.
- The final Linux series: the dom0 kernel carries privcmd round 2 (`6ced75c76b17`), not round 3; the [gntdev restriction](../../components/gntdev-restrict/README.md) is not used. The [round-3 rerun](#round-3-rerun-run-r3-20261209t1502z) carries privcmd round 3.
- Not run: a grant of a lent page by the guest (it needs guest kernel code); `move_pages` across NUMA nodes (the PV dom0 sees one node); movement by compaction (the lent page was not migrated); lender death during a lend, destroy with faults in flight, unmap while faults wait.
- No review of this run.

## Round 1: review finding F1 on AMD NPT, as the lane recorded it

On Xen round 1 (`b8c34285628a`), the guest's first read of the window faulted into the lender, privcmd resolved the frame, and `XENMAPSPACE_lend` failed with `-EEXIST` (rc -17). privcmd replied FAIL and Xen crashed the guest: `(XEN) d5v0 lent gpa 0x00000100013018 read: lender replied 0x2, crashing domain`. The trace has one window, one fault, no MAP record and FAULT_DONE reply 2. The first run, [`f1/`](evidence/lending/r1-20261209T0948Z/f1/), has no guest console log, because installing the tools had reverted `XENCONSOLED_TRACE=guest`; the repeat, [`f1-console/`](evidence/lending/r1-20261209T0948Z/f1-console/), has it. Both pass `lendtrace --expect f1`, 7 of 7. The Xen lane fixed F1 in round 2.

## Superseded records (not published)

As the lane recorded them ([handoff](HANDOFF-lending.md), "Superseded records"):

- `r2i-20261209T1125Z-probe-slot-index-collision`, on the round-2 interim build `643336cb5622`: the positive path, movement and ordering passed (trace 12 of 12), but `lendtest` `522c40d4` reused slot indices 50-59 and 99 for its negative probes, which collided with that run's ordering slots 10-137. Four negative checks and the paused teardown failed for that test reason, fixed in `a9979a34` (indices 1050 and up). Its [`SUPERSEDED.txt`](evidence/lending/superseded/r2i-20261209T1125Z-probe-slot-index-collision/SUPERSEDED.txt) is published.
- `r2i-20261209T1129Z`: an interim rerun that stopped at the reboot (a relay stall); no case ran.
- `r1-20261209T0948Z/superseded/`: earlier `lendtest` binaries' probes, two negative attempts (a driver that held the ssh session open; a memcg write on a kernel without memcg), and a first controls attempt that lost ssh.
- No result is claimed from the round-2 interim hypervisor.

## Open risks

- The revoke cost above; it was the Xen lane's to explain, and its round 3 traced it to the host's KVM, not Xen (the correction above).
- The test bed's relay can stall when a host client connects right after a session ends. The lane's [`vmlib.sh`](lending/scripts/vmlib.sh) avoids the reconnect, puts a timeout on every ssh call and restarts QEMU over QMP when contact is lost; two control boots needed that restart and then passed.
- Installing the tools over `/` reverted a prep setting in `/etc`; [`install-lab.sh`](lending/scripts/install-lab.sh) now excludes `./etc` and checks the setting.
- `xl destroy` waits 10 s and prints `unable to remove device ... virtio/N/0 - rc -9`, because no virtio backend runs; exit status 0.
- Cosmetic, in two `lendtest` check lines: the printed number is the value before the call. The FAIL step prints `faulting address 0x0` and the page-out step `0 reclaim passes`; Xen's line and the line before give the real values.

## Reproduce the lending run

On the build host, in the nested lane's directory (`/srv/qubes-lab/runs/lending.QfgOPc8i/nested`; the scripts use that path), with the test bed of round 1, the inputs above in `inputs/` and the tools built by [`build-tools.sh`](lending/tools-r3/build-tools.sh):

```sh
scripts/final-run.sh RUN                       # detached: install, boot, the cases, the controls, power-off
python3 analysis/lendtrace.py report evidence/RUN/main --expect main
```

The round-3 rerun: [`copy-inputs-r3.sh`](lending/scripts/copy-inputs-r3.sh) copies and checks the round-3 inputs, `scripts/r3-run.sh lending/RUN` runs the matrix (detached), and `python3 analysis/compare-rounds.py evidence/r2-20261209T1150Z evidence/lending/RUN evidence/lending/RUN/comparison` compares the rounds; `--selftest evidence/r2-20261209T1150Z` tests the comparison first.

## The round-1 test bed

**Outcome (round 1):** on the AMD build host, a KVM VM boots unpatched Xen staging `2886b63d` with a stock Debian 13 PV dom0 and the round-1 libxl tools of the [staging series](../../components/xen-pvh-layout/staging/README.md), with no manual step. A PVH borrower with `shm_size=1G` gets a 1 GiB window: its kernel's memory map shows the range reserved above RAM, and XenStore has `shm_base` and `shm_size`. A control borrower without the virtio entry has neither. **Nothing was lent:** the lending hypervisor and dom0 kernel have not run here, no virtio backend ran, and the borrower's driver did not probe the device. This is Xen nested under KVM, not Qubes.

### The test bed

- **VM:** q35 with `-enable-kvm -cpu host` (nested SVM), 8 vCPUs, 16 GiB in two NUMA nodes, one virtio-blk disk, no NIC, no display, no TCP listener on the host or in dom0.
- **Xen:** `console=com1 com1=115200,8n1 dom0_mem=6G,max:6G loglvl=all guest_loglvl=all`, default Kconfig (on staging `CONFIG_DEBUG=y`).
- **dom0:** Debian 13 with its stock kernel `6.12.121+deb13-amd64`, 154 packages installed by mmdebstrap with every signature checked, the Xen tools under `/usr`, and the units xenstored, xenconsoled, xen-init-dom0, xendomains and xen-watchdog. Root has no password; the only way in is one `sshd -i` per connection over a virtio-serial port, with the lab key.
- **Borrower:** [`borrower/borrower.cfg`](borrower/borrower.cfg): PVH, 1024 MiB, 2 vCPUs, `virtio = [ "type=virtio,device16,transport=mmio,shm_size=1G,backend=0,grant_usage=1" ]`; [`borrower/borrower-nowindow.cfg`](borrower/borrower-nowindow.cfg) is the same without the virtio entry. Its kernel is the [guest kernel bundle](../../components/guest-kernel/BUILD.md#a-rebuild-for-the-memory-lending-work)'s `vmlinuz`, with a busybox initrd made by [`borrower/build-initrd.sh`](borrower/build-initrd.sh) from [`borrower/init`](borrower/init).
- **Scripts:** [`run-vm.sh`](run-vm.sh) starts the VM (`--fresh` for a new overlay; it refuses below 20 GiB of free memory), [`vm-ssh.sh`](vm-ssh.sh) runs a command in dom0 and passes stdout, stderr and the exit status through byte for byte, [`stop-vm.sh`](stop-vm.sh) powers off cleanly, [`borrower/run-borrower.sh`](borrower/run-borrower.sh) starts, records, destroys and checks a borrower, and [`borrower/check-window.py`](borrower/check-window.py) is the window check. [`bin/rec`](bin/rec) writes each evidence file with its command line and `# exit=N`.

### Results of the test bed (2026-12-09)

| Check | Result | Evidence |
|---|---|---|
| Sources: hypervisor from plain staging `2886b63d`, tools from libxl round 1 `dedf8c3055` (no change under `xen/`) | `SOURCE CHECK PASS` | [`evidence/source-check.txt`](evidence/source-check.txt) |
| Xen build (`make dist-xen`, `make dist-tools`), rootless podman, 6 CPUs, 12 GiB, no network | exit 0, 0 compiler warnings | build log in [`evidence/receipt.tar.xz`](evidence/receipt.tar.xz) |
| Image build, and its negative control with Debian's retired keys | exit 0, `e2fsck` clean; the control is refused (`SIGNATURE CONTROL PASS`) | [`evidence/image-signature-control.txt`](evidence/image-signature-control.txt); build log in the receipt |
| Cold boot to dom0, no manual step | `run-vm.sh --fresh --wait` exit 0 in about 12 s; the ready line lists the units active | [`evidence/vm-boot.txt`](evidence/vm-boot.txt), [`evidence/serial-boot1.log`](evidence/serial-boot1.log) |
| `xl info` | `xen_version 4.23-unstable`, changeset `git:2886b63d36`, the command line above, `virt_caps pv hvm hap gnttab-v1 gnttab-v2`, `nr_nodes 2` | [`evidence/dom0-xl-info.txt`](evidence/dom0-xl-info.txt) |
| Transport, byte for byte against `bash -c` on the host | `TRANSPORT TEST PASS`, 9 cases: terminated and unterminated output, three trailing newlines, empty output, NUL, CR and 0xff bytes, stderr with exit 3, 1,988,895 bytes, 1 MiB of random stdin, `false`; a control with different bytes is reported as different | [`evidence/transport-test.txt`](evidence/transport-test.txt) |
| PVH borrower with the window | the kernel's E820 shows `[mem 0x0000000100000000-0x000000013fffffff] device reserved` above RAM (which ends at `0x40000000`); XenStore `backend/virtio/1/0` has `shm_base = "0x100000000"`, `shm_size = "0x40000000"`; `xl destroy` exit 0 and nothing left; `WINDOW CHECK PASS` | [`evidence/borrower-window-run.txt`](evidence/borrower-window-run.txt), [`evidence/borrower-window/`](evidence/borrower-window/) |
| Control borrower without the virtio entry | no 1 GiB reserved range, no backend; `WINDOW CHECK FAIL`, exit 1, as required | [`evidence/borrower-nowindow-run.txt`](evidence/borrower-nowindow-run.txt), [`evidence/borrower-nowindow/`](evidence/borrower-nowindow/) |
| Clean power-off, twice | dom0 shuts down, `(XEN) Entering ACPI S5 state.`, QEMU reports a guest shutdown and exits 0 | [`evidence/vm-poweroff-1.txt`](evidence/vm-poweroff-1.txt), [`evidence/vm-poweroff-2.txt`](evidence/vm-poweroff-2.txt) |
| One-time `control` boot entry, then back to `lab` | `grub-reboot control` boots the control entry once; afterwards the default applies again (a third boot was not run) | [`evidence/grub-reboot-control.txt`](evidence/grub-reboot-control.txt), [`evidence/vm-boot2-control.txt`](evidence/vm-boot2-control.txt) |
| Memory gate | with a stub `free` reporting 10 GiB, `run-vm.sh` refuses with exit 1 and starts no QEMU | [`evidence/run-vm-memory-gate-control.txt`](evidence/run-vm-memory-gate-control.txt) |

### What the round-1 test bed does not show

- No lending: neither the lending hypervisor nor the privcmd dom0 kernel nor the swap procedure has run. The only other boot entry tested, `control`, has files identical to `lab`.
- No virtio backend ran. The borrower's virtio-mmio XenBus driver is a module that the busybox initrd does not load, so the device was not probed, and XenStore shows the backend in state 1.
- The tools are round 1 of the libxl series (`dedf8c3055`), not round 3.
- The PV dom0 sees one NUMA node while Xen sees two, so `move_pages(2)` between nodes cannot run from this dom0.
- The guest kernel does not claim the window: it lists no reserved range above 1 MiB in `/proc/iomem`, so a later allocation could reach `0x100000000` unless a driver claims the window first.
- The `debian-native` recovery entry was not booted.

### Reproduce the test bed

On the build host, in `/srv/qubes-lab/runs/lending.QfgOPc8i/nested` (the scripts use that path):

```sh
./run-vm.sh --fresh --wait
./vm-ssh.sh 'xl info'
borrower/run-borrower.sh borrower.cfg evidence/<run>/borrower
./stop-vm.sh
```

The image, its build scripts, the Xen build scripts and the lab keys (`image/`, `xen-build/`, `build/`, `keys/`) are not published in this pass; the image holds lab SSH host keys. The files the VM boots are named by SHA-256:

| File | SHA-256 |
|---|---|
| `xen-build/xen.gz` (xen-syms build ID `01a3d445f3cd448f64b22e4759694d11b6dc09f9`) | `9005d384d7f01033c9bfff22362961fce597974cc8955d1cc08b96b3fa48de31` |
| `xen-build/xen-dist.tar.gz` (hypervisor and tools install trees) | `ecaeac633a0cdb0b3c0cac7a95994d5027ce572164043d6b2b04dcc6b2fe1998` |
| `libxenlight.so.4.23.0` (build ID `2cf948367385a9efa21153a77fa4140e5cdd7b22`) | `843fb411c738665a8b18001d4e72a6ecd05d43f586d8740a1db5d4cf08cc37a5` |
| `xl` (build ID `e148e3d1642935ee2b34f2b27d311ff594ecd9fe`) | `6ea3628e433e60aab0004503809a5d3b781476c0c5b0288272a630b1f0d94f63` |
| `image/base.qcow2` (dom0 disk, read-only) | `50763d81468ad1507915005fec9bc46fbf00277d04c1d1a8da0f8f99de03018e` |
| `borrower/vmlinuz` (the guest bundle's) | `29118d16db22fb8fa17e64e83fbbc8269ee88a2b6de28d64baf12a7022b64105` |
| `borrower/initrd.cpio.gz` (busybox-static `1:1.37.0-6+b9`) | `3c78001fa08d3703170d7ebaaf64b2214e02086ceffdae55c034f777575b00c2` |

### Source pins of the test bed

| | |
|---|---|
| Hypervisor | Xen staging `2886b63d36d2f51884bd70c3d6af10740657988f` (committed 2026-12-08, read 2026-12-09), unpatched |
| Tools | libxl round 1, `dedf8c3055209a6a2f4f27c09db476e00889aeff`, tree `acce089403a8ca5bc4e7f2b91b1be3ebc22de7e2` (its patches are in the [staging receipt](../../components/xen-pvh-layout/staging/evidence/receipt.tar.xz)) |
| dom0 | Debian 13, kernel `6.12.121+deb13-amd64`, GRUB 2.12-9+deb13u4 |
