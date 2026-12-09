<!-- Published copy of the nested lane's HANDOFF-prep.md (sha256 1039ba30f3b279598f6b32e61e388f46ea6460170639c98b5d3a4b24d51d43b0). The hosting provider's name is replaced in 1 line; nothing else is changed. Published next to it: run-vm.sh, vm-ssh.sh, stop-vm.sh, bin/, borrower/ (without vmlinuz and initrd.cpio.gz), and evidence/prep as evidence/ (xen-build.txt, image-build.txt and build-container.txt in evidence/receipt.tar.xz). Not published: keys/, image/, xen-build/, build/, SHA256SUMS-prep.txt (it lists key files) and evidence/prep/identifier-scan.txt (it holds the scan's own search patterns); the publication's own identifier scan replaces the latter. -->
# HANDOFF-prep: nested Xen test bed (lane nested-prep, run lending.QfgOPc8i)

**Status: PASS NESTED-PREP.** On the AMD build host, a KVM VM boots unpatched Xen staging `2886b63d` with a stock Debian 13 PV dom0 and the libxl lending-window tools, with no manual step. A PVH borrower gets a 1 GiB window. The window shows in the borrower's console and in XenStore. The VM powers off cleanly. A later lane only has to swap two things, the hypervisor and the dom0 kernel with its modules, using the procedure below.

All paths are relative to `/srv/qubes-lab/runs/lending.QfgOPc8i/nested` on the AMD build host. Every evidence file starts with the exact command line and ends with `# exit=N` (written by `bin/rec`).

## Sources used

| What | Value |
|---|---|
| Hypervisor | `xen-hv/`, a `git clone --shared` of `src/xen-staging`, detached at `2886b63d36d2f51884bd70c3d6af10740657988f` (unpatched staging, 2026-12-08). Default Kconfig, which on staging has `CONFIG_DEBUG=y`. |
| Tools | `xen/`, a `git clone --shared` of `src/xen-staging`, branch `lending` = `dedf8c3055209a6a2f4f27c09db476e00889aeff`. That is the libxl lane's round 1, the commit its `HANDOFF.md` named when this lane started, fetched from `libxl/xen` (`lending-r1`). Tree `acce089403a8ca5bc4e7f2b91b1be3ebc22de7e2`. The libxl round 2 (`libxl-fix`) was still in progress, and its HANDOFF.md still named round 1. |
| Proof | `evidence/prep/source-check.txt` (exit 0): both HEADs and the tree are checked. `git -C xen diff 2886b63d --stat -- xen/` is empty. The two exported libxl patches (sha256 `0cd8b419...`, `fb05dcde...`, as in the libxl handoff), applied to `2886b63d` with a scratch index, give the same tree. |
| Why two trees | `xl info` must report changeset `2886b63d`. The series changes nothing under `xen/`, so the hypervisor is built from the plain staging commit. The tools are built from the series commit. |

## Files and sha256

The full list is `SHA256SUMS-prep.txt` (every lane file except the two source clones, `run/`, the mutable overlay `image/dom0.qcow2` and this file). `xen-build/dist-SHA256SUMS.txt` lists the 322 files of the Xen install tree.

| File | sha256 | What it is |
|---|---|---|
| `xen-build/xen.gz` | `9005d384d7f01033c9bfff22362961fce597974cc8955d1cc08b96b3fa48de31` | unpatched staging hypervisor, `changeset git:2886b63d36`, xen-syms build ID `01a3d445f3cd448f64b22e4759694d11b6dc09f9` |
| `xen-build/xen-dist.tar.gz` | `ecaeac633a0cdb0b3c0cac7a95994d5027ce572164043d6b2b04dcc6b2fe1998` | both install trees merged: hypervisor plus tools (reproducible tar) |
| `xen-build/dist/usr/lib/x86_64-linux-gnu/libxenlight.so.4.23.0` | `843fb411c738665a8b18001d4e72a6ecd05d43f586d8740a1db5d4cf08cc37a5` | build ID `2cf948367385a9efa21153a77fa4140e5cdd7b22` |
| `xen-build/dist/usr/sbin/xl` | `6ea3628e433e60aab0004503809a5d3b781476c0c5b0288272a630b1f0d94f63` | build ID `e148e3d1642935ee2b34f2b27d311ff594ecd9fe` |
| `xen-build/xen-hv.config` | `1c417ef24bfd3a36e5cf60f1eea901ded7b27879e2432b4f858baaf8faa01283` | the hypervisor's `.config` |
| `image/base.qcow2` | `50763d81468ad1507915005fec9bc46fbf00277d04c1d1a8da0f8f99de03018e` | dom0 disk, read-only (0444); the VM runs on the overlay `image/dom0.qcow2` |
| `borrower/vmlinuz` | `29118d16db22fb8fa17e64e83fbbc8269ee88a2b6de28d64baf12a7022b64105` | the guest lane's kernel `7.4.0-rc4-next-20261127-virtgpu-guest`, equal to its manifest entry |
| `borrower/initrd.cpio.gz` | `3c78001fa08d3703170d7ebaaf64b2214e02086ceffdae55c034f777575b00c2` | static busybox (busybox-static 1:1.37.0-6+b9) and `borrower/init` |
| `borrower/borrower.cfg` | `2ba0cc71c6adb0408dad296a798c33050e70459bec7dcedd50bf4f9936ea0f9c` | PVH, 1024 MiB, 2 vCPUs, `virtio = [ "type=virtio,device16,transport=mmio,shm_size=1G,backend=0,grant_usage=1" ]` |
| `borrower/borrower-nowindow.cfg` | `4929bf670202b31e8a49dea1f0fd9cf8345651b8293a3699c08b25085d314225` | the same borrower without the virtio entry (control) |
| `run-vm.sh` | `b26371392a5bb8dc897a8192c1bb73d2b181b98303c5ae3d69d767cbf1749075` | starts the VM |
| `vm-ssh.sh` | `21065162bee04622bc7acb98989548a4900f736b1088f8449c06e2a902197ebc` | runs a command in dom0 |
| `stop-vm.sh` | `24866185f60ab5c9ce63f7001e542967219258af21b3a0d4c766e81479de71bf` | clean poweroff |
| `keys/id_ed25519.pub`, `keys/known_hosts` | `e5988caf...`, `4b8dbf4f...` | root login key (the private key `keys/id_ed25519` is 0600 and was never printed) and dom0's host key |

The scripts that build things are listed in `SHA256SUMS-prep.txt`:

- `build/Containerfile`
- `xen-build/build-xen.sh`, `xen-build/run-build.sh` and `xen-build/source-check.sh`
- `image/build-image.sh`, `image/customize.sh` and `image/files/*`
- `image/signature-control.sh`
- `borrower/init`, `borrower/build-initrd.sh` and `borrower/copy-kernel.sh`
- `borrower/check-window.py` and `borrower/run-borrower.sh`
- `bin/rec`, `bin/transport-test.sh`, `bin/dom0-facts.sh` and `bin/memory-gate-control.sh`

## What is in the VM

- **Machine:** q35, `-enable-kvm -cpu host` (nested SVM; `kvm_amd nested=1`, `npt=Y`), 8 vCPUs as 2 sockets of 4, and 16 GiB in two NUMA nodes of 8 GiB each. The disk is virtio-blk. There is no NIC, no display, and no TCP listener on the host or in dom0.
- **Disk:** an MBR disk of 32 GiB. Partition 1 is the ext4 root (UUID `41cd573d-9bc5-4892-94a7-a8d153fcc609`). Partition 2 is 4 GiB of swap (UUID `5d200cc0-b768-4438-a41f-51cd78a0dffe`). The boot code is GRUB 2.12-9+deb13u4 i386-pc.
- **Debian 13:** 154 packages (`image/packages.txt`), installed by mmdebstrap 1.5.7 in a rootless container. apt verified every package signature against Debian's archive keys (`debian-archive-keyring`). Included:
  - stock kernel `6.12.121+deb13-amd64`;
  - openssh-server, busybox, numactl and python3-minimal;
  - the Xen dist under `/usr`, with libs in `/usr/lib/x86_64-linux-gnu`, units in `/usr/lib/systemd/system`, and `/etc/default/xencommons` set to `XENCONSOLED_TRACE=guest`.
- **Enabled units:** xenstored, xenconsoled, xen-init-dom0, xendomains and xen-watchdog. Two staging units are installed but not enabled:
  - `xendriverdomain` would run `xl devd` in dom0, and is only for driver domains;
  - `xen-qemu-dom0-disk-backend` needs QEMU, which the image does not have. So there are no qdisk backends.
- **Command lines:**
  - Xen: `console=com1 com1=115200,8n1 dom0_mem=6G,max:6G loglvl=all guest_loglvl=all`
  - dom0: `root=UUID=41cd573d-... ro console=hvc0`
- **Access:** there are no passwords; root's password field is `!`. `ssh.service` and `ssh.socket` are masked. The only way in is `sshd -i`, run by `vport-sshd`, a small relay that starts one sshd per host connection. It runs on the virtio-serial port `lab.nested.ssh`. Root logs in with `keys/id_ed25519` only.
- **Host side** (`run/`, 0700): `serial.sock`, `ssh.sock` and `qmp.sock` are 0600. The console log is `run/serial-<UTC>.log`, also 0600; `run/serial.log` points to the newest one.

## Commands

```bash
cd /srv/qubes-lab/runs/lending.QfgOPc8i/nested
./run-vm.sh --fresh --wait   # new overlay on image/base.qcow2; refuses below 20 GiB available; waits for the dom0 ready line (900 s max)
./vm-ssh.sh 'xl info'        # any dom0 command; stdout, stderr and exit status pass through byte for byte
./vm-ssh.sh 'cat > /root/f' < f                                  # copy a file into dom0
borrower/run-borrower.sh borrower.cfg evidence/<run>/borrower   # start, record, destroy and check a borrower
./stop-vm.sh                 # systemctl poweroff in dom0, waits for QEMU's SHUTDOWN event and exit
```

- Without `--fresh`, `run-vm.sh` reuses `image/dom0.qcow2` with its changes.
- Rebuild the Xen pieces with `xen-build/run-build.sh` (writes `xen-build/`). It is network-less and capped at `--cpus 6 --memory 12g`.
- Rebuild the image with `image/run-build.sh`. It needs network for apt and makes new filesystem UUIDs and SSH host keys, and it rewrites `keys/known_hosts`. Its negative control is `image/run-signature-control.sh`.
- Rebuild the initrd with `borrower/run-build.sh`.

## Verification

| Check | Result | Evidence |
|---|---|---|
| Build container (Debian 13, digest-pinned base) | exit 0, image ID `5f049a7a5a11...`, the image used by the final Xen, image and initrd builds (`xen-build/BUILD-INFO.txt`) | `evidence/prep/build-container.txt` |
| Sources | exit 0, `SOURCE CHECK PASS` | `evidence/prep/source-check.txt` |
| Xen `make dist-xen` (xen-hv) and `make dist-tools` (xen) in rootless podman, `--cpus 6 --memory 12g --network=none` | exit 0, 0 compiler warnings; sha256 of `xen.gz` and the dist tarball as above | `evidence/prep/xen-build.txt`, `xen-build/BUILD-INFO.txt` |
| Image build (mmdebstrap, signatures verified) | exit 0; e2fsck clean | `evidence/prep/image-build.txt`, `image/BUILD-INFO.txt`, `image/customize-record.txt` |
| Signature negative control: the same source pinned to Debian's retired keys | apt (sqv) refuses with `Missing key ...`, then "repository ... is not signed"; mmdebstrap exits 25; `SIGNATURE CONTROL PASS` | `evidence/prep/image-signature-control.txt` |
| Borrower kernel and initrd | kernel sha256 equals the guest lane's manifest; initrd lists 6 entries | `evidence/prep/borrower-kernel.txt`, `evidence/prep/borrower-initrd.txt` |
| Cold boot to dom0, no manual step | `run-vm.sh --fresh --wait` exit 0 in about 12 s from launch; GRUB entry `lab`; ready line with xenstored, xenconsoled, xen-init-dom0 and vport-sshd active | `evidence/prep/vm-boot.txt`, `evidence/prep/serial-boot1.log` |
| `xl info` | `xen_version 4.23-unstable`; `xen_changeset ... git:2886b63d36`; `xen_commandline` exactly as above; `virt_caps pv hvm hap gnttab-v1 gnttab-v2`; `nr_nodes 2` | `evidence/prep/dom0-xl-info.txt` |
| `uname -r` | `6.12.121+deb13-amd64` (stock Debian) | `evidence/prep/dom0-uname.txt` |
| `xl list` | only Domain-0: 6144 MiB, 8 vCPUs | `evidence/prep/dom0-xl-list.txt` |
| NUMA | The PV dom0 sees one node: `numactl -H` gives "available: 1 nodes (0)", 8 CPUs and 5911 MB, and dmesg says "NUMA turned off". Xen sees two (`xl info -n`, distances 10/20). Recorded, not changed. | `evidence/prep/dom0-numa.txt`, `evidence/prep/xl-info-numa.txt` |
| Services, swap, sockets | 6 units active, no failed unit, `/dev/vda2` 4G swap active, no TCP/UDP listener | `evidence/prep/dom0-services.txt` |
| Transport, byte-exact against `bash -c` on the host | `TRANSPORT TEST PASS`, 9 cases: terminated, unterminated, three trailing newlines, empty, NUL/CR/0xff bytes, stderr with exit 3, 1,988,895 bytes, 1 MiB random stdin, `false`. A control with different bytes is reported as different. | `evidence/prep/transport-test.txt` |
| PVH borrower with the window | Console: kernel E820 `[mem 0x0000000100000000-0x000000013fffffff] device reserved`, and memmap `start=0x100000000 end=0x13fffffff type=Reserved`, above RAM, which ends at `0x40000000`. XenStore `/local/domain/0/backend/virtio/1/0`: `shm_base = "0x100000000"`, `shm_size = "0x40000000"`. `xl destroy` exit 0; the domain and its backend entries are gone. `WINDOW CHECK PASS`. | `evidence/prep/borrower-window-run.txt`, `evidence/prep/borrower-window/` (`console.txt`, `xenstore-ls.txt`, `xl-destroy.txt`, `after-destroy.txt`, `check-window.txt`) |
| Control borrower without the virtio entry | no 1 GiB Reserved entry, no backend; `WINDOW CHECK FAIL` with exit 1, as required | `evidence/prep/borrower-nowindow-run.txt`, `evidence/prep/borrower-nowindow/` |
| Clean poweroff | systemd stops units, unmounts and remounts `/` read-only ("All filesystems ... detached"), `reboot: Power down`, `(XEN) Entering ACPI S5 state.`; QMP `SHUTDOWN` `guest: true, reason: guest-shutdown`; QEMU exits; exit 0, twice | `evidence/prep/vm-poweroff-1.txt`, `evidence/prep/vm-poweroff-2.txt`, the two serial logs |
| One-time control entry | `grub-reboot control`, then a power cycle, boots `nested-prep: GRUB entry control`; afterwards `next_entry=` is empty, so the menu's `set default=lab` applies again (a third boot was not run) | `evidence/prep/grub-reboot-control.txt`, `evidence/prep/vm-boot2-control.txt`, `evidence/prep/control-boot/`, `evidence/prep/serial-boot2-control.log` |
| Memory gate | a stub `free` reports 10 GiB; `run-vm.sh` refuses with exit 1 and starts no QEMU | `evidence/prep/run-vm-memory-gate-control.txt` |
| No identifiers in the lane | 0 files hold this host's or this workstation's addresses, the AWS address or IDs, the provider's reverse DNS names, AWS keys or private-key blocks | `evidence/prep/identifier-scan.txt` |

## Swap procedure: a new xen.gz and a new dom0 kernel

GRUB's menu is static (`/boot/grub/grub.cfg`) and boots fixed file names. Never edit `/boot/control/`; it holds the unpatched staging `xen.gz` and the stock Debian kernel and initrd (sha256 in `image/customize-record.txt`). `/boot/lab/` holds the files under test; until the first swap they are copies of `/boot/control/`. `update-grub` is diverted to a stub, so a kernel package's hooks cannot replace the menu.

1. Start the VM and copy the hypervisor in:
   ```bash
   ./run-vm.sh --wait        # or --fresh to start from the built image
   ./vm-ssh.sh 'cat > /boot/lab/xen.gz.new && mv /boot/lab/xen.gz.new /boot/lab/xen.gz && sha256sum /boot/lab/xen.gz' < NEW/xen.gz
   ```
   Compare the printed sha256 with the source file, for example `xen/art/debug-y/xen.gz` of the xen lane, copied into your lane first.
2. Copy the dom0 kernel and its modules in. `KVER` is the kernel's release string, which is also its `lib/modules/` directory name (for example `...-privcmd-lending`).
   - From files:
     ```bash
     ./vm-ssh.sh "cat > /boot/vmlinuz-$KVER" < NEW/vmlinuz
     ./vm-ssh.sh 'tar -C / --keep-directory-symlink -xf -' < NEW/modules.tar   # members lib/modules/$KVER/...; /lib is a symlink to usr/lib
     ./vm-ssh.sh "depmod -a $KVER && update-initramfs -c -k $KVER"
     ```
   - Or from a Debian package: `./vm-ssh.sh 'cat > /root/k.deb' < NEW/k.deb`, then `./vm-ssh.sh 'dpkg -i /root/k.deb'`. The initramfs-tools hook writes `/boot/initrd.img-$KVER`.
   - Then:
     ```bash
     ./vm-ssh.sh "cp /boot/vmlinuz-$KVER /boot/lab/vmlinuz && cp /boot/initrd.img-$KVER /boot/lab/initrd.img && sync && sha256sum /boot/lab/*"
     ```
   - The new kernel needs everything this boot path uses:
     - PV dom0 (`CONFIG_XEN_PV`, `CONFIG_XEN_DOM0`) and `CONFIG_HVC_XEN`;
     - virtio-pci, virtio-blk, and `CONFIG_VIRTIO_CONSOLE` for the SSH port;
     - ext4 for `/`;
     - initrd support with zstd (`CONFIG_BLK_DEV_INITRD`, `CONFIG_RD_ZSTD`), because Debian 13's initramfs-tools compresses with zstd;
     - the Xen device drivers (evtchn, gntdev, privcmd, xenfs), built in or as modules.

     The privcmd lane's `art/dom0.config` fragment shows PV dom0, hvc0, virtio-pci/blk/console and the Xen device modules. It does not show ext4 or zstd initrd support; check the full config.
3. Boot the new files. `lab` is the default:
   ```bash
   ./stop-vm.sh && ./run-vm.sh --wait
   ./vm-ssh.sh 'xl info | grep -E "xen_changeset|xen_commandline"; uname -r'
   ```
   The serial log's first line after the menu names the entry, for example `nested-prep: GRUB entry lab`. The ready line lists the state of xenstored, xenconsoled, xen-init-dom0 and vport-sshd.

**Boot entries.** For a one-time boot, run `./vm-ssh.sh 'grub-reboot <id>'`, then `./stop-vm.sh && ./run-vm.sh --wait`. The boot after that returns to `lab`. To change the default for good, edit `set default=lab` in `/boot/grub/grub.cfg`.

| id | Xen | dom0 kernel and initrd | Use |
|---|---|---|---|
| `lab` (default) | `/boot/lab/xen.gz` | `/boot/lab/` | the positive run |
| `control` | `/boot/control/xen.gz` (unpatched staging) | `/boot/control/` (stock 6.12.121) | the old entry, unchanged |
| `stock-xen-lab-kernel` | `/boot/control/xen.gz` | `/boot/lab/` | control: unpatched Xen with the patched kernel |
| `lab-xen-stock-kernel` | `/boot/lab/xen.gz` | `/boot/control/` | control: stock kernel privcmd with the patched Xen |
| `debian-native` | none | `/boot/control/` | recovery without Xen; console on ttyS0 (not tested) |

**Tools.** The image's tools are staging plus libxl round 1. If the libxl lane's round 2 replaces that commit:

1. Fetch it: `git -C xen fetch ../libxl/xen lending` and `git -C xen checkout -B lending FETCH_HEAD`.
2. Update the pinned `C` and `T` in `xen-build/source-check.sh`.
3. Run `xen-build/run-build.sh`.
4. Either rebuild the image, or install the new tools into dom0:
   ```bash
   ./vm-ssh.sh 'tar -C / --no-overwrite-dir --keep-directory-symlink -xzf - && ldconfig' < xen-build/xen-dist.tar.gz
   ```

That also installs the new staging `xen.gz` under `/boot`, but not into `/boot/control/` or `/boot/lab/`.

The xen lane's `lending` branch (`c0b440145c`, read on 2026-12-09) does not change `XEN_DOMCTL_INTERFACE_VERSION` or `XEN_SYSCTL_INTERFACE_VERSION`. So these tools should work with its hypervisor, though that was not run here. Its tree also has a `tools-lend` worktree. If the lender test needs its tools or headers, build them from a tree that has both series, the same way.

## Not done or not tested

- The lending hypervisor, the privcmd kernel and the swap itself were not run. The only alternative boot tested is the `control` entry, whose files are identical to `lab`.
- No virtio backend runs. The borrower's virtio-mmio xenbus driver is a module (`CONFIG_VIRTIO_MMIO_XENBUS=m`) that the busybox initrd does not load, so the device was not probed. XenStore shows backend `state = "1"`.
- The `debian-native` recovery entry was not booted.

## Observations and risks

- **PV dom0 has no NUMA view.** Xen has two nodes, but dom0 has node 0 only, so `move_pages(2)` between nodes cannot be run from this dom0 as built.
- **The guest kernel does not claim the window.** It lists no E820 reserved range above 1 MiB in `/proc/iomem`, the window included, because without PCI it never inserts them. Its "Xen scratch" region is `0x40000000-0x47ffffff`. A later allocation from iomem could reach `0x100000000` unless a driver claims the window first.
- **One connection at a time.** QEMU serves one connection on `run/ssh.sock`. `vm-ssh.sh` keeps one multiplexing master and orders callers with `flock`. Do not reboot from inside dom0; use `stop-vm.sh` and `run-vm.sh`. A reboot leaves the master hanging until its keep-alive gives up (about 30 s).
- **No D-Bus.** `systemctl poweroff` prints "Failed to connect to system scope bus", because the minimal image has no D-Bus. It still powers off through systemd's private socket, and the serial logs show the orderly shutdown.
- **The watchdog can reboot a hung dom0.** `xen-watchdog` is enabled with xenwatchdogd's defaults. If dom0 stops for longer than that timeout, Xen reboots the VM. Run `systemctl stop xen-watchdog` while debugging hangs.
- **Rebuilds.** The Xen pieces were built three times and the image twice, after fixes to BUILD-INFO lines, the swap-file warnings, signed-by inference (`gpg`), the `update-grub` diversion and a duplicate udev link. All results above come from the final builds. The tools are bit-identical across the Xen rebuilds. The hypervisor's hash changes with each build, because it embeds the build date.
- **A leak that was caught.** At 07:44 UTC, one evidence file (`evidence/prep/identifier-scan.txt`) briefly held the AWS address, two AWS instance IDs and this workstation's address. They were the command line of the identifier scan itself. The file was deleted within a minute and never copied or published. The scan now reads those values from stdin, and its rerun found 0 matches in the lane.
- **Lab credentials.** `keys/id_ed25519` and the SSH host keys inside the images are lab credentials. Do not publish `keys/` or the qcow2 images.
