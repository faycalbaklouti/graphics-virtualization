"""Plain-text outputs of system tools, fixture side only, each written from its source.

xl vcpu-list: xen tools/xl/xl_vcpu.c print_vcpuinfo; xl dmesg crash excerpt: xen
xen/common/domain.c __domain_crash and xen/arch/x86/traps.c show_registers; /proc/swaps:
linux mm/swapfile.c swap_show; amdgpu_gem_info: linux amdgpu_gem.c and amdgpu_object.c
amdgpu_bo_print_info; dri name: linux drm_debugfs.c drm_name_info; AMD IOMMU dump: xen
drivers/passthrough/amd/pci_amd_iommu.c; xl pci-attach errors: libxl_pci.c; debug-key handler
list: xen common/keyhandler.c; xl pci lists and xl list: xen tools/xl/xl_pci.c and xl_info.c.
"""
from __future__ import annotations

import json


def xl_vcpu_list(rows: list[tuple]) -> str:
    """rows: (name, domid, vcpu, cpu, running, blocked, seconds)."""
    out = "%-32s %5s %5s %5s %5s %9s %s\n" % ("Name", "ID", "VCPU", "CPU", "State", "Time(s)",
                                             "Affinity (Hard / Soft)")
    for name, domid, vcpu, cpu, running, blocked, seconds in rows:
        out += "%-32s %5u %5u" % (name, domid, vcpu)
        out += "%5u %3c%c- " % (cpu, "r" if running else "-", "b" if blocked else "-")
        out += "%9.1f  " % seconds
        out += "all / all\n"
    return out


