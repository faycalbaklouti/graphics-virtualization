# Dynamic memory for a qube that holds a GPU VF

Round 4, 2026-12-12. This is a written study from source reading only. Nothing in it was run on Xen, Qubes or a GPU. Every live claim below is a plan, not a result. Rounds 1 and 2 were rejected by adversarial reviews, and round 3 was accepted with fixes; the "Round 2", "Round 3" and "Round 4" sections near the end list each finding and what became of it, and the table at the end gives each review's verdict.

It was written for the SR-IOV virtual-function pool in `components/sriov-vf-pool/`, where a qube that holds a VF keeps a fixed amount of memory.

Added at publication: the first paragraph describes the study as it was reviewed. After the reviews, the SR-IOV pool's test bed booted nested Xen on QEMU's emulated VT-d and passed an emulated network VF to an HVM qube. That qube booted only with the emulated IOMMU's snoop control on, which answers the first part of open question 11 for that bed. The bed then ran four of the experiments below, E1, E2, E10 and E11, once each. The section "Experiments run after the review", after the open questions, gives their results and the questions they narrow. The bed's records are in `components/sriov-vf-pool/evidence/bed/`.

## Answer

Partly yes, by source reading, and only on a host configured for it.
On such a host, the normal balloon path keeps a VF-holding HVM qube's device away from memory that Xen has handed to anyone else, as far as the code shows.
When the guest returns a page with `XENMEM_decrease_reservation`, `guest_remove_page()` removes the page from the p2m and from the IOMMU and completes the IOTLB flush. It lets the deferred CPU flush run, and only then drops the last reference.
If the removal fails, that function keeps the page.
I read this for shared EPT/VT-d tables, separate VT-d tables and AMD-Vi, in Xen staging `2886b63d` and in R4.3's Xen 4.19.6 with its XSA-535 patches.
Every other way I traced for a page to leave an HVM qube does one of three things. It keeps the page, it releases the page only after the same flush, or Xen refuses it for HVM and PVH guests, as it refuses `XENMEM_exchange` and `GNTTABOP_transfer` (section 2.3).
The code reading does not establish three things, and the safety argument depends on them. All three are UNVERIFIED:

- that IOMMU hardware drops a cached 2 MiB or 1 GiB IOTLB entry when Xen flushes one 4 KiB address inside it (VT-d page-selective invalidation, AMD-Vi page invalidation);
- that splitting an EPT superpage that the IOMMU shares is safe while the device is DMAing. Xen's own comment at that spot asks for a paused domain and "no in-fly VT-d DMA" (XS `p2m-ept.c:893-904`), and ballooning does the split on a running qube;
- what `populate_physmap()` does beyond the p2m hook, because I did not read it line by line.

The host preconditions below matter as much as the code, and a stock Qubes install meets only some of them:
- no populate-on-demand, with passthrough enabled when the qube is created;
- ATS off;
- the XSA-535 fixes;
- `iommu=required` with the graphics IOMMU, interrupt remapping and quarantine;
- PCIe ACS isolation above the VF;
- a PF owner whose IOMMU context does not cover other domains' RAM;
- GPU firmware that does all VF work under the VF's requester ID, which is UNVERIFIED for every vendor.

Given those, Qubes needs policy changes in core-admin, the libvirt template and qmemman.
None of this has been shown on a live system yet; the experiment plan says how to show it.

## Preconditions

These must hold before any VF holder balloons. Each is a host or creation-time setting, not a per-page check.

| # | Precondition | Why | Source | Stock Qubes |
|---|---|---|---|---|
| P1 | The qube is created with passthrough enabled, which also means no populate-on-demand (PoD) | without it the domain has no IOMMU context, so a VF cannot be attached later, and PoD stays possible | XS `libxl_create.c:1155-1160, 1195-1201`; XS `iommu.c:628-635` | not met for qubes without boot-time PCI devices (QCA `xen.xml:86-90` never sets `<passthrough>`) |
| P2 | ATS stays off | with ATS a flush can fail, and the batched flush in `xenmem_add_to_physmap()` does not fail closed (section 2.6) | XS `ats.c:21-22`; XS `xen-command-line.pandoc:222-229` | met (no `ats` on the default command line) |
| P3 | Xen has the XSA-535 fixes | the CPU-side flush must run before the page is freed | staging commits `6019959`, `a644c78`, `768deeb`; QVX patches 0507-0509 | met from qubes-vmm-xen `e6c3642` (rel 6); rel 7 confirmed |
| P4 | `iommu=required` | Xen refuses to boot without working IOMMUs. When firmware did not enable the graphics VT-d unit, Xen panics instead of warning and switching that unit off. | XS `iommu.c:34, 80-82, 581`; XS `vtd/iommu.c:826-842`; XS `xen-command-line.pandoc:1562-1564` | not set (QAN `0001-profile-add-Qubes-OS.patch:65`) |
| P5 | the graphics IOMMU stays on (`igfx`, never `iommu=no-igfx`) | an iGPU VF must be translated by the graphics DMAR unit | XS `vtd/iommu.c:60, 826-834`; XS `xen-command-line.pandoc:1653-1654` | met by default |
| P6 | interrupt remapping is active | a guest-driven device can send arbitrary MSIs; remapping confines them | XS `x86/iommu.c:38`; XS `xen-command-line.pandoc:1611-1614` | default on compatible hardware; check `xl dmesg` |
| P7 | quarantine at least `basic` | a de-assigned device must not DMA into memory being reused | XS `iommu.c:42-46`; XS `Kconfig:70`; XS `xen-command-line.pandoc:1566-1571` | met (QVX `config:123-125` builds `CONFIG_IOMMU_QUARANTINE_BASIC=y`) |
| P8 | the PF owner's IOMMU context does not cover other domains' RAM: `dom0-iommu=strict` for a PV dom0, or a GPU driver domain that owns the PF | a non-strict PV dom0 has every RAM range identity-mapped in its IOMMU context, so anything DMAing with the PF's requester ID reaches every page, including pages a VF qube gave back | XS `x86/iommu.c:470-481`; XS `iommu.c:55, 167-168`; XS `xen-command-line.pandoc:935-937` | not met (default non-strict, no driver domain) |
| P9 | all DMA done for a VF, firmware included (Intel GuC, AMD host firmware), uses the VF's requester ID | otherwise the VF qube's IOMMU tables do not apply to that DMA; neither ballooning nor SR-IOV itself is then safe | vendor documentation, not read | UNVERIFIED per vendor and device |
| P10 | PCIe ACS isolates the VF: every port and switch between the VF and the root complex, and the SR-IOV device itself where VFs could reach peers, redirects peer-to-peer requests upstream to the IOMMU | peer-to-peer DMA that never reaches the IOMMU is not translated, so it ignores the qube's tables, ballooned pages included | Xen enables ACS source validation, request redirect, completion redirect and upstream forwarding only where a device has the ACS capability and its domain has an IOMMU (XS `pci.c:584-609`, called at `pci.c:815`); the rest is hardware | UNVERIFIED per platform; a port without ACS gets nothing |

