# SR-IOV GPU virtual functions for qubes: extending the `sriov-pool` extension

Status: draft design, round 6, opt-in and experimental. Rounds 1 to 3: 2026-12-11 and 2026-12-12. Rounds 4 to 6: 2026-12-12 (UTC).
Reviews rejected rounds 1 to 4 and accepted round 5 with three code fixes, which round 6 makes. Sections 11 to 15 list every finding, the code that confirms it and what changed.
Nothing in this page has run on Xen, on Qubes OS or on a real virtual function (VF).
The prototype's unit tests use a fake sysfs tree, a fake libvirt and fake qubes, plus a real `qubes.Qubes` save and load, the real core-admin event dispatcher and the real Admin API handler that lists assigned devices.

## What v1 does, and its limit

This page proposes how Qubes OS can give SR-IOV virtual functions (VFs) of a GPU to qubes when they start.
It extends qubes-core-admin pull request #1013, which gives each new disposable a free VF.

In v1, a qube with the `sriov-pool` feature gets a VF of the pool when it starts, and gives it back when it stops.
An unnamed disposable gets its VF when it is created, as in PR #1013.
The extension is the only way a pool VF reaches a qube; every other route is refused before anything is attached (section 2.2).
A VF is used from the moment it is leased, whether the qube then starts or not, and it stays used until dom0's next cold boot.
A used VF goes to no other qube. Only a persistent qube (an AppVM or a StandaloneVM) may get back the VF that it used last.
The reason is that Linux v7.3 gives dom0 no reliable way to see that the GPU driver has cleaned a VF (section 3).

The limit follows directly.
With N VFs, at most N different qubes can get a VF between two cold boots of dom0.
Every disposable run counts as a different qube, named disposables included.
Up to N persistent qubes can keep using their own VFs for as long as dom0 runs.
Marek's case of 12 qubes sharing 7 VFs does not work in v1; it needs the kernel interface proposed in section 4.

Each pool PF is named by its PCI address and has an explicit profile.
The profile `xe` takes integrated Intel GPUs with the upstream `xe` driver and checks them.
The profile `generic` takes any other SR-IOV PF without device checks and with no reset guarantee (section 2.7).
Everything stays inside the extension that PR #1013 adds, `qubes/ext/sriov.py`, plus a one-line hook in qubesd and a helper moved out of a function in `qubes/ext/pci.py`.

A prior-art survey of 2026-12-11, not published in this repository, explains why this builds on PR #1013, Xen 4.19 as R4.3 ships it, and the upstream Linux `xe` driver.

## Sources read

| Source | Version | Read (UTC) |
|---|---|---|
| qubes-core-admin PR #1013 head | `b4f3f4ceef9b7e8627eeb17a5d2eabfb41232828`, one commit on `release4.3` at `16d5a7333423497c0dcfd4ced50a69e958b0743b` ("version 4.3.53") | 2026-12-11 22:40 to 2026-12-12 00:55 |
| PR #1013 conversation | 5 comments, the last at 2026-12-11 12:55; no reviews | 2026-12-11 22:40 |
| qubes-core-admin around the PR | the same tree, including `qubes/events.py`, `qubes/ext/__init__.py`, `qubes/devices.py`, `qubes/api/__init__.py`, `qubes/api/admin.py`, `qubes/app.py`, `qubes/features.py`, `qubes/tools/qubesd.py`, `qubes/vm/dispvm.py`, `linux/system-config/tmpfiles-qubes.conf`; `qubes/tools/qubesd.py` also on `main` at `d6f47cb426bfe65aff8cc444d37cde7e147d5c3d` | same |
| Linux | tag `v7.3`: the `xe` SR-IOV PF code and `xe_device.c`, `drivers/vfio/pci/xe/main.c`, `drivers/pci/iov.c`, `drivers/xen/xen-pciback/`, `Documentation/ABI/testing/sysfs-driver-intel-xe-sriov` | 2026-12-11 23:00 to 2026-12-12 00:55 |
| Xen | tag `RELEASE-4.19.4`: `xen/drivers/passthrough/pci.c`, `iommu.c`, `vtd/dmar.c`, `xen/common/page_alloc.c`, `xen/include/public/sysctl.h`, `tools/libs/light/libxl_pci.c`, `libxl_create.c` | 2026-12-11 23:00 to 2026-12-12 00:20 |
| libvirt | tag `v10.5.0` (the version in QubesOS/qubes-core-libvirt `release4.3`): `src/node_device/node_device_udev.c`, `include/libvirt/libvirt-nodedev.h` | 2026-12-11 23:45 |
| qubes-core-admin-client | `release4.3` at `57a4b6c6baff05217abf071452da141e5a800f33`: `qubesadmin/app.py`, `qubesadmin/backup/restore.py`, `qubesadmin/tools/qvm_device.py` | 2026-12-12, checked against the branch head at 02:05 |
| qubes-core-admin-linux | `release4.3` at `261db2ec539d01749966ecec7ef3466cb7eaad79`: `dracut/modules.d/90qubes-pciback/qubes-pciback.sh` | 2026-12-12 01:55 |

File and line references below point into these trees.
"Code reading" marks behaviour that I read in the source but did not run.

## 1. What PR #1013 does today

PR #1013 ("Add sriov-pool extension: SR-IOV VF per disposable") was opened by Zrubi (Laszlo Zrubecz) on 2026-12-11 against `release4.3`.
It is one commit that touches 9 files, with 630 lines added and none removed.

How it works, at `b4f3f4ce`:

1. `qubes/ext/sriov.py:41` names the feature `sriov-pool`. Its value is a `<vendor>:<device>` selector in hexadecimal, such as `8086:7d55` (`parse_selector()`, lines 46-60).
2. `find_virtual_functions()` (lines 73-105) lists the devices under `bus/pci/devices` that have a `physfn` link and matching `vendor` and `device` files, as port IDs sorted by PCI address.
3. `_holds()` (lines 108-119) and `is_in_use()` (lines 122-143) count a VF as taken when any qube other than dom0 has it assigned or attached, including by device ID with port `*`. "Assignments of halted qubes count too." (line 125).
4. `on_domain_dispvm_created()` (lines 169-198) gives a new disposable the first free VF of its template's selector, as a `required` assignment, and raises when none is free.
5. `qubes/vm/dispvm.py:844-852` fires the new event `domain-dispvm-created` right after `create_on_disk()`. If a handler raises, `gen_disposable()` calls `_auto_cleanup()` and re-raises (line 851), so no half-created disposable stays behind.
6. `qubes/tests/devices.py:361`, `test_038_assign_visible_before_first_suspension`, pins that `DeviceCollection.assign()` adds the assignment (`qubes/devices.py:253`) before its first `await`.
7. `qubes/tests/ext_sriov.py` (319 lines) tests this on a fake sysfs tree.

It does not create VFs or bind them to pciback, it serves disposables only, and it does not deal with a VF's state between two owners.

Marek Marczykowski-Górecki asked on 2026-12-11 whether the PR should work for non-disposables too.
He described 12 qubes sharing 7 VFs: "With dynamic assignment, you can start them at any time, and if no VF is available, simply shutdown _any_ other qube that uses some, to free a slot."
Zrubi answered that the current method "not interfere with the static assignments, as it's only using the really free ones", and that he wants the PR to stay small.
This design extends the pool to all qubes, keeps the creation-time path for disposables, and takes pool VFs out of static use; freeing a slot for a different qube needs section 4.

## 2. The v1 design

### 2.1 Pieces

| Piece | File | Change |
|---|---|---|
| `SRIOVPoolExtension` | `qubes/ext/sriov.py` | Leases at `domain-dispvm-created` and `domain-pre-start`, releases at `domain-shutdown` and `domain-start-failed`, refuses other routes and hides leases from Admin API clients (section 2.2), checks leases that a qube already has (section 2.11), handles `domain-delete`, the preload features and `default_dispvm` (section 2.3) and the new app event `qubesd-start` (section 2.14). |
| `VFManager` (new class) | `qubes/ext/sriov.py` | Sets up listed PFs once per boot, keeps the record, and refuses everything once the record is inconsistent. |
| Record and boot marker | `/run/qubes/sriov-pool.json`, `/run/qubes/sriov-pool.boot` | The state of every pool VF and PF in this boot (section 2.5). |
| `attached_libvirt_names()` (moved) | `qubes/ext/pci.py` | The XML parsing from `on_device_list_attached()`, moved into a function that `sriov.py` also uses. No change in behaviour. |
| qubesd | `qubes/tools/qubesd.py` | Fires `qubesd-start` once after loading, before it accepts Admin API calls. |
| Device collection | `qubes/devices.py` | Unchanged. |

### 2.2 One route for a pool VF

A pool device is any of these:

