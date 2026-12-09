# Build environment of the pkg lane

This directory rebuilds the stock Qubes R4.3 dom0 packages that the memory-lending work will patch, and signs them into a local dnf repository for dom0.

## Choice: builderv2's scripts with rpmbuild, not builderv2's podman executor

Each component's spec files are rendered, and `rpmbuild` builds them in a Fedora 41 container. The tag and source checks, the spec rendering and the signing commands are qubes-builderv2's own code. They run from `qubes-builderv2/` (commit `12fc331b832e7384ceeba902a2af6978464857cc` of 2026-12-01, mounted read-only).

builderv2's podman executor was not used, for two reasons:

- It creates every container with `privileged=True` and with no CPU or memory limit (`qubesbuilder/executors/container.py`, the `client.containers.create(...)` call). This build host is shared, so every container here must run with `--cpus 6 --memory 12g`.
- With a container executor, builderv2 runs mock with `--isolation=simple`, and its own log message says the build "has full network access" (`qubesbuilder/plugins/build_rpm/__init__.py`). Here the source RPM and binary RPM steps run with `--network=none`.

## What comes from builderv2

| Step | builderv2 code | Lane script |
|---|---|---|
| Tag check. The component tag must carry a good signature from `0064428F455451B3EBE78A7F063938BA42CFA724`, the maintainer key that builderv2's `example-configs/qubes-os-r4.3.yml` trusts. | `plugins/fetch/scripts/get-and-verify-source.py` (`verify_git_obj`) | `bin/verify-tag.py` |
| Sources. Each source is downloaded and checked exactly as the component's `.qubesbuilder` says: detached signature, checksum file or signed git tag. | `plugins/fetch/scripts/download-file`, `verify-file`, `get-and-verify-source.py`, `create-archive` | `bin/fetch-in-container.sh` |
| Spec rendering and source RPMs | `plugins/source_rpm/scripts/generate-spec`, `query-spec` | `bin/srpm-in-container.sh` |
| rpm macros of the mock configuration | `plugins/chroot_rpm/mock/fedora.cfg` | `rpmmacros` |
| RPM signing (`rpmsign --digest-algo=sha256 --rpmv3 --addsign`) | `plugins/sign_rpm/scripts/sign-rpm` | `bin/publish-repo.sh` |
| Repository metadata and its detached signature | the `createrepo_c` and `gpg --detach-sign --armor` commands of `plugins/publish_rpm` | `bin/publish-repo.sh` |

Source checks per component (logs: `../evidence/build-logs/<component>-fetch.log`):

| Component | Tag (signed by the maintainer key) | Sources | How they were checked |
|---|---|---|---|
| qubes-vmm-xen | `v4.19.6-7` | xen.git tag `RELEASE-4.19.6` | signed git tag, key `xen.org-key.asc` |
| qubes-linux-kernel | `v7.3.7-1-latest` | `linux-7.3.7.tar` and 3 submodules | `linux-7.3.7.tar.sign` with the kernel.org keys; submodules at the commits the signed tag pins |
| qubes-core-libvirt | `v10.5.0-3` | `libvirt-10.5.0.tar.xz`, `libvirt-python-10.5.0.tar.gz` | `.asc` signatures with the Red Hat keys listed in `.qubesbuilder` |
| qubes-core-admin | `v4.3.53` | none: an archive of the tagged tree | tag signature only |

qubes-core-admin is `v4.3.53`, the current R4.3 release (qubes-core-dom0 4.3.53-1 in both `current` and `current-testing`). The R4.3.2 ISO installs 4.3.51, which the first dom0 update replaces.

## Build root

