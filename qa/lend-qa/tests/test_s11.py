"""S11's inet listing parser on rows shaped as iproute2 6.15 prints them on the build host, and on a row of dom0's in
update r6's live run; and R6-B8's rule for the frontend's socketpairs, with A40's backend-request channel, and R6-R5's
rule that only the frontend reaches the filter's socket, on pair_findings alone. Not hardware."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lendqa.cases.s11 import inet_inodes, pair_findings  # noqa: E402

BOUND = ("udp   UNCONN 0      0                 127.0.0.54:53          0.0.0.0:*     uid:990 ino:11469 sk:1002 "
         "cgroup:/system.slice/systemd-resolved.service <->        ")
#: dom0's NetworkManager ICMPv6 raw socket, which `ss -w` names icmp6, as update r6's live run listed it (fix 3)
ICMP6 = ('icmp6 UNCONN 0      0                          *:58              *:*     '
         'users:(("NetworkManager",pid=2035,fd=26))                               ino:17616 sk:328a '
         'cgroup:/system.slice/NetworkManager.service v6only:0 <->         ')
TIME_WAIT = "tcp   TIME-WAIT 0      0          127.0.0.1:41322          127.0.0.1:631   timer:(timewait,45sec,0) ino:0 sk:e041"


class InetInodes(unittest.TestCase):
    def test_bound_socket_inode(self):
        self.assertEqual(inet_inodes(BOUND + "\n"), {11469})

    def test_time_wait_row_holds_no_socket(self):
        self.assertEqual(inet_inodes(TIME_WAIT + "\n" + BOUND + "\n"), {11469})

    def test_icmp6_row_holds_a_socket(self):
        self.assertEqual(inet_inodes(ICMP6 + "\n" + BOUND + "\n"), {17616, 11469})


class PairFindings(unittest.TestCase):
    UNITS = {"filter": frozenset({30}), "renderer": frozenset({10}), "frontend": frozenset({20})}
    NO_STORE = {"filter": frozenset(), "renderer": frozenset(), "frontend": frozenset()}
    FILTER_TREE = "/run/qubes-virtgpu-xs/21/"

    def test_renderer_end_connected_to_the_filters_socket_fails(self):
        # R6-R5: the renderer's client socket 1 is connected to socket 2, which the qube's filter accepted on its
        # XenStore socket and holds alone; only the frontend may reach that socket
        unix = {1: ("*", 2, frozenset({10})), 2: (self.FILTER_TREE + "sock", 1, frozenset({30}))}
        problems, _ = pair_findings([(21, "socket:[1]")], unix, "renderer", self.UNITS, {k: {} for k in self.UNITS},
                                    self.NO_STORE, {self.FILTER_TREE: "filter"})
        self.assertEqual(len(problems), 1, problems)

    def test_frontend_end_connected_to_the_filters_socket_passes(self):
        unix = {1: ("*", 2, frozenset({20})), 2: (self.FILTER_TREE + "sock", 1, frozenset({30}))}
        problems, _ = pair_findings([(7, "socket:[1]")], unix, "frontend", self.UNITS, {k: {} for k in self.UNITS},
                                    self.NO_STORE, {self.FILTER_TREE: "filter"})
        self.assertEqual(problems, [])

    def test_frontend_end_whose_peer_is_the_backend_request_end_passes(self):
        # A40 (R6-B8 amended), update r6's shape: the renderer's end, socket 1, is held by the renderer and by its
        # frontend, which alone holds the pair's other end, socket 2; each end passes
        unix = {1: ("*", 2, frozenset({10, 20})), 2: ("*", 1, frozenset({20}))}
        for links, kind in (([(20, "socket:[1]")], "renderer"), ([(39, "socket:[1]"), (40, "socket:[2]")], "frontend")):
            with self.subTest(kind=kind):
                problems, _ = pair_findings(links, unix, kind, self.UNITS, {k: {} for k in self.UNITS}, self.NO_STORE, {})
                self.assertEqual(problems, [])

    def test_backend_request_end_held_by_another_process_too_fails(self):
        unix = {1: ("*", 2, frozenset({10, 20, 99})), 2: ("*", 1, frozenset({20}))}
        problems, _ = pair_findings([(40, "socket:[2]")], unix, "frontend", self.UNITS, {k: {} for k in self.UNITS},
                                    self.NO_STORE, {})
        self.assertEqual(len(problems), 1, problems)

    def test_backend_request_end_whose_other_end_the_renderer_holds_fails(self):
        unix = {1: ("*", 2, frozenset({10, 20})), 2: ("*", 1, frozenset({10}))}
        problems, _ = pair_findings([(20, "socket:[1]")], unix, "renderer", self.UNITS, {k: {} for k in self.UNITS},
                                    self.NO_STORE, {})
        self.assertEqual(len(problems), 1, problems)

    def test_frontend_end_whose_peer_its_renderer_holds_alone_passes(self):
        unix = {1: ("*", 2, frozenset({10})), 2: ("*", 1, frozenset({20}))}
        problems, _ = pair_findings([(40, "socket:[2]")], unix, "frontend", self.UNITS, {k: {} for k in self.UNITS},
                                    self.NO_STORE, {})
        self.assertEqual(problems, [])
