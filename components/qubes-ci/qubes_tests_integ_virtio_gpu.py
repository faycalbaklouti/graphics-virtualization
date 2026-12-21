#
# The Qubes OS Project, https://www.qubes-os.org/
#
# Copyright (C) 2026  virtgpu-lab <virtgpu-lab-repo@users.noreply.github.com>
#
# This library is free software; you can redistribute it and/or
# modify it under the terms of the GNU Lesser General Public
# License as published by the Free Software Foundation; either
# version 2.1 of the License, or (at your option) any later version.
#
# This library is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
# Lesser General Public License for more details.
#
# You should have received a copy of the GNU Lesser General Public
# License along with this library; if not, see <https://www.gnu.org/licenses/>.
#

"""Integration tests of opt-in virtio-GPU qubes (Qubes issues 8554, 8968).

They run in dom0 of a test machine that has the virtio-GPU packages
(patched Xen, libvirt and qubes-core-dom0 with ``qubes.ext.virtio_gpu``),
the guest kernel of ``qubes-virtgpu-vm-kernel`` and the CI-only fake backend
``qubes-virtgpu-ci-llvmpipe``, whose server draws with dom0's llvmpipe. They
skip on any other machine.

The template of each test class must carry Mesa's virgl driver; the drawing
test also needs ``render-check`` (``qubes-virtgpu-test-tools``) there.
"""

import os
import subprocess
import sys

import lxml.etree

import qubes.tests
import qubes.vm.appvm
import qubes.vm.dispvm

CI_SERVER = "/usr/libexec/qubes-virtgpu-ci/qubes-virtgpu-host-ci-llvmpipe"
CI_MARKER = "/etc/qubes-virtgpu-ci/ci-machine"
VM_KERNELS = "/var/lib/qubes/vm-kernels"
RECORD_DIR = "/run/qubes-virtio-gpu"
SOCKET_DIR = "/run/qubes-virtgpu"
UNITS = (
    "qubes-virtgpu-xenstore@{}.service",
    "qubes-virtgpu-host@{}.service",
    "xen-vhost-frontend@{}.service",
)
#: The two pixels that render-check draws, red and green, as RGBA bytes
REFERENCE_RGBA = bytes.fromhex("ff0000ff00ff00ff")
GPU_PROBE = (
    "n=0; for d in /sys/bus/virtio/drivers/virtio_gpu/virtio*; do"
    ' [ -e "$d" ] && n=$((n + 1)); done; echo "virtio_gpu=$n";'
    " ls /dev/dri 2>/dev/null | grep -c '^renderD' || :"
)


def guest_kernel():
    """The guest kernel to boot the qubes with the GPU: the one named by
    QUBES_TEST_VIRTGPU_KERNEL, else the only installed *-virtgpu-guest
    kernel; None if there is none or more than one"""
    name = os.environ.get("QUBES_TEST_VIRTGPU_KERNEL")
    if name:
        return name if os.path.isdir(os.path.join(VM_KERNELS, name)) else None
    try:
        names = [n for n in os.listdir(VM_KERNELS) if n.endswith("-virtgpu-guest")]
    except FileNotFoundError:
        return None
    return names[0] if len(names) == 1 else None


def has_virtio_gpu(domain_xml):
    """Whether a libvirt domain XML has the template's virtio GPU"""
    xml = lxml.etree.fromstring(domain_xml.encode())
    return bool(xml.xpath("devices/video/model[@type='virtio'][@blob='on']"))


def unit_state(unit):
    return subprocess.run(
        ["systemctl", "is-active", unit],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
        text=True,
    ).stdout.strip()


