# PROJECT KNOWLEDGE BASE

**Generated:** 2026-12-03T18:00Z
**Commit:** 3521890
**Branch:** main

## OVERVIEW
Integration lab for the Qubes OS opt-in virtio-GPU native-context design: exported upstream patches (Xen hypervisor and libxl, Linux privcmd, xen-vhost-frontend and its vhost crate, qubes-virtgpu-host, qubes-core-admin, Qubes libvirt), a guest-only kernel recipe, one test harness per platform, and the recorded evidence. Shell, small C probes, Python checkers and Podman Containerfiles; no application code, no top-level build, no CI config.

## STRUCTURE
```
graphics-virtualization/
├── README.md                # per-platform table: what worked / what that does not establish
├── docs/xen-integration.md  # upstream contracts still missing between a PVH guest and the GPU server
├── evidence/                # run records cited from the READMEs, one result per file
├── components/              # one dir per upstream change or build recipe (own AGENTS.md)
└── qa/                      # harnesses, one platform each (own AGENTS.md)
```

## WHERE TO LOOK
| Task | Location | Notes |
|---|---|---|
| What is proven, per platform | `README.md` table | Xen/Qubes row first; the KVM row is "reference only" |
| What is still missing for a working GPU in a qube | `docs/xen-integration.md` | what worked in the private Xen lab and how it was assisted, what is still missing, dom0 warnings |
| Change, rebuild or re-verify a patch or the guest kernel | `components/` | `components/AGENTS.md` |
| Run or add a harness | `qa/` | `qa/AGENTS.md` |
| Cite a result | `evidence/*.txt`, `components/*/evidence/`, `components/*/*.log`, `qa/kvm/evidence/<RUN_ID>/`, `qa/xen-native/evidence/<RUN_ID>/`, `qa/lend-qa/evidence/<RUN_ID>/`, `evidence/media-engines-amd2-20261213/` (bare-metal Qubes, media engines refused), `evidence/wayland-amd2-20261213/` (bare-metal Qubes, Wayland apps in their own Qubes windows), `evidence/intel-gen95-20261215/` (bare-metal Qubes, Intel Gen9.5 `r10-rc5` + r10 guide replay), `evidence/video-c4b-amd-20261215/` (bare-metal Qubes, AMD C4(b) validated video decode 48/48), `evidence/live-r10-rc5-amd-20261216/` (bare-metal Qubes, final AMD `r10-rc5` acceptance S01-S11, C4(a), C4(b), C5, C6), `evidence/replay-amd-20261216/` (bare-metal Qubes, AMD `virtgpu-test-r10` guide replay with 4 full-screen captures), `evidence/nvidia-t4-20261216/` (bare-metal Qubes, NVIDIA Tesla T4: `nouveau` native context, lending `S05`-`S08`, `nvdriver` passthrough qube; plain-Linux T4 reference), `evidence/testing-iso-r10.1-20261217/` (clean-install testing ISO `virtgpu-test-r10.1-iso` + signed GitHub/Radicle custom RPM repo E2E verification), `qa/lend-qa/evidence/s12-r10-20261216T004352Z/` (build-host `S12` r10 regression PASS), `evidence/live-r10-rc3-amd-20261215/` (bare-metal Qubes, earlier AMD `r10-rc3` acceptance and hardening), `evidence/reviews-r10/` (redacted r10 independent review archive), `docs/r10-artifact-provenance.md` (signed `r10-rc5` inventory and build-host loss accounting), `evidence/bare-metal-diagnostics-20261210/` (DIAGNOSTIC, NOT EVIDENCE) | quote the file's own scope lines |
| Raw logs behind a result | `components/*/receipt.tar.xz`, `components/pvh-config/iso-release-logs.tar.xz`, `evidence/*.tar.xz` | binary archives; component receipts are optional for review |

## CODE MAP
Refs: identifier matches in other tracked files, excluding `.log` and `.txt` evidence (text search). clangd, basedpyright and ast-grep are not installed on this machine, so LSP reference centrality is unmeasured.

