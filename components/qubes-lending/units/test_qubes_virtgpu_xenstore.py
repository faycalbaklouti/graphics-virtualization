"""Tests of qubes-virtgpu-xenstore.

Test doubles, labelled as such: socket pairs stand in for dom0's
/dev/xen/xenbus, where the test plays XenStore, and for the frontend's
connection, where the test plays the frontend. The listening socket is a
real AF_UNIX socket in a temporary directory. Nothing reaches Xen.
"""

# pytest fixtures are arguments named like the fixture, and the test names
# say what each test checks.
# pylint: disable=redefined-outer-name,missing-function-docstring

import fcntl
import importlib.machinery
import importlib.util
import os
import pathlib
import socket
import struct
import termios
import threading
import types

import pytest

HERE = pathlib.Path(__file__).resolve().parent
_loader = importlib.machinery.SourceFileLoader(
    "qubes_virtgpu_xenstore", str(HERE / "qubes-virtgpu-xenstore")
)
_spec = importlib.util.spec_from_loader(_loader.name, _loader)
xs = importlib.util.module_from_spec(_spec)
_loader.exec_module(xs)

XID = 42
DEVICE = b"/local/domain/42/device/virtio-mmio"
VM = b"/local/domain/42/vm"
BACKEND = b"/local/domain/0/backend/virtio/42"
RELATIVE = b"backend/virtio/42"
DIRECTORY, READ, GET_PERMS, WATCH, UNWATCH = 1, 2, 3, 4, 5
TRANSACTION_START, TRANSACTION_END, INTRODUCE = 6, 7, 8
GET_DOMAIN_PATH, WRITE, MKDIR, RM, SET_PERMS = 10, 11, 12, 13, 14
WATCH_EVENT, ERROR = 15, 16


def message(kind, payload, req_id=7, tx_id=0):
    return struct.pack("=4I", kind, req_id, tx_id, len(payload)) + payload


def request(kind, path, extra=b"\0"):
    """The payload of a request of KIND for PATH"""
    if kind == WRITE:
        return path + b"\0value"
    if kind in (WATCH, UNWATCH):
        return path + b"\0token\0"
    return path + extra


ALLOWED = [
    ("read-device", READ, DEVICE + b"\0"),
    ("read-device-node", READ, DEVICE + b"/0/state\0"),
    ("read-vm", READ, VM + b"\0"),
    ("read-backend", READ, BACKEND + b"/0/state\0"),
    ("read-relative-backend", READ, RELATIVE + b"/0/frontend\0"),
    ("directory-device", DIRECTORY, DEVICE + b"\0"),
    ("directory-backend", DIRECTORY, BACKEND + b"\0"),
    ("directory-relative-backend", DIRECTORY, RELATIVE + b"\0"),
    ("write-relative-backend", WRITE, RELATIVE + b"/0/state\x004"),
    ("write-backend-empty-value", WRITE, BACKEND + b"/0/state\0"),
    ("mkdir-backend-state", MKDIR, BACKEND + b"/0/state\0"),
    ("rm-relative-backend", RM, RELATIVE + b"/0/x\0"),
    ("watch-device", WATCH, DEVICE + b"/0\0" + DEVICE + b"/0\0"),
    ("watch-relative-backend", WATCH, RELATIVE + b"\0" + RELATIVE + b"\0"),
    ("transaction-start", TRANSACTION_START, b"\0"),
]


@pytest.mark.parametrize(
    "kind,payload", [a[1:] for a in ALLOWED], ids=[a[0] for a in ALLOWED]
)
def test_allowed_requests_are_forwarded(kind, payload):
    assert xs.Policy(XID).refusal(kind, 0, payload) is None


ALLOWED_TYPES = {DIRECTORY, READ, WATCH, UNWATCH, TRANSACTION_START}
ALLOWED_TYPES |= {TRANSACTION_END, WRITE, MKDIR, RM}


@pytest.mark.parametrize(
    "kind", sorted(set(range(27)) - ALLOWED_TYPES) + [0xFFFF]
)
@pytest.mark.parametrize(
    "payload",
    [BACKEND + b"\0", RELATIVE + b"\0", b"42\0", BACKEND + b"\0t\0", b"\0"],
)
def test_every_other_type_is_refused(kind, payload):
    # GET_PERMS, INTRODUCE, RELEASE, GET_DOMAIN_PATH, SET_PERMS, RESUME,
    # SET_TARGET, RESET_WATCHES, CONTROL, WATCH_EVENT, ERROR and the others,
    # even for the paths of the domain
    assert xs.Policy(XID).refusal(kind, 0, payload) == xs.REFUSED