- a PF listed in a dom0 feature `sriov-vfs.<PF port ID>`, or a PF in the record;
- a VF in the record, matched by its address, also after its PF's feature was removed;
- an existing or possible VF of a listed PF or of a PF in the record, so the VFs of a PF whose setup failed stay pool devices after its feature is removed. qubesd computes the possible addresses from the PF's `sriov_offset`, `sriov_stride` and `sriov_totalvfs` with the kernel's routing-ID arithmetic (`pci_iov_virtfn_bus()` and `pci_iov_virtfn_devfn()`, `drivers/pci/iov.c:24-38`), so the check holds before qubesd creates the VFs;
- while the pool is disabled (section 2.5), any VF, because the record may then be lost.

Each check of a device against the pool first runs the audit of section 2.5, so a failed setup or a changed VF count disables the pool before the check answers.

The extension's lease is the only way a pool VF reaches a qube, and no qube gets a pool PF (section 2.7).
Static assignments, `qvm-pci attach`, auto-attach and ask-to-attach assignments, and assignments by device ID with port `*` are refused, at three points.

1. The Admin API. `admin.vm.device.pci.Assign`, `admin.vm.device.pci.Attach` and `admin.vm.device.pci.Set.assignment` call `fire_event_for_permission()` before they call `assign()`, `attach()` or `update_assignment()` (`qubes/api/admin.py:1565-1574`, `1638-1645`, `1705-1707`). That fires `admin-permission:<method>` on the calling qube with `pre_event=True` (`qubes/api/__init__.py:228-233`). The extension raises `PermissionDenied` there in three cases: the device is a pool device; the request carries the `sriov-pool` option, which only qubesd sets; or it is a port `*` assignment whose device ID could match a pool device. Such an ID is `*`, the VF type of a listed PF or of a PF in the record, or the device type of such a PF. While the pool is disabled, every ID counts.
2. `device-pre-attach:pci`, for any caller of `DeviceCollection.attach()`. `attach()` changes nothing before it fires this event with `pre_event=True` (`qubes/devices.py:181-231`). `PCIDeviceExtension.on_device_pre_attached_pci()` binds the device and calls `attachDevice()` inside this same event, synchronously (`qubes/ext/pci.py:424-447`). Extension handlers of one class sit in an unordered set (`qubes/ext/__init__.py:47-49`), so the extension does not compete there. It registers a synchronous handler on `qubes.vm.qubesvm.QubesVM` with `vm=` (`qubes/ext/__init__.py`, `handler()`), while `PCIDeviceExtension` uses the default class `qubes.vm.LocalVM`. Each class keeps its own handler set (`qubes/events.py:73-75`). For a pre-event, `Emitter._fire_event()` visits the instance and then the classes in method resolution order, most derived first (`qubes/events.py:148-150`), calls synchronous handlers on the spot, and stops at the first exception. `QubesVM` comes before `LocalVM` in every qube's MRO (`class QubesVM(qubes.vm.mix.net.NetVMMixin, qubes.vm.LocalVM)`, `qubes/vm/qubesvm.py:336`). So the refusal raises before `PCIDeviceExtension` runs, whatever the set order. The prototype tests this through the real dispatcher.
3. `domain-pre-start`, for assignments made before the PF was listed or loaded from `qubes.xml`. The same kind of synchronous handler on `QubesVM` refuses the start of any qube that has a non-lease assignment that could hold a pool device, and checks the leases that the qube already has (section 2.11). It runs before the PCI extension's own `domain-pre-start` binder, and long before `createWithFlags()` (`qubes/vm/qubesvm.py:1420-1485`).

The lease path never uses `attach()`: a lease is an assignment that exists before the domain is created.

A lease belongs to qubesd, so Admin API clients do not see it. `admin.vm.device.pci.Assigned` passes its reply through the selectors that `admin-permission:` handlers return (`fire_event_for_filter()`, `qubes/api/__init__.py:238-240`, called in `vm_device_list()`, `qubes/api/admin.py:1445-1472`), and the extension returns one that drops leases.
`qvm-clone` copies every assignment that this call lists through `Assign`, and deletes the half-made clone when one fails (`qubesadmin/app.py:612-625`), so a clone of a qube with a lease neither carries the lease nor fails on it.
Backup copies `qubes.xml` itself, leases included (`qubes/backup.py:828-832`), and restore assigns each device of the backup through `Assign`: the lease is refused, and restore logs the error and goes on (`qubesadmin/backup/restore.py:2184-2189`).
Neither path disables the pool. A lease that reaches `qubes.xml` some other way is refused at the qube's next start, and only that qube waits for a fresh lease (section 2.11).
A running qube's VF still shows in `qvm-device pci` as attached to that qube, from its domain XML.

### 2.3 Who gets a VF, and when

| Qube | When it gets a VF | Own-VF reuse |
|---|---|---|
| AppVM or StandaloneVM with `sriov-pool` | at `domain-pre-start` | yes, its own last VF, else a fresh one |
| Unnamed disposable (from `gen_disposable()`) of a template with `sriov-pool` | at `domain-dispvm-created`, before it is saved and started | no |
| Named DispVM (created with `qvm-create --class DispVM`) with `sriov-pool` | at `domain-pre-start` | no |
| Disposable template (`template_for_dispvms` set) | never | - |
| Any other class with `sriov-pool` | at `domain-pre-start` | no |

Unnamed disposables are leased at creation because that is where a failure cleans up after itself.
If the handler raises, `gen_disposable()` removes the disposable (`qubes/vm/dispvm.py:844-852`).
A failed start does not: `DispVM.start()` calls `cleanup()` on failure (lines 1005-1020), but `cleanup()` removes an auto-cleanup disposable only with `force` or after its domain ran (lines 979-1003), so a start that fails before the domain exists leaves the disposable on disk.
That is a gap in core-admin that this design avoids but does not fix (section 10).

Preloading is refused for pool templates, in both directions, and once more as a backstop:

1. Setting `preload-dispvm-max` above 0 on a qube that has `sriov-pool` is refused, and so is setting it on dom0 while the default disposable template has `sriov-pool` (`domain-feature-pre-set:*` fires with `pre_event=True`, `qubes/features.py:70-75`).
2. Setting `sriov-pool` on a qube whose own `preload-dispvm-max` is above 0, or on the default disposable template while dom0's `preload-dispvm-max` is above 0, is refused. These are the same rules that `get_preload_templates()` uses (`qubes/vm/dispvm.py:88-112`).
3. Making a qube with `sriov-pool` the default disposable template (`qubes-prefs default_dispvm`) while dom0's `preload-dispvm-max` is above 0 is refused. The property fires `property-pre-set:default_dispvm` on the app with `pre_event=True` before it changes (`qubes/__init__.py:281-292`).
4. `domain-dispvm-created` with `preload=True` for a pool template raises, so `gen_disposable()` removes the half-created disposable.

### 2.4 Used from the lease on, and whose VF it is

1. A VF is fresh from the moment qubesd creates it until it is leased.
2. Leasing writes the record first: the VF becomes used, with the qube's UUID (`str(vm.uuid)`) as its holder, before the assignment exists. A start that fails or is cancelled later does not undo that.
3. A used VF stays used until dom0's next cold boot. No reset, release or re-creation makes it fresh.
4. Own-VF reuse: a qube may get a used VF back only if it is an AppVM or a StandaloneVM (`vm.klass`, the class check core-admin itself uses, `qubes/vm/__init__.py:288`), the record holds its UUID with reuse allowed, and no other qube in `app.domains` has the same UUID. `VMCollection.add()` checks only `qid` and name (`qubes/app.py:521-526`), so duplicate UUIDs are possible.
5. A VF leased to any DispVM is recorded without reuse, so it goes to no qube again in this boot, the same DispVM included. `DispVM` is not a subclass of `AppVM` (`class DispVM(qubes.vm.qubesvm.QubesVM)`, `qubes/vm/dispvm.py:118`). The lease of an unnamed disposable is recorded as `unstarted` until the disposable's first start (section 2.11).
6. When a qube is removed (`domain-delete`, `qubes/app.py:568`), every VF it held loses its holder and its reuse. No later qube with the same UUID, such as the same qube restored from a backup, gets such a VF back. If the write of the record fails there, the pool is disabled and the removal goes on.
7. A VF without a record has an unknown history and is never handed out.

### 2.5 The record and the boot marker

qubesd keeps two files in `/run/qubes`, a tmpfs directory that tmpfiles creates at every boot (`linux/system-config/tmpfiles-qubes.conf:1`); `qubes/api/internal.py:33` already keeps a runtime file there.