| Symbol | Type | Location | Refs | Role |
|---|---|---|---|---|
| `main` | C fn | `qa/render/render-check.c:197` | - | modes `--llvmpipe`, `--vtest`, `--native NODE`, `--virgl NODE`, `--cross-domain-info NODE`, `--cross-domain-hold-blob NODE`; `--write-rgba FILE` |
| `fail` | C fn | `qa/render/render-check.c:19` | 21 calls in file | the error exit: prints `render-check: <reason>`, status 1 |
| `__wrap_xs_*`, `__wrap_xc_*` (13) | C fns, `ld --wrap` | `components/xen-pvh-layout/test/pvh_virtio_test.c:68-341` | linker | in-memory XenStore and hypercall stand-ins around the real libxl |
| `check` | C fn | `components/xen-pvh-layout/test/pvh_virtio_test.c:42` | 36 calls in file | prints `CHECK <scope> <what> PASS\|FAIL` |
| `check_results` | Py fn | `components/xen-pvh-layout/test/expect.py:33` | - | parses `CHECK` and `SUMMARY` lines; accepts only the expected outcome |
| `check` | Py fn | `components/pvh-config/verify/check.py:15` | - | prints the `PASS`/`FAIL <name>` lines of `strict-summary.txt`; any `FAIL` makes the run exit 1 |
| `pattern_xrgb`, `pattern_fnv1a64` | C inline fns | `qa/kvm/remote/guest/pattern.h:12`, `:37` | 2, 4 | 256x128 test image and its hash, shared by the guest tools |
| `PATTERN_MARKER_A`, `PATTERN_MARKER_B` | C macros | `qa/kvm/remote/guest/pattern.h:9-10` | 4, 1 | per-client marker colours `0x123456`, `0xc0ffee` |
| `pattern` | Py fn | `qa/kvm/remote/verify_capture.py:17` | - | host-side copy of `pattern_xrgb` for the pixel-exact capture check |
| `expected_image`, `expected_fnv1a64` | Py fns | `qa/kvm/remote/verify_native.py:39`, `:44` | - | the test image's RGBA bytes and RGB FNV-1a hash that a native run's exported readback must match |
| `publish` | C fn | `qa/xen-buffer/grant-frame.c:35` | - | producer: reads the 2-pixel RGBA readback and grants it to the peer |
| `stage_*` dispatch | bash | `qa/kvm/remote/stages.sh:245-251` | - | build-host stages driven by `qa/kvm/run-kvm-smoke.sh` |

## CONVENTIONS
- Publish project source, patches, tests, and evidence in this repository. Do not publish AWS addresses, cloud account or resource identifiers, workstation addresses, credentials, private keys, or private VM images. Check history, filenames, archive members, and images before a public release. Use host aliases or placeholders in examples; never copy a raw environment or infrastructure inventory into a report.
- Every claim carries its scope: READMEs pair what worked with "What this does not show" or "Not tested"; result tables are `Check | Result | Evidence`.
- Lead with the Xen/Qubes result. KVM/crosvm results are labelled "reference only".
- Upstream pins are full 40-hex SHAs with the date read: README "Source pins" tables, `components/guest-kernel/pins.env`, `ARG UPSTREAM=` in `components/virtgpu-host/Containerfile`.
- Builds and tests run in rootless Podman containers on the build host. Runs that need no downloads use `--network=none`; heavy builds set CPU and memory caps. Fedora 41 pinned by digest (`893f7eef...`) is the Qubes R4.3 dom0 build root; `qa/` images and the virtgpu-host default use Fedora 44.
- This repo's C (render-check, grant-frame, the KVM guest probes, the libxl test harness) compiles with `-Wall -Wextra -Werror`; patched upstream code keeps its project's flags (libxl's, the Qubes libvirt RPM's).
- bash scripts start with `set -euo pipefail`, POSIX sh scripts with `set -eu`; the child AGENTS.md files list the exceptions.
- Commit subjects: `test:`, `build:`, `feat:`, `fix:` or `docs:` plus a lower-case imperative; every commit ends with `Co-authored-by: sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com>`.
- `.gitattributes` relaxes whitespace checks for `*.patch` and the named verbatim logs, and stores `qa/kvm/evidence/**` as `-text` to keep serial-console CRs.

