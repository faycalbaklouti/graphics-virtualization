# components/ - upstream patch series and build recipes

## OVERVIEW
One directory per change to an upstream project or per build recipe; each README gives the outcome, a results table, its limits and a "Source pins" table.
Own file: score 9 (65 files, 7 subdirectories, 109 ctags symbols); distinct domain: exports of upstream commits with their before/after proof, not code that runs from here.

## WHERE TO LOOK
| Directory | Upstream base | Contents | Proof |
|---|---|---|---|
| `xen-pvh-layout/` | Xen 4.19.6 + Qubes R4.3 libxl, tag `qubes-r4.3-base` `1e04cd7c` | patch; `builder/` (digest-pinned Fedora 41, `build.sh TREE NAME`); `test/` harness; `evidence/` | `test/ci.sh` exits 0 with `CI PASS`; `test/selftest.sh` rejects 14 fakes |
| `pvh-config/` | qubes-core-admin `afb19463` (`v4.3.51` for the override); Qubes libvirt 12.8.0-2 (qubes-core-libvirt `7f449469`) and 10.5.0-3 (tag `v10.5.0-3`, the R4.3.2 ISO) | template patch `0001`: `<video><model type="virtio"/>` only for a UUID-opted-in PVH qube; libvirt driver patch `0021` and its ISO variant `10.5.0-3/0020`; `lab/` (`xen-user.xml` override, test-hypervisor deployment); `verify/` | `bash verify/verify.sh WORKDIR` (about 45 min) -> `strict-summary.txt`; top-level `evidence/private-qvm-{no-capability,xenbus,xenbus-cleanup}.txt` |
| `xen-routing/` | QubesOS/xen-vhost-frontend `xenbus` `3c14c57b` | `--per-domain-sockets` patch | `upstream-baseline.log` (upstream gates), `patched-results.log` (tests) |
| `xen-events/` | same base as `xen-routing/` | 0001 event-channel notify from userspace; 0002 `--userspace-queue-notify`; 0003 bounds check of the guest-chosen queue; 0004 non-blocking read of the shared call eventfd | `results.log` (0001, 0002), `fixes-results.txt` (0003, 0004) |
| `virtgpu-host/` | QubesOS/qubes-virtgpu-host `b81683f9` | 3 patches applied by `Containerfile` (`git apply --check` first): optional backend channel, cross-domain-only build, guest memory kept mapped (0003, with `tests/guest_backing.rs`); the `native` profile builds and links a virglrenderer with only the DRM native contexts; lab scripts `qubes-virtgpu-selection`, `qubes-virtgpu-lab` | top-level `evidence/{optional-backend-channel,cross-domain-only-build,upstream-xen-build,selection-and-sockets,guest-memory-mapped-tests,native-only-virglrenderer}.txt` |
| `guest-kernel/` | valpackett/linux-qclaptops `d447dae5` on `next-20261127`; QubesOS/qubes-linux-kernel `3510738e` | `build.sh` (stages `image sources config kernel inventory`) runs `kbuild.sh` in a container; `bundle.sh` (`rpms bundle verify`) runs `kbundle.sh`; `guest.config` | top-level `evidence/guest-kernel-*.txt`, `evidence/private-guest-bundle.sha256`, `evidence/private-built-kernel-control.txt` |
| `gpu-selection/` | qubes-virtgpu-host `b81683f9`, rutabaga_gfx 0.1.85, virglrenderer 1.3.0 | README only: source finding, patch withdrawn | "Check it yourself" commands with their exact expected output |

