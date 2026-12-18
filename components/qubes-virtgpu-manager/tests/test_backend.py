from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from unittest import mock

from qubes_virtgpu_manager import backend

DEFAULT_KERNEL = "6.18.51-1.fc41"


class FakeVM:
    def __init__(
        self,
        name: str,
        uuid: str,
        klass: str = "AppVM",
        virt_mode: str = "pvh",
        template=None,
        template_for_dispvms: bool = False,
        provides_network: bool = False,
        running: bool = False,
        kernel=None,
        label: str = "blue",
    ):
        self.name = name
        self.uuid = uuid
        self.klass = klass
        self.virt_mode = virt_mode
        self.template = template
        self.template_for_dispvms = template_for_dispvms
        self.provides_network = provides_network
        self._running = running
        # None: the kernel property is at its default, like qubesadmin's
        self._kernel = kernel
        self.label = mock.Mock()
        self.label.name = label
        self.features = {}
        self.memory = 2048
        self.maxmem = 4096

    @property
    def kernel(self):
        return DEFAULT_KERNEL if self._kernel is None else self._kernel

    @kernel.setter
    def kernel(self, v):
        self._kernel = v

    @kernel.deleter
    def kernel(self):
        self._kernel = None

    def property_is_default(self, prop):
        return prop == "kernel" and self._kernel is None

    def is_running(self):
        return self._running


class FakeDomains:
    def __init__(self, vms):
        self._map = {v.name: v for v in vms}

    def __contains__(self, name):
        return name in self._map

    def __getitem__(self, name):
        return self._map[name]

    def __iter__(self):
        return iter(self._map.values())


class FakeApp:
    def __init__(self, vms):
        self.domains = FakeDomains([])
        self.default_dispvm = None
        self.updatevm = None
        self.clockvm = None
        self.management_dispvm = None
        for vm in vms:
            self.add(vm)

    def add(self, vm):
        vm.app = self
        self.domains._map[vm.name] = vm


def write_sysfs_pci(root, bdf, vendor, pci_class, boot_vga="0"):
    dev = os.path.join(root, bdf)
    os.makedirs(dev)
    for attr, value in (("vendor", vendor), ("class", pci_class), ("boot_vga", boot_vga)):
        with open(os.path.join(dev, attr), "w", encoding="utf-8") as f:
            f.write(value + "\n")


