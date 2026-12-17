# Independent Adversarial Review Record — Testing Clean-Install ISO and Custom RPM Repository

## Round 1 (2026-12-17, on commit `91f96f5` / `1.0-3` & `1.0-4`)

- Reviewer model: Gemini 4 Neon (`gemini-neon`, independent model family from writer Claude Opus 5.5)
- Verdict: `REJECT` (0 BLOCKER, 4 HIGH, 4 MEDIUM, 4 LOW)

### Findings and fixes applied for v5 (`1.0-5` / `1.0-6` / `vm-repo-1.0-3` / ISO `f465cbd9...`)

1. HIGH #1 — `[virtgpu-lab-agent-deps]` had `enabled=1` and `repo_gpgcheck=0` across four Radicle HTTP seeds, with understated risk in docs.
   Fix: Set `enabled=0` and `skip_if_unavailable=1` on `[virtgpu-lab-agent-deps]` in `virtgpu-lab-vm.repo` (`qubes-virtgpu-lab-vm-repo-1.0-3` and `qubes-virtgpu-lab-repo-1.0-5`/`1.0-6`), enable it only when `--with-wayland` is explicitly passed to `qubes-virtgpu-setup-template`, verified live (`enabled=0` in `template-v5-upgrade-and-fresh.txt`), and documented the full Fedora-44-key rollback/metadata boundary in `docs/testing-iso-and-rpm-repo.md`, `README.md`, `evidence/testing-iso-r10.1-20261217/README.md`, and `RELEASE-NOTES.md`.
2. HIGH #2 — Unsubstantiated `rpm -V` claims and `876 packages` / `REPACK_DNF5_GATE_V3=PASS` cited to `PRIVACY-SCAN.txt` where they were not logged.
   Fix: Logged `rpm -V qubes-virtgpu-lab-repo` explicitly in `dom0-v5-upgrade-and-radicle.txt` (`RPM_VERIFY_GITHUB_OK=0`, `RPM_VERIFY_RADICLE_OK=0`) and `rpm -V --nomtime qubes-virtgpu-lab-vm-repo` in `template-v5-upgrade-and-fresh.txt` (`VM_REPO_CONTENT_VERIFY_OK=0`), and saved Section 1's offline `dnf5` resolution output verbatim into `repack-dnf5-gate-v5.txt` (`876 packages`, `REPACK_DNF5_GATE_V5=PASS`), cited directly from `evidence/testing-iso-r10.1-20261217/README.md`.
3. HIGH #3 — `qubes-virtgpu-setup-template` lacked a Fedora 44 `/etc/os-release` check before `dnf -y --allowerasing` and lacked `--filter-escape-chars --no-color-output` and `--` on `qvm-run`.
   Fix: Added mandatory Fedora 44 check (`. /etc/os-release && [ "${ID:-}" = fedora ] && [ "${VERSION_ID:-}" = 44 ]`) before writing any file into `$TPL`, added `--filter-escape-chars --no-color-output -- "$TPL"` on all `qvm-run` calls and `--` on `qvm-check`/`qvm-prefs`, required non-empty ASCII-letter start for `$TPL`, and verified negative controls (`NEG_EMPTY_REFUSED=OK`, `NEG_BOGUS_REFUSED=OK`, `NEG_APPVM_REFUSED=OK`) and fresh `fedora-44-gpu-v5` setup live.
4. HIGH #4 — `qubes-virtgpu-lab-repo.spec` gated `UPDATE-CHANNEL.txt` on `== "4"`, left `%{rel}` undefined, shipped a non-disableable static symlink with unowned `/var/lib/qubes-virtgpu-lab`, and Section 5 rollback omitted `gpg-pubkey-30e4355c`.
   Fix: Added `%{!?rel:%global rel 6}`, changed guard to `%if 0%{?rel} >= 6`, replaced static wants symlink with `/usr/lib/systemd/system-preset/80-qubes-virtgpu-lab-repo.preset` + `%post`/`%preun` scriptlets, owned `%dir /var/lib/qubes-virtgpu-lab` + `%ghost /var/lib/qubes-virtgpu-lab/.keys-imported`, replaced `bash -c` wrapper with `StateDirectory=qubes-virtgpu-lab` + direct `ExecStart=` lines, and added `sudo rpm -e gpg-pubkey-f4520614 gpg-pubkey-30e4355c` and `sudo rm -rf /var/lib/qubes-virtgpu-lab` to `docs/testing-iso-and-rpm-repo.md` Section 5.
5. MEDIUM #5 — `priority=10` pinning against official Qubes security updates and `skip_if_unavailable=0` outage behavior undocumented.
   Fix: Added explicit pinning and outage warning (with `--disablerepo=virtgpu-lab` override) to `docs/testing-iso-and-rpm-repo.md` Section 3.
6. MEDIUM #6 — Corrupted `Xen 4.19.6.6` string and wrong `mesa-dri-drivers` size (`20.6 MB` vs logged `13.9 MiB`, mixed MB/MiB).
   Fix: Fixed to `Xen 4.19.6` (`xen-hypervisor-4.19.6-7.virtgpulab3.fc41`) and measured exact byte sizes in `PRIVACY-SCAN.txt` (`qubes-virtgpu-vm-kernel` 140.4 MiB, `kernel-latest-modules` 94.1 MiB, `mesa-vulkan-drivers` 27.8 MiB, `mesa-dri-drivers` 13.9 MiB).
