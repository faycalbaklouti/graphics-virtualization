"""S02: per-qube policy; explicit opt-ins get a device, copies and opt-outs get nothing."""
from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from types import SimpleNamespace

from ..common import (PRIVCMD_PARAMS_CMD, BoundRecords, find_missing, int_any, kv, no_added_privcmd_relaxation,
                      stock_record, xenstore)
from ..raw import Cmd, CaseData, Unbound, Unparseable
from ..verdict import Outcome, Report

DEVICE_ROLES = ("app", "disp-own")
NO_DEVICE_ROLES = ("control", "disp-copy", "clone", "revoked", "unsupported")
#: the flag (--app, --control) or the run's context key (private/context.json) that names each role's qube:
#: `revoked` is the app after --restart's unset and restart, `unsupported` the control qube in HVM mode
QUBE_KEY = {"app": "app", "control": "control", "disp-copy": "disp_copy_name", "clone": "clone_name",
            "disp-own": "disp_own_name", "revoked": "app", "unsupported": "control"}
SAME_QUBE = {"revoked": "app", "unsupported": "control"}
DISTINCT = ("app", "control", "disp-copy", "clone", "disp-own")
DISPVMS = ("disp-copy", "disp-own")
#: the records whose output is evidence only from a command that exited 0 (and every unit-<n>); the feature, XenStore,
#: unit, socket and inventory queries may report absence by their exit status, which the checks that read them judge
#: (feature_ok, no_window_keys, none_left, no_device), as no_added_privcmd_relaxation judges cmdline's
EXIT_ZERO = ("virt-mode", "klass", "template", "template-uuid", "template-feature", "start", "dumpxml", "shutdown")
#: and, for a role that must get the device, the queries whose success that device implies
DEVICE_EXIT_ZERO = ("xenstore-be", "xenstore-fe", "units", "sockets", "dmesg", "features")
IDENTITY_ONLY_COMMAND = ("identity judges which qube each record names (its command and host), not what the command "
                         "returned: every check that reads a record's output judges its exit status")
SAME_INVENTORY = ("every role's inventory pipes the same guest inventory, so another role's SHA-256 of it is the same "
                  "value; which role's inventory ran, its record's command and host bind (R6-A4)")
ABLATION_EXEMPT = {
    # a DispVM's klass and template are identity's own evidence (bound), so only its other records are exempt
    **{(f"{role}-identity", f"{role}/[!kt]*" if role in DISPVMS else f"{role}/*", "error"): IDENTITY_ONLY_COMMAND
       for role in DEVICE_ROLES + NO_DEVICE_ROLES},
    ("disp-copy-identity", "disp-copy/template-*", "error"): IDENTITY_ONLY_COMMAND,
    **{(check, "*/inventory.stdin.sha256", "other"): SAME_INVENTORY for check in (
        *(f"{role}-guest-device" for role in DEVICE_ROLES), *(f"{role}-no-device" for role in NO_DEVICE_ROLES),
        "revoked-had-gpu")}}
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
#: the qubes lane's services of the qube with domain ID {xid}, in qubesd's start order, and their socket trees
#: (qubes/HANDOFF.md, "Contract for the other lanes")
SERVICES = (("filter", "qubes-virtgpu-xenstore@{xid}.service"), ("renderer", "qubes-virtgpu-host@{xid}.service"),
            ("frontend", "xen-vhost-frontend@{xid}.service"))
