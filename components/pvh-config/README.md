# From a qube's GPU opt-in to a libxl virtio device

**Outcome:** the core-admin template adds `<video><model type="virtio"/></video>` only to a PVH qube whose own `lab.virtgpu` feature names that qube's UUID. Libvirt translates the element into a virtio-mmio GPU if built with the `LIBXL_HAVE_PVH_VIRTIO_MMIO` macro from [xen-pvh-layout](../xen-pvh-layout/README.md). The resulting module must be paired with that libxl at runtime. **Live negative control:** the [ISO-matched module built without the capability](../../evidence/private-qvm-no-capability.txt) refused the opted-in disposable with the intended error. The same disposable started after revocation and saw zero virtio GPUs.

## What an administrator sees

| Installed | An opted-in PVH qube |
|---|---|
| Neither patch | No `<video>` element. Nothing changes. |
| core-admin patched, libvirt unpatched | libvirt ignores `<video>` for PVH: the qube starts **without a GPU and without an error**. Install the libvirt change first. |
| Both patched; libvirt **built without** the libxl capability macro | The translation refuses the opted-in configuration: `unsupported configuration: virtio video for PVH domains requires libxl support for virtio-mmio devices in PVH domains`. |
| Both patched; libvirt built with the capability, **paired at runtime with the patched libxenlight** | [Real `qvm-start` on the private ISO lab](../../evidence/private-qvm-xenbus.txt) produced `virtio,device16`, transport `mmio`, `grant_usage=1`, and a 4 KiB MMIO page; the running guest saw the `virtio-mmio-0` XenBus node. No GPU server ran. |

The tested HVM, PV, and non-opted-in PVH examples produced unchanged libvirt XML. This is a configuration comparison, not a rendering test.

The opt-in is a lab feature, not a Qubes interface. It must name the qube's own UUID:

```sh
qvm-features gpu-test lab.virtgpu "cross-domain:$(qvm-prefs gpu-test uuid)"   # or native:<uuid>
```

A disposable copies all features of its disposable template when it is created, so a value that names the template does not select the disposable. To select a disposable, set its own UUID after it is created and before it starts. A bare `cross-domain` or `native`, a value set only on the template a qube is based on, another qube's UUID, or an uppercase UUID selects nothing. The mode does not change the XML: the backend launcher chooses the GPU capabilities.

## Files

| File | Applies to | Content |
|---|---|---|
| [`0001-templates-add-a-virtio-GPU-only-for-an-explicitly-op.patch`](0001-templates-add-a-virtio-GPU-only-for-an-explicitly-op.patch) | qubes-core-admin `main` `afb19463` | 9 template lines, 2 tests |
| [`0021-libxl-add-a-virtio-GPU-to-PVH-domains.patch`](0021-libxl-add-a-virtio-GPU-to-PVH-domains.patch) | Qubes libvirt 12.8.0-2 (qubes-core-libvirt `main`); add as `Patch0021` | 65 driver lines, test harness, 5 test inputs |
| [`10.5.0-3/0020-libxl-add-a-virtio-GPU-to-PVH-domains.patch`](10.5.0-3/0020-libxl-add-a-virtio-GPU-to-PVH-domains.patch) | Qubes libvirt 10.5.0-3 (tag `v10.5.0-3`, the R4.3.2 ISO); add as `Patch0020` | The same change. libvirt 10.5.0 has no virtio VGA or EDID setting, so those two checks and that test are left out. |
| [`lab/xen-user.xml`](lab/xen-user.xml) | core-admin 4.3.51 (the ISO), unpatched | The template rule as a Qubes user template override |
| [`lab/README.md`](lab/README.md) | An independent test hypervisor | Driver module for the ISO's libvirt 10.5.0-3, its provenance, and a scoped, reversible deployment |
| [`verify/`](verify/) | Build host | Source and verification scripts; no live test host is needed for these checks |
| [`iso-release-logs.tar.xz`](iso-release-logs.tar.xz) | Optional evidence | Eight original compile/link and test logs from the corrected 10.5.0 before/after comparison (capability present and absent) |

## Results

The builds and tests ran on AWS in Fedora 41 containers. The ISO release-flag test and the `-Werror`/sanitizer tests are different observations. "Capability" means libxl.h from xen-pvh-layout (SHA-256 `f50c995d…`), which differs from the signed Qubes `xen-devel` 4.19.6-6 header only by the new macro.

