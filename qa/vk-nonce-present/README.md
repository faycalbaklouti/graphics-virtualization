# vk-nonce-present: a Vulkan client whose frames can be checked from outside the guest

**Outcome:** `vk-nonce-present` draws a 256x128 image computed from a number (a nonce) chosen by the tester, with the guest's native AMD Vulkan driver (RADV), and presents it through X11. It reports a frame only after reading the window back and finding exactly that image. A checker outside the guest recomputes the image from the nonce, so a stale or forged frame cannot pass. It is the guest client for the planned memory-lending frame check, which has **not run**: this client has run only in containers on the build host, under Xvfb, on lavapipe through a labelled test double and on the build host's own AMD GPU (reference only). Nothing here ran on Xen, in Qubes or on a virtio GPU.

## How it works

Run it in the guest as `MESA_VK_WSI_DEBUG=sw ./vk-nonce-present N1 N2 ...`. For each nonce it:

1. fills the whole window with the sentinel colour, magenta (`0xff00ff`), and reads it back with X `GetImage` until the window shows exactly that, for at most 10 s;
2. renders the nonce's image with RADV and presents it through the X11 WSI;
3. reads the window back until it shows exactly the nonce's image, for at most 10 s, and only then prints `PRESENTED nonce=N`;
4. waits for one line `ACK` on stdin before the next frame.

The image of a nonce: `h = mix32(mix32((y << 8) | x) ^ nonce)`, `R = h & 0xff`, `G = (h >> 8) & 0xff`, `B = (h >> 16) & 0xff` ([`src/nonce_image.h`](src/nonce_image.h)). `--expect N` writes it as a PPM, and [`src/nonce_oracle.py`](src/nonce_oracle.py) is a separately written copy. [`src/tests/sentinel-proof.c`](src/tests/sentinel-proof.c) shows that `mix32()` is a bijection (by inverting it for all 2^32 inputs, with a control that fails), so no nonce's image is the all-magenta sentinel.

Output, in order: `DEVICE ...`, `DRIVER id=3 name="radv" ...`, `WINDOW id=0x........ width=256 height=128`, then one `PRESENTED nonce=N` per nonce. A capture taken in dom0 sees the magenta sentinel between frames, so it must wait, with a bound, for the expected image.

| Exit status | Meaning |
|---|---|
| 0 | success |
| 1 | a Vulkan call failed |
| 2 | usage error, including a nonce equal to the previous one |
| 3 | no native RADV device: lavapipe and llvmpipe are refused |
| 4 | X11 error |
| 5 | something needed is unsupported |
| 6 | stdin problem, including input before a `PRESENTED` line |
| 7 | the window was closed or resized, or not exposed within 10 s of mapping it |
| 8 | I/O error |
| 9 | the window did not show the sentinel, or the nonce's image, within 10 s |

[`src/present_capture.py OUTDIR CLIENT NONCE...`](src/present_capture.py) is the capture harness for a single X server: it compares capture i with the i-th nonce of its own command line, never with the nonce the client printed.

## Results (round 2, 2026-12-09)

| Check | Result | Evidence |
|---|---|---|
| Build with `-Wall -Wextra -Werror`, an ASan/UBSan build, a `-Werror` negative control, `--expect` against `nonce_oracle.py`, usage errors and the sentinel proof | `BUILD_AND_EXPECT_PASS`, `SENTINEL_PROOF_PASS` | [`evidence/client-build-and-expect.txt`](evidence/client-build-and-expect.txt) |
| Present checks on lavapipe through the TEST DOUBLE `radv-identity-shim.so` | `PRESENT_CHECKS_PASS lavapipe` | [`evidence/client-present-lavapipe.txt`](evidence/client-present-lavapipe.txt) |
| Present checks with RADV on the build host's own AMD GPU, bare metal (reference only, not virtio) | `PRESENT_CHECKS_PASS gpu` | [`evidence/client-present-radv-host-igpu.txt`](evidence/client-present-radv-host-igpu.txt) |
| One named check per review finding, on round 1, round 2 and one mutant per fix (plus the Mesa release order of [guest-mesa](../../components/guest-mesa/README.md)) | 26 of 26 verdicts as expected: round 1 fails each check, round 2 passes it, each mutant fails it; `R2_MATRIX_DONE rc=0` | [`evidence/matrix.txt`](evidence/matrix.txt), [`evidence/checks-*.txt`](evidence/), [`evidence/mutants/`](evidence/mutants/) |
| Binaries | Client SHA-256 `07d7ad82da210619dfd1d218f117fd3c021eb987ffeb08b191288ec58c33487f`, build ID `2d6518d4997eeee4e720c83850c7793c1c4c0563`, built from `50e9e58` and byte-identically from `fa05b98`; each mutant's binary differs | [`evidence/client.revision`](evidence/client.revision), [`evidence/binaries.txt`](evidence/binaries.txt), [`evidence/build-ids.txt`](evidence/build-ids.txt) |

## Review

