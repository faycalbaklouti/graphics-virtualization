<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

Status: attempt 1 stopped on a provider connection error (broken pipe) at about 17:50 UTC on 14 Dec. Kept as found; the retried review writes REVIEW-4.md.

Verdict: PENDING

Independent adversarial review of video workstream round 4 (`<internal-record>`, section "Round 4", and `<internal-record>`) against `<internal-record>`, `<internal-record>`, and the Linux kernel V4L2 stateful decoder specification (`Documentation/userspace-api/media/v4l/dev-decoder.rst`).

Reviewed artifacts (read-only audit in progress):
- `virtio-media` at `0ec24feb359c` (`1` new commit on `1a928c301f8c`; `16` patches on `b4439290`)
- `vhost-device` at `a5252ee8851a` (unchanged from round 3; `9` patches on `50c73d0`)
- `qubes-video-host` at `1ac1e25ee2d9` (`4` new commits on `893c0f246da0`; `24` patches on workstream's `3c533ce`)
- `<internal-record>,REVIEW-REQUEST.md,TRANSITION-TABLE.md,REVIEW-3.md,R4-BRIEF.md}` and `<internal-record>`

Planned checks (in progress):
1. State-by-state audit of `DecoderState::transition` (`TRANSITION-TABLE.md`, `46` states x `21` commands/events) against `Documentation/userspace-api/media/v4l/dev-decoder.rst`, and single-point enforcement across `virtio-media` and `qvh-backend`.
2. Custom adversarial state-machine sequences driven against the real decoder and full service (`qubes-video-host` + `qvh-backend` VA thread).
3. Shipped systemd unit sandbox probe under `units/qubes-video-host@.service` exact properties: `execve`, `execveat`, dynamic-loader/memfd paths, and every syscall in `seccomp/never.list` before stage 2 and after stage 2.
4. Concurrent-session pixel-budget audit across `STREAMOFF`, `REQBUFS(0)`, `VHOST_USER_RESET_DEVICE`, failed resume, and session close.
5. Six new independent one-site production-code mutants (`RM4-01` to `RM4-06`) tested against the full crate suites.

## Summary of findings

Pending completion of checks 1 to 5.

## Findings

Pending.

## Notes

Pending.

## Checked and holds

Pending.
