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

## Keeping guest memory mapped (patch 0003)

The server hands guest-backed buffers to rutabaga as raw pointers. Before [0003](0003-keep-guest-memory-mapped.patch) it dropped the vm-memory guard that maps each Xen grant in the same statement, so the pages were unmapped while rutabaga and the cross-domain rings still pointed into them. 0003 keeps the guards with the resource, detaches a resource from its contexts before releasing it, and refuses to replace backing that a context can see, so a guest cannot make the server keep earlier mappings without bound.

| Check | Without 0003 | With 0003 |
|---|---|---|
| `tests/guest_backing.rs`: a released buffer is detached from its context | fails: `Ok(OkNoData)` | passes |
| `tests/guest_backing.rs`: backing a context can see is not replaced | fails: `Ok(OkNoData)` | passes |
| All tests, native and cross-domain-only profiles, `--features xen` | 9 + 1 pass, 2 new fail | 9 + 1 + 2 pass; `cargo fmt --check` clean |
| Live, private Xen lab: server grant mappings while a guest buffer exists | [unchanged at 6](../../evidence/private-xen-frame-before-0003.txt) | [6 to 7, back to 6 on release](../../evidence/private-xen-frame.txt) |

Both servers come from this directory's `Containerfile` (`FEDORA=41`, `PROFILE=cross-domain`, `TRANSPORT=xen`); the only difference is the 0003 step. Pristine `b81683f9` plus 0001 to 0003 gave the tested tree exactly.

**Not changed:** no limit on how much guest memory one server keeps mapped, which is a policy decision; the panic in vm-memory 0.18.0 when a grant cannot be mapped; and the order of detach and release against virglrenderer in native builds, which needs a GPU to test. **Review:** both independent reviews of 0003 ended without a verdict (one provider safeguard stop, one run that produced no output), so the change has not had a completed independent review.
