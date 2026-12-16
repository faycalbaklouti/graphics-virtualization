# S12 evidence, run s12-r10-20261216T004352Z

S12 checks that every established check that passed before the memory-lending and r10 work stays green, and that historical strict libvirt sanitizer failures are reported unchanged. It ran on a build host, not on Xen or Qubes, with [lend-qa](../../README.md) Round 10b (`e62405df`, tree `9490a24d`, tar SHA-256 `a9e97c1e9608d539c217c7b39521eff1dc10b842106609c840bf483bad48ab92`).

The baseline stage checked out `d5ebc231022834d7284e49d01b135507cbc72780`. The final stage checked out the staged `allgpu-publish-r10` tree at `e975648e736df325c7ccda082324dc10ec6b4205` (on public `main` `9fa84e1`, including the updated `components/xen-pvh-layout/staging/0003` PF-1b patch, `qubes-lending` round-2 `0003`, and `transport-lending` `rust-vmm-xen` `1b4bf8c6`). 80 input files of 10 required items identical from d5ebc231022834d7284e49d01b135507cbc72780 to e975648e736df325c7ccda082324dc10ec6b4205.

| Check | Result | Evidence |
|---|---|---|
| S12: every earlier green check stays green (build host) | PASS | [`S12.json`](S12/S12.json) |
| S12 `invocation` | PASS | [`S12.json`](S12/S12.json) |
| S12 `items-complete` | PASS | [`S12.json`](S12/S12.json) |
| S12 `suite-commands` | PASS | [`S12.json`](S12/S12.json) |
| S12 `identical-bases` | PASS | [`S12.json`](S12/S12.json) |
| S12 `required-green` | PASS | [`S12.json`](S12/S12.json) |
| S12 `no-new-failures` | PASS | [`S12.json`](S12/S12.json) |

## Items

| Item | Baseline | Final | Verdict | Evidence |
|---|---|---|---|---|
| `xen-pvh-layout-ci` | pass; CI PASS | pass; CI PASS | green in final, no new failure | `private/{baseline,final}/xen-pvh-layout-ci.{cmd.json,stdout,stderr}` |
| `xen-pvh-layout-selftest` | pass; SELFTEST PASS | pass; SELFTEST PASS | green in final, no new failure | `private/{baseline,final}/xen-pvh-layout-selftest.{cmd.json,stdout,stderr}` |
| `pvh-config-verify` | pass (6 named failures: libvirt-12.8.0-cap, libvirt-12.8.0-nocap, libvirt-10.5.0-cap-prefix, libvirt-10.5.0-cap-postfix, libvirt-10.5.0-nocap-prefix, libvirt-10.5.0-nocap-postfix); 45 PASS, 6 FAIL lines, 6 check(s) failed | pass (6 named failures: libvirt-12.8.0-cap, libvirt-12.8.0-nocap, libvirt-10.5.0-cap-prefix, libvirt-10.5.0-cap-postfix, libvirt-10.5.0-nocap-prefix, libvirt-10.5.0-nocap-postfix); 45 PASS, 6 FAIL lines, 6 check(s) failed | green in final, no new failure | `private/{baseline,final}/pvh-config-verify.{cmd.json,stdout,stderr}` |
| `core-admin-cases` | pass; Ran 40 tests, OK | pass; Ran 67 tests, OK | green in final, no new failure | `private/{baseline,final}/core-admin-cases.{cmd.json,stdout,stderr}` |
| `frontend-cargo-test` | pass; 7 result lines, 29 passed, 0 failed, 0 ignored | pass; 10 result lines, 163 passed, 0 failed, 0 ignored | green in final, no new failure | `private/{baseline,final}/frontend-cargo-test.{cmd.json,stdout,stderr}` |
| `frontend-lint` | pass (29 findings, 24 distinct); clippy rc=0, rustfmt rc=1, clippy rc=0, rustfmt rc=1, clippy rc=0, rustfmt rc=1 | pass (18 findings, 15 distinct); clippy rc=0, rustfmt rc=1, clippy rc=0, rustfmt rc=1, clippy rc=0, rustfmt rc=1 | green in final, no new failure | `private/{baseline,final}/frontend-lint.{cmd.json,stdout,stderr}` |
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

## Frontend lint

Each stage linted `frontend`, `vhost`, and `rust-vmm-xen` independently with clippy (`--cap-lints warn`) and rustfmt (`--check -- -l`).

