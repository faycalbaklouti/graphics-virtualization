"""Values shared by the desktop fixture cases (S01-S04, S11, S12) and the d_data loader.

Every value here is hand-chosen for the fixtures, except the files in d_data, which come from second
implementations or are copied verbatim from the project's published logs (PROVENANCE.md), and
d_data/r43-s04 with two of the nonce images, which a real Qubes R4.3.2 desktop recorded in a
provisional live run (PROVENANCE.md). Fixtures are never hardware or hypervisor evidence.
"""
import gzip
import hashlib
import json
import shutil
from pathlib import Path

import gzipped

GEN = Path(__file__).resolve().parent
#: sha256 of every file in d_data, as PROVENANCE.md records them
DATA_SHA256 = {
    "nonce-1414213562.ppm": "861d0e5c91eacc7c796abf8cc7741a050298298b463c638f8049e98d6a45ab30",
    "nonce-1618033988.ppm": "8adec048f0e7c0a969c5a580bfcd99a2ee51caf63e32a24916e74085e47e3c1d",
    "nonce-1667897467.ppm": "a9930ed0af3b7fc38cfa9d0e2d0cb6433c87936faa0a1b88cd03fcaed59611f6",
    "nonce-2718281828.ppm": "d70561ddb65034c720ca131d2bb91fe0399ab4dd86864902efd55ab00936fc25",
    "nonce-3415084269.ppm": "42a1c4b27b3dea76879b32193478c9c6bb4e0e9d870531499d539deb7a19a81a",
    "pattern-123456.rgba": "548d8c6c3d684f9640373466f3074cbf71c7b1c8c55154726117630787115d1c",
    "r43-s04/calibration-capture-1.xwd.xz": "9420328caa857e86d7d3b29148206f9f659066e3aed260e7af8d6e58bf0e43ad",
    "r43-s04/calibration-tree-1.txt": "2447dd8dd0fb0b52fb7482a734a9cf7d996dcdaceb60ec3907a37645944c15e2",
    "r43-s04/calibration-xprop-1.txt": "9f7f4bb4ba1655443569f71cdf53b7ba583f5869a7ec22fe7835539ab2ba10cd",
    "r43-s04/capture-1.xwd.xz": "3cb8f4a25c33a9030918a5fd18122630a93054fcaa8ae801275081d25d878e44",
    "r43-s04/capture-2.xwd.xz": "371313404e2d37c6ab7c076816c926979d5b4d7441f7b4ab023b9932014d39ce",
    "r43-s04/tree-1.txt": "9615eaf2f0a682b1fc6f8acc5c897cc574f228bb6cc8c5d44e894ab51b8425d6",
    "r43-s04/tree-2.txt": "9615eaf2f0a682b1fc6f8acc5c897cc574f228bb6cc8c5d44e894ab51b8425d6",
    "r43-s04/xprop-1.txt": "9f7f4bb4ba1655443569f71cdf53b7ba583f5869a7ec22fe7835539ab2ba10cd",
    "r43-s04/xprop-2.txt": "9f7f4bb4ba1655443569f71cdf53b7ba583f5869a7ec22fe7835539ab2ba10cd",
    "s03/no-window-r6-console.txt": "19c760788faf7403cefbbb047e6eb1fe8fb74892c2daf419ba2761b005ae894a",
    "s12/pvh-config-check.txt": "62f6ef6f6f95954a7fd23f16a2ec8077aea5e9eb1b5f48470ce1eedc8b77618e",
    "s12/suite-inputs-d5ebc231.txt": "e81c2268eb1606202062c47e874f5acc7a8bb0ed040422b12616bca6ac204392",
    "s12/suite-inputs-f2ecab3b.txt": "9ab5f272a46434ba3141f9d88cb0afc406ff3becf618bd6e5addd44df682aecb",
    "s12/xen-frame-verify.json": "3e1aa56564439537c6cd8d0eac27cc46a37771ea03ebc28205db664328b7756f",
    "s12/xen-native-native-verify.json": "59724110d8ddfaf3cb12032d9d19f1ff2ff989e97c8ec3626b5e84273ff0f7ca",
    "s12/xen-native-no-window-verify.json": "5e07fc28d0ba452457b88f2eaecadc1db15aca439110617a66ed952e32782b58",
    "s12/xen-pvh-layout-ci.txt": "46181fc610abd2e0e509338b697906847dddcb07a2f06c70898611744eb0469f",
    "s12/xen-pvh-layout-selftest.txt": "d14ff3d1bf2e4bc17643c88f47751304ba7cb5ce631f89cad0aca48f7233b278",
    "xen-privcmd-candidate.ko": "1358e0b742a2186997ee03162d4b8036b29c4cfcac6bbcabba6acd70c3c45641",
    "xen-privcmd-candidate.note": "b046fc480b728fca3bc934031df15711a6b3ecf1e7bd7877b2eb2b1cd06cabcc",
    "xen-privcmd-recovery.ko": "e6441c16e090d21666881491c4450ccc059d39e828531beb18e8b89f36e7e737",
    "xen-privcmd-recovery.note": "fc3762aac87ee0341eec0b9ca80e203320b7fb8ca02d9aa0bffae3ad9db15859",
    "xen-privcmd-stock.ko": "c34c2973ac383fb1df4aae68b067ceb34a4c7939a1fbcbe5d803d17fea711259",
    "xen-privcmd-stock.note": "2826df6ce83ce175ebbb28f280a4f5a2450ca2d45904028dfb9ddd32d3ee485f",
}

