"""S11 positive sets: two apps' three services each, their sandbox, killing one, restarting qubesd.

Hand-chosen: UIDs (systemd's dynamic range 61184-65519), GIDs, PIDs, inode numbers, invocation IDs,
errnos of the sandboxed probe (EPERM from DevicePolicy=closed, EACCES on the root-owned grant device,
ENOENT under TemporaryFileSystem=/run), times. Formats: the qubes lane's three units per domain ID and their
descriptors (qubes/HANDOFF.md, units/*.service); RENDERER_SHOW is systemd 256.17's `systemctl show` output, in
its own order, for the lane's qubes-virtgpu-host@.service (captured in a Fedora 41 container from that unit with a
stand-in ExecStart; ProtectClock=yes adds the DeviceAllow=char-rtc line). Second implementation: gpu-b's frame
after the kill is vk-nonce-present --expect output (d_data/nonce-1414213562.ppm) inside a d_xwd capture.

Two sets: `basic`, whose renderers hold two descriptors of the render node (libdrm_amdgpu's
amdgpu_device_initialize() dups the fd), and `single-render-fd`, whose renderers hold one. The round-2 item
negatives are copies of the second, the one round 1's verifier can also judge; its expect.json keeps round 1's
renderer_unit_glob for that verifier, which nothing in round 2 reads.

Update r6's live run (bare-metal Qubes R4.3) adds two: `fd-store`, the units' descriptor stores (finding G: every unit
declares one, and the launcher stores the frontend's connection to its XenStore filter and the filter's listener with
FDSTORE=1, so pid 1 holds both as well; STORES), and `inet-icmp6`, dom0's init-namespace inet listing of that run,
whose NetworkManager ICMPv6 raw socket `ss -w` names icmp6 (R6_INIT_INET). `basic`'s units declare no store.

`r6-synthetic-success` is synthetic, derived from that run's S11 record, for the orchestrator's rulings 1 and 2 on it:
`fd-store`'s stores, the renderer's socketpair with its frontend as r6 shows it (the renderer's end on fd 20, which the
frontend holds as fd 39 too: the backend-request channel's tx_sock, which A40 accepts; the frontend's end on fds 40,
42 and 44; PAIR_ENDS), and r6's final list-units with finding B fixed: the killed renderer failed, every other unit
inactive with Result=success. Its S11-r6-request-* negatives are A40's edges. Every set records each unit's state
after its listings (state-<n>), the killed renderer right before the kill (kill-target) and once both qubes stopped
(final-killed: Result=signal, ExecMainCode=2, ExecMainStatus=9, as systemd 255 shows a unit whose main process got
SIGKILL; final-killed-procs: its cgroup gone). Its negatives, S11-r6-*, each differ from it in one defect.

R6-B9 adds, to every set, each renderer unit's DevicePolicy and DeviceAllow (`<app>/devices`: RENDERER_SHOW's lines of
those) and dom0's `ls -l /dev/dri` (`dri-nodes`, coreutils' format in the C locale): the AMD GPU's card1 and renderD128 and
the udev link qubes-virtgpu-render that RENDERER_SHOW's DeviceAllow names, and in every set but r6-synthetic-success a
second GPU (card2, renderD129; hand-chosen), whose nodes collect adds to the probes' paths (EPERM in the sibling, from
DevicePolicy=closed).

Every service's fds 1 and 2 are its journald stdout stream (StandardOutput=journal, decision 4 as amended for qa
round 3b): systemd connects the client end in dom0's init namespace before the service enters its own, as a
PrivateNetwork=yes transient unit showed on the build host (qa lane evidence/r3b/realshapes/).
"""
from pathlib import Path

import json
import re
import shutil

from casedir import CaseDir, make_negative
from d_common import MS, NONCE_S11, RENDER_NODE, S, UUID, fresh, services, socket_dirs, socket_path
import d_formats as fmt
import d_s04
import m_tracefs

FLAGS = {"apps": "gpu-a,gpu-b", "kill_one": True, "restart_qubesd": True, "probe_sandbox": True}
ARGV = ["lend-qa", "S11", "collect", "--apps", "gpu-a,gpu-b", "--kill-one", "--restart-qubesd", "--probe-sandbox"]
XID = {"gpu-a": 12, "gpu-b": 21}
QUBES_GID, VIRTGPU_GID, RENDER_GID = 977, 978, 105
INIT_NETNS = "net:[4026531840]"
SS_INET = ("ss", "-t", "-u", "-w", "-a", "-n", "-e", "-p", "-H")
#: per app and kind: (comm, PID, UID, net namespace). The filter and frontend have dynamic groups (GID = UID).
PROCS = {
    "gpu-a": {"renderer": ("qubes-virtgpu-h", 4711, 61873, "net:[4026532917]"),
              "filter": ("qubes-virtgpu-x", 4703, 62209, "net:[4026532913]"),
              "frontend": ("xen-vhost-front", 4719, 61921, "net:[4026532921]")},
    "gpu-b": {"renderer": ("qubes-virtgpu-h", 4891, 62447, "net:[4026533100]"),
              "filter": ("qubes-virtgpu-x", 4883, 64117, "net:[4026533096]"),
              "frontend": ("xen-vhost-front", 4899, 63305, "net:[4026533104]")},
}
SENSITIVE = ["/dev/xen/privcmd", "/dev/xen/evtchn", "/dev/xen/xenbus", "/dev/xen/gntdev", "/dev/dri/card1",
             "/run/xenstored/socket", "/var/run/qubesd.sock", socket_path(XID["gpu-a"])]
SIBLING_ERRNO = {"/dev/xen/privcmd": "EPERM", "/dev/xen/evtchn": "EPERM", "/dev/xen/xenbus": "EPERM",
                 "/dev/xen/gntdev": "EACCES", "/dev/dri/card1": "EPERM", "/run/xenstored/socket": "ENOENT",
                 "/var/run/qubesd.sock": "ENOENT", socket_path(XID["gpu-a"]): "ENOENT", "/dev/dri/card2": "EPERM",
                 "/dev/dri/renderD129": "EPERM"}
#: R6-R7: the probe's transient unit, which collect names with 16 random hex digits
SIBLING_UNIT = "lend-qa-sibling-5f0c1e8a2b7d4c96.service"
#: R6-B9: dom0's /dev/dri with the AMD GPU alone (r6-synthetic-success) and with a second GPU (the other sets)
DRI_ONE = ("total 0\n"
           "drwxr-xr-x  2 root root         80 Dec 10 09:41 by-path\n"
           "crw-rw----+ 1 root video  226,   1 Dec 10 09:41 card1\n"
           "lrwxrwxrwx  1 root root         10 Dec 10 09:41 qubes-virtgpu-render -> renderD128\n"
           "crw-rw-rw-+ 1 root render 226, 128 Dec 10 09:41 renderD128\n")
DRI_TWO = ("total 0\n"
           "drwxr-xr-x  2 root root         80 Dec 10 09:41 by-path\n"
           "crw-rw----+ 1 root video  226,   1 Dec 10 09:41 card1\n"
           "crw-rw----+ 1 root video  226,   2 Dec 10 09:41 card2\n"
           "lrwxrwxrwx  1 root root         10 Dec 10 09:41 qubes-virtgpu-render -> renderD128\n"
           "crw-rw-rw-+ 1 root render 226, 128 Dec 10 09:41 renderD128\n"
           "crw-rw-rw-+ 1 root render 226, 129 Dec 10 09:41 renderD129\n")
SECOND_GPU = ["/dev/dri/card2", "/dev/dri/renderD129"]   # what collect adds to the probes' paths from DRI_TWO
EXPECT = {"render_node": RENDER_NODE, "sensitive_paths": SENSITIVE}
ROUND1_EXPECT = {"renderer_unit_glob": "qubes-virtgpu-host@*.service"}
#: the case's section of the context file, which collect copies to private/context.json: the qubes lane keys the
#: renderer unit and its socket by the domain ID; collect appends the first app's socket to sensitive_paths
CONTEXT = {"server_unit": "qubes-virtgpu-host@{xid}.service", "socket_path": "/run/qubes-virtgpu/{xid}/gpu.sock0"}
#: the properties lend-qa's collector asks `systemctl show` for, in its order
SHOW_QUERY = ("Id", "ActiveState", "DynamicUser", "User", "Group", "SupplementaryGroups", "UMask", "CapabilityBoundingSet",
              "AmbientCapabilities", "NoNewPrivileges", "PrivateNetwork", "RestrictAddressFamilies", "PrivateDevices",
              "DevicePolicy", "DeviceAllow", "TemporaryFileSystem", "BindPaths", "BindReadOnlyPaths", "ReadWritePaths",
              "ReadOnlyPaths", "InaccessiblePaths", "ProtectSystem", "ProtectHome", "PrivateTmp", "ProtectProc",
              "ProcSubset", "ProtectKernelTunables", "ProtectKernelModules", "ProtectKernelLogs", "ProtectControlGroups",
              "ProtectClock", "ProtectHostname", "RestrictNamespaces", "RestrictRealtime", "RestrictSUIDSGID",
              "LockPersonality", "MemoryDenyWriteExecute", "SystemCallArchitectures", "SystemCallFilter", "PrivateUsers",
              "PrivateIPC", "RemoveIPC", "KeyringMode")
RENDERER_SHOW = """DevicePolicy=closed
DeviceAllow=char-rtc r
DeviceAllow=/dev/xen/gntdev rw
DeviceAllow=/dev/dri/qubes-virtgpu-render rw
UMask=0007
CapabilityBoundingSet=
AmbientCapabilities=
User=qubes-virtgpu-host-{xid}
Group=qubes-virtgpu
DynamicUser=yes
RemoveIPC=yes
SupplementaryGroups=render
ReadWritePaths=
ReadOnlyPaths=
InaccessiblePaths=
PrivateTmp=yes
PrivateDevices=no
ProtectClock=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
PrivateNetwork=yes
PrivateUsers=no
PrivateIPC=no
ProtectHome=yes
ProtectSystem=strict
NoNewPrivileges=yes
SystemCallFilter=~
SystemCallArchitectures=native
LockPersonality=yes
RestrictAddressFamilies=AF_UNIX
MemoryDenyWriteExecute=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
RestrictNamespaces=yes
BindPaths=/run/qubes-virtgpu/{xid}:/run/qubes-virtgpu/{xid}:rbind
BindReadOnlyPaths=/run/systemd/notify:/run/systemd/notify:rbind /run/qubes-virtio-gpu/{xid}:/run/qubes-virtio-gpu/{xid}:rbind
TemporaryFileSystem=/run
KeyringMode=private
ProtectProc=invisible
ProcSubset=all
ProtectHostname=yes
Id=qubes-virtgpu-host@{xid}.service
ActiveState=active
"""


def devices_show(xid: int) -> str:
    """`systemctl show -p Id,DevicePolicy,DeviceAllow` of a renderer unit: RENDERER_SHOW's lines of those, in its order"""
    return "".join(line + "\n" for line in RENDERER_SHOW.format(xid=xid).splitlines()
                   if line.split("=", 1)[0] in ("Id", "DevicePolicy", "DeviceAllow"))


def access(path: str, result: str | None) -> str:
    mode = "connect" if path.endswith((".sock", "/socket", ".sock0")) else "open"
    tail = "result=ok" if result is None else f"result=error errno={result}"
    return f"ACCESS path={path} mode={mode} {tail}\n"


def identity(vm: str, kind: str) -> tuple[str, str, int, list[int]]:
    """(user, group, GID, supplementary groups) of a service, as the unit files give them"""
    uid, xid = PROCS[vm][kind][2], XID[vm]
    return {"renderer": (f"qubes-virtgpu-host-{xid}", "qubes-virtgpu", VIRTGPU_GID, [RENDER_GID, VIRTGPU_GID]),
            "filter": (f"qubes-virtgpu-xenstore-{xid}", f"qubes-virtgpu-xenstore-{xid}", uid, []),
            "frontend": (f"xen-vhost-frontend-{xid}", f"xen-vhost-frontend-{xid}", uid, [VIRTGPU_GID])}[kind]


def base_inode(vm: str) -> int:
    return 51013 + 211 * XID[vm]


def ss_row(netid: str, state: str, path: str, inode: int, peer: int, users: str = "") -> str:
    """One line of `ss -x -a -n -p -H`, as iproute2 6.15 prints it (seen on the build host): the local path right-aligned
    and its inode, then * for the peer (ss's netlink mode never names it) and the peer's inode, then the owners."""
    return f"{netid} {state:<6} 0      {4096 if state == 'LISTEN' else 0:<6} {path:>50} {inode:<8} * {peer:<8} {users}".rstrip() + "\n"


def owner(vm: str, kind: str, fd: int) -> str:
    comm, pid = PROCS[vm][kind][:2]
    return f'users:(("{comm}",pid={pid},fd={fd}))'


def owners(vm: str, *held: tuple[str, int]) -> str:
    """ss's owners of a socket that several of the app's services hold: (kind, fd) each"""
    return "users:(" + ",".join(f'("{PROCS[vm][kind][0]}",pid={PROCS[vm][kind][1]},fd={fd})' for kind, fd in held) + ")"


#: update r6's record: the renderer's socketpair with its frontend, both ends in the frontend's namespace, as offsets
#: from base_inode (the renderer's end, the frontend's end); the renderer holds its end as fd 20, the frontend its own
#: as fds 40, 42 and 44 and the renderer's end as fd 39, the backend-request channel's tx_sock (A40)
PAIR_ENDS = (87, 88)
RENDERER_PAIR_FD, FRONTEND_PAIR_FDS = 20, {39: 87, 40: 88, 42: 88, 44: 88}


