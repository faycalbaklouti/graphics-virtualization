# Cross-Family Adversarial Review (Round 1): `r11` Phase 3 Polish (`polish-sysgpu-libvirt-mgr`)

- Reviewer model: Google Gemini 4 Carbon (`gemini/gemini-4-carbon`, cross-family from author Claude Opus 5.5)
- Date: 2026-12-21
- Staged run directory: `/srv/qubes-lab/runs/r11/polish-sysgpu-libvirt-mgr`
- Scope: Read-only code, patch, spec, binary/SRPM payload, mutant, and runtime-behavior audit of all four deliverables in strict risk order.

---

## 0. Provenance, Checksum, and Packaging Integrity

- `rpms/SHA256SUMS` (19/19 RPMs & SRPMs) and `patches/SHA256SUMS` (19/19 exported patches) verified `OK` via `sha256sum -c`.
- All 19 commits across the five git work trees carry author `faycalbaklouti <133955468+faycalbaklouti@users.noreply.github.com>` with no tool trailers, and tests sit in separate commits from code fixes:
  - `work/libvirt`: head `7bedcac77ecbe9d5c88b7337bc8c1ad4b4d22d61`, tree `f2ef039cfda1975400343a312a88422d59a889d2`
  - `src/qubes-core-libvirt`: head `1d2303ba283eee151f0c2f013fc7688cc8a32dc0`, tree `01eeb4228e528ba639ee2c57f12a28972db78025`
  - `src/qubes-virtgpu-driver-domain`: head `e905fb0b58b035713636075bd50d98b06a5263d5`, tree `3019310bc4c117eacc265bf94bfd55d9324392f3`
  - `src/qubes-virtgpu-manager`: head `bfbaa2764b34ccd9661b1268efa581e960564c14`, tree `50b5967eadca536a8f9c2b022ce04825441be2f8`
  - `src/labrepo`: head `f87f42457b67b25d81772dc5bd2d0bbf0932998f`, tree `7c2c805d8c3ae3160cd7a385629d2116fc5abe5a`
- All shipped RPMs and SRPMs are unsigned (`(none)(none)`) with `BUILDHOST = reproducible`.
- Privacy scan (`logs/pv.out` via `scripts/pv.sh`): seeded negative control caught `3/3` markers (`rc=1`); clean control `rc=0`; `0` real findings across 321 files, 7 non-libvirt RPMs, git commit logs, SRPM text sources, and 0 delta findings on the 11 `libvirt` binary RPMs relative to `virtgpulab3` (`PRIVACY status=0`).

---

## 1. Risk Rank 1 — Item 2: `libvirt-*-10.5.0-3.virtgpulab4.fc41` (dom0 `virtxend` C code)

### Code & Security Audit (`patches/libvirt/0028-*.patch`, `0029-*.patch`, `patches/qubes-core-libvirt/0001-*.patch`)

1. Binary & SRPM parity:
   - Extracted `0028-*` and `0029-*` from `libvirt-10.5.0-3.virtgpulab4.fc41.src.rpm`: byte-for-byte identical (`cmp`) to `patches/libvirt/0028-*` and `0029-*`, wired as `Patch0028` and `Patch0029` in `libvirt.spec`.
   - Extracted `/usr/lib64/libvirt/connection-driver/libvirt_driver_libxl.so` from `libvirt-daemon-driver-libxl-10.5.0-3.virtgpulab4.fc41.x86_64.rpm`: `strings` confirms the new `0028` diagnostics are compiled in and `LIBXL_HAVE_PVH_VIRTIO_BACKEND_DOMAIN` was active during the build.
2. Empty `<qubes:video-decode/>` backward compatibility:
   - When `node->properties == NULL` and `node->children == NULL`, `backend` stays `NULL`.
   - `#ifndef LIBXL_HAVE_PVH_VIRTIO_BACKEND_DOMAIN` only rejects `if (backend)`, so empty `<qubes:video-decode/>` behaves identically to patch `0023` under every build configuration.
   - `virtio->backend_domname = g_steal_pointer(&backend)` assigns `NULL` (matching `libxl_device_virtio_init`), preserving `type = "virtio,device48"`, `LIBXL_VIRTIO_TRANSPORT_MMIO`, `grant_usage = true`, and no shared-memory window.
