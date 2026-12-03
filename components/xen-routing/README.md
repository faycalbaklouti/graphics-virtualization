# xen-vhost-frontend: opt-in per-domain socket names

[`0001-device-Add-opt-in-per-domain-vhost-user-socket-names.patch`](0001-device-Add-opt-in-per-domain-vhost-user-socket-names.patch) adds one flag, `--per-domain-sockets`, to [QubesOS/xen-vhost-frontend](https://github.com/QubesOS/xen-vhost-frontend/tree/xenbus). With it, each device connects to a socket named after its guest and device ID, so an administrator can start the right backend for a particular qube. Without the flag the behavior is unchanged; only `--help` lists the new option.

**Why:** upstream connects each device to `<socket-path><device-name>.sock<N>`, where N counts the devices of that type in the order they finish setting up, across all guests, and is never reused. Which qube gets `gpu.sock0` depends on timing, and a re-added device gets a new number.

## Usage

    xen-vhost-frontend --socket-path /run/xen-vhost --per-domain-sockets

Each device then connects to `<socket-path>/<domid>/<device-name>.sock<devid>`:

- `domid` and `devid` are the integers parsed from the backend's Xenstore path `backend/virtio/<domid>/<devid>`. `device-name` comes from the fixed table in `src/supported_devices.rs` (`gpu`, `input`, ...), selected by that backend directory's `type` key. Only these values and `--socket-path` go into the path; nothing is read from the guest's frontend area.
- `--socket-path` is used as a directory. The shared counter is not used and no other name is ever tried. As in legacy mode, vhost-user-frontend retries that one path for up to a minute, then device setup fails.

For example, for a virtio GPU with device ID 0 in domain 12:

    mkdir -p /run/xen-vhost/12
    qubes-virtgpu-host --socket-path /run/xen-vhost/12/gpu.sock0 ...

Xen can reuse a domain ID, so remove `/run/xen-vhost/<domid>/` when that domain is destroyed.

## Results (build host without Xen)

| Check | Result | Log |
|---|---|---|
| 3 new unit tests at commit `3c6641d`, fresh build: legacy names unchanged, both for a directory and for a plain prefix as `--socket-path`; per-domain name stable when a device is re-added; per-domain names independent of the order in which 8 concurrent threads take the device lock | 3 passed; 200/200 repeated runs passed | `patched-results.log` |
| Exported patch applied with `git am` to upstream `3c14c57` | same tree as the tested commit | `patched-results.log` |
| Compiler, clippy and rustfmt findings, upstream vs. patched | identical lists; the patch adds none | `patched-results.log`, last section |

The tests call `DeviceInfo::socket`, the function `XenDevice::new` now uses, with arguments parsed by the real clap definition.

## Caveats

- **Upstream fails `-D warnings`.** Unmodified upstream `3c14c57` does not build with `RUSTFLAGS="-D warnings"`: two unused imports, a deprecated `Descriptor` alias, and the never-read field `XenDevice::xec`. It also fails `cargo clippy` on a deny-by-default `mut_from_ref` error in `src/xfm.rs`, and `cargo fmt --check` flags three files (`upstream-baseline.log`). The patch does not touch those lines, so the patched tree fails the same gates at the same places. "No new findings" comes from comparing the lists, not from a passing `-D warnings` build.
- **The real binary stops before Xen device setup.** xen-vhost-frontend parses its command line only when it sets up the first Xen device. On the build host, the upstream and patched binaries both exit with `XenIoctlError(... NotFound ...)` because the Xen interface is missing, before reading any argument, even `--help`. The new flag was exercised through the crate's clap definition in the unit tests, not through the binary.
- Not tested: live Xen or Qubes, a real backend connection, Qubes policy integration. No security claim is made.
- Upstream commits carry a DCO `Signed-off-by` (all but the work-in-progress head `3c14c57`); whoever submits this upstream must add their own. This lab patch has not been submitted to or accepted by Qubes.

## Source pin

| | |
|---|---|
| Upstream | `https://github.com/QubesOS/xen-vhost-frontend`, branch `xenbus` (default) |
| Base | `3c14c57b16212d9c722d40b24cc9ad788ed2be03`, the branch head when checked on 2026-12-03 |
| Patch commit | `3c6641d3be7ecd2ae9ef2924db54873dbd011042`, branch `fix/security-hardening` of the AWS checkout `/srv/qubes-lab/runs/virtgpu.9xi0drYu/routing/src`, not pushed |
| Patch SHA-256 | `db6e141f907ef250483f2f3c0461e00196d5cb09697361b1097a23114ee68926` |
| Toolchain | Fedora 44 rustc/cargo 1.100.0 with `--locked` (Cargo.lock unchanged), clippy 0.1.100, rustfmt 1.11.0 |

**Which patch is in the Fedora 41 test binary?** The existing Xen frontend handoff (`9352f0c7…`) used the preceding routing patch `acceae7` (patch SHA-256 `7f5d8a4e…`). The revised export here adds three test lines for the legacy prefix; the non-test Rust code is unchanged. The revised combined tree (`1388ab7`) passed seven tests on Fedora 44. Do not attribute that rerun to Fedora 41.

`receipt.tar.xz` is optional and not needed for review. It keeps the raw logs, the scripts that produced them, a scratch clap probe that prints `--help` and parse results before and after the patch, and deliberate one-line breakages of the patch, each of which makes at least one test fail.
