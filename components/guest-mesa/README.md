# Guest Mesa with the AMD and Intel virtio-GPU native contexts

**Outcome:** a recipe that rebuilds Fedora 44's own Mesa source package with the AMD virtio-GPU native-context backend of radeonsi and RADV (`-Damdgpu-virtio=true`). Fedora 44 is the release of the Fedora template on the Qubes R4.3.2 ISO. The first build (release `amdvirtio1`, the Results below) gives 13 RPMs that install over Fedora's Mesa, and their driver libraries contain the backend's code, which Fedora's build lacks; no acceptance test used them. The `amdvirtio2` packages, with the Vulkan export fix, drew on the GPU in r9's bare-metal acceptance run (see "What this does not show"). The current recipe, release `gpuvirtio3` with two meson options and the RADV patch as `Patch10`, is tested in containers only.

**Vulkan export fix (release `amdvirtio2`).** The recipe now also carries one RADV patch, so that a Vulkan client in a GPU qube can create its swapchain. The section "The Vulkan export fix" below has the cause, the change and the results.

**Intel virtio backend (release `gpuvirtio3`).** The recipe also adds `-Dintel-virtio-experimental=true`, Mesa's backend that lets iris, crocus and ANV use an i915 native context. The section "The Intel virtio backend" below has the change and its checks. These packages have not run on a GPU either: no Intel host has run them yet. By code reading they can serve Gen9.5 (UHD 630/P630) and newer Intel GPUs, so the first hardware result may well be Gen9.5, not Gen12.

## The change

Two patches to the `mesa.spec` inside Fedora's signed `mesa-26.2.8-1.fc44.src.rpm`, applied by [`recipe/edit-spec.py`](recipe/edit-spec.py) (they are `git format-patch` exports of the same edits, not Fedora dist-git commits):

| Patch | SHA-256 | What it does |
|---|---|---|
| [`0001-Build-with-Damdgpu-virtio-true.patch`](0001-Build-with-Damdgpu-virtio-true.patch) | `33132ee439e9a70dbbf36e38cd2a19767c05420f34606ad935a19e5250aa52df` | adds `-Damdgpu-virtio=true` to `%meson`; every other option stays Fedora's |
| [`0002-Derive-the-release-from-the-source-package-s-autorel.patch`](0002-Derive-the-release-from-the-source-package-s-autorel.patch) | `beec88a497c73ea065b3580976d01294a2576e3c2c4b63295854a8537425f08d` | `Release: %{autorelease}.amdvirtio1`, so a rebuild of Fedora's revision N sorts just above Fedora's own revision N; the changelog entry takes its version from `%{version}-%{release}` |

`%autorelease -e amdvirtio1` was not used: it puts the suffix before the dist tag, and `26.2.8-1.amdvirtio1.fc44` sorts below Fedora's `26.2.8-1.fc44`.

The packages are `26.2.8-1.fc44.amdvirtio1`; [`rpms-SHA256SUMS.txt`](rpms-SHA256SUMS.txt) lists the 13 binary RPMs, the debuginfo RPMs and the SRPM of the round-3 rebuild by SHA-256; round 1's list is `receipt.tar.xz: rpms-SHA256SUMS-round1.txt`. They are not published here. [r43-vm-packages](../r43-vm-packages/README.md) signed round 1's packages into a lab repository for the template; the round-3 packages are unsigned and still have to be signed and published there. The driver libraries, as round 1 built them:

| Library | GNU build ID | SHA-256 |
|---|---|---|
| `/usr/lib64/libvulkan_radeon.so` | `9f200293e7f25e0f1be6422cc352c701ab859565` | `261c6404f6f91e6f4c058da48d86ff1fdc1915fae47f3d91ddd6cadd7a4710e1` |
| `/usr/lib64/libgallium-26.2.8.so` | `4ce9fbaacf717de5e468f685ccd2a2b831c5504e` | `7893e52b529e801dd5fd044b6d17be6a3d8697d379fd0b91590941ab4593e458` |
| `/usr/lib64/dri/radeonsi_dri.so` | `13486373831f8d8c7c4d75c49f53e347172d6cfc` | `395337d11aac8aa83d674810abd6917d71195f406028420810ba015c8edbb459` |