OUTSIDE = [
    b"/local/domain/43/device/virtio-mmio",
    b"/local/domain/420/device/virtio-mmio",
    b"/local/domain/42/device/virtio-mmio0",
    b"/local/domain/42/device/vbd/51712",
    b"/local/domain/42/device",
    b"/local/domain/42",
    b"/local/domain/42/vmx",
    b"/local/domain/42/vm/x",
    b"/local/domain/0/backend/virtio/43/0/state",
    b"/local/domain/0/backend/virtio/420",
    b"/local/domain/0/backend/virtio",
    b"backend/virtio/4",
    b"backend/virtio/420/0",
    b"backend/virtio",
    b"backend/vbd/42/51712",
    b"/local/domain/0/backend/virtio/42/../43",
    b"backend/virtio/42/../../vbd/42",
    b"backend/virtio/42/./0",
    b"//local/domain/0/backend/virtio/42",
    b"/local/domain/0/backend/virtio//42",
    b"/local/domain/0/backend/virtio/42/",
    b"/local/domain/0/backend/virtio/42/0 ",
    b"/local/domain/0/backend/virtio/42/\xc3\xa9",
    b"/local/domain/0/backend/virtio/\xd9\xa4\xd9\xa2",
    b"",
    b"/",
    b"@releaseDomain",
    b"@introduceDomain",
    b"/vm",
    b"/tool/xenstored",
]


@pytest.mark.parametrize("path", OUTSIDE)
@pytest.mark.parametrize(
    "kind",
    [READ, DIRECTORY, WATCH, WRITE, MKDIR, RM],
    ids=["read", "directory", "watch", "write", "mkdir", "rm"],
)
def test_paths_outside_are_refused(kind, path):
    assert xs.Policy(XID).refusal(kind, 0, request(kind, path)) == xs.REFUSED


@pytest.mark.parametrize("path", [DEVICE, DEVICE + b"/0/state", VM])
@pytest.mark.parametrize(
    "kind", [WRITE, MKDIR, RM], ids=["write", "mkdir", "rm"]
)
def test_the_nodes_of_the_guest_cannot_change(kind, path):
    assert xs.Policy(XID).refusal(kind, 0, request(kind, path)) == xs.REFUSED


@pytest.mark.parametrize("kind", [DIRECTORY, WATCH], ids=["directory", "watch"])
def test_the_vm_node_can_only_be_read(kind):
    assert xs.Policy(XID).refusal(kind, 0, request(kind, VM)) == xs.REFUSED


MALFORMED = [
    ("read-without-nul", READ, BACKEND),
    ("read-of-two-strings", READ, BACKEND + b"\0" + BACKEND + b"\0"),
    ("read-with-trailing-bytes", READ, BACKEND + b"\0x"),
    ("write-without-nul", WRITE, BACKEND + b"/0/state"),
    ("watch-without-token", WATCH, BACKEND + b"\0"),
    ("watch-of-three-strings", WATCH, BACKEND + b"\0t\0x\0"),
    ("transaction-start-with-argument", TRANSACTION_START, b"1\0"),
    ("transaction-start-empty", TRANSACTION_START, b""),
]


@pytest.mark.parametrize(
    "kind,payload", [m[1:] for m in MALFORMED], ids=[m[0] for m in MALFORMED]
)
def test_malformed_requests_are_refused(kind, payload):
    assert xs.Policy(XID).refusal(kind, 0, payload) == xs.REFUSED


def started(policy, tx_id=7):
    """The policy after XenStore started transaction TX_ID for the frontend"""
    assert policy.refusal(TRANSACTION_START, 0, b"\0") is None
    assert policy.reply(TRANSACTION_START, b"%d\0" % tx_id)
    return policy


def test_a_transaction_carries_the_id_that_xenstore_gave():
    policy = xs.Policy(XID)
    assert policy.refusal(READ, 7, BACKEND + b"\0") == xs.REFUSED
    started(policy)
    assert policy.refusal(READ, 7, BACKEND + b"/0/state\0") is None
    assert policy.refusal(WRITE, 7, RELATIVE + b"/0/state\x004") is None


def test_requests_in_a_transaction_are_filtered():
    policy = started(xs.Policy(XID))
    assert policy.refusal(WRITE, 7, DEVICE + b"/0/state\x004") == xs.REFUSED
    assert policy.refusal(READ, 7, b"/local/domain/43/vm\0") == xs.REFUSED
    assert policy.refusal(SET_PERMS, 7, BACKEND + b"\0b42\0") == xs.REFUSED


def test_an_unknown_transaction_is_refused():
    policy = started(xs.Policy(XID))
    assert policy.refusal(READ, 8, BACKEND + b"\0") == xs.REFUSED
    assert policy.refusal(TRANSACTION_END, 8, b"T\0") == xs.REFUSED


def test_a_transaction_ends_once():
    policy = started(xs.Policy(XID))
    assert policy.refusal(TRANSACTION_END, 7, b"X\0") == xs.REFUSED
    assert policy.refusal(TRANSACTION_END, 0, b"T\0") == xs.REFUSED
    assert policy.refusal(TRANSACTION_END, 7, b"T\0") is None
    assert policy.refusal(TRANSACTION_END, 7, b"F\0") == xs.REFUSED
    assert policy.refusal(READ, 7, BACKEND + b"\0") == xs.REFUSED


def test_transactions_do_not_nest_and_hold_no_watches():
    policy = started(xs.Policy(XID))
    assert policy.refusal(TRANSACTION_START, 7, b"\0") == xs.REFUSED
    assert policy.refusal(WATCH, 7, RELATIVE + b"\0t\0") == xs.REFUSED
    assert policy.refusal(UNWATCH, 7, RELATIVE + b"\0t\0") == xs.REFUSED


def event(path, token):
    return path + b"\0" + token + b"\0"