def pair_rows(vm: str) -> tuple[str, str]:
    """the rows of the renderer's end and of the frontend's end of the app's renderer-frontend socketpair"""
    b, (mine, theirs) = base_inode(vm), PAIR_ENDS
    return (ss_row("u_str", "ESTAB", "*", b + mine, b + theirs, owners(vm, ("renderer", RENDERER_PAIR_FD), ("frontend", 39))),
            ss_row("u_str", "ESTAB", "*", b + theirs, b + mine, owners(vm, *(("frontend", fd) for fd in (40, 42, 44)))))


#: when each app's units started, from which their InvocationIDs derive (S04's journals use the same clock)
STARTED = {"gpu-a": 1800 * S + 102_455_000, "gpu-b": 1830 * S + 88_210_000}
UNIT_OFFSET = {"filter": 0, "renderer": 301 * MS, "frontend": 806 * MS}
#: the properties collect shows of a unit after its listings and of the killed renderer once both qubes stopped
STATE_PROPS = "Id,InvocationID,ControlGroup,MainPID,ActiveState,SubState,Result,ExecMainCode,ExecMainStatus,ExecMainPID"


def invocation(vm: str, kind: str) -> str:
    return f"{PROCS[vm][kind][1]:08x}{STARTED[vm] + UNIT_OFFSET[kind]:024x}"[-32:]


def unit_of(vm: str, kind: str) -> str:
    return next(name for name, k, _ in services(XID[vm]) if k == kind)


def state_show(vm: str, kind: str, **changed) -> str:
    """`systemctl show -p STATE_PROPS` of the app's running unit of that kind, with the properties `changed` changed"""
    pid, name = PROCS[vm][kind][1], unit_of(vm, kind)
    return fmt.systemctl_show({"MainPID": pid, "Result": "success", "ExecMainPID": pid, "ExecMainCode": 0, "ExecMainStatus": 0,
                               "ControlGroup": cgroup(name), "Id": name, "ActiveState": "active", "SubState": "running",
                               "InvocationID": invocation(vm, kind), **changed})


def r6_listing(running: tuple[str, ...] = ()) -> str:
    """r6's final list-units with finding B fixed: the killed renderer failed, every other unit inactive; the units in
    `running` still active"""
    killed = unit_of("gpu-a", "renderer")

    def state(name: str) -> tuple[str, str]:
        return ("active", "running") if name in running else ("failed", "failed") if name == killed else ("inactive", "dead")
    return fmt.list_units([(name, "loaded", *state(name), desc)
                           for name, _, desc in sorted(services(XID["gpu-a"]) + services(XID["gpu-b"]))])


#: the descriptors pid 1 holds for each app's units in `fd-store`, from the first one up
PID1_FD = {"gpu-a": 97, "gpu-b": 107}


def with_pid1(users: str, fd: int) -> str:
    """ss's owners of a socket that pid 1 holds as well, as a unit's descriptor store does; ss lists pid 1 last"""
    return users[:-1] + f',("systemd",pid=1,fd={fd}))'


def unix_tables(vm: str, fd_store: bool = False, pair: bool = False) -> tuple[dict[str, str], str]:
    """(kind -> ss rows of the service's own network namespace, the app's rows in dom0's init namespace). The renderer
    makes its listener and accepts the frontend there; the frontend connects to it from its own namespace. The filter
    (RestrictAddressFamilies=none) holds only sockets its root launcher made in the init namespace: its listener, and the
    accepted end of the frontend's XenStore stream, whose other end the launcher passes to the frontend. With fd_store
    (update r6's units), pid 1 holds the listener and that other end as well: the launcher stored them (STORES). With pair
    (update r6's record), the frontend's namespace also has the renderer's socketpair with the frontend (pair_rows)."""
    b, xs = base_inode(vm), socket_dirs(XID[vm])[1] + "/sock"

    def held(users: str, fd: int) -> str:
        return with_pid1(users, PID1_FD[vm] + fd) if fd_store else users
    own = {"renderer": ss_row("u_str", "LISTEN", socket_path(XID[vm]), b + 9, 0, owner(vm, "renderer", 5))
           + ss_row("u_str", "ESTAB", socket_path(XID[vm]), b + 84, b + 83, owner(vm, "renderer", 8)),
           "filter": "",
           "frontend": ss_row("u_str", "ESTAB", "*", b + 83, b + 84, owner(vm, "frontend", 7))
           # a socketpair whose ends the frontend holds both (fds 9 and 10): the shape decision F4 accepts
           + ss_row("u_str", "ESTAB", "*", b + 85, b + 86, owner(vm, "frontend", 9))
           + ss_row("u_str", "ESTAB", "*", b + 86, b + 85, owner(vm, "frontend", 10))
           + ("".join(pair_rows(vm)) if pair else "")}
    init = (ss_row("u_str", "LISTEN", xs, b + 71, 0, held(owner(vm, "filter", 5), 0))
            + ss_row("u_str", "ESTAB", xs, b + 73, b + 72, owner(vm, "filter", 6))
            + ss_row("u_str", "ESTAB", "*", b + 72, b + 73, held(owner(vm, "frontend", 6), 4))
            + "".join(journal_rows(vm, kind) for kind in JOURNAL_OFFSET))
    return own, init


#: per kind: the client end of the service's journald stdout stream, as an offset from base_inode; journald's
#: accepted end is the next inode
JOURNAL_OFFSET = {"renderer": 100, "filter": 102, "frontend": 104}


def journal_client(vm: str, kind: str) -> int:
    return base_inode(vm) + JOURNAL_OFFSET[kind]


def journal_rows(vm: str, kind: str) -> str:
    """The service's journald stdout stream in dom0's init namespace: the client end, which the service holds as fds 1
    and 2, and journald's accepted end, which carries the listener's path."""
    client, (comm, pid) = journal_client(vm, kind), PROCS[vm][kind][:2]
    journald_fd = {"gpu-a": 41, "gpu-b": 44}[vm] + list(JOURNAL_OFFSET).index(kind)
    return (ss_row("u_str", "ESTAB", "*", client, client + 1, f'users:(("{comm}",pid={pid},fd=1),("{comm}",pid={pid},fd=2))')
            + ss_row("u_str", "ESTAB", "/run/systemd/journal/stdout", client + 1, client,
                     f'users:(("systemd-journal",pid=402,fd={journald_fd}))'))


#: dom0's own sockets in the init namespace: xenstored's and qubesd's listeners, qmemman's connection to xenstored,
#: journald's stdout listener, the journal stream of qubesd's stdout and stderr, journald's native and syslog sockets,
#: qubesd's connection to the native one, sudo's to the syslog one and qui-domains' to qubesd.sock. One-file negatives
#: hand the last three to gpu-a's renderer (S11-journal-native, -dev-log, -qubesd-socket), and S11-xenstored-socket
#: xenstored's end to its frontend
JOURNAL_CLIENT, JOURNAL_SERVER, NATIVE_LISTENER, DEVLOG_LISTENER = 40213, 40214, 12371, 12373
NATIVE_CLIENT, DEVLOG_CLIENT, QUBESD_CLIENT, QUBESD_ACCEPTED = 40221, 40223, 40225, 40226
XENSTORED_CLIENT, XENSTORED_ACCEPTED = 31101, 31102
INIT_ROWS = (ss_row("u_str", "LISTEN", "/run/xenstored/socket", 31007, 0, 'users:(("xenstored",pid=901,fd=7))')
             + ss_row("u_str", "ESTAB", "*", XENSTORED_CLIENT, XENSTORED_ACCEPTED, 'users:(("qmemmand",pid=2107,fd=5))')
             + ss_row("u_str", "ESTAB", "/run/xenstored/socket", XENSTORED_ACCEPTED, XENSTORED_CLIENT,
                      'users:(("xenstored",pid=901,fd=19))')
             + ss_row("u_str", "LISTEN", "/var/run/qubesd.sock", 40209, 0, 'users:(("qubesd",pid=2931,fd=6))')
             + ss_row("u_str", "LISTEN", "/run/systemd/journal/stdout", 12369, 0,
                      'users:(("systemd-journal",pid=402,fd=3),("systemd",pid=1,fd=49))')
             + ss_row("u_str", "ESTAB", "*", JOURNAL_CLIENT, JOURNAL_SERVER,
                      'users:(("qubesd",pid=2931,fd=1),("qubesd",pid=2931,fd=2))')
             + ss_row("u_str", "ESTAB", "/run/systemd/journal/stdout", JOURNAL_SERVER, JOURNAL_CLIENT,
                      'users:(("systemd-journal",pid=402,fd=31))')
             + ss_row("u_dgr", "ESTAB", "/run/systemd/journal/socket", NATIVE_LISTENER, 0,
                      'users:(("systemd-journal",pid=402,fd=4),("systemd",pid=1,fd=47))')
             + ss_row("u_dgr", "ESTAB", "/run/systemd/journal/dev-log", DEVLOG_LISTENER, 0,
                      'users:(("systemd-journal",pid=402,fd=5),("systemd",pid=1,fd=48))')
             + ss_row("u_dgr", "ESTAB", "*", NATIVE_CLIENT, NATIVE_LISTENER, 'users:(("qubesd",pid=2931,fd=11))')
             + ss_row("u_dgr", "ESTAB", "*", DEVLOG_CLIENT, DEVLOG_LISTENER, 'users:(("sudo",pid=5120,fd=4))')
             + ss_row("u_str", "ESTAB", "*", QUBESD_CLIENT, QUBESD_ACCEPTED, 'users:(("qui-domains",pid=3377,fd=9))')
             + ss_row("u_str", "ESTAB", "/var/run/qubesd.sock", QUBESD_ACCEPTED, QUBESD_CLIENT,
                      'users:(("qubesd",pid=2931,fd=14))'))
#: `ss -t -u -w -a -n -e -p -H` (iproute2 6.15's row shape, seen on the build host) in dom0's init namespace: one
#: loopback UDP socket of a dom0 process, which negative S11-inet-socket hands to gpu-a's renderer. The services' own
#: namespaces (PrivateNetwork=yes) hold none.
INET_SPARE = 40231
INIT_INET = ("udp   UNCONN 0      0                  127.0.0.1:43117          0.0.0.0:*     "
             f'users:(("python3",pid=5207,fd=3)) ino:{INET_SPARE} sk:3c cgroup:/user.slice/user-1000.slice <->\n')
#: update r6's live run, dom0's init namespace (bare-metal Qubes R4.3, iproute2's row shape there): NetworkManager's
#: ICMPv6 raw socket, which -w names icmp6, and its DHCP client; sshd's two listeners and four ssh connections. Taken
#: from the run's redacted copy, whose addresses are <addr>; the generator writes documentation addresses (RFC 5737) by
#: role in their place and in place of sshd's IPv4 wildcard, so the repository holds no address of the lab
R6_ROLES = {"dom0": "192.0.2.10", "dhcp": "192.0.2.1", "client": "192.0.2.20", "any": "192.0.2.0"}
R6_INIT_INET = "".join(row.format(**R6_ROLES) + "\n" for row in (
    'icmp6 UNCONN 0      0                          *:58              *:*     '
    'users:(("NetworkManager",pid=2035,fd=26))                               ino:17616 sk:328a '
    'cgroup:/system.slice/NetworkManager.service v6only:0 <->         ',
    'udp   ESTAB  0      0      {dom0}%enp6s0:68 {dhcp}:67    '
    'users:(("NetworkManager",pid=2035,fd=25))                               ino:8150 sk:328b '
    'cgroup:/system.slice/NetworkManager.service <->                   ',
    'tcp   LISTEN 0      128                  {any}:22        {any}:*     '
    'users:(("sshd",pid=2250,fd=7))                                          ino:17414 sk:328c '
    'cgroup:/system.slice/sshd.service <->                            ',
    'tcp   ESTAB  0      0             {dom0}:22  {client}:33654 '
    'users:(("sshd-session",pid=3949,fd=4),("sshd-session",pid=3852,fd=4))   '
    'timer:(keepalive,71min,0) ino:24943 sk:328d cgroup:/system.slice/sshd.service <->  ',
    'tcp   ESTAB  0      0             {dom0}:22  {client}:33638 '
    'users:(("sshd-session",pid=3884,fd=4),("sshd-session",pid=3804,fd=4))   '
    'timer:(keepalive,71min,0) ino:24870 sk:328e cgroup:/system.slice/sshd.service <->  ',
    'tcp   ESTAB  0      0             {dom0}:22 {client}:30858 '
    'users:(("sshd-session",pid=30166,fd=4),("sshd-session",pid=30156,fd=4)) '
    'timer:(keepalive,119min,0) ino:209548 sk:6008 cgroup:/system.slice/sshd.service <->',
    'tcp   ESTAB  0      0             {dom0}:22  {client}:33620 '
    'users:(("sshd-session",pid=3820,fd=4),("sshd-session",pid=3765,fd=4))   '
    'timer:(keepalive,71min,0) ino:24834 sk:3290 cgroup:/system.slice/sshd.service <->  ',
    'tcp   LISTEN 0      128                     [::]:22           [::]:*     '
    'users:(("sshd",pid=2250,fd=8))                                          ino:17416 sk:3292 '
    'cgroup:/system.slice/sshd.service v6only:1 <->                   '))


