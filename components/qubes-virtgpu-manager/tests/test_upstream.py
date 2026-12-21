from __future__ import annotations

import datetime
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from qubes_virtgpu_manager import upstream

NOW = datetime.datetime(2026, 12, 18, 12, 0, tzinfo=datetime.timezone.utc)
INSTALLED = {
    "xen-hypervisor": ["2001:4.19.6-7.virtgpulab4.fc41"],
    "kernel-latest": ["1000:7.3.7-1.virtgpulab2.fc41", "1000:7.3.6-1.fc41"],
    "libvirt-libs": ["1000:10.5.0-3.virtgpulab1.fc41"],
    "qubes-core-dom0": ["4.3.53-1.virtgpulab5.fc41"],
}
CHECK_OUTPUT = """Using sys-firewall as UpdateVM for Dom0
Checking for dom0 updates...
Available updates:
Updating and loading repositories:
 Repositories loaded.
xen-hypervisor.x86_64             2001:4.19.6-8.fc41            qubes-dom0-security-testing
kernel-latest.x86_64              1000:7.3.7-1.fc41             qubes-dom0-current
libvirt-libs.x86_64               1000:10.5.0-4.fc41            qubes-dom0-current
qubes-core-dom0.noarch            4.3.53-1.fc41                 qubes-dom0-current
qubes-gui-dom0.x86_64             4.3.20-1.fc41                 qubes-dom0-current
"""


LIST_OUTPUT = """Using sys-firewall as UpdateVM for Dom0
Updating package lists. This may take a while...
Updating and loading repositories:
 Repositories loaded.
Available packages
qubes-gui-daemon.x86_64           4.3.22-1.fc41                 qubes-dom0-security-testing
"""


LIST_OUTPUT_TWO_REPOS = """Updating and loading repositories:
 Repositories loaded.
Available packages
qubes-gui-daemon.x86_64           4.3.21-1.fc41                 qubes-dom0-current
qubes-gui-daemon.x86_64           4.3.22-1.fc41                 qubes-dom0-security-testing
qubes-gui-daemon.x86_64           4.3.21-3.fc41                 qubes-dom0-current-testing
"""


def check_at(when, updates=(), ok=True, error=""):
    return upstream.UpstreamCheck(
        checked=when.strftime("%Y-%m-%dT%H:%M:%SZ"), ok=ok, error=error, updates=list(updates)
    )


class VersionTests(unittest.TestCase):
    def test_rpmvercmp_matches_rpm(self):
        cases = (
            ("1.0", "1.0", 0),
            ("1.0", "2.0", -1),
            ("2.0.1", "2.0", 1),
            ("1.0a", "1.0", 1),
            ("1.0", "1.0a", -1),
            ("10", "9", 1),
            ("010", "10", 0),
            ("a", "1", -1),
            ("1.0~rc1", "1.0", -1),
            ("1.0~rc1", "1.0~rc2", -1),
            ("1.0^git1", "1.0", 1),
            ("1.0^git1", "1.0.1", -1),
            ("1_0", "1.0", 0),
            ("1\u0663", "1", 0),
        )
        for a, b, want in cases:
            with self.subTest(a=a, b=b):
                self.assertEqual(upstream.rpmvercmp(a, b), want)
                self.assertEqual(upstream.rpmvercmp(b, a), -want)

    def test_lab_builds_and_their_base(self):
        self.assertTrue(upstream.is_lab_build("2001:4.19.6-7.virtgpulab4.fc41"))
        self.assertTrue(upstream.is_lab_build("4.3.53-1.virtgpulab3~r10rc4.fc41"))
        self.assertFalse(upstream.is_lab_build("2001:4.19.6-7.fc41"))
        self.assertEqual(upstream.base_evr("2001:4.19.6-7.virtgpulab4.fc41"), "2001:4.19.6-7")
        self.assertEqual(upstream.base_evr("4.3.53-1.virtgpulab3~r10rc4.fc41"), "0:4.3.53-1")


