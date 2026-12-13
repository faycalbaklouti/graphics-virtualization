# Memory-lending acceptance run live-final-amd2-20261211T0701Z

S01 to S11 run in dom0 of the second AMD host, `amd2` (a RISE-S server), booted into the candidate Qubes R4.3.2, and are judged with `./lend-qa <CASE> verify` ([lend-qa](../../README.md)). This directory holds S01 to S11 of the run. S12 runs separately on a build host.

| Case | At collection | Final, lend-qa `ff1dd57` | Checks | Record |
|---|---|---|---|---|
| S01 | PASS; lend-qa `8ee6ca6` | PASS | 19 of 19 pass | [`S01.json`](S01/S01.json), [`S01.collected.json`](S01/S01.collected.json); the directory after the last of its four stages; [`boot/`](S01/boot/) holds the host's boot records |
| S02 | PASS; lend-qa `8ee6ca6` | PASS | 58 of 58 pass | [`S02.json`](S02/S02.json), [`S02.collected.json`](S02/S02.collected.json) |
| S03 | PASS; lend-qa `80f7bec` | PASS | 10 of 10 pass | [`S03.json`](S03/S03.json), [`S03.collected.json`](S03/S03.collected.json); collected again with the fixed software control |
| S04 | PASS; lend-qa `8ee6ca6` | PASS | 16 of 16 pass | [`S04.json`](S04/S04.json), [`S04.collected.json`](S04/S04.collected.json) |
| S05 | PASS; not applicable: `move-distinct-nodes`; lend-qa head C `ed5ddd7` | PASS; not applicable: `move-distinct-nodes` | 12 of 13 pass | [`S05.json`](S05/S05.json), [`S05.collected.json`](S05/S05.collected.json); `move-distinct-nodes` is N/A, because this host has one NUMA node |
| S06 | PASS; lend-qa head C `ed5ddd7` | PASS | 16 of 16 pass | [`S06.json`](S06/S06.json), [`S06.collected.json`](S06/S06.collected.json) |
| S07 | FAIL (failed checks: `round-revokes`, `hot-pages`); lend-qa head C `ed5ddd7` | PASS | 24 of 24 pass | [`S07.json`](S07/S07.json), [`S07.collected.json`](S07/S07.collected.json); collected after `S07.sweep_touch_pages` was removed from the live context, so the sweep touches all 262144 pages of the 1 GiB slot |
| S08 | PASS; lend-qa head C `ed5ddd7` | PASS | 19 of 19 pass | [`S08.json`](S08/S08.json), [`S08.collected.json`](S08/S08.collected.json); lab set-up: a throwaway HVM qube and two passed-through devices, undone after the case |
| S09 | PASS; lend-qa head C `ed5ddd7` | PASS | 19 of 19 pass | [`S09.json`](S09/S09.json), [`S09.collected.json`](S09/S09.collected.json) |
| S10 | FAIL (failed checks: `exec-faults-completed`, `close-faults-completed`); not applicable: `stale-handle-rejected`, `reuse-domid-held`, `reuse-same-xid`, `new-incarnation-intact`; lend-qa head C `ed5ddd7` | PASS; not applicable: `stale-handle-rejected`, `reuse-domid-held`, `reuse-same-xid`, `new-incarnation-intact` | 52 of 56 pass | [`S10.json`](S10/S10.json), [`S10.collected.json`](S10/S10.collected.json); borrowers with 4 vCPUs; the four domain-ID reuse checks are N/A, because Qubes R4.3's Xen does not reuse a domain ID (qubes-vmm-xen patch 1011) |
| S11 | PASS; lend-qa `8ee6ca6` | PASS | 26 of 26 pass | [`S11.json`](S11/S11.json), [`S11.collected.json`](S11/S11.collected.json) |

The records were re-judged, not re-collected. Each case was collected once, and the verdict file written then is kept unchanged as `<case>.collected.json`; the column "At collection" shows it and the harness that wrote it. `<case>.json` and the column "Final" are what `./lend-qa <case> verify` writes at lend-qa `ff1dd577d5a8`, the harness published in this repository, on exactly the files in this directory.

Verdicts that changed, and the rule that changed each:

- S07: FAIL (failed checks: `round-revokes`, `hot-pages`) at collection, PASS now. The final verifier counts as a round only a callback that covers the part's whole hot range. The extra one-page callbacks that shmem makes inside each hole punch, which made `round-revokes` and `hot-pages` fail at collection, are now reported and not counted, and each must still succeed (ruling R6-R54).
- S10: FAIL (failed checks: `exec-faults-completed`, `close-faults-completed`); not applicable: `stale-handle-rejected`, `reuse-domid-held`, `reuse-same-xid`, `new-incarnation-intact` at collection, PASS now. At collection, head C's verifier failed `exec-faults-completed` and `close-faults-completed` because a race left a fault unanswered. The final verifier accepts an unanswered fault only when a fail-closed crash line of the race's borrower, read after the trigger, matches another fault of the same lease one to one (vCPU, page, access) that got a failure reply, or is bound to the race, and the borrower is gone. The verdict no longer depends on which teardown finishes first (ruling R6-R67).