## CONVENTIONS
- The Xen, libvirt and core-admin patches are `git format-patch` exports of commits on `fix/security-hardening` in build-host clones (`/srv/qubes-lab/runs/virtgpu.9xi0drYu/<dir>/src`), not pushed. Their READMEs pin each patch commit, the Xen-side ones also the patch SHA-256: a re-export updates them and re-runs the results.
- Patch subjects follow the upstream project (`tools/libxl:`, `device:`, `interrupt:`, `mmio:`, `templates:`, libvirt's `libxl:`; plain sentences for qubes-virtgpu-host), not this repo's `feat:`/`test:` style. The only trailer is `Co-authored-by`; whoever submits upstream adds their own DCO `Signed-off-by`.
- Every change is opt-in and leaves the default alone: a flag that defaults off, a default-on cargo feature, a template rule that fires only for a UUID-opted-in PVH qube, or the capability macro `LIBXL_HAVE_PVH_VIRTIO_MMIO` (libvirt translates the GPU only under it and refuses it otherwise). "Unchanged" is proven, not asserted (`xen-pvh-layout/evidence/compare.txt` identical sections; `apply-and-abi.txt` same 1193 symbols and SONAME).
- Proof shape: failing upstream baseline, passing patched run, and one-line breakages (mutants) that must each turn at least one test red or trip a sanitizer.
- State upstream's own gate failures and what could not be exercised: xen-vhost-frontend `3c14c57` already fails `-D warnings`, clippy `mut_from_ref` and rustfmt, and its binary exits before parsing arguments when Xen is absent. Unmodified Qubes libvirt fails 12 `syntax-check` rules, and GCC 14 `-Werror` trips on unchanged `viracpi.c`. "No new findings" then means compared lists, not a clean build.
- A component ships lean: patch, concise README, failing baseline, post-run results. Raw logs, scratch harnesses and mutation diffs go into one optional archive (`receipt.tar.xz`; `pvh-config/iso-release-logs.tar.xz`). `xen-pvh-layout/` and `pvh-config/` are the exceptions: their harnesses (`test/`, `verify/`) are in-tree.
- `xen-pvh-layout/test/*.sh` use `set -u` without `-e` because they read exit codes. `run.sh` returns 0 all checks pass, 1 checks failed, 2 build failed, 3 sanitizer stop; `expect.py` accepts only the outcome its caller names. Mutants (`test/mutants/*.json`) are applied by `apply_edits.py` to copies in `test/scratch/`, never to the committed tree.
- `guest-kernel/pins.env` and `bundle.env` are plain `KEY=VALUE` lines without spaces or quotes: `build.sh` and `bundle.sh` source them and pass them to podman as `--env-file`.

## ANTI-PATTERNS
- Never hand-edit a `.patch`: change the upstream checkout, rebuild, re-run, re-export, then update the README pins.
- Moving `LINUX_COMMIT` needs a matching `stack.txt` (`kbuild.sh` diffs it against `git rev-list LINUX_BASE..LINUX_COMMIT`) and `LINUX_FETCH_DEPTH`. `bundle-rpms.txt` must equal the closure dnf resolves for `BUNDLE_PACKAGES`.
- Never install the guest kernel on a host or in dom0, boot it as dom0, or make it a default kernel: it forces `CONFIG_XEN_VIRTIO_FORCE_GRANT`.
- `qubes-virtgpu-lab`: never remove stale sockets, adopt another instance or serve domain 0; it refuses an existing domain directory.
- Do not chain `qubes-virtgpu-selection` and `qubes-virtgpu-lab` automatically: a lifecycle hook must bind the selection to the running domain and stop the server before Xen reuses the ID.
- `lab.virtgpu` must stay `MODE:UUID` of that qube, UUID in lowercase; bare modes, other qubes' UUIDs and values copied into a disposable select nothing. A disposable can be opted in only between its creation and its first start.
- Do not attribute the Fedora 44 rerun of the combined frontend tree to the Fedora 41 handoff binary.
- Do not reintroduce the withdrawn `--gpu-device` pass-through until virglrenderer and rutabaga_gfx can fail instead of picking a GPU themselves.
- `xen-pvh-layout` results rows 2-5 come from the first `run.sh`, which always exited 0; keep them as captured. `test/ci.sh` is the gate.
- Never report pvh-config's strict suite as passing: `strict-summary.txt` holds 45 passes and six failed gates (exit 1) that upstream already fails.
- A libvirt driver module loads only into the libvirt version it was built from (the 12.8.0 build needs `LIBVIRT_PRIVATE_12.8.0`); the R4.3.2 ISO needs the `10.5.0-3/` patch. Pair the capability module only with the xen-pvh-layout libxenlight: next to the stock library it still loads (same ABI) and publishes the GPU without an address.
- Patched core-admin with unpatched libvirt starts an opted-in qube without a GPU and without an error: install the libvirt change first.
- `pvh-config/lab/` is for a separate ISO-installed test machine only: confirm which daemon maps `libvirt_driver_libxl.so` (there it was `virtxend`) before adding a drop-in, never replace an existing `xen-user.xml`, and remove the drop-in before any libvirt update.
- Qubes' default `nomodeset` stops `virtio_gpu` unless the kernel options add `virtio_gpu.modeset=1` (the guest-kernel bundle does) or the qube has `no-nomodeset 1`.
