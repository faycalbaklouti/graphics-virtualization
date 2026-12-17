"""S11: two confined services; the survivor keeps rendering; sandbox asserted against a root baseline."""
from __future__ import annotations

import json
import re

from .. import desktop
from ..common import FIND_QUOTES, brief, find_missing, kv, probe
from ..flags import csv
from ..probelines import first
from ..raw import CaseData, Cmd, Missing, Unbound, Unparseable
from ..verdict import Outcome, Report, all_ok
from .s02 import SERVER_SOCKET, SERVICES, SOCKET_DIRS

DYNAMIC_UIDS = range(61184, 65520)
#: the /dev/xen nodes each service may hold: its descriptors and DeviceAllow= in the qubes lane's units
XEN_NODES = {"filter": {"/dev/xen/xenbus"}, "renderer": {"/dev/xen/gntdev"},
             "frontend": {"/dev/xen/privcmd", "/dev/xen/evtchn", "/dev/xen/gntdev"}}
XENSTORED = "/run/xenstored/"   # its sockets; /var/run is a link to /run
#: the unix sockets of one network namespace, as the collector lists them: iproute2's ss, -x unix, -a listening
#: ones too, -n numeric, -p owners, -H no header
SS_UNIX = ("ss", "-x", "-a", "-n", "-p", "-H")
#: one ss -x row: netid, state, two queues, local path (* when unnamed) and inode, peer (always * in netlink mode)
#: and inode (0 when unconnected), owners
UNIX_ROW = re.compile(r"u_(?:str|dgr|seq)\s+\S+\s+\d+\s+\d+\s+(\S+)\s+(\d+)\s+\S+\s+(\d+)(?:\s+(users:\(.*\)))?\s*")
#: the tree of each service's own named sockets: the renderer's RuntimeDirectory=qubes-virtgpu/%i (its gpu.sock0) and the
#: filter's /run/qubes-virtgpu-xs/%i, which its root launcher makes for it; the frontend only connects (decision F4)
OWN_TREE = {"renderer": SOCKET_DIRS[0], "filter": SOCKET_DIRS[1]}
#: the inet sockets of one network namespace: -t -u -w tcp, udp and raw of both address families, -a, -n, -e extended
#: (each socket's inode as ino:<n>), -p owners, -H no header
SS_INET = ("ss", "-t", "-u", "-w", "-a", "-n", "-e", "-p", "-H")
#: one ss inet row: netid, state, two queues, local and peer address, then owners and the extended fields. -w lists
#: raw sockets, and iproute2 names a raw ICMP one icmp or icmp6 (dom0's NetworkManager holds an icmp6 one: update r6's
#: live run, fix 3); a row of any other netid is one S11 cannot read
INET_ROW = re.compile(r"(?:tcp|udp|raw|icmp6?)\s+\S+\s+\d+\s+\d+\s+\S+\s+\S+(.*)")
#: journald's stdout stream: StandardOutput=journal (the qubes lane's units) has systemd connect fds 1 and 2 to it before
#: exec, from dom0's init namespace (decision 4, qa round 3b)
JOURNAL_STDOUT = "/run/systemd/journal/stdout"
#: journald's native protocol socket and its syslog socket (/dev/log links to dev-log)
JOURNAL_NATIVE = ("/run/systemd/journal/socket", "/run/systemd/journal/dev-log", "/dev/log")
STDIO = (1, 2)
#: the sandbox-sockets oracle: one check per way a descriptor reaches out of the sandbox (decision 4, qa round 3b)
SOCKET_CHECKS = ("sandbox-sockets", "sandbox-sockets-stdout-fds", "sandbox-sockets-stdio", "sandbox-sockets-journal-native",
                 "sandbox-sockets-dom0", "sandbox-sockets-inet", "sandbox-sockets-bound", "sandbox-sockets-pair")
AMD_VENDOR = "0x1002"   # PCI vendor ID of the one render node (GOAL.md S11)
INTEL_VENDOR = "0x8086"   # allgpu: an Intel host's render node
NVIDIA_VENDOR = "0x10de"
#: the unit properties that decide what a process may open or reach, as `systemctl show` names them.
#: sibling-probe must run with exactly the running renderer's values. RuntimeDirectory= is not among them:
#: a sibling with it would remove the renderer's socket directory when it stops.
SANDBOX_PROPERTIES = (
    "DynamicUser", "User", "Group", "SupplementaryGroups", "UMask", "CapabilityBoundingSet", "AmbientCapabilities",
    "NoNewPrivileges", "PrivateNetwork", "RestrictAddressFamilies", "PrivateDevices", "DevicePolicy", "DeviceAllow",
    "TemporaryFileSystem", "BindPaths", "BindReadOnlyPaths", "ReadWritePaths", "ReadOnlyPaths", "InaccessiblePaths",
    "ProtectSystem", "ProtectHome", "PrivateTmp", "ProtectProc", "ProcSubset", "ProtectKernelTunables",
    "ProtectKernelModules", "ProtectKernelLogs", "ProtectControlGroups", "ProtectClock", "ProtectHostname",
    "RestrictNamespaces", "RestrictRealtime", "RestrictSUIDSGID", "LockPersonality", "MemoryDenyWriteExecute",
    "SystemCallArchitectures", "SystemCallFilter", "PrivateUsers", "PrivateIPC", "RemoveIPC", "KeyringMode")
#: what sibling-denied and root-baseline-allowed require probed whatever expect.json lists, besides the first qube's
#: renderer socket (SERVER_SOCKET), which the sibling of the second qube's renderer must not reach either (F4, qa round 5;
#: decision D1: expect.json may add paths, never remove these)
REQUIRED_PATHS = ("/var/run/qubesd.sock", "/run/xenstored/socket", "/dev/xen/privcmd", "/dev/xen/evtchn", "/dev/xen/xenbus",
                  "/dev/xen/gntdev")
PROBE = "lend-probe"   # lend-qa's probe, by its file name: the context names its path
#: R6-B9: what each qube's renderer unit lets it open ("one render node": the server may open its own alone)
SHOW_DEVICES = ("systemctl", "show", "-p", "Id,DevicePolicy,DeviceAllow")
#: R6-R4: the DeviceAllow= entries, as systemctl show prints them, that a renderer unit may have besides grants of its
#: render node, each with the reason its unit documents. qubes-virtgpu-host@.service (round 8's units, ab863c7) grants
#: the Xen nodes for its launcher: "The server cannot open the Xen nodes: they are root's and group qubes' only (0660,
#: 99-qubes-misc.rules of qubes-utils), and the server's dynamic user has no capabilities and is not in group qubes."
#: sibling-denied checks that from the sibling. The unit's ProtectClock=yes implies char-rtc r (systemd.exec(5)).
RENDERER_DEVICES = {
    "char-rtc r": "implied by ProtectClock=yes: the real-time clocks, read-only",
    "/dev/xen/gntdev rw": "opened by the unit's launcher; the server cannot open it",
    "/dev/xen/privcmd rw": "opened by the unit's launcher; the server cannot open it",
    "/dev/xen/hypercall rw": "opened by the unit's launcher; the server cannot open it",
}
#: R6-B9: dom0's DRM nodes; the probes try each card and render node but the render node
DRI_LIST = ("ls", "-l", "/dev/dri")
DRI_NODE = re.compile(r"/dev/dri/(?:card|renderD)\d+")
RENDER_NODE = re.compile(r"/dev/dri/renderD[0-9]+")   # R6-R4: what expect.json's render_node must be
LIST_UNITS = ("systemctl", "list-units", "--all", "--plain", "--no-legend", "--full")
SHOW_UNIT = ("systemctl", "show", "-p", "Id,MainPID,InvocationID,ControlGroup")
SHOW_INVOCATION = ("systemctl", "show", "-p", "InvocationID,MainPID")
#: a unit's descriptor store (finding G of update r6's live run): FileDescriptorStoreMax above 0 declares it, and pid 1
#: holds every descriptor in it, so it is a second holder of a socket that a launcher stored with FDSTORE=1.
#: systemd-analyze (systemd 255 on) lists what the store holds, one JSON object per descriptor with its inode and
#: path, socket:[<inode>] for a socket
SHOW_STORE = ("systemctl", "show", "-p", "FileDescriptorStoreMax,NFileDescriptorStore")
FDSTORE = ("systemd-analyze", "fdstore", "--json=short")
#: how each of the six units ended once both qubes stopped (finding B of update r6; update r6 ruling 2)
SHOW_RESULT = ("systemctl", "show", "-p", "Id,ActiveState,Result")
#: update r6's rulings: a unit as collect shows it after the unit's listings (state-<n>: still the invocation, main
#: process and cgroup that unit-<n> showed, so that its cgroup's processes are the unit's), and the killed renderer once
#: both qubes stopped (final-killed)
SHOW_STATE = ("systemctl", "show", "-p",
              "Id,InvocationID,ControlGroup,MainPID,ActiveState,SubState,Result,ExecMainCode,ExecMainStatus,ExecMainPID")
#: `systemctl show` prints ExecMainCode as a number: CLD_KILLED, 2, for a main process that a signal killed (systemd 255
#: on the build host, a transient unit whose main process got SIGKILL)
CLD_KILLED = "2"
#: round 6 (review 5 F2): every property of systemd 256's org.freedesktop.systemd1.Unit that names units (`busctl
#: introspect`: each `as` property of unit names), whichever unit set it, in either direction
DEPENDENCIES = ("Requires", "Requisite", "Wants", "BindsTo", "PartOf", "Upholds", "RequiredBy", "RequisiteOf", "WantedBy",
                "BoundBy", "UpheldBy", "ConsistsOf", "Conflicts", "ConflictedBy", "Before", "After", "OnSuccess",
                "OnSuccessOf", "OnFailure", "OnFailureOf", "Triggers", "TriggeredBy", "PropagatesReloadTo",
                "ReloadPropagatedFrom", "PropagatesStopTo", "StopPropagatedFrom", "JoinsNamespaceOf", "SliceOf")
#: round 6: the two that name paths, and the dependency on each path's mount units that systemd adds for them besides
#: After=
MOUNTS_FOR = {"RequiresMountsFor": "Requires", "WantsMountsFor": "Wants"}
#: round 6: the Unit properties that decide how those act or what a unit's end does to other units, its slice, and the
#: service properties that restart it as Upholds= does (review 5 F2, adv09), each with its value in all three of rc3's
#: units; round 7 (review 6 F2): and the two that end a running service, RuntimeMaxSec= and WatchdogSec=
SETTINGS = {"StopWhenUnneeded": "no", "RefuseManualStart": "no", "RefuseManualStop": "no", "AllowIsolate": "no",
            "IgnoreOnIsolate": "no", "DefaultDependencies": "yes", "SurviveFinalKillSignal": "no",
            "OnSuccessJobMode": "fail", "OnFailureJobMode": "replace", "CollectMode": "inactive", "FailureAction": "none",
            "SuccessAction": "none", "JobTimeoutAction": "none", "StartLimitAction": "none", "Following": "",
            "Slice": "{slice}", "Restart": "no", "RestartForceExitStatus": "", "RuntimeMaxUSec": "infinity",
            "WatchdogUSec": "0"}
