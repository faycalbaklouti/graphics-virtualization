# Media engines closed to GPU qubes: virglrenderer, rutabaga_gfx, qubes-virtgpu-host

**Outcome:** 11 virglrenderer patches let a qube's AMD (amdgpu) and Intel (i915) native contexts use only the graphics, compute and copy engines. The video engines are hidden from the guest, a submission to them is refused before the kernel, and only the info queries and parameters that Mesa 26.2.8 sends reach the kernel. Two rutabaga_gfx patches and one qubes-virtgpu-host patch make cross-domain support a build feature, so a GPU server built for native contexts contains no code that forwards Wayland. This is [Qubes issue 8984](https://github.com/QubesOS/qubes-issues/issues/8984) (guests must not submit to media engines), and the split of the render node from the Wayland socket that [#8552](https://github.com/QubesOS/qubes-issues/issues/8552) asks for.

Tier: container builds and tests on a build host. Every i915 result is against a test double of the i915 kernel driver; no Intel GPU was available. The first two rounds of the virglrenderer series also ran on bare-metal Qubes R4.3.2 with an AMD GPU ([records](../../evidence/media-engines-amd2-20261213/README.md)). No released package contains these patches yet.

## The change

One allow-list per driver: GFX, COMPUTE and DMA for amdgpu; RENDER, COPY and COMPUTE for i915. Engine types and query types that a newer kernel adds count as not allowed.

| Guest message | At the pin | With the series |
|---|---|---|
| amdgpu `CS_SUBMIT`: the IB's and the dependencies' `ip_type` | passed to the kernel | refused unless allowed |
| amdgpu `CS_QUERY_FENCE_STATUS`: `ip_type` | passed to the kernel | refused unless allowed |
| amdgpu `HW_IP_INFO`, `HW_IP_COUNT`, `FW_VERSION`, `VIDEO_CAPS` for the video engines | the engines, firmware versions and codecs | zeros and no codecs, as for engines the GPU lacks |
| i915 execbuffer ring, engine maps and `SSEU` at context creation | any engine class | the allowed classes only |
| i915 `QUERY_ENGINE_INFO` | all engines | the allowed engines |
| any amdgpu info query, i915 parameter or i915 query item that Mesa 26.2.8 does not send through the native context | passed to the kernel | `EINVAL` before the kernel |

- The build option `-Ddrm-media-engines` (boolean, default `false`) gives the media engines back to a VMM that wants them. The query allow-lists apply either way. A build default can't be turned on by a runtime mistake, which is the reasoning of [#8969](https://github.com/QubesOS/qubes-issues/issues/8969).
- Patch 0006 also fixes a crash: amdgpu `CS_SUBMIT` passed a NULL context to libdrm when the guest named a context that doesn't exist.
- Patch 0011 answers 0 for i915's `HAS_CONTEXT_FREQ_HINT`. With 1 and the drirc option `force_guc_low_latency` on, ANV asked for a context parameter that nothing passes on, and `vkCreateDevice` failed.
- [`ALLOW-LIST.md`](ALLOW-LIST.md) lists the 18 amdgpu info queries, 6 firmware types, 18 i915 parameters and 6 i915 query items that stay allowed, each with the Mesa 26.2.8 line that sends it.
- rutabaga_gfx 0001 puts its cross-domain component behind a `cross_domain` feature, on by default, and 0002 refuses every capset mask that asks for cross-domain when the component is not built. qubes-virtgpu-host 0001 adds a `cross-domain` feature, on by default. A server built without it refuses `--capset cross-domain`, gives rutabaga_gfx no host socket and builds it without cross-domain: `cargo build --no-default-features --features native-contexts,xen`.

## Patches

