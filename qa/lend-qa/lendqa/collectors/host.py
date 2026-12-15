from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from .. import regress
from ..cases.s01 import (BOOT_ID_PATH, CANDIDATE_PACKAGES, DMSETUP, DNF_HISTORY_INFO, DNF_HISTORY_LIST, FINDMNT, HYPERVISOR,
                         LSBLK, QUBES, RPM_QUERY, RPM_RSA_QUERY, STOCK_PACKAGES, SWAPS, history_ids)
from ..cases.s02 import (DEFAULT_KERNEL_QUERY, DOM0_COMMANDS, QUBE_COMMANDS, SERVICES, SOCKET_DIRS, UNIT_LISTING,
                         UNIT_SHOW)
from ..collect import Collector, now
from ..common import PRIVCMD_PARAMS_CMD
from .lab import open_range, probe, probe_only, window_free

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
    if stage == "stock":   # stock Qubes has no window lender unit; the live run reuses live-a's stock records
        probe_window(col, s)
        return
    # R6-A1: the opted-in probe qube's window lender unit opens the window's lend session when the qube starts, and the
    # probe's OPEN would get EEXIST. As in S05-S10 (diag5 L1), the unit is a no-op while the probe runs, collect stops
    # before the session if anything holds a lend session, and the probe qube is shut down before the drop-in goes.
    with probe_only(col, prefix=s(""), qubes=(col.cfg["probe_qube"],)):
        probe_window(col, s, free=True)


def probe_window(col: Collector, s, free: bool = False) -> None:
    """The probe qube's window and the probe's RESTRICT and OPEN of it (decision 2); `free`: right before the session,
    the lend-session holders in dom0 (window_free), and collect stops if there is any"""
    col.run(s("probe-start"), ["qvm-start", "--skip-if-running", col.cfg["probe_qube"]])
    target = open_range(col, s("probe-window"), col.cfg["probe_qube"])
    if target is None:   # no XID: verify fails stage-window on the probe-window-xid record
        return
    xid, first_gfn, nr = target
    if free:
        window_free(col, s("probe"))
    p = probe(col, s("probe"))
    p.command(f"restrict {xid}", "RESTRICT")
    p.command(f"open {xid} {first_gfn:#x} {nr}", "OPEN")
    p.close()


def stdout_text(proc) -> str:
    """A command's stdout as text; "" when it timed out, since Collector.run then returns None (R6-R23)"""
    return proc.stdout.decode() if proc is not None else ""


def gpu_unblocked(col: Collector, qubes, prefix: str = "") -> None:
    """r10 (COMPAT H2): before a GPU case changes anything, no qube it gives the GPU is blocked from it. The GPU
    server unit's stop hook sets a qube's gpu-blocked feature when the server ends abnormally (a crash, a kill, a hang),
    and the qube then starts without a GPU until dom0 clears it. <prefix>preflight/gpu-blocked-<qube> (`qvm-features
    <qube> gpu-blocked`) shows the qube unblocked in two answers only: exit 1 with nothing printed (no such feature) or
    exit 0 with an empty value (cleared with gpu-blocked ''). A set value stops collect, and so does any other answer,
    printed (review 3 F3): no answer (a timeout), another exit status, or anything on stderr, where qvm-features reports
    qubesd's errors (`qvm-features: error: ...`, exit 1)."""
    for vm in qubes:
        shown = col.run(f"{prefix}preflight/gpu-blocked-{vm}", ["qvm-features", vm, "gpu-blocked"])
        if shown is None:
            raise SystemExit(f"lend-qa {col.case}: qvm-features {vm} gpu-blocked did not run to its end")
        value, err = shown.stdout.decode(errors="replace").strip(), shown.stderr.decode(errors="replace").strip()
        unset = shown.returncode == 1 and not value and not err
        if not unset and (shown.returncode != 0 or err):
            raise SystemExit(f"lend-qa {col.case}: qvm-features {vm} gpu-blocked failed (exit {shown.returncode}): "
                             f"{err or value or 'nothing printed'}")
        if value:
            raise SystemExit(f"lend-qa {col.case}: {vm} is blocked from the GPU ({value}); clear it with qvm-features "
                             f"{vm} gpu-blocked ''")


def stock_control(col: Collector) -> None:
    """D10: the privcmd-related kernel options of a qube that runs Qubes' VM kernel, for comparison. R6-R23: the qube is
    shut down again whatever its reads do"""
    vm = col.cfg["stock_vm"]
    col.run("stock/default-kernel", ["qubes-prefs", "default-kernel"])
    col.run("stock/kernel", ["qvm-prefs", vm, "kernel"])
    col.run("stock/start", ["qvm-start", "--skip-if-running", vm])
    try:
        col.vm("stock/cmdline", vm, "cat /proc/cmdline")
        col.vm("stock/privcmd-params", vm, PRIVCMD_PARAMS_CMD, user="root")
    finally:
        col.run("stock/shutdown", ["qvm-shutdown", "--wait", vm])


