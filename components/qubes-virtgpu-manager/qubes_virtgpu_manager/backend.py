from __future__ import annotations

import contextlib
import fcntl
import fnmatch
import glob
import grp
import os
import pwd
import re
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Set, Tuple

GUEST_KERNEL = "7.4.0-rc4-next-20261127-virtgpu-guest"
PREV_KERNEL_FEATURE = "virtio-gpu-prev-kernel"
EXAMPLE_TEMPLATE = "fedora-44-gpu"
BASE_TEMPLATE = "fedora-44-xfce"
EXAMPLE_APPVM = "gpu-test"
EXAMPLE_DVM = "default-dvm-gpu"
#: dom0 directory of the VM kernels; the guest kernel must be installed there
VM_KERNEL_DIR = "/var/lib/qubes/vm-kernels"
#: PREV_KERNEL_FEATURE value for a kernel property that was at its default
PREV_KERNEL_DEFAULT = "__DEFAULT__"
SYSFS_PCI_ROOT = "/sys/bus/pci/devices"
#: The kernel drivers, one per line, whose build of the installed qubes-video-host passed
#: verification on bare-metal hardware; an Intel host gets hardware video by default only then
VIDEO_VERIFIED_DRIVERS = "/usr/share/qubes-video-host/verified-drivers"
# A line of the record that names a driver alone: every GPU of the driver.
ANY_GPU = "*"
# One Intel kernel driver drives GPU generations whose engines, job submission and VA paths differ:
# only a line that names the GPU verifies one of them.
INTEL_VIDEO_DRIVERS = ("i915", "xe")
#: Global properties naming the qubes that serve every other qube
GLOBAL_ROLE_PROPERTIES = ("default_dispvm", "updatevm", "clockvm", "management_dispvm")
GPU_FEATURES = ("virtio-gpu", "virtio-gpu-dispvm", "video-decode", "video-decode-dispvm")
#: qvm-start-daemon passes it to qubes-guid as allow_gpu_buffers: the GUI
#: agent of a qube with a virtio GPU then hands the GPU buffers of its windows
#: to dom0 without a copy (zero-copy)
ZERO_COPY_FEATURE = "gui-allow-gpu-buffers"
#: What configure_nvidia_passthrough removes, and restores after a failure:
#: a passthrough qube has no virtio GPU, so no zero-copy buffers either
PASSTHROUGH_FEATURES = GPU_FEATURES + (ZERO_COPY_FEATURE,)
#: The qube that runs the GPU servers: a qube's own value, else dom0's, else dom0
GPU_BACKEND_FEATURE = "gpu-backend-domain"
PASSTHROUGH_PROPERTIES = ("virt_mode", "kernel", "memory", "maxmem")

VENDOR_MAP = {
    "0x1002": ("amd", "AMD Radeon"),
    "0x8086": ("intel", "Intel Graphics"),
    "0x10de": ("nvidia", "NVIDIA"),
}

#: The GPU driver domain that setup-sys-gpu prepares
SYS_GPU_NAME = "sys-gpu"
SYS_GPU_LABEL = "red"
#: MiB, fixed: the GPU pins the memory of its DMA, so qmemman must not balance it
SYS_GPU_MEMORY = 4096
#: The drivers of the GPUs that a driver domain serves: their render nodes
#: are the servers' (70-qubes-virtgpu-render.rules)
SERVED_DRIVERS = ("amdgpu", "i915", "nouveau")
#: The kernel parameter with which dom0's initramfs gives PCI devices to
#: pciback (90qubes-pciback of qubes-linux-utils): one, comma-separated list
HIDE_PCI = "rd.qubes.hide_pci"
#: The kernel parameter that keeps modules from loading: the kernel refuses
#: every load of a module of the list, by its name, also in the initramfs
#: (blacklisted() in kernel/module/main.c); one, comma-separated list
MODULE_BLACKLIST = "module_blacklist"
#: Options of an assignment that relax how Xen guards the device, which
#: setup-sys-gpu refuses (templates/libvirt/devices/pci.xml of qubesd)
RELAXED_OPTIONS = ("permissive", "no-strict-reset")
#: What setup_sys_gpu() did: all, or what can be done before dom0 reboots
SETUP_DONE = "done"
SETUP_REBOOT = "reboot"
#: The feature with which a template announces qubes.VirtGPUControl once
#: qubes-virtgpu-driver-domain is installed (supported-rpc.*, qubes-core-agent)
DRIVER_DOMAIN_RPC = "supported-rpc.qubes.VirtGPUControl"
#: A line of GRUB's configuration that loads a Linux kernel, dom0's as a
#: module of Xen or a plain Linux entry, and the kernel's arguments
KERNEL_LINE = re.compile(
    r"^[ \t]*(?:module2|module|linux|linuxefi)[ \t]+\S*vmlinuz\S*(?P<args>.*)$", re.M
)
#: dom0's files, below the root directory that setup_sys_gpu() gets; the
#: lock of setup-sys-gpu, which the package's tmpfiles.d file makes in
#: qubesd's runtime directory, readable by group qubes
SETUP_LOCK = "run/qubes/qubes-virtgpu-setup-sys-gpu.lock"
GRUB_DEFAULTS = "etc/default/grub"
#: GRUB's configuration, on BIOS and EFI systems alike: on EFI, the loader
#: reads a stub on the EFI system partition that loads this file
GRUB_CONFIG = "boot/grub2/grub.cfg"
EFI_GRUB_CONFIG = "boot/efi/EFI/qubes/grub.cfg"
EFI_FIRMWARE = "sys/firmware/efi"
#: dom0's running kernel: its command line and its loaded modules
KERNEL_CMDLINE = "proc/cmdline"
LOADED_MODULES = "proc/modules"
#: The kernels that GRUB boots, each /lib/modules/<version> with a
#: /boot/vmlinuz-<version>, and of each the PCI aliases of its loadable
#: modules and of its built-in drivers
KERNEL_MODULES = "lib/modules"
KERNEL_IMAGE = "boot/vmlinuz-{}"
MODULE_ALIASES = "lib/modules/{}/modules.alias"
BUILTIN_MODINFO = "lib/modules/{}/modules.builtin.modinfo"
#: The parameter with which xen-pciback takes PCI devices from dom0 as it
#: loads, by either of its names; the last one counts. pcistub_init() of
#: xen-pciback reads its value as (SEGMENT:BUS:DEVICE.FUNCTION) entries,
#: the segment optional, and the function, or the device and function, *.
#: pcistub_device_id_add() refuses a segment above ffff, a bus above ff, a
#: device above 1f and a function above 7, and with it the whole list:
#: xen-pciback then does not load. Leading zeros count for nothing.
PCIBACK_HIDE = ("xen-pciback.hide", "xen_pciback.hide")
PCIBACK_ENTRY = re.compile(
    r"\s*\((?:0*([0-9a-fA-F]{1,4}):)?0*([0-9a-fA-F]{1,2}):"
    r"(?:0*(1?[0-9a-fA-F])\.(0*[0-7]|\*)|\*\.\*)\)\s*"
)

SENSITIVE_EXACT = frozenset(
    {
        "dom0",
        "sys-net",
        "sys-firewall",
        "sys-usb",
        "sys-whonix",
        "vault",
        "default-dvm",
        "anon-whonix",
    }
)
SENSITIVE_PREFIXES = ("sys-", "whonix-")

TRADEOFF_GPU_SENSITIVE = (
    "Enabling GPU acceleration on a sensitive system, network, or vault qube "
    "exposes host GPU driver and firmware attack surface to that qube. "
    "Qubes OS recommends keeping sys-*, vault, and default-dvm qubes without "
    "GPU access. Continue anyway?"
)
TRADEOFF_VIDEO = (
    "Hardware video decoding attaches a separate sandboxed virtio-media "
    "decoder in dom0 (qubes-video-host) that validates AV1 and VP9 bitstreams "
    "before calling dom0's VA-API driver. Even with strict validation and "
    "seccomp sandboxing, host video engines add extra driver attack surface "
    "compared to software decoding inside the qube, and dom0 limits active "
    "video decoders (default: 2 qubes at once). Enable hardware video "
    "decoding for this qube?"
)
TRADEOFF_WAYLAND = (
    "Enabling the GPU Wayland GUI agent runs a Wayland compositor (wlroots) "
    "inside this qube and forwards windows over the normal Qubes GUI protocol "
    "(dom0 parses no Wayland). It improves native Wayland app support, but is "
    "an opt-in testing component and may change window or clipboard behavior "
    "for some apps. Enable the Wayland GUI agent for this qube?"
)
TRADEOFF_WAYLAND_SENSITIVE = (
    "This is a sensitive system, network, or vault qube. The GPU Wayland GUI "
    "agent is an opt-in testing component, and Qubes OS recommends keeping "
    "sensitive qubes on their default, tested configuration. Continue anyway?"
)
TRADEOFF_NVIDIA_PASSTHROUGH = (
    "On NVIDIA Turing and newer GPUs, upstream nouveau in dom0 has no NVDEC "
    "hardware video decoder, and proprietary NVIDIA drivers must never be "
    "loaded in dom0. Dedicated PCI passthrough gives one isolated HVM qube "
    "exclusive control of the physical NVIDIA GPU (for both 3D and NVDEC "
    "video decode) with zero NVIDIA modules in dom0, but that GPU cannot be "
    "shared with other qubes and requires no-strict-reset=true on GPUs "
    "without PCIe FLR. Proceed with PCI passthrough configuration?"
)