def fd_table(vm: str, kind: str, dup_render: bool, pair: bool = False) -> list[tuple[int, str, str]]:
    """stdout and stderr are the service's journald stdout stream (StandardOutput=journal), the one connection out of
    the qube's socket trees that decision 4, as amended for qa round 3b, accepts, and only on fds 1 and 2."""
    inode, stream = base_inode(vm), f"socket:[{journal_client(vm, kind)}]"
    common = [(0, "lr-x------", "/dev/null"), (1, "lrwx------", stream), (2, "lrwx------", stream)]
    if kind == "renderer":
        return common + [(3, "lrwx------", "/dev/xen/gntdev"), (4, "lrwx------", RENDER_NODE),
                         (5, "lrwx------", f"socket:[{inode + 9}]"), (6, "lrwx------", "anon_inode:[eventfd]"),
                         (7, "lrwx------", "anon_inode:[eventpoll]"), (8, "lrwx------", f"socket:[{inode + 84}]")] \
            + ([(9, "lrwx------", RENDER_NODE)] if dup_render else []) \
            + ([(RENDERER_PAIR_FD, "lrwx------", f"socket:[{inode + PAIR_ENDS[0]}]")] if pair else [])
    if kind == "filter":
        return common + [(3, "lrwx------", "/dev/xen/xenbus"), (5, "lrwx------", f"socket:[{inode + 71}]"),
                         (6, "lrwx------", f"socket:[{inode + 73}]")]
    return common + [(3, "lrwx------", "/dev/xen/privcmd"), (4, "lrwx------", "/dev/xen/evtchn"),
                     (5, "lrwx------", "/dev/xen/gntdev"), (6, "lrwx------", f"socket:[{inode + 72}]"),
                     (7, "lrwx------", f"socket:[{inode + 83}]"), (8, "lrwx------", "anon_inode:[eventfd]"),
                     (9, "lrwx------", f"socket:[{inode + 85}]"), (10, "lrwx------", f"socket:[{inode + 86}]")] \
        + ([(fd, "lrwx------", f"socket:[{inode + end}]") for fd, end in FRONTEND_PAIR_FDS.items()] if pair else [])


#: update r6's units (finding G): per kind, FileDescriptorStoreMax and what the launcher stores in it, by name: a Xen
#: device node, or a socket of the app's, as an offset from base_inode (the filter's listener, the frontend's end of
#: its XenStore stream)
STORES = {"filter": (2, (("xenbus", "/dev/xen/xenbus"), ("listen", 71))),
          "renderer": (1, (("gntdev", "/dev/xen/gntdev"),)),
          "frontend": (4, (("xenbus", 72), ("gntdev", "/dev/xen/gntdev"), ("evtchn", "/dev/xen/evtchn"),
                           ("privcmd", "/dev/xen/privcmd")))}
#: each Xen device node's inode on devtmpfs and its misc device minor
XEN_DEVICES = {"/dev/xen/xenbus": (1043, 121), "/dev/xen/gntdev": (1046, 122), "/dev/xen/evtchn": (1049, 123),
               "/dev/xen/privcmd": (1052, 124)}


def store_records(vm: str, kind: str, unit: str, fd_store: bool) -> tuple[str, tuple[int, str, str]]:
    """(`systemctl show -p FileDescriptorStoreMax,NFileDescriptorStore`, systemd-analyze fdstore's exit status, stdout
    and stderr) of a unit: basic's declare no store, which systemd-analyze refuses as systemd 255 does; update r6's list
    what the launcher stored, as `--json=short` prints it (systemd 255 on the build host: `type` is the st_mode)"""
    if not fd_store:
        return (fmt.systemctl_show({"FileDescriptorStoreMax": 0, "NFileDescriptorStore": 0}),
                (1, "", f"Failed to call DumpUnitFileDescriptorStore: File descriptor store not enabled for {unit}.\n"))
    size, entries = STORES[kind]
    listed = []
    for fdname, what in entries:
        if isinstance(what, int):
            inode = base_inode(vm) + what
            listed.append({"fdname": fdname, "type": 0o140777, "devno": [0, 8], "inode": inode, "rdevno": None,
                           "path": f"socket:[{inode}]", "flags": "rw"})
        else:
            inode, minor = XEN_DEVICES[what]
            listed.append({"fdname": fdname, "type": 0o20600, "devno": [0, 5], "inode": inode, "rdevno": [10, minor],
                           "path": what, "flags": "rw"})
    return (fmt.systemctl_show({"FileDescriptorStoreMax": size, "NFileDescriptorStore": len(entries)}),
            (0, json.dumps(listed, separators=(",", ":")) + "\n", ""))


def app_records(cd: CaseDir, vm: str, t: int, dup_render: bool, fd_store: bool = False, pair: bool = False, binding: bool = False, loaded: tuple = (), rc5_video: bool = False) -> None:
    p, xid = f"{vm}/", XID[vm]
    cd.cmd(p + "start", ["qvm-start", "--skip-if-running", vm], "dom0", 0, "", "", t - 9 * S, t - 2 * S)
    cd.cmd(p + "xid", ["xl", "domid", vm], "dom0", 0, f"{xid}\n", "", t - 1900 * MS, t - 1880 * MS)
    cd.cmd(p + "uuid", ["qvm-prefs", vm, "uuid"], "dom0", 0, UUID[vm] + "\n", "", t - 1800 * MS, t - 1520 * MS)
    units = services(xid)
    cd.cmd(p + "units", ["systemctl", "list-units", "--all", "--plain", "--no-legend", "--full",
                         *(name for name, _, _ in units)], "dom0", 0,
           fmt.list_units([(name, "loaded", "active", "running", desc) for name, _, desc in units]), "", t, t + 40 * MS)
    for n, (name, kind, _) in enumerate(units):
        comm, pid, uid, netns = PROCS[vm][kind]
        user, group, gid, groups = identity(vm, kind)
        at = t + (n + 1) * 200 * MS
        cd.cmd(p + f"unit-{n}", ["systemctl", "show", "-p", "Id,MainPID,InvocationID,ControlGroup", name], "dom0", 0,
               fmt.systemctl_show({"Id": name, "MainPID": pid, "InvocationID": invocation(vm, kind),
                                   "ControlGroup": cgroup(name)}),
               "", at, at + 30 * MS)
        cd.cmd(p + f"procs-{n}", ["cat", f"/sys/fs/cgroup{cgroup(name)}/cgroup.procs"], "dom0", 0, f"{pid}\n", "",
               at + 32 * MS, at + 33 * MS)
        cd.cmd(p + f"status-{n}", ["cat", f"/proc/{pid}/status"], "dom0", 0,
               fmt.proc_status(comm, pid, 1, uid, gid, groups, "0000000000000000", "0000000000000000", 1, 2), "",
               at + 40 * MS, at + 42 * MS)
        cd.cmd(p + f"fds-{n}", ["ls", "-l", f"/proc/{pid}/fd"], "dom0", 0,
               fmt.ls_fd(user, group, "Dec  9 07:50", fd_table(vm, kind, dup_render, pair)), "", at + 50 * MS, at + 53 * MS)
        cd.cmd(p + f"netns-{n}", ["readlink", f"/proc/{pid}/ns/net"], "dom0", 0, netns + "\n", "", at + 60 * MS, at + 61 * MS)
        cd.cmd(p + f"unix-{n}", ["nsenter", "-t", str(pid), "-n", "ss", "-x", "-a", "-n", "-p", "-H"], "dom0", 0,
               unix_tables(vm, pair=pair)[0][kind], "", at + 70 * MS, at + 79 * MS)
        cd.cmd(p + f"inet-{n}", ["nsenter", "-t", str(pid), "-n", *SS_INET], "dom0", 0, "", "", at + 80 * MS, at + 84 * MS)
        show, (rc, listed, err) = store_records(vm, kind, name, fd_store)
        cd.cmd(p + f"store-{n}", ["systemctl", "show", "-p", "FileDescriptorStoreMax,NFileDescriptorStore", name], "dom0",
               0, show, "", at + 90 * MS, at + 92 * MS)
        cd.cmd(p + f"fdstore-{n}", ["systemd-analyze", "fdstore", "--json=short", name], "dom0", rc, listed, err,
               at + 93 * MS, at + 99 * MS)
        cd.cmd(p + f"state-{n}", ["systemctl", "show", "-p", STATE_PROPS, name], "dom0", 0, state_show(vm, kind), "",
               at + 100 * MS, at + 103 * MS)
    cd.cmd(p + "devices", ["systemctl", "show", "-p", "Id,DevicePolicy,DeviceAllow", units[0][0]], "dom0", 0,
           devices_show(xid), "", t + 800 * MS, t + 803 * MS)
    if binding:
        cd.cmd(p + "frontend-deps", binding_argv(xid), "dom0", 0, binding_show(xid, others=loaded, rc5_video=rc5_video), "", t + 810 * MS, t + 814 * MS)
        cd.cmd(p + "frontend-mounts", mounts_argv(xid), "dom0", 0, mounts_show(xid), "", t + 816 * MS, t + 819 * MS)


def cgroup(unit: str) -> str:
    """systemd's ControlGroup of a template instance: its template's slice, '-' escaped as \\x2d, under system.slice"""
    return "/system.slice/system-" + unit.split("@")[0].replace("-", "\\x2d") + ".slice/" + unit


def build(fixtures: Path) -> Path:
    write(fixtures, "single-render-fd", dup_render=False)
    basic = write(fixtures, "basic", dup_render=True)
    find_utf8_positive(fixtures, basic)
    write(fixtures, "fd-store", dup_render=True, fd_store=True)
    r6_inet_positive(fixtures, basic)
    write(fixtures, "r6-synthetic-success", dup_render=True, fd_store=True, r6=True)
    write(fixtures, "r10-observer-unblocked", dup_render=True, fd_store=True, r6=True, hook=True)
    write(fixtures, "r10-rc5-amdgpu-trace", dup_render=True, fd_store=True, r6=True, hook=True, rc5_video=True, amdgpu_trace=True)
    negatives(fixtures)
    r10b_negatives(fixtures)
    return basic


def find_utf8_positive(fixtures: Path, basic: Path) -> None:
    """basic as dom0's UTF-8 locale writes it: find quotes each absent socket tree with U+2018 and U+2019 (update r6)"""
    utf8 = fixtures / "positive" / "S11" / "find-utf8-quotes"
    if utf8.exists():
        shutil.rmtree(utf8)
    shutil.copytree(basic, utf8)
    final = utf8 / "private/final-sockets.stderr"
    before = final.read_text()
    final.write_text(fmt.find_utf8(before))
    if final.read_text() == before:
        raise SystemExit("S11/find-utf8-quotes: final-sockets.stderr holds no absent-tree line")


def r6_inet_positive(fixtures: Path, basic: Path) -> None:
    """basic with update r6's own init-namespace inet listing (R6_INIT_INET), icmp6 row included"""
    r6 = fixtures / "positive" / "S11" / "inet-icmp6"
    if r6.exists():
        shutil.rmtree(r6)
    shutil.copytree(basic, r6)
    (r6 / "private/inet-init.stdout").write_text(R6_INIT_INET)


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    if text.count(old) != 1:
        raise SystemExit(f"{path}: {old!r} occurs {text.count(old)} times")
    path.write_text(text.replace(old, new))


def _renderer_fd(inode: int):
    """gpu-a's renderer (basic: its descriptors end at 9) also holds the socket with that inode, as fd 10"""
    line = f"lrwx------ 1 qubes-virtgpu-host-12 qubes-virtgpu 64 Dec  9 07:50 10 -> socket:[{inode}]\n"
    return lambda d: (d / "private/gpu-a/fds-0.stdout").write_text((d / "private/gpu-a/fds-0.stdout").read_text() + line)


def _rows(rel: str, rows: str):
    return lambda d: (d / "private" / rel).write_text((d / "private" / rel).read_text() + rows)


def _sensitive(paths: list[str]):
    return lambda d: (d / "expect.json").write_text(json.dumps({**json.loads((d / "expect.json").read_text()),
                                                                "sensitive_paths": paths}, indent=1, sort_keys=True) + "\n")


def _moved(rel: str, delta: int):
    """the record taken delta nanoseconds later (earlier when negative), on both clocks"""
    def mutate(d: Path) -> None:
        path = d / "private" / rel
        record = json.loads(path.read_text())
        for key in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns"):
            record[key] += delta
        path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    return mutate


def _record(rel: str, change):
    """the command record with change applied"""
    def mutate(d: Path) -> None:
        path = d / "private" / rel
        record = json.loads(path.read_text())
        change(record)
        path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    return mutate


def _client_stdout(d: Path) -> None:
    """after-kill/client.stdout as collect writes it, the out lines of the client's session, which R6-R8 binds"""
    rows = [line.split("\t", 2) for line in (d / "private/after-kill/client.session.tsv").read_text().splitlines() if line]
    (d / "private/after-kill/client.stdout").write_text("".join(text + "\n" for _, stream, text in rows if stream == "out"))


def _kill_after_presented(d: Path) -> None:
    """basic's survivor run in the old collector order: the kill 9 ms after the client's first PRESENTED, the same
    nonce presented again 10 ms after the kill ended, and one more accepted submission 5 ms after it"""
    session = d / "private/after-kill/client.session.tsv"
    lines = session.read_text().splitlines(keepends=True)
    shown = next(int(line.split("\t")[0]) for line in lines if line.endswith(f"\tout\tPRESENTED nonce={NONCE_S11}\n"))
    kill = json.loads((d / "private/kill.cmd.json").read_text())
    _moved("kill.cmd.json", shown + 9 * MS - kill["t0_mono_ns"])(d)
    end = shown + 9 * MS + kill["t1_mono_ns"] - kill["t0_mono_ns"]
    ack = next(i for i, line in enumerate(lines) if line.endswith("\tin\tACK\n"))
    session.write_text("".join(lines[:ack] + [f"{end + 10 * MS}\tout\tPRESENTED nonce={NONCE_S11}\n"] + lines[ack:]))
    log = d / "private/after-kill/server-log.stdout"
    rows = log.read_text().splitlines(keepends=True)
    at, submit = end + 5 * MS, max(i for i, row in enumerate(rows) if "amdgpu_ccmd_cs_submit:1058:" in row)
    rows.insert(submit + 1, re.sub(r"^\[\s*\d+\.\d+\]", f"[{at // S:>5}.{at % S // 1000:06d}]", rows[submit]))
    log.write_text("".join(rows))
    _client_stdout(d)