3. Attribute, namespace, child, domain-type, and domain-name validation in `libxlMakeVideoDecode()` (`src/libxl/libxl_conf.c:2668-2713`):
   - Element local name & namespace: matched by `node->ns->href` (`https://qubes-os.org/libvirt/xen/1`) and `virXMLNodeNameEqual(node, "video-decode")`.
   - Child nodes: `node->children` rejects child elements, text/whitespace content, CDATA, PIs, and comments (`video-decode-pvh-child`).
   - Multiple attributes: `node->properties->next` rejects two or more attributes (`video-decode-pvh-backend-extra`); duplicate `backend="..."` attributes on one element are already fatal XML 1.0 errors in `libxml2`.
   - Unknown & namespaced attributes (answering `HANDOFF.md` Section 7 Q2): in `libxml2`, `xmlns[:prefix]` declarations reside in `node->nsDef`, never `node->properties`. Every actual attribute resides in `node->properties`, and per W3C XML Namespaces 1.0 Section 6.2 unprefixed attributes never inherit a default element namespace (`attr->ns == NULL` always for unprefixed `backend="..."`, and `attr->ns != NULL` for any prefixed attribute such as `qubes:backend="..."` or `xml:lang="..."`; undeclared prefixes are fatal in `virXMLParseHelper`). Checking `node->properties->ns || !xmlStrEqual(node->properties->name, BAD_CAST "backend")` before calling `virXMLPropString(node, "backend")` completely closes `virXMLPropString`'s `xmlGetProp` namespace fallback (`video-decode-pvh-backend-ns`, `video-decode-pvh-attribute`).
   - Domain-name validation (answering `HANDOFF.md` Section 7 Q2): `!*backend || strchr(backend, '\n')` enforces the exact `objectNameWithSlash` rule (`[^\n]+` in `src/conf/schemas/basictypes.rng:272-276`, used by `<backenddomain name="..."/>` in patch `0025`). Because `<metadata>` is `customElement` in RNG and schema validation is optional unless `VIR_DOMAIN_DEFINE_VALIDATE` is passed, enforcing `!*backend || strchr(backend, '\n')` directly in C is actually stricter at runtime than `<backenddomain>`. XML 1.0 forbids NUL bytes, and `libxl` resolves `backend_domname` via `libxl_domain_qualifier_to_domid()` (comparing domain names from `libxl_list_domain()`, never interpolating `backend_domname` into XenStore paths), while Xen lab patch `1316` rejects mismatched non-toolstack backends across devices with `ERROR_INVAL`.
   - Non-PVH rejection: `d_config->c_info.type != LIBXL_DOMAIN_TYPE_PVH` rejects PV and HVM domains (`video-decode-hvm`, `video-decode-hvm-backend`).