@dataclass
class HostGPUInfo:
    vendor: str
    vendor_name: str
    pci_id: str
    driver: str
    render_node: str
    gpu_3d_supported: bool
    video_decode_supported: bool
    video_decode_note: str
    video_host_installed: bool
    video_max_qubes: int
    active_video_qubes: int
    gpu_hang_alarm: str
    nvidia_pci_devices: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class QubeGPUState:
    name: str
    klass: str
    label: str
    template: str
    virt_mode: str
    kernel: str
    is_running: bool
    is_dvm_template: bool
    is_sensitive: bool
    gpu_enabled: bool
    gpu_dispvm_enabled: bool
    video_enabled: bool
    video_dispvm_enabled: bool
    wayland_enabled: bool
    gpu_blocked: str
    video_blocked: str
    restart_needed: bool
    gpu_backend_override: str = ""
    zero_copy_enabled: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class GPUBackend:
    domain: str
    #: "qube" (the qube's own feature), "dom0" (dom0's feature) or "default"
    source: str
    #: "dom0", "running", "halted" or "missing"
    state: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def describe(self) -> str:
        if self.domain == "dom0":
            return "dom0" + (" (default)" if self.source == "default" else "")
        return "{} ({})".format(self.domain, self.state)


def gpu_backend(app: Any, vm: Any = None) -> GPUBackend:
    """The domain whose GPU servers serve VM, or every qube without its own
    choice when VM is None. qubesd decides whether that domain may; this
    only reports the setting and whether the domain exists and runs."""
    value = str(vm.features.get(GPU_BACKEND_FEATURE) or "") if vm is not None else ""
    source = "qube"
    if not value:
        value = str(app.domains["dom0"].features.get(GPU_BACKEND_FEATURE) or "")
        source = "dom0" if value else "default"
    name = value or "dom0"
    if name == "dom0":
        state = "dom0"
    elif name not in app.domains:
        state = "missing"
    else:
        state = "running" if app.domains[name].is_running() else "halted"
    return GPUBackend(domain=name, source=source, state=state)