MS = 1_000_000
S = 1_000_000_000

DOM0 = "dom0"
#: the guest lane's Qubes VM kernel bundle, selected per qube with qvm-prefs <qube> kernel
GUEST_KERNEL = "7.4.0-rc4-next-20261127-virtgpu-guest"
#: qubes-prefs default-kernel, unchanged by the opt-in
DEFAULT_KERNEL = "6.18.64-1.fc41"
MESA = "26.2.8"
RADV_NAME = "AMD Ryzen 7 9700X 8-Core Processor (RADV RAPHAEL_MENDOCINO)"
LLVMPIPE_NAME = "llvmpipe (LLVM 22.1.8, 256 bits)"
GL_RENDERER = f"AMD Ryzen 7 9700X 8-Core Processor (radeonsi, raphael_mendocino, ACO, DRM 3.64, {GUEST_KERNEL})"
SHM_BASE, SHM_SIZE = "0x140000000", "0x40000000"
#: Qubes' stock VM kernel options (qubes-linux-kernel kernel.spec.in def_kernelopts, xen_privcmd.unrestricted
#: since ca0fa03aa2b5) and the guest bundle's default-kernelopts-common.txt (sha256 5762d3a06b5ef777...): the
#: stock line plus virtio_gpu.modeset=1. PLAN.md A23: both keep xen_privcmd.unrestricted.
UNRESTRICTED = "xen_privcmd.unrestricted "
STOCK_KERNELOPTS_COMMON = ("root=/dev/mapper/dmroot ro nomodeset console=hvc0 rd_NO_PLYMOUTH rd.plymouth.enable=0 "
                           "plymouth.enable=0 clocksource=tsc " + UNRESTRICTED + "xen_scrub_pages=0 ")
GUEST_KERNELOPTS_COMMON = STOCK_KERNELOPTS_COMMON + "virtio_gpu.modeset=1 "
#: core-admin's default kernelopts of a qube without PCI devices (qubes/config.py)
KERNELOPTS = "swiotlb=2048"

UUID = {
    "gpu-a": "7db78950-c467-4863-94d1-af59806384ea",
    "gpu-b": "c61f3b7d-08e2-4a95-b4d1-6f7e2a9c8b30",
    "gpu-off": "3c8e6f2a-91d4-4b7e-a0c5-5e2d9f13b648",
    "gpu-dvm": "b5a7c3e1-2f48-4d96-8e0b-71c4a9d3e25f",
    "disp4183": "e2f9a8b4-6c13-47d5-9a2e-c08b5d7f3e61",
    "gpu-a-clone": "9f4c2d81-7a5e-4b30-b6e9-2d18f0a7c453",
    "disp7402": "4a1e7c93-d258-4f6b-8c07-e39b52a1d6f0",
}
#: S04 markers (the software-ICD control runs the first, as collect does) and S11's second app (decimal, as
#: vk-nonce-present takes them)
NONCE_S04 = (2718281828, 1618033988)
NONCE_S11 = 1414213562

RENDER_NODE = "/dev/dri/renderD128"
#: the qubes lane's units of the qube with domain ID {xid} and their descriptions (units/*.service, %i = XID),
#: and its two socket trees; `systemctl list-units` lists the units sorted by name
SERVICES = (("qubes-virtgpu-host@{xid}.service", "renderer", "virtio-GPU server for Xen domain {xid}"),
            ("qubes-virtgpu-xenstore@{xid}.service", "filter", "XenStore filter for the virtio device frontend of Xen domain {xid}"),
            ("xen-vhost-frontend@{xid}.service", "frontend", "virtio device frontend for Xen domain {xid}"))