## ANTI-PATTERNS (THIS PROJECT)
- Never merge software rendering (llvmpipe, vtest), a working virtual device and hardware acceleration into one claim.
- Never present a KVM/crosvm run, a `qvm-features` value or an llvmpipe shader as Xen device attachment, or the Xen render-node discovery (manually started backend, CROSS_DOMAIN caps only, no frame) as a drawn frame, a native capset, automatic lifecycle or hardware rendering.
- Do not reimplement virtqueues, GPU command parsing or vendor kernel interfaces: qubes-virtgpu-host, rutabaga_gfx, virglrenderer and Mesa own them.
- Do not replace grant mappings with unrestricted guest-RAM access (`--foreign-mapping`), hardcode an MMIO base, or give the rendering process a privileged Xen control device.
- Do not start xen-vhost-frontend in an ordinary dom0 to find out whether it has the PV-dom0 privcmd bug; check package provenance instead.
- Nothing may change a qube's devices by default: every GPU path is an explicit per-qube opt-in.
- Do not edit captured evidence or logs; record a new run, or a visible correction next to the old one.
- Treat dated protocol drafts (shareable guest blobs) as versioned ABIs, not interchangeable numeric flags.
- Never cite the bare-metal diagnostic runs (`evidence/bare-metal-diagnostics-20261210/`) as acceptance evidence for S01-S12, and never publish their records without the scrub that their README describes.

## UNIQUE STYLES
- Plain English, one idea per sentence, exact numbers (`0 differ` of 32768 pixels, `197 pass`, `87 fail`).
- Negative controls are results in their own right: `*-control` scripts; a GPU on the bus of a control qube is a failure.
- Withdrawn work and retracted results stay documented with the reason (`components/gpu-selection/README.md`, "Retracted comparison" in `components/pvh-config/README.md`).

## COMMANDS
```bash
# Software GLES check (podman: build host, not the local qube)
podman build -t qubes-render-check qa/render
podman run --rm --network=none qubes-render-check               # llvmpipe; compares all 8 RGBA bytes
podman run --rm --network=none qubes-render-check sh ./vtest.sh  # virgl stream -> server-side llvmpipe
make -C qa/render check   # native build + llvmpipe run; needs EGL, GLES, GBM and libdrm headers

# Pinned Qubes GPU server (defaults PROFILE=native, TRANSPORT=xen; runs cargo test before the build)
podman build -t qubes-virtgpu-xen components/virtgpu-host  # --build-arg PROFILE=cross-domain | PROFILE=ci-virgl (CI only) | TRANSPORT=kvm
podman run --rm --network=none qubes-virtgpu-xen --help

# KVM reference harness: the driver runs locally and does the work over `ssh aws`
qa/kvm/run-kvm-smoke.sh            # prints SMOKE_WORK=... RUN_ID=...
qa/kvm/tests/harness-negative.sh   # offline control-flow test with fake ssh and podman
```

## NOTES
- Keep builds, containers and large outputs on the designated build host, not in a development qube's temporary filesystem.
- `/srv/qubes-lab/...` paths in the READMEs are on the build host, not in this checkout.
- Evidence comes from different labs: the private R4.3.2 lab at ISO baseline (Xen 4.19.5-2), the AWS nested lab (Xen 4.19.6-6), or a rented AMD GPU host (KVM Track 3, and Xen 4.20 with Debian as dom0 in `qa/xen-native`). File names do not tell (`qubes-uuid-selection.txt` is from the private lab), so quote the file's header.
- The bare-metal diagnostic runs in `evidence/bare-metal-diagnostics-20261210/` ran on the rented AMD GPU host booted into the candidate Qubes R4.3.2; their records are labelled DIAGNOSTIC, NOT EVIDENCE.
- `qa/render/render-check` is a build output (gitignored).
- No repo-wide test command: each harness runs where its README says.