def _read_text(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _parse_int(val: Any, default: int) -> int:
    try:
        return int(str(val).strip())
    except (TypeError, ValueError):
        return default


def _verified_video_devices(path: str) -> Dict[str, Set[str]]:
    """The GPUs of each kernel driver in the record at path: a line names a driver and then the PCI
    IDs (vendor:device, in hex) of the GPUs that its qubes-video-host build passed verification on,
    or none for all of its GPUs. Nothing if the record cannot be read."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = [line.split("#", 1)[0].split() for line in f]
    except OSError:
        return {}
    verified: Dict[str, Set[str]] = {}
    for words in lines:
        if words:
            verified.setdefault(words[0], set()).update([word.lower() for word in words[1:]] or [ANY_GPU])
    return verified


def _video_verified(verified: Dict[str, Set[str]], driver: str, pci_id: str) -> bool:
    """Whether the record verifies driver on the GPU of PCI ID pci_id."""
    gpus = verified.get(driver, set())
    return pci_id.lower() in gpus or (ANY_GPU in gpus and driver not in INTEL_VIDEO_DRIVERS)


def detect_host_gpu(
    app: Any = None,
    sysfs_drm: str = "/sys/class/drm",
    video_host_bin: str = "/usr/bin/qubes-video-host",
    video_amd_bin: str = "/usr/libexec/qubes-video-host/qubes-video-host-amd",
    video_intel_bin: str = "/usr/libexec/qubes-video-host/qubes-video-host-intel",
    va_dir: str = "/usr/lib64/qubes-video-host/dri",
    sysfs_pci: str = SYSFS_PCI_ROOT,
    video_verified: str = VIDEO_VERIFIED_DRIVERS,
) -> HostGPUInfo:
    vendor = "none"
    vendor_name = "No supported render GPU detected"
    pci_id = ""
    driver = ""
    render_node = ""
    nvidia_pci: List[str] = []

    render_nodes = sorted(glob.glob(os.path.join(sysfs_drm, "renderD*")))
    for rpath in render_nodes:
        dev_dir = os.path.join(rpath, "device")
        vhex = _read_text(os.path.join(dev_dir, "vendor")).lower()
        dhex = _read_text(os.path.join(dev_dir, "device")).lower()
        drv_link = os.path.join(dev_dir, "driver")
        drv = os.path.basename(os.readlink(drv_link)) if os.path.islink(drv_link) else ""
        if vhex == "0x10de":
            bdf = os.path.basename(os.path.realpath(dev_dir))
            if bdf:
                nvidia_pci.append(bdf)
        if vhex in VENDOR_MAP and vendor == "none":
            vendor, vendor_name = VENDOR_MAP[vhex]
            pci_id = "{}:{}".format(vhex.replace("0x", ""), dhex.replace("0x", ""))
            driver = drv
            render_node = "/dev/dri/" + os.path.basename(rpath)

    for pdir in sorted(glob.glob(os.path.join(sysfs_pci, "*"))):
        if _read_text(os.path.join(pdir, "vendor")).lower() == "0x10de":
            cls = _read_text(os.path.join(pdir, "class")).lower()
            if cls.startswith("0x030"):
                bdf = os.path.basename(pdir)
                if bdf not in nvidia_pci:
                    nvidia_pci.append(bdf)

    video_host_installed = os.path.isfile(video_host_bin)
    has_amd_va = os.path.isfile(os.path.join(va_dir, "radeonsi_drv_video.so")) and (
        os.path.isfile(video_amd_bin) or video_host_installed
    )
    has_intel_va = os.path.isfile(os.path.join(va_dir, "iHD_drv_video.so")) and os.path.isfile(video_intel_bin)

    gpu_3d_supported = vendor in ("amd", "intel", "nvidia") and driver in (
        "amdgpu",
        "i915",
        "xe",
        "nouveau",
    )

    video_decode_supported = False
    if vendor == "amd" and driver == "amdgpu":
        if video_host_installed and has_amd_va:
            video_decode_supported = True
            video_decode_note = "AMD VCN validated AV1/VP9 decode ready (qubes-video-host + radeonsi)"
        else:
            video_decode_note = "AMD GPU detected; install qubes-video-host and qubes-video-va-radeonsi to enable HW video decode"
    elif vendor == "intel" and driver in ("i915", "xe"):
        if not (video_host_installed and has_intel_va):
            video_decode_note = "Intel GPU detected; install qubes-video-host and qubes-video-va-intel to enable HW video decode"
        elif not _video_verified(_verified_video_devices(video_verified), driver, pci_id):
            video_decode_note = (
                f"Intel VA-API decode installed, but its {driver} build has not passed verification on "
                f"bare-metal hardware with this GPU ({pci_id}) yet, so no qube gets it by default; "
                "'qubes-virtgpu-ctl enable --video-only QUBE' still enables it on one qube"
            )
        else:
            video_decode_supported = True
            video_decode_note = (
                "Intel VA-API validated decode ready (qubes-video-host + qubes-video-va-intel): "
                "VP9, and AV1 on GPUs that decode it"
            )
    elif vendor == "nvidia":
        video_decode_note = (
            "NVIDIA nouveau in dom0 has no Turing+ NVDEC VA-API backend; use a dedicated "
            "NVIDIA PCI-passthrough qube for HW video decode (3D native context works via nouveau)"
        )
    else:
        video_decode_note = "No supported AMD/Intel render GPU detected in dom0 (nested VM or unsupported GPU)"

    video_max_qubes = 2
    active_video_qubes = 0
    gpu_hang_alarm = ""
    if app is not None:
        try:
            dom0 = app.domains["dom0"]
            video_max_qubes = _parse_int(dom0.features.get("video-decode-max-qubes"), 2)
            gpu_hang_alarm = str(dom0.features.get("gpu-hang-alarm") or "")
            for vm in app.domains:
                if vm.name == "dom0":
                    continue
                if (
                    vm.is_running()
                    and vm.features.get("video-decode") == f"hw:{vm.uuid}"
                    and not vm.features.get("video-blocked")
                ):
                    active_video_qubes += 1
        except Exception:
            pass

    return HostGPUInfo(
        vendor=vendor,
        vendor_name=vendor_name,
        pci_id=pci_id,
        driver=driver,
        render_node=render_node,
        gpu_3d_supported=gpu_3d_supported,
        video_decode_supported=video_decode_supported,
        video_decode_note=video_decode_note,
        video_host_installed=video_host_installed,
        video_max_qubes=video_max_qubes,
        active_video_qubes=active_video_qubes,
        gpu_hang_alarm=gpu_hang_alarm,
        nvidia_pci_devices=nvidia_pci,
    )


def _global_role_names(app: Any) -> set:
    names = set()
    for prop in GLOBAL_ROLE_PROPERTIES:
        role = getattr(app, prop, None)
        if role:
            names.add(str(getattr(role, "name", role)))
    return names


def is_sensitive_qube(vm: Any) -> bool:
    name = getattr(vm, "name", "")
    klass = getattr(vm, "klass", "")
    if klass in ("AdminVM", "TemplateVM"):
        return True
    if name in SENSITIVE_EXACT:
        return True
    if any(name.startswith(p) for p in SENSITIVE_PREFIXES):
        return True
    if getattr(vm, "provides_network", False):
        return True
    app = getattr(vm, "app", None)
    if app is not None and name in _global_role_names(app):
        return True
    try:
        if vm.features.get("service.qubes-updates-proxy"):
            return True
    except Exception:
        pass
    return False


def get_qube_state(vm: Any) -> QubeGPUState:
    uuid = str(vm.uuid)
    is_dvm_tpl = bool(getattr(vm, "template_for_dispvms", False))
    gpu_val = str(vm.features.get("virtio-gpu") or "")
    gpu_dvm_val = str(vm.features.get("virtio-gpu-dispvm") or "")
    vid_val = str(vm.features.get("video-decode") or "")
    vid_dvm_val = str(vm.features.get("video-decode-dispvm") or "")
    wayland_val = str(vm.features.get("service.qubes-gui-agent-wayland") or "")
    gpu_blocked = str(vm.features.get("gpu-blocked") or "")
    video_blocked = str(vm.features.get("video-blocked") or "")

    gpu_enabled = gpu_val == f"native:{uuid}"
    gpu_dispvm_enabled = is_dvm_tpl and (gpu_dvm_val == f"native:{uuid}")
    video_enabled = vid_val == f"hw:{uuid}"
    video_dispvm_enabled = is_dvm_tpl and (vid_dvm_val == f"hw:{uuid}")
    wayland_enabled = wayland_val in ("1", "True", "true")

    tpl = getattr(vm, "template", None)
    tpl_name = getattr(tpl, "name", "-") if tpl is not None else "-"
    label_obj = getattr(vm, "label", None)
    label_name = getattr(label_obj, "name", str(label_obj or "black"))
    is_running = bool(vm.is_running())

    return QubeGPUState(
        name=vm.name,
        klass=getattr(vm, "klass", "AppVM"),
        label=label_name,
        template=tpl_name,
        virt_mode=str(getattr(vm, "virt_mode", "pvh")),
        kernel=str(getattr(vm, "kernel", "") or ""),
        is_running=is_running,
        is_dvm_template=is_dvm_tpl,
        is_sensitive=is_sensitive_qube(vm),
        gpu_enabled=gpu_enabled,
        gpu_dispvm_enabled=gpu_dispvm_enabled,
        video_enabled=video_enabled,
        video_dispvm_enabled=video_dispvm_enabled,
        wayland_enabled=wayland_enabled,
        gpu_blocked=gpu_blocked,
        video_blocked=video_blocked,
        restart_needed=False,
        gpu_backend_override=str(vm.features.get(GPU_BACKEND_FEATURE) or ""),
        zero_copy_enabled=bool(vm.features.get(ZERO_COPY_FEATURE)),
    )


def list_qubes(app: Any, include_sensitive: bool = False) -> List[QubeGPUState]:
    rows: List[QubeGPUState] = []
    for vm in sorted(app.domains, key=lambda d: d.name):
        if getattr(vm, "klass", "") in ("AdminVM", "TemplateVM"):
            continue
        st = get_qube_state(vm)
        if st.is_sensitive and not include_sensitive:
            continue
        rows.append(st)
    return rows


def _require_target_vm(app: Any, vm_name: str, allow_sensitive: bool = False) -> Any:
    if vm_name not in app.domains:
        raise ValueError(f"Qube not found: {vm_name}")
    vm = app.domains[vm_name]
    klass = getattr(vm, "klass", "")
    if klass in ("AdminVM", "TemplateVM"):
        raise ValueError(
            f"Refusing to attach GPU/video directly to {klass} '{vm_name}'; "
            "enable on an AppVM, StandaloneVM, or Disposable Template instead"
        )
    if is_sensitive_qube(vm) and not allow_sensitive:
        raise PermissionError(
            f"Refusing sensitive qube '{vm_name}' without explicit confirmation "
            "(--allow-sensitive)"
        )
    return vm


def _property_is_default(vm: Any, prop: str) -> bool:
    is_default = getattr(vm, "property_is_default", None)
    return bool(is_default(prop)) if callable(is_default) else False


def _ensure_guest_kernel(
    vm: Any, guest_kernel: str = GUEST_KERNEL, kernel_dir: Optional[str] = None
) -> None:
    kdir = kernel_dir or VM_KERNEL_DIR
    if not os.path.isdir(os.path.join(kdir, guest_kernel)):
        raise RuntimeError(
            f"Guest kernel {guest_kernel} is not installed in {kdir}; "
            "install the qubes-virtgpu-vm-kernel package first"
        )
    cur = str(getattr(vm, "kernel", "") or "")
    if cur != guest_kernel:
        if PREV_KERNEL_FEATURE not in vm.features:
            vm.features[PREV_KERNEL_FEATURE] = (
                PREV_KERNEL_DEFAULT if _property_is_default(vm, "kernel") else cur
            )
        vm.kernel = guest_kernel


def _maybe_restore_kernel(vm: Any, guest_kernel: str = GUEST_KERNEL) -> None:
    uuid = str(vm.uuid)
    still_gpu = vm.features.get("virtio-gpu") == f"native:{uuid}"
    still_vid = vm.features.get("video-decode") == f"hw:{uuid}"
    if still_gpu or still_vid:
        return
    if str(getattr(vm, "kernel", "") or "") == guest_kernel:
        prev = vm.features.get(PREV_KERNEL_FEATURE)
        if prev in (None, "", PREV_KERNEL_DEFAULT):
            del vm.kernel
        else:
            vm.kernel = prev
        if prev is not None:
            del vm.features[PREV_KERNEL_FEATURE]


def set_gpu(
    app: Any,
    vm_name: str,
    enabled: bool,
    allow_sensitive: bool = False,
    guest_kernel: str = GUEST_KERNEL,
    kernel_dir: Optional[str] = None,
    zero_copy: bool = True,
) -> QubeGPUState:
    vm = _require_target_vm(app, vm_name, allow_sensitive=allow_sensitive)
    uuid = str(vm.uuid)
    is_dvm_tpl = bool(getattr(vm, "template_for_dispvms", False))
    if enabled:
        if str(getattr(vm, "virt_mode", "pvh")) != "pvh":
            raise ValueError(
                f"Qube '{vm_name}' uses virt_mode={vm.virt_mode}; virtio-GPU requires PVH mode"
            )
        _ensure_guest_kernel(vm, guest_kernel=guest_kernel, kernel_dir=kernel_dir)
        vm.features["virtio-gpu"] = f"native:{uuid}"
        if is_dvm_tpl:
            vm.features["virtio-gpu-dispvm"] = f"native:{uuid}"
        # A disposable gets it with the other features of its template
        if zero_copy:
            vm.features[ZERO_COPY_FEATURE] = "1"
        elif ZERO_COPY_FEATURE in vm.features:
            del vm.features[ZERO_COPY_FEATURE]
    else:
        for feat in ("virtio-gpu", "virtio-gpu-dispvm", ZERO_COPY_FEATURE):
            if feat in vm.features:
                del vm.features[feat]
        _maybe_restore_kernel(vm, guest_kernel=guest_kernel)
    st = get_qube_state(vm)
    st.restart_needed = st.is_running
    return st


def set_video_decode(
    app: Any,
    vm_name: str,
    enabled: bool,
    allow_sensitive: bool = False,
    guest_kernel: str = GUEST_KERNEL,
    kernel_dir: Optional[str] = None,
) -> QubeGPUState:
    vm = _require_target_vm(app, vm_name, allow_sensitive=allow_sensitive)
    uuid = str(vm.uuid)
    is_dvm_tpl = bool(getattr(vm, "template_for_dispvms", False))
    if enabled:
        if str(getattr(vm, "virt_mode", "pvh")) != "pvh":
            raise ValueError(
                f"Qube '{vm_name}' uses virt_mode={vm.virt_mode}; virtio-media requires PVH mode"
            )
        _ensure_guest_kernel(vm, guest_kernel=guest_kernel, kernel_dir=kernel_dir)
        vm.features["video-decode"] = f"hw:{uuid}"
        if is_dvm_tpl:
            vm.features["video-decode-dispvm"] = f"hw:{uuid}"
    else:
        for feat in ("video-decode", "video-decode-dispvm"):
            if feat in vm.features:
                del vm.features[feat]
        _maybe_restore_kernel(vm, guest_kernel=guest_kernel)
    st = get_qube_state(vm)
    st.restart_needed = st.is_running
    return st


def set_wayland_agent(
    app: Any, vm_name: str, enabled: bool, allow_sensitive: bool = False
) -> QubeGPUState:
    vm = _require_target_vm(app, vm_name, allow_sensitive=allow_sensitive)
    feat = "service.qubes-gui-agent-wayland"
    if enabled:
        vm.features[feat] = "1"
    else:
        if feat in vm.features:
            del vm.features[feat]
    st = get_qube_state(vm)
    st.restart_needed = st.is_running
    return st


def unblock(app: Any, vm_name: str, kind: str = "all") -> None:
    if vm_name not in app.domains:
        raise ValueError(f"Qube not found: {vm_name}")
    vm = app.domains[vm_name]
    if vm_name == "dom0":
        if "gpu-hang-alarm" in vm.features:
            del vm.features["gpu-hang-alarm"]
        return
    if kind in ("gpu", "all") and "gpu-blocked" in vm.features:
        del vm.features["gpu-blocked"]
    if kind in ("video", "all") and "video-blocked" in vm.features:
        del vm.features["video-blocked"]


def validate_pci_bdf(bdf: str) -> str:
    norm = bdf.strip()
    if norm.startswith("0000:"):
        norm = norm[5:]
    norm = norm.replace(":", "_")
    if not re.fullmatch(r"[0-9a-fA-F]{2}_[0-9a-fA-F]{2}\.[0-7]", norm):
        raise ValueError(f"Invalid Qubes PCI BDF (expected e.g. 01_00.0): {bdf}")
    return norm


def _pci_sysfs_dir(q_bdf: str, sysfs_pci_root: str) -> str:
    return os.path.join(sysfs_pci_root, "0000:" + q_bdf.replace("_", ":"))


def pci_is_boot_vga(pci_bdf: str, sysfs_pci_root: str = SYSFS_PCI_ROOT) -> bool:
    dev_dir = _pci_sysfs_dir(validate_pci_bdf(pci_bdf), sysfs_pci_root)
    return _read_text(os.path.join(dev_dir, "boot_vga")) == "1"


def _require_nvidia_display(q_bdf: str, sysfs_pci_root: str, allow_boot_vga: bool) -> None:
    dev_dir = _pci_sysfs_dir(q_bdf, sysfs_pci_root)
    dev = os.path.basename(dev_dir)
    if not os.path.isdir(dev_dir):
        raise ValueError(f"PCI device {dev} not found in {sysfs_pci_root}")
    vendor = _read_text(os.path.join(dev_dir, "vendor")).lower()
    if vendor != "0x10de":
        raise ValueError(f"PCI device {dev} is not an NVIDIA device (vendor {vendor or 'unknown'})")
    pci_class = _read_text(os.path.join(dev_dir, "class")).lower()
    if not pci_class.startswith("0x030"):
        raise ValueError(
            f"PCI device {dev} is not a VGA or 3D display controller "
            f"(class {pci_class or 'unknown'})"
        )
    if not allow_boot_vga and _read_text(os.path.join(dev_dir, "boot_vga")) == "1":
        raise ValueError(
            f"PCI device {dev} is the boot VGA device that shows dom0's display; "
            "use another GPU or allow it explicitly (--allow-boot-vga)"
        )


def _snapshot_passthrough(vm: Any) -> Tuple[Dict[str, Tuple[bool, Any]], Dict[str, Any]]:
    props = {p: (_property_is_default(vm, p), getattr(vm, p, None)) for p in PASSTHROUGH_PROPERTIES}
    feats = {f: vm.features.get(f) for f in PASSTHROUGH_FEATURES}
    return props, feats


def _restore_passthrough(vm: Any, snapshot: Tuple[Dict[str, Tuple[bool, Any]], Dict[str, Any]]) -> List[str]:
    props, feats = snapshot
    failed: List[str] = []
    for prop in reversed(PASSTHROUGH_PROPERTIES):
        was_default, value = props[prop]
        try:
            if was_default:
                delattr(vm, prop)
            else:
                setattr(vm, prop, value)
        except Exception:  # restore the rest; the caller reports this one
            failed.append(prop)
    for feat, value in feats.items():
        try:
            if value is not None:
                vm.features[feat] = value
            elif feat in vm.features:
                del vm.features[feat]
        except Exception:  # restore the rest; the caller reports this one
            failed.append(feat)
    return failed


def configure_nvidia_passthrough(
    app: Any,
    vm_name: str,
    pci_bdf: str,
    allow_boot_vga: bool = False,
    runner=subprocess.run,
    sysfs_pci_root: str = SYSFS_PCI_ROOT,
) -> None:
    vm = _require_target_vm(app, vm_name, allow_sensitive=False)
    if getattr(vm, "klass", "") == "DispVM" or getattr(vm, "template_for_dispvms", False):
        raise ValueError(
            f"Refusing PCI passthrough on disposable or disposable template '{vm_name}'; "
            "use a dedicated StandaloneVM or AppVM"
        )
    if vm.is_running():
        raise ValueError(f"Shut down '{vm_name}' before configuring PCI passthrough")
    q_bdf = validate_pci_bdf(pci_bdf)
    _require_nvidia_display(q_bdf, sysfs_pci_root, allow_boot_vga)
    snapshot = _snapshot_passthrough(vm)
    try:
        for feat in PASSTHROUGH_FEATURES:
            if feat in vm.features:
                del vm.features[feat]
        vm.virt_mode = "hvm"
        vm.kernel = ""
        if int(getattr(vm, "memory", 0) or 0) < 4096:
            vm.memory = 4096
        # The device pins guest memory for DMA, so qmemman must not balance it
        vm.maxmem = 0
        runner(
            [
                "qvm-pci",
                "attach",
                "--persistent",
                "-o",
                "no-strict-reset=true",
                "--",
                vm_name,
                f"dom0:{q_bdf}",
            ],
            check=True,
        )
    except Exception as exc:
        failed = _restore_passthrough(vm, snapshot)
        if failed:
            raise RuntimeError(
                f"PCI passthrough setup of '{vm_name}' failed ({exc}); "
                f"could not restore: {', '.join(failed)}"
            ) from exc
        raise


def parse_gpu_bdf(bdf: str) -> str:
    """BDF, the PCI address of a GPU in dom0 as rd.qubes.hide_pci takes it:
    bus:device.function in lowercase hexadecimal digits"""
    if not re.fullmatch(r"[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]", bdf):
        raise ValueError(
            "Invalid PCI BDF (expected bus:device.function in lowercase "
            f"hexadecimal digits, such as 03:00.0): {bdf!r}"
        )
    return bdf


def _driver_of(dev_dir: str) -> str:
    link = os.path.join(dev_dir, "driver")
    return os.path.basename(os.readlink(link)) if os.path.islink(link) else ""


def _is_display(dev_dir: str) -> bool:
    return _read_text(os.path.join(dev_dir, "class")).lower().startswith("0x03")


def _shows_a_display(dev_dir: str) -> bool:
    """Whether a connector of the DRM device of the PCI device at DEV_DIR has
    a display connected"""
    statuses = glob.glob(os.path.join(dev_dir, "drm", "card[0-9]*", "card[0-9]*-*", "status"))
    return any(_read_text(status) == "connected" for status in statuses)


def _root_read(runner, path: str) -> Optional[str]:
    """The text of PATH, which only root may read; None without it"""
    proc = runner(
        ["sudo", "cat", "--", path], check=False, capture_output=True, text=True
    )
    return proc.stdout if proc.returncode == 0 else None


def _root_exists(runner, path: str) -> bool:
    """Whether PATH exists, which only root may see. A probe that fails
    raises, so that a failure is never taken for absence."""
    directory, name = os.path.split(path)
    proc = runner(
        ["sudo", "find", directory, "-mindepth", "1", "-maxdepth", "1", "-printf", "%f\\0"],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode:
        raise RuntimeError(f"could not list {directory} as root (find exited {proc.returncode})")
    return name in proc.stdout.split("\0")


def _sbdf(device: Any) -> str:
    """The PCI address in qubesadmin's data of DEVICE, with its segment"""
    sbdf = str(getattr(device, "data", {}).get("sbdf", ""))
    return sbdf if re.fullmatch(r"[0-9a-f]{4}:.+", sbdf) else "0000:" + sbdf


def _resolve_hidden(entry: str, sysfs: str) -> str:
    """The PCI address (SBDF) of ENTRY of HIDE_PCI, as dom0's initramfs
    resolves it (resolve_dev() of 90qubes-pciback, qubes-core-admin-linux):
    a BDF, an SBDF, or a Qubes port path, BUS_DEV.FN with an optional
    SEGMENT_ in front and bridges joined by "-", whose buses count from
    their bridge's secondary bus. One that the initramfs cannot resolve stops
    dom0's boot, so it is refused."""
    if re.fullmatch(r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]", entry):
        return entry
    if re.fullmatch(r"[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]", entry):
        return "0000:" + entry
    hop = r"[0-9a-f]{2}_[0-9a-f]{2}\.[0-7]"
    match = re.fullmatch(rf"(?:([0-9a-f]{{4}})_)?({hop}(?:-{hop})*)", entry)
    unresolved = ValueError(
        f"{HIDE_PCI} holds {entry!r}, which dom0's initramfs cannot resolve and "
        "which stops its boot: fix GRUB_CMDLINE_LINUX by hand"
    )
    if match is None:
        raise unresolved
    segment = match[1] or "0000"
    hops = match[2].split("-")
    address = hops[0].replace("_", ":")
    for nxt in hops[1:]:
        try:
            with open(
                os.path.join(sysfs, f"{segment}:{address}", "secondary_bus_number"),
                encoding="ascii",
            ) as f:
                offset = int(f.read().strip())
        except (OSError, ValueError):
            raise unresolved from None
        bus, rest = nxt.split("_", 1)
        address = f"{int(bus, 16) + offset:02x}:{rest}"
    return f"{segment}:{address}"


def _last(args: List[str], *names: str) -> Optional[str]:
    """The value of the last NAME=... of the kernel arguments ARGS, for any
    of NAMES: the one that counts for the kernel's parameters and dracut's
    getarg"""
    values = [arg.split("=", 1)[1] for arg in args if "=" in arg and arg.split("=", 1)[0] in names]
    return values[-1] if values else None


def _hidden(value: Optional[str], sysfs: str) -> List[str]:
    """The addresses (SBDF) that VALUE, of a HIDE_PCI parameter, hides"""
    return [_resolve_hidden(entry, sysfs) for entry in (value or "").split(",") if entry]


def _bootable_kernels(root: str) -> List[str]:
    """The kernels that GRUB boots: each /lib/modules/<version> with a
    /boot/vmlinuz-<version>"""
    try:
        versions = os.listdir(os.path.join(root, KERNEL_MODULES))
    except OSError as err:
        raise ValueError(f"Cannot list dom0's kernels: {err}") from None
    return sorted(v for v in versions if os.path.isfile(os.path.join(root, KERNEL_IMAGE.format(v))))


def _pci_aliases(root: str, kernel: str) -> List[Tuple[str, str]]:
    """(module, PCI alias) of each loadable module of KERNEL (modules.alias)"""
    try:
        with open(os.path.join(root, MODULE_ALIASES.format(kernel)), encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError as err:
        raise ValueError(f"Cannot tell which drivers dom0's kernel {kernel} has for the GPU: {err}") from None
    found = []
    for line in lines:
        fields = line.split()
        if len(fields) == 3 and fields[0] == "alias" and fields[1].startswith("pci:"):
            found.append((fields[2], fields[1]))
    return found


def _builtin_pci_aliases(root: str, kernel: str) -> List[Tuple[str, str]]:
    """(driver, PCI alias) of each driver built into KERNEL: its
    modules.builtin.modinfo, NUL-separated DRIVER.FIELD=VALUE entries"""
    try:
        with open(os.path.join(root, BUILTIN_MODINFO.format(kernel)), "rb") as f:
            entries = f.read().decode("utf-8", "replace").split("\0")
    except OSError as err:
        raise ValueError(f"Cannot tell which drivers are built into dom0's kernel {kernel}: {err}") from None
    found = []
    for entry in entries:
        driver, sep, alias = entry.partition(".alias=")
        if sep and alias.startswith("pci:"):
            found.append((driver, alias))
    return found


def _claiming_drivers(root: str, dev_dir: str) -> List[str]:
    """The kernel modules that claim the PCI device at DEV_DIR in a kernel
    that GRUB boots: those whose PCI aliases in its modules.alias match the
    device's modalias, as modprobe matches them (fnmatch). A driver built
    into one of those kernels takes the device before module_blacklist can
    keep it off, so that is refused."""
    modalias = _read_text(os.path.join(dev_dir, "modalias"))
    if not modalias.startswith("pci:"):
        raise ValueError(f"Cannot tell which drivers dom0's kernels have for the GPU: its modalias is {modalias!r}")
    kernels = _bootable_kernels(root)
    if not kernels:
        raise ValueError(
            "Cannot tell which drivers dom0's kernels have for the GPU: no "
            "/lib/modules/<version> has a /boot/vmlinuz-<version>"
        )
    found, builtin = set(), set()
    for kernel in kernels:
        found |= {m for m, alias in _pci_aliases(root, kernel) if fnmatch.fnmatchcase(modalias, alias)}
        builtin |= {f"{d} ({kernel})" for d, alias in _builtin_pci_aliases(root, kernel) if fnmatch.fnmatchcase(modalias, alias)}
    if builtin:
        raise ValueError(
            f"dom0's kernels have {', '.join(sorted(builtin))} built in, which would "
            f"take the GPU before {MODULE_BLACKLIST} could keep it off: remove that "
            "kernel, or use one that has that driver as a module"
        )
    return sorted(found)


def _pciback_list(value: Optional[str]) -> List[re.Match]:
    """The entries of VALUE, the hide list of xen-pciback (PCIBACK_HIDE),
    which an empty list or none has none of. A list that xen-pciback cannot
    read is refused."""
    if not value:
        return []
    if not re.fullmatch(rf"(?:{PCIBACK_ENTRY.pattern})+", value):
        raise ValueError(
            f"{PCIBACK_HIDE[0]} is {value!r}, which xen-pciback cannot read: fix "
            "the kernel command line by hand"
        )
    return list(PCIBACK_ENTRY.finditer(value))


def _pciback_hides(entries: List[re.Match], sbdf: str) -> bool:
    """Whether ENTRIES, of a hide list of xen-pciback (_pciback_list), take
    the device at SBDF from dom0"""
    seg, rest = sbdf.split(":", 1)
    bus, devfn = rest.split(":")
    dev, fn = devfn.split(".")
    for entry in entries:
        e_seg, e_bus, e_dev, e_fn = entry.groups()
        if (
            int(e_seg or "0", 16) == int(seg, 16)
            and int(e_bus, 16) == int(bus, 16)
            and (e_dev is None or int(e_dev, 16) == int(dev, 16))
            and (e_fn in (None, "*") or int(e_fn, 16) == int(fn, 16))
        ):
            return True
    return False


def _loaded_modules(root: str) -> set:
    """The modules that dom0's running kernel has loaded (/proc/modules)"""
    try:
        with open(os.path.join(root, LOADED_MODULES), encoding="utf-8") as f:
            return {line.split()[0] for line in f if line.strip()}
    except OSError as err:
        raise ValueError(f"Cannot tell which modules dom0 has loaded: {err}") from None


def _edit_cmdline(defaults: str, bdf: str, drivers: List[str], sysfs: str) -> Tuple[Optional[str], str]:
    """DEFAULTS, the text of /etc/default/grub, with BDF in the HIDE_PCI and
    DRIVERS in the MODULE_BLACKLIST parameter of GRUB_CMDLINE_LINUX, each
    merged into the one that it has, or None if it has them already in some
    form; and the value of GRUB_CMDLINE_LINUX then"""
    lines = defaults.splitlines(keepends=True)
    found = [n for n, line in enumerate(lines) if line.startswith("GRUB_CMDLINE_LINUX=")]
    match = None
    if len(found) == 1:
        match = re.fullmatch(r'GRUB_CMDLINE_LINUX="([^"\\$`]*)"\n?', lines[found[0]])
    if match is None:
        raise ValueError(
            '/etc/default/grub has no single GRUB_CMDLINE_LINUX="..." line that '
            f"this tool can edit: add {HIDE_PCI}={bdf} and "
            f"{MODULE_BLACKLIST}={','.join(drivers)} to it by hand"
        )
    value = match[1]
    args = value.split()
    for name in (HIDE_PCI, MODULE_BLACKLIST):
        if sum(arg.startswith(name + "=") for arg in args) > 1:
            raise ValueError(
                f"GRUB_CMDLINE_LINUX has {name} more than once, and only the last "
                "one counts: merge them by hand"
            )
    hide, blacklist = _last(args, HIDE_PCI), _last(args, MODULE_BLACKLIST)
    entries = [e for e in (hide or "").split(",") if e]
    if "0000:" + bdf not in _hidden(hide, sysfs):
        entries.append(bdf)
    modules = [m for m in (blacklist or "").split(",") if m]
    modules += [d for d in drivers if d not in modules]
    for name, old, new in (
        (HIDE_PCI, hide, ",".join(entries)),
        (MODULE_BLACKLIST, blacklist, ",".join(modules)),
    ):
        if old is None:
            value = f"{value.rstrip()} {name}={new}".lstrip()
        elif old != new:
            word = r"(?<!\S)" + re.escape(f"{name}={old}") + r"(?!\S)"
            value = re.sub(word, lambda _: f"{name}={new}", value, count=1)
    if value == match[1]:
        return None, value
    lines[found[0]] = f'GRUB_CMDLINE_LINUX="{value}"\n'
    return "".join(lines), value


def _cmdline_problems(
    args: str,
    bdf: str,
    drivers: List[str],
    bound: Dict[str, str],
    shown: List[str],
    sysfs: str,
    force: bool,
) -> List[str]:
    """Why dom0 must not boot with the kernel arguments ARGS, by what counts
    of them, the last HIDE_PCI, the last MODULE_BLACKLIST and the last
    PCIBACK_HIDE: HIDE_PCI must hide BDF, and MODULE_BLACKLIST keep DRIVERS
    off; no display controller that dom0 keeps, by both lists, may lose its
    driver (BOUND: the driver of each, by its address); and, unless FORCE,
    dom0 must keep one of SHOWN, the controllers with a display
    connected"""
    words = args.split()
    try:
        hidden = _hidden(_last(words, HIDE_PCI), sysfs)
        pciback = _pciback_list(_last(words, *PCIBACK_HIDE))
        taken = set(hidden) | {s for s in bound if _pciback_hides(pciback, s)}
    except ValueError as err:
        return [str(err)]
    blacklist = (_last(words, MODULE_BLACKLIST) or "").split(",")
    problems = []
    if "0000:" + bdf not in hidden:
        problems.append(f"its {HIDE_PCI} does not hide {bdf}")
    lacking = [d for d in drivers if d not in blacklist]
    if lacking:
        problems.append(f"its {MODULE_BLACKLIST} lacks {','.join(lacking)}")
    for sbdf, driver in bound.items():
        if sbdf not in taken and driver in blacklist:
            problems.append(
                f"dom0's display controller {sbdf[len('0000:'):]} uses {driver}, which "
                "dom0 would no longer load"
            )
    kept = [s for s in shown if s not in taken and bound[s] not in blacklist]
    if not kept and not force:
        problems.append(
            "dom0 would keep no display controller with a display connected: "
            "pass --force if dom0 does not need one"
        )
    return problems


def _config_problems(text: str, check) -> List[str]:
    """Why dom0 must not boot with GRUB's configuration TEXT: what CHECK says
    of the kernel arguments of each of its kernel lines, or that it has none"""
    problems = []
    lines = list(KERNEL_LINE.finditer(text))
    for number, match in enumerate(lines, 1):
        problems += [f"kernel line {number}: {p}" for p in check(match["args"])]
    return problems if lines else ["it has no kernel line"]


def _efi_stub(text: str) -> Optional[Tuple[str, str]]:
    """(UUID, prefix) if TEXT is the stub that the R4.3 installer writes to
    the EFI system partition: a configfile of PREFIX/grub.cfg on the file
    system with that UUID; None for anything else"""
    lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in lines if line and not line.startswith("#")]
    if len(lines) != 4:
        return None
    search = re.fullmatch(
        r"search --no-floppy (?:--root-dev-only )?--fs-uuid --set=dev ([0-9A-Fa-f-]+)",
        lines[0],
    )
    prefix = re.fullmatch(r"set prefix=\(\$dev\)(/grub2|/boot/grub2)", lines[1])
    if search is None or prefix is None:
        return None
    if lines[2:] != ["export $prefix", "configfile $prefix/grub.cfg"]:
        return None
    return search[1].lower(), prefix[1]


class _RootFiles:
    """Changes to root's files in dom0, through sudo. Each new content goes
    into a file of its own in the file's directory, which only root may read
    (staging(), mktemp), gets the old file's mode and owner, and replaces
    the old file in one rename (install()). Each file is backed up first,
    into a file of its own beside it, and counts as changed only once its
    backup is complete. undo() puts every changed file back, in reverse, by
    renaming its backup over it; done() removes the backups that only undo()
    needs."""

    def __init__(self, runner, out):
        self.runner = runner
        self.out = out
        #: (path, its backup or None for a new file, whether to keep it)
        self.changed: List[Tuple[str, Optional[str], bool]] = []

    def _mktemp(self, template: str) -> str:
        proc = self.runner(
            ["sudo", "mktemp", "--", template], check=True, capture_output=True, text=True
        )
        path = proc.stdout.strip()
        if not path.startswith(template[: -len("XXXXXXXX")]):
            raise RuntimeError(f"mktemp made {path!r} for {template}")
        return path

    def staging(self, path: str) -> str:
        directory, name = os.path.split(path)
        return self._mktemp(os.path.join(directory, f".{name}.qubes-virtgpu-new.XXXXXXXX"))

    def _note(self, path: str, keep: bool) -> None:
        if not _root_exists(self.runner, path):
            self.changed.append((path, None, False))
            return
        backup = self._mktemp(f"{path}.qubes-virtgpu-backup.XXXXXXXX")
        if self.runner(["sudo", "cp", "-p", "--", path, backup], check=False).returncode:
            self.runner(["sudo", "rm", "-f", "--", backup], check=False)
            raise RuntimeError(f"could not back up {path}")
        self.changed.append((path, backup, keep))

    def install(self, path: str, staging: str, keep_backup: bool = False) -> Optional[str]:
        """Replace PATH with STAGING; the backup, if PATH existed"""
        self._note(path, keep_backup)
        backup = self.changed[-1][1]
        if backup:
            self.runner(["sudo", "chmod", f"--reference={backup}", "--", staging], check=True)
            self.runner(["sudo", "chown", f"--reference={backup}", "--", staging], check=True)
        else:
            self.runner(["sudo", "chmod", "0644", "--", staging], check=True)
        self.runner(["sudo", "mv", "-f", "-T", "--", staging, path], check=True)
        return backup

    def write(self, path: str, content: str, keep_backup: bool = False) -> Optional[str]:
        """Replace PATH with CONTENT; the backup, if PATH existed"""
        staging = self.staging(path)
        try:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", prefix="qubes-virtgpu-"
            ) as tmp:
                tmp.write(content)
                tmp.flush()
                self.runner(["sudo", "cp", "--", tmp.name, staging], check=True)
            return self.install(path, staging, keep_backup)
        except BaseException:
            self.runner(["sudo", "rm", "-f", "--", staging], check=False)
            raise

    def undo(self) -> None:
        """Put every changed file back, in reverse: its backup takes its place
        in one rename, which needs no room. A backup whose file could not be
        put back stays, and so does its name in the output."""
        for path, backup, _ in reversed(self.changed):
            try:
                if backup:
                    self.runner(["sudo", "mv", "-f", "-T", "--", backup, path], check=True)
                else:
                    self.runner(["sudo", "rm", "-f", "--", path], check=True)
            except (OSError, RuntimeError, subprocess.CalledProcessError):
                kept = f": it is in {backup}" if backup else ""
                self.out(f"setup-sys-gpu: could not put {path} back{kept}")
            else:
                self.out(f"setup-sys-gpu: put {path} back")
        self.changed = []

    def done(self) -> None:
        for _, backup, keep in self.changed:
            if backup and not keep:
                self.runner(["sudo", "rm", "-f", "--", backup], check=False)


