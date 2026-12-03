# Trying the GPU opt-in on an independent test hypervisor

This is for a **separate test machine** installed from the Qubes R4.3.2 ISO. Do not use it on a dom0 that anyone relies on. Nothing here replaces a packaged file. The private ISO lab used **`virtxend.service`**: the running `virtxend` mapped `libvirt_driver_libxl.so`, while `libvirtd.service` and its sockets were inactive. An earlier version of these instructions incorrectly assumed the monolithic daemon. Always establish which process owns the driver before installing a drop-in.

## What the ISO has, and what to use

| ISO package | Use |
|---|---|
| `libvirt-daemon-driver-libxl-10.5.0-3.fc41` | Replace only its module, `libvirt_driver_libxl.so`, with the rebuilt one below, through `LIBVIRT_DRIVER_DIR`. |
| `qubes-core-dom0-4.3.51-1.fc41` | Add [`xen-user.xml`](xen-user.xml) as `/etc/qubes/templates/libvirt/xen-user.xml`. This is Qubes' documented way to extend the libvirt template. It contains the same rule as the core-admin patch and was tested against core-admin `v4.3.51`. |

**The libvirt 12.8.0 build does not load into 10.5.0-3.** Its module needs the symbol version `LIBVIRT_PRIVATE_12.8.0`, which libvirt 10.5.0-3 does not define, and `dlopen` fails. A libvirt driver module only works with the libvirt version it was built from.

Rebuilt modules, on the build host in `/srv/qubes-lab/runs/virtgpu.9xi0drYu/libvirt-config/artifact/libvirt-10.5.0-3.virtgpu1.fc41/`:

| File | SHA-256 | Use it with |
|---|---|---|
| `no-capability/libvirt_driver_libxl.so` | `998adeaae374df9f47946c0bdab6f89619f6d7986bd8186280e3601922a41414` | The ISO's own Xen tools. An opted-in qube is refused with an error. Start with this one. |
| `capability/libvirt_driver_libxl.so` | `3f42306051d85aa93212e572f9c82fadd7fb59fb467e48e807e45f754dd386c7` | **Only** with the xen-pvh-layout tool libraries loaded into libvirtd. It has the same ABI as the stock libxenlight, so nothing stops it from loading next to the stock library, which would publish the GPU without an address. |

Provenance: `BUILD-INFO.txt` and `evidence/` next to the modules. In short, the module comes from Qubes' own `libvirt.spec` at tag `v10.5.0-3`, with one added patch, [`../10.5.0-3/0020-libxl-add-a-virtio-GPU-to-PVH-domains.patch`](../10.5.0-3/0020-libxl-add-a-virtio-GPU-to-PVH-domains.patch). The tarball signature and every patch hash are checked, as are the Qubes `xen-devel` 4.19.6-6 signatures. `%prep` and the configure step are the spec's own; only the build target was narrowed to this module.

On the build host, against the official `libvirt-libs`, `libvirt-daemon` and `libvirt-daemon-driver-libxl` 10.5.0-3 RPMs, both modules needed only `LIBVIRT_PRIVATE_10.5.0`, loaded with `RTLD_NOW`, and registered. The monolithic `libvirtd` also loaded them in that container, then disabled the driver because there was no Xen. **Separate live check:** on private Xen, `/proc/<virtxend-pid>/maps` showed the no-capability module alongside the original system libxenlight.

## Before you start

- The capability module needs the xen-pvh-layout tool libraries ([`../../xen-pvh-layout`](../../xen-pvh-layout/README.md)). They are built from Xen 4.19.6-6, but the ISO ships Xen 4.19.5-2. Check with that component whether its libraries may run against the ISO's hypervisor, or update the test machine's Xen to 4.19.6-6 first.
- A guest can use the device only with the rest of the stack: the guest kernel with `CONFIG_VIRTIO_MMIO_XENBUS` and `CONFIG_XEN_VIRTIO_FORCE_GRANT` ([`../../guest-kernel`](../../guest-kernel)), and xen-vhost-frontend plus qubes-virtgpu-host for that qube in dom0. Without them, the steps below test only the configuration: what libvirt accepts, and what libxl writes to XenStore.
- Qubes adds `nomodeset` to the kernel options, and the guest's `virtio_gpu` then refuses the device. Set `qvm-features <qube> no-nomodeset 1` on the test qube.
- Do not update libvirt while the drop-in is active: a module from another libvirt version does not load, and then no qube can start. Remove the drop-in first.

