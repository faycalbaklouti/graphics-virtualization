# Independent review records for r10 (2026-12-13 to 2026-12-16)

This directory archives the final passing independent review record for every r10 workstream and release candidate (27 records), the two review rounds of acceptance harness Round 10c for r10.1, and the 3 documented incomplete review records where a review stopped before completion. Every file is redacted for public archival: lab host aliases, internal paths, cloud identifiers, internal workstream IDs, and reviewer tool names are replaced with placeholders, while technical findings, verification commands, and verdicts are preserved.

A second review by a separate independent reviewer was not completed for every r10 change due to provider safety stops and infrastructure cutoffs; those gaps are noted alongside the incomplete records below and in [`docs/security-compliance.md`](../../docs/security-compliance.md).

## Final passing reviews

| Area | Rounds | Final verdict | Record |
|---|---|---|---|
| GPU hang blame and qube blocking (`gpuhang`) | 1-6 FAIL; 7-9 PASS-WITH-FINDINGS | PASS-WITH-FINDINGS | [`gpuhang-review-9.md`](gpuhang-review-9.md) |
| GPU hang bare-metal live kit | 1 FAIL; 2 PASS-WITH-FINDINGS | PASS-WITH-FINDINGS | [`gpuhang-review-livekit-2.md`](gpuhang-review-livekit-2.md) |
| Guest `virtio-gpu` device removal (`guest-unplug`) | 1-3 FAIL; 4 PASS-WITH-FINDINGS | PASS-WITH-FINDINGS | [`guest-unplug-review-4.md`](guest-unplug-review-4.md) |
| Acceptance harness `lend-qa` (Round 8, Intel i915 + strict unit binding) | 1-3 FAIL; 4-5 PASS-WITH-FINDINGS; 6 FAIL; 7 PASS-WITH-FINDINGS; 8 PASS | PASS | [`harness-review-8.md`](harness-review-8.md) |
| Acceptance harness `lend-qa` (Round 10b, S07 kcompactd0 + S11 AMD tracefs + rc5 video unit) | 9 FAIL; 10 INCOMPLETE; 10b PASS-WITH-FINDINGS (4 Low test-coverage notes) | PASS-WITH-FINDINGS | [`harness-review-10b.md`](harness-review-10b.md) |
| Acceptance harness `lend-qa` (Round 10c, NVIDIA `nouveau` support) and multi-vendor `vk-nonce-present` (`--driver anv\|nvk\|radv`, `--wayland`) | 1 PASS-WITH-FINDINGS (1 Medium, 3 Low in the harness; 0 in `vk-nonce-present`); 2 PASS (0 findings) | PASS | [`REVIEW-R10C.md`](REVIEW-R10C.md), [`REVIEW-R10C-R2.md`](REVIEW-R10C-R2.md) |
| Intel guest Mesa virtio backend (`gpuvirtio3`/`4`) | 1 PASS-WITH-FINDINGS | PASS-WITH-FINDINGS | [`intel-review.md`](intel-review.md) |
| NVIDIA `nouveau` native context design (v3) | 1-2 FAIL; 3 PASS-WITH-FINDINGS | PASS-WITH-FINDINGS | [`nv-design-review-3.md`](nv-design-review-3.md) |
| NVIDIA `nouveau` native context implementation (`nv-kernel`, `nv-host`, `nv-guest`) | 1-3 FAIL; 4 PASS-WITH-FINDINGS | PASS-WITH-FINDINGS | [`nv-impl-review-4.md`](nv-impl-review-4.md) |
| r10 dom0 `qubes-virtgpu-dom0` packaging recipe | 1 PASS-WITH-FINDINGS | PASS-WITH-FINDINGS | [`pkg-review.md`](pkg-review.md) |
| r10 `qubes-core-dom0` packaging and install/revert scripts | 1-5 PASS-WITH-FINDINGS; 6 FAIL; 7-8 PASS-WITH-FINDINGS | PASS-WITH-FINDINGS | [`pkg-core-review-8.md`](pkg-core-review-8.md) |
| r10 guest template packaging (`pkg-vm`) | 1-5 PASS-WITH-FINDINGS; 6 PASS | PASS | [`pkg-vm-review-6.md`](pkg-vm-review-6.md) |
| Public repository publication pass 3 (`9fa84e1`) | 1 FAIL; 2 PASS-WITH-FINDINGS; 3 PASS | PASS | [`publish-review-3.md`](publish-review-3.md) |
| Release candidate `r10-rc3` assembly | 1 PASS-WITH-FINDINGS (1 Minor, 2 Low) | PASS-WITH-FINDINGS | [`r10-assembly-review-rc3.md`](r10-assembly-review-rc3.md) |
| Release candidate `r10-rc5` assembly (Round 2 closing F1-F4) | 1 FAIL; 2 PASS-WITH-FINDINGS (2 Low) | PASS-WITH-FINDINGS | [`r10-rc5-review-r2.md`](r10-rc5-review-r2.md) |
| Host frontend sandbox and `gntdev` negative probes | 1 FAIL; 2-3 PASS-WITH-FINDINGS | PASS-WITH-FINDINGS | [`sechost-review-3.md`](sechost-review-3.md) |
| Upstream-synced frontend sandbox and connect timeout | 1-6 PASS-WITH-FINDINGS (2 Minor) | PASS-WITH-FINDINGS | [`sechost-sync2-review-6.md`](sechost-sync2-review-6.md) |
| Native-context media-engine refusal (`secnative`) | 1-3 PASS-WITH-FINDINGS; 4-5 PASS; 6 PASS-WITH-FINDINGS (2 Low) | PASS-WITH-FINDINGS | [`secnative-review-6.md`](secnative-review-6.md) |
| Upstream `qubes-vhost-frontend` rebase (`sync2`) | 1 FAIL; 2 PASS-WITH-FINDINGS; 3 PASS | PASS | [`sync2-review-3.md`](sync2-review-3.md) |
| Validated hardware video decode design (v3.3) | 1-2 FAIL; 3-3.3 PASS-WITH-FINDINGS | PASS-WITH-FINDINGS | [`video-design-review-3.3.md`](video-design-review-3.3.md) |
| Validated video core parser and validator (`video-core`) | 1-2 FAIL; 3 PASS-WITH-FINDINGS | PASS-WITH-FINDINGS | [`video-core-review-3.md`](video-core-review-3.md) |
| Validated video dom0 integration (`video-dom0`) | 1-3 PASS-WITH-FINDINGS | PASS-WITH-FINDINGS | [`video-dom0-review-3.md`](video-dom0-review-3.md) |
| Validated video guest `virtio-media` driver (`video-guest`) | 1-2 PASS-WITH-FINDINGS | PASS-WITH-FINDINGS | [`video-guest-review-2.md`](video-guest-review-2.md) |
| Validated video end-to-end integration (`video-integration`) | 1 PASS-WITH-FINDINGS | PASS-WITH-FINDINGS | [`video-integration-review-1.md`](video-integration-review-1.md) |
| Validated video signed RPM packages (`video-rc4`, 16 RPMs) | 1 FAIL; 2-3 PASS | PASS | [`video-rc4-review-3.md`](video-rc4-review-3.md) |
| Validated video bare-metal live kit (`live-kit-r7`) | 4-6 PASS-WITH-FINDINGS; 7 PASS (0 findings) | PASS | [`video-rc4-review-7.md`](video-rc4-review-7.md) |
| Validated video sandboxed host service (`video-service`) | 1-4 FAIL; 5-6 PASS-WITH-FINDINGS | PASS-WITH-FINDINGS | [`video-service-review-6.md`](video-service-review-6.md) |
| In-qube GPU Wayland agent (`qubes-gui-agent-wayland` `0.0.1-8`) | 1-6 PASS-WITH-FINDINGS; 7 FAIL; 8 PASS-WITH-FINDINGS (2 Low) | PASS-WITH-FINDINGS | [`wayland-review-8.md`](wayland-review-8.md) |

