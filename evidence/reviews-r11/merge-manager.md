# Cross-Family Security and Correctness Review: Unified `qubes-virtgpu-manager-1.1-2.fc41` Merge

Reviewer: `gemini/gemini-4-carbon` (Round 1, read-only cross-family review)
Date: 2026-12-21
Target: `/srv/qubes-lab/runs/r11/merge-manager/` on `<lab-host>`
Commit / Tree: `1f3e0d54ea67f0374cac8f76e7b44bdab9e88fdd` / `424de92b0b63ed4c8900c0a65c8706931a07de4c`
RPM: `qubes-virtgpu-manager-1.1-2.fc41.noarch.rpm` (`68b15f1e5bcad3efced60ee17ad21719f975e06092a31b26ec57c9307777936f`)
SRPM: `qubes-virtgpu-manager-1.1-2.fc41.src.rpm` (`de97f0c23c221786d2b39a644b43b258f6ff08e1fcb1edee025095da3186d7c2`)

`VERDICT: ACCEPT`

Finding counts: 0 Blocker, 0 High, 0 Medium, 0 Minor (3 non-blocking informational notes).

---

## 1. Three-Track Merge Integrity and Cross-Track Interaction Audit

1. **Exact tree provenance against the three reviewed input deliverables**:
   - Independent `git rev-parse` comparison confirmed that each track import commit carries the exact reviewed tree:
     - Track 3 (`d42ffd8`): tree `a6524821ef4bf6f59947dc8ddb93e47d6ac3fd09`, identical to `track3-sys-gpu/driver-domain/src/qubes-virtgpu-manager` `70417a4^{tree}` (`1.1-1`, Gemini 4 Carbon R5 `ACCEPT`).
     - Track 7/8b (`76e76d2`): tree `79b1f8b8168659dc6be3a8837600d33b24f77eb6`, byte-identical across all 9 non-`.pyc` payload files to `tracks678-ci-supplychain-mgr/manager-1.0-6` RPM (`1.0-6`, Gemini 4 Neon R5 `ACCEPT`).
     - Track 5 (`50321b2`): tree `85141e53580d52ee412ebbe58c2cfb9737dad6c8`, identical to `track5-video-hardening/src/manager` `d9fd797:qubes-virtgpu-manager-1.0` (`1.0-8`, Gemini 4 Neon R2 `PASS-WITH-FINDINGS`).
   - `git show --remerge-diff 7bdae75` and `git show --remerge-diff 9971aa1` confirmed that only `qubes-virtgpu-manager.spec` and `README.md` required manual conflict resolution; all Python modules and unit test suites merged without conflict.
2. **Feature preservation and cross-track interactions**:
   - **Track 7/8b (`upstream.py`, 6h systemd timer, GTK 3 `show_all()` hang alarm, `qubesd` error handling, row cleanup)**:
     - `qubes_virtgpu_manager/upstream.py`, `qubes-virtgpu-upstream-check.service`, `qubes-virtgpu-upstream-check.timer` (`OnCalendar=*-*-* 00,06,12,18:00:00`, `RandomizedDelaySec=1h`, `Persistent=true`), `80-qubes-virtgpu-manager.preset`, and `%ghost /var/lib/qubes-virtgpu-manager/upstream-check.json` are intact.
     - In `bin/qubes-virtgpu-manager`, `self.security_bar` and `self.alarm_box` both set `set_no_show_all(True)` while pre-showing their child widgets (`lbl_security`, `lbl_alarm`, `btn_clear_alarm`) and toggling visibility via `set_visible()` during `refresh()`, and old `Gtk.ListBox` rows are destroyed (`child.destroy()`) so `Gtk.SizeGroup` widget lists do not leak across refreshes.
     - In `bin/qubes-virtgpu-ctl`, `qubesadmin.Qubes()` sits inside `try:`, and the `except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError, qubesadmin.exc.QubesException)` tuple catches `PermissionError` (subclass of `OSError`) and all exceptions raised by `setup_sys_gpu()`, `check-upstream`, and `enable`.
   - **Track 5 (`verified-drivers` PCI-ID gating and `iHD`-only Intel VA check)**:
     - `_verified_video_devices()` (`backend.py:258-271`) strips `#` comments before tokenizing (`line.split("#", 1)[0].split()`), lowercases hex `vendor:device` tokens, and `_video_verified()` (`backend.py:274-277`) requires explicit PCI-ID inclusion (`pci_id.lower() in gpus`) for `INTEL_VIDEO_DRIVERS = ("i915", "xe")`, while `has_intel_va` (`backend.py:326`) checks `iHD_drv_video.so` only.
     - `qubes-virtgpu-ctl enable` (`--video` / `--video-only`) prints `warning: {host.video_decode_note}` to `stderr` when `not host.video_decode_supported`, and `setup_example_qubes()` leaves hardware video off by default on unverified hosts.
     - Checked interaction with Track 3 `sys-gpu`: when `dom0` hands its GPU to `pciback` for `sys-gpu`, `bin/qubes-virtgpu-manager` keeps the 3D `Gtk.Switch` sensitive for PVH qubes (`sw_gpu.set_sensitive(st.virt_mode == "pvh")`, line 249) while disabling the dom0 `qubes-video-host` switch when dom0 has no local render node (`can_vid`, lines 259-261), matching r11's architecture where `sys-gpu` serves `virtio-gpu` 3D and `qubes-video-host` runs only on a host render node.
   - **Track 3 (`setup-sys-gpu`) + Track 7/8b (`gpu-backend-domain`) unification**:
     - Commit `3871d82` unifies `_setup_sys_gpu()` (`backend.py:1672, 1687`) onto `GPU_BACKEND_FEATURE` (`"gpu-backend-domain"`), and commit `99732e2` verifies end-to-end that `setup_sys_gpu(..., set_default=True)` populates the exact feature reported by `backend.gpu_backend(app)`.
   - **Unified `qubes-virtgpu-manager.spec`**:
     - Merges both `%post` actions into a single `%post` (`systemd-tmpfiles --create ... || :` followed by `%systemd_post qubes-virtgpu-upstream-check.timer`).
     - Places `%triggerpostun -- %{name} < 1.1-2` before its explanatory comment so `%postun` contains no stray shell lines (confirmed via `rpm -qp --scripts` and `--triggers`: `postuninstall program: /bin/sh` with empty body, clean `triggerpostun` body).
     - Adds `BuildRequires: python3-devel` (retaining `Requires: python(abi) = 3.13` in minimal Fedora 41 build roots) and `%check` running all unit tests under `-B -W error`.