def test_watch_events_reach_the_frontend_only_for_its_watches():
    policy = xs.Policy(XID)
    assert policy.refusal(WATCH, 0, RELATIVE + b"\0be\0") is None
    assert policy.reply(WATCH_EVENT, event(RELATIVE, b"be"))
    assert policy.reply(WATCH_EVENT, event(RELATIVE + b"/0/state", b"be"))
    assert not policy.reply(WATCH_EVENT, event(RELATIVE + b"/0", b"other"))
    assert not policy.reply(WATCH_EVENT, event(b"backend/virtio/43", b"be"))
    assert not policy.reply(WATCH_EVENT, event(b"backend/virtio/420", b"be"))
    assert not policy.reply(WATCH_EVENT, event(b"backend/virtio", b"be"))
    assert not policy.reply(WATCH_EVENT, RELATIVE + b"\0")


def test_unwatch_only_of_a_forwarded_watch():
    policy = xs.Policy(XID)
    assert policy.refusal(UNWATCH, 0, RELATIVE + b"\0be\0") == xs.REFUSED
    assert policy.refusal(WATCH, 0, RELATIVE + b"\0be\0") is None
    assert policy.refusal(UNWATCH, 0, RELATIVE + b"\0other\0") == xs.REFUSED
    # the same node spelled otherwise: XenStore compares the strings
    assert policy.refusal(UNWATCH, 0, BACKEND + b"\0be\0") == xs.REFUSED
    assert policy.refusal(UNWATCH, 0, RELATIVE + b"\0be\0") is None
    assert not policy.reply(WATCH_EVENT, event(RELATIVE, b"be"))
    assert policy.refusal(UNWATCH, 0, RELATIVE + b"\0be\0") == xs.REFUSED


def test_replies_pass():
    policy = xs.Policy(XID)
    for kind, payload in [(READ, b"4"), (ERROR, b"ENOENT\0"), (WRITE, b"OK\0")]:
        assert policy.reply(kind, payload)


@pytest.mark.parametrize(
    "arg", ["0", "042", "32752", "\u0664\u0662", "\u00b2", "4 2", ""]
)
def test_only_plain_domain_ids(arg):
    with pytest.raises(xs.FilterError):
        xs.parse_xid(arg)


def recv_exactly(sock, size):
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise EOFError
        data += chunk
    return data


def recv_message(sock):
    kind, req_id, tx_id, size = struct.unpack("=4I", recv_exactly(sock, 16))
    return kind, req_id, tx_id, recv_exactly(sock, size)


@pytest.fixture
def relay():
    """The filter's relay in a thread, between socket pairs: the test holds
    the ends of the frontend and of XenStore (test doubles)"""
    frontend, frontend_end = socket.socketpair()
    xenstore, xenbus_end = socket.socketpair()
    for sock in (frontend, xenstore):
        sock.settimeout(10)
    ends = types.SimpleNamespace(
        frontend=frontend, xenstore=xenstore, filter_end=frontend_end
    )
    ends.error = None

    def run():
        try:
            xs.relay(xs.Policy(XID), frontend_end.fileno(), xenbus_end.fileno())
        except Exception as err:  # pylint: disable=broad-except
            ends.error = err
        finally:
            frontend_end.close()
            xenbus_end.close()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()

    def finished():
        thread.join(10)
        return not thread.is_alive()

    ends.finished = finished
    yield ends
    frontend.close()
    xenstore.close()
    assert finished()


def test_relay_forwards_an_allowed_request_and_its_reply(relay):
    sent = message(READ, RELATIVE + b"/0/state\0", req_id=9)
    relay.frontend.sendall(sent[:16])  # the header, then the payload
    relay.frontend.sendall(sent[16:])
    assert recv_message(relay.xenstore) == (
        READ,
        9,
        0,
        RELATIVE + b"/0/state\0",
    )
    relay.xenstore.sendall(message(READ, b"1", req_id=9))
    assert recv_message(relay.frontend) == (READ, 9, 0, b"1")


def test_relay_answers_a_refused_request_itself(relay):
    relay.frontend.sendall(message(INTRODUCE, b"43\x0012\x003\0", req_id=5))
    assert recv_message(relay.frontend) == (ERROR, 5, 0, b"EACCES\0")
    relay.frontend.sendall(message(GET_DOMAIN_PATH, b"0\0", req_id=6))
    assert recv_message(relay.frontend) == (ERROR, 6, 0, b"EACCES\0")
    relay.frontend.sendall(message(READ, VM + b"\0", req_id=8))
    # what XenStore receives first is the allowed request
    assert recv_message(relay.xenstore) == (READ, 8, 0, VM + b"\0")


def test_relay_passes_only_events_of_forwarded_watches(relay):
    relay.frontend.sendall(message(WATCH, RELATIVE + b"\0be\0", req_id=3))
    assert recv_message(relay.xenstore)[0] == WATCH
    relay.xenstore.sendall(message(WATCH, b"OK\0", req_id=3))
    assert recv_message(relay.frontend) == (WATCH, 3, 0, b"OK\0")
    relay.xenstore.sendall(message(WATCH_EVENT, event(b"backend/vbd", b"x"), 0))
    relay.xenstore.sendall(message(WATCH_EVENT, event(RELATIVE, b"be"), 0))
    assert recv_message(relay.frontend) == (
        WATCH_EVENT,
        0,
        0,
        event(RELATIVE, b"be"),
    )


