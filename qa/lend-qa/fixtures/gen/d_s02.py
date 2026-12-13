"""S02 positive set: who gets a virtio GPU. Two device roles (app, disp-own) and five roles without. And round 4's
S02 negatives (negatives()).

Hand-chosen: qube names, UUIDs, domain IDs, PIDs, times, the guest kernel lines. Formats: d_formats
(the xenstore keys and values are those of the project's published xen-native run; the virtio_gpu
lines are linux-master's DRM_INFO strings; guest-inventory's lines come from qa/qubes/guest-inventory).
Every record has the command collect runs for it (lendqa/collectors/host.py s02), setup records included, and each
role the SHA-256 of qa/qubes/guest-inventory as collect pipes it (R6-A4; the project's file at d5ebc231).
"""
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from casedir import ARBITRARY_REAL_BASE_NS, CaseDir, changed_files_except_negative_json, make_negative
from d_common import (DEFAULT_KERNEL, GUEST_KERNEL, MS, PRIVCMD_PARAMS_CMD, RENDER_NODE, S, SHM_SIZE, UUID, edit_json,
                      fresh, guest_cmdline, privcmd_params, services, socket_dirs, socket_path, stock_control)
import d_formats as fmt
from d_negatives import replace_once

FLAGS = {"app": "gpu-a", "control": "gpu-off", "disp_copy": True, "clone": True, "restart": True}
ARGV = ["lend-qa", "S02", "collect", "--app", "gpu-a", "--control", "gpu-off", "--disp-copy", "--clone",
        "--restart"]
EXPECT = {"shm_size": SHM_SIZE}
#: the case's section of the context file, which collect copies to private/context.json
CONTEXT = {"dvm_template": "gpu-dvm", "disp_copy_name": "disp4183", "clone_name": "gpu-a-clone",
           "disp_own_name": "disp7402", "stock_vm": "stock-a", "expect": EXPECT}
APP_TEMPLATE = "fedora-42-xfce"
OWN = "own"
#: role, qube, virt_mode, virtio-gpu value (OWN: native: + the qube's own UUID), device expected, XID
ROLES = [
    ("app", "gpu-a", "pvh", OWN, True, 12),
    ("control", "gpu-off", "pvh", None, False, 13),
    ("disp-copy", "disp4183", "pvh", "native:" + UUID["gpu-dvm"], False, 14),
    ("clone", "gpu-a-clone", "pvh", "native:" + UUID["gpu-a"], False, 15),
    ("disp-own", "disp7402", "pvh", OWN, True, 16),
    ("revoked", "gpu-a", "pvh", None, False, 17),
    ("unsupported", "gpu-off", "hvm", OWN, False, 19),
]
FEATURES_CMD = "cat /sys/kernel/debug/dri/*/virtio-gpu-features"
#: the order in which collect names a qube's units in its list-units query: qubesd's start order (lendqa SERVICES,
#: live-pre r6 S02); list-units prints them sorted by name, as services() lists them
QUERY_ORDER = ("filter", "renderer", "frontend")
#: sha256sum qa/qubes/guest-inventory of the project at d5ebc231 (unchanged since)
GUEST_INVENTORY_SHA256 = "4722706b5129e080a1fd102f146b3bc0e1074cd52616e2ea065c9f744c4c5460"
_DISPVM = ["qvm-create", "--class", "DispVM", "--template", CONTEXT["dvm_template"], "--label", "red"]
#: collect's setup records in its order: name, command, stdout and start in seconds, each before the role it prepares
#: starts (role i of ROLES at 1000 + 60 i seconds) and, --restart's unset, after the role before it ended
SETUP = [("uuid-gpu-a", ["qvm-prefs", "gpu-a", "uuid"], UUID["gpu-a"] + "\n", 992),
         ("opt-in-app", ["qvm-features", "gpu-a", "virtio-gpu", f"native:{UUID['gpu-a']}"], "", 994),
         ("create-dispvm", _DISPVM + [CONTEXT["disp_copy_name"]], "", 1100),
         ("clone", ["qvm-clone", "gpu-a", CONTEXT["clone_name"]], "", 1160),
         ("create-disp-own", _DISPVM + [CONTEXT["disp_own_name"]], "", 1220),
         ("uuid-disp7402", ["qvm-prefs", "disp7402", "uuid"], UUID["disp7402"] + "\n", 1225),
         ("opt-in-disp-own", ["qvm-features", "disp7402", "virtio-gpu", f"native:{UUID['disp7402']}"], "", 1226),
         ("unset-app", ["qvm-features", "--unset", "gpu-a", "virtio-gpu"], "", 1290),
         ("control-hvm", ["qvm-prefs", "gpu-off", "virt_mode", "hvm"], "", 1330),
         ("uuid-gpu-off", ["qvm-prefs", "gpu-off", "uuid"], UUID["gpu-off"] + "\n", 1335),
         ("opt-in-control", ["qvm-features", "gpu-off", "virtio-gpu", f"native:{UUID['gpu-off']}"], "", 1336),
         ("restore-control-feature", ["qvm-features", "--unset", "gpu-off", "virtio-gpu"], "", 1390),
         ("restore-control-mode", ["qvm-prefs", "--default", "gpu-off", "virt_mode"], "", 1391)]