class VirtioGPUMixin:
    # pylint: disable=no-member

    def setUp(self):  # pylint: disable=invalid-name
        super().setUp()
        try:
            import qubes.ext.virtio_gpu  # pylint: disable=unused-import
        except ImportError:
            self.skipTest("qubes-core-dom0 has no virtio_gpu extension")
        if not (os.path.exists(CI_SERVER) and os.path.exists(CI_MARKER)):
            self.skipTest("not a CI machine with qubes-virtgpu-ci-llvmpipe")
        self.kernel = guest_kernel()
        if self.kernel is None:
            self.skipTest("no single *-virtgpu-guest kernel in " + VM_KERNELS)
        self.init_default_template(self.template)

    def new_qube(self, name, cls=qubes.vm.appvm.AppVM, **props):
        vm = self.app.add_new_vm(
            cls, name=self.make_vm_name(name), label="red", **props
        )
        self.loop.run_until_complete(vm.create_on_disk())
        self.prepare(vm)
        return vm

    def prepare(self, vm):
        """No network and no GUI, so only the virtio GPU can draw"""
        vm.virt_mode = "pvh"
        vm.kernel = self.kernel
        vm.netvm = None
        vm.guivm = None
        vm.memory = 1024
        vm.maxmem = 1024

    @staticmethod
    def opt_in(vm, feature="virtio-gpu"):
        vm.features[feature] = "native:" + str(vm.uuid)

    def start(self, vm):
        self.loop.run_until_complete(vm.start())
        self.addCleanup(self.ensure_halted, vm)

    def ensure_halted(self, vm):
        if vm.is_running():
            self.loop.run_until_complete(vm.kill())

    def root(self, vm, command):
        try:
            stdout, _ = self.loop.run_until_complete(
                vm.run_for_stdio(command, user="root")
            )
        except subprocess.CalledProcessError as err:
            self.fail(
                "{!r} failed in {} with {}: {}".format(
                    command, vm.name, err.returncode, err.stderr
                )
            )
        return stdout.decode()

    def assertNotBound(self, dispvm):
        """The disposable kept the copy of its template's value, which names
        the template's UUID, not its own"""
        self.assertNotEqual(
            dispvm.features.get("virtio-gpu"), "native:" + str(dispvm.uuid)
        )

    def assertGPUAttached(self, vm):
        xid = vm.xid
        self.assertTrue(has_virtio_gpu(vm.libvirt_domain.XMLDesc()))
        backend = "/local/domain/0/backend/virtio/{}/0/type".format(xid)
        self.assertEqual(self.app.vmm.xs.read("", backend), b"virtio,device16")
        with open(os.path.join(RECORD_DIR, str(xid)), encoding="ascii") as f:
            self.assertEqual(f.read().split(" ", 1)[0].strip(), str(vm.uuid))
        for unit in UNITS:
            self.assertEqual(unit_state(unit.format(xid)), "active", unit)
        self.assertEqual(self.root(vm, GPU_PROBE).split(), ["virtio_gpu=1", "1"])

    def assertNoGPU(self, vm):
        xid = vm.xid
        self.assertFalse(has_virtio_gpu(vm.libvirt_domain.XMLDesc()))
        self.assertIsNone(
            self.app.vmm.xs.read("", "/local/domain/0/backend/virtio/{}".format(xid))
        )
        self.assertFalse(os.path.exists(os.path.join(RECORD_DIR, str(xid))))
        for unit in UNITS:
            self.assertNotEqual(unit_state(unit.format(xid)), "active", unit)
        self.assertEqual(self.root(vm, GPU_PROBE).split(), ["virtio_gpu=0", "0"])

    def test_000_opted_in_qube_gets_the_gpu(self):
        vm = self.new_qube("optin")
        self.opt_in(vm)
        self.start(vm)
        self.assertGPUAttached(vm)

    def test_001_control_qube_gets_no_gpu(self):
        vm = self.new_qube("control")
        self.start(vm)
        self.assertNoGPU(vm)

    def test_002_only_the_own_uuid_selects_the_gpu(self):
        vm = self.new_qube("binding")
        other = self.new_qube("other")
        for value in (
            "native",
            "native:",
            "1",
            "native:" + str(other.uuid),
            "native:" + str(vm.uuid).upper(),
            "cross-domain:" + str(vm.uuid),
        ):
            with self.subTest(value=value):
                vm.features["virtio-gpu"] = value
                self.assertFalse(has_virtio_gpu(vm.create_config_file()))
        self.opt_in(vm)
        self.assertTrue(has_virtio_gpu(vm.create_config_file()))

    def test_003_hvm_and_blocked_qubes_get_no_gpu(self):
        vm = self.new_qube("hvm")
        self.opt_in(vm)
        vm.virt_mode = "hvm"
        self.assertFalse(has_virtio_gpu(vm.create_config_file()))
        vm.virt_mode = "pvh"
        vm.features["gpu-blocked"] = "2026-12-18 test"
        self.assertFalse(has_virtio_gpu(vm.create_config_file()))

    def new_dvm_template(self):
        base = self.new_qube("dvm", template_for_dispvms=True)
        self.opt_in(base)
        self.opt_in(base, "virtio-gpu-dispvm")
        self.app.save()
        return base

    def test_010_unnamed_disposable_inherits_the_gpu(self):
        base = self.new_dvm_template()
        dispvm = self.loop.run_until_complete(
            qubes.vm.dispvm.DispVM.from_appvm(base)
        )
        try:
            self.loop.run_until_complete(dispvm.start())
            self.assertEqual(
                dispvm.features.get("virtio-gpu"), "native:" + str(dispvm.uuid)
            )
            self.assertGPUAttached(dispvm)
        finally:
            self.loop.run_until_complete(dispvm.cleanup())

    def test_011_named_disposable_does_not_inherit(self):
        base = self.new_dvm_template()
        dispvm = self.new_qube(
            "named", cls=qubes.vm.dispvm.DispVM, template=base
        )
        self.assertFalse(dispvm.auto_cleanup)
        self.start(dispvm)
        self.assertNotBound(dispvm)
        self.assertNoGPU(dispvm)

    def test_012_hvm_disposable_does_not_inherit(self):
        base = self.new_dvm_template()
        dispvm = self.loop.run_until_complete(
            qubes.vm.dispvm.DispVM.from_appvm(base)
        )
        try:
            dispvm.virt_mode = "hvm"
            self.loop.run_until_complete(dispvm.start())
            self.assertNotBound(dispvm)
            self.assertFalse(has_virtio_gpu(dispvm.libvirt_domain.XMLDesc()))
            for unit in UNITS:
                self.assertNotEqual(unit_state(unit.format(dispvm.xid)), "active")
        finally:
            self.loop.run_until_complete(dispvm.cleanup())

    def test_020_llvmpipe_draws_through_the_device(self):
        vm = self.new_qube("draw")
        self.opt_in(vm)
        self.start(vm)
        if self.root(vm, "command -v render-check || :").strip() == "":
            self.skipTest("render-check is not installed in " + self.template)
        out = self.root(
            vm,
            "render-check --virgl /dev/dri/renderD128 --write-rgba /tmp/device.rgba"
            " && od -An -v -tx1 /tmp/device.rgba",
        )
        self.assertIn("llvmpipe", out.lower())
        self.assertEqual(bytes.fromhex("".join(out.split()[-8:])), REFERENCE_RGBA)
        server = subprocess.run(
            ["systemctl", "show", "-p", "MainPID", "--value", UNITS[1].format(vm.xid)],
            stdout=subprocess.PIPE,
            check=True,
            text=True,
        ).stdout.strip()
        self.assertTrue(server.isdigit() and int(server) > 0, "the server unit has no main process: " + server)
        fds = os.listdir("/proc/{}/fd".format(server))
        devices = [os.readlink("/proc/{}/fd/{}".format(server, fd)) for fd in fds]
        self.assertFalse([d for d in devices if d.startswith("/dev/dri/")])
        with open("/proc/{}/maps".format(server), encoding="ascii") as maps:
            self.assertIn("libgallium", maps.read())
        cpu = self.root(
            vm,
            "unshare --mount sh -ec 'mount -t tmpfs -o mode=0755 none /dev/dri;"
            " LIBGL_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe render-check"
            " --llvmpipe --write-rgba /tmp/cpu.rgba; od -An -v -tx1 /tmp/cpu.rgba'",
        )
        self.assertEqual(bytes.fromhex("".join(cpu.split()[-8:])), REFERENCE_RGBA)

    def test_030_shutdown_and_kill_leave_nothing_behind(self):
        vm = self.new_qube("teardown")
        self.opt_in(vm)
        for stop in ("shutdown", "kill"):
            with self.subTest(stop=stop):
                self.start(vm)
                xid = vm.xid
                self.assertGPUAttached(vm)
                if stop == "shutdown":
                    self.shutdown_and_wait(vm)
                else:
                    self.loop.run_until_complete(vm.kill())
                for unit in UNITS:
                    self.assertNotEqual(unit_state(unit.format(xid)), "active")
                self.assertFalse(os.path.exists(os.path.join(RECORD_DIR, str(xid))))
                self.assertFalse(os.path.exists(os.path.join(SOCKET_DIR, str(xid))))
                self.assertIsNone(
                    self.app.vmm.xs.read(
                        "", "/local/domain/0/backend/virtio/{}".format(xid)
                    )
                )


def create_testcases_for_templates():
    return qubes.tests.create_testcases_for_templates(
        "TC_00_VirtioGPU",
        VirtioGPUMixin,
        qubes.tests.SystemTestCase,
        module=sys.modules[__name__],
    )


def load_tests(loader, tests, pattern):  # pylint: disable=unused-argument
    tests.addTests(loader.loadTestsFromNames(create_testcases_for_templates()))
    return tests


qubes.tests.maybe_create_testcases_on_import(create_testcases_for_templates)
