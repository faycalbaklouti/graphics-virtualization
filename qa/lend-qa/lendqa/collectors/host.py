from __future__ import annotations

import json
import os
from pathlib import Path

from .. import regress
from ..cases.s01 import (BOOT_ID_PATH, CANDIDATE_PACKAGES, DMSETUP, DNF_HISTORY_INFO, DNF_HISTORY_LIST, FINDMNT, HYPERVISOR,
                         LSBLK, QUBES, RPM_QUERY, RPM_RSA_QUERY, STOCK_PACKAGES, SWAPS, history_ids)
from ..cases.s02 import SERVICES, SOCKET_DIRS
from ..collect import Collector, now
from ..common import PRIVCMD_PARAMS_CMD
from .lab import open_range, probe

S01_STAGES = ("stock", "candidate", "recovery", "return")
QUBES_STAGES = ("stock", "candidate", "return")


def s01(col: Collector) -> None:
    stage = os.environ.get("LEND_QA_STAGE", "")
    if stage not in S01_STAGES:
        raise SystemExit(f"lend-qa S01: set LEND_QA_STAGE to one of {', '.join(S01_STAGES)}")
    earlier = [s for s in S01_STAGES[:S01_STAGES.index(stage)] if (col.private / s / "stage.json").is_file()]
    previous = None
    if earlier:
        previous = {"stage": earlier[-1], "boot_id": json.loads((col.private / earlier[-1] / "stage.json").read_text())["boot_id"]}
    boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    if (col.private / stage).exists():   # an earlier attempt at this stage: kept aside, so no stale record mixes in
        n = 1 + sum(1 for p in col.private.glob(f"{stage}.replaced-*"))
        (col.private / stage).rename(col.private / f"{stage}.replaced-{n}")
    (col.private / stage).mkdir(parents=True)
    (col.private / stage / "stage.json").write_text(json.dumps({"stage": stage, "boot_id": boot_id, "previous": previous}) + "\n")
    s = lambda obs: f"{stage}/{obs}"
    where = "dom0" if stage in QUBES_STAGES else "debian"
    col.run(s("boot-id"), ["cat", BOOT_ID_PATH], where=where)   # the stage chain's evidence; stage.json is not
    col.run(s("os-release"), ["cat", "/etc/os-release"], where=where)
    col.run(s("uname"), ["uname", "-r"], where=where)
    release = col.out(s("uname")).strip()
    col.run(s("dmi"), ["cat", "/sys/class/dmi/id/sys_vendor", "/sys/class/dmi/id/product_name"], where=where)
    col.run(s("efibootmgr"), ["efibootmgr"], where=where)
    if stage not in QUBES_STAGES:   # Debian recovery: no Xen, its own disk, the target disk untouched (S01b R2)
        col.run(s("hypervisor"), HYPERVISOR, where=where)
        col.run(s("findmnt"), FINDMNT, where=where)
        col.run(s("lsblk"), LSBLK, where=where)
        col.run(s("dmsetup"), DMSETUP, where=where)   # S01c: does Debian use a device it activated there?
        col.run(s("swaps"), SWAPS, where=where)
        return
    col.run(s("qubes-release"), ["cat", "/etc/qubes-release"])
    col.run(s("xl-info"), ["xl", "info"])
    packages = STOCK_PACKAGES if stage == "stock" else [*CANDIDATE_PACKAGES, *col.cfg.get("expect", {}).get("packages", [])]
    col.run(s("rpm"), RPM_QUERY + list(dict.fromkeys(packages)))
    col.run(s("lspci"), ["lspci", "-nnk"])
    col.run(s("lsinitrd"), ["lsinitrd", f"/boot/initramfs-{release}.img"])
    col.run(s("privcmd-note"), ["cat", "/sys/module/xen_privcmd/notes/.note.gnu.build-id"])
    col.run(s("privcmd-module-path"), ["modinfo", "-n", "xen_privcmd"])
    path = col.out(s("privcmd-module-path")).strip()
    reader = {".xz": ["xz", "-dc"], ".zst": ["zstd", "-dc"]}.get(Path(path).suffix, ["cat"])
    col.run(s("privcmd-module"), reader + [path])
    if stage == "candidate":
        col.run(s("dnf-history"), ["dnf", "history", "info", "last"])
    if stage in QUBES:   # S01c: dom0's rpmcanon keeps RSAHEADER only, and the install takes several transactions
        col.run(s("rpm-rsaheader"), RPM_RSA_QUERY + list(dict.fromkeys(packages)))
        col.run(s("dnf-history-list"), DNF_HISTORY_LIST)
        for tid in history_ids(col.out(s("dnf-history-list"))):
            col.run(s(f"dnf-history-tx-{tid}"), DNF_HISTORY_INFO + [tid])
    col.run(s("probe-start"), ["qvm-start", "--skip-if-running", col.cfg["probe_qube"]])
    target = open_range(col, s("probe-window"), col.cfg["probe_qube"])
    if target is None:   # no XID: verify fails stage-window on the probe-window-xid record
        return
    xid, first_gfn, nr = target
    p = probe(col, s("probe"))
    p.command(f"restrict {xid}", "RESTRICT")
    p.command(f"open {xid} {first_gfn:#x} {nr}", "OPEN")
    p.close()


