"""S01: real packaged host, stock then candidate, BootNext round trip."""
from __future__ import annotations

import json
import lzma
import re
import struct
from datetime import datetime, timezone
from pathlib import Path

from ..common import HOLDERS, PROBE_ONLY_DROPIN, probe, probe_only_check, probe_only_path, xenstore, xenstore_window
from ..probelines import first
from ..raw import CaseData, Cmd, Unbound, Unparseable
from ..verdict import Outcome, Report, all_ok

#: R6-R3: a window lender unit as collect accepts one (collectors/lab.WINDOW_LENDER_UNIT, the same pattern; the
#: unit tests keep the two equal): a template unit's instance named by the window's domid
WINDOW_LENDER_UNIT = re.compile(r"[\w.\\-]+@\{xid\}\.service")

STAGES = ("stock", "candidate", "recovery", "return")
QUBES_STAGES = ("stock", "candidate", "return")
QUBES = ("candidate", "return")
WHERE = {"stock": "dom0", "candidate": "dom0", "recovery": "debian", "return": "dom0"}
#: each stage's raw boot identity (RAW-FORMAT.md S01 `boot-id`), the stage chain's evidence
BOOT_ID_PATH = "/proc/sys/kernel/random/boot_id"
BOOT_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
#: A record was taken on its stage's boot when its CLOCK_REALTIME - CLOCK_MONOTONIC offset is within this of the
#: stage's boot-id record: collect samples both clocks together for every record (collect.now()), so on one boot the
#: offset moves only by clock slewing and steps. stage-chain requires every two stages' offsets to differ by more than
#: twice this (S01b R7, kept): two boots' offsets differ by the earlier boot's uptime when it restarted plus the
#: restart itself through the firmware's POST. In S01's live flow every stage's boot lasts many minutes (its collect
#: run, the probe qube's start, the package transaction or the BootNext set-up) and every reboot adds the POST, so two
#: real boots are never within 60 s; a clock step of more than 30 s inside one stage's collect run fails that stage,
#: which is then collected again.
BOOT_SKEW_NS = 30 * 10**9
#: the listing collect reads a probe qube's window from (collectors/lab.listed_window)
BACKEND_LISTING = ["xenstore-ls", "-f", "/local/domain/0/backend"]
PRIVCMD_NOTE = "/sys/module/xen_privcmd/notes/.note.gnu.build-id"
RPM_QUERY = ["rpm", "-q", "--qf", r"%{NAME} %{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH} %{SIGPGP:pgpsig}\n"]
#: S01c: dom0's rpmcanon keeps a received package's RSAHEADER and drops its SIGPGP, so the signature is read here;
#: the install takes several dnf transactions, each read with its begin time printed in UTC
RPM_RSA_QUERY = ["rpm", "-q", "--qf", r"%{NAME} %{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH} %{RSAHEADER:pgpsig}\n"]
DNF_HISTORY_LIST = ["env", "TZ=UTC", "dnf", "history", "list"]
DNF_HISTORY_INFO = ["env", "TZ=UTC", "dnf", "history", "info"]
MODULE_READERS = {".xz": ["xz", "-dc"], ".zst": ["zstd", "-dc"]}
#: the recovery stage's evidence of Debian's own system and of the untouched target disk (S01b R2)
HYPERVISOR = ["sh", "-c", 'if [ -e /sys/hypervisor/type ]; then echo "hypervisor $(cat /sys/hypervisor/type)"; '
              'else echo "hypervisor none"; fi; if [ -e /proc/xen ]; then echo "proc-xen present"; '
              'else echo "proc-xen absent"; fi']
FINDMNT = ["findmnt", "--json", "--list", "--output", "TARGET,SOURCE,FSTYPE"]
LSBLK = ["lsblk", "--json", "--output", "NAME,PATH,TYPE,PARTUUID,FSTYPE,MOUNTPOINTS"]
#: S01c: whether Debian uses a device-mapper device its initramfs activated on the target (open count, swap)
DMSETUP = ["dmsetup", "info", "-c", "--noheadings", "-o", "name,open,uuid"]
SWAPS = ["cat", "/proc/swaps"]
#: the command of each record whose command names nothing else; rpm, lsinitrd, privcmd-module, the probe qube's
#: records and the probe session name what they read, and their checks give rec() that argv
ARGV = {"boot-id": ["cat", BOOT_ID_PATH], "os-release": ["cat", "/etc/os-release"], "uname": ["uname", "-r"],
        "dmi": ["cat", "/sys/class/dmi/id/sys_vendor", "/sys/class/dmi/id/product_name"], "efibootmgr": ["efibootmgr"],
        "qubes-release": ["cat", "/etc/qubes-release"], "xl-info": ["xl", "info"], "lspci": ["lspci", "-nnk"],
        "privcmd-note": ["cat", PRIVCMD_NOTE], "privcmd-module-path": ["modinfo", "-n", "xen_privcmd"],
        "dnf-history": ["dnf", "history", "info", "last"], "probe-window-xenstore": BACKEND_LISTING,
        "hypervisor": HYPERVISOR, "findmnt": FINDMNT, "lsblk": LSBLK, "dnf-history-list": DNF_HISTORY_LIST,
        "dmsetup": DMSETUP, "swaps": SWAPS}
#: every record collect writes for each stage (collectors/host.py s01; tests/test_collectors.py checks they agree)
COMMON_RECORDS = ("boot-id", "os-release", "uname", "dmi", "efibootmgr")
QUBES_RECORDS = ("qubes-release", "xl-info", "rpm", "lspci", "lsinitrd", "privcmd-note", "privcmd-module-path",
                 "privcmd-module", "probe-start", "probe-window-xid", "probe-window-xenstore", "probe")
RECOVERY_RECORDS = ("hypervisor", "findmnt", "lsblk", "dmsetup", "swaps")
#: S01c, candidate and return: besides these, one `dnf-history-tx-<id>` per transaction dnf-history-list names
SIGNATURE_RECORDS = ("rpm-rsaheader", "dnf-history-list")
#: R6-A1, candidate and return: the probe qube's window steps run under probe_only (collectors/lab, diag5 L1), the
#: lend-session holders listed right before the probe session; the probe qube's shutdown afterwards is
#: `probe-only/shutdown-<probe qube>` (stage-probe-only)
PROBE_ONLY_RECORDS = ("probe-only/absent", "probe-only/drop-in", "probe-only/daemon-reload", "probe-holders",
                      "probe-only/undo-drop-in", "probe-only/undo-daemon-reload")
