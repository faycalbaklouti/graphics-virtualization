# Qubes OS R4.3.2 virtio-GPU Testing Clean-Install ISO (`virtgpu-test-r10.1-iso`)

This prerelease provides a clean-install Qubes OS R4.3.2 testing ISO preconfigured with the signed virtio-GPU dom0 packages and a GPG-signed custom RPM repository hosted on GitHub and Radicle for testing updates.

Use this ISO on dedicated test machines only. It replaces dom0's Xen, kernel, libvirt, and `qubes-core-dom0` with builds signed by this project's lab keys. The ISO boots the standard interactive Qubes OS Anaconda installer by default (`set default="1"` in both UEFI and BIOS), contains no embedded kickstart auto-wipe, SSH keys, or lab accounts (stock Qubes' optional `QUBES_OEM` entry triggers only if a separate `QUBES_OEM`-labeled volume is attached), and leaves virtio-GPU disabled on every qube until explicitly opted in.

## Checksums and split ISO reassembly

Because GitHub Releases caps single assets at 2 GiB, the 8.3 GiB ISO is split into six parts (`part.00` through `part.05`, each at most 1.5 GiB). Download all nine files listed in `SHA256SUMS.parts` (`part.00` through `part.05`, `Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso.sha256`, `RPM-GPG-KEY-virtgpu-lab`, and `RPM-GPG-KEY-virtgpu-lab.fingerprint`) plus `SHA256SUMS.parts` itself, then verify and reassemble:

```sh
sha256sum -c SHA256SUMS.parts
cat Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso.part.* > Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso
sha256sum -c Qubes-R4.3.2-virtgpu-r10.1-testing-x86_64.iso.sha256
```

Final reassembled ISO SHA-256: `f465cbd9f7d85bc8899643cf68f3b919365598a12fc126e6599c324be9cf4e38` (`checkisomd5: PASS`).

## Custom RPM repository mirrors

- GitHub: `https://github.com/faycalbaklouti/qubes-virtgpu-rpm` (`b67500739476f4032e6ed0231215e4ed6724f9ce`; Git LFS only for the 140.4 MiB `qubes-virtgpu-vm-kernel` RPM)
- Radicle: `rad:z2oKbtLCdwgWpZMHynqjsjGujsjj9` (`89ef84b9d2ca63e2f1e54dd85e9043c078202064`, plain Git blobs without LFS, announced to public seeds including `iris.radicle.network`)
- Combined public GPG keyring (`RPM-GPG-KEY-virtgpu-lab`, SHA-256 `cda36e425a9db9762ef5fe683741cdec5f900ffef950db561d7466c253079121`):
  - `7406 F760 8848 0BD9 E8FA  7D24 BFE7 78D7 F452 0614` (`r9`/`r10-rc5` lab packages)
  - `DCC9 B959 0A63 C23A A334  D414 D7C2 2BBA 30E4 355C` (`qubes-virtgpu-lab-repo` updates and signed `repomd.xml.asc`)
- Both enabled channels (`dom0-fc41` and `vm-fc44`) enforce `gpgcheck=1`, `repo_gpgcheck=1`, and `priority=10`. The `fedora-fc44-agent-deps` channel carries 7 unmodified stock Fedora 44 RPMs with `enabled=0` by default (opt-in via `--with-wayland`), `gpgcheck=1` (`RPM-GPG-KEY-fedora-44-primary`), and `repo_gpgcheck=0`.

## Quick start after clean install

1. Test signed dom0 updates (upgrades `qubes-virtgpu-lab-repo` from `1.0-5` baked in the ISO to `1.0-6` from GitHub/Radicle):

```sh
sudo qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab --action=upgrade
```

2. Configure a cloned Fedora 44 GPU template from the live repository:

```sh
qvm-clone fedora-44-xfce fedora-44-gpu
qubes-virtgpu-setup-template -- fedora-44-gpu
qvm-shutdown --wait fedora-44-gpu
```

Full instructions, `priority=10`/`skip_if_unavailable=0` trade-offs, Radicle-only update steps (including the `radicle-httpd` ~10 MiB `/raw/` limit and full Radicle `git clone` path), and full rollback steps (including removing both lab GPG keys) are attached in `HOWTO-ISO-AND-UPDATES.md` and tracked in `docs/testing-iso-and-rpm-repo.md`.

## Verification summary and scope

- Nested UEFI KVM clean install (on earlier revision `a9d237e5` carrying `1.0-1`, upgraded live through `1.0-2 -> 1.0-4 -> 1.0-6`), graphical Qubes OS Initial Setup, first-boot automatic GPG key import (`f4520614` and `30e4355c`), live `qubes-dom0-update` from GitHub (`1.0-6`, `RPM_VERIFY_GITHUB_OK=0`) and Radicle (`iris.radicle.network`, `1.0-6`, `RPM_VERIFY_RADICLE_OK=0`), live Fedora 44 template upgrade (`1.0-2 -> 1.0-3`), fresh clean-clone `qubes-virtgpu-setup-template -- fedora-44-gpu-v5` (`qubes-virtgpu-lab-vm-repo-1.0-3`, `qubes-virtgpu-test-tools-10.1-1`, `mesa-vulkan-drivers-26.2.8-1.fc44.gpuvirtio4`, `enabled=0` on `virtgpu-lab-agent-deps`, `VM_REPO_CONTENT_VERIFY_OK=0`), full GitHub-free Radicle `git clone` (`85/85` `SHA256SUMS` OK on `89ef84b9`), and zero default GPU opt-in all passed.
- Final ISO (`f465cbd9...`) passed offline `dnf5` resolution (`876` packages with `qubes-virtgpu-lab-repo-1.0-5` in `repack-dnf5-gate-v5.txt`), `checkisomd5`, byte-exact UEFI + BIOS + GPT partition 2 ESP parity, both raw UEFI USB-disk boot and legacy BIOS boot checks, 6-part reassembly verification, `PRIVACY-SCAN.txt` (`0` findings), and two rounds of independent adversarial review (Round 1 `REJECT` resolved in v5; Round 2 `PASS-WITH-FINDINGS` with 0 blockers and 0 HIGH findings, doc/disclosure items applied, `REVIEW.md`).
- Not directly exercised live: a second 10-minute Anaconda clean install on `f465cbd9...` (including live first-boot execution of the rewritten `1.0-5` preset-based key-import unit), a non-Fedora-44 `TemplateVM` negative control against `qubes-virtgpu-setup-template`, `qubes-virtgpu-setup-template --with-wayland`, and the three secondary Radicle seeds (`seed.cielago.xyz`, `radicle.jarg.io`, `radicle.jobby.work`).
- Hardware GPU acceleration and memory lending (`S01`-`S12`, Wayland, media-engine blocking, AMD video decode) were proven separately on bare-metal AMD, Intel Gen9.5, and NVIDIA Tesla T4 hardware using the exact same byte-identical 56 signed RPMs from `r10-rc5`; this testing ISO itself has not been booted on bare-metal GPU hardware.
- Evidence and full logs: `evidence/testing-iso-r10.1-20261217/README.md`.

Written with AI assistance: Claude Opus 5.5 built the packages, ISO repack, live tests, and release text, and Gemini 4 Neon performed the independent adversarial reviews (`evidence/testing-iso-r10.1-20261217/REVIEW.md`); all hashes, signatures, and test traces were verified against live runs.
