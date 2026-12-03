"""Scratch check against core-admin v4.3.51 (not for upstream): render libvirt XML
with and without the lab override /etc/qubes/templates/libvirt/xen-user.xml."""
import os
import shutil
import unittest
from unittest import mock

import jinja2
import lxml.etree

import qubes.tests
import qubes.tests.vm.dispvm as disp_tests
import qubes.tests.vm.qubesvm as qubesvm_tests
import qubes.vm.dispvm

OVERLAY = os.environ.get("LAB_OVERLAY", "/work/lab-overlay")
KERNEL_DIR = "/tmp/qubes-test/vm-kernels/dummy"


def render(vm, override):
    env = vm.app.env
    stock = env.loader
    if override:
        env.loader = jinja2.ChoiceLoader(
            [jinja2.FileSystemLoader(OVERLAY), stock]
        )
    try:
        return lxml.etree.XML(vm.create_config_file())
    finally:
        env.loader = stock


def pop_video_models(xml):
    devices = xml.find("devices")
    models = []
    for video in devices.findall("video"):
        models += [m.get("type") for m in video.findall("model")]
        devices.remove(video)
    return models


class TC_LabOverride_PVH(qubesvm_tests.QubesVMTestsMixin, qubes.tests.QubesTestCase):
    def test_override(self):
        my_uuid = "7db78950-c467-4863-94d1-af59806384ea"
        vm = self.get_vm(uuid=my_uuid)
        vm.netvm = None
        vm.virt_mode = "pvh"
        with mock.patch("qubes.config.qubes_base_dir", "/tmp/qubes-test"):
            os.makedirs(KERNEL_DIR, exist_ok=True)
            for name in ("vmlinuz", "initramfs"):
                with open(os.path.join(KERNEL_DIR, name), "w", encoding="ascii"):
                    pass
            self.addCleanup(shutil.rmtree, "/tmp/qubes-test")
            vm.kernel = "dummy"
            vm.volumes["kernel"] = mock.Mock(**{
                "kernels_dir": KERNEL_DIR,
                "block_device.return_value.domain": "dom0",
                "block_device.return_value.path": KERNEL_DIR + "/modules.img",
                "block_device.return_value.devtype": "disk",
                "block_device.return_value.name": "kernel",
                "ephemeral": False,
            })
            for value, want in (
                (None, []),
                ("cross-domain:" + my_uuid, ["virtio"]),
                ("native:" + my_uuid, ["virtio"]),
                ("cross-domain", []),
                ("native", []),
                ("virgl:" + my_uuid, []),
                ("native:" + my_uuid.upper(), []),
                ("native:f2c3d7b4-5d9e-4c8f-8a61-0c2f8e9b7a13", []),
            ):
                with self.subTest(value=value):
                    if value is not None:
                        vm.features["lab.virtgpu"] = value
                    stock, over = render(vm, False), render(vm, True)
                    self.assertEqual(pop_video_models(stock), [])
                    self.assertEqual(pop_video_models(over), want)
                    self.assertXMLEqual(over, stock)
            for virt_mode in ("hvm", "pv"):
                with self.subTest(virt_mode=virt_mode):
                    vm.virt_mode = virt_mode
                    vm.features["lab.virtgpu"] = "native:" + my_uuid
                    self.assertXMLEqual(render(vm, True), render(vm, False))


class TC_LabOverride_DispVM(disp_tests.TC_00_DispVM):
    def test_override_dispvm(self):
        self.app.default_kernel = "dummy"

        def models(vm):
            volumes = {
                name: mock.Mock(**{"kernels_dir": KERNEL_DIR, "block_device.return_value": None})
                for name in vm.volumes
            }
            with mock.patch.dict(vm.volumes, volumes):
                return pop_video_models(render(vm, True))

        self.appvm.template_for_dispvms = True
        self.appvm.virt_mode = "pvh"
        self.template.features["lab.virtgpu"] = "native:" + str(self.appvm.uuid)
        self.assertEqual(models(self.appvm), [])
        self.appvm.features["lab.virtgpu"] = "cross-domain:" + str(self.appvm.uuid)
        self.assertEqual(models(self.appvm), ["virtio"])
        orig_getitem = self.app.domains.__getitem__
        with mock.patch.object(self.app, "domains", wraps=self.app.domains) as mock_domains:
            mock_domains.configure_mock(**{
                "get_new_unused_dispid": mock.Mock(return_value=42),
                "__getitem__.side_effect": orig_getitem,
            })
            dispvm = self.app.add_new_vm(
                qubes.vm.dispvm.DispVM, name="test-dispvm", template=self.appvm
            )
        self.assertEqual(dispvm.features["lab.virtgpu"], self.appvm.features["lab.virtgpu"])
        self.assertEqual(models(dispvm), [])
        dispvm.features["lab.virtgpu"] = "native:" + str(dispvm.uuid)
        self.assertEqual(models(dispvm), ["virtio"])


if __name__ == "__main__":
    unittest.main()
