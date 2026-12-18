from __future__ import annotations

import glob
import grp
import os
import pwd
import re
import subprocess
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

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
#: Global properties naming the qubes that serve every other qube
GLOBAL_ROLE_PROPERTIES = ("default_dispvm", "updatevm", "clockvm", "management_dispvm")
GPU_FEATURES = ("virtio-gpu", "virtio-gpu-dispvm", "video-decode", "video-decode-dispvm")
PASSTHROUGH_PROPERTIES = ("virt_mode", "kernel", "memory", "maxmem")

VENDOR_MAP = {
    "0x1002": ("amd", "AMD Radeon"),
    "0x8086": ("intel", "Intel Graphics"),
    "0x10de": ("nvidia", "NVIDIA"),
}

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

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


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


def detect_host_gpu(
    app: Any = None,
    sysfs_drm: str = "/sys/class/drm",
    video_host_bin: str = "/usr/bin/qubes-video-host",
    video_amd_bin: str = "/usr/libexec/qubes-video-host/qubes-video-host-amd",
    video_intel_bin: str = "/usr/libexec/qubes-video-host/qubes-video-host-intel",
    va_dir: str = "/usr/lib64/qubes-video-host/dri",
    sysfs_pci: str = SYSFS_PCI_ROOT,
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
    has_intel_va = (
        os.path.isfile(os.path.join(va_dir, "iHD_drv_video.so"))
        or os.path.isfile(os.path.join(va_dir, "i965_drv_video.so"))
    ) and os.path.isfile(video_intel_bin)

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
        if video_host_installed and has_intel_va:
            video_decode_supported = True
            video_decode_note = "Intel VA-API validated AV1/VP9 decode installed (experimental, unit/fuzz-tested; not yet verified on bare-metal Intel hardware)"
        else:
            video_decode_note = "Intel GPU detected; install qubes-video-host and qubes-video-va-intel to enable HW video decode"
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
    else:
        for feat in ("virtio-gpu", "virtio-gpu-dispvm"):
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
    feats = {f: vm.features.get(f) for f in GPU_FEATURES}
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
        for feat in GPU_FEATURES:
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
