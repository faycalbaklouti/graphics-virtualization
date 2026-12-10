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

These two commands are deliberately **not** automatically chained: an administrative lifecycle hook must bind selection to the running domain and stop the server before Xen can reuse the ID. The [gpu-lifecycle](../gpu-lifecycle/README.md) extension is such a hook; it starts `qubes-virtgpu-host` itself and uses neither script. A feature change does not tear down an already running process and a socket does not reserve guest MMIO. There is no new qrexec policy or blanket permission to use the Admin API. Read the [Xen prerequisites](../../docs/xen-integration.md) before considering a device attachment.

**Clean stop on the private ISO lab:** the original launcher returned status 1 on a requested `SIGTERM`. Its process and socket went away, but systemd retained the transient unit as failed and refused to start a later unit with that name. The launcher now treats `SIGTERM` as a normal stop; cleanup still reports a failure if it cannot remove its owned directory. In the [repeat live run](../../evidence/cpu-frame-blocked-receipts.tar.xz), the server started for the manually selected guest, answered the guest's capability query, and its unit was `not-found` after stopping. This fixes repeat use of the launcher, not automatic backend lifecycle management.

## Native profile without legacy renderers (Qubes issue 8969)

The `native` profile of this directory's `Containerfile` builds virglrenderer from source at `7b0f9d6a` with `-Dvrend=false -Dvenus=false -Dvideo=false` and only the AMD and Intel DRM native contexts, and links the server against it. Fedora's package is not used: its virglrenderer 1.3.0 contains the OpenGL renderer. The `vrend` build option is in virglrenderer's main branch, not in the 1.3.0 release.

The build fails if any source file under `src/vrend/` or `src/venus/` was compiled, if the library contains a string starting with `vrend_`, or if it lacks virglrenderer's "vrend OpenGL renderer is not compiled in" message. Exported symbols cannot tell the two builds apart: Fedora's library exports no `vrend_` symbol either. The same string check rejects Fedora's library, which holds 51 such strings. The build does not check for video sources or Venus strings; in the current build there are none. The vtest server that the build compiles is not installed. [Record](../../evidence/native-only-virglrenderer.txt).