A verdict that stayed the same while a rule changed its check:

- S03: PASS at collection and now. Its software control must now show software rendering positively: the renderer line must name llvmpipe, and the session's own GPU-server log window must be present, read, and show 0 accepted amdgpu submissions (ruling R6-R80). The first version of this stricter check (ruling R6-R45) rejected this valid record, and R6-R80 corrected it.

S05, S06, S08 and S09 keep their verdict. Some of their check results differ from those at collection, as each case's two files show.

Running `./lend-qa <CASE> verify` again at lend-qa `ff1dd577d5a8` on exactly the published files, this directory and its receipt, with `LEND_QA_PROJECT` set to a checkout of this repository, gives each case's `<case>.json` again: the same verdict and the same check results for all 11 cases, byte for byte. For S01, that includes the masked `efibootmgr.stdout` records, with `boot/` in place.

Two more records sit next to the cases. [`S01/boot/`](S01/boot/) holds the records of the host's switch into the stock and into the candidate Qubes boot (`stock-boot/`, `candidate-boot/`): the Xen console-ring setting, the r9 install, the lab test kernel, and their logs. [`context.json`](context.json) is the run's context file, with the expected values that `collect` read for each case.

## What was changed for publication

- Each case directory is the collection's case directory as exported from dom0, plus the export's masked copies of the records it held back because they contained host data. A masked copy replaces each address with `<addr>`. Each `*-PRIVACY.txt` here lists the masked copies of its collection with the SHA-256 of each original, which stays in dom0 ([`S01-PRIVACY.txt`](S01-PRIVACY.txt), [`S02-PRIVACY.txt`](S02-PRIVACY.txt), [`S03-PRIVACY.txt`](S03-PRIVACY.txt), [`S04-PRIVACY.txt`](S04-PRIVACY.txt), [`S05-PRIVACY.txt`](S05-PRIVACY.txt), [`S06-PRIVACY.txt`](S06-PRIVACY.txt), [`S07-PRIVACY.txt`](S07-PRIVACY.txt), [`S08-PRIVACY.txt`](S08-PRIVACY.txt), [`S09-PRIVACY.txt`](S09-PRIVACY.txt), [`S10-PRIVACY.txt`](S10-PRIVACY.txt), [`S11-PRIVACY.txt`](S11-PRIVACY.txt), [`candidate-boot-PRIVACY.txt`](candidate-boot-PRIVACY.txt), [`stock-boot-PRIVACY.txt`](stock-boot-PRIVACY.txt)).
- Every UEFI device-path node `MAC(<12 hex digits>,N)`, which names one of the host's network cards, is replaced by `MAC(<masked>,N)`: 12 nodes in 4 files, all in S01's `private/<stage>/efibootmgr.stdout` records. `receipt.tar.xz: publication/changes.txt` gives the SHA-256 of each file before and after.
- Each case's verdict file from its collection is kept unchanged as `<case>.collected.json`. `<case>.json` is the verdict that `./lend-qa <case> verify` writes at lend-qa `ff1dd577d5a8` on the published files.
- Nothing else is changed.

## Notes on the published records

- S05's [`expect.json`](S05/expect.json) carries `window_first_gfn`, the lending window's configured base address in the test qube, copied from the run's context file as the harness contract specifies ([`RAW-FORMAT.md`](../../RAW-FORMAT.md), `expect.json`). `RAW-FORMAT.md` 1.4 says published files carry no GFNs. It does not yet separate configured inputs like this one from values read from a machine. Reconciling the two is a named follow-up.
- S07-final is superseded by S07-final2, the cited S07 record, and its files are not published: the detail of its failing `sweep-bound` check prints a raw guest frame number into a verdict file, which `RAW-FORMAT.md` 1.4 rules out. The capture is kept unedited in the lab.
- The raw trace records in each case's `private/` folder, inside the receipts, are published so that anyone can re-run the verifier. They carry the lab host's raw guest and machine frame numbers as the traces recorded them. `RAW-FORMAT.md` 1.4 says published files carry no frame numbers, but it does not yet say that these raw records, which the verifier must read, are outside that rule. Making that explicit is a named follow-up.

## How to verify a case

