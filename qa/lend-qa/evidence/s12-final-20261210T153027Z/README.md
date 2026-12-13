# S12 evidence, run s12-final-20261210T153027Z

**Superseded.** S12's verdict now uses run [`s12-r6-20261211T112616Z`](../s12-r6-20261211T112616Z/README.md), which says why. Round 6 of the harness added a frontend lint item to S12, and this run has no records of it. This run's files are unchanged.

S12 checks that every check that was green before the lending work stays green, and that historical failures are reported as they were. It ran on a build host, not on Xen or Qubes, with [lend-qa](../../README.md) at `lend-qa` (from `S12/invocation.json`).

| Check | Result | Evidence |
|---|---|---|
| S12: every earlier green check stays green (build host) | PASS | [`S12.json`](S12/S12.json) |
| S12 `invocation` | PASS | [`S12.json`](S12/S12.json) |
| S12 `items-complete` | PASS | [`S12.json`](S12/S12.json) |
| S12 `identical-bases` | PASS | [`S12.json`](S12/S12.json) |
| S12 `required-green` | PASS | [`S12.json`](S12/S12.json) |
| S12 `no-new-failures` | PASS | [`S12.json`](S12/S12.json) |

## What was compared

- Baseline: the public `main` at `d5ebc231022834d7284e49d01b135507cbc72780`, just before the lending work.
- Final: `5133829313cd2f5fce5bf72e63620148d6794b77`, the publish-7 candidate (public `0f5ee8f` plus 7 commits), whose docs still describe round 1 of core-admin 0003. The final core-admin tree is `cbc49fc8` with qubes-lending `0001`-`0003` from round 2 of `0003` (tree `250220fc`), and the final frontend is transport-lending's frontend series at round 3.
- `identical-bases` found the 80 input files of the 9 required items identical in both stages. For this publication, all 127 input files that the final stage lists were compared with the published head `d3e33b9`: every one is the same git blob (`receipt.tar.xz: publication/inputs-vs-d3e33b9.txt`).

## Results

Every required item passed in both stages. core-admin ran 40 tests OK in the baseline and 67 in the final; the frontend's tests passed 29 and 163; xen-pvh-layout printed `CI PASS` and `SELFTEST PASS`; both render checks read back `ff0000ff 00ff00ff`; the qa/kvm negative harness had 42 ok and 0 failures; the xen-native replay gave native rc 0 and no-window rc 1. pvh-config's `verify.sh` failed only its six historical libvirt checks, the same lines in both stages:

```
FAIL libvirt-12.8.0-cap: post-patch strict sanitizer suite: see libvirt-12.8.0-cap-postfix.log
FAIL libvirt-12.8.0-nocap: post-patch strict sanitizer suite: see libvirt-12.8.0-nocap-postfix.log
FAIL libvirt-10.5.0-cap-prefix: strict sanitizer build: see libvirt-10.5.0-cap-prefix-build.log
FAIL libvirt-10.5.0-cap-postfix: strict sanitizer build: see libvirt-10.5.0-cap-postfix-build.log
FAIL libvirt-10.5.0-nocap-prefix: strict sanitizer build: see libvirt-10.5.0-nocap-prefix-build.log
FAIL libvirt-10.5.0-nocap-postfix: strict sanitizer build: see libvirt-10.5.0-nocap-postfix-build.log
6 check(s) failed
```

The lane judged the run with lend-qa at `d7ae13d`. For this publication `./lend-qa S12 verify` ran again with lend-qa at `e760e57` on this case directory: `VERDICT S12 PASS`, exit 0; on the negative fixture `S12-new-failure` it printed `VERDICT S12 FAIL` and exited 1 (`receipt.tar.xz: publication/reverify-e760e57.txt`).

## Not run

- The nine Intel attachlab items (`qubes-*`, `xen-buffer-*`, `xen-frame-lab-*`): extra controls that do not block S12. Their harnesses need a private test dom0.
- The R4.3 core-admin tree: S12 runs one core-admin tree per stage, and the baseline has none for R4.3.
- The transport-lending server series: the final transport input is the frontend at round 3; both stages ran the established server tests.

## Known risk

