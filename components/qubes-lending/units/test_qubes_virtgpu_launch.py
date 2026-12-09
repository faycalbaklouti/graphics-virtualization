"""Tests of qubes-virtgpu-launch.

Test doubles, labelled as such: os.open of /dev/xen/* opens a plain file
instead of the device; fcntl.ioctl records the call instead of reaching the
kernel; xen.lowlevel.xc is a module that answers domain_getinfo from a list
that the test sets. The notification socket is a real AF_UNIX datagram
socket, so the stored descriptors arrive through real SCM_RIGHTS messages.
"""

# pytest fixtures are arguments named like the fixture, and the test names
# say what each test checks.
# pylint: disable=redefined-outer-name,missing-function-docstring

import errno
import importlib.machinery
import importlib.util
import os
import pathlib
import socket
import stat
import sys
import types
import uuid

import pytest

UUID = "7db78950-c467-4863-94d1-af59806384ea"
OTHER_UUID = "f2c3d7b4-5d9e-4c8f-8a61-0c2f8e9b7a13"


class Xc:  # pylint: disable=too-few-public-methods
    """Test double of xen.lowlevel.xc.xc, of the one method that the launcher
    calls: the domains are in ``domains``"""

    domains = []
    calls = []

    def domain_getinfo(self, first_dom=0, max_doms=1024):
        self.calls.append(("domain_getinfo", first_dom, max_doms))
        found = [d for d in self.domains if d["domid"] >= first_dom]
        return found[:max_doms]


class XcError(RuntimeError):
    """Test double of xen.lowlevel.xc.Error"""


def _fake_xen():
    """Install the test double of dom0's Xen Python bindings"""
    xen = types.ModuleType("xen")
    lowlevel = types.ModuleType("xen.lowlevel")
    xc = types.ModuleType("xen.lowlevel.xc")
    xc.xc, xc.Error = Xc, XcError
    xen.lowlevel, lowlevel.xc = lowlevel, xc
    sys.modules.update(
        {"xen": xen, "xen.lowlevel": lowlevel, "xen.lowlevel.xc": xc}
    )


_fake_xen()
HERE = pathlib.Path(__file__).resolve().parent
_loader = importlib.machinery.SourceFileLoader(
    "qubes_virtgpu_launch", str(HERE / "qubes-virtgpu-launch")
)
_spec = importlib.util.spec_from_loader(_loader.name, _loader)
launch = importlib.util.module_from_spec(_spec)
_loader.exec_module(launch)


def domain(xid, qube=UUID, dying=False):
    """What domain_getinfo reports about a domain"""
    return {
        "domid": xid,
        "dying": int(dying),
        "handle": list(uuid.UUID(qube).bytes),
    }


class Host:  # pylint: disable=too-many-instance-attributes
    """Test double of the devices, ioctls and Xen of dom0"""

    def __init__(self, tmp_path, monkeypatch):
        self.dir = tmp_path / "dev-xen"
        self.dir.mkdir()
        self.opened = {}  # fd -> device
        self.inodes = {}  # inode -> device
        self.events = []  # ioctl, domain_getinfo and setns calls, in order
        self.fail_ioctl = {}  # device -> errno
        real_open = os.open

        def fake_open(path, flags, *args, **kwargs):
            if path == "/proc/1/ns/mnt":
                # the mount namespace of the service manager
                fd = real_open(str(tmp_path), os.O_RDONLY)
                self.namespaces.add(fd)
                return fd
            if isinstance(path, str) and path.startswith("/dev/xen/"):
                stand_in = self.dir / os.path.basename(path)
                stand_in.touch()
                fd = real_open(str(stand_in), flags)
                self.opened[fd] = path
                self.inodes[os.fstat(fd).st_ino] = path
                return fd
            return real_open(path, flags, *args, **kwargs)

        def fake_ioctl(fd, request, arg):
            device = self.opened[fd]
            self.events.append(("ioctl", device, request, arg))
            if device in self.fail_ioctl:
                code = self.fail_ioctl[device]
                raise OSError(code, os.strerror(code))
            return arg

        def fake_setns(fd, nstype):
            assert fd in self.namespaces
            self.events.append(("setns", nstype))

        self.namespaces = set()
        self.listeners = []
        monkeypatch.setattr(os, "open", fake_open)
        monkeypatch.setattr(os, "setns", fake_setns)
        monkeypatch.setattr(launch.fcntl, "ioctl", fake_ioctl)
        monkeypatch.setattr(Xc, "domains", [])
        monkeypatch.setattr(Xc, "calls", self.events)
        self.records = tmp_path / "qubes-virtio-gpu"
        self.records.mkdir()
        monkeypatch.setattr(launch, "INSTANCE_DIR", str(self.records))
        self.filter_dir = tmp_path / "qubes-virtgpu-xs"
        # raising=False: the round-1 launcher has no filter (pre-fix runs)
        monkeypatch.setattr(
            launch, "FILTER_DIR", str(self.filter_dir), raising=False
        )
        self.notify = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.notify.bind(str(tmp_path / "notify"))
        self.notify.setblocking(False)
        monkeypatch.setenv("NOTIFY_SOCKET", str(tmp_path / "notify"))

    def qube(self, xid, recorded=UUID, running=UUID, dying=False):
        """qubesd's record for XID, and the domain that Xen has there"""
        if recorded:
            (self.records / str(xid)).write_text(recorded + "\n")
        if running:
            Xc.domains = sorted(
                Xc.domains + [domain(xid, running, dying)],
                key=lambda d: d["domid"],
            )

    def filter(self, xid=42):
        """Test double of the XenStore filter of XID: a listening socket"""
        (self.filter_dir / str(xid)).mkdir(parents=True)
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(self.filter_dir / str(xid) / "sock"))
        listener.listen(1)
        self.listeners.append(listener)
        return str(self.filter_dir / str(xid) / "sock")

    def ioctls(self):
        return [event[1:] for event in self.events if event[0] == "ioctl"]

    def stored(self):
        """(name, device the descriptor refers to) for each stored fd"""
        result = []
        while True:
            try:
                msg, fds, _, _ = socket.recv_fds(self.notify, 4096, 8)
            except BlockingIOError:
                return result
            fields = dict(
                line.split("=", 1) for line in msg.decode().splitlines()
            )
            assert fields["FDSTORE"] == "1" and len(fds) == 1
            if stat.S_ISSOCK(os.fstat(fds[0]).st_mode):
                with socket.socket(fileno=fds[0]) as sock:
                    if sock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN):
                        device = ("listening", sock.getsockname())
                    else:
                        device = ("connected", sock.getpeername())
            else:
                device = self.inodes[os.fstat(fds[0]).st_ino]
                os.close(fds[0])
            result.append((fields["FDNAME"], device))

    def all_closed(self):
        """The launcher kept none of the descriptors it opened"""
        for fd in self.opened:
            try:
                os.fstat(fd)
            except OSError:
                continue
            return False
        return True


