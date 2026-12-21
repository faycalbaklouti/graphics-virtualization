Model: gemini/gemini-4-carbon (Google Gemini 4 Carbon)

## Round 3 findings

| ID | Status | Evidence |
|---|---|---|
| R3-F1 | FIXED | `handle_window_dmabuf()` (`xside.c:4494-4498`) is the sole GPU-buffer attach path and refuses `vm_window->remote_winid == FULLSCREEN_WINDOW_ID` (`0`, set once in `handle_create()` at `xside.c:3391`) before export or import with `QUBES_DMABUF_ERR_WINDOW` (`5`), matching `DESIGN.md:100`. `case_refusals` (`e2e.py:370-372`) fails on the pre-review binary (`e2e-qubes-guid.socket-asan.round0/run.log:23`, `run-all-summary.txt:63`) and passes on the revised binaries (`e2e-qubes-guid.socket-asan/run.log:23`, `refusals.stderr:20` status `5`, `e2e-dri3-qubes-guid.socket-asan/run.log:24`). |
| R3-F2 | FIXED | `now_ms()` (`dmabuf.c:142-148`) sits above `recv_datagram()`'s doc comment (`dmabuf.c:150-154`), and `send_window_dmabuf_ack()` (`xside.c:4025-4035`) sits above `handle_dock()`'s `MSG_DOCK` comment (`xside.c:4037-4040`). Diffing all nine `patches/*.diff` against the Round 3 snapshot (`work/HANDOFF.draft.md`) and `git diff HEAD` confirms nothing else moved or changed, and the rebuilt `dom0-fc41` RPMs match `xside.c`, `dmabuf.c`, and `e2e.py` byte-for-byte. |
| R3-F3 | FIXED | `logs/run-all-summary.txt` (`12:39:43`, lines `1-104`) records one contiguous `run-all.sh` run where `STEP dom0-rpm-check rc=0` (`:98-103`) matches `logs/rpm/dom0-rpm-check.log` (`12:39:41`, `install rc=0`, `RPM_VERIFY_OK`, `RPM_VERIFY_TESTS_OK`). `case_settle_redraw` (`e2e.py:534-549`) follows the `256x128` update and its settle redraw with a `64x32` sub-rectangle update and asserts `presents == 4` and `cpu_copy_bytes == 278528` (`2*131072 + 2*8192`, vs `401408` if settle redrew the whole window), passing in `e2e-qubes-guid.socket-asan/run.log:49` (`settle.stderr:7-14`) and failing on round-0 (`:49`, `presents=2 cpu_copy_bytes=139264`). |

## New findings

None.

Verdict: ACCEPT
