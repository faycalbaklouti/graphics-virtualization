# Independent reviews for `r11`

This folder holds 53 records from the r11 work: 48 reviews and 5 author responses. Each review came from a model of another family than the one that wrote the code. A REJECT verdict was answered with fixes and a new round. The table keeps every round, including the rejected ones.

Each verdict is quoted from the record. The reviewer codes are explained in the model line at the end: N, C and A where the record names its model, G and P where only the file name gives the family. The nine Track 3 records don't name their model in the text.

## Track 1: pure-Rust native contexts in the GPU server

<details><summary>6 records: reviewer and verdict</summary>

| Record | Reviewer | Verdict |
|---|---|---|
| [`track1-REVIEW-gemini-r1.md`](track1-REVIEW-gemini-r1.md) | N | REJECT |
| [`track1-REVIEW-gemini-r2.md`](track1-REVIEW-gemini-r2.md) | N | PASS-WITH-FINDINGS |
| [`track1-REVIEW-gemini-r3.md`](track1-REVIEW-gemini-r3.md) | N | PASS-WITH-FINDINGS |
| [`track1-REVIEW-gpt-r1.md`](track1-REVIEW-gpt-r1.md) | A | REJECT |
| [`track1-REVIEW-gpt-r2.md`](track1-REVIEW-gpt-r2.md) | A | REJECT |
| [`track1-REVIEW-gpt-r3.md`](track1-REVIEW-gpt-r3.md) | A | REJECT |

</details>

The fixes for the third GPT round went into the integration package, reviewed under Integration below.

## Track 2: zero-copy window presentation

<details><summary>12 records: reviewer and verdict</summary>

| Record | Reviewer | Verdict |
|---|---|---|
| [`track2-round1-gemini.md`](track2-round1-gemini.md) | C | REJECT |
| [`track2-round1-response.md`](track2-round1-response.md) | author response | not a review |
| [`track2-round2-gemini.md`](track2-round2-gemini.md) | C | REJECT |
| [`track2-round2-response.md`](track2-round2-response.md) | author response | not a review |
| [`track2-round3-gemini.md`](track2-round3-gemini.md) | C | ACCEPT WITH FIXES |
| [`track2-round3-response.md`](track2-round3-response.md) | author response | not a review |
| [`track2-round4-gemini.md`](track2-round4-gemini.md) | C | ACCEPT |
| [`track2-guest-round1-gemini.md`](track2-guest-round1-gemini.md) | C | REJECT |
| [`track2-guest-round1-response.md`](track2-guest-round1-response.md) | author response | not a review |
| [`track2-guest-round2-gemini.md`](track2-guest-round2-gemini.md) | C | ACCEPT WITH FIXES |
| [`track2-guest-round2-response.md`](track2-guest-round2-response.md) | author response | not a review |
| [`track2-guest-round3-gemini.md`](track2-guest-round3-gemini.md) | C | ACCEPT |

</details>

## Track 3: `sys-gpu` driver domain

<details><summary>9 records: reviewer and verdict</summary>

| Record | Reviewer | Verdict |
|---|---|---|
| [`track3-review-xen-backend-gemini.md`](track3-review-xen-backend-gemini.md) | G | REJECT |
| [`track3-review-xen-backend-gemini-r2.md`](track3-review-xen-backend-gemini-r2.md) | G | REJECT |
| [`track3-review-xen-backend-gemini-r3.md`](track3-review-xen-backend-gemini-r3.md) | G | ACCEPT |
| [`track3-review-qubes-sysgpu-gpt.md`](track3-review-qubes-sysgpu-gpt.md) | P | REJECT |
| [`track3-review-qubes-sysgpu-gpt-r2.md`](track3-review-qubes-sysgpu-gpt-r2.md) | P | REJECT |
| [`track3-review-qubes-sysgpu-gpt-r3.md`](track3-review-qubes-sysgpu-gpt-r3.md) | P | REJECT |
| [`track3-review-qubes-sysgpu-gemini-r4.md`](track3-review-qubes-sysgpu-gemini-r4.md) | G | REJECT |
| [`track3-review-qubes-sysgpu-gemini-r5-core-dom0.md`](track3-review-qubes-sysgpu-gemini-r5-core-dom0.md) | G | ACCEPT |
| [`track3-review-qubes-sysgpu-gemini-r5-driver-domain.md`](track3-review-qubes-sysgpu-gemini-r5-driver-domain.md) | G | ACCEPT |

</details>

The last P verdict on the Qubes side of Track 3 is REJECT. Rounds 4 and 5 that followed were G reviews, so no reviewer of the P family has checked those fixes.

## Track 4: GPU hang blame

<details><summary>6 records: reviewer and verdict</summary>

