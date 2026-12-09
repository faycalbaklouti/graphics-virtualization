<!-- Excerpt of the orchestrator's review ledger research-20261209/review-ledger.md (sha256 569b9f6353aea4014cf7bc234712fe7e5b4d92b2e5f7dd2a76b985bae04ad10b, read 2026-12-09): lines 1-8 and the privcmd rows (lines 16, 17, 26 and 36), copied unchanged. -->
# Review ledger: memory-lending series (goal criterion P)

The route is copied from each task's completion line. "Direct" means the google/gemini-4-carbon provider. A gateway route is recorded as such. Under the workspace rule "route strictly to direct providers" it does not count as the required direct review: that series' next round is reviewed again and its route checked.

Fable (anthropic/claude-fable-5-2): never launched by the orchestrator for this subject. The 2026-12-08 Fable review of the earlier Xen and privcmd mapping patches was stopped by provider safeguards. On 2026-12-09 the xen lane, following the workspace rule to try Fable, launched one Fable review of its series (st_01a259a3); the provider refused it after 9 min 50 s with no report. Both stay recorded as incomplete and are never retried or reworded. COMMON.md now forbids lanes to launch Fable reviews of this subject.

| Date (UTC) | Series | Task | Route | Verdict | Findings | Report | Disposition |
|---|---|---|---|---|---|---|---|
| 12-09 08:12 | privcmd, MM slice | st_01a259be | direct | REJECT | 6 (2 BLOCKER) | review-series-privcmd-mm.md | privcmd R2 st_01a259de |
| 12-09 08:10 | privcmd, Xen interface slice | st_01a259bf | direct | REJECT | 9 (5 BLOCKER) | review-series-privcmd-xen.md | privcmd R2 st_01a259de; Xen-side items (WC RAM, -ESRCH when dying, port order) sent to the xen lane |
| 12-09 11:05 | privcmd R2 | st_01a25a19 | direct | REJECT | 2 (1 BLOCKER = Xen's premature -ESRCH, seen from Linux; 1 MINOR double close of an event-channel port) | review-series-privcmd-r2.md | BLOCKER fixed by xen R2 (-ESRCH after teardown); privcmd R3 (mirror resync + double close) after PASS XEN-R2 |
| 12-09 13:45 | privcmd R3 (de92b31720a6) | st_01a25ac1 | direct | ACCEPT | 1 (MINOR: failed-bind close can race a concurrent privileged dom0 binder on a reused local port) | review-series-privcmd-r3.md | accepted as documented open risk; upstream events_base.c fix suggested as follow-up |