- `sriov-pool.boot`, the marker, holds the boot ID (`/proc/sys/kernel/random/boot_id`). qubesd writes it before it writes `sriov_numvfs` for the first time in a boot.
- `sriov-pool.json`, the record, holds the boot ID, every PF set up in this boot with its profile, VF count, VF type (`<vendor>:<device>`) and state (`creating` or `ready`), and every VF it created with its address, PF, state (`fresh` or `used`), holder UUID, whether reuse is allowed, and whether it is an unstarted creation lease.

Both files are written atomically, through `qubes.utils.replace_file()` (a temporary file, fsync, then rename).
qubesd writes the record before each step that changes what it protects: before `sriov_numvfs`, before a lease, before clearing a holder.
Every change is made on a copy of the record. qubesd writes the copy and only then uses it, so the record in memory always equals the file. If the write fails, the step that needed it stops.

qubesd accepts a record only if every level has exactly the expected keys and types. The holder is a string or null, `reuse` and `unstarted` are booleans, and a JSON number is not taken as a boolean. The VF count is an integer from 1 to 999, the VF type has four hex digits on each side, and each VF's PF is in the record.
A fresh VF has no holder and neither flag. `reuse` and `unstarted` need a holder, and never both hold.

qubesd reads both files once, at the first use after it starts.
If neither file exists, this is the first use in this boot.
In every other case where they do not agree with each other or with sysfs, the pool is disabled until the next cold boot, for allocation and PF setup alike, and every start of a pool qube fails with an error that says so and why:

1. the marker exists but the record is missing, unreadable, not valid JSON or not of the expected shape;
2. the record exists but the marker does not;
3. either file holds another boot ID than the running kernel;
4. a PF is in state `creating` while no setup of it runs, which means that a setup failed or that qubesd stopped in the middle of one;
5. a PF in state `ready` has a `sriov_numvfs` other than its recorded count, which means a PF reset or a hand-made change;
6. a running qube holds a recorded VF that the record does not give to it (section 2.14);
7. a write of the record fails. qubesd then also removes the record file, so that the marker without a record keeps the pool disabled after a qubesd restart.

Points 4 and 5 are checked again by an audit that does not raise. It runs before every lease, before every check of a device against the pool (section 2.2) and in the `qubesd-start` scan (section 2.14). So a setup that failed disables the pool at the next check of any kind, before another route could give one of its VFs to a qube.

VFs are never created a second time in a boot.

### 2.6 Seeing attached devices without asking libvirt about them

`DeviceCollection.get_attached_devices()` cannot be used to check for VFs.
`on_device_list_attached()` builds a `PCIDevice` for every `<hostdev>` in a running domain's XML (`qubes/ext/pci.py:393-422`), `get_attached_devices()` compares it with each assignment (`qubes/devices.py:383-399`), and `VirtualDevice.__eq__` reads `device_id` once the ports match (`qubes/device_protocol.py:494-500`); a new `DeviceAssignment` reads it too (line 1253).
`PCIDevice.device_id` asks libvirt for the node device (`qubes/ext/pci.py:287-332`), which raises `libvirtError` for a VF that has disappeared.
So the extension reads only PCI addresses: the `<hostdev>` addresses of a running qube's domain XML, through `attached_libvirt_names()`, and the ports of assignments in `qubes.xml`.
A device is gone when `/sys/bus/pci/devices/<address>` does not exist.

### 2.7 Setting up a PF, once per boot

The admin lists each pool PF by its address with a dom0 feature:
`qvm-features dom0 sriov-vfs.<PF port ID> <profile>:<N>`, for example `qvm-features dom0 sriov-vfs.00_02.0 xe:7`.
The port ID is the string that `qvm-device pci` shows for the PF, and the name fits the Admin API rule for feature names, `[a-zA-Z0-9_.-]+` (`qubes/api/admin.py:1175`).
A value without one of the two profiles, or with a count outside 1 to 999, is refused when the PF is used.
qubesd never touches a PF that has no such feature, and never picks a PF by its type.

The profile `xe` is for integrated Intel GPUs. It applies every step below.
The profile `generic` is for any other SR-IOV PF that the admin names, such as a network card or the emulated Intel 82576 (`igb`) of the nested test bed. It skips steps 4, 5, 7 and 8, does no provisioning, and gives no guarantee about the device's state when a VF is reset or re-created: a VF of a `generic` PF is only as clean as that device makes it. The lease, the record, the refusals and all other steps apply to both profiles alike. Under `generic`, the device's isolation properties, such as ACS on its path, are the admin's responsibility, as for any PCI device that Qubes passes through today.

A pool PF stays bound to its own driver in dom0, `xe` or the `generic` PF's driver, and never goes to pciback. Only that driver can create VFs: `sriov_numvfs_store()` returns `ENOENT` for a PF without a driver or whose driver has no `sriov_configure` (`drivers/pci/iov.c:483-493`), and pciback's driver has none (`xen_pcibk_pci_driver`, `drivers/xen/xen-pciback/pci_stub.c:1039-1047`). Unbinding the PF driver also removes every VF (section 2.13). So qubesd refuses, in step 6, a PF on the wrong driver before it writes the marker, the record or `sriov_numvfs`, and no qube may have a pool PF (section 2.2): a qube that has one assigned, such as sys-net with its network card, does not start, because its start would bind the PF to pciback. Qubes' initramfs binds every network controller (PCI class 02) to pciback at boot, plus USB controllers with `rd.qubes.hide_all_usb` and the devices in `rd.qubes.hide_pci` (`qubes-pciback.sh:40-59`, 78-94). A network card used as a `generic` PF therefore needs two steps by the admin: remove its assignment from every qube (`qvm-device pci unassign <qube> dom0:<PF port ID>`), and after each boot, before the first pool start, give it back to its driver, for example from a dom0 unit ordered before qubesd: write the PF's address to `/sys/bus/pci/drivers/pciback/unbind`, then to `pciback/remove_slot`, because pciback takes every device in its slot list (`pcistub_match()`, `pci_stub.c:356`; `remove_slot`, 1236-1253), and then to `/sys/bus/pci/drivers_probe`. These commands come from code reading and were not run. The initramfs skips only the addresses in `rd.qubes.dom0_usb` (lines 66-73, 83-88), an option meant for USB controllers that also turns on usbguard in dom0 (lines 107-111). qubesd never moves a PF out of pciback itself, because that would load a network driver in dom0 whenever a feature is set. The PF driver in dom0 is then reachable from every VF holder (section 7, point 2). GPUs are not affected: Qubes does not hide display controllers at boot.

qubesd sets up a listed PF at the first start that needs a VF of its type and finds none that it may hand out:

1. The PF's `vendor` equals the selector's vendor and its `sriov_vf_device` equals the selector's device ID, both compared as four hex digits (`sriov_vf_device` is printed with `"%x\n"`, `drivers/pci/iov.c:555`).
2. If the record has the PF, it was set up already; a mismatch disables the pool (section 2.5, point 5).
3. If the PF has VFs that qubesd did not create, qubesd leaves the PF alone; those VFs have an unknown history.
4. `xe` only: dom0 runs Linux 7.0 or later (section 2.8).
5. `xe` only: the PF sits directly on a PCI root bus, which is where integrated GPUs sit.
6. The PF is bound to its own driver: `xe` under the `xe` profile, any driver other than pciback under `generic`.
7. `xe` only: the PF has a `sriov_admin` directory.
8. `xe` only: the PF has no `sriov_admin/.bulk_profile/vram_quota`. `xe` shows that file only on a GPU with a local-memory translation table (`xe_device_has_lmtt()`, `xe_sriov_pf_sysfs.c:192-198`), and only since Linux 7.0 (ABI line 135), which is why step 4 exists.
9. N is at most the PF's `sriov_totalvfs`. The kernel refuses more with `ERANGE` (`sriov_numvfs_store()`, `drivers/pci/iov.c:474-475`), and a PF that does not show the file counts as 0.
10. No running qube holds a PCI device that no longer exists (section 2.6). This covers every PCI address, a deliberate over-approximation that needs no knowledge of the PF's VF offset and stride.
11. libvirt lists no PCI node device whose sysfs device is gone (`udevHandleOneDevice()`, `node_device_udev.c:1847-1866`, runs in the udev thread at line 1925). qubesd waits at most 10 seconds and fails on timeout.
12. Write the marker if it does not exist, and record the PF as `creating`.
13. Write `0` to `sriov_drivers_autoprobe`, then N to `sriov_numvfs`.
14. Wait until libvirt lists every new VF, at most 10 seconds, and fail on timeout.
15. Clear the PCI extension's device cache `_cache_get` (`qubes/ext/pci.py:557-566`).
16. Bind each new VF to pciback with `PCIDeviceExtension.bind_pci_to_pciback()` (`qubes/ext/pci.py:523-549`).
17. Record the PF as `ready` and its VFs as fresh.

