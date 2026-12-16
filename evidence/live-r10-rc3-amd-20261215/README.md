# Bare-metal AMD r10-rc3 acceptance and hardening verification (Qubes OS R4.3.2, 2026-12-15)

This directory records the bare-metal Qubes OS R4.3.2 verification of release candidate **`r10-rc3`** on an AMD Ryzen 7 9700X integrated Radeon GPU (PCI ID `1002:13c0`). **These historical results are for `r10-rc3`; the completed final `r10-rc5` bare-metal AMD run is recorded in [`evidence/live-r10-rc5-amd-20261216/`](../live-r10-rc5-amd-20261216/README.md).** `r10-rc3` carries the full AMD and Intel native-context stack, host frontend sandboxing, grant-device restriction, GPU-hang blame and blocking, guest unplug fixes, media-engine refusal, and the Wayland GUI agent (`0.0.1-8`), without the separate `virtio-media` video decode packages (tested separately in [`evidence/video-c4b-amd-20261215/`](../video-c4b-amd-20261215/README.md)) or the `nouveau` driver path.

Scope: bare-metal Qubes R4.3.2 on AMD Ryzen 7 9700X Radeon iGPU (`1002:13c0`), signed `r10-rc3` packages (`qubes-virtgpu-dom0 0^20261214.1300-1.r10rc3.virtgpulab1`, `qubes-core-dom0 4.3.53-1.virtgpulab3~r10rc3`, `qubes-virtgpu-vm-kernel` release 4 `vmlinuz` `157dcfbe`, Mesa `gpuvirtio3`, `qubes-gui-agent-wayland 0.0.1-8.allgpu`, `r9` Xen `4.19.6-7.virtgpulab3` and `kernel-latest 7.3.7-1.qubes.virtgpulab3`), KSM off (`ksm_run=0`), `printk_ratelimit=0`, 0 `callbacks suppressed`, 0 frontend seccomp kills, exact revert to the 1,373-package `r9` baseline (`7a8bd14d`), and clean return to recovery Debian 13.

## `lend-qa` S01 to S12 (`r10-rc3`, KSM off)

| Case | At collection (Round 8 `4c5905a8`) | Re-judged (Round 10b `e62405df`) | Notes | Record |
|---|---|---|---|---|
| `S01` | PASS | - | 0 FAIL; Boot 1 install, Boot 2 candidate, Debian recovery, Boot 3 return | [`S01/S01.json`](S01/S01.json) |
| `S02` | PASS | - | Per-qube opt-in, 2 servers `--capset drm`, negative controls | [`S02/S02.json`](S02/S02.json) |
| `S03` | PASS | - | Native OpenGL `radeonsi`; media ring rejected (`Invalid ring_idx value: 3`) | [`S03/S03.json`](S03/S03.json) |
| `S04` | PASS | - | Native Vulkan `RADV` nonce frames, calibration + run exit 0 | [`S04/S04.json`](S04/S04.json) |
| `S05` | PASS (`move-distinct-nodes` N/A) | - | Shmem page-out and refault; single NUMA node | [`S05/S05.json`](S05/S05.json) |
| `S06` | PASS | - | Live `amdgpu` VRAM/GTT BO displacement and refault | [`S06/S06.json`](S06/S06.json) |
| `S07` (run 1 & run 2) | FAIL (`sweep-bound`, 23/24) | **PASS (24/24 both runs)** | Round 8 failed under pre-sweep `kcompactd0` compaction (8 and 140 pre-sweep evictions; 262,144/262,144 refs dropped, `bad: 0`). Accepted Round 10b (`e62405df`) passes both archived tarballs: sweep spans 38.057 ms and 40.638 ms (cb sums 38.091 ms and 41.067 ms, well under 5 s) | [`S07/S07.json`](S07/S07.json), [`S07-r2/S07.json`](S07-r2/S07.json), [`S07/S07.collected.json`](S07/S07.collected.json) |
| `S08` | PASS | - | Hypercall/grant/foreign-map matrix and IOMMU (`07:00.0`, `09:00.0`), undo clean | [`S08/S08.json`](S08/S08.json) |
| `S09` | PASS | - | Restricted UAPI validation, read-only fault, failure injection | [`S09/S09.json`](S09/S09.json) |
| `S10` | PASS (reuse N/A) | - | All 6 teardown/death races pass; domain-ID reuse N/A on Qubes R4.3 Xen | [`S10/S10.json`](S10/S10.json) |
| `S11` | FAIL (27/28 each; union 28/28) | FAIL (expected on legacy r8 capture) | Round 8 drop-in contradiction: `S11-no-rustlog` passed `frontend-binding` and failed `other-keeps-rendering` (no `RUST_LOG` drop-in); `S11` with `90-lab-rustlog.conf` passed `other-keeps-rendering` and failed `frontend-binding`; `killed-qube-not-blocked` passed in both. Fixed in Round 10b via `amdgpu_cs_ioctl` tracefs with zero `/run` drop-ins; single-run zero-drop-in `S11` (28/28 PASS) is recorded in [`live-r10-rc5`](../live-r10-rc5-amd-20261216/S11/S11.json) | [`S11/S11.json`](S11/S11.json), [`S11-no-rustlog/S11.json`](S11-no-rustlog/S11.json) |
| `S12` | NOT RUN | - | Build-host regression check completed separately on the staged r10 tree (`6/6 PASS`) | [`s12-r10`](../../qa/lend-qa/evidence/s12-r10-20261216T004352Z/S12/S12.json) |