Round 1 was reviewed by Gemini (`google/gemini-4-carbon`) over the direct route, after a first attempt through a gateway broke off with a connection reset and no report. Verdict ACCEPT-WITH-FIXES, 6 findings (4 MAJOR, 2 MINOR): [`evidence/review-guest-round1-direct.md`](evidence/review-guest-round1-direct.md). It covered this client, the [Mesa recipe](../../components/guest-mesa/README.md) and the [guest kernel bundle](../../components/guest-kernel/BUILD.md). Round 2 has not been reviewed.

| Finding | Outcome | Named check (fails on round 1, passes on round 2) | Mutant, killed by that check |
|---|---|---|---|
| F1 equal adjacent nonces; a stale window could pass | fixed: such nonces exit 2; the sentinel is shown and read back before each frame | `f1-refuse-adjacent`, `f1-stale-window` | `M1a-no-refusal`, `M1b-no-sentinel` |
| F2 the capture harness trusted the nonce the client printed | fixed | `f2-repeat-nonce` (also `f2-presented-before-window`) | `M2-trust-printed-nonce` |
| F3 `xen_privcmd.unrestricted` in the kernel options | kept, as Qubes needs it in every qube: see [guest-kernel](../../components/guest-kernel/BUILD.md#kernel-options) | none, nothing changed | none |
| F4 one render-finished semaphore for all swapchain images | fixed: one per image; the Vulkan validation layer reports 0 errors instead of 3 | `f4-validation-layer`, on lavapipe and on the host GPU | `M4-one-render-semaphore` |
| F5 the wait for the first Expose counted events, not time | fixed: 10 s on `CLOCK_MONOTONIC` | `f5-expose-wait-burst`, `f5-expose-wait-stream` | `M5-event-count-timer` |
| F6 hardcoded Mesa release | fixed in the [Mesa recipe](../../components/guest-mesa/README.md) | `release-order` | `M6-hardcoded-release` |

**Test doubles**, built by [`src/tests/r2-build.sh`](src/tests/r2-build.sh) and never shipped: `radv-identity-shim.so` makes lavapipe answer as RADV so that the client's RADV check passes in a container; `stale-window-shim.so` paints the expected image when the surface is created and drops every present; `withhold-map` is a stand-in window manager that never maps the window.

## What this does not show

- No Xen, Qubes or virtio GPU. The GPU run used the build host's AMD GPU directly; it is reference only.
- Xvfb has no DRI3, so the DRI3 prime-blit path of review finding F4 was not exercised; the validation layer checks the semaphore rule on the software path.
- In Qubes the GUI agent redirects windows with Composite. `GetImage` and the sentinel fill on such a window are not verified on a Qubes X server.
- On the software WSI path, every tool that waits for presents in the guest (`vkWaitForPresentKHR`) times out; a frame check must not depend on one.
- The F5 limits (exit between 9.5 and 15 s) leave about 5 s of slack for a loaded host; run 3 measured 10.033 s and 10.002 s.

Two earlier runs of the round-2 matrix were superseded and are kept unedited in [`evidence/receipt.tar.xz`](evidence/receipt.tar.xz) (`receipt/round2-superseded/`, each with a `README.txt`): in run 1 the M1b mutant did not build, and in run 2 `f1-stale-window` gave the client `/dev/null` as stdin, so that check could not fail. The receipt also holds the round-1 evidence, the `git format-patch` export of the client's history and the guest lane's handoff.

## Reproduce

On the build host, in the guest lane directory `/srv/qubes-lab/runs/lending.QfgOPc8i/guest`, whose `client/` is this directory's source as a git repository (branch `lending`) and whose `mesa/` holds the [rebuilt Mesa](../../components/guest-mesa/README.md) RPMs. The scripts in [`lane/`](lane/) are the lane's `work/` scripts and use that path:

- `work/run-verify-client.sh` builds `localhost/lending-guest-clienttest:f44` from [`Containerfile.test`](Containerfile.test) and runs the build and present checks.
- `work/r2/run-r2-matrix.sh` builds round 1, round 2 and the mutants made by `work/r2/make-mutants.py`, runs the named checks and writes `matrix.txt`.
- `work/r2/run-r1-suite-on-r2.sh` reruns the round-1 checks on the round-2 outputs.

Each evidence file written by `work/logged.sh` starts with its `COMMAND:` line and ends with `EXIT=<status>`.

## Source pins

| | |
|---|---|
| Client | branch `lending` of the guest lane's `client/` repository at `fa05b989057b5294af6adbc84358f8e53d10eec9`, not pushed; this directory is `git archive` of that commit. Round 1 ended at `01d9e1a1272d65fc053857678369c548bf3cdd8e` |
| Base image | Fedora 44, `registry.fedoraproject.org/fedora@sha256:fda4ca1ebd3e2a3eee136d17aa711198bb38c33283c23cdba0c5ec55a39a38c1` |
| Validation layer image | `localhost/lending-guest-clienttest:f44-validation` (`f536e0bf08cd`): the test image plus `vulkan-validation-layers-1.4.341.0-2.fc44` ([`Containerfile.test-validation`](Containerfile.test-validation)) |
