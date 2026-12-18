# Independent Adversarial Review (Round 2): Qubes OS R4.3.2 virtio-GPU `r10.2`

Reviewer: independent adversarial review (`gemini/gemini-4-neon`, strictly read-only)
Date: 2026-12-18
Verdict: `PASS-WITH-FINDINGS` (0 BLOCKER, 0 HIGH, 0 MEDIUM, 3 LOW, 3 NIT)

Every Round 1 finding (`HIGH-1..4`, `MEDIUM-1..7`, `LOW-1..6`, `NIT-1..3`) is resolved in the inspected code, patches, packaging scripts, clean-install E2E logs, and public docs. No security regression or high-severity defect was found in the new changes, including the single-line `qubes.VMShell` fix in `qubes-virtgpu-setup-template`.

## Round 1 Finding Closure Table

| Round 1 ID | Status | Round 2 Verification Evidence |
|---|---|---|
| HIGH-1 | RESOLVED | `core-dom0-dispvm-optin.patch` (`b456fdfa...`) and `qubes/ext/virtio_gpu.py` enforce `isinstance(vm, qubes.vm.dispvm.DispVM)`, `auto_cleanup=True`, and `virt_mode == "pvh"` in `on_domain_pre_spawn`; upstream `qubes/vm/qubesvm.py` confirms `domain-pre-spawn` fires before `_update_libvirt_domain()`. Covered by `TC_90_VirtioGPUDispVMOptIn/test_070` and `test_071`. |
| HIGH-2 | RESOLVED | `backend.py:349-428` validates sysfs device existence, `vendor == 0x10de`, `class` `0x030*`, and `boot_vga != 1` (unless `--allow-boot-vga`), refuses `DispVM` and `template_for_dispvms`, sets `vm.maxmem = 0`, and snapshots/restores properties and GPU features on attach failure. `bin/qubes-virtgpu-ctl:125-134` catches `ValueError`, `OSError`, `RuntimeError`, `CalledProcessError`, and `QubesException` without tracebacks. Verified via 15/15 backend unit tests and mocked CLI checks. |
| HIGH-3 | RESOLVED | `qubes-virtgpu-firstboot-examples.service` orders `After=initial-setup.service initial-setup-graphical.service qubesd.service qubes-virtgpu-lab-key-import.service` with no `RemainAfterExit=yes`; `qubes-virtgpu-firstboot-examples` defers without stamping while Initial Setup is active or while `fedora-44-xfce` or `sys-firewall` is missing. `backend.py:431-484` runs `runuser -u <user> -- qvm-appmenus --update` per UID>=1000 `qubes`-group user when root. Proven in `clean-install-firstboot-and-updates.txt` (`FIRSTBOOT_EXAMPLES_AUTO_CREATED_AUTOMATICALLY=OK`, `/home/user/.local/share/qubes-appmenus/{default-dvm-gpu,gpu-test}` owned by `user:user`, `USER_APPMENUS_NOT_ROOT_PASS=OK`). |
| HIGH-4 | RESOLVED | All four public docs match `glmark2` Score `1108` at `640x480` (`gpu-test-benchmarks.txt`) and `1,200 FPS` / Score `1199` at `480x360` (visually confirmed in `02-alacritty-vkcube-glmark2.png`), explicitly disclose bare-metal AMD `amdvirtio2` vs shipped `gpuvirtio4`, accurately separate template-wide `/etc/firefox/policies/policies.json` from `/dev/dri/renderD128`-gated `/etc/profile.d/qubes-virtgpu.sh`, and back clean-install claims with `clean-install-firstboot-and-updates.txt`. |
| MEDIUM-1 | RESOLVED | `bin/qubes-virtgpu-manager:256` constructs a fresh `qubesadmin.Qubes()` inside the background worker thread in `_on_setup_examples`. |
| MEDIUM-2 | RESOLVED | `bin/qubes-virtgpu-manager:231-235` prompts `backend.TRADEOFF_WAYLAND_SENSITIVE` before `backend.TRADEOFF_WAYLAND` when enabling Wayland on a sensitive qube. |
| MEDIUM-3 | RESOLVED | `backend.py:258-287` records `PREV_KERNEL_DEFAULT = "__DEFAULT__"` via `_property_is_default(vm, "kernel")` and restores default inheritance via `del vm.kernel`; covered by `test_default_kernel_restored_as_default_not_pinned`. |
| MEDIUM-4 | RESOLVED | `core-dom0-dispvm-optin.patch` includes the full `qubes/tests/ext_virtio_gpu.py` diff (13 `TC_90` tests), and `core-dom0-dispvm-tests.txt` includes the exact unittest command, matching patch SHA-256 (`b456fdfa...`), all 13 `TC_90` tests passing, and `Ran 99 tests in 4.699s` / `OK (skipped=1)` / `exit status: 0`. |
| MEDIUM-5 | RESOLVED | `PRIVACY-SCAN.txt` reconciles the single benign comment string in the preserved byte-identical `r10-rc5` `qubes-video-host-amd` binary (`3e6d7d7c`) against `video-multi/35-verify.log`, and all public docs report the reconciliation transparently. |
| MEDIUM-6 | RESOLVED | `build-r102-final.sh` supersedes `build-and-sign-r102.sh` with final EVRs (`virtgpulab5`, `1.0-5`, `10.2-3`, `1.0-13`/`1.0-14`, `1.0-3`), and specs include complete changelogs. |
| MEDIUM-7 | RESOLVED | RPM counts consistently report `39` `dom0-fc41`, `17` `vm-fc44`, `7` `fedora-fc44-agent-deps` (`63` total, `12 of 63` > 10 MiB) across `PRIVACY-SCAN.txt`, `packaging-build-and-behaviour-tests-r10.2-final.txt`, `live-https-and-radicle-clone-r10.2.txt`, and all four docs. |
| LOW-1 | RESOLVED | `on_domain_pre_spawn` requires `virt_mode == "pvh"`; covered by `TC_90_VirtioGPUDispVMOptIn/test_080` and `test_081`. |
| LOW-2 | RESOLVED | `is_sensitive_qube` checks `default_dispvm`, `updatevm`, `clockvm`, `management_dispvm`; `detect_host_gpu` excludes `video-blocked` from `active_video_qubes`; `_ensure_guest_kernel` verifies `/var/lib/qubes/vm-kernels/<GUEST_KERNEL>` exists before mutating. Covered by 3 dedicated unit tests. |
| LOW-3 | RESOLVED | `bin/qubes-virtgpu-manager` aligns columns with `Gtk.SizeGroup` (`sg_name`, `sg_role`), sets `Pango.EllipsizeMode.END` and tooltips, launches subprocesses with `start_new_session=True`, and passes `--` before `"firefox"`. |
| LOW-4 | RESOLVED | `qubes-virtgpu-setup-template` (SHA-256 `5b7850d5...`) creates a `0700` `mktemp -d /root/virtgpu-offline.XXXXXX` directory with `EXIT` trap cleanup, extracts with `tar --no-overwrite-dir`, enforces `repo_gpgcheck=1` and `skip_if_unavailable=0` on `virtgpu-offline-vm`, and keeps every `qvm-run` invocation single-line (`SETUP_TEMPLATE_TESTS pass=11 fail=0` under faithful `qubes.VMShell` stub, `REPO_GPGCHECK` signed/tampered/unsigned tests pass). |
| LOW-5 | RESOLVED | `qubes-virtgpu-check` tracks failures in `FAILED=()` and exits `1` on render-node, OpenGL, Vulkan, or `/dev/video0` failure (`CHECK_SCRIPT_TESTS pass=7 fail=0`, before/after proven). |
| LOW-6 | RESOLVED | `evidence/testing-iso-r10.2-20261218/README.md` documents the `DISP_HOST=dom0` shell-expansion quirk (visually backed by `[disp7618]` in `06-default-dvm-gpu-disposable.png`), VSCodium visual launch/render scope, and `1.0-4` vs `1.0-5` screenshot scope; `components/qubes-virtgpu-manager/README.md` is updated to `1.0-5` and `15/15` tests. |
| NIT-1 | RESOLVED | `build-r102-final.sh` builds `qubes-virtgpu-lab-offline-vm-repo-1.0.tar.gz` with `tar -czf` and verifies with `gzip -t`. |
| NIT-2 | RESOLVED | Zero internal monitor/session IDs remain in public docs or evidence logs. |
| NIT-3 | RESOLVED | Prose mentions of lab host aliases removed from all public docs, and `baremetal-amd2/` renamed to `baremetal-amd/` before commit. |

