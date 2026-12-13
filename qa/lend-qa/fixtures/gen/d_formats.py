"""Renderers of real tool output for the desktop fixtures.

Each function returns text in the format one real command prints on Qubes R4.3 dom0 (Fedora 41), in
a Fedora 44 qube or on Debian 13, filled with the values passed in. Sources of the formats: real
runs on a Debian 13 host (`systemctl show -p` property order, `systemctl list-units --plain` columns,
`journalctl -o short-monotonic`, /proc/<pid>/status, `ls -l /proc/<pid>/fd`, `lspci -nnk`,
`efibootmgr`), Fedora 41 containers (`rpm -q --qf`, `dnf history info`: evidence 09), Xvfb
(`xwininfo -root -tree`, `xprop`: evidence 08), the project's published xenstore and guest logs, and
the source of the printing program where named.
"""
import re
import time

from d_common import GUEST_KERNEL, S

#: `systemctl show -p` prints the Service interface's properties before the Unit interface's
SHOW_ORDER = ("MainPID", "FileDescriptorStoreMax", "NFileDescriptorStore", "Result", "ExecMainStartTimestampMonotonic",
              "ExecMainPID", "ExecMainCode", "ExecMainStatus", "ControlGroup", "Id", "ActiveState", "SubState",
              "InvocationID")


def systemctl_show(props: dict) -> str:
    if set(props) - set(SHOW_ORDER):
        raise ValueError(f"no known position for {sorted(set(props) - set(SHOW_ORDER))}")
    return "".join(f"{key}={props[key]}\n" for key in SHOW_ORDER if key in props)


def list_units(rows: list[tuple[str, str, str, str, str]]) -> str:
    """systemctl list-units --all --plain --no-legend --full: UNIT LOAD ACTIVE SUB DESCRIPTION"""
    if not rows:
        return ""
    widths = [max(len(row[i]) for row in rows) for i in range(4)]
    return "".join(" ".join(row[i].ljust(widths[i]) for i in range(4)) + " " + row[4] + "\n"
                   for row in rows)


def journal_short_monotonic(entries: list[tuple[int, str, int, str]], host: str = "dom0") -> str:
    """journalctl -o short-monotonic: entries are (CLOCK_MONOTONIC ns, identifier, pid, message)"""
    return "".join(f"[{t // S:5d}.{t % S // 1000:06d}] {host} {ident}[{pid}]: {msg}\n"
                   for t, ident, pid, msg in entries)


def journal_short_iso_precise(entries: list[tuple[int, str, int, str]], host: str = "dom0") -> str:
    """journalctl -o short-iso-precise on a dom0 in UTC (systemd 255 and later put a colon in the offset): entries are
    (CLOCK_REALTIME ns, identifier, pid, message); no entry prints `-- No entries --`"""
    return "".join(f"{time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(t // S))}.{t % S // 1000:06d}+00:00 {host} "
                   f"{ident}[{pid}]: {msg}\n" for t, ident, pid, msg in entries) or "-- No entries --\n"


def xenstore_ls(entries: list[tuple[str, str]]) -> str:
    """xenstore-ls -f: one `path = "value"` line per node, children in sorted order"""
    return "".join(f'{path} = "{value}"\n' for path, value in entries)


def xenstore_ls_absent(path: str) -> str:
    """stderr of xenstore-ls -f on a missing node (err(1, "xs_directory (%s)", path)); rc 1"""
    return f"xenstore-ls: xs_directory ({path}): No such file or directory\n"


def virtio_backend(xid: int, fe_path: str) -> list[tuple[str, str]]:
    """The backend nodes libxl writes for the virtio GPU of domain xid, all states Connected"""
    b = f"/local/domain/0/backend/virtio/{xid}/0"
    return [(b, ""), (b + "/base", "0xfc007000"), (b + "/frontend", fe_path),
            (b + "/frontend-id", str(xid)), (b + "/grant_usage", "1"), (b + "/irq", "0"),
            (b + "/online", "1"), (b + "/shm_base", "0x140000000"), (b + "/shm_size", "0x40000000"),
            (b + "/size", "0x1000"), (b + "/state", "4"), (b + "/transport", "mmio"),
            (b + "/type", "virtio,device16")]


def virtio_frontend(xid: int, evtchn: int) -> list[tuple[str, str]]:
    f = f"/local/domain/{xid}/device/virtio-mmio/0"
    return [(f, ""), (f + "/backend", f"/local/domain/0/backend/virtio/{xid}/0"), (f + "/backend-id", "0"),
            (f + "/event-channel", str(evtchn)), (f + "/state", "4")]


