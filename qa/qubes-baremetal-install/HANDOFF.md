<!-- Published copy of the install lane's HANDOFF.md (sha256 05c1535f9e93464cb2ef60eed273401b6fc7c96122307bf2a23dd9eb85da0e27). The hosting provider's name and the build host's name are replaced in 6 lines; nothing else is changed. The lane's ks/, tools/ and evidence/ files named here are published next to this file; logs/serial-firstboot.redacted.log is evidence/serial-firstboot.redacted.log. Not published: logs/serial-firstboot.log, the other serial logs, secrets/, vm/, ks/authorized_keys and the lab RPM under ks/lab-repo/. Nine evidence files, the serial log among them, are marked copies in which build host names and lab-only addresses are replaced; each says so in its first line. The published ks/ks.cfg also has root's SSH public key as a placeholder, so its SHA-256 is 0cbf8300261954d453986b4def3a2d74d6a97c9f34be51dd2447d6f1471f7754, not the 28f77887... listed in section 8. -->
# HANDOFF: install lane - Qubes OS R4.3.2 on the target NVMe disk

**Result: PASS INSTALL.** The target disk (selected only by its serial) holds an unencrypted Qubes OS
R4.3.2. It was installed unattended in a QEMU/KVM VM on the Debian host, first-booted with initial setup
completed, set up (template, UpdateVM, network, SSH), rebooted once, and powered off cleanly. The offline
check from Debian passes.

Written 2026-12-09 by the install lane (task st_01a25957, attempt 2). Lane directory on the AMD build host:
/srv/qubes-lab/runs/lending.QfgOPc8i/install

## 1. Booting it on bare metal

| Item | Value |
|---|---|
| EFI loader path (efiBootloaderPath) | `\EFI\qubes\grubx64.efi` |
| ESP that holds it | target disk, GPT partition 1: start sector 2048, 1228800 sectors (600 MiB), FAT32, partition UUID 4916BBD1-675A-4554-990E-8696CF13B5D7, filesystem UUID 7731-4AA2 |
| Same path on the Debian ESP | absent: the Debian ESP has only `\EFI\BOOT` and `\EFI\debian` (evidence/debian-esp-paths.txt) |
| What the loader reads | `\EFI\qubes\grub.cfg`, a stub: `search --fs-uuid 10c820db-a072-43bc-ab7c-aa096caf1628` (/boot, partition 2, ext4), then `configfile /grub2/grub.cfg` |
| Default menu entry | "Qubes, with Xen hypervisor", timeout 5 s |
| Secure Boot | must be off: the ISO ships no shim |

In QEMU, OVMF booted exactly this file: `Boot0004 "Qubes OS" from HD(1,GPT,4916BBD1-...,0x800,0x12C000)/\EFI\qubes\grubx64.efi`
(logs/serial-firstboot.redacted.log). The provider's iPXE `sanboot` of the path is not tested.

## 2. Access

- **SSH (primary):** `ssh root@<DHCP address of the wired NIC>` with the lab key `qubes-gpu-host-ed25519`
  (workstation ~/.ssh/qubes-gpu-host-ed25519; its public key line is in ks/authorized_keys). Root has no
  password (`rootpw --lock`), so only the key works. dom0 host key: ED25519
  `SHA256:6CN/LeAgwjL01y9uiGvJ1c3xvnhFitLpsOA9Gc21GYs`.
- **Network:** the NetworkManager profile `lab-wired-dhcp` brings up every `en*` interface with DHCP
  (IPv4 must succeed, IPv6 automatic). The NIC stays in dom0: no sys-net, and the `qubes-pciback` dracut
  module is left out. igb.ko (Intel I210) and e1000e.ko are in the dom0 kernel, and the initramfs is
  generic (`hostonly=no`).
- **Serial console:** Xen on COM1 at 115200 8n1 (`console=com1 com1=115200,8n1`); dom0 on `hvc0` with a
  login prompt. If the provider's serial-over-LAN is wired to COM2, change the Xen line in the GRUB menu to
  `console=com2 com2=115200,8n1`.
- **User `user`:** groups wheel and qubes; sudo needs no password (stock Qubes rule
  `%qubes ALL=(ALL) NOPASSWD: ALL`). The password is only in install/secrets/user-password (mode 0600);
  it was rotated at 2026-12-09T07:55:58Z (section 6.1). lightdm logs `user` into XFCE automatically
  (lab deviation).
