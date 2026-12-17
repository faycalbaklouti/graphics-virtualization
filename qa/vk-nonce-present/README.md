# vk-nonce-present: a Vulkan client whose frames can be checked from outside the guest

**Outcome:** `vk-nonce-present` draws a 256x128 image computed from a number (a nonce) chosen by the tester, with the guest's native Mesa Vulkan driver (RADV by default, ANV or NVK with `--driver`), and presents it through X11, or through Wayland with `--wayland`. On X11 it reports a frame only after reading the window back and finding exactly that image. A checker outside the guest recomputes the image from the nonce, so a stale or forged frame cannot pass. Rounds 1 to 3 below ran only in containers on the build host. The r10 release's multi-vendor build (`394954dd...`) then ran in opted-in qubes on bare-metal Qubes R4.3.2 with AMD and Intel GPUs, and this directory's revision ran there with an NVIDIA Tesla T4 ([record](../../evidence/nvidia-t4-20261216/README.md)).

## How it works

Run it in the guest as `MESA_VK_WSI_DEBUG=sw ./vk-nonce-present N1 N2 ...`. For each nonce it:

1. fills the whole window with the sentinel colour, magenta (`0xff00ff`), and reads it back with X `GetImage` until the window shows exactly that, for at most 10 s;
2. renders the nonce's image with the selected driver and presents it through the X11 WSI;
3. reads the window back until it shows exactly the nonce's image, for at most 10 s, and only then prints `PRESENTED nonce=N`;
4. waits for one line `ACK` on stdin before the next frame.

The image of a nonce: `h = mix32(mix32((y << 8) | x) ^ nonce)`, `R = h & 0xff`, `G = (h >> 8) & 0xff`, `B = (h >> 16) & 0xff` ([`src/nonce_image.h`](src/nonce_image.h)). `--expect N` writes it as a PPM, and [`src/nonce_oracle.py`](src/nonce_oracle.py) is a separately written copy. [`src/tests/sentinel-proof.c`](src/tests/sentinel-proof.c) shows that `mix32()` is a bijection (by inverting it for all 2^32 inputs, with a control that fails), so no nonce's image is the all-magenta sentinel.

With `--wayland` it presents to an `xdg-shell` window instead, prints `PRESENTED nonce=N` once the compositor's `wp_presentation` feedback reports the frame presented, and exits 9 if the compositor discards it. It cannot read a Wayland window back, so there only the capture outside the guest checks the pixels.

Output, in order: `DEVICE ...`, `DRIVER id=3 name="radv" ...` (on ANV `id=6`, on NVK `id=24 name="NVK"`), `WINDOW id=0x........ width=256 height=128`, then one `PRESENTED nonce=N` per nonce. A capture taken in dom0 sees the magenta sentinel between frames, so it must wait, with a bound, for the expected image.

| Exit status | Meaning |
|---|---|
| 0 | success |
| 1 | a Vulkan call failed |
| 2 | usage error, including a nonce equal to the previous one |
| 3 | no device of the selected native driver: its Vulkan driver ID and PCI vendor ID must both match, and lavapipe and llvmpipe are refused |
| 4 | X11 or Wayland connection error |
| 5 | something needed is unsupported |
| 6 | stdin problem, including input before a `PRESENTED` line |
| 7 | the window was closed or resized, or not exposed within 10 s of mapping it |
| 8 | I/O error |
| 9 | the window did not show the sentinel, or the nonce's image, within 10 s (or the Wayland compositor discarded the frame) |

[`src/present_capture.py OUTDIR CLIENT NONCE...`](src/present_capture.py) is the capture harness for a single X server: it compares capture i with the i-th nonce of its own command line, never with the nonce the client printed.

## Multi-vendor and Wayland revision (2026-12-16)

`vk-nonce-present [--driver anv|nvk|radv] [--wayland] NONCE...` picks the first physical device whose Vulkan driver ID and PCI vendor ID both match the selected driver and whose name contains neither `llvmpipe` nor `lavapipe`:

| `--driver` | Vulkan driver ID | PCI vendor |
|---|---|---|
| `radv` (default) | `VK_DRIVER_ID_MESA_RADV` (3) | `0x1002` |
| `anv` | `VK_DRIVER_ID_INTEL_OPEN_SOURCE_MESA` (6) | `0x8086` |
| `nvk` | `VK_DRIVER_ID_MESA_NVK` (24) | `0x10de` |

The revision is one commit on round 3 (`887ccfe0`, tree `09eb5b07`), the source in `src/`. Its build, `-std=c11 -Wall -Wextra -Werror` with GCC 16.2.1 in Fedora 44, has SHA-256 `842468838717916b8853b8d98a32b4870bb956981acd6f493ef06f6cba32ce2c` and build ID `9777eff44fd337ccd64b5a146079e5c26a0327d5`, and is the one in test release r10.1.

An independent review found no defect in it ([`REVIEW-R10C.md`](../../evidence/reviews-r10/REVIEW-R10C.md), section 1). It rebuilt the binary byte for byte from the patch, ran the present, multi-vendor, round-2 and round-3 suites on the build and on the exported binary, ran 18 adversarial checks with the expected exit status, and killed 4 one-site mutants of the device selection, each by a named check. Those runs used containers under Xvfb and headless Weston, with lavapipe through the test double `radv-identity-shim.so`.

On hardware, this build ran with `--driver nvk` on an NVIDIA Tesla T4: in an opted-in qube on bare-metal Qubes R4.3.2, where dom0's captures had 0 of 32,768 pixels wrong for both nonces, and under Xvfb on plain Linux ([record](../../evidence/nvidia-t4-20261216/README.md)). It has not run on bare-metal AMD or Intel; the r10 replays there used the r10 build. Its `--wayland` mode has not run on NVIDIA.

## Results (round 3, 2026-12-09)