def dom0_backends(xids: list[int], virtio_xid: int | None = None) -> list[tuple[str, str]]:
    """xenstore-ls -f /local/domain/0/backend: dom0's block backend of each domain and, for virtio_xid (an opted-in
    qube on the candidate packages), the virtio GPU backend"""
    nodes = [("/local/domain/0/backend", ""), ("/local/domain/0/backend/vbd", "")]
    for xid in xids:
        b = f"/local/domain/0/backend/vbd/{xid}/51712"
        nodes += [(f"/local/domain/0/backend/vbd/{xid}", ""), (b, ""), (b + "/frontend", f"/local/domain/{xid}/device/vbd/51712"),
                  (b + "/frontend-id", str(xid)), (b + "/state", "4")]
    if virtio_xid is not None:
        nodes += [("/local/domain/0/backend/virtio", ""), (f"/local/domain/0/backend/virtio/{virtio_xid}", ""),
                  *virtio_backend(virtio_xid, f"/local/domain/{virtio_xid}/device/virtio-mmio/0")]
    return nodes


def dumpxml(name: str, uuid: str, xid: int, virt_mode: str, kernel: str, cmdline: str, virtio_video: bool,
            pty: int) -> str:
    """virsh -c xen:///system dumpxml of a running qube rendered from Qubes' templates/libvirt/xen.xml;
    an HVM qube with a dom0 kernel keeps <cmdline> (core-admin test_600_libvirt_xml_hvm_dom0_kernel)"""
    hvm = virt_mode == "hvm"
    lines = [f"<domain type='xen' id='{xid}'>", f"  <name>{name}</name>", f"  <uuid>{uuid}</uuid>",
             "  <memory unit='KiB'>4096000</memory>", "  <currentMemory unit='KiB'>409600</currentMemory>",
             "  <vcpu placement='static'>2</vcpu>", "  <os>"]
    if hvm:
        lines += ["    <type arch='x86_64' machine='xenfv'>hvm</type>", "    <loader type='rom'>hvmloader</loader>",
                  f"    <cmdline>{cmdline}</cmdline>", "    <boot dev='cdrom'/>", "    <boot dev='hd'/>"]
    else:
        k = f"/var/lib/qubes/vm-kernels/{kernel}"
        lines += ["    <type arch='x86_64' machine='xenpvh'>xenpvh</type>", f"    <kernel>{k}/vmlinuz</kernel>",
                  f"    <initrd>{k}/initramfs</initrd>", f"    <cmdline>{cmdline}</cmdline>"]
    lines += ["  </os>", "  <features>", "    <pae/>", "    <acpi/>", "    <apic/>", "    <viridian/>",
              "  </features>", "  <cpu mode='host-passthrough'>", "    <feature policy='disable' name='vmx'/>",
              "    <feature policy='disable' name='svm'/>", "    <feature policy='require' name='invtsc'/>",
              "  </cpu>"]
    lines += (["  <clock offset='variable' adjustment='0' basis='utc'/>"] if hvm else
              ["  <clock offset='utc' adjustment='reset'>", "    <timer name='tsc' mode='native'/>", "  </clock>"])
    lines += ["  <on_poweroff>destroy</on_poweroff>", "  <on_reboot>destroy</on_reboot>",
              "  <on_crash>destroy</on_crash>", "  <devices>"]
    if hvm:
        lines.append("    <emulator type='stubdom-linux' cmdline='-qubes-audio:audiovm_xid=-1'/>")
    volumes = [(f"/dev/qubes_dom0/vm-{name}-root-snap", "xvda", False),
               (f"/dev/qubes_dom0/vm-{name}-private-snap", "xvdb", False),
               (f"/dev/qubes_dom0/vm-{name}-volatile", "xvdc", False)]
    if not hvm:
        volumes.append((f"/var/lib/qubes/vm-kernels/{kernel}/modules.img", "xvdd", True))
    for source, target, readonly in volumes:
        lines += ["    <disk type='block' device='disk'>", "      <driver name='phy'/>",
                  f"      <source dev='{source}'/>", f"      <target dev='{target}' bus='xen'/>"]
        lines += ["      <readonly/>"] if readonly else []
        lines += ["      <script path='/etc/xen/scripts/qubes-block'/>", "    </disk>"]
    lines += [f"    <console type='pty' tty='/dev/pts/{pty}'>", f"      <source path='/dev/pts/{pty}'/>",
              "      <target type='xen' port='0'/>", "    </console>"]
    if hvm:
        lines += ["    <input type='tablet' bus='usb'/>", "    <input type='mouse' bus='ps2'/>",
                  "    <input type='keyboard' bus='ps2'/>", "    <graphics type='qubes'/>", "    <video>",
                  "      <model type='vga' vram='16384' heads='1' primary='yes'/>", "    </video>"]
    if virtio_video:
        lines += ["    <video>", "      <model type='virtio' heads='1' primary='yes' blob='on'/>", "    </video>"]
    lines += ["    <memballoon model='xen'/>", "  </devices>", "</domain>"]
    return "\n".join(lines) + "\n"