P8, P9 and P10 are general SR-IOV requirements, not specific to ballooning.
The cost of `dom0-iommu=strict` for Qubes' dom0 drivers is UNVERIFIED.
Whether Xen would still assign an iGPU VF behind a graphics DMAR unit that it switched off (P4's quirk path without `iommu=required`) is UNVERIFIED; P4 removes the question.

## What upstream already settled (reused, not re-derived)

| Settled by | What | Source |
|---|---|---|
| Xen | PoD and device assignment exclude each other | section 2.1 |
| Xen, XSA-535 | a removed page is put only after the deferred p2m flush | staging `6019959` ("This is XSA-535 / CVE-2026-119781"), `a644c78`, `768deeb`; R4.3 patches 0507-0509 |
| Xen | `guest_remove_page()` lifts IOTLB-flush batching because it may free the page | XS `memory.c:503-511`; the comment predates the clone's history (grafted at `a4049dd`, 2025-05-20), so its origin commit is UNVERIFIED |
| Xen | `XENMEM_exchange` is not available to HVM and PVH guests: x86 `steal_page()` refuses external-paging domains | XS `xen/arch/x86/mm.c:4414-4415`; XS `hvm/hvm.c:625` |
| Xen | a failed removal of a grant status frame crashes the domain and does not free the frame | XS `grant_table.c:1870-1887` |
| Xen | replaced IOMMU page tables are freed from a tasklet, after the flush | XS `x86/iommu.c:673-679` |
| Qubes | a qube grows without PoD through memory hotplug | QCA `qubesvm.py:2342-2368`, `systemstate.py:140-149, 178-204` |
| libvirt | `<features><xen><passthrough state='on' mode='sync_pt|share_pt'/></xen></features>` sets libxl's passthrough at creation | LV `src/libxl/libxl_conf.c:160-172` |
| Memory lending (ours) | flush before release; lent frames absent to the IOMMU | GV `components/xen-lending/README.md:12, 14` |
| KVM, for contrast | virtio-mem works with VFIO, with a block-size limit because of VFIO mappings | https://virtio-mem.gitlab.io/user-guide/user-guide-qemu.html (read 2026-12-11) |

KVM needs that coordination because VFIO maps guest RAM into the IOMMU from user space (general knowledge, not re-read here: UNVERIFIED).
The same guide says there is "no protection of unplugged memory (similar to virtio-balloon)".
Xen differs: the hypervisor removes a ballooned page from the CPU p2m and from the IOMMU in the same call.

## Sources and pins

| Short name | What | Pin |
|---|---|---|
| XS | Xen staging (https://xenbits.xenproject.org/git-http/xen.git), read from a clone on the build host with `git show 2886b63d:<path>` | `2886b63d36d2f51884bd70c3d6af10740657988f` (2026-12-08) |
| X419 | Xen 4.19.6 upstream release tarball used by our R4.3 builds, read with `tar -xzO` | release 4.19.6 |
| QVX | qubes-vmm-xen `origin/release4.3` (Xen 4.19.6, rel 7) | `9a0e6ec386ae5e0960a63c665147bf8c67abe0b7` (2026-12-04) |
| QCA | qubes-core-admin `origin/main` | `d6f47cb426bfe65aff8cc444d37cde7e147d5c3d` (2026-12-11) |
| QCL | qubes-core-libvirt `main` | `7f449469129cf52cea946e9bde23bd582232e9fd` (2026-11-26) |
| QSD | qubes-vmm-xen-stubdom-linux `main`; builds QEMU 11.1.3 (`.qubesbuilder:11`) | `33cfacfd50a1b22b1b72a77acc82c3218b1ee1b8` (2026-11-29) |
| QAN | qubes-anaconda `HEAD` (Qubes installer patches) | `e2a5faf52c0457d4d44524614924bf214336a375` (2026-09-02) |
| LV | libvirt 12.8.0 release tarball on the build host, read with `tar -xJO` | release 12.8.0 |
| QEMU | QEMU 11.1.3 release tarball on the build host, the version QSD builds, read before Qubes' patches | release 11.1.3 |
| LNX | Linux 7.4.0 source tree on the build host. Its commit could not be read, so its line numbers are UNVERIFIED for any other 7.4 tree. | Makefile 7.4.0 |
| GV | this repository, local checkout | `502a90505fcdcf233e91ea052b1c65af6e35043b` (2026-12-11) |
| Web | pages named where cited | all read 2026-12-11 |

## 1. Qubes today

### 1.1 Where qubes with PCI devices are excluded

`is_memory_balancing_possible()` returns False when the qube has any assigned PCI device, in every virt mode (QCA `qubes/vm/qubesvm.py:2267-2300`).
Its docstring lists "have PCI devices" as the first reason.
`_default_maxmem()` then returns 0 (QCA `qubesvm.py:279-290`).
A maxmem of 0 means the qube is not balanced (property doc, `qubesvm.py:869-871`).
Core-admin switches off the in-qube `meminfo-writer` service when maxmem is 0 (QCA `qubes/ext/services.py:109-111`).
qmemman skips a domain whose `mem_used` is None or that made no progress (QCA `qubes/qmemman/algo.py:81, 124, 244`).
So qmemman never touches a qube with a PCI device.
The rule entered core-admin in commit `4dc86310` (2018-11-03, "Use maxmem=0 to disable qmemman, add more automation to it"), found with `git log -S'- have PCI devices'`.

### 1.2 Why

Xen and libxl refuse PoD together with an IOMMU (section 2.1).
An HVM whose current memory is below its maximum starts with PoD.
So the only way to start an HVM with a device is current memory equal to maximum memory.
Issues #3861 and #4135 describe guests killed by PoD exhaustion when maxmem exceeded memory without a working balloon driver (https://github.com/QubesOS/qubes-issues/issues/3861 and /4135, search snippets read 2026-12-11).
Issue #4135 proposes setting memory to the static maximum "as we currently do for VMs w/ PCI devices".
I did not find an issue that asks for balancing of PCI qubes as a feature: UNVERIFIED that none exists.

### 1.3 What the libvirt template sets

An HVM with assigned PCI devices, or any qube with maxmem 0, gets `<memory>` equal to `vm.memory` (QCA `templates/libvirt/xen.xml:10-12`).
A memory-hotplug qube gets `<memory>` equal to `vm.memory` and `<maxMemory slots="1">` equal to `vm.maxmem` (`xen.xml:13-15`).
Every other qube gets `<memory>` equal to `vm.maxmem` (`xen.xml:16-17`).
`<currentMemory>` is always `vm.memory` (`xen.xml:19`).
So a balanced HVM without hotplug starts with current memory below its maximum, and libxl turns that into PoD.
A qube with boot-time PCI devices gets `<xen><e820_host state="on"/></xen>` unless the `pci-e820-host` feature is off (`xen.xml:86-90`).
The template never emits `<passthrough>`, so passthrough follows libxl's default (section 2.9).
Qubes' libvirt sizes shadow memory for `<maxMemory>` (QCL patch `0015-libxl-setup-shadow-memory-according-to-max-hotplug-m...patch`).

### 1.4 The hotplug path that already avoids PoD

`use_memory_hotplug()` says hotplug "is preferred if supported, because it has less initial overhead and reduces Xen's attack surface" (QCA `qubesvm.py:2342-2349`).
For HVM it returns False unless the `memory-hotplug` feature is set (`qubesvm.py:2350-2355`).
For a hotplug qube, core-admin writes `memory/hotplug-max` to XenStore (`qubesvm.py:3164-3168`).
qmemman reads `hotplug-max` as the qube's maximum (QCA `qubes/qmemman/systemstate.py:140-149`).
`mem_set()` raises Xen's limit with `domain_setmaxmem` to the target plus 1 MiB, sets the target, writes `memory/target`, and for hotplug qubes writes `memory/static-max` (`systemstate.py:178-204`).
So a hotplug qube is built with current memory equal to maximum memory, which means no PoD, and it grows at runtime.
A VF holder can reuse this mechanism.

### 1.5 Attaching PCI devices to a running qube

Core-admin attaches a PCI device to a running qube through libvirt's `attachDevice` (QCA `qubes/ext/pci.py:462-468`).
So a VF can reach a qube after it started, and the creation-time setting of section 2.9 decides whether that works.

### 1.6 A related current bug

Issue #11263 (Qubes 4.3, AMD host) reports an HVM with PCI passthrough whose e820 advertises RAM above 4 GiB that is never populated (https://github.com/QubesOS/qubes-issues/issues/11263, search snippet read 2026-12-11).
The report shows all-ones reads, AMD-Vi `IO_PAGE_FAULT` and guest memory corruption.
I did not read its root cause: UNVERIFIED.
It shows the observable the experiments need, an IOMMU fault on DMA to an unpopulated guest address.
It also shows that for PCI qubes the guest's memory map and the populated p2m can already disagree.

## 2. Xen

### 2.1 Populate-on-demand versus passthrough

Xen refuses device assignment while "PoD is still in active use" (XS `xen/drivers/passthrough/x86/iommu.c:772-782`, `arch_iommu_use_permitted()`; X419 `x86/iommu.c:773-782`).
`p2m_pod_set_mem_target()` returns `-ENOTEMPTY` for a domain with devices when it would grow the PoD cache (XS `xen/arch/x86/mm/p2m-pod.c:339-342`).
Marking GFNs populate-on-demand returns `-ENOTEMPTY` for such a domain (XS `p2m-pod.c:1394-1395`).
libxl refuses PoD for an HVM "because it needs a fully populated page-table", but only when passthrough is not disabled (XS `tools/libs/light/libxl_create.c:1190-1201`).
Its error reads "IOMMU required for device passthrough but not supported together with PoD".
A target change is harmless without PoD.
If a domain has populated pages and no PoD entries, `p2m_pod_set_mem_target()` does nothing and returns 0 (XS `p2m-pod.c:315-316`).
qmemman's `domain_set_target_mem` is the Python binding `pyxc_domain_set_target_mem`, which calls `xc_domain_set_pod_target` (XS `tools/python/xen/lowlevel/xc/xc.c:1385-1397`); libxl does the same (XS `libxl_mem.c:310-314`).
So target changes keep working for a VF holder without PoD.

### 2.2 Balloon-out: decrease_reservation with an IOMMU

`decrease_reservation()` (XS `xen/common/memory.c:552`) calls `guest_remove_page()` (`memory.c:409`) for each page.
The order inside `guest_remove_page()` at staging is:

1. It lifts any per-CPU suppression of IOTLB flushes, "Since we're likely to free the page below" (`memory.c:503-511`).
2. `guest_physmap_remove_page()` clears the p2m entry (`memory.c:515`). On Intel this reaches `ept_set_entry()`.
3. `ept_set_entry()` writes the entry and calls `ept_sync_domain()` (XS `xen/arch/x86/mm/p2m-ept.c:973`). That CPU flush may be deferred until the outermost p2m lock drops (`p2m-ept.c:1281`; `p2m_unlock()` runs it at XS `xen/arch/x86/mm/mm-locks.h:320-326`).
4. Still inside `ept_set_entry()`, the IOMMU is updated. With shared tables it flushes the IOTLB (`p2m-ept.c:979-983`). With separate tables it calls `iommu_legacy_unmap()` (`p2m-ept.c:984-987`), which unmaps and then flushes unless suppressed (XS `xen/drivers/passthrough/iommu.c:456-461`). Step 1 lifted the suppression, so the flush happens here.
5. Only then does `ept_set_entry()` free old intermediate EPT tables; its comment says this "has to be the last thing we do ... so as to avoid a potential use-after-free" (`p2m-ept.c:989-997`).
6. Back in `guest_remove_page()`, the allocation reference is dropped only if the removal returned 0 (`memory.c:529-530`). A failed removal leaves the page allocated.
7. `put_gfn()` releases the p2m and runs the deferred CPU flush (`memory.c:534`).
8. The final `put_page()` comes last; its comment says it must follow the p2m flush (`memory.c:536-543`).

On AMD, NPT entries change in `p2m_pt_set_entry()`, which calls `iommu_legacy_map()` or `iommu_legacy_unmap()` because the IOMMU has its own tables (XS `xen/arch/x86/mm/p2m-pt.c:747-752`).
AMD-Vi never shares tables with NPT (XS `xen/drivers/passthrough/amd/iommu_init.c:1497`).
VT-d shares tables by default (XS `iommu.c:61`), per domain when HAP is on and the domain did not ask for separate tables (`iommu.c:226-227`).
libxl asks for separate tables with `passthrough="sync_pt"` (XS `libxl_create.c:633-634`; `docs/man/xl.cfg.5.pod.in:640, 657`).
Xen stops sharing if HAP is missing (XS `xen/arch/x86/hvm/hvm.c:181-182`) or the VT-d unit is not EPT-compatible (XS `vtd/iommu.c:2694-2695`).
A failed IOMMU map, unmap or flush crashes a non-hardware domain (XS `iommu.c:368, 438-441, 501, 526`).

| Setup | IOMMU change | IOTLB flush | Page freed after flush |
|---|---|---|---|
| VT-d, shared EPT (default when compatible) | the EPT write is the IOMMU write | `iommu_iotlb_flush` in `ept_set_entry` (`p2m-ept.c:979-983`) | yes, `memory.c:534-543` |
| VT-d, separate tables (`sync_pt`, or incompatible unit) | `iommu_legacy_unmap` (`p2m-ept.c:984-987`) | in the same call (`iommu.c:456-461`) | yes |
| AMD-Vi (always separate) | `iommu_legacy_unmap` (`p2m-pt.c:747-752`) | in the same call | yes |

R4.3 has the same IOMMU order.
X419 lifts the suppression around the removal (`memory.c:416-424`), and `ept_set_entry()` flushes or unmaps before it frees old tables (X419 `p2m-ept.c:974, 982, 992`).
But X419's `guest_remove_page()` puts the page (`memory.c:438`) before `put_gfn()` (`memory.c:441-442`), which is the XSA-535 CPU-side bug.
Qubes R4.3 fixes it with QVX `0507-xsa535-1.patch`; `0508` and `0509` fix `xenmem_add_to_physmap_one()` and `p2m_add_foreign()`.
The patches entered `release4.3` at commit `e6c3642` (2026-12-04), when its `rel` file read 6.
Whether every published 4.19.6-6 build contains them is UNVERIFIED; `release4.3` HEAD (rel 7) does.

### 2.3 Every other way a page can leave an HVM qube

HVM and PVH guests reach memory operations through `hvm_memory_op()` and grant operations through `hvm_grant_table_op()` (XS `xen/include/hypercall-defs.c:248, 257`, HVM columns "hvm").
The table covers the guest's own pages and pages other domains granted to it.

| Path | Can a VF-holding HVM qube reach it? | Release order on success | On a failed removal | Source |
|---|---|---|---|---|
| `XENMEM_decrease_reservation` | yes | flush, then free (2.2) | keeps the page | XS `memory.c:503-543` |
| `XENMEM_add_to_physmap`, a RAM page displaced at the target GFN, including when the guest moves its `shared_info` or grant frames (`XENMAPSPACE_shared_info`, `XENMAPSPACE_grant_table`) | yes | `guest_remove_page()` under the p2m lock; XSA-535 commit `a644c78` holds an extra reference until the lock drops | keeps the page | XS `p2m.c:2042-2047, 2135`; XS `memory.c:503-543`; QVX 0508 |
| `XENMEM_add_to_physmap`, the old GFN slot of the moved frame | yes | `p2m_remove_page()` on the old slot; the frame stays allocated (Xen's `shared_info` or grant frame, or the same RAM page at its new GFN) | nothing freed | XS `p2m.c:2141` |
| `XENMEM_add_to_physmap`, batched moves | yes | the moved pages stay allocated; one flush after the batch | drops its extra references even if that flush failed (2.6) | XS `memory.c:1010, 1044-1063` |
| `XENMEM_populate_physmap` or `GNTTABOP_map_grant_ref` onto a GFN that already holds RAM (`p2m_add_page()`) | yes | the displaced page loses its M2P entry and is overwritten in the p2m and IOMMU; it keeps its allocation and is not freed. Grant, foreign and MMIO entries cannot be overwritten this way | nothing freed | XS `p2m.c:688-690, 701-704` |
| `XENMEM_add_to_physmap` or `XENMEM_add_to_physmap_batch` with `XENMAPSPACE_gmfn_foreign` onto a GFN that holds RAM (`p2m_add_foreign()`) | only if the VF holder itself has foreign-map privilege (a driver or GUI domain), or its device-model stub domain maps into it (XSM conditions UNVERIFIED); not an ordinary app qube | takes an extra reference on the displaced RAM page, calls `guest_remove_page()` under the GFN lock, and puts that reference only after `put_gfn()`; this is XSA-535 commit `768deeb` | keeps the page (`guest_remove_page()`) | XS `p2m.c:1972-2012` (`get_page` at `:1980`, `guest_remove_page` at `:1987`, `put_gfn` at `:2009`, `put_page` at `:2012`); QVX 0509 |
| `GNTTABOP_unmap_grant_ref` of a page another domain granted | yes | `p2m_remove_page()` with the IOMMU flush inside, then `put_gfn()` with the CPU flush; only after that does the common code release the grant so the owner can free the page | returns an error and keeps the grant mapped | XS `xen/arch/x86/hvm/grant_table.c:37-66`; XS `grant_table.c:1539-1542, 1566, 1619` |
| `XENMEM_exchange` | no: `memory_exchange()` stops at its first `steal_page()`, which returns `-EOPNOTSUPP` for every HVM and PVH domain, before anything is removed | not applicable | not applicable | XS `memory.c:801`; XS `xen/arch/x86/mm.c:4414-4415`; XS `hvm.c:625`; X419 `mm.c:4382-4383` |
| `XENMEM_remove_from_physmap` | yes | for the domain's own RAM: unmaps only; the page keeps its allocation reference and is not freed. For a `p2m_map_foreign` GFN of a foreign-mapping domain: the mapping's reference on the foreign frame is released in `p2m_entry_modify()` when the entry is written, before the IOTLB flush. The caller's own reference from `get_page_from_gfn()` keeps the frame alive until `put_page()`, which comes after the IOTLB flush and the CPU flush at `gfn_unlock()`; that put can free the frame if its owner already let go | nothing freed for own RAM; foreign frame released only after both flushes | XS `memory.c:1772-1790` (`get_page_from_gfn` at `:1781`, `put_page` at `:1786`); XS `p2m.c:611-619`; XS `asm/p2m.h:1045, 1089`; XS `p2m-ept.c:43-48`; XS `p2m-pt.c:132` |
| `GNTTABOP_transfer` | no: `hvm_grant_table_op()` allows eight operations and returns `-ENOSYS` for the rest | not applicable | not applicable | XS `hvm/hypercall.c:41-62` |
| grant status frames on a version switch | yes, through `GNTTABOP_set_version` | removal, then release | crashes the domain and returns without freeing | XS `grant_table.c:1870-1887` |
| `arch_domain_soft_reset()` replacing `shared_info` | no: the toolstack drives a soft reset, which is HVM-only | not applicable | frees only the never-mapped replacement page | XS `x86/domain.c:1068-1094` |
| paged-out pages in `guest_remove_page()` | no, paging is refused with passthrough | not applicable | not applicable | XS `memory.c:442`; XS `x86/iommu.c:772-782` |

Round 2 reported `XENMEM_exchange` as reachable and its error branch as the one release path that does not fail closed. That was wrong.
x86 `steal_page()` returns `-EOPNOTSUPP` for any domain with external paging (XS `mm.c:4414-4415`).
Every HVM and PVH domain is created with `PG_external` (XS `hvm.c:625`), and `paging_mode_external()` tests exactly that flag (XS `xen/arch/x86/include/asm/paging.h:76`).
So `memory_exchange()` fails at its first `steal_page()` call (XS `memory.c:801`), before anything is removed.
The error branch at `memory.c:848-850` still frees a page after a failed removal, but nothing in staging reaches it.
x86 PV removals always return 0, because "IOMMU for PV guests is handled in get_page_type() and put_page()" (XS `xen/arch/x86/mm/physmap.c:57-64`).
Arm's `steal_page()` returns `-EOPNOTSUPP` too (XS `xen/arch/arm/mm.c:103-106`).
So that branch is at most an upstream cleanup note, not a change this design needs.
The PV IOMMU path through page types was not studied.
Experiment E11 checks the refusal.

### 2.4 Balloon-in: populate_physmap

New pages come in through `populate_physmap()` (XS `memory.c:230`), which adds them to the p2m.
The same `ept_set_entry()` hook maps them in the IOMMU (`p2m-ept.c:979-987`).
Populating a GFN that already holds RAM displaces that page without freeing it (2.3).
I did not read `populate_physmap()` line by line, including any superpage handling for `extent_order > 0`: UNVERIFIED beyond the hook.
A newly added page becomes reachable by DMA only after it belongs to the guest, so the add itself creates no release-order risk.

### 2.5 XSA-535

The XSA-535 advisory (https://xenbits.xen.org/xsa/advisory-535.html, read 2026-12-11) says Xen defers the p2m TLB flush of HAP guests until the p2m lock is released.
Some removal paths dropped the last page reference before that flush, so a guest could keep access to freed memory.
All Intel versions since 4.7 are affected; on AMD only 4.22 and later.
That is the CPU side.
In the balloon-out path the IOMMU flush is not deferred past the p2m lock; it runs inside `ept_set_entry()` or `iommu_legacy_unmap()`.
XSA-535 is not specific to VF holders: every ballooning HVM or PVH qube uses this path today.

### 2.6 Flush errors and ATS

Without ATS, an IOTLB flush cannot return an error.
VT-d's queued-invalidation wait logs "wait descriptor taking too long" and keeps spinning until the hardware completes, then returns 0 (XS `xen/drivers/passthrough/vtd/qinval.c:180-212`).
AMD's `flush_command_buffer()` returns nothing and only logs "completion wait taking too long" (XS `amd/iommu_cmd.c:57-87`).
With ATS on, a device-TLB invalidation can time out: Xen disables ATS on the device, marks it broken and crashes the guest (XS `qinval.c:230-241`; XS `pci.c:1734-1752`), and the flush reports an error.
`xenmem_add_to_physmap()` does not fail closed on such an error: it drops its extra page references after the batch flush whatever that flush returned (XS `memory.c:1044-1063`). If another vCPU frees a moved page from its new GFN at that moment, a device TLB may still hold the old translation.
So ATS off is a hard precondition (P2), not a recommendation.
Xen's documentation already warns that Xen "cannot currently safely use ATS" (XS `xen-command-line.pandoc:222-229`).

### 2.7 Superpages and IOMMU page-table frees

Removing a 4 KiB page from a 2 MiB or 1 GiB mapping splits that mapping first.
In EPT, `ept_set_entry()` builds the split sub-tree, installs it with one atomic write, and only then changes the 4 KiB entry and flushes (XS `p2m-ept.c:893-904, 979-983`).
Its comment before the install says "NB: please make sure domian is paused and no in-fly VT-d DMA." (XS `p2m-ept.c:893-904`).
Ballooning does this split on a running qube whose device may be DMAing.
The shared tables give the IOMMU the same translations before and after the install. So a hazard, if any, would come from hardware rules for replacing a cached large-page entry, which I did not read: UNVERIFIED (open question 1).
With shared tables, `intel_iommu_unmap_page()` returns at once, because the EPT write already changed the IOMMU's view (XS `vtd/iommu.c:2207-2208`).
With separate tables it splits through `addr_to_dma_page_maddr()` (`vtd/iommu.c:2216`), and it always marks the flush as modified at the end (`vtd/iommu.c:2263`).
On AMD a split also marks the flush modified and counts `iommu_pt_shatters` (XS `amd/iommu_map.c:333-335`).
After a split the flush covers only the ballooned 4 KiB range.
Whether hardware then drops a cached 2 MiB IOTLB entry that covers that range is a rule I did not read in the VT-d or AMD-Vi specification: UNVERIFIED (open question 1).

A balloon-out can also free IOMMU page-table pages.
When an unmap empties a whole VT-d table, Xen clears the parent entry, asks for a full flush (`IOMMU_FLUSHF_all`) and queues the table for freeing (XS `vtd/iommu.c:2234-2255`).
AMD queues tables the same way (XS `amd/iommu_map.c:396, 466-467, 533-534`).
Reusing such a page before the IOMMU forgets it would be worse than reusing a data page: whoever gets the page could write translations that the IOMMU still walks.
The order holds in staging, by construction rather than by an explicit check:

- the free runs in a plain tasklet (`tasklet_init`, XS `x86/iommu.c:684-694, 746`), and plain tasklets run only in the idle vCPU's context (XS `xen/common/tasklet.c:5`);
- `process_pending_softirqs()` ignores `SCHEDULE_SOFTIRQ` (XS `xen/common/softirq.c:57-68`), so the free cannot run in the middle of a hypercall;
- the flush runs earlier in the same hypercall and cannot fail without ATS (2.6);
- the only code that defers a flush, `xenmem_add_to_physmap()`, flushes before it returns (XS `memory.c:1010, 1044-1063`).

The code states this as an assumption: freeing happens "on the assumption that the necessary IOTLB flush will have occurred by the time tasklets get to run" (XS `x86/iommu.c:673-679`).
A future change that adds a scheduling point between an unmap and its flush would break it silently.
Tying the free to flush completion would be an upstream hardening, not a fix for a known bug.
Each balloon-out inside a superpage also costs superpages; the extra IOTLB misses for GPU DMA after many balloon cycles are UNVERIFIED.

### 2.8 Can a device still reach a page after Xen frees it?

From source reading, no, if all of these hold:

- the page leaves through one of the reachable paths in 2.3, all of which keep the page on failure or free nothing;
- ATS is off (P2);
- the deferred CPU flush runs before the final `put_page()` (P3);
- the host preconditions P4-P10 hold;
- hardware drops cached superpage entries on a 4 KiB flush, and a live EPT split is safe during DMA (both UNVERIFIED, 2.7).

At domain death Xen releases PCI devices (XS `x86/domain.c:2497`) and IOMMU tables (`x86/domain.c:2503`) before it gives back the domain's memory (`x86/domain.c:2595-2607`). I read these as grep hits in order, not the whole function.
Evidence tier: source reading at pinned commits. No live run, no test and no model.

### 2.9 Attaching a VF to a running qube

libxl decides a domain's passthrough setting when it creates the domain.
If the configuration says nothing, libxl enables passthrough only when PCI or device-tree devices are present at creation (XS `libxl_create.c:1155-1160`).
xl.cfg documents the disabled case: "IOMMU mappings are disabled for the domain and so hardware may not be passed through", and it is "the default if no passthrough hardware is specified" (XS `docs/man/xl.cfg.5.pod.in:618-627`).
Such a domain has no IOMMU context, and libxl does not refuse PoD for it (XS `libxl_create.c:1195-1201`).
libvirt 12.8.0 can set the flag from `<features><xen><passthrough state='on' mode='sync_pt|share_pt'/></xen></features>` (LV `src/libxl/libxl_conf.c:160-172`), but the Qubes template never emits it (QCA `xen.xml:86-90`).
So a Qubes HVM created without PCI devices gets no IOMMU context, while core-admin can still try to attach a device to it once it runs (1.5).
Round 1's review claimed that such an attach succeeds silently, without the VF being bound to the qube's IOMMU tables. The code says otherwise.
`assign_device()` does return 0 for a domain without an IOMMU (XS `xen/drivers/passthrough/pci.c:1593-1600`).
Its only caller, though, is `iommu_do_pci_domctl()` (XS `pci.c:1842`).
That function runs only after `iommu_do_domctl()`, which returns `-EOPNOTSUPP` for such a domain (XS `iommu.c:628-635`).
Every assign, test-assign and deassign domctl goes through that gate (XS `xen/common/domctl.c:919-925`).
libxl reports the result as "cannot be assigned - no IOMMU" (XS `tools/libs/light/libxl_pci.c:1566`).
Only a privileged domain may issue the domctl at all (XS `xen/include/xsm/dummy.h:149-172`), so only dom0's toolstack can cause any of this, never a guest.
By source reading the attach fails closed. That stays UNVERIFIED until experiment E10 shows it, and it is not a vulnerability claim in either direction.
The SR-IOV design must create every VF-candidate qube with `<passthrough state='on'/>`, which also makes libxl refuse PoD for it (P1).
It must never try to attach a VF to a qube created without it; core-admin should refuse that with a clear message rather than leaving it to libxl.
Whether a GPU VF also needs `<e820_host state="on"/>` for its BARs is UNVERIFIED.

## 3. The HVM device model

In Qubes an HVM qube runs QEMU in a stub domain, and libxl builds stub domains as PV guests (XS `tools/libs/light/libxl_dm.c:2073`).
The stub domain builds QEMU 11.1.3 (QSD `.qubesbuilder:11`).
QEMU reaches guest RAM only through its Xen map cache, which consists of foreign mappings made by the stub domain.
A foreign mapping holds a reference to the guest page, so a ballooned page that QEMU still maps stays allocated and goes to nobody else (PV foreign-map reference rule not re-read here: UNVERIFIED).
Xen tells the device model to drop its map cache whenever a page leaves the host p2m (XS `xen/arch/x86/mm/p2m.c:577-578`; also `p2m.c:1138, 1161` and the PoD paths at `p2m-pod.c:668, 874, 1036, 1365`).
The request is set per vCPU (XS `xen/common/ioreq.c:36-48`) and sent before the hypercall returns to the guest (XS `xen/arch/x86/hvm/hypercall.c:187-190`; X419 `hypercall.c:182-185`).
QEMU's global invalidate, `xen_invalidate_map_cache_single()`, unmaps every bucket whose lock count is 0 and skips only locked ones (QEMU `hw/xen/xen-mapcache.c:680-705`).
It logs nothing for the buckets it unmaps; its trace event fires only for DMA entries that are still locked (QEMU `xen-mapcache.c:687-693`).
Qubes' patch `0003-xen-mapcache-Keep-released-DMA-mappings-cached.patch` changes only the per-entry release path, `xen_invalidate_map_cache_entry_unlocked()`. When a foreign DMA mapping's lock count reaches 0, the patch returns before the unmap, to "Keep valid foreign DMA mappings available for subsequent requests" (QSD patch hunk `@@ -601,6 +603,12 @@` in QEMU `hw/xen/xen-mapcache.c`; the upstream lock check and unmap are at `xen-mapcache.c:600` and `:609`).
So the patch does not keep pages across a balloon-out: the global invalidate still unmaps those buckets.
The one difference is a bucket that was locked during the invalidate. With the patch, it stays mapped after its release until the next invalidate.
That delays the release of those pages, which is an accounting matter for qmemman.
If the guest repopulates that GFN in between, QEMU's emulated DMA could still use the old page; that race is UNVERIFIED and stays inside the guest.
Isolation is not affected, because Xen does not free a referenced page.
The VF's own DMA never goes through the device model; it goes through the IOMMU with the qube's tables.
Conclusion: the device model can delay the release of ballooned memory, but it cannot make a freed page reachable.

## 4. The guest

Linux balloons out with `decrease_reservation()` (LNX `drivers/xen/balloon.c:433-452`).
It takes pages from the page allocator with `alloc_page(gfp)` (`balloon.c:445`).
It scrubs each page first (`balloon.c:452`) when `xen_scrub_pages` is set, which defaults to `CONFIG_XEN_SCRUB_PAGES_DEFAULT` (LNX `drivers/xen/mem-reservation.c:19`).
So only free pages leave the guest, and pages a GPU driver pinned for DMA cannot be taken.
The same holds for the swiotlb bounce pool, which is allocated at boot (general Linux behaviour, not re-read here: UNVERIFIED).
Balloon-in uses `increase_reservation()` (`balloon.c:390`).
Growing past the boot size needs memory hotplug through `reserve_additional_memory()` (`balloon.c:264` with hotplug, `balloon.c:372` without).
Whether hotplug works in an HVM guest with passthrough BARs and the host e820 layout is UNVERIFIED.

A buggy driver might free a page while its device still sends DMA to it, and the balloon might then pick that page.
While the page is still mapped, the DMA lands in the guest's own page.
After Xen's unmap and flush, the DMA faults.
Xen frees the page only after the flush, so the damage stays inside the guest.

A hostile driver can point the VF at any guest-physical address.
The IOMMU maps only the guest's own populated pages, and a ballooned address faults like any other unmapped address.
A guest with a device can already do this today with addresses beyond its RAM, so ballooning adds no new capability.
Xen counts IOMMU faults per device and clears Bus Master only at a sustained rate.
The count is halved whenever more than 10 ms passed since the previous fault, and Bus Master is cleared when it reaches `PT_FAULT_THRESHOLD`, which is 10 (XS `pci.c:1181-1206`; XS `xen/include/xen/pci.h:162`).
Xen never resets the count after clearing Bus Master; only later gaps halve it (XS `pci.c:1191-1196`).
Slow faults therefore never stop the device; fast ones stop it for this guest only.
The fault log lines are the experiment observables: VT-d prints `fault addr` (XS `vtd/iommu.c:973, 988`), and AMD-Vi reports `IO_PAGE_FAULT` (XS `amd/iommu_init.c:533-551`).

One residue stays with the guest.
Data the device writes after the guest's scrub and before Xen's flush goes back to the heap with the page.
Xen does not scrub pages that a live domain frees unless `scrub-domheap` is set (XS `xen/common/page_alloc.c:2822-2825`; doc XS `xen-command-line.pandoc:2420-2425`).
This is the guest's own data, and the same rule applies to every qube today.
A host with VF holders could set `scrub-domheap`; its cost is UNVERIFIED.

## 5. VF specifics

A GPU VF's own page tables hold DMA addresses, not host-physical addresses.
In Linux's xe driver, GGTT entries are built from `xe_bo_addr()` (LNX `drivers/gpu/drm/xe/xe_ggtt.c:270`), and the PF gives each VF a GGTT region (LNX `drivers/gpu/drm/xe/xe_gt_sriov_pf_config.c:280, 409-412`).
In an HVM qube without a virtual IOMMU those DMA addresses are guest-physical (UNVERIFIED for each vendor driver).
The IOMMU translates them with the qube's tables, using the VF's own requester ID.
So the IOMMU is the boundary, and a stale GPU page-table entry that points at a ballooned address only faults.
That boundary holds only under P9 and P10: all DMA done for the VF carries the VF's requester ID, and its peer-to-peer traffic is forced up to the IOMMU.

The PF driver, in dom0 or in a GPU driver domain, never sees the qube's guest-physical pages and needs to know nothing about ballooning.
It must not take part in a design where it pins or maps the VF holder's memory.
That is the KVM/VFIO pinning model, and Xen does not need it because the hypervisor keeps the IOMMU in step with the p2m.
Where the PF owner's IOMMU context sits matters (P8).
In a non-strict PV dom0 every RAM page is DMA-reachable with the PF's requester ID, including pages a VF qube just gave back.
VRAM on discrete GPUs is device memory that the PF partitions, and ballooning never touches it.
Scrubbing a VF's VRAM before the VF gets a new owner is the PF's job (UNVERIFIED per vendor).

Shrinking a qube's memory needs no VF reset, because the IOMMU unmap is the revocation.
A reset and scrub are needed only when the VF changes owner.
Xen releases a dying domain's devices before its memory (2.8).
The function-level reset of a VF through pciback on reassignment is UNVERIFIED in Qubes.
Intel iGPU VFs sit behind the graphics DMAR unit; P4 and P5 keep that unit on.
Xen's integrated-graphics quirks cover only old platforms (XS `vtd/quirks.c:209, 244, 272`).
How Xen's VT-d code treats iGPU VF requester IDs is UNVERIFIED.

## 6. Relation to our memory-lending work

Lending keeps lent frames away from the IOMMU.
The README says a lent frame is absent "to emulation, software page walks and the IOMMU" (GV `components/xen-lending/README.md:12`).
The interface says lent types "carry no IOMMU permissions" (GV `components/xen-lending/patches/0001-xen-public-memory-lending-interface.patch:249`).
Revoke clears entries, completes the TLB flush on every CPU, drops references and only then returns, "the order XSA-535 requires" (GV `README.md:14`).

Lending and passthrough exclude each other by design.
A window is refused for a borrower created with the IOMMU enabled, and "Nested virtualization, altp2m and the IOMMU cannot be enabled later" (GV `patches/0001-...patch:287-291`; code at `patches/0004-x86-hvm-memory-lending-servers-and-lending-windows.patch:453`).
P1 creates every VF candidate with the IOMMU enabled, so each qube is either a lending borrower or a VF candidate, decided at creation.

The rule carries over unchanged: flush before release.
Ballooning already gets that order from `guest_remove_page()`, so no lending code is needed for it.
The HVM grant-unmap path (2.3) follows the same order as lending's revoke. The mapping goes and the flush completes before Xen drops the reference that lets the owner free the page.

Two tests carry over in part:

- S08 checks that "no IOMMU entry maps" a lent frame (GV `qa/lend-qa/README.md:18`). Its fixtures parse Xen's `o` debug-key IOMMU dump in the AMD format (GV `qa/lend-qa/fixtures/gen/m_text.py:81-83, 122`). The same parser can check that a ballooned GFN has no IOMMU entry. A VT-d dump format would have to be added, and with shared EPT the dump may not list entries at all: both UNVERIFIED.
- S07's oracle orders events by causality only (GV `qa/lend-qa/lendqa/order.py:1-6`). It could check "IOTLB flush done before page freed" if Xen emitted trace records for both events. I found no such records for the IOMMU (UNVERIFIED). Stock Qubes Xen also has no trace buffer: our lab build adds `CONFIG_TRACEBUFFER=y` as a lab deviation (GV `components/AGENTS.md`, xen-lending row).

The lending harness style also carries over: real hypervisor objects among test doubles, and one-site mutants that named checks must kill.
The lent p2m types, the lending IOREQ server and fault forwarding do not carry over.

## 7. Qubes policy

Two start modes avoid PoD. Both need passthrough on at creation (P1).

Mode A, "start full, balloon down": the qube is built with current memory and maximum memory both equal to maxmem.
That is a template change at QCA `xen.xml:10-19`.
qmemman must find maxmem free at start, which is expensive: the default maxmem of a Linux qube is ten times its memory (QCA `qubesvm.py:279-290`).
The guest then balloons down to qmemman's target, with no guest hotplug needed.

Mode B, "start small, hot-add": the qube reuses the hotplug branch (`xen.xml:13-15`, `hotplug-max`, `static-max`).
It starts at `memory` with no PoD and grows by hot-adding memory.
It needs a guest kernel that hot-adds memory inside an HVM (UNVERIFIED).
Hot-added ranges must stay clear of the PCI holes used by the VF's BARs and the host e820 layout (UNVERIFIED).

Recommendation: mode B where the guest supports it, since core-admin already prefers hotplug; mode A with a modest maxmem otherwise.

qmemman would need:

- a floor for VF holders. Preferred memory is used memory times 1.3, at least 200 MiB and at most the maximum (QCA `algo.py:26-28, 54-60`). A GPU guest pins buffer memory, so the floor should be at least the qube's `memory`, for example through a new `memory-floor` setting; the right value is UNVERIFIED.
- unchanged handling of slow progress: qmemman already marks such domains `no_progress` (QCA `systemstate.py:132, 260, 479`) and skips them (`algo.py:81, 124, 244`).
- a start request of maxmem in mode A, so the domain never starts above what was reserved.

Hot attach of a VF to a running qube works only if the qube was created with passthrough on (2.9), and then never with PoD (XS `x86/iommu.c:781`).
That same creation flag rules out lending for the qube (section 6).

## What would have to change

| Component | Change | Why | Risk |
|---|---|---|---|
| host Xen command line (Qubes installer default, QAN `0001-profile-add-Qubes-OS.patch:65`) | add `iommu=required`; use `dom0-iommu=strict` or put the PF in a GPU driver domain; keep `ats` off | P2, P4, P8 | `dom0-iommu=strict` may break dom0 devices (UNVERIFIED); a missing IOMMU then stops boot |
| host hardware selection | only offer SR-IOV GPUs whose ports, switches and device functions provide ACS (P10) and whose firmware keeps VF work on the VF's requester ID (P9) | a P2P path or a PF-tagged request bypasses the qube's IOMMU tables | both are per platform and UNVERIFIED today |
| `templates/libvirt/xen.xml:10-19, 86-90` | for VF candidates emit `<features><xen><passthrough state='on' mode=.../></xen></features>`; mode A sets current = maximum = maxmem, mode B uses the hotplug branch | P1: an IOMMU context at creation and no PoD | without the element a later attach fails (2.9); a wrong memory branch with passthrough on makes libxl refuse to start, which fails closed (`libxl_create.c:1195-1201`) |
| qubes-core-admin `qubes/ext/pci.py:462-468` | refuse to attach a VF to a running qube that was created without passthrough | a clear error instead of libxl's "cannot be assigned - no IOMMU" | none |
| qubes-core-admin `is_memory_balancing_possible()` (`qubesvm.py:2267-2300`) | allow a PCI HVM when an opt-in feature is set and P1 holds | today any PCI device disables balancing | policy risk if enabled on a host without P2-P10 |
| qubes-core-admin `_default_maxmem()` and the maxmem doc (`qubesvm.py:279-290, 869-871`) | keep 0 by default; document the opt-in | the default stays fixed memory | none |
| qubes-core-admin `use_memory_hotplug()` (`qubesvm.py:2342-2368`) | allow HVM when the guest declares support | mode B | hotplug inside an HVM is UNVERIFIED |
| qubes-core-admin start path (`request_mem`) | request maxmem in mode A | a full start needs maxmem free | start failures on a busy host |
| qmemman (`algo.py`, `systemstate.py`) | a per-qube floor for VF holders; keep `no_progress` handling | GPU guests pin memory | a low floor starves the GPU driver; a high one wastes memory |
| Xen, optional hardening | keep references in `xenmem_add_to_physmap()` when its flush fails; tie IOMMU page-table frees to flush completion; make the unreachable error branch in `memory_exchange()` (`memory.c:848-850`) keep the page | removes fragile error handling and the stated assumption at `x86/iommu.c:673-679` | none known; none of these is needed while P2 holds |
| libxl | nothing | target changes are no-ops without PoD (`p2m-pod.c:315-316`); passthrough comes from libvirt | none |
| stub-domain QEMU | nothing for safety | patch 0003 does not keep pages across a global invalidate (section 3) | accounting delay for buckets locked during a balloon-out |
| guest | `meminfo-writer` and the balloon driver in the VF holder; hotplug for mode B | qmemman needs memory reports | guests without Qubes tools cannot balloon and stay fixed |
| PF driver or GPU driver domain | nothing for ballooning; P9 must be confirmed per device | it never sees guest-physical pages | P9 is UNVERIFIED |
| memory lending | nothing; document that lending and VF candidacy exclude each other at creation | lending refuses IOMMU-enabled borrowers | none |

## Experiment plan

None of our harnesses uses an emulated IOMMU or `igb` today: a search of `qa/` and `components/` for `intel-iommu`, `amd-iommu` and `-device igb` found nothing.
So bed N below is new setup work.

Bed N is a nested Intel bed on the build host.
L0 is KVM with QEMU giving L1 an emulated VT-d, for example `-machine q35,kernel-irqchip=split -device intel-iommu,intremap=on` (option set not re-read here: UNVERIFIED).
The L0 QEMU version must be recorded. This study read QEMU 11.1.3; the round-2 review read 9.0.2.
L0 also adds `-device igb`, QEMU's 82576 model, documented as "useful to test SR-IOV networking without" real hardware (https://www.qemu.org/docs/master/system/devices/igb.html, read 2026-12-11).
It also adds `-device edu,dma_mask=0xffffffffffffffff`, a teaching device with a DMA engine whose registers start at 0x80 and whose default DMA mask is 28 bits (https://www.qemu.org/docs/master/specs/edu.html, read 2026-12-11).
L1 is Xen staging `2886b63d` with a Debian dom0 for upstream behaviour, and the R4.3 lab Xen 4.19.6-7 for Qubes behaviour, booted with `iommu=required`.
L2 is an HVM guest created with passthrough on, current memory equal to maximum memory, and the VF or `edu` device assigned.
Bed A is bare-metal Qubes R4.3.2 on the AMD host with a real DMA-capable PCI device assigned to an HVM qube.

Two properties of QEMU 11.1.3's emulated VT-d shape the plan.
It caches translations per page-table level, including 2 MiB and 1 GiB entries (QEMU `hw/i386/intel_iommu.c:69, 230-238, 403-411`).
A page invalidation drops every cached entry whose own range contains the address (`intel_iommu.c:308-316`).
It reads the IH hint only in the PASID-based path (`intel_iommu.c:3020-3074`), not in second-level page invalidation (`intel_iommu.c:2534, 2587`), and it keeps no paging-structure cache.
So bed N can catch a missing flush, but not a flush that is too narrow for hardware or a wrong IH bit; those need VT-d hardware, which we do not have, or a unit test of the descriptor bits.
One rule applies to every DMA experiment below: a page whose missing flush a run must catch is never the target of a DMA before it is ballooned out, unless priming that exact page is what the run is about (the main run of E3).
A device check before such a run must target a page outside g's 1 GiB-aligned region. The bed can cache 1 GiB entries: Xen shares tables only when VT-d supports every superpage size EPT uses, 1 GiB included (XS `vtd/iommu.c:2314-2317`), and QEMU 11.1.3 advertises second-stage large pages (QEMU `intel_iommu.c:5001`) and looks up cached entries up to that level (`intel_iommu.c:403-411`).

Step 0, bed check on bed N: L1's `xl dmesg` must show VT-d enabled with interrupt remapping, and record whether L2 uses shared EPT (exact log text UNVERIFIED).
In L1 dom0, `echo 2 > /sys/bus/pci/devices/<igb>/sriov_numvfs` must create two VFs that `xl pci-assignable-add` accepts.
That Xen boots and assigns devices on QEMU's emulated VT-d is UNVERIFIED; if it fails, record that and use bed A only.

### E1. Ballooning works while a VF is in use

Steps: start L2 with `memory=maxmem=2048`, `passthrough="sync_pt"` and an `igb` VF; run traffic through the VF; run `xl mem-set L2 1024` and then `xl mem-set L2 2048`, twenty times while the traffic runs.
Proof: `xl list` follows each target; the traffic shows zero errors; `xl dmesg` has zero VT-d fault lines for the VF.
Negative control: start the same guest with `memory=1024`, `maxmem=2048`; libxl must refuse with "IOMMU required for device passthrough but not supported together with PoD" (`libxl_create.c:1195-1201`).

### E2. DMA to a ballooned page faults

Steps: an L2 kernel module allocates a page at guest address g, writes a canary and programs `edu` to DMA into g; it checks that the data arrived.
It then removes g with `XENMEM_decrease_reservation` (one 4 KiB extent) and programs the same DMA to g.
Proof: L1's `xl dmesg` shows one VT-d fault line with `fault addr` equal to g for the `edu` device (`vtd/iommu.c:973, 988`), and no guest page changes. How `edu` itself reports a failed DMA is UNVERIFIED.
Optional proof: an `o` debug-key dump shows no IOMMU entry for g (reuse of S08's parser, VT-d format to be added).
Negative control: the same DMA to a page that is still populated gives no fault line and the data arrives.
E2 primes g on purpose, so it is not the unprimed control that E3 needs.

### E3. The bed detects a missing flush (mutant)

Main run: prime g on purpose, with one DMA to g, so that the emulated IOMMU caches g's own translation. Then balloon g out and DMA to g again.
Run this on stock Xen and on two one-site mutants.
One mutant skips the flush in `iommu_legacy_unmap()` (`iommu.c:461`); the other skips the shared-table flush in `ept_set_entry()` (`p2m-ept.c:979-983`).
Proof: stock Xen prints the fault line for the second DMA. Each mutant prints no fault line for it in its own table mode, because the cached translation is used.
Negative control, an unprimed run: check that the device works with one DMA to a page h outside g's 1 GiB-aligned region, so that no cached 4 KiB, 2 MiB or 1 GiB entry covers g; balloon g out; DMA to g. L2 needs at least 2 GiB so that h and g can sit in different 1 GiB regions.
Each mutant must fault here, because no cached entry exists and the unmap removed the table entry.
If a mutant does not fault, it broke the unmap and not only the flush, and the main run does not isolate the flush.
QEMU 11.1.3 does cache translations (see above). If the L0 QEMU does not, the main run cannot detect a missing flush on bed N, and that limit must be recorded.

### E4. Shared and separate tables

Steps: run E2 and E3 once with `passthrough="share_pt"` and once with `passthrough="sync_pt"` (`libxl_create.c:633-634`).
Proof: the same results in both modes, with the mode recorded from Step 0.
Negative control: each E3 mutant fails only in its own mode.

### E5. Superpage shattering

Round 1's control mutant at `vtd/iommu.c:406` is dropped. It could not fail: shared tables return before reaching it (`vtd/iommu.c:2207-2208`), and separate tables set the same flag again at `vtd/iommu.c:2263`.
Steps: give L2 memory where g lies in a 2 MiB-aligned block that the IOMMU's view maps as one 2 MiB entry: a shared EPT superpage or an IOMMU superpage. Check this with the debug-key dumps before the run; that tooling is UNVERIFIED.
Prime with one DMA to g + 4 KiB only. Never DMA to g before it is ballooned out.
Balloon out only g, then DMA to g, then to g + 4 KiB.
Proof on stock Xen: the DMA to g faults and the DMA to g + 4 KiB succeeds. On bed A with separate tables, `iommu_pt_shatters` rises (`amd/iommu_map.c:335`; needs a Xen built with performance counters: UNVERIFIED).
Negative control: the same run on E3's flush-skipping mutants. g must stay reachable, with no fault line. Because g itself was never primed, only a cached 2 MiB entry covering g can explain that.
If g faults under the mutant, the bed cached no 2 MiB entry, for example because the block was mapped with 4 KiB entries. The run then proves nothing about splits and is recorded as not testable.
Whether a 4 KiB invalidation drops a 2 MiB entry on real hardware, and the IH bit, stay open (open question 1), because QEMU drops every overlapping entry and ignores IH.

### E6. Hostile-guest fault storm

The order of runs matters. Xen never resets a device's fault count after it clears Bus Master, and only a gap of more than 10 ms halves it (`pci.c:1191-1196`).
A count left over from a storm can therefore make the first paced fault clear Bus Master.
Run on a freshly booted bed, in this order:

1. Pre-check: `lspci -vv -s <device>` in L1 dom0 shows Bus Master on.
2. Paced control first: one DMA to ballooned g every 20 ms for 5 s. Bus Master must stay on, because each gap halves the count before the next fault adds one. If it goes off, the fault-rate reading is wrong.
3. Fast storm last: DMAs to g as fast as possible, with intervals read from the timestamps of Xen's fault lines. Proof: once at least 10 faults arrive under 10 ms apart, Bus Master is off. L1 dom0 and a second L2 guest still answer (`xl list` within 1 s, ping).

Never repeat step 2 on the same device after step 3 without a reboot.
Whether re-adding the device in L1 dom0 resets Xen's record is UNVERIFIED.
If the nested bed cannot deliver faults faster than every 10 ms, record that E6 cannot run there and use bed A.

### E7. Device-model map cache

QEMU prints nothing when an invalidate unmaps idle buckets, so E7 cannot rely on a QEMU log line. Its trace event fires only for DMA entries that are still locked (QEMU `xen-mapcache.c:687-705`).
E7 therefore uses two lab builds of the stub-domain QEMU. The instrumented build adds one log line to `xen_invalidate_map_cache_single()` that prints how many buckets it unmapped. The mutant build also ignores `IOREQ_TYPE_INVALIDATE`.
Guest: an HVM qube in the nested Qubes R4.3 lab, with lab-patched core-admin (mode A). It must keep using its emulated disk, for example Linux booted with `xen_emul_unplug=never`, because Qubes HVMs normally use PV block and network drivers that bypass the map cache. That the stub domain still serves an emulated disk then is UNVERIFIED.
Steps: read at least 512 MiB from the emulated disk with `O_DIRECT` into one buffer, so that QEMU maps those guest pages for DMA; free the buffer; then balloon the qube down by at least 1 GiB, to within 200 MiB of its used memory, so that the balloon takes most free pages, the read buffer's included. The balloon picks free pages, so the overlap is likely but UNVERIFIED.
Proof with the instrumented build: the unmapped-bucket counts, summed over every invalidate from the start of the read to the end of the balloon-out, reach at least 256 more than in a baseline window.
Single log lines are expected to be small. Linux balloons at most 512 frames per hypercall (LNX `drivers/xen/balloon.c:134, 441`), so a 1 GiB balloon-out sends about 512 invalidates.
Grant unmaps by Qubes services send more invalidates during the read (`replace_grant_p2m_mapping()` -> `p2m_remove_page()` -> `p2m_remove_entry()`, XS `hvm/grant_table.c:58`, `p2m.c:577-578, 611-619`).
The baseline window has the same length, but neither the read nor the balloon-out; it bounds those background unmaps.
The qube's memory in `xl list` also falls to within 16 MiB of the target within 10 s. The round-3 review read that `xl list` prints current plus outstanding memory (`tools/xl/xl_info.c:503-504`) and that Xen lowers a domain's page count only when a page's last reference goes (`page_alloc.c:2813`); I did not re-read either: UNVERIFIED.
Negative control with the mutant build: the qube's memory stays at least 128 MiB above the target after 10 s, because the still-mapped buckets keep their pages.
If the mutant's memory also reaches the target, the run mapped too few ballooned pages to tell the builds apart. Raise the DMA volume and repeat before drawing any conclusion.
The 1 MiB bucket size on 64-bit hosts is taken from the round-3 review and not re-read: UNVERIFIED.
Extra case: keep one emulated DMA mapping locked during the balloon-out. Its pages must stay allocated until it is released and the next invalidate runs, which is the behaviour patch 0003 changes (section 3).
Running without patch 0003 is not a control, because patch 0003 does not affect the global invalidate.
Whether the lab can swap the stub-domain QEMU is UNVERIFIED.

### E8. Real AMD-Vi hardware (bed A)

Steps: assign a DMA-capable NIC to an HVM qube in mode A, created with passthrough on (an SR-IOV NIC VF if the host has one: inventory UNVERIFIED); run E1, and run E2 with a module that points the NIC's receive ring at g.
Proof: `xl dmesg` shows an AMD-Vi `IO_PAGE_FAULT` for g (`amd/iommu_init.c:533-551`; the same symptom as issue #11263), and traffic otherwise continues.
Negative control: the receive ring pointed at a populated page gives no fault.
AMD-Vi never shares tables, so this covers the separate-table path on hardware, while bed N covers shared EPT on an emulator.

### E9. Qubes policy, after E1-E8

Steps: core-admin patched for P1 and mode A or B, plus a qmemman floor; start a VF holder and load it.
Proof: qmemman logs `mem-set domain N to M` for the VF holder; `xl dmesg` has no PoD messages; the qube never drops below its floor.
Negative control: an unpatched core-admin leaves the qube at fixed memory, as today.

### E10. Attaching a VF to a qube created without passthrough (round-2 finding F2)

Steps on bed N: create HVM guest Q0 with no PCI device and no `passthrough` setting, with `memory=1024`, `maxmem=2048` (PoD); create Q1 the same way but with `passthrough="sync_pt"` and `memory=maxmem=2048`.
Make two `igb` VFs assignable, run `xl pci-attach Q0 <VF1>` and `xl pci-attach Q1 <VF2>`, then repeat through libvirt with `virsh attach-device`.
Proof of the source reading: the Q0 attach fails with "cannot be assigned - no IOMMU" (`libxl_pci.c:1566`); `xl pci-list Q0` is empty; VF1 is still listed by `xl pci-assignable-list`; Q0 never sees the device.
Negative control: the Q1 attach must succeed and the guest must reach VF2 with DMA. If Q1 fails too, the bed cannot attach at all and Q0's refusal proves nothing.
If Q0's attach reports success, or `xl pci-list Q0` lists VF1, round 1's review claim holds. Then stop, record it, and run E2 from Q0 to see where its DMA lands, before writing any claim.

### E11. XENMEM_exchange from a VF holder is refused (round-3 finding F1)

Round 2's E11 injected a failure into the `XENMEM_exchange` removal path from an HVM guest. HVM guests never reach that path (2.3), so that version is dropped.
Steps on bed N: an L2 module in the VF-holding HVM guest calls `XENMEM_exchange` with one 4 KiB input extent at g and one output extent.
Proof: the call returns `-EOPNOTSUPP` (-95). g keeps its page: an `edu` DMA to g still lands, and `xl dmesg` shows no fault line.
Negative control, a correct PV call that can reach `steal_page()` and pass it: in a PV guest on the same L1 host, take one free page, remove every page-table mapping of it, and pass its machine frame number, not its guest frame number, as the input extent.
A PV guest has no p2m translation, so `memory_exchange()` looks the input up as a machine frame (XS `memory.c:776-782`).
`steal_page()` then needs the caller to own the page and the page to hold only its allocation reference besides the one `steal_page()` takes (XS `mm.c:4419-4435`). A page still mapped by a PV page-table entry fails with `-EINVAL`.
Afterwards the module restores the guest's frame mapping and page-table entry with the returned frame. Linux's `xen_create_contiguous_region()` does all of this and can be called instead.
Proof for the control: the PV call reports one extent exchanged. If it fails, the HVM refusal cannot be attributed to `steal_page()`'s check of external paging (`mm.c:4414-4415`).

## Open questions

1. Do VT-d and AMD-Vi hardware drop a cached 2 MiB or 1 GiB IOTLB entry when Xen flushes one 4 KiB address inside it, and is replacing a large EPT entry with a sub-tree safe while a device DMAs (XS `p2m-ept.c:893-904`)? Bed N cannot answer either; it needs VT-d and AMD-Vi hardware or the specifications.
2. Is the IH bit set correctly when tables change? QEMU ignores it, so this needs VT-d hardware or a descriptor unit test.
3. What does `populate_physmap()` do in full, including `extent_order > 0` (2.4)?
4. Do the target GPUs' VFs use ATS? Xen keeps ATS off, and P2 keeps it off.
5. Which requester ID does GPU firmware (Intel GuC, AMD) use for work done for a VF (P9)?
6. Do the target platforms provide ACS on every port, switch and SR-IOV device above a GPU VF (P10)?
7. Does Linux memory hotplug work in an HVM guest with passthrough BARs and the host e820 layout (mode B)?
8. What memory floor does a VF-holding qube need under real GPU load?
9. Which published R4.3 Xen builds contain the XSA-535 patches (4.19.6-6 builds made before `e6c3642`)?
10. How would an IOMMU-dump check like S08's see shared EPT/VT-d tables?
11. Does nested Xen boot and assign devices on QEMU's emulated VT-d on the build host, and can it deliver faults faster than every 10 ms (E6)?
12. What do `scrub-domheap` and `dom0-iommu=strict` cost on a Qubes host?
13. Does Xen still assign an iGPU VF behind a graphics DMAR unit that it switched off without `iommu=required` (P4)?
14. What is the root cause of issue #11263, and does it affect mode A on AMD?
15. Does a GPU VF need `<e820_host state="on"/>` for its BARs when it is attached after start (2.9)?
16. Does any reachable path overwrite or remove a `p2m_map_foreign` entry without holding its own reference on the foreign frame? The mapping's reference is released when the entry is written, before the IOTLB flush (XS `p2m-ept.c:43-48`, `asm/p2m.h:1089`), and `XENMEM_remove_from_physmap` is safe only because it holds its own reference (2.3). I did not audit the other paths, for example `p2m_add_foreign()` replacing an existing foreign entry. This matters only for a VF holder that also has foreign-map privilege, not for an ordinary app qube.

## Experiments run after the review

Added at publication. After the reviews in the table at the end, the SR-IOV pool's test bed ran four of the experiments above: E1, E10, E2 and E11. This section was not reviewed. Each experiment ran once, on nested Xen 4.19.5 inside QEMU 8.2.2, with QEMU's emulated VT-d IOMMU (snoop control on) and emulated devices: an `igb` network card with two VFs, and QEMU's `edu` test device for DMA. No security claim is made. The records are masked copies in `components/sriov-vf-pool/evidence/bed/mem/`, and the table names each file there. A file named as a receipt member is in `components/sriov-vf-pool/receipt.tar.xz`, with the run's scripts and configs.

The bed differs from the plan in three ways. Its dom0 is Qubes R4.3 (qubes-core-dom0 4.3.51), where guests that `xl` creates on its own do not start, so Qubes qubes stood in for the plan's `xl` guests. The two qubes with a device, sriov-vf1 and sriov-edu, have a fixed `memory` with `maxmem` 0 and got their IOMMU from the device assigned at creation, not from `passthrough="sync_pt"`. Their passthrough mode was not observed: libxl's settings for a qube that libvirt created have no `passthrough` key, so shared EPT and VT-d tables follow only from the source and from `xl info`, which lists `iommu_hap_pt_share`. And QEMU 8.2.2 is older than the 11.1.3 that this study read for QEMU's cache.

| Check | Result | Evidence |
|---|---|---|
| E1: memory down and back up on a qube that holds a VF | On the HVM qube sriov-vf1, which holds a VF assigned at creation and has an 800 MiB static maximum, `xl mem-set` moved the memory down and back up 35 times, in three passes. `ping -i 0.05` ran from the VF to the network card's PF in dom0 during 31 of the 35 cycles and part of one more. In pass 1, ping's 1500 s limit (`-w 1500`) ended it during cycle 7's down phase, so the rest of cycle 7 and cycles 8 to 10 ran without traffic. All 46335 echo requests were answered. About 3144 of them were sent in pass 3's first 180 s, before its ballooning began: the VF's packet counters grew by 3144 in that time. The VF counted 0 errors and 0 drops, and Xen's log had 0 VT-d fault lines. | `e1-setup.txt`, `e1-run.txt`, `e1-collect.txt`, `e1-pass2.txt`, `e1-pass3.txt`, receipt member `bed/mem/guest/e1-start.sh` |
| E1: the targets | Not every target was reached. The run counts a target as reached when the memory comes within 10 MiB of a low target, or within 20 MiB of the high one, before a time cap. 400 MiB was never reached within 180 s: in 10 cycles the lowest value was 432 MiB. 650 MiB was reached within 150 s in 16 of 25 down phases, and 800 MiB in 34 of 35 up phases. | `e1-run.txt`, `e1-pass2.txt`, `e1-pass3.txt`, receipt member `bed/mem/share/e1-balloon.sh` |
| E1: the PF's receive errors | The PF in dom0 counted receive errors in every pass, 558 at the end, all of them length errors. They grew at about the same rate with traffic alone (0.57% of received packets over 180 s) as with traffic and ballooning (0.68%), so they come with the traffic on QEMU's emulated `igb`, not with ballooning. Which frames they are is not shown. | `e1-run.txt`, `e1-collect.txt`, `e1-pass2.txt`, `e1-pass3.txt`, `pf-errors.txt` |
| E1: negative control | `xl create` of an HVM guest with `memory=512`, `maxmem=1024` and a VF was refused before any domain existed, with libxl's text "IOMMU required for device passthrough but not supported together with PoD", the text that this study quotes. | `e1-neg.txt` |
| E10: why Qubes qubes stood in | The plan's guests, created by `xl` alone, did not start: libxl wanted a QEMU in dom0, which Qubes dom0 does not have, and with `vnc=0` and `sdl=0` the stub domain timed out. | `e10-attempt1.txt`, `e10.txt`, receipt members `bed/mem/share/e10-q0.cfg` and `bed/mem/share/e10-q1.cfg` |
| E10: attach to a qube created without an IOMMU | Refused: `xl pci-attach` of a VF to sriov-ctl1, which had no PCI device and `maxmem` 4000, printed "PCI device 0000:01:10.2 cannot be assigned - no IOMMU?" and returned 1. The VF stayed in `xl pci-assignable-list`. | `e10b-ctl1.txt` |
| E10: positive control | The same attach to sriov-vf1, which had an IOMMU from creation, returned 0, and its stub domain registered the VF. About 75 s after the attach (a 60 s poll in dom0, then a 15 s wait in the guest), the guest's `lspci` still did not show the hot-added device. Nothing used it, so this shows the attach only, not guest DMA. | `e10b-vf1.txt` |
| The DMA tool for E2 and E11 | QEMU's `edu` device, assigned at creation to the HVM qube sriov-edu (800 MiB, `maxmem` 0), and a guest kernel module, `edudma.c`, which DMAs a pattern into a page g whose 3 neighbour pages hold a canary. The module does its work while it loads and then declines to stay loaded, so `insmod` returns 1 by design. | `edu-check.txt`, `e2-setup.txt`, `edudma.c` |
| E11: `XENMEM_exchange` of one 4 KiB extent at g | Returned -95 (EOPNOTSUPP). A DMA to g afterwards landed in full (4096 of 4096 bytes), the neighbours kept their canary, and Xen's log had no VT-d fault line. | `e11-e2.txt` |
| E2: negative control | A DMA to a page that was still populated landed in full, with no fault line. | `e11-e2.txt` |
| E2: DMA to g after `XENMEM_decrease_reservation` removed it | Xen logged exactly one VT-d fault, in two lines: `[DMA Write] Request device [0000:02:00.0] fault addr 129000`, a DMA write from `edu` at 0x129000, which is g, then `reason 05 - PTE Write access is not set`. The 3 neighbour pages kept their canary, and after `XENMEM_populate_physmap` gave g a new page, that page held none of the faulting DMA's bytes. | `e11-e2.txt` |
| E2: how `edu` reports the failed DMA | It does not: its command register cleared as usual, and the module saw no error. | `e11-e2.txt`, `edudma.c` |

### What the experiments narrow

- E1: on this bed, a qube that holds a VF was ballooned down and up 35 times, with light traffic on the VF during 31 of them and part of one more. There was no VF error, no lost packet and no VT-d fault, and libxl refused PoD with a VF, as section 2.1 reads the source. It does not show that ballooning never touches a page that a device is using: the traffic was light, at most 20 echo requests a second, and the low targets were often not reached.
- E10: the attach path behaves as the source reading behind round 2's finding F2 says: a qube created without an IOMMU cannot get a device by `xl pci-attach`. The libvirt path and the positive control's guest DMA were not run.
- E2: on QEMU's emulated VT-d, a DMA write to a page that the guest gave back to Xen faulted at that page's address and changed nothing that was checked. This covers one page, one direction (the device writes) and no concurrency. It also settles the UNVERIFIED point in E2's proof: `edu` does not report the failure.
- E11: an HVM guest's `XENMEM_exchange` was refused with -95, and the page stayed in place for DMA. The PV control did not run, so the run does not show which check refused the call.
- Open question 11: its first part, nested Xen assigning devices on QEMU's emulated VT-d, was answered by the bed's first run, and E2 shows that the emulated IOMMU reports a DMA fault to Xen's log. Its second part, the fault rate (E6), stays open.

Questions 1 and 2, on how real VT-d and AMD-Vi hardware treat a cached large IOTLB entry, a large EPT entry that is replaced while a device DMAs, and the IH bit, stay open: QEMU's model cannot answer them. Question 3 stays open, since E2 repopulated one 4 KiB page only. Question 10 stays open, since E2's optional IOMMU table dump was not run. Question 16 stays an open question: no experiment touches it. Questions 4 to 9 and 12 to 15 were not tested.

### Not run

| Experiment | Why |
|---|---|
| E3, E4 and E5 | They need one-site mutant builds of the bed's exact Xen (4.19.5-2), and QEMU's cache behaviour checked for 8.2.2, the version the bed runs |
| E6 | The fault storm is an availability question, outside this study's claim |
| E7 | It needs instrumented builds of the stub domain's QEMU |
| E8 | It needs a spare DMA-capable device on a bare-metal AMD-Vi host |
| E9 | It needs the core-admin policy change |
| E10 with `xl`-created guests | They do not start on this Qubes dom0: there is no dom0 QEMU, and then the stub domain's start-up timed out. Qubes qubes stood in |
| E10 through libvirt (`virsh attach-device`) | Not tried |
| E11's PV control | The bed has no PV guest |
| E2's optional IOMMU table dump | Not attempted |

## Round 2

Each finding of the review of round 1, with what the code showed and what changed in round 2. The F1 row was corrected in round 3; it stays here with the correction noted.

| Finding | Outcome | Evidence | Change in the study |
|---|---|---|---|
| F1 (blocker): other exits bypass `guest_remove_page()` and do not fail closed | partly confirmed in round 2. `GNTTABOP_transfer` was refuted for our case: HVM and PVH guests get `-ENOSYS`. Round 2 also called `XENMEM_exchange` reachable with a fail-open error branch. Round 3 corrected that: HVM and PVH guests never get past `steal_page()` (Round 3, F1). | XS `hvm/hypercall.c:22-35, 41-62`; `hypercall-defs.c:248, 257`; `memory.c:648, 737, 801, 836-851`; `grant_table.c:1870-1887`; round 3: XS `mm.c:4414-4415`, `hvm.c:625` | the universal claim is retracted; section 2.3 lists every exit; E11 is now a refusal check |
| F2 (blocker): a qube without boot-time devices gets no IOMMU, and a hot-attach returns 0 without binding the VF | partly confirmed: the default is passthrough off, PoD is then allowed, and the template has no `<passthrough>`. The silent attach is refuted by source reading: the domctl returns `-EOPNOTSUPP` before `assign_device()`, and only dom0's toolstack can issue it. The round-3 review confirmed this refutation. | XS `libxl_create.c:1155-1160, 1195-1201`; `xl.cfg.5.pod.in:618-627`; `iommu.c:628-635`; `pci.c:1593-1600, 1842`; `domctl.c:919-925`; `libxl_pci.c:1566`; `xsm/dummy.h:149-172`; LV `libxl_conf.c:160-172` | precondition P1; section 2.9; template and core-admin changes; experiment E10. The refutation is UNVERIFIED live until E10, and no vulnerability is claimed either way. |
| F3 (major): E5's control mutant cannot fail | confirmed | XS `vtd/iommu.c:2207-2208, 2263`; QEMU `intel_iommu.c:308-316, 403-411, 2534-2587, 3020-3074` | E5 rewritten (and again in round 3) |
| F4 (major): mandatory IOMMU options missing; the firmware requester ID is a condition, not a footnote | confirmed. The stock Qubes command line sets no IOMMU option. Whether a switched-off graphics unit leaves VFs untranslated is UNVERIFIED. | XS `iommu.c:34, 42-46, 55, 80-82, 581`; `vtd/iommu.c:60, 826-842`; `x86/iommu.c:38, 470-481`; QAN `0001-profile-add-Qubes-OS.patch:65`; QVX `config:123-125` | Preconditions section P4-P9; open question 13 |
| F5 (major): batched flush drops references on error; table frees during balloon-out | the code is confirmed in both parts. Part 1 matters only with ATS, because without ATS a flush cannot fail. Part 2 does not break the order in staging, because the free runs in an idle-context tasklet after the synchronous flush. | XS `memory.c:1010, 1044-1063`; `qinval.c:180-212, 230-241`; `amd/iommu_cmd.c:57-87`; `vtd/iommu.c:2234-2255`; `x86/iommu.c:673-694, 746`; `softirq.c:57-68`; `tasklet.c:5` | ATS off made a hard precondition (P2); the fail-closed claim is restricted to the paths in 2.3; section 2.7 rewritten; the hardening is listed |
| F6 (minor): the fault threshold decays, and E6's control cannot fail | confirmed | XS `pci.c:1181-1206`; `pci.h:162` | section 4 corrected; E6 rewritten (and again in round 3) |
| F7 (minor): patch 0003 does not block the global invalidate, and E7's control cannot fail | confirmed against QEMU 11.1.3, the version Qubes builds | QEMU `hw/xen/xen-mapcache.c:680-705`; QSD patch 0003 | section 3 corrected; E7 rewritten (and again in round 3) |

## Round 3

Each finding of the review of round 2, checked against the code, with what changed in round 3.

| Finding | Outcome | Evidence | Change in this study |
|---|---|---|---|
| F1 (major): `XENMEM_exchange` is unreachable for x86 HVM and PVH, so `memory.c:848-850` is not a VF-holder path, and E11 cannot work | confirmed. Going further than the review: the branch is unreachable for x86 PV too, whose removals always return 0, and Arm's `steal_page()` also refuses. So the branch is dead in staging, not a PV/Arm fail-open path. | XS `mm.c:4406-4415`; `hvm.c:625`; `paging.h:76`; `memory.c:801`; `physmap.c:57-64`; `arm/mm.c:103-106`; X419 `mm.c:4374-4383` | answer, 2.3, 2.6, 2.8, preconditions P2, section 6 and the change table updated; the `memory_exchange()` fix moved to optional hardening; E11 replaced by a refusal check with a PV control |
| F2 (major): E5's control and E3's "unprimed" control are primed | confirmed: E5 primed g itself, and E2, cited as unprimed, DMAs to g before ballooning | QEMU `intel_iommu.c:230-238, 308-316, 403-411` | E5 primes only g + 4 KiB; E3's control is a separate unprimed run with the device check in another 2 MiB block; a priming rule added to the plan |
| F3 (major): the answer claims more than the code reading established | confirmed. Xen's own comment at the EPT split asks for a paused domain and no in-flight VT-d DMA. | XS `p2m-ept.c:893-904, 979-983`; `vtd/iommu.c:771` | the answer now lists three UNVERIFIED items: hardware 4 KiB invalidation of cached superpages, live EPT splits, and `populate_physmap()`; 2.7 and 2.8 say the same |
| F4 (minor): table 2.3 misses grant unmap and `p2m_add_page()` displacement, misattributes `shared_info` relocation, and the preconditions lack ACS | confirmed. One correction to the review: `x86/domain.c:1068-1094` is `arch_domain_soft_reset()`, which is HVM-only and toolstack-driven, not a PV path. | XS `hvm/grant_table.c:37-66`; `grant_table.c:1539-1542, 1566, 1619`; `p2m.c:688-690, 701-704, 2042-2047, 2135, 2141`; `x86/domain.c:1068-1094`; `pci.c:584-609, 815` | rows added and corrected in 2.3; precondition P10 and a hardware-selection row in the change table; open question 6 |
| F5 (minor): E7 relies on a log line QEMU does not print and has too little DMA; E6's control can trip on a carried-over count | confirmed | QEMU `xen-mapcache.c:687-705`; XS `pci.c:1191-1196` | E7 uses an instrumented build, at least 512 MiB of emulated DMA and numeric thresholds; E6 runs the paced control first on a fresh boot and never after a storm |

Items that remain UNVERIFIED after round 3, as both reviews also note:
- hardware invalidation rules for cached superpages and live splits (open question 1);
- vendor firmware requester IDs (P9) and ACS on real platforms (P10);
- the full bodies of QVX 0508 and 0509, and of `domain_relinquish_resources()` (`x86/domain.c:2497-2607`, read as grep hits);
- `populate_physmap()` (open question 3);
- exact line numbers in core-admin's Python files and in the Linux 7.4.0 tree;
- all live behaviour on beds N and A.

## Round 4

Each finding of the review of round 3 (verdict ACCEPT-WITH-FIXES, four minor findings), checked against the code, with what changed in round 4.

| Finding | Outcome | Evidence | Change in this study |
|---|---|---|---|
| F1: E11's PV control passes a guest frame number and a page still mapped by the guest, so it fails with `-EINVAL` | confirmed | XS `memory.c:776-782`; XS `mm.c:4419-4435` | E11's control now passes a machine frame of a page with no page-table mapping, or calls `xen_create_contiguous_region()` |
| F2: E3's unprimed control can still be covered by a cached 1 GiB entry | confirmed | XS `vtd/iommu.c:2314-2317`; QEMU `intel_iommu.c:403-411, 5001` | h now lies outside g's 1 GiB-aligned region; the priming rule says the same for every device check |
| F3: E7 expects one log line of 256 or more, but invalidates come in many small batches | confirmed | LNX `balloon.c:134, 441`; XS `hvm/grant_table.c:58`, `p2m.c:577-578, 611-619` | E7 sums the counts over the read and the balloon-out, against a baseline window that bounds background grant-unmap invalidates |
| F4: table 2.3 lacks `XENMAPSPACE_gmfn_foreign` displacement and overstates `XENMEM_remove_from_physmap` for foreign GFNs | confirmed. One citation in the review is off: `p2m-ept.c:140` is the type-to-permissions switch. The foreign reference is released in `p2m_entry_modify()` when the entry is written (`asm/p2m.h:1089`, called from `p2m-ept.c:47` and `p2m-pt.c:132`), which is before the IOTLB flush. The path still frees only after both flushes, because of the caller's own reference. | XS `p2m.c:1972-2012`; `memory.c:1781-1786`; `asm/p2m.h:1045, 1089`; `p2m-ept.c:43-48` | new row for `p2m_add_foreign()`; the `XENMEM_remove_from_physmap` row split into own RAM and foreign GFNs; open question 16 for foreign entries released without a caller reference |

The review's own UNVERIFIED list matches the open questions and the Round 3 list, and nothing on it was resolved in this round.

## Reviews

Rounds 1, 2 and 3 were each reviewed by an adversarial reviewer, who tried to refute the study. The sections "Round 2", "Round 3" and "Round 4" above give each finding, the code that settles it, and the change.

| Round reviewed | Reviewer | Verdict | Findings | What happened |
|---|---|---|---|---|
| 1 | Gemini (`google/gemini-4-carbon`), direct | REJECT | 7: 2 BLOCKER, 3 MAJOR, 2 MINOR | changed in round 2 (section "Round 2") |
| 2 | Gemini (`google/gemini-4-carbon`), direct | REJECT | 5: 3 MAJOR, 2 MINOR | changed in round 3 (section "Round 3") |
| 3 | Gemini (`google/gemini-4-carbon`), direct | ACCEPT-WITH-FIXES | 4 MINOR | all four applied in round 4 (section "Round 4") |
| 4 | no new review | - | - | a checker confirmed that all four fixes are in; the study stands on review 3's verdict and those fixes |
| 1 to 4 | Fable | not launched (incomplete) | - | - |