def read_of(size):
    """The payload of a read below the backend directory, of SIZE bytes"""
    return BACKEND + b"/" + b"a" * (size - len(BACKEND) - 2) + b"\0"


def test_relay_forwards_the_largest_request(relay):
    # /dev/xen/xenbus takes 4096 bytes with the 16-byte header
    relay.frontend.sendall(message(READ, read_of(4080), req_id=2))
    assert recv_message(relay.xenstore) == (READ, 2, 0, read_of(4080))


@pytest.mark.parametrize("size", [4081, 4096])
def test_relay_refuses_requests_that_xenbus_cannot_take(relay, size):
    relay.frontend.sendall(message(READ, read_of(size), req_id=2))
    assert recv_message(relay.frontend) == (ERROR, 2, 0, b"E2BIG\0")
    relay.frontend.sendall(message(READ, VM + b"\0", req_id=3))
    # what XenStore receives first is the next request
    assert recv_message(relay.xenstore) == (READ, 3, 0, VM + b"\0")


def test_relay_refuses_watch_tokens_of_more_than_64_bytes(relay):
    long_token = RELATIVE + b"\0" + b"t" * 65 + b"\0"
    relay.frontend.sendall(message(WATCH, long_token, req_id=1))
    assert recv_message(relay.frontend) == (ERROR, 1, 0, b"EINVAL\0")
    token = RELATIVE + b"\0" + b"t" * 64 + b"\0"
    relay.frontend.sendall(message(WATCH, token, req_id=2))
    assert recv_message(relay.xenstore) == (WATCH, 2, 0, token)


def test_relay_refuses_a_17th_watch(relay):
    for number in range(16):
        payload = b"%s\0t%d\0" % (RELATIVE, number)
        relay.frontend.sendall(message(WATCH, payload, req_id=number))
        assert recv_message(relay.xenstore) == (WATCH, number, 0, payload)
        relay.xenstore.sendall(message(WATCH, b"OK\0", req_id=number))
        assert recv_message(relay.frontend) == (WATCH, number, 0, b"OK\0")
    relay.frontend.sendall(message(WATCH, RELATIVE + b"\0t16\0", req_id=16))
    assert recv_message(relay.frontend) == (ERROR, 16, 0, b"ENOSPC\0")
    # an unwatch makes room, and the refused watch went nowhere
    relay.frontend.sendall(message(UNWATCH, RELATIVE + b"\0t0\0", req_id=17))
    assert recv_message(relay.xenstore)[:2] == (UNWATCH, 17)
    relay.xenstore.sendall(message(UNWATCH, b"OK\0", req_id=17))
    assert recv_message(relay.frontend) == (UNWATCH, 17, 0, b"OK\0")
    relay.frontend.sendall(message(WATCH, RELATIVE + b"\0t16\0", req_id=18))
    assert recv_message(relay.xenstore)[:2] == (WATCH, 18)


def test_relay_refuses_a_second_watch_of_a_path_and_token(relay):
    relay.frontend.sendall(message(WATCH, RELATIVE + b"\0be\0", req_id=1))
    assert recv_message(relay.xenstore)[:2] == (WATCH, 1)
    relay.xenstore.sendall(message(WATCH, b"OK\0", req_id=1))
    assert recv_message(relay.frontend) == (WATCH, 1, 0, b"OK\0")
    # the same node and token, also spelled as an absolute path
    for req_id, path in ((2, RELATIVE), (3, BACKEND)):
        relay.frontend.sendall(message(WATCH, path + b"\0be\0", req_id))
        assert recv_message(relay.frontend) == (ERROR, req_id, 0, b"EEXIST\0")
    relay.frontend.sendall(message(WATCH, BACKEND + b"\0other\0", req_id=4))
    assert recv_message(relay.xenstore)[:2] == (WATCH, 4)


def test_relay_allows_one_transaction_at_a_time(relay):
    def start(req_id):
        return message(TRANSACTION_START, b"\0", req_id)

    def answer(kind, payload, req_id, tx_id=0):
        relay.xenstore.sendall(message(kind, payload, req_id, tx_id))

    relay.frontend.sendall(start(1) + start(2))  # 2 waits for 1's reply
    assert recv_message(relay.xenstore)[:2] == (TRANSACTION_START, 1)
    answer(TRANSACTION_START, b"7\0", 1)
    assert recv_message(relay.frontend) == (TRANSACTION_START, 1, 0, b"7\0")
    assert recv_message(relay.frontend) == (ERROR, 2, 0, b"ENOSPC\0")
    relay.frontend.sendall(start(3))  # while it is open
    assert recv_message(relay.frontend) == (ERROR, 3, 0, b"ENOSPC\0")
    relay.frontend.sendall(message(TRANSACTION_END, b"T\0", 4, 7))
    assert recv_message(relay.xenstore)[:3] == (TRANSACTION_END, 4, 7)
    answer(TRANSACTION_END, b"OK\0", 4, 7)
    assert recv_message(relay.frontend) == (TRANSACTION_END, 4, 7, b"OK\0")
    relay.frontend.sendall(start(5))  # it ended: the next one may start
    assert recv_message(relay.xenstore)[:2] == (TRANSACTION_START, 5)
    answer(ERROR, b"ENOMEM\0", 5)
    assert recv_message(relay.frontend) == (ERROR, 5, 0, b"ENOMEM\0")
    # a start that failed holds no transaction, and the error of a read
    # with the same ID before a start is the read's
    relay.frontend.sendall(message(READ, BACKEND + b"\0", 6) + start(6))
    assert recv_message(relay.xenstore)[:2] == (READ, 6)
    answer(ERROR, b"ENOENT\0", 6)
    assert recv_message(relay.frontend) == (ERROR, 6, 0, b"ENOENT\0")
    assert recv_message(relay.xenstore)[:2] == (TRANSACTION_START, 6)
    answer(TRANSACTION_START, b"8\0", 6)
    assert recv_message(relay.frontend) == (TRANSACTION_START, 6, 0, b"8\0")
    relay.frontend.sendall(start(7))
    assert recv_message(relay.frontend) == (ERROR, 7, 0, b"ENOSPC\0")


