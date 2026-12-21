# Nested Qubes CI with llvmpipe (`r11`, Run 3, 2026-12-18)

This run tests the GPU opt-in on a real Qubes OS dom0 without a GPU. The CI-only package `qubes-virtgpu-ci-llvmpipe-1.0-2` draws with Mesa's llvmpipe software renderer, so the virtio-GPU device, the Admin API opt-in and the cleanup paths can run in CI ([#8554](https://github.com/QubesOS/qubes-issues/issues/8554), [#8968](https://github.com/QubesOS/qubes-issues/issues/8968)).

Scope: Qubes OS R4.3.2 nested in a KVM virtual machine on the build host, template `fedora-44-gpu`, from 14:44:39 to 14:51:11 UTC. The CI package isn't part of the user testing ISO; the ISO's own gate checks that ([`testing-iso-r11-20261221`](../testing-iso-r11-20261221/)).

## Pins

| Item | SHA-256 |
|---|---|
| Base disk image (head) | `83f5f2f6f86deb8353856e98995f618c533a67cc714b1acd52ad5ea25d05a7fb` |
| `qubes-virtgpu-ci-llvmpipe-1.0-2.fc41.x86_64.rpm` | `3d265191fc90dcc50f3f4f544ee7a5c1bcd4b096c922398c28c5a2f4f216d941` |

Run 3 tested the RPM above. The published RPM repository carries a copy re-signed for `r11`, so its SHA-256 differs: `b2094e875893c449b3d84e54d3b4b2789705847ac68f845a843020272d06ef57`.

## Results

| Check | Result | Evidence |
|---|---|---|
| Run steps | READY, PAYLOAD, INSTALL, INTEG and COLLECT each returned 0; `NESTED_CI_RC=0` | [`summary.txt`](summary.txt) |
| Package signature | `rpmkeys` reports "digests OK" for the CI package | [`rpmkeys.txt`](logs/rpmkeys.txt) |
| Integration tests | `ran=9 verdict=PASS`: "Ran 9 tests in 350.241s", "OK" | [`integ.log`](logs/integ.log) |
| Control qube | a qube without the opt-in gets no GPU (`test_001`) | same file |
| Device selection | only the qube's own UUID selects the GPU (`test_002`) | same file |
| HVM and blocked qubes | get no GPU (`test_003`) | same file |
| Disposables | an unnamed disposable inherits the GPU (`test_010`); a named one (`test_011`) and an HVM one (`test_012`) don't | same file |
| Drawing | llvmpipe draws through the virtio-GPU device (`test_020`) | same file |
| Cleanup | shutdown and kill leave no service behind (`test_030`) | same file, [`units.log`](logs/units.log) |
| Console and serial output | kept for review | [`console.log`](logs/console.log), [`serial.log`](logs/serial.log) |

## What this does not show

- No GPU hardware ran here. llvmpipe draws on the CPU, so this run says nothing about native contexts, GPU drivers or hardware video decoding.
- The nested dom0 isn't a bare-metal dom0. Timing and memory numbers from it don't carry over.
- Run 3 tested the CI package and the opt-in code as of 18 December. It didn't install the final `r11` ISO.
- The run starts from the build host's own scripts. It isn't yet wired into the Qubes OS openQA or GitLab CI.

Written with AI assistance: Claude Opus 5.5 wrote this page from the linked logs, and every result line was compared with its log.
