# lend-qa: the acceptance harness for memory lending (S01-S12)

`lend-qa` judges the twelve acceptance cases of memory lending, S01 to S12, from raw observations. This directory updates the published `ff1dd577d5a8` harness to accepted Round 10c (`e9e5f3985bdb98255eefbe3770a4afe1212d6eaf`, tree `f2c965abbb4dfc08af04c70c1bb7da3738adb2a8`). Round 10c adds NVIDIA `nouveau` support on top of Round 10b (`e62405dfa4cf`) and passed its second independent review with no findings; see [`evidence/reviews-r10/`](../../evidence/reviews-r10/README.md). A PASS of its own checks (`./check`) shows only that each verifier accepts its positive fixtures and rejects each negative one: it is never evidence about Xen, Qubes or a GPU. Acceptance evidence is a run of `./lend-qa <CASE> collect` and `verify` on the target, published under `evidence/<RUN_ID>/` when it exists.

## What it checks

Each case is one command with the acceptance plan's exact flags (`./lend-qa --help` lists them). [`RAW-FORMAT.md`](RAW-FORMAT.md), section 4, names every check of every case.

| Case | Runs on | A PASS requires |
|---|---|---|
| S01 | Qubes | The stock packages refuse the lending interface and the candidate packages accept it on a restricted descriptor. The physical machine runs the candidate Xen, kernel and privcmd, identified by build ID, with the GPU bound to dom0's amdgpu. The machine boots Debian for recovery and comes back. |
| S02 | Qubes | A qube that opts in gets exactly one virtio GPU with its memory window, both XenBus ends connected and its services started. A qube without the opt-in, copied values (disposable, clone), a wrong UUID and a revoked opt-in get none. |
| S03 | Qubes | In the opted-in qube, radeonsi draws the test image through the virtio GPU with 0 of 32768 pixels wrong and at least 2 accepted amdgpu submissions. The no-window and software-Mesa controls fail as they must. |
| S04 | Qubes | Two labelled windows of a Vulkan client, captured from dom0's screen, match independently computed images pixel for pixel, each frame with new amdgpu submissions of that qube. The wrong-nonce and software runs fail. |
| S05 | Qubes | Memory lent from a memfd moves and is paged out while lent: the backing frame changes and is faulted in again, the bytes round-trip intact, and no stale writable translation survives. |
| S06 | Qubes | A live amdgpu buffer object moves between VRAM and GTT while lent: revoke, refault, new placement and correct data, with no pin and no driver page reference on the lending path. |
| S07 | Qubes; also the nested Intel lab | Every revoke keeps the XSA-535 order, and 1000 of 1000 callbacks finish within the 250 ms bound. |
| S08 | Qubes; also the nested Intel lab | Lent pages are absent to the borrower's hypercalls and grants and to peer and dom0 foreign maps, while ordinary RAM works on the same paths; no IOMMU entry maps them. |
| S09 | Qubes | The restricted interface refuses a wrong target, a wrong mm, overlaps and misalignment; a guest write to a read-only mapping faults with the bytes intact; failure injection behaves as specified. |
| S10 | Qubes; also the nested Intel lab | Races of delete, unmap, exec, close, borrower death and lender death leave no mapping, reference, worker or paused vCPU, and a stale handle cannot touch a later domain. |
| S11 | Qubes | Killing one opted-in qube's GPU pipeline leaves the other one drawing, no stale socket can be adopted, and each service runs with a dynamic user, no capabilities, no network and one render node; the renderer has no privcmd, event channel or XenStore access. |
| S12 | build host | Every check that was green before the lending work stays green, and historical failures are reported as they were. |

"Qubes" is the AMD build host booted into the candidate Qubes R4.3.2; the nested Intel lab is a private Xen lab inside KVM; the build host is a Linux machine without Xen.

## How a case is collected and verified

- `./lend-qa <CASE> collect [flags]` runs the probes and host tools and writes raw observations only, under `evidence/<RUN_ID>/<CASE>/private/` (mode 0700). It reads the host's names and expected values from the JSON file named by `LEND_QA_CONTEXT` (keys: [`docs/context.example.json`](docs/context.example.json)). Each command is recorded with its argv, exit status, times and exact output.
- `./lend-qa <CASE> verify evidence/<RUN_ID>/<CASE>` is a pure function of that directory. It prints one line per check and a `VERDICT <CASE> PASS` or `FAIL` line, writes `<CASE>.json` and the case's published files, and exits non-zero if any check fails or any observation is missing. Frame numbers, PFNs, GPAs and GFNs appear in published files only as salted IDs.
- `private/` holds the raw, unredacted observations and is never published.

## Collector freeze

A case's collector does not change after its freezing commit; later commits may only tighten its verifier. The table is the final freeze list, which the freeze check below confirms. The lane's handoff in `receipt.tar.xz: lend-qa-HANDOFF.md` carries the same table; its first line says how that copy differs from the lane's own file:

| Case | Freezing commit | State |
|---|---|---|
| S01 | `64ec83c1ac2fe233a6667955f9ec5701960b8501` | frozen |
| S02 | `85f525ca794666ac204dc1fef3bbc17e4f57dd37` | frozen |
| S03 | `85f525ca794666ac204dc1fef3bbc17e4f57dd37` | frozen |
| S04 | `590d1473a05bbbdd2a0fe80fc9d936ffff38dd69` | frozen |
| S05 | `ed5ddd7d2a4b2c5c7d7b3bfeb5f711c02ef86996` | frozen |
| S06 | `ed5ddd7d2a4b2c5c7d7b3bfeb5f711c02ef86996` | frozen |
| S07 | `ed5ddd7d2a4b2c5c7d7b3bfeb5f711c02ef86996` | frozen |
| S08 | `ed5ddd7d2a4b2c5c7d7b3bfeb5f711c02ef86996` | frozen |
| S09 | `ed5ddd7d2a4b2c5c7d7b3bfeb5f711c02ef86996` | frozen |
| S10 | `ed5ddd7d2a4b2c5c7d7b3bfeb5f711c02ef86996` | frozen |
| S11 | `7e702d6d8c3179412b90513ebfc6c9279ca71a74` | frozen |
| S12 | `19b0a7e0e8bb1bf87764e1372247bc7e6939bed1` | frozen |

The lane's `freeze-check.py` (`receipt.tar.xz: freeze-check.py`) compares, by syntax tree, every definition that a case's collector can reach between its freezing commit and a head. Run again for this publication on a bare clone of the lane's repository, with head `ff1dd577d5a8`, it printed FROZEN for 12 of 12 cases and exited 0 (`receipt.tar.xz: freeze-check.out`).

## What a PASS does not show

- A PASS of `./check` proves the oracles, not the feature. The fixtures are synthetic case directories, never hardware or hypervisor evidence; [`fixtures/gen/PROVENANCE.md`](fixtures/gen/PROVENANCE.md) names the few real records among their inputs.
- A case's PASS on the target shows what that case's checks read, on that machine, at that harness commit, and nothing more. Timing bounds such as S07's hold for that run's hardware and load.
- Fixture checks cannot show that a collector observes the right object on a real host: the collector freeze and the live run's records carry that.
- The harness is tested on a Qubes R4.3 dom0 (Fedora 41) and on Debian 13, with Python's standard library only; other systems are not tested.
- `trace-covers-operation` cannot tell when two phases of the same chain swap their trace halves (S05, S06), when a copy of S10's reuse or old snapshot is not byte-identical, or when S08's continued phases or S10's reuse halves are swapped with each other. In each of these cases the case still fails by name, through its own ordering and binding checks, so no verdict can be wrong; only that one check's attribution is weaker. Binding each phase inside a chain is a follow-up.

## What is published here

| Part | Where | Files |
|---|---|---|
| Code, docs, case files, and the fixture generator `fixtures/gen/` | this directory, at the lane's paths | 148 |
| Generator inputs that are text of at most 20 KB (`fixtures/gen/d_data/`, `fixtures/gen/m_data/`) | this directory | 206 |
| Generator inputs that are binary or over 20 KB | [`receipt.tar.xz`](receipt.tar.xz), at the same paths | 28 |
| Generated fixture sets `fixtures/positive/` and `fixtures/negative/` | left out: regenerate them and compare with the hash below | 216695 (368509496 bytes) |
| The lane's handoff, its freeze check and the regeneration record | `receipt.tar.xz: lend-qa-HANDOFF.md` (a marked copy), `freeze-check.py`, `freeze-check.out`, `fixtures-regen.txt` | 4 |