def _driver_domain_problems(vm: Any, template: Optional[str]) -> List[str]:
    """Why the existing qube VM cannot be the GPU driver domain"""
    problems = []
    klass = getattr(vm, "klass", "")
    if klass not in ("AppVM", "StandaloneVM"):
        problems.append(f"it is a {klass or 'qube without a class'}, not an AppVM or StandaloneVM")
    if getattr(vm, "template_for_dispvms", False):
        problems.append("it is a disposable template")
    if str(getattr(vm, "virt_mode", "")) != "hvm":
        problems.append(f"its virt_mode is {getattr(vm, 'virt_mode', None)}, not hvm")
    if _parse_int(getattr(vm, "maxmem", None), -1) != 0:
        problems.append(
            f"its maxmem is {getattr(vm, 'maxmem', None)}: the GPU needs fixed memory, maxmem 0"
        )
    netvm = getattr(vm, "netvm", None)
    if netvm:
        netvm_name = getattr(netvm, "name", netvm)
        problems.append(f"its netvm is {netvm_name}: a GPU driver domain has none")
    if getattr(vm, "provides_network", False):
        problems.append("it provides network")
    wanted = [feature for feature in GPU_FEATURES if vm.features.get(feature)]
    if wanted:
        problems.append(
            f"it asks for a virtio GPU or video decoder itself ({', '.join(wanted)})"
        )
    tpl = getattr(getattr(vm, "template", None), "name", None)
    if template and klass == "AppVM" and tpl != template:
        problems.append(f"its template is {tpl}, not {template}")
    return problems