| Record | Reviewer | Verdict |
|---|---|---|
| [`track4-REVIEW-gemini-r1.md`](track4-REVIEW-gemini-r1.md) | N | REJECT |
| [`track4-REVIEW-gemini-r2.md`](track4-REVIEW-gemini-r2.md) | N | REJECT |
| [`track4-REVIEW-gemini-r3.md`](track4-REVIEW-gemini-r3.md) | N | REJECT |
| [`track4-REVIEW-gemini-r4.md`](track4-REVIEW-gemini-r4.md) | N | ACCEPT |
| [`track4-REVIEW-gpt-r1.md`](track4-REVIEW-gpt-r1.md) | A | REJECT |
| [`track4-REVIEW-gpt-r2.md`](track4-REVIEW-gpt-r2.md) | A | REJECT |

</details>

## Track 5: video decoder hardening

<details><summary>2 records: reviewer and verdict</summary>

| Record | Reviewer | Verdict |
|---|---|---|
| [`track5-REVIEW-gemini-r1.md`](track5-REVIEW-gemini-r1.md) | N | REJECT |
| [`track5-REVIEW-gemini-r2.md`](track5-REVIEW-gemini-r2.md) | N | PASS-WITH-FINDINGS |

</details>

## Tracks 6, 7 and 8: CI, supply chain and cross-domain fix

<details><summary>5 records: reviewer and verdict</summary>

| Record | Reviewer | Verdict |
|---|---|---|
| [`tracks678-REVIEW-gemini-r1.md`](tracks678-REVIEW-gemini-r1.md) | N | REJECT |
| [`tracks678-REVIEW-gemini-r2.md`](tracks678-REVIEW-gemini-r2.md) | N | REJECT |
| [`tracks678-REVIEW-gemini-r3.md`](tracks678-REVIEW-gemini-r3.md) | N | ACCEPT |
| [`tracks678-REVIEW-gemini-r4.md`](tracks678-REVIEW-gemini-r4.md) | N | ACCEPT |
| [`tracks678-REVIEW-gemini-r5.md`](tracks678-REVIEW-gemini-r5.md) | N | ACCEPT |

</details>

## Packaging, merges and integration

<details><summary>13 records: reviewer and verdict</summary>

| Record | What it reviews | Reviewer | Verdict |
|---|---|---|---|
| [`xen-41969.md`](xen-41969.md) | Xen 4.19.6-9 rebase | C | ACCEPT |
| [`dom0-kernel-r1.md`](dom0-kernel-r1.md) | dom0 `kernel-latest` | N | REJECT |
| [`dom0-kernel-r2.md`](dom0-kernel-r2.md) | dom0 `kernel-latest` | N | ACCEPT |
| [`libvirt-vmkernel.md`](libvirt-vmkernel.md) | libvirt and the qube kernel | C | ACCEPT-WITH-FIXES |
| [`merge-manager.md`](merge-manager.md) | settings app merge | C | ACCEPT |
| [`merge-units.md`](merge-units.md) | dom0 units merge | C | ACCEPT |
| [`integrate-gemini-r1.md`](integrate-gemini-r1.md) | unified dom0 package | N | REJECT |
| [`integrate-gemini-r2.md`](integrate-gemini-r2.md) | unified dom0 package | N | ACCEPT |
| [`integrate-gpt-r1.md`](integrate-gpt-r1.md) | unified dom0 package | A | REJECT |
| [`integrate-gpt-r2.md`](integrate-gpt-r2.md) | unified dom0 package | A | PASS-WITH-FINDINGS |
| [`sysgpu-f44-and-labrepo.md`](sysgpu-f44-and-labrepo.md) | Fedora 44 driver domain and lab repository | C | ACCEPT |
| [`polish-sysgpu-libvirt-mgr.md`](polish-sysgpu-libvirt-mgr.md) | driver domain, libvirt and settings app fixes | C | PASS-WITH-FINDINGS |
| [`final-m1-and-offline-bundle.md`](final-m1-and-offline-bundle.md) | final fixes and offline bundle | C | ACCEPT |

</details>

## What this does not show

- A review reads code and test output. It doesn't replace a run on hardware. The hardware results and their limits are in the other evidence folders.
- Findings marked LOW, NIT or PASS-WITH-FINDINGS stay open unless a later record says they were fixed.
- The author responses in Track 2 are the writer's answers to the review, not independent checks.

Written with AI assistance: N is Gemini 4 Neon, C Gemini 4 Carbon, A GPT 6.3 Astra, G and P unrecorded Gemini and GPT versions. Claude Opus 5.5 wrote the code, responses and this index, with Claude Sonnet 5.5 on the last packaging round.