class HeldBackTests(unittest.TestCase):
    def test_parse_keeps_only_package_lines(self):
        updates = upstream.parse_check_output(CHECK_OUTPUT)
        self.assertEqual([u.name for u in updates], [
            "xen-hypervisor", "kernel-latest", "libvirt-libs", "qubes-core-dom0", "qubes-gui-dom0",
        ])
        self.assertEqual(updates[0].evr, "2001:4.19.6-8.fc41")
        self.assertEqual(updates[0].repo, "qubes-dom0-security-testing")

    def test_only_newer_official_builds_of_lab_packages(self):
        held = upstream.held_back(INSTALLED, upstream.parse_check_output(CHECK_OUTPUT))
        self.assertEqual([(h.name, h.official) for h in held], [
            ("xen-hypervisor", "2001:4.19.6-8.fc41"),
            ("libvirt-libs", "1000:10.5.0-4.fc41"),
        ])
        self.assertEqual(held[0].installed, "2001:4.19.6-7.virtgpulab4.fc41")

    def test_stock_package_is_not_held_back(self):
        installed = {"xen-hypervisor": ["2001:4.19.6-7.fc41"]}
        update = upstream.Update("xen-hypervisor", "x86_64", "2001:4.19.6-8.fc41", "qubes-dom0-current")
        self.assertEqual(upstream.held_back(installed, [update]), [])

    def test_newest_lab_kernel_decides(self):
        installed = {"kernel-latest": ["1000:7.3.7-1.virtgpulab2.fc41", "1000:7.3.8-1.virtgpulab1.fc41"]}
        update = upstream.Update("kernel-latest", "x86_64", "1000:7.3.8-1.fc41", "qubes-dom0-current")
        self.assertEqual(upstream.held_back(installed, [update]), [])
        newer = upstream.Update("kernel-latest", "x86_64", "1000:7.3.9-1.fc41", "qubes-dom0-current")
        held = upstream.held_back(installed, [newer])
        self.assertEqual(held[0].installed, "1000:7.3.8-1.virtgpulab1.fc41")

    def test_official_kernel_installed_beside_the_lab_one_is_not_held_back(self):
        installed = {"kernel-latest": ["1000:7.3.7-1.qubes.virtgpulab4.fc41", "1000:7.3.7-2.qubes.fc41"]}
        update = upstream.Update("kernel-latest", "x86_64", "1000:7.3.7-2.qubes.fc41", "qubes-dom0-security-testing")
        self.assertEqual(upstream.held_back(installed, [update]), [])
        newer = upstream.Update("kernel-latest", "x86_64", "1000:7.3.8-1.qubes.fc41", "qubes-dom0-security-testing")
        held = upstream.held_back(installed, [newer])
        self.assertEqual([h.installed for h in held], ["1000:7.3.7-1.qubes.virtgpulab4.fc41"])

    def test_admin_client_and_gui_daemon_lab_builds_are_tracked(self):
        installed = {"qubes-core-admin-client": ["0:4.3.36-1.virtgpulab1.fc41"], "qubes-gui-daemon": ["0:4.4.0-2.t2zc2.qbs4.3"]}
        self.assertTrue(upstream.is_lab_build("0:4.4.0-2.t2zc2.qbs4.3"))
        same = [
            upstream.Update("qubes-core-admin-client", "noarch", "4.3.36-1.fc41", "qubes-dom0-current"),
            upstream.Update("qubes-gui-daemon", "x86_64", "4.3.21-1.fc41", "qubes-dom0-current"),
        ]
        self.assertEqual(upstream.held_back(installed, same), [])
        newer = [
            upstream.Update("qubes-core-admin-client", "noarch", "4.3.37-1.fc41", "qubes-dom0-current"),
            upstream.Update("qubes-gui-daemon", "x86_64", "4.3.22-1.fc41", "qubes-dom0-security-testing"),
        ]
        held = upstream.held_back(installed, newer)
        self.assertEqual([(h.name, h.official, h.installed) for h in held], [
            ("qubes-core-admin-client", "4.3.37-1.fc41", "0:4.3.36-1.virtgpulab1.fc41"),
            ("qubes-gui-daemon", "4.3.22-1.fc41", "0:4.4.0-2.t2zc2.qbs4.3"),
        ])
        self.assertEqual(
            upstream.upgrade_command(held),
            "sudo qubes-dom0-update --disablerepo=virtgpu-lab --action=upgrade qubes-core-admin-client python3-qubesadmin"
            " && sudo qubes-dom0-update '--disablerepo=virtgpu-lab*' --enablerepo=qubes-dom0-security-testing"
            " --action=downgrade qubes-gui-daemon 'qubes-gui-daemon-*' qubes-gui-dom0 qubes-audio-daemon qubes-audio-dom0",
        )
        self.assertEqual(upstream.held_back({"qubes-gui-daemon": ["0:4.3.21-1.fc41"]}, newer[1:]), [])

    def test_a_release_only_update_of_the_override_baseline_is_held_back(self):
        installed = {"qubes-gui-daemon": ["0:4.4.0-2.t2zc2.qbs4.3"]}
        release = upstream.Update("qubes-gui-daemon", "x86_64", "4.3.21-2.fc41", "qubes-dom0-security-testing")
        baseline = upstream.Update("qubes-gui-daemon", "x86_64", "4.3.21-1.fc41", "qubes-dom0-current")
        self.assertEqual([h.official for h in upstream.held_back(installed, [release])], ["4.3.21-2.fc41"])
        self.assertEqual(upstream.held_back(installed, [baseline]), [])

    def test_upgrade_command_names_the_pinned_families_and_security_testing(self):
        held = upstream.held_back(INSTALLED, upstream.parse_check_output(CHECK_OUTPUT))
        self.assertEqual(
            upstream.upgrade_command(held),
            "sudo qubes-dom0-update --disablerepo=virtgpu-lab --enablerepo=qubes-dom0-security-testing"
            " --action=upgrade libvirt 'libvirt-*' xen 'xen-*' python3-xen 'python3-xen-*'",
        )
        self.assertNotIn("--enablerepo", upstream.upgrade_command(held[1:]))
        self.assertEqual(sorted(upstream.FAMILIES), sorted(upstream.TRACKED))