def _gpu_assignments(app: Any, device: Any, name: str, gpus: List[Any]) -> Tuple[Optional[Any], List[str]]:
    """The required assignment of the qube NAME that holds DEVICE, dom0's
    GPU, by its port and its own identity, if it has one; and why the
    assignments of the qubes do not leave NAME the only holder of DEVICE and
    DEVICE its only GPU: every other assignment of that port or that device,
    of any qube (a wildcard, another device at that port, another qube), one
    that relaxes how Xen guards the device (RELAXED_OPTIONS), and one of
    NAME's that holds another of GPUS, dom0's display controllers. The
    devices that a running qube has attached count like its assignments,
    but for NAME's attachment of DEVICE itself, unless it relaxes Xen's
    guard."""
    held, problems = None, []
    for vm in app.domains:
        pci = vm.devices["pci"]
        entries = [(a, True) for a in pci.get_assigned_devices()]
        if vm.is_running():
            entries += [(a, False) for a in pci.get_attached_devices()]
        for assignment, is_assigned in entries:
            mode = getattr(getattr(assignment, "mode", None), "value", "assigned")
            what = f"{vm.name} has dom0:{assignment.port_id}:{assignment.device_id} ({mode})"
            from_dom0 = getattr(assignment.backend_domain, "name", None) == "dom0"
            same_port = from_dom0 and assignment.port_id == device.port_id
            if same_port or assignment.matches(device):
                relaxed = [o for o in RELAXED_OPTIONS if assignment.options.get(o)]
                own = vm.name == name and same_port and assignment.device_id == device.device_id
                if relaxed:
                    problems.append(f"{what} with {', '.join(relaxed)}")
                elif own and is_assigned and assignment.required and held is None:
                    held = assignment
                elif not (own and not is_assigned):
                    problems.append(what)
            elif vm.name == name and any(assignment.matches(g) for g in gpus):
                problems.append(f"{what}, another GPU: a driver domain holds one")
    return held, problems


