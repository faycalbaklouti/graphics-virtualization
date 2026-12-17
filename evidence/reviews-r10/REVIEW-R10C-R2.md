Verdict: PASS

Independent re-review of the F1-F4 fixes in `<build-host>:<build-workspace>/nv-c3/harness-r10c-out/` (`allgpu/harness-r10c`, HEAD `e9e5f3985bdb98255eefbe3770a4afe1212d6eaf`, tree `f2c965abbb4dfc08af04c70c1bb7da3738adb2a8`, 5 commits over Round 10b `e62405dfa4cf34672c40e0d5612f36eace260cc9`) on `<build-host>` (`boot_id` `e8ad5338-df7d-4ce8-b79d-67546ebeb636`, 2026-12-16 22:50-23:57 UTC). All four `REVIEW-R10C.md` findings (`F1`-`F4`) are closed with zero remaining defects (0 HIGH, 0 MEDIUM, 0 LOW). Every checksum, `git am` replay, tarball diff, git hygiene, privacy, ablation, adversarial `render_node`, unit, negative-fixture verifier, `--all-cases` mutant, and archived bare-metal Qubes R4.3.2 regression check passed independently from scratch in a fresh temporary workspace.

Evidence scope: static inspection, unit tests (host Python 3.12.3 and Fedora 41 container Python 3.13.9), synthetic fixture oracles, ablation, `--all-cases` mutation tests, and archived bare-metal Qubes R4.3.2 S07/S11 evidence replays. No live GPU ran in this re-review, and no C probe files changed since `b603fbf9` (`git diff HEAD~2..HEAD -- probes/` is 0 lines).

## 1. Export integrity, `git am` replay, git hygiene, privacy, and `tests/mutants.json`