SOCKET_DIRS = ("/run/qubes-virtgpu/{xid}", "/run/qubes-virtgpu-xs/{xid}")
SERVER_SOCKET = SOCKET_DIRS[0] + "/gpu.sock0"
#: R6-A4: collect's commands for a role's records (collectors/host.py s02), which bound() requires: in dom0 with {vm}
#: the role's qube, {template} its template and {xid} the XID it ran with (`none` when `xl domid` printed nothing);
#: `<UNIT_LISTING> <its units>`, `<UNIT_SHOW> <unit>` for each unit the listing showed and `find <its socket trees>
#: -type s`; and in the qube `qvm-run -p --no-gui [-u <user>] <vm> <command>` (QUBE_COMMANDS: user, command)
DOM0_COMMANDS = {"uuid": ("qvm-prefs", "{vm}", "uuid"), "virt-mode": ("qvm-prefs", "{vm}", "virt_mode"),
                 "feature": ("qvm-features", "{vm}", "virtio-gpu"), "klass": ("qvm-prefs", "{vm}", "klass"),
                 "template": ("qvm-prefs", "{vm}", "template"), "template-uuid": ("qvm-prefs", "{template}", "uuid"),
                 "template-feature": ("qvm-features", "{template}", "virtio-gpu"),
                 "start": ("qvm-start", "--skip-if-running", "{vm}"), "xid": ("xl", "domid", "{vm}"),
                 "dumpxml": ("virsh", "-c", "xen:///system", "dumpxml", "{vm}"),
                 "xenstore-be": ("xenstore-ls", "-f", "/local/domain/0/backend/virtio/{xid}"),
                 "xenstore-fe": ("xenstore-ls", "-f", "/local/domain/{xid}/device/virtio-mmio"),
                 "shutdown": ("qvm-shutdown", "--wait", "{vm}")}
UNIT_LISTING = ("systemctl", "list-units", "--all", "--plain", "--no-legend", "--full")
UNIT_SHOW = ("systemctl", "show", "-p", "Id,ActiveState,SubState,MainPID,ExecMainStartTimestampMonotonic")
QUBE_COMMANDS = {"inventory": (None, "sh -s present"), "dmesg": ("root", "dmesg"),
                 "features": ("root", "cat /sys/kernel/debug/dri/*/virtio-gpu-features"),
                 "cmdline": (None, "cat /proc/cmdline"), "privcmd-params": ("root", PRIVCMD_PARAMS_CMD)}
#: the records of the running qube, taken after its start and before its shutdown (R6-A4), and its unit-<n> records
RUNNING = ("xid", "dumpxml", "xenstore-be", "xenstore-fe", "units", "sockets", *QUBE_COMMANDS)
#: the script collect pipes into each role's `sh -s present` (the context's tools.guest_inventory); collect keeps its
#: SHA-256 as <role>/inventory.stdin.sha256 (R6-A4)
GUEST_INVENTORY = "qa/qubes/guest-inventory"
DEFAULT_KERNEL_QUERY = ("qubes-prefs", "default-kernel")


def qvm_run(vm: str, user: str | None, command: str) -> list[str]:
    """collect's command line for a command run in `vm` (collect.Collector.vm)"""
    return ["qvm-run", "-p", "--no-gui", *(["-u", user] if user else []), vm, command]


def guest_inventory() -> str:
    """R6-A4: the SHA-256 of the project's guest inventory (LEND_QA_PROJECT)"""
    from .s03 import project_root   # here, not at module level: s03 imports S02's SERVICES
    script = project_root() / GUEST_INVENTORY
    if not script.is_file():
        raise Unparseable(f"{script} not found (set LEND_QA_PROJECT to the project checkout)")
    return hashlib.sha256(script.read_bytes()).hexdigest()


def gpu_device_dir(entries: dict[str, str]) -> str | None:
    dirs = [p.rsplit("/", 1)[0] for p, v in entries.items() if p.endswith("/type") and v == "virtio,device16"]
    return dirs[0] if len(dirs) == 1 else None


def virtio_video(xml_text: str) -> bool:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise Unparseable(f"dumpxml: {exc}") from exc
    return any(m.get("type") == "virtio" for m in root.findall("./devices/video/model"))


def blob_video(xml_text: str) -> bool:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise Unparseable(f"dumpxml: {exc}") from exc
    return any(m.get("type") == "virtio" and m.get("blob") == "on" for m in root.findall("./devices/video/model"))


