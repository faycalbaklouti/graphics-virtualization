# qubes-virtgpu-manager

Native Qubes OS R4.3 dom0 GTK3 GUI (`qubes-virtgpu-manager`) and CLI (`qubes-virtgpu-ctl`) that turn opt-in virtio-GPU 3D acceleration, hardware video decoding and the optional Wayland GUI agent on or off per qube or disposable template. The current package is `qubes-virtgpu-manager-1.0-5.fc41.noarch`.

All settings are standard Qubes Admin API properties and features (`virtio-gpu`, `virtio-gpu-dispvm`, `video-decode`, `video-decode-dispvm`, `service.qubes-gui-agent-wayland`, `kernel`), so Qube Manager, `qvm-features` and `qvm-prefs` show the same state. The tool keeps no state of its own.

## Security guardrails

- Sensitive qubes are hidden by default and need an explicit unlock plus a warning dialog (or `--allow-sensitive`) before any change: `dom0`, TemplateVMs, `sys-*`, `vault`, `default-dvm`, `whonix-*`, network-providing qubes, the updates proxy, and the qubes that the global `default_dispvm`, `updatevm`, `clockvm` and `management_dispvm` properties name.
- Enabling GPU or video decode on a disposable template (such as `default-dvm-gpu`) sets the template's own UUID-bound feature and the dom0-only `virtio-gpu-dispvm` / `video-decode-dispvm` feature. With `qubes-core-dom0` `4.3.53-1.virtgpulab5` or later, only unnamed PVH disposables started from it inherit access. Named disposables, clones and restored backups don't.
- Hardware video decode, the Wayland GUI agent and NVIDIA PCI passthrough each show a plain-English trade-off dialog first.
- The qube's kernel is switched to the guest kernel only when `qubes-virtgpu-vm-kernel` is installed. Turning the last GPU feature off restores the previous kernel, or the default kernel when the qube used the default.
- NVIDIA passthrough accepts only a detected NVIDIA VGA or 3D controller that doesn't show dom0's boot display (unless `--allow-boot-vga` is given). It refuses disposables and disposable templates, sets `maxmem` to 0 and restores every changed setting if `qvm-pci attach` fails. dom0 never loads proprietary NVIDIA modules, and 3D native contexts use `nouveau`.
- "Setup / Repair Example Qubes" run as root creates the Applications Menu entries for each dom0 desktop user (members of group `qubes`) with `runuser`, so no menus end up in `/root`.

## Verification

| Check | Result | Command |
|---|---|---|
| Backend unit tests under `-W error` | PASS (15/15) | `PYTHONPATH=components/qubes-virtgpu-manager python3 -B -W error -m unittest discover -s components/qubes-virtgpu-manager/tests -v` |
| Fedora 41 RPM build of `qubes-virtgpu-manager-1.0-5.fc41.noarch.rpm`, the same tests in the build image | PASS (15/15 on Python 3.13.9, RPM signed with `30E4355C`) | Offline `rpmbuild` in the Fedora 41 build image |
| Live bare-metal dom0 GUI walkthrough of 1.0-5 | Not run | `qubes-virtgpu-manager` on dom0 `:0` |

## What this does not show

The unit tests use fakes for `qubesadmin`, sysfs and the commands the backend runs. The GTK window, its switches and the real `qvm-*` commands are checked separately on bare-metal Qubes OS R4.3.2.
