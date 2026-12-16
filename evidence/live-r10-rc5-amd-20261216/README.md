# Bare-metal AMD r10-rc5 acceptance and hardening verification (Qubes OS R4.3.2, 2026-12-16)

On bare-metal Qubes OS R4.3.2 with an AMD Ryzen 7 9700X integrated Radeon GPU (PCI ID `1002:13c0`), the final signed `r10-rc5` package set passed every bare-metal acceptance and hardening check under accepted harness Round 10b (`e62405df`) and video `live-kit-r7` (`da275e89`): `S01`-`S11` all 11/11 PASS (273/273 applicable checks, including first-try `S07` 24/24 PASS and single-run zero-drop-in `S11` 28/28 PASS), `C4(a)` media-engine blocking (13/13), `C4(b)` co-installed validated AV1/VP9 hardware video decode (48/48 across 1,067 sessions), `C5` Wayland final (7 clients, both Vulkan nonces 0/32,768 wrong, menus, Rev 8 clipboard), `C6` host sandbox and `gntdev` restriction (`sechost` 85/0), `sechost-sync2` `stop`/`kill`, `guest-unplug` (VM kernel release 5, 15/15), and `gpuhang` fault injection (40/40).

Scope: bare-metal Qubes OS R4.3.2 on AMD Ryzen 7 9700X Radeon iGPU (`1002:13c0`), run `live-r10-rc5-20261215T2337Z`, KSM off (`ksm_run=0`), `printk_ratelimit=0`, 0 `callbacks suppressed`, 0 `qubes-vhost-fro` seccomp lines. Signed `r10-rc5` packages (`SHA256SUMS` `ad25dfef` dom0 and `16ece81c` VM, lab key `7406 F760 8848 0BD9 E8FA 7D24 BFE7 78D7 F452 0614`): `kernel-latest 7.3.7-1.qubes.virtgpulab4` (`privcmd` `27dc9628`), `qubes-virtgpu-dom0 0^20261215.1100-1.r10rc5.virtgpulab1` (`07b2724c`), `qubes-core-dom0 4.3.53-1.virtgpulab3~r10rc4` (`043f65bb`), `qubes-video-host 0^20261215.0800-1.r10rc4.virtgpulab1`, `qubes-video-va-radeonsi 25.0.7-1`, `libvirt-* 10.5.0-3.virtgpulab2~r10rc4`, `qubes-virtgpu-vm-kernel 7.4.0~rc4^next20261127-5.virtgpulab1` (`vmlinuz` `314b1e17`), `xen-* 4.19.6-7.virtgpulab3`, Mesa `26.2.8-1.fc44.gpuvirtio4`, and `qubes-gui-agent-wayland 0.0.1-8.allgpu`. After the window, the machine reverted to the exact 1,373-package `r9` baseline (`7a8bd14d`), restored `fedora-44-gpu` (`1,909` packages `dda94629`), and returned cleanly to recovery Debian 13.

## `lend-qa` S01 to S11 (`r10-rc5`, harness Round 10b `e62405df`, KSM off)

| Case | Verdict | Checks | Key observed results | Record |
|---|---|---|---|---|
| `S01` | `VERDICT S01 PASS failed=-` | 19/19 | Stock `6.18.51`, candidate `7.3.7-virtgpulab4`, Debian 13 recovery, and return boot all pass (`S01.expect` pinned to `virtgpulab4`) | [`S01/S01.json`](S01/S01.json) |
| `S02` | `VERDICT S02 PASS failed=-` | 58/58 | Per-qube opt-in, 2 servers `--capset drm`, negative controls (opted-out, disposable/clone copy, wrong UUID, revoked, HVM) | [`S02/S02.json`](S02/S02.json) |
| `S03` | `VERDICT S03 PASS failed=-` | 10/10 | Native OpenGL `radeonsi`; media ring rejected (`Invalid ring_idx value: 3`) | [`S03/S03.json`](S03/S03.json) |
| `S04` | `VERDICT S04 PASS failed=-` | 16/16 | Native Vulkan `RADV` nonce frames, calibration + run exit 0 | [`S04/S04.json`](S04/S04.json) |
| `S05` | `VERDICT S05 PASS failed=-` (`move-distinct-nodes` N/A) | 12/12 | Shmem page-out and refault; single NUMA node | [`S05/S05.json`](S05/S05.json) |
| `S06` | `VERDICT S06 PASS failed=-` | 16/16 | Live `amdgpu` VRAM/GTT BO displacement and refault | [`S06/S06.json`](S06/S06.json) |
| `S07` | `VERDICT S07 PASS failed=-` | 24/24 | First-try PASS: `262,144` pages, `0` pre-sweep callbacks, `1` sweep callback, sweep span `40.279 ms` (cb sum `40.279 ms`, well under 5 s), `262,144/262,144` refs put, `bad: 0` | [`S07/S07.json`](S07/S07.json) |
| `S08` | `VERDICT S08 PASS failed=-` | 19/19 | Hypercall/grant/foreign-map matrix, IOMMU (`07:00.0`, `09:00.0`), `hugepages=1`, undo clean | [`S08/S08.json`](S08/S08.json) |
| `S09` | `VERDICT S09 PASS failed=-` | 19/19 | Restricted UAPI validation, read-only fault, failure injection | [`S09/S09.json`](S09/S09.json) |
| `S10` | `VERDICT S10 PASS failed=-` (4 reuse checks N/A) | 52/52 | All 6 teardown/death races pass; domain-ID reuse checks N/A on Qubes R4.3 Xen | [`S10/S10.json`](S10/S10.json) |
| `S11` | `VERDICT S11 PASS failed=-` | 28/28 | Single run with zero `qubes-virtgpu-host@.service.d/` drop-ins; `render-node-amd`, `other-keeps-rendering`, `frontend-binding`, `killed-qube-not-blocked`, `stale-socket-rejected`, `restart-qubesd-survives`, and `cross-qube-denied` (`EPERM`) all pass; `WARNING:` 0->0 | [`S11/S11.json`](S11/S11.json) |