#: round 7 (review 6 F2): those of org.freedesktop.systemd1.Service, which systemctl shows of a service alone
SERVICE_SETTINGS = ("Restart", "RestartForceExitStatus", "RuntimeMaxUSec", "WatchdogUSec")
#: round 7 (review 6 F1, F2): where the observer and the slices differ from SETTINGS: the observer restarts however often
#: it fails (rc3's unit 2fd705cf), and systemd ignores a slice on isolate (slice_init())
SETTINGS_OF = {"observer": {"Restart": "always"}, "slice": {"IgnoreOnIsolate": "yes"}}
#: round 7 (review 6 F2): the drop-ins a unit of rc3's set may have: those that systemd applies to every unit of its type
#: (systemd.unit(5): service.d/, slice.d/) from the distribution's unit directory, as Fedora 41's systemd 256.17 gives
#: every service service.d/10-timeout-abort.conf and 50-keep-warm.conf (logs/r7-sd-final.txt). A drop-in from /etc or
#: /run, or one for the unit, its template or a prefix of its name, changes rc3's units
VENDOR_DROPINS = "/usr/lib/systemd/system/{type}.d/"
#: round 8 (review 7 F1): the distribution unit directory each service unit's FragmentPath= must come from (full unit
#: shadows in /etc or /run fail frontend-binding); implicit template slices have FragmentPath=""
VENDOR_UNITS = "/usr/lib/systemd/system/"
#: r10 (sechost-sync2 round 4, unit 663037ba): what S11 reads of each qube's frontend unit before the kill; review 4 F3:
#: and of its XenStore filter; round 6 (review 5 F2): and of its GPU server, every property of the three, in one call;
#: round 7 (review 6 F2): and their drop-ins; round 8 (review 7 F1): and FragmentPath
SHOW_BINDING = ("systemctl", "show", "-p", ",".join(("Id", *DEPENDENCIES, *MOUNTS_FOR, "FragmentPath", "DropInPaths", *SETTINGS)))
#: round 7 (review 6 F1, F2): frontend-deps shows, in this order, the qube's three services, the slices of their
#: templates, and the hang observer that its GPU server wants, rc3's fourth unit (gpuhang's units def3c263)
BINDING_ORDER = ("frontend", "filter", "renderer", "frontend-slice", "filter-slice", "renderer-slice", "observer")
OBSERVER = "qubes-virtgpu-observer.service"
VIDEO_HOST = "qubes-video-host@{xid}.service"
#: round 6: the mount units of each path of those units' mount properties, one per prefix of the path, "/" first, as
#: systemd 256 names them (unit_name_from_path(); unit_add_mount_dependencies() takes every prefix); round 7: the
#: observer's RuntimeDirectory=qubes-virtgpu-runs too
MOUNT_UNITS = {"/tmp": ("-.mount", "tmp.mount"), "/var/tmp": ("-.mount", "var.mount", "var-tmp.mount"),
               "/run/qubes-virtgpu/{xid}": ("-.mount", "run.mount", "run-qubes\\x2dvirtgpu.mount",
                                            "run-qubes\\x2dvirtgpu-{xid}.mount"),
               "/run/qubes-virtgpu-runs": ("-.mount", "run.mount", "run-qubes\\x2dvirtgpu\\x2druns.mount")}
#: round 6: whether each of those mount units is loaded and has a unit file, which decides the dependencies systemd 256
#: gives a unit on it: After= when it is loaded, and Requires= (Wants=) for a path of RequiresMountsFor=
#: (WantsMountsFor=) when it has a unit file too (unit_add_mount_dependencies()). `--`: "-.mount" begins with a dash
SHOW_MOUNTS = ("systemctl", "show", "-p", "Id,LoadState,FragmentPath", "--")
#: round 6 (review 5 F2): each of a qube's GPU units as systemd 256 shows it while all three run (rc3's units, unit
#: 663037ba, run unchanged in systemd 256.17: logs/r6-sd-variants.txt): the dependencies of their [Unit] sections (the
#: frontend's BindsTo=, After= and PropagatesStopTo=, the server's After=) and their inverses on the other two, and what
#: systemd adds to a service of a template with DefaultDependencies=yes, StandardOutput=journal and PrivateTmp=yes
#: (systemd.unit(5), systemd.exec(5)): its slice, sysinit.target, basic.target, shutdown.target,
#: systemd-journald.socket, systemd-tmpfiles-setup.service and the mount paths /tmp and /var/tmp, and for the server's
#: RuntimeDirectory=qubes-virtgpu/%i its directory. Every other property of DEPENDENCIES and MOUNTS_FOR is empty;
#: MOUNT_UNITS' units come on top, as frontend-mounts shows them. Round 7 (review 6 F1, F2): rc3's GPU server wants the
#: hang observer and starts after it (unit 23bae6e2); the observer has what systemd adds to a sandboxed service in
#: system.slice, its RuntimeDirectory=qubes-virtgpu-runs among them, and the GPU servers that want it; the slice of a
#: template requires and starts after system.slice and holds the template's instances. {members}: those instances, of
#: the server's template for the observer (instances)
BINDING = {
    "frontend": {"Requires": ("sysinit.target", "{slice}"), "BindsTo": ("{filter}",), "Conflicts": ("shutdown.target",),
                 "Before": ("shutdown.target",),
                 "After": ("{filter}", "{renderer}", "sysinit.target", "basic.target", "{slice}", "systemd-journald.socket",
                           "systemd-tmpfiles-setup.service"),
                 "PropagatesStopTo": ("{filter}", "{renderer}"), "WantsMountsFor": ("/tmp", "/var/tmp")},
    "filter": {"Requires": ("sysinit.target", "{slice}"), "BoundBy": ("{frontend}",), "Conflicts": ("shutdown.target",),
               "Before": ("shutdown.target", "{renderer}", "{frontend}"),
               "After": ("sysinit.target", "basic.target", "{slice}", "systemd-journald.socket",
                         "systemd-tmpfiles-setup.service"),
               "StopPropagatedFrom": ("{frontend}",), "WantsMountsFor": ("/tmp", "/var/tmp")},
    "renderer": {"Requires": ("sysinit.target", "{slice}"), "Wants": ("{observer}",), "Conflicts": ("shutdown.target",),
                 "Before": ("shutdown.target", "{frontend}"),
                 "After": ("{filter}", "{observer}", "sysinit.target", "basic.target", "{slice}", "systemd-journald.socket",
                           "systemd-tmpfiles-setup.service"),
                 "StopPropagatedFrom": ("{frontend}",), "RequiresMountsFor": ("/run/qubes-virtgpu/{xid}",),
                 "WantsMountsFor": ("/tmp", "/var/tmp")},
    "observer": {"Requires": ("sysinit.target", "{slice}"), "WantedBy": ("{members}",), "Conflicts": ("shutdown.target",),
                 "Before": ("shutdown.target", "{members}"),
                 "After": ("sysinit.target", "basic.target", "{slice}", "systemd-journald.socket",
                           "systemd-tmpfiles-setup.service"),
                 "RequiresMountsFor": ("/run/qubes-virtgpu-runs",), "WantsMountsFor": ("/tmp", "/var/tmp")},
    "slice": {"Requires": ("{slice}",), "RequiredBy": ("{members}",), "Conflicts": ("shutdown.target",),
              "Before": ("shutdown.target", "{members}"), "After": ("{slice}",), "SliceOf": ("{members}",)},
}
#: round 6: one word of a list property as systemctl prints it (shell_maybe_quote()): bare, or in double quotes, with \
#: " ` $ escaped, when it has a character that a shell reads (a template's slice: its dashes escaped as \x2d)
SHOWN_WORD = re.compile(r'[A-Za-z0-9:_.@/+%,=-]+|"(?:[^"\\`$]|\\[\\"`$])*"')
SHOWN_LIST = re.compile(rf"(?:{SHOWN_WORD.pattern})(?: (?:{SHOWN_WORD.pattern}))*")
#: review 4 F3: a running qube's domain ID as `xl domid` prints it, which names its unit instances
XID = re.compile(r"[1-9][0-9]*")
#: r10: the records that only a collector of the r10 window writes (COMPAT H2, sechost-sync2 round 4, round 8 gpuhang r9
#: observer-only blocking). A record with any of them is judged by killed-qube-not-blocked and frontend-binding; r9's
#: records have none
R10_RECORDS = ("preflight/gpu-blocked-{app}", "{app}/frontend-deps", "final-blocked")
#: who may hold the unnamed peer of a service's socket: alternatives, each the qube's units whose processes (by the
#: units' cgroups) together may hold it (update r6 ruling 1). A named socket's peer: the qube's services (F3, qa round 5),
#: the renderer's the qube's frontend alone, and the filter's the frontend alone too (R6-R5: the launcher hands the
#: frontend its xenbus; the renderer never reaches XenStore). A socketpair's other end: the service alone (F4, qa round
#: 4), and besides, the renderer's the frontend alone, the frontend's the renderer and the frontend
NAMED_PEERS = {"filter": (("frontend",),), "renderer": (("frontend",),),
               "frontend": (("filter", "renderer", "frontend"),)}
PAIR_PEERS = {"filter": (("filter",),), "renderer": (("renderer",), ("frontend",)), "frontend": (("renderer",), ("frontend",))}
#: a log line naming the role of a channel between a renderer and its frontend (information only, update r6 ruling 1)
CHANNEL_ROLE = re.compile(r"\b(?:VHOST_USER_)?SET_BACKEND_REQ_FD\b|\bset_backend_req_fd\b|\bSetBackendReqFd\b")
INVOCATION_ID = re.compile(r"[0-9a-f]{32}")
NETNS = re.compile(r"net:\[\d+\]")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
#: D3 (qa round 5): what a check must not depend on, per lendqa/ablate.py variant, and why
EMPTY_UNIT_LISTING = ("a unit's unix listing binds its records to the unit's main process (nsenter -t <MainPID>, exit 0); "
                      "what it lists is judged by the socket checks alone, and a namespace may hold no unix socket (the "
                      "filter's own: its root launcher makes its socket in dom0's init namespace)")
EMPTY_INIT_INET = ("dom0's init namespace may hold no inet socket (dom0 has no network): an empty listing is a valid "
                   "observation, its exit status is required, and a descriptor no listing shows fails every socket check")
EMPTY_EXPECT_PATHS = ("D1: expect.json may only add paths to the ones S11 names, which sibling-denied and "
                      "root-baseline-allowed require whatever it lists; an empty list adds none")
CHANNEL_LOG = ("update r6 ruling 1: the role of a channel between the renderer and its frontend is information only; "
               "sandbox-sockets-pair names it where after-kill/server-log does, and decides nothing on it")
EMPTY_FINAL_UNITS = ("an empty list-units listing is the cleanest end, every unit unloaded; clean-after-stop judges how "
                     "each unit ended on final-results and final-killed (update r6 ruling 2)")