- In QEMU all of this came up from boot with no manual step after one reboot: DHCP lease 7 s after boot,
  sshd accepted the key, autologin session on seat0 (evidence/reboot-dom0-checks.txt).

## 3. Before the reboot into Qubes

- `lending-install-disklock.service` (system unit holding `flock` LOCK_EX on the target) is still running.
  It keeps the Debian host from re-reading the new partition table: the host kernel still shows the old
  p1-p5 layout of that disk, and host lvm2 has not seen the `qubes_dom0` volume group. Leave it running
  until the host reboots into Qubes. If it is stopped earlier, udev re-reads the table and host lvm2
  (event_activation=1, accept-all filter) can auto-activate `qubes_dom0`.
- Kernel names: in the current Debian boot the target (selected by serial) is `nvme0n1` and the disk that
  holds every md array is `nvme1n1`. The disk names in the brief come from a different boot.
- Nothing else of this lane is running: no QEMU, container or other unit.

## 4. What is on the disk

GPT label-id 6B6704A7-DAB8-4C4D-96CB-1EA851720CD1.

| Partition | Size | Type | Content |
|---|---|---|---|
| 1 | 600 MiB | EFI System | FAT32: `\EFI\qubes\` grubx64.efi, grub.cfg (stub), grub.cfg.rpmsave, xen-4.19.5.efi; empty `\EFI\fedora`; no `\EFI\BOOT` |
| 2 | 1 GiB | Linux extended boot (XBOOTLDR) | ext4 /boot: xen-4.19.5.gz, vmlinuz and generic initramfs for 6.18.51-1.qubes.fc41, grub2/grub.cfg |
| 3 | 475 GiB | Linux LVM | volume group `qubes_dom0`: thin pool root-pool with root (20 GiB ext4) and swap, plus the Qubes VM pool (`qubes-prefs default_pool` vm-pool) |

Software (R4.3.2 ISO versions, not updated): xen-hypervisor-4.19.5-2.fc41 (build_id
afe38a9c2949165caa0bb373225b912a7a815fea), kernel-6.18.51-1.qubes.fc41, qubes-core-dom0-4.3.51-1.fc41,
NetworkManager from the ISO, openssh-server-9.9p1-4.fc41 (the Fedora 41 build matching the ISO's openssh,
signature checked: evidence/openssh-server-signature.txt).

Qubes: dom0; template `fedora-44-xfce` (4.3.0-202609140233), which is `default_template`; AppVM
`update-lab` on fedora-44-xfce with netvm none (PVH), set as `qubes-prefs updatevm`. There is no sys-net,
sys-firewall, sys-usb, Whonix qube or disposable template; clockvm, default_netvm, default_dispvm and
management_dispvm are None. update-lab started in 8 s under nested Xen, answered qvm-run (Fedora 44, no
IPv4 address) and shut down (evidence/firstboot-update-lab.txt).

## 5. Lab deviations from a stock install

1. No disk encryption. The thin LVM layout is written out in the kickstart, because the Qubes installer
   profile always encrypts with autopart.
2. openssh-server installed from a lab repo on the kickstart disk; root SSH with the lab key only.
3. NetworkManager installed, with the `lab-wired-dhcp` profile; NICs stay in dom0.
4. `/etc/systemd/system-preset/10-lab-mgmt-network.preset` enables NetworkManager.service and
   sshd.service (section 6.2).
5. Generic initramfs: `/etc/dracut.conf.d/99-lab-generic.conf` (hostonly=no, hostonly_cmdline=no,
   omit qubes-pciback).
6. Serial consoles on the Xen and dom0 lines; console=none, rhgb and quiet removed.
7. lightdm autologin for `user` (`/etc/lightdm/lightdm.conf.d/50-lab-autologin.conf`).
8. ESP fallback removed by %post: `\EFI\BOOT\BOOTX64.EFI` and `\startup.nsh` were moved to
   /root/lab-esp-removed/. The ISO has no shim, so there is no fbx64.efi.
9. UpdateVM `update-lab` created by hand: initial setup creates no system qubes with `system_vms false`.

## 6. Incidents and corrections

### 6.1 Password leak on the serial console (orchestrator's tool)
- The orchestrator's serial tool (install/orch/serial-shell.py) ran `sudo -S -i` and then typed the user
  password. dom0's stock sudoers lets the qubes group use sudo without a password, so sudo read nothing; the
  root shell echoed the password and ran it as a command. This happened in two console sessions.
- Where it landed: 6 full occurrences and 2 partial echoes in logs/serial-firstboot.log (raw), and 2 lines
  in dom0 /root/.bash_history. None in the dom0 journal, in /home/user/.bash_history, or in any other file
  under install/.
- Done: the password was rotated at 2026-12-09T07:55:58Z with chpasswd over SSH stdin. The new value
  matches /etc/shadow and the old one does not (evidence/firstboot-password-rotation.txt). The 2 history
  lines were removed, and a rescan after the reboot found none (evidence/firstboot-history-cleanup.txt).
  The new value is in no file except secrets/user-password.
- logs/serial-firstboot.log stays byte-for-byte as the private raw record (sha256
  2fa5913944fad4eaeefc43a6bc0be5d77a7027feecd40feb1a0439c59fdfa0ec, mode 0600): never publish it or copy
  it into evidence/. The copy to use is logs/serial-firstboot.redacted.log (sha256
  47838d3ba27f38d3eec5c959ed184d2b42be953e09f13058d0fed0f728922770), where each occurrence reads
  `<redacted-password>`.

### 6.2 NetworkManager and sshd were disabled at first boot
- %post enabled both, but at first boot both were `disabled` and inactive. So enp0s2 stayed down, and
  SSH through the QEMU forward timed out (evidence/firstboot-dom0-checks.attempt1-ssh-banner-timeout.txt).
- Mechanism, shown by test: the Qubes vendor preset
  /usr/lib/systemd/system-preset/99-qubes-default-disable.preset (`disable *`) disables both whenever
  presets are applied. Starting from `enabled`, `systemctl preset` removed both symlinks
  (evidence/firstboot-preset-test.txt, step b). What applied the presets after %post was not identified.
  It was not systemd's own first-boot preset: that boot's journal shows `ConditionFirstBoot=yes` unmet
  (evidence/firstboot-why-services-disabled.txt).
- Fix: 10-lab-mgmt-network.preset. With it, `systemctl preset` enables both from `disabled` and keeps them
  enabled (steps c and d), and after one reboot both came up from boot. Before that file existed, the
  first enable was done once as root on the serial console at about 07:47Z
  (`systemctl enable --now NetworkManager.service sshd.service`).

### 6.3 Initial setup
- initial-setup.service started on tty7 at first boot although the kickstart says `firstboot --disable`
  (the Qubes installer enables it), and it waited for a click. The orchestrator completed it with QMP input
  while this lane was down (install/orch/qmp.sh, vm/orch-shot-*.png, about 07:24-07:35Z). It finished at
  07:35Z, is now disabled, and did not run after the reboot.
- Its Salt step logged `[salt.pillar][CRITICAL] Specified ext_pillar interface qvm_features is unavailable`
  at 07:29Z, and the same for qvm_prefs and qvm_tags (twice each). Even so, the template fedora-44-xfce and
  default_template were installed. Source: dom0's Salt log as shown in an orchestrator console session in
  logs/serial-firstboot.redacted.log.

### 6.4 The first-boot launcher unit ended with status 2
- I edited tools/launch-qemu.sh in place (section 6.6) while the first-boot launcher was still waiting for
  QEMU. After the clean poweroff, QEMU exited with rc=0 at 08:00:19Z (launcher record). bash then resumed
  reading the changed file at a shifted offset and stopped with `syntax error near unexpected token 'then'`,
  so the unit's status is 2. The guest had already shut down cleanly (`reboot: Power down`,
  `(XEN) Entering ACPI S5 state`), and no second QEMU started (evidence/firstboot-poweroff.txt).

### 6.5 Corrected checks
- offline-check.sh run 1 failed because it expected the generic Linux partition type for /boot, while
  anaconda used XBOOTLDR. Fixed to accept both; run 2 passes (evidence/offline-check.attempt1-boot-partition-type.txt,
  evidence/offline-check.txt).
- Preset test run 1 started its control from `disabled`, so it could not show the vendor preset acting. Run 2
  starts from `enabled` (evidence/firstboot-preset-test.attempt1-control-started-disabled.txt,
  evidence/firstboot-preset-test.txt).
- Launcher redaction test: in runs 1 and 2 the harness's own sed filter was the baseline process, and in
  run 2 the new filter exited at once (RUN unset). Run 3 is clean (evidence/launcher-redaction-test.txt).

### 6.6 The disk serial in the host process list
- launch-qemu.sh piped QEMU's stderr through `sed -e "s/<serial>/<serial>/g"` for the whole QEMU run, with
  the real serial in sed's argument list, and target-check.sh used a sed the same way for a moment. Now
  launch-qemu.sh's filter reads TARGET_SERIAL itself (perl), and target-check.sh uses a bash parameter
  expansion. Test with no QEMU running: baseline 0; old filter 1 process with the serial in its arguments;
  new filter 0. target-check.sh output is unchanged (8 identical lines). Diff:
  evidence/launcher-redaction-fix.diff.
- Still open: QEMU's own `-drive file=/dev/disk/by-id/...` argument names the serial while QEMU runs, and
  `readlink -f` on the by-id link shows it for milliseconds. A fix for future launches: open the device in
  the launcher and pass it with `-add-fd` (`file=/dev/fdset/N`). It is not changed here because it cannot
  be tested without another QEMU launch. The edited launcher has not started QEMU since the change.

### 6.7 tools/serial-shell.py removed
- My serial tool stalled on Xen's `\r\r\n` line endings: it ran the enable command but never saw its end
  marker. dom0 SSH replaced it.

## 7. Verifications

| Check | Command | Result | Evidence |
|---|---|---|---|
| ISO integrity | `sha256sum`; `gpg --verify` | sha256 13bc750b...6776 matches; good signature, Qubes OS Release 4.3 Signing Key | evidence/iso-verify-resume.txt |
| Kickstart valid | `ksvalidator -v F41` (podman) | published and installer copies pass; an invalid-option control fails | evidence/ksvalidator-published.txt, evidence/ksvalidator-installer-and-negative.txt |
| Target safe to write | tools/target-check.sh | TARGET-CHECK OK: one by-serial link, no md member, mount or swap | evidence/target-check-resume.txt |
| Install | launcher and serial log | "Complete!", "reboot: Power down", ACPI S5; QEMU rc=0 | evidence/installer-serial-summary.txt, evidence/launcher-install-20261209T063739Z.txt |
| First boot | over dom0 SSH | qvm-ls, template list, qubes-prefs, `rpm -q xen-hypervisor kernel qubes-core-dom0`, `xl info` (nested under KVM) | evidence/firstboot-dom0-checks.txt |
| DHCP and sshd | nmcli, ip, ss | lease on enp0s2 from QEMU's user network; sshd on port 22 | evidence/firstboot-dom0-checks.txt, evidence/reboot-dom0-checks.txt |
| UpdateVM | qvm-create, qubes-prefs, qvm-start, qvm-run | update-lab, netvm none, updatevm; started in 8 s | evidence/firstboot-update-lab.txt |
| Preset fix | `systemctl preset` without and with the lab file | disabled without, enabled with | evidence/firstboot-preset-test.txt |
| Reboot | `systemctl reboot`, wait for a new boot_id over SSH | services, DHCP, SSH, autologin and Qubes state come up from boot | evidence/reboot-dom0-checks.txt |
| Clean poweroff | `systemctl poweroff` | guest power down, QEMU rc=0 | evidence/firstboot-poweroff.txt |
| Offline from Debian | `sudo tools/offline-check.sh` | 6 PASS: loader present; no fallback; ESP grub.cfg finds /boot by UUID; Xen `console=com1 com1=115200,8n1`; dom0 `console=hvc0`; no console=none, rhgb or quiet | evidence/offline-check.txt |
| NVRAM writers | `rpm -qp --scripts --triggers --filetriggers` on all 1384 ISO RPMs and the lab openssh RPM | no script writes NVRAM; xen-hypervisor's %post runs `efibootmgr -v` (read only) to pick where to copy xen.efi; no shim on the ISO; positive control: 37 packages mention systemctl | evidence/rpm-scriptlets-nvram-check.txt |
| Debian unaffected | `cat /proc/mdstat` against the start of the run | unchanged (diff exit 0); /, /boot, /boot/efi and swap still on the md disk | evidence/mdstat-start.txt, evidence/mdstat-end.txt |
| QEMU never opened the md disk | launcher records | in all 5 launches QEMU held only the target node (nvme0n1 in this boot) plus the ISO, oemdrv.img and OVMF files; md_member_disks=/dev/nvme1n1 | evidence/launcher-*.txt |

The host's EFI variables were never touched: the installer wrote only the VM's private copy
vm/OVMF_VARS.fd, and no step ran efibootmgr on the host.

## 8. Commits, patches and artifacts

- Commits: none. Patches: none. This lane changes no upstream source.
- Artifacts (sha256):
  - ks/ks.cfg `28f77887c723d1fe3adcab29a35b81b2611a1d41a265fa36a56241b6d2324a1a` (published copy: the user password hash reads @USER_PASSWORD_HASH@)
  - ks/authorized_keys `238ac156f0e14f7f8ee6f3d4831f16a0de2021074e5d1346cae055b58ea4d83f` (public key)
  - ks/oemdrv-grub.cfg `a971c268e2eec09b1cdf0f95d4fffa3a6ebd7ac3d10f1a9dc2ad7416743af939`
  - vm/oemdrv.img `cb7175762f8976ecfc4d5d58443cddfb90ea84d707f158e0d2aa482f22eed5fb` (the kickstart disk the installer read)
  - tools/launch-qemu.sh `5174e801dc779842ad18714c78bbacd6c1a35ad26426d0c000cbc868b49a0b7c`
  - tools/target-check.sh `73330d50da9cc14389fa29546466a39ebcb8673396129dfc9e27f719bef733a4`
  - tools/offline-check.sh `53743ef3a90e5daae2dc1964722fc2e7dfdac7614763714ad79a6ed93f9e7a45`
  - tools/disk-lock.sh `01bc34e0193f136f258f384de9c30a49d36cebbeb0f317ac9b6c5041c396d030`
  - tools/build-oemdrv.sh `632ce351096abf5cd8b278e12499dbfe75d3ced0276f18805b33171977e5cb48`
  - tools/Containerfile `18322b7c4a3fc0a3b27da73663250cda330b6a19b9f0bd9b28d54809d3789981`; image localhost/lending-install-tools `f8b15dea3e99f64cf94dac962a66efbfbccfa4a378348886b4c8935cd53fc74f`
  - logs/serial-install.log `c03137f592385ecf9096426f1dc921e9e0b46cce02926423e8949eed9d64676b`
  - logs/serial-firstboot.redacted.log `47838d3ba27f38d3eec5c959ed184d2b42be953e09f13058d0fed0f728922770`
- Private, never publish: logs/serial-firstboot.log (raw, holds the leaked old password), secrets/,
  and vm/ (oemdrv.img and oemdrv-stage/ks.cfg hold the hash of the old, rotated password; it also holds
  the OVMF variables, the offline ESP and /boot copies, and screenshots).

## 9. Not done

- The bare-metal boot is the orchestrator's step. Not tested here: the physical NIC (I210, igb driver), the
  the provider's iPXE `sanboot` of the loader path, and the provider's serial console. In QEMU the NIC was QEMU's igb model
  (an 82576, also driven by igb).
- dom0 and the template carry the R4.3.2 ISO package versions. No updates were applied: dom0 has no
  internet path in this layout, and update-lab has no netvm by design.
- /root/ks-post-lab.log on the installed root holds the %post trace, including its own efibootmgr
  scriptlet check. It was not read: it is on the root thin LV, and reading it offline would need host LVM
  activation. The ISO-wide scriptlet scan in section 7 stands in for it.

## 10. Open risks

- COM port: if the provider's serial-over-LAN is on COM2, the console goes blank after GRUB (section 2).
- Secure Boot must be off (no shim).
- fwupd with the UEFI capsule plugin is installed (fwupd, fwupd-efi, fwupd-plugin-uefi-capsule-data,
  fwupd-qubes-dom0). Applying a firmware update writes EFI variables, so do not run firmware updates on the
  the provider's host. efibootmgr is installed, but no package script calls it with a write option.
- The Qubes vendor preset still disables every service without an `enable` line whenever presets are
  applied. The lab file covers NetworkManager and sshd only.
- The disk lock and host lvm2 (section 3).
- The serial in QEMU's arguments during any future launch (section 6.6).