LSPCI = r"""00:00.0 Host bridge [0600]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Root Complex [1022:14d8]
	Subsystem: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Root Complex [1022:14d8]
00:00.2 IOMMU [0806]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge IOMMU [1022:14d9]
	Subsystem: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge IOMMU [1022:14d9]
00:01.0 Host bridge [0600]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Dummy Host Bridge [1022:14da]
00:02.0 Host bridge [0600]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Dummy Host Bridge [1022:14da]
00:02.1 PCI bridge [0604]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge GPP Bridge [1022:14db]
	Subsystem: Advanced Micro Devices, Inc. [AMD] Device [1022:1453]
	Kernel driver in use: pcieport
	Kernel modules: shpchp
00:02.2 PCI bridge [0604]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge GPP Bridge [1022:14db]
	Subsystem: Advanced Micro Devices, Inc. [AMD] Device [1022:1453]
	Kernel driver in use: pcieport
	Kernel modules: shpchp
00:03.0 Host bridge [0600]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Dummy Host Bridge [1022:14da]
00:03.1 PCI bridge [0604]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge GPP Bridge [1022:14db]
	Subsystem: Advanced Micro Devices, Inc. [AMD] Device [1022:1453]
	Kernel driver in use: pcieport
	Kernel modules: shpchp
00:03.2 PCI bridge [0604]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge GPP Bridge [1022:14db]
	Subsystem: Advanced Micro Devices, Inc. [AMD] Device [1022:1453]
	Kernel driver in use: pcieport
	Kernel modules: shpchp
00:03.3 PCI bridge [0604]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge GPP Bridge [1022:14db]
	Subsystem: Advanced Micro Devices, Inc. [AMD] Device [1022:1453]
	Kernel driver in use: pcieport
	Kernel modules: shpchp
00:03.4 PCI bridge [0604]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge GPP Bridge [1022:14db]
	Subsystem: Advanced Micro Devices, Inc. [AMD] Device [1022:1453]
	Kernel driver in use: pcieport
	Kernel modules: shpchp
00:04.0 Host bridge [0600]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Dummy Host Bridge [1022:14da]
00:08.0 Host bridge [0600]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Dummy Host Bridge [1022:14da]
00:08.1 PCI bridge [0604]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Internal GPP Bridge to Bus [C:A] [1022:14dd]
	Subsystem: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Internal GPP Bridge to Bus [C:A] [1022:14dd]
	Kernel driver in use: pcieport
	Kernel modules: shpchp
00:08.3 PCI bridge [0604]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Internal GPP Bridge to Bus [C:A] [1022:14dd]
	Subsystem: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Internal GPP Bridge to Bus [C:A] [1022:14dd]
	Kernel driver in use: pcieport
	Kernel modules: shpchp
00:14.0 SMBus [0c05]: Advanced Micro Devices, Inc. [AMD] FCH SMBus Controller [1022:790b] (rev 71)
	Subsystem: Advanced Micro Devices, Inc. [AMD] FCH SMBus Controller [1022:790b]
	Kernel driver in use: piix4_smbus
	Kernel modules: i2c_piix4, sp5100_tco
00:14.3 ISA bridge [0601]: Advanced Micro Devices, Inc. [AMD] FCH LPC Bridge [1022:790e] (rev 51)
	Subsystem: Advanced Micro Devices, Inc. [AMD] FCH LPC Bridge [1022:790e]
00:18.0 Host bridge [0600]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Data Fabric; Function 0 [1022:14e0]
00:18.1 Host bridge [0600]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Data Fabric; Function 1 [1022:14e1]
00:18.2 Host bridge [0600]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Data Fabric; Function 2 [1022:14e2]
00:18.3 Host bridge [0600]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Data Fabric; Function 3 [1022:14e3]
	Kernel driver in use: k10temp
	Kernel modules: k10temp
00:18.4 Host bridge [0600]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Data Fabric; Function 4 [1022:14e4]
00:18.5 Host bridge [0600]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Data Fabric; Function 5 [1022:14e5]
00:18.6 Host bridge [0600]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Data Fabric; Function 6 [1022:14e6]
00:18.7 Host bridge [0600]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge Data Fabric; Function 7 [1022:14e7]
01:00.0 PCI bridge [0604]: ASPEED Technology, Inc. AST1150 PCI-to-PCI Bridge [1a03:1150] (rev 06)
	Subsystem: ASPEED Technology, Inc. AST1150 PCI-to-PCI Bridge [1a03:1150]
	Kernel modules: shpchp
02:00.0 VGA compatible controller [0300]: ASPEED Technology, Inc. ASPEED Graphics Family [1a03:2000] (rev 52)
	Subsystem: ASPEED Technology, Inc. ASPEED Graphics Family [1a03:2000]
	Kernel driver in use: ast
	Kernel modules: ast
03:00.0 SATA controller [0106]: ASMedia Technology Inc. ASM1064 Serial ATA Controller [1b21:1064] (rev 02)
	Subsystem: ASMedia Technology Inc. Device [1b21:2116]
	Kernel driver in use: ahci
	Kernel modules: ahci
04:00.0 Non-Volatile memory controller [0108]: Samsung Electronics Co Ltd NVMe SSD Controller PM9A1/PM9A3/980PRO [144d:a80a]
	Subsystem: Samsung Electronics Co Ltd SSD 980 PRO [144d:a801]
	Kernel driver in use: nvme
	Kernel modules: nvme
05:00.0 Non-Volatile memory controller [0108]: Samsung Electronics Co Ltd NVMe SSD Controller PM9A1/PM9A3/980PRO [144d:a80a]
	Subsystem: Samsung Electronics Co Ltd SSD 980 PRO [144d:a801]
	Kernel driver in use: nvme
	Kernel modules: nvme
06:00.0 Ethernet controller [0200]: Intel Corporation I210 Gigabit Network Connection [8086:1533] (rev 03)
	Kernel driver in use: igb
	Kernel modules: igb
07:00.0 Ethernet controller [0200]: Intel Corporation I210 Gigabit Network Connection [8086:1533] (rev 03)
	Kernel driver in use: igb
	Kernel modules: igb
08:00.0 VGA compatible controller [0300]: Advanced Micro Devices, Inc. [AMD/ATI] Granite Ridge [Radeon Graphics] [1002:13c0] (rev c5)
	Subsystem: Advanced Micro Devices, Inc. [AMD/ATI] Granite Ridge [Radeon Graphics] [1002:13c0]
	Kernel driver in use: amdgpu
	Kernel modules: amdgpu
08:00.2 Encryption controller [1080]: Advanced Micro Devices, Inc. [AMD] Family 19h PSP/CCP [1022:1649]
	Subsystem: Advanced Micro Devices, Inc. [AMD] Family 19h PSP/CCP [1022:1649]
	Kernel driver in use: ccp
	Kernel modules: ccp
08:00.3 USB controller [0c03]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge USB 3.1 xHCI [1022:15b6]
	Subsystem: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge USB 3.1 xHCI [1022:15b6]
	Kernel driver in use: xhci_hcd
	Kernel modules: xhci_pci
08:00.4 USB controller [0c03]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge USB 3.1 xHCI [1022:15b7]
	Subsystem: Advanced Micro Devices, Inc. [AMD] Device [1022:15b6]
	Kernel driver in use: xhci_hcd
	Kernel modules: xhci_pci
09:00.0 USB controller [0c03]: Advanced Micro Devices, Inc. [AMD] Raphael/Granite Ridge USB 2.0 xHCI [1022:15b8]
	Subsystem: Advanced Micro Devices, Inc. [AMD] Device [1022:15b6]
	Kernel driver in use: xhci_hcd
	Kernel modules: xhci_pci"""


