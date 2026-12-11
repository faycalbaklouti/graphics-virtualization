<!-- Published copy of the R4.3 packaging lane's r43-repo/HANDOFF.md section "Update r8" (sha256 68b82bdb822952159e99b3405403d2ba6ffcfaba239af1d11507f4f247db5920): copy as written; workstation paths replaced by `<workstation home>` (4); a host alias replaced by `<second build host>` (6); nothing else is changed. -->
## Update r8

**Result: PASS R43-UPDATE-R8.** The r8 bundle swaps round 2 of the frontend lifecycle fix for round 3, which its review accepted: two frontend patches and the units patch change. Everything else is update r7's. Publish run `inputs-r8-20261210T134002Z` built it at lane commit `d6d132d`, with no uncommitted changes.

- Bundle: `bundle/virtgpu-lab-inputs-r8-20261210T134002Z.tar`, 490,147,840 bytes, sha256 `efcf2b0e9ca7146f650e9ab73bfa8c81b664f103d42a9c77702593dcc4b8f115` (also in its `.tar.sha256`).
- 96 packages, as in update r7: 80 in `dom0-fc41`, 13 in `vm-fc44` and 1 in `lab-test` with the lab signature; 2 in `fedora-test-tools` with Fedora's own signatures.
- HOWTO-INSTALL.md is update r7's file, unchanged (sha256 `25e13bc6ed049fd9...`).
- Scope: every check ran in containers on the build host. Nothing was installed on a real Qubes system. The GPU tests were not run again: r6's stand, because the server, server-vhost, vm-memory and rutabaga_gfx series are byte-identical (`r43-userspace/evidence/update-r8/gpu-reuse-check.txt`).
- Dropped during the lane: the launch message also asked for the guest GPU-detection fix as Fedora 44 `qubes-core-agent` template packages in `vm-fc44`. Its review rejected it, and the orchestrator dropped the guest-side fix from r8 and from every later update. No package of it is in this bundle: its staged hard links were removed before publish, and neither the manifest nor the fixed inputs name a `qubes-core-agent` file (`evidence/update-r8/make-manifest-publish-r8.txt`). Its scripts and records are kept, unpublished, in `work/update-r8/dropped-guest-fix/` (`evidence/update-r8/move-dropped-guest-fix.txt`).

### Changed packages

| Packages | Update r7 (`9633c4bf...`) | r8 |
|---|---|---|
| `qubes-virtgpu-dom0`, `-debuginfo`, `-debugsource` | `0^20261210.1140-1.virtgpulab1.fc41` | `0^20261210.1319-1.virtgpulab1.fc41` |