@pytest.fixture
def host(tmp_path, monkeypatch):
    h = Host(tmp_path, monkeypatch)
    yield h
    h.notify.close()
    for listener in h.listeners:
        listener.close()


DOMID = (42).to_bytes(2, "little")
GNTDEV = ("/dev/xen/gntdev", 0x0002470D, DOMID)


def test_frontend_gets_privcmd_evtchn_and_gntdev_restricted(host):
    sock = host.filter()
    host.qube(42)
    assert launch.main(["launch", "frontend", "42"]) == 0
    assert host.ioctls() == [
        ("/dev/xen/privcmd", 0x00025006, DOMID),
        ("/dev/xen/evtchn", 0x00024506, DOMID),
        GNTDEV,
    ]
    assert host.stored() == [
        ("privcmd", "/dev/xen/privcmd"),
        ("evtchn", "/dev/xen/evtchn"),
        ("gntdev", "/dev/xen/gntdev"),
        ("xenbus", ("connected", sock)),
    ]
    assert host.all_closed()


def test_frontend_connects_to_its_filter_from_the_host_namespace(host):
    host.filter()
    host.qube(42)
    assert launch.main(["launch", "frontend", "42"]) == 0
    # after the identity check, from the service manager's mount namespace
    assert host.events[-2:] == [
        ("domain_getinfo", 42, 1),
        ("setns", os.CLONE_NEWNS),
    ]


def test_frontend_refused_without_its_filter(host):
    host.qube(42)
    assert launch.main(["launch", "frontend", "42"]) == 1
    assert host.stored() == [] and host.all_closed()


def test_server_gets_gntdev_restricted(host):
    host.qube(42)
    assert launch.main(["launch", "server", "42"]) == 0
    assert host.ioctls() == [GNTDEV]
    assert host.stored() == [("gntdev", "/dev/xen/gntdev")]
    assert host.all_closed()


def test_xenstore_filter_gets_xenbus_and_its_socket(host):
    host.qube(42)
    assert launch.main(["launch", "xenstore", "42"]) == 0
    assert host.ioctls() == []
    assert host.stored() == [
        ("xenbus", "/dev/xen/xenbus"),
        ("listen", ("listening", str(host.filter_dir / "42" / "sock"))),
    ]
    for directory in (host.filter_dir, host.filter_dir / "42"):
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert host.all_closed()


def test_a_stale_filter_socket_is_replaced(host):
    # left by the filter of an earlier domain with this ID
    (host.filter_dir / "42").mkdir(parents=True)
    with socket.socket(socket.AF_UNIX) as stale:
        stale.bind(str(host.filter_dir / "42" / "sock"))
    host.qube(42)
    assert launch.main(["launch", "xenstore", "42"]) == 0
    assert host.stored()[-1] == (
        "listen",
        ("listening", str(host.filter_dir / "42" / "sock")),
    )


def test_xenstore_stopped_removes_the_socket_and_its_directory(host):
    host.qube(42)
    assert launch.main(["launch", "xenstore", "42"]) == 0
    (host.filter_dir / "43").mkdir()  # another domain's
    assert launch.main(["launch", "xenstore-stopped", "42"]) == 0
    assert os.listdir(host.filter_dir) == ["43"]