- Image `localhost/lending-pkg-rpmbuild` (ID `1f8f6a26c8c4`) is built from `Containerfile`. It is Fedora 41 by digest `893f7eef...`, the Qubes R4.3 dom0 release, with `@buildsys-build` without weak dependencies as in builderv2's mock configuration, plus the tools the scripts call. Its package list is in `../evidence/builder-image-rpm-qa.txt`.
- Build dependencies come from three places:
  - Fedora 41;
  - the signed Qubes R4.3 dom0 `current` and `current-testing` repositories (`repos/qubes-r4.3-dom0.repo`, with gpgcheck and repo_gpgcheck on; the key is checked in `../evidence/qubes-r43-key.txt`);
  - this lane's earlier builds (`repos/builder-local.repo`, like builderv2's builder-local).
- The dependencies are installed once per spec and committed as `localhost/lending-pkg-builddeps-<spec>`. Each build root's package list is in `../rpms/<component>/<spec>/buildroot-rpm-qa.txt`.
- `rpmbuild --rebuild` runs as the unprivileged user `mockbuild`, with `--network=none --cpus 6 --memory 12g`.
- How this differs from a builderv2 mock build:
  - a fresh container from the committed dependency image replaces mock's chroot;
  - `%_smp_ncpus_max 6` limits parallel jobs;
  - the release tag below.

## Release tag

Every package is built with `--define 'dist .virtgpulab0.fc41'` instead of `.fc41` (`DIST_TAG` in `bin/lib.sh`):

- xen `2001:4.19.6-7.fc41` becomes `2001:4.19.6-7.virtgpulab0.fc41`.
- kernel-latest `1000:7.3.7-1.qubes.fc41` becomes `1000:7.3.7-1.qubes.virtgpulab0.fc41`.

Name, epoch, version and architecture are unchanged. rpm sorts `virtgpulab0` above `fc41`, so dnf prefers the lab build over the stock build of the same version, and `rpm -q` shows which one is installed. The kernel release string is part of the kernel's paths (`/lib/modules/7.3.7-1.qubes.virtgpulab0.fc41.x86_64/`) and of `uname -r`.

## Commands

```
CPUS=6 bin/run-chain.sh NAME COMPONENT...   # per component: clone, fetch, srpm, builddep, rpmbuild
bin/publish-repo.sh OUT_DIR RPM_DIR...      # sign with the lab key, createrepo_c, sign repomd.xml
bin/check-repo.sh                           # verification; results in ../evidence/checks-summary.txt
```

Every step's command line, output and exit status is in `../evidence/build-logs/`, with one line per step in `../evidence/build-steps.txt`. `run-chain.sh` writes `../logs/chain-NAME.rc`.

## Building patched packages (phase 2)

1. Make the build tree in your own lane directory `<dir>`:
   ```
   git clone --shared --no-checkout /srv/qubes-lab/runs/lending.QfgOPc8i/src/<component> <dir>/src/<component>
   git -C <dir>/src/<component> checkout -b lending <tag>
   ```
   Then commit the backports there. The tags are in the table above, and the stock trees are `../src/<component>`.
2. Build with this builder, writing into `<dir>`:
   ```
   LANE_DIR=<dir> DIST_TAG=virtgpulab1.fc41 CPUS=6 /srv/qubes-lab/runs/lending.QfgOPc8i/pkg/builder/bin/run-chain.sh NAME qubes-vmm-xen qubes-linux-kernel qubes-core-libvirt qubes-core-admin
   ```
   - The fetch step verifies the tag signature again, and requires HEAD to descend from the tag.
   - Build xen first: libvirt builds against xen-devel from `<dir>/local-repo`.
   - `virtgpulab1` sorts above the stock rebuilds (`virtgpulab0`).
   - Dependency images are named `localhost/lending-<lane>-builddeps-<spec>`.
3. Sign with the lab key, which never leaves `../keys/`:
   ```
   /srv/qubes-lab/runs/lending.QfgOPc8i/pkg/builder/bin/publish-repo.sh <dir>/repo/dom0-fc41 <dir>/rpms
   ```

The kernel tree is `src/qubes-linux-kernel`. Amendment A22 of the plan needs `CONFIG_XEN_PRIVCMD_LEND` added to that component's kernel configuration.
