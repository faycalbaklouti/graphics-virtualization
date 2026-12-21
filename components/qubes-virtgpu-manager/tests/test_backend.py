from __future__ import annotations

import fcntl
import glob
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr
from unittest import mock

from qubes_virtgpu_manager import backend

try:
    import qubesadmin.device_protocol as protocol
    import qubesadmin.devices as qubes_devices
    import qubesadmin.exc as qubes_exc
except ImportError:  # dom0 has python3-qubesadmin, which setup-sys-gpu's tests need
    protocol = qubes_devices = qubes_exc = None

DEFAULT_KERNEL = "6.18.51-1.fc41"


class FakeFeatures(dict):
    """Test double of qubesadmin's features of a qube: a dict, with
    check_with_template(), which also asks the qube's template; each change
    is noted in ORDER, if set"""

    def __init__(self, vm):
        super().__init__()
        self.vm = vm
        self.order = None

    def __setitem__(self, key, value):
        if self.order is not None:
            self.order.append(("feature", self.vm.name, key, value))
        super().__setitem__(key, value)

    def __delitem__(self, key):
        if self.order is not None:
            self.order.append(("unset", self.vm.name, key))
        super().__delitem__(key)

    def check_with_template(self, feature, default=None):
        if feature in self:
            return self[feature]
        template = getattr(self.vm, "template", None)
        if template is None:
            return default
        return template.features.check_with_template(feature, default)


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
        self.features = FakeFeatures(self)
        self.memory = 2048
        self.maxmem = 4096
        self.netvm = None
        #: qubesadmin's real collections, on the app's qubesd (FakeApp.add)
        self.devices = {}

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

    def qubesd_call(self, dest, method, arg=None, payload=None):
        return self.app.qubesd.call(self, method, arg, payload)


class FakeDomains:
    """Test double of qubesadmin's VMCollection: ALL holds the qubes as
    qubesd has them. CACHED, it reads that list at its first use, as
    qubesadmin does, and then only after clear_cache() or a forced
    refresh_cache(); else at each use."""

    def __init__(self, vms, cached=False):
        self.all = {v.name: v for v in vms}
        self.cached = cached
        self._map = None

    def refresh_cache(self, force=False):
        if force or self._map is None or not self.cached:
            self._map = dict(self.all)

    def clear_cache(self, invalidate_name=None):  # pylint: disable=unused-argument
        self._map = None

    def _listed(self):
        self.refresh_cache()
        return self._map

    def __contains__(self, name):
        return name in self._listed()

    def __getitem__(self, name):
        return self._listed()[name]

    def __iter__(self):
        return iter(list(self._listed().values()))

    def get_blind(self, name):
        return self.all[name]


class FakeApp:
    def __init__(self, vms, qubesd=None):
        # With qubesd: qubesadmin's real device collections and the cache of
        # its list of qubes
        self.domains = FakeDomains([], cached=qubesd is not None)
        self.qubesd = qubesd
        self.cache_enabled = False
        self.default_dispvm = None
        self.updatevm = None
        self.clockvm = None
        self.management_dispvm = None
        for vm in vms:
            self.add(vm)

    @staticmethod
    def deviceclass_properties():
        # As qubesd of R4.3 (4.3.53) answers: admin.deviceclass.List without
        # details, so that qubesd checks the assignment modes itself
        return {"pci": {}}

    def add(self, vm):
        vm.app = self
        if self.qubesd is not None:
            vm.devices = {"pci": qubes_devices.DeviceCollection(vm, "pci")}
        self.domains.all[vm.name] = vm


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

    def test_gpu_3d_turns_on_zero_copy_buffers_and_disable_turns_them_off(self):
        st = backend.set_gpu(self.app, "gpu-test", True)
        self.assertEqual(self.gpu_test.features[backend.ZERO_COPY_FEATURE], "1")
        self.assertTrue(st.zero_copy_enabled)
        st = backend.set_gpu(self.app, "gpu-test", False)
        self.assertNotIn(backend.ZERO_COPY_FEATURE, self.gpu_test.features)
        self.assertFalse(st.zero_copy_enabled)
        backend.set_gpu(self.app, "gpu-test", True)
        st = backend.set_gpu(self.app, "gpu-test", True, zero_copy=False)
        self.assertNotIn(backend.ZERO_COPY_FEATURE, self.gpu_test.features)
        self.assertTrue(st.gpu_enabled)
        self.assertFalse(st.zero_copy_enabled)
        backend.set_gpu(self.app, "default-dvm-gpu", True)
        self.assertEqual(self.dvm_gpu.features[backend.ZERO_COPY_FEATURE], "1")
        other = FakeVM("video-only", "12121212-1212-4121-8121-121212121212")
        self.app.add(other)
        backend.set_video_decode(self.app, "video-only", True)
        backend.set_wayland_agent(self.app, "video-only", True)
        self.assertNotIn(backend.ZERO_COPY_FEATURE, other.features)

    def test_nvidia_passthrough_drops_zero_copy_and_restores_it_after_a_failure(self):
        self.gpu_test.features["virtio-gpu"] = f"native:{self.gpu_test.uuid}"
        self.gpu_test.features[backend.ZERO_COPY_FEATURE] = "1"

        def failing(cmd, check=True):
            raise subprocess.CalledProcessError(1, cmd)

        with self.assertRaises(subprocess.CalledProcessError):
            self.passthrough("gpu-test", "01_00.0", runner=failing)
        self.assertEqual(self.gpu_test.features[backend.ZERO_COPY_FEATURE], "1")
        self.passthrough("gpu-test", "01_00.0")
        self.assertNotIn(backend.ZERO_COPY_FEATURE, self.gpu_test.features)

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

    def test_intel_video_is_supported_only_on_a_gpu_that_its_driver_passed_on(self):
        with tempfile.TemporaryDirectory() as td:
            rdev = os.path.join(td, "renderD128", "device")
            os.makedirs(rdev)
            with open(os.path.join(rdev, "vendor"), "w", encoding="utf-8") as f:
                f.write("0x8086\n")
            with open(os.path.join(rdev, "device"), "w", encoding="utf-8") as f:
                f.write("0x3e9a\n")
            qvh = os.path.join(td, "qubes-video-host")
            qvh_intel = os.path.join(td, "qubes-video-host-intel")
            va_dir = os.path.join(td, "dri")
            os.makedirs(va_dir)
            for path in (qvh, qvh_intel, os.path.join(va_dir, "iHD_drv_video.so")):
                open(path, "w").close()
            no_pci = os.path.join(td, "pci")
            os.makedirs(no_pci)
            verified = os.path.join(td, "verified-drivers")

            def supported(driver, record):
                os.makedirs(os.path.join(td, "drivers", driver), exist_ok=True)
                link = os.path.join(rdev, "driver")
                if os.path.islink(link):
                    os.unlink(link)
                os.symlink(os.path.join(td, "drivers", driver), link)
                if os.path.exists(verified):
                    os.unlink(verified)
                if record is not None:
                    with open(verified, "w", encoding="utf-8") as f:
                        f.write(record)
                info = backend.detect_host_gpu(
                    self.app,
                    sysfs_drm=td,
                    video_host_bin=qvh,
                    video_intel_bin=qvh_intel,
                    va_dir=va_dir,
                    sysfs_pci=no_pci,
                    video_verified=verified,
                )
                self.assertEqual(info.vendor, "intel")
                return info.video_decode_supported

            self.assertFalse(supported("i915", None))
            self.assertFalse(supported("i915", "# verified on bare metal\namdgpu\n"))
            # A driver alone verifies no Intel GPU: one Intel driver drives GPU generations apart.
            self.assertFalse(supported("i915", "amdgpu\ni915\n"))
            self.assertFalse(supported("xe", "xe\n"))
            self.assertFalse(supported("i915", "i915 8086:a780\n"))
            self.assertFalse(supported("xe", "i915 8086:3e9a\n"))
            self.assertTrue(supported("i915", "amdgpu\ni915 8086:3e9a\n"))
            self.assertTrue(supported("i915", "i915 8086:9bc8 8086:3E9A  # Gen9.5\n"))
            # A PCI ID in a comment verifies no GPU
            self.assertFalse(supported("i915", "i915 8086:a780  # 8086:3e9a passed with an older build\n"))
            self.assertTrue(supported("xe", "xe 8086:3e9a\n"))
            os.unlink(os.path.join(va_dir, "iHD_drv_video.so"))
            open(os.path.join(va_dir, "i965_drv_video.so"), "w").close()
            # The service loads iHD only: i965 alone is no Intel VA driver of the service.
            self.assertFalse(supported("i915", "i915 8086:3e9a\n"))

    def test_setup_examples_enable_no_video_on_an_unverified_host(self):
        calls = self.run_setup_examples(euid=0, enable_video=None)
        self.assertTrue(calls)
        for qname in ("gpu-test", "default-dvm-gpu"):
            features = self.app.domains[qname].features
            self.assertNotIn("video-decode", features)
            self.assertNotIn("video-decode-dispvm", features)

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

    def run_setup_examples(self, euid, enable_video=False):
        for name in ("gpu-test", "default-dvm-gpu"):
            del self.app.domains.all[name]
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
            res = backend.setup_example_qubes(self.app, enable_video=enable_video, runner=runner)
        self.assertEqual(res["appvm"], "gpu-test")
        self.assertEqual(res["dispvm_template"], "default-dvm-gpu")
        for qname in ("gpu-test", "default-dvm-gpu"):
            self.assertIn(["qvm-prefs", "--", qname, "netvm", "sys-firewall"], calls)
        self.assertTrue(self.app.domains["default-dvm-gpu"].features["virtio-gpu-dispvm"].startswith("native:"))
        self.assertFalse(any("--force-root" in cmd for cmd in calls))
        return calls

    def test_setup_examples_turn_on_zero_copy_for_both_example_qubes(self):
        self.run_setup_examples(euid=0)
        for qname in ("gpu-test", "default-dvm-gpu"):
            self.assertEqual(self.app.domains[qname].features[backend.ZERO_COPY_FEATURE], "1")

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


