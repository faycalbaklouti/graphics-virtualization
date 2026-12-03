# Guest-owned buffers: build evidence, not a working Xen implementation

No guest-buffer export patch is shipped here. A [scratch build](evidence/compile-probe.txt) of `qubes-virtgpu-host` at `b81683f9` passed its nine protocol tests both with and without the Xen feature, including after selecting `rutabaga_gfx` 0.1.90. A separate compile probe type-checked the proposed vm-memory export interface with its corrected import. It did not run the server, export a buffer, or prove the lifetime of a mapping.

| Observation | What it establishes |
|---|---|
| [Two disposable PVH guests shared eight expected pixel bytes through a grant](../../evidence/xen-grant.txt). The separate stock DMA-BUF export returned `EINVAL`. | The grant was usable by that guest peer; export was not successful on that setup. |
| With the experimental guest kernel on the **receiving** disposable only, [the same export returned a 4096-byte DMA-BUF](../../evidence/private-dmabuf-guest-kernel-receiver.txt) in three runs. The [stock receiver on that lab](../../evidence/private-dmabuf-stock-receiver.txt) again returned `EINVAL`. | A PVH domain running that kernel can export a page granted to it. The GPU server runs in dom0, a PV domain on that lab, and no consumer imported the buffer. |
| [A selected guest opened a real virtio DRM node](../../evidence/private-xen-drm.txt) and fetched the CROSS_DOMAIN capability. | Control traffic worked. No graphics buffers were presented or compared through that node. |
| The maintained [rutabaga guest-blob change](https://github.com/magma-gpu/rutabaga_gfx/pull/81) and the proposed [vm-memory export interface](https://github.com/rust-vmm/rust-vmm/pull/181) address parts of the path. | Build compatibility is not runtime interoperability. Guest-owned exports and host-owned native-buffer imports require different evidence. |

For a drawing result, a renderer must keep the backing mappings valid until their consumers finish, and the relevant domains must agree on how a buffer is shared and released. Neither was verified in these builds. The [roadmap comparison](../../docs/roadmap-status.md) lists the remaining acceptance checks. The planned independent review of the broader source-analysis draft was incomplete; there is no security advisory or vulnerability claim here.

**Inputs to the build comparison:** Qubes server `b81683f9b12d2e6aa3713da060af6aea92660d7b`; rutabaga versions `0.1.85` and `0.1.90`; vm-memory `0.18.0` from the lockfile and the proposed Qubes `os-handle` revision `22ad377cdf4324b8bee8d84e11a37a16f1e52752`; vhost `0.17.0`, vhost-user-backend `0.23.0`, and virtio-queue `0.18.0`. Those Git revisions are public source references, not identifiers for lab infrastructure.