Build-host regression (`S12`) ran separately on the build host against the staged release tree and passed 6/6 ([`qa/lend-qa/evidence/s12-r10-20261216T004352Z/`](../../qa/lend-qa/evidence/s12-r10-20261216T004352Z/README.md)).

## C4(a), C4(b), C5, and C6 bare-metal results (`r10-rc5`, KSM off)

| Area | Verdict | Key observed results | Record |
|---|---|---|---|
| `C4(a)` media-engine refusal (installed `r10-rc5`) | `VERDICT candidate PASS (0 failed)` (13/13) | `hw_ip.gfx 0x1`, `compute 0x0`, `dma 0x1`, all 7 media rings `0x0`, `valid_codecs=0`, `vainfo` 0 VLD, VCN IB refused 1, guard lines 0, `not_nul_terminated=0` | [`logs/c4a-run.log`](logs/c4a-run.log), [`logs/c4a-probe.txt`](logs/c4a-probe.txt), [`logs/c4a-vainfo.txt`](logs/c4a-vainfo.txt) |
| `C4(b)` validated hardware video decode (`live-kit-r7`, co-installed on `r10-rc5`) | `C4B VERDICT PASS: 48 passed, 0 failed` | `c4b-ctl` control 5/5; `c4b-vid` dynamic UID 65514, `NoNewPrivs=1`, `Seccomp=2` (33 filters), `CapEff=0`, `/dev/video0` bound to `virtio-media`; 7+7 bit-exact AV1/VP9 decodes, 53/53 malformed and 1,000/1,000 fuzzed units validated before VA-API in 27 s; 0 seccomp kills in 19,733 kernel lines, 0 `amdgpu` errors in 68 lines; 0 `qubes-video-host@*` units left | [`logs/c4b-judge.log`](logs/c4b-judge.log), [`c4b/control.txt`](c4b/control.txt), [`c4b/optin.txt`](c4b/optin.txt), [`c4b/after.txt`](c4b/after.txt), [`c4b/meta.txt`](c4b/meta.txt) |
| `C5` Wayland final (`0.0.1-8`, Mesa `gpuvirtio4`) | PASS | `wl-gpu` Wayland (`qubes-compositor` + rootless `Xwayland`, `radeonsi`+`RADV`, `Rendering with the GPU renderer`) vs `wl-control` X11; 7 clients (`xeyes`, `xterm`, `glxgears` 62.3 FPS, `simple-egl`, `GTK Demo`, Chromium `ANGLE`, Firefox `radeonsi`) in own Qubes windows (`Xwayland` holds only `xterm`/`xeyes`/`glxgears`); both Vulkan nonces (`2718281828`, `1234567891`) 0/32,768 wrong in dom0 crop; `session-check` 6/6; Rev 6 popup menu `0 -> 1 -> 0`; Rev 8 clipboard `RWF_NOWAIT` `65536 -> EAGAIN`, deny `20000`, allow `PASTED 1 1 1 size 0`, copy `wl-gpu 20000 match 1 1 1` | [`wl/session.txt`](wl/session.txt), [`wl/clients.txt`](wl/clients.txt), [`wl/nonce.txt`](wl/nonce.txt), [`wl/clipboard-rev8.txt`](wl/clipboard-rev8.txt), [`wl/menu-open.txt`](wl/menu-open.txt), [`wl/menu-closed.txt`](wl/menu-closed.txt) |
| `C6` host sandbox and `gntdev` restriction (`sechost` r3) | `VERDICT live-r10-rc5 new PASS (0 failed)` (85/0) | `frontend-every-thread-filtered PASS 9/9`, `frontend-probe:gntdev-map-other PASS ERR EPERM`, `server-probe:gntdev-map-other PASS ERR EPERM`, `frontend-probe-forbidden-call-kills PASS status=31`, `server-refuses-unrestricted-grant-device PASS rc=1`; 2 probe `syscall=258` lines, 0 frontend seccomp kills, `suppressed=0` | [`logs/sechost-verdict.log`](logs/sechost-verdict.log) |
| `C6` upstream-synced frontend teardown (`sechost-sync2`, `65691ea2`) | `RESULT PASS` (`stop` & `kill`) | `stop`: `MagicValue 0xffffffff`, no stuck vCPU, clean shutdown; `kill`: `qube-halted`, domain 49 destroyed; 0 seccomp kills | [`logs/livecheck-stop.log`](logs/livecheck-stop.log), [`logs/livecheck-kill.log`](logs/livecheck-kill.log) |
| `C6` guest `virtio-gpu` unplug (`guest-unplug`, VM kernel rel 5 `314b1e17`) | `VERDICT phase=after run=live-after-1 result=PASS fails=0` (15/15) | `D-TASKS: none`, `ops_after_release=0`, 0 kernel bugs or grant alerts | [`logs/gu-after.log`](logs/gu-after.log) |
| `C6` GPU hang blame and blocking (`gpuhang` r9r2, VM kernel rel 5) | `CHECK lines: 40, PASS 40, FAIL 0` | Fault injection on `fedora-44-gpu` + VM kernel rel 5: guilty qube blamed and blocked via `qvm-features`, next start refused until cleared, innocent qube unaffected, killed server blocks no qube, observer active, 0 devcoredumps left, dom0 never wedged | [`logs/gpuhang-run.log`](logs/gpuhang-run.log), [`logs/gpuhang.log`](logs/gpuhang.log) |