GRUB_DEFAULTS = """GRUB_TIMEOUT=5
GRUB_DISTRIBUTOR="$(sed 's, release .*$,,g' /etc/system-release)"
GRUB_DEFAULT=saved
GRUB_CMDLINE_LINUX="rd.luks.uuid=luks-1234 rd.lvm.lv=qubes_dom0/root plymouth.ignore-serial-consoles rhgb quiet"
GRUB_CMDLINE_XEN_DEFAULT="console=none dom0_mem=min:1024M dom0_mem=max:4096M ucode=scan"
GRUB_DISABLE_RECOVERY="true"
"""
CMDLINE = GRUB_DEFAULTS.splitlines()[3]
#: GRUB_CMDLINE_LINUX once the AMD GPU is hidden
HIDDEN = CMDLINE[:-1] + ' rd.qubes.hide_pci=03:00.0 module_blacklist=amdgpu"'
BOOT_UUID = "10c820db-a072-43bc-ab7c-aa096caf1628"
EFI_STUB = f"""search --no-floppy --root-dev-only --fs-uuid --set=dev {BOOT_UUID}
set prefix=($dev)/grub2
export $prefix
configfile $prefix/grub.cfg
"""
KERNELS = ("6.12.59-1.qubes.fc41.x86_64", "7.3.7-1.qubes.virtgpulab4.fc41.x86_64")
#: The lock of setup-sys-gpu, which the package's tmpfiles.d file makes, and
#: the feature with which a template announces qubes.VirtGPUControl
SETUP_LOCK = "run/qubes/qubes-virtgpu-setup-sys-gpu.lock"
DRIVER_DOMAIN_RPC = "supported-rpc.qubes.VirtGPUControl"
#: The commands of setup_sys_gpu() that only read
READS = (["sudo", "cat"], ["sudo", "find"], ["findmnt"])
#: Identities of dom0's PCI devices, as qubesd gives them
AMD_GPU = "0x1002:0x73bf::p030000"
INTEL_GPU = "0x8086:0x9bc5::p030000"
#: The PCI aliases of the modules of dom0's running kernel, as its
#: modules.alias lists them: of the devices of the tests, nouveau's for every
#: NVIDIA display controller, and a made-up AMD device that two of the
#: drivers that a driver domain serves claim
MODULE_ALIASES = """\
alias pci:v00001002d000073BFsv*sd*bc*sc*i* amdgpu
alias pci:v00001002d00007480sv*sd*bc*sc*i* amdgpu
alias pci:v00001002d00006798sv*sd*bc*sc*i* amdgpu
alias pci:v00001002d00006798sv*sd*bc*sc*i* radeon
alias pci:v00001002d00009802sv*sd*bc*sc*i* radeon
alias pci:v00001002d00002222sv*sd*bc*sc*i* amdgpu
alias pci:v00001002d00002222sv*sd*bc*sc*i* i915
alias pci:v00008086d00009BC5sv*sd*bc*sc*i* i915
alias pci:v00008086d000046A6sv*sd*bc*sc*i* i915
alias pci:v00008086d000046A6sv*sd*bc*sc*i* xe
alias pci:v000010DEd*sv*sd*bc03sc*i* nouveau
alias pci:v00008086d000015B8sv*sd*bc*sc*i* e1000e
alias pci:v*d*sv*sd*bc04sc03i* snd_hda_intel
"""
#: The drivers built into each of those kernels, as its
#: modules.builtin.modinfo lists them: none claims a display controller
BUILTIN_MODINFO = "ahci.alias=pci:v*d*sv*sd*bc01sc06i01*\0ahci.license=GPL\0vgacon.file=drivers/video/console/vgacon\0"
#: dom0's /proc/modules before the setup: the drivers of its GPUs are loaded
LOADED_MODULES = """\
amdgpu 15736832 12 - Live 0x0000000000000000
i915 4632576 3 - Live 0x0000000000000000
e1000e 360448 0 - Live 0x0000000000000000
"""
#: Hide lists of xen-pciback that take dom0's Intel display controller
#: (00:02.0), by either name of the parameter, the last of two counting
PCIBACK_HIDING = {
    "dash": "xen-pciback.hide=(00:02.0)",
    "underscore": "xen_pciback.hide=(0000:00:02.0)",
    "function": "xen-pciback.hide=(00:02.*)",
    "bus": "xen-pciback.hide=(0000:00:*.*)",
    "list": "xen-pciback.hide=(01:00.0)(00:02.0)",
    "last": "xen-pciback.hide=(01:00.0) xen_pciback.hide=(00:02.0)",
    "zeros": "xen-pciback.hide=(00000:000:002.000)",
}


class FakeQubesd:
    """Test double of qubesd's Admin API for PCI devices, in the wire format
    of qubes/api/admin.py, which qubesadmin's real DeviceCollection parses:
    dom0's devices, and the assigned and attached ones of each qube. A call
    for which FAIL_WHEN(qube, method) is true fails, as qubesd's refusal."""

    def __init__(self):
        self.exposed = []
        self.assigned = {}
        self.attached = {}
        #: The changes that it was asked for: (qube, method, argument)
        self.changes = []
        self.fail_when = None

    @staticmethod
    def _lines(items, head):
        lines = sorted(f"{head(item)} {item.serialize().decode()}" for item in items)
        return "".join(line + "\n" for line in lines).encode()

    def call(self, vm, method, arg=None, payload=None):
        if self.fail_when and self.fail_when(vm.name, method):
            raise qubes_exc.QubesException(f"qubesd refused {method}")
        if method == "admin.vm.device.pci.Available":
            devices = self.exposed if vm.name == "dom0" else []
            return self._lines(devices, lambda d: f"{d.port_id}:{d.device_id}")
        if method in ("admin.vm.device.pci.Assigned", "admin.vm.device.pci.Attached"):
            store = self.assigned if method.endswith("Assigned") else self.attached
            return self._lines(
                store.get(vm.name, []), lambda a: f"{a.backend_domain.name}+{a.port_id}:{a.device_id}"
            )
        device = protocol.VirtualDevice.from_qarg(arg, "pci", vm.app.domains, blind=True)
        if method == "admin.vm.device.pci.Assign":
            self.changes.append((vm.name, "Assign", arg))
            assignment = protocol.DeviceAssignment.deserialize(payload, expected_device=device)
            self.assigned.setdefault(vm.name, []).append(assignment)
            return b""
        if method == "admin.vm.device.pci.Unassign":
            self.changes.append((vm.name, "Unassign", arg))
            self.assigned[vm.name] = [
                a
                for a in self.assigned.get(vm.name, [])
                if (a.port_id, a.device_id) != (device.port_id, device.device_id)
            ]
            return b""
        raise AssertionError(f"unexpected call of {vm.name}: {method}")

    def assign(self, vm, port, device_id, mode="required", options=None, store=None):
        """An assignment of dom0's device at PORT, as DEVICE_ID, that the qube
        VM has already (or an attachment, with STORE ATTACHED)"""
        assignment = protocol.DeviceAssignment.new(
            vm.app.domains.get_blind("dom0"), port, "pci", device_id, frontend_domain=vm,
            options=options, mode=mode,
        )
        (self.assigned if store is None else store).setdefault(vm.name, []).append(assignment)
        return assignment

    def of(self, name):
        """The assignments of the qube NAME, as (port, device ID, mode)"""
        return sorted((a.port_id, a.device_id, a.mode.value) for a in self.assigned.get(name, []))


def pci_device(dom0, sbdf, device_id, port=None):
    """dom0's PCI device at SBDF, as qubesd describes it"""
    vendor, product, _, interface = device_id.split(":")
    return protocol.DeviceInfo(
        protocol.Port(dom0, port or sbdf[len("0000:") :].replace(":", "_"), "pci"),
        vendor=vendor,
        product=product,
        interfaces=[protocol.DeviceInterface(interface)],
        device_id=device_id,
        sbdf=sbdf,
    )


