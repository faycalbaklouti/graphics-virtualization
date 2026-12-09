# Unattended Qubes OS R4.3.2 install for a bare-metal test host

**Outcome:** a kickstart and five tools installed Qubes OS R4.3.2, unattended, onto the spare NVMe disk of the rented AMD build host, selected only by its serial, from a QEMU/KVM VM running under that host's Debian. In QEMU the installed system first-booted, was set up (template, UpdateVM, network, SSH), rebooted once and powered off cleanly, and an offline check from Debian passes. Initial setup needed one assisted step (below). The disk has **not** booted on the bare metal yet, and no graphics test has run on it.

The [lane's handoff](HANDOFF.md) is published as a marked copy: it gives the boot path, access, the disk layout and every incident in detail.

## The pieces

| File | What it does |
|---|---|
| [`ks/ks.cfg`](ks/ks.cfg) | The kickstart, published copy: the user's password hash and root's SSH public key are the placeholders `@USER_PASSWORD_HASH@` and `@ROOT_SSH_PUBLIC_KEY@` |
| [`ks/oemdrv-grub.cfg`](ks/oemdrv-grub.cfg) | The one-entry installer menu on the kickstart disk |
| [`tools/target-check.sh`](tools/target-check.sh) | Resolves the target only by its serial and refuses a disk that is an md member, mounted or swap; never prints the serial |
| [`tools/disk-lock.sh`](tools/disk-lock.sh) | The quarantine lock: holds `flock` `LOCK_EX` on the target, so that udev on the host neither re-reads the new partition table nor lets host lvm2 activate the new volume group |
| [`tools/launch-qemu.sh`](tools/launch-qemu.sh) | Starts QEMU (OVMF, the ISO, the kickstart disk, the target only) after repeating the target checks and only while the lock is held; removes the serial from QEMU's messages; forwards dom0 SSH to the host's loopback only |
| [`tools/build-oemdrv.sh`](tools/build-oemdrv.sh) | Builds the read-only kickstart disk `OEMDRV` (the kickstart with the real hash, the lab openssh repository, the ISO's GRUB files) |
| [`tools/offline-check.sh`](tools/offline-check.sh) | Checks the installed disk from Debian without mounting it or creating partition devices |
| [`tools/Containerfile`](tools/Containerfile) | Tools image: pykickstart, mtools, cpio, zstd, createrepo_c |

**Lab deviations from a stock install:** no disk encryption (thin LVM written out in the kickstart); openssh-server from a lab repository with root SSH by key only; NetworkManager with a DHCP profile, the NIC stays in dom0 (no sys-net); a preset file that enables NetworkManager and sshd; a generic initramfs; serial consoles for Xen (COM1) and dom0 (`hvc0`); autologin of `user`; the ESP fallback loader removed; an UpdateVM `update-lab` without a netvm, created by hand.

## Results (in QEMU on the build host, 2026-12-09)

| Check | Result | Evidence |
|---|---|---|
| ISO | SHA-256 `13bc750b4635939acf68e37994c57e200e2a0035e6ad43fc917d239fdc726776`; good signature by the Qubes OS Release 4.3 Signing Key | [`evidence/iso-verify-resume.txt`](evidence/iso-verify-resume.txt) |
| Kickstart (`ksvalidator -v F41`) | The lane's copies pass and an invalid option fails; this directory's copy, with both placeholders, passes too, and its negative control fails | [`evidence/ksvalidator-published.txt`](evidence/ksvalidator-published.txt), [`evidence/ksvalidator-installer-and-negative.txt`](evidence/ksvalidator-installer-and-negative.txt), [`evidence/ksvalidator-published-copy.txt`](evidence/ksvalidator-published-copy.txt) |
| Target safe to write | `TARGET-CHECK OK`: one by-serial link, no md member, mount or swap | [`evidence/target-check-resume.txt`](evidence/target-check-resume.txt) |
| Install | "Complete!", power down, ACPI S5; QEMU exit 0 | [`evidence/installer-serial-summary.txt`](evidence/installer-serial-summary.txt), [`evidence/launcher-install-20261209T063739Z.txt`](evidence/launcher-install-20261209T063739Z.txt) |
| First boot, over dom0 SSH | `qvm-ls`, the template, `qubes-prefs`, `rpm -q xen-hypervisor kernel qubes-core-dom0`, `xl info` (Xen nested under KVM) | [`evidence/firstboot-dom0-checks.txt`](evidence/firstboot-dom0-checks.txt) |
| UpdateVM | `update-lab` created without a netvm, set as UpdateVM, started in 8 s | [`evidence/firstboot-update-lab.txt`](evidence/firstboot-update-lab.txt) |
| Services after the preset fix | `systemctl preset`: disabled without the lab preset file, enabled with it | [`evidence/firstboot-preset-test.txt`](evidence/firstboot-preset-test.txt) |
| Reboot | services, DHCP, SSH, autologin and the Qubes state come up from boot | [`evidence/reboot-dom0-checks.txt`](evidence/reboot-dom0-checks.txt) |
| Clean power-off | guest power down, QEMU exit 0 | [`evidence/firstboot-poweroff.txt`](evidence/firstboot-poweroff.txt) |
| Offline from Debian | 6 PASS: the loader is present, no fallback loader, the ESP's `grub.cfg` finds `/boot` by UUID, Xen `console=com1 com1=115200,8n1`, dom0 `console=hvc0`, no `console=none`, `rhgb` or `quiet` | [`evidence/offline-check.txt`](evidence/offline-check.txt) |
| No package script writes EFI variables | `rpm -qp --scripts --triggers --filetriggers` of all 1,384 ISO RPMs and the lab openssh RPM; xen-hypervisor's `%post` only reads with `efibootmgr -v` | [`evidence/rpm-scriptlets-nvram-check.txt`](evidence/rpm-scriptlets-nvram-check.txt) |
| Debian unaffected | `/proc/mdstat` unchanged from the start of the run | [`evidence/mdstat-start.txt`](evidence/mdstat-start.txt), [`evidence/mdstat-end.txt`](evidence/mdstat-end.txt) |
| QEMU never opened the md disk | in all 5 launches QEMU held only the target, the ISO, the kickstart disk and OVMF files | [`evidence/`](evidence/) `launcher-*.txt` |

**Assisted step.** `initial-setup` started at first boot although the kickstart disables it, and waited for a click. The orchestrator completed it with QMP input while the lane was not running. Its Salt step logged unavailable `qvm_*` pillar interfaces, yet installed the template and made it the default.

**Corrections, kept visible.** The orchestrator's serial tool typed the user's password into a root shell twice. The password was rotated, the two shell-history lines were removed, and the raw serial log stays private. [`evidence/serial-firstboot.redacted.log`](evidence/serial-firstboot.redacted.log) is the lane's redacted copy. The first check of `/boot`'s partition type and the first preset test were wrong and are kept as `*.attempt1-*.txt` next to their reruns.

**Marked copies.** Nine evidence files, the serial log among them, name the build host or lab-only addresses (its loopback, QEMU's user network). Their published copies replace those with placeholders such as `<build-host>` and `<qemu-guest-address>`, and each says so, with the original's SHA-256, in its first line. [`tools/launch-qemu.sh`](tools/launch-qemu.sh) is unchanged: its code keeps the loopback address of its SSH forward. Not published: the raw serial logs, the secrets, the VM files, root's public key file and the lab openssh RPM.

## What this does not show

- No boot on the bare metal: the physical NIC (Intel I210, `igb`), the provider's iPXE `sanboot` of `\EFI\qubes\grubx64.efi` and its serial console are untested. In QEMU the NIC was QEMU's `igb` model.
- dom0 and the template carry the ISO's package versions (xen-hypervisor 4.19.5-2, kernel 6.18.51-1, qubes-core-dom0 4.3.51); no update was applied.
- Secure Boot must be off: the ISO has no shim.
- QEMU's own `-drive` argument still names the disk serial while QEMU runs; passing an open file descriptor (`-add-fd`) would fix that and was not tested.
- The disk lock must keep running until the host boots into Qubes; if it stops earlier, host lvm2 can activate `qubes_dom0`.
- `fwupd` with the UEFI capsule plugin is installed: do not apply firmware updates on the rented host.
- The Qubes vendor preset still disables every service that has no `enable` line whenever presets are applied; the lab file covers only NetworkManager and sshd.

## Reproduce

On the build host, in the install lane directory `/srv/qubes-lab/runs/lending.QfgOPc8i/install`, as the handoff's sections 1 to 3 describe: `tools/target-check.sh`, then the lock unit `tools/disk-lock.sh`, `tools/build-oemdrv.sh` (it generates the password, keeps it in the lane's private `secrets/` and fills in its hash; with this published kickstart, first put your own public key in place of `@ROOT_SSH_PUBLIC_KEY@`), then `systemd-run --unit=lending-install-qemu-install -p Type=exec .../tools/launch-qemu.sh install` and later `... firstboot`, and finally `sudo tools/offline-check.sh` after power-off. The serial number is read from a file outside the lane and is never printed.
