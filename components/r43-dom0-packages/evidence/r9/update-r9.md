<!-- Published copy of the r9 rebuild lane's HANDOFF.md section "Update r9" (sha256 faf90bb5a905922d5afa9cd8f632fb95ce1d9a76b3eeb5f71b851d885a757e8a): copy as written; nothing replaced; nothing else is changed. -->
## Update r9

Update r9 is r8 with one package rebuilt: qubes-core-dom0, from qubes-core-admin with core-admin patch 0003 round 2 in its R4.3 version. r8's lab key can no longer sign, because its private part was lost with the old build host. A new lab key signs every lab-built package of r9.

Bundle: `virtgpu-lab-inputs-r9-20261211T045639Z.tar` sha256 `812c670d235cfbaa514f5146cf2dbc18bd4a49a2d0749fe33f14855f4b669a29`

The tar has 490,158,080 bytes and r8's layout: 96 RPMs (`dom0-fc41/` 80, `vm-fc44/` 13, `lab-test/` 1, `fedora-test-tools/` 2), each directory's repodata, the four `.repo` files, `RPM-GPG-KEY-virtgpu-lab` with its `.fingerprint`, and `SHA256SUMS` with 121 entries. It was built on the second build host.

r8's own record is the workstation backup `research-20261209/phase2/r8-lane/handoff-r8.md`, sha256 `68b82bdb822952159e99b3405403d2ba6ffcfaba239af1d11507f4f247db5920`: the section that the r8 lane inserted into the old build host's HANDOFF.md at 2026-12-10 13:57:37Z.

### Packages, r8 to r9

| Package | r8 | r9 |
|---|---|---|
| qubes-core-dom0 | `qubes-core-dom0-4.3.53-1.virtgpulab1.fc41.noarch` | `qubes-core-dom0-4.3.53-1.virtgpulab2.fc41.noarch` |

- qubes-core-dom0 is the only package built from qubes-core-admin, in r8 and in r9. `rpmdev-vercmp` puts r9's above r8's (exit 11).
- The other 95 packages keep r8's NEVRAs. The 93 lab-built ones equal r8's after the signature header: the same bytes from the main header to the end, so the same header and payload digests. Only their signature changed. The 2 `fedora-test-tools` RPMs, `xwd-1.0.8-8.fc41` and `xwininfo-1.1.5-9.fc41`, are r8's files byte for byte, with Fedora 41's signature.
- Inside qubes-core-dom0, code changes only in the two files that 0003 changes, `qubes/ext/virtio_gpu.py` and `qubes/tests/ext_virtio_gpu.py`, and in their 4 compiled modules. 250 other `.pyc` files differ only in their 16-byte header (the source mtime), and `qubesd-query.1.gz` only in the date of its `.TH` line.
- Source: the backport HEAD `a2550f75ee8bbfc262db80cecffc89e7fed22ade` on `v4.3.53`, the swr-default lane's commit exactly (`git am -3` of the R4.3 0003, sha256 `d48bcedf5e27038c86c95968d6a62d0c481cf8dfbe0ea6c247c7fa98e04c5e51`, onto r8's `895f71d2`). `qubes.tests.ext_virtio_gpu` runs 37 tests, OK. The full suite fails the same 22 tests on the backport (1040 tests) and on stock `v4.3.53` (1001 tests).

### Lab key

| Key | Fingerprint | rpm name after import |
|---|---|---|
| r9 | `7406 F760 8848 0BD9 E8FA  7D24 BFE7 78D7 F452 0614` | `gpg-pubkey-f4520614-6b1b80d8` |
| r8 | `483A 4C3E 8D82 CED2 BA2A  33DD E3CA CA4E 34FC B02F` | `gpg-pubkey-34fcb02f-6b18e42c` |

The r8 key's private part was lost with the old build host, so it signs nothing in r9, and r9's lab packages do not verify with it. The r9 key has the r8 key's parameters: RSA 4096, sign only, no expiry, no passphrase. Its user ID is "Qubes virtio-GPU lab packages (r9 off-host) <lab@invalid>". Its private part stays on the second build host; the bundle has only the public key and the fingerprint. It signs the 94 lab-built RPMs and the `repomd.xml` of `dom0-fc41`, `vm-fc44` and `lab-test`.