| Check | Before the change | After the change |
|---|---|---|
| core-admin: complete rendered XML for 8 `lab.virtgpu` values on a PVH qube, the same qube as HVM and PV, and a real disposable created from an opted-in disposable template | The 2 values naming the qube's own UUID and the disposable's own opt-in fail; the other cases pass | All pass. The `qubesvm` and `dispvm` test modules: 140 tests OK, 7 skipped (138 before the patch) |
| core-admin: 4 deliberately wrong templates (template value inherited, bare mode accepted, UUID ignored, any virtualization mode) | - | Each one fails 1 to 5 cases. Recorded on the build host only; not in `strict-summary.txt` or this repository |
| core-admin: `black -l80`, pylint on the changed test files | No findings | No findings. Recorded on the build host only |
| libvirt 12.8.0-2 with the capability: the XML that the patched template renders for an opted-in qube; virtio VGA; 2 heads; 2 virtio GPUs | No virtio device in the libxl JSON; the other three are accepted | The JSON equals the unpatched output plus one `virtios` entry. All three are refused. 22 of 22 cases as expected |
| libvirt 12.8.0-2, stock header | The GPU and the 2 GPUs are accepted, and the GPU is dropped | Both refused, with distinct errors |
| libvirt 10.5.0-3, **Qubes RPM compiler flags**, both headers | Freshly relinked XML-to-libxl tests fail (exit 1); the opt-in is ignored or an unsupported configuration is accepted | Freshly relinked tests pass (exit 0), including the three Xen test programs. No sanitizers were enabled by this RPM configuration. |
| libvirt 12.8.0, strict sanitizer build | The three test programs exit unsuccessfully with XML parser leak reports | The leak reports remain. Individual functional case results are not a passing sanitizer run. |
| libvirt `syntax-check` | 12 rules fail on the unmodified Qubes tree | The same 12 by count. Only the unmodified run kept the rule names; none of them is about a changed file. Recorded on the build host only |
| core-admin 4.3.51 with `lab/xen-user.xml` | Without the override, the 3 opt-in cases fail | All pass |
| libxl module rebuilt for the ISO's libvirt 10.5.0-3, loaded by the official `libvirtd` 10.5.0-3 | The 12.8.0 module does not load: it needs `LIBVIRT_PRIVATE_12.8.0` | Both variants load and register, exactly like Qubes' own module |

**Where upstream itself fails a gate**, before any change:

The [final strict workflow summary](strict-summary.txt) reports 45 passing comparisons and **six failed gates** (exit 1). Four are the 10.5.0 strict builds, before and after, with and without the capability. Two are the 12.8.0 post-patch sanitizer suites, with unchanged baseline leaks. Do not report the whole suite as passing.

- The recorded 12.8.0 sanitizer suites failed; runs with leak detection disabled are not acceptance evidence.
- In the strict 10.5.0 sanitizer configuration, GCC 14 treats an inlining warning in unchanged `src/util/viracpi.c` as an error. The verification script leaves that warning enabled. Passing tests using the official package flags do not fix that compiler failure.
- libvirt `syntax-check` fails 12 rules on the unmodified Qubes tree.

**What could not be exercised:** the rebuilt module ran inside the real `libvirtd`, but without Xen its driver switched itself off. No domain was created.

## How the pieces connect

| Step | Contract |
|---|---|
| core-admin to libvirt | Standard libvirt XML, `<video><model type="virtio"/></video>`. No new XML. |
| libvirt to libxl | One `libxl_device_virtio` appended to `d_config->virtios`: `type` `virtio,device16`, `transport` MMIO, `grant_usage` true, backend dom0, device ID left to libxl. Compiled only `#ifdef LIBXL_HAVE_PVH_VIRTIO_MMIO`, otherwise refused. Refused in every case: a second virtio GPU, more than one head, and any memory, acceleration, resolution, blob, EDID, virtio VGA, `<driver>` or address setting. Exception: the 10.5.0-3 variant does not refuse Qubes' GVT-g attributes (`low_gm_sz`, `high_gm_sz`, `fence_sz`) on this element. libxl uses them only for HVM guests, so a PVH qube ignores them, but they are accepted silently. No device model, VGA adapter, framebuffer or scanout is configured. |
| libxl to XenStore and the guest | xen-pvh-layout: one page below 4 GiB, reserved in the guest's memory map, published as `base` and `size`; the guest's frontend directory is `device/virtio-mmio/<devid>`. The domain build fails if no page is free. |
| XenStore to the backend | xen-vhost-frontend `3c14c57` matches `type` against `virtio,device<decimal ID>`, so the GPU (ID 16) is `virtio,device16`. |

## Limitations and open items

