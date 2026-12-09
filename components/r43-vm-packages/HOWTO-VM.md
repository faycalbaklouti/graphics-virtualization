# Installing the virtio-GPU guest packages: dom0 VM kernel and template Mesa

This lane delivers two signed repositories:

| Directory | For | Contents |
|---|---|---|
| `repo/dom0-fc41-vm` | Qubes R4.3 dom0 | `qubes-virtgpu-vm-kernel-7.4.0~rc4^next20261127-1.virtgpulab1.fc41.x86_64`: the virtio-GPU guest kernel as an extra VM kernel |
| `repo/vm-fc44` | the Fedora 44 template `fedora-44-xfce` | the 13 Mesa RPMs `26.2.8-1.fc44.amdvirtio1`, built with `-Damdgpu-virtio=true` |

Both are signed with the lab key, the same key as the pkg lane's dom0 repository:

```
483A 4C3E 8D82 CED2 BA2A  33DD E3CA CA4E 34FC B02F
```

Take the fingerprint from this document or the project's handoff, never from the key file. The project also delivers the key file `repo/RPM-GPG-KEY-virtgpu-lab` and the repository files `repo/virtgpu-lab-vmkernel.repo` (dom0) and `repo/virtgpu-lab-vm.repo` (template).

The VM-kernel package only adds the directory `/var/lib/qubes/vm-kernels/7.4.0-rc4-next-20261127-virtgpu-guest`. It does not change `/boot`, GRUB, the dom0 kernel, `/lib/modules` or `qubes-prefs default-kernel`. This kernel makes every virtio device of its qube use grants (`CONFIG_XEN_VIRTIO_FORCE_GRANT=y`). Select it only for one opted-in qube, never as the default kernel.

The commands assume what the lab has: dom0 has the lab network exception, and the template has no network. None of them has run in a live dom0 or template yet. See "What was checked" at the end.

## 1. dom0: the VM kernel

This follows the pkg lane's `HOWTO-INSTALL.md`. Its section "How dom0 updates reach dom0" explains the path: `qubes-dom0-update` hands dom0's repository files and rpmdb to the UpdateVM, dnf downloads there, and dom0 checks every package signature again before installing.

Run these in a dom0 terminal as the normal user. The project files are readable in dom0 under `/path/to/repo`, for example from a read-only mounted disk. If they are in a qube instead, use case B of `HOWTO-INSTALL.md` step 2 with `dom0-fc41-vm`.

### 1.1 Put the repository in the UpdateVM

The copy tools do not overwrite files, so remove an older copy first:

```sh dom0
UPDATEVM=$(qubes-prefs updatevm)
qvm-run --nogui --pass-io "$UPDATEVM" 'rm -rf /home/user/QubesIncoming/dom0/dom0-fc41-vm'
qvm-copy-to-vm "$UPDATEVM" /path/to/repo/dom0-fc41-vm
qvm-run --nogui --pass-io "$UPDATEVM" 'ls -l /home/user/QubesIncoming/dom0/dom0-fc41-vm/repodata/repomd.xml.asc'
```

### 1.2 Trust the lab key

Skip this step if dom0 already trusts the key for the pkg lane's repository: `rpm -q gpg-pubkey-34fcb02f-6b18e42c` then prints that name.

```sh dom0
KEYFILE=/path/to/repo/RPM-GPG-KEY-virtgpu-lab
EXPECTED=483A4C3E8D82CED2BA2A33DDE3CACA4E34FCB02F
got=$(GNUPGHOME=$(mktemp -d) gpg --batch --with-colons --show-keys "$KEYFILE" 2>/dev/null | awk -F: '$1=="fpr" {print $10}')
if [ "$got" = "$EXPECTED" ]; then echo "fingerprint OK"; else echo "fingerprint MISMATCH: $got"; fi
```

Continue only after `fingerprint OK`. Then:

```sh dom0
sudo install -m 0644 "$KEYFILE" /etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
sudo rpmkeys --import /etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
rpm -q gpg-pubkey-34fcb02f-6b18e42c
```

### 1.3 Add the repository file

This is `repo/virtgpu-lab-vmkernel.repo`. It goes in `/etc/yum.repos.d`, the directory that `qubes-dom0-update` sends to the UpdateVM, and its baseurl is the UpdateVM path of step 1.1:

```sh dom0
sudo tee /etc/yum.repos.d/virtgpu-lab-vmkernel.repo > /dev/null <<'EOF'
[virtgpu-lab-vmkernel]
name=Qubes virtio-GPU lab VM kernel (R4.3 dom0, fc41)
baseurl=file:///home/user/QubesIncoming/dom0/dom0-fc41-vm
enabled=0
gpgcheck=1
repo_gpgcheck=1
gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
metadata_expire=0
skip_if_unavailable=False
EOF
```

- `enabled=0`: only commands with `--enablerepo=virtgpu-lab-vmkernel` read it.
- `skip_if_unavailable=False`: otherwise dnf5 skips a repository whose signature check fails and still reports success.

### 1.4 Install

```sh dom0
sudo qubes-dom0-update --disablerepo='*' --enablerepo=virtgpu-lab-vmkernel qubes-virtgpu-vm-kernel
```

- With `--disablerepo='*'`, only the lab repository is read. The package's dependencies are `qubes-core-dom0`, `coreutils` and `grep`, which every dom0 already has.
- dom0 asks before installing. Add `-y` for an unattended run.

### 1.5 Check the files

```sh dom0-check
rpm -q --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}  %{SIGPGP:pgpsig}\n' qubes-virtgpu-vm-kernel
rpm -V qubes-virtgpu-vm-kernel && echo "rpm -V clean"
ls -l /var/lib/qubes/vm-kernels/7.4.0-rc4-next-20261127-virtgpu-guest
(cd /var/lib/qubes/vm-kernels && sha256sum -c) <<'EOF'
5762d3a06b5ef7775d2dbe7e8ace9c2785c52004f275ff4a4f725e4762b20b51  7.4.0-rc4-next-20261127-virtgpu-guest/default-kernelopts-common.txt
3506c52ea14eda3db14fe6639f3c0d086fa9b02d8d1e1971035ab25f418e94ad  7.4.0-rc4-next-20261127-virtgpu-guest/initramfs
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  7.4.0-rc4-next-20261127-virtgpu-guest/memory-hotplug-supported
108e29af814137e16fc3e734c98c51a3cd301f16d695a542f8ab14c54db13f4e  7.4.0-rc4-next-20261127-virtgpu-guest/modules.img
29118d16db22fb8fa17e64e83fbbc8269ee88a2b6de28d64baf12a7022b64105  7.4.0-rc4-next-20261127-virtgpu-guest/vmlinuz
EOF
```

- The signature ends in `Key ID e3caca4e34fcb02f`, the lab key.
- `rpm -V clean` is printed.
- Five files are listed: `default-kernelopts-common.txt`, `initramfs`, `memory-hotplug-supported` (empty), `modules.img` and `vmlinuz`.
- The checksum list is the guest lane's manifest of the verified bundle. All five lines end in `OK`.

Nothing changes for any qube until step 3 selects the kernel for one qube.

## 2. Template: the Mesa packages

The template is `fedora-44-xfce`, the R4.3.2 ISO's default Fedora template. It has no network, so every dnf command below uses only the lab repository (`--repo=virtgpu-lab-vm`). The template's Fedora and Qubes repositories would fail without network.

### 2.1 Copy the repository into the template (dom0)

```sh dom0
TEMPLATE=fedora-44-xfce
qvm-run --nogui --pass-io -u root "$TEMPLATE" 'rm -rf /home/user/QubesIncoming/dom0/vm-fc44 /home/user/QubesIncoming/dom0/RPM-GPG-KEY-virtgpu-lab /home/user/QubesIncoming/dom0/virtgpu-lab-vm.repo'
qvm-copy-to-vm "$TEMPLATE" /path/to/repo/vm-fc44 /path/to/repo/RPM-GPG-KEY-virtgpu-lab /path/to/repo/virtgpu-lab-vm.repo
```

The files arrive in the template's `/home/user/QubesIncoming/dom0/`. The baseurl of `virtgpu-lab-vm.repo` points there.

### 2.2 Check and trust the key (template)

Open a terminal in the template, for example with `qvm-run fedora-44-xfce xfce4-terminal` in dom0. Run all of section 2 in that one terminal; later steps use its variables.

```sh template
IN=/home/user/QubesIncoming/dom0
EXPECTED=483A4C3E8D82CED2BA2A33DDE3CACA4E34FCB02F
got=$(GNUPGHOME=$(mktemp -d) gpg --batch --with-colons --show-keys "$IN/RPM-GPG-KEY-virtgpu-lab" 2>/dev/null | awk -F: '$1=="fpr" {print $10}')
if [ "$got" = "$EXPECTED" ]; then echo "fingerprint OK"; else echo "fingerprint MISMATCH: $got"; fi
```

