# Xen toolstack: a virtio-mmio device for x86 PVH guests

**Outcome:** this libxl patch reserves guest address space and writes the XenStore entries that the guest driver and the Xen vhost frontend read. The build-side tests below exercise Xen 4.19.6 + Qubes R4.3 tool libraries without a hypervisor. A separate [live paused-domain test](../../evidence/private-paused-layout.txt) checked the XenStore entries on private Xen 4.19.5-2. Neither test demonstrates an attached GPU in a running qube. [Who supplies the device list](#who-supplies-the-device-list) explains why libxl alone is not sufficient.

[Patch 0002](#patch-0002-a-shared-memory-window) adds a shared memory window to such a device, for [host-visible memory](../xen-hostmem/README.md).

[`staging/`](staging/README.md) is the version of both patches for upstream Xen staging, made for memory lending. After two independent reviews it also refuses save, migration and restore of such a guest, keeps clear of the guest's `iomem` ranges, checks the window against the guest's physical address width and reads device keys only from libxl's own copy. Its first patch fixes an upstream libxl bug. It has its own harness (477 checks, 58 mutants) and has not run on Xen.

## What the patch does

[`0001-tools-libxl-Set-up-virtio-mmio-devices-for-x86-PVH-g.patch`](0001-tools-libxl-Set-up-virtio-mmio-devices-for-x86-PVH-g.patch) changes libxl only. For each `virtio` entry with `transport=mmio` of an x86 PVH guest:

1. **Address space.** `domain_construct_memmap()` takes the first free 4 KiB page of the guest's MMIO hole below 4 GiB, `[0xFC000000, 4 GiB)`, where libxl already puts the ACPI tables, the local APIC and the special pages. It skips every entry already in the memory map (RAM, reserved device memory, the special pages, the ACPI tables), the local APIC page and earlier virtio pages, and adds the page to the guest's E820 map as `Reserved`. The same map goes to Xen (`XENMEM_set_memory_map`) and to the guest's PVH start information. If the hole is full, the domain build fails.
2. **XenStore.** The frontend and backend directories are separate:

   | Directory | Written by libxl | Read by |
   |---|---|---|
   | `/local/domain/<guest>/device/virtio-mmio/<devid>` (new) | `backend`, `backend-id`, `state` = 1. The guest owns it; the backend domain may read it. | The guest's xenbus driver `virtio_mmio_xenbus.c` binds the name `virtio-mmio`, then writes `event-channel` and its state here. The daemon reads both. |
   | `/local/domain/<backend>/backend/virtio/<guest>/<devid>` (as before) | `frontend`, `frontend-id`, `online`, `state` = 1, `type`, `transport`, `base`, **`size`** (new, `0x1000`), `irq` (as the caller set it; libvirt leaves it 0), `grant_usage` | xen-vhost-frontend watches `backend/virtio` and reads `state`, `frontend`, `type` and `base`. The guest reads `base` and `size`. |
   | `/libxl/<guest>/device/virtio_mmio/<devid>` | libxl's own record | libxl, for device IDs and removal |

3. **Interrupts.** None is allocated. For a PVH guest Xen emulates only the local APIC, with no IO-APIC or PIC to route a device interrupt, and `XEN_DMOP_set_irq_level` exists only on Arm. The guest allocates an event channel for the backend domain and publishes it in its frontend directory, and the daemon binds it. libxl writes the caller's `irq` unchanged, and nothing reads it.
4. **Capability.** `LIBXL_HAVE_PVH_VIRTIO_MMIO` in `libxl.h` tells callers such as libvirt that this exists. The generic `libxl_device_virtio` type is already in 4.19 for Arm and says nothing about x86.

Nothing changes for HVM, PV or Arm guests, for PVH guests without such a device, or for entries without `transport=mmio`. A PVH guest with both a `transport=mmio` entry and another virtio entry would get device IDs from two separate counters, so both could be 0 under `backend/virtio/<guest>/`. libxl 4.19 has only the `mmio` transport, and libvirt adds only the GPU, so this needs a hand-written configuration. The libxenlight ABI is unchanged.

**Limits.** x86 PVH and `transport=mmio` only. One page per device, always below 4 GiB, because the daemon reads `base` as a 32-bit number. The address depends on the size of the guest's ACPI tables, so read it from XenStore instead of assuming one: in the tests it was `0xfc007000`, or `0xfc006000` when the kernel needs its ACPI root pointer below 1 MiB. Several devices work (two were tested); the limits are the 128-entry E820 map and the free space in the hole. Saving, restoring or migrating such a guest is not handled, and libxl has no virtio hotplug.

## Results

| Check | Result | Evidence |
|---|---|---|
| Build Xen 4.19.6 + Qubes R4.3 tool libraries and `xl` with the Qubes R4.3 compiler flags, unpatched and patched (Fedora 41, 2 CPUs, 3 GiB) | Both build, no compiler warnings | [`evidence/build.txt`](evidence/build.txt) |
| Test the patched build: 15 memory-map and 5 XenStore scenarios, 197 checks | 197 pass | [`evidence/results-patched.txt`](evidence/results-patched.txt) |
| Same test against the unpatched build | 87 fail, all in the PVH virtio scenarios: no reserved page, frontend under `device/virtio`, `base` "0", no `size` | [`evidence/results-base.txt`](evidence/results-base.txt) |
| No device, transport unset, HVM, PV: 12 result sections, unpatched vs patched | Identical byte for byte | [`evidence/compare.txt`](evidence/compare.txt) |
| Seven one-line breakages of the patch | Each is caught: 3 to 24 checks fail, or AddressSanitizer reports a heap overflow when the new E820 entry is not counted | [`evidence/mutants.txt`](evidence/mutants.txt) |
| Exported libxenlight symbols and installed headers | Same 1193 symbols and SONAME `libxenlight.so.4.19`; the headers differ only by the new macro | [`evidence/apply-and-abi.txt`](evidence/apply-and-abi.txt) |
| Patch on upstream `stable-4.19` and `staging` | `git apply --check` succeeds; these branches were not built | [`evidence/apply-and-abi.txt`](evidence/apply-and-abi.txt) |
| `test/ci.sh`: the patched build must pass, the unpatched build must fail exactly the 11 PVH virtio scenarios, the comparison must hold and every mutant must be caught | Exit 0, `CI PASS` | [`evidence/ci-run.txt`](evidence/ci-run.txt) |
| `test/selftest.sh`: the CI checks against 4 real results and 14 fakes, including a failed build, missing logs, a missing section, fewer checks and an uncaught mutant | The 4 real results are accepted and the 14 fakes rejected, each for the stated reason | [`evidence/ci-selftest.txt`](evidence/ci-selftest.txt) |

Rows two to five come from the first version of the test scripts, whose `run.sh` always exited 0; they are kept as captured. `test/ci.sh` repeats those runs with callers that accept only a finished run with the expected outcome.

**How the test works.** [`test/pvh_virtio_test.c`](test/pvh_virtio_test.c) calls the compiled libxl: `libxl__arch_domain_finalise_hw_description()`, which builds the PVH ACPI tables and then calls `domain_construct_memmap()`, and `libxl__device_add()` with the virtio device type. The linker's `--wrap` replaces only the hypervisor calls (`xc_domain_getinfo_single`, `xc_domain_set_memory_map`, and the lookups of the kernel's ELF features) and the XenStore transport (`xs_read`, `xs_write`, ...) with in-memory stand-ins. The three changed libxl files and the test are built with AddressSanitizer and UndefinedBehaviorSanitizer, and the test with `-Wall -Wextra -Werror`. libxl's headers are included as system headers for the test only, because `libxl_internal.h` has unused parameters under `-Wextra`; libxl itself is not built with that flag.

The memory-map scenarios cover 2 GiB and 8 GiB guests, the ACPI root pointer above and below 1 MiB, and two devices. They also place reserved device memory over the first free pages, unaligned inside a page, up to the local APIC, up to the special pages, and over the whole hole. PVH guests normally have no reserved device memory; it is injected here to force each conflict. The XenStore checks compare libxl's entries with what the guest driver and the daemon read, according to their source code at the pins below.

**Not tested:**

- No Xen host or guest ran. No domain was created, and neither the daemon nor the guest driver was started.
- Arm was not built. The x86 part is in `libxl_x86.c` or under `#if defined(__i386__) || defined(__x86_64__)`, so Arm keeps the 4.19 behavior by construction.
- Upstream `stable-4.19` and `staging` were only checked with `git apply --check`.

## Patch 0002: a shared memory window

[`0002-tools-libxl-Give-x86-PVH-virtio-devices-a-shared-memory-window.patch`](0002-tools-libxl-Give-x86-PVH-virtio-devices-a-shared-memory-window.patch) applies on top of 0001. A `virtio` entry of an x86 PVH guest with `transport=mmio` may set `shm_size` (in `xl`: `shm_size=1G`), a multiple of 2 MiB. libxl then:

1. Takes guest address space above every entry of the guest's memory map, starting at a 1 GiB boundary. It refuses the domain with `ERROR_INVAL` if the map already ends above the last 1 GiB boundary of the 64-bit space, so no address can wrap.
2. Marks the window as reserved in the guest's memory map.
3. Writes its address and size as `shm_base` and `shm_size` to the device's backend directory, and reads them back from there.

With a `shm_size`, other x86 guest types and transports fail to build; Arm ignores it. `LIBXL_HAVE_DEVICE_VIRTIO_SHM` tells callers that the fields exist. Without `shm_size`, nothing changes.

| Check | Result | Evidence |
|---|---|---|
| `test/ci.sh` against 0001 + 0002 | `CI PASS`. 336 of 336 checks pass. The upstream base fails 170 of 336. 0001 alone fails 42 of 336, all in the 13 window scenarios. All 34 result sections without a window are identical between 0001 alone and 0001 + 0002, and the 12 without a PVH virtio device are identical to the base. All 22 mutants are caught, m8 to m22 being the window's | [`evidence/shm-ci-run.txt`](evidence/shm-ci-run.txt) |
| `test/selftest.sh` | `SELFTEST PASS` | [`evidence/shm-ci-selftest.txt`](evidence/shm-ci-selftest.txt) |
| The previous version of 0002 | Fails exactly the two scenarios its review found: a memory map that ends in the top 1 GiB of the address space put the window at address 0, on top of RAM, and the read-back returned no window. 4 of 336 checks fail | [`evidence/shm-before-fix.txt`](evidence/shm-before-fix.txt) |
| Live, with a port of 0002 to Debian's Xen 4.20 | XenStore had `shm_base` and `shm_size`, and the guest's memory map showed the window as reserved | [qa/xen-native](../../qa/xen-native/README.md) |

**Limits of 0002.** The window is not checked against the CPU's physical address width (the [staging series](staging/README.md) checks it). No libxl code lists virtio devices back today; 0001 records PVH devices under `virtio_mmio`, which such a list would also need to read. The 4.19.6 libxl with 0002 was built only as the harness builds it: the two changed files with the Qubes R4.3 flags. The live runs used the 4.20 port.

## Who supplies the device list

libxl sets up a virtio device only if its caller puts one in `libxl_domain_config.virtios`. In Qubes the caller is libvirt:

    qubesd -> templates/libvirt/xen.xml -> libvirt libxl driver -> libxl_domain_create_new()

No step fills that list today, so **this patch alone attaches nothing**:

- libvirt's libxl driver (`libxlBuildDomainConfig()` in `src/libxl/libxl_conf.c`, master on 2026-12-03) adds disks, network interfaces, framebuffers, PCI and USB devices and channels, but never `virtios`. The word "virtio" appears there only for memory balloon models.
- Qubes' libvirt package (qubes-core-libvirt `7f449469`, 20 patches) adds no virtio device either.
- qubes-core-admin's `templates/libvirt/xen.xml` (`2f4ebb5d`) has no such device.

To attach a GPU through Qubes, all of the following are needed, and none of them is in this patch. Other components of this lab work on steps 2 and 3; they are not covered or tested here.

1. qubes-vmm-xen carries this patch, so that the `libxl.h` libvirt is built against defines `LIBXL_HAVE_PVH_VIRTIO_MMIO`.
2. libvirt maps a domain XML device, for example a virtio video model with a `<backenddomain>`, to a `libxl_device_virtio` (`type`, `transport=mmio`, backend domain, `grant_usage`). It does so only under `#ifdef LIBXL_HAVE_PVH_VIRTIO_MMIO` and only for `xenpvh` guests.
3. qubes-core-admin emits that element only for a qube whose administrator opted in.
4. The backend domain runs xen-vhost-frontend and qubes-virtgpu-host for that qube, and the guest kernel has `CONFIG_VIRTIO_MMIO_XENBUS`, which exists only in the maintainer's development tree.

Outside Qubes' libvirt, `xl` already fills the list from a configuration file (`virtio = [ ... ]`, parsed in `tools/xl/xl_parse.c`).

## Notes on the daemon and guest (not changed here)

- **Device name.** xen-vhost-frontend 3c14c57 names devices `virtio,device` followed by the decimal device ID, so it knows a GPU as `virtio,device16`. The xl.cfg manual describes the ID in hexadecimal (`virtio,device10`). libxl passes the string through unchanged, so use `virtio,device16` with this daemon.
- **Region size.** The daemon forwards only the first 0x200 bytes of the 4 KiB page (`VIRTIO_MMIO_IO_SIZE`). That covers the virtio-mmio registers and the GPU configuration.
- **Grants.** The guest uses grants for virtio DMA only with `CONFIG_XEN_VIRTIO_FORCE_GRANT=y`, and then grants to dom0 whatever `backend-id` says (`xen_grant_init_backend_domid()`). A backend outside dom0 needs a guest change. Neither side reads libxl's `grant_usage` on x86.

## Reproduce

On the build host, in `/srv/qubes-lab/runs/virtgpu.9xi0drYu/pvh-layout` (the scripts use that path):

```sh
podman build --cpu-period=100000 --cpu-quota=200000 --memory=3g --memory-swap=3g \
    -t localhost/virtgpu9xi0-pvh-layout-fc41 builder
run="podman run --rm --network=none --cpus=2 --memory=3g --memory-swap=3g -v $PWD:$PWD"
$run localhost/virtgpu9xi0-pvh-layout-fc41 sh $PWD/builder/build.sh src-base base
$run localhost/virtgpu9xi0-pvh-layout-fc41 sh $PWD/builder/build.sh src-0001 0001
$run localhost/virtgpu9xi0-pvh-layout-fc41 sh $PWD/builder/build.sh src patched
$run --cap-add=SYS_PTRACE localhost/virtgpu9xi0-pvh-layout-fc41 sh $PWD/test/ci.sh
$run --cap-add=SYS_PTRACE localhost/virtgpu9xi0-pvh-layout-fc41 sh $PWD/test/selftest.sh
```

`src` is the patched clone with 0001 and 0002, `src-0001` a worktree at the 0001 commit, and `src-base` a worktree at `qubes-r4.3-base`. `build.sh` configures and builds each tree, which `test/run.sh` needs before it can build the harness against it. The 0002 results above came from this layout with `shm-lab/src` as `src` and the earlier `src` as `src-0001`, both mounted read-only.

- `test/run.sh TREE NAME` builds the harness against one tree and runs it, writing to `test/out-NAME`. It exits 0 if every check passed, 1 if checks failed, 2 if the build failed (see `build.log`) and 3 if a sanitizer stopped the run.
- `test/expect.py` accepts a run only if it finished with the expected outcome. A failed build, a missing log or an unexpected sanitizer report is never accepted.
- `test/compare.py` requires every scenario in both runs, the same number of checks for each, and identical unchanged sections.
- `test/mutate.sh` applies each `test/mutants/*.json` with `test/apply_edits.py` to scratch copies under `test/scratch/`, leaving the committed tree unmodified, and lists the outcome each mutant must produce.
- `test/ci.sh` combines all of these and exits 0 only if every step holds. Its outputs are `test/out-ci-*`.
- `test/selftest.sh` runs after `ci.sh` and shows that the checks reject fakes.

`--cap-add=SYS_PTRACE` lets LeakSanitizer run inside the container.

## Source pins

| | |
|---|---|
| Xen base | `1e04cd7ccb8bca71a2567819dd846018e61970b5`, tag `qubes-r4.3-base` "Xen 4.19.6 with Qubes R4.3 patches" (qubes-vmm-xen 4.19.6-6), cloned from `/srv/qubes-lab/tcb/xen-4.19`, which was not modified |
| Patch commit | `efbf600eb6b425d2b1b3842ef4af94f80dd1c989`, branch `fix/security-hardening` of `/srv/qubes-lab/runs/virtgpu.9xi0drYu/pvh-layout/src`, not pushed |
| Patch SHA-256 | `65b4b9740fd3d9fb8317c02f7b398031c707314413952e8cd57066444ebbf9b5` |
| Patch 0002 | Commit `608ce06d8a8606639e87284b93c1fdaecc659d6e` on 0001, branch `fix/security-hardening` of `/srv/qubes-lab/runs/virtgpu.9xi0drYu/pvh-layout/shm-lab/src`, not pushed. SHA-256 `eb20dd3ede429d59822423680c0d77ae233577d36281b51b6fe136e0df6144e8`. Its port to Debian's Xen 4.20 (`4.20.4+63-g7abfd2bce2`) is commit `aca0b1bbd58c30f97d5f67a9cb539a57cdc25ecb`, patch SHA-256 `eac1d197a26e637109f0d9ff73c0f8c8f93c956fe1659e143eb437dc151166c7`, built as `libxenlight.so.4.20.0` `61acaca539663f73...` |
| Patched `libxl.h` SHA-256 | `f50c995dd06b3ab7f795bb07e859762f7139cf69bdc4bc3d578fc9d149e85a6e` (the header a libvirt build would compile against; stock Qubes 4.19.6 is `2546fafd...`) |
| Upstream checked | `stable-4.19` `b359f28d3d42`, `staging` `d1c9dda4eb59` |
| Guest driver | [valpackett/linux-qclaptops `d447dae5`](https://github.com/valpackett/linux-qclaptops/tree/d447dae5dbb4ef57367fc843dbd6a6ac09d78db6) `drivers/virtio/virtio_mmio_xenbus.c` (from `0afa5730` "virtio-mmio: add xenbus probing") |
| Daemon | [QubesOS/xen-vhost-frontend `3c14c57`](https://github.com/QubesOS/xen-vhost-frontend/tree/3c14c57b16212d9c722d40b24cc9ad788ed2be03) `src/xs.rs`, `src/device.rs`, `src/supported_devices.rs` |
| libvirt / Qubes | libvirt master `src/libxl/libxl_conf.c` (2026-12-03), qubes-core-libvirt `7f449469`, qubes-core-admin `2f4ebb5d` |
| Toolchain | Fedora 41 (`fedora@sha256:893f7eef...`), gcc 14.3.1, glibc 2.40 |

The patched libraries and `xl` are kept temporarily on the build host under `pvh-layout/artifact`, with `BUILD-INFO.txt` and `SHA256SUMS`; the hashes are in [`evidence/build.txt`](evidence/build.txt). [`evidence/receipt.tar.xz`](evidence/receipt.tar.xz) holds the raw build and test logs; it is not needed for review. The patch has not been submitted upstream.