ABLATION_EXEMPT = {("sandbox-sockets-pair", "after-kill/server-log", "*"): CHANNEL_LOG,
                   ("clean-after-stop", "final-units", "empty"): EMPTY_FINAL_UNITS,
                   **{(check, "../expect.json#sensitive_paths", "empty"): EMPTY_EXPECT_PATHS
                      for check in ("sibling-denied", "root-baseline-allowed")},
                   **{(check, "*/unix-*", "empty"): EMPTY_UNIT_LISTING
                      for check in ("sandbox-uid", "sandbox-capeff", "sandbox-nonewprivs", "sandbox-netns",
                                    "sandbox-no-qubes-group", "sandbox-fds")},
                   **{(check, "inet-init", "empty"): EMPTY_INIT_INET for check in SOCKET_CHECKS}}


def status(text: str) -> dict[str, str]:
    return {k: v.strip() for k, v in (l.split(":", 1) for l in text.splitlines() if ":" in l)}


def unit_slice(unit: str) -> str:
    """round 6: the slice systemd puts an instance of a template in: system-<template, its dashes escaped>.slice; round
    7: system.slice for a unit of no template, the observer and those slices themselves"""
    if "@" not in unit:
        return "system.slice"
    return "system-" + unit.split("@")[0].replace("-", "\\x2d") + ".slice"


def unit_fragment(unit: str) -> str:
    """round 8 (review 7 F1): expected FragmentPath= of `unit`: /usr/lib/systemd/system/<template_or_unit> for a
    service, and "" for an implicit template slice"""
    if not unit.endswith(".service"):
        return ""
    name = unit.split("@")[0] + "@.service" if "@" in unit else unit
    return VENDOR_UNITS + name


def binding_units(xid: str) -> dict[str, str]:
    """round 7 (review 6 F1, F2): the units that frontend-deps shows of the qube of domain `xid`, by BINDING_ORDER's kind"""
    services = {kind: template.format(xid=xid) for kind, template in SERVICES}
    return {**services, **{f"{kind}-slice": unit_slice(unit) for kind, unit in services.items()}, "observer": OBSERVER}


def mount_units(xid: str) -> list[str]:
    """round 6: the mount units that frontend-mounts shows for a qube: each of MOUNT_UNITS' once, in order"""
    return list(dict.fromkeys(name.format(xid=xid) for names in MOUNT_UNITS.values() for name in names))


def show_blocks(text: str, units: list[str], asked: tuple[str, ...]) -> list[dict[str, str]]:
    """round 6 (review 5 F2): `systemctl show -p <asked> <units>`'s output read exactly: one block per unit, in that
    order and with blank lines between, each with every property once as `<name>=<value>` and nothing else (round 7:
    of a unit that is no service, none of SERVICE_SETTINGS, which it does not have); Unparseable otherwise"""
    blocks = text.removesuffix("\n").split("\n\n") if text.endswith("\n") else []
    if len(blocks) != len(units):
        raise Unparseable(f"{len(blocks)} blocks, not systemctl's {len(units)} of {' '.join(units)}")
    out = []
    for unit, block in zip(units, blocks):
        lines = block.split("\n")
        shown = dict(line.split("=", 1) for line in lines if "=" in line)
        props = asked if unit.endswith(".service") else tuple(p for p in asked if p not in SERVICE_SETTINGS)
        if len(shown) != len(lines) or sorted(shown) != sorted(props) or shown["Id"] != unit:
            raise Unparseable(f"the block of {unit} is not systemctl's {len(props)} properties of it, each once: "
                              f"{block[:120]!r}")
        out.append(shown)
    return out


def show_words(value: str) -> list[str] | None:
    """round 6 (review 5 F2): the words of a list property as systemctl prints it, unquoted; None unless the value is
    that exactly: words one space apart, each bare or quoted as systemctl quotes it, so that each list has one spelling"""
    if value and not SHOWN_LIST.fullmatch(value):
        return None
    words = []
    for word in SHOWN_WORD.findall(value):
        if word.startswith('"'):
            word = re.sub(r"\\(.)", r"\1", word[1:-1])
            if SHOWN_WORD.fullmatch(word):
                return None
        words.append(word)
    return words


def mount_facts(text: str, names: list[str]) -> dict[str, tuple[bool, bool]]:
    """round 6: frontend-mounts read exactly (show_blocks): for each mount unit, whether systemd loaded it and whether it
    has a unit file (LoadState=loaded, FragmentPath= not empty)"""
    return {b["Id"]: (b["LoadState"] == "loaded", b["FragmentPath"] != "")
            for b in show_blocks(text, names, ("Id", "LoadState", "FragmentPath"))}


def instances(value: str, unit: str) -> set[str]:
    """round 7 (review 6 F2): the instances of `unit`'s template that its slice holds, as the slice's SliceOf= shows
    them: systemd puts each loaded instance of a template in the template's slice, another qube's too (S11 reads gpu-a's
    units before gpu-b starts, and dom0 may run other qubes with a GPU), so they are BINDING's {members} when each is an
    instance for a domain ID (XID) and `unit` one of them; {unit} otherwise, so that the difference names the others"""
    words, instance = show_words(value) or [], re.compile(re.escape(unit.split("@")[0]) + "@(?:" + XID.pattern + r")\.service")
    if unit in words and all(instance.fullmatch(w) for w in words):
        return set(words)
    return {unit}


def binding_rule(kind: str) -> str:
    """round 7: the key of BINDING and SETTINGS_OF that a kind of BINDING_ORDER takes: "slice" for each slice"""
    return "slice" if kind.endswith("-slice") else kind


def expected_binding(kind: str, units: dict[str, str], xid: str, facts: dict[str, tuple[bool, bool]],
                     members: set[str], rc5_video: bool = False) -> dict[str, set[str]]:
    """round 6 (review 5 F2): every unit (path) that unit `kind` of a qube's units names in each property of
    DEPENDENCIES (MOUNTS_FOR) with rc3's units in systemd 256: BINDING's, and the mount units of its mount paths as
    systemd adds them on this host (facts): After= each one loaded, and Requires= (Wants=) each one loaded that has a
    unit file, for a path of RequiresMountsFor= (WantsMountsFor=); round 7: {members} the units `members` holds"""
    names, rule = {**units, "slice": unit_slice(units[kind]), "xid": xid}, BINDING[binding_rule(kind)]
    want = {prop: {u for name in rule.get(prop, ()) for u in (members if name == "{members}" else {name.format(**names)})}
            for prop in (*DEPENDENCIES, *MOUNTS_FOR)}
    if rc5_video and kind == "frontend":
        video_unit = VIDEO_HOST.format(xid=xid)
        want["After"].add(video_unit)
        want["PropagatesStopTo"].add(video_unit)
    for paths, dependency in MOUNTS_FOR.items():
        for path in rule.get(paths, ()):
            for mount in (name.format(xid=xid) for name in MOUNT_UNITS[path]):
                loaded, unit_file = facts[mount]
                if loaded:
                    want["After"].add(mount)
                if loaded and unit_file:
                    want[dependency].add(mount)
    return want


def settings(kind: str, unit: str) -> dict[str, str]:
    """round 7: SETTINGS as `unit`, of BINDING_ORDER's `kind`, has them in rc3's set: with SETTINGS_OF's values, its own
    slice for Slice=, and none of SERVICE_SETTINGS for a unit that is no service"""
    own = {**SETTINGS, **SETTINGS_OF.get(binding_rule(kind), {})}
    return {prop: value.format(slice=unit_slice(unit)) for prop, value in own.items()
            if unit.endswith(".service") or prop not in SERVICE_SETTINGS}


def binding_differences(kind: str, units: dict[str, str], xid: str, block: dict[str, str],
                        facts: dict[str, tuple[bool, bool]], members: dict[str, set[str]],
                        rc5_video: bool = False) -> list[str]:
    """round 6 (review 5 F2): how unit `kind`'s block of frontend-deps differs from rc3's units (expected_binding,
    settings): each unit or path missing from or extra in each list property, and each setting of another value; round 7
    (review 6 F2): and each drop-in but those of every unit of its type (VENDOR_DROPINS). `members`: the instances that
    each service's template slice holds (instances), by the service's kind, the server's for the observer"""
    unit, out = units[kind], []
    want = expected_binding(kind, units, xid, facts, members.get(kind.removesuffix("-slice"), members["renderer"]),
                            rc5_video=rc5_video)
    optional = {VIDEO_HOST.format(xid=xid)} if rc5_video and kind == "filter" else set()
    for prop in (*DEPENDENCIES, *MOUNTS_FOR):
        words = show_words(block[prop])
        if words is None or len(set(words)) != len(words):
            out.append(f"{unit} {prop}={block[prop][:120]!r} is no list as systemctl prints one")
            continue
        extra_allow = optional if prop == "Before" else set()
        missing, extra = want[prop] - set(words), set(words) - want[prop] - extra_allow
        if missing:
            out.append(f"{unit} {prop}= lacks {' '.join(sorted(missing))}")
        if extra:
            out.append(f"{unit} {prop}= has {' '.join(sorted(extra))}, which rc3's units do not")
    for prop, value in settings(kind, unit).items():
        if block[prop] != value:
            out.append(f"{unit} {prop}={block[prop][:60]}, not {value}")
    fragment = unit_fragment(unit)
    if block["FragmentPath"] != fragment:
        out.append(f"{unit} FragmentPath={block['FragmentPath'][:200]!r}, not {fragment!r}")
    vendor = VENDOR_DROPINS.format(type=unit.rsplit(".", 1)[1])
    dropins = show_words(block["DropInPaths"])
    if (dropins is None or len(set(dropins)) != len(dropins) or any(
            not path.startswith(vendor) or "/" in path[len(vendor):] or not path.endswith(".conf") for path in dropins)):
        out.append(f"{unit} DropInPaths={block['DropInPaths'][:200]!r}, not drop-ins of {vendor} alone")
    return out


def fd_links(text: str) -> list[tuple[int, str]]:
    """`ls -l /proc/<pid>/fd` -> (descriptor, link target)"""
    return [(int(m.group(1)), m.group(2)) for m in re.finditer(r" (\d+) -> (.+)$", text, re.M)]


def fd_targets(text: str) -> list[str]:
    return [target for _, target in fd_links(text)]


def unix_rows(text: str) -> dict[int, tuple[str, int, frozenset[int]]]:
    """ss -x rows -> socket inode -> (its path, * when unnamed; its peer's inode, 0 when unconnected; the pids holding it,
    from its owners). ss prints * for every peer, so a peer's path is the path in the peer's own row: an accepted socket
    carries its listener's path."""
    rows = {}
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        m = UNIX_ROW.fullmatch(line)
        if not m:
            raise Unparseable(f"ss line {n} {line[:120]!r}")
        rows[int(m.group(2))] = (m.group(1), int(m.group(3)), frozenset(int(p) for p in re.findall(r"\bpid=(\d+)", m.group(4) or "")))
    return rows