def _attached_live(vm: Any, device: Any) -> bool:
    return any(a.matches(device) for a in vm.devices["pci"].get_attached_devices())


def _announces(announcer: Any) -> bool:
    """Whether ANNOUNCER, by itself or through its template, announces
    qubes.VirtGPUControl"""
    return announcer.features.check_with_template(DRIVER_DOMAIN_RPC, None) == "1"


def _recheck(
    app: Any,
    bdf: str,
    device: Any,
    name: str,
    template: Optional[str],
    sysfs: str,
    announce: bool,
) -> List[str]:
    """Why the qube NAME cannot serve DEVICE, dom0's GPU at BDF, as it is
    now: from a new list of the qubes and of dom0's devices, and with
    ANNOUNCE, that it announces qubes.VirtGPUControl"""
    app.domains.clear_cache()
    dom0 = app.domains["dom0"]
    dom0.devices["pci"].clear_cache()
    exposed = {_sbdf(d): d for d in dom0.devices["pci"].get_exposed_devices()}
    now = exposed.get("0000:" + bdf)
    if now is None or (now.port_id, now.device_id) != (device.port_id, device.device_id):
        what = "no device" if now is None else f"{now.device_id} at dom0:{now.port_id}"
        return [f"dom0 has {what} now, not {device.device_id} at dom0:{device.port_id} ({bdf})"]
    if name not in app.domains:
        return [f"there is no {name} now"]
    vm = app.domains[name]
    vm.devices["pci"].clear_cache()
    gpus = [d for s, d in exposed.items() if s != "0000:" + bdf and _is_display(os.path.join(sysfs, s))]
    held, reasons = _gpu_assignments(app, now, name, gpus)
    reasons = _driver_domain_problems(vm, template) + reasons
    if held is None:
        reasons.append(f"{name} does not require dom0:{now.port_id} ({now.device_id})")
    if vm.is_running() and not _attached_live(vm, now):
        reasons.append(f"{name} runs without {bdf} attached: restart it")
    if _driver_of(os.path.join(sysfs, "0000:" + bdf)) != "pciback":
        reasons.append(f"pciback does not hold {bdf}")
    if announce and not _announces(vm):
        reasons.append(f"{name} announces no qubes.VirtGPUControl")
    return reasons


def _restore_feature(features: Any, feature: str, earlier: Optional[str]) -> str:
    """Give FEATURE back its EARLIER value, or remove it if it had none"""
    if earlier is None:
        del features[feature]
        return f"removed {feature}"
    features[feature] = earlier
    return f"set {feature} back to {earlier!r}"


def _unassign(app: Any, name: str, assignment: Any) -> str:
    """Remove ASSIGNMENT from the qube NAME, and check that it is gone"""
    pci = app.domains[name].devices["pci"]
    pci.unassign(assignment)
    pci.clear_cache()
    if assignment in list(pci.get_assigned_devices()):
        raise RuntimeError(f"{name} still has dom0:{assignment.port_id}")
    return f"removed the assignment of dom0:{assignment.port_id} from {name}"


@contextlib.contextmanager
def _setup_locked(root: str):
    """Hold the lock of setup-sys-gpu: one run plans and changes at a time.
    The package provides the lock file (tmpfiles.d), so that no run, a dry
    one included, creates anything to take it; flock needs no more than
    reading it, which every user of group qubes may."""
    path = os.path.join(root, SETUP_LOCK)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    except FileNotFoundError:
        raise ValueError(
            f"/{SETUP_LOCK} is missing: reinstall qubes-virtgpu-manager, or run "
            "'sudo systemd-tmpfiles --create qubes-virtgpu-manager.conf'"
        ) from None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError(
                "Another qubes-virtgpu-ctl setup-sys-gpu runs: try again once it ended"
            ) from None
        yield
    finally:
        os.close(fd)


def setup_sys_gpu(
    app: Any,
    bdf: str,
    name: str = SYS_GPU_NAME,
    template: Optional[str] = None,
    set_default: bool = False,
    force: bool = False,
    dry_run: bool = False,
    runner=subprocess.run,
    root: str = "/",
    out=print,
) -> str:
    """Prepare the qube NAME as the GPU driver domain of the GPU at BDF in
    dom0, in two phases around a reboot of dom0, which gives the GPU away
    only at its boot. SETUP_REBOOT once the first is done, SETUP_DONE once
    the second is.

    Under the lock of setup-sys-gpu, checks everything first, then prints
    and runs each step that is not done yet, or with DRY_RUN only prints it.
    The first phase: create the qube (HVM, fixed memory, no netvm) or reuse
    a suitable one; assign it the GPU, by its port and its own identity, as
    required; and add BDF to rd.qubes.hide_pci and the GPU's drivers to
    module_blacklist in GRUB_CMDLINE_LINUX, after a backup, and have GRUB's
    configuration regenerated, which must then hide the GPU on each of its
    kernel lines and leave dom0 a display. The second phase, on a boot that
    gave the GPU away as the first prepared it (pciback holds it, dom0's
    command line hides it and keeps its drivers off, none of them is loaded)
    and when no file needs changing: check the qube and its GPU again, from
    new lists, and set the qube's gpu-driver-domain; with SET_DEFAULT, check
    them again, the
    qube's announcement of qubes.VirtGPUControl included, and set dom0's
    gpu-backend-domain, last. A failure puts back everything that the run
    changed: dom0's files, the GPU's assignment and the features, each to
    what it was. ROOT is dom0's root directory, for the files and sysfs that
    these steps read and write."""
    bdf = parse_gpu_bdf(bdf)
    with _setup_locked(root):
        return _setup_sys_gpu(app, bdf, name, template, set_default, force, dry_run, runner, root, out)