def xen_line(ns: int, text: str) -> str:
    usecs = ns // 1000
    return "(XEN) [%5d.%06d] %s\n" % (usecs // 1_000_000, usecs % 1_000_000, text)


def crash_excerpt(ns: int, domid: int, vcpu: int, pcpu: int, gfn: int, access: str, rip: int,
                  rsp: int) -> str:
    """PLAN.md A9 fail-closed crash as Xen logs it (mem_lending_fault_done, xen lane 457e5371), then the register dump."""
    v = f"d{domid}v{vcpu}"
    lines = [
        f"{v} lent gpa {gfn << 12:#x} {'write' if access in ('w', 'write') else 'read'}: lender replied 0x2, crashing domain",
        f"Domain {domid} (vcpu#{vcpu}) crashed on cpu#{pcpu}:",
        "----[ Xen-4.19.6  x86_64  debug=n  Not tainted ]----",
        f"CPU:    {pcpu}",
        f"RIP:    0033:[<{rip:016x}>]",
        f"RFLAGS: 0000000000010202   CONTEXT: hvm guest ({v})",
        f"rax: {0:016x}   rbx: {0x7ffd9b2e14c0:016x}   rcx: {0x400:016x}",
        f"rdx: {0x0004000000000000:016x}   rsi: {0x140000000:016x}   rdi: {0x7f0e3a5ff000:016x}",
        f"rbp: {0x7ffd9b2e1490:016x}   rsp: {rsp:016x}   r8:  {0:016x}",
        f"r9:  {0:016x}   r10: {0x22:016x}   r11: {0x246:016x}",
        f"r12: {0x7ffd9b2e15d8:016x}   r13: {0x401a60:016x}   r14: {0:016x}",
        f"r15: {0:016x}   cr0: {0x80050033:016x}   cr4: {0x3506f0:016x}",
        f"cr3: {0x1a2b5000:016x}   cr2: {0x7f0e3a5ff000:016x}",
        f"fsb: {0x4c8380:016x}   gsb: {0:016x}   gss: {0:016x}",
        "ds: 0000   es: 0000   fs: 0000   gs: 0000   ss: 002b   cs: 0033",
    ]
    return "".join(xen_line(ns + 9_000 * i, text) for i, text in enumerate(lines))


def proc_swaps(entries: list[tuple]) -> str:
    """entries: (path, is_block_device, size_kib, used_kib, priority)."""
    out = "Filename\t\t\t\tType\t\tSize\t\tUsed\t\tPriority\n"
    for path, is_block, size, used, prio in entries:
        out += path + "%*s" % (40 - len(path) if len(path) < 40 else 1, " ")
        out += "%s\t%d\t%s%d\t%s%d\n" % ("partition" if is_block else "file\t", size,
                                          "\t" if size < 10000000 else "", used,
                                          "\t" if used < 10000000 else "", prio)
    return out


def gem_info(clients: list[tuple]) -> str:
    """clients: (pid, comm, [(handle, bytes, placement, attributes)])."""
    out = ""
    for pid, comm, bos in clients:
        out += "pid %8d command %s:\n" % (pid, comm)
        for handle, size, placement, attributes in bos:
            out += "\t\t0x%08x: %12d byte %s%s\n" % (handle, size, placement, attributes)
    return out


def dri_name(pci_slot: str) -> str:
    return f"amdgpu dev={pci_slot} unique={pci_slot}\n"


def amd_iommu_dump(ns: int, domid: int, ram_pages: int, mfn_base: int) -> tuple[str, int]:
    """'o' key dump of one HVM domain with IOMMU superpages: 4 KiB leaves below 2 MiB, 2 MiB above."""
    lines = [f"AMD IOMMU d{domid} table has 3 levels"]
    for dfn in [*range(0x0, 0xA0), *range(0xC0, 0x200)]:
        lines.append(f"  dfn: {dfn:08x}  mfn: {mfn_base + 0x400 + dfn:08x}  rw")
    for dfn in range(0x200, ram_pages, 0x200):
        lines.append(f" dfn: {dfn:08x}  mfn: {mfn_base + 0x800 + dfn:08x}  rw")
    text = "".join(xen_line(ns + 1_700 * i, line) for i, line in enumerate(lines))
    return text, ns + 1_700 * len(lines)


def pci_attach_refused(domid: int, bdf: tuple[int, int, int, int], errno_text: str) -> str:
    dom, bus, dev, fn = bdf
    return (f"libxl: error: libxl_pci.c:1434:pci_add_dm_done: Domain {domid}:xc_assign_device failed: "
            f"{errno_text}\n"
            f"libxl: error: libxl_pci.c:1714:device_pci_add_done: Domain {domid}:libxl__device_pci_add "
            f"failed for PCI device {dom:x}:{bus:x}:{dev:x}.{fn:x} (rc -3)\n")


def xl_list_long(domid: int, name: str, uuid: str, vcpus: int, maxmem_kib: int, mem_kib: int) -> str:
    """`xl list -l <vm>`: libxl's JSON (yajl beautify, 4-space indent; default-valued fields omitted)."""
    config = {
        "c_info": {"type": "pvh", "name": name, "uuid": uuid, "run_hotplug_scripts": "True",
                   "passthrough": "disabled"},
        "b_info": {"max_vcpus": vcpus, "avail_vcpus": list(range(vcpus)), "max_memkb": maxmem_kib,
                   "target_memkb": mem_kib, "shadow_memkb": 7168, "sched_params": {},
                   "kernel": "/var/lib/qubes/vm-kernels/6.17.9-1.fc41/vmlinuz",
                   "cmdline": "root=/dev/mapper/dmroot ro nomodeset console=hvc0 rd_NO_PLYMOUTH "
                              "rd.plymouth.enable=0 plymouth.enable=0 xen_scrub_pages=0",
                   "ramdisk": "/var/lib/qubes/vm-kernels/6.17.9-1.fc41/initramfs",
                   "type.pvh": {"pvshim": "False"},
                   "arch_x86": {"msr_relaxed": "False"}},
        "disks": [{"pdev_path": f"/dev/qubes_dom0/vm-{name}-{d}", "vdev": f"xvd{v}", "backend": "phy",
                   "format": "raw", "readwrite": 1 if d != "root-snap" else 0}
                  for d, v in (("root-snap", "a"), ("private-snap", "b"), ("volatile", "c"))],
        "on_poweroff": "destroy", "on_reboot": "destroy", "on_crash": "destroy",
    }
    return json.dumps([{"domid": domid, "config": config}], indent=4) + "\n"


# xen/common/keyhandler.c show_handlers(): every installed key in ASCII order. The keys of a release build of Xen
# 4.19 on an AMD host with an IOMMU, which registers 'o' (iommu_setup(), drivers/passthrough/iommu.c).
XEN_KEYS = {"*": "print all diagnostics", "+": "increase log level threshold", "-": "decrease log level threshold",
            "0": "dump Dom0 registers", "A": "toggle alternative key handling", "C": "trigger a crashdump",
            "G": "toggle host/guest log level adjustment", "H": "dump heap info", "I": "dump HVM irq info",
            "M": "dump MSI state", "N": "trigger an NMI", "Q": "dump PCI devices", "R": "reboot machine",
            "V": "dump IOMMU intremap tables", "a": "dump timer queues", "c": "dump ACPI Cx structures",
            "d": "dump registers", "e": "dump evtchn info", "g": "print grant table usage", "h": "show this message",
            "i": "dump interrupt bindings", "m": "memory info", "n": "NMI statistics", "o": "dump iommu page tables",
            "q": "dump domain (and guest debug) info", "r": "dump run queues", "s": "dump softtsc stats",
            "t": "display multi-cpu clock info", "u": "dump NUMA info", "v": "dump AMD-V VMCBs",
            "w": "synchronously dump console ring buffer (dmesg)", "z": "dump IOAPIC info"}


def key_handlers(ns: int, keys: dict = XEN_KEYS) -> tuple[str, int]:
    """'h' (`xl debug-keys h`): the pressed line, then one line per installed key."""
    lines = ["'h' pressed -> showing installed handlers"]
    lines += [f" key '{k}' (ascii '{ord(k):02x}') => {keys[k]}" for k in sorted(keys, key=ord)]
    return "".join(xen_line(ns + 900 * i, line) for i, line in enumerate(lines)), ns + 900 * len(lines)


def pci_assignable_list(bdfs: list[tuple[int, int, int, int]]) -> str:
    """`xl pci-assignable-list` (tools/xl/xl_pci.c pciassignable_list without -n): BDF, a space, no name."""
    return "".join("%04x:%02x:%02x.%01x \n" % bdf for bdf in bdfs)


def pci_list(devices: list[tuple[int, tuple[int, int, int, int]]]) -> str:
    """`xl pci-list <vm>` (xl_pci.c pcilist): nothing for no device, else a header and vdevfn + BDF rows."""
    if not devices:
        return ""
    return "Vdev Device\n" + "".join("%02x.%01x %04x:%02x:%02x.%01x\n" % ((vdevfn >> 3) & 0x1F, vdevfn & 7, *bdf)
                                     for vdevfn, bdf in devices)


def xl_list(rows: list[tuple]) -> str:
    """`xl list` (tools/xl/xl_info.c list_domains). rows: (name or None, domid, mem_mib, vcpus, state, seconds), state the
    six letters r b p s <reason> d; a dying domain has no name left and prints "(null)"."""
    out = "Name                                        ID   Mem VCPUs\tState\tTime(s)\n"
    for name, domid, mem, vcpus, state, seconds in rows:
        out += "%-40s %5d %5lu %5d     %s  %8.1f\n" % (name or "(null)", domid, mem, vcpus, state, seconds)
    return out


def xenstore_ls(nodes: list[tuple[str, str]]) -> str:
    """`xenstore-ls -f`: one `<path> = "<value>"` line per node, parents first."""
    return "".join(f'{path} = "{value}"\n' for path, value in nodes)