def inet_inodes(text: str) -> set[int]:
    """ss -t -u -w -e rows -> the inodes of the namespace's inet sockets. A TIME-WAIT row shows ino:0 (seen on the build
    host): it has no file, so no descriptor holds it."""
    inodes = set()
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        m = INET_ROW.fullmatch(line)
        if not m:
            raise Unparseable(f"ss inet line {n} {line[:120]!r}")
        inodes.update(int(i) for i in re.findall(r"(?:^|\s)ino:(\d+)(?=\s|$)", m.group(1)) if i != "0")
    return inodes


def store_max(text: str) -> int:
    """`systemctl show -p FileDescriptorStoreMax,NFileDescriptorStore` -> FileDescriptorStoreMax, 0 when the unit
    declares no descriptor store"""
    value = kv(text).get("FileDescriptorStoreMax", "")
    if not value.isdigit():
        raise Unparseable(f"FileDescriptorStoreMax {value!r} is not a number")
    return int(value)


def stored_sockets(text: str) -> set[int]:
    """`systemd-analyze fdstore --json=short` -> the inodes of the sockets in the store: every listed descriptor has an
    inode, and a socket's path is socket:[<that inode>]"""
    try:
        listed = json.loads(text)
    except ValueError as e:
        raise Unparseable(f"fdstore listing is not JSON: {e}") from None
    if not isinstance(listed, list) or not all(isinstance(d, dict) and isinstance(d.get("inode"), int) for d in listed):
        raise Unparseable(f"fdstore listing {text[:120]!r} is not a list of descriptors with inodes")
    return {d["inode"] for d in listed if d.get("path") == f"socket:[{d['inode']}]"}


def cat_missing(path: str) -> set[str]:
    """The line GNU cat prints for a file that does not exist: the path bare, or quoted as coreutils quotes a name with a
    shell-special character such as the backslash of a unit's \\x2d (ASCII quotes in the C locale)"""
    return {f"cat: {left}{path}{right}: No such file or directory" for left, right in (("", ""), *FIND_QUOTES)}


def dri_nodes(text: str) -> tuple[dict[str, str], dict[str, str]]:
    """`ls -l /dev/dri` -> (each character device's /dev/dri path -> its major:minor, each link's /dev/dri path -> the
    /dev/dri path it points to)"""
    nodes, links = {}, {}
    for line in text.splitlines():
        words = line.split()
        if line.startswith("c") and len(words) == 10 and words[4].endswith(","):
            nodes[f"/dev/dri/{words[9]}"] = f"{words[4][:-1]}:{words[5]}"
        elif line.startswith("l") and len(words) == 11 and words[9] == "->":
            links[f"/dev/dri/{words[8]}"] = f"/dev/dri/{words[10].rsplit('/', 1)[-1]}"
    return nodes, links


def other_dri(nodes: dict[str, str], render: str) -> list[str]:
    """R6-B9: the card and render nodes among dri_nodes()'s devices but the render node, which the probes try"""
    return sorted(path for path in nodes if path != render and DRI_NODE.fullmatch(path))


def socket_fds(text: str) -> dict[int, list[int]]:
    """`ls -l /proc/<pid>/fd` -> socket inode -> the descriptors that hold it"""
    found: dict[int, list[int]] = {}
    for fd, target in fd_links(text):
        m = re.fullmatch(r"socket:\[(\d+)\]", target)
        if m:
            found.setdefault(int(m.group(1)), []).append(fd)
    return found


def socket_findings(links: list[tuple[int, str]], unix: dict[int, tuple[str, int, frozenset[int]]], inet: set[int],
                    trees: tuple[str, ...], own: tuple[str, ...]) -> dict[str, list[str]]:
    """One service's socket descriptors -> the problems per check of SOCKET_CHECKS but sandbox-sockets-pair's own,
    which pair_findings judges. A socket is known by its inode in the recorded listings, and a unix peer by the path in
    the peer's own row (an accepted socket carries its listener's), never by a name that a process reports. Every named
    socket of the service (listening, bound, or accepted, which carries its listener's path) lies under its own socket
    tree `own`. Only fds 1 and 2 may be connected to journald's stdout stream, and those two only to it; a named peer
    lies under the qube's socket trees `trees`. A descriptor whose socket or peer is in no recorded listing cannot be
    judged, so it is a problem of every check, sandbox-sockets-pair's too (D3, qa round 5)."""
    found: dict[str, list[str]] = {check: [] for check in SOCKET_CHECKS}

    def unjudgeable(problem: str) -> None:
        for check in SOCKET_CHECKS:
            found[check].append(problem)
    for fd, target in links:
        m = re.fullmatch(r"socket:\[(\d+)\]", target)
        if not m:
            continue
        inode = int(m.group(1))
        if inode in inet:
            found["sandbox-sockets-inet"].append(f"fd {fd} is inet socket {inode}")
            continue
        row = unix.get(inode)
        if row is None:
            unjudgeable(f"fd {fd}: socket {inode} is in no recorded namespace")
            continue
        local = re.sub(r"^/var/run/", "/run/", row[0])
        if local != "*" and not local.startswith(own):
            found["sandbox-sockets-bound"].append(f"fd {fd}: socket {inode} is bound at {local}, outside the service's own "
                                                  f"socket tree {own[0] if own else '(none: it only connects)'}")
        if row[1] == 0:
            continue
        peer_row = unix.get(row[1])
        if peer_row is None:
            unjudgeable(f"fd {fd}: socket {inode}'s peer {row[1]} is in no recorded namespace")
            continue
        path = re.sub(r"^/var/run/", "/run/", peer_row[0])
        stream = path == JOURNAL_STDOUT
        if fd in STDIO and not stream:
            found["sandbox-sockets-stdio"].append(f"fd {fd} is connected to {path}, not journald's stdout stream")
        if stream:
            if fd not in STDIO:
                found["sandbox-sockets-stdout-fds"].append(f"fd {fd} is connected to journald's stdout stream")
        elif path in JOURNAL_NATIVE:
            found["sandbox-sockets-journal-native"].append(f"fd {fd} is connected to {path}")
        elif path != "*" and not path.startswith(trees):
            found["sandbox-sockets-dom0"].append(f"fd {fd} is connected to {path}"
                                                 + (" (xenstored)" if path.startswith(XENSTORED) else ""))
    return found


def backend_request_end(inode: int, unix: dict[int, tuple[str, int, frozenset[int]]], units: dict[str, frozenset[int]],
                        stored: dict[str, frozenset[int]]) -> bool:
    """A40 (R6-B8 amended): the renderer's end of the backend-request channel, which the qube's own frontend holds too.
    rust-vmm vhost's FrontendReqHandler creates that socketpair, sends one end to the backend and keeps it as tx_sock
    for its whole life (crates/vhost/src/vhost_user/frontend_req_handler.rs). Only that pair: both ends unnamed, this
    end held by the qube's renderer and its frontend and by nobody else (pid 1 besides only where the renderer's unit
    stores it), the other end by that frontend alone (pid 1 besides only where the frontend's unit stores it). The
    units are the qube's, matched by their cgroups and bound by their InvocationID (`units`)."""
    end = unix.get(inode)
    other = unix.get(end[1]) if end and end[0] == "*" and end[1] else None
    if other is None or other[0] != "*":
        return False
    ends = end[2] - {1} if inode in stored["renderer"] else end[2]
    theirs = other[2] - {1} if end[1] in stored["frontend"] else other[2]
    return (bool(ends & units["renderer"]) and bool(ends & units["frontend"])
            and ends <= units["renderer"] | units["frontend"] and bool(theirs) and theirs <= units["frontend"])


def pair_findings(links: list[tuple[int, str]], unix: dict[int, tuple[str, int, frozenset[int]]], kind: str,
                  units: dict[str, frozenset[int]], descriptors: dict[str, dict[int, list[int]]],
                  stored: dict[str, frozenset[int]], trees: dict[str, str]) -> tuple[list[str], list[str]]:
    """sandbox-sockets-pair on one service's descriptors -> (its problems, the renderer's socketpairs with its
    frontend, for the detail). Who holds a socket is the pids of its row's owners, matched to the qube's units by the
    units' cgroups (`units`: kind -> its processes), never by a process's name. R6-B8: every socket the service holds is
    its own: its holders, less pid 1 where the service's own unit stores it (`stored`: kind -> the sockets its unit's
    descriptor store holds; finding G of update r6), are the service's processes, and at least one. Each connected
    socket whose peer is unnamed is judged by who holds that peer, less pid 1 when a unit that the rule names stores the
    peer in its own descriptor store (R6-R15; another unit's store does not count), and never by an empty set of holders
    (R6-B8); when ss names no owner, the peer's inode among a unit's descriptors
    (`descriptors`: kind -> socket inode -> descriptors) stands for its holder. Who may hold it: NAMED_PEERS for the peer
    of a named socket (an accepted connection, or a bound end of a socketpair; one owner at least), PAIR_PEERS for a
    socketpair's: any number of sockets may connect the qube's renderer to its own frontend, every end held by one of
    them alone (R6-B8; update r6 ruling 1). A peer bound under one of the qube's socket trees (`trees`: tree -> the kind
    whose tree it is) is held by that kind alone (R6-B8), and the service is one NAMED_PEERS lets reach it (R6-R5). A descriptor whose socket or peer is in no recorded listing is
    socket_findings' (D3). A40 (R6-B8 amended): the renderer's end of the backend-request channel may be held by
    the qube's own frontend too (backend_request_end)."""
    problems: list[str] = []
    channels: list[str] = []
    for fd, target in links:
        m = re.fullmatch(r"socket:\[(\d+)\]", target)
        row = unix.get(int(m.group(1))) if m else None
        if row is None:
            continue
        inode, local = int(m.group(1)), re.sub(r"^/var/run/", "/run/", row[0])
        mine = row[2] - {1} if inode in stored[kind] else row[2]
        if not (mine and mine <= units[kind]) and not backend_request_end(inode, unix, units, stored):
            problems.append(f"fd {fd}: socket {inode} is held by pids {sorted(row[2])}, not by the qube's {kind} alone"
                            + (" (pid 1 holds it outside the unit's descriptor store)" if 1 in mine else ""))
        peer_row = unix.get(row[1]) if row[1] else None
        if peer_row is None:
            continue
        peer = re.sub(r"^/var/run/", "/run/", peer_row[0])
        if peer != "*":
            owner = next((k for tree, k in trees.items() if peer.startswith(tree)), None)
            theirs = peer_row[2] - {1} if owner and row[1] in stored[owner] else peer_row[2]
            if owner and not (theirs and theirs <= units[owner]):
                problems.append(f"fd {fd}: socket {inode} is connected to {peer}, held by pids {sorted(peer_row[2])}, not "
                                f"by the qube's {owner} alone")
            elif owner and not any(kind in kinds for kinds in NAMED_PEERS[owner]):   # R6-R5
                problems.append(f"fd {fd}: socket {inode} is connected to {peer}, the qube's {owner}'s, which only its "
                                f"{' or '.join('+'.join(k) for k in NAMED_PEERS[owner])} may reach, not its {kind}")
            continue
        if local == "*" and backend_request_end(row[1], unix, units, stored):   # A40
            continue
        def held(kinds: tuple[str, ...]) -> bool:
            if not peer_row[2]:
                return any(row[1] in descriptors[k] for k in kinds)
            holders = peer_row[2] - {1} if any(row[1] in stored[k] for k in kinds) else peer_row[2]
            return bool(holders) and holders <= frozenset().union(*(units[k] for k in kinds))
        if local != "*" and not (peer_row[2] and any(held(kinds) for kinds in NAMED_PEERS[kind])):
            problems.append(f"fd {fd}: socket {inode} at {local} is connected to unnamed socket {row[1]}, held by pids "
                            f"{sorted(peer_row[2])}, not by the qube's {' or '.join('+'.join(k) for k in NAMED_PEERS[kind])} "
                            "alone" + (" (pid 1 holds it outside the descriptor stores of the units that may hold it)"
                                       if 1 in peer_row[2] and not any(row[1] in stored[k] for kinds in NAMED_PEERS[kind]
                                                                       for k in kinds) else ""))
        elif local == "*" and not any(held(kinds) for kinds in PAIR_PEERS[kind]):
            problems.append(f"fd {fd}: socket {inode} is a socketpair whose other end {row[1]} is held by pids "
                            f"{sorted(peer_row[2])}, not by the qube's {' or '.join('+'.join(k) for k in PAIR_PEERS[kind])} "
                            "alone")
        elif kind == "renderer" and local == "*" and held(("frontend",)):
            channels.append(f"renderer fd {fd} (socket {inode}) with frontend fds "
                            f"{descriptors['frontend'].get(row[1], [])} (socket {row[1]})")
    return problems, channels