A lock per PF makes sure that only one start sets up a PF.
Steps 1 to 11 write nothing, so a refusal in steps 4 to 11 fails only that start, with an error that names the PF and the reason, and leaves the pool enabled.
If any step after 12 fails, the PF stays `creating`, and the next check of any kind disables the pool until a cold boot (section 2.5).

### 2.8 Dom0 requirements

| Requirement | Why | Checked by qubesd? |
|---|---|---|
| Linux 7.0 or later in dom0, for the `xe` profile | the local-memory check in step 8 relies on `vram_quota`, which Linux 6.19 lacks (ABI lines 132-135) | Yes, at PF setup, from the running kernel's release |
| `xe`'s Driver-FLR is not disabled by the BIOS | `xe` resets the whole device at shutdown and removal (`xe_device_shutdown()`, `xe_device.c:1173-1191`; `xe_driver_flr_fini()`, 684-689), unless the BIOS forbids it (609-610) | No. `xe` only logs "Driver-FLR disabled by BIOS". The admin checks `journalctl -k -b \| grep 'Driver-FLR disabled by BIOS'`, which must print nothing. |
| A `generic` PF is bound to its own driver, not to pciback | only the PF driver creates VFs, and Qubes binds network controllers to pciback at boot (section 2.7) | Yes, at PF setup. The admin moves a network card back to its driver after each boot. |
| Every dom0 boot is a cold boot, never `kexec` | a new boot ID and an empty `/run/qubes` make every VF fresh again; `kexec` gives both without a platform reset, and `xe` does not clear VF state at probe | No. Documented assumption. Whether a cold boot resets all VF state on Panther Lake is not verified (section 5). |

### 2.9 Scheduling profiles and VRAM quotas through the documented xe sysfs

The documented interface is `Documentation/ABI/testing/sysfs-driver-intel-xe-sriov` (Linux 6.19 and later), under the PF's device directory: `sriov_admin/pf/profile/`, `sriov_admin/vf<N>/profile/` and `sriov_admin/.bulk_profile/`.
`exec_quantum_ms`, `preempt_timeout_us` and `sched_priority` exist only on platforms that share the GPU by time slices (ABI line 53); their defaults are 0 ("unlimited") and "low"; a write may fail with `-EPERM` (ABI lines 90-95, 128).
`.bulk_profile` changes the PF's own profile as well (ABI lines 106-111), so qubesd never writes it.
v1 writes no profiles; a later version may write per-VF values to `sriov_admin/vf<N>/profile/<name>` where the file exists.

### 2.10 How VFs appear in the R4.3 device API

To Qubes a VF is an ordinary PCI device with a port ID such as `00_02.1` and a device ID such as `0x8086:0x7d55::p030000`.
A lease is `DeviceAssignment(dev, mode="required", options={"sriov-pool": "<selector>"})`; the option marks it.
`DeviceCollection.assign()` and `unassign()` do not save `qubes.xml` (`qubes/devices.py:233-267`, `355-373`), so the extension saves after it adds or removes a lease.
A lease never carries `permissive` or `no-strict-reset`, which the template turns into `writeFiltering="no"` and `nostrictreset="yes"` (`templates/libvirt/devices/pci.xml`).

### 2.11 Leasing a VF

`domain-dispvm-created` (unnamed disposables) and `domain-pre-start` (all other qubes) lease through the same routine:

1. If the pool is disabled (section 2.5), fail.
2. Refuse an explicit `virt_mode` other than `hvm` and an explicit `maxmem` other than 0 (section 2.15).
3. Choose a VF: the qube's own used VF if section 2.4, point 4 allows it, else the first fresh VF in PCI address order. Skip VFs that another qube holds (section 2.12).
4. If there is none, set up a listed PF (section 2.7) and choose again; if there is still none, fail (section 2.12).
5. Record the VF as used by the qube and write the record, with no `await` since step 3 chose it. This is what keeps a start running at the same time from choosing the same VF.
6. Assign the lease and save `qubes.xml`, then bind the VF to pciback; the PCI extension's synchronous `domain-pre-start` binder ran before this asynchronous step (`qubes/events.py:170-174`).
7. On any error, including cancellation, remove the lease if it was added. The record keeps the VF used.

At `domain-pre-start`, a qube may already have a lease: an unnamed disposable leased at creation, a persistent qube whose start was cancelled, or a lease that reached `qubes.xml` some other way (section 2.2).
The synchronous handler on `QubesVM` checks it before anything binds it. That handler runs before the PCI extension's synchronous binder for the same reason as in section 2.2, and a test drives the real dispatcher to show it.
The qube keeps the lease only if all of these hold:

1. the lease is required and carries only the `sriov-pool` option, so never `permissive` or `no-strict-reset`;
2. the record gives that VF to this qube: the holder is the qube's UUID, which a removed qube's VFs no longer have (section 2.4, point 6);
3. no other qube in `app.domains` has the same UUID;
4. the qube is a DispVM whose creation lease is still `unstarted`, or an AppVM or StandaloneVM with reuse allowed;
5. the VF is of the type that the qube's `sriov-pool` feature asks for, compared as the record writes VF types (`<vendor>:<device>`, lower case).

Any other lease makes this start fail with an error that names the rule. `domain-start-failed` then releases the lease and saves `qubes.xml`, and the next start leases a VF under the rules of section 2.4.
A qube that no longer has the `sriov-pool` feature gives a lease that it may keep back at its start, and starts without a VF.
A qube that keeps its lease gets the settings check of step 2 (section 2.15), at the point where it would otherwise lease a VF. A refusal there fails the start in the same way, and `domain-start-failed` releases the lease, as after every failed start.
After a refused kept lease, a persistent qube that held the VF with reuse keeps it as its own in the record, so a later start that asks for that type gets it back. A disposable's creation lease is used up: its next start leases a fresh VF, and the first one stays used until a cold boot.
The pool stays enabled: only a running qube that holds a VF that the record does not give to it disables the pool (section 2.5, point 6).
A start that keeps a creation lease clears `unstarted` in the record, so a disposable keeps that lease for one start only.

### 2.12 Holders, concurrency, cancelled starts and an empty pool

A VF counts as held while any qube other than dom0 has it as a non-lease assignment, has it as a lease and runs, or has it attached in its domain XML.
A VF that a starting qube has chosen is already recorded as used by that qube (section 2.11, step 5), so no other qube can choose it.
`start()` holds the qube's `startup_lock` for the whole start (`qubes/vm/qubesvm.py:1396`), so two starts of the same qube cannot overlap.
`start()` catches only `Exception` after `domain-pre-start` (lines 1427, 1468, 1516 and 1568), so a start cancelled after the lease fires no event; its lease stays with the halted qube that owns the VF in the record.

When no VF can be found or made, the start fails with an error that gives the counts:
"No usable SR-IOV virtual function 8086:7d55 for qube work; held by: gpu1, gpu2; used, dirty until dom0 cold boot: 3; unknown history: 0".
Shutting down a holder frees its VF only for that same persistent holder.

### 2.13 PF reset

A PF function-level reset, a PF driver unbind or a driver reload disables SR-IOV, and every VF of that PF disappears, also while qubes use them.
No file in `drivers/xen/xen-pciback/` sets `PCI_DEV_FLAGS_ASSIGNED`, and `xe`'s `pf_disable_vfs()` has no check for assigned VFs (`xe_pci_sriov.c:190-222`).
Xen then frees the VF even if a guest holds it (`xen/drivers/passthrough/pci.c:883-893`), and a VF created again at the same address goes to dom0 (lines 789-809) while the old guest may still map its BARs.
In v1 the changed `sriov_numvfs` disables the pool until a cold boot (section 2.5, point 5), and qubesd never re-creates VFs.
Step 10 in section 2.7 also refuses the first setup in a boot while a running qube holds a device that is gone.
The admin guide must say not to unbind `xe` or write `sriov_numvfs` by hand while VF qubes run.

### 2.14 qubesd start

qubesd fires a new app event, `qubesd-start`, once, after it loaded `qubes.xml`, registered its libvirt event handlers and stopped the storage of halted qubes, and before it creates the Admin API servers (`qubes/tools/qubesd.py:53-56` on `release4.3`, lines 65-68 on `main`).
`stop_storage()`, which runs just before, is the existing precedent for such a pass over halted qubes under their `startup_lock` (`qubes/app.py:1546-1571`).
No other process fires the event, and the handler does nothing with `offline_mode`.
The extension has no `domain-load` handler: `Qubes.load()` fires `domain-load` while it holds the `qubes.xml` lock (`qubes/app.py:1160-1171`), `save()` closes that lock (lines 1226-1236), and with `offline_mode` every qube looks halted (`qubes/vm/qubesvm.py:2509`).

The handler scans every qube:

1. It reads the record and the marker and runs the audit of section 2.5; an inconsistency, such as a PF left `creating` by a qubesd that stopped in the middle of a setup, disables the pool.
2. For each running qube, it reads the `<hostdev>` addresses of its domain XML and its leases. Every recorded VF found there must be recorded as used by that qube; otherwise the pool is disabled. The scan compares addresses, so it also covers a recorded VF that has disappeared from sysfs.
3. For each halted qube, it takes the qube's `startup_lock` and removes every lease that the qube may not keep under the rules of section 2.11. An unnamed disposable that was created before the restart keeps its creation lease, so its start does not take a second VF. A lease from an earlier boot always goes, because this boot's record does not give its VF to anyone; the PCI extension's synchronous binder would also fail on a VF that does not exist yet at the qube's next start (`qubes/ext/pci.py:515-520`). The VFs stay used.
4. It saves `qubes.xml` once if it removed a lease.

### 2.15 Memory, virtualization mode and passthrough at domain creation

A VF qube has a fixed size. Once a PCI device is assigned, `virt_mode` defaults to `hvm` and `maxmem` to 0 (`qubes/vm/qubesvm.py:252-254`, `277-280`, `1965-1976`), and the libvirt template sets `<memory>` equal to `<currentMemory>` (`templates/libvirt/xen.xml:10-19`).
Explicit values win, and a disposable copies its template's explicit values (`qubes/vm/dispvm.py:380-396`), so the lease refuses an explicit `virt_mode` other than `hvm` and an explicit `maxmem` other than 0 (`qubes/vm/qubesvm.py:178-184`; `qubes/ext/services.py:109-112`). Core-admin itself refuses only `pvh` once a PCI device is assigned (`qubes/vm/qubesvm.py:178`), so this check is what stops `pv`. It applies to a lease that the qube keeps as well (section 2.11).
The VF is in the domain's configuration when libxl creates it, which turns passthrough on (`libxl_create.c:1174-1192`); Xen refuses assignment to a domain without an IOMMU context (`xen/drivers/passthrough/iommu.c:627-633`, code reading).
Pool VFs are never hot-attached.

## 3. Why v1 never hands a used VF to another qube

What the code does (code reading, nothing run):

1. A PCI function-level reset (FLR) of a VF finishes before `xe` has cleaned it. `xe-vfio-pci` therefore arms the PF in `.reset_prepare` (`xe_sriov_vfio_flr_prepare()`) and waits in `.reset_done` (`xe_sriov_vfio_wait_flr_done()`); the comment says the PF processing "is done after FLR is already finished from PCIe perspective" (`drivers/vfio/pci/xe/main.c:88-119`). Both functions are exported only to `xe-vfio-pci` (`xe_sriov_vfio.c:42-45`).
2. xen-pciback has neither hook; it registers only an AER error handler (`pci_stub.c:1046`). libxl resets a device when it adds it and after it removes it (`libxl_pci.c:1545-1580`; calls at 1686 and 2267), ignores the first result, and waits for nothing.
3. The PF worker runs the reset per GT after the GuC's FLR notification: clear the VF's GGTT range and local memory (`xe_gt_sriov_pf_config_sanitize()`, `xe_gt_sriov_pf_config.c:2896-2950`), reset data and MMIO state, tell the GuC it finished (`xe_gt_sriov_pf_control.c:2033-2054`).
4. Without the prepare step, `xe_gt_sriov_pf_control_wait_flr()` returns 0 at once, because `FLR_WIP` is not set yet (`xe_gt_sriov_pf_control.c:1855-1864`). `xe_sriov_pf_control_prepare_flr()` sets it on every GT first (`xe_sriov_pf_control.c:135-147`).
5. A failed reset leaves the VF in `FLR_FAILED` and logs "VF%u FLR failed!" (`xe_gt_sriov_pf_control.c:1586-1591`); success logs nothing above debug (1581-1584). Only `pf_enter_vf_ready()` clears `FLR_FAILED` (420-429, 339-351), after a completed reset or a GT reset (2191-2202). Enabling VFs does not (`xe_pci_sriov.c:128-189`; `xe_sriov_pf.c:154-170`).
6. Disabling VFs resets every VF but ignores the results (`xe_pci_sriov.c:26-32`, 212, 222). In custom provisioning mode, unprovisioning does nothing (`xe_sriov_pf_provision.c:101-102`); in auto mode, a refused reset is released anyway (`xe_gt_sriov_pf_config.c:2875-2894`).
7. There is no userspace view of a VF's reset state: `sriov_admin/vf<N>/` has the profile files and a write-only `stop` (`xe_sriov_pf_sysfs.c:247-249`, 348).
8. `xe` resets the whole device only at shutdown and removal, and the BIOS can forbid that (`xe_device.c:609-610`, 684-689, 1173-1191).
9. On an integrated GPU, a VF's buffers live in guest RAM, which Xen scrubs when the domain dies (`xen/common/page_alloc.c:2553`).

So dom0 cannot learn when a VF's reset is done, nor whether it worked, and re-creating VFs proves nothing (points 5 and 6).
A persistent qube that gets its own VF back may get a VF whose last reset failed; that is an availability problem for that qube, not a leak, because it was the VF's only user since the cold boot.

## 4. Kernel interface needed for reuse (proposal, not implemented)

Handing a used VF to another qube needs four things from the kernel:

1. the PF armed before the VF's reset starts, so that no reader can see `ready` before the GuC's FLR notification arrives;
2. a way for dom0 to wait until the PF has finished the reset on every GT;
3. the result, aggregated over all GTs: ready only if every GT is ready, failed if any GT failed;
4. a reset that covers every VF resource, also in custom provisioning mode.

### 4.1 Proposal A: a PF-side reset with an aggregated status in xe's sysfs

`xe` would add two attributes under `sriov_admin/vf<N>/`:

- `reset`, write-only: writing `1` calls `xe_sriov_pf_control_reset_vf()` (`xe_sriov_pf_control.c:106-124`), which triggers the FLR and waits for it on every GT, and the write returns its aggregated result;
- `reset_status`, read-only: `in_progress` from the moment `xe_sriov_pf_control_prepare_flr()` or a triggered reset arms any GT until every GT has finished, `failed` if the last reset failed on any GT, `ready` otherwise, with `sysfs_notify()` on every change.

Because libxl and pciback still reset VFs on their own (section 3, point 2), proposal A also needs pciback to arm the PF before those resets: either proposal B's prepare hook, or qubesd resetting the VF through `reset` and libxl skipping its own reset for VFs.
Without one of the two, a reader can see `ready` between a pciback reset and the GuC's notification.

### 4.2 Proposal B: the PF driver takes part in every VF reset

The PCI core would get two PF-driver callbacks, called for a VF around every function reset, whatever driver holds the VF: one before the reset (implemented in `xe` with `xe_sriov_pf_control_prepare_flr()`, all GTs) and one after it (with `xe_sriov_pf_control_wait_flr()`, all GTs, returning the aggregated result).
The `.reset_prepare` and `.reset_done` hooks of `struct pci_error_handlers` return nothing, so the after-callback's result needs its own path: xen-pciback would latch a failed reset per VF and refuse to hand that VF to a guest until a later reset succeeds, and show the latch in sysfs for qubesd.
This spans the PCI core, xen-pciback and `xe`, so it is larger than proposal A, but it also covers users of pciback who never run qubesd.

### 4.3 How qubesd would use them

1. After `domain-shutdown`, wait, bounded, until `reset_status` reads `ready` for each VF the qube had (or, with B, the pciback latch is clear).
2. A VF that reads `ready` becomes fresh again and may go to any qube; `failed` or a timeout keeps it out until a cold boot.
3. At `domain-spawn`, before the domain is unpaused, wait the same way for the reset that libxl did at attach.
4. Refuse PFs in custom provisioning mode until the reset covers them, which needs the mode to be readable.

Before qubesd uses either proposal for disposables, the hardware tests in section 5 must pass.

## 5. What only hardware can show

The unit tests check the rules in section 2 against fakes and the real core-admin event dispatcher.
The nested test bed with QEMU `igb` VFs can show the lifecycle with real Xen, libvirt and udev, under the `generic` profile.
These things need a real GPU:

1. A VF works in an HVM qube on R4.3 with `xe` on Panther Lake.
2. libxl's resets at attach and detach leave the VF usable, with no "FLR failed" in the kernel log, also when a qube gets its own VF back.
3. A cold boot clears every VF-reachable register and the VF's GGTT range. Write known values in a qube, cold-boot, read them back from a fresh qube before its driver initializes them. Repeat with a warm reboot and with `kexec` to show why those are not allowed.
4. Real libvirt add and remove timing fits the 10-second bounds in section 2.7.
5. DMA confinement and interrupt remapping work with a real IOMMU (section 7).

For the kernel interface in section 4, before any VF goes to another qube:

6. VF-resident state is cleared by a reset: qube A writes known values into BAR0 registers and its GGTT range; after the release and the PF's reset, qube B reads them before its driver initializes them.
7. A guest-RAM pattern test is not enough on an integrated GPU, because Xen scrubs a dying domain's pages (`xen/common/page_alloc.c:2553`).
8. A reset forced to fail reports `failed` on every path, and qubesd keeps the VF out. That needs a way to make the reset fail on purpose; I found none in `xe`.

## 6. Admin API, CLI and GUI

The first version adds no Admin API call.

| Task | How |
|---|---|
| Opt a qube in | `qvm-features <qube> sriov-pool <vendor>:<device>` |
| Make a PF a pool PF | `qvm-features dom0 sriov-vfs.<PF port ID> xe:<N>` or `generic:<N>`, with N at most the PF's `sriov_totalvfs` |
| See who holds which VF | `qvm-device pci` shows a pool VF as attached to the running qube that holds it; leases are not listed as assignments (section 2.2) |
| See which VFs are used, and by whom | `/run/qubes/sriov-pool.json` |
| Give an opted-in AppVM more memory than its template's (often 400 MiB) | `qvm-prefs <qube> memory <MiB>`, and `qvm-prefs <qube> maxmem 0` if `maxmem` was ever set. A VF qube has fixed memory (section 2.15). The memory settings in Qube Settings set a non-zero `maxmem`, which the lease refuses. |
| Use a network card as a `generic` pool PF | unassign it from every qube, and give it back to its own driver after each boot (section 2.7) |
| Clone a qube that holds a lease | works; the clone gets no lease (section 2.2) |
| Attach or assign a pool VF or PF by hand, or set the `sriov-pool` option of a device | refused, with `PermissionDenied` |
| Preload disposables of a pool template, or make a pool template the default disposable template while dom0 preloads | refused |

There is no GUI change; a refused action shows the Admin API error.

## 7. Threat model

The feature is opt-in and experimental, and must not be called a security feature until the review and the hardware tests are done.

1. Isolation between VF qubes rests on the GPU's partitioning and its GuC firmware, which Qubes has to trust. Val Packett wrote in #8552: "SR-IOV is also managed by opaque firmware blobs on the device".
2. A VF qube can reach code in dom0 through the GuC relay: incoming messages come from a `GFP_ATOMIC` mempool with a minimum of 1 (`xe_guc_relay.c:237`, 344-361) and run on the shared `xe->sriov.wq` workqueue (line 796); the PF service handles `VF2PF_HANDSHAKE` and `VF2PF_QUERY_RUNTIME` (`xe_gt_sriov_pf_service.c:371-399`). How hard one VF can flood that path is an open item; the parsers need a review and fuzzing. Under `generic`, the PF driver that the admin keeps in dom0 (section 2.7) is reachable from every VF holder in the same way, through whatever channel the device gives a VF to its PF.
3. Confidentiality between owners of a VF is an assumption about the hardware, not a property that this design shows. v1 gives no used VF to another qube until a cold boot (section 2.4), and no route other than the lease gives a pool VF to a qube (section 2.2). That keeps owners apart only if a cold boot clears every state that a VF can reach. For `xe` on Panther Lake this is unverified until the cold-boot test of section 5, point 3, passes. Under `generic` nothing is guaranteed (section 2.7). It also relies on the other assumptions in section 2.8.
4. DMA confinement needs more than a requester ID per VF: Xen enables ACS only where a port has it (`pci_enable_acs()`, `xen/drivers/passthrough/pci.c:579`) and does not check for it at assignment (lines 1528-1591), and dom0 has no IOMMU groups because Xen hides the DMAR table (`vtd/dmar.c:922`, 1132). The `xe` profile takes only root-bus PFs without local memory; under `generic` this is the admin's responsibility.
5. Interrupt remapping is required, as for any passthrough device; Xen 4.19 does not report it to the toolstack (`xen/include/public/sysctl.h:69-95`), so the admin checks `xl dmesg | grep -i 'interrupt remapping'`.
6. A VF qube is an HVM qube with a stub domain, whose QEMU reaches the VF's configuration space through pciback's write filter; leases never use `permissive`.
7. Dom0 never runs a VF driver: autoprobe is off and the VFs go to pciback.
8. A PF reset while VF qubes run leaves Xen in the state of section 2.13; v1 disables the pool and never re-creates VFs.
9. Display output goes through the normal Qubes GUI path; no VF buffer is shared with dom0 or the GUI domain.
10. Timing side channels between VFs are not addressed, and availability is not guaranteed: one VF can hold the GPU with the default unlimited profile, and a PF reset hits every VF qube.

## 8. What v1 does not do

1. It gives no used VF to another qube; the pool drains after N different users until a cold boot of dom0.
2. It gives no pool VF through static assignments, `qvm-pci attach`, auto-attach or port `*` assignments.
3. Its `xe` profile does not take discrete GPUs, GPUs with local memory, PFs behind a bridge, or dom0 kernels before 7.0.
4. It does not check `xe`'s Driver-FLR, nor whether dom0 was started with `kexec`.
5. It does not re-create VFs within a boot, does not manage VFs that it did not create, and disables the pool on any inconsistency.
6. It does not preload disposables of a pool template.
7. It does not fix the core-admin gap that leaves an auto-cleanup disposable on disk when its start fails before its domain exists.
8. It does not balance memory for VF qubes, nor support PVH or PV VF qubes.
9. It has GPU checks only for upstream `xe`; other GPUs could only be named as `generic`, without checks, which this design does not recommend.
10. It writes no scheduling profiles or VRAM quotas, checks no interrupt remapping, and stops no qube to free a VF.
11. It does not move a PF from pciback to its own driver; the admin does (section 2.7).

## 9. How it gets tested

| Level | What it can catch | What it cannot catch | Status |
|---|---|---|---|
| Unit tests with a fake sysfs tree, a fake libvirt and fake qubes | Every rule in section 2, each with a test that fails without it and a one-site mutant that its named test kills; both profiles | Real `QubesVM.start()` and `DispVM` flows, real libvirt and udev timing, anything in the kernel or Xen | Run in the prototype |
| Unit tests with the real core-admin dispatcher | The refusal in `device-pre-attach:pci` runs before `PCIDeviceExtension` attaches, through the real `Emitter._fire_event()` and the real handler registration | A real libvirt attach | Run in the prototype |
| Unit tests with a real `qubes.Qubes` | A lease survives `save()` and an offline load, the load changes nothing, `qubesd-start` saves `qubes.xml` without stale leases, and the real Admin API handler for `admin.vm.device.pci.Assigned` lists no lease | The qubesd process itself | Run in the prototype |
| Nested Xen or Qubes bed with QEMU `igb` VFs, `generic` profile | PF setup, pciback, leases to HVM qubes, refusals through the real Admin API, start and stop races, dom0 reboot, a PF reset under a running qube (section 2.13), real libvirt timing | `igb` resets synchronously and has no GuC, relay, local memory or `sriov_admin`; no PCIe switch; no iGPU quirks | Partly run after this round was written: the component README lists the cases that ran |
| Hardware | Section 5 | Discrete GPUs | Not run. No machine yet. |

## 10. Questions for the PR author, the maintainers and upstream

1. To Zrubi and Marek: is extending PR #1013 this way acceptable, or should the start-time pool be a follow-up PR?
2. To Zrubi and Marek: is a pool that drains until a cold boot useful enough for a first version, given that it cannot serve Marek's 12-qube case?
3. To Piotr Bartman: is an assignment option (`sriov-pool`) an acceptable marker for a lease, and is refusing pool VFs in `device-pre-attach:pci` from a handler registered on `QubesVM` an acceptable use of the event order? Would you prefer an explicit check hook in `PCIDeviceExtension`?
4. To Piotr Bartman: should `DeviceCollection` offer an atomic "assign if free" helper instead of relying on `assign()` adding the assignment before its first `await` (`test_038`)?
5. To the maintainers: is a new app event `qubesd-start` acceptable for startup cleanup, or is there a better place?
6. To the maintainers: should `DispVM.cleanup()` remove an auto-cleanup disposable whose start failed before its domain existed (section 2.3)?
7. To the maintainers: should `VMCollection.add()` refuse a duplicate UUID (section 2.4)?
8. To the maintainers: is `/run/qubes` the right place for state that must survive a qubesd restart but not a boot?
9. To Marek: which Panther Lake machine produced the 2026-11-01 result, and could the openQA lab run the section 5 tests?
10. To Marek and Demi Marie Obenour: is a GuC relay that a guest can reach in dom0's `xe` driver acceptable for an opt-in, experimental feature?
11. To the `xe` maintainers: would you accept proposal A, or prefer B? Does a cold boot clear every VF resource on integrated GPUs? Is there a way to force a failed reset for testing?
12. To the Xen maintainers: should `pci_remove_device()` refuse to remove a VF still assigned to a guest, and could interrupt remapping be reported in the physinfo capability flags?
13. To Piotr Bartman: is hiding leases from `admin.vm.device.pci.Assigned` acceptable, or should `qvm-clone` and Qube Settings skip assignments that carry `sriov-pool` instead (section 2.2)?
14. To the maintainers: should `qubes-pciback.sh` offer a way to keep a named network PF on its own driver, rather than `rd.qubes.dom0_usb` (section 2.7)?