def negatives(fixtures: Path) -> None:
    """Decision F4 (qa round 4): the review's records of a listening socket and a socketpair outside the service, and
    the S11 sweep's records of observations a check passed on although they were missing, failed or of another object."""
    b, renderer_a, renderer_b = base_inode("gpu-a"), PROCS["gpu-a"]["renderer"], PROCS["gpu-b"]["renderer"]
    fds, unix0 = "private/gpu-a/fds-0.stdout", "private/gpu-a/unix-0.stdout"
    helper = 'users:(("virtgpu-helper",pid=5313,fd=4))'
    other = f'users:(("{renderer_b[0]}",pid={renderer_b[1]},fd=11))'
    status_b = fmt.proc_status(renderer_b[0], renderer_b[1], 1, renderer_b[2], VIRTGPU_GID, [RENDER_GID, VIRTGPU_GID],
                               "0000000000000000", "0000000000000000", 1, 2)
    client = 'users:(("python3",pid=5402,fd=3))'
    other_12 = f'users:(("{renderer_b[0]}",pid={renderer_b[1]},fd=12))'
    kill_dir, unit_b, unit_a = "private/after-kill", services(XID["gpu-b"])[0][0], services(XID["gpu-a"])[0][0]
    socket_a = socket_path(XID["gpu-a"])
    for defect, description, must_fail, mutate, files in (
        ("listener-backdoor", "gpu-a's renderer holds, as fd 10, a socket listening at /run/backdoor.sock in its own "
         "namespace (review F4)", ["sandbox-sockets-bound"],
         lambda d: (_rows("gpu-a/unix-0.stdout", ss_row("u_str", "LISTEN", "/run/backdoor.sock", b + 90, 0,
                                                       owner("gpu-a", "renderer", 10)))(d), _renderer_fd(b + 90)(d)),
         [fds, unix0]),
        ("listener-other-qube", f"gpu-a's renderer holds, as fd 10, gpu-b's listening socket "
         f"{socket_path(XID['gpu-b'])} (review F4)", ["sandbox-sockets-bound"], _renderer_fd(base_inode("gpu-b") + 9), None),
        ("pair-init-helper", "gpu-a's renderer holds, as fd 10, one end of a socketpair in dom0's init namespace whose "
         "other end a root helper holds (review F4)", ["sandbox-sockets-pair"],
         lambda d: (_rows("unix-init.stdout", ss_row("u_str", "ESTAB", "*", 40241, 40242, owner("gpu-a", "renderer", 10))
                          + ss_row("u_str", "ESTAB", "*", 40242, 40241, helper))(d), _renderer_fd(40241)(d)),
         [fds, "private/unix-init.stdout"]),
        ("pair-other-renderer", "gpu-a's renderer holds, as fd 10, one end of a socketpair in its own namespace whose "
         "other end gpu-b's renderer holds as fd 11 (review F4)", ["sandbox-sockets-pair"],
         lambda d: (_rows("gpu-a/unix-0.stdout", ss_row("u_str", "ESTAB", "*", b + 91, b + 92, owner("gpu-a", "renderer", 10))
                          + ss_row("u_str", "ESTAB", "*", b + 92, b + 91, other))(d), _renderer_fd(b + 91)(d)),
         [fds, unix0]),
        ("second-process", "gpu-a/procs-0: gpu-a's renderer unit has a second process, whose descriptors and sockets are "
         "not recorded", ["sandbox-sockets"],
         lambda d: _edit(d / "private/gpu-a/procs-0.stdout", f"{renderer_a[1]}\n", f"{renderer_a[1]}\n{renderer_a[1] + 101}\n"),
         None),
        ("status-other-process", "gpu-a/status-0: the status read is gpu-b's renderer's, not that of gpu-a's renderer's "
         "MainPID", ["sandbox-uid"], lambda d: (d / "private/gpu-a/status-0.stdout").write_text(status_b), None),
        ("init-netns-empty", "init-netns: reading dom0's init network namespace printed nothing", ["sandbox-netns"],
         lambda d: (d / "private/init-netns.stdout").write_text(""), None),
        ("kill-failed", "kill: `systemctl kill` of gpu-a's renderer exited 1, so nothing was killed",
         ["other-keeps-rendering"], lambda d: _edit(d / "private/kill.cmd.json", '"rc": 0', '"rc": 1'), None),
        ("stale-other-path", "stale-connect: the probe connected to /run/qubes-virtgpu/12/gpu.sock, not the killed "
         "renderer's gpu.sock0", ["stale-socket-rejected"],
         lambda d: _edit(d / "private/stale-connect.stdout", "/gpu.sock0 ", "/gpu.sock "), None),
        ("second-not-running", "second-before and second-after: the renderer unit read was not running (MainPID 0, no "
         "InvocationID), so both reads match", ["restart-qubesd-survives"],
         lambda d: [(d / f"private/{o}.stdout").write_text(fmt.systemctl_show({"MainPID": 0, "InvocationID": ""}))
                    for o in ("second-before", "second-after")],
         ["private/second-after.stdout", "private/second-before.stdout"]),
        ("cross-other-domain", "cross-qube: the OPEN named dom 99, no qube's, not gpu-b's dom 21", ["cross-qube-denied"],
         lambda d: (_edit(d / "private/cross-qube.session.tsv", "open 21 ", "open 99 "),
                    _edit(d / "private/cross-qube.session.tsv", "OPEN dom=21 ", "OPEN dom=99 ")), None),
        ("final-units-failed", "final-units: `systemctl list-units` exited 1 and printed nothing", ["clean-after-stop"],
         lambda d: _edit(d / "private/final-units.cmd.json", '"rc": 0', '"rc": 1'), None),
        ("no-sensitive-paths", "expect.json lists no sensitive path, and the probes tried only the first qube's renderer "
         "socket, which round 4's collector appended: none of the paths S11 names (D1, qa round 5)", ["sibling-denied"],
         lambda d: (_sensitive([])(d), (d / "private/sibling-probe.stdout").write_text(access(socket_a, "ENOENT")),
                    (d / "private/root-baseline.stdout").write_text(access(socket_a, None))),
         ["expect.json", "private/root-baseline.stdout", "private/sibling-probe.stdout"]),
        ("accepted-dom0-client", f"gpu-a's renderer holds, as fd 10, a connection accepted on its {socket_a}, whose "
         "unnamed client end a dom0 process outside the qube's services holds (review F3, qa round 5)",
         ["sandbox-sockets-pair"],
         lambda d: (_rows("gpu-a/unix-0.stdout", ss_row("u_str", "ESTAB", socket_a, b + 93, 40243,
                                                       owner("gpu-a", "renderer", 10)))(d),
                    _rows("unix-init.stdout", ss_row("u_str", "ESTAB", "*", 40243, b + 93, client))(d), _renderer_fd(b + 93)(d)),
         [fds, unix0, "private/unix-init.stdout"]),
        ("bound-pair-other-renderer", "gpu-a's renderer holds, as fd 10, one end of a socketpair bound in its own socket "
         "tree, whose unnamed other end gpu-b's renderer holds as fd 12 (review F3, qa round 5)", ["sandbox-sockets-pair"],
         lambda d: (_rows("gpu-a/unix-0.stdout", ss_row("u_str", "ESTAB", socket_dirs(XID["gpu-a"])[0] + "/aux.sock", b + 94,
                                                       b + 95, owner("gpu-a", "renderer", 10))
                          + ss_row("u_str", "ESTAB", "*", b + 95, b + 94, other_12))(d), _renderer_fd(b + 94)(d)),
         [fds, unix0]),
        ("sibling-reaches-qubesd", "expect.json lists /dev/xen/privcmd alone, and the sibling probe connected to "
         "/var/run/qubesd.sock (review F4, qa round 5)", ["sibling-denied"],
         lambda d: (_sensitive(["/dev/xen/privcmd"])(d),
                    _edit(d / "private/sibling-probe.stdout", access("/var/run/qubesd.sock", "ENOENT"),
                          access("/var/run/qubesd.sock", None))),
         ["expect.json", "private/sibling-probe.stdout"]),
        ("root-baseline-other-probe", "root-baseline: the root baseline ran /tmp/lend-probe, not the probe that the sibling "
         "ran (review F4, qa round 5)", ["root-baseline-allowed"],
         lambda d: _edit(d / "private/root-baseline.cmd.json", '"/usr/libexec/lend-qa/lend-probe"', '"/tmp/lend-probe"'), None),
        ("after-kill-other-journal", "after-kill/server-log: the journal read is of the killed renderer's invocation, not "
         "of the surviving one's (review F5, qa round 5)", ["other-keeps-rendering"],
         lambda d: _edit(d / kill_dir / "server-log.cmd.json", d_s04.APPS["gpu-b"]["invocation"],
                         d_s04.APPS["gpu-a"]["invocation"]), None),
        ("after-kill-client-killed-qube", "after-kill/client: the client ran in gpu-a, the qube whose renderer was killed "
         "(review F5, qa round 5)", ["other-keeps-rendering"],
         lambda d: (_edit(d / kill_dir / "client.cmd.json", '"vm:gpu-b"', '"vm:gpu-a"'),
                    _edit(d / kill_dir / "client.cmd.json", '"gpu-b",', '"gpu-a",')), None),
        ("counted-renderer-killed", "after-kill/server-*: the renderer whose journal is counted is the one killed, gpu-a's "
         f"{unit_a} (review F5, qa round 5: the two apps' XIDs)", ["other-keeps-rendering"],
         lambda d: ((d / kill_dir / "server-xid.stdout").write_text(f"{XID['gpu-a']}\n"),
                    _edit(d / kill_dir / "server-unit.cmd.json", unit_b, unit_a),
                    _edit(d / kill_dir / "server-unit.stdout", unit_b, unit_a)),
         [f"{kill_dir}/server-unit.cmd.json", f"{kill_dir}/server-unit.stdout", f"{kill_dir}/server-xid.stdout"]),
        ("after-kill-server-other-unit", "after-kill/server-unit: the unit counted is a third qube's renderer, not the one "
         "the context's server_unit names for gpu-b (review F5, qa round 5: desktop.server_of)", ["other-keeps-rendering"],
         lambda d: (_edit(d / kill_dir / "server-unit.cmd.json", unit_b, services(33)[0][0]),
                    _edit(d / kill_dir / "server-unit.stdout", unit_b, services(33)[0][0])),
         [f"{kill_dir}/server-unit.cmd.json", f"{kill_dir}/server-unit.stdout"]),
        ("qubesd-after-failed", "qubesd-after: `systemctl show` of qubesd exited 1 and printed nothing, as when qubesd did "
         "not come back (review F5, qa round 5)", ["restart-qubesd-survives"],
         lambda d: (_edit(d / "private/qubesd-after.cmd.json", '"rc": 0', '"rc": 1'),
                    (d / "private/qubesd-after.stdout").write_text("")),
         ["private/qubesd-after.cmd.json", "private/qubesd-after.stdout"]),
        ("second-after-before-restart", "second-after: the second renderer was read 'after' six seconds before "
         "restart-qubesd ran (review F5, qa round 5)", ["restart-qubesd-survives"], _moved("second-after.cmd.json", -6 * S),
         None),
    ):
        make_negative(fixtures, "S11", "basic", defect, description, must_fail, mutate, files)
    # update r6's live run (V4): fix 3 and finding G, each on the positive that shows the shape
    frontend = [kind for _, kind, _ in services(XID["gpu-a"])].index("frontend")
    link_users = owner("gpu-a", "frontend", 6)
    link = ss_row("u_str", "ESTAB", "*", b + 72, b + 73, link_users)
    stored_link = ss_row("u_str", "ESTAB", "*", b + 72, b + 73, with_pid1(link_users, PID1_FD["gpu-a"] + 4))
    third_link = ss_row("u_str", "ESTAB", "*", b + 72, b + 73,
                        with_pid1(link_users[:-1] + ',("qubesd",pid=2931,fd=23))', PID1_FD["gpu-a"] + 4))
    socket_checks = ["sandbox-sockets", "sandbox-sockets-stdout-fds", "sandbox-sockets-stdio",
                     "sandbox-sockets-journal-native", "sandbox-sockets-dom0", "sandbox-sockets-inet",
                     "sandbox-sockets-bound", "sandbox-sockets-pair"]
    for twin, defect, description, must_fail, mutate, files in (
        ("inet-icmp6", "inet-unknown-netid", "inet-init: dom0's listing also has a row of netid sctp, which "
         "`ss -t -u -w` does not print and S11 cannot read (fix 3 of update r6: an unknown netid still fails)",
         socket_checks, _rows("inet-init.stdout", "sctp  LISTEN 0      128                        *:9               *:*"
                                                  "     ino:40995 sk:3c1 <->\n"), None),
        ("basic", "kill-after-presented", "kill: the first renderer was killed 9 ms after the after-kill client's first "
         "PRESENTED, the order of the collector that killed at the first capture, and the client presented the nonce "
         "again after the kill, after which the second renderer accepted one more submission (fix 3 of update r6)",
         ["other-keeps-rendering"], _kill_after_presented,
         ["private/after-kill/client.session.tsv", "private/after-kill/client.stdout", "private/after-kill/server-log.stdout",
          "private/kill.cmd.json"]),
        ("basic", "fdstore-no-store", "unix-init: pid 1 also holds gpu-a's frontend end of its XenStore stream, though "
         "none of gpu-a's units declares a descriptor store (finding G of update r6)", ["sandbox-sockets-pair"],
         lambda d: _edit(d / "private/unix-init.stdout", link, stored_link), None),
        ("fd-store", "fdstore-undeclared-socket", f"gpu-a/fdstore-{frontend}: the frontend's store holds another "
         "socket, not the end of its XenStore stream that pid 1 holds (finding G of update r6)", ["sandbox-sockets-pair"],
         lambda d: _edit(d / f"private/gpu-a/fdstore-{frontend}.stdout",
                         f'"inode":{b + 72},"rdevno":null,"path":"socket:[{b + 72}]"',
                         f'"inode":{b + 99},"rdevno":null,"path":"socket:[{b + 99}]"'), None),
        ("fd-store", "fdstore-third-holder", "unix-init: qubesd holds gpu-a's frontend end of its XenStore stream as "
         "well, beside the frontend and pid 1, whose store holds it (finding G of update r6)", ["sandbox-sockets-pair"],
         lambda d: _edit(d / "private/unix-init.stdout", stored_link, third_link), None),
        ("fd-store", "fdstore-not-declared", f"gpu-a/store-{frontend}: the frontend's unit declares no descriptor store "
         "(FileDescriptorStoreMax=0, as after a reload that dropped it), though systemd still lists the stream pid 1 "
         "holds among its stored descriptors (finding G of update r6)", ["sandbox-sockets-pair"],
         lambda d: _edit(d / f"private/gpu-a/store-{frontend}.stdout", "FileDescriptorStoreMax=4\n",
                         "FileDescriptorStoreMax=0\n"), None),
    ):
        make_negative(fixtures, "S11", twin, defect, description, must_fail, mutate, files)
    # update r6's rulings 1 and 2: synthetic records derived from update r6's S11 record, one defect each
    r6 = "synthetic, derived from update r6's S11 record: "
    unix_fe, state_fe = f"private/gpu-a/unix-{frontend}.stdout", f"private/gpu-a/state-{frontend}.stdout"
    x_row, y_row = pair_rows("gpu-a")
    x_users, (mine, theirs) = owners("gpu-a", ("renderer", RENDERER_PAIR_FD), ("frontend", 39)), PAIR_ENDS
    killed_pid, killed_inv = PROCS["gpu-a"]["renderer"][1], invocation("gpu-a", "renderer")
    final_killed = ["private/final-killed.cmd.json", "private/final-killed.stderr", "private/final-killed.stdout"]
    killed_procs = ["private/final-killed-procs.cmd.json", "private/final-killed-procs.stderr",
                    "private/final-killed-procs.stdout"]

    def ended(vm: str, kind: str, result: str, state: str) -> tuple[str, str]:
        name = unit_of(vm, kind)
        return f"Result=success\nId={name}\nActiveState=inactive\n", f"Result={result}\nId={name}\nActiveState={state}\n"
    for defect, description, must_fail, mutate, files in (
        ("r6-pair-third-holder", r6 + "qubesd holds the renderer's end of gpu-a's socketpair with its frontend as well, "
         "as fd 23 (ruling 1: an end shared with a third process)", ["sandbox-sockets-pair"],
         lambda d: _edit(d / unix_fe, x_row, ss_row("u_str", "ESTAB", "*", b + mine, b + theirs,
                                                    x_users[:-1] + ',("qubesd",pid=2931,fd=23))')), None),
        ("r6-pair-other-qube-frontend", r6 + "the frontend's end of gpu-a's renderer socketpair is held by gpu-b's "
         "frontend (ruling 1: a peer held by the other qube)", ["sandbox-sockets-pair"],
         lambda d: _edit(d / unix_fe, y_row, ss_row("u_str", "ESTAB", "*", b + theirs, b + mine,
                                                    owners("gpu-b", *(("frontend", fd) for fd in (40, 42, 44))))), None),
        ("r6-pair-peer-unmatched", r6 + f"the renderer's end of gpu-a's socketpair is connected to socket {b + 89}, which "
         "no process holds and no descriptor of the qube's units names (ruling 1: a peer inode not found)",
         ["sandbox-sockets-pair"],
         lambda d: _edit(d / unix_fe, x_row, ss_row("u_str", "ESTAB", "*", b + mine, b + 89, x_users)
                         + ss_row("u_str", "ESTAB", "*", b + 89, b + mine)), None),
        ("r6-state-empty", r6 + "gpu-a's frontend unit's state after its listings printed nothing (an empty input)",
         ["sandbox-sockets-pair"], lambda d: (d / state_fe).write_text(""), None),
        ("r6-frontend-restarted", r6 + "gpu-a's frontend unit runs another invocation and main process after its "
         "listings than before them, so its cgroup's processes are not the ones holding its sockets",
         ["sandbox-sockets-pair"],
         lambda d: (d / state_fe).write_text(state_show("gpu-a", "frontend", MainPID=4797, ExecMainPID=4797,
                                                        InvocationID="9b2f4c6e8a1d43f5b7c9e0a2d4f6b8c1")), None),
        ("r6-filter-at-renderer", r6 + "gpu-a's filter, not its frontend, holds the client end of the renderer's accepted "
         "vhost-user connection (ruling 1: every socket the renderer holds has its peer held by the frontend alone)",
         ["sandbox-sockets-pair"],
         lambda d: _edit(d / unix_fe, owner("gpu-a", "frontend", 7), owner("gpu-a", "filter", 7)), None),
        ("r6-killed-status-11", r6 + "the killed renderer's main process ended on signal 11, not the test's SIGKILL "
         "(ExecMainStatus=11)", ["clean-after-stop"],
         lambda d: _edit(d / "private/final-killed.stdout", "ExecMainStatus=9\n", "ExecMainStatus=11\n"), None),
        ("r6-killed-other-invocation", r6 + "the killed renderer's unit ended in another invocation than the one "
         "kill-target showed before the kill", ["clean-after-stop"],
         lambda d: _edit(d / "private/final-killed.stdout", f"InvocationID={killed_inv}\n",
                         "InvocationID=5d1e7a3b9c4f48e2a6b0d8c1f2e3a4b5\n"), None),
        ("r6-killed-other-pid", r6 + "the main process that ended killed is not the one kill-target named before the kill "
         "(ExecMainPID)", ["clean-after-stop"],
         lambda d: _edit(d / "private/final-killed.stdout", f"ExecMainPID={killed_pid}\n",
                         f"ExecMainPID={killed_pid + 6}\n"), None),
        ("r6-killed-activating", r6 + "the killed renderer's unit is activating again (SubState=auto-restart), not "
         "stopped", ["clean-after-stop"],
         lambda d: _edit(d / "private/final-killed.stdout", "ActiveState=failed\nSubState=failed\n",
                         "ActiveState=activating\nSubState=auto-restart\n"), None),
        ("r6-killed-cgroup-process", r6 + "a process is left in the killed renderer's cgroup", ["clean-after-stop"],
         lambda d: (_edit(d / "private/final-killed-procs.cmd.json", '"rc": 1', '"rc": 0'),
                    (d / "private/final-killed-procs.stdout").write_text(f"{killed_pid + 7}\n"),
                    (d / "private/final-killed-procs.stderr").write_text("")), killed_procs),
        ("r6-runtime-dir-left", r6 + f"the killed renderer's runtime directory {socket_dirs(XID['gpu-a'])[0]} is left",
         ["clean-after-stop"],
         lambda d: _edit(d / "private/final-sockets.stderr",
                         f"find: '{socket_dirs(XID['gpu-a'])[0]}': No such file or directory\n", ""), None),
        ("r6-killed-record-missing", r6 + "final-killed, the killed renderer's end, is not recorded (a missing input)",
         ["clean-after-stop"], lambda d: [(d / f).unlink() for f in final_killed], final_killed),
        ("r6-other-unit-signal", r6 + "gpu-b's renderer, which the test did not kill, ended failed with Result=signal",
         ["clean-after-stop"], lambda d: _edit(d / "private/final-results.stdout", *ended("gpu-b", "renderer", "signal",
                                                                                          "failed")), None),
        ("r6-finding-b", r6 + "gpu-a's frontend ended failed with Result=exit-code, as finding B's stop hook made it on "
         "update r6", ["clean-after-stop"],
         lambda d: _edit(d / "private/final-results.stdout", *ended("gpu-a", "frontend", "exit-code", "failed")), None),
        ("r6-unit-left-active", r6 + "list-units still shows gpu-b's frontend active after both qubes stopped",
         ["clean-after-stop"],
         lambda d: (d / "private/final-units.stdout").write_text(r6_listing(running=(unit_of("gpu-b", "frontend"),))),
         None),
        ("r6-target-after-kill", r6 + "kill-target, the killed renderer's invocation and main process, was read a second "
         "after the kill", ["clean-after-stop"], _moved("kill-target.cmd.json", 1 * S), None),
    ):
        make_negative(fixtures, "S11", "r6-synthetic-success", defect, description, must_fail, mutate, files)
    # R6-B9 (review F9 of qa round 5 stage 2, slice B): renderers that may open DRM nodes besides their render node
    grant, drm = "DeviceAllow=/dev/dri/qubes-virtgpu-render rw\n", "DeviceAllow=char-drm rw\n"
    devices_a, devices_b, dri = "private/gpu-a/devices.stdout", "private/gpu-b/devices.stdout", "private/dri-nodes.stdout"

    def grants_char_drm(d: Path) -> None:
        """the review's record: both renderer units grant the char-drm class, which the sibling copies, so it opened
        every card and render node of dom0"""
        for rel in ("private/renderer-properties.stdout", devices_a, devices_b):
            _edit(d / rel, grant, grant + drm)
        path = d / "private/sibling-probe.cmd.json"
        record = json.loads(path.read_text())
        record["argv"].insert(record["argv"].index("--property=" + grant.strip()) + 1, "--property=" + drm.strip())
        path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
        for node in ("/dev/dri/card1", *SECOND_GPU):
            _edit(d / "private/sibling-probe.stdout", access(node, "EPERM"), access(node, None))

    def third_gpu(d: Path) -> None:
        _edit(d / dri, "226,   2 Dec 10 09:41 card2\n",
              "226,   2 Dec 10 09:41 card2\ncrw-rw----+ 1 root video  226,   3 Dec 10 09:41 card3\n")
        _edit(d / dri, "226, 129 Dec 10 09:41 renderD129\n",
              "226, 129 Dec 10 09:41 renderD129\ncrw-rw-rw-+ 1 root render 226, 130 Dec 10 09:41 renderD130\n")
    for defect, description, must_fail, mutate, files in (
        ("renderer-grants-char-drm", "both renderer units also grant DeviceAllow=char-drm rw (review F9); sibling-probe, "
         "which copies it, opened card1, card2 and renderD129", ["sibling-denied", "renderer-device-policy"],
         grants_char_drm, ["private/renderer-properties.stdout", "private/sibling-probe.cmd.json",
                           "private/sibling-probe.stdout", devices_a, devices_b]),
        ("devices-char-drm-one-qube", "gpu-a's renderer unit also grants DeviceAllow=char-drm rw",
         ["renderer-device-policy"], lambda d: _edit(d / devices_a, grant, grant + drm), None),
        ("devices-policy-auto", "gpu-b's renderer unit has DevicePolicy=auto, which lets it open any device it may by its "
         "permissions", ["renderer-device-policy"], lambda d: _edit(d / devices_b, "DevicePolicy=closed\n",
                                                                   "DevicePolicy=auto\n"), None),
        ("dri-node-unprobed", "dom0 has a third GPU (card3, renderD130) whose nodes the probes did not try",
         ["sibling-denied", "root-baseline-allowed"], third_gpu, None),
        ("devices-link-elsewhere", "the qubes-virtgpu-render link that the renderer units' DeviceAllow names points to "
         "renderD129, the second GPU's render node", ["renderer-device-policy"],
         lambda d: _edit(d / dri, "qubes-virtgpu-render -> renderD128", "qubes-virtgpu-render -> renderD129"), None),
    ):
        make_negative(fixtures, "S11", "basic", defect, description, must_fail, mutate, files)
    # R6-R4 (re-review batch 2, F1): a renderer unit that grants a device class or a path outside /dev/dri in place of
    # its render node, and a context whose render node is dom0's card node
    def render_node_card(d: Path) -> None:
        """the review's record: expect.json and the context name card1 as the render node, both renderer units grant it
        and both renderers hold it, render-vendor reads its vendor, and the probes try renderD128 among dom0's other nodes"""
        card = "/dev/dri/card1"
        for rel in ("expect.json", "private/context.json"):
            values = json.loads((d / rel).read_text())
            section = values.get("expect", values)
            section["render_node"] = card
            section["sensitive_paths"] = [RENDER_NODE if path == card else path for path in section["sensitive_paths"]]
            (d / rel).write_text(json.dumps(values, indent=1, sort_keys=True) + "\n")
        for rel in ("private/renderer-properties.stdout", devices_a, devices_b):
            _edit(d / rel, grant, f"DeviceAllow={card} rw\n")
        for rel in ("private/gpu-a/fds-0.stdout", "private/gpu-b/fds-0.stdout"):
            (d / rel).write_text((d / rel).read_text().replace(f"-> {RENDER_NODE}\n", f"-> {card}\n"))
        _record("render-vendor.cmd.json", lambda r: r["argv"].__setitem__(-1, "/sys/class/drm/card1/device/vendor"))(d)
        _record("sibling-probe.cmd.json", lambda r: r["argv"].__setitem__(r["argv"].index("--property=" + grant.strip()),
                                                                         f"--property=DeviceAllow={card} rw"))(d)
        _edit(d / "private/sibling-probe.stdout", access(card, "EPERM"), access(RENDER_NODE, "EPERM"))
        _edit(d / "private/root-baseline.stdout", access(card, None), access(RENDER_NODE, None))
    for defect, description, must_fail, mutate, files in (
        ("devices-char-all", "gpu-a's renderer unit grants DeviceAllow=char-* rwm, every character device of dom0, in "
         "place of its render node link (re-review batch 2, F1)", ["renderer-device-policy"],
         lambda d: _edit(d / devices_a, grant, "DeviceAllow=char-* rwm\n"), None),
        ("devices-path-outside-dri", "gpu-a's renderer unit grants DeviceAllow=/run/qubes-virtgpu/12/card0 rw, a path "
         "outside /dev/dri, in place of its render node link (re-review batch 2, F1)", ["renderer-device-policy"],
         lambda d: _edit(d / devices_a, grant, "DeviceAllow=/run/qubes-virtgpu/12/card0 rw\n"), None),
        ("render-node-card", "the render node that expect.json and the context name is dom0's card node card1, which "
         "both renderer units grant and both renderers hold (re-review batch 2, F1)",
         ["renderer-device-policy", "sibling-denied", "root-baseline-allowed"], render_node_card,
         ["expect.json", "private/context.json", "private/renderer-properties.stdout", devices_a, devices_b,
          "private/gpu-a/fds-0.stdout", "private/gpu-b/fds-0.stdout", "private/render-vendor.cmd.json",
          "private/sibling-probe.cmd.json", "private/sibling-probe.stdout", "private/root-baseline.stdout"]),
    ):
        make_negative(fixtures, "S11", "basic", defect, description, must_fail, mutate, files)
    # R6-B10 (review F10 of qa round 5 stage 2, slice B): the survivor's frame and the final listings bound in time
    for defect, description, must_fail, mutate in (
        ("survivor-capture-before-kill", "after-kill/capture-1 was taken 3 s earlier: a screenshot from before the first "
         "renderer's kill and the client's PRESENTED (review F10)", ["other-keeps-rendering"],
         _moved("after-kill/capture-1.cmd.json", -3 * S)),
        ("survivor-xprop-after-ack", "after-kill/xprop-1 was taken 200 ms later, after the client's ACK ended the frame",
         ["other-keeps-rendering"], _moved("after-kill/xprop-1.cmd.json", 200 * MS)),
        ("final-units-before-stop", "final-units was taken 4 s earlier, while gpu-b was still stopping", ["clean-after-stop"],
         _moved("final-units.cmd.json", -4 * S)),
        ("final-sockets-in-qube", "final-sockets ran in gpu-a, not in dom0", ["clean-after-stop"],
         _record("final-sockets.cmd.json", lambda r: r.update(where="vm:gpu-a"))),
        ("final-units-failed-only", "final-units asked list-units for --failed units alone instead of --full",
         ["clean-after-stop"], _record("final-units.cmd.json", lambda r: r["argv"].__setitem__(r["argv"].index("--full"), "--failed"))),
        ("final-sockets-not-sockets", "final-sockets searched the socket trees for directories (-type d), not sockets",
         ["clean-after-stop"], _record("final-sockets.cmd.json", lambda r: r["argv"].__setitem__(len(r["argv"]) - 1, "d"))),
    ):
        make_negative(fixtures, "S11", "basic", defect, description, must_fail, mutate)
    make_negative(fixtures, "S11", "basic", "survivor-other-nonce", "the after-kill client's PRESENTED line names "
                  "another nonce than the one its argv gave it", ["other-keeps-rendering"],
                  lambda d: (_edit(d / "private/after-kill/client.session.tsv", f"\tout\tPRESENTED nonce={NONCE_S11}\n",
                                   "\tout\tPRESENTED nonce=1732050807\n"), _client_stdout(d)),
                  ["private/after-kill/client.session.tsv", "private/after-kill/client.stdout"])
    # R6-R8 (re-review batch 2, F5): a stop before the cross-qube probe, final records taken before both stops ended,
    # and an after-kill client and journal that are not bound to each other in time
    def log_shifted(d: Path) -> None:
        """the after-kill journal's four accepted submissions lie 1.5 s earlier: after the kill, before the client"""
        path = d / "private/after-kill/server-log.stdout"
        text = path.read_text()
        if text.count("[ 3012.3") != 4:
            raise SystemExit(f"{path}: not the four submissions at 3012.3 s")
        path.write_text(text.replace("[ 3012.3", "[ 3010.8"))
    for defect, description, must_fail, mutate, files in (
        ("stop-before-cross-qube", "stop-gpu-a ran 15 s earlier, before the cross-qube probe (re-review batch 2, F5)",
         ["clean-after-stop"], _moved("stop-gpu-a.cmd.json", -15 * S), None),
        ("final-results-before-stop", "final-results was taken 3 s earlier, while gpu-b was still stopping",
         ["clean-after-stop"], _moved("final-results.cmd.json", -3 * S), None),
        ("final-killed-before-stop", "final-killed was taken 4 s earlier, while gpu-b was still stopping",
         ["clean-after-stop"], _moved("final-killed.cmd.json", -4 * S), None),
        ("final-killed-procs-before-stop", "final-killed-procs was taken 4 s earlier, while gpu-b was still stopping",
         ["clean-after-stop"], _moved("final-killed-procs.cmd.json", -4 * S), None),
        ("survivor-client-before-kill", "after-kill/client.cmd.json says the client ran 3.1 s earlier, before the kill, "
         "while its session's lines lie after the kill (re-review batch 2, F5)", ["other-keeps-rendering"],
         _moved("after-kill/client.cmd.json", -3100 * MS), None),
        ("survivor-log-during-client", "after-kill/server-log was read 1 s earlier, while the client still ran",
         ["other-keeps-rendering"], _moved("after-kill/server-log.cmd.json", -1 * S), None),
        ("survivor-log-before-client", "after-kill/server-log was read 2 s earlier, before the client started, and its "
         "accepted submissions lie between the kill and the client's start (re-review batch 2, F5)",
         ["other-keeps-rendering"], lambda d: (_moved("after-kill/server-log.cmd.json", -2 * S)(d), log_shifted(d)),
         ["private/after-kill/server-log.cmd.json", "private/after-kill/server-log.stdout"]),
        ("survivor-submissions-before-client", "the after-kill journal's accepted submissions lie between the kill and "
         "the client's start: none came while the client ran", ["other-keeps-rendering"], log_shifted, None),
    ):
        make_negative(fixtures, "S11", "basic", defect, description, must_fail, mutate, files)
    # R6-B8 (review F8 of qa round 5 stage 2, slice B): socket ends that another process shares, a peer held by pid 1
    # alone, and a peer named in the qube's socket tree that the tree's own service does not hold
    renderer_n = [kind for _, kind, _ in services(XID["gpu-a"])].index("renderer")
    unix_re, fds_re = f"private/gpu-a/unix-{renderer_n}.stdout", f"private/gpu-a/fds-{renderer_n}.stdout"
    fds_fe, store_fe = f"private/gpu-a/fds-{frontend}.stdout", f"private/gpu-a/fdstore-{frontend}.stdout"

    def drop_fd(d: Path, rel: str, fd: int, inode: int) -> None:
        path = d / rel
        lines = path.read_text().splitlines(keepends=True)
        gone = [line for line in lines if line.endswith(f" {fd} -> socket:[{inode}]\n")]
        if len(gone) != 1:
            raise SystemExit(f"{path}: fd {fd} of socket {inode} is not listed once")
        path.write_text("".join(line for line in lines if line not in gone))

    def pid1_alone(d: Path) -> None:
        """the frontend's self-socketpair: its end 86, which pid 1 alone holds now, sits in the frontend's store"""
        drop_fd(d, fds_fe, 10, b + 86)
        _edit(d / unix_fe, owner("gpu-a", "frontend", 10), 'users:(("systemd",pid=1,fd=120))')
        listed = json.loads((d / store_fe).read_text())
        listed.append({"fdname": "pair", "type": 0o140777, "devno": [0, 8], "inode": b + 86, "rdevno": None,
                       "path": f"socket:[{b + 86}]", "flags": "rw"})
        (d / store_fe).write_text(json.dumps(listed, separators=(",", ":")) + "\n")

    def dom0_holder(d: Path) -> None:
        """the accepted end of the frontend's connection to gpu.sock0, in the renderer's tree, held by a root process"""
        drop_fd(d, fds_re, 8, b + 84)
        _edit(d / unix_re, owner("gpu-a", "renderer", 8), 'users:(("python3",pid=5402,fd=3))')

    frontend_b = PROCS["gpu-b"]["frontend"]

    def request_end_held_by(holder: str):
        """A40's edge: the renderer's end of the backend-request channel is held by `holder` as well"""
        return lambda d: _edit(d / unix_fe, x_users, x_users[:-1] + "," + holder + ")")

    def request_other_end_renderer(d: Path) -> None:
        """A40's edge: the frontend keeps the renderer's end as fd 39, but the pair's other end is the renderer's, fd 21"""
        _edit(d / unix_fe, owners("gpu-a", *(("frontend", fd) for fd in (40, 42, 44))), owners("gpu-a", ("renderer", 21)))
        for fd in (40, 42, 44):
            drop_fd(d, fds_fe, fd, b + theirs)
        path = d / fds_re
        lines = path.read_text().splitlines(keepends=True)
        ends = [line for line in lines if line.endswith(f" {RENDERER_PAIR_FD} -> socket:[{b + mine}]\n")]
        if len(ends) != 1:
            raise SystemExit(f"{path}: fd {RENDERER_PAIR_FD} of socket {b + mine} is not listed once")
        extra = ends[0].replace(f" {RENDERER_PAIR_FD} -> socket:[{b + mine}]", f" 21 -> socket:[{b + theirs}]")
        path.write_text("".join(line + (extra if line == ends[0] else "") for line in lines))
    for twin, defect, description, mutate, files in (
        ("basic", "listener-shared-other-qube", "gpu-a's renderer's listening socket is held by gpu-b's renderer and a root "
         "process too: one socket shared across qubes and with dom0 (review F8)",
         lambda d: _edit(d / unix_re, owner("gpu-a", "renderer", 5),
                         owner("gpu-a", "renderer", 5)[:-1] + f',("{renderer_b[0]}",pid={renderer_b[1]},fd=30),'
                         '("python3",pid=5402,fd=3))'), None),
        ("fd-store", "pair-peer-held-by-pid1-alone", "the other end of gpu-a's frontend's socketpair is held by pid 1 alone, "
         "through the frontend's descriptor store (review F8)", pid1_alone, [fds_fe, unix_fe, store_fe]),
        ("basic", "named-peer-dom0-holder", "the frontend's connection to gpu-a's gpu.sock0, in the renderer's socket tree, "
         "has its accepted end held by a root process, not by the renderer (review F8)", dom0_holder, [fds_re, unix_re]),
        ("r6-synthetic-success", "r6-request-end-other-qube", r6 + "the renderer's end of the backend-request channel is "
         "also held by gpu-b's frontend (A40's edge: only the qube's own frontend may hold it besides the renderer)",
         request_end_held_by(f'("{frontend_b[0]}",pid={frontend_b[1]},fd=39)'), None),
        ("r6-synthetic-success", "r6-request-end-dom0", r6 + "the renderer's end of the backend-request channel is also "
         "held by a root process in dom0 (A40's edge: only the renderer and its own frontend may hold it)",
         request_end_held_by('("python3",pid=5402,fd=3)'), None),
        ("r6-synthetic-success", "r6-request-other-end-renderer", r6 + "the frontend holds the renderer's end of their "
         "socketpair as fd 39, but the pair's other end is the renderer's, as fd 21 (A40's edge: the frontend alone holds "
         "the other end)", request_other_end_renderer, [fds_fe, fds_re, unix_fe]),
    ):
        make_negative(fixtures, "S11", twin, defect, description, ["sandbox-sockets-pair"], mutate, files)
    # R6-R5 (re-review batch 2, F2): the renderer reaches its qube's XenStore filter, which only the frontend may reach
    kinds_b = [kind for _, kind, _ in services(XID["gpu-b"])]

    def renderer_reaches_filter(d: Path) -> None:
        """the review's record: gpu-b's renderer holds fd 21, a client socket connected to the one that gpu-b's filter
        accepted on its XenStore socket /run/qubes-virtgpu-xs/21/sock and holds as fd 7"""
        listening = socket_dirs(XID["gpu-b"])[1] + "/sock"
        for kind, fd, inode, path, peer, rel in (
                ("renderer", 21, 59001, "*", 59002, f"gpu-b/unix-{kinds_b.index('renderer')}.stdout"),
                ("filter", 7, 59002, listening, 59001, "unix-init.stdout")):
            _rows(rel, ss_row("u_str", "ESTAB", path, inode, peer, owner("gpu-b", kind, fd)))(d)
            fds = d / f"private/gpu-b/fds-{kinds_b.index(kind)}.stdout"
            text = fds.read_text()
            held = next(line for line in text.splitlines(keepends=True) if " -> socket:[" in line)
            fds.write_text(text + re.sub(r" \d+ -> socket:\[\d+\]", f" {fd} -> socket:[{inode}]", held))
    make_negative(fixtures, "S11", "basic", "renderer-reaches-filter", "gpu-b's renderer holds a "
                  "connection to the socket that its filter accepted on /run/qubes-virtgpu-xs/21/sock, the qube's XenStore "
                  "socket, which only the frontend may reach (re-review batch 2, F2)",
                  ["sandbox-sockets-dom0", "sandbox-sockets-pair"], renderer_reaches_filter,
                  [f"private/gpu-b/unix-{kinds_b.index('renderer')}.stdout", "private/unix-init.stdout",
                   f"private/gpu-b/fds-{kinds_b.index('renderer')}.stdout", f"private/gpu-b/fds-{kinds_b.index('filter')}.stdout"])
    # the peer rules alone (qa round 6): the client end of a service's accepted socket, whose holders ss names, is not in
    # the frontend's fd listing, so R6-B8's own-end rule never judges it and only the peer rule can reject it
    for defect, description, mutate, files in (
        ("peer-pid1-unstored", "unix-init: pid 1 also holds gpu-a's frontend end of its XenStore stream, which no unit's "
         "descriptor store declares, and the frontend's fd listing does not show that end",
         lambda d: (_edit(d / "private/unix-init.stdout", link, stored_link), drop_fd(d, fds_fe, 6, b + 72)),
         ["private/unix-init.stdout", fds_fe]),
        ("peer-third-holder", "unix-init: qubesd holds gpu-a's frontend end of its XenStore stream beside the frontend, "
         "and the frontend's fd listing does not show that end",
         lambda d: (_edit(d / "private/unix-init.stdout", link, ss_row("u_str", "ESTAB", "*", b + 72, b + 73, link_users[:-1]
                                                                        + ',("qubesd",pid=2931,fd=23))')),
                    drop_fd(d, fds_fe, 6, b + 72)),
         ["private/unix-init.stdout", fds_fe]),
        ("peer-filter-at-renderer", "gpu-a's filter, not its frontend, holds the client end of the renderer's accepted "
         "vhost-user connection, and the frontend's fd listing does not show that end",
         lambda d: (_edit(d / unix_fe, owner("gpu-a", "frontend", 7), owner("gpu-a", "filter", 7)),
                    drop_fd(d, fds_fe, 7, b + 83)),
         [unix_fe, fds_fe]),
    ):
        make_negative(fixtures, "S11", "basic", defect, description, ["sandbox-sockets-pair"], mutate, files)
    # R6-R15 (qa round 6): pid 1 holds a peer for the unit that the peer rule names only in that unit's own store
    filter_n = [kind for _, kind, _ in services(XID["gpu-a"])].index("filter")
    store_fi = f"private/gpu-a/fdstore-{filter_n}.stdout"

    def stored_by_filter(d: Path) -> None:
        """the frontend's end of its XenStore stream, which pid 1 holds beside the frontend, moved from the frontend's
        store to the filter's"""
        drop_fd(d, fds_fe, 6, b + 72)
        fe, fi = (json.loads((d / rel).read_text()) for rel in (store_fe, store_fi))
        for rel, listed in ((store_fe, [e for e in fe if e["inode"] != b + 72]),
                            (store_fi, fi + [e for e in fe if e["inode"] == b + 72])):
            (d / rel).write_text(json.dumps(listed, separators=(",", ":")) + "\n")
    make_negative(fixtures, "S11", "fd-store", "peer-stored-by-filter",
                  "gpu-a's filter, not its frontend, stores the frontend's end of its XenStore stream, which pid 1 holds "
                  "beside the frontend, and the frontend's fd listing does not show that end", ["sandbox-sockets-pair"],
                  stored_by_filter, [fds_fe, store_fe, store_fi])
    # R6-R24 (qa round 6): sibling-probe is collect's systemd-run command line (R6-R7) and nothing else
    for defect, description, change in (
        ("sibling-probe-user", "sibling-probe: `systemd-run --user` in place of `--collect`, so the probe ran in a unit "
         "of root's user service manager, not in a system unit with the renderer's sandbox",
         lambda argv: argv[:4] + ["--user"] + argv[5:]),
        ("sibling-probe-fixed-unit", "sibling-probe: the transient unit is lend-qa-sibling.service, a fixed name, not "
         "the fresh lend-qa-sibling-<16 hex>.service that collect gives each run (R6-R7)",
         lambda argv: argv[:5] + ["--unit=lend-qa-sibling.service"] + argv[6:]),
        ("sibling-probe-wrapped", "sibling-probe: a shell, `/bin/sh -c 'cat /root/sibling-probe.stdout'` with "
         "lend-probe only as its $0, printed a saved copy of the ACCESS lines; lend-probe never ran in the unit",
         lambda argv: argv[:-1] + ["/bin/sh", "-c", "cat /root/sibling-probe.stdout"] + argv[-1:]),
    ):
        make_negative(fixtures, "S11", "basic", defect, description,
                      ["root-baseline-allowed", "sibling-denied", "sibling-properties"],
                      _record("sibling-probe.cmd.json", lambda record, change=change: record.update(argv=change(record["argv"]))))
    # the empty-holders rule alone (qa round 6, s11-v4b-unowned-peer): the other end of the frontend's own socketpair
    # (fds 9 and 10), whose holders ss does not name, is in no fd listing of the qube's units, so R6-B8's own-end rule
    # never judges it, and A40's backend-request channel needs a held other end
    make_negative(fixtures, "S11", "basic", "pair-peer-unowned-unlisted",
                  "unix-frontend: ss names no holder of the other end of gpu-a's frontend's socketpair, and no fd listing "
                  "of gpu-a's units shows that end (the frontend's no longer lists it as fd 10)", ["sandbox-sockets-pair"],
                  lambda d: (_edit(d / unix_fe, ss_row("u_str", "ESTAB", "*", b + 86, b + 85, owner("gpu-a", "frontend", 10)),
                                   ss_row("u_str", "ESTAB", "*", b + 86, b + 85)),
                             drop_fd(d, fds_fe, 10, b + 86)),
                  [unix_fe, fds_fe])


