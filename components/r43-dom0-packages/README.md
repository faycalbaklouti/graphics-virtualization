# Qubes R4.3 dom0 packages: stock rebuild and lab signing

**Outcome:** a builder that rebuilds four stock Qubes R4.3 dom0 components from their signed tags and signs the 77 RPMs into a dnf repository with a lab key. The memory-lending patches are to be built later in exactly this way. These rebuilds carry **no** patch: their NEVRAs equal the stock R4.3 packages except for the release tag `virtgpulab0`. Nothing was installed in a live dom0; dom0's and the UpdateVM's steps were replayed in containers.

| Component | Tag, signed by the Qubes maintainer key `0064428F455451B3EBE78A7F063938BA42CFA724` | Commit |
|---|---|---|
| qubes-vmm-xen | `v4.19.6-7` | `9a0e6ec386ae5e0960a63c665147bf8c67abe0b7` |
| qubes-linux-kernel | `v7.3.7-1-latest` (kernel-latest 7.3.7-1, then in current-testing) | `44b9a3c532aadc492b245012dcd0446eb99e7677` |
| qubes-core-libvirt | `v10.5.0-3` | `6075db6be6e742790b767891ac7233937d904a87` |
| qubes-core-admin | `v4.3.53` (qubes-core-dom0 4.3.53-1, current R4.3; the R4.3.2 ISO installs 4.3.51) | `16d5a7333423497c0dcfd4ced50a69e958b0743b` |

[`builder/README.md`](builder/README.md) explains the build: qubes-builderv2's own scripts check the tags and sources, render the specs and sign, while `rpmbuild` runs in a capped Fedora 41 container without network instead of builderv2's privileged executor. Every package gets `--define 'dist .virtgpulab0.fc41'`, so `xen-hypervisor-2001:4.19.6-7.fc41` becomes `...-4.19.6-7.virtgpulab0.fc41` and `uname -r` of the kernel becomes `7.3.7-1.qubes.virtgpulab0.fc41.x86_64`. [`HOWTO-INSTALL.md`](HOWTO-INSTALL.md) has the dom0 steps: copy the repository to the UpdateVM, check and import the key, add [`virtgpu-lab.repo`](virtgpu-lab.repo), then `sudo qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab --action=upgrade`.