- baseline: clippy rc=0, rustfmt rc=1, clippy rc=0, rustfmt rc=1, clippy rc=0, rustfmt rc=1; passed: True
- final: clippy rc=0, rustfmt rc=1, clippy rc=0, rustfmt rc=1, clippy rc=0, rustfmt rc=1; passed: True

| Finding | Baseline | Final |
|---|---|---|
| /src/frontend: src/device.rs: casting to the same type is unnecessary (`u32` -> `u32`): help: try: `xsh.read_int(&fe, "event-channel")?` | 1 | 0 |
| /src/frontend: src/device.rs: field `xec` is never read | 1 | 0 |
| /src/frontend: src/epoll.rs: useless use of `vec!`: help: you can use an array directly: `[EpollEvent::new(EventSet::empty(), 0); 1]` | 1 | 1 |
| /src/frontend: src/interrupt.rs: casting to the same type is unnecessary (`u32` -> `u32`): help: try: `self.dev.irq` | 1 | 0 |
| /src/frontend: src/interrupt.rs: casting to the same type is unnecessary (`u32` -> `u32`): help: try: `xen_int.dev.irq` | 1 | 0 |
| /src/frontend: src/mmio.rs: unused import: `desc::Descriptor` | 1 | 0 |
| /src/frontend: src/mmio.rs: use of deprecated type alias `virtio_queue::desc::Descriptor`: Descriptor has been deprecated. Please use RawDescriptor | 1 | 0 |
| /src/frontend: src/supported_devices.rs: not formatted | 1 | 1 |
| /src/frontend: src/xec.rs: not formatted | 1 | 1 |
| /src/frontend: src/xfm.rs: mutable borrow from immutable input(s) | 1 | 1 |
| /src/frontend: src/xfm.rs: not formatted | 1 | 1 |
| /src/frontend: src/xs.rs: redundant pattern matching, consider using `is_ok()`: help: try: `self.read_str(BACKEND_PATH, format!("{}/{}", fe_domid, dev_id).as_str()).is_ok()` | 1 | 0 |
| /src/frontend: src/xs.rs: unused import: `xenbus_state_XenbusStateConnected` | 1 | 0 |
| /src/rust-vmm-xen: xen-ioctls/src/xdm/types.rs: not formatted | 1 | 1 |
| /src/rust-vmm-xen: xen-ioctls/src/xdm/xdm.rs: not formatted | 1 | 1 |
| /src/rust-vmm-xen: xen-ioctls/src/xdm/xdm.rs: unused variable: `level` | 1 | 1 |
| /src/rust-vmm-xen: xen-ioctls/src/xfm/xfm.rs: this can be `std::io::Error::other(_)` | 1 | 1 |
| /src/rust-vmm-xen: xen-store/src/xs.rs: this can be `std::io::Error::other(_)` | 4 | 3 |
| /src/vhost: crates/vhost-user-frontend/src/device.rs: not formatted | 1 | 1 |
| /src/vhost: crates/vhost-user-frontend/src/generic.rs: not formatted | 1 | 1 |
| /src/vhost: crates/vhost-user-frontend/src/vhost_user/mod.rs: this can be `std::io::Error::other(_)` | 2 | 0 |
| /src/vhost: crates/vhost-user-frontend/src/vhost_user/vu_common_ctrl.rs: not formatted | 1 | 1 |
| /src/vhost: crates/vhost-user-frontend/src/vhost_user/vu_common_ctrl.rs: use of a fallible conversion when an infallible one could be used | 1 | 1 |
| /src/vhost: crates/vhost-user-frontend/src/vhost_user/vu_common_ctrl.rs: use of deprecated type alias `virtio_queue::desc::Descriptor`: Descriptor has been deprecated. Please use RawDescriptor | 2 | 2 |

## What this does not show

- Nothing here ran on Xen, in a qube, or on a physical GPU: S12 reruns the established build-host regression checks.
- The nine attachlab controls did not run and stay reported as non-blocking extra controls.
- A PASS means the six S12 checks held for these two stages and their pinned inputs.

## Receipt

[`receipt.tar.xz`](receipt.tar.xz) holds all 129 raw records under `S12/private/`, `s12-r10-SUMMARY.md`, and `NOT-IN-RECEIPT.txt`. [`receipt.SHA256SUMS`](receipt.SHA256SUMS) lists every member's SHA-256 digest.