def stock_control(col: Collector) -> None:
    """D10: the privcmd-related kernel options of a qube that runs Qubes' VM kernel, for comparison"""
    vm = col.cfg["stock_vm"]
    col.run("stock/default-kernel", ["qubes-prefs", "default-kernel"])
    col.run("stock/kernel", ["qvm-prefs", vm, "kernel"])
    col.run("stock/start", ["qvm-start", "--skip-if-running", vm])
    col.vm("stock/cmdline", vm, "cat /proc/cmdline")
    col.vm("stock/privcmd-params", vm, PRIVCMD_PARAMS_CMD, user="root")
    col.run("stock/shutdown", ["qvm-shutdown", "--wait", vm])


def s02(col: Collector) -> None:
    cfg, f = col.cfg, col.flags
    col.run("default-kernel-before", ["qubes-prefs", "default-kernel"])

    def inventory(role: str, vm: str) -> None:
        r = lambda obs, argv, **kw: col.run(f"{role}/{obs}", argv, **kw)
        (col.private / role).mkdir(parents=True, exist_ok=True)
        (col.private / role / "subject.json").write_text(json.dumps({"role": role, "vm": vm}) + "\n")
        r("uuid", ["qvm-prefs", vm, "uuid"])
        r("virt-mode", ["qvm-prefs", vm, "virt_mode"])
        r("feature", ["qvm-features", vm, "virtio-gpu"])
        r("klass", ["qvm-prefs", vm, "klass"])
        template = r("template", ["qvm-prefs", vm, "template"]).stdout.decode().strip()
        if role == "disp-copy":   # the value it should have copied: its template's own opt-in
            r("template-uuid", ["qvm-prefs", template, "uuid"])
            r("template-feature", ["qvm-features", template, "virtio-gpu"])
        r("start", ["qvm-start", "--skip-if-running", vm])
        xid = r("xid", ["xl", "domid", vm]).stdout.decode().strip() or "none"
        r("dumpxml", ["virsh", "-c", "xen:///system", "dumpxml", vm])
        r("xenstore-be", ["xenstore-ls", "-f", f"/local/domain/0/backend/virtio/{xid}"])
        r("xenstore-fe", ["xenstore-ls", "-f", f"/local/domain/{xid}/device/virtio-mmio"])
        names = [template.format(xid=xid) for _, template in SERVICES]
        units = r("units", ["systemctl", "list-units", "--all", "--plain", "--no-legend", "--full"] + names).stdout.decode()
        for n, line in enumerate(l for l in units.splitlines() if l.strip()):
            r(f"unit-{n}", ["systemctl", "show", "-p", "Id,ActiveState,SubState,MainPID,ExecMainStartTimestampMonotonic", line.split()[0]])
        r("sockets", ["find"] + [template.format(xid=xid) for template in SOCKET_DIRS] + ["-type", "s"])
        col.vm(f"{role}/inventory", vm, "sh -s present", stdin=Path(col.tool("guest_inventory")).read_bytes())
        col.vm(f"{role}/dmesg", vm, "dmesg", user="root")
        col.vm(f"{role}/features", vm, "cat /sys/kernel/debug/dri/*/virtio-gpu-features", user="root")
        col.vm(f"{role}/cmdline", vm, "cat /proc/cmdline")
        col.vm(f"{role}/privcmd-params", vm, PRIVCMD_PARAMS_CMD, user="root")
        col.run(f"{role}/shutdown", ["qvm-shutdown", "--wait", vm])

    app, control = f["app"], f["control"]
    uuid = lambda vm: col.run(f"setup/uuid-{vm}", ["qvm-prefs", vm, "uuid"]).stdout.decode().strip().lower()
    col.run("setup/opt-in-app", ["qvm-features", app, "virtio-gpu", f"native:{uuid(app)}"])
    inventory("app", app)
    inventory("control", control)
    disp = col.run("setup/create-dispvm", ["qvm-create", "--class", "DispVM", "--template", cfg["dvm_template"],
                                            "--label", "red", cfg["disp_copy_name"]])
    if disp is not None and disp.returncode == 0:
        inventory("disp-copy", cfg["disp_copy_name"])
    col.run("setup/clone", ["qvm-clone", app, cfg["clone_name"]])
    inventory("clone", cfg["clone_name"])
    col.run("setup/create-disp-own", ["qvm-create", "--class", "DispVM", "--template", cfg["dvm_template"],
                                       "--label", "red", cfg["disp_own_name"]])
    col.run("setup/opt-in-disp-own", ["qvm-features", cfg["disp_own_name"], "virtio-gpu", f"native:{uuid(cfg['disp_own_name'])}"])
    inventory("disp-own", cfg["disp_own_name"])
    col.run("setup/unset-app", ["qvm-features", "--unset", app, "virtio-gpu"])
    inventory("revoked", app)
    col.run("setup/control-hvm", ["qvm-prefs", control, "virt_mode", "hvm"])
    col.run("setup/opt-in-control", ["qvm-features", control, "virtio-gpu", f"native:{uuid(control)}"])
    inventory("unsupported", control)
    col.run("setup/restore-control-feature", ["qvm-features", "--unset", control, "virtio-gpu"])
    col.run("setup/restore-control-mode", ["qvm-prefs", "--default", control, "virt_mode"])
    stock_control(col)
    col.run("default-kernel-after", ["qubes-prefs", "default-kernel"])


def s12(col: Collector) -> None:
    for stage in ("baseline", "final"):
        cfg = col.cfg["stages"][stage]
        (col.private / stage).mkdir(parents=True, exist_ok=True)
        rev = col.run(f"{stage}/project-rev", ["git", "-C", cfg["project"], "rev-parse", "HEAD"],
                      where="build-host").stdout.decode().strip()
        (col.private / stage / "trees.json").write_text(json.dumps({"project": rev}) + "\n")
        col.run(f"{stage}/suite-inputs", ["git", "-C", cfg["project"], "ls-tree", "-r", rev, "--", *regress.input_roots()],
                where="build-host")
        for item in regress.ITEMS:
            try:
                argv = [a.format(**cfg) for a in item.argv]
            except KeyError as missing:
                col._record(f"{stage}/{item.name}", list(item.argv), item.where, None, b"", b"", now(), now(),
                            error=f"the context configures no {missing} for this stage")
                continue
            col.run(f"{stage}/{item.name}", argv, where=item.where, cwd=str(Path(cfg["project"]) / item.cwd))