PROBE_SHUTDOWN = "probe-only/shutdown-"
RECORDS = {s: COMMON_RECORDS + (QUBES_RECORDS if s in QUBES_STAGES else RECOVERY_RECORDS)
           + (("dnf-history",) if s == "candidate" else ())
           + (SIGNATURE_RECORDS + PROBE_ONLY_RECORDS if s in QUBES else ()) for s in STAGES}
#: Every record must print its evidence (S01b R5), except these, whose empty output is what success looks like, and
#: the probe qube's shutdown (PROBE_SHUTDOWN: qvm-shutdown --wait prints nothing when the qube stops)
SILENT = {"probe-start": "qvm-start --skip-if-running prints nothing when it starts the qube or finds it running",
          "probe-only/absent": "test ! -e prints nothing: its exit 0 says the drop-in was not there",
          "probe-only/drop-in": "mkdir -p and cat into the drop-in print nothing",
          "probe-only/daemon-reload": "systemctl daemon-reload prints nothing",
          "probe-only/undo-drop-in": "rm -f prints nothing",
          "probe-only/undo-daemon-reload": "systemctl daemon-reload prints nothing"}


def silent(obs: str) -> bool:
    return obs in SILENT or obs.startswith(PROBE_SHUTDOWN)


#: what S01's criterion names (GOAL.md S01, D1): the context and expect.json may add packages, never drop these
REQUIRED_PACKAGES = ("xen-hypervisor", "kernel-latest")
#: The stock stage queries only what stock Qubes has installed, so that its query exits 0 (S01b R3, R5); the candidate
#: stages also query the stock `kernel`, which stays installed beside kernel-latest
STOCK_PACKAGES = ("kernel", "kernel-modules", "xen-hypervisor")
CANDIDATE_PACKAGES = (*REQUIRED_PACKAGES, "kernel")
QUBES_RELEASE = "4.3.2"
GPU_PCI_ID = "1002:13c0"
#: allgpu: an Intel host's GPU, expect.json's gpu_pci_id: no criterion names one, so the context does, and it must be an
#: Intel device (PCI vendor 8086)
INTEL_GPU = re.compile(r"8086:[0-9a-f]{4}")
NVIDIA_GPU = re.compile(r"10de:[0-9a-f]{4}")
BUILD_ID = re.compile(r"(?:[0-9a-f]{2}){16,32}")
KEY_ID = re.compile(r"[0-9a-f]{16}")
KERNEL_RELEASE = re.compile(r"\d+\.\d+\S*")
XEN_VERSION = re.compile(r"\d+\.\d+\.\d+")
PARTUUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
#: expect.json keys naming the target disk's partitions by GPT partition UUID (S01b R2)
TARGET_PARTS = ("target_esp_partuuid", "target_xbootldr_partuuid", "target_lvm_partuuid")
DEVICE_MAPPER = ("crypt", "lvm", "dm")
#: how /proc/swaps names a device-mapper device: by its kernel name, which the lsblk record does not show
DM_KERNEL_NAME = re.compile(r"/dev/dm-\d+")
INSTALLED = ("Install", "Upgrade", "Downgrade", "Reinstall")
# Whether the probe qube of each Qubes stage has a lending window (decision 2): stock runs before the candidate
# packages exist, so libxl writes no virtio backend keys, and a window there means the stage was not stock.
WINDOW_EXPECTED = {"stock": False, "candidate": True, "return": True}
VIRTUAL_VENDORS = ("qemu", "kvm", "bochs", "vmware", "virtualbox", "xen", "microsoft", "innotek", "parallels")
NT_GNU_BUILD_ID = 3


def notes_build_id(blob: bytes) -> str | None:
    pos = 0
    try:
        while pos + 12 <= len(blob):
            namesz, descsz, ntype = struct.unpack_from("<III", blob, pos)
            name_end = pos + 12 + ((namesz + 3) & ~3)
            desc = blob[name_end:name_end + descsz]
            if ntype == NT_GNU_BUILD_ID and blob[pos + 12:pos + 12 + namesz].rstrip(b"\0") == b"GNU":
                return desc.hex()
            pos = name_end + ((descsz + 3) & ~3)
    except struct.error as exc:   # S01b R9: a truncated note fails the check that reads it, by name
        raise Unparseable(f"ELF note: {exc}") from exc
    return None


def elf_build_id(data: bytes) -> str | None:
    try:
        if data.startswith(b"\xfd7zXZ\x00"):
            data = lzma.decompress(data)
        if data[:4] != b"\x7fELF" or len(data) < 5 or data[4] != 2:
            raise Unparseable("module is not a 64-bit ELF (or an xz-compressed one)")
        shoff, = struct.unpack_from("<Q", data, 0x28)
        shentsize, shnum = struct.unpack_from("<HH", data, 0x3A)
        for i in range(shnum):
            sh_type, = struct.unpack_from("<I", data, shoff + i * shentsize + 4)
            off, size = struct.unpack_from("<QQ", data, shoff + i * shentsize + 0x18)
            if sh_type == 7:
                found = notes_build_id(data[off:off + size])
                if found:
                    return found
    except (lzma.LZMAError, struct.error) as exc:   # S01b R9: a truncated module fails the check, by name
        raise Unparseable(f"module ELF: {exc}") from exc
    return None


def os_release(text: str) -> dict[str, str]:
    return {k: v.strip().strip('"') for k, v in (l.split("=", 1) for l in text.splitlines() if "=" in l)}


def rpm_table(text: str) -> dict[str, list[tuple[str, str]]]:
    """rpm -q --qf lines -> package name -> every installed instance (epoch:version-release.arch, signing key id) in
    rpm's order: installonly packages such as kernel-latest keep several (S01b R4)"""
    out: dict[str, list[tuple[str, str]]] = {}
    for line in text.splitlines():
        m = re.match(r"^(\S+) (\S+:\S+) (.*)$", line)
        if m:
            key = re.search(r"Key ID ([0-9a-f]{16})", m.group(3))
            out.setdefault(m.group(1), []).append((m.group(2), key.group(1) if key else ""))
    return out