pvh-config's own `verify/check.py` has a timing-dependent check. It needs a test's name and `ok` on one line, but under load the test runner can log `started` between them, and the check then fails although the test passed. It passed in both stages of this run (the lane's handoff, "Open risks").

The lane's item table, copied from its handoff (`receipt.tar.xz: s12-final-HANDOFF.md`):

| Item | Baseline | Final | Verdict | Evidence |
|---|---|---|---|---|
| `xen-pvh-layout-ci` | pass; CI PASS | pass; CI PASS | green in final, no new failure | `private/{baseline,final}/xen-pvh-layout-ci.{cmd.json,stdout,stderr}` |
| `xen-pvh-layout-selftest` | pass; SELFTEST PASS | pass; SELFTEST PASS | green in final, no new failure | `private/{baseline,final}/xen-pvh-layout-selftest.{cmd.json,stdout,stderr}` |
| `pvh-config-verify` | pass (6 named failures: libvirt-12.8.0-cap, libvirt-12.8.0-nocap, libvirt-10.5.0-cap-prefix, libvirt-10.5.0-cap-postfix, libvirt-10.5.0-nocap-prefix, libvirt-10.5.0-nocap-postfix); 45 PASS, 6 FAIL lines, 6 check(s) failed | pass (6 named failures: libvirt-12.8.0-cap, libvirt-12.8.0-nocap, libvirt-10.5.0-cap-prefix, libvirt-10.5.0-cap-postfix, libvirt-10.5.0-nocap-prefix, libvirt-10.5.0-nocap-postfix); 45 PASS, 6 FAIL lines, 6 check(s) failed | green in final, no new failure | `private/{baseline,final}/pvh-config-verify.{cmd.json,stdout,stderr}` |
| `core-admin-cases` | pass; Ran 40 tests, OK | pass; Ran 67 tests, OK | green in final, no new failure | `private/{baseline,final}/core-admin-cases.{cmd.json,stdout,stderr}` |
| `frontend-cargo-test` | pass; 7 result lines, 29 passed, 0 failed, 0 ignored | pass; 10 result lines, 163 passed, 0 failed, 0 ignored | green in final, no new failure | `private/{baseline,final}/frontend-cargo-test.{cmd.json,stdout,stderr}` |
| `render-llvmpipe` | pass; RGBA8: ff0000ff 00ff00ff | pass; RGBA8: ff0000ff 00ff00ff | green in final, no new failure | `private/{baseline,final}/render-llvmpipe.{cmd.json,stdout,stderr}` |
| `render-vtest` | pass; RGBA8: ff0000ff 00ff00ff | pass; RGBA8: ff0000ff 00ff00ff | green in final, no new failure | `private/{baseline,final}/render-vtest.{cmd.json,stdout,stderr}` |
| `kvm-harness-negative` | pass; 42 ok, 0 failure(s) | pass; 42 ok, 0 failure(s) | green in final, no new failure | `private/{baseline,final}/kvm-harness-negative.{cmd.json,stdout,stderr}` |
| `qubes-disposable-control` | not run: the context configures no 'attachlab_cmd_disposable_control' for this stage | not run: the context configures no 'attachlab_cmd_disposable_control' for this stage | extra control, not run (non-blocking) | `private/{baseline,final}/qubes-disposable-control.{cmd.json,stdout,stderr}` |
| `qubes-selection-control` | not run: the context configures no 'attachlab_cmd_selection_control' for this stage | not run: the context configures no 'attachlab_cmd_selection_control' for this stage | extra control, not run (non-blocking) | `private/{baseline,final}/qubes-selection-control.{cmd.json,stdout,stderr}` |
| `qubes-disposable-attachment-control` | not run: the context configures no 'attachlab_cmd_attachment_control' for this stage | not run: the context configures no 'attachlab_cmd_attachment_control' for this stage | extra control, not run (non-blocking) | `private/{baseline,final}/qubes-disposable-attachment-control.{cmd.json,stdout,stderr}` |
| `qubes-disposable-attachment` | not run: the context configures no 'attachlab_cmd_attachment' for this stage | not run: the context configures no 'attachlab_cmd_attachment' for this stage | extra control, not run (non-blocking) | `private/{baseline,final}/qubes-disposable-attachment.{cmd.json,stdout,stderr}` |
| `qubes-backend-lifecycle` | not run: the context configures no 'attachlab_cmd_backend_lifecycle' for this stage | not run: the context configures no 'attachlab_cmd_backend_lifecycle' for this stage | extra control, not run (non-blocking) | `private/{baseline,final}/qubes-backend-lifecycle.{cmd.json,stdout,stderr}` |
| `xen-buffer-grant` | not run: the context configures no 'attachlab_cmd_buffer_grant' for this stage | not run: the context configures no 'attachlab_cmd_buffer_grant' for this stage | extra control, not run (non-blocking) | `private/{baseline,final}/xen-buffer-grant.{cmd.json,stdout,stderr}` |
| `xen-buffer-dmabuf` | not run: the context configures no 'attachlab_cmd_buffer_dmabuf' for this stage | not run: the context configures no 'attachlab_cmd_buffer_dmabuf' for this stage | extra control, not run (non-blocking) | `private/{baseline,final}/xen-buffer-dmabuf.{cmd.json,stdout,stderr}` |
| `xen-frame-lab-frame` | not run: the context configures no 'attachlab_cmd_lab_frame' for this stage | not run: the context configures no 'attachlab_cmd_lab_frame' for this stage | extra control, not run (non-blocking) | `private/{baseline,final}/xen-frame-lab-frame.{cmd.json,stdout,stderr}` |
| `xen-frame-lab-virgl` | not run: the context configures no 'attachlab_cmd_lab_virgl' for this stage | not run: the context configures no 'attachlab_cmd_lab_virgl' for this stage | extra control, not run (non-blocking) | `private/{baseline,final}/xen-frame-lab-virgl.{cmd.json,stdout,stderr}` |
| `xen-native-replay` | pass; native rc=0, no-window rc=1 | pass; native rc=0, no-window rc=1 | green in final, no new failure | `private/{baseline,final}/xen-native-replay.{cmd.json,stdout,stderr}` |

## What this does not show

- Nothing here ran on Xen, in a qube or on the GPU: S12 reruns the project's own earlier checks on a build host.
- A PASS means the five checks above held for these two stages and these inputs; it shows nothing about inputs the context does not pin.

## Receipt

[`receipt.tar.xz`](receipt.tar.xz) holds the case directory's raw records (`S12/private/`, 123 files), the lane's handoff (a marked copy), this publication's records under `publication/`, and `NOT-IN-RECEIPT.txt`. `receipt.SHA256SUMS` lists every member. A file cited as `receipt.tar.xz: <path>` is the member at `<path>`.
