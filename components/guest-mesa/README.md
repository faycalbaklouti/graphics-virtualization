# Guest Mesa with the AMD virtio-GPU native context

**Outcome:** a recipe that rebuilds Fedora 44's own Mesa source package with one meson option added, `-Damdgpu-virtio=true`, the AMD virtio-GPU native-context backend of radeonsi and RADV. Fedora 44 is the release of the Fedora template on the Qubes R4.3.2 ISO. The 13 rebuilt RPMs install over Fedora's Mesa, and their driver libraries contain the backend's code, which Fedora's build lacks. They have **not** run on a virtio GPU, in a qube or on Xen: no frame was drawn with them.

## The change

Two patches to the `mesa.spec` inside Fedora's signed `mesa-26.2.8-1.fc44.src.rpm`, applied by [`recipe/edit-spec.py`](recipe/edit-spec.py) (they are `git format-patch` exports of the same edits, not Fedora dist-git commits):

| Patch | SHA-256 | What it does |
|---|---|---|
| [`0001-Build-with-Damdgpu-virtio-true.patch`](0001-Build-with-Damdgpu-virtio-true.patch) | `33132ee439e9a70dbbf36e38cd2a19767c05420f34606ad935a19e5250aa52df` | adds `-Damdgpu-virtio=true` to `%meson`; every other option stays Fedora's |
| [`0002-Derive-the-release-from-the-source-package-s-autorel.patch`](0002-Derive-the-release-from-the-source-package-s-autorel.patch) | `beec88a497c73ea065b3580976d01294a2576e3c2c4b63295854a8537425f08d` | `Release: %{autorelease}.amdvirtio1`, so a rebuild of Fedora's revision N sorts just above Fedora's own revision N; the changelog entry takes its version from `%{version}-%{release}` |

`%autorelease -e amdvirtio1` was not used: it puts the suffix before the dist tag, and `26.2.8-1.amdvirtio1.fc44` sorts below Fedora's `26.2.8-1.fc44`.

The packages are `26.2.8-1.fc44.amdvirtio1`; [`rpms-SHA256SUMS.txt`](rpms-SHA256SUMS.txt) lists the 13 binary RPMs, the debuginfo RPMs and the SRPM by SHA-256. They are not published here; [r43-vm-packages](../r43-vm-packages/README.md) signs them into a lab repository for the template. The driver libraries:

| Library | GNU build ID | SHA-256 |
|---|---|---|
| `/usr/lib64/libvulkan_radeon.so` | `9f200293e7f25e0f1be6422cc352c701ab859565` | `261c6404f6f91e6f4c058da48d86ff1fdc1915fae47f3d91ddd6cadd7a4710e1` |
| `/usr/lib64/libgallium-26.2.8.so` | `4ce9fbaacf717de5e468f685ccd2a2b831c5504e` | `7893e52b529e801dd5fd044b6d17be6a3d8697d379fd0b91590941ab4593e458` |
| `/usr/lib64/dri/radeonsi_dri.so` | `13486373831f8d8c7c4d75c49f53e347172d6cfc` | `395337d11aac8aa83d674810abd6917d71195f406028420810ba015c8edbb459` |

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

The release-order verdicts are also rows of the guest round-2 matrix in [`qa/vk-nonce-present`](../../qa/vk-nonce-present/README.md), which describes the review of this recipe (finding F6). The SRPM still carries the round-1 spec text (`Release: 1%{?dist}.amdvirtio1`), because the packages were not rebuilt.

## What this does not show

- No virtio GPU, qube or Xen run: the libraries were not loaded against a native-context device.
- The RPMs here are unsigned; whether a Qubes template accepts unsigned local RPMs depends on its dnf configuration.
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

## Source pins

| | |
|---|---|
| Source package | Fedora 44 `mesa-26.2.8-1.fc44.src.rpm`, SHA-256 `e9e1232c61a1ffd2e1d20f3742eb8878f7e6e28ba8c4e428f222eb3390164b86`, signature checked against Fedora 44's key (downloaded 2026-12-09) |
| Build image | Fedora 44 `registry.fedoraproject.org/fedora@sha256:fda4ca1ebd3e2a3eee136d17aa711198bb38c33283c23cdba0c5ec55a39a38c1` plus Mesa's build dependencies ([`recipe/Containerfile`](recipe/Containerfile)) |
| Spec commits | `455d9637c16b2680e6f215b1f9dfd93d15a2b568` (0001) and `69647beb56d87c5ce4fa1a23d9e5712a54152214` (0002) on `5ee6a9f0d52a6fd451dbdf48b700fd81ddcb2ea6`, Fedora's spec imported from the SRPM, in the guest lane's `work/mesa-spec`; not pushed |