def nevra_matches(name: str, evra: str, want: str) -> bool:
    return want in (evra, f"{name}-{evra}")


def boot_current(text: str) -> str | None:
    m = re.search(r"^BootCurrent:\s*(\S+)", text, re.M)
    return m.group(1) if m else None


def efi_listing(text: str) -> tuple[str | None, list[str], dict[str, str]]:
    """efibootmgr 18's listing: BootNext (None when unset), BootOrder, and each entry's device path"""
    nxt = re.search(r"^BootNext:\s*(\S+)", text, re.M)
    order = re.search(r"^BootOrder:\s*(\S+)", text, re.M)
    entries = {m.group(1): m.group(2) for m in re.finditer(r"^Boot([0-9A-Fa-f]{4})\*? [^\t\n]*\t([^\n]*)$", text, re.M)}
    return nxt.group(1) if nxt else None, order.group(1).split(",") if order else [], entries


def network_entry(device_path: str) -> bool:
    """A network boot (PXE or HTTP) entry: its device path ends in the NIC's MAC node and an IPv4, IPv6 or URI node"""
    return "/MAC(" in device_path and re.search(r"/(IPv4|IPv6|Uri)\(", device_path) is not None


def block_devices(text: str) -> list[dict]:
    """lsblk --json's tree of devices; Unparseable unless it has one"""
    try:
        devices = json.loads(text)["blockdevices"]
    except (ValueError, KeyError, TypeError) as exc:
        raise Unparseable(f"lsblk: {exc!r}") from exc
    if not isinstance(devices, list) or not devices:
        raise Unparseable("lsblk listed no block device")
    return devices


def descendants(device: dict) -> list[dict]:
    found = []
    for child in device.get("children") or []:
        found += [child, *descendants(child)]
    return found


def mount_sources(text: str) -> dict[str, str]:
    """findmnt --json --list -> mount point -> its source device"""
    try:
        return {m["target"]: m["source"] for m in json.loads(text)["filesystems"]}
    except (ValueError, KeyError, TypeError) as exc:
        raise Unparseable(f"findmnt: {exc!r}") from exc


def amdgpu_bound(lspci: str, pci_id: str) -> bool:
    return driver_bound(lspci, pci_id, "amdgpu")


def driver_bound(lspci: str, pci_id: str, driver: str) -> bool:
    """`lspci -nnk` shows the device pci_id with `Kernel driver in use: <driver>`"""
    block, found = [], False
    for line in lspci.splitlines():
        if not line.startswith(("\t", " ")):
            if found:
                break
            found = f"[{pci_id}]" in line
            block = []
        elif found:
            block.append(line.strip())
    return found and f"Kernel driver in use: {driver}" in block


def open_counts(text: str) -> dict[str, str]:
    """dmsetup info -c --noheadings -o name,open,uuid: device-mapper device name -> its open count, or nothing when
    dmsetup printed `No devices found`; any other line than <name>:<open count>:<uuid> is unparseable"""
    if text.strip() == "No devices found":
        return {}
    counts: dict[str, str] = {}
    for line in text.splitlines():
        fields = line.split(":", 2)
        if len(fields) != 3 or not fields[0] or not fields[1].isdigit() or fields[0] in counts:
            raise Unparseable(f"dmsetup line {line!r} is not <name>:<open count>:<uuid>")
        counts[fields[0]] = fields[1]
    return counts


def swap_areas(text: str) -> list[str]:
    """/proc/swaps: the Filename of each active swap area, below the header; any other line than <file> <partition or
    file> <size> <used> <priority> is unparseable (Linux escapes white space in the file name)"""
    lines = text.splitlines()
    if not lines or not lines[0].startswith("Filename"):
        raise Unparseable(f"/proc/swaps begins {lines[:1]}, not with its Filename header")
    areas = []
    for line in lines[1:]:
        fields = line.split()
        if len(fields) != 5 or fields[1] not in ("partition", "file") or not fields[2].isdigit() \
                or not fields[3].isdigit() or not re.fullmatch(r"-?\d+", fields[4]):
            raise Unparseable(f"/proc/swaps line {line!r} is not <file> <type> <size> <used> <priority>")
        areas.append(fields[0])
    return areas


def history_ids(text: str) -> list[str]:
    """`dnf history list`'s transaction IDs: the rows whose first column is a number"""
    return [row.split()[0] for row in text.splitlines() if row.split() and row.split()[0].isdigit()]


def transaction_begin(info: str) -> int | None:
    """`dnf history info`'s Begin time as epoch ns (printed in UTC: collect runs it with TZ=UTC), or None"""
    m = re.search(r"^Begin time\s*:\s*(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s*$", info, re.M)
    if not m:
        return None
    return int(datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp()) * 10**9


def transaction(history: str) -> set[str]:
    """The name-epoch:version-release.arch of every package `dnf history info` lists as installed by the transaction"""
    rows = history.split("Packages altered:", 1)[1].splitlines() if "Packages altered:" in history else []
    return {cells[1] for cells in (row.split() for row in rows) if len(cells) >= 2 and cells[0] in INSTALLED}


def module_path(path: str, release: str) -> bool:
    return path.startswith((f"/lib/modules/{release}/", f"/usr/lib/modules/{release}/")) and \
        re.search(r"\.ko(\.xz|\.zst)?$", path) is not None


