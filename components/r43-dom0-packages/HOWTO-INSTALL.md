# Installing the lab packages in a Qubes R4.3 dom0

`repo/dom0-fc41` is a dnf repository for a Qubes R4.3 dom0. It holds rebuilds of these packages, signed with the lab key:

- xen 4.19.6-7;
- kernel-latest 7.3.7-1;
- libvirt 10.5.0-3;
- qubes-core-dom0 4.3.53.

Each package keeps the stock name, epoch, version and architecture. Its release carries the lab tag `virtgpulab0`, for example `xen-hypervisor-2001:4.19.6-7.virtgpulab0.fc41.x86_64`. This phase-1 repository holds unmodified rebuilds; phase 2 publishes the patched builds the same way.

The commands below follow these scripts:

| Script | Package | Source |
|---|---|---|
| `qubes-dom0-update`, `qvm-copy-to-vm`, `qubes-receive-updates`, `/usr/share/dnf5/libdnf.conf.d/20-qubes-dom0.conf` | qubes-core-dom0-linux 4.3.23 | the R4.3.2 ISO |
| `qubes-download-dom0-updates.sh` (runs in the UpdateVM) | qubes-core-agent-dom0-updates 4.3.48 | Fedora 44, from the R4.3 repository |

Not one of these commands has run in a live dom0 yet. See "What was checked" at the end.

## How dom0 updates reach dom0

1. `qubes-dom0-update` sends dom0's `/etc/yum.repos.d/*.repo`, its `/etc/pki/rpm-gpg/RPM-GPG-KEY-*` files and its rpmdb to the UpdateVM, into `/var/lib/qubes/dom0-updates`.
   - It rewrites every `gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-...` line to point at that copy.
   - It does not rewrite `baseurl`. The baseurl is a path inside the UpdateVM.
2. `--enablerepo=` and `--disablerepo=` go only to the UpdateVM's dnf (`qubes-dom0-update` lines 61-65).
3. In the UpdateVM, `qubes-download-dom0-updates.sh` runs `dnf5 ... -y --downloadonly --installroot /var/lib/qubes/dom0-updates`. The `-y` accepts the repository key that repo_gpgcheck needs. The script then sends the RPMs to dom0.
4. dom0's `qubes-receive-updates` accepts an RPM only if two checks pass against dom0's rpmdb:
   - `rpmcanon --allow-old-pkgs` succeeds;
   - `rpmkeys -K --define='_pkgverify_level all' --define='_pkgverify_flags 0x0'` prints exactly `<file>: digests signatures OK`.

   So the lab key must be in dom0's rpmdb before the update.
5. dom0's own dnf reads only `/etc/yum.real.repos.d` (`20-qubes-dom0.conf`). It installs from the received packages (repository `qubes-dom0-cached`, gpgcheck=1).

## Steps

Run these in a dom0 terminal as the normal user. `sudo` is shown where root is needed.

```
UPDATEVM=$(qubes-prefs updatevm)
```

### 1. Get the key and the repository

The project delivers three things:

- the directory `dom0-fc41`;
- the key file `RPM-GPG-KEY-virtgpu-lab`;
- the fingerprint below.

Two cases are covered.

**A. The files are readable in dom0**, for example from a read-only mounted disk, in `/path/to/repo`.

**B. The files are in a qube**, here called `SRC`, under `/path/to/repo`. Copy only the key file into dom0, the way Qubes documents for copying a file to dom0:

```
qvm-run --nogui --pass-io SRC 'cat /path/to/repo/RPM-GPG-KEY-virtgpu-lab' > /tmp/RPM-GPG-KEY-virtgpu-lab
```

### 2. Put the repository in the UpdateVM

Remove an older copy first. The copy tools do not overwrite existing files.

```
qvm-run --nogui --pass-io "$UPDATEVM" 'rm -rf /home/user/QubesIncoming/dom0/dom0-fc41'
```

Case A, with `qvm-copy-to-vm` from dom0. It sends the directory through the `qubes.Filecopy` service, and the UpdateVM receives it as `/home/user/QubesIncoming/dom0/dom0-fc41`:

```
qvm-copy-to-vm "$UPDATEVM" /path/to/repo/dom0-fc41
```

Case B. dom0 passes the stream from SRC to the UpdateVM and never unpacks it:

```
qvm-run --nogui --pass-io SRC 'tar -C /path/to/repo -cf - dom0-fc41' |
  qvm-run --nogui --pass-io "$UPDATEVM" 'mkdir -p /home/user/QubesIncoming/dom0 && tar -C /home/user/QubesIncoming/dom0 -xf -'
```

Check that the signed metadata arrived:

```
qvm-run --nogui --pass-io "$UPDATEVM" 'ls -l /home/user/QubesIncoming/dom0/dom0-fc41/repodata/repomd.xml /home/user/QubesIncoming/dom0/dom0-fc41/repodata/repomd.xml.asc'
```

No checksum is needed here. dnf in the UpdateVM checks `repomd.xml.asc` against the key, and dom0 checks every package signature again.

### 3. Trust the lab key in dom0, after checking its fingerprint

The expected fingerprint is:

```
483A 4C3E 8D82 CED2 BA2A  33DD E3CA CA4E 34FC B02F
```

Take this value from this document or from the project's handoff, never from the key file itself. Set `KEYFILE` to the key file: `/path/to/repo/RPM-GPG-KEY-virtgpu-lab` in case A, `/tmp/RPM-GPG-KEY-virtgpu-lab` in case B.