def lspci_nnk(gpu_driver: str = "amdgpu") -> str:
    """lspci -nnk of the AMD host as Qubes dom0 sees it: NICs and USB controllers held by pciback
    for sys-net and sys-usb, the Radeon iGPU 1002:13c0 bound to gpu_driver"""
    out, current = [], ""
    for line in LSPCI.splitlines():
        if not line.startswith("\t"):
            current = line
        if line == "\tKernel driver in use: igb" or line == "\tKernel driver in use: xhci_hcd":
            line = "\tKernel driver in use: pciback"
        if "[1002:13c0]" in current and line == "\tKernel driver in use: amdgpu":
            line = f"\tKernel driver in use: {gpu_driver}"
        out.append(line)
    return "\n".join(out) + "\n"


def xl_info(release: str, kversion: str, build_id: str, compile_date: str, extra: str = ".6") -> str:
    rows = [
        ("host", "dom0"), ("release", release), ("version", kversion), ("machine", "x86_64"),
        ("nr_cpus", "8"), ("max_cpu_id", "15"), ("nr_nodes", "1"), ("cores_per_socket", "8"),
        ("threads_per_core", "2"), ("cpu_mhz", "3799.998"),
        ("hw_caps", "178bfbff:76f8320b:2fd3fbff:75c237ff:0000000f:f1bf97a9:00405fce:00000780"),
        ("virt_caps", "pv hvm hvm_directio pv_directio hap shadow iommu_hap_pt_share gnttab-v1 gnttab-v2"),
        ("total_memory", "63094"), ("free_memory", "4211"), ("sharing_freed_memory", "0"),
        ("sharing_used_memory", "0"), ("outstanding_claims", "0"), ("free_cpus", "0"), ("xen_major", "4"),
        ("xen_minor", "19"), ("xen_extra", extra), ("xen_version", f"4.19{extra}"),
        ("xen_caps", "xen-3.0-x86_64 hvm-3.0-x86_32 hvm-3.0-x86_32p hvm-3.0-x86_64 "),
        ("xen_scheduler", "credit2"), ("xen_pagesize", "4096"),
        ("platform_params", "virt_start=0xffff800000000000"), ("xen_changeset", ""),
        ("xen_commandline", "placeholder console=none dom0_mem=min:1024M dom0_mem=max:4096M ucode=scan "
                            "smt=off gnttab_max_frames=2048 gnttab_max_maptrack_frames=4096 no-real-mode edd=off"),
        ("cc_compiler", "gcc (GCC) 14.3.1 20250808 (Red Hat 14.3.1-3)"), ("cc_compile_by", "user"),
        ("cc_compile_domain", ""), ("cc_compile_date", compile_date), ("build_id", build_id),
        ("xend_config_format", "4")]
    return "".join(f"{key:<23}: {value}\n" for key, value in rows)