def write(fixtures: Path, name: str, dup_render: bool, fd_store: bool = False, r6: bool = False, hook: bool = False, rc5_video: bool = False, amdgpu_trace: bool = False) -> Path:
    root = fresh(fixtures / "positive" / "S11" / name)
    cd = CaseDir(root, "S11", FLAGS, ARGV)
    sensitive = SENSITIVE[:-1] + ([] if r6 else SECOND_GPU) + SENSITIVE[-1:]
    expect = {**(EXPECT if dup_render else {**EXPECT, **ROUND1_EXPECT}), "sensitive_paths": sensitive}
    cd.expect(expect)
    cd.file("context.json", json.dumps({**CONTEXT, "expect": {**expect, "sensitive_paths": SENSITIVE[:-1]}}, indent=1) + "\n")
    t = 3000 * S
    if r6:
        (root / "POSITIVE.json").write_text(json.dumps({
            "not_applicable": [], "synthetic": "derived from update r6's S11 record (live-pre-r6, run r6): its stores, the "
            "renderer's socketpair with its frontend, and its final list-units with finding B fixed"}, indent=1) + "\n")
    if hook:
        for i, vm in enumerate(("gpu-a", "gpu-b")):
            cd.cmd(f"preflight/gpu-blocked-{vm}", ["qvm-features", vm, "gpu-blocked"], "dom0", 1, "", "",
                   t - (200 - 20 * i) * MS, t - (190 - 20 * i) * MS)
    app_records(cd, "gpu-a", t, dup_render, fd_store, r6, binding=hook, rc5_video=rc5_video)
    app_records(cd, "gpu-b", t + 1 * S, dup_render, fd_store, r6, binding=hook, loaded=(XID["gpu-a"],), rc5_video=rc5_video)
    cd.cmd("init-netns", ["readlink", "/proc/1/ns/net"], "dom0", 0, INIT_NETNS + "\n", "", t + 2 * S, t + 2 * S + 1 * MS)
    cd.cmd("unix-init", ["ss", "-x", "-a", "-n", "-p", "-H"], "dom0", 0,
           INIT_ROWS + unix_tables("gpu-a", fd_store)[1] + unix_tables("gpu-b", fd_store)[1], "", t + 2010 * MS,
           t + 2024 * MS)
    cd.cmd("inet-init", list(SS_INET), "dom0", 0, INIT_INET, "", t + 2025 * MS, t + 2029 * MS)
    cd.cmd("render-vendor", ["cat", f"/sys/class/drm/{RENDER_NODE.rsplit('/', 1)[-1]}/device/vendor"], "dom0", 0,
           "0x1002\n", "", t + 2030 * MS, t + 2031 * MS)
    cd.cmd("dri-nodes", ["ls", "-l", "/dev/dri"], "dom0", 0, DRI_ONE if r6 else DRI_TWO, "", t + 2032 * MS, t + 2034 * MS)
    cd.cmd("qubes-group", ["getent", "group", "qubes"], "dom0", 0, f"qubes:x:{QUBES_GID}:user\n", "",
           t + 2100 * MS, t + 2100 * MS + 3 * MS)
    second = services(XID["gpu-b"])[0][0]
    shown = RENDERER_SHOW.format(xid=XID["gpu-b"])
    cd.cmd("renderer-properties", ["systemctl", "show", "-p", ",".join(SHOW_QUERY), second], "dom0", 0, shown, "",
           t + 2800 * MS, t + 2800 * MS + 35 * MS)
    sandbox = [f"--property={line}" for line in shown.splitlines() if line.split("=", 1)[0] not in ("Id", "ActiveState")]
    cd.cmd("sibling-probe", ["systemd-run", "--wait", "--pipe", "--quiet", "--collect", f"--unit={SIBLING_UNIT}", *sandbox,
                              "/usr/libexec/lend-qa/lend-probe"],
           "dom0", 0, "".join(access(path, SIBLING_ERRNO[path]) for path in sensitive), "", t + 3 * S, t + 3 * S + 620 * MS)
    cd.cmd("root-baseline", ["/usr/libexec/lend-qa/lend-probe"], "dom0", 0,
           "".join(access(path, None) for path in sensitive), "", t + 4 * S, t + 4 * S + 40 * MS)
    show = ["systemctl", "show", "-p", "InvocationID,MainPID"]
    cd.cmd("qubesd-before", show + ["qubesd"], "dom0", 0,
           fmt.systemctl_show({"MainPID": 2931, "InvocationID": "4c9e0a17b3d2468f9e51a7c0d3b86f24"}), "",
           t + 5 * S, t + 5 * S + 30 * MS)
    cd.cmd("second-before", show + [second], "dom0", 0,
           fmt.systemctl_show({"MainPID": PROCS["gpu-b"]["renderer"][1], "InvocationID": d_s04.APPS["gpu-b"]["invocation"]}), "",
           t + 5100 * MS, t + 5100 * MS + 30 * MS)
    kill, killed = t + 10 * S, unit_of("gpu-a", "renderer")
    cd.cmd("kill-target", ["systemctl", "show", "-p", "Id,MainPID,InvocationID,ControlGroup", killed], "dom0", 0,
           fmt.systemctl_show({"Id": killed, "MainPID": PROCS["gpu-a"]["renderer"][1],
                               "InvocationID": invocation("gpu-a", "renderer"), "ControlGroup": cgroup(killed)}), "",
           kill - 40 * MS, kill - 25 * MS)
    cd.cmd("kill", ["systemctl", "kill", "--signal=SIGKILL", services(XID["gpu-a"])[0][0]], "dom0", 0, "", "", kill, kill + 310 * MS)
    cd.cmd("stale-connect", ["/usr/libexec/lend-qa/lend-probe"], "dom0", 0,
           access(socket_path(XID["gpu-a"]), "ENOENT"), "", kill + 1 * S, kill + 1 * S + 4 * MS)
    ta = t + 12 * S
    d_s04.client(cd, "after-kill/client", "gpu-b", [NONCE_S11], ta, [520 * MS], [900 * MS])
    d_s04.marker_observations(cd, "after-kill/", "gpu-b", 1, NONCE_S11, ta + 650 * MS)
    cd.cmd("after-kill/label", ["qvm-prefs", "gpu-b", "label"], "dom0", 0, "blue\n", "", ta + 1100 * MS, ta + 1380 * MS)
    # collect's gpu.server(): the app's XID, UUID and renderer unit, whose invocation's journal it then reads
    cd.cmd("after-kill/server-xid", ["xl", "domid", "gpu-b"], "dom0", 0, f"{XID['gpu-b']}\n", "", ta + 1390 * MS,
           ta + 1396 * MS)
    cd.cmd("after-kill/server-uuid", ["qvm-prefs", "gpu-b", "uuid"], "dom0", 0, UUID["gpu-b"] + "\n", "", ta + 1400 * MS,
           ta + 1470 * MS)
    cd.cmd("after-kill/server-unit", ["systemctl", "show", "-p", "Id,InvocationID", second], "dom0", 0,
           fmt.systemctl_show({"Id": second, "InvocationID": d_s04.APPS["gpu-b"]["invocation"]}), "", ta + 1475 * MS,
           ta + 1495 * MS)
    if amdgpu_trace:
        bpid = PROCS["gpu-b"]["renderer"][1]
        cd.cmd("after-kill/server-pid", ["systemctl", "show", "-p", "MainPID", second], "dom0", 0,
               f"MainPID={bpid}\n", "", ta + 1496 * MS, ta + 1499 * MS)
        cd.cmd("after-kill/server-log", ["journalctl", "-o", "short-monotonic",
               f"_SYSTEMD_INVOCATION_ID={d_s04.APPS['gpu-b']['invocation']}"], "dom0", 0,
               "-- No entries --\n", "", ta + 1500 * MS, ta + 1520 * MS)
        amd_txt = _amdgpu_trace_text(_amdgpu_entries(ta, bpid))
        cd.file("after-kill/amdgpu-trace.txt", amd_txt)
        cd.file("after-kill/amdgpu-trace-stats.txt", m_tracefs.stats_text(amd_txt))
        cd.file("after-kill/amdgpu-trace-clock.txt", m_tracefs.trace_clock_text("mono"))
    else:
        d_s04.server(cd, "after-kill/", "gpu-b", ta + 1500 * MS, [(ta + 300 * MS, 1, 7), (ta + 311 * MS, 1, 8)], 2,
                     unit_record=False)
    cd.cmd("restart-qubesd", ["systemctl", "restart", "qubesd"], "dom0", 0, "", "", t + 20 * S, t + 22 * S)
    cd.cmd("qubesd-after", show + ["qubesd"], "dom0", 0,
           fmt.systemctl_show({"MainPID": 9120, "InvocationID": "e6b1f4a2c07d4935b8e2d1a0c9f37b58"}), "",
           t + 25 * S, t + 25 * S + 30 * MS)
    cd.cmd("second-after", show + [second], "dom0", 0,
           fmt.systemctl_show({"MainPID": PROCS["gpu-b"]["renderer"][1], "InvocationID": d_s04.APPS["gpu-b"]["invocation"]}), "",
           t + 25100 * MS, t + 25100 * MS + 30 * MS)
    tc = t + 30 * S
    xa, xb = XID["gpu-a"], XID["gpu-b"]
    cd.session("cross-qube", ["/usr/libexec/lend-qa/lend-probe"], "dom0", 0, [
        (tc + 5 * MS, "in", f"restrict {xa}"), (tc + 6 * MS, "out", f"RESTRICT dom={xa} result=ok"),
        (tc + 7 * MS, "in", f"open {xb} 0x140000 262144"),
        (tc + 8 * MS, "out", f"OPEN dom={xb} first_gfn=0x140000 nr=262144 result=error errno=EPERM")], tc, tc + 11 * MS)
    tf = t + 50 * S
    for n, vm in enumerate(("gpu-a", "gpu-b")):   # R6-B10: clean-after-stop reads the final records after these
        cd.cmd(f"stop-{vm}", ["qvm-shutdown", "--wait", vm], "dom0", 0, "", "", tf - (9 - 4 * n) * S, tf - (6 - 4 * n) * S)
    names = [name for vm in ("gpu-a", "gpu-b") for name, _, _ in services(XID[vm])]
    dirs = [d for vm in ("gpu-a", "gpu-b") for d in socket_dirs(XID[vm])]
    cd.cmd("final-units", ["systemctl", "list-units", "--all", "--plain", "--no-legend", "--full", *names], "dom0", 0,
           r6_listing() if r6 else "", "", tf, tf + 40 * MS)
    cd.cmd("final-results", ["systemctl", "show", "-p", "Id,ActiveState,Result", *names], "dom0", 0,
           "\n".join(fmt.systemctl_show({"Result": "signal" if name == killed else "success", "Id": name,
                                         "ActiveState": "failed" if name == killed else "inactive"}) for name in names),
           "", tf + 50 * MS, tf + 80 * MS)
    cd.cmd("final-sockets", ["find", *dirs, "-type", "s"], "dom0", 1, "",
           "".join(f"find: '{d}': No such file or directory\n" for d in dirs), tf + 100 * MS, tf + 105 * MS)
    cd.cmd("final-killed", ["systemctl", "show", "-p", STATE_PROPS, killed], "dom0", 0,
           state_show("gpu-a", "renderer", MainPID=0, Result="signal", ExecMainCode=2, ExecMainStatus=9, ControlGroup="",
                      ActiveState="failed", SubState="failed"), "", tf + 120 * MS, tf + 150 * MS)
    procs = f"/sys/fs/cgroup{cgroup(killed)}/cgroup.procs"
    cd.cmd("final-killed-procs", ["cat", procs], "dom0", 1, "", f"cat: '{procs}': No such file or directory\n",
           tf + 160 * MS, tf + 161 * MS)
    if hook:
        cd.cmd("final-blocked", ["qvm-features", "gpu-a", "gpu-blocked"], "dom0", 1, "", "", tf + 170 * MS, tf + 180 * MS)
    return root