### dom0-only install, from r8

These are the steps of HOWTO-INSTALL.md, section "Update from r8 to r9 (dom0 only)", run in dom0:

1. Steps 1 to 3 with the r9 bundle. Step 3 prints `bundle OK`.
2. Step 4 with the r9 fingerprint. It prints `fingerprint OK`, installs and imports the key, and `rpm -q gpg-pubkey-f4520614-6b1b80d8` prints the key's name.
3. `sudo qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab --action=upgrade`. The transaction upgrades qubes-core-dom0 and nothing else.
4. `sudo systemctl restart qubesd`.
5. `sudo rpm -e gpg-pubkey-34fcb02f-6b18e42c`, so that dom0 stops trusting the r8 key.
6. In an opted-in qube, started or restarted after step 4, `qubesdb-read /qubes-service/software-rendering` prints `0`, and a login shell has no `LIBGL_ALWAYS_SOFTWARE`. A control qube keeps the stock default.

Nothing needs a reboot, and the template needs nothing: r9's 13 Mesa RPMs are r8's builds, re-signed.

### Check commands

Where the tar is:

```sh
sha256sum virtgpu-lab-inputs-r9-20261211T045639Z.tar
tar -xf virtgpu-lab-inputs-r9-20261211T045639Z.tar
cd virtgpu-lab-inputs-r9-20261211T045639Z && sha256sum --strict -c SHA256SUMS | grep -c ': OK$'
GNUPGHOME=$(mktemp -d) gpg --batch --with-colons --show-keys RPM-GPG-KEY-virtgpu-lab | awk -F: '$1=="fpr" {print $10}'
```

They print `812c670d235cfbaa514f5146cf2dbc18bd4a49a2d0749fe33f14855f4b669a29`, then `121`, then `7406F76088480BD9E8FA7D24BFE778D7F4520614`.

In a Fedora 41 container with the bundle's directory mounted at `/b`, first with only the r9 key, then, in a new container, with only Fedora 41's key:

```sh
rpm -e --allmatches gpg-pubkey; rpmkeys --import /b/RPM-GPG-KEY-virtgpu-lab
rpmkeys -K /b/dom0-fc41/*.rpm /b/vm-fc44/*.rpm /b/lab-test/*.rpm | grep -c ': digests signatures OK$'
rpm -e --allmatches gpg-pubkey; rpmkeys --import /etc/pki/rpm-gpg/RPM-GPG-KEY-fedora-41-primary
rpmkeys -K /b/fedora-test-tools/*.rpm | grep -c ': digests signatures OK$'
```

The counts are `94` and `2`.

In dom0 after the update:

```sh dom0
rpm -q qubes-core-dom0 gpg-pubkey-f4520614-6b1b80d8
rpm -qa --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}  %{RSAHEADER:pgpsig}\n' | grep virtgpulab
```

The first prints `qubes-core-dom0-4.3.53-1.virtgpulab2.fc41.noarch` and `gpg-pubkey-f4520614-6b1b80d8`. In the second, qubes-core-dom0's line ends in `Key ID bfe778d7f4520614`, and the packages that r9 did not change keep r8's `Key ID e3caca4e34fcb02f`.

### What was checked