def rpm_q(rows: list[tuple[str, str | None, str | None]]) -> tuple[str, int]:
    """rpm -q --qf '%{NAME} %{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH} %{SIGPGP:pgpsig}\\n' NAME...:
    rows are (name, epoch:version-release.arch or None when not installed, SIGPGP text or None)"""
    out = [f"package {name} is not installed" if evra is None else f"{name} {evra} {sig or '(none)'}"
           for name, evra, sig in rows]
    return "\n".join(out) + "\n", sum(evra is None for _, evra, _ in rows)


def rpm_sig(key_id: str, when: str) -> str:
    """%{SIGPGP:pgpsig} of an rpmsign --rpmv3 package (date as strftime %c in the C locale)"""
    return f"RSA/SHA256, {when}, Key ID {key_id}"


def dnf_history_info(tid: int, begin: str, end: str, rpmdb: tuple[str, str], description: str,
                     altered: list[tuple[str, str, str, str]]) -> str:
    """dnf5 history info: altered rows are (action, name-epoch:version-release.arch, reason, repository)"""
    w = [max(len(h), *(len(r[i]) for r in altered)) for i, h in enumerate(("Action", "Package", "Reason"))]
    table = ["  " + " ".join(cell.ljust(w[i]) for i, cell in enumerate(row[:3])) + " " + row[3]
             for row in [("Action", "Package", "Reason", "Repository")] + altered]
    return "\n".join([
        f"Transaction ID : {tid}", f"Begin time     : {begin}", f"Begin rpmdb    : {rpmdb[0]}",
        f"End time       : {end}", f"End rpmdb      : {rpmdb[1]}", "User           : 0 Super User <root>",
        "Status         : Ok", "Releasever     : 4.3", f"Description    : {description}",
        "Comment        : ", "Packages altered:", *table, "", ""])


def dnf_history_list(rows: list[tuple[int, str, str, int]]) -> str:
    """dnf5 history list into a pipe, newest first, as Qubes R4.3's dom0 prints it: rows are (transaction ID, command
    line, begin time, packages altered); the command line is cut to 38 columns and Action(s) is left empty"""
    w = max(2, *(len(str(row[0])) for row in rows))
    out = [f"{'ID':<{w}} {'Command line':<38} {'Date and time':<19} Action(s) Altered"]
    out += [f"{tid:>{w}} {command[:38]:<38} {when:<19} {'':<9} {altered:>7}" for tid, command, when, altered in rows]
    return "\n".join(out) + "\n"


def proc_swaps(rows: list[tuple[str, str, int, int, int]]) -> str:
    """/proc/swaps as Linux 6.12's swap_show prints it: rows are (file name, "partition" or "file", size and used in
    KiB, priority)"""
    out = ["Filename\t\t\t\tType\t\tSize\t\tUsed\t\tPriority"]
    for name, kind, size, used, prio in rows:
        pad = " " * (40 - len(name) if len(name) < 40 else 1)
        kind_text = "partition" if kind == "partition" else "file\t"
        size_tab, used_tab = ("\t" if size < 10000000 else ""), ("\t" if used < 10000000 else "")
        out.append(f"{name}{pad}{kind_text}\t{size}\t{size_tab}{used}\t{used_tab}{prio}")
    return "\n".join(out) + "\n"


def find_utf8(text: str) -> str:
    """GNU find's missing-directory lines as dom0's UTF-8 locale prints them, with U+2018 and U+2019 around each path
    (the bare-metal run of update r6: `find: ‘/run/qubes-virtgpu/7’: No such file or directory`)"""
    return re.sub(r"^find: '(.*)': No such file or directory$", "find: \u2018\\1\u2019: No such file or directory", text,
                  flags=re.M)