```
KEYFILE=/tmp/RPM-GPG-KEY-virtgpu-lab
EXPECTED=483A4C3E8D82CED2BA2A33DDE3CACA4E34FCB02F
got=$(GNUPGHOME=$(mktemp -d) gpg --batch --with-colons --show-keys "$KEYFILE" 2>/dev/null | awk -F: '$1=="fpr" {print $10}')
if [ "$got" = "$EXPECTED" ]; then echo "fingerprint OK"; else echo "fingerprint MISMATCH: $got"; fi
```

Continue only after `fingerprint OK`. The check prints MISMATCH for any other key, and for a file that holds more than one key. Then install and import the key:

```
sudo install -m 0644 "$KEYFILE" /etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
sudo rpmkeys --import /etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
rpm -q gpg-pubkey-34fcb02f-6b18e42c
```

The last command prints `gpg-pubkey-34fcb02f-6b18e42c`.

The file must be in `/etc/pki/rpm-gpg/` and its name must start with `RPM-GPG-KEY-`. These are the only key files `qubes-dom0-update` copies to the UpdateVM.

### 4. Add the repository file

Write it in dom0 directly, so no file has to be transferred. It is `repo/virtgpu-lab.repo` with the baseurl placeholder filled in for step 2's location:

```
sudo tee /etc/yum.repos.d/virtgpu-lab.repo > /dev/null <<'EOF'
[virtgpu-lab]
name=Qubes virtio-GPU lab packages (R4.3 dom0, fc41)
baseurl=file:///home/user/QubesIncoming/dom0/dom0-fc41
enabled=0
gpgcheck=1
repo_gpgcheck=1
gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
metadata_expire=0
skip_if_unavailable=False
EOF
```

- The file goes in `/etc/yum.repos.d`, the set that `qubes-dom0-update` sends to the UpdateVM. It does not go in `/etc/yum.real.repos.d`.
- `enabled=0`: only commands with `--enablerepo=virtgpu-lab` use it.
- `skip_if_unavailable=False`: without it, dnf5 skips a repository whose signature check fails and reports success.

### 5. Install

Upgrade every installed package that the lab repository rebuilds, consulting only the lab repository:

```
sudo qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab --action=upgrade
```

- The quotes around `*` matter. In the UpdateVM, `--disablerepo=*` disables dom0's Qubes and Fedora repositories before `--enablerepo=virtgpu-lab` enables the lab one.
- dom0 then runs `dnf upgrade` on what it received, and asks before installing. Add `-y` for an unattended run.

Add lab packages that are not installed yet, such as kernel-latest:

```
sudo qubes-dom0-update --enablerepo=virtgpu-lab kernel-latest
```

The Qubes repositories stay enabled here, so dependencies can come from them. The lab build still wins, because `7.3.7-1.qubes.virtgpulab0.fc41` sorts above every stock kernel-latest build (current 7.3.5-1, current-testing 7.3.7-1.qubes.fc41). `kernel-latest-qubes-vm`, the kernel for qubes, is optional.

A new Xen and dom0 kernel take effect after a reboot.

### 6. Check what is installed

```
rpm -q --qf '%{NAME}-%{EPOCH}:%{VERSION}-%{RELEASE}.%{ARCH}  %{SIGPGP:pgpsig}\n' xen-hypervisor xen-libs xen-runtime libvirt-daemon-driver-libxl qubes-core-dom0 kernel-latest
```

Every release contains `virtgpulab0`, and every signature ends in `Key ID e3caca4e34fcb02f`, the lab key. A package that is not installed prints `package ... is not installed`. After a reboot into the lab kernel-latest, `uname -r` prints `7.3.7-1.qubes.virtgpulab0.fc41.x86_64`.

## Things to know

- A later stock update with a higher version replaces a lab package, for example a future xen 4.19.6-8. Phase 2 rebuilds on the newer base when that happens.
- `metadata_expire=0` makes the UpdateVM reread the lab metadata on every run. A new repository version only needs steps 2 and 5.
- Going back to the stock packages has not been tested.

## What was checked

These checks ran on the build host. None of them ran in a dom0:

| File | What it shows |
|---|---|
| `evidence/dom0-scripts.txt` | The scripts above, from the R4.3.2 ISO package and the signed agent package. The fingerprint check of step 3 accepts the lab key and rejects another key and a two-key file. |
| `evidence/updatevm-replay-f44.txt` | The real `qubes-download-dom0-updates.sh` 4.3.48 in a Fedora 44 container with the inputs steps 3 and 4 produce: dom0's ISO repository files, the gpgkey rewrite of step 1 and the lab key in the rpmdb. Test doubles stand in for `fakeroot` and `qrexec-client-vm`. It downloads byte-identical lab packages with `--disablerepo='*' --enablerepo=virtgpu-lab` with no network, and fails without the lab key. |
| `evidence/dom0-receive-replica.txt` | The acceptance steps of `qubes-receive-updates` (rpmcanon, then rpmkeys) on every published RPM. All are rejected before the key import, all are accepted after it, and the unsigned builds are rejected. |
| `evidence/dnf-repoquery-f41.txt` | dnf in a fresh Fedora 41 container with gpgcheck and repo_gpgcheck on. Modified metadata and a wrong key are refused. |

Not checked here: the dependency solving of step 5 against a real dom0 rpmdb, and the dom0 side of steps 2 to 6. A live dom0 run is the next lane's job.
