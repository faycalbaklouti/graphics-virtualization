# Test backend for one qube

`qubes-virtgpu-selection` reads a qube's `lab.virtgpu` feature through the existing Qubes Admin API. Its value must be `MODE:UUID` for **this** qube. Qubes copies feature values when creating a disposable; a copied value names the original qube, not the new one. Bare modes from earlier revisions are rejected. The query prints `DOMAIN_ID cross-domain` or `DOMAIN_ID native` only for an opted-in, running guest. It returns a nonzero status for missing, copied, disabled or unsupported settings. This is a lab feature, not an upstream Qubes property. Checking it does not attach hardware.

`qubes-virtgpu-lab` starts the existing `qubes-virtgpu-host` executable with a socket layout compatible with the optional `--per-domain-sockets` Xen frontend patch. The launcher accepts one GPU per active domain. It rejects dom0, requires an administrator-supplied private runtime directory, and refuses to replace an existing domain's directory or socket. It runs in the foreground; termination of the launcher stops its server and removes its socket.

| Mode | Capsets passed to the server | Intended use |
|---|---|---|
| `cross-domain` | `cross-domain` | Wayland transport only; no native GPU commands |
| `native` | `cross-domain,drm` | A lab with a compatible real render node **and** working native buffer support |

Example of **selection only** in a test admin domain:

```sh
qvm-features my-test-qube lab.virtgpu "cross-domain:$(qvm-prefs my-test-qube uuid)"
sh components/virtgpu-host/qubes-virtgpu-selection my-test-qube
qvm-features --unset my-test-qube lab.virtgpu
```

Example of **server startup only** in an isolated backend test environment with the executable on `PATH`:

```sh
runtime=$(mktemp -d)
sh components/virtgpu-host/qubes-virtgpu-lab "$runtime" 17 0 cross-domain
# Stop the launcher, then remove the now-empty private runtime directory.
```

These two commands are deliberately **not** automatically chained: an administrative lifecycle hook must bind selection to the running domain and stop the server before Xen can reuse the ID. A feature change does not tear down an already running process and a socket does not reserve guest MMIO. There is no new qrexec policy or blanket permission to use the Admin API. Read the [Xen prerequisites](../../docs/xen-integration.md) before considering a device attachment.

**Clean stop on the private ISO lab:** the original launcher returned status 1 on a requested `SIGTERM`. Its process and socket went away, but systemd retained the transient unit as failed and refused to start a later unit with that name. The launcher now treats `SIGTERM` as a normal stop; cleanup still reports a failure if it cannot remove its owned directory. In the [repeat live run](../../evidence/cpu-frame-blocked-receipts.tar.xz), the server started for the manually selected guest, answered the guest's capability query, and its unit was `not-found` after stopping. This fixes repeat use of the launcher, not automatic backend lifecycle management.