# Pipelined requests (round 4, F1): XenStore gets the next request only
# after the reply to the one before it.


def probe(relay):
    """Set a watch of the backend directory, with the token probe"""
    relay.frontend.sendall(message(WATCH, BACKEND + b"\0probe\0", req_id=99))
    assert recv_message(relay.xenstore)[:2] == (WATCH, 99)
    relay.xenstore.sendall(message(WATCH, b"OK\0", req_id=99))
    assert recv_message(relay.frontend) == (WATCH, 99, 0, b"OK\0")


def assert_nothing_more_asked(relay):
    """XenStore has no request left to read. The filter handles what it
    reads in turn, so once an event of the probe watch, sent now, reached
    the frontend, the filter is done with the frontend's write before."""
    fired = event(BACKEND + b"/0/state", b"probe")
    relay.xenstore.sendall(message(WATCH_EVENT, fired, 0))
    assert recv_message(relay.frontend) == (WATCH_EVENT, 0, 0, fired)
    relay.xenstore.setblocking(False)
    try:
        with pytest.raises(BlockingIOError):
            relay.xenstore.recv(1)
    finally:
        relay.xenstore.settimeout(10)


def test_relay_forwards_a_watch_only_after_the_read_before_it_is_answered(
    relay,
):
    probe(relay)
    watch = DEVICE + b"\0dev\0"
    relay.frontend.sendall(
        message(READ, VM + b"\0", req_id=1) + message(WATCH, watch, req_id=2)
    )  # one write(2)
    assert recv_message(relay.xenstore) == (READ, 1, 0, VM + b"\0")
    assert_nothing_more_asked(relay)
    relay.xenstore.sendall(message(READ, b"vm", req_id=1))
    assert recv_message(relay.xenstore) == (WATCH, 2, 0, watch)
    relay.xenstore.sendall(message(WATCH, b"OK\0", req_id=2))
    assert recv_message(relay.frontend) == (READ, 1, 0, b"vm")
    assert recv_message(relay.frontend) == (WATCH, 2, 0, b"OK\0")


def test_relay_forwards_a_start_only_after_the_end_before_it_is_answered(
    relay,
):
    probe(relay)
    relay.frontend.sendall(message(TRANSACTION_START, b"\0", req_id=1))
    assert recv_message(relay.xenstore)[:2] == (TRANSACTION_START, 1)
    relay.xenstore.sendall(message(TRANSACTION_START, b"5\0", req_id=1))
    assert recv_message(relay.frontend) == (TRANSACTION_START, 1, 0, b"5\0")
    relay.frontend.sendall(
        message(TRANSACTION_END, b"T\0", req_id=2, tx_id=5)
        + message(TRANSACTION_START, b"\0", req_id=3)
    )  # one write(2)
    assert recv_message(relay.xenstore) == (TRANSACTION_END, 2, 5, b"T\0")
    assert_nothing_more_asked(relay)
    relay.xenstore.sendall(message(TRANSACTION_END, b"OK\0", 2, 5))
    assert recv_message(relay.xenstore) == (TRANSACTION_START, 3, 0, b"\0")
    relay.xenstore.sendall(message(TRANSACTION_START, b"6\0", req_id=3))
    assert recv_message(relay.frontend) == (TRANSACTION_END, 2, 5, b"OK\0")
    assert recv_message(relay.frontend) == (TRANSACTION_START, 3, 0, b"6\0")


def test_relay_answers_in_the_order_of_the_requests(relay):
    relay.frontend.sendall(
        message(READ, VM + b"\0", req_id=1)
        + message(GET_DOMAIN_PATH, b"0\0", req_id=2)
    )  # one write(2); the filter refuses the second request itself
    assert recv_message(relay.xenstore) == (READ, 1, 0, VM + b"\0")
    relay.xenstore.sendall(message(READ, b"vm", req_id=1))
    assert recv_message(relay.frontend) == (READ, 1, 0, b"vm")
    assert recv_message(relay.frontend) == (ERROR, 2, 0, b"EACCES\0")


