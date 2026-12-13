"""S01 positive sets and negatives: the stock, candidate, Debian recovery and candidate-again boots of the AMD host.

Positive sets: basic, the flow as collect records it; intermediate-boot, with a Debian boot that rehearses the
candidate under QEMU between stock and candidate (no stage records it, S01b R1); kernel-latest-twice and
kernel-latest-twice-older-first, which keep the R4.3.2 ISO's kernel-latest 7.2.6 installed beside the candidate's,
in both of rpm's orders (S01b R4). S01c's: rpmcanon-signatures, the lab's packages with no SIGPGP but an RSAHEADER, as
dom0's rpmcanon leaves them; two-transactions, the install split as HOWTO-INSTALL does it (step 6.3 upgrades, step 6.4
installs); target-lv-unused, the target's swap volume activated by Debian's initramfs but unused; howto-install, all
three, the live run's shape. Every stock stage holds what lending-r5-s01b's collector writes, which S01c's keeps for
that stage. negatives(): round 4's, round 5's, the S01 revision's (S01b) and S01c's, each a copy of basic (S01c's R2
ones of target-lv-unused) with one defect that the round before accepts.

The stock values are the R4.3.2 ISO's packages, as the orchestrator gave them: kernel 1000:6.18.51-1.qubes.fc41 (its
xen_privcmd, in kernel-modules, has build ID 33bbefe0...), Xen 4.19.5 (xen-hypervisor 2001:4.19.5-2.fc41).
Hand-chosen: boot IDs and boot times, the candidate's kernel and Xen releases and build IDs, the probe qube (XID 7;
window 0x140000000 +1 GiB on the candidate packages, none on stock, where OPEN names 256 frames), package versions,
the lab signing key ID, the EFI entries (placeholder MAC 02:00:00:00:00:01), the two disks' partition UUIDs, times.
Second implementations: the privcmd module ELF files and their .note.gnu.build-id bytes (gcc, ld --build-id,
objcopy; d_data); the stock module's build ID is set to the ISO's here, at generation time.
"""
import hashlib
import json
import struct
from datetime import datetime, timezone
from pathlib import Path

from casedir import CaseDir, make_negative
from d_common import MS, S, data, edit_json, fresh
import d_formats as fmt
from d_negatives import replace_once
from m_sim import HOLDERS

FLAGS = {"stock_then_candidate": True, "bootnext_roundtrip": True}
ARGV = ["lend-qa", "S01", "collect", "--stock-then-candidate", "--bootnext-roundtrip"]
STAGES = ("stock", "candidate", "recovery", "return")
BOOT_ID = {"stock": "0b8f5d3a-7c21-4e96-9a4f-1d2e3c4b5a60", "candidate": "5e2c9a71-3b4d-4f80-8c16-a9d7e0f2b3c4",
           "recovery": "a1d4e7f0-2b5c-4893-b6e9-0c3f6a9d2e5b", "return": "f3b6c9e2-5d8a-4b17-a0e3-6f9c2d5b8e14"}


