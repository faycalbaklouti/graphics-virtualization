"""S11's inet listing parser on rows shaped as iproute2 6.15 prints them on the build host, and on a row of dom0's in
update r6's live run. Not hardware."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lendqa.cases.s11 import inet_inodes  # noqa: E402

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