Apart from those, this directory equals the lane's tree at `ff1dd577d5a8`, except that `fixtures/gen/gzipped.py` has the second build host's alias replaced by `<second build host>`. This README.md replaces the lane's own, which follows below as written; `SHA256SUMS`, `receipt.tar.xz` and `receipt.SHA256SUMS` are added. The identifier scan covered every file of the lane's tree, the generated sets included (`receipt.tar.xz: NOT-IN-RECEIPT.txt`, which also lists the lane's and the published SHA-256 of each changed file).

## Generated fixtures

The two generated sets have this hash, the SHA-256 of their `sha256sum` listing in byte order of the paths:

```
7c1e5a3818763fdb8b54537a98a3445c35ab5509342871bb258f99017c1ac541
```

At `ff1dd577d5a8` they are the git trees `3e47686216c72d98c2ebd16c3ed1fca4915a74ae` (`fixtures/positive`) and `52abc1d70a74da3790f17d1dc105c128223b0c46` (`fixtures/negative`) of the lane's repository. Regenerated into a clean directory from this directory's files and the receipt's fixture inputs, in the harness's Debian 13 test image (Python 3.13.5, zlib 1.3.1), `fixtures/gen/generate` made all 216695 files again with the published hash; with one generated file changed by one byte, the hash differs (`receipt.tar.xz: fixtures-regen.txt`).

The bytes depend on the gzip implementation: regenerate in the harness's Debian 13 test image (`tests/Containerfile.debian13`), as [`fixtures/gen/PROVENANCE.md`](fixtures/gen/PROVENANCE.md) ("Byte reproducibility") says. Another Python or zlib can write other gzip header or deflate bytes, and the hash then differs although the content is the same.

## Reproduce

```sh
cd qa/lend-qa
sha256sum -c SHA256SUMS
tar -xJf receipt.tar.xz && sha256sum -c receipt.SHA256SUMS   # restores the generator's larger inputs at their paths
podman build -t lend-qa-test:deb13 -f tests/Containerfile.debian13 tests
podman run --rm --network=none -v "$PWD:/w:Z" -w /w lend-qa-test:deb13 python3 fixtures/gen/generate
(cd fixtures && find positive negative -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum) | sha256sum   # must print the hash above
./check verifier --all-cases --negative-fixtures
```

## Reviews, rounds 5 and 6

Every change of rounds 5 and 6 was reviewed in the reviews below. Each finding got a ruling: fix it, or a counter-ruling with its reason. The rulings asked for each fix to come with a negative fixture that reproduces the review's bad record and fails exactly its named check (a failing unit test for a collector), a one-site mutant that a named check or test catches, and a green `./check verifier`. A collector fix moves its case's freeze to the fix's commit.

Fable: incomplete (not launched; stopped by a provider safeguard on this subject).

### Verdicts

| Review | Scope | Reviewer | Verdict | Findings |
|---|---|---|---|---|
| Round 5, stage 1 | S01 at `30a2249` | Gemini | REJECT | 2 BLOCKER, 5 MAJOR, 2 MINOR. One BLOCKER was mostly invalid: it followed a wrong run order in the review's brief. |
| Round 5, stage 1 revision | S01 at `ee19d00` | Gemini | ACCEPT-WITH-FIXES | 2 MAJOR, 3 MINOR |
| Round 5, stage 2, slice A | `ee19d00..c79183a`: S01, S02, S03, S04, S12 | Gemini | REJECT | 7: 1 BLOCKER, 3 MAJOR, 3 MINOR |
| Round 5, stage 2, slice B | the same range: S05, S06, S07, S09, S11 | Gemini | REJECT | 11: 7 BLOCKER, 4 MAJOR |
| Round 5, stage 2, slice C | the same range: S08 with its peer round, S10 | Gemini | REJECT | 8: 3 BLOCKER, 3 MAJOR, 2 MINOR |
| Round 6, batch 1 | `c6e23c1..fb5b6f6`: the S01 and S08 fixes | Gemini | ACCEPT | 3 MINOR |
| Round 6, batch 2 | `64dca91..7c9ad18`: the S03, S04 and S11 fixes | Gemini | REJECT | 5: 2 BLOCKER, 3 MINOR |
| Round 6, batch 3 | `7c9ad18..2150371`: the S05 to S10 fixes | Gemini | REJECT | 8: 5 BLOCKER, 3 MINOR |
| Round 6, batch 4a | `2150371..544ee6b`: the S02, S03, S10, S11 and S12 fixes | Gemini | ACCEPT-WITH-FIXES | 3: 1 MAJOR, 2 MINOR |
| Round 6, batch 4b | `544ee6b..a7007b46`: the S02 and S08 collectors; the S05, S07, S08 and S10 verifiers | Gemini | REJECT | 5: 2 BLOCKER, 3 MINOR |
| Round 6, batch 4c | `85f525c..8ee6ca65`: the S02, S03, S08 and S10 collectors | Gemini | REJECT | 4, all in S10: 1 BLOCKER, 1 MAJOR, 2 MINOR. It confirmed the S02, S03 and S08 changes. |
| Round 6, batch 5 | `8ee6ca65..89064579`: verifiers | Gemini | REJECT | 4: 2 BLOCKER, 2 MINOR. The verifier chain is rebuilt on the next S10 collector head, with fresh fixtures. |
| Round 6, batch 4d | `8ee6ca65..9e131a4a`: the S10 collector | Gemini | REJECT | 6, all in the S10 collector: 1 BLOCKER, 1 MAJOR, 4 MINOR |
| Round 6, batch 4e | `9e131a4a..80f7bec8`: the S03 software control | Gemini | ACCEPT | 2 MINOR |
| Round 6, batch 4f | `80f7bec8..0a7bd33d`: the S10 collector | Gemini | REJECT | 3: 1 BLOCKER, 2 MINOR |
| Round 6, batch 4g | `80f7bec8..e8fda086`: harness head A (the S10 round and the Xen trace start-up) | Gemini | REJECT | 3: 1 BLOCKER, 1 MAJOR, 1 MINOR |
| Round 6, batch 4h | `ecacdc3c..13baa2eb`: harness head B (R6-R55, R6-R58 to R6-R61, R6-R62 revised, R6-R63 to R6-R65) | Gemini | REJECT | 4: 3 BLOCKER, 1 MINOR. Fixed by R6-R70 to R6-R73 at head C. |
| Round 6, batch 4i | head C's parts on head B `13baa2eb` (R6-R66 and R6-R68 to R6-R74), and head B's range | Gemini | ACCEPT | 4 MINOR. Follow-ups R6-R75 to R6-R78. |
| Verifier chain, review 5b | `ed5ddd7d..f8c510e5`: 33 verifier-only commits on head C, the verify rules R6-R9 to R6-R79 | Gemini | REJECT | 7: 2 BLOCKER, 3 MAJOR, 2 MINOR. Rulings R6-R80 to R6-R86. |
| Verifier chain, review 5c | the fixes for review 5b's findings, rulings R6-R80 to R6-R85 (R6-R86 was not done yet), on `f8c510e5` | Gemini | REJECT | 3: 1 MAJOR, 2 MINOR. Rulings R6-R87 to R6-R89. |
| Verifier chain, review 5d | the fixes for review 5c, rulings R6-R87 to R6-R89, and follow-ups to R6-R81 and R6-R85 | Gemini | ACCEPT-WITH-FIXES | 2 MINOR. Rulings R6-R90 and R6-R91. |
| Verifier chain, review 5e | the fixes for review 5d, rulings R6-R90 and R6-R91 | Gemini | ACCEPT | none |
| Verifier chain, review 5f | ruling R6-R92 (`c2bb071a`): S07's part traces ordered per CPU | Gemini | ACCEPT | none |
| Verifier chain, review 5g | `1a8549d9`, the mutant runner's ablation catcher, and `7d68f0a4` | Gemini | ACCEPT | 5 MINOR. Ruling R6-R94. |
| Verifier chain, review 5h | the fixes for review 5g (ruling R6-R94) | Gemini | ACCEPT | 2 MINOR. Ruling R6-R95. |
| Verifier chain, review 5i | ruling R6-R93 (`trace-covers-operation` must fail when a phase's Xen trace or Linux snapshot is missing or swapped) and ruling R6-R95 (test-only) | Gemini | REJECT | 5: 3 BLOCKER, 2 MINOR. Ruling R6-R96. |
| Verifier chain, review 5j, part a | `0b6349d2`, and ruling R6-R97: each swap negative runs the verifier on its own case | Gemini | ACCEPT-WITH-FIXES | 3 MINOR. Ruling R6-R98. |
| Verifier chain, review 5j, part b | rulings R6-R96a to R6-R96c and their key tests | Gemini | ACCEPT-WITH-FIXES | 2 MINOR. Ruling R6-R99, and one limit, listed under "What a PASS does not show". |
| Verifier chain, review 5k | the test-only tail before the final proof: `abcba527`, `bda7f09d` (ruling R6-R99), `4f0f85b6`, `831be6c4`, `1312d833`, `b09bfc1c`, `367c337b` and `37ab3b2a` | Gemini | ACCEPT | none |
| Verifier chain, review 5l | the fixes for the mutants that survived on `9b9b87e1`: re-pointed catchers, new negatives, two more equivalent-mutant retirements, the unit-result parser fix and two new S10 rules | Gemini | ACCEPT-WITH-FIXES | 3: 1 MAJOR, 2 MINOR, each fixed before the candidate. Ruling R6-R100. |
| Verifier chain, review 5m | ruling R6-R100's first item: S10 matches each fault to its own completion in trace time (`eaee3718`) | Gemini | ACCEPT-WITH-FIXES | 3: 2 MAJOR, 1 MINOR. Ruling R6-R101. |
| Verifier chain, review 5n | ruling R6-R101: S10 pairs a fault with its completion only in a trace that pairs uniquely (`19406fb2`) | Gemini | ACCEPT-WITH-FIXES | 3: 2 MAJOR, 1 MINOR. Ruling R6-R102. |
| Verifier chain, review 5o | ruling R6-R102: the same pairing rule at every site that pairs a fault with its completion (`1a641fef`) | Gemini | ACCEPT-WITH-FIXES | 2 MINOR; the list of pairing sites is complete. Ruling R6-R103. |
| Verifier chain, review 5p | S10's gate pinning, and its crash gate taking Xen's lending crash line in every form Xen prints (`7b723fbd`) | Gemini | ACCEPT-WITH-FIXES | 4: 1 MAJOR, 3 MINOR, all fixed in `d260af53`. |
| Verifier chain, review 5q | the crash gate taking every crash record Xen prints for the borrower, with the sweep's negatives and positive (`7b723fbd..d260af53`) | Gemini | ACCEPT-WITH-FIXES | 2: 1 MAJOR (the listed branch accepted a borrower-teardown close), 1 MINOR (fixture realism), fixed in `fc140420` and `a0e226eb`. |
| Verifier chain, review 5r | S10's listed-borrower xl dmesg bound to its race's window (`37fb0e87`) | Gemini | ACCEPT-WITH-FIXES | 3: 1 MAJOR (the window helper read a fixed race list instead of the run's), 2 MINOR, fixed in `a6f2d904` and `7373dfeb`. |
| Verifier chain, review 5s | the fixes for reviews 5q and 5r, and the not-released leaf check (`37fb0e87..a6f2d904`) | Gemini | ACCEPT | none |
| Verifier chain, review 5t | the console-ring note on one more S10 row of `RAW-FORMAT.md` (`7373dfeb`), and review 5r's two mutants run through their unit tests (`13595e68`) | Gemini | ACCEPT | none |
| Verifier chain, review 5u | the 8 commits that no earlier review read, at `ff1dd577`: three notes on S10's gone branch and the Xen console ring (`2299116d`, `e938074b`, `f23c8a95`), a bound on the two R6-R63 phase tests (`75d3e0f0`), round 5's replay on its own tree (`4f46db54`), the unit catchers' failure parsing with its test (`e6d74cd6`, `172e6af0`), and two S02 negatives for R6-R100 (`36139922`) | Gemini | ACCEPT | 2 MINOR follow-ups; neither changes this head: `check`'s unit-result parsing should match the full test id, and the archived-rounds guard in `tests/run-evidence.sh` should also notice edits to existing round files. |

R6-R98 and R6-R99 were not reviewed separately, because each stayed within its listed items. One-site mutants written by the checker were caught by name instead: at `5cc2732f`, 3 of 3 mutants of R6-R97 and R6-R98; at `bda7f09d`, 1 of 1 mutant of R6-R99.

The rows for reviews 5k to 5u name the commits each review read. At `ff1dd577`, most of them are rebased onto `9b9b87e1` and have new commit IDs. Each copy is the same change apart from context lines, with two exceptions: in one copy, a different existing line of `tests/mutants.json` gets the comma before the new entries; and `ff1dd577` does not remove the `r6-r47-gone` entry, as its reviewed version `13595e68` did, because an earlier commit here already removed it.

### Round 5, stage 1 (S01)

| Review | What the review found | Outcome |
|---|---|---|
| stage 1 | BLOCKER: the stage order. Invalid, because the review followed a wrong order in its brief; S01 runs stock, then candidate, then the boot-next round trip. The valid part: check that BootOrder is unchanged and that no BootNext is left in recovery. | ruled before revision S01b; the valid part fixed in it |
| stage 1 | BLOCKER: the recovery stage lacked its hypervisor, disk-backing and target-state records | fixed in revision S01b |
| stage 1 | MAJOR: the stock stage was not bound to the stock kernel; the package table dropped duplicate instances; the ablation exempted clock checks; the probe qube and its session were not bound | fixed in revision S01b |
| stage 1 | MAJOR: the 60 s clock-offset rule | accepted, with its reasoning documented |
| stage 1 | MINOR: `expect.json` could be overwritten; parse errors crashed | fixed in revision S01b |
| revision S01b | MAJOR: the lane's S01 mutation suite left 5 of 52 mutants uncaught or anchored wrongly | fixed in round 5, stage 2 |
| revision S01b | MAJOR: `recovery_disks` did not require the target's partitions to be distinct, and did not check target partitions the context does not list | fixed in round 5, stage 2; the `lsblk` record holds what it needs |
| revision S01b | MINOR: `merged()` is not recursive; `uname -r` is not tied to the package version, and stock and candidate are not required to differ; the handoff omitted the probe qube's opt-in and fresh start | the first avoided in the live run by identical contexts; the rest in round 5, stage 2 |

### Round 5, stage 2, and round 6: each finding

| Finding | Case | Severity | What the review found | Outcome |
|---|---|---|---|---|
| R6-A1 | S01 | BLOCKER | The candidate and return stages started the probe qube with its window lender active, so the probe's OPEN met the frontend's lend session and recorded an error. | Fixed in the collector: those probe steps run in probe-only mode, as in S05 to S10, and the verifier requires their records. Batch 1: ACCEPT. |
| R6-A2 | S01 | MINOR | Mounts and swaps were checked only on device-mapper children of the target disk. | Fixed: every child, plain partitions included. |
| R6-A3 | S01 | MINOR | The signed-package checks read only the candidate stage. | Fixed: the return stage gets the same checks. |
| R6-A4 | S02 | MAJOR | Records were not bound to the commands collect runs; no post-start timestamps; the unsupported role's HVM domain was not required to start in this run. | Fixed in the verifier and the collector. |
| R6-A5 | S03 | MAJOR | The server log had no timestamps and no bound to this run; console output was not bound to the run. | Fixed: a timestamped log from a recorded start, only submissions after it count, the console is bound by its nonce, and the context's commands are constrained. |
| R6-A6 | S04 | MINOR | WM_CLASS was not checked on the cropped window; one bordered side sufficed; nonce repeats were checked only between consecutive frames. | Fixed the first two. Counter-ruling on the third, accepted: the invocation pins two markers, so every repeat is consecutive. |
| R6-A7 | S12 | MAJOR | The required suite commands and test counts were unconstrained; there was no frontend lint item. | Fixed: constrained commands, a lint item, a truncated run fails, and new or flag-suppressed historical failures are found. |
| R6-B1 | S05 | BLOCKER | Reads, writes and re-faults were not ordered after the page-out and the move in the same slot. | Fixed: ordered and scoped to the expected slot; a run with no successful re-fault or read afterwards fails. |
| R6-B2 | S05 | MAJOR | The round-trip check did not read compressed guest checks, and a missing first check passed. | Fixed. |
| R6-B3 | S06 | BLOCKER | The ftrace filter and trace clock were not recorded; driver, DRM and TTM references were judged by a missing line. | Fixed in the collector: both recorded, a cross-CPU-safe clock, and a measured count before, during and after the fault. |
| R6-B4 | S06 | MAJOR | RESTRICT and OPEN were not bound to the borrower's window; the setup check was skipped; traces were ordered across CPUs without a safe clock. | Fixed. |
| R6-B5 | S07 | BLOCKER | Invalidation and revoke events were paired by process ID only. | Fixed: paired by window and generation too, each revoke inside its callback, one slot, and the deadline on the safe clock. |
| R6-B6 | S07 | BLOCKER | The 1 GiB sweep bound was read from one callback. | Fixed: the whole sweep's duration; a missing duration fails. |
| R6-B7 | S09 | BLOCKER | The fail-closed checks did not verify their setup, and the crash line was not bound to the fault. | Fixed: setup verified; the crash line is bound to the fault's address, write access, vCPU and reply. |
| R6-B8 | S11 | BLOCKER | Shared socket ends were not checked, and an empty holder set could pass. | Fixed. Amended: the frontend's copy of the renderer's end of the backend-request channel is accepted under a narrow rule (rust-vmm vhost's upstream behaviour; see [docs/plan-changes.md](../../docs/plan-changes.md#s11-the-frontends-copy-of-the-renderers-socket-end)), with negatives for each edge of the rule. |
| R6-B9 | S11 | BLOCKER | "One render node" was not checked from inside the server's sandbox. | Fixed in the collector: the unit's device policy is recorded, and a sibling unit with the same properties shows that card nodes and a second render node are refused. |
| R6-B10 | S11 | MAJOR | The other qube's frames and the clean stop were not bound in time to the kill and the stop. | Fixed; the collector also wakes the screen before the capture. |
| R6-B11 | S09 | MAJOR | A gap before the OOM probe phase could fail a correct run. | Fixed in the collector. |
| R6-C1 | S10 | BLOCKER | An imported nested run was not pinned and could give a full PASS. | Fixed: the import is pinned by digests, Xen version and kernel, and covers only S10's reuse part. Batch 3 found a gap (R6-R11). |
| R6-C2 | S10 | BLOCKER | A vCPU that failed in another way, or never touched the window, could pass. | Fixed: each vCPU must crash on that access or read all-ones; the collector makes vCPU 1 touch the window first. |
| R6-C3 | S08 | BLOCKER | The IOMMU dump came only after revoke, and an empty dump passed. | Fixed: a dump while the pages are lent too, and an empty dump fails. Batch 1: ACCEPT. |
| R6-C4 | S08 | MAJOR | On the AMD target, the IOMMU dump overflows Xen's default console ring. | Fixed: a preflight requires a documented ring size and checks a bracketed dump; the runbook sets `conring_size=32M`. |
| R6-C5 | S10 | MAJOR | The lender's and the window's domain IDs were not bound to the context. | Fixed. |
| R6-C6 | S10 | MAJOR | The worker records were not bound to their dom0 commands. | Fixed. |
| R6-C7 | S10 | MINOR | The vCPU list and Xen's log could predate the race. | Fixed. |
| R6-C8 | S08 | MINOR | An error could leave the peer holding its target privilege. | Fixed: a `finally` always removes it, and the probe cleans up every case. |
| R6-R1 | S08 | MINOR | The `conring_size` parser differed from Xen's. | Fixed: the verifier is strict, one well-formed size of at least 32 MiB. |
| R6-R2 | all collectors | MINOR | A failed step could leave a trace running in dom0. | Fixed: every collector stops its helpers in `finally`, with unit tests. |
| R6-R3 | S01 | MINOR | The window lender unit was matched as a substring. | Fixed: matched with the exact pattern. |
| R6-R4 | S11 | BLOCKER | A renderer unit granting every character device passed, and the render node was not required to be one. | Fixed: a closed device policy, only the expected render node, and `render_node` must be `/dev/dri/renderD<n>`. |
| R6-R5 | S11 | BLOCKER | The renderer could connect to its qube's XenStore filter socket. | Fixed: only the frontend may. |
| R6-R6 | S03 | MINOR | The software console command was not constrained. | Fixed. Its pinned value was later corrected (R6-R34). |
| R6-R7 | S11 | MINOR | A failed sandbox probe could leave a transient unit in dom0. | Fixed: `--collect`, a bounded wait, and cleanup in `finally`. |
| R6-R8 | S11 | MINOR | The stop and final records were not ordered. | Fixed. |
| R6-R9 | S05 | BLOCKER | R6-B7's crash-line binding was not applied to S05. | Fixed. |
| R6-R10 | S07 | BLOCKER | The sweep bound counted failed callbacks, and negative durations passed. | Fixed. |
| R6-R11 | S10 | BLOCKER | An import could still exit with a full S10 PASS while skipping checks. | Fixed: what an import does not cover is not applicable, never a pass. |
| R6-R12 | S10 | BLOCKER | A failed read could be matched to an unrelated crash line. | Fixed: each failed read has its own crash line, by vCPU, page and access. |
| R6-R13 | S10, S09 | BLOCKER | R6-R2's cleanup was missing in S10 and in the OOM step. | Fixed, with unit tests. |
| R6-R14 | S08 | MINOR | Some `conring_size` token forms were ignored. | Fixed: every form counts; exactly one valid token. |
| R6-R15 | S11 | MINOR | The peer fd-store rule joined three units. | Fixed: per unit. |
| R6-R16 | S06 | MINOR | RESTRICT before OPEN and the final readback were not required. | Fixed. |
| R6-R22 | S12 | MAJOR | The lint check was tied to one tree and double-counted the baseline. | Fixed with R6-R21: each tree is linted on its own, in the baseline and the final. |
| R6-R23 | S02 | MINOR, fixed before the live run | A timeout could leave the control qube changed. | Fixed: restored in `finally`, with unit tests. |
| R6-R24 | S11 | MINOR | The sandbox probe's command line was not pinned. | Fixed. |
| R6-R25 | S10 | BLOCKER | Unanswered faults could share or take another fault's crash line. | Fixed: one crash line per fault, and only a vCPU's last fault can be unanswered. |
| R6-R26 | S10 | BLOCKER | A read that never started could pass in a live borrower. | Fixed: only its own crash, then a listing without the borrower, explains it. |
| R6-R27 | S05 | MINOR | The crash line's address and reply bindings had no negatives. | Fixed: negatives and mutants. |
| R6-R28 | S08 | MINOR, fixed before the final head | THP was switched even when its settings could not be read, and never restored. | Fixed: the switch is skipped and recorded; a later test covers a partial read. |
| R6-R29 | S07 | MINOR | A negative sweep time was accepted. | Fixed. |
| R6-R30 | S10 | BLOCKER | Borrowers of the other races were still running at the lender-death readings, so a correct system failed. | Fixed in the collector: the lender-death race runs first, and collection stops if another borrower runs. |
| R6-R31 | S10 | MAJOR | A failure after the lender started could leave it running. | Fixed: a cleanup ends it on every path. |
| R6-R32 | S10 | MINOR, fixed before the live run | A wait for a vCPU could block the live window. | Fixed: a timeout is recorded and fails with its reason. |
| R6-R33 | S10 | MINOR | The free-memory slack was not checked against the lent window. | Fixed: a window not larger than the slack is refused. |
| R6-R35 | S10 | BLOCKER | A borrower that Xen logged as crashed was not required to be gone, so a Xen that logs the crash without crashing the domain could pass. | In the verifier chain on head C, from `6ccc67ca`. Review 5b found a gap in this S10 code (F2); R6-R81 fixes it. |
| R6-R36 | S10 | BLOCKER | Run-time "retried" lines counted as explained in advance, so a wrong order of the reads and the crash could pass. | In the verifier chain on head C, from `21519287`. |
| R6-R37 | S10 | MINOR | Access values other than read and write were accepted, and a crash line was not required to come from the lender-death lease. | In the verifier chain on head C, from `42d1fed2`. |
| R6-R38 | S06 | MINOR | The final readback was not bound to the lent buffer's name and the pattern's generation. | In the verifier chain on head C, from `a335a52d`. |
| R6-R39 | S10 | BLOCKER | The four plain-race borrowers still ran when the after-baselines were read, so a correct six-race run would fail. | Fixed at head A: every throwaway borrower is shut down and gone before the after-baselines. |
| R6-R40 | S10 | MAJOR | Memory balancing moves pages between Xen's free pool and the domains, so per-domain equality with a 1 MiB slack would fail a correct system. | Fixed at head A: a page-exact total of Xen's free pages and every domain's pages, settled, with the same domains before and after. The slack is revised by R6-R64. Fixed at head A (`d1b56c66`). |
| R6-R41 | S10 | MINOR | The lender's cleanup did not wait for the domains to be gone, and could miss a late autostart. | Fixed at head A. |
| R6-R42 | S10 | MINOR, treated as must-fix | A timeout waiting for a vCPU lost the guest and probe records. | Fixed at head A: both records are kept. |
| R6-R43 | S10 | MINOR | The window-versus-slack rule was only in collect, and RAW-FORMAT.md overstated the rounding bound. | Fixed at head A. |
| R6-R44 | S10 | MINOR | The pre-start check exempted lender-death's own borrower. | Fixed at head A. |
| R6-R45 | S03 | MINOR | The software control did not prove software rendering positively: a missing renderer line or accepted GPU submissions were not checked. | In the verifier chain on head C, from `0c9bc5eb`. Review 5b found that the rule rejects the valid live S03 record (F1); R6-R80 corrects it. |
| R6-R46 | S03 | MINOR | The S03 context test checked only the refusal text, not verify's exit code and verdict, and did not refuse a partial command. | In the verifier chain on head C, from `0c9bc5eb`. |
| R6-R49 | S10 | BLOCKER | When a vCPU never touched the window, closing the run's session could block forever, so collect hung and the cleanup never ran. | Fixed at head A: the throwaways end first, every process that holds the session's pipes is killed, and the close is bounded. |
| R6-R50 | S10 | MINOR | The borrower guards did not count the context's reuse throwaway. | Fixed at head A. |
| R6-R51 | S10 | MINOR | The lent page count came from the borrower's command line, not from the probe's own slot record. | Fixed at head A: bound to the probe's record and the context. |
| R6-R63 | all traced cases | BLOCKER | An exception after the Xen trace was armed, or a stop signal sent too early, could leave Xen tracing on in dom0. | Fixed at head B (`d3b8e530`). |
| R6-R64 | S10 | MAJOR | The before-reading of free memory was not settled like the after-reading, and an exact zero slack can fail a correct system on a fresh boot, where dom0 grows its own Xen structures. | Fixed at head B (`13baa2eb`): the baseline is settled like the after-reading, and the slack is 32 pages. |
| R6-R65 | all traced cases | MINOR | No unit test exercised how chained trace phases start and stop. | Fixed at head B (`d3b8e530`). |

Rulings that came from runs, not reviews:

| Ruling | Case | What happened | Outcome |
|---|---|---|---|
| R6-R17 | S10 | The nested smoke showed vCPU 0's first read up to 1.2 s after vCPU 1's. | The collector waits for both vCPUs' first reads. |
| R6-R18 | S10 | Free memory and privcmd counts were read while a lender existed. | Baselines read with no lender, and a settled reading after; the slack stays below the lent window. |
| R6-R19 | S10 | In the lender-death race, an unanswered fault and full load could not both pass. | Such a fault passes only with its own crash line from Xen. |
| R6-R20 | S08 | Linux turns THP off below 512 MiB, so the 400 MiB borrower got no huge page. | The borrower's THP goes to `madvise` for the matrix and is restored. |
| R6-R21 | S12 | The re-collection failed on three upstream lint findings. | Each tree is linted on its own in the baseline and the final; only new findings count. |
| R6-R34 | S03 | Live S03 failed a correct system: the software control still rendered on the GPU, because `LIBGL_ALWAYS_SOFTWARE` does not reach the GBM path. | The pinned control command adds `GBM_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe`. Fixed at `80f7bec8`; review batch 4e: ACCEPT, 2 MINOR. |
| R6-R40b | S10 | Measured on the target: 0 pages lost over 9 cycles, with and without lending. | The slack was set to 0 at head A'. R6-R64 sets it to 32 pages, because a fresh boot can lose a few pages to dom0's own Xen structures. Landed at head B (`13baa2eb`). |
| R6-R47 | S10 | A plain race's borrower that Xen crashed with "retried after its window went", which is a fail-closed end, was not accepted, so a correct system would fail. | In the verifier chain on head C, from `a05c5ab5`. Review 5b found a gap in this S10 code (F2); R6-R81 fixes it. |
| R6-R48 | S10 | A checker's mutant survived, because no test kept a destroyed lender listed and not dying. | Fixed at head A: the added test kills that mutant. |
| R6-R52 | S10 | Clock skew between CPUs on the test bed made a correct close race look like a map after its revoke. A lane traced it: no frame stayed mapped, and Xen orders every map against every revoke with the window lock. | In the verifier chain on head C, from `28167714`. Review 5b found a gap in it (F4); R6-R83 fixes it. |
| R6-R53 | S05 to S10 | Live S05 failed because its Xen trace started after the page-out's revokes: a harness capture gap, not a product result. | Fixed at head A: the trace waits until tracing is on, chained phases lose nothing, and verify reports a capture gap as `trace-covers-operation`. Review batch 4g asked for more (R6-R63, R6-R65). |
| R6-R54 | S07 | Shared memory's own per-page unmaps were counted as rounds, so a correct system would fail. | In the verifier chain on head C, from `505163e5`. |
| R6-R55 | S07 | The live 1 GiB sweep touched only 64 pages, so it did not test the sweep as written. | Fixed at head B (`0c03bfa6`). |
| R6-R56 | S10 | Xen's "window not open, crashing domain", which is a fail-closed end, was not accepted, so a correct system would fail. | In the verifier chain on head C, from `b30cfa22`. Review 5b found a gap in this S10 code (F2); R6-R81 fixes it. |
| R6-R57 | S02, S03 | Under `qa/lend-qa` in this repository, the harness looked for the project files one level too high, so verify needed `LEND_QA_PROJECT`. Found by this publication's dry run. | In the verifier chain on head C, from `e3860837`. |
| R6-R58 | S06 | The reference count read frames through pagemap, which never walks the driver's mappings, so "zero driver references" was not measured. No product defect is indicated. | Fixed at head B (`0622b607`). |
| R6-R59 | S08 | The ordinary-RAM 2 MiB control could not run on the target, because the 400 MiB borrower had no free 2 MiB block. | Fixed at head B (`62f69145`). |
| R6-R60 | S08 | The borrower check required a passthrough setting that Qubes never writes, so a correct system would fail. | Fixed at head B (`94d6de96`). |
| R6-R61 | S08 | A check of unbacked pages printed only a count; it also prints the first bad word now. | Fixed at head B (`4f9336b3`). |
| R6-R62 | S10 | No negative pinned exact memory conservation. Revised by R6-R64. | Fixed at head B (`13baa2eb`), as revised. |

### Independent checks of the fixes

Each fix below was checked again outside the harness lane, at the commit named. Each check ran freeze-check (12 of 12 FROZEN, and CHANGED for a moved case's old freeze) and the case's verifier or unit tests. Most also ran a one-site mutant written by the checker, not by the lane, which had to be caught by name.

| Fix | At | Result |
|---|---|---|
| R6-A1 (S01) | `64ec83c` | 75 checks pass, 66 negatives rejected; mutant caught |
| R6-C3, R6-C4, R6-C8 (S08) | `fb5b6f6` | 67 checks, 65 negatives; mutant caught |
| R6-A2, R6-A3 (S01) | `c474fe4` | 80 checks, 71 negatives; mutant caught by two negatives |
| R6-R2 (S08) | `64dca91` | the unit test passes; the mutant fails it |
| R6-A5, R6-A6, R6-B8 to R6-B10 (S03, S04, S11) | `7c9ad18` | S03: 46 checks, 42 negatives; S11: 91 checks, 84 negatives; mutants caught |
| R6-B1 to R6-B7, R6-B11, R6-C1, R6-C2, R6-C5 to R6-C7 (S05 to S10) | `2150371` | S10: 95 checks, 90 negatives, mutant caught; S05, S06, S07 and S09 pass their oracles |
| R6-A4, R6-A7, R6-R2 (S02, S12) | `aecd4a7` | S02: 41 checks, 38 negatives; S12: 34 checks, 28 negatives; mutant caught |
| R6-R5, R6-R7, R6-R13 and the S10 preflight order (S10, S11, OOM step) | `544ee6b` | 4 mutants, each caught by its named unit test; S11: 108 checks, 101 negatives; the filter-socket negative fails two independent checks |
| R6-R20 (S08) | `3279e35` | the unit test passes; a subtler mutant fails it |
| R6-R23 (S02) | `85f525c` | 2 mutants, each caught by its unit test |
| R6-R28 (S08) | `4beadf9`, `7b97032` | the first test let a partial-read mutant survive; the added test catches it |
| R6-R17, R6-R18 (S10) | `8ee6ca65` | each mutant caught by its unit test |
| R6-R27, R6-R29 (S05, S07) | `89064579` | 3 mutants caught by named negatives |
| R6-R30 to R6-R33 (S10) | `9e131a4a` | 7 of 7 mutants caught by name |
| R6-R34 (S03) | `80f7bec8` | the unit test passes; a mutant that drops `GALLIUM_DRIVER` from the control command fails it |
| R6-R39 to R6-R44 (S10) | `0a7bd33d` | 7 of 8 mutants caught by name; the survivor led to an added test (R6-R48) |
| R6-R48 to R6-R51 (S10) | `d1b56c66` | 5 of 5 mutants caught by name; S10 verifier: 105 checks, 100 negatives |
| R6-R53 (Xen trace start-up) | `e8fda086` | 3 of 3 mutants caught by name |
| S12's lint rework (R6-R21, R6-R22) | `fc39931a` | S12 verifier: 40 checks, 33 negatives; mutant caught; the S12 run `s12-r6-20261211T112616Z` verifies PASS |
| The 12 published records, re-verified | `ff1dd577` | all PASS, with the same not-applicable sets as at `f8c510e5` |
| Live re-verify tables (`evidence/r6/final`) | `ff1dd577` | 13 records, each judged by the verifier at `f8c510e5` and at `ff1dd577`: no record changed from PASS to rejected. `S03-80f7bec` changed from rejected (`software-control-rejected`) to PASS. `S07-final` is rejected at both (`sweep-bound`); it is superseded by `S07-final2`, which passes at both. `S11` is rejected at both in this re-verify of the published files, on its eight `sandbox-sockets` checks (`sandbox-sockets`, `-stdout-fds`, `-stdio`, `-journal-native`, `-dom0`, `-inet`, `-bound`, `-pair`), which read the host-network record that the published `S11` record withholds; with that record restored, `S11` passes. Not applicable: `S05-final` `move-distinct-nodes`; `S10-final` `stale-handle-rejected`, `reuse-domid-held`, `reuse-same-xid`, `new-incarnation-intact`. |
| One-site mutants by an independent checker | `ff1dd577` | 27 unit mutants plus 2 verifier mutants, all killed by name |
| The final proof set | `ff1dd577` | every step passes at this head: the fixtures regenerate unchanged, 12 of 12 cases stay frozen, the verifier passes every case on Fedora 41 and Debian 13, 342 unit tests pass, the ablations of all 12 cases pass, the replay of the earlier rounds' before/after claims passes, 790 negatives each fail their twin by name, all 1199 scoped mutants are killed by name (the mutant step ran a second time at this head: in the first attempt the test containers reached podman's limit of 2048 processes and wrote no result; those records are kept), no live record changes from PASS to rejected, and all 22 evidence records are at this head |

### Changes after `f8c510e5`, and how they were checked

- Round 5's old mutants that nothing caught, found by round 6's first complete mutant run: five got a new negative each (`S03-server-xid-not-a-domain-id`, `S02-disp-klass-outside-span`, `S06-reused-window-id-revoke-lost`, `S05-truncate-write-other-generation`, `S09-loss-dmesg-later-crash`); three were retired as equivalent, with the code evidence in the commit (`s02-r5-automatic-xid`, `s02-r5-sockets-xid`, `s11-r5-server-uuid`); six stale catcher entries were re-pointed (two in S12, four in S05, S08 and S09).
- The pre-check of 1040 mutants found 27 that their named catcher did not kill. 6 were re-pointed to catchers that do kill them; 17 got a new or reworked negative or test (most older negatives were now rejected first by round 6's stricter binding checks); 2 were retired as equivalent after code review (`s02-socket-trees`, `r6-r47-gone`); 1 was a defect in the mutant runner's unit-result parsing, fixed in `26090aa9`; 1 had a catcher that hung (two unit tests hung under the mutant, so the suite never reached the named test), fixed test-only in `7fe7d10b` and now caught by name (6 + 17 + 2 + 1 + 1 = 27).
- S10 fail-open gap, found and closed in the verifier: a record where Xen answered a borrower's fault with FAIL but the borrower kept running, with no crash logged, used to pass S10, in plain races and in lender-death. S10 now fails it by name (two new negatives, two mutants). The published live S10 record passes under the new rules (52 checks, 0 failing), so no product problem was hidden. In phases where FAIL is not by design (S05's moves, S06, S07, S08, S09's races and OOM), the published records hold 0 FAIL answers; the harness README states that limit.
- S10's crash gate (`7b723fbd`, `d260af53`). The check that rejects a borrower Xen crashed but that is still listed knew only one form of Xen's lending crash line, and missed lines with a zero value (Xen prints zero without 0x). It now recognises every crash report Xen can print for the borrower's domain: both forms of the fault line with any reason, the page-table-walk line, the revoke-failure line, and Xen's own crash report, which is the only record when a fault takes Xen's generic error path. An independent check rendered each of these lines from the patches' format strings: 76 of 76 matched, and 0 of 152 lines of other domains matched. New negatives: `S10-del-invalid-reply-borrower-running`, `S10-del-retry-after-close-borrower-running`, `S10-del-retried-line-borrower-running`, `S10-del-paused-vcpu-borrower-running`, `S10-del-borrower-listed-before-trigger`, `S10-del-generic-crash-report` and `S10-del-request-refused-borrower-running`.
- S10's listed-borrower evidence (`37fb0e87`, `37139f30`, `fc140420`, `a0e226eb`, `a6f2d904`, `7373dfeb`). A borrower still listed after a race passes only if Xen did not crash or start tearing it down, and that evidence must come from the race's own records: its xl dmesg is read after the race's trigger and before the next race's, and its window has no borrower-teardown close (reason 2, which Xen emits only while killing the borrower) traced before the listing. A new term also fails a race whose xl dmesg holds Xen's "lending window ... not released" line for the borrower, Xen's own report of a stale mapping. Each term has its negative and a one-site mutant killed by name.
- A follow-up found by the final proof's swap step: when S10's leaf check fails, its published detail prints Xen's raw "not released" line, which includes the window's GFN, and `RAW-FORMAT.md` 1.4 rules GFNs out of published files. No published record contains such a line: the cited live S10 record has none. The one-line fix, to print a count instead, is the first harness commit after this one.
- Found by the final leak test over the live records: S05's published `expect.json` carries `window_first_gfn`, the lending window's configured base address, copied from the run's context file as the harness contract specifies (`RAW-FORMAT.md`, `expect.json`). It is published as captured, with a visible note next to the run's records. Follow-ups: reconcile `RAW-FORMAT.md` 1.4 with configured `expect.json` keys, and make the harness's `leaks()` check also find values written in decimal.
- Withheld from publication: the superseded live record S07-final (S07-final2 is the cited S07 record), because the detail of its failing `sweep-bound` check prints a raw guest frame number. The capture stays unedited in the lab. Follow-ups: make S07's verifier detail print counts, and extend the leak test to every case's negative fixtures.
- The raw trace records in each case's `private/` folder, inside the receipts, are published so that the verifier can be run again, and they carry the lab host's raw guest and machine frame numbers. Making `RAW-FORMAT.md` 1.4's scope explicit (verdict files, not raw records) is a named follow-up.
- Named follow-ups, stated as limits in the README: the checks that pass on the absence of an xl dmesg line (S09's no-injection; S10's listed branch, lender-death-vcpu-reads, no-surviving-leaf and the import's stale-handle-rejected) assume Xen's console ring did not wrap, which no check binds yet; all 8 published xl dmesg files they read still start with Xen's boot output. The gone branch still fails, never passes, a borrower crashed with a record it does not bind.
- The at-risk sweep (`49868d26`, reviewed as `a60dd2c8`): a one-site drop-one-operand sweep of S10's teardown checks made 69 mutants, and 18 survived. 6 are pinned by 5 new negatives; 2 are pinned by a new positive (a borrower that keeps running after RETRY-answered faults); 6 are not registered, because an earlier check rejects every input that reaches the dropped term (reasons in the commit message); 3 are documented as fail-closed acceptance paths of real 2-vCPU behaviour; 1 is a follow-up (an error instead of a FAIL, no false pass).
- Fault/completion pairing (rulings R6-R100 to R6-R102). Xen's `LEND_FAULT_DONE` carries only the request number and the reply, and each window numbers its own requests. So every check that pairs a fault with its completion (S10's no-paused-vCPU, faults-completed, crash binding, under-load and post-death reads, and the shared fail-closed check of S05 truncate and S09's failure phases) now first requires the trace to pair uniquely: one lease, no repeated request number, and no completion without its fault. Otherwise it fails by name as unverifiable. Every published live trace those checks read pairs uniquely (all counts 0). One limit remains, stated in RAW-FORMAT.md: "in flight at the trigger" compares a completion's trace position with the trigger record. A skewed clock can only make that check fail, and a scan of 1585 trace parts found no fault/completion inversions.
- ROUNDS, the replay of earlier rounds' before/after claims: round 5 is now replayed on its own final tree (`e760e57a`), as rounds 1 to 4 already were. Round 6 has no rounds table; its fixes are proven by their negatives and mutants. The replay passes, and a control with one deliberately renamed expected failure fails by name.

## Round 8, Round 10b and Round 10c updates (r10)

Round 8 (`4c5905a8`, independent review: PASS) added Intel `i915` vendor support (`vendor: "intel"`, `probes/probe_i915.c`, `i915_request_queue` tracefs submission counting, `S06` i915 shrink-and-reclaim displacement via `i915_gem_drop_caches` and cgroup v2 `memory.reclaim`, `S11` strict systemd unit-binding checks, and `S12` configurable `frontend_inputs`).

Round 10b (`e62405dfa4cf`, tree `9490a24d7864`, independent review: PASS-WITH-FINDINGS, 0 High/Medium, 4 Low test-coverage gaps verified enforced at runtime) applies three bare-metal AMD and Intel fixes on top of `4c5905a8`:

- `S07` `sweep-bound`: handles pre-sweep `kcompactd0` compaction with exact chronological reference accounting (`SWEEP_LIMIT_NS=5s`, `CALLBACK_LIMIT_NS=10ms`, `OPEN result=ok`, cumulative callback sum `<= 5s`). Re-judging the archived bare-metal AMD `r10-rc3` `S07` records (8 and 140 pre-sweep `kcompactd0` evictions, 262,144/262,144 refs dropped, sweep spans 38.057 ms and 40.638 ms) turns both from FAIL to `VERDICT S07 PASS` (24/24), while 7/7 adversarial mutations on the real `S07` trace are refused.
- `S11` AMD zero-drop-in tracing: counts AMD GPU submissions via `amdgpu:amdgpu_cs_ioctl` tracefs (`mono` clock, `record-tgid`) with a fail-closed 5-file trigger instead of a `/run` `RUST_LOG` drop-in, resolving the Round 8 contradiction between `frontend-binding` and `other-keeps-rendering`.
- `S11` `r10-rc5` video-host binding: accepts `qubes-video-host@%i.service` in `xen-vhost-frontend@.service`'s `After=` and `PropagatesStopTo=` (and optional `Before=` on `qubes-virtgpu-xenstore@.service`) without weakening unit-binding checks. Re-judging the archived bare-metal Intel Gen9.5 `r10-rc5` `S11` record turns it from 27/28 FAIL to `VERDICT S11 PASS` (28/28), while 29 adversarial unit/drop-in mutations are refused.

Independent verification of Round 10b passed 865/865 verifier fixtures (`S01`-`S12`, including the Round 10b positives and negatives), 3/3 ablations, 22/22 runnable new and re-anchored mutants, 406/408 unit tests (the two misses are an absent `xwud` binary and the Round 6 `S03/intel-synthetic` fixture), and all five archived bare-metal records. The Round 6 synthetic Intel fixture generators (`d_intel.py`, `m_s06_intel.py`) were on the secondary cloud build hosts lost on 2026-12-15 ([artifact provenance](../../docs/r10-artifact-provenance.md)); `fixtures/gen/{d_s11.py,m_s07.py,m_tracefs.py}` carry the Round 10b additions while `fixtures/gen/gzipped.py` keeps the published host-alias redaction.

Round 10c (`e9e5f3985bdb`, tree `f2c965abbb4d`, five commits on Round 10b) adds NVIDIA `nouveau` support:

- `vendor: "nvidia"` in the verdicts, the command line, the collectors and the shared code. On NVIDIA, GPU submissions are counted from the GPU server's journal (`nouveau_ccmd_exec` lines, which need `RUST_LOG=debug`) instead of tracefs.
- `probes/probe_nouveau.c` gives lend-probe its nouveau commands (`bo-nouveau`, `hold-nouveau`), with C tests and 21 nouveau probe mutants.
- `S04` and `S11` run `vk-nonce-present --driver nvk`. NVK's driver ID is 24 (`VK_DRIVER_ID_MESA_NVK`); 27 is another driver and is refused.
- `S06` on nouveau moves a lent buffer out through TTM swap-out (`tt-shrink`) and requires its host-visible memory to stay in RAM (`host-visible-ram-only`). It refuses a missing or malformed `render_node` (anything but `/dev/dri/renderD<n>`).
- [`evidence/context.nvidia.template.json`](evidence/context.nvidia.template.json) is the context file for an NVIDIA host.

The first independent review of Round 10c passed with findings: one Medium (`S06` fell back to the default render node when `render_node` was missing or empty, found by `./check ablate --case S06 --positive nvidia-synthetic`) and three Low test-coverage gaps. The fix added 12 negatives, 3 unit tests and 12 mutants. The second review passed with no findings: 919/919 verifier fixtures (64 positive, 855 negative), 9/9 ablations, 44/44 `--all-cases` mutants killed by their named catcher, 416/418 unit tests (the same two environment misses as Round 10b), and the five archived bare-metal `S07` and `S11` records keep their Round 10b verdicts.

On bare-metal Qubes R4.3.2 with an NVIDIA Tesla T4, `S05`-`S08` passed under the first reviewed Round 10c head (`b603fbf9`). `S05`, `S06` and `S08` passed again under `e9e5f398`, whose only runtime change is `lendqa/cases/s06.py`; `S07`'s verifier is byte-identical in both ([`evidence/nvidia-t4-20261216/`](../../evidence/nvidia-t4-20261216/README.md)).

The 54 NVIDIA fixtures (6 positive, 48 negative) were generated outside `fixtures/gen/` and are not published here, so `./check verifier` and `./check unit` run from this checkout do not include them. Moving their generators into `fixtures/gen/` is a follow-up.

## Source pins

| | |
|---|---|
| lend-qa | `ff1dd577d5a87ed15ff868c152f1d573994a841c`, branch `lending` of the harness lane's repository, not pushed (read 2026-12-11) |
| lend-qa (Round 10b) | `e62405dfa4cf34672c40e0d5612f36eace260cc9` (tree `9490a24d7864405ebcaaad459a46cd71bc929b1e`), on Round 8 `4c5905a8cf61b1c5ab45b481e231622f056ee042`, `lend-qa-r10b.tar` sha256 `a9e97c1e9608d539c217c7b39521eff1dc10b842106609c840bf483bad48ab92` (2026-12-15) |
| lend-qa (Round 10c) | `e9e5f3985bdb98255eefbe3770a4afe1212d6eaf` (tree `f2c965abbb4dfc08af04c70c1bb7da3738adb2a8`), on Round 10b `e62405dfa4cf34672c40e0d5612f36eace260cc9`, `lend-qa-r10c.tar` sha256 `ae74f36e77aa8b71be64a9c74df3ef8b6ed46918208d6a258594e7a160f7cf54` (2026-12-16) |
| Freeze table | the harness lane's handoff, location block, read 2026-12-11 |

---

## The harness lane's own README (lend-qa at `ff1dd577d5a8`, as written)

# lend-qa: acceptance harness for memory lending (gates S01-S12)

`lend-qa` checks the twelve acceptance gates of the memory-lending plan (PLAN.md section 4 as
amended in section 6; GOAL.md's S table). It is one Python 3 program using only the standard
library; it runs unchanged in a Qubes R4.3 dom0 (Fedora 41) and on Debian 13.

```
./lend-qa S07 collect --vcpus 4 --hot-pages 256 --rounds 1000 --deadline-ms 250 --trace-order
./lend-qa S07 verify evidence/<RUN_ID>/S07
./lend-qa S07 --vcpus 4 --hot-pages 256 --rounds 1000 --deadline-ms 250 --trace-order   # both
```

- `collect` runs the probes and host tools and writes raw observations only, under
  `evidence/<RUN_ID>/<CASE>/private/`. It reads this host's names and expected values from the
  file named by `LEND_QA_CONTEXT` (keys: `docs/context.example.json`).
- `verify` is a pure function of a case directory. It prints one line per check, writes
  `<CASE>.json` and the published files, and exits non-zero if any check fails or any observation
  is missing. Frame numbers, PFNs and GPAs appear in published files only as salted IDs.
- The flags are exactly GOAL.md's; `./lend-qa --help` lists them per case.

`RAW-FORMAT.md` is the contract for every raw file, probe line, trace record and check id.

## What a PASS of `./check` shows, and what it does not

`./check verifier --all-cases --negative-fixtures` runs every verifier on independently generated
golden data (`fixtures/`): each positive set must pass, and each negative set, which differs from
its positive twin in exactly one file, must fail the checks it names. `./check swap` and
`./check mutants` show that the check itself fails when a negative replaces its twin or when a
verifier skips a comparison, and that the fixture named in the mutant's `caught_by` is among the
failures. `./check rounds --base-tree <round-1 tree>` shows, for each round-2 decision and review
finding, a negative that round 1's verifier accepts and this one rejects with the named check (or,
for a fix that only relaxes a check, a positive round 1 rejects and this one accepts). In the run's evidence, ROUNDS
replays rounds 2 to 5 on their own trees (round 5 at e760e57a, with that tree's own `./check rounds`). Round 6 has no
rounds table; its fixes are proven by their negatives and mutants, and the VERIFIER step judges every current negative
with today's verifier.
`./check unit` compares the XWD reader with a real `xwd` dump and the trace decoder with Xen's own
historical `xentrace_format`, and runs `./check contract` against stand-in trees. `./check ablate`
(round 5, D3) judges every positive again with each observation a check read made missing, empty,
failed or another object's, and requires that check to fail unless its case module exempts it with
the reason; `--matrix FILE` writes every cell.

This proves the oracles, not the feature. Fixtures are never hardware or hypervisor evidence. S01
to S11 were collected on one bare-metal Qubes R4.3.2 host in run live-final-amd2-20261211T0701Z,
published under that run's evidence README, and S12 on the build host.

In phases where FAIL is not by design (S05's moves, S06, S07, S08, and S09's races and OOM), the
verifier does not check fault replies; the published records hold none.

In S10, no-paused-vcpu's check of a gone borrower still binds only Xen's "lender replied 0x2" and
window crash lines ("retried after its window went", "window not open"). So a borrower that Xen
crashed with any other record fails that check even when vcpu-list finds it gone: a RETRY after its
window closed ("lender replied 0x1 after the window closed"), an INVALID reply ("lender replied 0"),
a reply of 0x3 or more, a refused request ("request refused"), a form these runs cannot produce, or
only Xen's generic crash report. That is a false FAIL, never a false PASS, kept as a follow-up. The
live S10-final passes this check: each of its gone borrowers has a bound "lender replied 0x2" or
window crash line.

The checks that pass on the absence of an xl dmesg line assume that Xen's console ring still held
every line logged before the read: S09's no-injection, the listed-borrower branch of S10's
no-paused-vcpu (lender-death's included), S10's lender-death-vcpu-reads and no-surviving-leaf,
and the S10 import's stale-handle-rejected. No check binds that the ring did not wrap; ring
completeness is a named follow-up. The checks that need a line to be present, S05's and S09's
fails-closed checks among them, fail closed when the ring loses that line. In the published
records, all 8 xl dmesg files that the absence checks read still start with Xen's boot output
("Built-in command line:" first, one "Xen version" line), so their rings had not wrapped. That is
an observation of those records, not a check, and it does not cover an import, since none of those
records is one.

## Interfaces of other lanes

- Xen trace events (`lendqa/xentrace.py`, `LEND_EVENTS`) follow the xen lane's branch `lending`
  (commit b8c34285628a); Linux tracepoints (`lendqa/ftrace.py`, `LINUX_EVENTS`) and the probes'
  lending UAPI (`probes/uapi/xen-privcmd-lend.h`) follow the privcmd lane's (commit 6ced75c76b17).
  None is allocated upstream. `./check contract --xen-tree ... --privcmd-tree ...` compares event
  ids, payload words, tracepoint fields and the UAPI, and fails on anything missing, different or
  extra; it needs both trees, and only `--spec-only` compares against the specification alone.
- Xen removed `xentrace_format` and its `formats` file before 4.19.0; lend-qa decodes xentrace's
  binary records itself.

## Layout

| Path | Content |
|---|---|
| `lend-qa`, `lendqa/` | the CLI; `cases/` verifiers, `collectors/` collectors |
| `probes/` | `lend-probe` (lender, dom0) and `lend-guest` (borrower, static) in C, with unit tests |
| `fixtures/` | positive and negative golden data and their independent generator |
| `check`, `tests/` | oracle proofs, conformance tests, mutation table, test images |

## Vendors (allgpu)

The context file's top-level `vendor` is `amd` (the default, and every record before the key) or `intel`, for an
Intel host whose iGPU i915 drives (`docs/context.example.json`). Collect copies it into `invocation.json`, and verify
picks the vendor's predicates from there: S01 checks the context's Intel iGPU bound to i915 (`intel-gpu-i915`), S03
iris's GL vendor and renderer (`native-iris`), S04 ANV on an Intel device (`client-native-anv`) with the client in its
`--driver anv` mode, S06 an i915 BO moved by two shrinks and reclaims (`shrink-ops-recorded`, `bo-pages-released`),
and S11 an Intel render node (`render-node-intel`). Every other check, and every check of S02, S05 and S07 to S12, is
the same for both vendors; an AMD run's output is unchanged.

An Intel run counts accepted submissions from the kernel, not from the server's log: virglrenderer's i915 context logs
no line for a submission i915 accepted. S03, S04 and S11 count Linux's `i915_request_queue` events of the qube's own
server process, traced in collect's tracefs instance around the client's run (RAW-FORMAT.md 3.5).

S06 on an Intel host (PLAN A3): an iGPU has no VRAM, and i915's execbuffer pins a BO's existing pages, so no GPU use
moves a BO. lend-probe lends an i915 BO (`bo-i915`) from a transient scope, `lend-qa-lender.scope`, and each of two
moves writes `DROP_IDLE|DROP_ACTIVE|DROP_SHRINK_ALL` to `i915_gem_drop_caches`, then asks that scope's cgroup v2
`memory.reclaim` for all its anonymous and shmem memory, which pushes the BO's pages to swap; the borrower then
faults them in on new frames. Between the moves the lender's GPU runs a batch that writes nothing (`gpu-batch`, on a
render fd of its own). Collect checks first that dom0 has active swap with room for the BO and cgroup v2's memory
controller, and that the scope has `memory.reclaim` before the probe lends anything.

The Intel fixtures (`intel-synthetic` and the `*-intel-*` negatives, `fixtures/gen/d_intel.py` and, for S06,
`fixtures/gen/m_s06_intel.py`) are synthetic: no Intel GPU produced them.

## Interfaces of other lanes

- Xen trace events (`lendqa/xentrace.py`, `LEND_EVENTS`) follow the xen lane's branch `lending`
  (commit b8c34285628a); Linux tracepoints (`lendqa/ftrace.py`, `LINUX_EVENTS`) and the probes'
  lending UAPI (`probes/uapi/xen-privcmd-lend.h`) follow the privcmd lane's (commit 6ced75c76b17).
  None is allocated upstream. `./check contract --xen-tree ... --privcmd-tree ...` compares event
  ids, payload words, tracepoint fields and the UAPI, and fails on anything missing, different or
  extra; it needs both trees, and only `--spec-only` compares against the specification alone.
- Xen removed `xentrace_format` and its `formats` file before 4.19.0; lend-qa decodes xentrace's
  binary records itself.

## Layout

| Path | Content |
|---|---|
| `lend-qa`, `lendqa/` | the CLI; `cases/` verifiers, `collectors/` collectors |
| `probes/` | `lend-probe` (lender, dom0) and `lend-guest` (borrower, static) in C, with unit tests |
| `fixtures/` | positive and negative golden data and their independent generator |
| `check`, `tests/` | oracle proofs, conformance tests, mutation table, test images |