def os_release_qubes(version: str) -> str:
    return (f'NAME=Qubes\nVERSION="{version} (R4.3)"\nID=qubes\nVERSION_ID={version}\n'
            f'PRETTY_NAME="Qubes OS {version} (R4.3)"\nANSI_COLOR="0;31"\nCPE_NAME="cpe:/o:ITL:qubes:{version}"\n')


def qubes_release(version: str) -> str:
    return f"Qubes release {version} (R4.3)\n"


OS_RELEASE_DEBIAN_13 = (
    'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nNAME="Debian GNU/Linux"\nVERSION_ID="13"\n'
    'VERSION="13 (trixie)"\nVERSION_CODENAME=trixie\nDEBIAN_VERSION_FULL=13.8\nID=debian\n'
    'HOME_URL="https://www.debian.org/"\nSUPPORT_URL="https://www.debian.org/support"\n'
    'BUG_REPORT_URL="https://bugs.debian.org/"\n')


def efibootmgr(current: str, order: str = "0003,0005,0001,000B,0004", bootnext: str | None = None) -> str:
    """efibootmgr 18, which prints each entry's device path without -v. On the AMD host every boot starts with the
    network (PXE) entries; Qubes boots through a one-shot BootNext. The MAC and the partition GUIDs are placeholders,
    not taken from any device."""
    return (f"BootCurrent: {current}\n" + (f"BootNext: {bootnext}\n" if bootnext else "") + f"Timeout: 1 seconds\nBootOrder: {order}\n"
            "Boot0001* Qubes\tHD(1,GPT,00000000-0000-4000-8000-00000000000a,0x800,0x200000)/\\EFI\\qubes\\grubx64.efi\n"
            "Boot0003* UEFI: PXE IPv4 Realtek PCIe 2.5GBE Family Controller\tPciRoot(0x0)/Pci(0x2,0x1)/Pci(0x0,0x0)/"
            "MAC(020000000001,0)/IPv4(0.0.0.0,0,DHCP,0.0.0.0,0.0.0.0,0.0.0.0)\n"
            "Boot0004* UEFI: Built-in EFI Shell\tVenMedia(5023b95c-db26-429b-a648-bd47664c8012)\n"
            "Boot0005* UEFI: PXE IPv6 Realtek PCIe 2.5GBE Family Controller\tPciRoot(0x0)/Pci(0x2,0x1)/Pci(0x0,0x0)/"
            "MAC(020000000001,0)/IPv6([::]:<->[::]:,0,0)\n"
            "Boot000B* debian\tHD(1,GPT,00000000-0000-4000-8000-00000000000b,0x800,0x100000)/\\EFI\\debian\\shimx64.efi\n")


def lsinitrd(release: str, date: str) -> str:
    """dracut's lsinitrd of a Fedora 41 dom0 initramfs (early microcode image, then the main image)"""
    def entry(mode, links, size, path):
        return f"{mode} {links:3d} root     root     {size:8d} {date} {path}"
    m = f"usr/lib/modules/{release}"
    main = [entry("drwxr-xr-x", 12, 0, "."), entry("lrwxrwxrwx", 1, 7, "bin -> usr/bin"),
            entry("drwxr-xr-x", 2, 0, "dev"), entry("crw-r--r--", 1, 0, "dev/console").replace("       0 ", "   5,   1 "),
            entry("drwxr-xr-x", 11, 0, "etc"), entry("-rw-r--r--", 1, 16, "etc/hostname"),
            entry("-rw-r--r--", 1, 132, "etc/initrd-release"), entry("lrwxrwxrwx", 1, 7, "lib -> usr/lib"),
            entry("lrwxrwxrwx", 1, 9, "lib64 -> usr/lib64"), entry("drwxr-xr-x", 8, 0, "usr"),
            entry("drwxr-xr-x", 30, 0, "usr/lib"), entry("drwxr-xr-x", 3, 0, "usr/lib/modules"),
            entry("drwxr-xr-x", 3, 0, m), entry("drwxr-xr-x", 3, 0, m + "/kernel"),
            entry("drwxr-xr-x", 6, 0, m + "/kernel/drivers"), entry("drwxr-xr-x", 2, 0, m + "/kernel/drivers/xen"),
            entry("-rw-r--r--", 1, 19644, m + "/kernel/drivers/xen/xen-blkback.ko.xz"),
            entry("-rw-r--r--", 1, 28188, m + "/kernel/drivers/xen/xen-pciback.ko.xz"),
            entry("-rw-r--r--", 1, 30960, m + "/kernel/drivers/xen/xen-privcmd.ko.xz"),
            entry("-rw-r--r--", 1, 9721, m + "/modules.dep"), entry("-rw-r--r--", 1, 12380, m + "/modules.dep.bin"),
            entry("-rw-r--r--", 1, 211, m + "/modules.order")]
    sep = "=" * 72
    return "\n".join([
        f"Image: /boot/initramfs-{release}.img: 41M", sep, "Early CPIO image", sep,
        entry("drwxr-xr-x", 3, 0, "."), entry("-rw-r--r--", 1, 2, "early_cpio"),
        entry("drwxr-xr-x", 3, 0, "kernel"), entry("drwxr-xr-x", 3, 0, "kernel/x86"),
        entry("drwxr-xr-x", 2, 0, "kernel/x86/microcode"),
        entry("-rw-r--r--", 1, 97404, "kernel/x86/microcode/AuthenticAMD.bin"), sep,
        "Version: dracut-102-11.fc41", "", f"Arguments:  --kver '{release}' -f", "", "dracut modules:",
        "systemd", "systemd-initrd", "i18n", "lvm", "dm", "kernel-modules", "qubes-pciback", "resume",
        "rootfs-block", "terminfo", "udev-rules", "usrmount", "base", "fs-lib", "shutdown", sep,
        *main, sep, ""])