---

## 2. Audit of Track 3 R5 MINOR Finding #2 Fix Against Linux `pci_stub.c`

Audited commits `c89c999` and `c2d251a` (`backend.py:104-108, 931-960, 1033-1039`) directly against `/srv/qubes-lab/runs/r11/build-dom0-kernel/src/linux/drivers/xen/xen-pciback/pci_stub.c` (`pcistub_device_id_add()` lines 1146-1184, `pcistub_init()` lines 1714-1773) and `lib/vsprintf.c` (`vsscanf()` lines 3462-3730):

1. **Unconditional validation regardless of `bound`**:
   - `_cmdline_problems()` now calls `pciback = _pciback_list(_last(words, *PCIBACK_HIDE))` unconditionally before evaluating `{s for s in bound if _pciback_hides(pciback, s)}`. On hosts where no other display controller is bound to a driver (`bound == {}`, e.g., second GPU unbound or already on `pciback`), a malformed `xen-pciback.hide=` parameter that would cause `pcistub_init()` to abort loading `xen-pciback` is now reliably caught and refused.
2. **Empty list semantics**:
   - In `pci_stub.c:1721`, `if (pci_devs_to_hide && *pci_devs_to_hide)` skips an empty string (`xen-pciback.hide=`) without error and hides nothing. `_pciback_list()`'s `if not value: return []` now matches this behavior for both `None` and `""` (fixing the earlier false refusal when `bound` was non-empty).
3. **Field width and range bounds (`ffff` / `ff` / `1f` / `7`)**:
   - `pcistub_device_id_add()` (`pci_stub.c:1168-1172`) enforces `0 <= domain <= 0xffff`, `0 <= bus <= 0xff`, `PCI_SLOT(PCI_DEVFN(slot, func)) == slot` (`0 <= slot <= 0x1f`), and `PCI_FUNC(PCI_DEVFN(slot, func)) == func` (`0 <= func <= 0x7`), with `slot = -1` for `*.*` and `func = -1` for `.*`.
   - `PCIBACK_ENTRY = re.compile(r"\s*\((?:0*([0-9a-fA-F]{1,4}):)?0*([0-9a-fA-F]{1,2}):(?:0*(1?[0-9a-fA-F])\.(0*[0-7]|\*)|\*\.\*)\)\s*")` allows arbitrary leading zeros (`0*`, matching `%x`) and case-insensitive hex while bounding segment to `0..ffff`, bus to `0..ff`, device to `0..1f` (`1?[0-9a-fA-F]`), and function to `0..7` or `*` (plus `*.*` for device+function wildcard).
   - For non-canonical C `vsscanf("%x")` edge cases (`0x` prefixes, 32-bit `unsigned int` wraparound at `>= 2^32`, or inner whitespace after `(`), `PCIBACK_ENTRY` fails closed by raising `ValueError("... fix the kernel command line by hand")`, never falsely claiming `xen-pciback` will load or hide a device.

---

## 3. Independent Verification of Tests, Mutants, Packaging, Style, and Privacy

1. **Unit tests (`116/116`)**:
   - All 116 unit tests pass under `python3 -B -W error` as non-root uid 1000 with `qubesadmin` (`logs/suite/final-user.log` and RPM `%check` in `logs/rpmbuild-final-qa.log`), `115/116` (`1` skipped read-only lock test) as root, and `46/116` (`70` `setup-sys-gpu` tests skipped) without `qubesadmin` (`logs/rpmbuild-final-min.log`).
   - Pre-fix verification confirmed the new Finding #2 tests fail on `9971aa1` (`11` failures, `1` error in `logs/prefix-f2-before.log`) and pass on `c89c999` (`logs/prefix-f2-after.log`).
