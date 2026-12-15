# Bare-metal AMD validated hardware video decode (C4(b)): 48/48 PASS (Qubes OS R4.3.2, 2026-12-15)

On one bare-metal Qubes OS R4.3.2 host with an AMD Ryzen 7 9700X integrated Radeon GPU (PCI ID `1002:13c0`), the separate opt-in `virtio-media` hardware video decode service (`qubes-video-host` with `cros-codecs` bitstream validation before host VA-API) passed all 48 checks across 1,067 decode sessions in 66 seconds (`C4B VERDICT PASS: 48 passed, 0 failed`), reverted dom0 cleanly to the exact 1,373-package `r9` baseline, and returned to recovery Debian 13.

Scope: bare-metal Qubes R4.3.2 on AMD Ryzen 7 9700X Radeon iGPU (`1002:13c0`), signed `video-rc4` packages (16 lab-signed RPMs, `qubes-video-host-0^20261215.0800-1.r10rc4.virtgpulab1.fc41`, `qubes-video-va-radeonsi-25.0.7-1.fc41`, identical to the video packages in signed `r10-rc5`), `live-kit-r7` (independent review: PASS, 0 findings), KSM off (`ksm_run=0`), dom0 `boot_id` `a07fa530-d691-4cb2-bd35-5a197647b555`, Xen `4.19.6`, kernel `7.3.7-1.qubes.virtgpulab3.fc41.x86_64`.

## Execution steps (2026-12-15 UTC)

| Step | Action | Result | Log |
|---|---|---|---|
| 1 | Install 16 signed `video-rc4` RPMs on `r9` baseline | `C4B-INSTALL PASS: 16 packages (2 new), 0 unsatisfied dependencies, rpm -V clean` | [`state/step1-install.log`](state/step1-install.log) |
| 2 | Create control qube `c4b-ctl` (no opt-in) and opted-in qube `c4b-vid` (`video-decode` UUID) | `C4B-QUBES created` | [`state/step2-qubes-create.log`](state/step2-qubes-create.log) |
| 3 | Run 1,067 sessions (7 initial decodes, 53 malformed, 1,000 fuzzed, 7 follow-up decodes) | `C4B-RUN recorded` in 66 s (exit 0) | [`state/step3-run.log`](state/step3-run.log) |
| 4 | Run independent judge `c4b-judge.py` | `C4B VERDICT PASS: 48 passed, 0 failed` (exit 0) | [`state/step4-judge.log`](state/step4-judge.log) |
| 5 | Destroy throwaway qubes and verify zero residual `qubes-video-host@*` units | `C4B-QUBES removed c4b-ctl and c4b-vid` (0 units left) | [`state/step5-destroy.log`](state/step5-destroy.log) |
| 6 | Revert to exact 1,373-package `r9` baseline (`7a8bd14d`) | `C4B-REVERT PASS`, `rpm -Va` 38 lines identical (`5904a2f62661a713`), KSM 0 | [`state/step6-revert.log`](state/step6-revert.log), [`state/before-state.txt`](state/before-state.txt), [`state/after-state.txt`](state/after-state.txt) |

## Judge 48-check summary

| Group | Checks | Result | Record |
|---|---|---|---|
| Control qube (`c4b-ctl`) | No `/dev/video*`, no `virtio_media` module, no `qubes-video-host` unit, no video record/socket dir, no XenStore backend | 5/5 PASS | [`rec/control.txt`](rec/control.txt), [`state/step4-judge.log`](state/step4-judge.log) |
| Opted-in qube (`c4b-vid`) & sandbox | Unit active (pid 7959), dynamic UID 65514, `NoNewPrivs=1`, `Seccomp=2` (33 stage-1 + stage-2 filters), `CapEff=0`, private VA driver mapped, `/dev/video0` bound to `virtio-media`, 1 XenStore backend, video record names UUID, frontend active | 10/10 PASS | [`rec/optin.txt`](rec/optin.txt), [`state/step4-judge.log`](state/step4-judge.log) |
| Guest payload parity | Client and streams inside guest equal kit (68/68 files) | 1/1 PASS | [`rec/guest-sums.txt`](rec/guest-sums.txt) |
| Initial hardware decode | 7 reference streams (4 AV1 + 3 VP9) bit-exact vs `dav1d`/`libvpx`; flipped-bit and cross-stream negative controls refused; 7 closed sessions, 0 rejected | 11/11 PASS | [`state/step4-judge.log`](state/step4-judge.log) |
| Malformed bitstream rejection | 53 closed sessions for 53 malformed streams; every stream refused at expected unit and rule before VA-API, planning only valid pictures before it | 2/2 PASS | [`state/step4-judge.log`](state/step4-judge.log) |
| Fuzzed corpus rejection | 1,000 closed sessions for 1,000 sampled fuzzed units; every unit matches unit-tier verdict with exact counters (`received=2`; REJECT `rej=1 planned=1 shown=0`; ACCEPT `rej=0` with `planned=2/shown=0` or `planned=1/shown=1`; 974 refused + 26 accepted with DRC) | 2/2 PASS | [`state/step4-judge.log`](state/step4-judge.log) |
| Follow-up hardware decode | Same 11 checks on all 7 AV1/VP9 streams after the 1,053 malformed and fuzzed sessions | 11/11 PASS | [`state/step4-judge.log`](state/step4-judge.log) |
| Stability & teardown | Same service PID 7959 (0 restarts), 0 SIGSYS/core in 2,103 service lines, 0 seccomp kills in 1,536 kernel lines, 0 `amdgpu` errors/timeouts/resets in 68 lines, teardown clean | 5/5 PASS | [`rec/after.txt`](rec/after.txt), [`state/step4-judge.log`](state/step4-judge.log) |
| Provenance | Valid dom0 `boot_id` (`a07fa530`), Xen `4.19.6`, UTC date `2026-12-15T17:05:37Z` | 1/1 PASS | [`rec/meta.txt`](rec/meta.txt) |

## Privacy withholding

The full lab archive (`SHA256SUMS` digest `7ef4a03c1a971cda`, 210 files) also contains `kernel.txt`, provider serial-over-LAN logs, and heartbeat logs that carry host IPv4 addresses, NIC MAC addresses, and IPMI hostnames. Those raw host-network logs are withheld from this public repository; the 13 files staged here carry zero host addresses, MAC addresses, or provider identifiers.

## What this does not show

- H.264 or HEVC hardware decode (only patent-unencumbered AV1 and VP9 via AMD VCN are built and shipped).
- Intel or NVIDIA hardware video decode (`qubes-video-va-radeonsi` is AMD-only).
- Browser hardware video decoding inside a qube (requires a guest VA-API frontend to `virtio-media`, not implemented).
- Co-installed `r10-rc5` regression window (pending final `live-r10-rc5` run).