def assignments(lines: list[str]) -> dict[str, set[str]]:
    """NAME=VALUE lines -> NAME -> its values. A set: DeviceAllow= repeats, and its order and duplicates carry no meaning."""
    out: dict[str, set[str]] = {}
    for line in lines:
        name, sep, value = line.partition("=")
        if not sep:
            raise Unparseable(f"not a property assignment: {line!r}")
        out.setdefault(name, set()).add(value)
    return out


#: R6-R7: collect's sibling-probe command line up to its transient unit, and that unit, fresh each run
SIBLING_RUN = ["systemd-run", "--wait", "--pipe", "--quiet", "--collect"]
SIBLING_UNIT = re.compile(r"--unit=lend-qa-sibling-[0-9a-f]{16}\.service")


def run_properties(argv: list[str]) -> list[str] | None:
    """The NAME=VALUE of each --property= argument of collect's sibling-probe command line, or None for any other
    command line (R6-R24, qa round 6): SIBLING_RUN, --unit=lend-qa-sibling-<16 hex>.service, only --property=
    arguments, then lend-probe, so no other flag (such as --user) and no wrapper in front of lend-probe"""
    if len(argv) < 7 or argv[:5] != SIBLING_RUN or not SIBLING_UNIT.fullmatch(argv[5]) \
            or argv[-1].rsplit("/", 1)[-1] != PROBE:
        return None
    props = argv[6:-1]
    return [a[len("--property="):] for a in props] if all(a.startswith("--property=") for a in props) else None