# === Round 10b S11 r10-observer-unblocked + r10-rc5-amdgpu-trace fixtures ===
import sys
_R10_LENDQA = Path(__file__).resolve().parents[2]
if str(_R10_LENDQA) not in sys.path:
    sys.path.insert(0, str(_R10_LENDQA))
from lendqa.cases import s11 as _s11_mod  # noqa: E402

SERVICE_DROPINS = "/usr/lib/systemd/system/service.d/10-timeout-abort.conf /usr/lib/systemd/system/service.d/50-keep-warm.conf"


def _quote_word(w: str) -> str:
    if _s11_mod.SHOWN_WORD.fullmatch(w):
        return w
    return '"' + w.replace('\\', '\\\\').replace('"', '\\"') + '"'


def mounts_argv(xid: int) -> list[str]:
    return [*_s11_mod.SHOW_MOUNTS, *_s11_mod.mount_units(str(xid))]


def mounts_show(xid: int) -> str:
    names = _s11_mod.mount_units(str(xid))
    blocks = []
    for name in names:
        if name == "-.mount":
            blocks.append("Id=-.mount\nLoadState=loaded\nFragmentPath=/run/systemd/generator/-.mount")
        elif name == "tmp.mount":
            blocks.append("Id=tmp.mount\nLoadState=loaded\nFragmentPath=/usr/lib/systemd/system/tmp.mount")
        else:
            blocks.append(f"Id={name}\nLoadState=not-found\nFragmentPath=")
    return "\n\n".join(blocks) + "\n"