## Remaining Findings (0 BLOCKER, 0 HIGH, 0 MEDIUM)

### LOW

- LOW-R2-1 (`components/qubes-virtgpu-manager/bin/qubes-virtgpu-manager:163-167`): `GPUManagerWindow.refresh()` removes rows with `self.listbox.remove(child)` without calling `child.destroy()`, so `Gtk.SizeGroup` retains detached row widgets across refreshes. Tracked for the next manager update (`1.0-6`) to keep `1.0-5` byte-exact with the shipped ISO and repo.
- LOW-R2-2 (pre-commit docs): Resolved before commit by archiving this report as `REVIEW.md` and updating `README.md` to `PASS-WITH-FINDINGS`.
- LOW-R2-3 (pre-commit hygiene): Resolved before commit by removing untracked `__pycache__/` directories under `components/qubes-virtgpu-manager/`.

### NIT

- NIT-R2-1 (`components/qubes-virtgpu-manager/bin/qubes-virtgpu-ctl:57`): `app = qubesadmin.Qubes()` sits outside `try:`; tracked for `1.0-6`.
- NIT-R2-2 (docs): Resolved before commit (`part1c.log` line 18; `99` tests run, `OK (skipped=1)`).
- NIT-R2-3 (directory name and log note): Resolved before commit by renaming `baremetal-amd2/` to `baremetal-amd/`; `clean-install-firstboot-and-updates.txt` preserves raw execution output including the `/var/run/qubes` mode check followed by `RPM_VERIFY_GITHUB_OK=0` and `RADICLE_LIVE_REINSTALL_R10_2_PASS=OK`.

## Verification Executed

- Unit tests: `PYTHONPATH=components/qubes-virtgpu-manager python3 -B -W error -m unittest discover -s components/qubes-virtgpu-manager/tests -v` passed 15 tests in `0.012s` (`OK`).
- Syntax and checksums: `bash -n` passed on all shipped shell scripts; `ast.parse` passed on all Python files; `sha256sum` confirmed `core-dom0-dispvm-optin.patch` (`b456fdfa...`), `qubes-virtgpu-setup-template` (`5b7850d5...`), and `Qubes-R4.3.2-virtgpu-r10.2-testing-x86_64.iso.sha256` (`0a5b4d45...` -> ISO `b7aa4dc1...`).
- Visual inspection: read and verified all 9 screenshots (`01` through `06`, `uefi-usb-grub-r10.2.png`, `bios-grub-r10.2.png`, `r102-is-hub.png`).
- Upstream `qubes-core-admin` cross-check: verified `domain-pre-spawn` placement and `memory`/`maxmem`/`virt_mode` property setters against upstream `release4.3` and `main`.
