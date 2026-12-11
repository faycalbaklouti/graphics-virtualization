# Qubes R4.3 guest packages: the guest kernel for dom0, Mesa for the template

**Outcome:** two signed lab repositories that carry the guest-side builds to a Qubes R4.3 machine. One is a dom0 package that installs the [guest kernel bundle](../guest-kernel/BUILD.md#a-rebuild-for-the-memory-lending-work) as an extra VM kernel. The other is a template repository with the 13 [rebuilt Mesa](../guest-mesa/README.md) RPMs. Both are signed with the [lab key](../r43-dom0-packages/README.md). Every check ran in containers on the build host. Nothing ran in a dom0, an UpdateVM or a Qubes VM, and the kernel was not booted.

## What is packaged

- [`spec/qubes-virtgpu-vm-kernel.spec`](spec/qubes-virtgpu-vm-kernel.spec) builds `qubes-virtgpu-vm-kernel-7.4.0~rc4^next20261127-1.virtgpulab1.fc41.x86_64`. It installs exactly the five verified bundle files into `/var/lib/qubes/vm-kernels/7.4.0-rc4-next-20261127-virtgpu-guest/`, with the stock VM kernel's modes. `%prep` and `%check` both check them against the guest manifest.
  - It does not provide `kernel-qubes-vm`, so dnf never counts it as the general VM kernel, and it has no `%post`: it never changes `default-kernel` or `/lib/modules`.
  - Its `%preun` keeps the stock removal guard: removal is refused while a qube uses the kernel or it is the default VM kernel. It only reads `qubes-prefs` and `qvm-ls`.
  - It requires `qubes-core-dom0`, which owns the parent directory, as the stock package does.
- The template repository `vm-fc44` holds the 13 Mesa RPMs `26.2.8-1.fc44.amdvirtio1`, signed. Signing changed only their signature headers.
- [`HOWTO-VM.md`](HOWTO-VM.md) has the exact commands: the dom0 install with `qubes-dom0-update`, the template's Mesa install with a version lock, and opting in one qube with `qvm-prefs <qube> kernel 7.4.0-rc4-next-20261127-virtgpu-guest`. The R4.3.2 ISO's `fedora-44-xfce` has six of the 13 Mesa packages, and the HOWTO replaces exactly those six.
- [`virtgpu-lab-vmkernel.repo`](virtgpu-lab-vmkernel.repo) (dom0) and [`virtgpu-lab-vm.repo`](virtgpu-lab-vm.repo) (template): `gpgcheck=1`, `repo_gpgcheck=1`, the lab key. [`repo.SHA256SUMS`](repo.SHA256SUMS) names every file of both repositories by SHA-256; no RPM is published here.

| Artifact | SHA-256 |
|---|---|
| VM-kernel RPM, unsigned | `8f45a38d19c53e02fc11782f957207af192d814b56978924c38cac68ced26bfd` |
| VM-kernel RPM, signed (key ID `e3caca4e34fcb02f`) | `b4ee649892dfc8e30b59f061b364f2c4b268cc21fdf9e4fecdfe51ab285aa740` |
| its five files | equal to the guest bundle's manifest: `vmlinuz` `29118d16...`, `initramfs` `3506c52e...`, `modules.img` `108e29af...`, `default-kernelopts-common.txt` `5762d3a0...`, `memory-hotplug-supported` `e3b0c442...` |

## Known problem: release 1 blocks its own upgrade while in use

Release 1's `%preun` skips the removal guard only when the same version is reinstalled. An upgrade runs the old package's `%preun` too, so while a qube uses this kernel, or it is the default VM kernel, a future upgrade fails, although the new package would keep every file. This comes from reading the scriptlet. It was not run, because no newer package exists.

- **Workaround** until a fixed package is installed: before an upgrade, opt the qube out with `qvm-prefs --default <qube> kernel`, upgrade, then select the kernel again.
- **Fix, not built and not tested:** [`0001-Let-an-upgrade-that-keeps-the-kernel-directory-pass-.patch`](0001-Let-an-upgrade-that-keeps-the-kernel-directory-pass-.patch) (commit `14768afb4f0e4b520d013302c399a2336f61ea32`, SHA-256 `c67726f65400a65ba0add51fcb7775e6b898f21232dd841ed6b5d22d4025c2e6`) skips the guard while another installed instance of the package owns the kernel directory. Removal, and an upgrade to a package without that directory, still meet the guard. It belongs in the next rebuild, together with an upgrade test. No package contains it.

<!-- lending-changes:begin -->
## Lending changes in these packages

Update r8 of the lab packages (bundle `virtgpu-lab-inputs-r8-20261210T134002Z.tar`, SHA-256 `efcf2b0e9ca7146f650e9ab73bfa8c81b664f103d42a9c77702593dcc4b8f115`) ships these guest-side packages. Their names and versions come from the bundle's package headers ([`evidence/lending-changes-r8.txt`](evidence/lending-changes-r8.txt)).

| Package NEVRA | What changed | Published patches (path) | Review record |
|---|---|---|---|
| `qubes-virtgpu-vm-kernel-0:7.4.0~rc4^next20261127-2.virtgpulab1.fc41.x86_64`, in the bundle's dom0 repository | the guest kernel bundle of the lending rebuild, as an extra VM kernel. Release 2 has release 1's payload and the r43-vm lane's `%preun` fix for the [known problem](#known-problem-release-1-blocks-its-own-upgrade-while-in-use); the R4.3 packaging lane built it and its upgrade tests passed (its handoff, quoted in the record) | [`guest-kernel/`](../guest-kernel/BUILD.md#a-rebuild-for-the-memory-lending-work), [`spec/`](spec/), [the `%preun` fix](0001-Let-an-upgrade-that-keeps-the-kernel-directory-pass-.patch) | [vk-nonce-present, Review](../../qa/vk-nonce-present/README.md#review): the guest rounds 1-3 |
| `mesa-dri-drivers-0:26.2.8-1.fc44.amdvirtio2.x86_64`, with the other Mesa packages of release `amdvirtio2`, in the template repository | Mesa built with `-Damdgpu-virtio=true` and the RADV patch of the Vulkan export fix | [`guest-mesa/recipe/`](../guest-mesa/recipe/) | [guest-mesa, the Vulkan export fix](../guest-mesa/README.md#the-vulkan-export-fix-release-amdvirtio2) and its reviews; [vk-nonce-present, Review](../../qa/vk-nonce-present/README.md#review): the guest rounds 1-3 |

The dom0 packages of update r8 are in [r43-dom0-packages](../r43-dom0-packages/README.md#lending-changes-in-these-packages). Each linked review table records the Gemini verdicts as written and Fable as incomplete: the Fable review of this subject was stopped by a provider safeguard; not relaunched, not reworded.
<!-- lending-changes:end -->

## Reviews

This table lists the reviews of the series in these packages, as the review ledger records them, and the review that rejected the guest GPU-detection fix, which is why that fix is not in them. Each linked section holds the full review history. The last row records a review that a provider safeguard stopped on this subject; it was not relaunched, so it is recorded as incomplete.

| Series | Reviewer | Verdict | Findings | Record |
|---|---|---|---|---|
| Guest series (the `vk-nonce-present` client, the Mesa spec and the guest kernel bundle), round 1, first attempt | Gemini, through a gateway | incomplete | none: the connection reset after 21 minutes, with no report. It was run again over the direct route. | [vk-nonce-present, Review](../../qa/vk-nonce-present/README.md#review) |
| Guest series, round 1 | Gemini | ACCEPT-WITH-FIXES | 6 (4 MAJOR, 2 MINOR); the record gives the outcome of each | [vk-nonce-present, Review](../../qa/vk-nonce-present/README.md#review) |
| Guest series, round 2 | Gemini | ACCEPT-WITH-FIXES | 3. 1 MAJOR: during capture, the client's Expose handling repainted the announced window with the magenta sentinel. 2 MINOR: the published Mesa SRPM still held round 1's spec, and `kernel-requirements.sh` did not require the guest's kernel options to equal the stock VM options plus `virtio_gpu.modeset=1`. Round 3 closed all 3. | [vk-nonce-present, Review](../../qa/vk-nonce-present/README.md#review); [round 3 record](../../qa/vk-nonce-present/evidence/review-series-guest-r3.md) |
| Guest series, round 3 | Gemini | ACCEPT | 2 MINOR, documented and open | [vk-nonce-present, Review](../../qa/vk-nonce-present/README.md#review) |
| Vulkan export fix (the RADV patch in Mesa `amdvirtio2`), rounds 1 and 2 | Gemini | ACCEPT-WITH-FIXES, ACCEPT-WITH-FIXES | round 1: 2 MAJOR and 2 MINOR, handled in round 2. Round 2: no BLOCKER; 1 MAJOR (the GPU tests, checkpoint 4's live run and `rpmbuild -ba` had not run) and 3 MINOR about the server and rutabaga_gfx. | [guest-mesa, the Vulkan export fix](../guest-mesa/README.md#the-vulkan-export-fix-release-amdvirtio2) |
| Guest GPU-detection fix, round 1 (not in these packages) | Gemini | REJECT | 9: 2 BLOCKER (a PCI display-class shortcut let 2D, emulated or driverless displays bypass the check; the default marker sat in group-writable `/run/qubes`), 5 MAJOR and 2 MINOR. The fix was dropped from update r8 and every later update. | [update r8](../r43-dom0-packages/evidence/r8/update-r8.md) |
| every series above | Fable | incomplete | none: a provider safeguard stopped the Fable review of this subject, and it was not relaunched | none |

## Results

Every evidence file carries its command line and exit status; [`evidence/checks-summary.txt`](evidence/checks-summary.txt) lists round 1's checks, all PASS.

| Check | Result | Evidence |
|---|---|---|
| Inputs copied by SHA-256 | 39 files equal their sources; bundle 5 of 5 and Mesa 13 of 13 match the guest manifests | [`evidence/inputs-copy.txt`](evidence/inputs-copy.txt) |
| `rpmbuild` (`%prep` and `%check` hash checks) | exit 0; 5 of 5 OK | [`evidence/rpmbuild.txt`](evidence/rpmbuild.txt) |
| Contents of the VM-kernel RPM against the stock VM kernel package | exactly the directory and 5 files, extracted hashes 5 of 5 OK, a one-byte change fails; modes and owners as stock; no `/boot` (the stock dom0 `kernel-latest` control has 5 such files); only `%preun`, which never writes `qubes-prefs` | [`evidence/vmkernel-rpm-content.txt`](evidence/vmkernel-rpm-content.txt) |
| `rpm -K` with the lab key, and without it | 1 of 1 (Fedora 41) and 13 of 13 (Fedora 44) `digests signatures OK`; 14 of 14 rejected with an empty rpmdb; 14 of 14 unsigned originals rejected | [`evidence/rpmK-dom0-f41.txt`](evidence/rpmK-dom0-f41.txt), [`evidence/rpmK-vm-f44.txt`](evidence/rpmK-vm-f44.txt) |
| `gpg --verify` of each signed `repomd.xml` | both good by the lab key; a one-byte change gives BADSIG | [`evidence/repomd-signatures.txt`](evidence/repomd-signatures.txt) |
| dnf in fresh containers with `gpgcheck=1` and `repo_gpgcheck=1` | Fedora 41: 1 package; Fedora 44: 13; modified metadata and a wrong key refused in both | [`evidence/dnf-repoquery-dom0-f41.txt`](evidence/dnf-repoquery-dom0-f41.txt), [`evidence/dnf-repoquery-vm-f44.txt`](evidence/dnf-repoquery-vm-f44.txt) |
| Install over Fedora's Mesa in fresh Fedora 44 | 13 stock packages replaced; `rpm -V` of all 13 empty; with the lock `distro-sync` changes nothing, without it it would replace them | [`evidence/install-mesa-f44.txt`](evidence/install-mesa-f44.txt) |
| Install of the VM-kernel RPM in fresh Fedora 41 | dnf needs `qubes-core-dom0`; a labelled TEST DOUBLE provided it. Then the 5 files are installed and only the kernel directory changed; `%preun` refused removal while in use and while default, and allowed a reinstall and a removal when only another kernel was in use | [`evidence/install-vmkernel-f41.txt`](evidence/install-vmkernel-f41.txt) |
| Replay of dom0's acceptance (`rpmcanon`, `rpmkeys -K`) | rejected before the key import, accepted after it; the unsigned build rejected | [`evidence/dom0-receive-replica.txt`](evidence/dom0-receive-replica.txt) |
| The HOWTO's template steps on a container made from the ISO's `fedora-44-xfce` root filesystem, no network | only the six Mesa packages and the lab key entry change; `rpm -V` clean; the lock holds against a TEST DOUBLE `mesa-dri-drivers-99.0`, with dnf5 and with libdnf5, and the control without the lock offers it | [`evidence/template-howto.txt`](evidence/template-howto.txt) |
| The tested command blocks equal the HOWTO | identical; a one-character change is detected | [`evidence/howto-blocks-match.txt`](evidence/howto-blocks-match.txt) |
| Signing changes only signatures | 14 of 14 RPMs: same header and payload digests | [`evidence/signing-preserves-content.txt`](evidence/signing-preserves-content.txt) |
| Round 2: both repositories still carry the guest lane's current outputs (nothing was rebuilt, because guest round 2 changed neither payload) | `RESULT PASS`, 11 PASS lines and 0 FAIL: `repo/` byte-identical to round 1; the signed RPM's files equal the current bundle; 13 of 13 Mesa RPMs equal the guest originals after removing the signature; one-byte changes caught | [`evidence/r2/payload-equality.txt`](evidence/r2/payload-equality.txt), [`evidence/r2/inputs-copy.txt`](evidence/r2/inputs-copy.txt), [`evidence/r2/inputs-diff-round1.txt`](evidence/r2/inputs-diff-round1.txt) |

The first run of the checks had harness defects: `diff` and `cmp` are missing from fresh Fedora images, which made one predicate vacuous, and two template predicates were wrong. That run is kept unedited, with its reasons, in [`evidence/receipt.tar.xz`](evidence/receipt.tar.xz) (`receipt/run1-superseded/`), next to the lane's handoff.

<!-- r43-updates:begin -->
## Updates r8 and r9: the lending packages

Updates r8 and r9 carry the lending patches (see [r43-dom0-packages](../r43-dom0-packages/README.md#updates-r8-and-r9-the-lending-packages) for the dom0 side). The R4.3 packaging lane built update r8. Update r9 adds core-admin `0003`; another lane built it on the second build host, because the first AMD build host had become unreachable. Their handoff sections are copied as written, with host aliases replaced: [update r8](../r43-dom0-packages/evidence/r8/update-r8.md) and [update r9](../r43-dom0-packages/evidence/r9/update-r9.md). [`r8-r9-SOURCES.txt`](../r43-dom0-packages/evidence/r8-r9-SOURCES.txt) names the source and SHA-256 of every copied file.

| Update | Bundle | SHA-256 | Records here |
|---|---|---|---|
| r8 | `virtgpu-lab-inputs-r8-20261210T134002Z.tar` | `efcf2b0e9ca7146f650e9ab73bfa8c81b664f103d42a9c77702593dcc4b8f115` | none |
| r9 | `virtgpu-lab-inputs-r9-20261211T045639Z.tar` | `812c670d235cfbaa514f5146cf2dbc18bd4a49a2d0749fe33f14855f4b669a29` | none |

What these records do not show: they come from the build host's containers and checks, as each section says. Whether the packages install and run on the bare-metal candidate is S01's evidence ([lend-qa](../../qa/lend-qa/README.md)). No RPM is published here.
<!-- r43-updates:end -->

## What this does not show

- No dom0, UpdateVM or template run, and no boot of the kernel; RADV over virtio did not run.
- The UpdateVM download step was not replayed for these repositories; the [dom0 rebuild repository](../r43-dom0-packages/README.md), which uses the same pattern, was.
- Dependency solving against a real dom0 rpmdb: `qubes-core-dom0` was a test double.
- No source RPM (`rpmbuild -bb` only) and no independent review.
- The version lock holds for dnf5 and libdnf5; the Qubes updater uses libdnf5 when `python3-libdnf5` is installed, as in the default template. While it holds, a later Fedora package that needs a newer Mesa fails to resolve; the HOWTO says how to remove the lock.
- The six package names fit the ISO's `fedora-44-xfce`; another template needs `rpm -qa 'mesa-*'` first. The VM-kernel RPM is 147 MB and installs 717 MB.
- The packaged kernel options keep Qubes' `xen_privcmd.unrestricted`, as decided in [guest-kernel](../guest-kernel/BUILD.md#kernel-options).

## Reproduce

On the build host, in the r43-vm lane directory `/srv/qubes-lab/runs/lending.QfgOPc8i/r43-vm`, whose git branch `lending` holds `bin/`, `spec/`, `work/` and `HOWTO-VM.md` as published here ([`lane-files.SHA256SUMS`](lane-files.SHA256SUMS) is round 1's record of them): `bin/copy-inputs.sh` copies the guest outputs, `bin/build-rpm.sh` builds the RPM in the [dom0 rebuild](../r43-dom0-packages/README.md)'s Fedora 41 builder (`--network=none`, 6 CPUs, 12 GB), `bin/publish.sh` signs both repositories with that lane's unchanged `publish-repo.sh`, and `bin/run-checks.sh` and `bin/verify-payload-equality.sh` run the checks above.