## C4(a), C5 final, and C6 bare-metal results (`r10-rc3`, KSM off)

| Area | Verdict | Key observed results | Record |
|---|---|---|---|
| `C4(a)` media-engine refusal (installed package) | `VERDICT candidate PASS (0 failed)` (13/13) | `hw_ip.gfx 0x1`, `compute 0x0`, `dma 0x1`, all 7 media rings `0x0`, `valid_codecs=0`, `vainfo` 0 VLD, VCN IB refused 1, guard lines 0, `not_nul_terminated=0` | [`logs/sn-run.log`](logs/sn-run.log) |
| `C5` final Wayland (`0.0.1-8`, Mesa `gpuvirtio3`) | PASS | `wl-gpu` Wayland (`Xwayland`/`qubes-composito`, `radeonsi`+`RADV`, `Rendering with the GPU renderer`, 0 assertions) vs `wl-control` X11 (`Xorg`); all 7 clients (`xeyes`, `glxgears`, `xterm`, `simple-egl`, `GTK Demo`, Chromium `ANGLE`, Firefox `radeonsi`) in own Qubes windows; `--capset drm` only; both nonces (`2718281828`, `1234567891`) 0/32,768 wrong in dom0 crop; `session-check` exit 0 (6/6); Rev 6 popup menu `0 -> 1 -> 0`; Rev 8 clipboard `RWF_NOWAIT` deny/allow/copy pass | [`logs/wl-session.log`](logs/wl-session.log), [`logs/wl-clients.log`](logs/wl-clients.log), [`logs/wl-nonce.log`](logs/wl-nonce.log), [`logs/wl-extra.log`](logs/wl-extra.log), [`wl/`](wl/) |
| `C6` host sandbox and `gntdev` restriction (`sechost` r3) | `VERDICT live-r10 new PASS (0 failed)` (85/85) | `frontend-every-thread-filtered PASS 9/9`, `frontend-probe:gntdev-map-other PASS ERR EPERM`, `server-probe:gntdev-map-other PASS ERR EPERM`, `frontend-probe-forbidden-call-kills PASS status=31`, `server-refuses-unrestricted-grant-device PASS rc=1`; 2 probe `syscall=258` lines, 0 frontend seccomp kills, `suppressed=0` | [`logs/sechost-verdict.log`](logs/sechost-verdict.log) |
| `C6` upstream-synced frontend teardown (`sechost-sync2`) | `RESULT PASS` (`stop` & `kill`) | `stop`: `Wrong magic value 0xffffffff`, no stuck vCPU, clean shutdown; `kill`: `qube-halted`, domain destroyed; 0 seccomp kills | [`logs/livecheck-stop.log`](logs/livecheck-stop.log), [`logs/livecheck-kill.log`](logs/livecheck-kill.log) |
| `C6` guest `virtio-gpu` unplug (`guest-unplug`) | PASS (before & after) | Before (VM kernel rel 2): hung `D`-state tasks (`render-check`, `gu-probe`); after (rel 4 `157dcfbe`): `D-TASKS: none`, `ops_after_release=0`, 15/15 PASS | [`logs/gu-before.log`](logs/gu-before.log), [`logs/gu-after.log`](logs/gu-after.log) |
| `C6` GPU hang blame and blocking (`gpuhang` r9r2) | `CHECK lines: 40, PASS 40, FAIL 0` | Fault injection on `fedora-44-gpu` + VM kernel rel 4: guilty qube blamed and blocked (`qvm-features`), next start refused until cleared, innocent qube unaffected, killed server blocks no qube, observer active before/after, 0 devcoredumps left, dom0 never wedged | [`logs/gpuhang-run.log`](logs/gpuhang-run.log) |

## What this does not show

- Final `r10-rc5` bare-metal AMD verification (now completed and recorded in [`evidence/live-r10-rc5-amd-20261216/`](../live-r10-rc5-amd-20261216/README.md), including single-run zero-drop-in `S11` 28/28 PASS and co-installed `C4(b)` 48/48 PASS).
- Separate `virtio-media` hardware video decode (`C4(b)` is absent in `r10-rc3` and verified in [`evidence/video-c4b-amd-20261215/`](../video-c4b-amd-20261215/README.md) and [`evidence/live-r10-rc5-amd-20261216/`](../live-r10-rc5-amd-20261216/README.md)).
- `S12` build-host regression run against the staged r10 release tree (now completed and recorded in [`qa/lend-qa/evidence/s12-r10-20261216T004352Z/`](../../qa/lend-qa/evidence/s12-r10-20261216T004352Z/README.md)).
- Final `virtgpu-test-r10` AMD install-guide replay (now completed and recorded in [`evidence/replay-amd-20261216/REPLAY.md`](../replay-amd-20261216/REPLAY.md)).