class StatusTests(unittest.TestCase):
    def test_held_back_status_is_loud_with_command(self):
        check = check_at(NOW, upstream.parse_check_output(CHECK_OUTPUT))
        st = upstream.security_status(INSTALLED, check, now=NOW)
        self.assertEqual(st.level, "held-back")
        self.assertTrue(st.message.startswith("SECURITY: "))
        self.assertIn(st.command, st.message)
        self.assertIn("Xen 2001:4.19.6-8.fc41", st.message)

    def test_messages_name_every_tracked_family(self):
        for installed, check in (({}, None), (INSTALLED, None)):
            message = upstream.security_status(installed, check, now=NOW).message
            for label in upstream.TRACKED.values():
                self.assertIn(label, message)

    def test_unknown_without_a_recent_good_check(self):
        for check in (
            None,
            check_at(NOW - datetime.timedelta(hours=49)),
            check_at(NOW, ok=False, error="UpdateVM not running"),
            upstream.UpstreamCheck(checked="yesterday", ok=True),
        ):
            with self.subTest(check=check):
                st = upstream.security_status(INSTALLED, check, now=NOW)
                self.assertEqual(st.level, "unknown")
                self.assertEqual(st.command, "sudo qubes-virtgpu-ctl check-upstream")

    def test_ok_when_nothing_held_or_no_lab_build(self):
        st = upstream.security_status(INSTALLED, check_at(NOW - datetime.timedelta(hours=47)), now=NOW)
        self.assertEqual(st.level, "ok")
        st = upstream.security_status({"xen-hypervisor": ["2001:4.19.6-7.fc41"]}, None, now=NOW)
        self.assertEqual(st.level, "ok")

    def test_a_known_held_back_update_stays_loud_at_any_age(self):
        check = check_at(NOW - datetime.timedelta(hours=72), upstream.parse_check_output(CHECK_OUTPUT))
        st = upstream.security_status(INSTALLED, check, now=NOW)
        self.assertEqual(st.level, "held-back")
        self.assertIn("(checked {})".format(check.checked), st.message)
        upgraded = dict(INSTALLED, **{"xen-hypervisor": ["2001:4.19.6-8.fc41"], "libvirt-libs": ["1000:10.5.0-4.fc41"]})
        self.assertEqual(upstream.security_status(upgraded, check, now=NOW).level, "unknown")

    def test_failed_check_keeps_the_last_successful_one(self):
        good = check_at(NOW - datetime.timedelta(hours=6), upstream.parse_check_output(CHECK_OUTPUT))
        failed = check_at(NOW, ok=False, error="qubes-dom0-update exited 1: UpdateVM not running")
        merged = upstream.merge(good, failed)
        self.assertEqual((merged.ok, merged.checked, merged.updates), (True, good.checked, good.updates))
        self.assertEqual((merged.last_attempt, merged.error), (failed.checked, failed.error))
        st = upstream.security_status(INSTALLED, merged, now=NOW)
        self.assertEqual(st.level, "held-back")
        self.assertIn("The latest check, at {}, failed: ".format(failed.checked), st.message)
        newer = check_at(NOW)
        self.assertIs(upstream.merge(good, newer), newer)
        self.assertIs(upstream.merge(None, failed), failed)
        self.assertIs(upstream.merge(failed, failed), failed)
        stale = upstream.merge(check_at(NOW - datetime.timedelta(hours=49)), failed)
        self.assertEqual(upstream.security_status(INSTALLED, stale, now=NOW).level, "unknown")