4. Memory ownership and leak audit:
   - `g_autofree char *backend = NULL;` is freed automatically on every `-1` error return (`!*backend || strchr(...)`, non-PVH, `!LIBXL_HAVE_PVH_VIRTIO_BACKEND_DOMAIN`, and `#else` `!LIBXL_HAVE_PVH_VIRTIO_MMIO`, where `backend` is already referenced above the `#ifdef` so `-Werror=unused-variable` cannot fire either).
   - On success, `g_steal_pointer(&backend)` nulls `backend` and hands the `malloc`-backed string (`xmlGetProp` uses `malloc` on Fedora/Linux, matching libvirt's codebase-wide `g_autofree char *... = virXMLPropString(...)` convention) to `virtio->backend_domname` for `libxl_domain_config_dispose()`. Zero leaks on all paths.
   - See Finding `L1` below regarding missing `!backend` NULL check before `!*backend`.
5. Test and mutant verification:
   - `logs/lv-quick/control-fix-alone.log`: `31/31` existing `libxlxml2domconfigtest` cases `OK` on `0028` alone.
   - `logs/lv-quick/control-tip.log`: `37/37` cases `OK` on `0028 + 0029`.
   - `logs/lv-quick/lab3-with-new-tests.log`: case `#22 video-decode-pvh-backend` `FAILED` on `virtgpulab3` with the exact bare-metal error (`the Qubes metadata of a domain can only be an empty video-decode element`); the other `36/37` passed.
   - `logs/lv-mutants.out`: `6/6` one-site C mutants killed (`ns-allowed`, `second-attribute-allowed`, `any-attribute-name`, `empty-allowed`, `newline-allowed`, `backend-not-passed`). (Note: `dirty=1` in `lv-quick` log lines was verified to be only untracked `scripts/rpcgen/rpcgen/__pycache__/`.)
   - `logs/libvirt-rpmbuild.log`: RPM `%check` ran all 141 meson suites: `Ok: 139, Expected Fail: 1, Fail: 0, Skipped: 1`, including `92/141 libxlxml2domconfigtest OK`.

---

## 2. Risk Rank 2 — Item 1: `qubes-virtgpu-driver-domain-1.0-3.fc44.noarch.rpm`

### Code & Systemd Audit (`patches/qubes-virtgpu-driver-domain/0001..0003`)

1. `units/proc-xen.mount` inspection:
   - Exact directives verified in git tree and extracted binary RPM: `ConditionPathExists=/sys/hypervisor/type`, `DefaultDependencies=no`, `What=xenfs`, `Where=/proc/xen`, `Type=xenfs`, `Options=nosuid,nodev,noexec`.
   - Answering `HANDOFF.md` Section 7 Q1 (`DefaultDependencies=no` without `Conflicts=umount.target`): Yes, omitting `Conflicts=umount.target` is right for `/proc/xen`. `/proc/xen` is a kernel pseudo-filesystem (`xenfs`) mounted on an API mount point created by `xenbus_probe.c`, holding no block device or writeback state. Adding `Conflicts=umount.target` would risk unmounting `/proc/xen` during driver-domain shutdown before `ExecStopPost=+/usr/libexec/qubes-virtgpu/qubes-virtgpu-launch --driver-domain ...` finishes reading `/proc/xen/capabilities`. Also, none of the 6 units have `[Install]` sections (they start dynamically via `qubes.VirtGPUControl` after boot), and Qubes VM `initramfs` mounts `/lib/modules` (`xvdd`) before `switch_root`, so `kmod` auto-loading of `CONFIG_XENFS=m` has `/lib/modules` ready whenever `proc-xen.mount` starts.
   - If installed in a non-Xen environment where `/sys/hypervisor/type` is absent, systemd treats a false `ConditionPathExists=` as a skipped/succeeded start job (does not trip `Requires=`), and `qubes-virtgpu-launch --driver-domain` still fails closed when `/proc/xen/capabilities` is absent. On Xen, `/sys/hypervisor/type` exists and any real `mount(2)` failure fails `proc-xen.mount` and blocks all dependent units via `Requires=proc-xen.mount`.
2. Dependency graph and mount-namespace visibility across all 6 `.service` units:
   - Audited all files in `units/`: every unit invoking `qubes-virtgpu-launch --driver-domain` (`qubes-video-host@.service`, `qubes-virtgpu-frontend-ended@.service`, `qubes-virtgpu-host@.service`, `qubes-virtgpu-observer.service`, `qubes-virtgpu-xenstore@.service`, `xen-vhost-frontend@.service`) has both `Requires=proc-xen.mount` and `After=proc-xen.mount` in `[Unit]`, with no empty resetting `Requires=` or `After=` lines later.
   - Topological ordering is strictly acyclic (`proc-xen.mount` -> `{observer, xenstore@, frontend-ended@}` -> `{virtgpu-host@, video-host@}` -> `xen-vhost-frontend@`).
   - Mount-namespace check: the four units setting `ProtectProc=invisible` (`qubes-video-host@`, `qubes-virtgpu-host@`, `qubes-virtgpu-xenstore@`, `xen-vhost-frontend@`) invoke `qubes-virtgpu-launch --driver-domain` exclusively via `+`-prefixed hooks (`ExecStartPre=+`, `ExecStartPost=+`, `ExecStopPost=+`), which execute in PID 1's mount namespace and therefore see `/proc/xen/capabilities`. The two units invoking the launcher via unprefixed `ExecStart=` (`qubes-virtgpu-observer.service` and `qubes-virtgpu-frontend-ended@.service`) set neither `ProtectProc=` nor `ProcSubset=`, so `/proc/xen/capabilities` is visible to them as well.
3. Test, mutant, and reproducibility verification:
   - `logs/dd-verify.out`: under systemd 259 (`259.10-1.fc44`), upgrade `1.0-2 -> 1.0-3`, `rpm -V`, and `systemd-analyze verify --man=no` pass on all 6 service units + `proc-xen.mount` (`7/7` `rc=0`, empty stderr/stdout); negative control moving `proc-xen.mount` aside refuses all `6/6` service units (`proc-xen.mount not found`); removal leaves 0 unit files; fresh install + `rpm -V` pass.
   - `logs/dd-mutants.out`: `8/8` `tests/test_units.py` pass on `1.0-3` (`7` failed, `1` passed on `1.0-2`); `19/19` one-site mutants killed.
   - `logs/dd-build.out`: `%check` passed `139` tests in both builds; binary RPM and SRPM are byte-for-byte identical across two builds.
   - See Finding `L2` regarding `xen-runtime` file ownership of `/usr/lib/systemd/system/proc-xen.mount` and a stale comment in `qubes-virtgpu-host@.service`.

---

## 3. Risk Rank 3 — Item 3: `qubes-virtgpu-manager-1.1-3.fc41.noarch.rpm`

### Code & Runtime Behavior Audit (`patches/qubes-virtgpu-manager/0001..0009`)

1. GTK3 security banner contrast fix (`0002`, `0003`):
   - `SECURITY_BANNER_CSS` styles `infobar.virtgpu-security, infobar.virtgpu-security > revealer > box` (`background-color: #fff3cd; background-image: none; color: #1c1c1c; text-shadow: none;`, `1px solid #d39e00` border on the box) and `infobar.virtgpu-security label` (`color: #1c1c1c;`) registered via `Gtk.StyleContext.add_provider_for_screen(..., Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)` (`600`, outranking theme priority `200`).
   - Verified `self.security_bar` contains only `self.lbl_security` (no action-area `Gtk.Button` children whose dark-theme button backgrounds could clash with descendant `infobar.virtgpu-security label { color: #1c1c1c }`), and `set_no_show_all(True)` visibility behavior is preserved (`test_hidden_banner_stays_hidden_after_show_all`).
   - `logs/gtk-banner.out` & `scripts/gtk-banner-check.py`: verified both style-context properties and actual Xvfb rendered pixel colors across `Adwaita`, `Adwaita:dark`, and `HighContrast` for `held` and `unknown` (`6/6` `#1c1c1c` on `#fff3cd`, border `#d39e00`, WCAG contrast `15.38:1`), with both GUI mutants (`STYLE_PROVIDER_PRIORITY_THEME` and missing `label` rule) killed `6/6`. (See minor note `L4`.)
2. Zero-copy `gui-allow-gpu-buffers` lifecycle (`0006`, `0007`):
   - Cross-checked against Track 2's `qubesadmin/tools/qvm_start_daemon.py:113,221`: `qvm-start-daemon` reads `vm.features.get("gui-allow-gpu-buffers", None)` (fallback `guivm.features.get("gui-default-allow-gpu-buffers", None)`) and evaluates `value = bool(feature_value)`. Because any non-empty string such as `"0"` is truthy in Python, deleting `gui-allow-gpu-buffers` (`del vm.features[ZERO_COPY_FEATURE]`) rather than setting `"0"` is mandatory and properly implemented across:
     - `set_gpu(..., True)` -> sets `"1"` (default `zero_copy=True`, used by CLI `enable`, GUI `_on_switch_gpu`, and `setup_example_qubes` on both `gpu-test` and `default-dvm-gpu`),
     - `set_gpu(..., True, zero_copy=False)` (`qubes-virtgpu-ctl enable --no-zerocopy`) -> deletes `gui-allow-gpu-buffers` if present,
     - `set_gpu(..., False)` (`disable`, `disable --gpu-only`, GUI switch off) -> deletes `gui-allow-gpu-buffers`,
     - `configure_nvidia_passthrough()` -> includes `ZERO_COPY_FEATURE` in `PASSTHROUGH_FEATURES`, deleting it for HVM passthrough and restoring its prior value from `_snapshot_passthrough` on failure.
   - Non-GPU qubes and video/Wayland-only operations (`enable --video-only`, `set_video_decode`, `set_wayland_agent`, `disable --video-only`, `disable --wayland-only`) leave `gui-allow-gpu-buffers` untouched.
3. `check-upstream` (`M1` follow-up, `0004`, `0005`):
   - Tracks `qubes-core-admin-client` (`("qubes-core-admin-client", "python3-qubesadmin")`) and `qubes-gui-daemon` (`("qubes-gui-daemon", "qubes-gui-daemon-*", "qubes-gui-dom0", "qubes-audio-daemon", "qubes-audio-dom0")`) and extends `LAB_TAG` to `.(?:virtgpulab|t2zc)[0-9]+`.
   - Verified against Track 2's `gui-daemon.spec.in` and `evidence-amd-bm/01-dom0-install.log` that those five package patterns cover all dom0 subpackages built from `qubes-gui-daemon`, and experimentally verified in an offline Fedora 41 `dnf5` (`5.2.17`) container that `dnf5 downgrade` with all five patterns succeeds (`rc=0`), even when an uninstalled `qubes-gui-daemon-*` package exists in the repo.
   - Verified against Qubes OS's real `qubes-dom0-update` and `qubes-download-dom0-updates.sh` that `--action=list --available --disablerepo=virtgpu-lab* --enablerepo=qubes-dom0-security-testing qubes-gui-daemon` forwards `--available` cleanly as a `REMOTE_ONLY=1` action and succeeds (`rc=0`, printing `qubes-gui-daemon.x86_64 <newest-EVR> <repo>`) on **Fedora 41/42 (`dnf5`) UpdateVMs**.
   - **However, adversarial testing against real `dnf4` (`dnf-3` `4.24.0`, used by Whonix 17 / Debian 12–13 UpdateVMs such as `sys-whonix`) exposed Finding `M1` below** (and EVR release-bump inspection exposed Finding `L3` below).
4. Test, mutant, and install/upgrade verification:
   - `logs/mm-final/summary.txt`: `124/124` unit tests pass under `-W error` (`123` + `1` skipped as root; `54` + `70` skipped without `qubesadmin`; `9/124` fail on `1.1-2`); `161/161` code mutants killed (`0` survived, `0` invalid).
   - `logs/mm-final/verify.out` & `install.out`: `13/13` RPM metadata/payload/reproducibility checks pass; `33/33` fresh install, erase, and upgrade (`1.0-4`, `1.0-5`, `1.1-2` -> `1.1-3`) checks pass; `4/4` spec mutants (`K1..K4`) killed.

---

## 4. Risk Rank 4 — Item 4: `qubes-virtgpu-lab-repo-1.0-19.fc41` (ISO) & `1.0-20.fc41` (live)

### Code & Packaging Audit (`patches/labrepo/0001..0004`)

1. Idempotent GPG key import across `rpm` 4 and `rpm` 6 (`0001`, `0002`):
   - Verified `RPM-GPG-KEY-virtgpu-lab` contains exactly the two v4 RSA-4096 public keys `7406F76088480BD9E8FA7D24BFE778D7F4520614` (`F4520614`) and `DCC9B9590A63C23AA334D414D7C22BBA30E4355C` (`30E4355C`).
   - `qubes-virtgpu-setup-template` always refreshes `/etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab` (`0644`) inside the target Fedora 44 template first, then checks `rpm -q gpg-pubkey --qf "%{VERSION}\n" | grep -qi "${id}$"` for both `f4520614` and `30e4355c`, running `rpmkeys --import` only when either key is missing.
   - Works on both `rpm` 4 (`%{VERSION}` = 8-hex key ID) and `rpm` 6.0.2 (`%{VERSION}` = 40-hex lowercase fingerprint ending in the 8-hex key ID), avoiding `rpm` 6's `key 1 import failed` (`rc=1`) after `dnf5` has already imported both keys.
   - Fail-closed verification: when no `gpg-pubkey` is installed or either key is missing, `missing=1` forces `rpmkeys --import`; if the key file is missing, truncated, or unarmored, `rpmkeys --import` exits non-zero, failing the `qvm-run` command under `set -euo pipefail` before `virtgpu-lab-vm.repo` is written or `dnf` is invoked (`broken-key` case: `rc=1`, `dnf_calls=0`). (See minor notes in `L5`.)
2. Repository comments & `1.0-19` vs `1.0-20` split (`0003`, `0004`):
   - `virtgpu-lab.repo` (`[virtgpu-lab-only]`), `virtgpu-lab-vm.repo` (`[virtgpu-lab-vm-only]`), and `README.txt` accurately state that `qubes-gui-daemon` (`4.4.0-*`) and `qubes-gui-agent` (`4.4.2-*`) come from Qubes `main` and outrank R4.3 `4.3.x` builds without a `priority=10` pin, and note that `check-upstream` in `qubes-virtgpu-manager >= 1.1-3` tracks `qubes-gui-daemon` (while `qubes-gui-agent` in templates has no automatic check).
   - Verified `rpm -qlp` diff between `1.0-19` (ISO) and `1.0-20` (live) is solely `/usr/share/qubes-virtgpu-lab/UPDATE-CHANNEL.txt`.
3. Test, mutant, and upgrade matrix verification:
   - `logs/lr-test.out`: `39 PASS / 0 FAIL` (`bash -n` on all scripts, reproducible unsigned builds of `1.0-19`, `1.0-20`, and SRPM, real `rpm` 6.0.2 in `fedora:44` across `fresh-twice`, `dnf-first`, `broken-key`, `one-key`, `1.0-18` failure control, `3/3` mutants `K1..K3` killed, `24/24` stub tests, `6/6` + `7/7` offline real-dnf tests, and `13/13` Fedora 41 `rpm` 4.20 upgrade/noreplace/`.rpmnew` checks).

---

## 5. Answers to Reviewer Questions (`HANDOFF.md` Section 7)

1. **Item 1 (`DefaultDependencies=no` without `Conflicts=umount.target` on `proc-xen.mount`):** Right as written. `/proc/xen` is a kernel pseudo-filesystem (`xenfs`) with no backing storage to flush, and omitting `Conflicts=umount.target` prevents shutdown unmount races against `ExecStopPost=+` launcher hooks.
2. **Item 2 (`node->properties` check before `virXMLPropString()` and newline rule):** Complete. `xmlns` declarations live in `node->nsDef` and unprefixed attributes always have `attr->ns == NULL`, so requiring `node->properties->next == NULL && node->properties->ns == NULL && xmlStrEqual(node->properties->name, BAD_CAST "backend")` guarantees `virXMLPropString(node, "backend")` reads that exact unnamespaced attribute and rejects `qubes:backend`. Non-empty + no-`\n` matches `objectNameWithSlash` (`basictypes.rng:274`) and is safe for `libxl`'s domain-name lookup (`L1` notes adding `!backend` before `!*backend` for OOM safety).
3. **Item 3 (`held_back()`, `&&`-joined downgrade, `list --available`, CSS selectors, zero-copy removal):**
   - CSS selectors (`infobar.virtgpu-security > revealer > box` + `infobar.virtgpu-security label` at application priority), `&&`-joined `upgrade && downgrade` command structure, `FAMILIES["qubes-gui-daemon"]` subpackage list, and `del vm.features["gui-allow-gpu-buffers"]` on disable / `--no-zerocopy` / passthrough are all sound and verified.
   - Two issues found in `upstream.py`: `LIST_COMMAND` without `--showduplicates` fails (`rc=1`) when the UpdateVM runs `dnf4` (`sys-whonix` / Debian UpdateVMs) and aborts the entire `run_check()` (`M1`), and `OVERRIDES` compares only `VERSION` (`split_evr(...)[1]`) rather than `EPOCH:VERSION-RELEASE`, missing release-only security bumps like `4.3.21-2.fc41` (`L3`).
4. **Item 4 (key-ID suffix check on rpm 4 & rpm 6 and fail-closed path):** Works across `rpm` 4 and `rpm` 6.0.2 for clean templates, repeat runs, and post-`dnf` templates, and fails closed (`rc=1`, no `dnf` execution) on missing/corrupt key files (`L5` notes anchoring full 40-hex/8-hex `%{VERSION}` and per-key import).

---

## 6. Severity-Ranked Findings

- `BLOCKER`: 0
- `HIGH`: 0
- `MEDIUM`: 1
- `LOW`: 5

### `[MEDIUM] M1` — `qubes-virtgpu-manager` (`qubes_virtgpu_manager/upstream.py:63-69,260-263`): `LIST_COMMAND` without `--showduplicates` exits `1` under `dnf4` UpdateVMs (`sys-whonix` / Debian), breaking `check-upstream` for all tracked families

- **Evidence:** Reproduced experimentally in an offline container with `qubes-gui-daemon-4.4.0-2.t2zc2.qbs4.3` installed in `--installroot` and official repos holding `4.3.22-1.fc41` (`qubes-dom0-current`) and `4.3.23-1.fc41` (`qubes-dom0-security-testing`):
  - Under `dnf5` (`5.2.17`, Fedora 41/42 UpdateVMs such as default `sys-firewall`), `dnf5 list --available qubes-gui-daemon` exits `0` and prints `qubes-gui-daemon.x86_64 4.3.23-1.fc41 qubes-dom0-security-testing`.
  - Under `dnf4` (`dnf-3` `4.24.0`, used by Debian 12/13 and Whonix 17 `sys-whonix` UpdateVMs when `qubes-download-dom0-updates.sh` selects `UPDATE_CMD=dnf`), `dnf list --available qubes-gui-daemon` filters out available packages older than the installed `4.4.0-2.t2zc2.qbs4.3`, prints `Error: No matching Packages to list`, and **exits `1`**.
  - In `run_check()` (`upstream.py:260-262`), a non-zero exit from `LIST_COMMAND` discards `updates` already collected from `CHECK_COMMAND` and returns `UpstreamCheck(checked=checked, ok=False, error=error)`. Thus on any Qubes R4.3 installation configured to update dom0 over `sys-whonix` (or a Debian UpdateVM), `check-upstream` fails on every run once `qubes-gui-daemon` `4.4.0` is installed, suppressing held-back alerts even for `xen`, `kernel-latest`, `libvirt`, `qubes-core-dom0`, and `qubes-core-admin-client`.
- **Recommended fix (follow-up before final `r11` user release):** Add `"--showduplicates"` to `LIST_COMMAND` (verified: `dnf-3 list --showduplicates --available qubes-gui-daemon` exits `0` and lists available R4.3 packages even with `4.4.0` installed, as does `dnf5`), and deduplicate `parse_check_output(proc.stdout)` for `OVERRIDES` by keeping only the single highest-EVR `Update` per `u.name` (`max(..., key=lambda u: functools.cmp_to_key(evr_compare)(u.evr))`) so multiple enabled repositories do not produce duplicate `HeldBack` entries for `qubes-gui-daemon`.

### `[LOW] L1` — `libvirt` (`src/libxl/libxl_conf.c:2679-2680`): `virXMLPropString()` return value dereferenced (`!*backend`) without `!backend` NULL guard

- **Detail:** `backend = virXMLPropString(node, "backend"); if (!*backend || strchr(backend, '\n'))` relies on the preceding `xmlStrEqual(node->properties->name, BAD_CAST "backend")` check to guarantee `xmlGetProp()` returns non-NULL. In normal operation the attribute exists and `xmlGetProp()` returns a non-NULL string (`""` if empty); however, `libxml2` allocates with `xmlMalloc` (plain `malloc`, unlike abort-on-OOM `g_malloc`) and returns `NULL` on allocation failure (which is also why Mutant 3 `any-attribute-name` died with `SIGSEGV` `rc=139`).
- **Recommendation:** Write `if (!backend || !*backend || strchr(backend, '\n'))` in `virtxend` on the next touch of `0028`.

### `[LOW] L2` — `qubes-virtgpu-driver-domain` (`qubes-virtgpu-driver-domain.spec`, `units/qubes-virtgpu-host@.service:41`): undeclared file overlap with `xen-runtime` on `/usr/lib/systemd/system/proc-xen.mount` and stale mount-namespace comment

- **Detail:** Upstream Xen's `xen-runtime` RPM also packages `/usr/lib/systemd/system/proc-xen.mount`. Standard Qubes Fedora 44 VM templates do not install `xen-runtime`, so `sys-gpu` has no conflict in practice, but declaring `Conflicts: xen-runtime` alongside `Conflicts: qubes-virtgpu-dom0` would surface a clean solver message rather than an RPM transaction file-conflict error if a user installed `xen-runtime` in a custom template. Separately, pre-existing comment line 41 of `units/qubes-virtgpu-host@.service` says `ExecStartPre=+` runs in the unit's mount namespace, whereas `+` runs in PID 1's mount namespace (as line 53 accurately states).

### `[LOW] L3` — `qubes-virtgpu-manager` (`qubes_virtgpu_manager/upstream.py:52,344-345`): `OVERRIDES` compares only `VERSION`, missing release-only R4.3 security updates (`4.3.21-2.fc41`)

- **Detail:** `OVERRIDES = {"qubes-gui-daemon": "4.3.21"}` is compared via `rpmvercmp(split_evr(update.evr)[1], OVERRIDES[update.name]) > 0`, which compares only `VERSION` and ignores `EPOCH` and `RELEASE`. If Qubes OS ships a backported security patch in R4.3 as `qubes-gui-daemon-4.3.21-2.fc41` without bumping upstream `4.3.21` to `4.3.22`, `held_back()` evaluates `rpmvercmp("4.3.21", "4.3.21") == 0` and will not report it.
- **Recommendation:** Set `OVERRIDES = {"qubes-gui-daemon": "0:4.3.21-1"}` and compare with `evr_compare(DIST_TAG.sub("", update.evr), OVERRIDES[update.name]) > 0`, matching the non-override path on line 347.

### `[LOW] L4` — `qubes-virtgpu-manager` (`bin/qubes-virtgpu-manager:67-69`): screen-wide `Gtk.CssProvider` registered inside `GPUManagerWindow.__init__`

- **Detail:** `Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, ...)` runs inside `GPUManagerWindow.__init__`, appending another global provider to the `Gdk.Screen` each time a `GPUManagerWindow` is constructed in the same process (e.g., repeated window creation or test runs). Guarding registration once per `(Gdk.Screen)` avoids accumulating duplicate providers.

### `[LOW] L5` — `qubes-virtgpu-lab-repo` (`qubes-virtgpu-setup-template:63`): 8-hex short key-ID suffix match and atomic 2-key `rpmkeys --import`

- **Detail:** `grep -qi "${id}$"` checks only the 32-bit key-ID tail rather than exact `rpm` 4 / `rpm` 6 `%{VERSION}` (`^(f4520614|7406f76088480bd9e8fa7d24bfe778d7f4520614)$` and `^(30e4355c|dcc9b9590a63c23aa334d414d7c22bba30e4355c)$`), and imports the 2-key keyring in one `rpmkeys --import` call (so a hypothetical `rpm` 6 template where `dnf5` imported only one of the two keys would still fail closed with `key 1 import failed`, as `HANDOFF.md` notes). Neither issue weakens cryptographic signature verification (`dnf` and `rpm` verify signatures against actual key material), and all `r11` Fedora 44 templates receive the 2-key keyring together.

---

## 7. Verdict

All four deliverables are well-tested, reproducible, privacy-clean, and safe for the `r11-rc2` bare-metal Xen / `sys-gpu` / Fedora 44 verification run (`M1` does not affect Fedora `dnf5` UpdateVMs or GPU/video/sys-gpu runtime paths, and should be fixed before final user release so `sys-whonix` / Debian `dnf4` UpdateVMs are covered by `check-upstream`).

VERDICT: PASS-WITH-FINDINGS
