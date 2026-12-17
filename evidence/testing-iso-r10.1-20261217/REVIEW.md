# Independent Adversarial Review Record — Testing Clean-Install ISO and Custom RPM Repository

- Date: 2026-12-17
- Reviewer model: Gemini 4 Neon (`gemini-neon`, independent model family from writer Claude Opus 5.5)
- Verdict: `PASS-WITH-FINDINGS` (zero code, signing, or ISO security blockers)
- Scope reviewed: RPM spec files (`qubes-virtgpu-lab-repo.spec`, `qubes-virtgpu-lab-vm-repo.spec`, `qubes-virtgpu-test-tools.spec`), `.repo` definitions (`virtgpu-lab.repo`, `virtgpu-lab-vm.repo`), `/usr/bin/qubes-virtgpu-setup-template`, `qubes-virtgpu-lab-key-import.service`, ISO repack script, `PRIVACY-SCAN.txt`, `SHA256SUMS.parts`, live verification logs, `docs/testing-iso-and-rpm-repo.md`, `evidence/testing-iso-r10.1-20261217/README.md`, `RELEASE-NOTES.md`, and `README.md`.

## Summary of findings and resolutions

1. HIGH — `[virtgpu-lab-agent-deps]` sets `repo_gpgcheck=0` with `RPM-GPG-KEY-fedora-44-primary`, which was omitted from the top-level summary docs.
   Resolution: Explicitly documented `gpgcheck=1` (`RPM-GPG-KEY-fedora-44-primary`) and `repo_gpgcheck=0` (and its metadata freeze/mix-and-match boundary) in `docs/testing-iso-and-rpm-repo.md`, `evidence/testing-iso-r10.1-20261217/README.md`, and `RELEASE-NOTES.md`, distinguishing it from the two lab-signed channels (`dom0-fc41`, `vm-fc44`) where both `gpgcheck=1` and `repo_gpgcheck=1` are enforced.
2. HIGH — `clean-install-github-upgrade.txt` ends with `rc=1` because the harness ran `cat /etc/qubes/virtgpu-lab/UPDATE-CHANNEL.txt` instead of `/usr/share/qubes-virtgpu-lab/UPDATE-CHANNEL.txt` after the `1.0-1 -> 1.0-2` upgrade transaction itself succeeded.
   Resolution: Documented this explicitly in `evidence/testing-iso-r10.1-20261217/README.md` alongside the follow-up `radicle-and-template-helper.txt` run that verified `/usr/share/qubes-virtgpu-lab/UPDATE-CHANNEL.txt`, `rpm -V`, and the `1.0-2 -> 1.0-4` upgrade with exit code `0`.
3. MEDIUM — `live-https-dnf5-matrix.txt` tested the earlier `78e6a488` / `1a095754` (`1.0-2` / `vm-repo-1.0-1`) revision while the source pins table listed `01c290ce` / `cff069b8` (`1.0-4` / `vm-repo-1.0-2`).
   Resolution: Re-ran full GitHub-free Radicle `git clone` (`85/85` `SHA256SUMS` OK on `cff069b8`), GitHub HEAD check (`01c290ce`), and live HTTPS dead-mirror failover to `iris.radicle.network` for `qubes-virtgpu-lab-repo-1.0-4.fc41.noarch.rpm` (`gpgcheck=1`, `repo_gpgcheck=1`), recorded in `live-https-and-radicle-clone-v3.txt`, and explicitly scoped `live-https-dnf5-matrix.txt` to the earlier revision.
4. MEDIUM — `qubes-virtgpu-setup-template` does not accept `--` before `TEMPLATE_NAME` and leaves the template running until the user runs `qvm-shutdown --wait`. Confirmed no command injection (`$TPL` validated against `[A-Za-z0-9._-]+`, leading `-` rejected, `$PKGS`/`$MESA_PKGS` hardcoded constants, class restricted to `TemplateVM`/`StandaloneVM`, zero default `virtio-gpu` opt-in).
   Resolution: Accepted as-is for `r10.1`; `docs/testing-iso-and-rpm-repo.md` includes `qvm-shutdown --wait fedora-44-gpu`.
5. MEDIUM — Note fail-closed behavior of `qubes-virtgpu-lab-key-import.service` marker `/var/lib/qubes-virtgpu-lab/.keys-imported` against silent future key rotation.
   Resolution: Documented in `docs/testing-iso-and-rpm-repo.md`.
6. LOW — Explain why GitHub (`01c290ce`) and Radicle (`cff069b8`) commit hashes differ (Git LFS pointer on the 140.4 MB kernel RPM vs plain Git blob).
   Resolution: Documented in `docs/testing-iso-and-rpm-repo.md`, `evidence/testing-iso-r10.1-20261217/README.md`, and `RELEASE-NOTES.md`.
7. LOW — Note optional AMD video decode RPMs are also present in the ISO `Packages/` directory and point to AMD video setup evidence.
   Resolution: Updated `docs/testing-iso-and-rpm-repo.md`.

## Security and privacy checks verified

- No command injection or unintended privilege escalation in `qubes-virtgpu-setup-template` or `qubes-virtgpu-lab-key-import.service`.
- Interactive Anaconda default boot entry verified (`0` non-OEM kickstarts); `0` diffs across ISO `/EFI/BOOT`, `/images/efiboot.img`, and GPT partition 2 ESP; `4/4` custom RPMs `digests signatures OK`; `0` private identifiers, credentials, AWS IDs, or lab host names across published files.