class FakeDom0:
    """Test double of dom0's files and commands: sysfs, /etc, /boot, /run,
    /proc and /lib/modules below a temporary root, and a runner that runs the
    commands of setup_sys_gpu() on that root, the way sudo would run them on
    dom0's. grub2-mkconfig writes a kernel line per kernel with
    GRUB_CMDLINE_LINUX and then LINE_TAIL, as GRUB_CMDLINE_LINUX_DEFAULT
    would add it (and drops the parameters of setup-sys-gpu with
    MKCONFIG_DROPS). qvm-create adds the qube to qubesd's list. A command
    fails if FAIL holds its name or FAIL_WHEN says so."""

    def __init__(self, root):
        self.root = root
        self.calls = []
        self.app = None
        self.order = None
        self.boot_mount = ("/boot", BOOT_UUID)
        self.fail = set()
        self.fail_when = None
        self.mkconfig_drops = False
        self.line_tail = ""
        self.hooks = {}
        self.temps = 0
        self.cards = 0
        #: the files that mktemp made
        self.made = []
        for path in ("boot/grub2", "sys/bus/pci/drivers"):
            os.makedirs(os.path.join(root, path))
        self.write("etc/default/grub", GRUB_DEFAULTS)
        self.mkconfig(self.path("boot/grub2/grub.cfg"))
        # as the tmpfiles.d file of qubes-virtgpu-manager makes it
        self.write(SETUP_LOCK, "", mode=0o640)
        # dom0's running kernel, which booted with GRUB_CMDLINE_LINUX and
        # loaded the drivers of dom0's GPUs; and the kernels that GRUB boots
        self.write("proc/cmdline", "placeholder " + CMDLINE.split("=", 1)[1].strip('"') + "\n")
        self.write("proc/modules", LOADED_MODULES)
        for kernel in KERNELS:
            self.write(f"boot/vmlinuz-{kernel}", "")
            self.write(f"lib/modules/{kernel}/modules.alias", MODULE_ALIASES)
            self.write(f"lib/modules/{kernel}/modules.builtin.modinfo", BUILTIN_MODINFO)

    def path(self, relative):
        return os.path.join(self.root, relative)

    def write(self, relative, text, mode=0o644):
        os.makedirs(os.path.dirname(self.path(relative)), exist_ok=True)
        with open(self.path(relative), "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(self.path(relative), mode)

    def read(self, relative):
        with open(self.path(relative), encoding="utf-8") as f:
            return f.read()

    def pci(self, bdf, vendor, pci_class, driver="", boot_vga="0", device="0x0000", outputs=None):
        """dom0's PCI device at BDF; with OUTPUTS, a DRM device with a
        connector of each status in OUTPUTS"""
        dev = self.path("sys/bus/pci/devices/0000:" + bdf)
        os.makedirs(dev)
        for attr, value in (("vendor", vendor), ("device", device), ("class", pci_class), ("boot_vga", boot_vga)):
            if value is not None:
                with open(os.path.join(dev, attr), "w", encoding="utf-8") as f:
                    f.write(value + "\n")
        code = int(pci_class, 16)
        modalias = (
            f"pci:v{int(vendor, 16):08X}d{int(device, 16):08X}sv00001DA2sd0000E445"
            f"bc{code >> 16:02X}sc{code >> 8 & 0xFF:02X}i{code & 0xFF:02X}"
        )
        with open(os.path.join(dev, "modalias"), "w", encoding="utf-8") as f:
            f.write(modalias + "\n")
        if driver:
            self.bind(bdf, driver)
        if outputs is not None:
            self.cards += 1
            card = os.path.join(dev, "drm", f"card{self.cards}")
            os.makedirs(card)
            for number, status in enumerate(outputs, 1):
                os.makedirs(os.path.join(card, f"card{self.cards}-DP-{number}"))
                with open(os.path.join(card, f"card{self.cards}-DP-{number}", "status"), "w", encoding="utf-8") as f:
                    f.write(status + "\n")

    def bridge(self, bdf, secondary):
        """A PCI bridge at BDF, whose secondary bus is SECONDARY"""
        self.pci(bdf, "0x8086", "0x060400", driver="pcieport", boot_vga=None)
        self.write(f"sys/bus/pci/devices/0000:{bdf}/secondary_bus_number", f"{secondary}\n")

    def bind(self, bdf, driver):
        dev = self.path("sys/bus/pci/devices/0000:" + bdf)
        drv = self.path("sys/bus/pci/drivers/" + driver)
        os.makedirs(drv, exist_ok=True)
        if os.path.islink(os.path.join(dev, "driver")):
            os.unlink(os.path.join(dev, "driver"))
        os.symlink(drv, os.path.join(dev, "driver"))

    def efi(self, config=EFI_STUB):
        os.makedirs(self.path("sys/firmware/efi"))
        if config is not None:
            self.write("boot/efi/EFI/qubes/grub.cfg", config, mode=0o700)

    def inside(self, path):
        if not os.path.realpath(path).startswith(os.path.realpath(self.root) + os.sep):
            raise AssertionError(f"a command would change {path}, outside the test's dom0")
        return path

    def mkconfig(self, path):
        """What grub2-mkconfig writes, as far as the tests read it"""
        cmdline = [line for line in self.read("etc/default/grub").splitlines() if line.startswith("GRUB_CMDLINE_LINUX=")]
        value = cmdline[0].split("=", 1)[1].strip('"')
        if self.mkconfig_drops:
            value = " ".join(p for p in value.split() if not p.startswith(("rd.qubes.hide_pci=", "module_blacklist=")))
        entries = "".join(
            f"menuentry 'Qubes, with Xen hypervisor, {kver}' {{\n"
            f"\tmultiboot2 /xen.gz placeholder console=none\n"
            f"\tmodule2 /vmlinuz-{kver} placeholder root=/dev/mapper/qubes_dom0-root ro {value}{self.line_tail}\n"
            f"\tmodule2 --nounzip /initramfs-{kver}.img\n}}\n"
            for kver in KERNELS
        )
        with open(path, "w", encoding="utf-8") as f:
            f.write("### BEGIN /etc/grub.d/20_linux_xen ###\n" + entries)

    def changes(self):
        """The calls that change something: all but the reads"""
        return [cmd for cmd in self.calls if not any(cmd[: len(r)] == r for r in READS)]

    def run(self, cmd, check=True, capture_output=False, text=False):
        self.calls.append(list(cmd))
        program = cmd[1] if cmd[0] == "sudo" else cmd[0]
        if self.order is not None:
            self.order.append(("run", program))
        hook = self.hooks.get(program)
        if hook:
            hook(cmd)
        code, stdout = 0, ""
        if program in self.fail or (self.fail_when and self.fail_when(cmd)):
            code = 1
        elif cmd[:2] == ["sudo", "cat"]:
            try:
                with open(cmd[-1], encoding="utf-8") as f:
                    stdout = f.read()
            except FileNotFoundError:
                code = 1
        elif cmd[:2] == ["sudo", "find"]:
            assert cmd[3:] == ["-mindepth", "1", "-maxdepth", "1", "-printf", "%f\\0"], cmd
            if os.path.isdir(cmd[2]):
                stdout = "".join(name + "\0" for name in sorted(os.listdir(cmd[2])))
            else:
                code = 1
        elif cmd[:2] == ["sudo", "mktemp"]:
            self.temps += 1
            path = self.inside(cmd[-1].replace("XXXXXXXX", f"t{self.temps:07d}"))
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            self.made.append(path)
            stdout = path + "\n"
        elif cmd[:3] == ["sudo", "cp", "-p"]:
            shutil.copy2(cmd[-2], self.inside(cmd[-1]))
        elif cmd[:2] == ["sudo", "cp"]:
            shutil.copyfile(cmd[-2], self.inside(cmd[-1]))
        elif cmd[:2] == ["sudo", "chmod"]:
            mode = cmd[2]
            if mode.startswith("--reference="):
                os.chmod(self.inside(cmd[-1]), stat.S_IMODE(os.stat(mode.split("=", 1)[1]).st_mode))
            else:
                os.chmod(self.inside(cmd[-1]), int(mode, 8))
        elif cmd[:2] == ["sudo", "chown"]:
            reference = os.stat(cmd[2].split("=", 1)[1])
            os.chown(self.inside(cmd[-1]), reference.st_uid, reference.st_gid)
        elif cmd[:2] == ["sudo", "mv"]:
            os.replace(self.inside(cmd[-2]), self.inside(cmd[-1]))
        elif cmd[:2] == ["sudo", "rm"]:
            if os.path.lexists(self.inside(cmd[-1])):
                os.unlink(cmd[-1])
        elif cmd[:2] == ["sudo", "grub2-mkconfig"]:
            self.mkconfig(self.inside(cmd[-1]))
        elif cmd[0] == "findmnt":
            stdout = " ".join(self.boot_mount) + "\n"
        elif cmd[0] == "qvm-create":
            tpl = self.app.domains[cmd[cmd.index("--template") + 1]]
            vm = FakeVM(cmd[-1], "aaaaaaaa-0000-4000-8000-000000000001", template=tpl)
            # as qvm-create does: the global default netvm
            vm.netvm = FakeVM("sys-firewall", "dddddddd-0000-4000-8000-000000000002", provides_network=True)
            vm.features.order = self.order
            self.app.add(vm)
        else:
            raise AssertionError(f"unexpected command {cmd}")
        if check and code:
            raise subprocess.CalledProcessError(code, cmd)
        return subprocess.CompletedProcess(cmd, code, stdout=stdout)

    def snapshot(self):
        """Every file below the root, by path, with a hash of its content and its mode"""
        files = {}
        for path in glob.glob(os.path.join(self.root, "**"), recursive=True):
            if os.path.isfile(path) and not os.path.islink(path):
                with open(path, "rb") as f:
                    files[path] = (hashlib.sha256(f.read()).hexdigest(), stat.S_IMODE(os.stat(path).st_mode))
        return files

    def leftovers(self):
        """Staging files and backups below the root"""
        return sorted(
            os.path.relpath(p, self.root)
            for pattern in ("*.qubes-virtgpu-backup.*", ".*.qubes-virtgpu-new.*")
            for p in glob.glob(os.path.join(self.root, "**", pattern), recursive=True)
        )


@unittest.skipIf(protocol is None, "needs qubesadmin (python3-qubesadmin), as dom0 has it")
class TestSetupSysGPU(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.dom0_files = FakeDom0(root.name)
        # dom0's display: the Intel GPU; the AMD GPU goes to the driver domain
        self.dom0_files.pci("00:02.0", "0x8086", "0x030000", driver="i915", boot_vga="1", device="0x9bc5", outputs=["connected"])
        self.dom0_files.pci("03:00.0", "0x1002", "0x030000", driver="amdgpu", device="0x73bf", outputs=["disconnected"])
        self.dom0_files.pci("03:00.1", "0x1002", "0x040300", driver="snd_hda_intel", device="0xab28")
        self.dom0_files.pci("04:00.0", "0x8086", "0x020000", driver="e1000e", device="0x15b8")
        self.qubesd = FakeQubesd()
        self.order = []
        self.dom0 = FakeVM("dom0", "00000000-0000-0000-0000-000000000000", klass="AdminVM")
        self.xfce = FakeVM("fedora-44-xfce", "bbbbbbbb-0000-4000-8000-000000000001", klass="TemplateVM")
        self.minimal = FakeVM("fedora-44-minimal", "bbbbbbbb-0000-4000-8000-000000000002", klass="TemplateVM")
        self.app = FakeApp([self.dom0, self.xfce, self.minimal], qubesd=self.qubesd)
        self.dom0.features.order = self.order
        for sbdf, device_id in (
            ("0000:00:02.0", INTEL_GPU),
            ("0000:03:00.0", AMD_GPU),
            ("0000:03:00.1", "0x1002:0xab28::p040300"),
            ("0000:04:00.0", "0x8086:0x15b8::p020000"),
        ):
            self.expose(sbdf, device_id)
        self.dom0_files.app = self.app
        self.dom0_files.order = self.order
        self.output = []
        self.runner = self.dom0_files.run

    def expose(self, sbdf, device_id, port=None):
        self.qubesd.exposed.append(pci_device(self.dom0, sbdf, device_id, port))

    def setup(self, bdf="03:00.0", out=None, **kwargs):
        # A new run has a new qubesadmin, which lists the qubes anew
        self.app.domains.clear_cache()
        return backend.setup_sys_gpu(
            self.app, bdf, runner=self.runner, root=self.dom0_files.root, out=out or self.output.append, **kwargs
        )

    def cmdline(self):
        lines = self.dom0_files.read("etc/default/grub").splitlines()
        return [line for line in lines if line.startswith("GRUB_CMDLINE_LINUX=")]

    def kernel_lines(self, relative="boot/grub2/grub.cfg"):
        return [line for line in self.dom0_files.read(relative).splitlines() if "vmlinuz" in line]

    def suitable(self, name="sys-gpu", features=None, **attrs):
        vm = FakeVM(name, "cccccccc-0000-4000-8000-000000000001", virt_mode="hvm", template=self.xfce)
        vm.maxmem = 0
        for attr, value in attrs.items():
            setattr(vm, attr, value)
        self.app.add(vm)
        vm.features.update(features or {})
        vm.features.order = self.order
        return vm

    def reboot(self, bdf="03:00.0"):
        """What dom0's next boot does: its kernel line, which hides the GPU,
        gives the GPU to pciback, and its module_blacklist keeps those
        modules from loading"""
        args = self.kernel_lines()[0].split("vmlinuz-", 1)[1].split(" ", 1)[1]
        self.dom0_files.write("proc/cmdline", args + "\n")
        self.dom0_files.bind(bdf, "pciback")
        kept_off = [a.split("=", 1)[1].split(",") for a in args.split() if a.startswith("module_blacklist=")][-1]
        loaded = self.dom0_files.read("proc/modules").splitlines(keepends=True)
        self.dom0_files.write("proc/modules", "".join(m for m in loaded if m.split()[0] not in kept_off))

    def prepared(self, **kwargs):
        """After the first phase and dom0's reboot"""
        self.assertEqual(self.setup(**kwargs), backend.SETUP_REBOOT)
        self.reboot()
        self.output.clear()
        self.qubesd.changes.clear()
        self.dom0_files.calls.clear()
        return self.app.domains["sys-gpu"]

    def vm_state(self, name="sys-gpu"):
        """What setup-sys-gpu may change of the qube NAME"""
        vm = self.app.domains.get_blind(name) if name in self.app.domains.all else None
        return self.qubesd.of(name), dict(vm.features) if vm else None

    def files_without_the_defaults_backup(self):
        return {
            path: value
            for path, value in self.dom0_files.snapshot().items()
            if ".qubes-virtgpu-backup." not in path or "/etc/default/" not in path
        }

    def test_the_first_run_prepares_dom0_and_the_qube_and_asks_for_a_reboot(self):
        self.dom0_files.write("etc/default/grub", GRUB_DEFAULTS, mode=0o600)
        os.chmod(self.dom0_files.path("boot/grub2/grub.cfg"), 0o600)
        self.assertEqual(self.setup(), backend.SETUP_REBOOT)
        vm = self.app.domains["sys-gpu"]
        self.assertEqual((vm.virt_mode, vm.memory, vm.maxmem, vm.netvm), ("hvm", 4096, 0, None))
        self.assertEqual(vm.template, self.xfce)
        # Authorised only after the reboot, by the second run
        self.assertEqual(vm.features, {})
        self.assertNotIn("gpu-backend-domain", self.dom0.features)
        # assigned by its port and its own identity, as required
        self.assertEqual(self.qubesd.of("sys-gpu"), [("03_00.0", AMD_GPU, "required")])
        self.assertEqual([c[:2] for c in self.qubesd.changes], [("sys-gpu", "Assign")])
        changes = self.dom0_files.changes()
        self.assertEqual(changes[0], ["qvm-create", "--class", "AppVM", "--template", "fedora-44-xfce", "--label", "red", "--", "sys-gpu"])
        self.assertTrue(all(cmd[0] == "sudo" for cmd in changes[1:]))
        self.assertEqual(self.cmdline(), [HIDDEN])
        self.assertEqual(stat.S_IMODE(os.stat(self.dom0_files.path("etc/default/grub")).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.dom0_files.path("boot/grub2/grub.cfg")).st_mode), 0o600)
        [backup] = self.dom0_files.leftovers()
        self.assertRegex(backup, r"^etc/default/grub\.qubes-virtgpu-backup\.t[0-9]{7}$")
        self.assertEqual(self.dom0_files.read(backup), GRUB_DEFAULTS)
        self.assertEqual(len(self.kernel_lines()), 2)
        self.assertTrue(all(line.endswith("rd.qubes.hide_pci=03:00.0 module_blacklist=amdgpu") for line in self.kernel_lines()))
        # grub2-mkconfig writes into a file that mktemp made, root's alone
        [generated] = [cmd[-1] for cmd in changes if cmd[1:2] == ["grub2-mkconfig"]]
        self.assertIn(generated, self.dom0_files.made)
        self.assertNotEqual(generated, self.dom0_files.path("boot/grub2/grub.cfg"))
        self.assertFalse(any(cmd[1:2] in (["dracut"], ["lsinitrd"]) for cmd in changes))
        self.assertFalse(os.path.exists(self.dom0_files.path("etc/modprobe.d")))
        self.assertIn("lspci -k -s 03:00.0", self.output[-2])
        self.assertIn("'lsmod' lists no amdgpu", self.output[-2])
        self.assertTrue(self.output[-1].startswith("setup-sys-gpu: reboot needed"))

    def test_the_second_run_after_the_reboot_authorises_the_driver_domain(self):
        vm = self.prepared()
        before = self.dom0_files.snapshot()
        self.assertEqual(self.setup(), backend.SETUP_DONE)
        self.assertEqual(vm.features, {"gpu-driver-domain": "1"})
        self.assertEqual(self.dom0_files.snapshot(), before)
        self.assertEqual([c for c in self.dom0_files.changes()], [])
        self.assertEqual(self.qubesd.changes, [])
        self.assertNotIn("gpu-backend-domain", self.dom0.features)
        self.assertEqual(self.output[-1], "setup-sys-gpu: done: sys-gpu is a GPU driver domain")

    def test_the_default_is_published_last_after_the_reboot(self):
        self.assertEqual(self.setup(set_default=True), backend.SETUP_REBOOT)
        self.assertNotIn("gpu-backend-domain", self.dom0.features)
        self.assertIn("and dom0's gpu-backend-domain", self.output[-1])
        self.reboot()
        before = self.dom0_files.snapshot()
        with self.assertRaisesRegex(ValueError, "the template fedora-44-xfce announces no qubes.VirtGPUControl"):
            self.setup(set_default=True)
        self.assertEqual(self.dom0_files.snapshot(), before)
        self.assertEqual(self.app.domains["sys-gpu"].features, {})
        self.xfce.features[DRIVER_DOMAIN_RPC] = "1"
        self.order.clear()
        self.assertEqual(self.setup(set_default=True), backend.SETUP_DONE)
        self.assertEqual(self.dom0.features["gpu-backend-domain"], "sys-gpu")
        self.assertEqual(
            [e for e in self.order if e[0] == "feature"],
            [("feature", "sys-gpu", "gpu-driver-domain", "1"), ("feature", "dom0", "gpu-backend-domain", "sys-gpu")],
        )
        self.assertEqual(self.order[-1], ("feature", "dom0", "gpu-backend-domain", "sys-gpu"))

    def test_the_default_that_it_sets_is_the_gpu_backend_that_status_shows(self):
        self.xfce.features[DRIVER_DOMAIN_RPC] = "1"
        self.prepared(set_default=True)
        self.assertEqual(self.setup(set_default=True), backend.SETUP_DONE)
        self.assertEqual(backend.gpu_backend(self.app), backend.GPUBackend("sys-gpu", "dom0", "halted"))
        self.app.domains["sys-gpu"]._running = True
        self.assertEqual(backend.gpu_backend(self.app).describe(), "sys-gpu (running)")

    def test_a_gpu_that_dom0_holds_already_is_done_in_one_run(self):
        # hidden by hand, with the parameters of setup-sys-gpu, and rebooted
        self.dom0_files.write("etc/default/grub", GRUB_DEFAULTS.replace(CMDLINE, HIDDEN))
        self.dom0_files.mkconfig(self.dom0_files.path("boot/grub2/grub.cfg"))
        self.reboot()
        self.xfce.features[DRIVER_DOMAIN_RPC] = "1"
        self.assertEqual(self.setup(set_default=True), backend.SETUP_DONE)
        self.assertEqual(self.app.domains["sys-gpu"].features, {"gpu-driver-domain": "1"})
        self.assertEqual(self.dom0.features["gpu-backend-domain"], "sys-gpu")

    def test_a_boot_that_hides_the_gpu_without_pciback_is_a_failure(self):
        self.dom0_files.write("proc/cmdline", "ro rd.qubes.hide_pci=03:00.0 module_blacklist=amdgpu\n")
        with self.assertRaisesRegex(ValueError, "booted with rd.qubes.hide_pci hiding 03:00.0, but pciback does not hold it"):
            self.setup()
        self.assertEqual(self.dom0_files.changes(), [])
        self.assertNotIn("sys-gpu", self.app.domains)

    def test_dry_run_changes_nothing_and_prints_the_plan(self):
        for phase in ("before", "after"):
            with self.subTest(phase=phase):
                self.setUp()
                if phase == "after":
                    self.prepared()
                    self.xfce.features[DRIVER_DOMAIN_RPC] = "1"
                before = self.dom0_files.snapshot()
                calls = len(self.dom0_files.calls)
                result = self.setup(dry_run=True, set_default=True)
                self.assertEqual(self.dom0_files.snapshot(), before)
                rerun = self.dom0_files.calls[calls:]
                self.assertEqual([c for c in rerun if not any(c[: len(r)] == r for r in READS)], [])
                self.assertEqual(self.qubesd.changes, [])
                planned = [line for line in self.output if "would do step" in line]
                if phase == "before":
                    self.assertEqual(result, backend.SETUP_REBOOT)
                    self.assertNotIn("sys-gpu", self.app.domains)
                    self.assertEqual(len(planned), 4)
                    self.assertIn("qvm-create", planned[0])
                    self.assertIn("assign 03:00.0 (0x1002:0x73bf::p030000) to sys-gpu", planned[1])
                    self.assertIn("reboot needed", self.output[-1])
                else:
                    self.assertEqual(result, backend.SETUP_DONE)
                    self.assertEqual(len(planned), 2)
                    self.assertIn("gpu-driver-domain", planned[0])
                    self.assertIn("gpu-backend-domain", planned[1])
                    self.assertEqual(self.app.domains["sys-gpu"].features, {})
                self.assertEqual(self.dom0.features, {})
                self.assertIn("dry run: nothing was changed", "\n".join(self.output))

    def test_no_run_creates_the_lock_a_dry_one_included(self):
        lock = self.dom0_files.path(SETUP_LOCK)
        os.unlink(lock)
        before = self.dom0_files.snapshot()
        for dry_run in (True, False):
            with self.subTest(dry_run=dry_run):
                with self.assertRaisesRegex(ValueError, f"/{SETUP_LOCK} is missing"):
                    self.setup(dry_run=dry_run)
                self.assertEqual(self.dom0_files.snapshot(), before)
                self.assertFalse(os.path.exists(lock))
        self.assertEqual(self.dom0_files.calls, [])

    def test_bad_bdf_is_refused(self):
        for bdf in ("", "3:00.0", "03:0.0", "03:00.8", "03:00.A", "03_00.0", "0000:03:00.0", "03:00.0 ", "03:00.0\n", "03:00.0;reboot", "\u0660\u0663:00.0"):
            with self.subTest(bdf=bdf):
                with self.assertRaisesRegex(ValueError, "Invalid PCI BDF"):
                    self.setup(bdf)
        self.assertEqual(self.dom0_files.calls, [])

    def test_unknown_device_is_refused(self):
        with self.assertRaisesRegex(ValueError, "not a PCI device of dom0"):
            self.setup("05:00.0")
        self.assertEqual(self.dom0_files.calls, [])

    def test_a_gpu_behind_a_bridge_is_found_by_its_address_and_assigned_by_its_port(self):
        self.qubesd.exposed = [d for d in self.qubesd.exposed if d.port_id != "03_00.0"]
        self.dom0_files.pci("c6:00.0", "0x1002", "0x030000", driver="amdgpu", device="0x73bf")
        bridged = "c0_03.5-00_00.0-00_00.0"
        self.expose("0000:c6:00.0", AMD_GPU, port=bridged)
        self.setup("c6:00.0")
        self.assertEqual(self.qubesd.of("sys-gpu"), [(bridged, AMD_GPU, "required")])
        self.assertTrue(self.cmdline()[0].endswith('rd.qubes.hide_pci=c6:00.0 module_blacklist=amdgpu"'))

    def test_a_display_behind_a_bridge_counts_as_dom0s(self):
        self.qubesd.exposed = [d for d in self.qubesd.exposed if d.port_id != "00_02.0"]
        self.dom0_files.pci("c6:00.0", "0x8086", "0x030000", driver="i915", device="0x9bc5", outputs=["connected"])
        self.expose("0000:c6:00.0", INTEL_GPU, port="c0_03.5-00_00.0-00_00.0")
        self.setup()
        self.assertEqual(self.qubesd.of("sys-gpu"), [("03_00.0", AMD_GPU, "required")])

    def test_non_display_device_is_refused(self):
        for bdf, pci_class in (("03:00.1", "0x040300"), ("04:00.0", "0x020000")):
            with self.subTest(bdf=bdf):
                with self.assertRaisesRegex(ValueError, f"not a display controller \\(PCI class {pci_class}\\)"):
                    self.setup(bdf)
        self.assertEqual(self.dom0_files.calls, [])

    def test_boot_vga_is_refused_unless_forced(self):
        with self.assertRaisesRegex(ValueError, "boot VGA"):
            self.setup("00:02.0")
        self.assertEqual(self.dom0_files.calls, [])
        # dom0 keeps the AMD GPU, which shows no display: forced as well
        self.setup("00:02.0", force=True)
        self.assertEqual(self.qubesd.of("sys-gpu"), [("00_02.0", INTEL_GPU, "required")])
        self.assertTrue(self.cmdline()[0].endswith('rd.qubes.hide_pci=00:02.0 module_blacklist=i915"'))

    def test_an_unreadable_boot_vga_of_a_vga_controller_is_refused_unless_forced(self):
        os.unlink(self.dom0_files.path("sys/bus/pci/devices/0000:03:00.0/boot_vga"))
        with self.assertRaisesRegex(ValueError, "Cannot tell whether 03:00.0 is dom0's boot VGA device"):
            self.setup()
        self.assertEqual(self.dom0_files.calls, [])
        self.setup(force=True)
        self.assertEqual(self.qubesd.of("sys-gpu"), [("03_00.0", AMD_GPU, "required")])

    def test_a_3d_controller_has_no_boot_vga_to_read(self):
        self.dom0_files.pci("05:00.0", "0x10de", "0x030200", driver="nouveau", boot_vga=None, device="0x1eb8")
        self.expose("0000:05:00.0", "0x10de:0x1eb8::p030200")
        self.setup("05:00.0")
        self.assertEqual(self.qubesd.of("sys-gpu"), [("05_00.0", "0x10de:0x1eb8::p030200", "required")])
        self.assertTrue(self.cmdline()[0].endswith('rd.qubes.hide_pci=05:00.0 module_blacklist=nouveau"'))

    def test_a_gpu_needs_exactly_one_driver_that_a_driver_domain_serves(self):
        cases = {
            "radeon-only": ("0x9802", "", "has radeon for 05:00.0"),
            "no-driver": ("0x1111", "", "has no driver for 05:00.0"),
            "driven-by-radeon": ("0x6798", "radeon", "has amdgpu, radeon for 05:00.0, and drives it with radeon"),
            "two-served-drivers": ("0x2222", "", "has amdgpu, i915 for 05:00.0"),
        }
        for case, (product, driver, message) in cases.items():
            with self.subTest(case=case):
                self.setUp()
                self.dom0_files.pci("05:00.0", "0x1002", "0x030000", driver=driver, device=product)
                self.expose("0000:05:00.0", f"0x1002:{product}::p030000")
                with self.assertRaisesRegex(ValueError, f"exactly one of amdgpu, i915, nouveau drives, but dom0's kernel {message}"):
                    self.setup("05:00.0")
                self.assertEqual(self.dom0_files.changes(), [])
        # amdgpu and radeon claim it, and dom0's kernel drives it with amdgpu;
        # the other AMD GPU drives nothing, or it would lose amdgpu
        self.setUp()
        os.unlink(self.dom0_files.path("sys/bus/pci/devices/0000:03:00.0/driver"))
        self.dom0_files.pci("05:00.0", "0x1002", "0x030000", driver="amdgpu", device="0x6798")
        self.expose("0000:05:00.0", "0x1002:0x6798::p030000")
        self.setup("05:00.0")
        self.assertTrue(self.cmdline()[0].endswith('module_blacklist=amdgpu,radeon"'))

    def test_every_driver_that_claims_the_gpu_is_kept_off(self):
        # i915 and xe claim this Intel GPU; dom0's display is the AMD one
        self.dom0_files.pci("05:00.0", "0x8086", "0x030000", driver="i915", device="0x46a6")
        self.expose("0000:05:00.0", "0x8086:0x46a6::p030000")
        self.qubesd.exposed = [d for d in self.qubesd.exposed if d.port_id != "00_02.0"]
        os.unlink(self.dom0_files.path("sys/bus/pci/devices/0000:00:02.0/driver"))
        self.dom0_files.write("sys/bus/pci/devices/0000:03:00.0/drm/card2/card2-DP-1/status", "connected\n")
        self.setup("05:00.0")
        self.assertTrue(self.cmdline()[0].endswith('rd.qubes.hide_pci=05:00.0 module_blacklist=i915,xe"'))

    def test_the_drivers_of_every_kernel_that_grub_boots_are_kept_off(self):
        # i915 claims this Intel GPU in both kernels, and xe in the newer one
        # only; the modules of a kernel without its vmlinuz, which GRUB does
        # not boot, do not count
        self.dom0_files.pci("05:00.0", "0x8086", "0x030000", driver="i915", device="0x56a0")
        self.expose("0000:05:00.0", "0x8086:0x56a0::p030000")
        self.qubesd.exposed = [d for d in self.qubesd.exposed if d.port_id != "00_02.0"]
        os.unlink(self.dom0_files.path("sys/bus/pci/devices/0000:00:02.0/driver"))
        self.dom0_files.write("sys/bus/pci/devices/0000:03:00.0/drm/card2/card2-DP-1/status", "connected\n")
        claims = {KERNELS[0]: ["i915"], KERNELS[1]: ["i915", "xe"], "6.11.4-1.qubes.fc41.x86_64": ["ast"]}
        for kernel, drivers in claims.items():
            aliases = "".join(f"alias pci:v00008086d000056A0sv*sd*bc*sc*i* {d}\n" for d in drivers)
            self.dom0_files.write(f"lib/modules/{kernel}/modules.alias", MODULE_ALIASES + aliases)
            self.dom0_files.write(f"lib/modules/{kernel}/modules.builtin.modinfo", BUILTIN_MODINFO)
        self.setup("05:00.0")
        self.assertTrue(self.cmdline()[0].endswith('rd.qubes.hide_pci=05:00.0 module_blacklist=i915,xe"'))

    def test_a_driver_built_into_a_kernel_that_grub_boots_is_refused(self):
        modinfo = BUILTIN_MODINFO + "amdgpu.alias=pci:v00001002d000073BFsv*sd*bc*sc*i*\0"
        self.dom0_files.write(f"lib/modules/{KERNELS[1]}/modules.builtin.modinfo", modinfo)
        with self.assertRaisesRegex(ValueError, rf"amdgpu \({KERNELS[1]}\) built in"):
            self.setup()
        self.assertEqual(self.dom0_files.changes(), [])

    def test_a_kernel_whose_drivers_cannot_be_told_is_refused(self):
        cases = {
            "aliases": (
                [f"lib/modules/{KERNELS[1]}/modules.alias"],
                f"Cannot tell which drivers dom0's kernel {KERNELS[1]} has for the GPU",
            ),
            "built-in": (
                [f"lib/modules/{KERNELS[1]}/modules.builtin.modinfo"],
                f"Cannot tell which drivers are built into dom0's kernel {KERNELS[1]}",
            ),
            "no-kernel": (
                [f"boot/vmlinuz-{kernel}" for kernel in KERNELS],
                "no /lib/modules/<version> has a /boot/vmlinuz-<version>",
            ),
        }
        for case, (paths, message) in cases.items():
            with self.subTest(case=case):
                self.setUp()
                for path in paths:
                    os.unlink(self.dom0_files.path(path))
                with self.assertRaisesRegex(ValueError, message):
                    self.setup()
                self.assertEqual(self.dom0_files.changes(), [])

    def test_only_a_display_that_shows_something_is_left_for_dom0(self):
        intel = "sys/bus/pci/devices/0000:00:02.0"
        cases = {
            "pciback": lambda: self.dom0_files.bind("00:02.0", "pciback"),
            "unbound": lambda: os.unlink(self.dom0_files.path(f"{intel}/driver")),
            "no-drm": lambda: shutil.rmtree(self.dom0_files.path(f"{intel}/drm")),
            "no-connector": lambda: shutil.rmtree(self.dom0_files.path(f"{intel}/drm/card1/card1-DP-1")),
            "disconnected": lambda: self.dom0_files.write(f"{intel}/drm/card1/card1-DP-1/status", "disconnected\n"),
            "hidden": lambda: self.dom0_files.write(
                "etc/default/grub", GRUB_DEFAULTS.replace(" rhgb", " rd.qubes.hide_pci=00:02.0 rhgb")
            ),
            **{
                f"pciback-{case}": lambda value=value: self.dom0_files.write(
                    "etc/default/grub", GRUB_DEFAULTS.replace(" rhgb", f" {value} rhgb")
                )
                for case, value in PCIBACK_HIDING.items()
            },
            "not-listed": lambda: self.qubesd.exposed.pop(0),
        }
        for case, change in cases.items():
            with self.subTest(case=case):
                self.setUp()
                change()
                with self.assertRaisesRegex(ValueError, "would keep no display controller with a display connected"):
                    self.setup()
                self.assertEqual(self.dom0_files.changes(), [])
                self.setup(force=True)
                self.assertEqual(self.qubesd.of("sys-gpu"), [("03_00.0", AMD_GPU, "required")])

    def test_a_hide_list_of_xen_pciback_that_spares_dom0s_display_leaves_it(self):
        spared = (
            "xen-pciback.hide=(00:1f.3)",
            "xen-pciback.hide=(0001:00:02.0)",
            "xen-pciback.hide=(00:03.*)",
            "xen_pciback.hide=(01:*.*)",
            "xen-pciback.hide=(00:02.0) xen_pciback.hide=(01:00.0)",
            "xen-pciback.hide=(ffff:ff:1f.7)",
            "xen-pciback.hide=",
        )
        for value in spared:
            with self.subTest(value=value):
                self.setUp()
                self.dom0_files.write("etc/default/grub", GRUB_DEFAULTS.replace(" rhgb", f" {value} rhgb"))
                self.assertEqual(self.setup(), backend.SETUP_REBOOT)
                self.assertIn(value, self.cmdline()[0])

    def test_a_hide_list_that_xen_pciback_cannot_read_is_refused(self):
        for value in ("00:02.0", "(00:02)", "(00:02.0", "(00:02.0)x"):
            with self.subTest(value=value):
                self.setUp()
                self.dom0_files.write(
                    "etc/default/grub", GRUB_DEFAULTS.replace(" rhgb", f" xen-pciback.hide={value} rhgb")
                )
                with self.assertRaisesRegex(ValueError, "which xen-pciback cannot read"):
                    self.setup(force=True)
                self.assertEqual(self.dom0_files.changes(), [])

    def test_a_hide_list_that_xen_pciback_cannot_read_is_refused_on_any_host(self):
        # dom0 keeps no other display controller bound to a driver, so none
        # is checked against the list
        hosts = {
            "pciback": lambda: self.dom0_files.bind("00:02.0", "pciback"),
            "unbound": lambda: os.unlink(self.dom0_files.path("sys/bus/pci/devices/0000:00:02.0/driver")),
        }
        for host, change in hosts.items():
            for value in ("00:02.0", "(00:02)", "(00:20.0)"):
                with self.subTest(host=host, value=value):
                    self.setUp()
                    change()
                    self.dom0_files.write(
                        "etc/default/grub", GRUB_DEFAULTS.replace(" rhgb", f" xen-pciback.hide={value} rhgb")
                    )
                    with self.assertRaisesRegex(ValueError, "which xen-pciback cannot read"):
                        self.setup(force=True)
                    self.assertEqual(self.dom0_files.changes(), [])

    def test_a_hide_list_with_a_field_out_of_range_is_refused(self):
        # pcistub_device_id_add() refuses each, and xen-pciback does not load
        for value in ("(10000:00:1f.3)", "(100:00.0)", "(00:20.0)", "(00:1f.8)", "(01:00.10)"):
            with self.subTest(value=value):
                self.setUp()
                self.dom0_files.write(
                    "etc/default/grub", GRUB_DEFAULTS.replace(" rhgb", f" xen-pciback.hide={value} rhgb")
                )
                with self.assertRaisesRegex(ValueError, "which xen-pciback cannot read"):
                    self.setup(force=True)
                self.assertEqual(self.dom0_files.changes(), [])

    def test_a_headless_spare_is_not_dom0s_display(self):
        # dom0 shows its display on the AMD GPU only; the NVIDIA one drives a
        # DRM device without any connector
        self.dom0_files.write("sys/bus/pci/devices/0000:03:00.0/drm/card2/card2-DP-1/status", "connected\n")
        self.qubesd.exposed = [d for d in self.qubesd.exposed if d.port_id != "00_02.0"]
        self.dom0_files.pci("05:00.0", "0x10de", "0x030200", driver="nouveau", boot_vga=None, device="0x1eb8", outputs=[])
        self.expose("0000:05:00.0", "0x10de:0x1eb8::p030200")
        with self.assertRaisesRegex(ValueError, "would keep no display controller with a display connected"):
            self.setup()
        self.assertEqual(self.dom0_files.changes(), [])

    def test_the_display_checks_hold_for_each_kernel_line_as_it_boots(self):
        # GRUB_CMDLINE_LINUX_DEFAULT comes later on each line, and its
        # parameters count instead
        cases = {
            "hides-dom0s-display": (" rd.qubes.hide_pci=03:00.0,00:02.0", "would keep no display controller"),
            "keeps-its-driver-off": (" module_blacklist=i915,amdgpu", "00:02.0 uses i915"),
            "loads-the-gpus-driver": (" module_blacklist=nouveau", "module_blacklist lacks amdgpu"),
            "unhides-the-gpu": (" rd.qubes.hide_pci=00:14.0", "rd.qubes.hide_pci does not hide 03:00.0"),
        }
        for case, (tail, message) in cases.items():
            with self.subTest(case=case):
                self.setUp()
                vm = self.suitable()
                before = self.dom0_files.snapshot()
                self.dom0_files.line_tail = tail
                with self.assertRaisesRegex(RuntimeError, f"must not boot with: kernel line 1: .*{message}"):
                    self.setup()
                self.assertEqual(self.files_without_the_defaults_backup(), before)
                self.assertEqual(self.dom0_files.leftovers(), [])
                self.assertEqual(self.vm_state(), ([], {}))
                self.assertEqual(dict(vm.features), {})

    def test_a_kernel_line_kept_from_before_is_checked_too(self):
        # GRUB_CMDLINE_LINUX has the parameters already, but grub.cfg, edited
        # by hand, hides dom0's display too: the display check fails for it,
        # so the run has grub.cfg written anew from the defaults
        self.dom0_files.write("etc/default/grub", GRUB_DEFAULTS.replace(CMDLINE, HIDDEN))
        self.dom0_files.mkconfig(self.dom0_files.path("boot/grub2/grub.cfg"))
        config = self.dom0_files.read("boot/grub2/grub.cfg").replace("hide_pci=03:00.0 ", "hide_pci=03:00.0,00:02.0 ")
        self.dom0_files.write("boot/grub2/grub.cfg", config)
        self.setup()
        self.assertIn("grub2-mkconfig", [c[1] for c in self.dom0_files.changes() if c[0] == "sudo"])
        self.assertTrue(all("hide_pci=03:00.0 module_blacklist=amdgpu" in line for line in self.kernel_lines()))
        # A configuration that is fit to boot stays as it is
        self.output.clear()
        calls = len(self.dom0_files.calls)
        self.setup()
        self.assertFalse(any(c[1:2] == ["grub2-mkconfig"] for c in self.dom0_files.calls[calls:]))
        self.assertIn("every kernel line of", "\n".join(self.output))

    def test_a_display_hidden_in_another_form_is_not_left_for_dom0(self):
        for entry in ("00_02.0", "0000:00:02.0", "0000_00_02.0"):
            with self.subTest(entry=entry):
                self.setUp()
                self.dom0_files.write("etc/default/grub", GRUB_DEFAULTS.replace(" rhgb", f" rd.qubes.hide_pci={entry} rhgb"))
                with self.assertRaisesRegex(ValueError, "would keep no display controller"):
                    self.setup()
                self.assertEqual(self.dom0_files.changes(), [])

    def bridged_display(self):
        """dom0's display behind the bridge 00:1c.0, whose secondary bus is 5:
        its port path 00_1c.0-00_00.0 is 0000:05:00.0"""
        self.qubesd.exposed = [d for d in self.qubesd.exposed if d.port_id != "00_02.0"]
        self.dom0_files.bridge("00:1c.0", 5)
        self.dom0_files.pci("05:00.0", "0x8086", "0x030000", driver="i915", device="0x9bc5", outputs=["connected"])
        self.expose("0000:05:00.0", INTEL_GPU, port="00_1c.0-00_00.0")

    def test_a_display_hidden_by_its_port_path_behind_a_bridge_is_not_left(self):
        self.bridged_display()
        self.setup(dry_run=True)
        self.dom0_files.write("etc/default/grub", GRUB_DEFAULTS.replace(" rhgb", " rd.qubes.hide_pci=00_1c.0-00_00.0 rhgb"))
        with self.assertRaisesRegex(ValueError, "would keep no display controller"):
            self.setup()
        self.assertEqual(self.dom0_files.changes(), [])

    def test_the_gpu_hidden_in_another_form_is_hidden_already(self):
        for entry in ("03_00.0", "0000:03:00.0"):
            with self.subTest(entry=entry):
                self.setUp()
                defaults = GRUB_DEFAULTS.replace(' quiet"', f' quiet rd.qubes.hide_pci={entry} module_blacklist=amdgpu"')
                self.dom0_files.write("etc/default/grub", defaults)
                self.dom0_files.mkconfig(self.dom0_files.path("boot/grub2/grub.cfg"))
                self.setup()
                self.assertEqual(self.dom0_files.read("etc/default/grub"), defaults)
                self.assertNotIn(["sudo", "grub2-mkconfig"], [c[:2] for c in self.dom0_files.changes()])

    def test_an_entry_that_dom0s_initramfs_cannot_resolve_is_refused(self):
        # the last one: no bridge at 00:1d.0
        for entry in ("03:00", "zz:00.0", "00_1d.0-00_00.0"):
            with self.subTest(entry=entry):
                self.setUp()
                self.dom0_files.write("etc/default/grub", GRUB_DEFAULTS.replace(" rhgb", f" rd.qubes.hide_pci={entry} rhgb"))
                with self.assertRaisesRegex(ValueError, "cannot resolve"):
                    self.setup()
                self.assertEqual(self.dom0_files.changes(), [])

    def test_a_driver_that_dom0s_display_uses_is_refused_even_forced(self):
        self.dom0_files.pci("05:00.0", "0x1002", "0x030000", driver="amdgpu", boot_vga="0", device="0x7480", outputs=["connected"])
        self.expose("0000:05:00.0", "0x1002:0x7480::p030000")
        for force in (False, True):
            with self.subTest(force=force):
                with self.assertRaisesRegex(ValueError, "05:00.0 uses amdgpu, which dom0 would no longer load"):
                    self.setup(force=force)
        self.assertEqual(self.dom0_files.changes(), [])

    def test_unsuitable_existing_qube_is_refused(self):
        cases = {
            "pvh": ({"virt_mode": "pvh"}, {}, "virt_mode is pvh"),
            "balanced": ({"maxmem": 4000}, {}, "maxmem is 4000"),
            "netvm": ({"netvm": FakeVM("sys-firewall", "dddddddd-0000-4000-8000-000000000001")}, {}, "netvm is sys-firewall"),
            "disposable": ({"klass": "DispVM"}, {}, "DispVM"),
            "dvm-template": ({"template_for_dispvms": True}, {}, "disposable template"),
            "template": ({"klass": "TemplateVM"}, {}, "TemplateVM"),
            "netvm-provider": ({"provides_network": True}, {}, "provides network"),
            "virtio-gpu": ({}, {"virtio-gpu": "native:cccccccc-0000-4000-8000-000000000001"}, r"asks for a virtio GPU .*\(virtio-gpu\)"),
            "video-decode": ({}, {"video-decode": "x"}, r"\(video-decode\)"),
        }
        for case, (attrs, features, message) in cases.items():
            with self.subTest(case=case):
                self.setUp()
                vm = self.suitable(features=features, **attrs)
                with self.assertRaisesRegex(ValueError, message):
                    self.setup(set_default=True)
                self.assertEqual(dict(vm.features), features)
                self.assertEqual(self.qubesd.changes, [])
                self.assertEqual(self.dom0_files.changes(), [])
                self.assertNotIn("gpu-backend-domain", self.dom0.features)

    def test_an_existing_qube_of_another_template_is_refused(self):
        self.suitable()
        with self.assertRaisesRegex(ValueError, "its template is fedora-44-xfce, not fedora-44-minimal"):
            self.setup(template="fedora-44-minimal")
        self.assertEqual(self.dom0_files.changes(), [])
        self.assertEqual(self.cmdline(), [CMDLINE])

    def test_suitable_existing_qube_is_reused(self):
        vm = self.suitable(name="gpu-dd", klass="StandaloneVM", template=None)
        self.setup(name="gpu-dd")
        self.assertNotIn("qvm-create", [cmd[0] for cmd in self.dom0_files.changes()])
        self.assertEqual(self.qubesd.of("gpu-dd"), [("03_00.0", AMD_GPU, "required")])
        self.assertEqual(vm.features, {})
        self.assertIn("install qubes-virtgpu-driver-domain in gpu-dd,", self.output[-2])

    def test_a_standalone_driver_domain_announces_the_service_itself(self):
        vm = self.suitable(name="gpu-dd", klass="StandaloneVM", template=None)
        self.setup(name="gpu-dd")
        self.reboot()
        with self.assertRaisesRegex(ValueError, "gpu-dd announces no qubes.VirtGPUControl"):
            self.setup(name="gpu-dd", set_default=True)
        vm.features[DRIVER_DOMAIN_RPC] = "1"
        self.setup(name="gpu-dd", set_default=True)
        self.assertEqual(self.dom0.features["gpu-backend-domain"], "gpu-dd")

    def test_a_running_qube_needs_its_gpu_attached_live(self):
        vm = self.suitable(_running=True)
        with self.assertRaisesRegex(ValueError, "runs without 03:00.0 attached"):
            self.setup()
        self.qubesd.assign(vm, "03_00.0", AMD_GPU)
        with self.assertRaisesRegex(ValueError, "runs without 03:00.0 attached"):
            self.setup()
        self.assertEqual(self.dom0_files.changes(), [])
        self.qubesd.assign(vm, "03_00.0", AMD_GPU, store=self.qubesd.attached)
        self.setup()
        self.assertEqual(self.qubesd.changes, [])

    def test_a_wildcard_assignment_of_the_gpu_is_refused_before_any_change(self):
        vm = self.suitable()
        self.qubesd.assign(vm, "03_00.0", "*")
        before = self.dom0_files.snapshot()
        with self.assertRaisesRegex(ValueError, r"keep sys-gpu from holding 03:00\.0 alone: sys-gpu has dom0:03_00\.0:\* \(required\)"):
            self.setup()
        self.assertEqual(self.dom0_files.snapshot(), before)
        self.assertEqual(self.dom0_files.changes(), [])
        self.assertEqual(self.qubesd.changes, [])

    def test_an_assignment_of_a_replaced_gpu_at_the_port_is_refused(self):
        vm = self.suitable()
        # the GPU that the port held before
        self.qubesd.assign(vm, "03_00.0", "0x1002:0x7480::p030000")
        with self.assertRaisesRegex(ValueError, r"sys-gpu has dom0:03_00\.0:0x1002:0x7480::p030000"):
            self.setup()
        self.assertEqual(self.qubesd.changes, [])
        self.assertEqual(self.dom0_files.changes(), [])

    def test_the_gpu_assigned_or_attached_to_another_qube_is_refused(self):
        for store in ("assigned", "attached"):
            with self.subTest(store=store):
                self.setUp()
                other = FakeVM("sys-usb", "eeeeeeee-0000-4000-8000-000000000001", virt_mode="hvm", template=self.xfce, running=True)
                self.app.add(other)
                self.qubesd.assign(other, "03_00.0", AMD_GPU, mode="auto-attach", store=getattr(self.qubesd, store))
                with self.assertRaisesRegex(ValueError, r"sys-usb has dom0:03_00\.0:0x1002:0x73bf::p030000"):
                    self.setup()
                self.assertNotIn("sys-gpu", self.app.domains)
                self.assertEqual(self.dom0_files.changes(), [])

    def test_an_assignment_that_relaxes_how_xen_guards_the_gpu_is_refused(self):
        for option in ("permissive", "no-strict-reset"):
            for store in ("assigned", "attached"):
                with self.subTest(option=option, store=store):
                    self.setUp()
                    vm = self.suitable(_running=store == "attached")
                    self.qubesd.assign(vm, "03_00.0", AMD_GPU, options={option: "True"}, store=getattr(self.qubesd, store))
                    if store == "attached":
                        self.qubesd.assign(vm, "03_00.0", AMD_GPU)
                    with self.assertRaisesRegex(ValueError, rf"sys-gpu has dom0:03_00\.0:0x1002:0x73bf::p030000 \(\S+\) with {option}"):
                        self.setup()
                    self.assertEqual(self.qubesd.changes, [])
                    self.assertEqual(self.dom0_files.changes(), [])

    def test_the_driver_domain_may_hold_no_other_gpu(self):
        for store in ("assigned", "attached"):
            with self.subTest(store=store):
                self.setUp()
                vm = self.suitable(_running=store == "attached")
                if store == "attached":
                    self.qubesd.assign(vm, "03_00.0", AMD_GPU)
                    self.qubesd.assign(vm, "03_00.0", AMD_GPU, store=self.qubesd.attached)
                self.qubesd.assign(vm, "00_02.0", INTEL_GPU, store=getattr(self.qubesd, store))
                with self.assertRaisesRegex(ValueError, r"sys-gpu has dom0:00_02\.0:0x8086:0x9bc5::p030000 \(\S+\), another GPU"):
                    self.setup()
                self.assertEqual(self.qubesd.changes, [])
        # A device of the GPU that is no GPU, its audio function, may go along
        self.setUp()
        vm = self.suitable()
        self.qubesd.assign(vm, "03_00.1", "0x1002:0xab28::p040300")
        self.setup()
        self.assertEqual(self.qubesd.of("sys-gpu")[0], ("03_00.0", AMD_GPU, "required"))

    def test_the_identity_that_was_checked_is_assigned(self):
        # Another device shows up at the GPU's port once the checks ran
        def replace(cmd):
            self.qubesd.exposed = [d for d in self.qubesd.exposed if d.port_id != "03_00.0"]
            self.expose("0000:03:00.0", "0x1002:0x7480::p030000")

        self.dom0_files.hooks["qvm-create"] = replace
        self.setup()
        self.assertEqual(self.qubesd.of("sys-gpu"), [("03_00.0", AMD_GPU, "required")])

    def test_an_assignment_whose_check_fails_is_removed(self):
        def failing_query(count):
            seen = []

            def fail_when(name, method):
                if name == "sys-gpu" and method.endswith("Assigned") and any(c[1] == "Assign" for c in self.qubesd.changes):
                    seen.append(method)
                    return len(seen) <= count
                return False

            return fail_when

        # The query after the assignment fails once: the removal is confirmed
        self.qubesd.fail_when = failing_query(1)
        with self.assertRaises(qubes_exc.QubesException):
            self.setup()
        self.assertEqual(self.qubesd.of("sys-gpu"), [])
        self.assertIn("setup-sys-gpu: removed the assignment of dom0:03_00.0 from sys-gpu", self.output)
        # Every query fails: the removal is not claimed
        self.setUp()
        self.qubesd.fail_when = failing_query(99)
        with self.assertRaises(qubes_exc.QubesException):
            self.setup()
        self.assertFalse(any("removed the assignment" in line for line in self.output))
        self.assertTrue(any(line.startswith("setup-sys-gpu: could not undo the assignment of dom0:03_00.0 to sys-gpu") for line in self.output))

    def test_a_gpu_assigned_elsewhere_meanwhile_is_given_up(self):
        # Another qube gets the GPU while this run assigns it: the readback
        # after the assignment sees that, and the run takes its own back
        other = FakeVM("sys-usb", "eeeeeeee-0000-4000-8000-000000000001", virt_mode="hvm", template=self.xfce)
        self.app.add(other)

        def meanwhile(name, method):
            if name == "sys-gpu" and method.endswith(".Assign") and not self.qubesd.assigned.get("sys-usb"):
                self.qubesd.assign(other, "03_00.0", AMD_GPU)
            return False

        self.qubesd.fail_when = meanwhile
        with self.assertRaisesRegex(RuntimeError, r"sys-gpu does not hold dom0:03_00\.0 .* after its assignment: sys-usb has dom0:03_00\.0"):
            self.setup()
        self.assertEqual(self.qubesd.of("sys-gpu"), [])
        self.assertIn("setup-sys-gpu: removed the assignment of dom0:03_00.0 from sys-gpu", self.output)

    def test_rerun_changes_nothing(self):
        self.prepared()
        self.setup()
        vm = self.app.domains["sys-gpu"]
        vm._running = True
        self.qubesd.attached["sys-gpu"] = list(self.qubesd.assigned["sys-gpu"])
        before = self.dom0_files.snapshot()
        calls = len(self.dom0_files.calls)
        self.qubesd.changes.clear()
        self.output.clear()
        self.assertEqual(self.setup(), backend.SETUP_DONE)
        self.assertEqual(self.dom0_files.snapshot(), before)
        rerun = self.dom0_files.calls[calls:]
        self.assertEqual([c for c in rerun if not any(c[: len(r)] == r for r in READS)], [])
        self.assertEqual(self.qubesd.changes, [])
        self.assertEqual(len([line for line in self.output if "done already" in line]), 4)
        self.assertFalse(any("step " in line for line in self.output))

    def test_a_gpu_that_pciback_holds_before_dom0_boots_hiding_it_needs_the_reboot(self):
        # Given to pciback by hand, on a boot without the parameters
        self.dom0_files.bind("03:00.0", "pciback")
        self.assertEqual(self.setup(), backend.SETUP_REBOOT)
        self.assertEqual(self.cmdline(), [HIDDEN])
        self.assertNotIn("gpu-driver-domain", self.app.domains["sys-gpu"].features)

    def test_a_boot_that_did_not_give_the_gpu_away_as_prepared_needs_another_reboot(self):
        # Booted from a kernel line edited at GRUB's prompt, with pciback
        # holding the GPU: GRUB's files need no change
        cases = {
            "drivers-not-kept-off": (" module_blacklist=amdgpu", ""),
            "gpu-not-hidden": (" rd.qubes.hide_pci=03:00.0", " xen-pciback.hide=(03:00.0)"),
        }
        for case, (booted, edited) in cases.items():
            with self.subTest(case=case):
                self.setUp()
                vm = self.prepared()
                cmdline = self.dom0_files.read("proc/cmdline")
                self.assertIn(booted, cmdline)
                self.dom0_files.write("proc/cmdline", cmdline.replace(booted, edited))
                before = self.dom0_files.snapshot()
                self.assertEqual(self.setup(), backend.SETUP_REBOOT)
                self.assertEqual(self.dom0_files.snapshot(), before)
                self.assertNotIn("gpu-driver-domain", vm.features)

    def test_a_second_run_that_must_change_a_file_needs_another_reboot(self):
        cases = {
            "defaults": ("etc/default/grub", lambda text: GRUB_DEFAULTS),
            "grub.cfg": (
                "boot/grub2/grub.cfg",
                lambda text: text.replace(" rd.qubes.hide_pci=03:00.0 module_blacklist=amdgpu", ""),
            ),
        }
        for case, (path, edit) in cases.items():
            with self.subTest(case=case):
                self.setUp()
                vm = self.prepared()
                self.dom0_files.write(path, edit(self.dom0_files.read(path)))
                self.assertEqual(self.setup(), backend.SETUP_REBOOT)
                self.assertEqual(self.cmdline(), [HIDDEN])
                self.assertIn("module_blacklist=amdgpu", self.kernel_lines()[0])
                self.assertNotIn("gpu-driver-domain", vm.features)

    def test_a_boot_that_loaded_a_kept_off_module_anyway_is_refused(self):
        vm = self.prepared()
        self.dom0_files.write("proc/modules", LOADED_MODULES)
        before = self.dom0_files.snapshot()
        with self.assertRaisesRegex(ValueError, "module_blacklist listing amdgpu, but has amdgpu loaded"):
            self.setup()
        self.assertEqual(self.dom0_files.snapshot(), before)
        self.assertNotIn("gpu-driver-domain", vm.features)

    def test_the_qube_is_checked_again_from_new_lists_before_it_is_authorised(self):
        def another_qube():
            # made through qubesd meanwhile: not in the run's list of qubes
            other = FakeVM("sys-usb", "eeeeeeee-0000-4000-8000-000000000001", virt_mode="hvm", template=self.xfce)
            self.app.add(other)
            self.qubesd.assign(other, "03_00.0", AMD_GPU)

        def replaced():
            self.qubesd.exposed = [d for d in self.qubesd.exposed if d.port_id != "03_00.0"]
            self.expose("0000:03:00.0", "0x1002:0x7480::p030000")

        def detached():
            self.qubesd.attached["sys-gpu"] = []

        def unbound():
            self.dom0_files.bind("03:00.0", "amdgpu")

        cases = {
            "cached-list": (another_qube, "sys-usb has dom0:03_00.0"),
            "replaced": (replaced, r"dom0 has 0x1002:0x7480::p030000 at dom0:03_00.0 now, not 0x1002:0x73bf::p030000 at dom0:03_00.0 \(03:00.0\)"),
            "detached": (detached, "sys-gpu runs without 03:00.0 attached"),
            "unbound": (unbound, "pciback does not hold 03:00.0"),
            "netvm": (
                lambda: setattr(self.app.domains["sys-gpu"], "netvm", FakeVM("sys-firewall", "dddddddd-0000-4000-8000-000000000003")),
                "its netvm is sys-firewall",
            ),
        }
        for case, (change, message) in cases.items():
            with self.subTest(case=case):
                self.setUp()
                vm = self.prepared()
                vm._running = True
                self.qubesd.attached["sys-gpu"] = list(self.qubesd.assigned["sys-gpu"])
                self.xfce.features[DRIVER_DOMAIN_RPC] = "1"
                before = self.dom0_files.snapshot()

                # The change comes after the run's first checks, as it
                # prints the step that authorises sys-gpu
                def out(line, change=change):
                    self.output.append(line)
                    if ": step " in line and "set its gpu-driver-domain to 1" in line:
                        change()

                with self.assertRaisesRegex(RuntimeError, f"sys-gpu may not serve as a driver domain: .*{message}"):
                    self.setup(set_default=True, out=out)
                self.assertEqual(self.dom0_files.snapshot(), before)
                self.assertEqual(dict(vm.features), {})
                self.assertNotIn("gpu-backend-domain", self.dom0.features)
                self.assertEqual(self.qubesd.of("sys-gpu"), [("03_00.0", AMD_GPU, "required")])

    def test_the_default_is_checked_again_just_before_it_is_published(self):
        def another_qube():
            other = FakeVM("sys-usb", "eeeeeeee-0000-4000-8000-000000000001", virt_mode="hvm", template=self.xfce)
            self.app.add(other)
            self.qubesd.assign(other, "03_00.0", AMD_GPU)

        cases = {
            "another-qube": (another_qube, "sys-usb has dom0:03_00.0"),
            "unannounced": (lambda: self.xfce.features.pop(DRIVER_DOMAIN_RPC), "sys-gpu announces no qubes.VirtGPUControl"),
        }
        for case, (change, message) in cases.items():
            with self.subTest(case=case):
                self.setUp()
                vm = self.prepared()
                self.xfce.features[DRIVER_DOMAIN_RPC] = "1"
                before = self.dom0_files.snapshot()
                real = FakeFeatures.__setitem__

                # The change comes once sys-gpu is authorised, after the check before that
                def authorised(features, key, value, change=change):
                    real(features, key, value)
                    if key == "gpu-driver-domain":
                        change()

                with mock.patch.object(FakeFeatures, "__setitem__", authorised):
                    with self.assertRaisesRegex(RuntimeError, f"dom0's gpu-backend-domain stays unset: .*{message}"):
                        self.setup(set_default=True)
                # Everything is put back: the authorisation
                self.assertEqual(self.dom0_files.snapshot(), before)
                self.assertEqual(dict(vm.features), {})
                self.assertNotIn("gpu-backend-domain", self.dom0.features)

    def test_a_failed_publication_puts_the_features_back_as_they_were(self):
        for earlier in (None, "0"):
            with self.subTest(earlier=earlier):
                self.setUp()
                vm = self.prepared()
                if earlier is not None:
                    vm.features["gpu-driver-domain"] = earlier
                self.xfce.features[DRIVER_DOMAIN_RPC] = "1"
                real = type(self.dom0.features).__setitem__

                def refuse(features, key, value):
                    if key == "gpu-backend-domain":
                        raise qubes_exc.QubesException("qubesd refused it")
                    real(features, key, value)

                with mock.patch.object(type(self.dom0.features), "__setitem__", refuse):
                    with self.assertRaises(qubes_exc.QubesException):
                        self.setup(set_default=True)
                self.assertEqual(vm.features.get("gpu-driver-domain"), earlier)
                self.assertNotIn("gpu-backend-domain", self.dom0.features)
                self.assertTrue(any("undoing what this run changed" in line for line in self.output))

    def test_a_failed_change_puts_dom0s_files_and_the_qube_back(self):
        failures = {
            "grub2-mkconfig": {"fail": {"grub2-mkconfig"}},
            "unfit-configuration": {"mkconfig_drops": True},
            "rename": {"fail_when": lambda cmd: cmd[:2] == ["sudo", "mv"] and ".grub.cfg.qubes-virtgpu-new." in cmd[-2]},
        }
        for case, injected in failures.items():
            with self.subTest(case=case):
                self.setUp()
                vm = self.suitable()
                self.dom0_files.write("etc/default/grub", GRUB_DEFAULTS, mode=0o600)
                before = self.dom0_files.snapshot()
                for attr, value in injected.items():
                    setattr(self.dom0_files, attr, value)
                with self.assertRaises((subprocess.CalledProcessError, RuntimeError)):
                    self.setup()
                self.assertEqual(self.dom0_files.snapshot(), before)
                self.assertEqual(self.dom0_files.leftovers(), [])
                self.assertEqual(self.vm_state(), ([], {}))
                self.assertEqual(dict(vm.features), {})
                self.assertTrue(any("undoing what this run changed" in line for line in self.output))
                # Each backup was renamed back, which needs no room for a copy
                restores = [c[-1] for c in self.dom0_files.calls if c[:2] == ["sudo", "mv"] and ".qubes-virtgpu-backup." in c[-2]]
                self.assertIn(self.dom0_files.path("etc/default/grub"), restores)
                self.assertFalse(any(c[:2] == ["sudo", "cp"] and ".qubes-virtgpu-backup." in c[-2] for c in self.dom0_files.calls))
        # A refused assignment
        self.setUp()
        before = self.dom0_files.snapshot()
        self.qubesd.fail_when = lambda name, method: method.endswith(".Assign")
        with self.assertRaises(qubes_exc.QubesException):
            self.setup()
        self.assertEqual(self.dom0_files.snapshot(), before)

    def test_a_qube_that_a_failed_run_created_stays_without_the_gpu(self):
        self.dom0_files.fail = {"grub2-mkconfig"}
        with self.assertRaises(subprocess.CalledProcessError):
            self.setup()
        self.assertEqual(self.vm_state(), ([], {}))
        self.assertTrue(any("which this run created, stays" in line for line in self.output))
        self.dom0_files.fail = set()
        self.setup()
        self.assertEqual(self.vm_state(), ([("03_00.0", AMD_GPU, "required")], {}))

    def test_a_failed_backup_leaves_the_original_as_it_was(self):
        self.dom0_files.write("etc/default/grub", GRUB_DEFAULTS, mode=0o600)
        before = self.dom0_files.snapshot()
        grub = self.dom0_files.path("etc/default/grub")
        # the first copy of /etc/default/grub fails; the clean-up after it does not
        self.dom0_files.fail_when = lambda cmd: cmd[:3] == ["sudo", "cp", "-p"] and cmd[-2] == grub
        with self.assertRaises((RuntimeError, subprocess.CalledProcessError)) as failed:
            self.setup()
        self.assertEqual(self.dom0_files.read("etc/default/grub"), GRUB_DEFAULTS)
        self.assertEqual(self.dom0_files.snapshot(), before)
        self.assertEqual(self.vm_state(), ([], {}))
        self.assertIn("could not back up", str(failed.exception))

    def test_a_failed_probe_is_no_absence(self):
        before = self.dom0_files.read("boot/grub2/grub.cfg")
        # The probe of whether grub.cfg exists fails: its change fails, and
        # the undo must not take the file for a new one and remove it
        self.dom0_files.fail_when = lambda cmd: cmd[:2] == ["sudo", "find"] and cmd[2].endswith("boot/grub2")
        with self.assertRaisesRegex(RuntimeError, "could not list"):
            self.setup()
        self.assertEqual(self.dom0_files.read("boot/grub2/grub.cfg"), before)
        self.assertEqual(self.cmdline(), [CMDLINE])
        self.assertEqual(self.dom0_files.leftovers(), [])

    def test_a_config_without_kernel_lines_is_refused(self):
        vm = self.suitable()
        before = self.dom0_files.snapshot()
        # grub2-mkconfig found no kernel: a file without a kernel line boots
        # nothing, so it does not count as hiding the GPU
        def without_kernels(path):
            with open(path, "w", encoding="utf-8") as f:
                f.write("### BEGIN /etc/grub.d/20_linux_xen ###\n### END /etc/grub.d/20_linux_xen ###\n")
        self.dom0_files.mkconfig = without_kernels
        with self.assertRaisesRegex(RuntimeError, "it has no kernel line"):
            self.setup()
        self.assertEqual(self.dom0_files.snapshot(), before)
        self.assertEqual(self.dom0_files.leftovers(), [])
        self.assertEqual(self.vm_state(), ([], {}))
        self.assertEqual(dict(vm.features), {})

    def test_a_parameter_outside_the_kernel_lines_does_not_count(self):
        self.dom0_files.write("etc/default/grub", GRUB_DEFAULTS.replace(CMDLINE, HIDDEN))
        with open(self.dom0_files.path("boot/grub2/grub.cfg"), "a", encoding="utf-8") as f:
            f.write("# rd.qubes.hide_pci=03:00.0 module_blacklist=amdgpu\n")
        self.setup()
        self.assertTrue(any(c[1:2] == ["grub2-mkconfig"] for c in self.dom0_files.calls))
        self.assertTrue(all(line.endswith("rd.qubes.hide_pci=03:00.0 module_blacklist=amdgpu") for line in self.kernel_lines()))

    def test_existing_parameters_get_the_gpu_and_its_drivers(self):
        defaults = GRUB_DEFAULTS.replace(" rhgb", " rd.qubes.hide_pci=00:14.0 module_blacklist=floppy rhgb")
        self.dom0_files.write("etc/default/grub", defaults)
        self.setup()
        self.assertEqual(
            self.cmdline(),
            [
                'GRUB_CMDLINE_LINUX="rd.luks.uuid=luks-1234 rd.lvm.lv=qubes_dom0/root '
                'plymouth.ignore-serial-consoles rd.qubes.hide_pci=00:14.0,03:00.0 '
                'module_blacklist=floppy,amdgpu rhgb quiet"'
            ],
        )

    def test_a_kernel_command_line_it_cannot_edit_is_refused(self):
        for line in (
            'GRUB_CMDLINE_LINUX="rd.qubes.hide_pci=00:14.0 rd.qubes.hide_pci=00:1f.0"',
            'GRUB_CMDLINE_LINUX="module_blacklist=floppy module_blacklist=pcspkr"',
            'GRUB_CMDLINE_LINUX="$GRUB_CMDLINE_LINUX rhgb"',
            "GRUB_CMDLINE_LINUX=rhgb",
            "",
        ):
            with self.subTest(line=line):
                self.setUp()
                self.dom0_files.write("etc/default/grub", "GRUB_TIMEOUT=5\n" + line + "\n")
                with self.assertRaisesRegex(ValueError, "by hand"):
                    self.setup()
                self.assertEqual(self.dom0_files.changes(), [])
                self.assertNotIn("sys-gpu", self.app.domains)

    def mkconfigs(self):
        """The files that grub2-mkconfig's output replaced"""
        return [cmd[-1] for cmd in self.dom0_files.changes() if cmd[:2] == ["sudo", "mv"] and ".qubes-virtgpu-new." in cmd[-2] and cmd[-1].endswith("grub.cfg")]

    def test_the_efi_stub_of_the_installer_is_kept(self):
        self.dom0_files.efi()
        self.setup()
        self.assertEqual(self.mkconfigs(), [self.dom0_files.path("boot/grub2/grub.cfg")])
        self.assertEqual(self.dom0_files.read("boot/efi/EFI/qubes/grub.cfg"), EFI_STUB)

    def test_a_whole_efi_configuration_is_regenerated_too(self):
        self.dom0_files.efi(config="menuentry 'Qubes' {\n}\n")
        self.setup()
        self.assertEqual(
            self.mkconfigs(),
            [self.dom0_files.path("boot/grub2/grub.cfg"), self.dom0_files.path("boot/efi/EFI/qubes/grub.cfg")],
        )
        self.assertEqual(stat.S_IMODE(os.stat(self.dom0_files.path("boot/efi/EFI/qubes/grub.cfg")).st_mode), 0o700)
        self.assertTrue(all(line.endswith("module_blacklist=amdgpu") for line in self.kernel_lines("boot/efi/EFI/qubes/grub.cfg")))

    def test_an_efi_layout_it_does_not_know_is_refused_first(self):
        cases = {
            "missing": (None, ("/boot", BOOT_UUID), "is missing"),
            "empty": ("", ("/boot", BOOT_UUID), "neither the stub"),
            "comment-only": ("# nothing\n", ("/boot", BOOT_UUID), "neither the stub"),
            "other-file-system": (EFI_STUB, ("/boot", "0000aaaa-0000-0000-0000-000000000000"), "not boot/grub2/grub.cfg"),
            "other-prefix": (EFI_STUB.replace(")/grub2", ")/boot/grub2"), ("/boot", BOOT_UUID), "not boot/grub2/grub.cfg"),
            "other-target": (EFI_STUB.replace("$prefix/grub.cfg", "$prefix/other.cfg"), ("/boot", BOOT_UUID), "neither the stub"),
        }
        for case, (config, mount, message) in cases.items():
            with self.subTest(case=case):
                self.setUp()
                self.dom0_files.efi(config=config)
                self.dom0_files.boot_mount = mount
                with self.assertRaisesRegex(ValueError, message):
                    self.setup()
                self.assertEqual(self.dom0_files.changes(), [])
                self.assertNotIn("sys-gpu", self.app.domains)

    def test_a_stub_of_a_boot_in_the_root_file_system_is_kept(self):
        self.dom0_files.efi(config=EFI_STUB.replace(")/grub2", ")/boot/grub2"))
        self.dom0_files.boot_mount = ("/", BOOT_UUID)
        self.setup()
        self.assertEqual(self.mkconfigs(), [self.dom0_files.path("boot/grub2/grub.cfg")])

    def test_another_run_holding_the_lock_is_refused(self):
        fd = os.open(self.dom0_files.path(SETUP_LOCK), os.O_RDONLY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        with self.assertRaisesRegex(ValueError, "Another qubes-virtgpu-ctl setup-sys-gpu runs"):
            self.setup()
        self.assertEqual(self.dom0_files.calls, [])

    @unittest.skipIf(os.geteuid() == 0, "root may open any file: run the tests as a user, as dom0 runs the tool")
    def test_a_lock_file_that_it_may_only_read_is_enough(self):
        # as when root made it through sudo, or another user of group qubes
        os.chmod(self.dom0_files.path(SETUP_LOCK), 0o444)
        self.setup()
        self.assertEqual(self.qubesd.of("sys-gpu"), [("03_00.0", AMD_GPU, "required")])

    def test_a_defaults_file_changed_meanwhile_is_not_overwritten(self):
        def edit(cmd):
            self.dom0_files.write("etc/default/grub", GRUB_DEFAULTS + "GRUB_TIMEOUT=9\n")

        self.dom0_files.hooks["qvm-create"] = edit
        with self.assertRaisesRegex(RuntimeError, "changed while this ran"):
            self.setup()
        self.assertTrue(self.dom0_files.read("etc/default/grub").endswith("GRUB_TIMEOUT=9\n"))
        self.assertEqual(self.dom0_files.leftovers(), [])
        self.assertEqual(self.vm_state(), ([], {}))


def load_ctl():
    """bin/qubes-virtgpu-ctl, with a test double of qubesadmin"""
    qubesadmin = types.ModuleType("qubesadmin")
    exc = types.ModuleType("qubesadmin.exc")
    exc.QubesException = type("QubesException", (Exception,), {})
    qubesadmin.exc, qubesadmin.Qubes = exc, mock.Mock(return_value="app")
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "qubes-virtgpu-ctl")
    with mock.patch.dict(sys.modules, {"qubesadmin": qubesadmin, "qubesadmin.exc": exc}):
        loader = importlib.machinery.SourceFileLoader("qubes_virtgpu_ctl", path)
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(module)
    return module


class TestSetupSysGPUCommand(unittest.TestCase):
    def test_the_command_passes_its_options_to_the_backend(self):
        ctl = load_ctl()
        with mock.patch.object(backend, "setup_sys_gpu") as setup:
            code = ctl.main(["setup-sys-gpu", "03:00.0", "--name", "gpu-dd", "--template", "t", "--set-default", "--force", "--dry-run"])
            self.assertEqual(code, 0)
            setup.assert_called_once_with(
                "app", "03:00.0", name="gpu-dd", template="t", set_default=True, force=True, dry_run=True
            )
            setup.reset_mock()
            self.assertEqual(ctl.main(["setup-sys-gpu", "03:00.0"]), 0)
            setup.assert_called_once_with(
                "app", "03:00.0", name="sys-gpu", template=None, set_default=False, force=False, dry_run=False
            )

    def test_a_refusal_exits_1(self):
        ctl = load_ctl()
        stderr = io.StringIO()
        with mock.patch.object(backend, "setup_sys_gpu", side_effect=ValueError("no")), redirect_stderr(stderr):
            self.assertEqual(ctl.main(["setup-sys-gpu", "03:00.0"]), 1)
        self.assertEqual(stderr.getvalue(), "Error: no\n")


if __name__ == "__main__":
    unittest.main()