def proc_status(name: str, pid: int, ppid: int, uid: int, gid: int, groups: list[int], cap_eff: str,
                cap_bnd: str, no_new_privs: int, seccomp: int) -> str:
    """cat /proc/<pid>/status (fs/proc/array.c) of a service process"""
    ids = lambda v: f"{v}\t{v}\t{v}\t{v}"  # noqa: E731
    group_text = "".join(f"{g} " for g in groups)
    return "".join(f"{key}:\t{value}\n" for key, value in [
        ("Name", name), ("Umask", "0007"), ("State", "S (sleeping)"), ("Tgid", pid), ("Ngid", 0), ("Pid", pid),
        ("PPid", ppid), ("TracerPid", 0), ("Uid", ids(uid)), ("Gid", ids(gid)), ("FDSize", 64),
        ("Groups", group_text), ("NStgid", pid), ("NSpid", pid), ("NSpgid", pid), ("NSsid", pid),
        ("Kthread", 0), ("VmPeak", "  1563852 kB"), ("VmSize", "  1495240 kB"), ("VmLck", "       0 kB"),
        ("VmPin", "       0 kB"), ("VmHWM", "   112836 kB"), ("VmRSS", "   109912 kB"), ("RssAnon", "    41208 kB"),
        ("RssFile", "    68704 kB"), ("RssShmem", "       0 kB"), ("VmData", "   189020 kB"),
        ("VmStk", "      132 kB"), ("VmExe", "     4612 kB"), ("VmLib", "   127420 kB"), ("VmPTE", "      532 kB"),
        ("VmSwap", "       0 kB"), ("HugetlbPages", "       0 kB"), ("CoreDumping", 0), ("THP_enabled", 1),
        ("untag_mask", "0xffffffffffffffff"), ("Threads", 9), ("SigQ", "0/247296"),
        ("SigPnd", "0000000000000000"), ("ShdPnd", "0000000000000000"), ("SigBlk", "0000000000000000"),
        ("SigIgn", "0000000000001000"), ("SigCgt", "0000000100004440"), ("CapInh", "0000000000000000"),
        ("CapPrm", cap_eff), ("CapEff", cap_eff), ("CapBnd", cap_bnd), ("CapAmb", "0000000000000000"),
        ("NoNewPrivs", no_new_privs), ("Seccomp", seccomp), ("Seccomp_filters", 7 if seccomp else 0),
        ("Speculation_Store_Bypass", "thread force mitigated"), ("SpeculationIndirectBranch", "conditional enabled"),
        ("Cpus_allowed", "ffff"), ("Cpus_allowed_list", "0-15"), ("Mems_allowed", "1"),
        ("Mems_allowed_list", "0"), ("voluntary_ctxt_switches", 4818), ("nonvoluntary_ctxt_switches", 37),
        ("x86_Thread_features", ""), ("x86_Thread_features_locked", "")])


def ls_fd(user: str, group: str, date: str, fds: list[tuple[int, str, str]]) -> str:
    """ls -l /proc/<pid>/fd: fds are (number, permission string, link target), sorted like ls"""
    rows = sorted(fds, key=lambda fd: str(fd[0]))
    return "total 0\n" + "".join(f"{perm} 1 {user} {group} 64 {date} {num} -> {target}\n"
                                 for num, perm, target in rows)


def xwininfo_tree(root: str, frames: list[tuple[str, str, str, tuple]]) -> str:
    """xwininfo -root -tree: frames are top-level windows (id, name text, class text, geometry
    (w, h, x, y), optional child (id, name text, class text, (w, h, x, y))), top-most first"""
    lines = ["", f"xwininfo: Window id: {root} (the root window) (has no name)", "",
             f"  Root window id: {root} (the root window) (has no name)", "  Parent window id: 0x0 (none)",
             f"     {len(frames)} child{'ren' if len(frames) != 1 else ''}:"]
    for wid, name, cls, (w, h, x, y), child in frames:
        lines.append(f"     {wid} {name}: ({cls})  {w}x{h}+{x}+{y}  +{x}+{y}")
        if child:
            cid, cname, ccls, (cw, ch, cx, cy) = child
            lines += ["        1 child:", f"        {cid} {cname}: ({ccls})  {cw}x{ch}+{cx}+{cy}  +{x + cx}+{y + cy}"]
    return "\n".join(lines + ["", ""])