- Every other package is update r7's: 91 of 91 lab packages equal r7's after the signature header, the 59 libvirt, libvirt-python and qubes-core-dom0 packages among them byte for byte (the final bundle's files), and the 2 test tools byte for byte (`evidence/update-r8/compare-r8.txt`).
- The userspace rebuild produced libvirt, libvirt-python and qubes-core-dom0 again at the same NEVRAs. They are left out, as in r6 and r7 (`evidence/update-r8/stage-userspace.txt`).

### Inputs

| Input | Source | Pin |
|---|---|---|
| frontend lifecycle fix, round 3 | <second build host> `lending-frontend-death/out-r3/` | its `SHA256SUMS` (sha256 `0f959ed4450e6739...`): 217 of 217 files verify on <second build host> and on the build host; copy `r43-userspace/inputs/frontend-death-r3/out/` |
| transport | `r43-userspace/inputs/transport-r8/` (`bin/pin-transport` from `inputs/r8-export/`) | update r7's 143 patches with round 2's frontend `0045` and `0046` replaced by round 3's `0002` and `0003`. `0044` is round 2's and round 3's `0001`, unchanged. Against `r7-export`, only those 2 patches' `SHA256SUMS` lines differ, and no round-2 patch that round 3 replaced is left |
| series heads | `r43-userspace/inputs/heads-r8/frontend` | frontend `13c1964c` on `af8aec17cc75`, tree `1cd3b5c9ba33`, the frontend lane's replay tree. Server `ef815f05` and rutabaga_gfx `68a14bf7` stay in `inputs/heads-r6/` |
| qubes round 8 units | `r43-userspace/inputs/qubes-round8/` | round 5 as exported, plus round 3's units patch (`ee2af96a...`), applied with `git apply --exclude='*__pycache__*'`. The patch has 0 binary hunks and no `__pycache__` path. Only the 4 files it touches (`.gitignore`, new; `qubes-virtgpu-launch`; `test_qubes_virtgpu_launch.py`; `xen-vhost-frontend@.service`) and the regenerated `SHA256SUMS` differ from round 5. The units tree without `SHA256SUMS` is the replay tree `a1de91ca53f3`. 0 `.pyc` |
| userspace | r43-userspace run `20261210T131953Z` on `inputs-r8.manifest` (sha256 `5165f7e5...`) | `r43-userspace/rpms/SHA256SUMS`; only `qubes-virtgpu-dom0` staged, in `final-inputs/userspace-r8-{rpms,debug,srpms}` |
| everything else | update r7's | `fixed-inputs.tsv` unchanged (sha256 `52d291b3...`): signed userspace, template Mesa, lab-test kernel; the manifest keeps the kernel and Xen round 3 inputs |

The publish manifest is `inputs-r8.manifest` (26 files). Against `inputs-r7.manifest`, only its 4 `qubes-virtgpu-dom0` lines differ (`evidence/update-r8/make-manifest-publish-r8.txt`).

Round 8 stays where the swr-default lane can read it, unchanged: `r43-userspace/inputs/qubes-round8/` on the build host, 21 files (`HANDOFF.md`, `art/`, `patches/`, `units/`), `units/SHA256SUMS` sha256 `a17806f5c9b4231831932939a8efa09d11794a3bb7e551d6fe3b02e0e2237d5a`, `patches/SHA256SUMS` sha256 `360cbb151474455567eb9994291efa21cedec408a920c0d89026d8f2fdd0f78a`, two core-admin patches (`0001`, `0002`).

### Checks

Evidence paths are relative to each lane directory. Every evidence file starts with its command line and ends with its exit status. A file named `*.attemptN.txt` is an earlier run of the same step, kept with its failure. As in r7, the post-publish steps other than `verify-bundle-packages` ran on the packed bundle while `./publish` still ran its own checks.

| Check | Result | Evidence |
|---|---|---|
| Step 1: copy of round 3 | 217 of 217 files verify against `SHA256SUMS` (sha256 `0f959ed4...`, compared in full) on <second build host> and on the build host; both ends of the copy exit 0 | r43-userspace `evidence/update-r8/copy-frontend-death-r3.txt` |
| Step 2: qubes round 8 | Only the 4 files the patch touches and `SHA256SUMS` differ from round 5. The patch has 0 binary files, 0 `GIT binary patch` hunks and 0 `__pycache__` paths; round 8 holds 0 `.pyc` files and 0 `__pycache__` directories. The launcher and the unit have the hashes in round 3's HANDOFF (`18bb5ca2...`, `bc1b6749...`), and the unit equals round 7's. Both mutant anchors occur once | r43-userspace `evidence/update-r8/stage-qubes.txt` |
| Step 2: export and head | 143 patches; each new one is byte-equal to its verified source; 4 `SHA256SUMS` lines differ from `r7-export` (round 2's `0045` and `0046` out, round 3's in), and none of round 2's replaced patches is left. The frontend head `13c1964c` has the replay tree `1cd3b5c9ba33`, on the base tree `063ccbd19c27` | `.../stage-export.txt`, `stage-heads.txt` |
| Step 3: pin | 143 patches pinned: server 51, server-vhost 10, frontend 46, vhost 24, rust-vmm-xen 8, vm-memory 3, rutabaga_gfx 1 | `.../pin-transport-r8.txt` |
| GPU tests: reuse | The `SHA256SUMS` lines of the server, server-vhost, vm-memory and rutabaga_gfx series are identical in `transport-r7` and `transport-r8` (65 lines), and both sets of files match them. The only new lines are the two frontend patches. r6's step 1 results stand. The first run exited 1 after all its comparisons passed: its last, informational `diff` ended the script under `pipefail` | `.../gpu-reuse-check.txt`, `gpu-reuse-check.attempt1.txt` |
| Step 4: manifest | `inputs-r8.manifest`: 321 files, sha256 `5165f7e5...`. Against r7's, only these differ: the 2 frontend patches, the 2 changed units (`qubes-virtgpu-launch`, `test_qubes_virtgpu_launch.py`), the new `units/.gitignore`, both `SHA256SUMS` files, the frontend lane's handoff, and the frontend's `#commit` and `#tree-head` lines | `.../make-manifest-r8.txt` |
| Step 5: userspace | Run `20261210T131953Z`: PASS, 94 of 94 checks, with the check names of run `20261210T085124Z`. The launcher of round 3 calls only what the integration test's Xen double already provides (`domain_getinfo`, `domain_destroy`, the `xs` read, write and permissions), so the double was not changed and the integration test was not run alone first | r43-userspace `evidence/20261210T131953Z/checks.txt` |
| Step 8: version | 3 of 3 `qubes-virtgpu-dom0` packages sort above update r7's (`rpmdev-vercmp` exit 11) | `evidence/update-r8/userspace-delta.txt` |
| Step 8: units and launcher | The RPM installs round 8's 7 unit files byte for byte and no other unit file. It installs round 3's launcher (`18bb5ca2...`), which update r7's package does not; `xen-vhost-frontend@.service` is the same file in both (`bc1b6749...`, unchanged since round 2) | same |
| Step 8: frontend binary | `xen-vhost-frontend` holds the one new log text that round 3 adds outside its tests, from patch 0045 (round 3's 0002, `guest.rs`): `Woke vCPU {} of domain {} again for the answer that it was sent`. Both its pieces, `Woke vCPU ` and ` again for the answer that it was sent`, are in the new binary and in neither of update r7's. Round 2's texts are in both. Round 3's other new release-code literal, `wake a vCPU` (`guest.rs` line 373), is in update r7's binary too, so it does not tell the two apart (a probe that expected otherwise, kept with its failure: `evidence/update-r8/frontend-texts-probe.txt`). Patch 0046 adds no log text outside tests; the next two rows cover it | same |
| Step 8: sources | In `qubes-virtgpu-dom0-debugsource`, the 6 frontend files equal the head `13c1964c` and differ from the base `af8aec17cc75`; the server's `renderer.rs` and rutabaga's `virgl_renderer.rs` equal r6 step 1's GPU-tested files. Against update r7's debugsource, exactly the 3 files that round 3 changes (`frontend.rs`, `guest.rs`, `main.rs`) differ, and the other 5 are equal. Build IDs: server `a1e0c5b6cc5e94d1d2b1b54c6007a2a2eb81e4bc`, frontend `19b5f559799eb76c034c1bd416f30a876646701a` | same |
| Step 8: no bytecode in the packages | 0 `.pyc` or `__pycache__` paths in the 3 RPMs and the source RPM, and 0 in the run's manifest. The control package `qubes-core-dom0` has 268 | same |
| Step 8: the launcher's import | The package requires `python3-xen`, and the bundle's `python3-xen-4.19.6-7.virtgpulab3` ships `xen/lowlevel/xs` | same |
| No replaced round-2 patch in the package | r8's source RPM (143 patches) holds round 3's three frontend patches by sha256 (`f8c10b13...`, `1bf80453...`, `2cae4f3f...`) and neither of the two round-2 patches they replaced (`f145b433...`, `654910b5...`). Control: update r7's source RPM holds 1 of round 3's 3 and both replaced round-2 patches, and fails | `evidence/update-r8/round2-absent.txt`, `round2-absent.control-r7.txt` |
| `./publish inputs-r8.manifest` | 15 of 15 PASS, with the check names of update r7's publish run; 64 `CHECK` lines, 0 `FAIL`. The run's fixed inputs have r7's sha256 (`52d291b3...`); lane scripts at `d6d132d`, 0 uncommitted changes | `evidence/inputs-r8-20261210T134002Z/checks-summary.txt`, `publish.log` |
| `rpm -K` | 94 of 94 lab packages (80 `dom0-fc41`, 13 `vm-fc44`, 1 `lab-test`) pass with only the lab key. 21 of 21 unsigned input copies and a stock package signed by another key are rejected. The 2 test tools pass with only Fedora 41's key, and the lab key rejects them | `.../rpm-K.txt`, `.../test-tools.txt` |
| Superseded content | 0 added marker lines in every source RPM (`qubes-virtgpu-dom0`: 143 patches), and none of the 25 source archives names a superseded mapping (the control archive has 48 such lines); the controls match | `.../superseded.txt` |
| dnf: installroot and initramfs | `dom0-installroot`: 11 of 11 steps PASS; `initramfs`: 2 of 2 | `.../dom0-installroot.txt`, `initramfs.txt` |
| Each package against its input | 94 of 94 bundle RPMs (80 `dom0-fc41`, 13 `vm-fc44`, 1 `lab-test`) equal their listed input after the signature header, and the 59 `dom0signed` inputs equal their bundle files byte for byte. `dom0-fc41` has no `kernel-latest-qubes-vm` | `evidence/update-r8/verify-bundle-packages.txt` |
| Against update r7's bundle | The same package names in all 4 repositories. The 3 `qubes-virtgpu-dom0` packages sort above r7's. 91 of 91 other lab packages equal r7's after the signature header: 77 in `dom0-fc41`, 13 in `vm-fc44`, 1 in `lab-test`. 59 of 59 libvirt-side packages equal the final bundle's files and r7's byte for byte. The 2 test tools are byte-identical. Control: with r7's own bundle as the new one, only `rebuilt-packages-sort-above-update-r7` fails (0 of 3) | `evidence/update-r8/compare-r8.txt`, `compare-r8.control-r7-as-new.txt` |
| dnf: upgrade from update r7's dom0 set | A Fedora 41 root gets update r7's 80 dom0 packages (80 of 80, dnf exit 0). The upgrade from the new repository exits 0 and changes exactly the 3 `qubes-virtgpu-dom0` packages, from `1140` to `1319`; 0 added, 0 removed | `evidence/update-r8/upgrade-check.txt` |
| Keys and repository files | The lab key, its fingerprint and the 4 repository files (`virtgpu-lab.repo`, `virtgpu-lab-vm.repo`, `fedora-test-tools.repo`, `virtgpu-lab-test.repo`) equal update r7's | `evidence/update-r8/keys-and-repo-files.txt` |
| lab-test, negative control | The untampered bundle passes `check/labtest.sh`; 4 tampered copies each fail exactly the named check | `evidence/update-r8/labtest-negative.txt` |
| Test tools: ISO dom0 set | 5 of 5 checks. On an rpm database of exactly the ISO's dom0 set, HOWTO step 10's install as a test transaction exits 0, and the control without a dependency fails. The 2 tools verify with only Fedora 41's key, and the lab key rejects them | `evidence/update-r8/tt-3-verify.txt` |
| Summary | 21 of 21 lines OK: 18 evidence files end with exit status 0 (and `RESULT PASS` where they have a result line), the copy record shows both ends of the copy exit 0 and 217 of 217 files verified on both hosts, and the 2 controls exit 1, as they must. The bundle's tar, recomputed, has the sha256 that `./publish` recorded | `evidence/update-r8/summary.txt` |

### Apply the update

dom0, on a dom0 that has update r7: this is the path the upgrade check ran. It follows HOWTO-INSTALL.md steps 1 to 3 and 6.3. Steps 4, 5, 8 and 10 stay done: the lab key, its fingerprint and the four repository files equal update r7's (`evidence/update-r8/keys-and-repo-files.txt`).

```sh dom0
UPDATEVM=$(qubes-prefs updatevm)
SRC=work
BUNDLE=virtgpu-lab-inputs-r8-20261210T134002Z.tar
```
In SRC, `sha256sum virtgpu-lab-inputs-r8-20261210T134002Z.tar` must print `efcf2b0e9ca7146f650e9ab73bfa8c81b664f103d42a9c77702593dcc4b8f115`.
```sh dom0
qvm-run --nogui --pass-io "$SRC" "cat /path/to/$BUNDLE" |
  qvm-run --nogui --pass-io "$UPDATEVM" 'rm -rf <workstation home>/virtgpu-lab && mkdir <workstation home>/virtgpu-lab && tar -C <workstation home>/virtgpu-lab --strip-components=1 -xf - && cd <workstation home>/virtgpu-lab && sha256sum -c --quiet SHA256SUMS && echo "bundle OK"'
sudo qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab --action=upgrade
rpm -q qubes-virtgpu-dom0
sha256sum /usr/libexec/qubes-virtgpu/qubes-virtgpu-launch /usr/lib/systemd/system/xen-vhost-frontend@.service
grep -c -a -F ' again for the answer that it was sent' /usr/bin/xen-vhost-frontend
```
- Continue only after `bundle OK`. From update r7, the upgrade replaces only the `qubes-virtgpu-dom0` packages (3 when all are installed, as in the upgrade check) and installs nothing new.
- `rpm -q` prints `qubes-virtgpu-dom0-0^20261210.1319-1.virtgpulab1.fc41.x86_64`.
- `sha256sum` prints `18bb5ca2b68d7b40e5375ce0c52c3825b39c976b0598de0fea1ac8a9e5572ce7` for the launcher and `bc1b67497975f9035c5ae408a8048a774b3fba13ed4f564bca7d0bb0160a3edd` for the unit: the frontend lane's round-3 hashes. Update r7's launcher gives `37c41dba...`.
- `grep -c` prints `1`; update r7's binary gives `0` (`evidence/update-r8/userspace-delta.txt`).
- The package's scriptlets restart nothing. Restart an opted-in qube to give it the new frontend and launcher.
- The optional lab-test kernel for S10 is installed as update r7's section says, unchanged.

### Next update: r9 (dom0 only: qubes-core-admin with one new patch)

r9 is r8 plus one dom0 change: qubes-core-admin rebuilt with one new core-admin patch. The swr-default lane delivers it as qubes round 9, which is round 8 plus that patch, in <second build host> `/srv/qubes-lab/runs/lending-swr-default/out/qubes-round9/` (absent at 13:43 UTC). The guest-side fix is dropped, so r9 has no template package and no `vm-fc44` change. r9 reuses r8's transport series and heads (frontend round 3), r6's GPU tests, the kernel, Xen round 3, Mesa `.amdvirtio2`, lab-test, the test tools, the final bundle's signed libvirt and libvirt-python, r8's qubes-virtgpu-dom0 package, and HOWTO-INSTALL.md. The upgrade from r8 then changes exactly one package, `qubes-core-dom0`. Paths: `U=/srv/qubes-lab/runs/lending.QfgOPc8i/r43-userspace`, `R=/srv/qubes-lab/runs/lending.QfgOPc8i/r43-repo`, scripts in `$R/bin/adhoc/update-r9/` copied from `update-r8/`.

1. Pin round 9. Stream it from <second build host>, as step 1 of r8 did (`update-r8/r8-copy-inputs.sh` runs on the workstation and writes the record): `r8-copy-inputs.sh /srv/qubes-lab/runs/lending-swr-default/out/qubes-round9 $U/inputs/qubes-round9 <sha256 of its SHA256SUMS from the launch message> <file count> $U/evidence/update-r9/copy-qubes-round9.txt`. The files land in `$U/inputs/qubes-round9/out/`. The script needs a top-level `SHA256SUMS`, and round 8 has none: it has `units/SHA256SUMS` and `patches/SHA256SUMS`. If round 9 has the same layout, stream it with the script's first command alone, run `sha256sum --strict -c SHA256SUMS` in `units/` and in `patches/` on both hosts, and pin both files' sha256.
2. Check that round 9 is round 8 plus one core-admin patch. `diff -rq $U/inputs/qubes-round8 $U/inputs/qubes-round9/out` may list only one `Only in .../patches/core-admin: 0003-*.patch`, `patches/SHA256SUMS`, and `HANDOFF.md` if the lane replaced it. `units/` must be identical, so `xen-vhost-frontend@.service` and the launcher stay round 3's. The lines of round 9's `patches/SHA256SUMS` other than the new patch's must equal round 8's.
3. Raise qubes-core-dom0's release, or r9 ships the old one. core-admin's spec has `Release: 1%{dist}`, and `$U/rebuild` line 84 builds libvirt and core-admin with one `DIST_TAG=virtgpulab1.fc41`. Unchanged, the patched package comes out as `qubes-core-dom0-4.3.53-1.virtgpulab1.fc41`, r8's NEVRA, and staging leaves it out like every rebuild with an unchanged NEVRA. Copy `rebuild` to `rebuild.r8` (r43-userspace is no git repository), then replace lines 84-85 with two chains in the same gate:
   ```sh
   gate libvirt-and-core-admin-rebuild-from-clean env LANE_DIR="$P" CPUS=6 bash -c \
     'DIST_TAG=virtgpulab1.fc41 "$0" "$1" qubes-core-libvirt && DIST_TAG=virtgpulab2.fc41 "$0" "$1-admin" qubes-core-admin' \
     "$R/pkg/builder/bin/run-chain.sh" "$run"
   ```
   `run-chain.sh` only calls `build-component.sh` per component, and the libvirt builds reach core-admin's build through the shared `$P/local-repo`. libvirt keeps its NEVRA and stays left out; qubes-core-dom0 becomes `4.3.53-1.virtgpulab2.fc41`. The gate's name, and so the 94 check names, stay the same. Nothing of this ran in this lane.
4. Manifest: copy `update-r8/make-manifest-r8.sh` to `make-manifest-r9.sh` and change `--qubes $L/inputs/qubes-round8 --qubes-round 8` to `--qubes $L/inputs/qubes-round9/out --qubes-round 9`, and the output to `inputs-r9.manifest`. Keep `transport-r8`, `heads-r8` and the frontend-death-r3 handoff. Against `inputs-r8.manifest`, only the new core-admin patch, `qubes/patches/SHA256SUMS`, the qubes `HANDOFF.md` if it changed, and the `#commit qubes/core-admin` line may differ.
5. `./rebuild inputs-r9.manifest` (`update-r8/run-rebuild-r8.sh` with r9 names): `PASS <run>`, with the 94 check names of run `20261210T085124Z`. In `evidence/<run>/checks.txt`, `core-admin-tests` must still pass: the new patch may not add a test failure that stock does not have. The run also builds a new qubes-virtgpu-dom0 with a new date version. r9 does not ship it: its inputs (transport series, units) are r8's, so r9 ships r8's package (step 7). The run's integration test covers the new qubes-core-dom0 together with a build of the same qubes-virtgpu-dom0 sources.
6. Signed copies without qubes-core-dom0. In `$R/bin/make-fixed-inputs.sh`, change the `dom0signed` and `dom0signedcontrol` lines to leave out the final bundle's qubes-core-dom0, and keep its 58 libvirt and libvirt-python files:
   ```sh
   add dom0signed $(ls "$L"/final-inputs/final-signed-userspace/*.rpm | grep -v '/qubes-core-dom0-[0-9]')
   add dom0signedcontrol $(ls "$L"/final-inputs/final-unsigned-userspace/*.rpm | grep -v '/qubes-core-dom0-[0-9]')
   ```
   Keep a copy of r8's `fixed-inputs.tsv`, rerun `bin/make-fixed-inputs.sh`, and diff: only the header line and the 2 qubes-core-dom0 lines may differ. Its sha256 is then no longer `52d291b3...`.
7. Stage: copy `update-r8/stage-r8-inputs.sh` to `stage-r9-inputs.sh`, keep only its `userspace` mode, and change `userspace-r8` to `userspace-r9`. In its loop, replace the three `qubes-virtgpu-dom0-*` cases with one that skips the run's build: `qubes-virtgpu-dom0-*) echo "not shipped, r8's ships: $n";;`. Before the `*.src.rpm)` case, add `qubes-core-dom0-*.src.rpm) ln "$U/$p" "$F/userspace-r9-srpms/";;`, and before the `*)` case, `qubes-core-dom0-4.3.53-1.virtgpulab2.fc41.noarch.rpm) ln "$U/$p" "$F/userspace-r9-rpms/";;`. After the loop, link r8's source RPM: `ln "$F"/userspace-r8-srpms/qubes-virtgpu-dom0-*.src.rpm "$F/userspace-r9-srpms/"`. Change its `want` lines to `left-out 58`, `signed-copies 58` and counts `1 0 4` (`userspace-r9-rpms`: qubes-core-dom0; `userspace-r9-debug` stays empty, as qubes-core-dom0 is noarch; `userspace-r9-srpms`: qubes-virtgpu-dom0 from r8, qubes-core-dom0 from the run, libvirt and libvirt-python from the final run). Then run `stage-r9-inputs.sh userspace RUN`.
8. Publish manifest and bundle: `F=final-inputs; ./make-manifest $F/kernel-rpms $F/kernel-srpm $F/xen-r3-rpms $F/xen-r3-srpm $F/userspace-r8-rpms $F/userspace-r8-debug $F/userspace-r9-rpms $F/userspace-r9-srpms > inputs-r9.manifest` (in `make-manifest-publish-r8.sh` with r9 names). Against `inputs-r8.manifest`, by file name and sha256, only the qubes-core-dom0 lines may differ: its `virtgpulab1` source RPM out, its `virtgpulab2` RPM and source RPM in. Commit, then `./publish inputs-r9.manifest`: 15 of 15 PASS. Publish signs r8's unsigned qubes-virtgpu-dom0 inputs again, so those 3 bundle files equal r8's after the signature header, not byte for byte.
9. After publish: copy `post-publish-r8.sh` and the scripts it calls, with `P` set to r8's bundle (`work/inputs-r8-20261210T134002Z/bundle/virtgpu-lab-inputs-r8-20261210T134002Z`). In `compare-r9-inside.sh`, set `RAISED='^qubes-core-dom0-'` and change the three expectations of its lines 43 to 45: 1 raised package, 93 others equal to r8's after the signature header (79 `dom0-fc41`, 13 `vm-fc44`, 1 `lab-test`), and 58 libvirt-side files byte for byte (the script counts a signed copy only for a bundle file that is not raised, so the old qubes-core-dom0 drops out by itself). Run the upgrade check from r8's dom0 set with `'^qubes-core-dom0-'` (an extended regex on the source RPM name): exactly 1 package changes, qubes-core-dom0. Add one check of the new qubes-core-dom0 against r8's: `rpm2cpio` both and `diff -r`; only the files the new patch touches, and their bytecode, may differ. `verify-bundle-packages.sh`, `keys-and-repo-files.sh`, `labtest-negative.sh` and `tt-3-verify` stay as they are; `verify-bundle-packages.sh` derives its counts from the inputs.
10. Install, dom0 only. Steps 1 to 3 of HOWTO-INSTALL.md unpack r9's bundle in the UpdateVM; the template and its repository stay as they are. Then:
    ```sh dom0
    sudo qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab --action=upgrade
    rpm -q qubes-core-dom0 qubes-virtgpu-dom0
    sudo systemctl restart qubesd
    systemctl is-active qubesd
    systemctl show -p ActiveEnterTimestamp qubesd
    qvm-ls --raw-list > /dev/null && echo "qubesd answers"
    ```
    - The upgrade replaces only `qubes-core-dom0`. `rpm -q` must print `qubes-core-dom0-4.3.53-1.virtgpulab2.fc41.noarch` and, unchanged from r8, `qubes-virtgpu-dom0-0^20261210.1319-1.virtgpulab1.fc41.x86_64`.
    - qubesd loads the new Python code only when it starts again. The old package's `%postun` (`%systemd_postun_with_restart qubesd.service`, line 207 of `rpm_spec/core-dom0.spec.in` at v4.3.53) should already mark qubesd for a restart at the end of the transaction. The explicit restart makes it certain. `systemctl is-active` must print `active`, and the timestamp must be later than the upgrade.
    - Restart an opted-in qube before testing the change in it.

### Commits on `lending` (not pushed)

| Commit | Subject |
|---|---|
| `d6d132d` | Add the r8 update manifest |
| the commit that adds this section | Record update r8 in HANDOFF.md |

### Not done, and open risks

- No live install: nothing ran in a real dom0, UpdateVM or template.
- The GPU tests were not repeated. r6's results stand because the four series they cover are byte-identical (`r43-userspace/evidence/update-r8/gpu-reuse-check.txt`).
- The integration test runs the launcher against test doubles of Xen. It shows that the packaged units start, stop and take the destroy path. It does not show the real hypercalls or the real XenStore.
- Round 3's evidence tier is the frontend lane's: unit tests, one-line mutants, and nested Xen runs on <second build host>. Its NF1 race is shown by a unit test only.
- Round 3's units patch adds `.gitignore` to the units directory. The package does not ship it (the spec takes 9 named files), but the userspace manifest lists it.
- The r9 steps above are a plan: none of them ran in this lane, and qubes round 9 did not exist yet. The two-chain gate of step 3 and the staging of step 7 are untested.
- This lane launched no review.
