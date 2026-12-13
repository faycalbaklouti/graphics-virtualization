# S12 evidence, run s12-r6-20261211T112616Z

S12 checks that every check that was green before the lending work stays green, and that historical failures are reported as they were. It ran on a build host, not on Xen or Qubes, with [lend-qa](../../README.md) at `86d41b45`, its lane's head.

| Check | Result | Evidence |
|---|---|---|
| S12: every earlier green check stays green (build host) | PASS | [`S12.json`](S12/S12.json) |
| S12 `invocation` | PASS | [`S12.json`](S12/S12.json) |
| S12 `items-complete` | PASS | [`S12.json`](S12/S12.json) |
| S12 `suite-commands` | PASS | [`S12.json`](S12/S12.json) |
| S12 `identical-bases` | PASS | [`S12.json`](S12/S12.json) |
| S12 `required-green` | PASS | [`S12.json`](S12/S12.json) |
| S12 `no-new-failures` | PASS | [`S12.json`](S12/S12.json) |

## Which S12 run the verdict uses

S12's verdict uses this run, `s12-r6-20261211T112616Z`. Its lane collected and verified it with lend-qa `86d41b45bff80576f822aa8135d2e579e9cdf33b`. It verifies PASS again with the harness published in this repository, lend-qa `ff1dd577d5a8` (`ff1dd577d5a87ed15ff868c152f1d573994a841c`).

It replaces run [`s12-final-20261210T153027Z`](../s12-final-20261210T153027Z/README.md), which passed with lend-qa at `e760e57`. Round 6 of the harness added a frontend lint item to S12: the frontend, vhost and rust-vmm-xen trees are linted in the baseline and in the final stage. The earlier run has no records of that item. At `ff1dd577d5a8`, `./lend-qa S12 verify` on the earlier run's case directory prints `VERDICT S12 FAIL failed=items-complete,suite-commands,required-green,no-new-failures`, and each failed check names the missing lint item. The earlier run's files stay published as they were.

A first round-6 collection, `s12-r6-20261211T043651Z`, failed only `no-new-failures`, on three lint findings in upstream lines: two deprecation warnings in vhost's `vu_common_ctrl.rs` and one unused variable in rust-vmm-xen's `xdm.rs`. The baseline had linted those trees only as dependencies, whose lints Cargo caps, while the final stage linted them as our patched trees. The rule then became: lint each tree on its own, with identical flags, in the baseline at its upstream base and in the final stage at our patched head, and count as new only what the same tree's baseline does not report as often. A warning planted in a line that our series adds still fails, and the three upstream findings pass. That first collection is not evidence for the verdict. Its record is kept on the build host: `s12-r6-20261211T043651Z-S12.tar.xz`, SHA-256 `25340d3f5ecdba76444c93a6b17c5929e5e9e962609facebf462f53dfcaf9c58`.

The lane's item table, copied from its handoff (`receipt.tar.xz: s12-r6-HANDOFF.md`):

| Item | Baseline | Final | Verdict | Evidence |
|---|---|---|---|---|
| `xen-pvh-layout-ci` | pass; CI PASS | pass; CI PASS | green in final, no new failure | `private/{baseline,final}/xen-pvh-layout-ci.{cmd.json,stdout,stderr}` |
| `xen-pvh-layout-selftest` | pass; SELFTEST PASS | pass; SELFTEST PASS | green in final, no new failure | `private/{baseline,final}/xen-pvh-layout-selftest.{cmd.json,stdout,stderr}` |
| `pvh-config-verify` | pass (6 named failures: libvirt-12.8.0-cap, libvirt-12.8.0-nocap, libvirt-10.5.0-cap-prefix, libvirt-10.5.0-cap-postfix, libvirt-10.5.0-nocap-prefix, libvirt-10.5.0-nocap-postfix); 45 PASS, 6 FAIL lines, 6 check(s) failed | pass (6 named failures: libvirt-12.8.0-cap, libvirt-12.8.0-nocap, libvirt-10.5.0-cap-prefix, libvirt-10.5.0-cap-postfix, libvirt-10.5.0-nocap-prefix, libvirt-10.5.0-nocap-postfix); 45 PASS, 6 FAIL lines, 6 check(s) failed | green in final, no new failure | `private/{baseline,final}/pvh-config-verify.{cmd.json,stdout,stderr}` |
| `core-admin-cases` | pass; Ran 40 tests, OK | pass; Ran 67 tests, OK | green in final, no new failure | `private/{baseline,final}/core-admin-cases.{cmd.json,stdout,stderr}` |
| `frontend-cargo-test` | pass; 7 result lines, 29 passed, 0 failed, 0 ignored | pass; 10 result lines, 163 passed, 0 failed, 0 ignored | green in final, no new failure | `private/{baseline,final}/frontend-cargo-test.{cmd.json,stdout,stderr}` |
| `frontend-lint` | pass (29 findings, 24 distinct: see Frontend lint); clippy rc=0, rustfmt rc=1, clippy rc=0, rustfmt rc=1, clippy rc=0, rustfmt rc=1 | pass (18 findings, 15 distinct: see Frontend lint); clippy rc=0, rustfmt rc=1, clippy rc=0, rustfmt rc=1, clippy rc=0, rustfmt rc=1 | green in final, no new failure | `private/{baseline,final}/frontend-lint.{cmd.json,stdout,stderr}` |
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

[`receipt.tar.xz`](receipt.tar.xz) holds the case directory's raw records (`S12/private/`, 129 files), the lane's handoff (a marked copy), and `NOT-IN-RECEIPT.txt`. `receipt.SHA256SUMS` lists every member. A file cited as `receipt.tar.xz: <path>` is the member at `<path>`.
