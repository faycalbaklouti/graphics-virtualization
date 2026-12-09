# Run the virtio-GPU server of an opted-in qube while its domain exists

> **Superseded by [components/qubes-lending](../qubes-lending/README.md).** Its qubesd extension `ext/virtio_gpu` replaces this one: it also starts the XenStore filter and the frontend, and it binds the opt-in to the qube's UUID with the feature `virtio-gpu` instead of `lab.virtgpu`. The page below is kept unchanged as the record of the earlier, xen-hostmem-era extension.

[`0002-ext-virtgpu-run-the-virtio-GPU-server-of-an-opted-in.patch`](0002-ext-virtgpu-run-the-virtio-GPU-server-of-an-opted-in.patch) adds a qubesd extension to [qubes-core-admin](https://github.com/QubesOS/qubes-core-admin). It applies on top of the [template patch 0001](../pvh-config/0001-templates-add-a-virtio-GPU-only-for-an-explicitly-op.patch) and uses the same opt-in rule: a PVH qube whose own `lab.virtgpu` feature is `cross-domain:<its UUID>` or `native:<its UUID>`. Every other qube is left alone.

**What it does:**

- **Start.** When qubesd creates the domain of an opted-in qube, the domain is still paused. The extension first stops any server left over for that qube's UUID or for that domain ID, because Xen reuses domain IDs. It then starts `qubes-virtgpu-host` as a transient systemd unit, `qubes-virtgpu-<mode>-<domid>-<uuid>.service`. The unit listens on `/run/qubes-virtgpu/<domid>/gpu.sock0`, the socket that `xen-vhost-frontend --per-domain-sockets --socket-path /run/qubes-virtgpu` connects to for that domain. The start finishes only once the socket exists. If the server exits first or does not start, qubesd refuses to start the qube.
- **Stop.** When the domain stops, or its start fails, the extension stops that qube's server unit. This also happens if the opt-in was removed while the qube ran, or if qubesd restarted in between.
- **Sandbox.** Each server runs as its own dynamic user with no capabilities, no network and `NoNewPrivileges`. It can open no device except `/dev/xen/gntdev`, and it sees an empty `/run` apart from its own socket directory (mode 0700). Host-specific settings go into drop-ins for a unit name prefix. `qubes-virtgpu-.service.d` applies to every server, for example a group that may open the grant device. `qubes-virtgpu-native-.service.d` applies only to servers that may also use a render node.
- **Capsets.** `cross-domain` starts the server with `--capset cross-domain`. `native` starts it with `--capset cross-domain,drm`.

`lab.virtgpu` is a lab feature, not a supported Qubes interface. Nothing changes for a qube without it.

## Live results on the private R4.3.2 lab

[`qa/qubes/backend-lifecycle`](../../qa/qubes/backend-lifecycle) ran with these inputs:

- Xen `4.19.5-2`, `qubes-core-dom0` `4.3.51`, and dom0 kernel `6.18.51`.
- The lab toolstack from [pvh-config](../pvh-config/lab/README.md) and the staged guest kernel `7.4.0-rc4-next-20261127-virtgpu-guest`.
- The extension (`virtgpu.py` `4054da18...`) loaded into qubesd.
- The cross-domain-only server `be688bcf...` and one shared frontend: [routing 0001](../xen-routing/) plus [xen-events 0001 to 0006](../xen-events/), binary `24c886f3...`.

The harness never started a server itself. Every server below was started and stopped by qubesd through the extension, in response to plain `qvm-start`, `qvm-shutdown` and `qvm-kill`.

| Check | Result | Evidence |
|---|---|---|
| Opted-out disposable (the opt-in was set, then removed before the first start) | No server unit and no socket directory. libvirt emitted no video model, there was no XenBus GPU, and the guest saw 0 virtio GPUs | [run](../../evidence/private-backend-lifecycle.txt), stage 1 |
| Opted-in disposable, started with `qvm-start` only | The server listened 27.2 ms before qubesd unpaused the domain. It ran as a dynamic uid with `CapEff 0` and `NoNewPrivs 1`. Both XenBus ends reached state 4. In the guest, `virtio_gpu` bound one GPU and its render node returned capset mask `0x20` and the CROSS_DOMAIN caps | stage 2 |
| Software frame in the same opted-in qube, [run 3](../../evidence/private-backend-lifecycle-software-frame.txt) (the run 2 inputs plus this step) | In a mount namespace whose `/dev/dri` was empty, Mesa reported `swrast` and `llvmpipe (LLVM 22.1.8, 256 bits)`. It drew the 2-pixel image `ff0000ff 00ff00ff`, and [a checker outside the lab](../../qa/qubes/verify_software_frame.py) matched all 8 bytes ([verdict](../../evidence/private-backend-lifecycle-software-frame-verify.json)). The GPU stayed attached to the qube, but this process could not open it. Runs 2 and 3 gave the same results in all five stages | stage 2 |
| `qvm-shutdown`, a second `qvm-start` (new domain ID), then `qvm-kill` after the opt-in was removed while the qube ran | After each stop: no server unit, no socket directory, no XenStore entries for the domain, and the frontend still running. The second start got a new server for the new ID | stage 3 |
| `native` opt-in on a host whose server offers only CROSS_DOMAIN | `qvm-start` refused with `Failed to start the virtio-GPU server`. No domain, no unit and no socket directory were left | stage 4 |
| Cross-domain opt-in again, same qube, same frontend process | It started and enumerated the GPU as in stage 2, then stopped cleanly | stage 5 |
| Cleanup | All test qubes, units, files, the group, the device ACL and the extension were removed, and qubesd was restarted without the extension | `VERIFIED_LIFECYCLE_CLEANUP` |

**The first live run failed, and that found two frontend bugs.** In [run 1](../../evidence/private-backend-lifecycle-run1.txt), with a frontend built from routing 0001 and xen-events 0001 to 0004, stage 3 stopped with `XenStore /local/domain/0/backend/virtio/31 left behind`. The frontend handles a device removal only after the toolstack has deleted the backend directory, and it then wrote `state = 6` into that directory, which created it again. [Patch 0005](../xen-events/0005-device-Do-not-recreate-the-backend-directory-on-remo.patch) stops writing that key. Reading the same code showed a second bug. If a device never finished setting up, its removal makes the frontend panic while it holds the lock on all guests, and every later device then fails until the daemon restarts. [Patch 0006](../xen-events/0006-frontend-Do-not-panic-on-a-device-that-was-never-set.patch) fixes that. Run 2 reached this case in stage 4: the setup thread for the refused domain 35 failed, as before, and stage 5 then attached a GPU through the same frontend process ([frontend journal](../../evidence/private-backend-lifecycle-journal.txt)). With 0006 the frontend logs nothing when it ignores such a removal, so the run does not show that the removal of domain 35 reached it.

## Offline results (build host, no Xen)

The checks ran in the pinned Fedora 41 core-admin test image, with `--network=none` and `QUBES_TEST_SKIP_DEP=1` ([summary](offline-results.txt)).

| Check | Result |
|---|---|
| The 10 new tests in `qubes/tests/ext_virtgpu.py` on the parent commit `19d66b3a`, without the extension | `FAILED (failures=8, errors=2)` |
| The same tests with the patch | `Ran 10 tests ... OK` |
| 18 one-line breakages of `virtgpu.py`, among them: no PVH check, any mode accepted, the server run as root or on the host, devices opened, a wide bind, no stale-server stop, no ready wait, start or stop errors ignored | each one fails 1 to 4 of the 10 tests |
| Whole core-admin suite, before and after | before: 1177 tests, `failures=5, errors=17, skipped=126`; after: 1187 tests with the same numbers. The same 22 tests fail in both runs, and none of them is about this change. They are storage pools that need device-mapper or btrfs, `rpc_import` and `api_admin` `test_notes_set`. The 10 new tests pass in the full run |
| `black -l80 --check`, pylint on the two new files | unchanged; 10.00/10 |

## What this does not show

- **No drawing through the device.** The guest only queried the capset. The software frame was drawn on the guest's CPU, without the device, and shows only that llvmpipe works in an opted-in qube. Frames through this device are a separate harness ([qa/xen-frame](../../qa/xen-frame/README.md)), in which the server is still started by hand.
- **The frontend is still started by hand.** One shared `xen-vhost-frontend` served every domain. Starting it as a system service belongs to its packaging, which this patch does not change.
- **libxl still waits 10 s for each opted-in domain's device to close.** Every stop of an opted-in domain logged `unable to remove device with path /local/domain/0/backend/virtio/<domid>/0 - rc -9`. The guest kernel also logged `timeout closing device` while it shut down. This happens with and without patch 0005: the frontend never answers the XenBus close handshake (`Closing` to `Closed`). libxl then forces the removal and deletes the backend directory itself. Only after that does the frontend remove the device, and the extension stops the server.
- **Native contexts were not run.** The native opt-in was refused on purpose, because this host's server was built without the DRM capset. No server with native contexts ran here, and there was no GPU.
- **Not tested:** two opted-in qubes at the same time, a server that crashes while its qube runs (the qube keeps running without a working GPU), qubesd being killed while a server runs, and an updated Qubes installation. The lab is at the R4.3.2 ISO baseline.
- **Never submitted upstream.** Whoever submits this adds their own DCO `Signed-off-by`.

## Source pins

| | |
|---|---|
| qubes-core-admin | `afb194637fe579a7dd7802dd99d2202230ebbac5` (`main`, read again on 2026-12-04); template patch commit `19d66b3ac0082278d570f7cb266816ceb3bd85a7` |
| Patch commit | `43a049ad429399a11b76580da8b8c02067817bc3` on branch `fix/security-hardening` of the build-host clone `/srv/qubes-lab/runs/virtgpu.9xi0drYu/gpu-lifecycle/src`, not pushed |
| Patch SHA-256 | `4a40ce04020724041d72f0cdc2265710597e5d5784f0b6a5612437258b60cdb8` |
| Test image | `localhost/pvh-config-verify:verify-run-1` (Fedora 41, image `3fddc8f8f02f`) with qubes-core-qrexec `662cbf08f7433633470d34b5cd05676b035c609f` |
| Live inputs | manifest `66062f86...`; `ext/virtgpu.py` `4054da18...`, server `be688bcf...`, frontend `24c886f3...` (Fedora 41, rustc 1.91.1, `--locked --release`, stripped) |

[`receipt.tar.xz`](receipt.tar.xz) is optional and not needed for review. It holds the offline and mutant scripts and logs, the scripts and logs for frontend patches 0005 and 0006, both live logs, and the command that collected the journal excerpts.