**The lab keys.** The lab packages of updates r7 and r8 are signed with the first lab key, [`RPM-GPG-KEY-virtgpu-lab`](RPM-GPG-KEY-virtgpu-lab) (SHA-256 `eddf45fb1e0bb55cd54830248cf4cb7c75efe97e5d84f41607aa55154067b722`), "Qubes virtio-GPU lab packages <lab@invalid>", RSA 4096, sign-only, fingerprint `483A 4C3E 8D82 CED2 BA2A  33DD E3CA CA4E 34FC B02F` ([`.fingerprint`](RPM-GPG-KEY-virtgpu-lab.fingerprint)). Its private part was lost with the first AMD build host, so it signs nothing after r8. The lab packages of update r9 are signed with a new lab key with the same parameters, fingerprint `7406 F760 8848 0BD9 E8FA  7D24 BFE7 78D7 F452 0614`. Its public key is published here: [`evidence/r9/RPM-GPG-KEY-virtgpu-lab`](evidence/r9/RPM-GPG-KEY-virtgpu-lab) (SHA-256 `9d4c66b817cd893a87d03a586e543f6c834661437f9800180a8bbc9b17e3f9ab`, [`.fingerprint`](evidence/r9/RPM-GPG-KEY-virtgpu-lab.fingerprint)). r9's lab packages do not verify with the first key. [`HOWTO-INSTALL.md`](HOWTO-INSTALL.md) checks the first key's fingerprint in step 3. [Update r9](evidence/r9/update-r9.md#dom0-only-install-from-r8) lists the dom0 update from r8 to r9 with the new fingerprint; its step numbers refer to r9's own install guide, which is not published here. Neither key has a passphrase, by design: any process of the build host's user can sign with it. The r9 private key stays on its build host. Never install either key in a dom0 outside the lab.

<!-- lending-changes:begin -->
## Lending changes in these packages

The stock rebuilds above carry no patch. Update r8 of the lab packages (bundle `virtgpu-lab-inputs-r8-20261210T134002Z.tar`, SHA-256 `efcf2b0e9ca7146f650e9ab73bfa8c81b664f103d42a9c77702593dcc4b8f115`) ships the dom0 packages below with the lending changes, built with this builder and signed with the same key. Their names and versions come from the bundle's package headers ([`evidence/lending-changes-r8.txt`](evidence/lending-changes-r8.txt)).

| Package NEVRA | What changed | Published patches (path) | Review record |
|---|---|---|---|
| `xen-hypervisor-2001:4.19.6-7.virtgpulab3.fc41.x86_64`, with the other packages built from `xen` | Xen memory lending: round 3 ported to 4.19.6, one TLB flush per revoke chunk on AMD's NPT, and the libxl series; built with `CONFIG_TRACEBUFFER=y`, a lab deviation for the acceptance harness's xentrace checks | [`xen-lending/patches/qubes-vmm-xen-r4.3/`](../xen-lending/patches/qubes-vmm-xen-r4.3/) | [xen-lending, R4.3 backport](../xen-lending/README.md#r43-backport): R1 and R2 |
| `kernel-latest-1000:7.3.7-1.qubes.virtgpulab3.fc41.x86_64`, with `kernel-latest-modules` and `kernel-latest-devel` | privcmd memory lending (round 4) and gntdev restriction (round 5) | [`privcmd-lending/patches/qubes-linux-kernel-r4.3/`](../privcmd-lending/patches/qubes-linux-kernel-r4.3/) | [privcmd-lending, R4.3 backport](../privcmd-lending/README.md#r43-backport): R3 |
| `libvirt-daemon-driver-libxl-1000:10.5.0-3.virtgpulab1.fc41.x86_64` | on x86 PVH, a virtio video device with blob resources becomes a libxl virtio GPU with a shared memory window, and the GVT-g settings are refused for it | [`qubes-lending/patches/qubes-core-libvirt-v10.5.0-3/`](../qubes-lending/patches/qubes-core-libvirt-v10.5.0-3/) `0001`-`0004`, the same code changes as the build's; the build also has a test-list patch for libvirt's own `%check`, not published | [qubes-lending, Reviews](../qubes-lending/README.md#reviews) |
| `qubes-core-dom0-0:4.3.53-1.virtgpulab1.fc41.noarch` | core-admin `0001` (template) and `0002` (lifecycle extension) on `v4.3.53`, without `0003` | [`qubes-lending/patches/core-admin-v4.3.53/`](../qubes-lending/patches/core-admin-v4.3.53/) `0001`-`0002`, the same code changes as the build's | [qubes-lending, Reviews](../qubes-lending/README.md#reviews) |
| `qubes-virtgpu-dom0-0:0^20261210.1319-1.virtgpulab1.fc41.x86_64` | the GPU server, the frontend and the units that run them for an opted-in qube | [`transport-lending/patches/`](../transport-lending/patches/), [`qubes-lending/units/`](../qubes-lending/units/) and [`qubes-lending/patches/units/`](../qubes-lending/patches/units/); the exact inputs of update r8's build are recorded only on the build host | [transport-lending, Review history](../transport-lending/README.md#review-history-rounds-2-to-8); [qubes-lending, Reviews](../qubes-lending/README.md#reviews) |

`libvirt-daemon-driver-libxl` and `qubes-core-dom0` are byte for byte the final bundle's packages, which the R4.3 userspace lane's run `20261209T220331Z` built. The guest packages of update r8 are in [r43-vm-packages](../r43-vm-packages/README.md#lending-changes-in-these-packages). Each linked review table records the Gemini verdicts as written and Fable as incomplete: the Fable review of this subject was stopped by a provider safeguard; not relaunched, not reworded.
<!-- lending-changes:end -->

## Reviews

This table lists the reviews of the series in these packages, as the review ledger records them. Each linked section holds the series' full review history, including the rounds before its R4.3 backport. The last row records a review that a provider safeguard stopped on this subject; it was not relaunched, so it is recorded as incomplete.

| Series | Reviewer | Verdict | Findings | Record |
|---|---|---|---|---|
| Xen memory lending, R4.3 backport, round 1 (`958abd9395cb`) | Gemini, the backport lane's own review | no BLOCKER or MAJOR | 2 MINOR, both defects of stock 4.19.6 or Qubes that lending paths reach | [xen-lending, R4.3 backport](../xen-lending/README.md#r43-backport) |
| Xen memory lending, R4.3 backport, round 2 (`6044524eb5`, with `1308`) | Gemini | ACCEPT | 1 MINOR: round 3's documented behaviour, carried as it is (`-ESRCH` for a server ID that is gone, on a dying domain with lending history). The shipped `virtgpulab3` build is this round with `CONFIG_TRACEBUFFER=y`. | [xen-lending, R4.3 backport](../xen-lending/README.md#r43-backport) |
| privcmd lending and gntdev restriction, R4.3 kernel backport, round 1 (`eb70243a51b4`) | none | no review run | none; round 2 replaced it after round 1 failed on KUnit report lines | [privcmd-lending, R4.3 backport](../privcmd-lending/README.md#r43-backport) |
| privcmd lending and gntdev restriction, R4.3 kernel backport, round 3 (`virtgpulab3`: privcmd round 4 and gntdev round 5 on 7.3.7) | Gemini | ACCEPT | 1 MINOR: in the lane's `trace.tsv`, row 6 (`Patch106`) names `Patch105` in its adaptations text, left from round 1's numbering. Still open: `trace.tsv` is not published yet. | [privcmd-lending, R4.3 backport](../privcmd-lending/README.md#r43-backport) |
| qubes-lending code, rounds 1 to 4 | Gemini | REJECT, ACCEPT-WITH-FIXES, ACCEPT-WITH-FIXES, ACCEPT | round 1: 14, with 4 BLOCKER; round 4: 0, final for the code | [qubes-lending, Reviews](../qubes-lending/README.md#reviews) |
| qubes-lending units, round 5 | Gemini | ACCEPT | 0; 13 points checked and found correct | [qubes-lending, Reviews](../qubes-lending/README.md#reviews) |
| core-admin `0003`, round 1 (in update r9 only) | Gemini | ACCEPT-WITH-FIXES | 1 MAJOR, fixed in round 2: the tests called the handler directly, so its event registration was untested. 2 MINOR: one declined, with the reason in the record; one a known limitation. | [qubes-lending, core-admin patch 0003](../qubes-lending/README.md#core-admin-patch-0003-no-software-rendering-default-with-the-virtio-gpu) |
| core-admin `0003`, round 2 (in update r9 only) | none | not reviewed again | only the tests and the commit message changed | [qubes-lending, core-admin patch 0003](../qubes-lending/README.md#core-admin-patch-0003-no-software-rendering-default-with-the-virtio-gpu) |
| Transport (the frontend, vhost, rust-vmm-xen and the GPU server), round 2 | Gemini | REJECT | 8, with 1 BLOCKER (a guest reset killed the server through a second `SET_OWNER`) and 5 MAJOR, fixed in round 3 | [transport-lending, review history](../transport-lending/README.md#review-history-rounds-2-to-8) |
| Transport, final rounds: the frontend, vhost and rust-vmm-xen at round 6; the server and vm-memory at round 8 | Gemini | ACCEPT, ACCEPT | 3 MINOR and 2 MINOR; the linked table lists every round from 2 to 8 | [transport-lending, review history](../transport-lending/README.md#review-history-rounds-2-to-8) |
| Frontend lifecycle fix, rounds 1 to 3 | Gemini | REJECT, ACCEPT-WITH-FIXES, ACCEPT | round 1: 9, with 4 BLOCKER. Round 2: 8 fixed, 1 partly fixed, 5 new. Round 3: those 5 fixed, 0 new findings. Update r8 ships round 3. | [transport-lending, the frontend lifecycle fix](../transport-lending/README.md#the-frontend-lifecycle-fix-frontend-0044-0046-and-the-units-patch) |
| Vulkan export fix (server `0050` and `0051`, rutabaga_gfx), rounds 1 and 2 | Gemini | ACCEPT-WITH-FIXES, ACCEPT-WITH-FIXES | round 1: 2 MAJOR and 2 MINOR, handled in round 2. Round 2: no BLOCKER; 1 MAJOR (the GPU tests, checkpoint 4's live run and `rpmbuild -ba` had not run) and 3 MINOR about the server and rutabaga_gfx. | [round 1](../transport-lending/evidence/reviews/review-series-vk-export.md), [round 2](../transport-lending/evidence/reviews/review-series-vk-export-r2.md) |
| every series above | Fable | incomplete | none: a provider safeguard stopped the Fable review of this subject, and it was not relaunched | none |

## Results

Each check writes its command, full output and exit status, and passes only if its own negative controls are rejected ([`evidence/checks-summary.txt`](evidence/checks-summary.txt): 6 of 6 PASS).

| Check | Result | Evidence |
|---|---|---|
| Every build step (tag check, fetch, source RPM, build dependencies, rpmbuild) | Every step of the final run exited 0; attempt 1's failed steps are listed | [`evidence/build-steps.txt`](evidence/build-steps.txt) |
| NEVRA and file lists against the stock R4.3 RPMs | 76 of 76 shared packages PASS. 72 have identical file lists once build-id and debug paths are removed; the 4 kernel-latest packages differ only by the release string in their paths | [`evidence/stock-vs-rebuilt.txt`](evidence/stock-vs-rebuilt.txt) |
| `rpm -K` with the lab key in a scratch rpmdb | 77 of 77 OK; with an empty rpmdb 77 of 77 rejected; 77 of 77 unsigned builds rejected | [`evidence/rpm-K.txt`](evidence/rpm-K.txt) |
| Replay of dom0's acceptance steps of `qubes-receive-updates` (regex, Qubes' `rpmcanon`, `rpmkeys -K`), in a container | 77 rejected before the key import, 77 accepted after it, 77 unsigned builds rejected | [`evidence/dom0-receive-replica.txt`](evidence/dom0-receive-replica.txt) |
| dnf with `gpgcheck=1` and `repo_gpgcheck=1` in a fresh Fedora 41 container | 77 packages offered; a modified `repomd.xml`, a wrong key and an unsigned package are each refused | [`evidence/dnf-repoquery-f41.txt`](evidence/dnf-repoquery-f41.txt) |
| Replay of the UpdateVM download (the real `qubes-download-dom0-updates.sh` 4.3.48, no network; `fakeroot` and `qrexec-client-vm` are labelled test doubles) | byte-identical files received; without the lab key it exits 1 and sends nothing | [`evidence/updatevm-replay-f44.txt`](evidence/updatevm-replay-f44.txt) |
| The dom0 scripts used come from the signed ISO packages; the HOWTO's key check | 6 of 6 files identical; OK for the lab key, MISMATCH for the R4.3 key and for a two-key file | [`evidence/dom0-scripts.txt`](evidence/dom0-scripts.txt) |

The first verification run had three defects in the check scripts, not in the repository; it is kept with its `NOTE.txt` in [`evidence/receipt.tar.xz`](evidence/receipt.tar.xz) (`receipt/check-run1/`), together with the smaller build logs. The three large rpmbuild logs stay on the build host: libvirt `891d17e401cf9bf7107e325ad7944033dd590337ff624b34747ee3be35171286`, xen `d90de6f75473877d27df7784f5cde52a4163973ee15589c88671de42587afcaa`, kernel `7ff2ea33ec5f6489a7eac726e8b0f6be372aa034ee67455d66bdbc22422a2a0b` (SHA-256). The 77 RPM hashes and the build IDs of the main binaries are in [`evidence/artifacts.txt`](evidence/artifacts.txt); no RPM is published here.

<!-- r43-updates:begin -->
## Updates r8 and r9: the lending packages

Updates r8 and r9 carry the lending patches. The R4.3 packaging lane built update r8. Update r9 adds core-admin `0003`; another lane built it on the second build host, because the first AMD build host had become unreachable. Their handoff sections are copied as written, with host aliases replaced: [update r8](evidence/r8/update-r8.md) and [update r9](evidence/r9/update-r9.md). [`r8-r9-SOURCES.txt`](evidence/r8-r9-SOURCES.txt) names the source and SHA-256 of every copied file.

| Update | Bundle | SHA-256 | Records here |
|---|---|---|---|
| r8 | `virtgpu-lab-inputs-r8-20261210T134002Z.tar` | `efcf2b0e9ca7146f650e9ab73bfa8c81b664f103d42a9c77702593dcc4b8f115` | none |
| r9 | `virtgpu-lab-inputs-r9-20261211T045639Z.tar` | `812c670d235cfbaa514f5146cf2dbc18bd4a49a2d0749fe33f14855f4b669a29` | [`RPM-GPG-KEY-virtgpu-lab`](evidence/r9/RPM-GPG-KEY-virtgpu-lab), [`RPM-GPG-KEY-virtgpu-lab.fingerprint`](evidence/r9/RPM-GPG-KEY-virtgpu-lab.fingerprint) |

What these records do not show: they come from the build host's containers and checks, as each section says. Whether the packages install and run on the bare-metal candidate is S01's evidence ([lend-qa](../../qa/lend-qa/README.md)). No RPM is published here.
<!-- r43-updates:end -->

## What this does not show

- No install in a live dom0, and no check of dom0's package versions. The stock comparison used the R4.3 repositories as read on 2026-12-09 at 05:22 UTC: current-testing for xen and kernel-latest, current for libvirt and qubes-core-dom0.
- No dependency solve of `--action=upgrade` against a real dom0 rpmdb, and no downgrade back to the stock packages.
- A newer stock build (for example xen 4.19.6-8 or kernel-latest 7.3.8) replaces a lab package at the next dom0 update.
- The R4.3.2 ISO has xen 4.19.5-2 and qubes-core-dom0 4.3.51, and `--disablerepo='*'` hides the Qubes repositories: update dom0 first with its normal repositories, including current-testing for xen 4.19.6-7.
- No independent review: the lane carries no patch and makes no security claim.

## Reproduce

On the build host, in the pkg lane directory `/srv/qubes-lab/runs/lending.QfgOPc8i/pkg` (its `builder/` is this directory's `builder/`, with qubes-builderv2 checked out at the pin below as `builder/qubes-builderv2`):

```sh
CPUS=6 builder/bin/run-chain.sh NAME qubes-vmm-xen qubes-linux-kernel qubes-core-libvirt qubes-core-admin
builder/bin/publish-repo.sh repo/dom0-fc41 rpms     # sign with the lab key, createrepo_c, sign repomd.xml
builder/bin/check-repo.sh                           # writes evidence/checks-summary.txt
```

[`builder/README.md`](builder/README.md), "Building patched packages", describes the same chain for patched trees with `DIST_TAG=virtgpulab1.fc41`.

## Source pins

| | |
|---|---|
| Tags and commits | the table above, read 2026-12-09; signatures checked as each `.qubesbuilder` requires (logs in the receipt) |
| qubes-builderv2 | `12fc331b832e7384ceeba902a2af6978464857cc` (2026-12-01), mounted read-only |
| Build root | Fedora 41 `fedora@sha256:893f7eef...`, the Qubes R4.3 dom0 release ([`builder/Containerfile`](builder/Containerfile)); image `localhost/lending-pkg-rpmbuild` (`1f8f6a26c8c4`) |
| R4.3.2 ISO | SHA-256 `13bc750b4635939acf68e37994c57e200e2a0035e6ad43fc917d239fdc726776`, good signature by the Qubes OS Release 4.3 Signing Key ([`evidence/iso-provenance.txt`](evidence/iso-provenance.txt)) |