## 11. Review of round 5: findings and fixes

The review of round 5 accepted the design with three code fixes. Each finding was confirmed in the round-5 prototype (commit 3 at tag `sriov-round5`); the line numbers below point there.

| Finding | Verdict | Evidence | Fix in round 6 |
|---|---|---|---|
| F1 [MAJOR] `is_pool_port()` left recorded PFs out of the VF addresses, and only `check()` ran the PF checks | Confirmed | `is_pool_port()` at 745-765 built `pfs` from the record and the features, but walked only the listed PFs for VF addresses; the `creating` and `sriov_numvfs` checks sat in `check()` at 699-722, which neither the permission paths nor `on_qubesd_start()` (from 1187) called | An audit runs those checks without raising; `check()`, both device checks and `qubesd-start` run it first; VF addresses come from listed and recorded PFs (sections 2.2, 2.5, 2.14) |
| F2 [MAJOR] a kept lease skipped `_check_settings()` and the selector | Confirmed | `on_domain_pre_start()` returned at 1159-1160 for any qube with a lease; `kept_lease_problem()` at 822-846 never compared the VF type with the feature | A kept VF must be of the type that the feature asks for, and the qube gets the settings check (sections 2.11, 2.15) |
| F3 [MINOR] `_check_pf()` did not compare the VF count with `sriov_totalvfs` | Confirmed for a count above `sriov_totalvfs`. The second case, a non-SR-IOV device under `generic`, never reaches setup: `_listed_pfs()` needs its `sriov_vf_device` to match the selector, and `set_up_pf()` skips a PF whose `sriov_numvfs` is not `0` | `_check_pf()` at 465-484; `_create()` writes the marker and `creating` at 927-937, before `sriov_numvfs` | Step 9 of section 2.7 refuses the count before anything is written |

Each fix has tests that fail on the round-5 code and pass on round 6, and one-site mutants that those tests kill by name; the prototype README lists them.
Not done, with the reason: the review also suggested disabling the pool right where `_create()` fails after recording `creating`. The audit already disables it at the next check of any kind, so a second rule would duplicate it.

## 12. Review of round 4: findings, evidence and changes

The review of round 4 read the round-4 prototype, so the line numbers below point into the round-4 prototype's `qubes/ext/sriov.py`.

| Finding | Verdict | Evidence | Change in round 5 |
|---|---|---|---|
| F1 [BLOCKER] `could_hold_pool_vf()` ignored the record for port `*` assignments, so another qube could boot on dirty recorded VFs | Confirmed | `could_hold_pool_vf()` at 613-627 compared a wildcard only with the VF types of listed PFs; `is_pool_port()` at 606-610 did consult the record for a single port | A pool device is defined once (section 2.2): PFs and VFs in the record, listed PFs and their possible VFs, and every VF while the pool is disabled. Wildcards of a recorded VF type are refused. |
| F2 [BLOCKER] kept leases skipped the unique-UUID, reuse, DispVM and option checks, and `forget_holder()` left the holder | Confirmed | `_check_kept_leases()` at 879-890 checked only the holder; `forget_holder()` at 669-673 turned reuse off and kept the holder | A synchronous `QubesVM` handler checks every rule of section 2.11 before the PCI binder runs; a removed qube's VFs lose their holder (section 2.4). A DispVM keeps only a creation lease that it has not started with, which is what F5's restart case needs; after one start that lease is gone. |
| F3 [MAJOR] VFs of a listed PF were not pool VFs before setup, the `sriov-pool` option could be set from outside, and saved leases broke `qvm-clone` and disabled the pool after a restore | Confirmed, all three | `is_pool_port()` at 606-610 knew only VFs that exist; `on_admin_device_permission()` at 750 did not read `options`; `_check_kept_leases()` at 886-890 disabled the pool; `qvm-clone` replays every listed assignment and deletes the clone when one fails (`qubesadmin/app.py:612-625`) | Possible VF addresses come from the PF's offset, stride and total; the option is refused at `admin-permission`; leases are hidden from `admin.vm.device.pci.Assigned`, so a clone carries none and does not fail; a stray lease fails only its own qube's start (sections 2.2 and 2.11). |
| F4 [MAJOR] `VFManager` changed the cached record before `save()` without disabling the pool on `OSError`, and `_valid_record()` skipped `holder` and took integers for booleans | Partly confirmed: a failed `save()` did disable the pool | `save()` at 594-604 disabled the pool and raised; `record_lease()` at 663-667 changed the record in memory before the write; `_valid_record()` at 433 omitted the checks | Every change is built on a copy, written, then used; a failed write disables the pool and removes the file; every field and type is checked (section 2.5). |
| F5 [MINOR] the cold-boot claim in section 7, point 3, was unqualified; `default_dispvm` could make a pool template preloadable; a qubesd restart between `CreateDisposable` and `Start` took a second VF; section 6 did not show the `maxmem` setup | Confirmed | round-4 design section 7, point 3; no `property-pre-set:default_dispvm` handler next to the preload handlers at 817-850; `on_qubesd_start()` from 908 removed every lease of a halted qube | Section 7, point 3, is conditional; `default_dispvm` is refused while dom0 preloads (section 2.3); creation leases survive a qubesd restart (section 2.14); the memory setup is in section 6. |
| Added outside the review: VF creation fails while the PF is bound to pciback | Confirmed in code reading | `drivers/pci/iov.c:483-493`; `drivers/xen/xen-pciback/pci_stub.c:1039-1047`; `qubes-pciback.sh:40-59` | The PF stays on its own driver; `generic` refuses a PF on pciback or on no driver before any write, and no qube may have a pool PF (section 2.7). |

Each item has tests that fail on the round-4 code and pass on round 5, and one-site mutants that those tests kill by name:

| Item | Tests that fail on round-4 code | Mutants killed |
|---|---|---|
| F1 | `test_507` (a wildcard of a recorded VF type is allowed), `test_508` (a VF is allowed while the pool is disabled) | 6 |
| F2 | `test_701` (no check before the PCI binder), `test_153` to `test_157` and `test_159` (a lease kept against a rule) | 11 |
| F3 | `test_404` and `test_510` (VFs before setup), `test_509` (the option from outside), `test_952` (`Assigned` lists the lease), `test_151` (a stray lease is released without a refusal) | 5, plus the 2 of `test_153` |
| F4 | `test_300` (memory changed by a failed write), `test_310` (`OSError` out of `domain-delete`), `test_311` and `test_312` (damaged records accepted) | 19 |
| F5 | `test_609` (no `default_dispvm` handler), `test_610` (a started DispVM keeps its lease), `test_611` (the restart removes the creation lease) | 6 |
| PF driver | `test_405` (a PF on pciback is accepted), `test_406` (the PF itself can be assigned) | 3 |

The round-5 test fixtures write records through `VFManager.update()`, which round 4 lacks. For this run only, the round-4 module got a two-line `update()` that changes the record in place and saves it, as round 4 itself did. Without that shim, every one of these tests stops at the missing method instead.
`test_118`, `test_219`, `test_501`, `test_503` and `test_506` pass on the round-4 code as well, and stay as regression tests.
The final run on the round-5 code killed all 155 mutants of the prototype, each by its named test.