class CheckAndCacheTests(unittest.TestCase):
    def runner(self, returncode, stdout="", stderr="", listed=(0, "")):
        calls = []

        def run(cmd, **kwargs):
            calls.append((cmd, kwargs))
            if "--action=list" in cmd:
                return subprocess.CompletedProcess(cmd, listed[0], listed[1], "")
            return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)

        return run, calls

    def test_exit_statuses_of_the_check(self):
        run, calls = self.runner(100, CHECK_OUTPUT)
        check = upstream.run_check(run)
        self.assertEqual(calls[0][0], list(upstream.CHECK_COMMAND))
        self.assertFalse(calls[0][1]["check"])
        self.assertEqual(calls[0][1]["timeout"], upstream.CHECK_TIMEOUT)
        self.assertTrue(check.ok)
        self.assertEqual(len(check.updates), 5)
        self.assertEqual(calls[1][0], list(upstream.LIST_COMMAND) + list(upstream.OVERRIDES))
        self.assertEqual(calls[1][1]["timeout"], upstream.CHECK_TIMEOUT)
        check = upstream.run_check(self.runner(0)[0])
        self.assertTrue(check.ok)
        self.assertEqual(check.updates, [])
        check = upstream.run_check(self.runner(1, "", "ERROR: UpdateVM not running")[0])
        self.assertFalse(check.ok)
        self.assertIn("UpdateVM not running", check.error)

        def missing(cmd, **kwargs):
            raise FileNotFoundError(2, "No such file or directory", cmd[0])

        self.assertFalse(upstream.run_check(missing).ok)

        def stalled(cmd, **kwargs):
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

        check = upstream.run_check(stalled)
        self.assertFalse(check.ok)
        self.assertIn("did not finish in 20 minutes", check.error)

    def test_the_list_shows_every_repositorys_build_and_keeps_the_newest_one(self):
        self.assertIn("--showduplicates", upstream.LIST_COMMAND)
        run, calls = self.runner(100, CHECK_OUTPUT, listed=(0, LIST_OUTPUT_TWO_REPOS))
        check = upstream.run_check(run)
        gui = [u for u in check.updates if u.name == "qubes-gui-daemon"]
        self.assertEqual([(u.evr, u.repo) for u in gui], [("4.3.22-1.fc41", "qubes-dom0-security-testing")])
        installed = {"qubes-gui-daemon": ["0:4.4.0-2.t2zc2.qbs4.3"]}
        self.assertEqual(len(upstream.held_back(installed, check.updates)), 1)

    def test_the_check_lists_the_newest_official_build_of_each_override(self):
        run, calls = self.runner(100, CHECK_OUTPUT, listed=(0, LIST_OUTPUT))
        check = upstream.run_check(run)
        self.assertTrue(check.ok)
        self.assertIn("--disablerepo=virtgpu-lab*", calls[1][0])
        self.assertEqual([(u.name, u.evr) for u in check.updates][-1], ("qubes-gui-daemon", "4.3.22-1.fc41"))
        self.assertEqual(len(check.updates), 6)
        for listed in ((1, "Error: No matching Packages to list"), (100, LIST_OUTPUT)):
            with self.subTest(listed=listed[0]):
                check = upstream.run_check(self.runner(0, listed=listed)[0])
                self.assertFalse(check.ok)
                self.assertIn("exited {}".format(listed[0]), check.error)
        run, calls = self.runner(1, "", "ERROR: UpdateVM not running", listed=(0, LIST_OUTPUT))
        self.assertFalse(upstream.run_check(run).ok)
        self.assertEqual(len(calls), 1)

    def test_store_and_load_round_trip_and_reject_bad_files(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "check.json")
            check = check_at(NOW, upstream.parse_check_output(CHECK_OUTPUT))
            upstream.store(check, path)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o644)
            self.assertEqual(upstream.load(path), check)
            for content in ("{", "[]", json.dumps({"format": 2}), json.dumps({"format": 1, "checked": "x"})):
                with self.subTest(content=content):
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(content)
                    self.assertIsNone(upstream.load(path))
            self.assertIsNone(upstream.load(os.path.join(d, "missing.json")))
            merged = upstream.merge(check, check_at(NOW, ok=False, error="down"))
            upstream.store(merged, path)
            self.assertEqual(upstream.load(path), merged)

    def test_load_refuses_fields_that_run_check_cannot_produce(self):
        good = check_at(NOW, upstream.parse_check_output(CHECK_OUTPUT)).to_dict()
        bad = [
            {"evr": "x:4.19.6-8.fc41"}, {"evr": "1:2:3"}, {"name": "xen hypervisor"}, {"arch": "sparc"},
            {"repo": "current; rm"}, {"evr": 7},
        ]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "check.json")
            cases = [dict(good, updates=[dict(good["updates"][0], **field)]) for field in bad]
            cases += [dict(good, checked="yesterday"), dict(good, ok="yes"), dict(good, last_attempt="soon"),
                      dict(good, updates={"name": "xen"}), dict(good, error=None)]
            for data in cases:
                with self.subTest(data={k: v for k, v in data.items() if k != "updates"}, update=data["updates"]):
                    with open(path, "w", encoding="utf-8") as f:
                        json.dump(data, f)
                    self.assertIsNone(upstream.load(path))

    def test_installed_evrs_queries_only_tracked_packages(self):
        out = "xen-hypervisor 2001:4.19.6-7.virtgpulab4.fc41\nkernel-latest 1000:7.3.7-1.virtgpulab2.fc41\n" \
              "kernel-latest 1000:7.3.6-1.fc41\npackage libvirt-libs is not installed\n"
        run, calls = self.runner(1, out)
        found = upstream.installed_evrs(run)
        self.assertEqual(found["kernel-latest"], ["1000:7.3.7-1.virtgpulab2.fc41", "1000:7.3.6-1.fc41"])
        self.assertNotIn("libvirt-libs", found)
        self.assertNotIn("package", found)
        self.assertEqual(calls[0][0][-len(upstream.TRACKED):], list(upstream.TRACKED))


if __name__ == "__main__":
    unittest.main()