Run these from the root of a checkout of this repository. S02 and S03 also read two files of the repository, `qa/qubes/guest-inventory` and `qa/kvm/remote/verify_native.py`, through `LEND_QA_PROJECT`.

```sh
export LEND_QA_PROJECT="$PWD"
cd qa/lend-qa/evidence/live-final-amd2-20261211T0701Z
sha256sum -c SHA256SUMS
tar -xJf receipt.tar.xz && sha256sum -c receipt.SHA256SUMS   # restores each case's private/ records
cd ../.. && ./lend-qa S11 verify evidence/live-final-amd2-20261211T0701Z/S11             # rewrites S11/S11.json; compare it with git
```

## Earlier collections and why they were not used

Each of these collections either failed for a reason outside the feature under test, or was replaced by a later collection. Their records are not in this directory; `receipt.tar.xz: publication/changes.txt` names each one's tar by SHA-256.

| Collection | Verdict | Why it was not used |
|---|---|---|
| S03, first collection | FAIL (`software-control-rejected`); lend-qa `8ee6ca6` | The software control ran without `GBM_ALWAYS_SOFTWARE=1` and `GALLIUM_DRIVER=llvmpipe`, so it still rendered on the GPU, and a correct system failed. The harness now pins both variables, and S03 was collected again. |
| S05, first collection | FAIL (`refault`); lend-qa `8ee6ca6` | Collected before a harness fix: the Xen trace of the page-out step started after its revokes. The harness's test fixture `fixtures/gen/m_data/live-amd2-S05/` holds this collection's records, unchanged (178 of its files); the masking used for the live records found nothing to mask in them. |
| S05, second collection | PASS; lend-qa head A `e8fda08` | Head B changed the collector code that S05 to S10 share, so S05 was collected again. |
| S05, third collection | PASS; lend-qa head B `13baa2e` | Replaced by the collection at head C, the final collector. |
| S06, first collection | FAIL (`no-lend-path-refs`); lend-qa `8ee6ca6` | A harness gap: the collector did not take the frames whose page references it measured from the lend path's own records, and `no-lend-path-refs` failed. Head B takes them from those records, and S06 was collected again. |
| S06, second collection | PASS; lend-qa head B `13baa2e` | Replaced by the collection at head C, the final collector. |
| S07, first collection | FAIL (`round-revokes`, `hot-pages`); lend-qa `8ee6ca6` | The 1 GiB sweep touched only 64 pages, the collector's default then, so it did not test the sweep as written. Head B's collector touches every page, and S07 was collected again. Its `round-revokes` and `hot-pages` failures come from the verifier rule that ruling R6-R54 later fixed. |
| S07, second collection | FAIL (3 of 23 checks failed); lend-qa head C `ed5ddd7` | The live context still set `S07.sweep_touch_pages` to 64, so the sweep touched only 64 pages, and the sweep-bound check correctly failed. S07 was collected again without that setting. |
| S08, first collection | FAIL (10 of 18 checks failed); lend-qa `8ee6ca6` | Two harness gaps: the 400 MiB borrower had no free 2 MiB block, so the ordinary-RAM control fell back to 4 KiB pages and six matrix checks had no input; and a check required a passthrough setting that Qubes' libvirt never writes. Head B fixed both, and S08 was collected again. |
| S08, second collection | FAIL (`assign-then-open-refused`); lend-qa head B `13baa2e` | A harness gap: on Qubes an HVM's passthrough goes through its stub domain, so `xl pci-list` stays empty and the check found no assignment. Head C takes the assignment evidence from Xen's IOMMU table dump or from the PCI backend in XenStore, and S08 was collected again. |
| S09, first collection | FAIL (17 of 18 checks failed); lend-qa `8ee6ca6` | A setup gap: the collector expected the other domain to be running but never started it. |
| S09, second collection | FAIL (17 of 18 checks failed); lend-qa `8ee6ca6` | A setup gap: the collector stopped at its own guard, because another opted-in qube's GPU frontend still held a lending window. |
| S09, third collection | PASS; lend-qa `8ee6ca6` | Replaced by the collection at head C, the final collector. |
| S10, collection before the harness fixes | FAIL (6 of 55 checks failed); lend-qa `ecacdc3` | Collected at lend-qa `ecacdc3`. It failed 6 harness checks; all six were fixed in the harness before the collection at head C. |

## What this does not show

- A case's PASS shows what its checks read in this run, on this machine, at that harness commit; [the harness README](../../README.md#what-a-pass-does-not-show) lists the limits.

## Receipt

[`receipt.tar.xz`](receipt.tar.xz) holds each case's `private/` records, which verify reads, the other files over 20 KB except the verdict files, `publication/changes.txt` and `NOT-IN-RECEIPT.txt`. `receipt.SHA256SUMS` lists every member.