def binding_argv(xid: int) -> list[str]:
    units = _s11_mod.binding_units(str(xid))
    return [*_s11_mod.SHOW_BINDING, *(units[k] for k in _s11_mod.BINDING_ORDER)]


def binding_show(xid: int, others: tuple = (), rc5_video: bool = False, video_installed: bool = True) -> str:
    xs = str(xid)
    units = _s11_mod.binding_units(xs)
    facts = _s11_mod.mount_facts(mounts_show(xid), _s11_mod.mount_units(xs))
    all_xids = (*others, xid)
    members = {kind: {tmpl.format(xid=str(x)) for x in all_xids} for kind, tmpl in _s11_mod.SERVICES}
    asked = tuple(_s11_mod.SHOW_BINDING[3].split(","))
    blocks = []
    for kind in _s11_mod.BINDING_ORDER:
        unit = units[kind]
        want = _s11_mod.expected_binding(
            kind, units, xs, facts, members.get(kind.removesuffix("-slice"), members["renderer"]),
            rc5_video=rc5_video)
        if rc5_video and video_installed and kind == "filter":
            want["Before"].add(_s11_mod.VIDEO_HOST.format(xid=xs))
        props = asked if unit.endswith(".service") else tuple(pr for pr in asked if pr not in _s11_mod.SERVICE_SETTINGS)
        vals = {"Id": unit, "FragmentPath": _s11_mod.unit_fragment(unit),
                "DropInPaths": SERVICE_DROPINS if unit.endswith(".service") else ""}
        vals.update(_s11_mod.settings(kind, unit))
        for pr in (*_s11_mod.DEPENDENCIES, *_s11_mod.MOUNTS_FOR):
            vals[pr] = " ".join(_quote_word(w) for w in sorted(want[pr]))
        blocks.append("\n".join(f"{pr}={vals[pr]}" for pr in props))
    return "\n\n".join(blocks) + "\n"


