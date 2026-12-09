<!-- Excerpt of the orchestrator's review ledger research-20261209/review-ledger.md (sha256 9bf43759b27545816dccc274a9286a48ce9522f05a8eb28542672c11e3504826, read 2026-12-09): lines 1-8, the Xen series rows (lines 9, 10, 20, 21, 22, 24, 25, 33, 34, 44 and 45) and the time correction (line 38), copied unchanged. -->
# Review ledger: memory-lending series (goal criterion P)

The route is copied from each task's completion line. "Direct" means the google/gemini-4-carbon provider. A gateway route is recorded as such. Under the workspace rule "route strictly to direct providers" it does not count as the required direct review: that series' next round is reviewed again and its route checked.

Fable (anthropic/claude-fable-5-2): never launched by the orchestrator for this subject. The 2026-12-08 Fable review of the earlier Xen and privcmd mapping patches was stopped by provider safeguards. On 2026-12-09 the xen lane, following the workspace rule to try Fable, launched one Fable review of its series (st_01a259a3); the provider refused it after 9 min 50 s with no report. Both stay recorded as incomplete and are never retried or reworded. COMMON.md now forbids lanes to launch Fable reviews of this subject.

| Date (UTC) | Series | Task | Route | Verdict | Findings | Report | Disposition |
|---|---|---|---|---|---|---|---|
| 12-09 04:58 | Design, whole | st_01a25917 | gemini-carbon | inconclusive | none | - | Split into the two design reviews below |
| 12-09 05:20 | Design, Xen | st_01a25930 | direct | REJECT | 12 (8 BLOCKER) | review-design-xen.md | PLAN.md section 6 A1-A10, A17, A18 |
| 12-09 08:2x | Xen series (lane-run), whole | st_01a259a3 | anthropic/claude-fable-5-2 | incomplete: refused by the provider | none | - | not retried |
| 12-09 08:2x | Xen series (lane-run), whole | st_01a259a2 | direct (google/gemini-4-carbon) | incomplete: ECONNRESET after 22 min | none | - | relaunched by the lane as st_01a259bc |
| 12-09 08:5x | Xen series (lane-run), items 1-6, on 457e5371bb | st_01a259bc | direct (google/gemini-4-carbon) | findings | 11 (F1-F3, G1-G8) | xen/evidence/review-gemini.md | 9 fixed (7 build-only), G4 kept per A8, G7 fails closed |
| 12-09 10:25 | Xen final b8c34285628a, p2m slice | st_01a25a0a | direct | REJECT | 5 (3 BLOCKER: AMD NPT get_entry type and MFN, invalid-MFN mask) | review-series-xen-p2m.md | xen R2 st_01a25a22 (F1-F3 confirmed in code) |
| 12-09 10:50 | Xen final, revoke slice | st_01a25a14 | direct | REJECT | 4 (2 BLOCKER: -ESRCH before teardown breaks flush-before-release; destroy loops with crashed borrower) | review-series-xen-revoke.md | sent to xen R2 st_01a25a22 with decisions (requirement 2 corrected) |
| 12-09 12:00 | Xen R2 (lane-run), whole | st_01a25a6a | direct (google/gemini-4-carbon) | findings | 9 (8 fixed, 1 open risk) | xen/HANDOFF.md, Round 2 | - |
| 12-09 13:00 | Xen R2 (6f214c921f09), both slices | st_01a25a9f | direct | ACCEPT-WITH-FIXES | 3 (1 MAJOR: self-pause / self-lock when a FLASK-permitted borrower destroys its own lender; 2 MINOR) | review-series-xen-r2.md | sent to xen R3 st_01a25ab2 with decisions |
| 12-09 14:09Z | Xen R3 (4de49e4944dc) | st_01a25ae4 (lane's own) | direct gemini-carbon | 3 FLASK findings fixed (untested: harness cannot run FLASK) + 1 open risk | target/policy changes after a window exists not re-checked | xen/HANDOFF.md Round 3 | orchestrator re-review of the R3 delta queued |
| 12-09 14:53Z | Xen R3 delta (4de49e4944dc) | st_01a25b3f | direct gemini-carbon | ACCEPT | 1 MINOR (ioreq.c:768: after a dying domain's lending teardown, destroying a server id that no longer exists returns -ESRCH instead of -ENOENT when the domain had a lending window) | review-series-xen-r3.md | orchestrator read the code: existing ordinary servers unaffected (s ? ioreq_server_lending(s) : had_window); kept as documented behaviour; Xen R3 FINAL |

CORRECTION (13:11Z, 2026-12-09): the "12-09 HH:MM" times of rows written after about 10:00Z today are estimates that ran up to 5 h ahead of UTC (the privcmd R3 row says 13:45; it finished before 13:00Z). Verdicts, files and task IDs are correct. New rows use `date -u`.