def test_xenstore_stopped_after_a_start_that_made_nothing(host):
    assert launch.main(["launch", "xenstore-stopped", "42"]) == 0
    (host.filter_dir / "42").mkdir(parents=True)  # failed before the bind
    assert launch.main(["launch", "xenstore-stopped", "42"]) == 0
    assert os.listdir(host.filter_dir) == []
    assert host.opened == {}


@pytest.mark.parametrize("arg", ["0", "../42", "32752"])
def test_xenstore_stopped_refuses_what_is_no_domain_id(host, arg):
    (host.filter_dir / "42").mkdir(parents=True)
    assert launch.main(["launch", "xenstore-stopped", arg]) == 1
    assert os.listdir(host.filter_dir) == ["42"]


@pytest.mark.parametrize("code", [errno.ENOTTY, errno.EINVAL])
@pytest.mark.parametrize("kind", ["server", "frontend"])
def test_refuses_a_gntdev_without_domain_restriction(host, kind, code):
    # ENOTTY: a kernel without IOCTL_GNTDEV_RESTRICT_DOMID
    host.qube(42)
    host.fail_ioctl["/dev/xen/gntdev"] = code
    assert launch.main(["launch", kind, "42"]) == 1
    assert host.stored() == [] and host.all_closed()


def test_refuses_failed_evtchn_restriction(host):
    host.qube(42)
    host.fail_ioctl["/dev/xen/evtchn"] = errno.EINVAL
    assert launch.main(["launch", "frontend", "42"]) == 1
    assert host.stored() == [] and host.all_closed()


@pytest.mark.parametrize(
    "arg",
    [
        "0",
        "-1",
        "32752",
        "65535",
        "99999",
        "abc",
        "4 2",
        "+42",
        "042",
        "42\n",
        "\u0664\u0662",  # Arabic-Indic digits
        "\u00b2",  # superscript two
        "4\u00b2",
        "\uff14\uff12",  # fullwidth digits
        "",
    ],
)
def test_refuses_dom0_and_non_domains(host, arg):
    for xid in (0, 2, 42):
        host.qube(xid)
    assert launch.main(["launch", "frontend", arg]) == 1
    assert host.opened == {} and host.stored() == []


@pytest.mark.parametrize("xid", [32752, 32767, 65535, 99999])
def test_refuses_reserved_domain_ids_that_have_a_record(host, xid):
    # a record and a domain: only the range check can refuse it
    host.qube(xid)
    assert launch.main(["launch", "server", str(xid)]) == 1
    assert host.opened == {} and host.stored() == []


def test_accepts_the_highest_domain_id(host):
    host.qube(32751)
    assert launch.main(["launch", "server", "32751"]) == 0
    assert host.stored() == [("gntdev", "/dev/xen/gntdev")]


@pytest.mark.parametrize("kind", ["xenstore", "server", "frontend"])
def test_refuses_a_domain_without_an_instance(host, kind):
    host.qube(42, recorded=None)
    assert launch.main(["launch", kind, "42"]) == 1
    assert host.opened == {} and host.stored() == []


@pytest.mark.parametrize("kind", ["xenstore", "server", "frontend"])
def test_refuses_a_domain_that_is_another_qube(host, kind):
    # Xen reused the ID for another qube after qubesd recorded the instance
    host.qube(42, running=OTHER_UUID)
    assert launch.main(["launch", kind, "42"]) == 1
    assert host.stored() == [] and host.all_closed()
    assert not host.filter_dir.exists()
    assert ("setns", os.CLONE_NEWNS) not in host.events


@pytest.mark.parametrize("kind", ["xenstore", "server", "frontend"])
@pytest.mark.parametrize("case", ["gone", "next domain", "dying"])
def test_refuses_a_domain_that_is_gone(host, kind, case):
    host.qube(42, running=None)
    if case == "next domain":
        # domain_getinfo(42, 1) reports the next domain there is
        host.qube(43, recorded=None)
    if case == "dying":
        host.qube(42, recorded=None, dying=True)
    assert launch.main(["launch", kind, "42"]) == 1
    assert host.stored() == [] and host.all_closed()


def test_xen_error_stores_nothing(host, monkeypatch):
    host.qube(42)

    def fail(self, first_dom=0, max_doms=1024):
        raise XcError("privcmd unavailable")

    monkeypatch.setattr(Xc, "domain_getinfo", fail)
    assert launch.main(["launch", "server", "42"]) == 1
    assert host.stored() == [] and host.all_closed()


@pytest.mark.parametrize("kind", ["server", "frontend"])
def test_identity_checked_after_the_restrictions(host, kind):
    host.filter()
    host.qube(42)
    assert launch.main(["launch", kind, "42"]) == 0
    calls = [e[0] for e in host.events if e[0] != "setns"]
    assert calls == ["ioctl"] * len(launch.DEVICES[kind]) + ["domain_getinfo"]


@pytest.mark.parametrize(
    "argv", [["launch"], ["launch", "server"], ["launch", "renderer", "42"]]
)
def test_usage(host, argv):
    assert launch.main(argv) == 2
    assert host.opened == {}
