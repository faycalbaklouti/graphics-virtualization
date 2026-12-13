# A GPU qube can no longer reach the video engines: bare-metal Qubes R4.3.2 on AMD, 2026-12-13

On one bare-metal Qubes R4.3.2 host with an AMD Radeon iGPU (PCI ID `1002:13c0`, host alias amd2), a qube opted in to the GPU could see the GPU's video engines through the native context and send them a decode job. With virglrenderer's media-engine refusal installed for the test, the same kind of qube saw no video engine and no decode codec, and virglrenderer refused its decode job before the kernel. Graphics kept working: the qube's OpenGL renderer was still radeonsi, and lend-qa's S03 graphics case passed on the patched server.

This is qubes-issues [#8984](https://github.com/QubesOS/qubes-issues/issues/8984) for the AMD native context: guests must not submit to media engines.

Tier: bare-metal Qubes R4.3.2. dom0 ran the r9 test packages (Xen `4.19.6-7.virtgpulab3`, `kernel-latest-7.3.7-1.qubes.virtgpulab3`, `qubes-virtgpu-dom0-0^20261210.1319-1.virtgpulab1`). The patched server and library were not packaged: the test script installed them as a systemd drop-in (`50-secnative.conf` in each record) and removed them afterwards. KSM was off (`ksm run=0` in `dom0-live1/`). Each record's own scope line reads `tier: bare-metal Qubes R4.3.2 (amd2-qubes); mode <before|after>; qube <name>; started <time> UTC`.

## The runs

Each run started a throwaway qube (`live1-media` or `live2-media`, opted in by its own UUID) on a clone of the `fedora-44-xfce` template with Fedora's signed `libva-utils` added; the template itself was left unchanged. In the qube, `guest-media-probe` opened an amdgpu native context the way Mesa's amdgpu virtio backend does, asked which engines exist, and sent one submission with an IB for the VCN decoder (IP type 6). Then `vainfo --display drm` ran with `LIBVA_DRIVER_NAME=radeonsi`.

| Record | Server and library under test | Media rings the qube saw | Decode codecs | vainfo decode entrypoints | The VCN decode job | Verdict |
|---|---|---|---|---|---|---|
| [`before-20261213T175352Z`](before-20261213T175352Z/run.log) | r9's server and library | `vcn_dec`, `vcn_enc`, `vcn_jpeg`: `0x1` | 5 | 4 (JPEG, VP9 profiles 0 and 2, AV1 profile 0) | reached the kernel boundary, where the test guard stopped it | `VERDICT before PASS (0 failed)` |
| [`after-20261213T175834Z`](after-20261213T175834Z/run.log) | server `6a817c02`, library `5656441b` (virglrenderer `898c07d5`, first round of the series) | all `0x0` | 0 | 0 (`vaInitialize failed with error code 2`) | refused by virglrenderer with `-22`; 0 lines at the boundary | `VERDICT after PASS (0 failed)` |
| [`after-20261213T200903Z`](after-20261213T200903Z/run.log) | server `c6ddfed5`, library `223a15a7` (virglrenderer `d727f05c`, the reviewed second round) | all `0x0` | 0 | 0 (`vaInitialize failed with error code 2`) | refused by virglrenderer with `-22`; 0 lines at the boundary | `VERDICT after PASS (0 failed)` |

The before run shows that the checks can fail. There the probe's own `CHECK guest-media-engines-hidden FAIL` and `CHECK guest-video-caps-empty FAIL` lines appear (probe exit 1), which is what the before verdict requires. The server's journal in that record has `BOUNDARY amdgpu: a submission naming IP type 6 reached the kernel boundary; stopped there`.

In both after runs the server's journal has `IB for IP type 6, which the guest may not use` and `dispatch failed: -22`. The line number in that message moved from `:1125` to `:1134` between the two library builds. GFX, COMPUTE and DMA stayed visible (`0x1`, `0xf`, `0x1`), the renderer string named radeonsi (`raphael_mendocino`), and the kernel logged no GPU error (`kernel-gpu-errors.txt` is empty).

The test guard is `boundary-amdgpu.so`, preloaded into the server in all three runs. It passes everything to the kernel except a submission or fence wait that names an engine other than graphics, compute or DMA, which it stops with EPERM and counts. So the before run never fed the video engine: it shows what r9 would pass on to the kernel. The after runs show that virglrenderer itself refuses the job, since the guard saw nothing.

## Graphics still work

| Check | Result | Evidence |
|---|---|---|
| lend-qa `ff1dd577` S03 (`collect --app gpu-a --pixels 256x128 --no-window-control`, then `verify`) on the first-round server | `VERDICT S03 PASS failed=-`, 10 checks | [`s03-live1-verify.log`](s03-live1-verify.log) |
| the same on the second-round server | `VERDICT S03 PASS failed=-`, 10 checks | [`s03-live2-verify.log`](s03-live2-verify.log) |

S03 ran with the lab's `RUST_LOG` drop-in, because its `host-submissions` check counts debug-level submit lines. Both media runs used the server's default log level. The S03 records themselves (114 files) stayed in the lab; only the verify output is here.

## Files

- The three record directories, as captured in dom0 (9 files each): `run.log` (the verdict), `probe.txt`, `vainfo.txt`, `glxinfo.txt`, `guest-node.txt`, `server-journal.txt`, `server-maps.txt` (the libraries mapped into the server), `kernel-gpu-errors.txt` and `50-secnative.conf` (the drop-in under test).
- `kit-live1/` and `kit-live2/`: each kit's `SHA256SUMS` as captured, and the text files that ran. `secnative-live.sh` differs between the kits: the second one exits non-zero exactly when its verdict is FAIL or its `remove` step finds something left behind. The first one's exit status said neither: its `remove` exited 1 even after a clean removal, so read its printed lines. `guest-media-probe.c` and `boundary-amdgpu.c` are the same in both. The binaries are listed by hash only.
- `dom0-live1/` and `dom0-live2/`: dom0's state before and after each session. Both sessions left the r9 packages as they were (`rpm -qa count=1373 sha256=3eaef3e7...` before and after, `rpm -V qubes-virtgpu-dom0: clean`).

## What this does not show

- The series from an installed package. These runs installed the patched server and library by hand, as a systemd drop-in. The r10 packages that carry the series, and a bare-metal run with them, are pending.
- The series' later rounds. Rounds 3 and 4 (virglrenderer `d4a6cac1` and `35de3f34`, which also forward only the info queries that Mesa 26.2.8 sends) ran in containers and against an i915 test double only. The head is published in [components/media-engines](../../components/media-engines/README.md).
- Intel. No Intel host was available. The i915 refusal has run only against a test double.
- Hardware video decoding for qubes. This shows that the native context refuses the video engines. The separate validated decoder device is a design only.
- Other hosts, GPU models or repeated runs: one host, one iGPU, one run per kit.
