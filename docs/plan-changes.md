# Plan changes that affect how to read the evidence

Three changes to the plan on 2026-12-11 change what some of the evidence means. Each section says what changed, why, and what it means for the results.

## A second AMD host

The first AMD GPU host has been unreachable since 2026-12-10 at about 14:05 UTC, after a cooling incident in its provider's datacenter.

A second server of the same model replaced it on 2026-12-11. Its alias is `amd2`. Both are RISE-S servers: an AMD Ryzen 7 9700X with an integrated Radeon GPU (PCI ID `1002:13c0`), 64 GB of ECC memory and two 512 GB NVMe disks. The second host is set up the way the first one was. Debian stays on one disk as the recovery system. Stock Qubes R4.3.2 is installed on the other disk with copies of this repository's [`qa/qubes-baremetal-install`](../qa/qubes-baremetal-install/README.md) tools, adapted to the host. One fix made there, for `target-check.sh`, is applied to this repository's copy.

What this means for the evidence:

- The acceptance criteria are the same on both hosts. A live run uses whichever host is up.
- Values that belong to one machine, such as disk identities, the network card and the IOMMU devices, are regenerated for the host that a run uses.
- Each run's evidence names its host by alias.
- Three inputs lived only on the first host: the updated install guide of update r7, the R4.3 merged KUnit log, and the r9 build with the private part of the lab key. The KUnit log was recovered byte for byte from an off-host backup. The install guide was rebuilt from the newest backup copy and the recorded corrections. r9 was rebuilt, as the next section says.

## Update r9 rebuilt off-host, with a new lab key

Update r9 is update r8 plus one dom0 change: `qubes-core-dom0` rebuilt with core-admin patch `0003`. The first host held r9's build trees and the private part of the lab key, and both were lost with it. r9 was rebuilt on the second build host from r8's bundle, the R4.3 inputs of core-admin `0003` and the backed-up build recipes.

Because the old private key is gone, r9's lab packages are signed with a new lab key, fingerprint `7406 F760 8848 0BD9 E8FA  7D24 BFE7 78D7 F452 0614`. Updates r7 and r8 keep the first key, fingerprint `483A 4C3E 8D82 CED2 BA2A  33DD E3CA CA4E 34FC B02F`. [r43-dom0-packages](../components/r43-dom0-packages/README.md) publishes both public keys and says which one signs which update.

What this means for the evidence:

- A dom0 that trusts only the first key refuses r9's repository. [Update r9](../components/r43-dom0-packages/evidence/r9/update-r9.md) shows this as a negative control.
- Apart from `qubes-core-dom0`, r9 holds r8's packages. The 93 lab-built ones have the same bytes as r8's from the main header to the end; only their signatures changed. The 2 Fedora packages are byte-equal to r8's and keep Fedora's signatures.
- The same record replays a new install and the upgrade from r8 to r9 offline, step by step, and every step exits 0. It does not show r9 running on bare-metal Qubes.

## S11: the frontend's copy of the renderer's socket end

Acceptance case S11 checks, among other things, that each socket of an opted-in qube's GPU services is held only by the processes that should hold it. Its check `sandbox-sockets-pair` looks at connected sockets whose peer has no name.

The GPU frontend also holds the renderer's end of the vhost-user backend-request channel. This is rust-vmm vhost's upstream behaviour. Its `FrontendReqHandler` (`crates/vhost/src/vhost_user/frontend_req_handler.rs`) creates that socket pair, sends one end to the backend, and keeps its own copy of that end for as long as the handler lives. The plan accepts this one case. It gives no other qube or process any access. The frontend notices the backend's death through the connection's hang-up, not through this channel.

The rule is narrow. Besides the renderer, a renderer socket may be held only by its own qube's frontend, matched by its cgroup and its systemd invocation ID. It must also be the pair that this frontend created and whose other end only that frontend holds. Any other extra holder fails S11, and so do an empty holder set, a named peer and a socket shared with another qube.

This is not a confinement defect. A possible upstream clean-up is for the frontend to close its copy after it sends that end with `SET_BACKEND_REQ_FD`.
