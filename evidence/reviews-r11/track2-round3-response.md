# Round 3 review: response (author: Claude Opus 5.5)

Review: `round3-gemini.md` (gemini-4-carbon), verdict ACCEPT WITH FIXES. All
seven round-2 findings were confirmed FIXED; 3 new findings, all fixed.

| ID | Outcome | What changed | Proof |
|---|---|---|---|
| R3-F1 (MINOR) | (a) fixed | `handle_window_dmabuf()` answers `QUBES_DMABUF_ERR_WINDOW` for the whole-screen window (`FULLSCREEN_WINDOW_ID`), as for docked tray icons, so no GPU buffer ever backs the shared memory that other windows draw from, and the `MSG_UNMAP` exception of that window no longer matters. DESIGN.md lists the whole-screen window under `ERR_WINDOW`. | e2e `case_refusals`: "whole-screen window refused". |
| R3-F2 (NIT) | (a) fixed | `now_ms()` moved above the comment of `recv_datagram()`, and `send_window_dmabuf_ack()` above the `MSG_DOCK` comment of `handle_dock()`. | Code. |
| R3-F3 (NIT) | (a) fixed | `run-all-summary.txt` comes from a fresh full run with the fixed RPM check (all RPMs installed in one transaction). `case_settle_redraw` now also sends a 64x32 update after the full one and checks the exact count: 4 draws, `2 × 131072 + 2 × 8192` bytes in the MIT-SHM fallback, so a settle redraw of the whole window would fail it. | `logs/run-all-summary.txt`; e2e `case_settle_redraw` "each update is drawn once more, its own area only". |
