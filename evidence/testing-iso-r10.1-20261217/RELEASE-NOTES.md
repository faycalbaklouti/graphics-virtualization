# Qubes OS R4.3.2 virtio-GPU Testing Clean-Install ISO (`virtgpu-test-r10.1-iso`)

This prerelease provides a clean-install Qubes OS R4.3.2 testing ISO preconfigured with the signed virtio-GPU dom0 packages and a GPG-signed custom RPM repository hosted on GitHub and Radicle for testing updates.

Use this ISO on dedicated test machines only. It replaces dom0's Xen, kernel, libvirt, and `qubes-core-dom0` with builds signed by this project's lab keys. The ISO boots the standard interactive Qubes OS Anaconda installer by default, contains no kickstart auto-wipe, SSH keys, or lab accounts, and leaves virtio-GPU disabled on every qube until explicitly opted in.

## Checksums and split ISO reassembly

Because GitHub Releases caps single assets at 2 GiB, the 8.3 GiB ISO is split into six parts (`part.00` through `part.05`, each at most 1.5 GiB). Download all six parts plus `SHA256SUMS.parts` and `Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso.sha256`, then verify and reassemble:

```sh
sha256sum -c SHA256SUMS.parts
cat Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso.part.* > Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso
sha256sum -c Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso.sha256
```

Final reassembled ISO SHA-256: `60115914f3d1db06ee93e256b8ebcca2529ee95ec2c94837faae4199b01b3df2` (`checkisomd5: PASS`).

## Custom RPM repository mirrors

- GitHub: `https://github.com/faycalbaklouti/qubes-virtgpu-rpm` (`01c290ce8c7e62a45e7469c53646117d5199bca1`; Git LFS only for the 140.4 MB `qubes-virtgpu-vm-kernel` RPM)
- Radicle: `rad:z2oKbtLCdwgWpZMHynqjsjGujsjj9` (`cff069b8989237ae11434bdfb1749e7b04f0ffc2`, plain Git blobs without LFS, announced to 13 public seeds including `iris.radicle.network`)
- Combined public GPG keyring (`RPM-GPG-KEY-virtgpu-lab`, SHA-256 `cda36e425a9db9762ef5fe683741cdec5f900ffef950db561d7466c253079121`):
  - `7406 F760 8848 0BD9 E8FA  7D24 BFE7 78D7 F452 0614` (`r9`/`r10-rc5` lab packages)
  - `DCC9 B959 0A63 C23A A334  D414 D7C2 2BBA 30E4 355C` (`qubes-virtgpu-lab-repo` updates and signed `repomd.xml.asc`)
- Both lab-signed channels (`dom0-fc41` and `vm-fc44`) enforce `gpgcheck=1` and `repo_gpgcheck=1`. The `fedora-fc44-agent-deps` channel carries 7 unmodified stock Fedora 44 RPMs with `gpgcheck=1` (`RPM-GPG-KEY-fedora-44-primary`) and `repo_gpgcheck=0`.

## Quick start after clean install

1. Test signed dom0 updates (upgrades `qubes-virtgpu-lab-repo` from `1.0-3` baked in the ISO to `1.0-4` from GitHub/Radicle):

```sh
sudo qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab --action=upgrade
```

2. Configure a cloned Fedora 44 GPU template from the live repository:

```sh
qvm-clone fedora-44-xfce fedora-44-gpu
qubes-virtgpu-setup-template fedora-44-gpu
```

Full instructions, Radicle-only update instructions (including the `radicle-httpd` ~10 MiB `/raw/` limit and full Radicle `git clone` path), and rollback steps are attached in `HOWTO-ISO-AND-UPDATES.md` and tracked in `docs/testing-iso-and-rpm-repo.md`.

## Verification summary and scope

- Nested UEFI KVM clean install, graphical Qubes OS Initial Setup, first-boot automatic GPG key import (`f4520614` and `30e4355c`), live `qubes-dom0-update` from GitHub (`1.0-1 -> 1.0-2 -> 1.0-4`) and Radicle (`iris.radicle.network`, `1.0-4` reinstall with `gpgcheck=1` and `repo_gpgcheck=1`), live `qubes-virtgpu-setup-template fedora-44-gpu` (`qubes-virtgpu-lab-vm-repo-1.0-2`, `qubes-virtgpu-test-tools-10.1-1`, `mesa-vulkan-drivers-26.2.8-1.fc44.gpuvirtio4`), full GitHub-free Radicle `git clone` (`85/85` `SHA256SUMS` OK on `cff069b8`), and zero default GPU opt-in all passed.
- Final ISO (`60115914...`) passed offline `dnf5` resolution (`876` packages with `qubes-virtgpu-lab-repo-1.0-3`), `checkisomd5`, byte-exact GPT partition 2 ESP parity, raw UEFI USB-disk boot check, 6-part reassembly verification, `PRIVACY-SCAN.txt` (`0` findings), and an independent adversarial review (`REVIEW.md`).
- Hardware GPU acceleration and memory lending (`S01`-`S12`, Wayland, media-engine blocking, AMD video decode) were proven separately on bare-metal AMD, Intel Gen9.5, and NVIDIA Tesla T4 hardware using the exact same byte-identical 56 signed `r10-rc5` RPMs; this testing ISO itself has not been booted on bare-metal GPU hardware.
- Evidence and full logs: `evidence/testing-iso-r10.1-20261217/README.md`.

Written with AI assistance: Claude Opus 5.5 built the packages, ISO repack, live tests, and release text, and Gemini 4 Neon performed the independent adversarial review (`evidence/testing-iso-r10.1-20261217/REVIEW.md`); all hashes, signatures, and test traces were verified against live runs.