def _setup_sys_gpu(app, bdf, name, template, set_default, force, dry_run, runner, root, out):
    # dom0's python3-qubesadmin, which qubes-virtgpu-ctl runs on
    from qubesadmin.device_protocol import DeviceAssignment  # pylint: disable=import-outside-toplevel

    sysfs = os.path.join(root, SYSFS_PCI_ROOT.lstrip("/"))
    dom0 = app.domains["dom0"]
    exposed = {_sbdf(d): d for d in dom0.devices["pci"].get_exposed_devices()}
    device = exposed.get("0000:" + bdf)
    if device is None:
        raise ValueError(f"{bdf} is not a PCI device of dom0: qvm-pci lists none at {bdf}")
    port = device.port_id
    gpu = os.path.join(sysfs, "0000:" + bdf)
    pci_class = _read_text(os.path.join(gpu, "class")).lower()
    if not _is_display(gpu):
        raise ValueError(
            f"{bdf} is not a display controller (PCI class {pci_class or 'unknown'})"
        )
    # The kernel says boot_vga of VGA controllers only: a 3D controller
    # cannot be the boot VGA device
    boot_vga = _read_text(os.path.join(gpu, "boot_vga")) if pci_class.startswith("0x0300") else "0"
    if boot_vga not in ("0", "1") and not force:
        raise ValueError(
            f"Cannot tell whether {bdf} is dom0's boot VGA device (boot_vga "
            f"{boot_vga or 'unreadable'}): pass --force if dom0 does not need it"
        )
    if boot_vga == "1" and not force:
        raise ValueError(
            f"{bdf} is dom0's boot VGA device, which shows dom0's display: give "
            "dom0 another GPU first, or pass --force if dom0 does not need it"
        )
    drivers = _claiming_drivers(root, gpu)
    served = [d for d in drivers if d in SERVED_DRIVERS]
    driver = _driver_of(gpu)
    if len(served) != 1 or driver not in ("", "pciback", "vfio-pci", *served):
        now = f", and drives it with {driver}" if driver else ""
        raise ValueError(
            f"A driver domain serves only a GPU that exactly one of "
            f"{', '.join(SERVED_DRIVERS)} drives, but dom0's kernel has "
            f"{', '.join(drivers) or 'no driver'} for {bdf}{now}"
        )

    # dom0's other display controllers: the driver of each that a display
    # driver drives, and those of them that show a display
    bound = {}
    for sbdf in exposed:
        dev_dir = os.path.join(sysfs, sbdf)
        used = _driver_of(dev_dir)
        if sbdf != "0000:" + bdf and _is_display(dev_dir) and used not in ("", "pciback", "vfio-pci"):
            bound[sbdf] = used
    shown = [s for s in bound if _shows_a_display(os.path.join(sysfs, s))]

    def check(args: str) -> List[str]:
        return _cmdline_problems(args, bdf, drivers, bound, shown, sysfs, force)

    defaults_path = os.path.join(root, GRUB_DEFAULTS)
    with open(defaults_path, encoding="utf-8") as f:
        defaults = f.read()
    new_defaults, cmdline = _edit_cmdline(defaults, bdf, drivers, sysfs)
    planned = check(cmdline)
    if planned:
        raise ValueError(
            f'dom0 must not boot with GRUB_CMDLINE_LINUX="{cmdline}": {"; ".join(planned)}'
        )
    out(
        f"setup-sys-gpu: {bdf} (dom0:{port}, {device.device_id}) is a GPU that "
        f"{served[0]} drives (PCI class {pci_class}); dom0 is to keep "
        f"{', '.join(drivers)} off"
    )
    # The phase: the second only on a boot that gave the GPU away as the
    # first prepares it, and only if no file needs changing (given_away)
    booted = _read_text(os.path.join(root, KERNEL_CMDLINE)).split()
    try:
        booted_hiding = "0000:" + bdf in _hidden(_last(booted, HIDE_PCI), sysfs)
    except ValueError:
        booted_hiding = False
    if booted_hiding and driver != "pciback":
        raise ValueError(
            f"dom0 booted with {HIDE_PCI} hiding {bdf}, but pciback does not "
            f"hold it ({driver or 'no driver'} does): check dom0's initramfs, "
            "whose 90qubes-pciback gives the devices of that list to pciback"
        )
    booted_blacklist = {m for m in (_last(booted, MODULE_BLACKLIST) or "").split(",") if m}
    loaded = sorted(_loaded_modules(root) & booted_blacklist)
    if loaded:
        raise ValueError(
            f"dom0 booted with {MODULE_BLACKLIST} listing {', '.join(loaded)}, but has "
            f"{', '.join(loaded)} loaded: find out how before this runs again"
        )
    booted_ready = driver == "pciback" and booted_hiding and set(drivers) <= booted_blacklist

    gpus = [d for s, d in exposed.items() if s != "0000:" + bdf and _is_display(os.path.join(sysfs, s))]
    held, problems = _gpu_assignments(app, device, name, gpus)
    if problems:
        raise ValueError(
            f"Assignments keep {name} from holding {bdf} alone: {'; '.join(problems)}. "
            f"Only {name} may have it, assigned by its port and its identity "
            f"({device.device_id}) as required, with no other GPU: remove them first "
            "(qvm-pci unassign)"
        )
    vm_steps: List[Tuple[str, Any]] = []
    #: What this run changed of the qubes, to undo on a failure: (what, how)
    undo: List[Tuple[str, Any]] = []
    created = name not in app.domains
    if created:
        tpl = template or BASE_TEMPLATE
        if tpl not in app.domains or getattr(app.domains[tpl], "klass", "") != "TemplateVM":
            raise ValueError(f"Template '{tpl}' not found: install it or pass --template")
        create = [
            "qvm-create", "--class", "AppVM", "--template", tpl,
            "--label", SYS_GPU_LABEL, "--", name,
        ]

        def make_driver_domain() -> None:
            runner(create, check=True)
            app.domains.clear_cache()
            vm = app.domains[name]
            vm.virt_mode = "hvm"
            vm.memory = SYS_GPU_MEMORY
            vm.maxmem = 0
            vm.netvm = None

        vm_steps.append(
            (
                f"create {name} as an HVM AppVM of {tpl} with {SYS_GPU_MEMORY} MiB of "
                f"fixed memory (maxmem 0) and no netvm: {' '.join(create)}",
                make_driver_domain,
            )
        )
        holder = f"the template {tpl}"
        announcer = app.domains[tpl]
    else:
        vm = app.domains[name]
        problems = _driver_domain_problems(vm, template)
        if problems:
            raise ValueError(
                f"'{name}' cannot be the GPU driver domain: {'; '.join(problems)}. "
                "Fix it, or pass another --name"
            )
        if vm.is_running() and not (held and _attached_live(vm, device)):
            raise ValueError(
                f"'{name}' runs without {bdf} attached: shut it down, so that it "
                "starts with its GPU"
            )
        tpl_vm = getattr(vm, "template", None)
        holder = f"the template {tpl_vm.name}" if tpl_vm is not None else name
        announcer = vm
        out(f"setup-sys-gpu: reusing {name}, a suitable driver domain")
    if held:
        out(f"setup-sys-gpu: done already: {name} requires dom0:{port} ({device.device_id})")
    else:

        def assign_gpu() -> None:
            pci = app.domains[name].devices["pci"]
            # The identity that the checks saw, not whatever the port holds now
            assignment = DeviceAssignment(device, mode="required")
            pci.assign(assignment)
            undo.append((f"the assignment of dom0:{port} to {name}", lambda: _unassign(app, name, assignment)))
            pci.clear_cache()
            now, problems = _gpu_assignments(app, device, name, gpus)
            if now is None or problems:
                raise RuntimeError(
                    f"{name} does not hold dom0:{port} ({device.device_id}) as required "
                    f"after its assignment: {'; '.join(problems) or 'it is not assigned'}"
                )

        vm_steps.append(
            (
                f"assign {bdf} ({device.device_id}) to {name}, by its port and its "
                "identity, as required for its every start",
                assign_gpu,
            )
        )

    files = _RootFiles(runner, out)
    file_steps: List[Tuple[str, Any]] = []
    if new_defaults is None:
        out(f"setup-sys-gpu: done already: GRUB_CMDLINE_LINUX hides {bdf} and keeps {', '.join(drivers)} off")
    else:

        def edit_defaults() -> None:
            with open(defaults_path, encoding="utf-8") as f:
                if f.read() != defaults:
                    raise RuntimeError(f"{defaults_path} changed while this ran")
            backup = files.write(defaults_path, new_defaults, keep_backup=True)
            out(f"setup-sys-gpu: the old {defaults_path} is in {backup}")

        file_steps.append(
            (
                f"back up {defaults_path}, and set its GRUB_CMDLINE_LINUX to \"{cmdline}\"",
                edit_defaults,
            )
        )
    configs = [os.path.join(root, GRUB_CONFIG)]
    if os.path.isdir(os.path.join(root, EFI_FIRMWARE)):
        efi_config = os.path.join(root, EFI_GRUB_CONFIG)
        text = _root_read(runner, efi_config)
        stub = _efi_stub(text) if text is not None else None
        if stub is not None:
            findmnt = ["findmnt", "-n", "-o", "TARGET,UUID", "--target"]
            proc = runner(
                findmnt + [os.path.join(root, "boot/grub2")],
                check=False,
                capture_output=True,
                text=True,
            )
            fields = proc.stdout.split() if proc.returncode == 0 else []
            target = fields[0] if len(fields) == 2 else ""
            expected = "/" + os.path.relpath("boot/grub2", target.lstrip("/") or ".")
            if fields[1:] != [stub[0]] or stub[1] != expected:
                raise ValueError(
                    f"{efi_config} loads {stub[1]}/grub.cfg from the file system "
                    f"{stub[0]}, not {GRUB_CONFIG}: add {bdf} to {HIDE_PCI} in its boot "
                    "entry by hand"
                )
        elif text is not None and re.search(r"^\s*menuentry\b", text, re.M):
            # A whole configuration, not the stub of the R4.3 installer: it
            # needs the parameters too
            configs.append(efi_config)
        else:
            what = (
                "missing"
                if text is None
                else "neither the stub of the R4.3 installer nor a configuration"
            )
            raise ValueError(
                f"dom0 boots with EFI, but {efi_config} is {what}: add {bdf} to "
                f"{HIDE_PCI} in the kernel command line of its boot entry by hand"
            )
    for config in configs:
        if new_defaults is None:
            current = _root_read(runner, config)
            if current is not None and not _config_problems(current, check):
                out(f"setup-sys-gpu: done already: every kernel line of {config} is fit to boot")
                continue

        def regenerate(config=config) -> None:
            staging = files.staging(config)
            try:
                runner(["sudo", "grub2-mkconfig", "-o", staging], check=True)
                text = _root_read(runner, staging)
                if text is None:
                    raise RuntimeError(f"could not read {staging}")
                problems = _config_problems(text, check)
                if problems:
                    raise RuntimeError(
                        f"grub2-mkconfig wrote a {config} that dom0 must not boot with: "
                        f"{'; '.join(problems)}"
                    )
                if text == _root_read(runner, config):
                    runner(["sudo", "rm", "-f", "--", staging], check=False)
                    out(f"setup-sys-gpu: {config} is as grub2-mkconfig writes it already")
                    return
                files.install(config, staging)
            except BaseException:
                runner(["sudo", "rm", "-f", "--", staging], check=False)
                raise

        file_steps.append(
            (
                f"have grub2-mkconfig write a new {config}, check that each of its kernel "
                f"lines hides {bdf}, keeps {', '.join(drivers)} off and leaves dom0 a "
                "display, and put it in place",
                regenerate,
            )
        )

    given_away = booted_ready and not file_steps
    late_steps: List[Tuple[str, Any]] = []
    if given_away:
        features_vm = None if created else app.domains[name]
        if features_vm is not None and features_vm.features.get("gpu-driver-domain") == "1":
            out(f"setup-sys-gpu: done already: {name}'s gpu-driver-domain is 1")
        else:

            def authorise() -> None:
                reasons = _recheck(app, bdf, device, name, template, sysfs, announce=False)
                if reasons:
                    raise RuntimeError(f"{name} may not serve as a driver domain: {'; '.join(reasons)}")
                features = app.domains[name].features
                earlier = features.get("gpu-driver-domain")
                features["gpu-driver-domain"] = "1"
                undo.append(
                    (
                        f"{name}'s gpu-driver-domain",
                        lambda: _restore_feature(features, "gpu-driver-domain", earlier),
                    )
                )

            late_steps.append(
                (f"check {name} and its GPU again, and set its gpu-driver-domain to 1", authorise)
            )
        if set_default and dom0.features.get(GPU_BACKEND_FEATURE) == name:
            out(f"setup-sys-gpu: done already: dom0's gpu-backend-domain is {name}")
        elif set_default:
            if not _announces(announcer):
                raise ValueError(
                    f"{holder} announces no qubes.VirtGPUControl: install "
                    "qubes-virtgpu-driver-domain there, start it once, and run this again"
                )

            def publish() -> None:
                reasons = _recheck(app, bdf, device, name, template, sysfs, announce=True)
                if not reasons and app.domains[name].features.get("gpu-driver-domain") != "1":
                    reasons.append(f"{name}'s gpu-driver-domain is not 1")
                if reasons:
                    raise RuntimeError(f"dom0's gpu-backend-domain stays unset: {'; '.join(reasons)}")
                dom0.features[GPU_BACKEND_FEATURE] = name

            late_steps.append(
                (
                    f"check {name} and its GPU again, and set dom0's gpu-backend-domain to {name}",
                    publish,
                )
            )

    total = len(vm_steps) + len(file_steps) + len(late_steps)
    numbers = iter(range(1, total + 1))
    try:
        for what, action in vm_steps + file_steps + late_steps:
            plan = "would do " if dry_run else ""
            out(f"setup-sys-gpu: {plan}step {next(numbers)}/{total}: {what}")
            if not dry_run:
                action()
    except BaseException:
        out("setup-sys-gpu: a step failed: undoing what this run changed")
        files.undo()
        for what, action in reversed(undo):
            try:
                out(f"setup-sys-gpu: {action()}")
            except Exception as err:  # pylint: disable=broad-except
                out(f"setup-sys-gpu: could not undo {what}: {err}")
        if created and name in app.domains:
            out(
                f"setup-sys-gpu: {name}, which this run created, stays, without the GPU "
                "and gpu-driver-domain: a new run reuses it"
            )
        raise
    files.done()
    if dry_run:
        out("setup-sys-gpu: dry run: nothing was changed")
    if given_away:
        if not dry_run:
            default = ", dom0's default one" if set_default else ""
            out(f"setup-sys-gpu: done: {name} is a GPU driver domain{default}")
        return SETUP_DONE
    out(
        f"setup-sys-gpu: then install qubes-virtgpu-driver-domain in {holder}, and reboot "
        f"dom0, which gives {bdf} away only at boot. After the reboot, 'lspci -k -s {bdf}' "
        f"in dom0 names pciback as the kernel driver in use, and 'lsmod' lists no "
        f"{' or '.join(drivers)}."
    )
    out(
        "setup-sys-gpu: reboot needed: run this command again after the reboot, which "
        f"checks that pciback holds {bdf} and sets {name}'s gpu-driver-domain"
        + (" and dom0's gpu-backend-domain" if set_default else "")
    )
    return SETUP_REBOOT


