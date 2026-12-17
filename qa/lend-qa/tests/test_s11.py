"""S11's inet listing parser on rows shaped as iproute2 6.15 prints them on the build host, and on a row of dom0's in
update r6's live run; and R6-B8's rule for the frontend's socketpairs, with A40's backend-request channel, and R6-R5's
rule that only the frontend reaches the filter's socket, on pair_findings alone. Not hardware."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lendqa.ablate import judge_in_place  # noqa: E402
from lendqa.cases import s11  # noqa: E402
from lendqa.cases.s02 import SERVICES  # noqa: E402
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


class BindingDifferences(unittest.TestCase):
    """round 7 (review 6 F4) and round 8 (review 7 F1, F2): frontend-binding reads every property it asks systemd for,
    checks FragmentPath and DropInPaths (.conf, no duplicates, per-type vendor dir) on all seven units"""

    def _r10_gpu_b(self):
        private = ROOT / "fixtures/positive/S11/r10-observer-unblocked/private/gpu-b"
        xid = (private / "xid.stdout").read_text().strip()
        units = s11.binding_units(xid)
        facts = s11.mount_facts((private / "frontend-mounts.stdout").read_text(), s11.mount_units(xid))
        blocks = s11.show_blocks((private / "frontend-deps.stdout").read_text(), [units[k] for k in s11.BINDING_ORDER],
                                 tuple(s11.SHOW_BINDING[3].split(",")))
        shown = dict(zip(s11.BINDING_ORDER, blocks))
        members = {kind: s11.instances(shown[f"{kind}-slice"]["SliceOf"], units[kind]) for kind, _ in SERVICES}
        return xid, units, facts, shown, members

    def test_s11_binding_differences_name_each_property(self):
        xid, units, facts, shown, members = self._r10_gpu_b()
        self.assertEqual(len(members["frontend"]), 2, members)
        extra = {**{p: "/srv" for p in s11.MOUNTS_FOR}, "DropInPaths": "/etc/systemd/system/service.d/r7.conf"}
        for kind in s11.BINDING_ORDER:
            self.assertEqual(s11.binding_differences(kind, units, xid, shown[kind], facts, members), [], kind)
            changes = [(p, " ".join(filter(None, (shown[kind][p], extra.get(p, "lend-qa-extra.service")))))
                       for p in (*s11.DEPENDENCIES, *s11.MOUNTS_FOR, "DropInPaths")]
            changes.append(("FragmentPath", "/etc/systemd/system/r8-shadow.unit"))
            changes += [(p, value + "x") for p, value in s11.settings(kind, units[kind]).items()]
            for prop, value in changes:
                with self.subTest(kind=kind, prop=prop):
                    found = s11.binding_differences(kind, units, xid, {**shown[kind], prop: value}, facts, members)
                    self.assertTrue(any(f" {prop}=" in problem for problem in found), found)

    def test_s11_slice_dropin_uses_slice_vendor_dir(self):
        """round 8 (review 7 F2): a .slice unit rejects service.d/ drop-ins and accepts slice.d/ drop-ins"""
        xid, units, facts, shown, members = self._r10_gpu_b()
        for kind in ("frontend-slice", "filter-slice", "renderer-slice"):
            with self.subTest(kind=kind):
                bad = s11.binding_differences(
                    kind, units, xid, {**shown[kind], "DropInPaths": "/usr/lib/systemd/system/service.d/r7.conf"},
                    facts, members)
                self.assertTrue(any(" DropInPaths=" in p for p in bad), bad)
                ok = s11.binding_differences(
                    kind, units, xid, {**shown[kind], "DropInPaths": "/usr/lib/systemd/system/slice.d/r7.conf"},
                    facts, members)
                self.assertEqual(ok, [], ok)

    def test_s11_fragment_path_and_dropin_rules(self):
        """round 8 (review 7 F1): services reject /etc and /run shadows, slices reject non-empty FragmentPath, and
        DropInPaths rejects non-.conf files and duplicate paths"""
        xid, units, facts, shown, members = self._r10_gpu_b()
        for kind in ("frontend", "filter", "renderer", "observer"):
            base = shown[kind]["FragmentPath"].rsplit("/", 1)[-1]
            for prefix in ("/etc/systemd/system/", "/run/systemd/system/"):
                with self.subTest(kind=kind, shadow=prefix + base):
                    found = s11.binding_differences(
                        kind, units, xid, {**shown[kind], "FragmentPath": prefix + base}, facts, members)
                    self.assertTrue(any(" FragmentPath=" in p for p in found), found)
        for kind in ("frontend-slice", "filter-slice", "renderer-slice"):
            with self.subTest(kind=kind):
                found = s11.binding_differences(
                    kind, units, xid, {**shown[kind], "FragmentPath": f"/etc/systemd/system/{units[kind]}"},
                    facts, members)
                self.assertTrue(any(" FragmentPath=" in p for p in found), found)
        dup = shown["frontend"]["DropInPaths"] + " /usr/lib/systemd/system/service.d/10-timeout-abort.conf"
        self.assertTrue(any(" DropInPaths=" in p for p in s11.binding_differences(
            "frontend", units, xid, {**shown["frontend"], "DropInPaths": dup}, facts, members)))
        non_conf = shown["frontend"]["DropInPaths"] + " /usr/lib/systemd/system/service.d/r8.txt"
        self.assertTrue(any(" DropInPaths=" in p for p in s11.binding_differences(
            "frontend", units, xid, {**shown["frontend"], "DropInPaths": non_conf}, facts, members)))

    def test_s11_r10_rc5_video_host_binding(self):
        xid, units, facts, shown, members = self._r10_gpu_b()
        vid = f"qubes-video-host@{xid}.service"
        fe_rc5 = {**shown["frontend"], "After": shown["frontend"]["After"] + " " + vid,
                  "PropagatesStopTo": shown["frontend"]["PropagatesStopTo"] + " " + vid}
        xs_rc5 = {**shown["filter"], "Before": shown["filter"]["Before"] + " " + vid}
        self.assertEqual(s11.binding_differences("frontend", units, xid, fe_rc5, facts, members, rc5_video=True), [])
        self.assertEqual(s11.binding_differences("filter", units, xid, xs_rc5, facts, members, rc5_video=True), [])
        self.assertEqual(s11.binding_differences("filter", units, xid, shown["filter"], facts, members, rc5_video=True), [])
        self.assertTrue(s11.binding_differences("filter", units, xid, xs_rc5, facts, members, rc5_video=False))
        fe_after_only = {**shown["frontend"], "After": shown["frontend"]["After"] + " " + vid}
        self.assertTrue(s11.binding_differences("frontend", units, xid, fe_after_only, facts, members, rc5_video=False))
        fe_stop_only = {**shown["frontend"], "PropagatesStopTo": shown["frontend"]["PropagatesStopTo"] + " " + vid}
        self.assertTrue(s11.binding_differences("frontend", units, xid, fe_stop_only, facts, members, rc5_video=False))
        fe_req = {**fe_rc5, "Requires": fe_rc5["Requires"] + " " + vid}
        self.assertTrue(s11.binding_differences("frontend", units, xid, fe_req, facts, members, rc5_video=True))
        wrong_vid = "qubes-video-host@999.service"
        fe_wrong = {**shown["frontend"], "After": shown["frontend"]["After"] + " " + wrong_vid,
                    "PropagatesStopTo": shown["frontend"]["PropagatesStopTo"] + " " + wrong_vid}
        self.assertTrue(s11.binding_differences("frontend", units, xid, fe_wrong, facts, members, rc5_video=False))
        rd_vid = {**shown["renderer"], "Before": shown["renderer"]["Before"] + " " + vid}
        self.assertTrue(s11.binding_differences("renderer", units, xid, rd_vid, facts, members, rc5_video=True))
        xs_after = {**shown["filter"], "After": shown["filter"]["After"] + " " + vid}
        self.assertTrue(s11.binding_differences("filter", units, xid, xs_after, facts, members, rc5_video=True))


class KilledQubeNotBlockedTests(unittest.TestCase):
    """round 8 (gpuhang r9 BLAME-DESIGN.md v3.1): killed-qube-not-blocked applies H2's unblocked contract to
    final-blocked: exit 1 or 0 with empty stdout and stderr passes; any non-empty stdout/stderr or other rc fails"""

    def _judge_final_blocked(self, rc: int, out: bytes, err: bytes = b""):
        pos = ROOT / "fixtures/positive/S11/r10-observer-unblocked"
        rec = json.loads((pos / "private/final-blocked.cmd.json").read_text())
        rec["rc"] = rc
        overlay = {
            "final-blocked.cmd.json": json.dumps(rec, indent=1, sort_keys=True).encode() + b"\n",
            "final-blocked.stdout": out,
            "final-blocked.stderr": err,
        }
        results, _, crashed = judge_in_place("S11", pos, overlay)
        self.assertFalse(crashed, results)
        return results["killed-qube-not-blocked"][0]

    def test_s11_killed_qube_not_blocked_accepts_rc0_empty(self):
        for rc, out in ((1, b""), (0, b"\n"), (0, b"")):
            with self.subTest(rc=rc, out=out):
                self.assertEqual(self._judge_final_blocked(rc, out), "pass")
        for rc, out, err in (
                (0, b"2026-12-14T00:21:07Z server-crash SIGKILL\n", b""),
                (1, b"unexpected\n", b""),
                (2, b"", b""),
                (1, b"", b"qvm-features: error: Failed to connect to qubesd service\n"),
                (0, b"", b"qvm-features: error: Got empty response from qubesd\n")):
            with self.subTest(rc=rc, out=out, err=err):
                self.assertEqual(self._judge_final_blocked(rc, out, err), "fail")
