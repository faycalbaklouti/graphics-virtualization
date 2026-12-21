from __future__ import annotations

import datetime
import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import fake_modules
from qubes_virtgpu_manager import backend, upstream

from test_backend import FakeApp, FakeVM

UUID_A = "11111111-1111-4111-8111-111111111111"
UUID_B = "22222222-2222-4222-8222-222222222222"


def make_app():
    dom0 = FakeVM("dom0", "00000000-0000-0000-0000-000000000000", klass="AdminVM")
    return FakeApp([dom0, FakeVM("gpu-test", UUID_A), FakeVM("work", UUID_B)])


def host_info():
    return backend.HostGPUInfo(
        vendor="amd",
        vendor_name="AMD Radeon",
        pci_id="1002:13c0",
        driver="amdgpu",
        render_node="/dev/dri/renderD128",
        gpu_3d_supported=True,
        video_decode_supported=True,
        video_decode_note="ready",
        video_host_installed=True,
        video_max_qubes=2,
        active_video_qubes=0,
        gpu_hang_alarm="",
        nvidia_pci_devices=[],
    )


OK = upstream.SecurityStatus("ok", "No official Qubes OS update is held back.")
HELD_COMMAND = "sudo qubes-dom0-update --disablerepo=virtgpu-lab --action=upgrade xen 'xen-*' python3-xen 'python3-xen-*'"
HELD = upstream.SecurityStatus(
    "held-back",
    "SECURITY: Qubes OS has newer official updates than the lab builds installed here: Xen 2001:4.19.6-8 ... "
    "To install them now: " + HELD_COMMAND,
    command=HELD_COMMAND,
)


class GTKWindowTests(unittest.TestCase):
    def setUp(self):
        modules = {**fake_modules.qubesadmin_modules(), **fake_modules.gi_modules()}
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.gui = fake_modules.load_script("qubes-virtgpu-manager", "qubes_virtgpu_manager_gui")
        self.app = make_app()
        self.security = OK
        for patcher in (
            mock.patch.object(backend, "detect_host_gpu", lambda app: host_info()),
            mock.patch.object(upstream, "installed_evrs", lambda: {}),
            mock.patch.object(upstream, "load", lambda: None),
            mock.patch.object(upstream, "security_status", lambda installed, check: self.security),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def window(self):
        win = self.gui.GPUManagerWindow(mock.Mock(), self.app)
        win.show_all()
        return win

    def test_refresh_destroys_every_removed_row(self):
        win = self.window()
        rows = win.listbox.get_children()
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(win.sg_name.get_widgets()), 3)
        win.refresh()
        for row in rows:
            self.assertEqual(row.destroyed, 1)
            self.assertIsNone(row.parent)
        self.assertEqual(len(win.listbox.get_children()), 2)
        self.assertEqual(len(win.sg_name.get_widgets()), 3)
        self.assertEqual(len(win.sg_role.get_widgets()), 3)
        for _ in range(5):
            win.refresh()
        self.assertEqual(len(win.sg_name.get_widgets()), 3)
        self.assertEqual(len(win.sg_role.get_widgets()), 3)

    def test_security_banner_follows_the_status(self):
        win = self.window()
        self.assertFalse(win.security_bar.get_visible())
        self.security = HELD
        win.refresh()
        self.assertTrue(win.security_bar.get_visible())
        self.assertEqual(win.lbl_security.text, HELD.message)
        gtk = sys.modules["gi.repository.Gtk"]
        self.assertEqual(win.security_bar.message_type, gtk.MessageType.ERROR)
        win.show_all()
        self.assertTrue(win.security_bar.get_visible())
        self.assertTrue(win.lbl_security.get_visible())
        self.security = upstream.SecurityStatus("unknown", "No recent check ...", command="sudo qubes-virtgpu-ctl check-upstream")
        win.refresh()
        self.assertTrue(win.security_bar.get_visible())
        self.assertEqual(win.security_bar.message_type, gtk.MessageType.WARNING)
        self.security = OK
        win.refresh()
        self.assertFalse(win.security_bar.get_visible())

    def test_security_banner_has_its_own_style_over_the_theme(self):
        win = self.window()
        gtk = sys.modules["gi.repository.Gtk"]
        self.assertTrue(win.security_bar.get_style_context().has_class(self.gui.SECURITY_BANNER_CLASS))
        styles = [(provider.data, priority) for _, provider, priority in gtk.StyleContext.screen_providers]
        self.assertIn((self.gui.SECURITY_BANNER_CSS, gtk.STYLE_PROVIDER_PRIORITY_APPLICATION), styles)
        self.assertIn(b"infobar." + self.gui.SECURITY_BANNER_CLASS.encode() + b" label", self.gui.SECURITY_BANNER_CSS)

    def test_the_banner_style_is_added_once_per_screen(self):
        gtk = sys.modules["gi.repository.Gtk"]
        for _ in range(3):
            self.window()
        banner = [p for screen, p, _ in gtk.StyleContext.screen_providers if p.data == self.gui.SECURITY_BANNER_CSS]
        self.assertEqual(len(banner), 1)
        self.gui.add_security_banner_style("second-screen")
        screens = [screen for screen, p, _ in gtk.StyleContext.screen_providers if p.data == self.gui.SECURITY_BANNER_CSS]
        self.assertEqual(screens, ["default-screen", "second-screen"])

    def test_hidden_banner_stays_hidden_after_show_all(self):
        win = self.window()
        win.show_all()
        self.assertFalse(win.security_bar.get_visible())
        self.assertFalse(win.alarm_box.get_visible())

    def test_backend_domain_label_and_row_status(self):
        self.app.domains["dom0"].features["gpu-backend-domain"] = "sys-gpu"
        self.app.domains["work"].features["gpu-backend-domain"] = "dom0"
        win = self.window()
        self.assertEqual(win.lbl_backend.text, "GPU backend: sys-gpu (missing)")
        statuses = []
        for row in win.listbox.get_children():
            box = row.get_children()[0]
            statuses.append(box.get_children()[-1].get_children()[0].text)
        self.assertIn("Backend: dom0", statuses[1])
        self.assertNotIn("Backend:", statuses[0])