## Deploy

As root in the test machine's dom0, with the module copied there and checked against `SHA256SUMS`:

```sh
set -e
lab=/opt/virtgpu-lab
test ! -e /etc/qubes/templates/libvirt/xen-user.xml    # do not replace an existing user template
rpm -q libvirt-daemon-driver-libxl                       # must print ...-10.5.0-3.fc41
install -d -m 0755 "$lab/connection-driver"
for f in /usr/lib64/libvirt/connection-driver/*.so; do ln -s "$f" "$lab/connection-driver/"; done
rm "$lab/connection-driver/libvirt_driver_libxl.so"
install -m 0755 no-capability/libvirt_driver_libxl.so "$lab/connection-driver/"
install -D -m 0644 xen-user.xml /etc/qubes/templates/libvirt/xen-user.xml
systemctl is-active virtxend
test ! -e /run/systemd/system/virtxend.service.d/80-virtgpu-lab.conf
mkdir -p /run/systemd/system/virtxend.service.d
printf '[Service]\nEnvironment=LIBVIRT_DRIVER_DIR=%s/connection-driver\n' "$lab" \
    > /run/systemd/system/virtxend.service.d/80-virtgpu-lab.conf
systemctl daemon-reload && systemctl restart virtxend
```

Run this on an idle, dedicated lab. Check what the Xen daemon actually loaded:

```sh
pid=$(systemctl show --property MainPID --value virtxend)
awk '{print $6}' /proc/$pid/maps | grep -E 'libvirt_driver_libxl|libxenlight' | sort -u
```

The output must name `/opt/virtgpu-lab/connection-driver/libvirt_driver_libxl.so`. Start an existing qube to see that nothing else changed.

## Test, refusal first

```sh
qvm-create --class AppVM --label red --property virt_mode=pvh --property netvm= gpu-test
qvm-features gpu-test lab.virtgpu "cross-domain:$(qvm-prefs gpu-test uuid)"
qvm-start gpu-test     # expected to fail: "virtio video for PVH domains requires libxl support ..."
qvm-features --unset gpu-test lab.virtgpu && qvm-start gpu-test && qvm-shutdown --wait gpu-test
```

Only once the xen-pvh-layout libraries are installed, for example in `/opt/virtgpu-lab/xen-pvh-layout/lib64`, switch to the capability module. Add a second line, `Environment=LD_LIBRARY_PATH=/opt/virtgpu-lab/xen-pvh-layout/lib64`, to the drop-in and restart `virtxend`. Then repeat the `maps` check: libxenlight **must** come from that directory. Then:

```sh
qvm-features gpu-test lab.virtgpu "cross-domain:$(qvm-prefs gpu-test uuid)"
qvm-features gpu-test no-nomodeset 1
qvm-start gpu-test
domid=$(qvm-prefs gpu-test xid)
xenstore-ls -f /local/domain/0/backend/virtio/$domid       # type virtio,device16, transport mmio, base, size
xenstore-ls -f /local/domain/$domid/device/virtio-mmio     # the frontend directory
```

A disposable created from an opted-in disposable template copies the value but must not get a device: no `backend/virtio/<its domid>` entry.

## Revert

```sh
rm /run/systemd/system/virtxend.service.d/80-virtgpu-lab.conf /etc/qubes/templates/libvirt/xen-user.xml
systemctl daemon-reload && systemctl restart virtxend
qvm-remove -f gpu-test; rm -r /opt/virtgpu-lab
```
