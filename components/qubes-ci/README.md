# qubes-ci: CI-only fake virtio-GPU backend and its tests

CI ONLY. This directory builds `qubes-virtgpu-ci-llvmpipe`, the fake, llvmpipe-backed virtio-GPU backend that [Qubes issue 8554](https://github.com/QubesOS/qubes-issues/issues/8554) asks for, and the tests that use it for [Qubes issue 8968](https://github.com/QubesOS/qubes-issues/issues/8968). Never install the package on a machine that anyone uses, and never put it on an installation image or in the testing repository.

## What the package is

The package replaces the three units that qubesd's `qubes.ext.virtio_gpu` starts for an opted-in qube, so an unchanged lab dom0 (Xen, libvirt and `qubes-core-dom0` with the virtio-GPU patches) serves its qubes from it:

| Unit | In `qubes-virtgpu-dom0` | In this package |
|---|---|---|
| `qubes-virtgpu-xenstore@<xid>` | XenStore filter of the sandboxed frontend | checks that domain `<xid>` is the qube qubesd recorded |
| `qubes-virtgpu-host@<xid>` | native-context server on the GPU's render node | the `ci-virgl` server: only the legacy virgl capset, drawn by dom0's llvmpipe, no device node of a GPU reachable |
| `xen-vhost-frontend@<xid>` | memory-lending frontend | the frontend that served the `ci-virgl` frame in the private Xen lab (xenbus `3c14c57b` + `xen-routing` 0001 + `xen-events` 0001-0006), with `frontend/0001` from this directory |

qubesd starts the units on `domain-spawn`, after libxl wrote the qube's virtio device to XenStore, and the lab frontend's XenStore watch reports only devices written after the watch is set. So `frontend/0001` adds `--domid`, which the unit passes: the frontend then serves only that domain, also sets up the devices already in its backend directory, and sets up each device once. It also initializes `env_logger`, so the unit's `RUST_LOG=info` shows the vhost crates' log.

Both binaries are built from source by `build.sh`. The server comes from [`components/virtgpu-host`](../virtgpu-host/README.md) with `PROFILE=ci-virgl` (patches 0001-0004 on `b81683f9`), whose build runs `tests/ci_virgl.rs`: a virgl clear through the real queue handler, read back into guest pages, all 8 bytes compared, on llvmpipe.

The package's guards follow from what a virgl context does: it hands the guest's OpenGL command stream to virglrenderer's OpenGL renderer in dom0, and llvmpipe needs writable and executable memory.

- `%pre` refuses the installation unless `/etc/qubes-virtgpu-ci/ci-machine` exists, and every unit has the same condition.
- It conflicts with `qubes-virtgpu-dom0`, so a machine has one backend or the other.
- It is unsigned on purpose: no machine that trusts the lab key accepts it. CI checks it by SHA-256.
- The server runs as a dynamic user without capabilities, network or a GPU device. `DevicePolicy=closed` allows `/dev/xen/gntdev` and, for the root check before it, `/dev/xen/xenbus`, which the server cannot open (0660, root and group `qubes`). Its private virglrenderer is neither provided nor required by any other package.
- Stopping any one of the three units stops the other two, and so does the death of the frontend. systemd applies `PropagatesStopTo=` only to the unit whose stop was asked for, not to one that another unit's stop pulls in, so each unit names the units it must stop.

## Tests

| File | What it is |
|---|---|
| `qubes_tests_integ_virtio_gpu.py` | `qubes.tests.integ.virtio_gpu` (installed by the package), `SystemTestCase` per template: opted-in qube gets the device and its three units, control qube gets none, only the qube's own lowercase UUID selects it, HVM and `gpu-blocked` qubes get none, an unnamed PVH disposable of an opted-in disposable template inherits it while named and HVM disposables don't, a pixel-exact virgl draw on dom0's llvmpipe with a CPU control and no DRM device opened by the server, and nothing left after shutdown or kill |
| `openqa_virtio_gpu.pm` | openQA module in the style of `openqa-tests-qubesos`: installs the package from `VIRTGPU_CI_RPM_URL` (checked against `VIRTGPU_CI_RPM_SHA256`) and runs the integration tests with qubesd stopped, as upstream's `run-tests` does. The download goes through `curl_via_netvm`, whose `curl()` hands the URL unquoted to a shell in sys-net, so the URL may hold only `A-Z a-z 0-9 . _ : / = , + % -` |
| `run-nested-ci-llvmpipe.sh`, `nested-ci-driver.py` | hands-free run in a nested Qubes R4.3.2 on a KVM host: boots an overlay of an installed testing-ISO image, installs the package from a read-only payload disk, runs the integration tests and brings the logs back |
| `tests/test-ci-check.sh`, `tests/test-nested-runner.sh` | the unit check script, and the runner's control flow and the step scripts it sends to dom0, with TEST DOUBLES for `xenstore-read`, `setfacl`, `qemu-img` and `qemu-system-x86_64` |
| `tests/test-frontend-xenstore.sh` (`fake-xenstored.py`) | the package's frontend binary, run as its unit's `ExecStart` for domain 7 in a Fedora 41 container, against a TEST DOUBLE of xenstored on the XenStore socket: which devices it sets up. Without Xen it fails where it starts to set up the guest, so a device counts as set up when its setup thread got that far |
| `tests/test-openqa-module.sh` | the openQA module's commands and verdict for good and hostile variables, with TEST DOUBLES of `testapi`, `networking` and `installedtest`; the download and checksum commands also run in bash behind a copy of upstream's `curl()` wrapper, with a `qvm-run` TEST DOUBLE that runs the sys-net side through `sh` |
| `tests/test-units-systemd.sh` (`units-inner.sh`, `fake-xenstore-cuse.py`) | the package's units under a real systemd (Fedora 41, rootful podman, so the device cgroup is enforced), with CUSE TEST DOUBLES of `/dev/xen/xenbus` and `/dev/xen/gntdev`, then line mutants of the units and the check; needs root and `/dev/cuse` |

## Build

    bash components/qubes-ci/build.sh REPO WORK all    # on the build host, rootless podman

## Results (build host, containers only)

| Check | Result |
|---|---|
| CI server rebuilt from this repository's Containerfile (`PROFILE=ci-virgl`, Fedora 41) | byte-identical to the server that drew the frame in the private Xen lab: `93d885bd…`, library `484106d4…`; 17 server tests pass, among them `a_virgl_clear_reaches_the_guest_backing` on llvmpipe |
| Frontend (`3c14c57b` + 8 patches) | 10 tests pass |
| RPM checks (`build.sh rpm`) | payload byte-identical to the build; the private library neither provided nor required; conflicts with `qubes-virtgpu-dom0`; summary `CI ONLY:`; unsigned; built with the OpenGL renderer; refused without the CI marker; with it, group created and `systemd-analyze verify` of the 3 units rc 0; erase rc 0 |
| `tests/test-ci-check.sh` | 16 of 16 |
| `tests/test-frontend-xenstore.sh` | 4 of 4: a device written before the frontend started is set up, as is one written after; another domain's device is left alone; a device whose directory is written again is set up once. The package without `frontend/0001` (1.0-1) passes 1 of 4: it sets up only a device written after it started, as in the private lab, never the one that was there first, and it also sets up another domain's device |
| `tests/test-nested-runner.sh` | 17 of 17 |
| `tests/test-openqa-module.sh` | 34 of 34 |
| `tests/test-units-systemd.sh` (systemd 256.17) | 16 of 16: the two controls (the device cgroup denies the stand-in without `DeviceAllow=`; with the xenstored socket hidden, `xenstore-read` reads XenStore through `/dev/xen/xenbus`), 9 unit cases, and 5 mutants each killed by its case. Round 1's package passed 4 of the 12 checks of that time: its server unit failed with "qubesd recorded no GPU instance for domain 7" |
| `qubes.tests.integ.virtio_gpu` against core-admin v4.3.53 with the lab's extension | loads; 18 tests (9 per template, 2 templates) skip outside dom0; `core-admin/0001-...patch` adds it to upstream's test list |

## Not shown yet

- A nested run of the package without `frontend/0001` installed it and ran the 9 tests for `fedora-44-gpu`: the 5 tests of qubes without the device passed, and the 4 that need the device failed, because the frontend never set up the qube's device. No nested run with `frontend/0001` exists yet.
- The systemd test stands in for Xen with CUSE devices. A real XenStore, and the server's real use of the grant device, are not exercised there.
- The CI server predates the memory-lending server of `qubes-virtgpu-dom0`. This package proves the device path, the opt-in rules and the lifecycle with llvmpipe; it does not exercise native contexts, memory lending or a GPU.
- Nothing here is wired into Qubes' own openQA.
