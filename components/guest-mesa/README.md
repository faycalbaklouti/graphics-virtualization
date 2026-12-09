# Guest Mesa with the AMD virtio-GPU native context

**Outcome:** a recipe that rebuilds Fedora 44's own Mesa source package with one meson option added, `-Damdgpu-virtio=true`, the AMD virtio-GPU native-context backend of radeonsi and RADV. Fedora 44 is the release of the Fedora template on the Qubes R4.3.2 ISO. The 13 rebuilt RPMs install over Fedora's Mesa, and their driver libraries contain the backend's code, which Fedora's build lacks. They have **not** run on a virtio GPU, in a qube or on Xen: no frame was drawn with them.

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

## Results

| Check | Result | Evidence |
|---|---|---|
| The template's Fedora release | The R4.3.2 ISO carries one Fedora template, `qubes-template-fedora-44-xfce-4.3.0-202609140233`, and makes it the default | [`evidence/template-release.txt`](evidence/template-release.txt), [`evidence/template-default-rule.txt`](evidence/template-default-rule.txt) |
| Build configuration: Fedora's signed SRPM, the one spec change, the meson options of the actual build, the compiled AMD virtio sources | `amdgpu-virtio : true`; `MESA_BUILD_CONFIG_PASS` | [`evidence/mesa-build-config.txt`](evidence/mesa-build-config.txt), [`evidence/mesa-spec.diff`](evidence/mesa-spec.diff) |
| `dnf install ./*.rpm` in a fresh Fedora 44 container, and over Fedora's own Mesa | `MESA_INSTALL_PASS fresh`, `MESA_INSTALL_PASS upgrade`; no rebuilt libdrm needed | [`evidence/mesa-install-fresh.txt`](evidence/mesa-install-fresh.txt), [`evidence/mesa-install-upgrade.txt`](evidence/mesa-install-upgrade.txt) |
| AMD virtio code in the driver libraries: three string literals that occur only in `src/amd/common/virtio/` | Present in the rebuilt `libvulkan_radeon.so` and `libgallium-26.2.8.so`, 0 occurrences in Fedora's signed build (the negative control); `MESA_FEATURE_VS_STOCK_PASS` | [`evidence/mesa-feature-vs-stock.txt`](evidence/mesa-feature-vs-stock.txt) |
| The delivered files against the manifest | all files match | [`evidence/mesa-sha256sums-check.txt`](evidence/mesa-sha256sums-check.txt) |
| Release order (review finding F6), `rpmdev-vercmp` against Fedora's revisions 1 and a hypothetical 2 | Round 2: `26.2.8-1.fc44.amdvirtio1 > 26.2.8-1.fc44` and `26.2.8-2.fc44.amdvirtio1 > 26.2.8-2.fc44`. Round 1 and the mutant that hardcodes the release again give `26.2.8-1.fc44.amdvirtio1 < 26.2.8-2.fc44` and fail | [`evidence/release-order-r2.txt`](evidence/release-order-r2.txt), [`evidence/release-order-r1.txt`](evidence/release-order-r1.txt), [`evidence/release-order-M6-hardcoded-release.txt`](evidence/release-order-M6-hardcoded-release.txt), [`evidence/mutants/`](evidence/mutants/) |
| Whether patch 0002 changes what was built | Same EVR, and the macro-expanded specs (`rpmspec --parse`) are byte-identical, so the RPMs built in round 1 stand; `SHIPPED_EVR_UNCHANGED` | [`evidence/mesa-shipped-evr.txt`](evidence/mesa-shipped-evr.txt) |
| Source RPM provenance (finding m1 of the round-2 review): which spec built the shipped RPMs | On round 2's export the check fails 25 of its 51 checks: the 13 RPMs and the exported SRPM came from round 1's spec. Round 3 rebuilt the SRPM from round 2's spec and the RPMs from that SRPM, and then all 51 checks pass | [`evidence/r3/m1-provenance-round2.txt`](evidence/r3/m1-provenance-round2.txt), [`evidence/r3/m1-provenance-round3.txt`](evidence/r3/m1-provenance-round3.txt), [`verify/srpm-provenance.sh`](verify/srpm-provenance.sh) |
| The round-3 rebuild against round 1's RPMs | the same names, epochs, versions, releases, architectures and source RPM names. The 24 reported differences are build-ID link names and `debuginfo(build-id)` provides (`MESA_COMPARE_DIFFERENCES=24`). The 24 ELF files are identical once `.gnu_debugdata`, `.note.gnu.build-id` and `.gnu_debuglink` are removed, and the static archive `libspirv_to_dxil.a` differs only by the build directory | [`evidence/r3/mesa-r3-compare.txt`](evidence/r3/mesa-r3-compare.txt), [`evidence/r3/mesa-r3-stripped-compare.txt`](evidence/r3/mesa-r3-stripped-compare.txt), [`evidence/r3/mesa-r3-static-archive.txt`](evidence/r3/mesa-r3-static-archive.txt) |
| The earlier checks on the rebuilt RPMs | `amdgpu-virtio : true`; `MESA_INSTALL_PASS fresh` and `upgrade`; `feature-vs-stock.sh` passes; `SHIPPED_EVR_UNCHANGED`; the 24 delivered files match the manifest | [`evidence/r3/mesa-r3-meson-summary.txt`](evidence/r3/mesa-r3-meson-summary.txt), [`evidence/r3/mesa-install-fresh.txt`](evidence/r3/mesa-install-fresh.txt), `receipt.tar.xz: evidence/r3/mesa-install-upgrade.txt`, [`evidence/r3/mesa-feature-vs-stock.txt`](evidence/r3/mesa-feature-vs-stock.txt), [`evidence/r3/mesa-shipped-evr.txt`](evidence/r3/mesa-shipped-evr.txt), [`evidence/r3/mesa-sha256sums-check.txt`](evidence/r3/mesa-sha256sums-check.txt) |