def verify(data: CaseData, rep: Report, flags: dict, expect: dict) -> None:
    st = lambda stage, obs: f"{stage}/{obs}"

    def boot(stage: str) -> Cmd:
        """The stage's boot-id record, its first record and the anchor of the others: it read the boot id and exited 0"""
        b = data.cmd(st(stage, "boot-id"))
        if b.argv != ARGV["boot-id"] or b.where != WHERE[stage] or b.rc != 0 or not BOOT_ID.fullmatch(b.out.strip()) \
                or b.t0_real is None:
            raise Unbound(f"{stage}/boot-id: {b.argv} on {b.where} exit {b.rc} read no boot id")
        return b

    def off_boot(stage: str, obs: str, t0_mono: int, t0_real: int | None, anchor: Cmd) -> str | None:
        """Why a record of the stage was not taken on the stage's boot after its boot-id record, or None"""
        if t0_real is None:
            return f"{stage}/{obs} has no CLOCK_REALTIME"
        skew = (t0_real - t0_mono) - (anchor.t0_real - anchor.t0)
        if abs(skew) > BOOT_SKEW_NS or t0_mono < anchor.t0:
            return (f"{stage}/{obs} was not taken on {stage}'s boot after its boot-id record: clock offset "
                    f"{skew / 1e9:+.1f} s from it, monotonic start {t0_mono} vs {anchor.t0}")
        return None

    def rec(stage: str, obs: str, argv=None) -> Cmd:
        """A record of the stage bound to it (D2, S01b R5): S01's command for it (ARGV, or the argv or test given), on the
        stage's host, exit 0, printing its evidence (all but SILENT records), taken on the stage's own boot after its
        boot-id record; Unbound otherwise"""
        anchor = boot(stage)
        c = data.cmd(st(stage, obs))
        want = ARGV[obs] if argv is None else argv
        if not (want(c.argv) if callable(want) else c.argv == want) or c.where != WHERE[stage] or c.rc != 0:
            raise Unbound(f"{stage}/{obs}: {c.argv} on {c.where} exit {c.rc}, not S01's command for it on "
                          f"{WHERE[stage]} with exit 0")
        if not silent(obs) and not c.stdout.strip():
            raise Unbound(f"{stage}/{obs}: {c.argv} printed nothing")
        problem = off_boot(stage, obs, c.t0, c.t0_real, anchor)
        if problem:
            raise Unbound(problem)
        return c

    def probe_qube() -> str:
        """The qube the run's context names for the probe (private/context.json, written by collect)"""
        name = data.json("context.json").get("probe_qube")
        if not isinstance(name, str) or not name:
            raise Unparseable(f"context.json probe_qube {name!r} names no qube")
        return name

    def argv_for(stage: str, obs: str):
        """S01's command for a record of the stage: ARGV, or built from what the run's context and the stage's own
        records name (the probe qube, the running release, the module path)"""
        if obs == "rpm":
            names = STOCK_PACKAGES if stage == "stock" else CANDIDATE_PACKAGES
            return (lambda argv: argv == RPM_QUERY + list(STOCK_PACKAGES)) if stage == "stock" else \
                (lambda argv: argv[:4] == RPM_QUERY and all(p in argv[4:] for p in names))
        if obs == "rpm-rsaheader":
            return lambda argv: argv[:4] == RPM_RSA_QUERY and argv[4:] == rec(stage, "rpm", argv_for(stage, "rpm")).argv[4:]
        if obs.startswith("dnf-history-tx-"):
            return DNF_HISTORY_INFO + [obs.removeprefix("dnf-history-tx-")]
        if obs == "lsinitrd":
            return ["lsinitrd", f"/boot/initramfs-{rec(stage, 'uname').out.strip()}.img"]
        if obs == "privcmd-module":
            path = rec(stage, "privcmd-module-path").out.strip()
            return MODULE_READERS.get(Path(path).suffix, ["cat"]) + [path]
        if obs == "probe-start":
            return ["qvm-start", "--skip-if-running", probe_qube()]
        if obs == "probe-window-xid":
            return ["xl", "domid", probe_qube()]
        if obs == "probe":
            return lambda argv: len(argv) == 1 and Path(argv[0]).name == "lend-probe"
        if obs in ("probe-only/absent", "probe-only/undo-drop-in"):
            path = probe_only_path(window_lender_unit())[1]
            return ["test", "!", "-e", path] if obs == "probe-only/absent" else ["rm", "-f", path]
        if obs == "probe-only/drop-in":
            return ["sh", "-c", 'mkdir -p "$1" && cat > "$1/$2"', "sh", probe_only_path(window_lender_unit())[0],
                    PROBE_ONLY_DROPIN]
        if obs in ("probe-only/daemon-reload", "probe-only/undo-daemon-reload"):
            return ["systemctl", "daemon-reload"]
        if obs == "probe-holders":
            return HOLDERS
        if obs.startswith(PROBE_SHUTDOWN):
            return ["qvm-shutdown", "--wait", "--timeout", "120", probe_qube()]
        return ARGV[obs]

    def window_lender_unit() -> str:
        """The unit probe_only made a no-op in the candidate and return stages (private/context.json, as collect read it)"""
        unit = data.json("context.json").get("window_lender_unit")
        if not (isinstance(unit, str) and WINDOW_LENDER_UNIT.fullmatch(unit)):
            raise Unparseable(f"context.json window_lender_unit {unit!r} is no <name>@{{xid}}.service instance")
        return unit

    def stage_probe_only(stage: str) -> Outcome:
        """R6-A1: the candidate and return stages ran the probe qube's window steps under probe_only (collectors/lab,
        diag5 L1), in this order: the drop-in that makes the window lender unit a no-op was absent, was written and
        systemd reloaded, the probe qube started and its window was read, the lend-session holders were listed, the
        probe session ran, then the probe qube shut down, the drop-in was removed and systemd reloaded. Each record is
        bound to the stage (rec); the holders listing itself is judged by borrower-window-probe-only."""
        steps = ["probe-only/absent", "probe-only/drop-in", "probe-only/daemon-reload", "probe-start", "probe-window-xid",
                 "probe-holders", "probe", f"{PROBE_SHUTDOWN}{probe_qube()}", "probe-only/undo-drop-in",
                 "probe-only/undo-daemon-reload"]
        recs = [rec(stage, obs, argv_for(stage, obs)) for obs in steps]
        late = [f"{a} -> {b}" for a, b, x, y in zip(steps, steps[1:], recs, recs[1:]) if x.t1 > y.t0]
        return not late, f"{stage}: " + (f"out of order: {late}" if late else
                                         "the window lender unit was a no-op from before the probe qube started until "
                                         "after it stopped")

    def wanted(key: str, shape: re.Pattern) -> str:
        value = expect[key]
        if not isinstance(value, str) or not shape.fullmatch(value.lower()):
            raise Unparseable(f"expect.json {key} {value!r} is not {shape.pattern}")
        return value.lower()

    def wanted_nevra(key: str, name: str) -> str:
        value = expect[key]
        if not isinstance(value, str) or not re.fullmatch(rf"(?:{re.escape(name)}-)?\d+:\S+-\S+\.\w+", value):
            raise Unparseable(f"expect.json {key} {value!r} names no {name} epoch:version-release.arch")
        return value

    def transactions(stage: str) -> dict[str, Cmd]:
        """S01c: each transaction the stage's `dnf history list` names -> its own `dnf history info` record"""
        ids = history_ids(rec(stage, "dnf-history-list").out)
        if not ids:
            raise Unbound(f"{stage}/dnf-history-list names no transaction")
        return {tid: rec(stage, f"dnf-history-tx-{tid}", argv_for(stage, f"dnf-history-tx-{tid}")) for tid in ids}

    def installed_between(stage: str) -> set[str]:
        """S01c: what the transactions the stage lists installed, of those that began after the stock stage's boot-id
        record and before the candidate stage's (dnf prints whole seconds of UTC: collect runs it with TZ=UTC)"""
        after, before = boot("stock").t0_real, boot("candidate").t0_real
        out: set[str] = set()
        for tid, info in transactions(stage).items():
            begin = transaction_begin(info.out)
            if begin is None:
                raise Unparseable(f"{stage}/dnf-history-tx-{tid} shows no Begin time")
            if after <= begin and begin + 10**9 <= before:
                out |= transaction(info.out)
        return out

    def rpm(stage: str, needed) -> dict[str, list[tuple[str, str]]]:
        query = rec(stage, "rpm", argv_for(stage, "rpm"))
        if not all(p in query.argv[4:] for p in needed):
            raise Unbound(f"{stage}/rpm: {query.argv[4:]} does not query {list(needed)}")
        return rpm_table(query.out)

    def xl_info(stage: str) -> dict[str, str]:
        return {k.strip(): v.strip() for k, v in (l.split(":", 1) for l in rec(stage, "xl-info").out.splitlines() if ":" in l)}

    def module_ids(stage: str, release: str) -> tuple[str | None, str | None]:
        """The loaded xen_privcmd's build ID (its /sys/module note) and that of the module file modinfo names for the
        running kernel; Unbound when that file is no module of the running release"""
        loaded = notes_build_id(rec(stage, "privcmd-note").stdout)
        path = rec(stage, "privcmd-module-path").out.strip()
        if not module_path(path, release):
            raise Unbound(f"{stage}: modinfo named {path!r}, no module of the running kernel {release}")
        return loaded, elf_build_id(rec(stage, "privcmd-module", argv_for(stage, "privcmd-module")).stdout)

    def chain() -> Outcome:
        """Judged from each stage's own records, never from collect's stage.json: every record S01 writes for the stage
        (RECORDS) is there and bound to the stage (rec: its command, host, exit 0, output and boot); the four boot ids
        differ, and so do the boots' clock offsets, by more than twice BOOT_SKEW_NS; each stage's efibootmgr listing
        has a BootCurrent; and every record of a stage was taken (CLOCK_REALTIME) after every record of the stage
        before, stock -> candidate -> recovery -> return. Boots that are no stage may come between two stages (S01b
        R1: a Debian boot that rehearses the candidate under QEMU): order, distinct boots and each record's binding
        are judged, never that one stage's boot follows the other's directly."""
        bad, boots, offsets, spans = [], {}, {}, {}
        for s in STAGES:
            anchor = boot(s)
            boots[s], offsets[s] = anchor.out.strip(), anchor.t0_real - anchor.t0
            times = []
            for obs in RECORDS[s]:
                try:
                    c = rec(s, obs, argv_for(s, obs))
                except Unbound as exc:
                    bad.append(str(exc))
                    continue
                times += [c.t0_real, c.t1_real]
            if s in QUBES:
                try:
                    times += [t for c in transactions(s).values() for t in (c.t0_real, c.t1_real)]
                except Unbound as exc:
                    bad.append(str(exc))
            spans[s] = (min(times), max(times)) if times else (anchor.t0_real, anchor.t0_real)
            if boot_current(rec(s, "efibootmgr").out) is None:
                bad.append(f"{s}: efibootmgr printed no BootCurrent")
        pairs = [(a, b) for i, a in enumerate(STAGES) for b in STAGES[i + 1:]]
        bad += [f"{a} and {b} recorded one boot {boots[a]}" for a, b in pairs if boots[a] == boots[b]]
        bad += [f"{a}'s and {b}'s boots cannot be told apart by their clocks: offsets {offsets[a]} and {offsets[b]} ns, "
                f"{abs(offsets[a] - offsets[b]) / 1e9:.1f} s apart, not more than {2 * BOOT_SKEW_NS / 1e9:.0f} s"
                for a, b in pairs if abs(offsets[a] - offsets[b]) <= 2 * BOOT_SKEW_NS]
        bad += [f"{b}'s records are not all after {a}'s" for a, b in zip(STAGES, STAGES[1:]) if not spans[a][1] < spans[b][0]]
        return not bad, " -> ".join(STAGES) + ", four boots in this order, every record bound to its own" if not bad else "; ".join(bad)

    def boot_order() -> Outcome:
        """S01b R1: one BootOrder in all four stages' efibootmgr listings"""
        orders = {s: efi_listing(rec(s, "efibootmgr").out)[1] for s in STAGES}
        ok = all(orders.values()) and len({tuple(o) for o in orders.values()}) == 1
        return ok, "BootOrder " + ", ".join(f"{s} {','.join(o) or '(none)'}" for s, o in orders.items())

    def probe_xid(stage: str) -> int:
        c = rec(stage, "probe-window-xid", argv_for(stage, "probe-window-xid"))
        if not c.out.strip().isdigit() or int(c.out) < 1:
            raise Unbound(f"{stage}: xl domid {c.argv[2]} printed {c.out.strip()!r}, no running qube's XID")
        return int(c.out)

    def probe_lines(stage: str) -> list[dict]:
        """The probe's lines, from a session bound to its own record (S01b R6): every event inside the command's run, in
        order, and its out lines exactly the command's stdout"""
        c = rec(stage, "probe", argv_for(stage, "probe"))
        _, events = data.session(st(stage, "probe"))
        times = [e.ns for e in events]
        if not times or times != sorted(times) or not all(c.t0 <= t <= c.t1 for t in times):
            raise Unbound(f"{stage}/probe: its session's events are not inside its run {c.t0}..{c.t1}")
        if [e.text for e in events if e.stream == "out"] != c.out.splitlines():
            raise Unbound(f"{stage}/probe: its session's out lines are not the command's stdout")
        return probe(data, st(stage, "probe"))

    def stock_system() -> list[str]:
        """S01b R3: the stock boot runs the stock system the context names: its kernel release, which is the `kernel`
        package it names (installed), the loaded xen_privcmd's build ID (and its module file's), and the Xen version;
        and none of the candidate's kernel release, privcmd build ID or Xen build ID (the S01b review's F4)"""
        release, bad = rec("stock", "uname").out.strip(), []
        if release != wanted("stock_kernel_release", KERNEL_RELEASE):
            bad.append(f"stock runs kernel {release}, not expect.json's stock_kernel_release")
        nevra = wanted_nevra("stock_kernel_nevra", "kernel")
        kernels = [evra for evra, _ in rpm("stock", ("kernel",)).get("kernel", [])]
        if not any(nevra_matches("kernel", evra, nevra) for evra in kernels):
            bad.append(f"stock's kernel packages {kernels} hold no {nevra}")
        if nevra.split(":", 1)[1] != release:
            bad.append(f"stock_kernel_nevra {nevra} is not the running release {release}")
        loaded, on_disk = module_ids("stock", release)
        if not loaded == on_disk == wanted("stock_privcmd_build_id", BUILD_ID):
            bad.append(f"stock's xen_privcmd build IDs: loaded {loaded}, on disk {on_disk}, not stock_privcmd_build_id")
        info, want = xl_info("stock"), wanted("stock_xen_version", XEN_VERSION)
        version = f"{info.get('xen_major')}.{info.get('xen_minor')}{info.get('xen_extra', '')}"
        if not re.fullmatch(rf"{re.escape(want)}(?:[^0-9].*)?", version):
            bad.append(f"stock runs Xen {version}, not {want}")
        if release == wanted("kernel_release", KERNEL_RELEASE) or loaded == wanted("privcmd_build_id", BUILD_ID) \
                or info.get("build_id") == wanted("xen_build_id", BUILD_ID):
            bad.append(f"stock runs the candidate's kernel {release}, privcmd {loaded} or Xen build {info.get('build_id')}")
        return bad

    def opened(stage: str, want_ok: bool) -> Outcome:
        if stage == "stock":
            bad = stock_system()
            if bad:
                return False, "stock: not the stock system: " + "; ".join(bad)
        lines, xid = probe_lines(stage), probe_xid(stage)
        restrict, op = first(lines, _key="RESTRICT"), first(lines, _key="OPEN")
        if not restrict or restrict.get("result") != "ok" or not op:
            return False, f"{stage}: no restricted fd or no OPEN line"
        if restrict.get("dom") != xid or op.get("dom") != xid:
            return False, f"{stage}: RESTRICT named d{restrict.get('dom')} and OPEN d{op.get('dom')}, not the probe qube d{xid}"
        if want_ok:
            return op.get("result") == "ok", f"{stage}: OPEN result={op.get('result')} errno={op.get('errno')}"
        return (op.get("result") == "error" and op.get("errno") in ("ENOTTY", "EOPNOTSUPP"),
                f"{stage}: OPEN result={op.get('result')} errno={op.get('errno')}")

    def stage_window(stage: str) -> Outcome:
        """The probe qube the context names was started; the recorded XenStore listing covers its backends and, read
        with collect's parser, has a window exactly where the stage expects one; OPEN named the probe qube's XID and,
        where a window is expected, that window"""
        rec(stage, "probe-start", argv_for(stage, "probe-start"))
        xid = probe_xid(stage)
        listing = rec(stage, "probe-window-xenstore")
        if not any(re.fullmatch(rf"/local/domain/\d+/backend/[^/]+/{xid}/.+", path) for path in xenstore(listing.out)):
            return False, f"{stage}: the XenStore listing holds no backend of the probe qube d{xid}"
        found = xenstore_window(listing.out, xid)
        if (found is not None) != WINDOW_EXPECTED[stage]:
            return False, (f"{stage}: {'a' if found else 'no'} lending window of d{xid} in XenStore, expected "
                           f"{'one' if WINDOW_EXPECTED[stage] else 'none'}")
        op = first(probe_lines(stage), _key="OPEN") or {}
        named = (op.get("first_gfn"), op.get("nr"))
        if op.get("dom") != xid or WINDOW_EXPECTED[stage] and named != found:
            return False, (f"{stage}: OPEN named d{op.get('dom')} with {op.get('nr')} frames, not d{xid}"
                           + ("'s window" if WINDOW_EXPECTED[stage] else ""))
        return True, f"{stage}: d{xid} {'has a window' if found else 'has no window'}, as expected"

    def machine(stage: str) -> tuple[str, ...] | None:
        """The stage's DMI identity (sys_vendor, product_name); None unless the read printed both values"""
        lines = tuple(line.strip() for line in rec(stage, "dmi").out.splitlines())
        return lines if len(lines) == 2 and all(lines) else None

    def physical(stage: str) -> Outcome:
        release, dmi = rec(stage, "qubes-release").out, machine(stage)
        virt = [v for v in VIRTUAL_VENDORS if v in " ".join(dmi or ()).lower()]
        ok = re.search(rf"\b{re.escape(QUBES_RELEASE)}\b", release) is not None and dmi is not None and not virt
        return ok, f"{stage}: qubes-release {release.strip()!r}, DMI read {dmi is not None}, hypervisor vendors in DMI {virt}"

    def same_machine() -> Outcome:
        """The Debian recovery boot ran on the Qubes stages' machine: all four stages read one DMI identity"""
        ids = {s: machine(s) for s in STAGES}
        ok = None not in ids.values() and len(set(ids.values())) == 1
        return ok, ("one DMI identity in all four stages" if ok else
                    f"DMI unread in {[s for s in STAGES if ids[s] is None]}, other than stock's in "
                    f"{[s for s in STAGES if ids[s] != ids['stock']]}")

    def boot_entry_restored() -> Outcome:
        """The BootNext round trip came back through the candidate's own EFI boot entry"""
        back, before = (boot_current(rec(s, "efibootmgr").out) for s in ("return", "candidate"))
        return back is not None and back == before, f"BootCurrent on return {back}, on candidate {before}"

    def xen_candidate(stage: str) -> Outcome:
        info = xl_info(stage)
        evras = [evra for evra, _ in rpm(stage, ("xen-hypervisor",)).get("xen-hypervisor", [])]
        build_id, nevra = wanted("xen_build_id", BUILD_ID), wanted_nevra("xen_hypervisor_nevra", "xen-hypervisor")
        ok = (info.get("xen_major"), info.get("xen_minor")) == ("4", "19") and info.get("xen_extra", "").startswith(".6") \
            and info.get("build_id") == build_id and any(nevra_matches("xen-hypervisor", e, nevra) for e in evras)
        return ok, f"{stage}: xen {info.get('xen_major')}.{info.get('xen_minor')}{info.get('xen_extra')} build_id {info.get('build_id')} rpm {evras}"

    def kernel_candidate(stage: str) -> Outcome:
        release = rec(stage, "uname").out.strip()
        want, nevra = wanted("kernel_release", KERNEL_RELEASE), wanted_nevra("kernel_latest_nevra", "kernel-latest")
        evras = [evra for evra, _ in rpm(stage, ("kernel-latest",)).get("kernel-latest", [])]
        initrd = f"lib/modules/{release}/" in rec(stage, "lsinitrd", argv_for(stage, "lsinitrd")).out
        ok = release == want and any(nevra_matches("kernel-latest", e, nevra) for e in evras) \
            and nevra.split(":", 1)[1] == release and initrd
        return ok, f"{stage}: uname {release}, kernel-latest {evras}, initramfs lists the release: {initrd}"

    def privcmd(stage: str) -> Outcome:
        """The loaded xen_privcmd's build ID (its /sys/module note) is the one expected, and so is that of the module
        file modinfo names for the running kernel"""
        release, want = rec(stage, "uname").out.strip(), wanted("privcmd_build_id", BUILD_ID)
        loaded, on_disk = module_ids(stage, release)
        return loaded == on_disk == want, f"{stage}: loaded {loaded}, on disk {on_disk}, expected {want}"

    def signed() -> Outcome:
        """Every package S01 names and every one expect.json adds has an instance that a dnf transaction installed
        between the stock and candidate stages' boot-id records, each such instance signed with the expected key, read
        from its RSAHEADER; and the expected xen-hypervisor and kernel-latest are among them (S01b R4: rpm lists every
        installed instance; S01c: dom0's rpmcanon drops SIGPGP, and the install takes several transactions). The
        candidate and the return stage, each from its own records (R6-A3)"""
        packages = expect["packages"]
        if not isinstance(packages, list) or not all(isinstance(p, str) and p for p in packages):
            raise Unparseable(f"expect.json packages {packages!r} is not a list of package names")
        dropped = [p for p in REQUIRED_PACKAGES if p not in packages]
        key = wanted("signing_key_id", KEY_ID)
        names = list(dict.fromkeys([*REQUIRED_PACKAGES, *packages]))
        bad = []
        for stage in QUBES:   # R6-A3: the return stage's records too
            rpm(stage, names)
            table = rpm_table(rec(stage, "rpm-rsaheader", argv_for(stage, "rpm-rsaheader")).out)
            installed = installed_between(stage)
            for p in names:
                ours = [(evra, k) for evra, k in table.get(p, []) if f"{p}-{evra}" in installed]
                bad += [f"{stage}: {p}: no instance installed by a transaction between the stock and candidate boots"
                        ] if not ours else []
                bad += [f"{stage}: {p}-{evra} signed with {k or 'no key'}" for evra, k in ours if k != key]
            for p, nevra_key in (("xen-hypervisor", "xen_hypervisor_nevra"), ("kernel-latest", "kernel_latest_nevra")):
                want = wanted_nevra(nevra_key, p)
                if not any(nevra_matches(p, evra, want) and f"{p}-{evra}" in installed for evra, _ in table.get(p, [])):
                    bad.append(f"{stage}: {want} is not an instance a transaction between the stock and candidate boots "
                               "installed")
        if dropped:
            return False, f"expect.json packages drops {dropped}, which S01 names"
        return not bad, f"unsigned, missing or not installed then: {bad}" if bad else "all packages signed and installed"

    def recovery() -> Outcome:
        """Debian 13 without Xen, booted by the network entry first in the BootOrder with no BootNext (on this host every
        boot starts with PXE, and the provider's loader starts Debian; S01b R1, R2), not through the candidate's entry"""
        rel = os_release(rec("recovery", "os-release").out)
        hv = dict(line.split(" ", 1) for line in rec("recovery", "hypervisor").out.splitlines() if " " in line)
        text = rec("recovery", "efibootmgr").out
        current, (nxt, order, entries) = boot_current(text), efi_listing(text)
        candidate = boot_current(rec("candidate", "efibootmgr").out)
        bad = []
        if rel.get("ID") != "debian" or rel.get("VERSION_ID") != "13":
            bad.append(f"ID={rel.get('ID')} VERSION_ID={rel.get('VERSION_ID')}")
        if hv.get("hypervisor") in (None, "xen") or hv.get("proc-xen") != "absent":
            bad.append(f"Xen is there: hypervisor {hv.get('hypervisor')}, /proc/xen {hv.get('proc-xen')}")
        if nxt is not None:
            bad.append(f"BootNext {nxt} is set")
        if not order or current != order[0]:
            bad.append(f"BootCurrent {current} is not first in BootOrder {order}")
        if not network_entry(entries.get(current or "", "")):
            bad.append(f"BootCurrent {current} is no network entry: {entries.get(current or '', '(no such entry)')[:80]}")
        if current is None or candidate is None or current == candidate:
            bad.append(f"BootCurrent {current} vs candidate {candidate}")
        return not bad, "; ".join(bad) or f"Debian 13 without Xen, booted by network entry {current}, first in BootOrder"

    def recovery_disks() -> Outcome:
        """S01b R2: Debian's / and /boot/efi are md arrays; the target, the one disk that holds expect.json's three
        distinct partition UUIDs, has all three, and nothing on it (the disk, any partition, any device below them) is
        an md member or array: no md array of Debian's, / and /boot/efi included, has a member there. S01c: Debian
        does not use a device-mapper device there, which its initramfs may have activated: each has open count 0, is
        not mounted and is not swap; the report names them. R6-A2: nor the disk or any partition, judged from findmnt
        (a source's [subvolume] suffix dropped) and /proc/swaps"""
        want = {k: wanted(k, PARTUUID) for k in TARGET_PARTS}
        devices = block_devices(rec("recovery", "lsblk").out)
        mounts = mount_sources(rec("recovery", "findmnt").out)
        counts, areas = open_counts(rec("recovery", "dmsetup").out), swap_areas(rec("recovery", "swaps").out)
        sources, unused = {source.split("[", 1)[0] for source in mounts.values()}, []
        disks = [d for d in devices if d.get("type") == "disk"]
        parts = {d["name"]: {(p.get("partuuid") or "").lower(): p for p in d.get("children") or [] if p.get("type") == "part"}
                 for d in disks}
        holders = [name for name, own in parts.items() if set(want.values()) & set(own)]
        bad = []
        if len(set(want.values())) != len(want):
            bad.append(f"expect.json names one partition UUID for several target partitions: {want}")
        if len(holders) != 1:
            bad.append(f"the target's partitions {sorted(want)} are on {len(holders)} disks: {holders}")
            on_target = []
        else:
            target_disk = next(d for d in disks if d["name"] == holders[0])
            missing = [k for k, v in want.items() if v not in parts[holders[0]]]
            if missing:
                bad.append(f"the target disk {holders[0]} has no {missing}")
            on_target = [target_disk, *descendants(target_disk)]
        for dev in on_target:
            if dev.get("fstype") == "linux_raid_member" or (dev.get("type") or "").startswith("raid"):
                bad.append(f"{dev.get('name')} on the target disk is an md member or array")
        for dev in on_target:   # R6-A2: the disk, each partition and each device-mapper device below them
            name, mapper, use = dev.get("name"), dev.get("type") in DEVICE_MAPPER, []
            paths = {dev.get("path"), *([f"/dev/mapper/{name}"] if mapper else [])}
            if mapper and counts.get(name) != "0":
                use.append(f"open count {counts.get(name, '(not listed by dmsetup)')}")
            if paths & sources:
                use.append("mounted")
            if any(area in paths or mapper and DM_KERNEL_NAME.fullmatch(area) for area in areas):
                use.append(f"{'maybe ' if mapper else ''}swap: /proc/swaps lists {areas}")
            if use:
                bad.append(f"Debian uses {name} on the target disk: {', '.join(use)}")
            elif mapper:
                unused.append(name)
        for point in ("/", "/boot/efi"):
            source = mounts.get(point)
            if not any(d.get("path") == source and (d.get("type") or "").startswith("raid")
                       for disk in disks for d in descendants(disk)):
                bad.append(f"{point} is mounted from {source}, no md array")
        named = f"; device-mapper devices on the target, unused: {unused}" if unused else ""
        return not bad, ("; ".join(bad) or f"target {holders[0]} intact and unused; / and /boot/efi on md arrays of other "
                         "disks") + named

    def intel_gpu() -> Outcome:
        """allgpu: intel-gpu-i915, an Intel run's amd-gpu-amdgpu: expect.json's gpu_pci_id is an Intel device, and lspci
        shows it bound to i915 in the candidate and return stages"""
        pci_id = expect["gpu_pci_id"]
        if not isinstance(pci_id, str) or not INTEL_GPU.fullmatch(pci_id):
            return False, f"expect.json gpu_pci_id {pci_id!r} is no Intel device (8086:<device>)"
        return all_ok([(driver_bound(rec(s, "lspci").out, pci_id, "i915"), f"{s}: {pci_id} bound to i915") for s in QUBES])

    def nvidia_gpu() -> Outcome:
        """allgpu: nvidia-gpu-nouveau, an NVIDIA run's amd-gpu-amdgpu: expect.json's gpu_pci_id is an NVIDIA device,
        and lspci shows it bound to nouveau in the candidate and return stages"""
        pci_id = expect["gpu_pci_id"]
        if not isinstance(pci_id, str) or not NVIDIA_GPU.fullmatch(pci_id):
            return False, f"expect.json gpu_pci_id {pci_id!r} is no NVIDIA device (10de:<device>)"
        return all_ok([(driver_bound(rec(s, "lspci").out, pci_id, "nouveau"), f"{s}: {pci_id} bound to nouveau") for s in QUBES])

    rep.check("stage-chain", chain)
    rep.check("boot-order-same", boot_order)
    rep.check("stock-open-unavailable", lambda: opened("stock", False))
    rep.check("candidate-open-ok", lambda: opened("candidate", True))
    rep.check("return-open-ok", lambda: opened("return", True))
    rep.check("stage-probe-only", lambda: all_ok([stage_probe_only(s) for s in QUBES]))
    probe_only_check(rep, data, [st(s, "probe") for s in QUBES])
    rep.check("stage-window", lambda: all_ok([stage_window(s) for s in QUBES_STAGES]))
    rep.check("physical-qubes", lambda: all_ok([physical(s) for s in QUBES_STAGES]))
    rep.check("same-machine", same_machine)
    rep.check("xen-candidate", lambda: all_ok([xen_candidate(s) for s in QUBES]))
    rep.check("kernel-candidate", lambda: all_ok([kernel_candidate(s) for s in QUBES]))
    rep.check("privcmd-build-id", lambda: all_ok([privcmd(s) for s in QUBES]))
    rep.check("packages-signed", signed)
    if rep.vendor == "intel":
        rep.check("intel-gpu-i915", intel_gpu)
    elif rep.vendor == "nvidia":
        rep.check("nvidia-gpu-nouveau", nvidia_gpu)
    else:
        rep.check("amd-gpu-amdgpu", lambda: all_ok([(amdgpu_bound(rec(s, "lspci").out, GPU_PCI_ID),
                                                      f"{s}: {GPU_PCI_ID} bound to amdgpu") for s in QUBES]))
    rep.check("debian-recovery", recovery)
    rep.check("recovery-disks", recovery_disks)
    rep.check("return-boot-current", boot_entry_restored)
    with data.unjudged("versions.txt lists what each stage ran; no verdict reads it"):
        versions = [f"{s}: {data.cmd(st(s, 'uname')).out.strip()}" for s in STAGES if data.exists(st(s, "uname.cmd.json"))]
    rep.publish("versions.txt", "\n".join(versions) + "\n")
    rep.publish("boot.json", json.dumps({c["id"]: c["ok"] for c in rep.checks}, indent=1) + "\n")
