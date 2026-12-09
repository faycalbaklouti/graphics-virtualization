# Nested Xen test bed for memory lending (round 1)

**Outcome:** on the AMD build host, a KVM VM boots unpatched Xen staging `2886b63d` with a stock Debian 13 PV dom0 and the round-1 libxl tools of the [staging series](../../components/xen-pvh-layout/staging/README.md), with no manual step. A PVH borrower with `shm_size=1G` gets a 1 GiB window: its kernel's memory map shows the range reserved above RAM, and XenStore has `shm_base` and `shm_size`. A control borrower without the virtio entry has neither. **Nothing was lent:** the lending hypervisor and dom0 kernel have not run here, no virtio backend ran, and the borrower's driver did not probe the device. This is Xen nested under KVM, not Qubes.

The [lane's handoff](HANDOFF-prep.md) (published copy) has the full layout, the boot entries and the procedure for swapping in a new `xen.gz` and dom0 kernel.

## The test bed

- **VM:** q35 with `-enable-kvm -cpu host` (nested SVM), 8 vCPUs, 16 GiB in two NUMA nodes, one virtio-blk disk, no NIC, no display, no TCP listener on the host or in dom0.
- **Xen:** `console=com1 com1=115200,8n1 dom0_mem=6G,max:6G loglvl=all guest_loglvl=all`, default Kconfig (on staging `CONFIG_DEBUG=y`).
- **dom0:** Debian 13 with its stock kernel `6.12.121+deb13-amd64`, 154 packages installed by mmdebstrap with every signature checked, the Xen tools under `/usr`, and the units xenstored, xenconsoled, xen-init-dom0, xendomains and xen-watchdog. Root has no password; the only way in is one `sshd -i` per connection over a virtio-serial port, with the lab key.
- **Borrower:** [`borrower/borrower.cfg`](borrower/borrower.cfg): PVH, 1024 MiB, 2 vCPUs, `virtio = [ "type=virtio,device16,transport=mmio,shm_size=1G,backend=0,grant_usage=1" ]`; [`borrower/borrower-nowindow.cfg`](borrower/borrower-nowindow.cfg) is the same without the virtio entry. Its kernel is the [guest kernel bundle](../../components/guest-kernel/BUILD.md#a-rebuild-for-the-memory-lending-work)'s `vmlinuz`, with a busybox initrd made by [`borrower/build-initrd.sh`](borrower/build-initrd.sh) from [`borrower/init`](borrower/init).
- **Scripts:** [`run-vm.sh`](run-vm.sh) starts the VM (`--fresh` for a new overlay; it refuses below 20 GiB of free memory), [`vm-ssh.sh`](vm-ssh.sh) runs a command in dom0 and passes stdout, stderr and the exit status through byte for byte, [`stop-vm.sh`](stop-vm.sh) powers off cleanly, [`borrower/run-borrower.sh`](borrower/run-borrower.sh) starts, records, destroys and checks a borrower, and [`borrower/check-window.py`](borrower/check-window.py) is the window check. [`bin/rec`](bin/rec) writes each evidence file with its command line and `# exit=N`.

## Results (2026-12-09)

| Check | Result | Evidence |
|---|---|---|
| Sources: hypervisor from plain staging `2886b63d`, tools from libxl round 1 `dedf8c3055` (no change under `xen/`) | `SOURCE CHECK PASS` | [`evidence/source-check.txt`](evidence/source-check.txt) |
| Xen build (`make dist-xen`, `make dist-tools`), rootless podman, 6 CPUs, 12 GiB, no network | exit 0, 0 compiler warnings | build log in [`evidence/receipt.tar.xz`](evidence/receipt.tar.xz) |
| Image build, and its negative control with Debian's retired keys | exit 0, `e2fsck` clean; the control is refused (`SIGNATURE CONTROL PASS`) | [`evidence/image-signature-control.txt`](evidence/image-signature-control.txt); build log in the receipt |
| Cold boot to dom0, no manual step | `run-vm.sh --fresh --wait` exit 0 in about 12 s; the ready line lists the units active | [`evidence/vm-boot.txt`](evidence/vm-boot.txt), [`evidence/serial-boot1.log`](evidence/serial-boot1.log) |
| `xl info` | `xen_version 4.23-unstable`, changeset `git:2886b63d36`, the command line above, `virt_caps pv hvm hap gnttab-v1 gnttab-v2`, `nr_nodes 2` | [`evidence/dom0-xl-info.txt`](evidence/dom0-xl-info.txt) |
| Transport, byte for byte against `bash -c` on the host | `TRANSPORT TEST PASS`, 9 cases: terminated and unterminated output, three trailing newlines, empty output, NUL, CR and 0xff bytes, stderr with exit 3, 1,988,895 bytes, 1 MiB of random stdin, `false`; a control with different bytes is reported as different | [`evidence/transport-test.txt`](evidence/transport-test.txt) |
| PVH borrower with the window | the kernel's E820 shows `[mem 0x0000000100000000-0x000000013fffffff] device reserved` above RAM (which ends at `0x40000000`); XenStore `backend/virtio/1/0` has `shm_base = "0x100000000"`, `shm_size = "0x40000000"`; `xl destroy` exit 0 and nothing left; `WINDOW CHECK PASS` | [`evidence/borrower-window-run.txt`](evidence/borrower-window-run.txt), [`evidence/borrower-window/`](evidence/borrower-window/) |
| Control borrower without the virtio entry | no 1 GiB reserved range, no backend; `WINDOW CHECK FAIL`, exit 1, as required | [`evidence/borrower-nowindow-run.txt`](evidence/borrower-nowindow-run.txt), [`evidence/borrower-nowindow/`](evidence/borrower-nowindow/) |
| Clean power-off, twice | dom0 shuts down, `(XEN) Entering ACPI S5 state.`, QEMU reports a guest shutdown and exits 0 | [`evidence/vm-poweroff-1.txt`](evidence/vm-poweroff-1.txt), [`evidence/vm-poweroff-2.txt`](evidence/vm-poweroff-2.txt) |
| One-time `control` boot entry, then back to `lab` | `grub-reboot control` boots the control entry once; afterwards the default applies again (a third boot was not run) | [`evidence/grub-reboot-control.txt`](evidence/grub-reboot-control.txt), [`evidence/vm-boot2-control.txt`](evidence/vm-boot2-control.txt) |
| Memory gate | with a stub `free` reporting 10 GiB, `run-vm.sh` refuses with exit 1 and starts no QEMU | [`evidence/run-vm-memory-gate-control.txt`](evidence/run-vm-memory-gate-control.txt) |

## What this does not show

- No lending: neither the lending hypervisor nor the privcmd dom0 kernel nor the swap procedure has run. The only other boot entry tested, `control`, has files identical to `lab`.
- No virtio backend ran. The borrower's virtio-mmio XenBus driver is a module that the busybox initrd does not load, so the device was not probed, and XenStore shows the backend in state 1.
- The tools are round 1 of the libxl series (`dedf8c3055`), not round 3.
- The PV dom0 sees one NUMA node while Xen sees two, so `move_pages(2)` between nodes cannot run from this dom0.
- The guest kernel does not claim the window: it lists no reserved range above 1 MiB in `/proc/iomem`, so a later allocation could reach `0x100000000` unless a driver claims the window first.
- The `debian-native` recovery entry was not booted.

## Reproduce

On the build host, in `/srv/qubes-lab/runs/lending.QfgOPc8i/nested` (the scripts use that path):

```sh
./run-vm.sh --fresh --wait
./vm-ssh.sh 'xl info'
borrower/run-borrower.sh borrower.cfg evidence/<run>/borrower
./stop-vm.sh
```

The image, its build scripts, the Xen build scripts and the lab keys (`image/`, `xen-build/`, `build/`, `keys/`) are not published in this pass; the image holds lab SSH host keys. The files the VM boots are named by SHA-256:

| File | SHA-256 |
|---|---|
| `xen-build/xen.gz` (xen-syms build ID `01a3d445f3cd448f64b22e4759694d11b6dc09f9`) | `9005d384d7f01033c9bfff22362961fce597974cc8955d1cc08b96b3fa48de31` |
| `xen-build/xen-dist.tar.gz` (hypervisor and tools install trees) | `ecaeac633a0cdb0b3c0cac7a95994d5027ce572164043d6b2b04dcc6b2fe1998` |
| `libxenlight.so.4.23.0` (build ID `2cf948367385a9efa21153a77fa4140e5cdd7b22`) | `843fb411c738665a8b18001d4e72a6ecd05d43f586d8740a1db5d4cf08cc37a5` |
| `xl` (build ID `e148e3d1642935ee2b34f2b27d311ff594ecd9fe`) | `6ea3628e433e60aab0004503809a5d3b781476c0c5b0288272a630b1f0d94f63` |
| `image/base.qcow2` (dom0 disk, read-only) | `50763d81468ad1507915005fec9bc46fbf00277d04c1d1a8da0f8f99de03018e` |
| `borrower/vmlinuz` (the guest bundle's) | `29118d16db22fb8fa17e64e83fbbc8269ee88a2b6de28d64baf12a7022b64105` |
| `borrower/initrd.cpio.gz` (busybox-static `1:1.37.0-6+b9`) | `3c78001fa08d3703170d7ebaaf64b2214e02086ceffdae55c034f777575b00c2` |

## Source pins

| | |
|---|---|
| Hypervisor | Xen staging `2886b63d36d2f51884bd70c3d6af10740657988f` (committed 2026-12-08, read 2026-12-09), unpatched |
| Tools | libxl round 1, `dedf8c3055209a6a2f4f27c09db476e00889aeff`, tree `acce089403a8ca5bc4e7f2b91b1be3ebc22de7e2` (its patches are in the [staging receipt](../../components/xen-pvh-layout/staging/evidence/receipt.tar.xz)) |
| dom0 | Debian 13, kernel `6.12.121+deb13-amd64`, GRUB 2.12-9+deb13u4 |
