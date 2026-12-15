# Bare-metal Intel Gen9.5 verification and r10 user guide replay (Qubes OS R4.3.2, 2026-12-15)

On one bare-metal Qubes OS R4.3.2 host with an Intel Xeon E-2288G and its UHD Graphics P630 integrated GPU (PCI ID `8086:3e9a`, Gen9.5, ASRock Rack `E3C246D4U2-2T`, 32 GB RAM), signed `r10-rc5` packages plus `r9` Xen (`4.19.6-7.virtgpulab3`) passed Intel OpenGL (`iris`, `S03`), Intel Vulkan (`ANV`, `S04`), memory-lending and isolation cases (`S02`, `S05`, `S06` with collector wait workaround, `S07`, `S08`, `S10`, and `S11` 28/28 under accepted harness Round 10b), native-context media-engine refusal (`C4(a)` i915, 23/0 + guest `vainfo` exit 3), and the GPU Wayland GUI agent (`C5`, 7 clients, both ANV nonces 0/32,768 wrong, menus, clipboard). A separate replay of the test release r10 user guide verified full removal to stock R4.3.2 and fresh installation from stock on the same host.

Scope: bare-metal Qubes R4.3.2 on Intel Xeon E-2288G with UHD Graphics P630 (PCI ID `8086:3e9a`, Gen9.5), signed `r10-rc5` packages (`kernel-latest 7.3.7-1.qubes.virtgpulab4`, `qubes-virtgpu-dom0 0^20261215.1100-1.r10rc5.virtgpulab1`, `qubes-core-dom0 4.3.53-1.virtgpulab3~r10rc4`, `qubes-virtgpu-vm-kernel 7.4.0~rc4^next20261127-5.virtgpulab1`, Mesa `26.2.8-1.fc44.gpuvirtio4`, `qubes-gui-agent-wayland 0.0.1-8.allgpu`, `r9` Xen `4.19.6-7.virtgpulab3`), KSM off (`ksm_run=0`). AMD-only `qubes-video-host` and `qubes-video-va-radeonsi` were omitted.

Gen9.5 hardware boundary: Gen12+ Intel servers remain blocked because the reachable Gen12 dedicated server boards disable processor graphics in firmware. All Intel results here are Gen9.5 (`8086:3e9a`) and never count as Gen12.

## Acceptance and criterion results (`r10-rc5`, KSM off)

| Case / Check | Result | Details | Record |
|---|---|---|---|
| `S01` | FAIL (18/20, harness check) | Stage chain, BootOrder, OPEN, signed `r10-rc5`, `i915`, and Debian 13 recovery pass; `physical-qubes` and `same-machine` fail only because ASRock Rack `E3C246D4U2-2T` reports blank `sys_vendor` | [`S01/S01.json`](S01/S01.json) |
| `S02` | PASS | Per-qube opt-in, `gpu-off`, disposable own/copy, clone, revoke, and unsupported HVM controls | [`S02/S02.json`](S02/S02.json) |
| `S03` (C1 `iris`) | PASS | `native-iris`, 0 of 32,768 pixels wrong, `i915_request_queue` submissions, no-window and software controls rejected | [`S03/S03.json`](S03/S03.json) |
| `S04` (C1 `ANV`) | PASS | `client-native-anv`, both nonce frames 0 of 32,768 wrong in dom0 root-window crop, Qubes border, i915 submits, controls rejected | [`S04/S04.json`](S04/S04.json) |
| `S05` (C2) | PASS (`move-distinct-nodes` N/A) | Page-out, refault, changed backing frame, roundtrip, truncate; single NUMA node | [`S05/S05.json`](S05/S05.json) |
| `S06` (C2 `i915`) | PASS (with wait workaround; unmodified r8 FAIL preserved) | Unmodified Round 8 verifier passes 14/14 (2x `i915_gem_drop_caches` + cgroup v2 `memory.reclaim` + `hold-i915` + new PFNs) once `lender_cgroup()` waits for async `systemd-run --scope` `ControlGroup` creation; original r8 failure kept in `S06-r8-unmodified/` | [`S06/S06.json`](S06/S06.json), [`S06-r8-unmodified/S06.json`](S06-r8-unmodified/S06.json) |
| `S07` (C2) | PASS (24/24) | 4 vCPUs, 256 hot pages, 1,000 rounds, 250 ms deadline, `sweep-bound` | [`S07/S07.json`](S07/S07.json) |
| `S08` (C2) | PASS | Hypercall/grant/foreign-map matrix and VT-d IOMMU check (`0000:00:17.0` and `0000:05:00.1`), undo clean | [`S08/S08.json`](S08/S08.json) |
| `S10` (C2) | PASS (52/52; reuse N/A) | All 6 teardown/death races pass; domain-ID reuse checks N/A on Qubes R4.3 Xen | [`S10/S10.json`](S10/S10.json) |
| `S11` (C2) | PASS (28/28 under Round 10b; 27/28 under Round 8) | Zero `/run` drop-ins; `render-node-intel`, `other-keeps-rendering`, and `killed-qube-not-blocked` pass. Round 8 (`S11.collected.json`) flagged `r10-rc5`'s `qubes-video-host@%i.service` edge in `xen-vhost-frontend@.service`; accepted harness Round 10b (`e62405df`) re-judged the exact archived record to `VERDICT S11 PASS` (28/28) | [`S11/S11.json`](S11/S11.json), [`S11/S11.collected.json`](S11/S11.collected.json) |
| `C4(a)` (`i915` media block) | PASS (23/0 host + 0 guest VA) | Host kit before 12 FAIL, after 23 PASS / 0 FAIL, media 7 FAIL; installed `r10-rc5` 23/0 (VCS/VECS `EINVAL`); guest `vainfo` exit 3 (0 profiles) | [`C4a/`](C4a/) |
| `C4(b)` (validated decode) | N/A | `qubes-video-va-radeonsi` is AMD-only; no Intel VA driver is built | - |
| `C5` (Wayland) | PASS | `wl-gpu` (`Mesa Intel(R) UHD Graphics P630`, `Rendering with the GPU renderer`, 0 assertions) vs `wl-control` (`Xorg`); 7 clients in own Qubes windows; both ANV nonces 0/32,768 wrong; `session-check` exit 0; popup menu `0 -> 1 -> 0`; clipboard `RWF_NOWAIT` deny/allow/copy pass | [`C5-final/`](C5-final/) |