def verify(data: CaseData, rep: Report, flags: dict, expect: dict) -> None:
    apps = csv(flags, "apps")
    intel, nvidia = rep.vendor == "intel", rep.vendor == "nvidia"

    def bound(obs: str, argv, where: str = "dom0") -> Cmd:
        """A record bound to its command (D2, qa round 5): S11's argv for it (a list, or a test of the argv), taken on
        `where`, exit 0; raw.Unbound otherwise"""
        c = data.cmd(obs)
        if not (argv(c.argv) if callable(argv) else c.argv == list(argv)) or c.where != where or c.rc != 0:
            raise Unbound(f"{obs}: `{' '.join(c.argv)}` on {c.where} exit {c.rc}, not S11's command for it on {where} "
                          "with exit 0")
        return c

    def xid(app: str) -> str:
        value = bound(f"{app}/xid", ["xl", "domid", app]).out.strip()
        if not XID.fullmatch(value):
            raise Unbound(f"{app}/xid printed {value!r}, not a running qube's domain ID")
        return value

    def renderer(app: str) -> str:
        return dict(SERVICES)["renderer"].format(xid=xid(app))

    def unit_names(app: str) -> list[str]:
        return [template.format(xid=xid(app)) for _, template in SERVICES]

    def listed(app: str) -> list[str]:
        """The app's units as `systemctl list-units` listed them when asked for the app's three units (in any order)"""
        rec = bound(f"{app}/units", lambda argv: argv[:len(LIST_UNITS)] == list(LIST_UNITS)
                    and sorted(argv[len(LIST_UNITS):]) == sorted(unit_names(app)))
        return [l.split()[0] for l in rec.out.splitlines() if l.strip()]

    @data.memo
    def services(app: str) -> dict[str, tuple[dict[str, str], Cmd, str, str]]:
        """kind -> (/proc status, the fd listing's record, net namespace, app) of each of the app's three services. Each
        record is of the unit's main process (unit-<n>'s MainPID), and its cgroup holds no other process (procs-<n>), so
        the records observe every process of the unit. Each record is bound to its command and exited 0, and the
        process's listings show what a live process has: descriptors and a network namespace (D2, qa round 5)."""
        names, kinds = listed(app), {template.format(xid=xid(app)): kind for kind, template in SERVICES}
        if sorted(names) != sorted(kinds):
            raise Unparseable(f"{app}: units {names}, expected {sorted(kinds)}")
        out = {}
        for n, name in enumerate(names):
            unit = kv(bound(f"{app}/unit-{n}", [*SHOW_UNIT, name]).out)
            pid, cgroup = unit.get("MainPID", "0"), unit.get("ControlGroup", "")
            st = status(bound(f"{app}/status-{n}", ["cat", f"/proc/{pid}/status"]).out)
            fds = bound(f"{app}/fds-{n}", ["ls", "-l", f"/proc/{pid}/fd"])
            ns = bound(f"{app}/netns-{n}", ["readlink", f"/proc/{pid}/ns/net"]).out.strip()
            for listing, ss in (("unix", SS_UNIX), ("inet", SS_INET)):
                bound(f"{app}/{listing}-{n}", ["nsenter", "-t", pid, "-n", *ss])
            if unit.get("Id") != name or pid in ("", "0") or st.get("Pid") != pid:
                raise Unbound(f"{app}/unit-{n}: {name} MainPID {pid!r}, status-{n} Pid {st.get('Pid')!r}: its status, fds, "
                              "netns, unix and inet records are not all of that process")
            if not fd_links(fds.out):
                raise Unbound(f"{app}/fds-{n}: `{' '.join(fds.argv)}` listed no descriptor of {name}'s main process {pid}")
            if not NETNS.fullmatch(ns):
                raise Unbound(f"{app}/netns-{n}: {ns!r} is not the network namespace of {name}'s main process {pid}")
            procs = bound(f"{app}/procs-{n}", ["cat", f"/sys/fs/cgroup{cgroup}/cgroup.procs"])
            if not cgroup.endswith("/" + name) or procs.out.split() != [pid]:
                raise Unparseable(f"{app}/procs-{n}: `{' '.join(procs.argv)}` lists {procs.out.split()}: not "
                                  f"{name}'s main process {pid} alone, so the unit's other processes are not observed")
            out[kinds[name]] = (st, fds, ns, app)
        return out

    @data.memo
    def listings() -> tuple[dict[int, tuple[str, int, frozenset[int]]], set[int]]:
        """The unix and inet sockets of dom0's init namespace and of each service's namespace: a service's own sockets
        live in its private namespace, those its root launcher (and systemd, for fds 1 and 2) made in the init one. Each
        listing is bound (D2, qa round 5): dom0's by bound(), each unit's to its main process's namespace by services()."""
        unix: dict[int, tuple[str, int, frozenset[int]]] = {}
        inet: set[int] = set()
        for app in apps:
            services(app)
        for listing, ss in (("unix-init", SS_UNIX), ("inet-init", SS_INET)):
            bound(listing, ss)
        for name in ["unix-init"] + [f"{app}/unix-{n}" for app in apps for n in range(len(SERVICES))]:
            unix.update(unix_rows(data.cmd(name).out))
            inet |= inet_inodes(data.cmd(name.replace("unix-", "inet-")).out)
        return unix, inet

    @data.memo
    def stored(app: str) -> dict[str, frozenset[int]]:
        """kind -> the sockets in the descriptor store that the app's unit of that kind declares (finding G of update r6;
        R6-B8: per unit): each unit's store-<n>, bound, with FileDescriptorStoreMax above 0, and what its fdstore-<n>,
        bound, lists"""
        kinds, out = {template.format(xid=xid(app)): kind for kind, template in SERVICES}, {}
        for n, name in enumerate(listed(app)):
            out[kinds[name]] = (frozenset(stored_sockets(bound(f"{app}/fdstore-{n}", [*FDSTORE, name]).out))
                                if store_max(bound(f"{app}/store-{n}", [*SHOW_STORE, name]).out) else frozenset())
        return out

    @data.memo
    def cgroups(app: str) -> dict[str, frozenset[int]]:
        """kind -> the processes in the cgroup of each of the app's three units (procs-<n>), whose state-<n>, bound and
        taken after the unit's listings, shows it running in the invocation, with the main process and cgroup, that
        unit-<n> showed before them (update r6 ruling 1: the holders of a socket are matched to the qube's units by
        these cgroups, never by a process's name)"""
        services(app)
        kinds, out = {template.format(xid=xid(app)): kind for kind, template in SERVICES}, {}
        same = ("Id", "InvocationID", "MainPID", "ControlGroup")
        for n, name in enumerate(listed(app)):
            before = kv(bound(f"{app}/unit-{n}", [*SHOW_UNIT, name]).out)
            after = kv(bound(f"{app}/state-{n}", [*SHOW_STATE, name]).out)
            running = after.get("ActiveState") == "active" and INVOCATION_ID.fullmatch(after.get("InvocationID", "")) is not None
            if [after.get(k) for k in same] != [before.get(k) for k in same] or not running:
                raise Unbound(f"{app}/state-{n}: {name} shows {[after.get(k) for k in (*same, 'ActiveState')]} after its "
                              f"listings, not running as unit-{n} showed it before them: {[before.get(k) for k in same]}")
            procs = bound(f"{app}/procs-{n}", ["cat", f"/sys/fs/cgroup{before.get('ControlGroup', '')}/cgroup.procs"])
            out[kinds[name]] = frozenset(int(p) for p in procs.out.split() if p.isdigit())
        return out

    def role(app: str) -> str:
        """Information only, no gate (update r6 ruling 1): the role of the renderer's socketpairs with its frontend,
        where a recorded log names it. S11 records one renderer's journal, the second qube's (after-kill/server-log)"""
        if app != apps[-1]:
            return "role: no log of this qube's renderer is recorded"
        try:
            named = sorted({m.group(0) for m in CHANNEL_ROLE.finditer(data.cmd("after-kill/server-log").out)})
        except Missing:
            return "role: after-kill/server-log is not recorded"
        return (f"role: vhost-user {', '.join(named)} (after-kill/server-log)" if named
                else "role: named by no line of after-kill/server-log")

    def per_service(judge) -> Outcome:
        return all_ok([judge(f"{app} {kind}", kind, *services(app)[kind]) for app in apps for kind, _ in SERVICES])

    def three(app: str) -> Outcome:
        want = unit_names(app)
        return sorted(listed(app)) == sorted(want), f"{app}: units {listed(app)}, expected {want}"

    def uid(who, kind, st, fds, ns, app) -> Outcome:
        real = int(st.get("Uid", "0").split()[0])
        return real in DYNAMIC_UIDS, f"{who}: Uid {real}"

    def capeff(who, kind, st, fds, ns, app) -> Outcome:
        return int(st.get("CapEff", "f"), 16) == 0, f"{who}: CapEff {st.get('CapEff')}"

    def nnp(who, kind, st, fds, ns, app) -> Outcome:
        return st.get("NoNewPrivs") == "1", f"{who}: NoNewPrivs {st.get('NoNewPrivs')}"

    def netns(who, kind, st, fds, ns, app) -> Outcome:
        init = bound("init-netns", ["readlink", "/proc/1/ns/net"]).out.strip()
        return NETNS.fullmatch(init) is not None and ns != init, f"{who}: net namespace {ns} vs init {init!r}"

    def groups(who, kind, st, fds, ns, app) -> Outcome:
        gid = bound("qubes-group", ["getent", "group", "qubes"]).out.split(":")
        qubes = gid[2] if len(gid) > 2 else None
        return qubes is not None and qubes not in st.get("Groups", "").split(), f"{who}: Groups {st.get('Groups')!r}, qubes gid {qubes}"

    def fds(who, kind, st, rec, ns, app) -> Outcome:
        """The descriptors of the unit's main process (services() binds the listing: exit 0, at least one descriptor)"""
        targets = fd_targets(rec.out)
        xen = sorted({t for t in targets if t.startswith("/dev/xen/")} - XEN_NODES[kind])
        dri, allowed = {t for t in targets if t.startswith("/dev/dri/")}, {expect["render_node"]} if kind == "renderer" else set()
        return (not xen and dri == allowed,
                f"{who}: {len(targets)} descriptors; DRI nodes {sorted(dri)}, allowed {sorted(allowed)}; other Xen devices {xen}")

    @data.memo
    def socket_problems(app: str, kind: str) -> dict[str, list[str]]:
        unix, inet = listings()
        # R6-R5: the filter's XenStore socket tree is never the renderer's to reach
        trees = tuple(t.format(xid=xid(app)) + "/" for t in SOCKET_DIRS if kind != "renderer" or t != OWN_TREE["filter"])
        own = (OWN_TREE[kind].format(xid=xid(app)) + "/",) if kind in OWN_TREE else ()
        return socket_findings(fd_links(services(app)[kind][1].out), unix, inet, trees, own)

    def socket_check(check: str):
        def judge(who, kind, st, rec, ns, app) -> Outcome:
            bad = socket_problems(app, kind)[check]
            return not bad, f"{who}: {'; '.join(bad) or 'none'}"
        return judge

    def pair_check(who, kind, st, rec, ns, app) -> Outcome:
        """sandbox-sockets-pair: socket_findings' unjudgeable descriptors and pair_findings' problems; the renderer's
        socketpairs with its frontend, and their role where a log names it, go in the detail alone"""
        descriptors = {k: socket_fds(services(app)[k][1].out) for k, _ in SERVICES}
        trees = {OWN_TREE[k].format(xid=xid(app)) + "/": k for k in OWN_TREE}
        bad, channels = pair_findings(fd_links(rec.out), listings()[0], kind, cgroups(app), descriptors, stored(app), trees)
        bad = socket_problems(app, kind)["sandbox-sockets-pair"] + bad
        return not bad, (f"{who}: {'; '.join(bad) or 'none'}"
                         + (f"; socketpairs with its frontend: {', '.join(channels)}; {role(app)}" if channels else ""))

    def pairs() -> Outcome:
        """sandbox-sockets-pair over every service; the detail names each renderer's socketpairs with its frontend, and
        their role where a log names it, whether the check passes or not (update r6 ruling 1: information only)"""
        results = [pair_check(f"{app} {kind}", kind, *services(app)[kind]) for app in apps for kind, _ in SERVICES]
        ok, detail = all_ok(results)
        named = [d for good, d in results if good and "; socketpairs with its frontend: " in d]
        return ok, "; ".join([detail, *named])

    def node_vendor() -> Outcome:
        """render-node-amd: the render node's PCI vendor is AMD's; allgpu: render-node-intel, Intel's on an Intel host"""
        vendor, node = data.cmd("render-vendor"), expect["render_node"].rsplit("/", 1)[-1]
        asked = vendor.argv == ["cat", f"/sys/class/drm/{node}/device/vendor"]
        want = INTEL_VENDOR if intel else NVIDIA_VENDOR if nvidia else AMD_VENDOR
        return (vendor.rc == 0 and asked and vendor.out.strip() == want,
                f"`{' '.join(vendor.argv)}` exit {vendor.rc}: {vendor.out.strip()!r}, expected {want} for {node}")

    def sibling_properties() -> Outcome:
        unit = renderer(apps[-1])
        shown = bound("renderer-properties", ["systemctl", "show", "-p", ",".join(("Id", "ActiveState") + SANDBOX_PROPERTIES),
                                              unit])
        values = assignments([l for l in shown.out.splitlines() if l.strip()])
        running = values.get("Id") == {unit} and values.get("ActiveState") == {"active"}
        unshown = [p for p in SANDBOX_PROPERTIES if p not in values]
        want = {name: v for name, v in values.items() if name in SANDBOX_PROPERTIES}
        got = assignments(run_properties(probe_run("sibling-probe")[0].argv))
        differ = sorted(name for name in set(want) | set(got) if want.get(name) != got.get(name))
        return (running and not unshown and not differ,
                f"systemctl show of {unit}: running {running}, not shown {unshown}; sibling-probe differs in {differ}")

    def probe_run(obs: str) -> tuple[Cmd, list[dict]]:
        """sibling-probe or root-baseline bound (F4, qa round 5): lend-probe run in dom0 with exit 0, sibling-probe in a
        transient unit (systemd-run; R6-R24: collect's command line, run_properties), root-baseline the very probe that
        sibling-probe ran, without one; and both printed their ACCESS lines"""
        sibling = bound("sibling-probe", lambda argv: run_properties(argv) is not None)
        run = sibling if obs == "sibling-probe" else bound(obs, sibling.argv[-1:])
        lines = {name: probe(data, name, "ACCESS") for name in ("sibling-probe", obs)}
        silent = sorted(name for name, found in lines.items() if not found)
        if silent:
            raise Unbound(f"{', '.join(silent)}: printed no ACCESS line")
        return run, lines[obs]

    @data.memo
    def dri() -> tuple[dict[str, str], dict[str, str]]:
        """R6-B9: dom0's DRM nodes and links, dri-nodes (bound), which lists expect.json's render node and a card node"""
        nodes, links = dri_nodes(bound("dri-nodes", DRI_LIST).out)
        if (not RENDER_NODE.fullmatch(expect["render_node"]) or expect["render_node"] not in nodes
                or not any(re.fullmatch(r"/dev/dri/card\d+", path) for path in nodes)):
            raise Unbound(f"dri-nodes lists {sorted(nodes)}: not dom0's render node {expect['render_node']} (R6-R4: "
                          f"/dev/dri/renderD<n>) and a card node")
        return nodes, links

    def access(obs: str, want: str) -> Outcome:
        """sibling-denied and root-baseline-allowed (F4, qa round 5): the probe ran (probe_run) and read `want` for every
        path S11 names, REQUIRED_PATHS and the first qube's renderer socket, for every card and render node dom0 has but
        the render node (R6-B9: dri-nodes), and for every path expect.json adds (D1)"""
        lines, listed = probe_run(obs)[1], expect["sensitive_paths"]
        if not isinstance(listed, list) or not all(isinstance(p, str) for p in listed):
            raise Unparseable(f"expect.json sensitive_paths {listed!r} is not a list of paths")
        drm = other_dri(dri()[0], expect["render_node"])
        paths = list(dict.fromkeys([*REQUIRED_PATHS, SERVER_SOCKET.format(xid=xid(apps[0])), *drm, *listed]))
        seen = {r.get("path"): r.get("result") for r in lines}
        wrong = [p for p in paths if seen.get(p) != want]
        return not wrong, (f"{obs}: {len(paths)} paths, {len(REQUIRED_PATHS) + 1} of them named by S11 and {len(drm)} other DRM "
                           f"nodes of dom0; not {want}: {wrong}")

    def device_policy() -> Outcome:
        """renderer-device-policy (R6-B9, R6-R4): a renderer may open its own render node alone. Each qube's renderer
        unit, `<app>/devices` (bound), has DevicePolicy closed or strict, and each DeviceAllow entry grants expect.json's
        render node (named, through a link that dri-nodes shows pointing to it, or by its major:minor) or is one of
        RENDERER_DEVICES: no device class (char-drm, char-*) and no other path"""
        nodes, links = dri()
        render = expect["render_node"]

        def node(spec: str) -> str | None:
            if spec in links:
                return links[spec]
            if spec.startswith("/dev/char/"):
                return next((path for path, number in nodes.items() if number == spec.removeprefix("/dev/char/")), None)
            return spec if spec.startswith("/dev/dri/") else None

        def granted(grant: str) -> bool:
            spec, _, mode = grant.partition(" ")
            return grant in RENDERER_DEVICES or (node(spec) == render and re.fullmatch(r"[rwm]+", mode) is not None)
        results = []
        for app in apps:
            unit = renderer(app)
            shown = assignments([l for l in bound(f"{app}/devices", [*SHOW_DEVICES, unit]).out.splitlines() if l.strip()])
            grants = sorted(" ".join(g.split()) for g in shown.get("DeviceAllow", set()))
            beyond = [g for g in grants if not granted(g)]
            closed = shown.get("DevicePolicy") in ({"closed"}, {"strict"})
            results.append((shown.get("Id") == {unit} and closed and not beyond,
                            f"{unit}: DevicePolicy {sorted(shown.get('DevicePolicy', []))}, DeviceAllow {grants}, beyond "
                            f"the render node {render} and RENDERER_DEVICES: {beyond}"))
        return all_ok(results)

    def survivor() -> Outcome:
        """other-keeps-rendering (F5, qa round 5): after the first qube's renderer was killed, the client run in the
        second qube presented its frame, its first PRESENTED after the kill (fix 3 of update r6's live run: a frame
        shown before the kill says nothing of the second renderer without the first), and the second qube's own
        renderer accepted its submissions: the unit desktop.server_of finds for the second qube, which is not the unit
        killed, its journal read for its invocation alone (_SYSTEMD_INVOCATION_ID). R6-B10: the PRESENTED line is of the
        client's own nonce, and capture-1, tree-1 and xprop-1 were taken after it, before the ACK that ended the frame"""
        second, prefix = apps[-1], "after-kill/"
        target = renderer(apps[0])
        killed = bound("kill", ["systemctl", "kill", "--signal=SIGKILL", target])
        cmd, events = data.session(f"{prefix}client")
        if cmd.where != f"vm:{second}" or cmd.argv[:3] != ["qvm-run", "-p", second] or cmd.rc != 0:
            raise Unbound(f"{prefix}client: `{' '.join(cmd.argv[:3])}` on {cmd.where} exit {cmd.rc}, not the client run "
                          f"in {second} with exit 0")
        desktop.client_output(prefix, cmd, events)   # R6-R8: bound to its session as S04's client is (R6-A6)
        driver_arg = desktop.I915_DRIVER if intel else desktop.NOUVEAU_DRIVER if nvidia else None
        nonce, seq = desktop.client_nonces(cmd, driver_arg)[0], desktop.presents_and_acks(events)
        shown = next((ns for kind, ns, n in seq if kind == "PRESENTED" and n == nonce), None)
        ack = next((ns for kind, ns, _ in seq if kind == "ACK" and shown is not None and ns > shown), None)
        if shown is None or ack is None:
            return False, f"the client did not present and acknowledge its nonce {nonce}"
        if shown < killed.t1:
            return False, f"the client's PRESENTED of its nonce at {shown} came before the kill ended at {killed.t1}"
        label = bound(f"{prefix}label", ["qvm-prefs", second, "label"]).out.strip()
        for obs, argv in (("capture-1", ["xwd", "-root", "-silent"]), ("tree-1", ["xwininfo", "-root", "-tree"]),
                          ("xprop-1", lambda argv: argv[:2] == ["xprop", "-id"] and len(argv) == 3)):
            c = bound(prefix + obs, argv)
            if not shown <= c.t0 <= c.t1 <= ack:
                return False, (f"{prefix}{obs} [{c.t0}, {c.t1}] was not taken while the client's frame was on screen: from "
                               f"its PRESENTED at {shown}, after the kill, to the ACK at {ack}")
        frame = desktop.frame(data, prefix, 1, second, label, desktop.window_id(events), nonce)
        server = desktop.server_of(data, prefix, second)
        bound(f"{prefix}server-xid", ["xl", "domid", second])
        uuid = data.cmd(f"{prefix}server-uuid").out.strip().lower()
        unit = kv(bound(f"{prefix}server-unit", lambda argv: argv[:4] == ["systemctl", "show", "-p", "Id,InvocationID"]).out)
        alive = (UUID.fullmatch(uuid) is not None and unit.get("Id") != target,
                 f"the server unit {unit.get('Id')} of {second} (UUID {uuid!r}) is not the killed {target}")
        scope = f"_SYSTEMD_INVOCATION_ID={unit.get('InvocationID')}"
        with data.unjudged("whether AMD S11 uses kernel amdgpu_cs_ioctl tracing instead of RUST_LOG server-log"):
            amd_trace = not intel and not nvidia and any(
                data.exists(f"{prefix}{name}") for name in (
                    "amdgpu-trace.txt", "amdgpu-trace-clock.txt", "amdgpu-trace-stats.txt",
                    "server-pid.cmd.json", "server-pid.stdout"))
        kernel_trace = intel or amd_trace
        log = None if kernel_trace else bound(f"{prefix}server-log", ["journalctl", "-o", "short-monotonic", scope])
        # R6-R8: the second qube's server records, its journal too, were read after its client ended, and the
        # submissions counted came after the kill and after the client started
        early = [name for name in ("server-xid", "server-uuid", "server-unit", *(() if kernel_trace else ("server-log",)))
                 if data.clock(f"{prefix}{name}")[0] < cmd.t1]
        if early:
            raise Unbound(f"{prefix}: {', '.join(early)} read before the client ended at {cmd.t1}")
        if intel:
            pid = desktop.server_pid(data, prefix, (cmd.t1, 2 ** 63))
            later = [ns for ns, tgid, _ in desktop.i915_requests(data, prefix, (cmd.t0, cmd.t1))
                     if tgid == pid and ns >= max(killed.t1, cmd.t0)]
        elif amd_trace:
            pid = desktop.server_pid(data, prefix, (cmd.t1, 2 ** 63))
            later = [ns for ns, tgid, _ in desktop.amdgpu_submissions(data, prefix, (cmd.t0, cmd.t1))
                     if tgid == pid and ns >= max(killed.t1, cmd.t0)]
        else:
            later = [t for t in desktop.accepted_submissions(log.out, rep.vendor) if t >= max(killed.t1, cmd.t0)]
        bad_video = desktop.nouveau_video_violations((log.out if log else "") + "\n" + cmd.out + "\n" + cmd.err) if nvidia else []
        kind_label = ("i915 requests of its server" if intel
                      else "amdgpu_cs_ioctl submissions of its server" if amd_trace
                      else "accepted submissions")
        return all_ok([server, alive, frame.identity, frame.pixels,
                       (bool(later), f"{len(later)} {kind_label} after the kill"),
                       (not bad_video, f"forbidden nouveau video lines: {bad_video[:2]}")])

    def running(obs: str, unit: str) -> tuple[Cmd, dict[str, str]]:
        """A `systemctl show -p InvocationID,MainPID` record of the unit, bound (exit 0), that shows it running: a
        32-hex InvocationID and a main process"""
        rec = bound(obs, [*SHOW_INVOCATION, unit])
        shown = kv(rec.out)
        if not INVOCATION_ID.fullmatch(shown.get("InvocationID", "")) or shown.get("MainPID", "0") in ("", "0"):
            raise Unbound(f"{obs}: {unit} InvocationID {shown.get('InvocationID')!r} MainPID {shown.get('MainPID')!r}: "
                          "not running")
        return rec, shown

    def restart() -> Outcome:
        """restart-qubesd-survives (F5, qa round 5): `systemctl restart qubesd` exited 0; qubesd ran a new invocation
        after it, and the second qube's renderer the same invocation and main process before and after it; each read is
        on its side of the restart"""
        did, unit = bound("restart-qubesd", ["systemctl", "restart", "qubesd"]), renderer(apps[-1])
        (q0c, q0), (q1c, q1) = running("qubesd-before", "qubesd"), running("qubesd-after", "qubesd")
        (s0c, s0), (s1c, s1) = running("second-before", unit), running("second-after", unit)
        astray = [c.obs for c in (q0c, s0c) if c.t1 > did.t0] + [c.obs for c in (q1c, s1c) if c.t0 < did.t1]
        if astray:
            return False, f"{astray} not on their side of restart-qubesd [{did.t0}, {did.t1}]"
        ok = q0.get("InvocationID") != q1.get("InvocationID") and \
            (s0.get("InvocationID"), s0.get("MainPID")) == (s1.get("InvocationID"), s1.get("MainPID"))
        return ok, f"qubesd {q0.get('InvocationID')} -> {q1.get('InvocationID')}, renderer {s0} -> {s1}"

    def stale() -> Outcome:
        """Connecting to the killed renderer's socket fails, and that socket is what the probe asked for."""
        bound("stale-connect", lambda argv: len(argv) == 1 and argv[0].rsplit("/", 1)[-1] == PROBE)
        lines, path = probe(data, "stale-connect", "ACCESS"), SERVER_SOCKET.format(xid=xid(apps[0]))
        aimed = bool(lines) and all(r.get("path") == path for r in lines)
        return aimed and all(r.get("result") == "error" for r in lines), (
            f"connect to the killed backend's socket {path}: {[brief(r, ('path', 'result', 'errno')) for r in lines]}")

    def cross() -> Outcome:
        bound("cross-qube", lambda argv: argv[-1].rsplit("/", 1)[-1] == PROBE)
        lines, xa, xb = probe(data, "cross-qube"), xid(apps[0]), xid(apps[-1])
        restrict, op = first(lines, _key="RESTRICT"), first(lines, _key="OPEN")
        aimed = bool(restrict) and restrict.get("result") == "ok" and str(restrict.get("dom")) == xa \
            and op is not None and str(op.get("dom")) == xb
        return aimed and op.get("errno") == "EPERM", f"RESTRICT to d{xa}: {brief(restrict)}; OPEN of the other qube d{xb}: {brief(op)}"

    def end_states(names: list[str]) -> dict[str, dict[str, str]]:
        """unit -> what final-results, bound, shows of it once both qubes stopped: each of the six, in any order"""
        rec = bound("final-results", lambda argv: argv[:len(SHOW_RESULT)] == list(SHOW_RESULT)
                    and sorted(argv[len(SHOW_RESULT):]) == sorted(names))
        shown = {s.get("Id"): s for s in (kv(block) for block in rec.out.split("\n\n"))}
        if set(shown) != set(names):
            raise Unparseable(f"final-results shows {sorted(str(n) for n in shown)}, not the six units {sorted(names)}")
        return shown

    def killed_end(unit: str, errs: list[str]) -> list[str]:
        """Update r6 ruling 2: the renderer the test killed may end failed only when all of these hold; its problems
        otherwise. kill-target is read right before the kill, final-killed and final-killed-procs once both qubes
        stopped, and final-sockets' messages (errs) say which socket trees are gone."""
        kill = bound("kill", ["systemctl", "kill", "--signal=SIGKILL", unit])
        target = bound("kill-target", [*SHOW_UNIT, unit])
        before, after = kv(target.out), kv(bound("final-killed", [*SHOW_STATE, unit]).out)
        cgroup, procs = before.get("ControlGroup", ""), data.cmd("final-killed-procs")
        path, runtime = f"/sys/fs/cgroup{cgroup}/cgroup.procs", SOCKET_DIRS[0].format(xid=xid(apps[0]))
        before_kill = target.t1 <= kill.t0
        killed_by_it = (after.get("Result"), after.get("ExecMainCode"), after.get("ExecMainStatus")) == ("signal", CLD_KILLED, "9")
        invocation = before.get("InvocationID", "")
        same_invocation = INVOCATION_ID.fullmatch(invocation) is not None and after.get("InvocationID") == invocation
        same_main = before.get("MainPID", "0") not in ("", "0") and after.get("ExecMainPID") == before.get("MainPID")
        stopped = after.get("ActiveState") in ("inactive", "failed")
        no_process = cgroup.endswith("/" + unit) and procs.argv == ["cat", path] and procs.where == "dom0" and (
            procs.rc == 0 and not procs.out.strip() or procs.rc == 1 and set(procs.err.splitlines() or ["-"]) <= cat_missing(path))
        no_runtime = any(line in find_missing([runtime]) for line in errs)
        return [problem for ok, problem in (
            (before_kill, f"kill-target [{target.t0}, {target.t1}] was not read before the kill at {kill.t0}"),
            (killed_by_it, f"Result={after.get('Result')} ExecMainCode={after.get('ExecMainCode')} ExecMainStatus="
                           f"{after.get('ExecMainStatus')}, not signal, {CLD_KILLED} (killed) and 9 (SIGKILL)"),
            (same_invocation, f"InvocationID {after.get('InvocationID')!r}, not the invocation {before.get('InvocationID')!r} "
                              "that kill-target showed before the kill"),
            (same_main, f"ExecMainPID {after.get('ExecMainPID')!r}, not the main process {before.get('MainPID')!r} that "
                        "kill-target named"),
            (stopped, f"ActiveState {after.get('ActiveState')!r} SubState {after.get('SubState')!r}: still active or activating"),
            (no_process, f"final-killed-procs `{' '.join(procs.argv)}` on {procs.where} exit {procs.rc}: "
                         f"{procs.out.split()} {procs.err.strip()!r}, not the cgroup {cgroup!r} gone or empty"),
            (no_runtime, f"its runtime directory {runtime} is left"),
        ) if not ok]

    def clean() -> Outcome:
        """clean-after-stop (round 4; update r6 ruling 2): once both qubes stopped, no socket or socket tree is left; no
        unit is left but stopped, and the renderer the test killed alone may be left failed: killed by that SIGKILL, and
        nothing of it left (killed_end); every other unit ended with Result=success. R6-B10: final-units and
        final-sockets are S11's dom0 commands for the six units and four socket trees, taken after both qubes' stop-<app>
        (`qvm-shutdown --wait <app>`, exit 0) ended. R6-R8: both stops began after the cross-qube probe ended, and
        final-results, final-killed and final-killed-procs were taken after both stops ended too"""
        stops = [bound(f"stop-{app}", ["qvm-shutdown", "--wait", app]) for app in apps]
        stopped = max(stop.t1 for stop in stops)
        units, sockets = data.cmd("final-units"), data.cmd("final-sockets")
        names = [name for app in apps for name in unit_names(app)]
        dirs = [template.format(xid=xid(app)) for app in apps for template in SOCKET_DIRS]
        asked = (units.argv[:len(LIST_UNITS)] == list(LIST_UNITS) and sorted(units.argv[len(LIST_UNITS):]) == sorted(names)
                 and [*sockets.argv[:1], *sockets.argv[-2:]] == ["find", "-type", "s"] and sorted(sockets.argv[1:-2]) == sorted(dirs))
        after = units.where == sockets.where == "dom0" and min(units.t0, sockets.t0) >= stopped
        crossed = min(stop.t0 for stop in stops) >= data.clock("cross-qube")[1]   # R6-R8
        errs = [l for l in sockets.err.splitlines() if l.strip()]
        ran = units.rc == 0 and sockets.rc in (0, 1) and all(l in find_missing(dirs) for l in errs)
        if not ran:
            return False, f"final-units exit {units.rc}, final-sockets exit {sockets.rc}: {errs[:3]}"
        killed, found = renderer(apps[0]), [l for l in sockets.out.splitlines() if l.strip()]

        def at_rest(line: str) -> bool:
            cols = line.split()
            return len(cols) > 2 and cols[0] in names and cols[2] in (("failed", "inactive") if cols[0] == killed else ("inactive",))
        left = [l for l in units.out.splitlines() if l.strip() and not at_rest(l)]
        try:
            ended, problems = end_states(names), killed_end(killed, errs)
            late = [obs for obs in ("final-results", "final-killed", "final-killed-procs") if data.cmd(obs).t0 < stopped]
        except Missing as exc:
            return False, f"left after stopping both: {left}; how the units ended is not recorded: no {exc.rel}"
        others = [f"{name} ActiveState={s.get('ActiveState')} Result={s.get('Result')}" for name, s in ended.items()
                  if name != killed and (s.get("ActiveState"), s.get("Result")) != ("inactive", "success")]
        return asked and after and not found and not left and not others and not problems and crossed and not late, (
            f"left after stopping both: {left}; sockets left: {found}; not ended with Result=success: {others}; {killed}: "
            f"{'; '.join(problems) or 'killed by the test, nothing of it left'}; queried every service and socket tree: {asked}; "
            f"in dom0 after both qubes stopped: {after}; stops after the cross-qube probe: {crossed}; taken before both "
            f"stops ended: {late}")

    rep.check("services-per-app", lambda: all_ok([three(app) for app in apps]))
    rep.check("sandbox-uid", lambda: per_service(uid))
    rep.check("sandbox-capeff", lambda: per_service(capeff))
    rep.check("sandbox-nonewprivs", lambda: per_service(nnp))
    rep.check("sandbox-netns", lambda: per_service(netns))
    rep.check("sandbox-no-qubes-group", lambda: per_service(groups))
    rep.check("sandbox-fds", lambda: per_service(fds))
    for check in SOCKET_CHECKS:
        rep.check(check, pairs if check == "sandbox-sockets-pair" else lambda check=check: per_service(socket_check(check)))
    rep.check("render-node-intel" if intel else "render-node-nvidia" if nvidia else "render-node-amd", node_vendor)
    rep.check("renderer-device-policy", device_policy)
    rep.check("sibling-properties", sibling_properties)
    rep.check("sibling-denied", lambda: access("sibling-probe", "error"))
    rep.check("root-baseline-allowed", lambda: access("root-baseline", "ok"))
    rep.check("other-keeps-rendering", survivor)
    rep.check("stale-socket-rejected", stale)
    rep.check("restart-qubesd-survives", restart)
    rep.check("cross-qube-denied", cross)
    def quiet(obs: str, argv: list[str], rcs: tuple[int, ...] = (0,)) -> tuple[Cmd, str]:
        """r10 (review 3 F3, round 8): an r10 record of S11's command in dom0 that exited in `rcs` and printed nothing on
        stderr, and "" for it; otherwise the problem, with what the command printed there (qvm-features reports qubesd's
        errors on stderr, with exit 1)"""
        c = data.cmd(obs)
        if c.argv == argv and c.where == "dom0" and c.rc in rcs and not c.err.strip():
            return c, ""
        return c, f"{obs}: `{' '.join(c.argv)}` on {c.where} exit {c.rc}, stderr {c.err.strip()[:200]!r}"

    def killed_not_blocked() -> Outcome:
        """r10 (round 8, gpuhang r9 BLAME-DESIGN.md v3.1): killing the renderer without a kernel GPU hang record leaves
        its qube unblocked — only qubes-virtgpu-observer.service sets gpu-blocked on a real hang record. final-blocked
        (`qvm-features <first app> gpu-blocked`), read in dom0 once both qubes' stops ended with each clock in order
        (review 4 F4), must confirm the qube remains unblocked under H2's contract: exit 1 or 0 with empty stdout and
        empty stderr; any non-empty stdout or stderr, wrong argv/where, bad ordering, or other exit status fails."""
        stopped = max(bound(f"stop-{app}", ["qvm-shutdown", "--wait", app]).t1 for app in apps)
        value, unread = quiet("final-blocked", ["qvm-features", apps[0], "gpu-blocked"], (0, 1))
        if unread:
            return False, unread
        ordered = stopped <= value.t0 <= value.t1
        return not value.out.strip() and ordered, (
            f"final-blocked {value.out.strip()!r}, expected empty (unblocked: exit 1 or 0 with empty stdout and stderr); "
            f"read after both stops, from its start to its end: {ordered}")

    def frontend_binding() -> Outcome:
        """r10 (sechost-sync2 round 4, unit 663037ba): the frontend unit bound to its filter alone, started after it and
        the GPU server and stopping both; review 4 F3 and round 6 (review 5 F2): exactly so. Each qube's frontend unit, its
        XenStore filter and its GPU server, as <app>/frontend-deps (`systemctl show -p <SHOW_BINDING's properties> <the
        frontend> <the filter> <the server>`) showed them, quiet, have exactly rc3's dependencies, mount paths and
        settings (binding_differences), with the dependencies on their mount paths' mount units that systemd adds as
        <app>/frontend-mounts (SHOW_MOUNTS) shows those units, quiet: nothing missing and nothing more, so that no unit but
        its filter stops, restarts or starts the frontend, directly or through the filter, and nothing restarts a server
        that ended. Round 7 (review 6 F1, F2): and so do the slices of their templates, which hold them and the other
        qubes' instances (instances), and the hang observer that the server wants, with no drop-in but those of every
        unit of their type, so that no unit stops a slice or ends the frontend on a timer. The detail names every
        difference"""
        rows = []
        for app in apps:
            x = xid(app)
            units = binding_units(x)
            rec, problem = quiet(f"{app}/frontend-deps", [*SHOW_BINDING, *(units[kind] for kind in BINDING_ORDER)])
            mounts, unread = quiet(f"{app}/frontend-mounts", [*SHOW_MOUNTS, *mount_units(x)])
            if problem or unread:
                rows.append((False, "; ".join(p for p in (problem, unread) if p)))
                continue
            facts = mount_facts(mounts.out, mount_units(x))
            blocks = show_blocks(rec.out, [units[kind] for kind in BINDING_ORDER], tuple(SHOW_BINDING[3].split(",")))
            shown = dict(zip(BINDING_ORDER, blocks))
            members = {kind: instances(shown[f"{kind}-slice"]["SliceOf"], units[kind]) for kind, _ in SERVICES}
            video_unit = VIDEO_HOST.format(xid=x)
            fe_after = set(show_words(shown["frontend"]["After"]) or ())
            fe_stop = set(show_words(shown["frontend"]["PropagatesStopTo"]) or ())
            rc5_video = video_unit in fe_after and video_unit in fe_stop
            problems = [p for kind, block in zip(BINDING_ORDER, blocks) for p in binding_differences(
                kind, units, x, block, facts, members, rc5_video=rc5_video)]
            rows.append((not problems, f"{app}: " + ("; ".join(problems) or (
                f"{units['frontend']}, {units['filter']} and {units['renderer']}, their slices and {OBSERVER} have exactly "
                f"{'r10-rc5' if rc5_video else 'rc3'}'s dependencies, mount paths and settings, and only drop-ins of every unit of their type"))))
        return bool(rows) and all(ok for ok, _ in rows), "; ".join(detail for _, detail in rows)

    rep.check("clean-after-stop", clean)
    # r10: only a record collected for the r10 window has any of R10_RECORDS; the r9 records have none, and one record
    # removed from an r10 one still leaves the others
    with data.unjudged("which checks apply: killed-qube-not-blocked and frontend-binding judge a record that has any of "
                       "R10_RECORDS"):
        r10 = any(data.exists(f"{rel.format(app=app)}.cmd.json") for rel in R10_RECORDS for app in apps)
    if r10:
        rep.check("killed-qube-not-blocked", killed_not_blocked)
        rep.check("frontend-binding", frontend_binding)
    rep.publish("isolation.json", json.dumps({c["id"]: {"ok": c["ok"], "detail": c["detail"]} for c in rep.checks}, indent=1) + "\n")