def qubes_desktop_users() -> List[str]:
    """Return the dom0 desktop users: members of group qubes with UID >= 1000."""
    try:
        members = grp.getgrnam("qubes").gr_mem
    except KeyError:
        return []
    users = []
    for member in members:
        try:
            uid = pwd.getpwnam(member).pw_uid
        except KeyError:
            continue
        if uid >= 1000:
            users.append(member)
    return sorted(users)


def setup_example_qubes(
    app: Any,
    enable_video: Optional[bool] = None,
    offline_first: bool = True,
    runner=subprocess.run,
) -> Dict[str, str]:
    host = detect_host_gpu(app)
    want_video = host.video_decode_supported if enable_video is None else bool(enable_video)

    if EXAMPLE_TEMPLATE not in app.domains:
        if BASE_TEMPLATE not in app.domains:
            raise RuntimeError(
                f"Base template '{BASE_TEMPLATE}' not found; install {BASE_TEMPLATE} first"
            )
        runner(["qvm-clone", "--", BASE_TEMPLATE, EXAMPLE_TEMPLATE], check=True)

    setup_cmd = ["qubes-virtgpu-setup-template"]
    if offline_first:
        setup_cmd.append("--offline-first")
    setup_cmd.extend(["--", EXAMPLE_TEMPLATE])
    runner(setup_cmd, check=True)
    runner(["qvm-shutdown", "--wait", "--", EXAMPLE_TEMPLATE], check=True)

    default_netvm = "sys-firewall" if "sys-firewall" in app.domains else ""

    if EXAMPLE_APPVM not in app.domains:
        cmd = [
            "qvm-create",
            "--class",
            "AppVM",
            "--template",
            EXAMPLE_TEMPLATE,
            "--label",
            "blue",
            "--",
            EXAMPLE_APPVM,
        ]
        runner(cmd, check=True)
        if default_netvm:
            runner(["qvm-prefs", "--", EXAMPLE_APPVM, "netvm", default_netvm], check=True)
        runner(["qvm-prefs", "--", EXAMPLE_APPVM, "memory", "2048"], check=True)
        runner(["qvm-prefs", "--", EXAMPLE_APPVM, "maxmem", "4096"], check=True)

    if EXAMPLE_DVM not in app.domains:
        cmd = [
            "qvm-create",
            "--class",
            "AppVM",
            "--template",
            EXAMPLE_TEMPLATE,
            "--label",
            "purple",
            "--",
            EXAMPLE_DVM,
        ]
        runner(cmd, check=True)
        runner(["qvm-prefs", "--", EXAMPLE_DVM, "template_for_dispvms", "True"], check=True)
        if default_netvm:
            runner(["qvm-prefs", "--", EXAMPLE_DVM, "netvm", default_netvm], check=True)
        runner(["qvm-prefs", "--", EXAMPLE_DVM, "memory", "2048"], check=True)
        runner(["qvm-prefs", "--", EXAMPLE_DVM, "maxmem", "4096"], check=True)
        runner(["qvm-features", "--", EXAMPLE_DVM, "appmenus-dispvm", "1"], check=True)

    if hasattr(app.domains, "refresh_cache"):
        app.domains.refresh_cache(force=True)

    set_gpu(app, EXAMPLE_APPVM, True)
    set_gpu(app, EXAMPLE_DVM, True)
    if want_video:
        set_video_decode(app, EXAMPLE_APPVM, True)
        set_video_decode(app, EXAMPLE_DVM, True)

    menu_items = "org.mozilla.firefox.desktop Alacritty.desktop xfce4-terminal.desktop thunar.desktop qubes-virtgpu-check.desktop"
    if os.geteuid() == 0:
        # qvm-appmenus writes into the calling user's home: run it as each
        # desktop user instead of filling /root with menus nobody sees
        appmenus = [["runuser", "-u", user, "--", "qvm-appmenus"] for user in qubes_desktop_users()]
    else:
        appmenus = [["qvm-appmenus"]]
    for qname in (EXAMPLE_APPVM, EXAMPLE_DVM):
        runner(["qvm-features", "--", qname, "menu-items", menu_items], check=False)
        for cmd in appmenus:
            runner([*cmd, "--update", "--", qname], check=False)

    return {
        "template": EXAMPLE_TEMPLATE,
        "appvm": EXAMPLE_APPVM,
        "dispvm_template": EXAMPLE_DVM,
        "video_decode_enabled": str(want_video).lower(),
    }