| Check | Result | Evidence |
|---|---|---|
| The tar and its `SHA256SUMS` | sha256 as above; 121 of 121 OK | `evidence/checks/checks.txt`, `sha256sums-c.txt` |
| Only the core-admin package changes | 96 packages in r8 and in r9; only qubes-core-dom0's NEVRA differs | `evidence/checks/r8-r9-packages.tsv` |
| The other packages equal r8's after the signature header | 95 of 95; the 2 Fedora ones are byte-equal | same |
| Controls of that comparison | the unsigned build equals its signed copy after the signature header; r8's and r9's qubes-core-dom0 differ | `evidence/checks/checks.txt` |
| qubes-core-dom0's content | code changes only in the two 0003 files and their 4 compiled modules | `evidence/checks/core-dom0-content-diff.txt` |
| Lab packages, a clean Fedora 41 container with only the r9 key | 94 of 94 `digests signatures OK`; the 2 Fedora packages are not OK there | `evidence/checks/rpmkeys-lab-key.txt` |
| Fedora packages, a clean Fedora 41 container with only Fedora 41's key | 2 of 2 OK; 0 of the 94 lab packages | `evidence/checks/rpmkeys-fedora-key.txt` |
| Repository metadata | the 3 `repomd.xml.asc` give a VALIDSIG of the r9 key | `evidence/checks/repodata-signatures.txt` |
| Negative control: a copy signed with a throwaway second key | rejected, `digests SIGNATURES NOT OK`, exit 1; the unmodified copy passes | `evidence/checks/negative-controls.txt` |
| Negative control: a copy with one flipped bit | `SHA256SUMS` reports `FAILED`, exit 1, and `rpmkeys -K` reports `DIGESTS SIGNATURES NOT OK`; the clean copy passes | same |
| Replay, a new install on the R4.3.2 root: HOWTO steps 3, 4, 5, 6.3, 6.4 and 7 | every step exits 0. 6.3: 19 packages downloaded, 19 accepted by dom0's `rpmcanon` and `rpmkeys -K`; 6.4: 4 and 4. Step 7: 23 of 23 lab packages end in the r9 key, and `rpm -V clean`. qubes-core-dom0 is `4.3.53-1.virtgpulab2` | `evidence/replay/replay-fresh.txt`, `fresh-step7.txt` |
| Replay, the test tools through `fedora-test-tools.repo` with Fedora's key file | 2 downloaded, 2 accepted, exit 0; both installed with Fedora 41's signature | `evidence/replay/replay-fresh.txt` |
| Replay, r8 to r9: r8's steps 3 to 6.4 with r8's key, then U.1, U.2, U.3, U.5 and step 7 | every step exits 0. U.3: 1 package downloaded and accepted, and the rpmdb changes only in qubes-core-dom0, `4.3.53-1.virtgpulab1` to `4.3.53-1.virtgpulab2`, besides the new key. After U.5 only the r9 lab key is imported. Step 7: qubes-core-dom0 ends in the r9 key, the 22 unchanged lab packages in r8's | `evidence/replay/replay-upgrade.txt`, `upgrade-diff.txt`, `upgrade-step7.txt` |
| Negative control: U.3 before U.2, with only the r8 key | refused: `repomd.xml GPG signature verification error: Signing key not found`, 0 packages downloaded, dom0's rpmdb unchanged. The replay's UpdateVM step (Fedora 41, dnf5 5.2.17) exited 0 despite `skip_if_unavailable=False`, so the record's check line, which wanted a non-zero exit, says FAIL. Fedora 44's dnf5 5.4.9 exits 1 on the same input | `evidence/replay/upgrade-neg-r8-key-only.txt`, `neg-f44.txt`, `NEG-NOTE.txt` |
| The r9 key's private part stays in `keys/` | 0 files outside `keys/` hold a chunk of its private exponent, binary files and both bundles included; control: 6 of 6 chunks found in the key file. Not readable to the scan: 4 root-only files of the ISO-built dom0 root (`etc/shadow`, `etc/gshadow`, `usr/bin/sudo`, `usr/bin/sudoreplay`), installed in containers that never mounted `keys/`. `keys/` has directories 0700 and files 0600; the tar has no `keys/` member | `evidence/final.txt`, `evidence/signing/leak-locate.txt`, `leakscan-test.txt` |
| KUnit log for live-final's runbook-0 | `kunit/merged-slab_debug_P.raw.log`, sha256 `0cba43e52612470910aa8fc22df4d26af45c13009b23f9d44a99d204771dac8b`, from the round-3 merged run at `c3aed5ce7a98`, copied unchanged | `kunit/SHA256SUMS` |

Scope: the replay ran in a Fedora 41 container against copies of an R4.3.2 dom0 root rebuilt from the R4.3.2 ISO. `qubes-dom0-update` was replayed in its three parts: the UpdateVM's download, dom0's own `rpmcanon` and `rpmkeys -K` checks, and dom0's dnf. The dom0 transactions ran without scriptlets, and file copies stood in for `qvm-run`. Nothing ran in a live dom0, UpdateVM or template.