The release-order verdicts are also rows of the guest round-2 matrix in [`qa/vk-nonce-present`](../../qa/vk-nonce-present/README.md), which describes the review of this recipe (finding F6). Until round 3, the exported SRPM still carried the round-1 spec text (`Release: 1%{?dist}.amdvirtio1`), because the packages had not been rebuilt; round 3 rebuilt the SRPM and the RPMs (above).

## What this does not show

- No virtio GPU, qube or Xen run: the libraries were not loaded against a native-context device.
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
work/run-verify-mesa.sh      # lane/run-verify-mesa.sh here: build-config, install and feature checks
```

The image build downloads Fedora's source package and checks its signature; `rpmbuild.sh` checks it again, runs offline and prints the spec diff. The two first lines are the commands the lane logged. The build log (26 MB, SHA-256 `56ee025af42392f2c1f21459b4e35c19a32da8bf69b9cf1d32f39e97ae8d96e6`) stays on the build host. [`evidence/receipt.tar.xz`](evidence/receipt.tar.xz) holds the round-1 evidence, including a feature check whose first run had harness defects, and the image build logs.

Round 3 rebuilt the SRPM and the RPMs with `r43-vm/r3/run-mesa-r3.sh` and `rpmbuild-r3.sh` in round 1's Fedora 44 build root, `localhost/lending-guest-mesabuild:f44`, with `--network=none --cpus 6 --memory 12g`, unsigned (`../../qa/vk-nonce-present/receipt.tar.xz: HANDOFF.md`, section "m1: the source RPM that built the shipped Mesa RPMs"). `work/r3/run-m1.sh` ran the provenance check before and after. These scripts are in `receipt.tar.xz: r43-vm/r3/` and `receipt.tar.xz: work/r3/`. The round-3 build log (26 MB) is left out like round 1's; `receipt.tar.xz: LEFT-OUT.txt` gives its SHA-256.

## Source pins

| | |
|---|---|
| Source package | Fedora 44 `mesa-26.2.8-1.fc44.src.rpm`, SHA-256 `e9e1232c61a1ffd2e1d20f3742eb8878f7e6e28ba8c4e428f222eb3390164b86`, signature checked against Fedora 44's key (downloaded 2026-12-09) |
| Build image | Fedora 44 `registry.fedoraproject.org/fedora@sha256:fda4ca1ebd3e2a3eee136d17aa711198bb38c33283c23cdba0c5ec55a39a38c1` plus Mesa's build dependencies ([`recipe/Containerfile`](recipe/Containerfile)) |
| Spec commits | `455d9637c16b2680e6f215b1f9dfd93d15a2b568` (0001) and `69647beb56d87c5ce4fa1a23d9e5712a54152214` (0002) on `5ee6a9f0d52a6fd451dbdf48b700fd81ddcb2ea6`, Fedora's spec imported from the SRPM, in the guest lane's `work/mesa-spec`; not pushed |