7. MEDIUM #7 — `repack-v3-final.sh` had hardcoded `=0` counts, line-level `QUBES_OEM` filter, missing `set default="1"` and BIOS `grub.cfg` parity checks, and narrower `PAT`.
   Fix: Replaced with `repack-v5-final.sh`: token-by-token `grep -oE 'inst\.ks=[^[:space:]]+' | grep -vx 'inst\.ks=hd:LABEL=QUBES_OEM'` with computed `NON_OEM_KICKSTART_COUNT`, computed `ISO_BAD_PATHS_COUNT`, `set default="1"` and identical menuentry verification across both UEFI and BIOS, extended `PAT`, and qualified stock `QUBES_OEM` behavior in `docs/testing-iso-and-rpm-repo.md`.
8. MEDIUM #8 — Untested paths omitted in `docs/testing-iso-and-rpm-repo.md` and `RELEASE-NOTES.md`.
   Fix: Live-verified legacy BIOS boot (`screens/bios-grub-v5.png`) alongside raw UEFI USB-disk boot (`screens/uefi-usb-grub-v5.png`), and explicitly disclosed `a9d237e5` vs `f465cbd9`, untested `--with-wayland`, and untested secondary Radicle seeds in all docs.
9. LOW #9, #10, #12 — Stale `%changelog`, missing `ExclusiveArch: x86_64`, GRUB entry 4 label, and `56` RPM breakdown.
   Fix: Updated `%changelog` in both repo specs, added `ExclusiveArch: x86_64` to `qubes-virtgpu-test-tools.spec`, updated GRUB entry 4 label in both UEFI and BIOS (`screens/uefi-usb-grub-v5.png`, `screens/bios-grub-v5.png`), and clarified `56 signed RPMs (49 lab-signed + 7 Fedora-44-signed dependencies)`.
10. LOW #11 — Pre-existing build-path and host-alias strings in unrelated older `docs/` files left untouched (out of scope for this ISO/repo release; zero leaks in all r10.1 testing-ISO files and screenshots).

## Round 2 (2026-12-17, on finalized v5 tree / `1.0-5` & `1.0-6` / `vm-repo-1.0-3` / ISO `f465cbd9...`)

- Reviewer model: Gemini 4 Neon (`gemini-neon`, independent model family from writer Claude Opus 5.5)
- Verdict: `PASS-WITH-FINDINGS` (0 BLOCKER, 0 HIGH, 5 MEDIUM, 2 LOW)
- All 12 Round 1 findings verified resolved except one doc count regression (Finding 3 below); live published `qubes-virtgpu-rpm` `b6750073` repodata/RPMs and all 4 PNG screenshots verified directly.

### Round 2 findings and resolutions

1. MEDIUM #1 — Nonexistent AMD video package names (`qubes-video-dom0`, `qubes-video-policy`) in `docs/testing-iso-and-rpm-repo.md`.
   Fix: Replaced with the real published RPM names `qubes-video-host` and `qubes-video-va-radeonsi`.
2. MEDIUM #2 — Download list for `sha256sum -c SHA256SUMS.parts` omitted key/fingerprint files in `RELEASE-NOTES.md` and `docs/testing-iso-and-rpm-repo.md`.
   Fix: Updated both download instructions to list all nine files checked by `SHA256SUMS.parts` (`part.00`-`part.05`, `.iso.sha256`, `RPM-GPG-KEY-virtgpu-lab`, and `RPM-GPG-KEY-virtgpu-lab.fingerprint`).
3. MEDIUM #3 — `evidence/testing-iso-r10.1-20261217/README.md` listed 49 instead of 35 lab-signed `r10-rc5` dom0 RPMs baked into the ISO.
   Fix: Corrected to "bakes the 35 lab-signed `r10-rc5` dom0 RPMs + `qubes-virtgpu-lab-repo-1.0-5.fc41`".
4. MEDIUM #4 — Shipped `/usr/share/qubes-virtgpu-lab/README.txt` and `qubes-virtgpu-rpm/README.md` still show the older `--setopt` Radicle command and `1.0-1`/`1.0-2` versions.
   Disposition: Accepted for `r10.1` without re-spinning the verified `f465cbd9...` ISO; noted explicitly in `docs/testing-iso-and-rpm-repo.md` Section 3 (to be refreshed on the next package release).
5. MEDIUM #5 — Re-running `qubes-virtgpu-setup-template` on an already-configured template overwrites `virtgpu-lab-vm.repo` without upgrading an older `qubes-virtgpu-lab-vm-repo` RPM, and `--with-wayland` enables `virtgpu-lab-agent-deps` across the helper's `dnf install --allowerasing` transaction.
   Disposition: Accepted for `r10.1` without re-spinning `f465cbd9...`; documented explicitly in `docs/testing-iso-and-rpm-repo.md` Section 4 (run helper once on a freshly cloned template, use `sudo dnf upgrade` for future updates, and install `qubes-gui-agent-wayland` via `dnf` after setup on online templates).
6. LOW #6 — `radicle-httpd` ~10 MiB `/raw/` list mentioned 4 of the 11 RPMs >10 MiB.
   Fix: Updated `docs/testing-iso-and-rpm-repo.md` and `evidence/testing-iso-r10.1-20261217/README.md` to state 11 of 59 RPMs exceed 10 MiB (adding `xen-hypervisor` 34.7 MiB and `kernel-latest` 15.6 MiB alongside the 4 previously listed).
7. LOW #7 — Premature Round 2 claim in `RELEASE-NOTES.md`, two untested-path clauses (`1.0-5` preset unit first-boot execution and non-Fedora-44 `TemplateVM` negative control), unlogged commit hash attribution on `live-https-dnf5-matrix.txt`, and literal privacy-regex words in Round 1 LOW #11 summary.
   Fix: All four applied across `RELEASE-NOTES.md`, `docs/testing-iso-and-rpm-repo.md`, `evidence/testing-iso-r10.1-20261217/README.md`, and `REVIEW.md`.