Continue only after `fingerprint OK`. Then:

```sh template
sudo install -m 0644 "$IN/RPM-GPG-KEY-virtgpu-lab" /etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
sudo rpmkeys --import /etc/pki/rpm-gpg/RPM-GPG-KEY-virtgpu-lab
rpmkeys --list | grep 483a4c3e8d82ced2ba2a33dde3caca4e34fcb02f
sudo install -m 0644 "$IN/virtgpu-lab-vm.repo" /etc/yum.repos.d/virtgpu-lab-vm.repo
```

The `grep` prints `483a4c3e8d82ced2ba2a33dde3caca4e34fcb02f Qubes virtio-GPU lab packages <lab@invalid> public key`. Fedora 44's rpm 6 lists keys by full fingerprint, so the dom0-style `rpm -q gpg-pubkey-...` query does not find it.

### 2.3 Install the lab Mesa over Fedora's

The default template has six of the thirteen packages: `rpm -qa 'mesa-*'` lists them at `26.1.8-1.fc44`, plus `mesa-libGLU`, which comes from a different source package and stays. Replace exactly those six:

```sh template
V=26.2.8-1.fc44.amdvirtio1
MESA="mesa-dri-drivers mesa-filesystem mesa-libEGL mesa-libGL mesa-libgbm mesa-vulkan-drivers"
sudo dnf -y --repo=virtgpu-lab-vm install $(for p in $MESA; do echo "$p-$V"; done)
```

- The full version matters. `dnf install mesa-dri-drivers` leaves an installed package alone ("already installed"); `mesa-dri-drivers-26.2.8-1.fc44.amdvirtio1` replaces it with the lab build, whether that is an upgrade or a downgrade.
- The packages must be installed together: the driver packages require `mesa-filesystem` and `mesa-libgbm` of exactly their own version.
- The other seven lab packages (`-devel`, OpenCL, Teflon, `dxil-devel`) are not needed. Their `-devel` dependencies are not in the template, and it cannot download them.

### 2.4 Keep a later Fedora update from replacing them

```sh template
sudo dnf --repo=virtgpu-lab-vm versionlock add $(for p in $MESA; do echo "$p-$V"; done)
sudo dnf --repo=virtgpu-lab-vm versionlock list
```

The list shows one entry per package, each with `evr = 26.2.8-1.fc44.amdvirtio1`.

Why a version lock and not `excludepkgs=mesa-*`:

- The lock pins exactly these six names to exactly this build, in every repository. `excludepkgs` would have to be set on every repository that can carry Mesa: `fedora`, `updates`, `updates-testing`, and any other enabled later. One missed repository silently replaces the build.
- `mesa-*` also matches packages from other source packages, such as the installed `mesa-libGLU`, which would then never get updates.
- dnf5 keeps the lock in `/etc/dnf/versionlock.toml`, and libdnf5 applies it. The Qubes updater (`qubes-vm-update` and the Qubes Update tool) uses libdnf5 on Fedora 41 and later when `python3-libdnf5` is installed, as it is in this template. So the lock holds for `dnf upgrade` in the template and for updates started from dom0.
- The lock is visible in `dnf versionlock list` and is removed with one command (see "Later lab builds and going back").

### 2.5 Check what is installed

```sh template
rpm -q --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}  %{SIGPGP:pgpsig}\n' $MESA
rpm -V $MESA && echo "rpm -V clean"
```

Every line shows release `26.2.8-1.fc44.amdvirtio1` and a signature ending in `Key ID e3caca4e34fcb02f`, the lab key. Then `rpm -V clean` is printed. On Fedora 44, `rpm -qi` leaves its Signature field empty for these packages, so use the query above.

### 2.6 Shut the template down (dom0)

```sh dom0
qvm-shutdown --wait fedora-44-xfce
```

Qubes based on the template see the new Mesa at their next start.

## 3. Opt in one qube (dom0)

The qube, here `gpu-a`, is a PVH app qube based on `fedora-44-xfce`. The opt-in has two parts: this kernel for that qube only, and the `virtio-gpu` feature of the qubes lane's contract, `native:` followed by the qube's own UUID in lowercase.

```sh dom0
QUBE=gpu-a
qvm-prefs "$QUBE" template
qvm-prefs "$QUBE" virt_mode
qvm-prefs "$QUBE" kernel 7.4.0-rc4-next-20261127-virtgpu-guest
qvm-features "$QUBE" virtio-gpu "native:$(qvm-prefs "$QUBE" uuid)"
qvm-features "$QUBE" virtio-gpu
```

