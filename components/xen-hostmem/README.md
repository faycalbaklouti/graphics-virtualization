# Host-visible memory for virtio on Xen: the "Map" primitive

> **Superseded by memory lending.** This pinned, non-revocable mapping stack is superseded by memory lending, and it is the class of change that the Xen and Qubes maintainers will not take. Memory lending replaces it: [xen-lending](../xen-lending/README.md) in the hypervisor, [privcmd-lending](../privcmd-lending/README.md) in the dom0 kernel, [transport-lending](../transport-lending/README.md) in the frontend and the GPU server, and [qubes-lending](../qubes-lending/README.md) in Qubes. The page below is kept unchanged as the record of the earlier stack.

This component lets a virtio backend in dom0 map its own buffers into a guest under Xen and take them back. The Qubes maintainers list this as the first Xen primitive that GPU virtualization is missing ("Map" and "Revoke" in [Demi Marie Obenour's xen-devel message](https://www.mail-archive.com/xen-devel@lists.xenproject.org/msg184083.html)).

**Outcome:** with these patches, a guest's Mesa native context drew a frame on a real AMD GPU through the Qubes virtio-GPU device under Xen 4.20 (Debian, not Qubes). A checker outside the guest found 0 of 32,768 pixels different and 3 GPU command submissions accepted by the host ([qa/xen-native](../../qa/xen-native/README.md)). Without host-visible memory, the same guest stopped at its first buffer and fell back to software rendering.

## The patches

| Piece | Upstream base | Patch | What it changes |
|---|---|---|---|
| Xen hypervisor | Debian's Xen 4.20 source, `4.20.4+63-g7abfd2bce2-0+deb13u1` | [`xen/0001`](xen/0001-x86-p2m-let-a-domain-map-its-own-frames-into-a-domain.patch) | `XENMEM_add_to_physmap_batch` with `XENMAPSPACE_gmfn_foreign` accepts `DOMID_SELF`: the caller maps its own writable RAM into an empty slot of another domain whose memory map it may change. That domain must not be a control domain and must not be dying. While a frame of a PV domain is mapped into a domain that is not a control domain, the entry holds a writable type reference on it, so that its owner cannot turn it into a page table that the other domain could still write. |
| Linux privcmd | Debian's Linux 7.3.4 (`7.3.4-1~bpo13+1`), `drivers/xen` | [`linux/0001`](linux/0001-xen-privcmd-map-memory-into-a-domain-the-caller-controls.patch) | New `IOCTL_PRIVCMD_MAP_TO_DOMAIN`. It pins pages of a memfd or DMA-BUF that the caller can write and maps them into one domain. An unmap removes them from the domain before it unpins them. Closing the file does the same for everything still mapped. If Xen cannot remove a page, the pages stay pinned and the unmap fails with `EBUSY`. |
| libxl | Xen 4.19.6 with the Qubes R4.3 patches | [`../xen-pvh-layout/0002`](../xen-pvh-layout/) | `shm_size=` on a virtio-mmio device of an x86 PVH guest reserves a window above the guest's RAM, marks it reserved in the guest's memory map, and writes `shm_base` and `shm_size` to the device's backend directory. |
| xen-vhost-frontend | QubesOS `3c14c57` with [xen-events](../xen-events/) 0001 to 0006 | [`frontend/`](frontend/) 0001 to 0003 | vhost 0.17. With a window, the frontend negotiates `SHMEM`, `BACKEND_REQ` and `BACKEND_SEND_FD`, lays out the backend's shared memory regions in the window and reports them in the virtio-mmio SHM registers. It serves writable `SHMEM_MAP` requests and `SHMEM_UNMAP` with the new ioctl. Without a window, nothing changes. |
| vhost-user-frontend crate | `valpackett/vhost` `800061f` | [`vhost/`](vhost/) 0001 to 0004 | vhost 0.14 to 0.17, `get_shmem_config()`, a handler for the backend's requests, and a refused request no longer stops the request thread. |

Every change is opt-in. Without `shm_size`, libxl, the frontend and the guest behave as before. The hypervisor and privcmd changes do nothing unless a caller passes `DOMID_SELF` or uses the new ioctl.

## How a buffer reaches the guest

1. libxl reserves the window and writes `shm_base` and `shm_size`.
2. The frontend reads them, asks the GPU server for its shared memory regions (`GET_SHMEM_CONFIG`), and reports region 1, the virtio-GPU host-visible region, in the SHM registers.
3. The guest's `virtio_gpu` driver finds the region. When Mesa asks for a mappable buffer, the GPU server exports it as a memfd or a DMA-BUF and sends `SHMEM_MAP` with the file descriptor.
4. The frontend checks that the request is writable, fits the region and overlaps no mapping, and calls `IOCTL_PRIVCMD_MAP_TO_DOMAIN`. privcmd pins the pages and asks Xen to map them at the window's guest frames.
5. `SHMEM_UNMAP` removes them from the guest first and unpins them afterwards. Closing the privcmd file does the same for everything still mapped. When the guest dies, Xen drops its mappings itself.

## Results

`test/shm-map-run.sh` boots a small PVH guest that reads one frame of the window once a second, and runs `test/shm-map-test.c` from dom0. The test maps a memfd with a known pattern at that frame, rewrites the pattern, tries the refused cases, and unmaps. In `destroy-mapped` mode the runner destroys the guest while the frame is mapped.

| Check | Result | Evidence |
|---|---|---|
| Stock Xen (Debian, `4.20.5-pre`) | Refuses `DOMID_SELF`: `STEP map rc=-1 errno=ESRCH`. The guest read all ones 40 times out of 40. This run used the first privcmd version and the first test, which make the same hypercall | [`evidence/20261208T0623Z-shm-stock-xen`](evidence/20261208T0623Z-shm-stock-xen/shmtest-normal/summary.txt) |
| Stock privcmd (Debian's `xen-privcmd`, on the patched hypervisor) | Has no such ioctl: `ENOTTY` for the unaligned map, the unmap and the map. The guest read all ones 40 times out of 40 | [`evidence/20261208T0825Z-shm-stock-privcmd`](evidence/20261208T0825Z-shm-stock-privcmd/shmtest-normal/summary.txt) |
| Map, live update and unmap with both patches | `STEP map rc=0`. The guest read the pattern 6 times, the rewritten pattern 12 times, and all ones 21 times after `STEP unmap rc=0` | [`evidence/20261208T0853Z-shm-final-normal`](evidence/20261208T0853Z-shm-final-normal/shmtest-normal/summary.txt) |
| Requests that must fail | Unaligned offset `EINVAL`. Unmap of nothing `ENOENT`. Overlapping map `EBUSY`. Memfd opened read-only `EACCES`. Memfd sealed with `F_SEAL_WRITE` or `F_SEAL_FUTURE_WRITE` `EPERM`. Unmap with an fd `EINVAL`, after which the mapping is still there (`EBUSY` on a remap). Restricting a file to one domain while it has a mapping in another `EBUSY` | same run, `map-test.txt` |
| A map that fails part way | A second file maps three frames around the one the first file maps. Xen refuses the occupied frame (`EBUSY`), and privcmd removes only the two frames this call mapped. The guest kept reading the rewritten pattern for the 6 reads after the probe, until the unmap | same run |
| The first versions of both patches, with the same test | Refused the unaligned offset, the unmap of nothing and the overlap, but accepted the read-only memfd, both sealed memfds, the unmap with an fd and the restrict, with `rc=0`. Because of that restrict, the second file could no longer unmap (`EPERM`). The failed map on the second file also removed the first file's frame: the guest read all ones from the next second on (`ROLLBACK_PROBE at 08:19:55`, all ones from 08:19:56) | [`evidence/20261208T0819Z-shm-newtest-v1stack`](evidence/20261208T0819Z-shm-newtest-v1stack/shmtest-normal/map-test.txt) |
| Guest destroyed while mapped | `destroyed d2 while mapped`. A map attempted after that failed with `ESRCH`, the final unmap returned 0, Xen's log tail has no error line, and cleanup reported `bad=0` | [`evidence/20261208T0853Z-shm-final-destroy-mapped`](evidence/20261208T0853Z-shm-final-destroy-mapped/shmtest-destroy-mapped/summary.txt) |
| A GPU frame through the Xen device | With all five pieces and a 1 GiB window, the guest's Mesa `virtio_gpu` driver drew on the host's Radeon GPU: 0 of 32,768 pixels differ and 3 GPU submissions were accepted. In dom0, the frontend mapped 16 DMA-BUF attachments and pinned memfd pages twice. Without the window the guest still got the device, with `HOST_VISIBLE=0`, and Mesa fell back to software | [qa/xen-native](../../qa/xen-native/README.md), runs `20261208T0855Z-shm-native-final` and `-noshm-native-final` |

Each run directory holds `versions.txt` with the running Xen version and the hashes of the privcmd module, the guest kernel, the guest ramdisk and the test binary.

## On Qubes R4.3: Xen 4.19.6 and dom0 kernel 6.18.51

The hypervisor and privcmd patches are ported to the versions that Qubes R4.3 ships. The changes are the same; only the code around them differs.

| Piece | Base | Patch | What differs from the patch above |
|---|---|---|---|
| Xen hypervisor | Xen 4.19.6 with the Qubes R4.3 patches (`qubes-vmm-xen` `v4.19.6-6`), commit `1e04cd7c`, the base of [xen-pvh-layout](../xen-pvh-layout/) | [`xen/4.19.6/0001`](xen/4.19.6/0001-x86-p2m-let-a-domain-map-its-own-frames-into-a-domain.patch) | Two hunks of `p2m_add_foreign()` were rewritten by hand. On 4.19.6 that function also keeps a reference to the page it replaces and looks the slot up with `get_gfn_unshare()`. The `DOMID_SELF` path is unchanged, and the path for other domains keeps 4.19.6's code. |
| Linux privcmd | Linux 6.18.51. `qubes-linux-kernel` `v6.18.51-1` does not patch these files, and the imported files have the blob IDs of `v6.18.51` | [`linux/6.18.51/0001`](linux/6.18.51/0001-xen-privcmd-map-memory-into-a-domain-the-caller-controls.patch) | Three allocations use 6.18's `kvcalloc()` and `kvzalloc(struct_size())` instead of 7.x's `kvzalloc_objs()` and `kvzalloc_flex()`. |

Both were built in Fedora 41, the R4.3 dom0 build root:
- The hypervisor was built the way `xen.spec` builds it: `qubes-vmm-xen`'s `config` copied to `xen/.config`, then `make xen`. The build prints the same three linker warnings as the unpatched base.
- The module was built out of tree against the signed `kernel-devel-6.18.51-1.qubes.fc41` (key `7F3FADA4`) with the kernel's own GCC 14.3.1. `W=1` printed no warnings.

The test ran in a Qubes R4.3.2 dom0 installed from the ISO (toolstack Xen 4.19.5-2, kernel 6.18.51-1), nested under KVM on an Intel host. For each row, the dom0 was booted once into the hypervisor named:
- **Module loading.** The dom0's initramfs carries its own copy of privcmd and loads it early (4.6 s into boot in these runs), so the patched module was loaded from a separate initramfs. Each run checked which module was loaded: taint `OE` marks the out-of-tree one.
- **Runner change.** Qubes' `xenconsoled` puts a timestamp before every console line, and the runner now accepts it.

| Check | Result | Evidence |
|---|---|---|
| Stock Qubes: Xen 4.19.5-2 and its privcmd | No such ioctl: `ENOTTY` for the unaligned map, the unmap and the map. The guest read all ones 40 times out of 40 | [`evidence/20261209T0203Z-qubes-stock-privcmd`](evidence/20261209T0203Z-qubes-stock-privcmd/shmtest-normal/summary.txt) |
| Stock Xen 4.19.5-2 with the patched privcmd | privcmd's own checks answer (`EINVAL` for the unaligned offset, `ENOENT` for the unmap of nothing), and Xen refuses `DOMID_SELF`: `STEP map rc=-1 errno=ESRCH`. The guest read all ones 40 times out of 40 | [`evidence/20261209T0218Z-qubes-stock-xen`](evidence/20261209T0218Z-qubes-stock-xen/shmtest-normal/summary.txt) |
| Both patches | `STEP map rc=0`. The guest read all ones once before the map, the pattern 5 times, the rewritten pattern 12 times, and all ones 22 times after `STEP unmap rc=0`. Every request that must fail failed with the error listed in the table above, and the rewritten pattern stayed for the 6 reads after the rollback probe | [`evidence/20261209T0213Z-qubes-shm-normal`](evidence/20261209T0213Z-qubes-shm-normal/shmtest-normal/summary.txt) |
| Guest destroyed while mapped | `destroyed d2 while mapped`. A map attempted after that failed with `ESRCH`, the final unmap returned 0, Xen's log tail has no error line, and the runner's cleanup check passed | [`evidence/20261209T0215Z-qubes-shm-destroy-mapped`](evidence/20261209T0215Z-qubes-shm-destroy-mapped/shmtest-destroy-mapped/summary.txt) |

Limits of these runs:
- **Mixed 4.19 versions.** The hypervisor is 4.19.6, while the lab's toolstack stayed at the ISO's 4.19.5-2: the lab has no network to update it.
- **Not packaged.** The module is out of tree and unsigned, and neither piece is packaged as an RPM yet.
- **No qube involved.** `xl` created the guests; no qube, GPU or frontend took part.
- **Not reviewed separately.** The test binary is the same source built for Fedora 41 (SHA-256 `9a7de6df...`). The ports were not reviewed separately.

## What this does not show

- **Not a qube.** `xl` created the guests, on Debian and in the Qubes dom0 alike; qubesd, libvirt and `qvm-features` take no part, and the Qubes runs had no GPU.
- **One GPU host.** The GPU frame ran on one AMD Ryzen 7 9700X with its integrated Radeon GPU, a PV dom0, and AMD's nested paging. Intel's EPT was exercised only by the map test in the nested Qubes lab, not on bare metal.
- **Writable only.** Xen has no read-only foreign entry, so every mapping is writable by the guest. privcmd refuses buffers the caller cannot write, and the frontend refuses `SHMEM_MAP` requests without the writable flag.
- **Revoke can fail.** If Xen cannot remove a page, privcmd keeps the pages pinned and reports the error, so the guest never sees freed memory. The pages are then leaked until a later unmap or the file's release succeeds.
- **No fault after Revoke.** The guest reads all ones from a revoked frame; it does not fault into the backend.
- **System RAM only.** Xen maps only the caller's writable RAM, so a buffer in a discrete GPU's memory (a PCIe BAR) cannot be mapped. No discrete GPU was tested.
- **Domain IDs.** privcmd names the guest by its domain ID. If the guest dies and Xen reuses its ID before the backend unmaps, the unmap acts on the new domain. The backend must unmap before the ID can be reused, as the [lifecycle hook](../gpu-lifecycle/README.md) does by stopping the server with the domain.
- **One file per guest range.** privcmd tracks mappings per open file. If two files map into the same guest range, an unmap through one of them can take away the other's frame early, once the guest has removed the first frame itself. The pages stay pinned until their own file unmaps them. The frontend opens one file per device, and libxl gives each device its own window.
- **FLASK.** For `DOMID_SELF`, Xen checks only that the caller may change the target's memory map, not the `map_gmfn_foreign` permission.
- **Frontend limits.** A guest-chosen offset that overflows makes the vhost crate drop the request channel, after which the device maps nothing until the frontend restarts. A backend that reconnects leaves its old mappings in place. The window is not checked against the CPU's physical address width. Patch 0001 builds against the vhost-user-frontend crate in a sibling directory (`../vhost`); a submission would pin the crate's git revision instead.
- **Compute.** The "Steal" and "Return" primitives of the xen-devel message are not implemented.
- None of these patches has been submitted upstream.

## Reviews

Gemini (`gemini-carbon`) reviewed each patch adversarially and rejected the first versions:
- 9 findings on the hypervisor patch
- 14 on privcmd
- 8 on the frontend and libxl

It then rejected the second hypervisor version again. That review found that the slot lookup could populate a guest's populate-on-demand entry, and that the type reference was taken under the lock on paths other than `DOMID_SELF`.

The patches above fix those findings. The remaining ones are listed under "What this does not show".

Gemini's review of the fourth hypervisor version proposed two more changes: test the frame's owner rather than the caller, and refuse a control domain before the frame lookup. The final patch makes both, as proposed, and was not reviewed again. Its review of the second privcmd version found one more defect: a leaked DMA-BUF attachment could outlive the module. The final patch keeps the module loaded in that case. That review answered the questions on lifetimes, the mapped bitmap and locking; its answers on the first version's findings and on new defects were never written, because the review stopped at its output limit.

Fable (`architect`) was stopped by Anthropic's safeguards on its first request; that review is incomplete. The review reports are in `receipt.tar.xz`.

## Source pins

| | |
|---|---|
| Xen | Debian source `xen 4.20.4+63-g7abfd2bce2-0+deb13u1`, imported as commit `2d31398ba99e75fcae6631f09b78c7f3c5635ea0`. Patch commit `90cd7672ea28664fadb562b3fd4ec1fc9929d01a`, SHA-256 `501701d21f74dccb0893ab42c49a1baf973fb904a12bf201698d9cacab598ecb`. Built from the identical tree `6f8fdfd` as `4.20.5-pre-shm5`, `xen.gz` SHA-256 `38b83a628b9e1722...` |
| Linux | Debian `linux 7.3.4-1~bpo13+1`, `drivers/xen` and the Xen headers, imported as commit `e41c203c217c7b9edcca2306552e7f7a9bd710f6`. Patch commit `6ad721ac565faf420d69d5a88cb00a25f9ac73c1`, SHA-256 `36ba22185edcc6500ed4c715fc09b65e5f693a50df27f3558120bb102d5a7095`. Module built out of tree against `7.3.4+deb13-amd64`: SHA-256 `e53f2dd4249ecb2b...`, GNU build ID `aff6668ba5e1a2f640927e1d9ae6bf15b0620e88`, which is the build ID the running kernel reported for the loaded module |
| Xen, Qubes R4.3 | Base `1e04cd7ccb8bca71a2567819dd846018e61970b5` (Xen 4.19.6 with the patches of `qubes-vmm-xen` `v4.19.6-6`). Patch commit `471bead54d3b17c7f96711132c0b08378233535b`, SHA-256 `ddc29584914eeb270839de18c2133f1996bd3f2e3ea5de6d1a056521596ccfd2`. Built with `qubes-vmm-xen`'s `config` as `4.19.6-shm`: `xen.gz` SHA-256 `55b366370952ba51...`, build ID `3152e19198721637d2a02f7ed643e226a6cbedc3`, which is the changeset `xl info` reported (`git:471bead5`). The unpatched base built the same way: `xen.gz` SHA-256 `8e6db3aac2c08972...` |
| Linux, Qubes R4.3 | `drivers/xen/{Kconfig,Makefile,privcmd.c,privcmd-buf.c,privcmd.h}` and `include/uapi/xen/privcmd.h` of `v6.18.51`, imported as commit `3cdc2278672c9e723215589112e3b396ef956579`. Patch commit `aa19402c19ffae459443511d28f942688a002b09`, SHA-256 `3ef22c9d49a30a28f54bd8e66cc819bcf747d7fba2968528b72d6a121c3a6de9`. Module built against `kernel-devel-6.18.51-1.qubes.fc41`: SHA-256 `f3b85099670e6ebd...`, build ID `e4d9f7fd29159a2d7067b0ea2e6ef1e55438544b` |
| xen-vhost-frontend | Base `8b7313426250af12d702176cc0cd0daac93b271c` = [QubesOS `3c14c57`](https://github.com/QubesOS/xen-vhost-frontend/tree/3c14c57b16212d9c722d40b24cc9ad788ed2be03) plus xen-events 0001 to 0006. Patches 0001 to 0003 are commits `b4839593a062`, `8398041ae38b` and `c43ed5fdba55`, SHA-256 `2a264991...`, `025ca989...`, `f5f4750b...`. `cargo test`: 15 passed (7 at the base). Each of 27 one-line mutations of the new code turned one of the 8 new tests red, and the source was restored after each (`builds/frontend-mutations-summary.tsv` in the receipt). The live binary adds [xen-routing](../xen-routing/) (`8f23f56a85ea`, 18 tests passed) and is `fd6d41cd9ef3fa32...`; a fresh release build reproduces it |
| vhost-user-frontend | [`valpackett/vhost` `800061f7496f3792a3bf6f3f1be6622192216899`](https://github.com/valpackett/vhost/tree/800061f7496f3792a3bf6f3f1be6622192216899), branch `val/luuuukvzunpo`, the revision upstream's `Cargo.lock` pins. Patches 0001 to 0004 SHA-256 `7b1694f4...`, `3c21a26f...`, `0b9a6b71...`, `791528f0...` |
| libxl | Patch 0002 in [xen-pvh-layout](../xen-pvh-layout/README.md#patch-0002-a-shared-memory-window). The live runs used its port to Debian's Xen 4.20, patch SHA-256 `eac1d197a26e6371...`, built as `libxenlight.so.4.20.0` `61acaca539663f73...` |
| Test | `shm-map-test` built with `gcc -O2 -Wall -Wextra -Werror`, SHA-256 `dbf6c0472f8f73f4...`; guest kernel `d74bd0a27a1edc97...`, ramdisk `aca585d0b95c3641...` |

## Reproduce

On a Debian 13 host booted into Xen 4.20 (see [qa/xen-native](../../qa/xen-native/README.md) for the host setup):

1. Apply `xen/0001` to Debian's Xen 4.20 source, build with `make -C xen XEN_VENDORVERSION=-shm`, install `xen/xen.gz` as a second hypervisor next to Debian's, and boot it.
2. Apply `linux/0001` to `drivers/xen` of Debian's 7.3.4 source and build `xen-privcmd.ko` out of tree against the running kernel's headers. Install it under `/lib/modules/$(uname -r)/updates/`, run `depmod`, and reboot.
3. Build the test with `gcc -O2 -Wall -Wextra -Werror -o WORK/art/shm-map-test test/shm-map-test.c`. The guest ramdisk holds only Debian's `busybox-static` (`1:1.37.0-6+b9`) as `bin/busybox`, `test/shm-guest-init` as `/init`, and empty `dev`, `proc` and `sys` directories; pack it with `find . | cpio -o -H newc | gzip` as `WORK/art/shmtest-initrd.cpio.gz`. The guest kernel is [guest-kernel](../guest-kernel/)'s, at `WORK/art/vmlinuz-virtgpu-guest`.
4. `sudo bash test/shm-map-run.sh WORK RUN_ID normal`, then `sudo bash test/shm-map-run.sh WORK RUN_ID destroy-mapped`.

The GPU frame needs all five pieces and the GPU server. `qa/xen-native/run.sh` takes the patched libxl in `XEN_TOOLS`, the frontend in `FRONTEND` and the window size in `SHM_SIZE`.