1. **`nomodeset` stops the guest driver.** Qubes' default kernel options contain `nomodeset`. In the pinned guest kernel (`d447dae5`, `drivers/gpu/drm/virtio/virtgpu_drv.c` lines 74 to 80), `virtio_gpu_probe()` returns `-EINVAL` when `nomodeset` is set and `virtio_gpu.modeset` is not. An opted-in qube would get the device, but its driver would not bind. The existing feature avoids this: `qvm-features <qube> no-nomodeset 1`. core-admin removes `nomodeset` automatically only for PCI display devices. Extending that rule to this opt-in would change user-visible behavior, so it was not done here. Found by reading the source; not run.
2. **`grant_usage` is not enforced on x86.** It is written to XenStore as `1`, but neither the guest nor xen-vhost-frontend reads it there. Grant-only access depends on `CONFIG_XEN_VIRTIO_FORCE_GRANT=y` in the guest kernel and on running xen-vhost-frontend without `--foreign-mapping`.
3. **The backend is always dom0.** libvirt's `<video>` has no backend-domain setting, and a guest that forces grants grants to dom0 anyway.
4. **The device name follows the daemon.** The Xen manual and device trees write device IDs in hexadecimal (`virtio,device10` for the GPU). The daemon uses decimal. If it changes, libvirt must change with it.
5. **No capability report.** libvirt does not list virtio video in its domain capabilities, so core-admin cannot detect support. Unpatched libvirt drops the element silently (see the first table). A package dependency of core-admin on the patched libvirt would prevent that.
6. **Disposables** can be opted in only between their creation and their first start. A disposable that Qubes creates and starts in one step cannot get a GPU.
7. Other video types of PVH qubes are still ignored without an error, as before.
8. **Not demonstrated by these build-host tests:** a running qube with a virtio GPU or a rendered frame. These patches have not been submitted upstream.

**Retracted comparison:** an earlier 10.5.0 RPM-flags experiment reported a passing *pre-patch* case. Its relink failed because Fedora's linker specs require RPM metadata (including `RPM_ARCH`); the script then ran the old executable. That result is invalid. `verify/rpm-test-variants.sh` obtains the metadata from the actual spec, stops on any compile/link failure, and records separate before/after exit statuses in fresh logs.

## Reproduce

On a build host with rootless podman, from a checkout of this repository:

```sh
cd components/pvh-config
bash verify/verify.sh /srv/qubes-lab/runs/<new-directory>
```

It fetches and checks the sources below, compares the driver before and after the patch with both header variants, and rebuilds and load-tests the ISO-compatible module. The strict result remains **nonzero** if a compiler or sanitizer gate fails, even when the RPM-flags functional tests pass. It needs the `components/xen-pvh-layout` patch from this repository.

## Source pins

| | |
|---|---|
| qubes-core-admin | `afb194637fe579a7dd7802dd99d2202230ebbac5` (`main` on 2026-12-03); `v4.3.51` `1f407676892387a5113eec9dd663a945d395a223` for the override |
| qubes-core-qrexec | `662cbf08f7433633470d34b5cd05676b035c609f` (needed by core-admin's tests) |
| qubes-core-libvirt | `7f449469129cf52cea946e9bde23bd582232e9fd` (12.8.0-2, `main`); `6075db6be6e742790b767891ac7233937d904a87` (tag `v10.5.0-3`) |
| libvirt tarballs | 12.8.0 SHA-256 `0cd46a8f3a2b9b63c35c6e6f42a6c2989183ef3b3d1499ee92b4876db35e6fe9`; 10.5.0 SHA-256 `8e853a9c91c9029b9019cf5fdf2b5fea36d501d563e43254efc20e12c00557e8`; both signed by key `453B 6531 0595 5628 5547 1199 CA68 BE80 1008 4C9C` |
| Qubes Xen development files | `xen-devel` 4.19.6-6.fc41 from R4.3 `security-testing`, signed by the Qubes OS Release 4.3 Signing Key `F3FA 3F99 D628 1F7B 3A3E 5E87 1C3D 9B62 7F3F ADA4` |
| xen-pvh-layout patch | SHA-256 `65b4b9740fd3d9fb8317c02f7b398031c707314413952e8cd57066444ebbf9b5`; resulting libxl.h `f50c995dd06b3ab7f795bb07e859762f7139cf69bdc4bc3d578fc9d149e85a6e` |
| Build image | `registry.fedoraproject.org/fedora@sha256:893f7eeffce8e3e2bb2bc62786ba5603fb1e0bd6ba07091acb892266b95bafdf` (Fedora 41) |
| Patch commits | core-admin `19d66b3a`, libvirt 12.8.0 `a545ce71`, libvirt 10.5.0 `27172d30`, all on branch `fix/security-hardening` of the clones in `/srv/qubes-lab/runs/virtgpu.9xi0drYu/libvirt-config/src` |