Withdrawn in round 5, with the reason: the round-4 rule that a lease which the record does not give to its qube disables the pool (only that qube's start fails now); the round-4 rule that `qubesd-start` removes every lease of a halted qube (leases that may be kept now stay); and listing leases as assignments in the Admin API (they are hidden, section 2.2).

## 13. Review of round 3: findings, evidence and changes

| Finding | Verdict | Evidence | Change in round 4 |
|---|---|---|---|
| F1 [BLOCKER] a VF could change hands between `domain-pre-start` and `domain-pre-spawn`, through static assignments or `qvm-pci attach`, and its holder could be laundered by auto-attach and port `*` assignments | Confirmed | `qubes/vm/qubesvm.py:1421-1486` (awaits between the two events); `qubes/devices.py:181-231` (`attach()` checks no pool state); `templates/libvirt/xen.xml:176-181` (only required assignments); round-3 `on_domain_pre_spawn()` and `on_device_pre_attach()` | The lease is the only route; every other route is refused (section 2.2). A VF is used from the lease on, so nothing is recorded at spawn (section 2.4). |
| F2 [BLOCKER] the round-3 `device-pre-attach:pci` handler could run after `PCIDeviceExtension` had attached the VF | Confirmed for handlers on the same class | `qubes/ext/pci.py:424-447` (attach inside the pre-event); `qubes/ext/__init__.py:47-49`; `qubes/events.py:160-170` (set order) | The refusal is registered on `QubesVM`, which the dispatcher visits before `LocalVM` for pre-events (`qubes/events.py:148-150`, `qubes/vm/qubesvm.py:336`); a test drives the real dispatcher. |
| F3 [BLOCKER] the owner key was unspecified, and named DispVMs, duplicate UUIDs and removed qubes could pass a VF on | Confirmed | `qubes/vm/dispvm.py:118` (`DispVM` is not an `AppVM`); `qubes/app.py:521-526` (no UUID check), 568 (`domain-delete`) | Owner is `str(vm.uuid)`; own reuse only for AppVM and StandaloneVM with a unique UUID; no reuse for any DispVM; reuse turned off at `domain-delete` (section 2.4). |
| F4 [MAJOR] a corrupt or foreign record was silently replaced by an empty one | Confirmed | round-3 `VFManager.record` | Boot marker, atomic writes, `creating` state, and a pool disabled until a cold boot on any inconsistency (section 2.5). |
| F5 [MAJOR] Linux 6.19 lacks `vram_quota`, and a `kexec` or a BIOS without Driver-FLR breaks "fresh after reboot" | Confirmed; whether a cold boot resets all VF state on Panther Lake is unverified | ABI lines 132-135; `xe_device.c:609-610`, 684-689, 1173-1191 | Linux 7.0 checked for `xe`; Driver-FLR and cold boot documented as assumptions with an admin check (section 2.8); a cold-boot test in section 5. |
| F6 [MAJOR] removing the creation-time handler left preloads and failed starts of disposables behind | Confirmed, with one correction: `DispVM.start()` does call `cleanup()`, but `cleanup()` keeps an auto-cleanup disposable whose domain never existed | `qubes/vm/dispvm.py:844-856`, 979-1003, 1005-1020 | Unnamed disposables are leased at creation again; preloads are refused in both directions and at creation (section 2.3). |
| F7 [MAJOR] the kernel proposals had no prepare step and no aggregation over GTs | Confirmed | `drivers/vfio/pci/xe/main.c:88-99`; `xe_sriov_pf_control.c:135-147`; `xe_gt_sriov_pf_control.c:1855-1864` | Section 4 rewritten with the prepare step, all-GT aggregation and the pciback latch. |
| F8 [MINOR] the design and the prototype disagreed on the feature syntax, and the qubesd-start scan was undocumented | Confirmed | round-3 design sections 2.6, 6 and 2.12 against the round-3 prototype | One syntax, `<profile>:<N>`, in both; `generic` named by address with no reset guarantee (section 2.7); the scan in section 2.14. The review suggested a test-only `generic`; the decision after that review keeps it as a real, documented mode. |

Withdrawn in round 4, with the reason: the round-3 rule that a start failing before `domain-pre-spawn` keeps a VF fresh (a VF is now used from its lease on); recording VFs at `domain-pre-spawn` and `device-pre-attach:pci` (non-lease routes are refused instead); the round-3 permission for static assignments of pool VFs; and the round-3 rule that a record from another boot is ignored (it now disables the pool).

## 14. Review of round 2: findings and changes

All eight findings were confirmed in round 3; the changes as they stand after round 6:

| Finding | Change |
|---|---|
| F1 [BLOCKER] a PF recycle proves nothing about a VF's state | Withdrawn as a reuse path; no used VF goes to another qube (sections 2.4 and 3) |
| F2 [BLOCKER] the vanished-VF check raised `libvirtError` and missed static or hot-attached VFs | Addresses only, from the domain XML and assignment ports (sections 2.6 and 2.7, step 10) |
| F3 [BLOCKER] non-lease routes bypassed the record | Non-lease routes are refused (section 2.2) |
| F4 [MAJOR] stale libvirt node devices after `sriov_numvfs` | Wait for stale node devices before the one setup (section 2.7, step 11) |
| F5 [MAJOR] the pool drained under disposables, failed starts burned VFs, preloads held VFs | The drain is the stated limit; preloads are refused; a VF is used from its lease on (decided in round 4) |
| F6 [MAJOR] the `domain-load` cleanup broke offline loads and the load lock | `qubesd-start` instead (section 2.14) |
| F7 [MINOR] no local-memory check | `vram_quota` and Linux 7.0 for `xe` (sections 2.7 and 2.8) |
| F8 [MINOR] tests could not fail for load, vanished VFs, remove lag or non-lease use | Covered in the prototype (section 9) |

## 15. Review of round 1: findings and changes

| Finding | Change, as it stands after round 6 |
|---|---|
| F1 [BLOCKER] a VF reset returns before `xe` has cleaned the VF | qubesd does not reset VFs; no used VF goes to another qube |
| F2 [BLOCKER] re-creating VFs while a qube holds a vanished VF puts it in dom0's IOMMU domain | No re-creation within a boot; a changed `sriov_numvfs` disables the pool |
| F3 [BLOCKER] binding right after the `sriov_numvfs` write races libvirt | Bounded wait for libvirt, fail closed |
| F4 [MAJOR] disposables skipped checks, templates took VFs | Same lease routine for all; templates never |
| F5 [MAJOR] leases unsaved, stale leases, leaked reservations | Saves after lease changes, `qubesd-start` cleanup, undo on cancellation |
| F6 [MAJOR] threat model gaps | Section 7 |
| F7 [MAJOR] `sriov_vf_device` without leading zeros | Four-digit comparison |
| F8 [MINOR] incomplete ABI summary | Section 2.9 |
| F9 [MINOR] tests could not fail for several paths | Section 9 |
| Memory-study note: no IOMMU context without PCI at creation | Pool VFs are in the configuration at creation, never hot-attached |

## References

1. qubes-core-admin PR #1013: https://github.com/QubesOS/qubes-core-admin/pull/1013 (head `b4f3f4ceef9b7e8627eeb17a5d2eabfb41232828`)
2. qubes-issues #11293: https://github.com/QubesOS/qubes-issues/issues/11293
3. qubes-core-admin `release4.3` at `16d5a7333423497c0dcfd4ced50a69e958b0743b`: https://github.com/QubesOS/qubes-core-admin/tree/16d5a7333423497c0dcfd4ced50a69e958b0743b
4. qubes-core-admin `main`, `qubes/tools/qubesd.py`: https://github.com/QubesOS/qubes-core-admin/blob/d6f47cb426bfe65aff8cc444d37cde7e147d5c3d/qubes/tools/qubesd.py
5. Linux v7.3 `xe` SR-IOV ABI: https://github.com/torvalds/linux/blob/v7.3/Documentation/ABI/testing/sysfs-driver-intel-xe-sriov
6. Linux v7.3 `xe` driver: https://github.com/torvalds/linux/tree/v7.3/drivers/gpu/drm/xe
7. Linux v7.3 `xe-vfio-pci`: https://github.com/torvalds/linux/blob/v7.3/drivers/vfio/pci/xe/main.c
8. Linux v7.3 PCI SR-IOV core: https://github.com/torvalds/linux/blob/v7.3/drivers/pci/iov.c
9. Linux v7.3 xen-pciback: https://github.com/torvalds/linux/tree/v7.3/drivers/xen/xen-pciback
10. Xen `RELEASE-4.19.4`: https://github.com/xen-project/xen/tree/RELEASE-4.19.4 (`xen/drivers/passthrough`, `xen/common/page_alloc.c`, `xen/include/public/sysctl.h`, `tools/libs/light`)
11. libvirt v10.5.0 node device driver: https://github.com/libvirt/libvirt/blob/v10.5.0/src/node_device/node_device_udev.c
12. QubesOS/qubes-core-libvirt `release4.3` version file: https://github.com/QubesOS/qubes-core-libvirt/blob/release4.3/version
13. Qubes OS forum guide "Virtualised Intel GPU with SR-IOV" (topic 40649): https://forum.qubes-os.org/t/virtualised-intel-gpu-with-sr-iov/40649
14. The prior-art survey of 2026-12-11, `survey.md` in the same directory.
15. qubes-core-admin-client `release4.3` at `57a4b6c6baff05217abf071452da141e5a800f33`: https://github.com/QubesOS/qubes-core-admin-client/tree/57a4b6c6baff05217abf071452da141e5a800f33
16. qubes-core-admin-linux `release4.3`, the initramfs PCI hiding: https://github.com/QubesOS/qubes-core-admin-linux/blob/261db2ec539d01749966ecec7ef3466cb7eaad79/dracut/modules.d/90qubes-pciback/qubes-pciback.sh