#: every subject runs the guest kernel (the HVM one as a dom0-provided kernel), so the only difference
#: between device and control subjects is the opt-in


def subject(cd: CaseDir, index: int, role: str, vm: str, mode: str, value, device: bool, xid: int) -> None:
    uuid = UUID[vm]
    cmdline = guest_cmdline(uuid)
    feature = None if value is None else "native:" + uuid if value == OWN else value
    t = (1000 + 60 * index) * S
    p = f"{role}/"
    cd.file(p + "subject.json", json.dumps({"role": role, "vm": vm}) + "\n")

    def run(obs, argv, stdout="", rc=0, stderr="", where="dom0", dt=300 * MS, at=None):
        start = t + at if at is not None else None
        cd.cmd(p + obs, argv, where, rc, stdout, stderr, start, start + dt)

    run("uuid", ["qvm-prefs", vm, "uuid"], uuid + "\n", at=0)
    run("virt-mode", ["qvm-prefs", vm, "virt_mode"], mode + "\n", at=300 * MS)
    run("feature", ["qvm-features", vm, "virtio-gpu"], "" if feature is None else feature + "\n",
        rc=1 if feature is None else 0, at=600 * MS)
    disposable = role in ("disp-copy", "disp-own")
    template = CONTEXT["dvm_template"] if disposable else APP_TEMPLATE
    run("klass", ["qvm-prefs", vm, "klass"], ("DispVM" if disposable else "AppVM") + "\n", at=900 * MS, dt=20 * MS)
    run("template", ["qvm-prefs", vm, "template"], template + "\n", at=925 * MS, dt=20 * MS)
    if role == "disp-copy":
        run("template-uuid", ["qvm-prefs", template, "uuid"], UUID[template] + "\n", at=950 * MS, dt=20 * MS)
        run("template-feature", ["qvm-features", template, "virtio-gpu"], f"native:{UUID[template]}\n",
            at=975 * MS, dt=20 * MS)
    run("start", ["qvm-start", "--skip-if-running", vm], at=1 * S, dt=6500 * MS)
    run("xid", ["xl", "domid", vm], f"{xid}\n", at=8 * S, dt=20 * MS)
    run("dumpxml", ["virsh", "-c", "xen:///system", "dumpxml", vm],
        fmt.dumpxml(vm, uuid, xid, mode, GUEST_KERNEL, cmdline, device, 3 + index), at=8200 * MS, dt=90 * MS)
    be, fe = f"/local/domain/0/backend/virtio/{xid}", f"/local/domain/{xid}/device/virtio-mmio"
    if device:
        run("xenstore-be", ["xenstore-ls", "-f", be], fmt.xenstore_ls(fmt.virtio_backend(xid, fe + "/0")),
            at=8500 * MS, dt=15 * MS)
        run("xenstore-fe", ["xenstore-ls", "-f", fe], fmt.xenstore_ls(fmt.virtio_frontend(xid, 9)),
            at=8600 * MS, dt=15 * MS)
    else:
        run("xenstore-be", ["xenstore-ls", "-f", be], rc=1, stderr=fmt.xenstore_ls_absent(be), at=8500 * MS, dt=15 * MS)
        run("xenstore-fe", ["xenstore-ls", "-f", fe], rc=1, stderr=fmt.xenstore_ls_absent(fe), at=8600 * MS, dt=15 * MS)
    # MainPID and start time after qvm-start's t0, per kind: qubesd starts the filter, then the server, then the frontend
    started = {"filter": (4705 + 10 * index, 2 * S + 801_336_000), "renderer": (4711 + 10 * index, 3 * S + 102_455_000),
               "frontend": (4719 + 10 * index, 3 * S + 607_118_000)}
    units = [(name, desc, *started[kind]) for name, kind, desc in services(xid)]
    rows = [(name, "loaded", "active", "running", desc) for name, desc, _, _ in units] if device else []
    queried = [name for kind in QUERY_ORDER for name, k, _ in services(xid) if k == kind]
    run("units", ["systemctl", "list-units", "--all", "--plain", "--no-legend", "--full", *queried],
        fmt.list_units(rows), at=9 * S, dt=40 * MS)
    if device:
        for n, (name, _, pid, started) in enumerate(units):
            run(f"unit-{n}", ["systemctl", "show", "-p", "Id,ActiveState,SubState,MainPID,ExecMainStartTimestampMonotonic",
                              name],
                fmt.systemctl_show({"Id": name, "ActiveState": "active", "SubState": "running", "MainPID": pid,
                                    "ExecMainStartTimestampMonotonic": (t + started) // 1000}),
                at=9100 * MS + n * 100 * MS, dt=30 * MS)
    dirs = socket_dirs(xid)
    if device:
        run("sockets", ["find", *dirs, "-type", "s"], socket_path(xid) + "\n" + dirs[1] + "/sock\n", at=9400 * MS, dt=5 * MS)
    else:
        run("sockets", ["find", *dirs, "-type", "s"], rc=1,
            stderr="".join(f"find: '{d}': No such file or directory\n" for d in dirs), at=9400 * MS, dt=5 * MS)
    cd.file(p + "inventory.stdin.sha256", GUEST_INVENTORY_SHA256 + "\n")
    if device:
        run("inventory", ["qvm-run", "-p", "--no-gui", vm, "sh -s present"],
            f"virtio GPU devices: 1\nvirtio device: virtio0; driver: virtio_gpu; render node: {RENDER_NODE}\n",
            where=f"vm:{vm}", at=10 * S, dt=1200 * MS)
    else:
        run("inventory", ["qvm-run", "-p", "--no-gui", vm, "sh -s present"], "virtio GPU devices: 0\n", rc=1,
            stderr="expected exactly one virtio GPU\n", where=f"vm:{vm}", at=10 * S, dt=1200 * MS)
    extra = fmt.guest_dmesg_virtio_gpu(1.214406, True) if device else []
    run("dmesg", ["qvm-run", "-p", "--no-gui", "-u", "root", vm, "dmesg"], fmt.guest_dmesg(extra, cmdline),
        where=f"vm:{vm}", at=12 * S, dt=900 * MS)
    if device:
        run("features", ["qvm-run", "-p", "--no-gui", "-u", "root", vm, FEATURES_CMD], fmt.DEBUGFS_FEATURES,
            where=f"vm:{vm}", at=13 * S, dt=800 * MS)
    else:
        run("features", ["qvm-run", "-p", "--no-gui", "-u", "root", vm, FEATURES_CMD], rc=1,
            stderr="cat: '/sys/kernel/debug/dri/*/virtio-gpu-features': No such file or directory\n",
            where=f"vm:{vm}", at=13 * S, dt=800 * MS)
    run("cmdline", ["qvm-run", "-p", "--no-gui", vm, "cat /proc/cmdline"], cmdline + "\n", where=f"vm:{vm}",
        at=14 * S, dt=700 * MS)
    run("privcmd-params", ["qvm-run", "-p", "--no-gui", "-u", "root", vm, PRIVCMD_PARAMS_CMD], privcmd_params(),
        where=f"vm:{vm}", at=15 * S, dt=600 * MS)
    run("shutdown", ["qvm-shutdown", "--wait", vm], at=16 * S, dt=3200 * MS)


def build(fixtures: Path) -> Path:
    root = fresh(fixtures / "positive" / "S02" / "basic")
    cd = CaseDir(root, "S02", FLAGS, ARGV)
    cd.expect(EXPECT)
    cd.file("context.json", json.dumps(CONTEXT, indent=1) + "\n")
    cd.cmd("default-kernel-before", ["qubes-prefs", "default-kernel"], "dom0", 0, DEFAULT_KERNEL + "\n", "",
           990 * S, 990 * S + 280 * MS)
    for index, role in enumerate(ROLES):
        subject(cd, index, *role)
    for name, argv, stdout, at in SETUP:
        cd.cmd(f"setup/{name}", argv, "dom0", 0, stdout, "", at * S, at * S + 300 * MS)
    stock_control(cd, 1480 * S)
    cd.cmd("default-kernel-after", ["qubes-prefs", "default-kernel"], "dom0", 0, DEFAULT_KERNEL + "\n", "",
           1500 * S, 1500 * S + 280 * MS)
    find_utf8_positive(fixtures, root)
    return root


def find_utf8_positive(fixtures: Path, basic: Path) -> None:
    """basic as dom0's UTF-8 locale writes it: find quotes each absent socket tree with U+2018 and U+2019 (update r6)"""
    utf8 = fixtures / "positive" / "S02" / "find-utf8-quotes"
    if utf8.exists():
        shutil.rmtree(utf8)
    shutil.copytree(basic, utf8)
    edited = [f for f in sorted(utf8.glob("private/*/sockets.stderr")) if "find: '" in f.read_text()]
    for f in edited:
        f.write_text(fmt.find_utf8(f.read_text()))
    if len(edited) != 5:
        raise SystemExit(f"S02/find-utf8-quotes: {len(edited)} sockets records, not the five subjects without a device")


QUBESD_ERROR = "error: Got empty response from qubesd. See journalctl in dom0 for details.\n"


def changes(twin: Path, mutate) -> list[str]:
    """The files that mutate() changes in a copy of twin: a defect that several records of one role show"""
    with tempfile.TemporaryDirectory(prefix="lend-qa-gen-") as t:
        copy = Path(t) / "case"
        shutil.copytree(twin, copy)
        mutate(copy)
        return changed_files_except_negative_json(twin, copy)


def refile(d: Path, src: str, dst: str) -> None:
    """Role src's records filed under role dst, its subject.json naming dst with src's qube"""
    for f in (d / "private" / src).iterdir():
        shutil.copyfile(f, d / "private" / dst / f.name)
    vm = json.loads((d / "private" / src / "subject.json").read_text())["vm"]
    (d / "private" / dst / "subject.json").write_text(json.dumps({"role": dst, "vm": vm}) + "\n")


def renumber(d: Path, role: str, old: int, new: str | int, xid_argv: list[str] | None = None) -> None:
    """The role's XID read as `new`, and its XenStore, unit and socket queries (and domain XML) made with it"""
    r = d / "private" / role
    (r / "xid.stdout").write_text(f"{new}\n")
    if xid_argv:
        edit_json(r / "xid.cmd.json", lambda rec: rec.update(argv=xid_argv))
    for name in ("xenstore-be.cmd.json", "xenstore-be.stderr", "xenstore-fe.cmd.json", "xenstore-fe.stderr",
                 "units.cmd.json", "sockets.cmd.json", "sockets.stderr"):
        (r / name).write_text((r / name).read_text().replace(f"/{old}", f"/{new}").replace(f"@{old}.", f"@{new}."))
    if not xid_argv:   # a running domain's XML carries its XID
        replace_once(r / "dumpxml.stdout", f"id='{old}'", f"id='{new}'")


def params_unread(d: Path) -> None:
    """Every privcmd-params record, the stock control's included, a failed grep with no parameter"""
    for subject in ("stock", *(role for role, *_ in ROLES)):
        rec = d / "private" / subject / "privcmd-params"
        edit_json(rec.with_name("privcmd-params.cmd.json"), lambda r: r.update(rc=2))
        rec.with_name("privcmd-params.stdout").write_text("")
        rec.with_name("privcmd-params.stderr").write_text(f"grep: {PRIVCMD_PARAMS_CMD.split()[-1]}: No such file or directory\n")


def rename(d: Path, role: str, old: str, new: str) -> None:
    """The role's records are those of qube `new` (name and UUID), which the context also names for the role"""
    for f in (d / "private" / role).iterdir():
        f.write_text(f.read_text().replace(old, new).replace(UUID[old], UUID[new]))
    replace_once(d / "private/context.json", f'"disp_own_name": "{old}"', f'"disp_own_name": "{new}"')


def negatives(fixtures: Path) -> list[Path]:
    """Round 4 (review F8 and the sweep): copies of basic, each with one defect that round 3b accepts"""
    twin = fixtures / "positive" / "S02" / "basic"

    def neg(defect, description, must_fail, mutate, files=None):
        return make_negative(fixtures, "S02", "basic", defect, description, must_fail, mutate, files)

    def spread(defect, description, must_fail, mutate):
        return neg(defect, description, must_fail, mutate, changes(twin, mutate))

    def control(name: str, text: str):
        return lambda d: (d / "private/control" / name).write_text(text)

    unset_early = {"t0_mono_ns": 999 * S, "t1_mono_ns": 999 * S + 300 * MS, "t0_real_ns": ARBITRARY_REAL_BASE_NS + 999 * S,
                   "t1_real_ns": ARBITRARY_REAL_BASE_NS + 999 * S + 300 * MS}
    unread = {"rc": 1}
    at = lambda t0, dt: {"t0_mono_ns": t0, "t1_mono_ns": t0 + dt, "t0_real_ns": ARBITRARY_REAL_BASE_NS + t0,
                         "t1_real_ns": ARBITRARY_REAL_BASE_NS + t0 + dt}
    echo = ["qvm-run", "-p", "--no-gui", "gpu-off", "echo 'virtio GPU devices: 0'"]
    other_script = hashlib.sha256(b"echo 'virtio GPU devices: 0'\n").hexdigest() + "\n"
    in_app = ["qvm-run", "-p", "--no-gui", "-u", "root", "gpu-a", PRIVCMD_PARAMS_CMD]
    # R5 D3 (qa round 6): a record with collect's command and host, exit 0, taken before its role's uuid record, outside
    # the role's span; klass is a dom0 record of a stopped qube's prefs, so no running-window rule applies to it
    disp_uuid_t0 = json.loads((twin / "private/disp-copy/uuid.cmd.json").read_text())["t0_mono_ns"]

    def listed_twice(d: Path) -> None:
        """R5 D3 (qa round 6): the app's unit listing prints its frontend unit's line twice, and collect's unit-3
        record shows that unit again, 50 ms after unit-2 and before the socket search"""
        r = d / "private/app"
        lines = (r / "units.stdout").read_text().splitlines(keepends=True)
        (r / "units.stdout").write_text("".join(lines + lines[-1:]))
        for part in ("stdout", "stderr"):
            shutil.copyfile(r / f"unit-2.{part}", r / f"unit-3.{part}")
        rec = json.loads((r / "unit-2.cmd.json").read_text())
        for key in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns"):
            rec[key] += 50 * MS
        (r / "unit-3.cmd.json").write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")

    def other_unit_listed(d: Path) -> None:
        """R6-R100 (review 5l F3): the app's listing names another domain's frontend unit in place of its own, at the
        right count; collect's unit-2 record queries that name, and its output still shows the app's frontend, active"""
        r = d / "private/app"
        own, other = "xen-vhost-frontend@12.service", "xen-vhost-frontend@21.service"
        replace_once(r / "units.stdout", own, other)
        edit_json(r / "unit-2.cmd.json", lambda rec: rec.update(argv=[other if a == own else a for a in rec["argv"]]))

    def stock_is_control(d: Path) -> None:
        """R5 D3 (qa round 6): the run's stock control is the control qube gpu-off, which collect starts again after
        the control's own records: the stock records read its kernel, /proc/cmdline and xen_privcmd parameters"""
        p = d / "private"
        edit_json(p / "context.json", lambda c: c.update(stock_vm="gpu-off"))
        for name in ("kernel", "start", "cmdline", "privcmd-params", "shutdown"):
            edit_json(p / f"stock/{name}.cmd.json", lambda r: r.update(
                argv=["gpu-off" if a == "stock-a" else a for a in r["argv"]],
                where="vm:gpu-off" if r["where"] == "vm:stock-a" else r["where"]))
        shutil.copyfile(p / "control/cmdline.stdout", p / "stock/cmdline.stdout")
    return [
        neg("disp-klass-outside-span", "disp-copy's klass record (qvm-prefs klass in dom0, exit 0) was taken 2 s before "
            "the role's uuid record, outside its span", ["disp-copy-identity"],
            lambda d: edit_json(d / "private/disp-copy/klass.cmd.json", lambda r: r.update(at(disp_uuid_t0 - 2 * S, 20 * MS)))),
        # R6-A4 (review F4): records that are not collect's own, or not of the qube while it ran
        neg("control-inventory-echo", "the control's inventory record ran `echo 'virtio GPU devices: 0'` in the qube, "
            "not the guest inventory (exit 0, the same line)", ["control-identity", "control-no-device"],
            lambda d: (edit_json(d / "private/control/inventory.cmd.json", lambda r: r.update(argv=echo, rc=0)),
                       control("inventory.stderr", "")(d)),
            ["private/control/inventory.cmd.json", "private/control/inventory.stderr"]),
        neg("control-feature-false", "the control's feature record ran `false gpu-off` (exit 1, silent), not qvm-features",
            ["control-feature", "control-identity"],
            lambda d: edit_json(d / "private/control/feature.cmd.json", lambda r: r.update(argv=["false", "gpu-off"]))),
        neg("inventory-other-script", "the control's inventory piped another script than the guest inventory",
            ["control-no-device"], control("inventory.stdin.sha256", other_script)),
        neg("sockets-before-start", "the control's socket search ran before its qvm-start ended", ["control-no-sockets"],
            lambda d: edit_json(d / "private/control/sockets.cmd.json", lambda r: r.update(at(1060 * S + 950 * MS, 5 * MS)))),
        neg("unsupported-pvh-domain", "the unsupported records' domain XML is a PVH domain's: the HVM configuration "
            "never started", ["unsupported-hvm-started"],
            lambda d: replace_once(d / "private/unsupported/dumpxml.stdout", "<type arch='x86_64' machine='xenfv'>hvm</type>",
                                   "<type arch='x86_64' machine='xenpvh'>xenpvh</type>")),
        neg("stock-privcmd-in-app", "the stock control's privcmd-params record read the app qube gpu-a's parameters",
            ["no-added-privcmd-relaxation"],
            lambda d: edit_json(d / "private/stock/privcmd-params.cmd.json",
                                lambda r: r.update(argv=in_app, where="vm:gpu-a"))),
        neg("default-kernel-other-command", "the first default-kernel record ran qvm-prefs stock-a kernel (the same "
            "kernel), not qubes-prefs default-kernel", ["default-kernel-unchanged"],
            lambda d: edit_json(d / "private/default-kernel-before.cmd.json",
                                lambda r: r.update(argv=["qvm-prefs", "stock-a", "kernel"]))),
        neg("default-kernel-read-late", "the first default-kernel record was taken after S02's last change, just before "
            "the second", ["default-kernel-unchanged"],
            lambda d: edit_json(d / "private/default-kernel-before.cmd.json", lambda r: r.update(at(1499 * S, 280 * MS)))),
        neg("opt-in-app-failed", "collect's opt-in of the app (qvm-features gpu-a virtio-gpu native:<uuid>), the first "
            "change the default-kernel reads bracket, exited 1", ["default-kernel-unchanged"],
            lambda d: edit_json(d / "private/setup/opt-in-app.cmd.json", lambda r: r.update(rc=1))),
        neg("restore-control-mode-read", "the last change the default-kernel reads bracket read the control's "
            "virt_mode (qvm-prefs gpu-off virt_mode) instead of restoring its default", ["default-kernel-unchanged"],
            lambda d: edit_json(d / "private/setup/restore-control-mode.cmd.json",
                                lambda r: r.update(argv=["qvm-prefs", "gpu-off", "virt_mode"]))),
        spread("revoked-is-control", "control's records filed under revoked/: a qube never opted in stands for the app "
               "after its revocation", ["revoked-identity"], lambda d: refile(d, "control", "revoked")),
        spread("control-halted", "the control qube was halted: its XID read -1 (xl domid gpu-off printed -1), and the "
               "unit, socket and XenStore queries of XID -1 found nothing",
               ["control-no-units", "control-no-sockets", "control-no-window-keys"],
               lambda d: renumber(d, "control", 13, -1)),
        spread("app-unit-listed-twice", "the app's unit listing prints its frontend unit twice, which collect's unit-3 "
               "record shows again: four listed units for three names", ["app-units-automatic"], listed_twice),
        spread("app-unit-wrong-id", "the app's unit listing names xen-vhost-frontend@21.service, another domain's "
               "frontend, in place of its own: three units, one of them the wrong Id; collect's unit-2 record queries "
               "that name and shows the app's frontend active (R6-R100, review 5l F3)", ["app-units-automatic"],
               other_unit_listed),
        spread("control-xid-dom0", "xl domid gpu-off printed 0, dom0's domain ID, and the unit, socket and XenStore "
               "queries of XID 0 found nothing (R6-R100, review 5l F3)",
               ["control-no-units", "control-no-sockets", "control-no-window-keys"],
               lambda d: renumber(d, "control", 13, 0)),
        spread("subject-cmdline-from-stock", "the run named the control qube gpu-off as its stock control: the stock "
               "records read gpu-off's kernel, /proc/cmdline and xen_privcmd parameters, so the control's (and the "
               "unsupported role's) /proc/cmdline was read in the stock control", ["no-added-privcmd-relaxation"],
               stock_is_control),
        neg("clone-feature-of-app", "the clone's feature record read the app's (qvm-features gpu-a virtio-gpu)",
            ["clone-identity"], lambda d: edit_json(d / "private/clone/feature.cmd.json",
                                                    lambda r: r.update(argv=["qvm-features", "gpu-a", "virtio-gpu"]))),
        spread("revoked-not-restarted", "the revoked records come from the app's own domain (XID 12): the app was not "
               "restarted after the unset", ["revoked-restarted"], lambda d: renumber(d, "revoked", 17, 12)),
        neg("revoked-unset-first", "the feature was unset before the app's opt-in and device were recorded: nothing "
            "shows the GPU before the revocation", ["revoked-had-gpu"],
            lambda d: edit_json(d / "private/setup/unset-app.cmd.json", lambda r: r.update(unset_early))),
        neg("disp-copy-appvm", "the disp-copy qube is an AppVM with a native: value, not a DispVM",
            ["disp-copy-identity"], lambda d: (d / "private/disp-copy/klass.stdout").write_text("AppVM\n")),
        neg("disp-copy-other-value", "the disp-copy qube's value names the control's UUID, not its template's",
            ["disp-copy-feature"], lambda d: (d / "private/disp-copy/feature.stdout").write_text(f"native:{UUID['gpu-off']}\n")),
        neg("clone-other-value", "the clone's value names the disposable template's UUID, not the app's",
            ["clone-feature"], lambda d: (d / "private/clone/feature.stdout").write_text(f"native:{UUID['gpu-dvm']}\n")),
        spread("disp-own-is-disp-copy", "disp-own is the disp-copy qube disp4183, later opted in by its own UUID; the "
               "context names it for both roles", ["distinct-qubes"], lambda d: rename(d, "disp-own", "disp7402", "disp4183")),
        neg("control-units-failed", "the control's unit listing failed (systemctl exit 1) and printed no unit",
            ["control-no-units"],
            lambda d: (edit_json(d / "private/control/units.cmd.json", lambda r: r.update(unread)),
                       control("units.stderr", "Failed to connect to bus: No such file or directory\n")(d)),
            ["private/control/units.cmd.json", "private/control/units.stderr"]),
        neg("control-sockets-denied", "the control's socket search was denied both trees (find exit 1)",
            ["control-no-sockets"], control("sockets.stderr", "find: '/run/qubes-virtgpu/13': Permission denied\n"
                                                               "find: '/run/qubes-virtgpu-xs/13': Permission denied\n")),
        neg("control-xenstore-denied", "the control's XenStore listing was denied (exit 1), not absent",
            ["control-no-window-keys"], control("xenstore-be.stderr", "xenstore-ls: xs_directory "
                                                "(/local/domain/0/backend/virtio/13): Permission denied\n")),
        neg("control-feature-error", "reading the control's feature failed (qubesd gave no answer), so it printed nothing",
            ["control-feature"], control("feature.stderr", "qvm-features: " + QUBESD_ERROR)),
        spread("privcmd-params-unread", "no qube's xen_privcmd parameters could be read (grep exit 2 in every qube, the "
               "stock control's included), so all compare equal", ["no-added-privcmd-relaxation"], params_unread),
        spread("default-kernel-unread", "both reads of the default kernel failed (exit 1) and printed nothing",
               ["default-kernel-unchanged"],
               lambda d: [(edit_json(d / f"private/default-kernel-{w}.cmd.json", lambda r: r.update(unread)),
                           (d / f"private/default-kernel-{w}.stdout").write_text(""),
                           (d / f"private/default-kernel-{w}.stderr").write_text("qubes-prefs: " + QUBESD_ERROR))
                          for w in ("before", "after")]),
        # round 5: an empty domain XML fails app-video-xml by name instead of stopping the verifier
        neg("app-dumpxml-empty", "the app's dumpxml printed nothing", ["app-video-xml"],
            lambda d: (d / "private/app/dumpxml.stdout").write_text("")),
        neg("disp-copy-klass-failed", "qvm-prefs disp4183 klass exited 1 (its output kept): the DispVM's class was not "
            "read", ["disp-copy-identity"],
            lambda d: edit_json(d / "private/disp-copy/klass.cmd.json", lambda r: r.update(rc=1))),
        # update r6's live run: find quotes with U+2018 and U+2019 in dom0's UTF-8 locale; an error other than an
        # absent tree still means the query failed
        make_negative(fixtures, "S02", "find-utf8-quotes", "find-utf8-permission-denied", "the control qube's "
                      "socket query hit a permission error, quoted as dom0's UTF-8 locale quotes it", ["control-no-sockets"],
                      lambda d: first_line_error(d / "private/control/sockets.stderr", "Permission denied")),
    ]


def first_line_error(path: Path, error: str) -> None:
    """The record's first find line reports error instead of the tree's absence"""
    lines = path.read_text().splitlines(keepends=True)
    if not lines[0].endswith(": No such file or directory\n"):
        raise SystemExit(f"{path}: first line {lines[0]!r} is no absent-tree line")
    lines[0] = lines[0].replace(": No such file or directory\n", f": {error}\n")
    path.write_text("".join(lines))
