<!-- Excerpt of the orchestrator's review ledger research-20261209/review-ledger.md (sha256 569b9f6353aea4014cf7bc234712fe7e5b4d92b2e5f7dd2a76b985bae04ad10b, read 2026-12-09): lines 1-8 and the gntdev rows (lines 27, 30 and 31), copied unchanged. -->
# Review ledger: memory-lending series (goal criterion P)

The route is copied from each task's completion line. "Direct" means the google/gemini-4-carbon provider. A gateway route is recorded as such. Under the workspace rule "route strictly to direct providers" it does not count as the required direct review: that series' next round is reviewed again and its route checked.

Fable (anthropic/claude-fable-5-2): never launched by the orchestrator for this subject. The 2026-12-08 Fable review of the earlier Xen and privcmd mapping patches was stopped by provider safeguards. On 2026-12-09 the xen lane, following the workspace rule to try Fable, launched one Fable review of its series (st_01a259a3); the provider refused it after 9 min 50 s with no report. Both stay recorded as incomplete and are never retried or reworded. COMMON.md now forbids lanes to launch Fable reviews of this subject.

| Date (UTC) | Series | Task | Route | Verdict | Findings | Report | Disposition |
|---|---|---|---|---|---|---|---|
| 12-09 11:08 | gntdev restriction (R2) | st_01a25a1c | direct | REJECT | 4 (1 BLOCKER: CLEAR_BYTE notification can oops a PV dom0; 1 MAJOR restrict race) | review-series-gntdev.md | gntdev R3 st_01a25a31 |
| 12-09 11:20 | gntdev R3 (lane-run) | st_01a25a4f, st_01a25a6b | direct (google/gemini-4-carbon) | incomplete: connection resets and empty turns | none | - | - |
| 12-09 11:40 | gntdev R3 | st_01a25a86 | direct | ACCEPT-WITH-FIXES | 2 (1 MAJOR: restrict_sem held across dma-buf waits can deadlock with a queued RESTRICT; 1 MINOR test thread lifetime) | review-series-gntdev-r3.md | gntdev R4 st_01a25a95 (MAJOR confirmed in code) |