class CLITests(unittest.TestCase):
    def setUp(self):
        modules = fake_modules.qubesadmin_modules()
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.qubesadmin = modules["qubesadmin"]
        self.ctl = fake_modules.load_script("qubes-virtgpu-ctl", "qubes_virtgpu_ctl")

    def run_ctl(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = self.ctl.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_connection_error_is_a_clean_message(self):
        for exc in (
            fake_modules.QubesDaemonCommunicationError("Failed to connect to qubesd service: [Errno 2] No such file"),
            PermissionError(13, "Permission denied", "/var/run/qubesd.sock"),
        ):
            with self.subTest(exc=type(exc).__name__):
                self.qubesadmin.Qubes.side_effect = exc
                for argv in (("status",), ("list",), ("enable", "gpu-test")):
                    rc, out, err = self.run_ctl(*argv)
                    self.assertEqual(rc, 1)
                    self.assertEqual(out, "")
                    self.assertTrue(err.startswith("Error: "), err)
                    self.assertNotIn("Traceback", err)

    def test_status_shows_backend_and_security(self):
        app = make_app()
        app.domains["dom0"].features["gpu-backend-domain"] = "sys-gpu"
        self.qubesadmin.Qubes.side_effect = None
        self.qubesadmin.Qubes.return_value = app
        with mock.patch.object(backend, "detect_host_gpu", lambda a: host_info()), mock.patch.object(
            upstream, "installed_evrs", lambda: {}
        ), mock.patch.object(upstream, "load", lambda: None), mock.patch.object(
            upstream, "security_status", lambda installed, check: HELD
        ):
            rc, out, err = self.run_ctl("status")
            self.assertEqual((rc, err), (0, ""))
            self.assertIn("GPU backend:       sys-gpu (missing)", out)
            self.assertIn("Security updates:  " + HELD.message, out)
            self.assertEqual(out.count(HELD.command), 1, out)
            rc, out, err = self.run_ctl("status", "--json")
            self.assertEqual(rc, 0)
            data = json.loads(out)
            self.assertEqual(data["gpu_backend"], {"domain": "sys-gpu", "source": "dom0", "state": "missing"})
            self.assertEqual(data["upstream_security"]["level"], "held-back")

    def test_list_shows_the_gpu_backend_a_qube_chose(self):
        app = make_app()
        app.domains["work"].features["gpu-backend-domain"] = "dom0"
        self.qubesadmin.Qubes.side_effect = None
        self.qubesadmin.Qubes.return_value = app
        rc, out, err = self.run_ctl("list")
        self.assertEqual((rc, err), (0, ""))
        rows = {line.split()[0]: line for line in out.splitlines()[1:]}
        self.assertIn("backend=dom0", rows["work"])
        self.assertNotIn("backend=", rows["gpu-test"])
        rc, out, _ = self.run_ctl("list", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual({r["name"]: r["gpu_backend_override"] for r in json.loads(out)}, {"gpu-test": "", "work": "dom0"})

    def test_check_upstream_stores_and_reports(self):
        self.qubesadmin.Qubes.side_effect = None
        self.qubesadmin.Qubes.return_value = make_app()
        stored = []
        for ok, want in ((True, 0), (False, 1)):
            with self.subTest(ok=ok):
                check = upstream.UpstreamCheck(checked="2026-12-18T09:00:00Z", ok=ok, error="" if ok else "down")
                with mock.patch.object(upstream, "run_check", lambda: check), mock.patch.object(
                    upstream, "store", stored.append
                ), mock.patch.object(upstream, "load", lambda: None), mock.patch.object(
                    upstream, "installed_evrs", lambda: {}
                ):
                    rc, out, _ = self.run_ctl("check-upstream")
                self.assertEqual(rc, want)
                self.assertIs(stored[-1], check)
                self.assertTrue(out.strip())

    def test_failed_check_keeps_a_known_held_back_update(self):
        self.qubesadmin.Qubes.side_effect = None
        self.qubesadmin.Qubes.return_value = make_app()
        now = datetime.datetime.now(datetime.timezone.utc)
        stamp = lambda hours: (now - datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
        installed = {"xen-hypervisor": ["2001:4.19.6-7.virtgpulab3.fc41"]}
        previous = upstream.UpstreamCheck(checked=stamp(6), ok=True, updates=[
            upstream.Update("xen-hypervisor", "x86_64", "2001:4.19.6-9.fc41", "qubes-dom0-security-testing")])
        failed = upstream.UpstreamCheck(checked=stamp(0), ok=False, error="qubes-dom0-update exited 1: UpdateVM not running")
        stored = []
        with mock.patch.object(upstream, "run_check", lambda: failed), mock.patch.object(
            upstream, "load", lambda: previous
        ), mock.patch.object(upstream, "store", stored.append), mock.patch.object(
            upstream, "installed_evrs", lambda: installed
        ):
            rc, out, _ = self.run_ctl("check-upstream")
        self.assertEqual(rc, 1)
        self.assertTrue(out.startswith("SECURITY: "), out)
        self.assertIn("UpdateVM not running", out)
        self.assertEqual(upstream.security_status(installed, stored[-1]).level, "held-back")

    def test_enable_turns_on_zero_copy_unless_told_not_to(self):
        self.qubesadmin.Qubes.side_effect = None
        self.qubesadmin.Qubes.return_value = make_app()
        calls = []
        status = mock.Mock(
            restart_needed=False, gpu_enabled=True, gpu_dispvm_enabled=False, video_enabled=False, wayland_enabled=False,
            zero_copy_enabled=True,
        )

        def set_gpu(app, name, enabled, **kwargs):
            calls.append((name, enabled, kwargs.get("zero_copy")))
            return status

        with mock.patch.object(backend, "set_gpu", set_gpu), mock.patch.object(
            backend, "set_video_decode", lambda *a, **k: status
        ), mock.patch.object(backend, "set_wayland_agent", lambda *a, **k: status):
            for argv in (("enable", "gpu-test"), ("enable", "gpu-test", "--no-zerocopy"), ("disable", "gpu-test")):
                rc, out, err = self.run_ctl(*argv)
                self.assertEqual((rc, err), (0, ""))
                self.assertIn(" zerocopy=True ", out)
        self.assertEqual(calls, [("gpu-test", True, True), ("gpu-test", True, False), ("gpu-test", False, None)])

    def test_enable_video_warns_on_a_host_without_verified_video(self):
        self.qubesadmin.Qubes.side_effect = None
        self.qubesadmin.Qubes.return_value = make_app()
        unverified = host_info()
        unverified.video_decode_supported = False
        unverified.video_decode_note = "Intel VA-API decode installed, but not verified with this GPU"
        status = mock.Mock(
            restart_needed=False, gpu_enabled=True, gpu_dispvm_enabled=False, video_enabled=True, wayland_enabled=False
        )
        for info, warning in ((host_info(), ""), (unverified, f"warning: {unverified.video_decode_note}\n")):
            with self.subTest(verified=info.video_decode_supported), mock.patch.object(
                backend, "detect_host_gpu", lambda app, info=info: info
            ), mock.patch.object(backend, "set_gpu", lambda *a, **k: status), mock.patch.object(
                backend, "set_video_decode", lambda *a, **k: status
            ):
                for argv in (("enable", "gpu-test", "--video"), ("enable", "gpu-test", "--video-only")):
                    rc, _, err = self.run_ctl(*argv)
                    self.assertEqual((rc, err), (0, warning))


if __name__ == "__main__":
    unittest.main()