## Operational note from installation

Running the lab's unmodified `install-rc.sh` failed its post-install `rpm -V --nomtime` check on `%ghost /boot/initramfs-7.3.7-1.qubes.virtgpulab4.fc41.x86_64.img` (`dracut` writes mode `0600` while the RPM header lists `0644`, matching `virtgpulab3`) and rolled back cleanly to `r9`. Installing the untouched signed `r10-rc5` bundle (`ad25dfef`, 64/64) with `--noghost` on the verification check passed `rpm -V --nomtime --noghost` with `initramfs` mode `0600`, and unmodified `revert-r9.sh` returned dom0 cleanly to the 1,373-package `r9` baseline.

## Privacy redaction and withholding

The full lab archive (`SHA256SUMS` digest `dc1c53ae`, 736 files) contains three raw dom0 logs (`c4b-video/rec-live-r10-rc5-20261215T2337Z/kernel.txt`, `gpuhang/20261216T015630Z-r9/failed-start.journal`, and `gpuhang/20261216T015630Z-r9/kernel.journal`) that carry sshd audit IPv4 lines and boot `igb` NIC MAC lines. Those three raw logs are withheld from this public repository; the verdicts computed over them remain in [`logs/c4b-judge.log`](logs/c4b-judge.log) and [`logs/gpuhang-run.log`](logs/gpuhang-run.log). One internal host-alias token on line 2 of [`logs/c4a-run.log`](logs/c4a-run.log) was replaced with `bare-metal AMD` before publication.

## What this does not show

- Other AMD GPU models (tested on one Ryzen 7 9700X integrated Radeon GPU `1002:13c0`).
- H.264 or HEVC hardware video decode or guest browser VA-API (`C4(b)` ships patent-unencumbered AV1 and VP9 through `virtio-media` on AMD VCN only).
- `S05` multi-node NUMA movement (`move-distinct-nodes` is N/A on a single-node machine) and `S10` Xen domain-ID reuse (N/A on Qubes R4.3 Xen).
- Intel Gen12+ or NVIDIA bare-metal hardware (Gen9.5 Intel is recorded in [`evidence/intel-gen95-20261215/`](../intel-gen95-20261215/README.md); Gen12+ Intel and NVIDIA remain blocked on hardware).
- Upstream merge status: none of these patches is merged upstream in Xen, Linux, libvirt, or Qubes OS.