**On a host with no supported render node** (tested in process with the kernel's vgem driver, and with no render node): the device offers no legacy capset and no DRM capset, only CROSS_DOMAIN. Device setup does not fail, and the device still announces 2 capsets, then answers `ERR_UNSPEC` for the second one. [Record](../../evidence/native-capsets-unsupported-driver.txt); the [security requirements](../../docs/security-compliance.md#the-native-profile-on-an-unsupported-gpu) explain what a guest kernel does with that.

**On a real GPU:** built with `TRANSPORT=kvm`, the native profile served a guest whose AMD driver drew on a host Radeon GPU, and every pixel read back matched outside the guest ([KVM Track 3](../../qa/kvm/README.md#track-3-native-contexts-on-a-real-amd-gpu-passes-reference-only)). Built with `TRANSPORT=xen`, the same binary served a PVH guest on that GPU under Xen 4.20 without Qubes. With the [xen-hostmem](../xen-hostmem/README.md) lab patches, which give the Xen device host-visible memory, the guest's AMD driver drew there too, and every pixel read back matched outside the guest. Without them, Mesa stopped at its first shared buffer ([qa/xen-native](../../qa/xen-native/README.md)). A qube would also need a Mesa built with `amdgpu-virtio` (AMD) or `intel-virtio-experimental` (Intel); the Mesa packages of Fedora 44 and Debian 13 are built without both ([record](../../evidence/guest-mesa-native-context-options.txt)). The `cross-domain` profile is unchanged and links no virglrenderer; rebuilt from this recipe, it gives the same binary as the lab run, byte for byte.

## Keeping guest memory mapped (patch 0003)

The server hands guest-backed buffers to rutabaga as raw pointers. Before [0003](0003-keep-guest-memory-mapped.patch) it dropped the vm-memory guard that maps each Xen grant in the same statement. So the pages were unmapped while rutabaga and the cross-domain rings still pointed into them. 0003 keeps the guards with the resource and detaches a resource from its contexts before releasing it. It refuses to replace backing that a context can see, so a guest cannot make the server keep earlier mappings without bound. After the guest detaches the backing, the guards stay while any context is attached to the resource, because the server cannot tell which context took the pointers; they are released when the last one is detached or destroyed.

| Check | Result | Evidence |
|---|---|---|
| `tests/guest_backing.rs`, 6 tests, on upstream plus 0001 and 0002 | 4 fail (`Ok(OkNoData)` where the patched server refuses or has detached); the 2 release tests, regression tests for the first published 0003, pass | [test record](../../evidence/guest-memory-mapped-tests.txt) |
| The same tests on the first published 0003 and on revision 2 | each fails both release tests: detached backing stayed mapped, and new backing was refused, after the last context had let go of it | same |
| The same tests on six one-line breakages of the final patch (detach only one context on release; unmap at detach; ignore that rutabaga still holds the backing; keep detached backing after the context is destroyed, or after it is detached; unmap when any one context detaches) | each breakage fails at least one test, and each test is failed by at least one breakage | same |
| All tests, native and cross-domain-only profiles, `--features xen` | 9 + 1 + 6 pass; `cargo fmt --check` clean | same |
| Live, private Xen lab: server grant mappings while a guest buffer exists | without 0003: [unchanged at 6](../../evidence/private-xen-frame-before-0003.txt); with revision 3: [6 to 7, back to 6 on release](../../evidence/private-xen-frame-least-privilege.txt); with the final patch: see the [final run](../../evidence/private-xen-frame-final.txt) | links |

Every server in the table comes from this directory's `Containerfile` (`FEDORA=41`, `PROFILE=cross-domain`, `TRANSPORT=xen`). Pristine `b81683f9` plus 0001 to 0003 gives the tested tree exactly. The tests run in ordinary memory, so they check which pointers the server keeps, not Xen grant mappings; the live run checks the mappings.

**Not changed:**
- There is no limit on how much guest memory one server keeps mapped. That is a policy decision.
- vm-memory 0.18.0 panics when a grant cannot be mapped.
- rutabaga_gfx 0.1.85, and 0.1.90, accept a second `CROSS_DOMAIN_CMD_INIT` on one context and replace its state while the first worker may still run. Depending on the channel type, that worker is either left running without being joined, or destroying the context waits for it forever. A guest can trigger this; it needs a fix in rutabaga.
- In the native profile, virglrenderer holds the iovec array that rutabaga passed at blob creation (`virgl_resource_create_from_iov`). A cross-domain context that takes the resource's iovecs on attach frees that array when it is detached, while virglrenderer may still point to it. The pinned DRM native contexts did not read a resource's iovecs in the code read, but this needs a fix in rutabaga, and a GPU to test.

**Review:** the first Fable and Opus reviews were stopped by a provider safeguard (recorded as incomplete). A direct Gemini review of revision 2 confirmed the release bug that the final revision fixes. A Claude Opus review of revision 3 (the Fable lane fell back to Opus) found the release safe and pointed out that two of its conditions had no test that could fail. A Gemini review of the next revision found its statements 1, 2 and 4 to hold, and that its release test let the destroy path hide a missing release on detach. The tests were split and extended after both, and a [breakage of each condition](../../evidence/guest-memory-mapped-tests.txt) now fails a test. Each review read the code; none ran it. Two smaller points from the Gemini review are not changed: a refused ATTACH_BACKING maps and unmaps the new grants before refusing, and a context attached after DETACH_BACKING keeps the detached pages mapped even though it cannot hold them.

## CI-only virgl profile (patch 0004)

[Qubes issue 8554](https://github.com/QubesOS/qubes-issues/issues/8554) asks for a fake virtio GPU backed by llvmpipe, so CI can test the graphics path without GPU hardware. Native contexts cannot provide it: they pass the guest's commands to a GPU kernel driver on the host, and llvmpipe has none. [0004](0004-ci-only-virgl-profile.patch) (commit `aaee300d` on the build-host clone, patch SHA-256 `53603d70...`) adds a cargo feature, `ci-virgl`, that is off by default. With it, `--capset virgl` makes the server offer the legacy virgl capset (VIRGL2). rutabaga then starts virglrenderer's OpenGL renderer on an EGL context, which llvmpipe provides, and the server passes RESOURCE_CREATE_3D and the two 3D transfers to rutabaga instead of answering `ERR_UNSPEC`. Without the feature, none of this code is compiled and `virgl` is not a valid `--capset` value.

**For CI only.** A virgl context hands the guest's OpenGL command stream to virglrenderer's OpenGL renderer and the host's OpenGL driver: the code that [#8969](https://github.com/QubesOS/qubes-issues/issues/8969) asks to disable. Never build this profile for a qube on a machine with a GPU. The `ci-virgl` profile of the `Containerfile` is the only profile that applies 0004. It builds virglrenderer at the same pin `7b0f9d6a` with only the OpenGL renderer (`-Dvrend=true -Dplatforms=egl`, no Venus, video or DRM native contexts); its library holds 351 strings starting with `vrend_`. Fedora's package is not used: Fedora 41 has virglrenderer 1.0.1, and rutabaga_gfx 0.1.85 needs 1.3.0 or later. In dom0, the server needs a sandbox without `MemoryDenyWriteExecute`, because llvmpipe compiles shaders to machine code at run time.

| Check | Result | Evidence |
|---|---|---|
| New test `tests/ci_virgl.rs`, compiled only with the feature. It drives the real queue handler: a virgl context, a 2x1 RGBA8 target backed by guest pages, a submitted clear, a transfer back to the guest. It checks all 8 bytes in guest memory, and that the host renderer is llvmpipe | upstream plus 0001-0003, with only the test and the feature name added: the test process is killed by SIGSEGV. With 0004: passes, and 20 of 20 repeated runs pass | [test record](../../evidence/ci-virgl-tests.txt) |
| The same test on three one-line breakages of 0004: no EGL context; RESOURCE_CREATE_3D answered with `ERR_UNSPEC`; no readback | each fails: SIGSEGV; the response check at line 218; the pixel check at line 285 | same |
| All tests on the committed patch | default and cross-domain-only profiles: 9 + 1 + 6 pass. CI profile: 9 + 1 + 1 + 6 pass | same |
| `cargo clippy --all-targets -- -D warnings`, `cargo fmt --check` | clippy fails before and after: upstream has 13 `needless_return` in `device.rs` and 1 `too_many_arguments` in `renderer.rs`. With 0004, the default and cross-domain-only profiles report exactly those; the CI profile reports 10 and 1, because it compiles 3 of those stubs out. rustfmt is clean | same |
| Live, private Xen lab: an opted-in PVH disposable draws with Mesa's `virtio_gpu` driver; the server (`FEDORA=41` build) runs with `--capset virgl` on dom0's llvmpipe | capset mask `0x4`; renderer `virgl (LLVMPIPE (LLVM 19.1.7, 256 bits))`; bytes `ff0000ff 00ff00ff`, matched outside the lab | [run](../../evidence/private-xen-virgl-frame.txt), [verdict](../../evidence/private-xen-virgl-frame-verify.json), [harness](../../qa/xen-frame/README.md#a-frame-drawn-by-host-llvmpipe-through-the-device) |
| Rebuilt from the final `Containerfile` (`FEDORA=41`, `TRANSPORT=xen`) | `PROFILE=ci-virgl`: the server and virglrenderer of the live run, byte for byte (`93d885bd`, `484106d4`); its tests pass inside the build. `PROFILE=cross-domain`, which does not apply 0004: the server of the earlier lab runs, byte for byte (`be688bcf`) | same |

**Not tested:**
- No test sends TRANSFER_TO_HOST_3D. In the live run, the guest's Mesa sent neither 3D transfer: the pixels came back inside a submitted command buffer.
- The run drew one tiny image with one context. Nothing limits how much memory or CPU time a guest can make dom0's llvmpipe use.