STATES = [RELATIVE + b"/0/state", BACKEND + b"/7/state"]
NOT_STATES = [
    BACKEND + b"/8/state",
    BACKEND + b"/07/state",
    BACKEND + b"/10/state",
    BACKEND + b"/0/type",
    BACKEND + b"/0/frontend",
    BACKEND + b"/0/state/x",
    BACKEND + b"/0",
    BACKEND,
    RELATIVE + b"/0/x",
]


def change(kind, path):
    return path + (b"\x004" if kind == WRITE else b"\0")


@pytest.mark.parametrize("path", STATES)
@pytest.mark.parametrize("kind", [WRITE, MKDIR], ids=["write", "mkdir"])
def test_relay_forwards_changes_of_the_state_of_a_device(relay, kind, path):
    relay.frontend.sendall(message(kind, change(kind, path), req_id=1))
    assert recv_message(relay.xenstore) == (kind, 1, 0, change(kind, path))


@pytest.mark.parametrize("path", NOT_STATES)
@pytest.mark.parametrize("kind", [WRITE, MKDIR], ids=["write", "mkdir"])
def test_relay_refuses_changes_of_other_nodes(relay, kind, path):
    relay.frontend.sendall(message(kind, change(kind, path), req_id=1))
    assert recv_message(relay.frontend) == (ERROR, 1, 0, b"EACCES\0")
    relay.frontend.sendall(message(READ, VM + b"\0", req_id=2))
    assert recv_message(relay.xenstore) == (READ, 2, 0, VM + b"\0")


def test_relay_refuses_values_of_more_than_256_bytes(relay):
    state = RELATIVE + b"/0/state\0"
    relay.frontend.sendall(message(WRITE, state + b"4" * 257, req_id=1))
    assert recv_message(relay.frontend) == (ERROR, 1, 0, b"E2BIG\0")
    relay.frontend.sendall(message(WRITE, state + b"4" * 256, req_id=2))
    assert recv_message(relay.xenstore) == (WRITE, 2, 0, state + b"4" * 256)


def frontend_requests(devices):
    """The requests of xen-vhost-frontend --domid 42 with DEVICES devices,
    from its source at 57a04f4 (transport round 4): the watch of the
    domain's backend directory, which covers the backend directory of each
    device too; each device's setup up to the moment it waits for its guest,
    with a watch of the guest's end, so that all 1 + DEVICES watches are
    held at once; the rest of each setup; then each device's close, once
    committed and once aborted, and the check that it was removed. Its
    tokens are a u64 counter, ":" and the path; here with the largest
    counters."""

    def token(number, path):
        return path + b"\0%d:%s\0" % (2**64 - 1 - number, path)

    def switch(backend, value):  # switch_state(): to VALUE, or not at all
        state = backend + b"/state"
        steps = [(TRANSACTION_START, 0, b"\0"), (READ, 7, state + b"\0")]
        if value is None:
            return steps + [(TRANSACTION_END, 7, b"F\0")]
        return steps + [
            (WRITE, 7, state + b"\0" + value),
            (TRANSACTION_END, 7, b"T\0"),
        ]

    ends = [
        (b"%s/%d" % (BACKEND, dev), b"%s/%d" % (DEVICE, dev))
        for dev in range(devices)
    ]
    asked = [(WATCH, 0, token(0, BACKEND)), (DIRECTORY, 0, BACKEND + b"\0")]
    for number, (backend, guest) in enumerate(ends, 1):
        asked += [
            (READ, 0, backend + b"/%s\0" % key)
            for key in (b"type", b"base", b"shm_base", b"shm_size")
        ]
        asked += switch(backend, b"2")  # Initialising to InitWait
        asked += [
            (READ, 0, backend + b"/frontend\0"),
            (WATCH, 0, token(number, guest)),
            (READ, 0, backend + b"/state\0"),
            (READ, 0, guest + b"/state\0"),
        ]
    for number, (backend, guest) in enumerate(ends, 1):
        asked += [(READ, 0, guest + b"/event-channel\0")]
        asked += switch(backend, b"4")  # InitWait to Connected
        asked += [(UNWATCH, 0, token(number, guest))]
    for backend, _ in ends:
        asked += [(READ, 0, backend + b"/state\0")]  # an event at the state
        asked += switch(backend, b"6") + switch(backend, None)  # Closed
        asked += [(READ, 0, backend + b"\0")]  # an event at the device
    return asked


@pytest.mark.parametrize("devices", [1, 8], ids=["one-device", "8-devices"])
def test_relay_forwards_what_the_frontend_asks_for(relay, devices):
    asked = frontend_requests(devices)
    held, most = 0, 0
    for kind, _, _ in asked:
        held += {WATCH: 1, UNWATCH: -1}.get(kind, 0)
        most = max(most, held)
    assert (most, held) == (1 + devices, 1)  # 9 watches at once for 8
    for req_id, (kind, tx_id, payload) in enumerate(asked):
        relay.frontend.sendall(message(kind, payload, req_id, tx_id))
        assert recv_message(relay.xenstore) == (kind, req_id, tx_id, payload)
        answer = b"7\0" if kind == TRANSACTION_START else b"OK\0"
        relay.xenstore.sendall(message(kind, answer, req_id, tx_id))
        assert recv_message(relay.frontend) == (kind, req_id, tx_id, answer)