## Documented incomplete reviews

| Area | Reason stopped | Follow-up | Record |
|---|---|---|---|
| Acceptance harness `lend-qa` Round 10 (NVIDIA + S07/S11) | Secondary cloud build account lost API authentication (`HTTP 401 AuthFailure`) mid-run at ~19:56 UTC on 2026-12-15 before Python runtime suites completed | Bare-metal AMD and Intel S07/S11 fixes rebuilt and accepted as Round 10b (`harness-review-10b.md`); the NVIDIA part was rebuilt on Round 10b as Round 10c and reviewed in two rounds (`REVIEW-R10C.md`, `REVIEW-R10C-R2.md`) | [`harness-review-10-incomplete.md`](harness-review-10-incomplete.md) |
| Validated video guest driver (`video-guest`, initial attempt) | External provider content filter stopped the review on 2026-12-14 at 15:46 UTC | Completed by another independent reviewer across Rounds 1 and 2 (`video-guest-review-2.md`) | [`video-guest-review-incomplete.md`](video-guest-review-incomplete.md) |
| Validated video host service (`video-service` Round 4, attempt 1) | Provider connection error (broken pipe) on 2026-12-14 at ~17:50 UTC | Retried and completed as Round 4 (FAIL), then fixed and passed in Rounds 5 and 6 (`video-service-review-6.md`) | [`video-service-review-4-incomplete.md`](video-service-review-4-incomplete.md) |

Earlier provider-safeguard stops on second-reviewer passes (including Wayland Round 6 and the r9 lending series) also left those secondary reviews incomplete and are recorded as such in [`docs/security-compliance.md`](../../docs/security-compliance.md).