The same libraries in the round-3 rebuild ([`evidence/r3/build-ids.txt`](evidence/r3/build-ids.txt)); the results below show that the code is the same:

| Library | GNU build ID | SHA-256 |
|---|---|---|
| `/usr/lib64/libvulkan_radeon.so` | `e48ad3b2f585a894c739f5c49f7eb02dcfc088f5` | `cb53b40e926798266d05a189f85502623608ea580ad7522867d3e41016a8d216` |
| `/usr/lib64/libgallium-26.2.8.so` | `3d8515208307ba2e639f92300c6d6d5ec3ae2968` | `eaaa3a667363bb5eb8b1523e3f641e10e34a45c2673d53db8457fd930e37670c` |
| `/usr/lib64/dri/radeonsi_dri.so` | `cce96e20477d94ca566778ecddc52e10392eb7b0` | `1014b5d0a8c7125b46e6ebe6b391b33cca0164a561d1e2f0a0bb5f13bf4c58c8` |

## The Vulkan export fix (release `amdvirtio2`)

**What broke.** In a GPU qube, RADV could not create a swapchain: `vkCreateSwapchainKHR` failed with `VK_ERROR_MEMORY_MAP_FAILED` ([diag4](../../evidence/bare-metal-diagnostics-20261210/README.md), DIAGNOSTIC, NOT EVIDENCE). RADV makes ordinary memory "local" (`AMDGPU_GEM_CREATE_VM_ALWAYS_VALID`), because the host says it may. amdgpu refuses to export such a buffer as a dma-buf, and the GPU server exported every host blob as soon as it created it, so the swapchain's buffers were refused. radeonsi does not make such buffers, which is why OpenGL worked.

