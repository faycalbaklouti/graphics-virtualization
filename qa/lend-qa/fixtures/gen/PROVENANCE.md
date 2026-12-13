# Provenance of the desktop fixtures (S01-S04, S11, S12)

Fixtures are synthetic case directories and never hardware or hypervisor evidence. No Qubes host,
Xen domain or GPU produced any file below, except S04's real desktop records ("Real Qubes R4.3
desktop records"). Evidence files are on the build host under
`qa/evidence/fixtures-desktop/` (each step: the shell-quoted command, its full output, its exit
status). Paths in this file are relative to the run directory.

## Second implementations

| Output in `d_data/` | Made by | Inputs (sha256) | Evidence |
|---|---|---|---|
| `nonce-2718281828.ppm`, `nonce-1618033988.ppm`, `nonce-1414213562.ppm` | the guest lane's own `vk-nonce-present --expect N`, built from a copy of its source in `qa/build/client/src` with its own Makefile (`-std=c11 -Wall -Wextra -Werror -O2 -g`) in `localhost/lending-qa-clientbuild` | `guest/client` commit `01d9e1a1272d65fc053857678369c548bf3cdd8e` (clean): `vk-nonce-present.c` `64402a94499243a33d1a121f0301adf247dd664ed55b9fe8386555465e10f006`, `nonce.vert` `828db3f8f98ea11aefecdeab962779a4436965d4917535a63212fda7f71422e1`, `nonce.frag` `b30c3d60700ebb86b25ac0bffa6c040ba61caab03442968caf9b826de6da3352`, `Makefile` `917a1592eb3d79a553937089ca96003cca97e830ed3a7a808c90ea6efc2ab460`; binary `b4bbf8356edc54af7d988cf8bbb39349173f5ed98107ace2185dc7ceb708a5d6` (GNU build ID `470ad99078a0655b12ae7d7f1c16d3745d5b0a52`, gcc 16.2.1, glslang 11:16.2.0; rebuilt byte-identical once) | `01-client-source.txt` to `04-client-expect.txt` |
| `pattern-123456.rgba` (131072 bytes) | `d_src/pattern_rgba.c`, which includes the project's own `qa/kvm/remote/guest/pattern.h` and writes its image with marker `0x123456` and alpha 0xff; built with `-std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined`; `--fnv` prints pattern.h's `pattern_fnv1a64()`: `828a0a72358dae25` | `pattern.h` `daa445a8ca5085d4f2e67e93d665fe67a385714db41cc92e320c3f0a97cd6fca` (project commit `d5ebc231022834d7284e49d01b135507cbc72780`), `pattern_rgba.c` `ac206fad64b236de554797111110a47a1f4497320376ee0fdf4659f2acad2e49`, binary `ce423ae84bb2b89094d68f5dea2b175b8714d705cfa4c464534e02d2a224ab18` | `05-pattern-program.txt` |
| `xen-privcmd-{stock,candidate,recovery}.ko` and `.note` | `d_src/build-elf.sh`: `cc -c` of `d_src/privcmd_module.c`, `ld -r --build-id=0x<id>` like a kbuild module, `objcopy -O binary --only-section=.note.gnu.build-id` for the bytes `/sys/module/xen_privcmd/notes/.note.gnu.build-id` would hold. Stand-ins, not kernel modules | `privcmd_module.c` `84057111a4b9614d2861f2a743206773423853e06ff7f855efd518df07c162e0`, `build-elf.sh` `e34c22d718649054455ef11356856025f4d6c3334c642a8a3d406856c97ca5b6` | `06-elf-modules.txt` |
| `s03/no-window-r6-console.txt` (2270 bytes) | copied verbatim from the provisional bare-metal run on update r6 (run `live-pre-r6-20261210T0949Z-r2`): the console record of S03's no-window control, a qube without the opt-in, which has no `/dev/dri/renderD128`. It holds no address, host name or serial | `S03/private/no-window/console.stdout` of that run | - |
| `s12/*` | copied verbatim from the project's published logs at commit `d5ebc231`: `components/xen-pvh-layout/evidence/shm-ci-run.txt`, `.../shm-ci-selftest.txt`, `components/pvh-config/strict-summary.txt`, `evidence/private-xen-frame-final-verify.json`, `qa/xen-native/evidence/20261208T0855Z-{shm,noshm}-native-final/native/verify-native.json`; `s12/suite-inputs-<rev>.txt` is `git ls-tree -r <rev> -- <lend-qa's 21 input roots>` of the project at `d5ebc231` and `f2ecab3b` (git 2.56.1), verbatim | see the table below | - |

## XWD writer cross-check

`d_xwd.py` (`da09f0516d25db475a18ab8dfb2f5c9b6d842df462855972e72206d616a47055`) and `d_desktop.py`
(`c08388857c0f76855670406c7d4f40363ced6ef30ab7a92fe2f82b3dd254be27`) were compared with a real
`xwd -root -silent` of Xvfb by `d_src/xvfb_crosscheck.py`
(`bb5d9939511b3a507be1c69a07789bfd50f52e08ad4b46389e8f06824535de52`) in `localhost/lending-qa-xvfb`
(Fedora 44; xorg-x11-server-Xvfb-21.1.26-1.fc44, xwd-1.0.9-5.fc44, xwininfo-1.1.6-4.fc44,
xprop-1.2.8-5.fc44, python3-xlib-0.33-16.fc44). Runs 1 and 2 differed only in the pad byte of the 256
colour entries, which xwd leaves uninitialised (0xbf, then 0x1d, then 0xe9 in run 3); run 3 passed:
0 differing bytes outside those pad bytes, and the real capture's client crop had 0 of 32768 pixels
different from `nonce-2718281828.ppm`. The same run recorded real `xwininfo -root -tree` and `xprop`
output, whose formats `d_formats.py` follows. Evidence: `07-xvfb-image.txt`, `08-xwd-crosscheck.txt`.

## Format samples

`d_src/f41-format-samples.sh` (`977f64ab7b9cae9155e757c965ee14287c9c2d2f65211395b7bfd1066fafd6c2`) and
`d_src/f41-rpmv3-sample.sh` (`b6a0ebe342fe970832b93e84086502eb5fd087445468b8df635be9010504ddff`) ran in
`localhost/lending-qa-f41fmt`, derived unchanged from the pkg lane's Fedora 41 image
(`1f8f6a26c8c4604c492e670180cc06af5aeaa72e7875c9c3096032ec80e4919c`; rpm 4.20.1, dnf5 5.2.17), with
throwaway keys: the real `dnf history info last` layout and the `%{SIGPGP:pgpsig}` text of an
`rpmsign --rpmv3` package. Evidence: `09-f41-format-samples.txt`.

S11's `fd-store` and `inet-icmp6` sets (update r6's live run): the `systemd-analyze fdstore --json=short` layout
(`fdname`, `type` as the st_mode, `devno`, `inode`, `rdevno`, `path`, `flags`) and its refusal of a unit without a
store are systemd 255's on the build host (journald's and sshd's stores); the store sizes (filter 2, renderer 1,
frontend 4) are the r6 units', the stored names the launcher's. The init-namespace inet rows are that run's redacted
`inet-init` copy, with documentation addresses (RFC 5737) for its `<addr>` and for sshd's IPv4 wildcard.

S11's `r6-synthetic-success` and its `S11-r6-*` negatives are synthetic, derived from update r6's S11 record (live-pre,
run r6) for the orchestrator's rulings 1 and 2: the renderer's socketpair with its frontend has r6's descriptors
(renderer fd 20; frontend fds 39, 40, 42, 44) with this generator's PIDs and inodes, and the final list-units is r6's
with finding B fixed. How systemd 255 shows a unit whose main process got SIGKILL (`Result=signal`, `ExecMainCode=2`,
`ExecMainStatus=9`, `ExecMainPID` kept, `ControlGroup` empty, the cgroup gone), the property order, and `cat`'s
quoting of a missing path with `\x2d` in the C locale were read on the build host from a transient unit.

## Images

| Image | ID |
|---|---|
| `localhost/lending-guest-clientbuild:f44` (base, guest lane) | `6eea1b11c7a91a2824373853e18fab3d5bf0e56882ee1364b9ddcd2e4ad724c7` |
| `localhost/lending-qa-clientbuild` (`qa/build/client/Containerfile`) | `0d0616d58d78b724b3689ca2c4e51dfb604d6bada048d914ad6b3dfc7f7fe396` |
| `localhost/lending-qa-xvfb` (`d_src/Containerfile.xvfb`) | `dd3c6791d2d9293f4fd2c5a3670d9d369c16a14873388309d60aea570a0176d6` |
| `localhost/lending-qa-f41fmt` (`d_src/Containerfile.f41fmt`) | `f5dc17ee6dedfbbccead704b483c21457d7701dca253cc78f1fd404710d9e55a` |

## Real Qubes R4.3 desktop records

S04's `r43-desktop` set and its negatives hold a real Qubes R4.3.2 dom0 desktop: the provisional live
run live-pre-r6-20261210T0949Z, S04 run r4 (2026-12-10; bare metal, lightdm autologin, Xfce, the Qubes
GUI daemon, 1024x768; lend-qa 0509dce with that run's local window fix). The files are copied verbatim
from the run's record `live-pre-r6-20261210T0949Z-r4-S04.tar`; the captures are stored xz-compressed
and decompress to the records' exact bytes. The run was provisional, so these records show what R4.3
draws around a window, not that any GPU path passed. Every other record of the set is basic's, for the
nonces those windows show: 2579352969 (the calibration), 3415084269 and 1667897467.

| `d_data/` file | Record (tar member under `S04/private/`) | Record sha256 |
|---|---|---|
| `r43-s04/calibration-capture-1.xwd.xz` | `calibration/capture-1.stdout` | `388aa824acd7803b276063a43ccb250588beb49d6954f67aac05d4dca61d7551` |
| `r43-s04/calibration-tree-1.txt` | `calibration/tree-1.stdout` | `2447dd8dd0fb0b52fb7482a734a9cf7d996dcdaceb60ec3907a37645944c15e2` |
| `r43-s04/calibration-xprop-1.txt` | `calibration/xprop-1.stdout` | `9f7f4bb4ba1655443569f71cdf53b7ba583f5869a7ec22fe7835539ab2ba10cd` |
| `r43-s04/capture-1.xwd.xz` | `capture-1.stdout` | `be65464b523f424205dec78f489b965d407bf7315b2c53de04c874685e6099a5` |
| `r43-s04/tree-1.txt` | `tree-1.stdout` | `9615eaf2f0a682b1fc6f8acc5c897cc574f228bb6cc8c5d44e894ab51b8425d6` |
| `r43-s04/xprop-1.txt` | `xprop-1.stdout` | `9f7f4bb4ba1655443569f71cdf53b7ba583f5869a7ec22fe7835539ab2ba10cd` |
| `r43-s04/capture-2.xwd.xz` | `capture-2.stdout` | `fa99dff39882bd73213040c6bf370f4af6864086bbb5f45935e37bc0b26f9298` |
| `r43-s04/tree-2.txt` | `tree-2.stdout` | `9615eaf2f0a682b1fc6f8acc5c897cc574f228bb6cc8c5d44e894ab51b8425d6` |
| `r43-s04/xprop-2.txt` | `xprop-2.stdout` | `9f7f4bb4ba1655443569f71cdf53b7ba583f5869a7ec22fe7835539ab2ba10cd` |
| `nonce-3415084269.ppm` | `expect-1.stdout` | `42a1c4b27b3dea76879b32193478c9c6bb4e0e9d870531499d539deb7a19a81a` |
| `nonce-1667897467.ppm` | `expect-2.stdout` | `a9930ed0af3b7fc38cfa9d0e2d0cb6433c87936faa0a1b88cd03fcaed59611f6` |

Privacy check before copying: the captures show the R4.3 panel (task button, clock, tray icons, the
user name `user`), the Qubes wallpaper and the test window; the tree and xprop records hold window IDs,
stock Qubes tool names, `WM_CLIENT_MACHINE` `dom0` and a dom0 PID. A scan for dotted-quad addresses,
MAC addresses, `@`, serials, home paths and host names found none, so nothing was cropped or scrubbed.

## d_data files

The generator refuses a file whose sha256 differs from `d_common.DATA_SHA256`:

| File | sha256 |
|---|---|
| `nonce-1414213562.ppm` | `861d0e5c91eacc7c796abf8cc7741a050298298b463c638f8049e98d6a45ab30` |
| `nonce-1618033988.ppm` | `8adec048f0e7c0a969c5a580bfcd99a2ee51caf63e32a24916e74085e47e3c1d` |
| `nonce-1667897467.ppm` | `a9930ed0af3b7fc38cfa9d0e2d0cb6433c87936faa0a1b88cd03fcaed59611f6` |
| `nonce-2718281828.ppm` | `d70561ddb65034c720ca131d2bb91fe0399ab4dd86864902efd55ab00936fc25` |
| `nonce-3415084269.ppm` | `42a1c4b27b3dea76879b32193478c9c6bb4e0e9d870531499d539deb7a19a81a` |
| `pattern-123456.rgba` | `548d8c6c3d684f9640373466f3074cbf71c7b1c8c55154726117630787115d1c` |
| `r43-s04/calibration-capture-1.xwd.xz` | `9420328caa857e86d7d3b29148206f9f659066e3aed260e7af8d6e58bf0e43ad` |
| `r43-s04/calibration-tree-1.txt` | `2447dd8dd0fb0b52fb7482a734a9cf7d996dcdaceb60ec3907a37645944c15e2` |
| `r43-s04/calibration-xprop-1.txt` | `9f7f4bb4ba1655443569f71cdf53b7ba583f5869a7ec22fe7835539ab2ba10cd` |
| `r43-s04/capture-1.xwd.xz` | `3cb8f4a25c33a9030918a5fd18122630a93054fcaa8ae801275081d25d878e44` |
| `r43-s04/capture-2.xwd.xz` | `371313404e2d37c6ab7c076816c926979d5b4d7441f7b4ab023b9932014d39ce` |
| `r43-s04/tree-1.txt` | `9615eaf2f0a682b1fc6f8acc5c897cc574f228bb6cc8c5d44e894ab51b8425d6` |
| `r43-s04/tree-2.txt` | `9615eaf2f0a682b1fc6f8acc5c897cc574f228bb6cc8c5d44e894ab51b8425d6` |
| `r43-s04/xprop-1.txt` | `9f7f4bb4ba1655443569f71cdf53b7ba583f5869a7ec22fe7835539ab2ba10cd` |
| `r43-s04/xprop-2.txt` | `9f7f4bb4ba1655443569f71cdf53b7ba583f5869a7ec22fe7835539ab2ba10cd` |
| `s03/no-window-r6-console.txt` | `19c760788faf7403cefbbb047e6eb1fe8fb74892c2daf419ba2761b005ae894a` |
| `s12/pvh-config-check.txt` | `62f6ef6f6f95954a7fd23f16a2ec8077aea5e9eb1b5f48470ce1eedc8b77618e` |
| `s12/suite-inputs-d5ebc231.txt` | `e81c2268eb1606202062c47e874f5acc7a8bb0ed040422b12616bca6ac204392` |
| `s12/suite-inputs-f2ecab3b.txt` | `9ab5f272a46434ba3141f9d88cb0afc406ff3becf618bd6e5addd44df682aecb` |
| `s12/xen-frame-verify.json` | `3e1aa56564439537c6cd8d0eac27cc46a37771ea03ebc28205db664328b7756f` |
| `s12/xen-native-native-verify.json` | `59724110d8ddfaf3cb12032d9d19f1ff2ff989e97c8ec3626b5e84273ff0f7ca` |
| `s12/xen-native-no-window-verify.json` | `5e07fc28d0ba452457b88f2eaecadc1db15aca439110617a66ed952e32782b58` |
| `s12/xen-pvh-layout-ci.txt` | `46181fc610abd2e0e509338b697906847dddcb07a2f06c70898611744eb0469f` |
| `s12/xen-pvh-layout-selftest.txt` | `d14ff3d1bf2e4bc17643c88f47751304ba7cb5ce631f89cad0aca48f7233b278` |
| `xen-privcmd-candidate.ko` | `1358e0b742a2186997ee03162d4b8036b29c4cfcac6bbcabba6acd70c3c45641` |
| `xen-privcmd-candidate.note` | `b046fc480b728fca3bc934031df15711a6b3ecf1e7bd7877b2eb2b1cd06cabcc` |
| `xen-privcmd-recovery.ko` | `e6441c16e090d21666881491c4450ccc059d39e828531beb18e8b89f36e7e737` |
| `xen-privcmd-recovery.note` | `fc3762aac87ee0341eec0b9ca80e203320b7fb8ca02d9aa0bffae3ad9db15859` |
| `xen-privcmd-stock.ko` | `c34c2973ac383fb1df4aae68b067ceb34a4c7939a1fbcbe5d803d17fea711259` |
| `xen-privcmd-stock.note` | `2826df6ce83ce175ebbb28f280a4f5a2450ca2d45904028dfb9ddd32d3ee485f` |

## Checks of the generated fixtures

- `verify_native.py` (`fcbf9053212986090268c275d80c271824cf57a57c02c50c031bba08cc4553f6`, with
  `verify_capture.py` `c453e6c5596e2809b9e5219ce5de1961cb9649701b2097750f2dddbade6cefa8`) run as-is on
  the S03 sessions and negatives: `11-verify-native-s03.txt`.
- A scratch consistency check of the S04 and S11 captures, times and negatives with its own XWD
  decoder (`qa/build/client/selfcheck_desktop.py`, not part of the fixtures): `12-fixture-self-check.txt`.
- Two generation runs and the sha256 of every generated file: `13-generate.txt`.

## Byte reproducibility

Regenerate into an empty directory (`fixtures/gen/generate OUT_DIR`) and compare with `diff -r`.
Byte-identical regeneration is checked in the Debian 13 test image (`tests/Containerfile.debian13`, Python
3.13.5, zlib 1.3.1) only: it writes the committed bytes. Any other Python may differ.

On Ubuntu 24.04's Python 3.12.3 with zlib 1.3, a regeneration into an empty directory at branch `s08py`
(lending `e760e57` plus the S08 peer cells) differed from the image's in 6 of 111335 files, each in one
byte, the OS byte of the gzip header (3 instead of 255): `private/calibration/capture-1.stdout.gz` of the
S04 negatives `S04-calibration-desktop-label-colour`, `S04-r43-frame-client-colour`, `S04-r43-frame-grey`,
`S04-r43-frame-outer-desktop`, `S04-r43-frame-red` and `S04-r43-frame-removed`. `d_s04.recolour_xwd`
writes them with `gzip.compress(data, mtime=0)`, not `gzipped.compress`.

Before `gzipped.compress`, that host's run at lending `02d6850` differed in 560 files: 486 `.gz`
files and 74 logs that carry base64 gzip. Each differed in one byte, the OS byte of the gzip header
(3 instead of 255); the decompressed bytes and the deflate streams were equal. Python 3.11 and 3.12
let zlib write the header of `gzip.compress(data, mtime=0)`, Python 3.13 writes its own.

Not checked: a zlib other than the classic one (zlib-ng, which Fedora 40 and later ship) may write
other deflate bytes. Compare decompressed contents there, or regenerate in the Debian 13 image.

Regenerating in place (without OUT_DIR) is not idempotent at lending `31d6d12`: `m_sim.borrower_facts`
adds to an existing `borrowers.json`, and 8 of them (S05 `one-node`, S10 `reuse-not-applicable` and
their negatives) then list their borrowers twice.