def test_relay_zeroes_the_ids_of_watch_events(relay):
    relay.frontend.sendall(message(WATCH, RELATIVE + b"\0be\0", req_id=3))
    assert recv_message(relay.xenstore)[0] == WATCH
    fired = message(WATCH_EVENT, event(RELATIVE, b"be"), 0x5A5A5A5A, 0x1234)
    relay.xenstore.sendall(fired)
    assert recv_message(relay.frontend) == (
        WATCH_EVENT,
        0,
        0,
        event(RELATIVE, b"be"),
    )


def test_relay_ends_on_an_oversized_message(relay):
    relay.frontend.sendall(struct.pack("=4I", READ, 1, 0, 4097) + b"x" * 64)
    assert relay.finished()
    assert isinstance(relay.error, xs.FilterError)
    assert relay.xenstore.recv(16) == b""  # nothing was forwarded


def test_relay_ends_when_the_frontend_closes(relay):
    relay.frontend.close()
    assert relay.finished() and relay.error is None


def test_relay_ends_when_xenstore_closes(relay):
    relay.xenstore.close()
    assert relay.finished()
    assert isinstance(relay.error, xs.FilterError)


FDS = 200  # where the tests put the passed descriptors


@pytest.fixture
def passed(tmp_path, monkeypatch):
    """Descriptors as systemd passes them: XenStore (test double) and a
    listening socket. Yields the test's end of XenStore and the socket path."""
    xenstore, xenbus_end = socket.socketpair()
    xenstore.settimeout(10)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    path = str(tmp_path / "sock")
    listener.bind(path)
    listener.listen(1)
    os.dup2(xenbus_end.fileno(), FDS, inheritable=False)
    os.dup2(listener.fileno(), FDS + 1, inheritable=False)
    xenbus_end.close()
    listener.close()
    monkeypatch.setattr(xs, "LISTEN_FDS_START", FDS)
    monkeypatch.setattr(xs, "ROOT", os.getuid())
    monkeypatch.setenv("LISTEN_PID", str(os.getpid()))
    monkeypatch.setenv("LISTEN_FDS", "2")
    monkeypatch.setenv("LISTEN_FDNAMES", "xenbus:listen")
    yield xenstore, path
    xenstore.close()
    for fd in (FDS, FDS + 1):
        try:
            os.close(fd)
        except OSError:
            pass


def run_main(args):
    result = {}
    thread = threading.Thread(
        target=lambda: result.setdefault("rc", xs.main(args)), daemon=True
    )
    thread.start()
    return thread, result


def connect(path):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(10)
    sock.connect(path)
    return sock


def test_main_relays_for_the_first_connection_of_root(passed):
    xenstore, path = passed
    thread, result = run_main(["qubes-virtgpu-xenstore", "42"])
    with connect(path) as frontend:
        frontend.sendall(message(READ, VM + b"\0", req_id=4))
        assert recv_message(xenstore) == (READ, 4, 0, VM + b"\0")
    thread.join(10)
    assert result == {"rc": 0}
    with pytest.raises(OSError):
        connect(path).close()  # the filter takes one connection only


def test_main_refuses_a_connection_of_another_user(passed, monkeypatch):
    xenstore, path = passed
    monkeypatch.setattr(xs, "ROOT", os.getuid() + 1)
    thread, result = run_main(["qubes-virtgpu-xenstore", "42"])
    with connect(path) as stranger:
        assert stranger.recv(16) == b""  # closed at once
    monkeypatch.setattr(xs, "ROOT", os.getuid())
    with connect(path) as frontend:
        frontend.sendall(message(READ, VM + b"\0", req_id=5))
        assert recv_message(xenstore) == (READ, 5, 0, VM + b"\0")
    thread.join(10)
    assert result == {"rc": 0}


def test_main_exits_0_when_the_frontend_is_gone_while_it_answers(passed):
    xenstore, path = passed
    thread, result = run_main(["qubes-virtgpu-xenstore", "42"])
    with connect(path) as frontend:
        frontend.sendall(message(READ, VM + b"\0", req_id=4))
        assert recv_message(xenstore) == (READ, 4, 0, VM + b"\0")
        # the frontend reads no more: the reply cannot reach it
        frontend.shutdown(socket.SHUT_RD)
        xenstore.sendall(message(READ, b"x", req_id=4))
        thread.join(10)
        assert result == {"rc": 0}
    assert xenstore.recv(16) == b""  # the filter closed xenbus


def test_main_fails_when_xenbus_is_gone_while_it_forwards(passed):
    xenstore, path = passed
    thread, result = run_main(["qubes-virtgpu-xenstore", "42"])
    with connect(path) as frontend:
        xenstore.shutdown(socket.SHUT_RD)
        frontend.sendall(message(READ, VM + b"\0", req_id=4))
        thread.join(10)
        assert result == {"rc": 1}


def waiting_reads(sizes):
    """A read that XenStore gets, then reads below the backend directory
    with payloads of SIZES bytes, which wait: all in one write(2)"""
    data = message(READ, VM + b"\0", req_id=0)
    for req_id, size in enumerate(sizes, 1):
        data += message(READ, read_of(size), req_id=req_id)
    return data