**The change.** With virtio, RADV no longer makes a buffer with CPU access VM_ALWAYS_VALID. Instead it keeps such a buffer in its global BO list for the buffer's whole life, so that every submission lists it and the kernel validates it. Buffers without CPU access stay local. This restores the rule that Mesa had before `df1224c8b2e5`, plus the residency part that today's RADV needs. The server side, which exports only what the guest can map or share, is in [transport-lending](../transport-lending/README.md#the-vulkan-export-fix-server-0050-and-0051-rutabaga_gfx). Neither side fixes the swapchain alone.

- [`recipe/0001-radv-amdgpu-keep-CPU-visible-BOs-exportable-with-vir.patch`](recipe/0001-radv-amdgpu-keep-CPU-visible-BOs-exportable-with-vir.patch): the RADV patch on Mesa 26.2.8, carried as `Patch10`.
- [`recipe/edit-spec.py`](recipe/edit-spec.py) adds `Patch10`, sets the release suffix to `.amdvirtio2`, so that the template's `amdvirtio1` packages update, and adds a changelog line. [`recipe/rpmbuild.sh`](recipe/rpmbuild.sh) copies the patch into `SOURCES`. The two spec patches above describe the first two edits only.
- [`patches/mesa-main/`](patches/mesa-main/): the same change on Mesa main `3e7dee3e6895`, for upstream.
- [`upstream-note-capability-bit.md`](upstream-note-capability-bit.md): a design for upstream, in which a host capability bit decides whether RADV demotes CPU-visible memory, instead of the unconditional virtio rule.

| Check | Result | Evidence |
|---|---|---|
| Offline placement check: the real `radv_amdgpu_bo.c` object linked with stand-ins for the `ac_drm_*` calls (test doubles, no GPU, no virtio device), with `-Werror`, ASan and UBSan | 11 checks: unpatched 26.2.8 fails 7, round 1 fails 1 (`virtio_make_resident_false_keeps_it_in_the_global_list`), round 2 fails none, from source and as built | [`offline-bo-flags-variants.log`](evidence/vk-export/offline-bo-flags-variants.log) |
| One-line mutants of round 2's code | 9 of 9 killed, each by its named check | [`offline-bo-flags-mutants.log`](evidence/vk-export/offline-bo-flags-mutants.log) |
| Mesa main `3e7dee3e6895`, `-Damd-options=virtio` | `radv_amdgpu_bo.c` builds with 0 warnings; the same check gives the same results | [`mesa-main-check.log`](evidence/vk-export/mesa-main-check.log) |
| RADV rebuild from the patched 26.2.8 tree | `BUILD_RADV_OK`; 0 of the build's 41 warnings come from `radv_amdgpu_bo.c`; the library reports `Mesa 26.2.8 (git-0492928ea8)` | `receipt.tar.xz: vk-export/out-r2/logs/build-radv-26.2.8.log` |
| The recipe on Fedora's signed SRPM, `rpmbuild -bp` only | the patch applies with `--fuzz=0`, exit 0 | [`recipe-prep.log`](evidence/vk-export/recipe-prep.log) |
| The recipe's full build: `rpmbuild -ba` with the recipe's own command line, in the Fedora 44 build image with `--network=none` (update r6 of the R4.3 packages) | exit 0; 24 packages of release `amdvirtio2`, the source RPM among them | [`update-r6-mesa-build.txt`](evidence/vk-export/update-r6/update-r6-mesa-build.txt), `receipt.tar.xz: vk-export/update-r6/mesa-r6.sh` |
| The recipe that update r6 built | its 4 files have the same content as [`recipe/`](recipe/); two scripts have mode 0644 there and 0755 here | [`recipe-equality.txt`](evidence/vk-export/update-r6/recipe-equality.txt) |
| Exports | `git am` of each patch on a fresh clone of its base gives the round-2 tree; the base's tree differs | [`verify-exports.log`](evidence/vk-export/verify-exports.log) |
| Round 1 to round 2 | the change that the round-1 review asked for: a demoted buffer stays listed for its whole life | [`mesa-26.2.8-round1-to-round2.diff`](evidence/vk-export/mesa-26.2.8-round1-to-round2.diff), [`mesa-main-round1-to-round2.diff`](evidence/vk-export/mesa-main-round1-to-round2.diff) |
| On the bare-metal candidate Qubes R4.3.2, round 1's RADV and round 1's server as diagnostic builds | the client created its swapchain, opened its 256x128 window and presented both nonces; the server still logged 5 failed exports (DIAGNOSTIC, NOT EVIDENCE) | [vk and ck3](../../evidence/bare-metal-diagnostics-20261210/README.md) |

**Reviews.** Gemini, direct route (`google/gemini-4-carbon`): round 1 (`st_01a25e68`) gave ACCEPT-WITH-FIXES with 2 MAJOR and 2 MINOR findings, handled in round 2. Round 2 (`st_01a25ee4`) gave ACCEPT-WITH-FIXES with no blocker: 1 MAJOR (the GPU tests, checkpoint 4's live run and `rpmbuild -ba` have not run) and 3 MINOR, which concern the server and rutabaga_gfx ([transport-lending, "Known issues"](../transport-lending/README.md#known-issues)). Copies: [round 1](../transport-lending/evidence/reviews/review-series-vk-export.md), [round 2](../transport-lending/evidence/reviews/review-series-vk-export-r2.md). Fable: incomplete (reviews of this subject were stopped by the provider's safeguards, and they are not retried). The vk-export lane's handoffs are `receipt.tar.xz: vk-export/out/HANDOFF.md` (round 1) and `receipt.tar.xz: vk-export/out-r2/HANDOFF.md` (round 2).

Since that review, update r6 of the R4.3 packages ran `rpmbuild -ba` (above) and the server's GPU tests ([transport-lending](../transport-lending/README.md#the-vulkan-export-fix-server-0050-and-0051-rutabaga_gfx)). r9's bare-metal acceptance run then installed the `amdvirtio2` packages and drew with them, S04 with RADV and this patch ([What this does not show](#what-this-does-not-show)).

## The Intel virtio backend (release `gpuvirtio3`)

**The change.** [`recipe/edit-spec.py`](recipe/edit-spec.py) adds `-Dintel-virtio-experimental=true` next to `-Damdgpu-virtio=true` and sets the release suffix to `.gpuvirtio3`. The AMD option and the RADV patch stay. The new suffix sorts above `amdvirtio2`, so a template with the r9 test packages updates to it. The verify scripts check the new option, and [`verify/release-order.sh`](verify/release-order.sh) now also requires the rebuild to sort above `26.2.8-1.fc44.amdvirtio2`.

**The wire format matches the server.** Mesa 26.2.8 speaks the original i915 protocol. It always sends `I915_CCMD_GEM_EXECBUFFER2` and never reads the host's `wire_format_version`. The GPU server's virglrenderer `7b0f9d6a` advertises version 3 but still serves that command, and both sides use the same request, response and shared-memory structs. So the server keeps its pin; the r9 server library already contains the i915 context. That covers the wire format only. r9's GPU server itself still serves only amdgpu: [transport-lending's server patch 0013](../transport-lending/patches/server/0013-Refuse-a-GPU-device-that-the-amdgpu-driver-does-not-.patch) refuses a GPU that another driver drives, and dom0's udev rule ([`70-qubes-virtgpu-render.rules`](../qubes-lending/units/70-qubes-virtgpu-render.rules)) makes the render node only for amdgpu. Both must accept i915 before an Intel qube gets a native context. The r9 library also forwards the kernel's `I915_PARAM_HAS_CONTEXT_FREQ_HINT`, which makes ANV fail to create a device when `force_guc_low_latency` is on; patch 0011 of [media-engines](../media-engines/README.md) answers 0 instead (test double only, not in r9). File and line references: [`evidence/intel-virtio/wire-format.txt`](evidence/intel-virtio/wire-format.txt) (a code reading, not a test). With the original protocol, guest contexts that submit to one engine share one host timeline.

All checks ran in containers on the build host (`--network=none` for the build), with the same signed Fedora source package as the earlier rounds (SHA-256 `e9e1232c...`):

| Check | Result | Evidence |
|---|---|---|
| `rpmbuild -ba` with the recipe in the Fedora 44 build image | exit 0; 13 binary RPMs, all `26.2.8-1.fc44.gpuvirtio3` | [`mesa-buildroot.txt`](evidence/intel-virtio/mesa-buildroot.txt), [`rpms-SHA256SUMS.txt`](evidence/intel-virtio/rpms-SHA256SUMS.txt) |
| `build-config.sh` | both options in the build; the 4 Intel virtio sources and all 63 iris, 47 crocus and 172 ANV sources compiled with `-DHAVE_INTEL_VIRTIO`; `MESA_BUILD_CONFIG_PASS` | [`mesa-build-config.txt`](evidence/intel-virtio/mesa-build-config.txt) |
| `feature-vs-stock.sh`: four strings that occur only in `src/intel/dev/virtio/` | once each in the rebuilt `libvulkan_intel.so` and `libgallium-26.2.8.so`, 0 in Fedora's build; AMD markers as before; `MESA_FEATURE_VS_STOCK_PASS` | [`mesa-feature-vs-stock.txt`](evidence/intel-virtio/mesa-feature-vs-stock.txt) |
| The same check on r9's `amdvirtio2` packages (the change not made) | fails: the Intel strings occur 0 times | [`mesa-feature-vs-stock-r9-before.txt`](evidence/intel-virtio/mesa-feature-vs-stock-r9-before.txt) |
| `install.sh fresh` and `install.sh upgrade` | `MESA_INSTALL_PASS fresh`, `MESA_INSTALL_PASS upgrade` | [`mesa-install-fresh.txt`](evidence/intel-virtio/mesa-install-fresh.txt), [`mesa-install-upgrade.txt`](evidence/intel-virtio/mesa-install-upgrade.txt) |
| `dnf install` over r9's 13 `amdvirtio2` packages | 13 of 13 replaced by `gpuvirtio3` | [`mesa-upgrade-from-r9.txt`](evidence/intel-virtio/mesa-upgrade-from-r9.txt) |
| `release-order.sh` with this `edit-spec.py`, then with the previous one | passes; the previous one fails, since its release equals `amdvirtio2` | [`release-order-after.txt`](evidence/intel-virtio/release-order-after.txt), [`release-order-before.txt`](evidence/intel-virtio/release-order-before.txt) |

**Not shown.** The `gpuvirtio3` packages have not run on a GPU, in a qube or on Xen, and no Intel host was available. Mesa's Intel virtio backend is experimental upstream. The packages are unsigned.

**Which Intel GPUs (code reading, not a test).** Neither side checks for Gen12. In Mesa 26.2.8, iris and ANV refuse only GPUs older than Gen9 (`src/gallium/drivers/iris/iris_bufmgr.c:2668-2672`, `src/intel/vulkan/anv_physical_device.c:2862-2865`), and iris lists the Gen9.5 parts KBL GT2 `0x5912` and CFL GT2 (UHD P630) `0x3e94`, `0x3e96`, `0x3e9a` (`include/pci_ids/iris_pci_ids.h:64`, `:87-91`). virglrenderer `7b0f9d6a` picks its i915 context by the driver name `i915` (`src/drm/drm_renderer.c:84-85`), with no generation check in `src/drm/i915`. So these packages and the server's virglrenderer are Gen9.5-capable by reading; the server and udev limits above still keep r9 to amdgpu. Upstream names only Tiger Lake and newer as tested, and nothing here ran on Intel hardware of any generation. A result from a Gen9.5 host would be labelled Gen9.5, never Gen12.

## Results

| Check | Result | Evidence |
|---|---|---|
| The template's Fedora release | The R4.3.2 ISO carries one Fedora template, `qubes-template-fedora-44-xfce-4.3.0-202609140233`, and makes it the default | [`evidence/template-release.txt`](evidence/template-release.txt), [`evidence/template-default-rule.txt`](evidence/template-default-rule.txt) |
| Build configuration: Fedora's signed SRPM, the one spec change, the meson options of the actual build, the compiled AMD virtio sources | `amdgpu-virtio : true`; `MESA_BUILD_CONFIG_PASS` | [`evidence/mesa-build-config.txt`](evidence/mesa-build-config.txt), [`evidence/mesa-spec.diff`](evidence/mesa-spec.diff) |
| `dnf install ./*.rpm` in a fresh Fedora 44 container, and over Fedora's own Mesa | `MESA_INSTALL_PASS fresh`, `MESA_INSTALL_PASS upgrade`; no rebuilt libdrm needed | [`evidence/mesa-install-fresh.txt`](evidence/mesa-install-fresh.txt), `receipt.tar.xz: evidence/mesa-install-upgrade.txt` |
| AMD virtio code in the driver libraries: three string literals that occur only in `src/amd/common/virtio/` | Present in the rebuilt `libvulkan_radeon.so` and `libgallium-26.2.8.so`, 0 occurrences in Fedora's signed build (the negative control); `MESA_FEATURE_VS_STOCK_PASS` | [`evidence/mesa-feature-vs-stock.txt`](evidence/mesa-feature-vs-stock.txt) |
| The delivered files against the manifest | all files match | [`evidence/mesa-sha256sums-check.txt`](evidence/mesa-sha256sums-check.txt) |
| Release order (review finding F6), `rpmdev-vercmp` against Fedora's revisions 1 and a hypothetical 2 | Round 2: `26.2.8-1.fc44.amdvirtio1 > 26.2.8-1.fc44` and `26.2.8-2.fc44.amdvirtio1 > 26.2.8-2.fc44`. Round 1 and the mutant that hardcodes the release again give `26.2.8-1.fc44.amdvirtio1 < 26.2.8-2.fc44` and fail | [`evidence/release-order-r2.txt`](evidence/release-order-r2.txt), [`evidence/release-order-r1.txt`](evidence/release-order-r1.txt), [`evidence/release-order-M6-hardcoded-release.txt`](evidence/release-order-M6-hardcoded-release.txt), `receipt.tar.xz: evidence/mutants/` |
| Whether patch 0002 changes what was built | Same EVR, and the macro-expanded specs (`rpmspec --parse`) are byte-identical, so the RPMs built in round 1 stand; `SHIPPED_EVR_UNCHANGED` | [`evidence/mesa-shipped-evr.txt`](evidence/mesa-shipped-evr.txt) |
| Source RPM provenance (finding m1 of the round-2 review): which spec built the shipped RPMs | On round 2's export the check fails 25 of its 51 checks: the 13 RPMs and the exported SRPM came from round 1's spec. Round 3 rebuilt the SRPM from round 2's spec and the RPMs from that SRPM, and then all 51 checks pass | [`evidence/r3/m1-provenance-round2.txt`](evidence/r3/m1-provenance-round2.txt), [`evidence/r3/m1-provenance-round3.txt`](evidence/r3/m1-provenance-round3.txt), [`verify/srpm-provenance.sh`](verify/srpm-provenance.sh) |
| The round-3 rebuild against round 1's RPMs | the same names, epochs, versions, releases, architectures and source RPM names. The 24 reported differences are build-ID link names and `debuginfo(build-id)` provides (`MESA_COMPARE_DIFFERENCES=24`). The 24 ELF files are identical once `.gnu_debugdata`, `.note.gnu.build-id` and `.gnu_debuglink` are removed, and the static archive `libspirv_to_dxil.a` differs only by the build directory | [`evidence/r3/mesa-r3-compare.txt`](evidence/r3/mesa-r3-compare.txt), [`evidence/r3/mesa-r3-stripped-compare.txt`](evidence/r3/mesa-r3-stripped-compare.txt), [`evidence/r3/mesa-r3-static-archive.txt`](evidence/r3/mesa-r3-static-archive.txt) |
| The earlier checks on the rebuilt RPMs | `amdgpu-virtio : true`; `MESA_INSTALL_PASS fresh` and `upgrade`; `feature-vs-stock.sh` passes; `SHIPPED_EVR_UNCHANGED`; the 24 delivered files match the manifest | [`evidence/r3/mesa-r3-meson-summary.txt`](evidence/r3/mesa-r3-meson-summary.txt), [`evidence/r3/mesa-install-fresh.txt`](evidence/r3/mesa-install-fresh.txt), `receipt.tar.xz: evidence/r3/mesa-install-upgrade.txt`, [`evidence/r3/mesa-feature-vs-stock.txt`](evidence/r3/mesa-feature-vs-stock.txt), [`evidence/r3/mesa-shipped-evr.txt`](evidence/r3/mesa-shipped-evr.txt), [`evidence/r3/mesa-sha256sums-check.txt`](evidence/r3/mesa-sha256sums-check.txt) |

The release-order verdicts are also rows of the guest round-2 matrix in [`qa/vk-nonce-present`](../../qa/vk-nonce-present/README.md), which describes the review of this recipe (finding F6). Until round 3, the exported SRPM still carried the round-1 spec text (`Release: 1%{?dist}.amdvirtio1`), because the packages had not been rebuilt; round 3 rebuilt the SRPM and the RPMs (above).

## What this does not show

- The Vulkan export fix: update r6 of the R4.3 packages built the `amdvirtio2` packages from this recipe (results above). The r9 acceptance run installed them in its template ([install record](../../qa/lend-qa/evidence/live-final-amd2-20261211T0701Z/S01/boot/candidate-boot/install-r9-full/step8.out)), and its cases S03 (radeonsi) and S04 (RADV, with this patch) drew with them on the GPU; that run's [README](../../qa/lend-qa/evidence/live-final-amd2-20261211T0701Z/README.md) has the results. [`rpms-SHA256SUMS.txt`](rpms-SHA256SUMS.txt) still lists the round-3 `amdvirtio1` packages. The scripts in [`verify/`](verify/) now expect `gpuvirtio3` and ran on those packages (above); they never ran on the `amdvirtio2` packages.
- The `amdvirtio1` libraries met a native-context device only in the bare-metal diagnostic runs (DIAGNOSTIC, NOT EVIDENCE): radeonsi drew `render-check`'s image in diag3, and RADV selected the device in diag4 but failed at the swapchain ([records](../../evidence/bare-metal-diagnostics-20261210/README.md)). No acceptance test has used them.
- The RPMs here are unsigned; whether a Qubes template accepts unsigned local RPMs depends on its dnf configuration.
- The round-3 RPMs have the same NEVRs as round 1's, so dnf does not replace round 1's packages where they are already installed: such a template needs `dnf reinstall` of the 13 names, or a fresh install. The round-3 RPMs are not yet signed or in the final repository.
- A later Fedora Mesa (`26.2.8-2.fc44`, `26.2.9-1.fc44`) still replaces these packages on a template update, unless the template holds them with a version lock or `excludepkgs=mesa-*`. The derived release helps only when the rebuild is made from that newer SRPM.

## Reproduce

On the build host, from the guest lane directory `/srv/qubes-lab/runs/lending.QfgOPc8i/guest` (its `mesa/recipe` and `mesa/verify` are this directory's `recipe/` and `verify/`):

```sh
podman build --cpu-period=100000 --cpu-quota=600000 --memory=12g \
    --build-arg BASE=registry.fedoraproject.org/fedora@sha256:fda4ca1ebd3e2a3eee136d17aa711198bb38c33283c23cdba0c5ec55a39a38c1 \
    -t localhost/lending-guest-mesabuild:f44 mesa/recipe
podman run --rm --network=none --cpus 6 --memory 12g --memory-swap 12g \
    -v $PWD/work/mesa/rpmbuild:/root/rpmbuild -v $PWD/mesa/recipe:/recipe:ro \
    localhost/lending-guest-mesabuild:f44 bash /recipe/rpmbuild.sh
work/run-verify-mesa.sh      # receipt.tar.xz: lane/run-verify-mesa.sh here: build-config, install and feature checks
```

The image build downloads Fedora's source package and checks its signature; `rpmbuild.sh` checks it again, runs offline and prints the spec diff. The two first lines are the commands the lane logged. The build log (26 MB, SHA-256 `56ee025af42392f2c1f21459b4e35c19a32da8bf69b9cf1d32f39e97ae8d96e6`) stays on the build host. `receipt.tar.xz: evidence/receipt.tar.xz` holds the round-1 evidence, including a feature check whose first run had harness defects, and the image build logs.

Round 3 rebuilt the SRPM and the RPMs with `r43-vm/r3/run-mesa-r3.sh` and `rpmbuild-r3.sh` in round 1's Fedora 44 build root, `localhost/lending-guest-mesabuild:f44`, with `--network=none --cpus 6 --memory 12g`, unsigned (`../../qa/vk-nonce-present/receipt.tar.xz: HANDOFF.md`, section "m1: the source RPM that built the shipped Mesa RPMs"). `work/r3/run-m1.sh` ran the provenance check before and after. These scripts are in `receipt.tar.xz: r43-vm/r3/` and `receipt.tar.xz: work/r3/`. The round-3 build log (26 MB) is left out like round 1's; `receipt.tar.xz: LEFT-OUT.txt` gives its SHA-256.

Since the Vulkan export fix, `verify/` here differs from the guest lane's `mesa/verify` in 5 lines: `build-config.sh`, `install.sh` and `release-order.sh` expect `amdvirtio2` instead of `amdvirtio1`. Since the Intel backend, `build-config.sh`, `feature-vs-stock.sh`, `install.sh` and `release-order.sh` also check the Intel option or the `gpuvirtio3` release; `release-order.sh` takes the `edit-spec.py` to test as its argument.

## Source pins

| | |
|---|---|
| Source package | Fedora 44 `mesa-26.2.8-1.fc44.src.rpm`, SHA-256 `e9e1232c61a1ffd2e1d20f3742eb8878f7e6e28ba8c4e428f222eb3390164b86`, signature checked against Fedora 44's key (downloaded 2026-12-09) |
| Build image | Fedora 44 `registry.fedoraproject.org/fedora@sha256:fda4ca1ebd3e2a3eee136d17aa711198bb38c33283c23cdba0c5ec55a39a38c1` plus Mesa's build dependencies ([`recipe/Containerfile`](recipe/Containerfile)) |
| Spec commits | `455d9637c16b2680e6f215b1f9dfd93d15a2b568` (0001) and `69647beb56d87c5ce4fa1a23d9e5712a54152214` (0002) on `5ee6a9f0d52a6fd451dbdf48b700fd81ddcb2ea6`, Fedora's spec imported from the SRPM, in the guest lane's `work/mesa-spec`; not pushed |
| RADV patch (Vulkan export fix, round 2) | `0492928ea8f44693f26ccf4e6c17a888a97f3764` on `0d09467d13ffcf8904682e57201520742e904971` (the Mesa 26.2.8 release tarball as one commit) in the vk-export lane's Mesa clone; not pushed |
| The same change on Mesa main | `c68a383c120b585b6fc3b8ad87f0d14547910d10` on Mesa main `3e7dee3e689579830bdcd1d5d530f36881fbe3c7` (read 2026-12-10) |
| Recipe change | `5c75b84e07319daae9289879340c0c8f7ed3e9fa` on `74e48e9a8d2bbd2a22b32005b0154413dc60b122`, this directory's `recipe/` as published, in the vk-export lane's recipe clone (`receipt.tar.xz: vk-export/recipe-lane-log.txt`); not pushed |