def xprop_qubes_window(vm: str, title: str, label_index: int, label_rgb: int, vm_window: int) -> str:
    """xprop -id of a dom0 window that qubes-guid made for a qube's window (newest property first)"""
    cls = f'"{vm}:vk-nonce-present", "{vm}:vk-nonce-present"'
    return "".join([
        "_NET_FRAME_EXTENTS(CARDINAL) = 3, 3, 20, 3\n", "_NET_WM_DESKTOP(CARDINAL) = 0\n",
        "WM_STATE(WM_STATE):\n\t\twindow state: Normal\n\t\ticon window: 0x0\n",
        f'_NET_WM_NAME(UTF8_STRING) = "{title}"\n', f'WM_ICON_NAME(UTF8_STRING) = "{title}"\n',
        f'WM_NAME(UTF8_STRING) = "{title}"\n',
        "WM_NORMAL_HINTS(WM_SIZE_HINTS):\n\t\tprogram specified size: 256 by 128\n"
        "\t\tprogram specified minimum size: 256 by 128\n\t\tprogram specified maximum size: 256 by 128\n",
        f"WM_CLASS(STRING) = {cls}\n", f'_QUBES_VMNAME(STRING) = "{vm}"\n',
        f"_QUBES_LABEL(CARDINAL) = {label_index}\n", f"_QUBES_LABEL_COLOR(CARDINAL) = {label_rgb}\n",
        f"_QUBES_VMWINDOWID(WINDOW): window id # 0x{vm_window:x}\n"])


def guest_dmesg_virtio_gpu(t: float, host_visible: bool) -> list[str]:
    """virtio_gpu's DRM_INFO lines (drivers/gpu/drm/virtio/virtgpu_kms.c, drm_drv.c)"""
    lines = []
    if host_visible:
        lines.append((t, "[drm] Host memory window: 0x140000000 +0x40000000"))
    lines += [(t + 0.000021, f"[drm] features: +virgl -edid +resource_blob {'+' if host_visible else '-'}host_visible"),
              (t + 0.000024, "[drm] features: +context_init -blob_alignment"),
              (t + 0.004811, "[drm] KMS disabled"), (t + 0.004937, "[drm] number of cap sets: 2"),
              (t + 0.011402, "[drm] cap set 0: id 5, max-version 0, max-size 16"),
              (t + 0.011980, "[drm] cap set 1: id 6, max-version 0, max-size 64"),
              (t + 0.032517, "[drm] Initialized virtio_gpu 0.1.0 for virtio-mmio.0.auto on minor 0")]
    return [f"[{when:12.6f}] {text}" for when, text in lines]


def guest_dmesg(extra: list[str], cmdline: str) -> str:
    """A Qubes PVH guest's dmesg (first boot lines), with extra driver lines merged by time"""
    base = [(0.0, f"Linux version {GUEST_KERNEL} (user@build) (gcc (GCC) 16.2.1 20261029 (Red Hat 16.2.1-3), "
                  "GNU ld version 2.45.1-1.fc44) #1 SMP PREEMPT_DYNAMIC Thu Nov 27 12:00:00 UTC 2026"),
            (0.0, f"Command line: {cmdline}"),
            (0.0, "BIOS-provided physical RAM map:"),
            (0.0, "Hypervisor detected: Xen HVM"), (0.0, "Xen version 4.19."),
            (0.156831, "xen: PV spinlocks enabled"), (0.325636, "xen:events: Using FIFO-based ABI"),
            (0.389452, "xen:grant_table: Grant tables using version 1 layout"),
            (0.389483, "Grant table initialized"), (0.404070, "xen:balloon: Initialising balloon driver"),
            (1.204118, "systemd[1]: Detected virtualization xen."),
            (1.902334, "EXT4-fs (xvda3): mounted filesystem with ordered data mode. Quota mode: none.")]
    lines = [f"[{when:12.6f}] {text}" for when, text in base] + extra
    return "\n".join(sorted(lines, key=lambda l: float(l[1:13]))) + "\n"


DEBUGFS_FEATURES = ("virgl            : yes\nedid             : no\nindirect         : yes\n"
                    "resource uuid    : no\nblob resources   : yes\ncontext init     : yes\n"
                    "cap sets         : 2\nscanouts         : 0\nhost visible region : 0x140000000 +0x40000000\n")