def _amdgpu_trace_line(ns: int, task: tuple[str, int], tgid: int | None, cpu: int, text: str) -> str:
    usecs = (ns + 500) // 1000
    return (f"{task[0]:>16}-{task[1]:<7d} {'(-------)' if tgid is None else f'({tgid:7d})'} [{cpu:03d}] ..... "
            f"{usecs // 1_000_000:5d}.{usecs % 1_000_000:06d}: {text}\n")


def _amdgpu_trace_text(entries: list[tuple]) -> str:
    entries = sorted(entries, key=lambda e: e[0])
    prec = " " * 12
    head = ["# tracer: nop", "#", f"# entries-in-buffer/entries-written: {len(entries)}/{len(entries)}   #P:8", "#",
            f"#                            {prec}  _-----=> irqs-off/BH-disabled",
            f"#                            {prec} / _----=> need-resched",
            f"#                            {prec}| / _---=> hardirq/softirq",
            f"#                            {prec}|| / _--=> preempt-depth",
            f"#                            {prec}||| / _-=> migrate-disable",
            f"#                            {prec}|||| /     delay",
            "#           TASK-PID       TGID    CPU#  |||||  TIMESTAMP  FUNCTION",
            "#              | |           |       |   |||||     |         |"]
    return "\n".join(head) + "\n" + "".join(_amdgpu_trace_line(*e) for e in entries)


def _amdgpu_entries(ta: int, pid: int, *, begin_off: int = -1 * MS, sub_offs: tuple[int, ...] = (300 * MS, 311 * MS),
                    sub_tgid: int | None = None) -> list[tuple]:
    tgid = pid if sub_tgid is None else sub_tgid
    col_task = ("python3", 3301)
    srv_task = ("qubes-virtgpu-h", pid)
    entries = [(ta + begin_off, col_task, col_task[1], 0, "tracing_mark_write: lend-qa-amdgpu begin")]
    for i, off in enumerate(sub_offs, 1):
        entries.append((ta + off, srv_task, tgid, 2 + i % 2,
                        f"amdgpu_cs_ioctl: timeline=gfx_0.0.0, fence=12:{i}, ring_name=gfx_0.0.0, num_ibs=1"))
    entries.append((ta + 1060 * MS, col_task, col_task[1], 0, "tracing_mark_write: lend-qa-amdgpu end"))
    return entries


def _mutate_block_prop(rel: str, unit_id: str, prop: str, fn):
    def mut(d: Path) -> None:
        path = d / rel
        blocks = path.read_text().removesuffix("\n").split("\n\n")
        out = []
        hit = 0
        for b in blocks:
            lines = b.split("\n")
            if f"Id={unit_id}" in lines:
                hit += 1
                new_lines = []
                for ln in lines:
                    if ln.startswith(prop + "="):
                        val = ln.split("=", 1)[1]
                        new_lines.append(f"{prop}={fn(val)}")
                    else:
                        new_lines.append(ln)
                out.append("\n".join(new_lines))
            else:
                out.append(b)
        assert hit == 1, f"{rel}: Id={unit_id} hit {hit}"
        path.write_text("\n\n".join(out) + "\n")
    return mut


def _add_word(word: str):
    return lambda val: f"{val} {word}".strip()


def r10b_negatives(fixtures: Path) -> None:
    xa = XID["gpu-a"]
    deps = "private/gpu-a/frontend-deps.stdout"
    front = f"xen-vhost-frontend@{xa}.service"
    filt = f"qubes-virtgpu-xenstore@{xa}.service"
    vid = f"qubes-video-host@{xa}.service"
    for defect, desc, mut in (
        ("r10-rc5-video-after-only", "gpu-a frontend has qubes-video-host@12.service in After= without PropagatesStopTo=",
         _mutate_block_prop(deps, front, "After", _add_word(vid))),
        ("r10-rc5-video-stop-only", "gpu-a frontend has qubes-video-host@12.service in PropagatesStopTo= without After=",
         _mutate_block_prop(deps, front, "PropagatesStopTo", _add_word(vid))),
        ("r10-rc5-extra-unit-both", "gpu-a frontend has unrelated qubes-extra@12.service in both After= and PropagatesStopTo=",
         lambda d: (_mutate_block_prop(deps, front, "After", _add_word("qubes-extra@12.service"))(d),
                    _mutate_block_prop(deps, front, "PropagatesStopTo", _add_word("qubes-extra@12.service"))(d))),
        ("r10-rc3-filter-before-video", "gpu-a filter has Before=qubes-video-host@12.service under rc3 without frontend video edge",
         _mutate_block_prop(deps, filt, "Before", _add_word(vid))),
        ("r10-rc5-requires-video", "gpu-a frontend adds Requires=qubes-video-host@12.service under r10-rc5",
         _mutate_block_prop(deps, front, "Requires", _add_word(vid))),
    ):
        twin = "r10-rc5-amdgpu-trace" if defect == "r10-rc5-requires-video" else "r10-observer-unblocked"
        make_negative(fixtures, "S11", twin, defect, desc, ["frontend-binding"], mut, [deps])

    ta_rc5 = 3000 * S + 12 * S
    bpid = PROCS["gpu-b"]["renderer"][1]
    def write_amd_trace(entries, clock=None, overrun=None):
        def mut(d: Path) -> None:
            if clock is not None:
                (d / "private/after-kill/amdgpu-trace-clock.txt").write_text(m_tracefs.trace_clock_text(clock))
                return
            txt_t = _amdgpu_trace_text(entries)
            if overrun is not None:
                (d / "private/after-kill/amdgpu-trace-stats.txt").write_text(m_tracefs.stats_text(txt_t, overrun=overrun))
                return
            (d / "private/after-kill/amdgpu-trace.txt").write_text(txt_t)
            (d / "private/after-kill/amdgpu-trace-stats.txt").write_text(m_tracefs.stats_text(txt_t))
        return mut
    trace_and_stats = ["private/after-kill/amdgpu-trace.txt", "private/after-kill/amdgpu-trace-stats.txt"]
    for defect, desc, mut, fls in (
        ("amdgpu-trace-wrong-tgid", "after-kill/amdgpu-trace.txt: amdgpu_cs_ioctl events belong to another tgid, not gpu-b server",
         write_amd_trace(_amdgpu_entries(ta_rc5, bpid, sub_tgid=9999)), None),
        ("amdgpu-trace-before-kill", "after-kill/amdgpu-trace.txt: amdgpu_cs_ioctl events occurred inside client window but before kill ended",
         lambda d: (_moved("kill.cmd.json", 2090 * MS)(d),
                    write_amd_trace(_amdgpu_entries(ta_rc5, bpid, sub_offs=(300 * MS,)))(d)),
         ["private/kill.cmd.json", *trace_and_stats]),
        ("amdgpu-trace-overrun", "after-kill/amdgpu-trace-stats.txt: tracefs ring buffer overwrote events (overrun > 0)",
         write_amd_trace(_amdgpu_entries(ta_rc5, bpid), overrun={2: 17}), None),
        ("amdgpu-trace-local-clock", "after-kill/amdgpu-trace-clock.txt: traced on local instead of mono",
         write_amd_trace(_amdgpu_entries(ta_rc5, bpid), clock="local"), None),
        ("amdgpu-trace-begins-late", "after-kill/amdgpu-trace.txt: begin mark is after client started (unbracketed)",
         write_amd_trace(_amdgpu_entries(ta_rc5, bpid, begin_off=50 * MS)), trace_and_stats),
        ("amdgpu-trace-zero-submits", "after-kill/amdgpu-trace.txt: bracketed trace with 0 amdgpu_cs_ioctl submissions",
         write_amd_trace(_amdgpu_entries(ta_rc5, bpid, sub_offs=())), trace_and_stats),
    ):
        make_negative(fixtures, "S11", "r10-rc5-amdgpu-trace", defect, desc, ["other-keeps-rendering"], mut, fls)