2. **Unit mutants (`139/139` killed)**:
   - Audited `mutants/mutants.py` and `mutants/track3_mutants.py`. The runner enforces exact baseline test count (`116`), exact mutant count (`139`: 94 Track 3 mutants with `M89`/`M94` relocated to `_pciback_list`, plus 45 new mutants `U01`-`U13`, `C01`-`C06`, `G01`-`G07`, `B01`-`B03`/`B05`, `V01`-`V07`, `P01`-`P08`), unique 1-site replacement, and regex-matched exception/assertion failure lines (`logs/mutants-final.log`: `killed=139 survived=0 missed=0 invalid=0`).
3. **Real GTK 3 under Xvfb (`7/7` lines + `2/2` alarm mutants)**:
   - Audited `scripts/gtk-real-check.py` and `logs/gtk/`. `1.1-2` keeps `sg_name` widget count stable (`[7, 7, 7, 7, 7, 7]` across 5 refreshes), maps and clears the hang alarm (`alarm_box_visible=True alarm_label_mapped=True` -> `False`), maps and clears the `ERROR` security banner, and renders `GPU backend: sys-gpu (missing)`. Negative control `1.0-5` and mutants `X1`/`X2` fail to map the hang alarm as expected (`logs/final/gtk.out`).
4. **RPM verification (`13/13`) and container install/upgrade matrix (`51/51` + `4/4` spec mutants)**:
   - Independent `sha256sum -c rpms/SHA256SUMS` passed for both RPM and SRPM.
   - Independent `rpm -qp` inspection confirmed `BUILDHOST=reproducible`, unsigned headers, `Requires: python(abi) = 3.13`, exact union of `Requires`/`Provides`/file list across `1.0-6`, `1.0-8`, and `1.1-1`, clean single `%post`, `%preun`, empty `%postun`, `< 1.1-2` `%triggerpostun`, and `root/root` `git archive` tar headers inside the SRPM.
   - `logs/final/install.out` and `scripts/{18-install.sh,install-scenario.sh}` verified all 51 fresh-install, erase, `systemd-analyze verify` (`rc=0 lines=0`), CLI subcommand, lock mode (`640 root:qubes`), and upgrade (`1.0-4`, `1.0-5`, `1.0-6`, `1.0-8`, `1.1-1`, `1.0-6-disabled`) observations, plus `4/4` packaging mutants (`K1`..`K4`) killed.
5. **Commit hygiene (`16/16`) and privacy scan (`0` leaks)**:
   - All 16 commits on `main` are authored and committed by `faycalbaklouti <133955468+faycalbaklouti@users.noreply.github.com>`, carry zero trailers, and pass `style-check --kind commit-msg` with `0 failures, 0 warnings` and `skipped detectors: 0` (`logs/23-facts.out`).
   - `scripts/20-privacy.sh` verified clean (`rc=0, 0 findings`) and seeded (`rc=1, 3 findings`) controls with 34 host-name SHA-256 hashes and scanned 267 files + 2 RPMs (18 RPM payload files) with `0` findings and `0` tool-identity/co-author-trailer hits (`logs/20-privacy.out`).

---

## 4. Non-Blocking Notes

- **NOTE-B1 (Unreached `vm` branch in `gpu_backend(app, vm=None)`, disclosed in `HANDOFF.md`)**: Inherited unchanged from Track 7/8b, `gpu_backend()` (`backend.py:224-240`) accepts an optional `vm` argument that no caller passes (per-qube overrides are surfaced via `QubeGPUState.gpu_backend_override`, which is tested and covered by mutants `B05`, `C06`, and `G06`, leaving mutant `B04` unreached). A future cleanup can drop the unused `vm` parameter or add a direct unit test.
- **NOTE-B2 (`%triggerpostun -- %{name} < 1.1-2` trade-off on unreleased `1.0-6`, disclosed in `HANDOFF.md`)**: Using `< 1.1-2` ensures upgrades from `1.0-7`, `1.0-8`, and `1.1-1` (none of which shipped the timer) preset and enable `qubes-virtgpu-upstream-check.timer`, with the acceptable trade-off that upgrading from Track 7/8b's unreleased `1.0-6` build re-presets a manually disabled timer.
- **NOTE-B3 (`privacy-scan.py` standalone SRPM depth)**: `scripts/privacy-scan.py` queries `rpm -qp -i --changelog --scripts` (without `--triggers`) and scans compressed `.tar.gz` members inside an SRPM without extracting inner tar archives. No blind spot existed here because `20-privacy.sh` also scanned the unpacked git working tree and full `git log -p` history (`16-verify.sh` confirmed the SRPM tarball equals `git archive` of `1f3e0d5`), and independent `rpm -qp --triggers` and `tar -tvzf` checks confirmed zero leaks; adding `--triggers` and inner-tar extraction to `privacy-scan.py` would harden standalone SRPM scans.