- The first two commands print `fedora-44-xfce` and `pvh`. HVM and PV qubes get no GPU.
- The last command prints `native:` and the qube's UUID.
- The feature takes effect at the qube's next start. It only does something with the qubes lane's patched `qubes-core-dom0` and libvirt installed (the pkg lane's phase-2 dom0 repository). Stock R4.3 packages ignore it.
- A disposable copies its template's feature value, which names the template's UUID and therefore selects nothing. Set a disposable's own UUID after creating it and before its first start.
- Never select this kernel with `qubes-prefs default-kernel`. Every other qube keeps its kernel.

To opt out:

```sh dom0
qvm-features --unset "$QUBE" virtio-gpu
qvm-prefs --default "$QUBE" kernel
```

## Later lab builds and going back

- A newer lab Mesa build: in the template run `sudo dnf versionlock delete $MESA`, repeat sections 2.1 and 2.3 to 2.5 with the new `V`, then add the lock again.
- Back to Fedora's Mesa: `sudo dnf versionlock delete $MESA`, then `sudo dnf distro-sync $MESA` in the template with its updates proxy working. Not tested.
- Removing the VM kernel: `sudo dnf remove qubes-virtgpu-vm-kernel` in dom0. Like the stock VM-kernel packages, its `%preun` refuses while the kernel is the default VM kernel or any qube uses it. Opt the qube out first.

## What was checked

These checks ran on the build host. None of them ran in a dom0 or in a Qubes VM. Paths are relative to the lane directory.

| Evidence | What it shows |
|---|---|
| `evidence/template-howto.txt` | Section 2's template blocks, taken from this file and run verbatim in one shell, in a container made from the root filesystem of the R4.3.2 ISO's `fedora-44-xfce` template, with no network. The container is a replica for package transactions, not a Qubes VM. Results: `fingerprint OK`; the only change in `rpm -qa` is the six stock `26.1.8-1.fc44` Mesa packages becoming the lab build, plus the lab key's `gpg-pubkey` entry; `rpm -V` is clean; all six show the lab key. The lock was then tested against a labelled test double, an empty `mesa-dri-drivers-99.0` standing for a later Fedora update. Without the lock, dnf5 and libdnf5 (set up as the Qubes updater sets it up) both offer it as an upgrade. With the lock, neither offers it and `dnf upgrade` does nothing. |
| `evidence/install-mesa-f44.txt` | A fresh Fedora 44 container gets Fedora's stock build of all 13 Mesa packages (`26.2.8-1.fc44`). The 13 lab builds then replace them from the signed repository, and `rpm -V` is clean. Without a lock, `distro-sync` against Fedora would replace them again. With the lock, it changes nothing. |
| `evidence/install-vmkernel-f41.txt` | A fresh Fedora 41 container with no network. dnf refuses the install without `qubes-core-dom0`. A labelled test double package provides that name and stub `qubes-prefs` and `qvm-ls`; with it, dnf installs from the signed repository. Besides rpm and dnf state, only the kernel directory changes; a self-test shows the change detector does report other paths. Section 1.5's block, run verbatim, shows the lab key, `rpm -V clean` and five `OK` lines. Removal is refused while a qube uses the kernel and while it is the default kernel. A reinstall works. Removal succeeds when only another kernel is in use. |
| `evidence/dom0-receive-replica.txt` | The acceptance steps of dom0's `qubes-receive-updates` (`rpmcanon`, then `rpmkeys -K`), replayed with the pkg lane's script. They accept the signed RPM after the key import, reject it before, and reject the unsigned build. |
| `evidence/dnf-repoquery-dom0-f41.txt`, `evidence/dnf-repoquery-vm-f44.txt` | The shipped `.repo` files (`gpgcheck=1`, `repo_gpgcheck=1`) in fresh Fedora 41 and Fedora 44 containers. `repoquery` lists exactly the published RPMs. Modified metadata and a wrong key are refused. |
| `evidence/rpmK-dom0-f41.txt`, `evidence/rpmK-vm-f44.txt`, `evidence/repomd-signatures.txt` | All 14 RPMs pass dom0's signature predicate with the lab key and fail it without the key. Both `repomd.xml.asc` signatures verify, and fail after a one-byte change. |

Not checked here: any run in a live dom0, UpdateVM or template; the UpdateVM download step for this repository; dependency solving against a real dom0 rpmdb; booting the kernel; RADV over virtio.
