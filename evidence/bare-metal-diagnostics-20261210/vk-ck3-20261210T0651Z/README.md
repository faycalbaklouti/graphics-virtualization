<!-- Published copy of the orchestrator's live record live/vk-ck3-20261210T0651Z/README.md (sha256 5712887c62b45cef1a88867e9e7d682db68f0b5bb79fae88ec4d2ecd01d76af5): copy as written; the second build host's alias replaced by `<second build host>` (2) and by `second-build-host` in file names (0); the Vulkan conformance version, which looks like an IPv4 address, replaced by `<ipv4-masked>` (1); nothing else is changed. -->
# vk-export checkpoint 3: which blobs fail their dma-buf export (DIAGNOSTIC, NOT EVIDENCE)

Run by the orchestrator on the bare-metal candidate Qubes R4.3.2 (dom0 boot d0b5cd55) on 2026-12-10, 06:51-06:54 UTC.

## Result

All 5 `failed to get dmabuf fd: Operation not permitted` lines were rutabaga's own export at the creation of blobs that the guest can neither map nor share. Each was a 128 KiB VRAM object with `NO_CPU_ACCESS`, `VM_ALWAYS_VALID` and `EXPLICIT_SYNC`, and `blob_flags=0x0`. The server refused no export (`server_export_refusals=0`), and 0 failures were left unattributed.

The client again presented both nonces with the patched RADV (`Mesa 26.2.8 (git-26b7104b6f)`) and exited 0. 4 of 5 verdicts passed; `server_exported_every_blob_it_needed` failed on these 5 lines, as checkpoint 3's EXPECTED.md predicted.

## What it ran

- Inputs, each checked by sha256 on <second build host> and in dom0 (records/steps.txt):
  - round 1's out/stage/ (RADV 87af9694..., server 3f19584d...);
  - vk-nonce-present round 3 (066cb3fe...), extracted from the 20261209T2315Z off-host set B;
  - round 2's out-r2/live-ck3/vk-export-ck3.sh (bffbc6e2...);
  - live-diag4's 02-dropins.sh and 08-revert.sh.
- Steps: live-diag4's drop-ins (exit 0), `bash vk-export-ck3.sh run gpu-diag2` (exit 1, the number of failed verdicts), live-diag4's revert (exit 0).
- The server ran with `RUST_LOG=warn,rutabaga_gfx::virgl_renderer=debug`, set by the script's runtime drop-in, and the script removed that drop-in at the end.

## State after

0 drop-ins, gpu-diag2 halted, only Domain-0 running, 0 active GPU units. dom0's /run/vk-export and the run directory were removed after records/09-state-after.txt was taken, and the <second build host> scratch directory was removed. The lease, the marker and the watchdog were not touched.

## Privacy check

The records hold 0 audit or sshd lines. The one address-like string, `<ipv4-masked>`, is RADV's Vulkan conformance version.

## Files

- records/summary.txt: client lines, verdicts and the CK3 attribution.
- records/04-ck3-run.out: the full transcript, 1383 lines.
- records/steps.txt: every step with its time.
- scripts/: the driver and the helper scripts that ran.