| Directory | Base | Patches |
|---|---|---|
| [`patches/virglrenderer/`](patches/virglrenderer/) | virglrenderer `7b0f9d6a`, the GPU server's pin | 0001 to 0011 |
| [`patches/virglrenderer-main/`](patches/virglrenderer-main/) | virglrenderer main `9dd17211` | the same 11; the changed lines are identical to the pin's series |
| [`patches/rutabaga_gfx/`](patches/rutabaga_gfx/) | crate rutabaga_gfx 0.1.85 plus [transport-lending's rutabaga_gfx patch 0001](../transport-lending/patches/rutabaga_gfx/) | 0001, 0002 |
| [`patches/qubes-virtgpu-host/`](patches/qubes-virtgpu-host/) | qubes-virtgpu-host `b81683f9` plus [transport-lending's server series](../transport-lending/patches/server/) 0001 to 0051 | 0001 |

[`patches/SHA256SUMS`](patches/SHA256SUMS) lists all 25.

## Results

[`baseline.txt`](baseline.txt) holds the checks that fail before the series, and [`results.txt`](results.txt) the runs with it. Both copy the build host's logs unchanged and name each log's SHA-256.

| Check | Result | Evidence |
|---|---|---|
| Builds of virglrenderer, native and test builds, option off and on | 4 builds, 0 warnings | `results.txt` |
| virglrenderer's test `test_virgl_drm_engines` (patch 0005), option off and on | 12 of 12 each; 14 of 14 one-line mutants killed | `results.txt` |
| i915 test double on the unpatched pin | 7 pass, 12 fail | `baseline.txt` |
| i915 test double with the series | 19 pass, 0 fail; with the media option on, 12 pass and the 7 media checks fail; 10 of 10 mutants killed; the same with and without a compute engine | `results.txt` |
| The frequency-hint check, without patch 0011 | fails on the pin and on the previous round's libraries, with both test doubles; passes with 0011 | `baseline.txt`, `results.txt` |
| The main twin | builds; 12 of 12 unit checks with the option off and on; i915 test double 7 pass and 12 fail on unpatched main, 19 pass and 0 fail with the series | `baseline.txt`, `results.txt` |
| `check-product.sh` on r9's server and library (the control) | 6 of 13 checks fail: r9's native server offers the cross-domain capset and contains the cross-domain code | `baseline.txt` |
| `check-product.sh` with the series | 13 of 13 pass: the native-only server offers only DRM, refuses `--capset cross-domain` and contains none of the four cross-domain strings; virglrenderer has no legacy renderer and the media option is off | `results.txt` |
| rutabaga_gfx's test `cross_domain_capset_needs_the_cross_domain_feature` | fails without the fix with default features, no features and only `virgl_renderer`; passes with it | `baseline.txt`, `results.txt` |
| qubes-virtgpu-host's own tests | 114 passed with default features, 26 with the native-only build; this run used rutabaga_gfx 0001 and virglrenderer 0001 to 0005 only | `results.txt` |
| Bare-metal Qubes R4.3.2 with an AMD GPU, rounds 1 and 2 of the virglrenderer series installed by hand | the qube saw no video engine, `vainfo` found no decoder, and virglrenderer refused its VCN decode job before the kernel; before the change the job reached the kernel; lend-qa's S03 graphics case still passed | [records](../../evidence/media-engines-amd2-20261213/README.md) |

## What this does not show

- This head on bare metal. Rounds 3 and 4 of the virglrenderer series, and the rutabaga_gfx and server patches, ran in containers only. The r10 packages that carry them, and a bare-metal run of S01 to S12 with them, are pending.
- Intel hardware. Every i915 result is from a test double. r9's GPU server also refuses a GPU that amdgpu doesn't drive ([transport-lending server patch 0013](../transport-lending/README.md)), and dom0's udev rule makes the render node only for amdgpu ([`70-qubes-virtgpu-render.rules`](../qubes-lending/units/70-qubes-virtgpu-render.rules)), so both must accept i915 before an Intel qube can use this.
- That the allow-lists cover every path of Mesa 26.2.8 is code reading. Real Mesa guests have run only against rounds 1 and 2, on AMD.
- The server's own tests predate rutabaga_gfx patch 0002 and virglrenderer patches 0006 to 0011.
- Hardware video decoding. This only closes the native context to the video engines; the validated decoder device is a design.
- Upstream review: nothing is submitted yet.

## Review

Independent review, four rounds. Rounds 1 to 3 passed with findings, which the next round fixed. Round 4, at this head, passed with no findings. It also checked patch 0011, which answers a finding of the Intel guest Mesa review. The review texts are not published yet.

## Reproduce

Apply each series with `git am` onto its base (table above). virglrenderer's test, from the source tree:

```sh
meson setup build --buildtype=release -Dvenus=false -Dvideo=false \
    -Ddrm-renderers=amdgpu-experimental,i915-experimental -Dvrend=true -Dplatforms=egl -Dtests=true
ninja -C build && meson test -C build test_virgl_drm_engines --print-errorlogs
```

Add `-Ddrm-media-engines=true` for the option-on run. In rutabaga_gfx: `cargo test --lib cross_domain_capset`, also with `--no-default-features` and with `--no-default-features --features virgl_renderer`. In qubes-virtgpu-host: `cargo test --locked --features xen` and `cargo test --locked --no-default-features --features native-contexts,xen`. The i915 test double, `check-product.sh` and the build host's scripts are not published yet.

## Source pins

| Project | Commit or release | Date |
|---|---|---|
| virglrenderer | `7b0f9d6ad3a8aca067f086fd9999a37a167d3a6e` | commit of 2026-11-30 |
| virglrenderer main | `9dd172116e7939ebb570b2b2f32633c968ca35e3` | commit of 2026-12-11, read 2026-12-13 |
| rutabaga_gfx | crate 0.1.85 (`.crate` SHA-256 `52e4747a81e5e40e8f4b0d74bab0cadf675c9a470a3d75bad5989cd7c3a64fbe`), made from magma-gpu/rutabaga_gfx `0090af0cad5d360a93a4521b5b61c9d8bc38c6a6` | as in transport-lending |
| qubes-virtgpu-host | `b81683f9b12d2e6aa3713da060af6aea92660d7b` | as in transport-lending |
| Mesa, for the allow-lists | 26.2.8, `36cc09f44f7b267b27c399e039265c21bc98e691` | read 2026-12-13 |

Heads: virglrenderer `35de3f34b9aa189858dc0c6ae7d9492016822a99` (tree `a38e40f50cdfbea707159b4a23e601518c180bfd`), main twin `873c3731f50b3c64d2b8d0ad8b5a042d6766896d` (tree `d967980ee594ea8cc245edd153ff8780b67ee482`), rutabaga_gfx `6d9fc6a70d34e9abf09e96563ed342586cbd5116` (tree `5f59a9dc6b2439fb6a12b9c60fb7f0f05113c1cc`), qubes-virtgpu-host `d16921a020a71ce7943fa81859a0766db19669ea` (tree `b9d16c6efb169145e5391d18cadc1f142293e29d`).