def restore_control(col: Collector, control: str) -> None:
    """S02: the control qube without the opt-in and with its default virt_mode again; R6-R23: also when its
    unsupported-mode inventory failed"""
    col.run("setup/restore-control-feature", ["qvm-features", "--unset", control, "virtio-gpu"])
    col.run("setup/restore-control-mode", ["qvm-prefs", "--default", control, "virt_mode"])


def s02(col: Collector) -> None:
    """Every record with the command S02's verifier binds it to (cases/s02.py: DOM0_COMMANDS, UNIT_LISTING, UNIT_SHOW,
    QUBE_COMMANDS, DEFAULT_KERNEL_QUERY)"""
    cfg, f = col.cfg, col.flags
    col.run("default-kernel-before", list(DEFAULT_KERNEL_QUERY))

    def inventory(role: str, vm: str) -> None:
        def r(obs: str, **values: str):
            return col.run(f"{role}/{obs}", [a.format(vm=vm, **values) for a in DOM0_COMMANDS[obs]])

        def q(obs: str, stdin: bytes | None = None):
            user, command = QUBE_COMMANDS[obs]
            return col.vm(f"{role}/{obs}", vm, command, user=user, stdin=stdin)
        (col.private / role).mkdir(parents=True, exist_ok=True)
        (col.private / role / "subject.json").write_text(json.dumps({"role": role, "vm": vm}) + "\n")
        r("uuid")
        r("virt-mode")
        r("feature")
        r("klass")
        template = stdout_text(r("template")).strip()
        if role == "disp-copy":   # the value it should have copied: its template's own opt-in
            r("template-uuid", template=template)
            r("template-feature", template=template)
        r("start")
        try:   # R6-R2: a step that raises still shuts the qube down, which stops the dom0 units its start brought up
            xid = stdout_text(r("xid")).strip() or "none"
            r("dumpxml")
            r("xenstore-be", xid=xid)
            r("xenstore-fe", xid=xid)
            names = [template.format(xid=xid) for _, template in SERVICES]
            units = stdout_text(col.run(f"{role}/units", [*UNIT_LISTING, *names]))
            for n, line in enumerate(l for l in units.splitlines() if l.strip()):
                col.run(f"{role}/unit-{n}", [*UNIT_SHOW, line.split()[0]])
            col.run(f"{role}/sockets",
                    ["find"] + [template.format(xid=xid) for template in SOCKET_DIRS] + ["-type", "s"])
            script = Path(col.tool("guest_inventory")).read_bytes()
            (col.private / role / "inventory.stdin.sha256").write_text(hashlib.sha256(script).hexdigest() + "\n")
            q("inventory", stdin=script)
            q("dmesg")
            q("features")
            q("cmdline")
            q("privcmd-params")
        finally:
            r("shutdown")

    app, control = f["app"], f["control"]
    gpu_unblocked(col, [app])
    uuid = lambda vm: stdout_text(col.run(f"setup/uuid-{vm}", ["qvm-prefs", vm, "uuid"])).strip().lower()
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
    try:   # R6-R23: whatever the opt-in or the inventory does, the control qube gets its mode back and loses the opt-in
        col.run("setup/opt-in-control", ["qvm-features", control, "virtio-gpu", f"native:{uuid(control)}"])
        inventory("unsupported", control)
    finally:
        restore_control(col, control)
    stock_control(col)
    col.run("default-kernel-after", list(DEFAULT_KERNEL_QUERY))


def s12(col: Collector) -> None:
    try:
        roots = regress.input_roots(col.cfg)
    except ValueError as exc:
        raise SystemExit(f"lend-qa S12: {exc}") from exc
    for stage in ("baseline", "final"):
        cfg = col.cfg["stages"][stage]
        (col.private / stage).mkdir(parents=True, exist_ok=True)
        rev = col.run(f"{stage}/project-rev", ["git", "-C", cfg["project"], "rev-parse", "HEAD"],
                      where="build-host").stdout.decode().strip()
        (col.private / stage / "trees.json").write_text(json.dumps({"project": rev}) + "\n")
        col.run(f"{stage}/suite-inputs", ["git", "-C", cfg["project"], "ls-tree", "-r", rev, "--", *roots],
                where="build-host")
        for item in regress.ITEMS:
            try:
                argv = [a.format(**cfg) for a in item.argv]
            except KeyError as missing:
                col._record(f"{stage}/{item.name}", list(item.argv), item.where, None, b"", b"", now(), now(),
                            error=f"the context configures no {missing} for this stage")
                continue
            col.run(f"{stage}/{item.name}", argv, where=item.where, cwd=str(Path(cfg["project"]) / item.cwd))