- `harness-r10c-out/SHA256SUMS` (`d2cba6d170cb1ae35c3728820ba66dabad02682da1227f5bc0e5b5915a393065`): 8/8 OK (`lend-qa-r10c.tar` `ae74f36e77aa8b71be64a9c74df3ef8b6ed46918208d6a258594e7a160f7cf54`, patches `0001..0005`, `allgpu-harness-r10c.diff`, `context.nvidia.template.json`). `harness-r10b/SHA256SUMS`: 5/5 OK.
- `lend-qa-r10c.tar`: 129 entries under `lend-qa/`, 0 `.git`, 0 `__pycache__`/`.pyc`, and 0 `fixtures` entries.
- Clean `git am` replay of `patches/0001..0005.patch` onto freshly unpacked `harness-r10b/lend-qa-r10b.tar` (confirmed base tree `9490a24d7864405ebcaaad459a46cd71bc929b1e` == `e62405df^{tree}`) produced tree `f2c965abbb4dfc08af04c70c1bb7da3738adb2a8` (`REPLAY_EQ_REPO=EQUAL`), with 0 lines of `diff -ruN --exclude=.git` against unpacked `lend-qa-r10c.tar`.
- Negative controls: raw `r10b` base tree `9490a24d...` (`DIFFERS`) and 4-patch replay `0001..0004` tree `6de382f7a1e54957801ab848deeb1e1e1a85242a` (matching fix commit `f44d2e7c^{tree}`, `DIFFERS` from 5-patch HEAD).
- Exact file parity: `patches/allgpu-harness-r10c.diff` matches `git diff HEAD~5..HEAD` byte for byte; `patches/context.nvidia.template.json` matches `evidence/context.nvidia.template.json` byte for byte; `lendqa/cases/s07.py` has 0 diff lines against `r10b`.
- Git hygiene (`e62405df..HEAD`, 5 commits): single author and committer `faycalbaklouti <133955468+faycalbaklouti@users.noreply.github.com>`, 0 `Signed-off-by`, 5/5 `Co-authored-by: sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com>`. All untouched baseline/source repos clean (`dirty=0` on `harness-r10c`, `harness-r10b/lend-qa`, and `<workstation-path>/`).
- Privacy regex scan (private IPv4, dotted quads, cloud instance IDs and keys, provider server IDs, GitHub tokens, lab host names, workstation home paths, the project's mail address): 0 hits across all 7 files in `harness-r10c-out/patches/`. Across all 117 files in unpacked `lend-qa-r10c.tar`, 0 hits in added code (only pre-existing `r10b` loopback addresses in `tests/test_s11.py` and pre-existing `r10b` `<amd-host>` alias references in `README.md`, `lendqa/cases/s10.py`, `tests/mutants.json`, and `tests/test_trace_coverage.py`).
- `tests/mutants.json`: 1,549 lines, 1,547 entries, 0 format errors (strict 1-line-per-entry JSON format), 0 duplicate IDs, and 0 bad anchors (every `from` occurs exactly once in its target file at HEAD). Commit `e9e5f398` added 12 net entries (`1535 -> 1547`).

## 2. F1 closure (`lendqa/cases/s06.py:probe_tail()`, ablation, and `render_node` matrix)

- Inspected `lendqa/cases/s06.py:203-212` and both callers (`session()` at line 219 and the displacement session helper at line 885). On NVIDIA runs, `probe_tail()` reads `expect["render_node"]` (raising `Missing` if absent) and enforces `isinstance(render, str) and re.fullmatch(r"/dev/dri/renderD\d+", render)` whenever `nvidia` is true or `render is not None` (raising `Unparseable` on `null` for NVIDIA, or on empty, non-string, or malformed values on any vendor). AMD and Intel runs without `render_node` (or with `null`) keep `lend-probe`'s default node, and the return line stays byte-identical to `r10c` so `r10-f2-s06-render-flag-verify` retains its anchor.
- `./check ablate --case S06 --positive nvidia-synthetic`: `ABLATE PASS` (`rc=0`), 615 cells (482 fail, 133 exempt-pass, 0 problems). Inspected the `--matrix` TSV: all 14 `../expect.json#render_node` cells across the 7 probe-binding checks (`bo-mapped-before-add`, `counted-moves`, `data-correct`, `host-visible-ram-only`, `pin-tracer-control`, `revoke-refault`, `swapout-ops-recorded`) now fail (7 `missing` with `missing observation: ../expect.json#render_node`, 7 `empty` with `unparseable observation: ../expect.json#render_node: '' is no render node (/dev/dri/renderD<n>)`).
- Verified 8 additional positive ablations: `S06/basic`, `S06/gtt-new-pages`, `S06/second-move-swap`, `S01/nvidia-synthetic`, `S02/nvidia-synthetic`, `S03/nvidia-synthetic`, `S04/nvidia-synthetic`, and `S11/nvidia-synthetic` all returned `ABLATE PASS` (`rc=0`, 9/9 total).
- Adversarial `render_node` matrix via `lendqa.ablate.judge_in_place` on `S06/nvidia-synthetic` and AMD `S06` positives:

| Case / input | Result | Detail |
|---|---|---|
| NVIDIA unmodified `"/dev/dri/renderD128"` | PASS (`0/14` fail) | default node, no `--render` |
| NVIDIA `"/dev/dri/renderD129"` (matched `--render` argv) | PASS (`0/14` fail) | non-default render node accepted when argv matches |
| NVIDIA `"/dev/dri/renderD129"` (unmatched argv) | FAIL (`7/14` fail) | exact 7 checks fail (`unbound observation`) |
| NVIDIA absent `render_node` | FAIL (`7/14` fail) | exact 7 checks fail (`missing observation: ../expect.json#render_node`) |
| NVIDIA `null`, `""`, `123`, `True`, `["/dev/dri/renderD128"]`, `{"path": ...}` | FAIL (`7/14` fail each) | exact 7 checks fail (`unparseable observation`) |
| NVIDIA `"/dev/dri/card0"`, `"/dev/null"`, `"renderD128"`, `"/dev/dri/renderD"`, `"/dev/dri/renderD12a"`, `"/dev/dri/renderD128\n"`, `"/dev/dri/renderD128 "`, `"/dev/dri/renderD128/foo"`, `"/dev/dri/../dri/renderD128"` | FAIL (`7/14` fail each) | exact 7 checks fail (`unparseable observation`) |
| AMD `S06/basic` (absent, `null`, `"/dev/dri/renderD128"`, matched `"/dev/dri/renderD129"`) | PASS (`0/16` fail each) | default and valid explicit nodes pass |
| AMD `S06/gtt-new-pages`, `S06/second-move-swap` (unmodified) | PASS (`0/16` fail each) | no regression on existing AMD positives |
| AMD `S06/basic` (`""`, `123`, `"/dev/dri/card0"`, `"/dev/dri/renderD128\n"`, unmatched `"/dev/dri/renderD129"`) | FAIL (`9/16` fail each) | malformed/unmatched values fail closed on AMD too |

- Pre-fix vs post-fix check across all 12 new negative fixtures (`0001..0003` vs `0001..0004` `f44d2e7c` vs final `r10c`): all 5 F1 `render_node` negatives (`absent`, `empty`, `number`, `null`, `card`) failed 0 checks pre-fix and failed all 7 expected checks on both `f44d2e7c` and `r10c`. All 7 F3/F4 negatives already failed pre-fix with identical counts (`1, 4, 1, 2, 1, 1, 1`) and continue to fail identically post-fix.

## 3. F2-F4 closure, unit tests, verifier oracles, and `--all-cases` mutants

- Inspected `S06NouveauTests.test_s06_nvidia_moves_in_order` (`tests/test_collectors.py`) and `OverlayGlob` (`tests/test_ablate.py`), plus `CaseData.glob()` (`lendqa/raw.py:220-229`). Confirmed `CaseData.glob()` calls `self._present(rel)`, which calls `Ablated._present(rel)`, so `Ablated.glob()`'s `found.discard(rel)` is a defensive second guard and mutating `found.discard(rel)` to `found.add(rel)` is the appropriate non-equivalent delete-side mutant.
- `./check unit` on unpacked `lend-qa-r10c.tar` (against a private scratch copy of `work/fixtures-r10c`):
  - Host Python 3.12.3: `Ran 418 tests in 75.388s`, `FAILED (failures=2)` (416/418 PASS). All 3 new unit tests passed (`test_s06_nvidia_moves_in_order`, `test_ablated_glob_drops_a_file_the_overlay_removes`, `test_ablated_glob_lists_a_file_the_overlay_adds`). Confirmed the 2 failures are the pre-existing `r10b` environment/fixture misses (`test_xwd_of_an_xwud_window_equals_the_source` needs `xwud`; `test_intel_software_control_reads_no_server_log` needs missing Round 6 `software/console.cmd.json`).
  - Fedora 41 container `localhost/rcca-f41:latest` Python 3.13.9: `Ran 418 tests in 74.923s`, `FAILED (failures=2)` (identical 416/418 PASS, all 3 new unit tests `ok`).
  - Fix commit alone (`0001..0004` = `f44d2e7c`): `Ran 415 tests in 74.382s`, `FAILED (failures=2)` (exact same 2 pre-existing misses).
- `./check verifier --all-cases --negative-fixtures`:
  - Unpacked `lend-qa-r10c.tar`: `PASS ORACLES` (`rc=0`, 64/64 positives, 855/855 negatives = 919/919, 0 FAIL lines).
  - Fix commit alone (`0001..0004` = `f44d2e7c`): `PASS ORACLES` (`rc=0`, 64/64 positives, 855/855 negatives = 919/919, 0 FAIL lines).
- `./check mutants --all-cases --only ...` (`LEND_QA_CHECK_WORKERS=12`):
  - All 12 newly added `r10c-f*` mutants (2 for F1, 1 for F2, 5 for F3, 4 for F4, covering F1 and all 9 previously surviving F2-F4 sites): `MUTANTS PASS` (`rc=0`, 12/12 PASS, 12/12 verified killed by their exact named `caught_by` check or unit test, 0 mismatches):

| Mutant ID | File | Exact named catcher verified (`--all-cases`) |
|---|---|---|
| `r10c-f1-s06-render-node-path` | `lendqa/cases/s06.py` | `negative S06-nvidia-render-node-card` (also `-empty`) |
| `r10c-f1-s06-render-node-nvidia` | `lendqa/cases/s06.py` | `negative S06-nvidia-render-node-null` |
| `r10c-f2-s06-collect-nouveau-dispatch` | `lendqa/collectors/memory.py` | `unit test_s06_nvidia_moves_in_order` |
| `r10c-f3-s01-nvidia-pci-vendor` | `lendqa/cases/s01.py` | `negative S01-nvidia-pci-vendor-10df` |
| `r10c-f3-s03-zink-gl-vendor` | `lendqa/cases/s03.py` | `negative S03-nvidia-gl-vendor-wrong` |
| `r10c-f3-s03-capset-wire1` | `lendqa/cases/s03.py` | `negative S03-nvidia-capset-wire2` |
| `r10c-f3-s03-software-nouveau-submit` | `lendqa/cases/s03.py` | `negative S03-nvidia-software-submission` |
| `r10c-f3-s04-nvidia-refusal` | `lendqa/cases/s04.py` | `negative S04-nvidia-software-radv-refusal` |
| `r10c-f4-s06-hold-nouveau-align` | `lendqa/cases/s06.py` | `negative S06-nvidia-hold-unaligned` |
| `r10c-f4-s06-shrink-final-nonzero` | `lendqa/cases/s06.py` | `negative S06-nvidia-shrink-final-nonzero` |
| `r10c-f4-ablate-glob-overlay-delete` | `lendqa/ablate.py` | `unit test_ablated_glob_drops_a_file_the_overlay_removes` |
| `r10c-f4-ablate-glob-overlay-add` | `lendqa/ablate.py` | `unit test_ablated_glob_lists_a_file_the_overlay_adds` |

  - All 32 prior NVIDIA and S06 re-anchored mutants (all 29 prior `r10-f*`/`r10c-*` NVIDIA mutants including `r10-f2-s06-render-flag-verify`, plus `allgpu-s06-displace-filled`, `allgpu-s06-displace-i915`, `r4rev-s06-fill-keeps-memfd`): `MUTANTS PASS` (`rc=0`, 32/32 PASS, 32/32 verified killed by their exact named `caught_by`, 0 mismatches). Combined: 44/44 `MUTANTS PASS`.

## 4. Archived bare-metal Qubes R4.3.2 regression verification

Executed unpacked `lend-qa-r10c.tar` (`./lend-qa S07|S11 verify`, using scratch copies and isolated `LEND_QA_SALT_FILE` paths) against all five archived bare-metal records from `harness-r10b/records/`:

| Record | Result (`lend-qa-r10c.tar`) | Expected (Round 10b parity) |
|---|---|---|
| `live-r10-20261215T1025Z-S07.tar` (AMD, 8 `kcompactd0` pre-sweep) | `VERDICT S07 PASS failed=-` (`rc=0`, 24/24 PASS) | PASS |
| `live-r10-20261215T1025Z-S07-r2.tar` (AMD, 140 `kcompactd0` pre-sweep) | `VERDICT S07 PASS failed=-` (`rc=0`, 24/24 PASS) | PASS |
| `intel-live-20261215-evidence.tar.gz` `S11` (Intel Gen9.5 `r10-rc5`) | `VERDICT S11 PASS failed=-` (`rc=0`, 28/28 PASS) | PASS |
| `live-r10-20261215T1025Z-S11.tar` (`90-lab-rustlog.conf`, standalone) | `VERDICT S11 FAIL` (`rc=1`, 19 PASS / 9 FAIL incl. `frontend-binding`) | FAIL incl. `frontend-binding` |
| `live-r10-20261215T1025Z-S11-no-rustlog.tar` (legacy r8, standalone) | `VERDICT S11 FAIL` (`rc=1`, 19 PASS / 9 FAIL incl. `other-keeps-rendering`, `frontend-binding` PASS) | FAIL incl. `other-keeps-rendering` |

## 5. Findings and informational notes

- Findings: none (0 HIGH, 0 MEDIUM, 0 LOW). All four `REVIEW-R10C.md` findings (`F1`-`F4`) are closed.
- Informational note: `re.fullmatch(r"/dev/dri/renderD\d+", render)` in `lendqa/cases/s06.py:209` follows `REVIEW-R10C.md`'s recommendation and accepts non-ASCII Unicode digits in Python (verified with `"/dev/dri/renderD\u0661\u0662\u0668"` when probe argv also matches), whereas `s11.py` uses `[0-9]+`. Already noted in the fix handoff (`<internal-record>`); harmless on Linux `lend-probe` runs and optional to tighten with `re.ASCII` or `[0-9]+` in a future cleanup.

## 6. Cleanup

- Removed `<build-workspace>/nv-c3-review-r10c-r2/` on `<build-host>` (`REVIEW_DIR_EXISTS=NO`, `REVIEW_PROCS=0`, `REVIEW_CONTAINERS=0`) and `<local-scratch>/` locally (`LOCAL_TMP_EXISTS=NO`).
- Post-cleanup verification: `harness-r10c-out/SHA256SUMS` 8/8 OK, `harness-r10b/SHA256SUMS` 5/5 OK, `harness-r10c`, `harness-r10b/lend-qa`, and `<workstation-path>/` all `dirty=0`; pre-existing `/tmp/lend-qa-mutant-*` count unchanged at 6 (0 added by this review); privacy regex scan of `REVIEW-R10C-R2.md` returned 0 hits.
