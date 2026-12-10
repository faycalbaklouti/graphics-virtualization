# lend-qa: the acceptance harness for memory lending (S01-S12)

`lend-qa` judges the twelve acceptance cases of memory lending, S01 to S12, from raw observations. This directory is the harness lane's repository at commit `e760e57ad6a6f217eed464c4a49328bab27149a1` ("fix: judge S11's socket pairs and clean stop by update r6's rulings", committed 2026-12-10), published as code. A PASS of its own checks (`./check`) shows only that each verifier accepts its positive fixtures and rejects each negative one: it is never evidence about Xen, Qubes or a GPU. Acceptance evidence is a run of `./lend-qa <CASE> collect` and `verify` on the target, published under `evidence/<RUN_ID>/` when it exists.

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

A case's collector does not change after its freezing commit; later commits may only tighten its verifier. The table is the harness lane's, as written in its handoff (`receipt.tar.xz: lend-qa-HANDOFF.md`, location block):

| Case | Freezing commit | State |
|---|---|---|
| S01 | `96bc88a99d01225a531d1ba5e643a5ca531b2f34` | frozen |
| S02 | `02d685091c875679a371d97289d3ef91edb7a9d0` | frozen |
| S03 | `67c31aca1a3b84cffe0ea89e5abc45eaba061e93` | frozen |
| S04 | `590d1473a05bbbdd2a0fe80fc9d936ffff38dd69` | frozen |
| S05-S10 | `31d6d123fa0962890f567b00a4beaa89867a34d4` | frozen |
| S11 | `e760e57ad6a6f217eed464c4a49328bab27149a1` | frozen; r4-r6 records cannot be re-judged by its verifier (they lack the unit-state, fd-store and end records) |
| S12 | `0735b34fa0c6445a9ec0a0d1a334c367a61ab162` | frozen; its final side's commands come from the context, so the A36 series (swr-default `out/`) needs no collector change |

The lane's `freeze-check.py` (`receipt.tar.xz: freeze-check.py`) compares, by syntax tree, every definition that a case's collector can reach between its freezing commit and a head. Run again for this publication on a bare clone of the lane's repository, with head `e760e57ad6a6`, it printed FROZEN for 12 of 12 cases and exited 0 (`receipt.tar.xz: freeze-check.out`).

## What a PASS does not show

- A PASS of `./check` proves the oracles, not the feature. The fixtures are synthetic case directories, never hardware or hypervisor evidence; [`fixtures/gen/PROVENANCE.md`](fixtures/gen/PROVENANCE.md) names the few real records among their inputs.
- A case's PASS on the target shows what that case's checks read, on that machine, at that harness commit, and nothing more. Timing bounds such as S07's hold for that run's hardware and load.
- Fixture checks cannot show that a collector observes the right object on a real host: the collector freeze and the live run's records carry that.
- The harness is tested on a Qubes R4.3 dom0 (Fedora 41) and on Debian 13, with Python's standard library only; other systems are not tested.

## What is published here

| Part | Where | Files |
|---|---|---|
| Code, docs, case files, and the fixture generator `fixtures/gen/` | this directory, at the lane's paths | 143 |
| Generator inputs that are text of at most 20 KB (`fixtures/gen/d_data/`, `fixtures/gen/m_data/`) | this directory | 37 |
| Generator inputs that are binary or over 20 KB | [`receipt.tar.xz`](receipt.tar.xz), at the same paths | 19 |
| Generated fixture sets `fixtures/positive/` and `fixtures/negative/` | left out: regenerate them and compare with the hash below | 106712 (157033524 bytes) |
| The lane's handoff, its freeze check and the regeneration record | `receipt.tar.xz: lend-qa-HANDOFF.md` (a marked copy), `freeze-check.py`, `freeze-check.out`, `fixtures-regen.txt` | 4 |

Apart from those, this directory equals the lane's tree at `e760e57ad6a6`, except that `fixtures/gen/PROVENANCE.md`, `fixtures/gen/gzipped.py` have the second build host's alias replaced by `<second build host>`. This README.md replaces the lane's own, which follows below as written; `SHA256SUMS`, `receipt.tar.xz` and `receipt.SHA256SUMS` are added. The identifier scan covered every file of the lane's tree, the generated sets included (`receipt.tar.xz: NOT-IN-RECEIPT.txt`, which also lists the lane's and the published SHA-256 of each changed file).

## Generated fixtures

The two generated sets have this hash, the SHA-256 of their `sha256sum` listing in byte order of the paths:

```
03754a212d484cbefb8298da8edbfa9600f5edd9493f1156c422b3344f4b4830
```

At `e760e57ad6a6` they are the git trees `42aa680dc0dc49a1371d644ddf9be58c909fd72c` (`fixtures/positive`) and `80f578abdf0bc7b9ef06a7019cb7a8654799f2c5` (`fixtures/negative`) of the lane's repository. Regenerated into a clean directory from this directory's files and the receipt's fixture inputs, in the harness's Debian 13 test image (Python 3.13.5, zlib 1.3.1), `fixtures/gen/generate` made all 106712 files again with the published hash; with one generated file changed by one byte, the hash differs (`receipt.tar.xz: fixtures-regen.txt`).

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

## Source pins

| | |
|---|---|
| lend-qa | `e760e57ad6a6f217eed464c4a49328bab27149a1`, branch `lending` of the harness lane's repository, not pushed (read 2026-12-10) |
| Freeze table | the harness lane's handoff, location block, read 2026-12-10 |

---

## The harness lane's own README (lend-qa at `e760e57ad6a6`, as written)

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
for a fix that only relaxes a check, a positive round 1 rejects and this one accepts).
`./check unit` compares the XWD reader with a real `xwd` dump and the trace decoder with Xen's own
historical `xentrace_format`, and runs `./check contract` against stand-in trees. `./check ablate`
(round 5, D3) judges every positive again with each observation a check read made missing, empty,
failed or another object's, and requires that check to fail unless its case module exempts it with
the reason; `--matrix FILE` writes every cell.

This proves the oracles, not the feature. Fixtures are never hardware or hypervisor evidence. No
case has been collected on a host yet: that is phases 4 and 5.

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