def count_lines(text: str) -> int:
    return sum(1 for line in text.splitlines() if line.strip())


def unit_names(xid: str) -> list[str]:
    return [template.format(xid=xid) for _, template in SERVICES]


def socket_dirs(xid: str) -> list[str]:
    return [template.format(xid=xid) for template in SOCKET_DIRS]


def queried(cmd: Cmd, wanted: list[str]) -> bool:
    """The record's command named every wanted unit or directory, so its empty output means none exists"""
    return set(wanted) <= set(cmd.argv)


def find_ran(cmd: Cmd, dirs: list[str]) -> bool:
    """find exited 0, or 1 with nothing on stderr but queried trees that do not exist"""
    lines = [line for line in cmd.err.splitlines() if line.strip()]
    absent = bool(lines) and all(line in find_missing(dirs) for line in lines)
    return cmd.rc == 0 or cmd.rc == 1 and absent


def verify(data: CaseData, rep: Report, flags: dict, expect: dict) -> None:
    def obs(role: str, name: str):
        return data.cmd(f"{role}/{name}")

    def span(role: str) -> tuple[int, int]:
        """When the role's records were taken: from its uuid record (exit 0, a UUID) to the shutdown of the qube that
        record names (`qvm-shutdown --wait <vm>` in dom0, exit 0)"""
        first = data.cmd(f"{role}/uuid")
        if first.rc != 0 or not UUID.fullmatch(first.out.strip().lower()):
            raise Unbound(f"{role}/uuid: {first.argv} exit {first.rc} printed {first.out.strip()!r}, no UUID")
        down = data.cmd(f"{role}/shutdown")
        if down.argv != ["qvm-shutdown", "--wait", qube(role)] or down.where != "dom0" or down.rc != 0:
            raise Unbound(f"{role}/shutdown: {down.argv} on {down.where} exit {down.rc}, not the shutdown of {qube(role)}")
        return first.t0, down.t1

    def wanted(role: str, name: str) -> tuple[list[str], str] | None:
        """R6-A4: the command and host collect records the role's record `name` with, from the role's bound records
        (its template, the XID it ran with, the units its listing showed); None for a record collect does not write"""
        vm = qube(role)
        if name in QUBE_COMMANDS:
            return qvm_run(vm, *QUBE_COMMANDS[name]), f"vm:{vm}"
        if name in ("template-uuid", "template-feature"):
            values = {"template": bound(role, "template").out.strip()}
        elif name in ("xenstore-be", "xenstore-fe", "units", "sockets"):
            values = {"xid": running_xid(role) or "none"}
        else:
            values = {}
        if name in DOM0_COMMANDS:
            return [a.format(vm=vm, **values) for a in DOM0_COMMANDS[name]], "dom0"
        if name == "units":
            return [*UNIT_LISTING, *unit_names(values["xid"])], "dom0"
        if name == "sockets":
            return ["find", *socket_dirs(values["xid"]), "-type", "s"], "dom0"
        n = re.fullmatch(r"unit-(\d+)", name)
        listed = [line.split()[0] for line in bound(role, "units").out.splitlines() if line.strip()] if n else []
        return ([*UNIT_SHOW, listed[int(n[1])]], "dom0") if n and int(n[1]) < len(listed) else None

    def bound(role: str, name: str) -> Cmd:
        """A record of the role bound to it (D2): collect's command and host for it (R6-A4, wanted), exit 0 where its
        output is evidence (EXIT_ZERO, unit-<n>, and for the roles that get the device DEVICE_EXIT_ZERO), the
        inventory's exit status its own verdict (0 or 1) and its script the project's guest inventory (R6-A4), taken
        among the role's records (span), and a record of the running qube after its start and before its shutdown
        (R6-A4, RUNNING). Which qube the role's records name, identity judges."""
        c = data.cmd(f"{role}/{name}")
        if (c.argv, c.where) != wanted(role, name):
            raise Unbound(f"{role}/{name}: {c.argv} on {c.where}, not collect's command for it")
        if (name in EXIT_ZERO or name.startswith("unit-") or role in DEVICE_ROLES and name in DEVICE_EXIT_ZERO) and c.rc != 0:
            raise Unbound(f"{role}/{name}: {c.argv} exit {c.rc}")
        if name == "inventory" and c.rc not in (0, 1):
            raise Unbound(f"{role}/inventory: exit {c.rc}, not the inventory's verdict")
        if name == "inventory" and data.text(f"{role}/inventory.stdin.sha256").strip() != guest_inventory():
            raise Unbound(f"{role}/inventory: the script it ran is not the project's {GUEST_INVENTORY}")
        start, end = span(role)
        if not start <= c.t0 <= c.t1 <= end:
            raise Unbound(f"{role}/{name} [{c.t0}, {c.t1}] was not taken among {role}'s records ({start} to {end})")
        if name in RUNNING or name.startswith("unit-"):
            up, down = bound(role, "start"), data.cmd(f"{role}/shutdown")
            if not up.t1 <= c.t0 <= c.t1 <= down.t0:
                raise Unbound(f"{role}/{name} [{c.t0}, {c.t1}] was not taken while it ran ({up.t1} to {down.t0})")
        return c

    def command(role: str, name: str) -> SimpleNamespace:
        """A record's command and host alone (its .cmd.json), for identity's check of which qube it names"""
        rec = data.json(f"{role}/{name}.cmd.json")
        return SimpleNamespace(argv=list(rec.get("argv") or []), where=rec.get("where"))

    def record(obs_name: str) -> Cmd:
        """A record by name, bound by S02's rules or the stock control's (common.stock_record), whose cmdline and
        privcmd-params are also collect's commands in the context's stock_vm (R6-A4)"""
        owner, name = obs_name.split("/", 1)
        if owner != "stock":
            return bound(owner, name)
        c, vm = stock_record(data, name), context("stock_vm")
        if name in QUBE_COMMANDS and (c.argv, c.where) != (qvm_run(vm, *QUBE_COMMANDS[name]), f"vm:{vm}"):
            raise Unbound(f"stock/{name}: {c.argv} on {c.where}, not collect's command for it in {vm}")
        return c

    def uuid(role: str) -> str:
        return bound(role, "uuid").out.strip().lower()

    def context(key: str) -> str:
        value = data.json("context.json").get(key)
        if not isinstance(value, str) or not value:
            raise Unparseable(f"context.json names no {key}")
        return value

    def named(role: str) -> str | None:
        """The qube that the invocation (--app, --control) or the run's context names for the role"""
        key = QUBE_KEY[role]
        return flags.get(key) if key in ("app", "control") else context(key)

    def qube(role: str) -> str:
        """The qube that the role's records are about: the one its `uuid` record asked for"""
        argv = obs(role, "uuid").argv
        if len(argv) != 3 or argv[0] != "qvm-prefs" or argv[2] != "uuid":
            raise Unparseable(f"{role}/uuid is not `qvm-prefs <vm> uuid`: {argv}")
        return argv[1]

    def running_xid(role: str) -> str | None:
        """The domain ID the role's qube ran with: `xl domid` exited 0 with a positive decimal. A halted qube (-1, no
        XID) has none, so nothing judged by its XID was observed."""
        rec = bound(role, "xid")
        x = rec.out.strip()
        return x if rec.rc == 0 and re.fullmatch(r"[1-9][0-9]*", x) else None

    def domain_xml(role: str) -> tuple[str | None, str, str | None]:
        try:
            root = ET.fromstring(bound(role, "dumpxml").out)
        except ET.ParseError as exc:
            raise Unparseable(f"{role}/dumpxml: {exc}") from exc
        return root.findtext("name"), (root.findtext("uuid") or "").strip().lower(), root.get("id")

    def unbound(role: str) -> list[str]:
        """The role's records whose command or host is not the one collect records them with (R6-A4, wanted): each
        names the role's qube, its template or the XID the qube ran with"""
        names = sorted({p.name.split(".cmd.json")[0] for p in (data.private / role).glob("*.cmd.json*")})
        bad = []
        for name in names:
            rec = command(role, name)
            if (rec.argv, rec.where) != wanted(role, name):
                bad.append(f"{name} ({rec.where}: {' '.join(rec.argv)})")
        return bad

    def identity(role: str) -> Outcome:
        """The role's records name one qube, which its domain XML confirms (name, UUID, XID), and that qube is the one
        the invocation or the context names: revoked the app's and unsupported the control's own qube (same UUID), the
        disposables DispVMs of the context's disposable template"""
        vm, own, x = qube(role), uuid(role), running_xid(role)
        bad = [] if obs(role, "uuid").rc == 0 and UUID.fullmatch(own) else [f"no UUID read for {vm}"]
        if x is None:
            bad.append(f"{vm} ran with no XID")
        if role in DISPVMS:   # their class and template are evidence of what they are
            bound(role, "klass"), bound(role, "template")
        if (vm, own) != (named(role), uuid(SAME_QUBE.get(role, role))):
            bad.append(f"records of {vm}, not of the run's {QUBE_KEY[role]} qube {named(role)}"
                       + (f" (UUID {uuid(SAME_QUBE[role])})" if role in SAME_QUBE else ""))
        if role in DISPVMS and (obs(role, "klass").out.strip(), obs(role, "template").out.strip()) != ("DispVM", context("dvm_template")):
            bad.append(f"{obs(role, 'klass').out.strip()} of {obs(role, 'template').out.strip()!r}, not a DispVM of "
                       f"{context('dvm_template')}")
        if domain_xml(role) != (vm, own, x):
            bad.append(f"domain XML of {domain_xml(role)[0]} with XID {domain_xml(role)[2]}, not of {vm} with XID {x}")
        bad += [f"{record} names another qube" for record in unbound(role)]
        return not bad, f"{role}: {vm}, XID {x}" + (": " + "; ".join(bad) if bad else "")

    def copied(value: str) -> bool:
        """disp-copy's value is its disposable template's own opt-in, as the template holds it"""
        bound("disp-copy", "template-feature")
        template_uuid = bound("disp-copy", "template-uuid").out.strip().lower()
        return value == f"native:{template_uuid}" == obs("disp-copy", "template-feature").out.strip()

    def feature_ok(role: str) -> Outcome:
        rec = bound(role, "feature")
        value, own = rec.out.strip() if rec.rc == 0 else "", f"native:{uuid(role)}"
        unset = rec.rc == 1 and not rec.out and not rec.err   # qvm-features exits 1, silently, on an unset feature
        want = {"app": lambda: value == own, "disp-own": lambda: value == own, "control": lambda: unset,
                "revoked": lambda: unset, "disp-copy": lambda: copied(value) and value != own,
                "clone": lambda: value == f"native:{uuid('app')}" and value != own,
                "unsupported": lambda: value == own and bound(role, "virt-mode").out.strip() == "hvm"}[role]()
        return want, f"{role}: virtio-gpu={value!r} (exit {rec.rc}), own uuid {uuid(role)}"

    def guest_device(role: str) -> Outcome:
        out = bound(role, "inventory")
        found = re.search(r"^virtio GPU devices: (\d+)$", out.out, re.M)
        driver = re.search(r"^virtio device: \S+; driver: virtio_gpu; render node: /dev/dri/renderD\d+$", out.out, re.M)
        ok = out.rc == 0 and found is not None and found.group(1) == "1" and driver is not None
        return ok, f"{role}: inventory rc {out.rc}, devices {found.group(1) if found else None}, bound {bool(driver)}"

    def xenbus(role: str) -> Outcome:
        be, fe = xenstore(bound(role, "xenstore-be").out), xenstore(bound(role, "xenstore-fe").out)
        dev = gpu_device_dir(be)
        fe_states = [v for p, v in fe.items() if p.endswith("/state")]
        ok = dev is not None and be.get(f"{dev}/grant_usage") == "1" and be.get(f"{dev}/state") == "4" and fe_states == ["4"]
        return ok, f"{role}: backend dir {dev}, backend state {be.get(f'{dev}/state')}, frontend states {fe_states}"

    def region(role: str) -> Outcome:
        be = xenstore(bound(role, "xenstore-be").out)
        dev = gpu_device_dir(be)
        if dev is None or f"{dev}/shm_base" not in be or f"{dev}/shm_size" not in be:
            return False, f"{role}: no shm_base/shm_size in the backend directory"
        base, size = int_any(be[f"{dev}/shm_base"]), int_any(be[f"{dev}/shm_size"])
        dmesg = re.search(r"features: .*\+host_visible", bound(role, "dmesg").out) is not None
        m = re.search(r"^host visible region\s*: (0x[0-9a-f]+) \+(0x[0-9a-f]+)$", bound(role, "features").out, re.M)
        guest = m is not None and (int(m.group(1), 16), int(m.group(2), 16)) == (base, size)
        ok = size == int_any(expect["shm_size"]) and dmesg and guest
        return ok, f"{role}: shm_size {size:#x}, +host_visible {dmesg}, guest region matches XenStore {guest}"

    def xid(role: str) -> str:
        return obs(role, "xid").out.strip()

    def unit_records(role: str) -> dict[str, dict[str, str]]:
        """Every unit-<n> record of the subject, by the Id it shows"""
        records, n = {}, 0
        while data.exists(f"{role}/unit-{n}.cmd.json"):
            record = kv(bound(role, f"unit-{n}").out)
            records[record.get("Id")] = record
            n += 1
        return records

    def automatic(role: str) -> Outcome:
        started, listing, x = bound(role, "start"), bound(role, "units"), running_xid(role)
        want = unit_names(x or "none")
        names = [l.split()[0] for l in listing.out.splitlines() if l.strip()]
        shown = unit_records(role)
        late = [n for n in want if shown.get(n, {}).get("ActiveState") != "active"
                or int(shown[n].get("ExecMainStartTimestampMonotonic", "0")) * 1000 < started.t0]
        ok = queried(listing, want) and sorted(names) == sorted(want) and not late
        return ok, f"{role}: units {names}, expected {want}; missing, inactive or started before qvm-start: {late}"

    def sockets(role: str) -> Outcome:
        found, x = bound(role, "sockets"), running_xid(role)
        dirs, server = socket_dirs(x or "none"), SERVER_SOCKET.format(xid=x or "none")
        listed = [l.strip() for l in found.out.splitlines() if l.strip()]
        return queried(found, dirs) and server in listed, f"{role}: sockets {listed} under {dirs}, expected {server} among them"

    def not_running(role: str) -> Outcome:
        return False, f"{role}: not observed: XID {xid(role)!r} is no running domain"

    def none_left(role: str, name: str, wanted_of, ran) -> Outcome:
        """The query named every unit or socket tree of the XID the qube ran with, ran (ran(record, wanted)) and
        listed none"""
        x = running_xid(role)
        if x is None:
            return not_running(role)
        found, wanted = bound(role, name), wanted_of(x)
        n = count_lines(found.out)
        detail = f"{role}: {n} {name} of {wanted}, exit {found.rc}; all queried: {queried(found, wanted)}"
        return queried(found, wanted) and n == 0 and ran(found, wanted), detail

    def no_device(role: str) -> Outcome:
        m = re.search(r"^virtio GPU devices: (\d+)$", bound(role, "inventory").out, re.M)
        return m is not None and m.group(1) == "0", f"{role}: virtio GPU devices {m.group(1) if m else 'not reported'}"

    def no_window_keys(role: str) -> Outcome:
        """The listing of the running XID's virtio backend directory exited 1 because it does not exist (or 0 with
        an empty listing), and holds no key"""
        x = running_xid(role)
        if x is None:
            return not_running(role)
        rec, path = bound(role, "xenstore-be"), f"/local/domain/0/backend/virtio/{x}"
        be = xenstore(rec.out)
        keys = [p for p in be if p.endswith(("/shm_base", "/shm_size"))]
        absent = rec.rc == 1 and rec.err.strip() == f"xenstore-ls: xs_directory ({path}): No such file or directory"
        ran = rec.argv[-1:] == [path] and (absent or rec.rc == 0)
        return ran and not be and not keys, f"{role}: {path} exit {rec.rc}, {len(be)} backend virtio keys, window keys {keys}"

    def had_gpu() -> Outcome:
        """The revoked qube had the GPU before the revocation: it is the app's qube (same UUID), whose own records,
        all taken before the unset, show its own-UUID opt-in and one bound virtio GPU"""
        unset = data.cmd("setup/unset-app")
        before = [bound("app", name) for name in ("feature", "inventory")]
        same, earlier = uuid("revoked") == uuid("app"), all(rec.t1 < unset.t0 for rec in before)
        ok = same and feature_ok("app")[0] and guest_device("app")[0] and earlier and unset.rc == 0
        return ok, (f"revoked qube is the app's: {same}; the app's opt-in and device recorded before the unset: "
                    f"{earlier}, both shown: {feature_ok('app')[0] and guest_device('app')[0]}")

    def restarted() -> Outcome:
        """--restart, as its help says: unset the feature on the app and restart it. The unset named the app and
        exited 0, the app's shutdown exited 0, both ended before the revoked records' start of the app (exit 0), and
        the revoked records come from a new domain: another XID than the app's"""
        vm, unset = flags.get("app"), data.cmd("setup/unset-app")
        down, up = bound("app", "shutdown"), bound("revoked", "start")
        bad = []
        if unset.argv != ["qvm-features", "--unset", vm, "virtio-gpu"] or unset.rc != 0:
            bad.append(f"unset {unset.argv} exit {unset.rc}")
        if down.argv[:1] != ["qvm-shutdown"] or down.argv[-1:] != [vm] or down.rc != 0:
            bad.append(f"app shutdown {down.argv} exit {down.rc}")
        if up.argv[:1] != ["qvm-start"] or up.argv[-1:] != [vm] or up.rc != 0:
            bad.append(f"revoked start {up.argv} exit {up.rc}")
        if not (unset.t1 < up.t0 and down.t1 < up.t0):
            bad.append("the unset or the app's shutdown ended after the restart began")
        if None in (running_xid("revoked"), running_xid("app")) or running_xid("revoked") == running_xid("app"):
            bad.append(f"revoked XID {xid('revoked')!r}, app XID {xid('app')!r}: no new domain")
        return not bad, "; ".join(bad) or f"{vm}: unset, shut down and started again as a new domain"

    def distinct() -> Outcome:
        """app, control, disp-copy, clone and disp-own are five qubes, with five names and five UUIDs"""
        ids = {role: (qube(role), uuid(role)) for role in DISTINCT}
        ok = all(len({value[i] for value in ids.values()}) == len(DISTINCT) for i in (0, 1))
        return ok, ", ".join(f"{role} {value[0]}" for role, value in ids.items()) + ("" if ok else ": not five qubes")

    def default_kernel() -> Outcome:
        """The default VM kernel, read with collect's dom0 command before S02's first change (collect's opt-in of the
        app) and after its last (collect's restore of the control's virt_mode), both of which exited 0, is the same both
        times (R6-A4: command and order bound)"""
        before, after = data.cmd("default-kernel-before"), data.cmd("default-kernel-after")
        read = before.rc == after.rc == 0 and before.out.strip() != ""
        command = all((c.argv, c.where) == (list(DEFAULT_KERNEL_QUERY), "dom0") for c in (before, after))
        first, last = data.cmd("setup/opt-in-app"), data.cmd("setup/restore-control-mode")
        changes = ((first.argv[:3], len(first.argv), last.argv, first.where, last.where, first.rc, last.rc)
                   == (["qvm-features", flags.get("app"), "virtio-gpu"], 4,
                       ["qvm-prefs", "--default", flags.get("control"), "virt_mode"], "dom0", "dom0", 0, 0))
        bracketed = before.t1 <= first.t0 and last.t1 <= after.t0
        return (read and command and changes and bracketed and before.out.strip() == after.out.strip(),
                f"default-kernel {before.out.strip()!r} (exit {before.rc}) -> {after.out.strip()!r} (exit {after.rc}); "
                f"collect's command: {command}; first and last change collect's, exit 0: {changes}; "
                f"read before the first and after the last: {bracketed}")

    def hvm_started() -> Outcome:
        """R6-A4: the unsupported records are of an HVM domain this run started: after the control role's shutdown,
        with another XID than the control role's, and HVM in its domain XML (`<os><type>hvm</type>`)"""
        down, up = bound("control", "shutdown"), bound("unsupported", "start")
        old, new = running_xid("control"), running_xid("unsupported")
        try:
            kind = (ET.fromstring(bound("unsupported", "dumpxml").out).findtext("os/type") or "").strip()
        except ET.ParseError as exc:
            raise Unparseable(f"unsupported/dumpxml: {exc}") from exc
        ok = down.t1 <= up.t0 and None not in (old, new) and old != new and kind == "hvm"
        return ok, (f"control shut down before the unsupported start: {down.t1 <= up.t0}; XID {old} -> {new}; "
                    f"domain OS type {kind!r}")

    for role in DEVICE_ROLES:
        rep.check(f"{role}-identity", lambda r=role: identity(r))
        rep.check(f"{role}-feature", lambda r=role: feature_ok(r))
        rep.check(f"{role}-guest-device", lambda r=role: guest_device(r))
        rep.check(f"{role}-xenbus-connected", lambda r=role: xenbus(r))
        rep.check(f"{role}-host-visible-region", lambda r=role: region(r))
        rep.check(f"{role}-video-xml", lambda r=role: (blob_video(bound(r, "dumpxml").out), f"{r}: virtio video with blob='on'"))
        rep.check(f"{role}-units-automatic", lambda r=role: automatic(r))
        rep.check(f"{role}-sockets", lambda r=role: sockets(r))
    for role in NO_DEVICE_ROLES:
        rep.check(f"{role}-identity", lambda r=role: identity(r))
        rep.check(f"{role}-feature", lambda r=role: feature_ok(r))
        rep.check(f"{role}-no-device", lambda r=role: no_device(r))
        rep.check(f"{role}-no-video-xml", lambda r=role: (not virtio_video(bound(r, "dumpxml").out), f"{r}: no virtio video model"))
        rep.check(f"{role}-no-window-keys", lambda r=role: no_window_keys(r))
        rep.check(f"{role}-no-units", lambda r=role: none_left(r, "units", unit_names, lambda rec, _: rec.rc == 0))
        rep.check(f"{role}-no-sockets", lambda r=role: none_left(r, "sockets", socket_dirs, find_ran))
    rep.check("distinct-qubes", distinct)
    rep.check("revoked-had-gpu", had_gpu)
    rep.check("revoked-restarted", restarted)
    rep.check("unsupported-hvm-started", hvm_started)
    rep.check("no-added-privcmd-relaxation", lambda: no_added_privcmd_relaxation(BoundRecords(record), list(DEVICE_ROLES + NO_DEVICE_ROLES)))
    rep.check("default-kernel-unchanged", default_kernel)
    rep.publish("selection.json", json.dumps({c["id"]: c["ok"] for c in rep.checks}, indent=1) + "\n")