class TestGPUManagerBackend(unittest.TestCase):
    def setUp(self):
        kernels = tempfile.TemporaryDirectory()
        self.addCleanup(kernels.cleanup)
        os.mkdir(os.path.join(kernels.name, backend.GUEST_KERNEL))
        patcher = mock.patch.object(backend, "VM_KERNEL_DIR", kernels.name)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.dom0 = FakeVM("dom0", "00000000-0000-0000-0000-000000000000", klass="AdminVM")
        self.tpl = FakeVM("fedora-44-gpu", "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", klass="TemplateVM")
        self.sys_net = FakeVM("sys-net", "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", provides_network=True)
        self.vault = FakeVM("vault", "cccccccc-cccc-4ccc-8ccc-cccccccccccc")
        self.default_dvm = FakeVM(
            "default-dvm", "dddddddd-dddd-4ddd-8ddd-dddddddddddd", template=self.tpl, template_for_dispvms=True
        )
        self.gpu_test = FakeVM("gpu-test", "11111111-1111-4111-8111-111111111111", template=self.tpl)
        self.dvm_gpu = FakeVM(
            "default-dvm-gpu",
            "22222222-2222-4222-8222-222222222222",
            template=self.tpl,
            template_for_dispvms=True,
            label="purple",
        )
        self.hvm = FakeVM("win-hvm", "33333333-3333-4333-8333-333333333333", klass="StandaloneVM", virt_mode="hvm")
        self.app = FakeApp(
            [self.dom0, self.tpl, self.sys_net, self.vault, self.default_dvm, self.gpu_test, self.dvm_gpu, self.hvm]
        )

        sysfs = tempfile.TemporaryDirectory()
        self.addCleanup(sysfs.cleanup)
        self.sysfs_pci = sysfs.name
        write_sysfs_pci(self.sysfs_pci, "0000:01:00.0", "0x10de", "0x030000")
        write_sysfs_pci(self.sysfs_pci, "0000:01:00.1", "0x10de", "0x040300")
        write_sysfs_pci(self.sysfs_pci, "0000:02:00.0", "0x1002", "0x030000")
        write_sysfs_pci(self.sysfs_pci, "0000:03:00.0", "0x10de", "0x030000", boot_vga="1")

    def passthrough(self, vm_name, bdf, runner=None, **kwargs):
        calls = []
        if runner is None:
            runner = lambda cmd, check=True: calls.append(cmd)
        backend.configure_nvidia_passthrough(
            self.app, vm_name, bdf, runner=runner, sysfs_pci_root=self.sysfs_pci, **kwargs
        )
        return calls

    def test_sensitive_qubes_hidden_by_default_and_protected(self):
        names = [r.name for r in backend.list_qubes(self.app, include_sensitive=False)]
        self.assertEqual(names, ["default-dvm-gpu", "gpu-test", "win-hvm"])
        for sensitive in ("sys-net", "vault", "default-dvm"):
            with self.assertRaises(PermissionError):
                backend.set_gpu(self.app, sensitive, True, allow_sensitive=False)
        for bad in ("dom0", "fedora-44-gpu"):
            with self.assertRaises(ValueError):
                backend.set_gpu(self.app, bad, True, allow_sensitive=True)

    def test_global_system_qubes_are_sensitive(self):
        roles = {
            "default_dispvm": "my-dvm",
            "updatevm": "my-updates",
            "clockvm": "my-clock",
            "management_dispvm": "my-mgmt-dvm",
        }
        for prop, name in roles.items():
            with self.subTest(prop=prop):
                vm = FakeVM(name, "44444444-4444-4444-8444-44444444444" + str(len(name) % 10))
                self.app.add(vm)
                self.assertFalse(backend.is_sensitive_qube(vm))
                setattr(self.app, prop, vm)
                self.assertTrue(backend.is_sensitive_qube(vm))
                with self.assertRaises(PermissionError):
                    backend.set_gpu(self.app, name, True)
                setattr(self.app, prop, None)
        with self.subTest(prop="updatevm given as a plain name"):
            self.app.updatevm = "gpu-test"
            self.assertTrue(backend.is_sensitive_qube(self.gpu_test))
            self.assertFalse(backend.is_sensitive_qube(self.dvm_gpu))

    def test_enable_disable_gpu_and_video_on_appvm_and_dvm_template(self):
        st = backend.set_gpu(self.app, "gpu-test", True)
        self.assertTrue(st.gpu_enabled)
        self.assertFalse(st.gpu_dispvm_enabled)
        self.assertEqual(self.gpu_test.features["virtio-gpu"], f"native:{self.gpu_test.uuid}")
        self.assertEqual(self.gpu_test.kernel, backend.GUEST_KERNEL)

        st_v = backend.set_video_decode(self.app, "gpu-test", True)
        self.assertTrue(st_v.video_enabled)
        self.assertEqual(self.gpu_test.features["video-decode"], f"hw:{self.gpu_test.uuid}")

        st_off_gpu = backend.set_gpu(self.app, "gpu-test", False)
        self.assertFalse(st_off_gpu.gpu_enabled)
        self.assertTrue(st_off_gpu.video_enabled)
        self.assertEqual(self.gpu_test.kernel, backend.GUEST_KERNEL)

        st_off_all = backend.set_video_decode(self.app, "gpu-test", False)
        self.assertFalse(st_off_all.video_enabled)
        self.assertEqual(self.gpu_test.kernel, DEFAULT_KERNEL)

        st_dvm = backend.set_gpu(self.app, "default-dvm-gpu", True)
        self.assertTrue(st_dvm.gpu_enabled)
        self.assertTrue(st_dvm.gpu_dispvm_enabled)
        self.assertEqual(self.dvm_gpu.features["virtio-gpu-dispvm"], f"native:{self.dvm_gpu.uuid}")
        st_dvm_v = backend.set_video_decode(self.app, "default-dvm-gpu", True)
        self.assertTrue(st_dvm_v.video_dispvm_enabled)
        self.assertEqual(self.dvm_gpu.features["video-decode-dispvm"], f"hw:{self.dvm_gpu.uuid}")

    def test_default_kernel_restored_as_default_not_pinned(self):
        backend.set_gpu(self.app, "gpu-test", True)
        self.assertEqual(self.gpu_test.features[backend.PREV_KERNEL_FEATURE], backend.PREV_KERNEL_DEFAULT)
        backend.set_gpu(self.app, "gpu-test", False)
        self.assertTrue(self.gpu_test.property_is_default("kernel"))
        self.assertNotIn(backend.PREV_KERNEL_FEATURE, self.gpu_test.features)

        pinned = FakeVM("pinned", "55555555-5555-4555-8555-555555555555", kernel="6.12.9-1.fc41")
        self.app.add(pinned)
        backend.set_video_decode(self.app, "pinned", True)
        self.assertEqual(pinned.features[backend.PREV_KERNEL_FEATURE], "6.12.9-1.fc41")
        backend.set_video_decode(self.app, "pinned", False)
        self.assertEqual(pinned.kernel, "6.12.9-1.fc41")
        self.assertFalse(pinned.property_is_default("kernel"))

        no_default_query = FakeVM("no-default-query", "66666666-6666-4666-8666-666666666666")
        no_default_query.property_is_default = None
        self.app.add(no_default_query)
        backend.set_gpu(self.app, "no-default-query", True)
        self.assertEqual(no_default_query.features[backend.PREV_KERNEL_FEATURE], DEFAULT_KERNEL)

    def test_missing_guest_kernel_refused_before_any_change(self):
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaisesRegex(RuntimeError, "qubes-virtgpu-vm-kernel"):
                backend.set_gpu(self.app, "gpu-test", True, kernel_dir=empty)
            with self.assertRaisesRegex(RuntimeError, "qubes-virtgpu-vm-kernel"):
                backend.set_video_decode(self.app, "gpu-test", True, kernel_dir=empty)
        self.assertEqual(self.gpu_test.features, {})
        self.assertTrue(self.gpu_test.property_is_default("kernel"))

    def test_hvm_refused_for_virtio_gpu(self):
        with self.assertRaises(ValueError):
            backend.set_gpu(self.app, "win-hvm", True)
        with self.assertRaises(ValueError):
            backend.set_video_decode(self.app, "win-hvm", True)

    def test_unblock_and_wayland_toggle(self):
        self.gpu_test.features["gpu-blocked"] = "2026-12-17 hang"
        self.gpu_test.features["video-blocked"] = "2026-12-17 hang"
        self.dom0.features["gpu-hang-alarm"] = "alarm"
        backend.unblock(self.app, "gpu-test", "gpu")
        self.assertNotIn("gpu-blocked", self.gpu_test.features)
        self.assertIn("video-blocked", self.gpu_test.features)
        backend.unblock(self.app, "gpu-test", "all")
        self.assertNotIn("video-blocked", self.gpu_test.features)
        backend.unblock(self.app, "dom0", "all")
        self.assertNotIn("gpu-hang-alarm", self.dom0.features)

        st = backend.set_wayland_agent(self.app, "gpu-test", True)
        self.assertTrue(st.wayland_enabled)
        st = backend.set_wayland_agent(self.app, "gpu-test", False)
        self.assertFalse(st.wayland_enabled)

    def test_detect_host_gpu_amd_intel_nvidia(self):
        with tempfile.TemporaryDirectory() as td:
            rdev = os.path.join(td, "renderD128", "device")
            os.makedirs(rdev)
            drv_dir = os.path.join(td, "drivers", "amdgpu")
            os.makedirs(drv_dir)
            os.symlink(drv_dir, os.path.join(rdev, "driver"))
            with open(os.path.join(rdev, "vendor"), "w", encoding="utf-8") as f:
                f.write("0x1002\n")
            with open(os.path.join(rdev, "device"), "w", encoding="utf-8") as f:
                f.write("0x13c0\n")
            qvh = os.path.join(td, "qubes-video-host")
            qvh_amd = os.path.join(td, "qubes-video-host-amd")
            va_dir = os.path.join(td, "dri")
            os.makedirs(va_dir)
            open(qvh, "w").close()
            open(qvh_amd, "w").close()
            open(os.path.join(va_dir, "radeonsi_drv_video.so"), "w").close()
            no_pci = os.path.join(td, "pci")
            os.makedirs(no_pci)

            info = backend.detect_host_gpu(
                self.app, sysfs_drm=td, video_host_bin=qvh, video_amd_bin=qvh_amd, va_dir=va_dir, sysfs_pci=no_pci
            )
            self.assertEqual(info.vendor, "amd")
            self.assertEqual(info.pci_id, "1002:13c0")
            self.assertTrue(info.gpu_3d_supported)
            self.assertTrue(info.video_decode_supported)
            self.assertEqual(info.nvidia_pci_devices, [])

            os.unlink(os.path.join(rdev, "driver"))
            nv_drv = os.path.join(td, "drivers", "nouveau")
            os.makedirs(nv_drv)
            os.symlink(nv_drv, os.path.join(rdev, "driver"))
            with open(os.path.join(rdev, "vendor"), "w", encoding="utf-8") as f:
                f.write("0x10de\n")
            with open(os.path.join(rdev, "device"), "w", encoding="utf-8") as f:
                f.write("0x1eb8\n")
            info_nv = backend.detect_host_gpu(
                self.app, sysfs_drm=td, video_host_bin=qvh, video_amd_bin=qvh_amd, va_dir=va_dir, sysfs_pci=no_pci
            )
            self.assertEqual(info_nv.vendor, "nvidia")
            self.assertTrue(info_nv.gpu_3d_supported)
            self.assertFalse(info_nv.video_decode_supported)

            info_pci = backend.detect_host_gpu(self.app, sysfs_drm=no_pci, sysfs_pci=self.sysfs_pci)
            self.assertEqual(info_pci.nvidia_pci_devices, ["0000:01:00.0", "0000:03:00.0"])

    def test_active_video_qubes_excludes_blocked_and_halted(self):
        for vm, running, blocked in (
            (self.gpu_test, True, False),
            (self.dvm_gpu, True, True),
            (self.vault, False, False),
            (self.sys_net, True, False),
        ):
            vm._running = running
            vm.features["video-decode"] = f"hw:{vm.uuid}"
            if blocked:
                vm.features["video-blocked"] = "2026-12-18 hang"
        foreign_uuid_value = f"hw:{self.gpu_test.uuid}"
        self.hvm._running = True
        self.hvm.features["video-decode"] = foreign_uuid_value
        self.dom0.features["video-decode-max-qubes"] = "3"
        with tempfile.TemporaryDirectory() as td:
            info = backend.detect_host_gpu(self.app, sysfs_drm=td, sysfs_pci=td)
        self.assertEqual(info.active_video_qubes, 2)
        self.assertEqual(info.video_max_qubes, 3)

    def test_nvidia_passthrough_configures_dedicated_hvm_qube(self):
        self.assertEqual(backend.validate_pci_bdf("0000:01:00.0"), "01_00.0")
        self.assertEqual(backend.validate_pci_bdf("01_00.0"), "01_00.0")
        with self.assertRaises(ValueError):
            backend.validate_pci_bdf("01_00.0;rm -rf /")
        self.gpu_test.features["virtio-gpu"] = f"native:{self.gpu_test.uuid}"
        calls = self.passthrough("gpu-test", "0000:01:00.0")
        self.assertEqual(self.gpu_test.virt_mode, "hvm")
        self.assertEqual(self.gpu_test.kernel, "")
        self.assertEqual(self.gpu_test.memory, 4096)
        self.assertEqual(self.gpu_test.maxmem, 0)
        self.assertNotIn("virtio-gpu", self.gpu_test.features)
        self.assertEqual(
            calls,
            [["qvm-pci", "attach", "--persistent", "-o", "no-strict-reset=true", "--", "gpu-test", "dom0:01_00.0"]],
        )

    def test_nvidia_passthrough_refuses_wrong_device_or_target(self):
        self.gpu_test.features["virtio-gpu"] = f"native:{self.gpu_test.uuid}"
        cases = (
            ("gpu-test", "02_00.0", "not an NVIDIA device"),
            ("gpu-test", "01_00.1", "not a VGA or 3D display controller"),
            ("gpu-test", "03_00.0", "boot VGA"),
            ("gpu-test", "05_00.0", "not found"),
            ("default-dvm-gpu", "01_00.0", "disposable"),
        )
        for vm_name, bdf, message in cases:
            with self.subTest(vm=vm_name, bdf=bdf):
                calls = []
                with self.assertRaisesRegex(ValueError, message):
                    self.passthrough(vm_name, bdf, runner=lambda cmd, check=True: calls.append(cmd))
                self.assertEqual(calls, [])
        disp = FakeVM("disp1234", "77777777-7777-4777-8777-777777777777", klass="DispVM", template=self.dvm_gpu)
        self.app.add(disp)
        with self.assertRaisesRegex(ValueError, "disposable"):
            self.passthrough("disp1234", "01_00.0")
        self.assertEqual(self.gpu_test.virt_mode, "pvh")
        self.assertEqual(self.gpu_test.maxmem, 4096)
        self.assertEqual(self.gpu_test.features["virtio-gpu"], f"native:{self.gpu_test.uuid}")

    def test_nvidia_passthrough_boot_vga_only_when_allowed(self):
        calls = self.passthrough("gpu-test", "0000:03:00.0", allow_boot_vga=True)
        self.assertEqual(calls[0][-1], "dom0:03_00.0")
        self.assertTrue(backend.pci_is_boot_vga("03_00.0", sysfs_pci_root=self.sysfs_pci))
        self.assertFalse(backend.pci_is_boot_vga("0000:01:00.0", sysfs_pci_root=self.sysfs_pci))

    def test_nvidia_passthrough_rolls_back_when_attach_fails(self):
        failures = (
            subprocess.CalledProcessError(1, ["qvm-pci"]),
            FileNotFoundError(2, "No such file or directory", "qvm-pci"),
        )
        for exc in failures:
            with self.subTest(exc=type(exc).__name__):
                self.gpu_test.virt_mode = "pvh"
                self.gpu_test.memory = 2048
                self.gpu_test.maxmem = 4096
                del self.gpu_test.kernel
                self.gpu_test.features.clear()
                self.gpu_test.features["virtio-gpu"] = f"native:{self.gpu_test.uuid}"
                self.gpu_test.features["video-decode"] = f"hw:{self.gpu_test.uuid}"
                before = dict(self.gpu_test.features)

                def failing(cmd, check=True, exc=exc):
                    raise exc

                with self.assertRaises(type(exc)):
                    self.passthrough("gpu-test", "01_00.0", runner=failing)
                self.assertEqual(self.gpu_test.virt_mode, "pvh")
                self.assertTrue(self.gpu_test.property_is_default("kernel"))
                self.assertEqual(self.gpu_test.memory, 2048)
                self.assertEqual(self.gpu_test.maxmem, 4096)
                self.assertEqual(self.gpu_test.features, before)

    def run_setup_examples(self, euid):
        for name in ("gpu-test", "default-dvm-gpu"):
            del self.app.domains._map[name]
        self.app.add(FakeVM("sys-firewall", "88888888-8888-4888-8888-888888888888", provides_network=True))
        uuids = ["99999999-9999-4999-8999-999999999991", "99999999-9999-4999-8999-999999999992"]
        calls = []

        def runner(cmd, check=True):
            calls.append(cmd)
            if cmd[0] == "qvm-create":
                self.app.add(FakeVM(cmd[-1], uuids.pop(0), template=self.tpl))
            elif cmd[0] == "qvm-prefs" and cmd[3] == "template_for_dispvms":
                self.app.domains[cmd[2]].template_for_dispvms = cmd[4] == "True"

        members = mock.Mock(gr_mem=["user", "svc", "gone"])
        uids = {"user": 1000, "svc": 990}

        def getpwnam(name):
            if name not in uids:
                raise KeyError(name)
            return mock.Mock(pw_uid=uids[name])

        with mock.patch.object(backend.os, "geteuid", return_value=euid), mock.patch.object(
            backend.grp, "getgrnam", return_value=members
        ), mock.patch.object(backend.pwd, "getpwnam", side_effect=getpwnam), mock.patch.object(
            backend, "detect_host_gpu", return_value=mock.Mock(video_decode_supported=False)
        ):
            res = backend.setup_example_qubes(self.app, enable_video=False, runner=runner)
        self.assertEqual(res["appvm"], "gpu-test")
        self.assertEqual(res["dispvm_template"], "default-dvm-gpu")
        for qname in ("gpu-test", "default-dvm-gpu"):
            self.assertIn(["qvm-prefs", "--", qname, "netvm", "sys-firewall"], calls)
        self.assertTrue(self.app.domains["default-dvm-gpu"].features["virtio-gpu-dispvm"].startswith("native:"))
        self.assertFalse(any("--force-root" in cmd for cmd in calls))
        return calls

    def test_setup_examples_appmenus_per_desktop_user_as_root(self):
        calls = self.run_setup_examples(euid=0)
        appmenus = [cmd for cmd in calls if "qvm-appmenus" in cmd]
        self.assertEqual(
            appmenus,
            [
                ["runuser", "-u", "user", "--", "qvm-appmenus", "--update", "--", "gpu-test"],
                ["runuser", "-u", "user", "--", "qvm-appmenus", "--update", "--", "default-dvm-gpu"],
            ],
        )

    def test_setup_examples_appmenus_as_desktop_user(self):
        calls = self.run_setup_examples(euid=1000)
        appmenus = [cmd for cmd in calls if "qvm-appmenus" in cmd]
        self.assertEqual(
            appmenus,
            [
                ["qvm-appmenus", "--update", "--", "gpu-test"],
                ["qvm-appmenus", "--update", "--", "default-dvm-gpu"],
            ],
        )


if __name__ == "__main__":
    unittest.main()