## Test release r10 user guide replay

[`replay/REPLAY.md`](replay/REPLAY.md) records a full step-by-step replay on the same bare-metal Intel host against the initial draft release tarball (`3c525393...`) and guide (`3027d150...`):

- Part B (removal to stock Qubes R4.3.2): passed as written (`rpm -qa | grep virtgpulab` returned 0 lines, dom0 returned to stock `6.18.51-1.qubes.fc41` and Xen `4.19.5`).
- Part C (fresh install from stock, omitting AMD-only video packages): OpenGL (`iris`), Wayland (`gui-wayland`), and negative controls passed. The replay caught one release-blocking tarball bug (an older RADV-only `test-tools/vk-nonce-present` binary `b1cf3c8e...`) and three guide gaps (`--driver anv` invocation, `libva-utils` for `vainfo`, empty target field in `qvm-copy-to-vm` dialog, and separating AMD-only video packages from the base install block). With the multi-vendor `vk-nonce-present` (`394954dd...`) and Fedora-signed `libva-utils`, both X11 and `--wayland` ANV nonce checks and `vainfo` (exit 3) passed.
- Following this replay, the release tarball was rebuilt to SHA-256 `9113b6a46dc71e6bedd60a7d3e3aef3473132d36fe6a9ae96e7ae0453af47920` with the multi-vendor `vk-nonce-present` and updated `HOWTO-TEST.md` (`54166e9e...`).

### Full-screen dom0 captures from the Intel replay

All four PNGs are full 1024x768 dom0 `:0` root-window captures converted from `xwd` with zero private metadata chunks.

![Qubes Filecopy dialog opened with empty target field](replay/shots/section3-copy-dialog-open.png)

![Qubes Filecopy dialog filled with fedora-44-gpu-replay](replay/shots/section3-copy-dialog-filled.png)

![Vulkan ANV nonce window in X11/Xwayland mode on bare-metal Intel Gen9.5](replay/shots/section5-vulkan-anv-x11.png)

![Vulkan ANV nonce window in native Wayland mode on bare-metal Intel Gen9.5](replay/shots/section5-vulkan-anv-wayland.png)

## What this does not show

- Intel Gen12+ hardware (Xe/Gen12 iGPUs remain untested; Gen9.5 results never count as Gen12).
- Hardware video decode on Intel (`C4(b)` is AMD-only).
- A post-rebuild replay of the updated `9113b6a4...` tarball on Intel (the rebuild fixed the discrepancies found during the `3c525393...` replay above).
- Unmodified `S01` pass on boards with blank `sys_vendor` or unmodified Round 8 `S06` without the `lender_cgroup()` wait fix.