def at(minute: int) -> int:
    return int(datetime(2026, 12, 9, 5 + minute // 60, minute % 60, tzinfo=timezone.utc).timestamp()) * S


#: CLOCK_REALTIME at each stage's boot (its CLOCK_MONOTONIC zero): stock collects before the 05:41 dnf transaction,
#: then each reboot comes later. intermediate-boot has a Debian boot from 05:44 to 05:58 that no stage records.
BOOT_REAL = {name: at(minute) for name, minute in zip(STAGES, (38, 45, 51, 56))}
BOOT_REAL_INTERMEDIATE = {name: at(minute) for name, minute in zip(STAGES, (38, 63, 69, 74))}
RELEASE = {"stock": "6.18.51-1.qubes.fc41.x86_64", "candidate": "7.3.7-1.lend1.qubes.fc41.x86_64",
           "recovery": "6.12.57+deb13-amd64", "return": "7.3.7-1.lend1.qubes.fc41.x86_64"}
KVERSION = {"stock": "#1 SMP PREEMPT_DYNAMIC Wed Nov 19 16:40:02 GMT 2026",
            "candidate": "#1 SMP PREEMPT_DYNAMIC Mon Dec  8 21:02:17 GMT 2026"}
XEN_BUILD_ID = {"stock": "5d1e0b7a9c3f42e8b6a1d0c9e8f7a6b5c4d3e2f1",
                "candidate": "a7c4e1f0b2d3958677a8b9c0d1e2f3a4b5c6d7e8"}
XEN_EXTRA = {"stock": ".5", "candidate": ".6"}
XEN_COMPILE_DATE = {"stock": "Thu Nov 20 09:41:07 UTC 2026", "candidate": "Mon Dec  8 20:47:55 UTC 2026"}
MODULE = {"stock": "stock", "candidate": "candidate", "return": "candidate"}
PRIVCMD_BUILD_ID = "9b8a7c6d5e4f30211203f4e5d6c7b8a9f0e1d2c3"
#: the ISO's stock xen_privcmd, and the build ID d_data's stock module was built with, replaced by it here
STOCK_PRIVCMD_BUILD_ID = "33bbefe00e2c0a85b02c42e69e06da5f1993c699"
D_DATA_STOCK_BUILD_ID = "0e3b5a7c9d1f2468ace013579bdf02468ace1357"
LAB_KEY_ID = "4f8a2c6e1b3d5a79"
QUBES_KEY_ID = "1c3d9b627f3fada4"
PROBE_XID, FIRST_GFN, PAGES = 7, "0x140000", 262144
PROBE_QUBE, NOMINAL_PAGES = "lend-probe-a", 256   # lab.NOMINAL_RANGE: the stock stage's OPEN, without a window
#: R6-A1: the candidate and return probe steps run under probe_only, whose drop-in makes every instance of the
#: context's window_lender_unit a no-op (lendqa/common.py probe_only_path)
WINDOW_LENDER_UNIT = "xen-vhost-frontend@{xid}.service"
PROBE_ONLY_FOLDER = "/run/systemd/system/xen-vhost-frontend@.service.d"
PROBE_ONLY_PATH = f"{PROBE_ONLY_FOLDER}/lend-qa-probe-only.conf"
PACKAGES = ["xen", "xen-hypervisor", "xen-libs", "xen-runtime", "kernel-latest", "kernel-latest-modules",
            "qubes-core-dom0", "libvirt-daemon-driver-libxl", "qubes-virtgpu-host", "xen-vhost-frontend"]
#: collect's queries (lendqa/cases/s01.py STOCK_PACKAGES, CANDIDATE_PACKAGES; this generator does not import lend-qa)
STOCK_QUERY = ["kernel", "kernel-modules", "xen-hypervisor"]
CANDIDATE_QUERY = list(dict.fromkeys(["xen-hypervisor", "kernel-latest", "kernel", *PACKAGES]))
RPM_QF = r"%{NAME} %{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH} %{SIGPGP:pgpsig}\n"
STOCK_EVRA = {"xen": "2001:4.19.5-2.fc41.x86_64", "xen-hypervisor": "2001:4.19.5-2.fc41.x86_64",
              "xen-libs": "2001:4.19.5-2.fc41.x86_64", "xen-runtime": "2001:4.19.5-2.fc41.x86_64",
              "kernel": "1000:6.18.51-1.qubes.fc41.x86_64", "kernel-modules": "1000:6.18.51-1.qubes.fc41.x86_64",
              "kernel-latest": None, "kernel-latest-modules": None,
              "qubes-core-dom0": "0:4.3.53-1.fc41.noarch", "libvirt-daemon-driver-libxl": "0:10.5.0-3.fc41.x86_64",
              "qubes-virtgpu-host": None, "xen-vhost-frontend": None}
CANDIDATE_EVRA = {"xen": "2001:4.19.6-6.lend1.fc41.x86_64", "xen-hypervisor": "2001:4.19.6-6.lend1.fc41.x86_64",
                  "xen-libs": "2001:4.19.6-6.lend1.fc41.x86_64", "xen-runtime": "2001:4.19.6-6.lend1.fc41.x86_64",
                  "kernel-latest": "1000:7.3.7-1.lend1.qubes.fc41.x86_64",
                  "kernel-latest-modules": "1000:7.3.7-1.lend1.qubes.fc41.x86_64",
                  "qubes-core-dom0": "0:4.3.53-1.lend1.fc41.noarch",
                  "libvirt-daemon-driver-libxl": "0:10.5.0-3.lend1.fc41.x86_64",
                  "qubes-virtgpu-host": "0:0.1.0-1.lend1.fc41.x86_64", "xen-vhost-frontend": "0:0.4.0-1.lend1.fc41.x86_64"}
#: the R4.3.2 ISO's kernel-latest, kept installed beside the candidate's in the kernel-latest-twice sets
ISO_KERNEL_LATEST = "1000:7.2.6-1.qubes.fc41.x86_64"
QUBES_SIGNED, LAB_SIGNED = "Fri Nov 28 14:05:51 2026", "Mon Dec  8 21:30:04 2026"
#: the target disk's partitions (S01b R2): the Qubes install's ESP, XBOOTLDR and LVM (LUKS) partitions
TARGET = {"esp": "4b2e8d1a-6c3f-4e57-9a1b-2d7c5e8f0a31", "xbootldr": "8f1d3c5a-2b7e-4a69-b0c4-6e2d9f1a3b57",
          "lvm": "c6a9e2f4-1d8b-4c37-8e5a-0b3f7d2c9e64"}
DEBIAN_PARTS = {"esp": "1e7c4a2d-9b3f-4d58-a6e1-5c0b8d2f7a43", "root": "2f8d5b3e-0c4a-4e69-b7f2-6d1c9e3a8b54",
                "swap": "3a9e6c4f-1d5b-4f7a-8c03-7e2d0f4b9c65"}
EXPECT = {
    "packages": PACKAGES, "xen_hypervisor_nevra": "xen-hypervisor-2001:4.19.6-6.lend1.fc41.x86_64",
    "xen_build_id": XEN_BUILD_ID["candidate"], "kernel_release": RELEASE["candidate"],
    "kernel_latest_nevra": "kernel-latest-1000:7.3.7-1.lend1.qubes.fc41.x86_64",
    "privcmd_build_id": PRIVCMD_BUILD_ID, "signing_key_id": LAB_KEY_ID,
    "stock_kernel_release": RELEASE["stock"], "stock_kernel_nevra": "kernel-1000:6.18.51-1.qubes.fc41.x86_64",
    "stock_privcmd_build_id": STOCK_PRIVCMD_BUILD_ID, "stock_xen_version": "4.19.5",
    "target_esp_partuuid": TARGET["esp"], "target_xbootldr_partuuid": TARGET["xbootldr"],
    "target_lvm_partuuid": TARGET["lvm"],
    # read by rounds 4 and 3b only (round 5 fixes R4.3.2 and 1002:13c0 in code): kept for ./check rounds
    "gpu_pci_id": "1002:13c0", "qubes_release": "4.3.2",
}
DMI = "To Be Filled By O.E.M.\nTo Be Filled By O.E.M.\n"
PRIVCMD_NOTE = "/sys/module/xen_privcmd/notes/.note.gnu.build-id"
HYPERVISOR_ARGV = ["sh", "-c", 'if [ -e /sys/hypervisor/type ]; then echo "hypervisor $(cat /sys/hypervisor/type)"; '
                   'else echo "hypervisor none"; fi; if [ -e /proc/xen ]; then echo "proc-xen present"; '
                   'else echo "proc-xen absent"; fi']
FINDMNT_ARGV = ["findmnt", "--json", "--list", "--output", "TARGET,SOURCE,FSTYPE"]
LSBLK_ARGV = ["lsblk", "--json", "--output", "NAME,PATH,TYPE,PARTUUID,FSTYPE,MOUNTPOINTS"]
#: S01c: the candidate's and return's RSAHEADER query and dnf history, and recovery's device-mapper and swap records
RPM_RSA_QF = r"%{NAME} %{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH} %{RSAHEADER:pgpsig}\n"
DNF_LIST_ARGV = ["env", "TZ=UTC", "dnf", "history", "list"]
DNF_INFO_ARGV = ["env", "TZ=UTC", "dnf", "history", "info"]
DMSETUP_ARGV = ["dmsetup", "info", "-c", "--noheadings", "-o", "name,open,uuid"]
SWAPS_ARGV = ["cat", "/proc/swaps"]
DEBIAN_SWAP = ("/dev/nvme1n1p3", "partition", 8388604, 0, -2)
#: the Qubes install's swap volume on the target, which Debian's initramfs activates (S01c R2), and its dm UUID
TARGET_LV = "qubes_dom0-swap"
TARGET_LV_UUID = "LVM-q7Rb2XkL9mWc4TfN8hJd1VsY6pGz3AeQUx5Ko0Ci7Bn2Mr9Dw4Ht8Ej1Fs6Gl3Pa"
#: rpmdb checksums before and after the transactions (each transaction begins where the one before ended)
RPMDB = ("0f6d2b9e4a1c7e3f5b8d0a2c4e6f8b1d3a5c7e9f0b2d4f6a8c1e3b5d7f9a2c4e",
         "8c41f0e2b7d95a3c16e4f8b2a0d7c3e591b6f4a8d2c7e0b3f5a9d1c4e7b2f0a6",
         "e1b7c4a90f3d6e2b8a5c1f7d4e0b9a3c6f2d8e5b1a7c4f0d3e9b6a2c5f8d1e47")


def module_path(release: str) -> str:
    return f"/lib/modules/{release}/kernel/drivers/xen/xen-privcmd.ko.xz"


def privcmd_data(stage: str, kind: str) -> bytes:
    """d_data's module or note bytes; the stock ones carry the ISO's build ID"""
    blob = data(f"xen-privcmd-{MODULE[stage]}.{kind}")
    if stage != "stock":
        return blob
    old = bytes.fromhex(D_DATA_STOCK_BUILD_ID)
    if blob.count(old) != 1:
        raise SystemExit(f"xen-privcmd-stock.{kind}: build ID found {blob.count(old)} times")
    return blob.replace(old, bytes.fromhex(STOCK_PRIVCMD_BUILD_ID))


def nevra(name: str, evra: str) -> str:
    return f"{name}-{evra}"


def altered(names, repository: str) -> list[tuple[str, str, str, str]]:
    """dnf's rows for the candidate's packages among names: those the target lacks (kernel-latest) are new, the rest
    upgrade stock"""
    rows = []
    for name in names:
        new, old = CANDIDATE_EVRA[name], STOCK_EVRA[name]
        role = "Dependency" if name in ("xen-libs", "xen-runtime") else "User"
        if old is None:
            rows.append(("Install", nevra(name, new), "User", repository))
        else:
            rows += [("Upgrade", nevra(name, new), role, repository), ("Replaced", nevra(name, old), role, "@System")]
    return rows


def history(howto: bool) -> list[tuple[int, str, str, int, str]]:
    """dom0's dnf transactions, oldest first, as (ID, begin time, command line, rows altered, dnf history info): a
    routine update before the stock boot, then the candidate's packages in one transaction or, as HOWTO-INSTALL does it
    (S01c), in two: step 6.3 upgrades what the target has, step 6.4 installs what it lacks"""
    earlier = [("Upgrade", "qubes-core-dom0-linux-0:4.3.31-1.fc41.x86_64", "User", "qubes-dom0-cached"),
               ("Replaced", "qubes-core-dom0-linux-0:4.3.30-1.fc41.x86_64", "User", "@System")]
    txs = [(56, "2026-12-09 05:20:07", "2026-12-09 05:20:31", RPMDB[:2], "dnf -y upgrade qubes-core-dom0-linux", earlier)]
    if howto:
        middle = hashlib.sha256(b"rpmdb after HOWTO step 6.3").hexdigest()
        new = [n for n in PACKAGES if STOCK_EVRA[n] is None]
        txs += [(57, "2026-12-09 05:41:12", "2026-12-09 05:41:50", (RPMDB[1], middle),
                 "dnf upgrade --exclude=qubes-template-* -y", altered([n for n in PACKAGES if n not in new], "qubes-dom0-cached")),
                (58, "2026-12-09 05:42:05", "2026-12-09 05:43:58", (middle, RPMDB[2]),
                 "dnf install --exclude=qubes-template-* -y " + " ".join(new), altered(new, "qubes-dom0-cached"))]
    else:
        files = " ".join(f"/home/user/lend-candidate/{n}-{CANDIDATE_EVRA[n].split(':', 1)[1]}.rpm" for n in PACKAGES)
        txs.append((57, "2026-12-09 05:41:12", "2026-12-09 05:43:58", RPMDB[1:], "dnf -y install " + files,
                    altered(PACKAGES, "@commandline")))
    return [(tid, begin, command, len(rows), fmt.dnf_history_info(tid, begin, end, rpmdb, command, rows))
            for tid, begin, end, rpmdb, command, rows in txs]


def dmsetup(rows: list[tuple[str, int, str]]) -> str:
    """dmsetup info -c --noheadings -o name,open,uuid; rows are (name, open count, UUID)"""
    return "".join(f"{name}:{count}:{uuid}\n" for name, count, uuid in rows) or "No devices found\n"


def rpm_rows(stage: str, kernel_latest: str) -> list[tuple[str, str | None, str | None]]:
    """rpm -q rows of a Qubes stage's query. kernel_latest: "one", or "twice"/"twice-older-first" for the candidate's
    kernel-latest beside the ISO's 7.2.6, the candidate's line first or last"""
    signed = lambda key, when: fmt.rpm_sig(key, when)
    if stage == "stock":
        return [(n, STOCK_EVRA[n], signed(QUBES_KEY_ID, QUBES_SIGNED)) for n in STOCK_QUERY]
    rows = []
    for n in CANDIDATE_QUERY:
        if n == "kernel":
            rows.append((n, STOCK_EVRA[n], signed(QUBES_KEY_ID, QUBES_SIGNED)))
        elif n == "kernel-latest" and kernel_latest != "one":
            ours, iso = (n, CANDIDATE_EVRA[n], signed(LAB_KEY_ID, LAB_SIGNED)), (n, ISO_KERNEL_LATEST, signed(QUBES_KEY_ID, QUBES_SIGNED))
            rows += [ours, iso] if kernel_latest == "twice" else [iso, ours]
        else:
            rows.append((n, CANDIDATE_EVRA[n], signed(LAB_KEY_ID, LAB_SIGNED)))
    return rows


def blockdevice(name: str, kind: str, partuuid: str | None, fstype: str | None, mounts=(None,), children=()) -> dict:
    """One lsblk --json device, its columns in LSBLK_ARGV's order"""
    path = f"/dev/mapper/{name}" if kind in ("crypt", "lvm", "dm") else f"/dev/{name}"
    out = {"name": name, "path": path, "type": kind, "partuuid": partuuid, "fstype": fstype, "mountpoints": list(mounts)}
    if children:
        out["children"] = list(children)
    return out


def lsblk(target_parts=None, debian=None) -> str:
    """util-linux 2.41's lsblk --json: nvme0n1, the Qubes target (idle), and nvme1n1, from which Debian runs degraded
    (each md array of one member)"""
    target_parts = target_parts if target_parts is not None else [
        blockdevice("nvme0n1p1", "part", TARGET["esp"], "vfat"),
        blockdevice("nvme0n1p2", "part", TARGET["xbootldr"], "ext4"),
        blockdevice("nvme0n1p3", "part", TARGET["lvm"], "crypto_LUKS")]
    debian = debian if debian is not None else [
        blockdevice("nvme1n1p1", "part", DEBIAN_PARTS["esp"], "linux_raid_member",
                    children=[blockdevice("md126", "raid1", None, "vfat", ["/boot/efi"])]),
        blockdevice("nvme1n1p2", "part", DEBIAN_PARTS["root"], "linux_raid_member",
                    children=[blockdevice("md127", "raid1", None, "ext4", ["/"])]),
        blockdevice("nvme1n1p3", "part", DEBIAN_PARTS["swap"], "swap", ["[SWAP]"])]
    return json.dumps({"blockdevices": [blockdevice("nvme0n1", "disk", None, None, children=target_parts),
                                        blockdevice("nvme1n1", "disk", None, None, children=debian)]}, indent=3) + "\n"


def target_with_lv() -> list[dict]:
    """The target's partitions as the live recovery boot showed them (S01c R2): an unencrypted LVM partition whose swap
    volume Debian's initramfs activated, not mounted and not swap"""
    return [blockdevice("nvme0n1p1", "part", TARGET["esp"], "vfat"),
            blockdevice("nvme0n1p2", "part", TARGET["xbootldr"], "ext4"),
            blockdevice("nvme0n1p3", "part", TARGET["lvm"], "LVM2_member",
                        children=[blockdevice(TARGET_LV, "lvm", None, "swap")])]


def findmnt(root: str = "/dev/md127", esp: str = "/dev/md126", extra=()) -> str:
    rows = [("/", root, "ext4"), ("/sys", "sysfs", "sysfs"), ("/proc", "proc", "proc"), ("/dev", "udev", "devtmpfs"),
            ("/run", "tmpfs", "tmpfs"), ("/boot/efi", esp, "vfat"), *extra]
    return json.dumps({"filesystems": [{"target": t, "source": s, "fstype": f} for t, s, f in rows]}, indent=3) + "\n"


def stage(cd: CaseDir, name: str, t: int, boot_real: dict, kernel_latest: str = "one", rpmcanon: bool = False,
          howto: bool = False, target_lv: bool = False) -> None:
    """One stage's records in collect's order (lendqa/collectors/host.py s01). The stock stage's are those that
    lending-r5-s01b's collector writes, which S01c's keeps. rpmcanon: the lab's packages show no SIGPGP, as after dom0's
    rpmcanon; howto: the install took HOWTO-INSTALL's two transactions; target_lv: Debian's initramfs activated the
    target's swap volume"""
    previous = None if name == "stock" else STAGES[STAGES.index(name) - 1]
    qubes = name != "recovery"
    where = "dom0" if qubes else "debian"
    candidate = name in ("candidate", "return")
    release = RELEASE[name]
    p = f"{name}/"
    cd.file(p + "stage.json", json.dumps({
        "stage": name, "boot_id": BOOT_ID[name],
        "previous": None if previous is None else {"stage": previous, "boot_id": BOOT_ID[previous]}}) + "\n")

    def run(obs, argv, stdout="", rc=0, stderr="", dt=40 * MS):
        nonlocal t
        cd.cmd(p + obs, argv, where, rc, stdout, stderr, t, t + dt, real_base=boot_real[name])
        t += dt + 15 * MS
    run("boot-id", ["cat", "/proc/sys/kernel/random/boot_id"], BOOT_ID[name] + "\n", dt=1 * MS)
    run("os-release", ["cat", "/etc/os-release"],
        fmt.os_release_qubes("4.3.2") if qubes else fmt.OS_RELEASE_DEBIAN_13)
    run("uname", ["uname", "-r"], release + "\n", dt=3 * MS)
    run("dmi", ["cat", "/sys/class/dmi/id/sys_vendor", "/sys/class/dmi/id/product_name"], DMI, dt=2 * MS)
    run("efibootmgr", ["efibootmgr"], fmt.efibootmgr("0003" if name == "recovery" else "0001"), dt=30 * MS)
    if not qubes:
        run("hypervisor", HYPERVISOR_ARGV, "hypervisor none\nproc-xen absent\n", dt=3 * MS)
        run("findmnt", FINDMNT_ARGV, findmnt(), dt=6 * MS)
        run("lsblk", LSBLK_ARGV, lsblk(target_parts=target_with_lv() if target_lv else None), dt=12 * MS)
        run("dmsetup", DMSETUP_ARGV, dmsetup([(TARGET_LV, 0, TARGET_LV_UUID)] if target_lv else []), dt=8 * MS)
        run("swaps", SWAPS_ARGV, fmt.proc_swaps([DEBIAN_SWAP]), dt=2 * MS)
        return
    run("qubes-release", ["cat", "/etc/qubes-release"], fmt.qubes_release("4.3.2"))
    xen = "candidate" if candidate else "stock"
    run("xl-info", ["xl", "info"], fmt.xl_info(release, KVERSION[xen], XEN_BUILD_ID[xen], XEN_COMPILE_DATE[xen],
                                               extra=XEN_EXTRA[xen]))
    rows = rpm_rows(name, kernel_latest)
    out, rc = fmt.rpm_q([(n, evra, None if rpmcanon and LAB_KEY_ID in (sig or "") else sig) for n, evra, sig in rows])
    run("rpm", ["rpm", "-q", "--qf", RPM_QF, *(CANDIDATE_QUERY if candidate else STOCK_QUERY)], out, rc=rc, dt=180 * MS)
    run("lspci", ["lspci", "-nnk"], fmt.lspci_nnk(), dt=60 * MS)
    run("lsinitrd", ["lsinitrd", f"/boot/initramfs-{release}.img"],
        fmt.lsinitrd(release, "Dec  8 21:31" if candidate else "Nov 28 14:12"), dt=2400 * MS)
    run("privcmd-note", ["cat", PRIVCMD_NOTE], privcmd_data(name, "note"), dt=2 * MS)
    run("privcmd-module-path", ["modinfo", "-n", "xen_privcmd"], module_path(release) + "\n", dt=20 * MS)
    run("privcmd-module", ["xz", "-dc", module_path(release)], privcmd_data(name, "ko"), dt=8 * MS)
    txs = history(howto)
    if name == "candidate":
        run("dnf-history", ["dnf", "history", "info", "last"], txs[-1][4], dt=900 * MS)
    if candidate:
        out, rc = fmt.rpm_q(rows)
        run("rpm-rsaheader", ["rpm", "-q", "--qf", RPM_RSA_QF, *CANDIDATE_QUERY], out, rc=rc, dt=170 * MS)
        run("dnf-history-list", DNF_LIST_ARGV,
            fmt.dnf_history_list([(tid, command, begin, n) for tid, begin, command, n, _ in reversed(txs)]), dt=700 * MS)
        for tid, _, _, _, info in reversed(txs):
            run(f"dnf-history-tx-{tid}", DNF_INFO_ARGV + [str(tid)], info, dt=650 * MS)
    if candidate:
        run("probe-only/absent", ["test", "!", "-e", PROBE_ONLY_PATH], dt=2 * MS)
        run("probe-only/drop-in", ["sh", "-c", 'mkdir -p "$1" && cat > "$1/$2"', "sh", PROBE_ONLY_FOLDER,
                                   "lend-qa-probe-only.conf"], dt=3 * MS)
        run("probe-only/daemon-reload", ["systemctl", "daemon-reload"], dt=420 * MS)
    run("probe-start", ["qvm-start", "--skip-if-running", PROBE_QUBE], dt=2900 * MS)
    run("probe-window-xid", ["xl", "domid", PROBE_QUBE], f"{PROBE_XID}\n", dt=9 * MS)
    run("probe-window-xenstore", ["xenstore-ls", "-f", "/local/domain/0/backend"],
        fmt.xenstore_ls(fmt.dom0_backends([1, 2, 3, PROBE_XID], PROBE_XID if candidate else None)), dt=30 * MS)
    if candidate:
        run("probe-holders", HOLDERS, "HOLDERS 0\n", dt=3 * MS)
    pages = PAGES if candidate else NOMINAL_PAGES
    opened = (f"OPEN dom={PROBE_XID} first_gfn={FIRST_GFN} nr={pages} result=ok fd=4" if candidate else
              f"OPEN dom={PROBE_XID} first_gfn={FIRST_GFN} nr={pages} result=error errno=ENOTTY")
    events = [(t + 5 * MS, "in", f"restrict {PROBE_XID}"), (t + 6 * MS, "out", f"RESTRICT dom={PROBE_XID} result=ok"),
              (t + 7 * MS, "in", f"open {PROBE_XID} {FIRST_GFN} {pages}"), (t + 9 * MS, "out", opened)]
    cd.session(p + "probe", ["lend-probe"], "dom0", 0, events, t, t + 12 * MS, real_base=boot_real[name])
    if candidate:
        t += 27 * MS
        run(f"probe-only/shutdown-{PROBE_QUBE}", ["qvm-shutdown", "--wait", "--timeout", "120", PROBE_QUBE], dt=6800 * MS)
        run("probe-only/undo-drop-in", ["rm", "-f", PROBE_ONLY_PATH], dt=2 * MS)
        run("probe-only/undo-daemon-reload", ["systemctl", "daemon-reload"], dt=400 * MS)


def positive(fixtures: Path, name: str, boot_real: dict, kernel_latest: str = "one", **variant) -> Path:
    root = fresh(fixtures / "positive" / "S01" / name)
    cd = CaseDir(root, "S01", FLAGS, ARGV)
    cd.expect(EXPECT)
    cd.file("context.json", json.dumps({"probe_qube": PROBE_QUBE, "window_lender_unit": WINDOW_LENDER_UNIT,
                                        "expect": EXPECT}, indent=1) + "\n")
    for stage_name, t0 in zip(STAGES, (71 * S, 64 * S, 23 * S, 68 * S)):
        stage(cd, stage_name, t0, boot_real, kernel_latest, **variant)
    return root


def build(fixtures: Path) -> Path:
    positive(fixtures, "intermediate-boot", BOOT_REAL_INTERMEDIATE)
    positive(fixtures, "kernel-latest-twice", BOOT_REAL, "twice")
    positive(fixtures, "kernel-latest-twice-older-first", BOOT_REAL, "twice-older-first")
    positive(fixtures, "rpmcanon-signatures", BOOT_REAL, rpmcanon=True)
    positive(fixtures, "two-transactions", BOOT_REAL, howto=True)
    positive(fixtures, "target-lv-unused", BOOT_REAL, target_lv=True)
    positive(fixtures, "howto-install", BOOT_REAL, rpmcanon=True, howto=True, target_lv=True)
    return positive(fixtures, "basic", BOOT_REAL)


#: review F7 (round 5): return's records that its sequence took on the candidate's boot, before the reboot into
#: recovery; boot-id, efibootmgr and dmi were recorded on the return boot itself, and so (since S01c, so that only
#: stage-chain's per-record binding sees the defect, not its separate binding of every listed transaction) were the
#: dnf history list and info records
ON_CANDIDATE_BOOT = ("os-release", "uname", "qubes-release", "xl-info", "rpm", "lspci", "lsinitrd", "privcmd-note",
                     "privcmd-module-path", "privcmd-module", "rpm-rsaheader", "probe-start", "probe-window-xid",
                     "probe-window-xenstore", "probe")
CANDIDATE_LATER = 60 * S   # their monotonic times moved this far on, past every candidate record


def taken_on_candidate_boot(d: Path) -> None:
    def later(r):
        r.update(t0_mono_ns=r["t0_mono_ns"] + CANDIDATE_LATER, t1_mono_ns=r["t1_mono_ns"] + CANDIDATE_LATER)
        r.update(t0_real_ns=BOOT_REAL["candidate"] + r["t0_mono_ns"], t1_real_ns=BOOT_REAL["candidate"] + r["t1_mono_ns"])
    for obs in ON_CANDIDATE_BOOT:
        edit_json(d / f"private/return/{obs}.cmd.json", later)
    events = d / "private/return/probe.session.tsv"
    events.write_text("".join(f"{int(ns) + CANDIDATE_LATER}\t{rest}" for ns, rest in
                              (line.split("\t", 1) for line in events.read_text().splitlines(keepends=True))))


RECOVERY = ("boot-id", "os-release", "uname", "dmi", "efibootmgr", "hypervisor", "findmnt", "lsblk", "dmsetup", "swaps")
#: a recovery boot two minutes before the candidate's: its records precede the candidate's, and its clock offset stays
#: more than a minute from every other boot's, so only stage-chain's order rule can see the defect
EARLY_RECOVERY = BOOT_REAL["candidate"] - 120 * S


def recovery_before_candidate(d: Path) -> None:
    def earlier(r):
        r.update(t0_real_ns=r["t0_real_ns"] - BOOT_REAL["recovery"] + EARLY_RECOVERY,
                 t1_real_ns=r["t1_real_ns"] - BOOT_REAL["recovery"] + EARLY_RECOVERY)
    for obs in RECOVERY:
        edit_json(d / f"private/recovery/{obs}.cmd.json", earlier)


def without_build_id(elf: bytes) -> bytes:
    """The module with its SHT_NOTE sections retyped SHT_PROGBITS, so no build-id note is left to find"""
    out = bytearray(elf)
    shoff, = struct.unpack_from("<Q", elf, 0x28)
    shentsize, shnum = struct.unpack_from("<HH", elf, 0x3A)
    for i in range(shnum):
        if struct.unpack_from("<I", elf, shoff + i * shentsize + 4)[0] == 7:
            struct.pack_into("<I", out, shoff + i * shentsize + 4, 1)
    return bytes(out)


#: a module notes file with a note but no build ID: NT_GNU_ABI_TAG (1), "GNU", OS 0 and kernel 3.2.0
ABI_TAG_NOTE = struct.pack("<III", 4, 16, 1) + b"GNU\0" + struct.pack("<IIII", 0, 3, 2, 0)


def no_build_ids(d: Path) -> None:
    edit_json(d / "expect.json", lambda e: e.update(privcmd_build_id=None))
    for stage in ("candidate", "return"):
        (d / f"private/{stage}/privcmd-note.stdout").write_bytes(ABI_TAG_NOTE)
        module = d / f"private/{stage}/privcmd-module.stdout"
        module.write_bytes(without_build_id(module.read_bytes()))


def only_vbd(path: Path) -> None:
    path.write_text("".join(line for line in path.read_text().splitlines(keepends=True)
                            if line.startswith("/local/domain/0/backend/vbd")))


def efi(d: Path, stage_name: str, current: str, order: str = "0003,0005,0001,000B,0004", bootnext: str | None = None) -> None:
    (d / f"private/{stage_name}/efibootmgr.stdout").write_text(fmt.efibootmgr(current, order, bootnext))


def copy_file(d: Path, src: str, dst: str) -> None:
    (d / f"private/{dst}").write_bytes((d / f"private/{src}").read_bytes())


def stock_on_candidate_kernel(d: Path) -> None:
    """The review's S01 F3: stock booted the candidate's kernel under stock Xen, whose OPEN then fails EOPNOTSUPP"""
    s = d / "private/stock"
    (s / "uname.stdout").write_text(RELEASE["candidate"] + "\n")
    (s / "privcmd-note.stdout").write_bytes(privcmd_data("candidate", "note"))
    for f in ("probe.session.tsv", "probe.stdout"):
        replace_once(s / f, "result=error errno=ENOTTY", "result=error errno=EOPNOTSUPP")


def unsigned_kernel_latest(d: Path) -> None:
    for record in ("rpm", "rpm-rsaheader"):   # S01c reads RSAHEADER, the rounds before it SIGPGP
        replace_once(d / f"private/candidate/{record}.stdout",
                     f"kernel-latest {CANDIDATE_EVRA['kernel-latest']} {fmt.rpm_sig(LAB_KEY_ID, LAB_SIGNED)}\n",
                     f"kernel-latest {CANDIDATE_EVRA['kernel-latest']} (none)\n"
                     f"kernel-latest {ISO_KERNEL_LATEST} {fmt.rpm_sig(QUBES_KEY_ID, QUBES_SIGNED)}\n")


def begin_at(d: Path, tid: int, when: str) -> None:
    """The candidate's record of transaction tid begins at when (UTC) instead"""
    path = d / f"private/candidate/dnf-history-tx-{tid}.stdout"
    lines = path.read_text().splitlines(keepends=True)
    lines[1] = f"Begin time     : {when}\n"
    path.write_text("".join(lines))


def add_rpm_line(path: Path, line_start: str, evra_line: str) -> None:
    """A second installed instance, signed like the first, printed right after the line that starts with line_start"""
    lines = path.read_text().splitlines(keepends=True)
    hits = [i for i, line in enumerate(lines) if line.startswith(line_start)]
    if len(hits) != 1:
        raise SystemExit(f"{path}: {len(hits)} lines start with {line_start!r}")
    lines.insert(hits[0] + 1, evra_line + " " + lines[hits[0]].split(" ", 2)[2])
    path.write_text("".join(lines))


def probe_sys_net(d: Path) -> None:
    """The review's S01 F6: stock looked up and probed sys-net (d2), which has no window on any system"""
    s = d / "private/stock"
    edit_json(s / "probe-window-xid.cmd.json", lambda r: r.update(argv=["xl", "domid", "sys-net"]))
    (s / "probe-window-xid.stdout").write_text("2\n")
    for f in ("probe.session.tsv", "probe.stdout"):
        text = (s / f).read_text()
        (s / f).write_text(text.replace(f"restrict {PROBE_XID}", "restrict 2").replace(f"dom={PROBE_XID} ", "dom=2 ")
                           .replace(f"open {PROBE_XID} ", "open 2 "))


def negatives(fixtures: Path) -> list[Path]:
    """Round 4 (review F9 and the sweep), round 5 (review F7, D1, D2) and the S01 revision (S01b): copies of basic,
    each with one defect that the round before accepts"""
    def neg(defect, description, must_fail, mutate, files=None):
        return make_negative(fixtures, "S01", "basic", defect, description, must_fail, mutate, files)

    def lv_neg(defect, description, must_fail, mutate, files=None):
        return make_negative(fixtures, "S01", "target-lv-unused", defect, description, must_fail, mutate, files)
    p = "private/"
    probe_only_records = [p + f"{stage}/probe-only/{obs}.cmd.json" for stage in ("candidate", "return")
                          for obs in ("absent", "drop-in", "undo-drop-in")]

    def qubesd_lender_unit(d: Path) -> None:
        """R6-R3: context.json names qubesd.service{xid}, and the probe-only records put its drop-in under
        qubesd.service.d"""
        replace_once(d / (p + "context.json"), json.dumps(WINDOW_LENDER_UNIT), json.dumps("qubesd.service{xid}"))
        for rel in probe_only_records:
            replace_once(d / rel, PROBE_ONLY_FOLDER, "/run/systemd/system/qubesd.service.d")
    return [
        neg("return-open-failed", "the return boot's lending OPEN failed (EPERM) on the probe qube's window",
            ["return-open-ok"], lambda d: [replace_once(d / (p + f"return/{f}"), "result=ok fd=4", "result=error errno=EPERM")
                                           for f in ("probe.session.tsv", "probe.stdout")],
            [p + "return/probe.session.tsv", p + "return/probe.stdout"]),
        neg("stock-virtual-dmi", "the stock stage ran in a QEMU virtual machine (DMI)", ["physical-qubes"],
            lambda d: (d / (p + "stock/dmi.stdout")).write_text("QEMU\nStandard PC (Q35 + ICH9, 2009)\n")),
        neg("recovery-other-machine", "the Debian recovery stage ran on another machine (another DMI identity)",
            ["same-machine"], lambda d: (d / (p + "recovery/dmi.stdout")).write_text(
                "Gigabyte Technology Co., Ltd.\nB650M DS3H\n")),
        neg("return-boot-entry", "the return boot came through Boot0004 (the built-in EFI shell), not the candidate's "
            "Boot0001", ["return-boot-current"],
            lambda d: replace_once(d / (p + "return/efibootmgr.stdout"), "BootCurrent: 0001\n", "BootCurrent: 0004\n")),
        neg("boot-id-repeated", "return's raw boot_id is the candidate's (no reboot); stage.json still names four boots",
            ["stage-chain"], lambda d: (d / (p + "return/boot-id.stdout")).write_text(BOOT_ID["candidate"] + "\n")),
        neg("boot-id-out-of-order", "the recovery stage's records, each on recovery's own boot, were all taken before "
            "the candidate's (round 5: so that only the stage order catches it); stage.json still chains the stages in "
            "order", ["stage-chain"], recovery_before_candidate, [p + f"recovery/{obs}.cmd.json" for obs in RECOVERY]),
        neg("candidate-no-bootcurrent", "the candidate's efibootmgr printed nothing, so no BootCurrent to compare",
            ["debian-recovery"], lambda d: (d / (p + "candidate/efibootmgr.stdout")).write_text("")),
        neg("candidate-dmi-empty", "the candidate's DMI read printed nothing", ["physical-qubes"],
            lambda d: (d / (p + "candidate/dmi.stdout")).write_text("")),
        neg("stock-listing-subtree", "the stock stage listed only the vbd backends, a tree without virtio windows",
            ["stage-window"],
            lambda d: (edit_json(d / (p + "stock/probe-window-xenstore.cmd.json"),
                                 lambda r: r.update(argv=["xenstore-ls", "-f", "/local/domain/0/backend/vbd"])),
                       only_vbd(d / (p + "stock/probe-window-xenstore.stdout"))),
            [p + "stock/probe-window-xenstore.cmd.json", p + "stock/probe-window-xenstore.stdout"]),
        # round 5: review F7, and the transaction bound to each package's version (D2); round 4 accepts each
        neg("return-records-on-candidate-boot", "return's records other than boot-id, efibootmgr, dmi and its dnf "
            "history records were taken on the candidate's boot before the reboot into recovery",
            ["stage-chain", "return-open-ok"],
            taken_on_candidate_boot, [p + f"return/{obs}.cmd.json" for obs in ON_CANDIDATE_BOOT]
            + [p + "return/probe.session.tsv"]),
        neg("packages-empty", "expect.json lists no packages, so none is checked for the lab signature",
            ["packages-signed"], lambda d: edit_json(d / "expect.json", lambda e: e.update(packages=[]))),
        neg("privcmd-note-on-disk", "the candidate's privcmd note was read from the module file on disk, not from the "
            "loaded module's /sys/module notes", ["privcmd-build-id"],
            lambda d: edit_json(d / (p + "candidate/privcmd-note.cmd.json"), lambda r: r.update(argv=[
                "sh", "-c", f"xz -dc {module_path(RELEASE['candidate'])} > /tmp/m.ko && "
                "objcopy -O binary --only-section=.note.gnu.build-id /tmp/m.ko /dev/stdout"]))),
        neg("privcmd-build-id-unset", "expect.json sets no privcmd build ID and neither module shows one, so the "
            "loaded, on-disk and expected IDs are all None", ["privcmd-build-id"], no_build_ids,
            ["expect.json"] + [p + f"{s}/privcmd-{kind}.stdout" for s in ("candidate", "return") for kind in ("note", "module")]),
        neg("history-other-version", "the last dnf transaction installed xen-hypervisor 4.19.6-5.lend1, not the "
            "4.19.6-6.lend1 that rpm reports signed", ["packages-signed"],
            lambda d: [replace_once(d / (p + f"candidate/{r}.stdout"), "xen-hypervisor-2001:4.19.6-6.lend1.fc41",
                                    "xen-hypervisor-2001:4.19.6-5.lend1.fc41") for r in ("dnf-history", "dnf-history-tx-57")],
            [p + f"candidate/{r}.stdout" for r in ("dnf-history", "dnf-history-tx-57")]),
        # round 5, D1: what the criterion names is fixed in code, whatever expect.json says
        neg("release-4.3.1", "the host runs Qubes R4.3.1 and expect.json names that release", ["physical-qubes"],
            lambda d: (edit_json(d / "expect.json", lambda e: e.update(qubes_release="4.3.1")),
                       [(d / (p + f"{s}/qubes-release.stdout")).write_text(fmt.qubes_release("4.3.1"))
                        for s in ("stock", "candidate", "return")]),
            ["expect.json"] + [p + f"{s}/qubes-release.stdout" for s in ("stock", "candidate", "return")]),
        neg("gpu-other-device", "amdgpu drives another AMD GPU (1002:15bf), and expect.json names that one",
            ["amd-gpu-amdgpu"],
            lambda d: (edit_json(d / "expect.json", lambda e: e.update(gpu_pci_id="1002:15bf")),
                       [replace_once(d / (p + f"{s}/lspci.stdout"), "[Radeon Graphics] [1002:13c0] (rev c5)",
                                     "[Radeon 780M] [1002:15bf] (rev c5)") for s in ("candidate", "return")]),
            ["expect.json"] + [p + f"{s}/lspci.stdout" for s in ("candidate", "return")]),
        # the S01 revision (S01b, the orchestrator's rulings R1-R6 and R9); lending-r5-s01 (30a2249) accepts each but
        # kernel-latest-unsigned-beside-iso and privcmd-module-truncated, which it judges otherwise (see round5b.json)
        neg("boot-order-changed", "the candidate's BootOrder puts its own entry first, unlike the other three stages",
            ["boot-order-same"], lambda d: efi(d, "candidate", "0001", order="0001,0003,0005,000B,0004")),
        neg("recovery-bootnext", "the recovery boot still has BootNext set", ["debian-recovery"],
            lambda d: efi(d, "recovery", "0003", bootnext="0001")),
        neg("recovery-pxe-not-first", "recovery booted through the IPv6 network entry, second in BootOrder",
            ["debian-recovery"], lambda d: efi(d, "recovery", "0005")),
        neg("recovery-first-not-pxe", "every stage's BootOrder puts Debian's disk entry first, and recovery booted it: "
            "no network entry", ["debian-recovery"],
            lambda d: [efi(d, s, "000B" if s == "recovery" else "0001", order="000B,0003,0005,0001,0004") for s in STAGES],
            [p + f"{s}/efibootmgr.stdout" for s in STAGES]),
        neg("candidate-booted-network", "the candidate and return boots came through the network entry, the one "
            "recovery booted", ["debian-recovery"],
            lambda d: [efi(d, s, "0003") for s in ("candidate", "return")],
            [p + f"{s}/efibootmgr.stdout" for s in ("candidate", "return")]),
        neg("history-other-libs-version", "the last dnf transaction installed xen-libs 4.19.6-5.lend1, not the "
            "4.19.6-6.lend1 that rpm reports", ["packages-signed"],
            lambda d: [replace_once(d / (p + f"candidate/{r}.stdout"), "xen-libs-2001:4.19.6-6.lend1.fc41",
                                    "xen-libs-2001:4.19.6-5.lend1.fc41") for r in ("dnf-history", "dnf-history-tx-57")],
            [p + f"candidate/{r}.stdout" for r in ("dnf-history", "dnf-history-tx-57")]),
        neg("recovery-under-xen", "the Debian recovery stage ran under Xen", ["debian-recovery"],
            lambda d: (d / (p + "recovery/hypervisor.stdout")).write_text("hypervisor xen\nproc-xen present\n")),
        neg("recovery-root-on-target", "Debian's / is mounted from the target disk's XBOOTLDR partition",
            ["recovery-disks"], lambda d: (d / (p + "recovery/findmnt.stdout")).write_text(findmnt(root="/dev/nvme0n1p2"))),
        neg("recovery-root-not-md", "Debian's / is mounted from nvme1n1p2 of its own disk, a plain ext4 partition that "
            "no md array holds (R5 D3, qa round 6)", ["recovery-disks"],
            lambda d: ((d / (p + "recovery/findmnt.stdout")).write_text(findmnt(root="/dev/nvme1n1p2")),
                       (d / (p + "recovery/lsblk.stdout")).write_text(lsblk(debian=[
                           blockdevice("nvme1n1p1", "part", DEBIAN_PARTS["esp"], "linux_raid_member",
                                       children=[blockdevice("md126", "raid1", None, "vfat", ["/boot/efi"])]),
                           blockdevice("nvme1n1p2", "part", DEBIAN_PARTS["root"], "ext4", ["/"]),
                           blockdevice("nvme1n1p3", "part", DEBIAN_PARTS["swap"], "swap", ["[SWAP]"])]))),
            [p + "recovery/findmnt.stdout", p + "recovery/lsblk.stdout"]),
        neg("recovery-root-md-on-target", "Debian's / is an md array with a member on the target disk (its fourth "
            "partition)", ["recovery-disks"],
            lambda d: (d / (p + "recovery/lsblk.stdout")).write_text(lsblk(target_parts=[
                blockdevice("nvme0n1p1", "part", TARGET["esp"], "vfat"),
                blockdevice("nvme0n1p2", "part", TARGET["xbootldr"], "ext4"),
                blockdevice("nvme0n1p3", "part", TARGET["lvm"], "crypto_LUKS"),
                blockdevice("nvme0n1p4", "part", "5b0f7d3e-2c6a-4b81-9d04-8f3e1a5c7b96", "linux_raid_member",
                            children=[blockdevice("md127", "raid1", None, "ext4", ["/"])])]))),
        neg("target-partition-missing", "the target disk has no XBOOTLDR partition any more", ["recovery-disks"],
            lambda d: (d / (p + "recovery/lsblk.stdout")).write_text(lsblk(target_parts=[
                blockdevice("nvme0n1p1", "part", TARGET["esp"], "vfat"),
                blockdevice("nvme0n1p3", "part", TARGET["lvm"], "crypto_LUKS")]))),
        neg("target-vg-active", "the target's LUKS volume is open (held by its root volume) and its volume group active",
            ["recovery-disks"],
            lambda d: ((d / (p + "recovery/lsblk.stdout")).write_text(lsblk(target_parts=[
                blockdevice("nvme0n1p1", "part", TARGET["esp"], "vfat"),
                blockdevice("nvme0n1p2", "part", TARGET["xbootldr"], "ext4"),
                blockdevice("nvme0n1p3", "part", TARGET["lvm"], "crypto_LUKS", children=[
                    blockdevice("luks-c6a9e2f4", "crypt", None, "LVM2_member", children=[
                        blockdevice("qubes_dom0-root", "lvm", None, "ext4")])])])),
                       (d / (p + "recovery/dmsetup.stdout")).write_text(dmsetup([
                           ("luks-c6a9e2f4", 1, "CRYPT-LUKS2-c6a9e2f41d8b4c378e5a0b3f7d2c9e64-luks-c6a9e2f4"),
                           ("qubes_dom0-root", 0, TARGET_LV_UUID[:36] + "Rt5Wq8Lm1Zx4Cv7Bn0Kj3Hg6Fd9Sa2Pe")]))),
            [p + "recovery/lsblk.stdout", p + "recovery/dmsetup.stdout"]),
        neg("target-md-member", "the target's ESP is a member of an md array", ["recovery-disks"],
            lambda d: (d / (p + "recovery/lsblk.stdout")).write_text(lsblk(target_parts=[
                blockdevice("nvme0n1p1", "part", TARGET["esp"], "linux_raid_member",
                            children=[blockdevice("md125", "raid1", None, "vfat")]),
                blockdevice("nvme0n1p2", "part", TARGET["xbootldr"], "ext4"),
                blockdevice("nvme0n1p3", "part", TARGET["lvm"], "crypto_LUKS")]))),
        neg("stock-candidate-kernel", "the stock stage booted the candidate's kernel under stock Xen, so OPEN failed "
            "with EOPNOTSUPP", ["stock-open-unavailable"], stock_on_candidate_kernel,
            [p + f"stock/{f}" for f in ("uname.stdout", "privcmd-note.stdout", "probe.session.tsv", "probe.stdout")]),
        neg("stock-release-expected-other", "expect.json's stock kernel release is not the one stock runs",
            ["stock-open-unavailable"], lambda d: edit_json(d / "expect.json", lambda e: e.update(
                stock_kernel_release="6.18.50-1.qubes.fc41.x86_64"))),
        neg("stock-nevra-expected-other", "expect.json's stock kernel package names epoch 1, which stock does not have "
            "installed (rpm lists epoch 1000); its version-release.arch is the running one",
            ["stock-open-unavailable"], lambda d: edit_json(d / "expect.json", lambda e: e.update(
                stock_kernel_nevra="kernel-1:6.18.51-1.qubes.fc41.x86_64"))),
        neg("stock-privcmd-expected-other", "expect.json's stock privcmd build ID is the candidate module's",
            ["stock-open-unavailable"], lambda d: edit_json(d / "expect.json", lambda e: e.update(
                stock_privcmd_build_id=PRIVCMD_BUILD_ID))),
        neg("stock-xen-expected-other", "expect.json's stock Xen version is not the one stock runs",
            ["stock-open-unavailable"], lambda d: edit_json(d / "expect.json", lambda e: e.update(stock_xen_version="4.19.4"))),
        neg("kernel-latest-unsigned-beside-iso", "the transaction's kernel-latest 7.3.7 is unsigned; the ISO's 7.2.6, "
            "printed after it, is signed", ["packages-signed"], unsigned_kernel_latest,
            [p + f"candidate/{r}.stdout" for r in ("rpm", "rpm-rsaheader")]),
        neg("probe-start-failed", "qvm-start of the probe qube failed on the candidate", ["stage-chain", "stage-window"],
            lambda d: edit_json(d / (p + "candidate/probe-start.cmd.json"), lambda r: r.update(rc=1))),
        neg("recovery-uname-other-host", "recovery's uname record ran on another host", ["stage-chain"],
            lambda d: edit_json(d / (p + "recovery/uname.cmd.json"), lambda r: r.update(where="host"))),
        neg("stock-os-release-empty", "stock's os-release read printed nothing", ["stage-chain"],
            lambda d: (d / (p + "stock/os-release.stdout")).write_text("")),
        neg("stock-xl-info-failed", "xl info failed on stock", ["stage-chain", "stock-open-unavailable"],
            lambda d: edit_json(d / (p + "stock/xl-info.cmd.json"), lambda r: r.update(rc=1))),
        neg("stock-probe-other-qube", "the stock stage probed sys-net (d2), not the context's probe qube",
            ["stage-window", "stock-open-unavailable"], probe_sys_net,
            [p + f"stock/{f}" for f in ("probe-window-xid.cmd.json", "probe-window-xid.stdout", "probe.session.tsv",
                                        "probe.stdout")]),
        neg("return-probe-session-copied", "return's probe session is the candidate's, taken before return's run",
            ["return-open-ok"], lambda d: copy_file(d, "candidate/probe.session.tsv", "return/probe.session.tsv")),
        neg("return-probe-stdout-other", "return's probe stdout lacks the OPEN line its session shows",
            ["return-open-ok"], lambda d: (d / (p + "return/probe.stdout")).write_text(f"RESTRICT dom={PROBE_XID} result=ok\n")),
        neg("return-probe-eof-copied", "return's probe ran to EOF and printed nothing; its session is the candidate's",
            ["return-open-ok"], lambda d: ((d / (p + "return/probe.stdout")).write_text(""),
                                            copy_file(d, "candidate/probe.session.tsv", "return/probe.session.tsv")),
            [p + "return/probe.stdout", p + "return/probe.session.tsv"]),
        # catchers that only their own rule sees, for mutants that S01b's new rules shadowed
        neg("candidate-open-names-nominal", "the candidate's OPEN named the nominal 256 frames, not the probe qube's "
            "window, in its session and its stdout alike", ["stage-window"],
            lambda d: [replace_once(d / (p + f"candidate/{f}"), old, new) for f in ("probe.session.tsv", "probe.stdout")
                       for old, new in ((f"open {PROBE_XID} {FIRST_GFN} {PAGES}", f"open {PROBE_XID} {FIRST_GFN} {NOMINAL_PAGES}"),
                                        (f"nr={PAGES} result=ok", f"nr={NOMINAL_PAGES} result=ok"))
                       if f == "probe.session.tsv" or old.startswith("nr=")],
            [p + "candidate/probe.session.tsv", p + "candidate/probe.stdout"]),
        neg("candidate-dmi-product-empty", "the candidate's DMI read printed the vendor and an empty product name",
            ["physical-qubes"], lambda d: (d / (p + "candidate/dmi.stdout")).write_text("To Be Filled By O.E.M.\n\n")),
        neg("stock-listing-other-domains", "stock's XenStore listing holds only other domains' backends, none of the "
            "probe qube's", ["stage-window"],
            lambda d: (d / (p + "stock/probe-window-xenstore.stdout")).write_text(
                fmt.xenstore_ls(fmt.dom0_backends([1, 2, 3], None)))),
        # the S01b review's F2 and F4 (round 5 stage 2); lending-r5-s01 accepts each (round5b)
        neg("target-partuuids-repeated", "expect.json names the ESP's partition UUID for all three target partitions",
            ["recovery-disks"], lambda d: edit_json(d / "expect.json", lambda e: e.update(
                target_xbootldr_partuuid=TARGET["esp"], target_lvm_partuuid=TARGET["esp"]))),
        neg("target-other-partition-active", "a fourth partition of the target disk has a LUKS volume that Debian holds "
            "open", ["recovery-disks"],
            lambda d: ((d / (p + "recovery/lsblk.stdout")).write_text(lsblk(target_parts=[
                blockdevice("nvme0n1p1", "part", TARGET["esp"], "vfat"),
                blockdevice("nvme0n1p2", "part", TARGET["xbootldr"], "ext4"),
                blockdevice("nvme0n1p3", "part", TARGET["lvm"], "crypto_LUKS"),
                blockdevice("nvme0n1p4", "part", "6c1a8e4f-3d7b-4c92-ae15-9a4f2b6d8c07", "crypto_LUKS",
                            children=[blockdevice("luks-6c1a8e4f", "crypt", None, "ext4")])])),
                       (d / (p + "recovery/dmsetup.stdout")).write_text(dmsetup([
                           ("luks-6c1a8e4f", 1, "CRYPT-LUKS2-6c1a8e4f3d7b4c92ae159a4f2b6d8c07-luks-6c1a8e4f")]))),
            [p + "recovery/lsblk.stdout", p + "recovery/dmsetup.stdout"]),
        neg("stock-nevra-not-running", "expect.json's stock kernel package 6.18.51-2 is installed on stock, but stock "
            "runs 6.18.51-1", ["stock-open-unavailable"],
            lambda d: (edit_json(d / "expect.json", lambda e: e.update(stock_kernel_nevra="kernel-1000:6.18.51-2.qubes.fc41.x86_64")),
                       add_rpm_line(d / (p + "stock/rpm.stdout"), f"kernel {STOCK_EVRA['kernel']} ",
                                    "kernel 1000:6.18.51-2.qubes.fc41.x86_64")),
            ["expect.json", p + "stock/rpm.stdout"]),
        neg("candidate-nevra-not-running", "expect.json's kernel-latest 7.3.6-1.lend0 is installed, but the candidate runs "
            "7.3.7-1.lend1", ["kernel-candidate"],
            lambda d: (edit_json(d / "expect.json", lambda e: e.update(
                kernel_latest_nevra="kernel-latest-1000:7.3.6-1.lend0.qubes.fc41.x86_64")),
                       [add_rpm_line(d / (p + f"{s}/rpm.stdout"), f"kernel-latest {CANDIDATE_EVRA['kernel-latest']} ",
                                     "kernel-latest 1000:7.3.6-1.lend0.qubes.fc41.x86_64") for s in ("candidate", "return")]),
            ["expect.json"] + [p + f"{s}/rpm.stdout" for s in ("candidate", "return")]),
        neg("stock-candidate-privcmd", "stock runs the candidate's xen_privcmd, and expect.json names its build ID for stock",
            ["stock-open-unavailable"],
            lambda d: (edit_json(d / "expect.json", lambda e: e.update(stock_privcmd_build_id=PRIVCMD_BUILD_ID)),
                       (d / (p + "stock/privcmd-note.stdout")).write_bytes(privcmd_data("candidate", "note")),
                       (d / (p + "stock/privcmd-module.stdout")).write_bytes(privcmd_data("candidate", "ko"))),
            ["expect.json", p + "stock/privcmd-note.stdout", p + "stock/privcmd-module.stdout"]),
        neg("privcmd-module-truncated", "the candidate's module read was cut short after 40 bytes", ["privcmd-build-id"],
            lambda d: (d / (p + "candidate/privcmd-module.stdout")).write_bytes(
                (d / (p + "candidate/privcmd-module.stdout")).read_bytes()[:40])),
        # S01c: what packages-signed reads; lending-r5-s01b (ee19d00) accepts each (round5c)
        neg("rsaheader-other-key", "xen-runtime's RSAHEADER is signed with the Qubes key, not the lab's; its SIGPGP shows "
            "the lab key", ["packages-signed"],
            lambda d: replace_once(d / (p + "candidate/rpm-rsaheader.stdout"),
                                   f"xen-runtime {CANDIDATE_EVRA['xen-runtime']} {fmt.rpm_sig(LAB_KEY_ID, LAB_SIGNED)}",
                                   f"xen-runtime {CANDIDATE_EVRA['xen-runtime']} {fmt.rpm_sig(QUBES_KEY_ID, QUBES_SIGNED)}")),
        neg("transaction-before-stock", "the candidate's transaction began at 05:39:02, before the stock stage's boot-id "
            "record (05:39:11)", ["packages-signed"], lambda d: begin_at(d, 57, "2026-12-09 05:39:02")),
        neg("transaction-after-candidate", "the candidate's transaction began at 05:46:30, after the candidate stage's "
            "boot-id record (05:46:04)", ["packages-signed"], lambda d: begin_at(d, 57, "2026-12-09 05:46:30")),
        neg("return-transaction-failed", "dnf history info of the earlier transaction 56 failed on the return boot",
            ["stage-chain"], lambda d: edit_json(d / (p + "return/dnf-history-tx-56.cmd.json"), lambda r: r.update(rc=1))),
        # S01c R2: Debian uses the target's swap volume, which its initramfs activated (copies of target-lv-unused)
        lv_neg("target-lv-open", "Debian holds the target's swap volume open (open count 1)", ["recovery-disks"],
               lambda d: (d / (p + "recovery/dmsetup.stdout")).write_text(dmsetup([(TARGET_LV, 1, TARGET_LV_UUID)]))),
        lv_neg("target-lv-mounted", "the target's swap volume is mounted at /mnt", ["recovery-disks"],
               lambda d: (d / (p + "recovery/findmnt.stdout")).write_text(findmnt(extra=[("/mnt", f"/dev/mapper/{TARGET_LV}", "ext4")]))),
        lv_neg("target-lv-swap", "Debian swaps on the target's swap volume (/proc/swaps lists /dev/dm-0)", ["recovery-disks"],
               lambda d: (d / (p + "recovery/swaps.stdout")).write_text(fmt.proc_swaps([
                   DEBIAN_SWAP, ("/dev/dm-0", "partition", 4194300, 0, -3)]))),
        # R6-A1: the candidate and return probe steps run under probe_only, the window's holders listed first
        neg("candidate-without-probe-only", "the candidate stage as lend-qa c79183a's collector writes it: no probe-only "
            "records and no holders listing around the probe steps",
            ["stage-chain", "stage-probe-only", "borrower-window-probe-only"], lambda d: without_probe_only(d, "candidate"),
            probe_only_files("candidate")),
        neg("candidate-open-eexist", "c79183a's candidate stage on a system whose probe qube's window lender unit opened "
            "the window's lend session first: OPEN result=error errno=EEXIST",
            ["stage-chain", "candidate-open-ok", "stage-probe-only", "borrower-window-probe-only"],
            lambda d: (without_probe_only(d, "candidate"),
                       [replace_once(d / (p + f"candidate/{f}"), "result=ok fd=4", "result=error errno=EEXIST")
                        for f in ("probe.session.tsv", "probe.stdout")]),
            probe_only_files("candidate") + [p + "candidate/probe.session.tsv", p + "candidate/probe.stdout"]),
        neg("candidate-window-held", "right before the candidate's probe session, the probe qube's xen-vhost-frontend held "
            "a lend session", ["borrower-window-probe-only"],
            lambda d: (d / (p + "candidate/probe-holders.stdout")).write_text(
                f"pid=4711 unit=xen-vhost-frontend@{PROBE_XID}.service\nHOLDERS 1\n")),
        neg("candidate-drop-in-after-start", "the candidate's drop-in was written after the probe qube had started",
            ["stage-probe-only"], lambda d: drop_in_after_start(d, "candidate")),
        # R6-A2: the disk and its plain partitions too, judged from findmnt and /proc/swaps
        neg("target-partition-mounted", "Debian mounts the target's ESP (/dev/nvme0n1p1) at /mnt/esp; / and /boot/efi "
            "stay on its md arrays", ["recovery-disks"],
            lambda d: (d / (p + "recovery/findmnt.stdout")).write_text(findmnt(extra=[("/mnt/esp", "/dev/nvme0n1p1", "vfat")]))),
        neg("target-subvolume-mounted", "Debian mounts a subvolume of the target's XBOOTLDR partition (findmnt's source "
            "/dev/nvme0n1p2[/@]) at /mnt/boot", ["recovery-disks"],
            lambda d: (d / (p + "recovery/findmnt.stdout")).write_text(findmnt(extra=[("/mnt/boot", "/dev/nvme0n1p2[/@]",
                                                                                      "btrfs")]))),
        neg("target-partition-swap", "Debian swaps on the target's third partition (/proc/swaps lists /dev/nvme0n1p3)",
            ["recovery-disks"], lambda d: (d / (p + "recovery/swaps.stdout")).write_text(fmt.proc_swaps([
                DEBIAN_SWAP, ("/dev/nvme0n1p3", "partition", 4194300, 0, -3)]))),
        # R6-A3: the return stage's signatures and transactions
        neg("return-package-other-key", "return/rpm-rsaheader.stdout: the xen-hypervisor instance the return stage lists "
            "is signed with another key", ["packages-signed"],
            lambda d: replace_once(d / (p + "return/rpm-rsaheader.stdout"),
                                   f"xen-hypervisor {CANDIDATE_EVRA['xen-hypervisor']} RSA/SHA256, Mon Dec  8 21:30:04 2026, "
                                   f"Key ID {LAB_KEY_ID}",
                                   f"xen-hypervisor {CANDIDATE_EVRA['xen-hypervisor']} RSA/SHA256, Mon Dec  8 21:30:04 2026, "
                                   "Key ID 0123456789abcdef")),
        neg("return-transaction-after-candidate", "return/dnf-history-tx-57.stdout: the return stage's xen transaction began "
            "after the candidate boot", ["packages-signed"],
            lambda d: replace_once(d / (p + "return/dnf-history-tx-57.stdout"), "Begin time     : 2026-12-09 05:41:12",
                                   "Begin time     : 2027-01-01 00:00:00")),
        neg("window-lender-unit-qubesd", "context.json: window_lender_unit qubesd.service{xid} has {xid} but is no "
            "<name>@{xid}.service instance, and the probe-only records put the drop-in under qubesd.service.d (R6-R3)",
            ["stage-probe-only"], qubesd_lender_unit, [p + "context.json"] + probe_only_records),
    ]


#: R6-A1: what collect records around a candidate or return stage's probe steps (lendqa/collectors/lab.probe_only)
PROBE_ONLY_OBS = ("probe-only/absent", "probe-only/drop-in", "probe-only/daemon-reload", "probe-holders",
                  f"probe-only/shutdown-{PROBE_QUBE}", "probe-only/undo-drop-in", "probe-only/undo-daemon-reload")


def probe_only_files(stage_name: str) -> list[str]:
    return [f"private/{stage_name}/{obs}{suffix}" for obs in PROBE_ONLY_OBS for suffix in (".cmd.json", ".stdout", ".stderr")]


def without_probe_only(d: Path, stage_name: str) -> None:
    for obs in PROBE_ONLY_OBS:
        for suffix in (".cmd.json", ".stdout", ".stderr"):
            (d / f"private/{stage_name}/{obs}{suffix}").unlink(missing_ok=True)
    (d / f"private/{stage_name}/probe-only").rmdir()


def drop_in_after_start(d: Path, stage_name: str) -> None:
    start = json.loads((d / f"private/{stage_name}/probe-start.cmd.json").read_text())

    def later(r):
        shift = start["t1_mono_ns"] + 5 * MS - r["t0_mono_ns"]
        for key in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns"):
            r[key] += shift
    edit_json(d / f"private/{stage_name}/probe-only/drop-in.cmd.json", later)