Round 3 answers the three findings of the round-2 review (see "Review"): M1 here, m1 in the [Mesa recipe](../../components/guest-mesa/README.md) and m2 in the [guest kernel's options check](../../components/guest-kernel/BUILD.md#the-kernel-options-check-round-3). This directory's source is now the client at round 3. Each finding was confirmed on round 2 by a check that fails there, and each fix passes that check. The M1 checks ran the client with RADV on the build host's own AMD iGPU, under Xvfb in `localhost/lending-guest-clienttest:f44-validation`: reference only, not virtio, Xen or Qubes evidence.

| Check | Result | Evidence |
|---|---|---|
| M1 (MAJOR): an Expose after `PRESENTED` repainted the window with the magenta sentinel | Fixed by `e20d86c`, which drops the Expose events queued before a frame, and `a7e3d99`, which repaints the confirmed frame without the sentinel. `m1-expose-after-presented-clear`, `m1-expose-after-presented-overlap` and `m1-expose-before-first-present` fail in 5 of 5 runs each on round 2 and pass in 5 of 5 runs each on round 3. While a repaint is held, round 2 shows the sentinel in 32768 of 32768 pixels and round 3 in 0. Once the client waits for the ACK, 0 of 32768 pixels are wrong | [`evidence/r3/matrix.txt`](evidence/r3/matrix.txt), `receipt.tar.xz: evidence/r3/checks-r3-r2-gpu.txt`, `receipt.tar.xz: evidence/r3/checks-r3-r3-gpu.txt` |
| The two M1 mutants | `M1-no-drain` (the 3 drain lines removed) is killed by `m1-expose-before-first-present` in 5 of 5 runs ("3 presents for 2 frames"). `M1-old-expose-path` (one line) is killed by both after-`PRESENTED` checks in 5 of 5 runs each | [`evidence/r3/matrix.txt`](evidence/r3/matrix.txt), `receipt.tar.xz: evidence/r3/mutants/` |
| Every round-3 commit (`e20d86c`, `a7e3d99`, `93d4f41`): builds with `-Wall -Wextra -Werror` and with ASan/UBSan, the round-2 checks on lavapipe (7 named tests) and on RADV (`f4-validation-layer`) | all pass (`BUILD_AND_EXPECT_PASS` on the head) | [`evidence/r3/build-r3.txt`](evidence/r3/build-r3.txt), [`evidence/r3/build-and-expect-r3.txt`](evidence/r3/build-and-expect-r3.txt), [`evidence/r3/matrix.txt`](evidence/r3/matrix.txt), `receipt.tar.xz: evidence/r3/checks-r2-r3-lavapipe.txt` |
| The round-1 present checks on the final binary | `PRESENT_CHECKS_PASS lavapipe` (through the TEST DOUBLE `radv-identity-shim.so`) and `PRESENT_CHECKS_PASS gpu` (RADV on the host's AMD GPU, reference only) | [`evidence/r3/client-present-lavapipe.txt`](evidence/r3/client-present-lavapipe.txt), [`evidence/r3/client-present-radv-host-igpu.txt`](evidence/r3/client-present-radv-host-igpu.txt), [`evidence/r3/run-r3-final.txt`](evidence/r3/run-r3-final.txt) |
| Export | the client's 15 patches (`git format-patch --root`) reproduce the branch's tree under `git am` | [`evidence/r3/exports.txt`](evidence/r3/exports.txt) |
| Binaries | client SHA-256 `066cb3fe8c6c11ae7e82c9d06332178e2f9925b3a0706fc7bd3e1eadf6325c99`, build ID `2e0ae773b1786b6b98f3cd86c33e4380688d76ee` (round-3 head `93d4f41`, GCC 16.2.1, Fedora 44) | [`evidence/r3/binaries.txt`](evidence/r3/binaries.txt), [`evidence/r3/client.revision`](evidence/r3/client.revision) |

**Test double of round 3:** `expose-gate.so` ([`src/tests/expose-gate.c`](src/tests/expose-gate.c)) is a TEST DOUBLE. It is preloaded into the client only and never shipped. It changes no pixel and no protocol byte. It holds every `vkQueuePresentKHR` until the check releases it, then waits until the WSI has issued its PutImage, so that the client's next GetImage comes after the frame. It also reports when the client waits for the ACK again. `expose-poke` ([`src/tests/expose-poke.c`](src/tests/expose-poke.c)) is a second X client that clears or covers the window to cause Expose events. [`src/tests/expose_check.py`](src/tests/expose_check.py) captures the window while a present is held and again once the client waits for the ACK, and [`src/tests/r3-checks.sh`](src/tests/r3-checks.sh) runs the named checks. Their builds: [`evidence/r3/build-doubles.txt`](evidence/r3/build-doubles.txt).

For downstream use, one thing changed: an Expose after `PRESENTED` no longer shows the sentinel, and an Expose queued before a frame causes no repaint. The sentinel still appears before every new frame, and the stdin and stdout protocol is unchanged.

## Results (round 2, 2026-12-09)

| Check | Result | Evidence |
|---|---|---|
| Build with `-Wall -Wextra -Werror`, an ASan/UBSan build, a `-Werror` negative control, `--expect` against `nonce_oracle.py`, usage errors and the sentinel proof | `BUILD_AND_EXPECT_PASS`, `SENTINEL_PROOF_PASS` | [`evidence/client-build-and-expect.txt`](evidence/client-build-and-expect.txt) |
| Present checks on lavapipe through the TEST DOUBLE `radv-identity-shim.so` | `PRESENT_CHECKS_PASS lavapipe` | [`evidence/client-present-lavapipe.txt`](evidence/client-present-lavapipe.txt) |
| Present checks with RADV on the build host's own AMD GPU, bare metal (reference only, not virtio) | `PRESENT_CHECKS_PASS gpu` | [`evidence/client-present-radv-host-igpu.txt`](evidence/client-present-radv-host-igpu.txt) |
| One named check per review finding, on round 1, round 2 and one mutant per fix (plus the Mesa release order of [guest-mesa](../../components/guest-mesa/README.md)) | 26 of 26 verdicts as expected: round 1 fails each check, round 2 passes it, each mutant fails it; `R2_MATRIX_DONE rc=0` | [`evidence/matrix.txt`](evidence/matrix.txt), [`evidence/checks-*.txt`](evidence/), `receipt.tar.xz: evidence/mutants/` |
| Binaries | Client SHA-256 `07d7ad82da210619dfd1d218f117fd3c021eb987ffeb08b191288ec58c33487f`, build ID `2d6518d4997eeee4e720c83850c7793c1c4c0563`, built from `50e9e58` and byte-identically from `fa05b98`; each mutant's binary differs | [`evidence/client.revision`](evidence/client.revision), [`evidence/binaries.txt`](evidence/binaries.txt), [`evidence/build-ids.txt`](evidence/build-ids.txt) |

## Review

Round 1 was reviewed by Gemini (`google/gemini-4-carbon`) over the direct route, after a first attempt through a gateway broke off with a connection reset and no report. Verdict ACCEPT-WITH-FIXES, 6 findings (4 MAJOR, 2 MINOR): `receipt.tar.xz: evidence/review-guest-round1-direct.md`. It covered this client, the [Mesa recipe](../../components/guest-mesa/README.md) and the [guest kernel bundle](../../components/guest-kernel/BUILD.md). Round 2 was reviewed by Gemini over the direct route: ACCEPT-WITH-FIXES, 3 findings, the MAJOR M1 and the MINOR m1 and m2. Round 3 fixed all three: M1 above, m1 in the [Mesa recipe](../../components/guest-mesa/README.md) and m2 in the [guest kernel](../../components/guest-kernel/BUILD.md#the-kernel-options-check-round-3). Its copy is `receipt.tar.xz: evidence/review-series-guest-r2.md`. Round 3 was reviewed by Gemini over the direct route: ACCEPT, after one resume because the first run ended without a verdict, with 2 MINOR findings that stay open ([copy](evidence/review-series-guest-r3.md), "copy as written; host alias replaced"):

- R3-F1: `present()` drains only the X events queued before it shows the sentinel. An Expose that arrives while the frame is drawn, or between the last GetImage and the geometry request, is not drained before `PRESENTED`, and the test double hides an Expose that comes before the PutImage (`vk-nonce-present.c:920`, `:963`; `expose-gate.c:189`).
- R3-F2: when `ACK` arrives in the same wakeup as a resize or a close of the window, `wait_for_ack()` returns on the `ACK` before it handles the X event, so the client exits 0 instead of 7 (`vk-nonce-present.c:993-1006`).

| Round | Gemini (`google/gemini-4-carbon`), direct route | Fable (`anthropic/claude-fable-5-2`) |
|---|---|---|
| 1 | ACCEPT-WITH-FIXES, 6 findings | incomplete |
| 2 | ACCEPT-WITH-FIXES, 3 findings | incomplete |
| 3 | ACCEPT, 2 MINOR, open | incomplete |

No Fable review exists for this work: the provider's safeguards stopped Fable reviews of this subject, so each round records Fable as "incomplete". The verdicts are those of the orchestrator's review ledger (`receipt.tar.xz: evidence/reviews/review-ledger-guest.md`).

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

- Rounds 1 to 3 had no Xen, Qubes or virtio GPU. Their GPU run used the build host's AMD GPU directly and is reference only.
- Xvfb has no DRI3, so the DRI3 prime-blit path of review finding F4 was not exercised; the validation layer checks the semaphore rule on the software path.
- In Qubes the GUI agent redirects windows with Composite. `GetImage` and the sentinel fill on such a window are not verified on a Qubes X server.
- Round 3's Expose fix ran only under Xvfb, which has no window manager and no Composite redirection. In Qubes the GUI agent redirects windows, so Expose events are rarer there, and the fix is not observed on a Qubes X server.
- The M1 checks need the TEST DOUBLE `expose-gate.so` to make their timing deterministic; without it, round 2's failure is a race. The gate counts one PutImage per present, which holds for Mesa 26.2.8's software WSI with a 256x128 image (no `PUT-MISSING` in 60 runs); a split PutImage would weaken the ordering.
- On the software WSI path, every tool that waits for presents in the guest (`vkWaitForPresentKHR`) times out; a frame check must not depend on one.
- The F5 limits (exit between 9.5 and 15 s) leave about 5 s of slack for a loaded host; run 3 measured 10.033 s and 10.002 s.

Two earlier runs of the round-2 matrix were superseded and are kept unedited in `receipt.tar.xz: evidence/receipt.tar.xz` (`receipt/round2-superseded/`, each with a `README.txt`): in run 1 the M1b mutant did not build, and in run 2 `f1-stale-window` gave the client `/dev/null` as stdin, so that check could not fail. The receipt also holds the round-1 evidence, the `git format-patch` export of the client's history and the guest lane's handoff.

## Reproduce

On the build host, in the guest lane directory `/srv/qubes-lab/runs/lending.QfgOPc8i/guest`, whose `client/` is this directory's source as a git repository (branch `lending`) and whose `mesa/` holds the [rebuilt Mesa](../../components/guest-mesa/README.md) RPMs. The scripts in `receipt.tar.xz: lane/` are the lane's `work/` scripts and use that path:

- `work/run-verify-client.sh` builds `localhost/lending-guest-clienttest:f44` from [`Containerfile.test`](Containerfile.test) and runs the build and present checks.
- `work/r2/run-r2-matrix.sh` builds round 1, round 2 and the mutants made by `work/r2/make-mutants.py`, runs the named checks and writes `matrix.txt`.
- `work/r2/run-r1-suite-on-r2.sh` reruns the round-1 checks on the round-2 outputs.
- Round 3: `work/r3/run-r3-matrix.sh` builds round 2, round 3 and the two M1 mutants made by `work/r3/make-mutants.py`, and runs the M1 checks 5 times per check and subject (60 runs). `work/r3/run-r3-final.sh` reruns the round-1 and round-2 checks on the round-3 outputs, and `work/r3/export.sh` checks the exports. These scripts are in `receipt.tar.xz: work/r3/`.

Each evidence file written by `work/logged.sh` starts with its `COMMAND:` line and ends with `EXIT=<status>`.

## Source pins

| | |
|---|---|
| Client | the multi-vendor and Wayland revision `887ccfe0dde50542535819b3ecf2c252c72ca8e8` (tree `09eb5b07536041588ca0c96085e1c25d2b3d52e3`, one commit on round 3), not pushed; this directory's `src/` and Containerfiles are that tree. Round 3 is branch `lending` of the guest lane's `client/` repository at `93d4f414ff2487626801e025187c02ec536f3541`. Round 2 ended at `fa05b989057b5294af6adbc84358f8e53d10eec9`, round 1 at `01d9e1a1272d65fc053857678369c548bf3cdd8e` |
| Base image | Fedora 44, `registry.fedoraproject.org/fedora@sha256:fda4ca1ebd3e2a3eee136d17aa711198bb38c33283c23cdba0c5ec55a39a38c1` |
| Validation layer image | `localhost/lending-guest-clienttest:f44-validation` (`f536e0bf08cd`): the test image plus `vulkan-validation-layers-1.4.341.0-2.fc44` ([`Containerfile.test-validation`](Containerfile.test-validation)) |