SOCKET_DIRS = ("/run/qubes-virtgpu/{xid}", "/run/qubes-virtgpu-xs/{xid}")
#: the stock control qube of S02 and S03 (D10): it runs Qubes' VM kernel
STOCK_VM, STOCK_UUID = "stock-a", "2f6c9e14-8b3d-4a57-9e20-c71d5a8f3b96"
PRIVCMD_PARAMS = "/sys/module/xen_privcmd/parameters"
PRIVCMD_PARAMS_CMD = f"grep -H . {PRIVCMD_PARAMS}/*"
#: drivers/xen/privcmd.c defaults of the readable parameters; `unrestricted` has permission 0 and no file
PRIVCMD_DEFAULTS = (("dm_op_buf_max_size", "4096"), ("dm_op_max_nr_bufs", "16"))


def renderer_unit(uuid: str) -> str:
    """S04's renderer unit, named by UUID as round 1 wrote it"""
    return f"qubes-virtgpu-{uuid}-renderer.service"


def guest_cmdline(uuid: str, unrestricted: bool = True, common: str = GUEST_KERNELOPTS_COMMON) -> str:
    """/proc/cmdline of a Linux qube booted with the guest kernel: core-admin's kernelopts_common
    (systemd.machine_id from the qube's UUID, then the kernel's default-kernelopts-common.txt) followed
    by kernelopts, as templates/libvirt/xen.xml joins them into <cmdline>. unrestricted=False: a stock line
    without xen_privcmd.unrestricted, as Qubes may ship once vchan no longer needs it (PLAN.md A23)"""
    return f"systemd.machine_id={uuid.replace('-', '')} {common if unrestricted else common.replace(UNRESTRICTED, '')}{KERNELOPTS}"


def stock_cmdline(uuid: str, unrestricted: bool = True) -> str:
    return guest_cmdline(uuid, unrestricted, STOCK_KERNELOPTS_COMMON)


def services(xid: int) -> list[tuple[str, str, str]]:
    """(unit, kind, description) of the qube with domain ID xid, in list-units order"""
    return [(unit.format(xid=xid), kind, text.format(xid=xid)) for unit, kind, text in SERVICES]


def socket_dirs(xid: int) -> list[str]:
    return [d.format(xid=xid) for d in SOCKET_DIRS]


def socket_path(xid: int) -> str:
    return socket_dirs(xid)[0] + "/gpu.sock0"


def privcmd_params(params=PRIVCMD_DEFAULTS) -> str:
    """`grep -H . /sys/module/xen_privcmd/parameters/*`: one path:value line per readable parameter, by name"""
    return "".join(f"{PRIVCMD_PARAMS}/{name}:{value}\n" for name, value in sorted(params))


def stock_control(cd, t: int, unrestricted: bool = True) -> None:
    """lend-qa's stock_control records: the stock qube runs Qubes' VM kernel (qubes-prefs default-kernel)"""
    vm = STOCK_VM
    cd.cmd("stock/default-kernel", ["qubes-prefs", "default-kernel"], "dom0", 0, DEFAULT_KERNEL + "\n", "", t, t + 280 * MS)
    cd.cmd("stock/kernel", ["qvm-prefs", vm, "kernel"], "dom0", 0, DEFAULT_KERNEL + "\n", "", t + 300 * MS, t + 580 * MS)
    cd.cmd("stock/start", ["qvm-start", "--skip-if-running", vm], "dom0", 0, "", "", t + 1 * S, t + 7200 * MS)
    cd.cmd("stock/cmdline", ["qvm-run", "-p", "--no-gui", vm, "cat /proc/cmdline"], f"vm:{vm}", 0,
           stock_cmdline(STOCK_UUID, unrestricted) + "\n", "", t + 8 * S, t + 8700 * MS)
    cd.cmd("stock/privcmd-params", ["qvm-run", "-p", "--no-gui", "-u", "root", vm, PRIVCMD_PARAMS_CMD], f"vm:{vm}", 0,
           privcmd_params(), "", t + 9 * S, t + 9600 * MS)
    cd.cmd("stock/shutdown", ["qvm-shutdown", "--wait", vm], "dom0", 0, "", "", t + 10 * S, t + 14 * S)


def data(name: str) -> bytes:
    """A d_data file, refused unless it still has the sha256 PROVENANCE.md records"""
    blob = (GEN / "d_data" / name).read_bytes()
    if hashlib.sha256(blob).hexdigest() != DATA_SHA256[name]:
        raise SystemExit(f"fixtures/gen/d_data/{name} does not have its recorded sha256")
    return blob


def fresh(path: Path) -> Path:
    """Remove a fixture directory this generator owns before writing it again"""
    if path.exists():
        shutil.rmtree(path)
    return path


def read_maybe_gz(path: Path) -> bytes:
    return gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()


def write_gz(path: Path, raw: bytes) -> None:
    path.write_bytes(gzipped.compress(raw))


def edit_json(path: Path, change) -> None:
    record = json.loads(path.read_text())
    change(record)
    path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