def test_main_lets_16_requests_of_64_kib_wait(passed):
    xenstore, path = passed
    thread, result = run_main(["qubes-virtgpu-xenstore", "42"])
    with connect(path) as frontend:
        # 16 requests of 4096 bytes with their headers wait: both bounds
        frontend.sendall(waiting_reads([4080] * 16))
        for req_id in range(17):
            assert recv_message(xenstore)[:2] == (READ, req_id)
            xenstore.sendall(message(READ, b"%d" % req_id, req_id=req_id))
        for req_id in range(17):
            assert recv_message(frontend) == (READ, req_id, 0, b"%d" % req_id)
    thread.join(10)
    assert result == {"rc": 0}


@pytest.mark.parametrize(
    "sizes",
    [[36] * 17, [4080] * 15 + [4096]],
    ids=["17-requests", "65552-bytes"],
)
def test_main_fails_when_more_requests_wait(passed, capsys, sizes):
    xenstore, path = passed
    thread, result = run_main(["qubes-virtgpu-xenstore", "42"])
    with connect(path) as frontend:
        frontend.sendall(waiting_reads(sizes))
        assert recv_message(xenstore)[:2] == (READ, 0)
        assert xenstore.recv(16) == b""  # closed: nothing else forwarded
        thread.join(10)
    assert result == {"rc": 1}
    assert "waiting for XenStore" in capsys.readouterr().err


def test_main_fails_when_the_frontend_stops_reading(passed, capsys):
    xenstore, path = passed
    # The XenStore double gets at most its send buffer (32 KiB) ahead of
    # the filter: a send that finds it full waits for the filter to read,
    # for at most the socket's timeout of 10 s.
    xenstore.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 16384)
    thread, result = run_main(["qubes-virtgpu-xenstore", "42"])
    fired = message(WATCH_EVENT, event(BACKEND + b"/0/state", b"be"), 0)
    sent = 0
    with connect(path) as frontend:
        frontend.sendall(message(WATCH, BACKEND + b"\0be\0", req_id=1))
        assert recv_message(xenstore)[:2] == (WATCH, 1)
        xenstore.sendall(message(WATCH, b"OK\0", req_id=1))
        assert recv_message(frontend) == (WATCH, 1, 0, b"OK\0")
        # The frontend reads no more, and the guest writes the watched node
        # again and again. The filter keeps reading XenStore, and gives up
        # once 256 KiB would wait for the frontend, after the frontend's
        # socket took what it holds (208 KiB by default): before 4 MiB.
        with pytest.raises((BrokenPipeError, ConnectionResetError)):
            while sent < 4 << 20:
                xenstore.sendall(fired)
                sent += len(fired)
        thread.join(10)
    assert result == {"rc": 1}
    assert sent > 256 << 10
    assert "does not read" in capsys.readouterr().err


def test_relay_keeps_reading_when_the_frontend_took_part_of_a_write(relay):
    # The filter's end of the frontend's socket takes about 4.5 KiB that the
    # frontend has not read. The XenStore double gets at most its send
    # buffer (32 KiB) ahead of the filter, for at most its timeout of 10 s.
    relay.filter_end.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1)
    relay.xenstore.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 16384)
    relay.frontend.sendall(message(WATCH, BACKEND + b"\0be\0", req_id=1))
    assert recv_message(relay.xenstore)[:2] == (WATCH, 1)
    relay.xenstore.sendall(message(WATCH, b"OK\0", req_id=1))
    assert recv_message(relay.frontend) == (WATCH, 1, 0, b"OK\0")
    fired = message(WATCH_EVENT, event(BACKEND + b"/0/state", b"be"), 0)
    for _ in range(1000):
        relay.xenstore.sendall(fired)
    # The frontend takes what is in its socket while far more waits in the
    # filter, then reads no more: a write that waited for the frontend to
    # take the rest would never return.
    queued = struct.unpack(
        "i", fcntl.ioctl(relay.frontend, termios.FIONREAD, b"\0" * 4)
    )[0]
    assert 0 < queued < 500 * len(fired)
    recv_exactly(relay.frontend, queued)
    with pytest.raises((BrokenPipeError, ConnectionResetError)):
        for _ in range(8192):
            relay.xenstore.sendall(fired)
    assert relay.finished()
    assert "does not read" in str(relay.error)


@pytest.mark.parametrize(
    "variable,value",
    [
        ("LISTEN_PID", "another process"),
        ("LISTEN_FDS", "3"),
        ("LISTEN_FDNAMES", "xenbus"),
        ("LISTEN_FDNAMES", "gntdev:listen"),
        ("LISTEN_FDNAMES", "xenbus:listen:extra"),
    ],
)
@pytest.mark.usefixtures("passed")
def test_main_needs_exactly_xenbus_and_listen(monkeypatch, variable, value):
    if value == "another process":
        # not "1": the tests may run as process 1 of a container
        value = str(os.getpid() + 1)
    monkeypatch.setenv(variable, value)
    thread, result = run_main(["qubes-virtgpu-xenstore", "42"])
    thread.join(10)  # a main() that went on to accept would never return
    assert result == {"rc": 1}


@pytest.mark.usefixtures("passed")
def test_main_refuses_dom0():
    thread, result = run_main(["qubes-virtgpu-xenstore", "0"])
    thread.join(10)
    assert result == {"rc": 1}
