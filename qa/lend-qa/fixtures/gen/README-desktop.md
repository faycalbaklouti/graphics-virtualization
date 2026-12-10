# Desktop-case fixtures: S01, S02, S03, S04, S11, S12

`desktop_cases.generate(fixtures_root)` writes `positive/<CASE>/basic/` for the six cases, the further
positive sets S03 `stock-without-unrestricted`, S04 `inner-outline` and `r43-desktop`, S11 `single-render-fd`, S12
`attachlab-not-run`, `attachlab-red` and `baseline-red`, and 69 negative sets under `negative/`. It never imports or runs lend-qa (`lendqa/`, `lend-qa`, `check`).
Values are hand-chosen, outputs follow the real tools' formats, and every image, readback byte and
module file comes from a second implementation stored in `d_data/` with its sha256
(`PROVENANCE.md`), except S04's real Qubes R4.3 desktop records (`d_data/r43-s04`). The output is identical on every run.

**Fixtures are never hardware or hypervisor evidence.** No Qubes host, Xen domain or GPU produced
these files; they only test whether lend-qa reads the contract's raw formats correctly.

Regenerate from `lend-qa/` (the environment variable keeps `__pycache__` out of `fixtures/gen`):

```
PYTHONDONTWRITEBYTECODE=1 python3 -c 'import sys; sys.path.insert(0, "fixtures/gen"); import desktop_cases, pathlib; desktop_cases.generate(pathlib.Path("fixtures"))'
```

Modules: `d_common.py` (shared values, the sha256-checked `d_data` loader), `d_formats.py` (real
output formats), `d_xwd.py` (XWD writer), `d_desktop.py` (synthetic dom0 desktop), `d_s01.py` ...
`d_s12.py` (one per case), `d_negatives.py`. `d_src/` holds the second-implementation sources and the
one-off format samplers; their runs are in `qa/evidence/fixtures-desktop/`.

## Where each value comes from

| Case | Second implementation | Real format source | Hand-chosen |
|---|---|---|---|
| S01 | `xen-privcmd-*.ko`: ELF objects linked with `ld -r --build-id=0x<id>`; the `privcmd-note` bytes are `objcopy`'s copy of their `.note.gnu.build-id` | `rpm -q --qf` with `%{SIGPGP:pgpsig}` of an `rpmsign --rpmv3` package and `dnf history info` from Fedora 41 (evidence 09); `lspci -nnk` of the AMD host (NICs and USB moved to `pciback`); `efibootmgr` 18; `xl info` of Xen 4.19; dracut's `lsinitrd` | boot IDs, kernel 7.3.7 releases, Xen and privcmd build IDs, package versions, the lab key ID `4f8a2c6e1b3d5a79`, probe qube `lend-probe-a` (XID 7) and window `0x140000` + 262144 pages on the candidate stages; dom0's backend tree (block backends of doms 1, 2, 3, 7), times |
| S02 | - | xenstore keys and values of the project's xen-native run; libvirt's formatting of Qubes' `xen.xml` (`<model type='virtio' heads='1' primary='yes' blob='on'/>`); `systemctl` property order and `list-units --plain` columns from a real host; linux-master `virtgpu_kms.c` DRM_INFO lines and `virtgpu_debugfs.c` layout; `qa/qubes/guest-inventory` lines; the qubes lane's unit files (names and descriptions per domain ID) and socket trees; Qubes' stock VM kernel options (qubes-linux-kernel `kernel.spec.in`, with `xen_privcmd.unrestricted`) and the guest bundle's `default-kernelopts-common.txt`; `drivers/xen/privcmd.c` parameter defaults and permissions (`unrestricted` has no sysfs file) | qube names, UUIDs, XIDs, PIDs, times, the stock control qube |
| S03 | readback bytes: `pattern_rgba.c` built against the project's `pattern.h` (`--fnv` = `828a0a72358dae25`) | console lines of the project's xen-native native, no-shm and KVM native-control consoles; virglrenderer's `amdgpu_ccmd_cs_submit` lines of the xen-native server log; kernel options and xen_privcmd parameters as S02 | qube names, UUIDs, invocation IDs, seqnos |
| S04 | nonce images: the guest lane's `vk-nonce-present --expect` (`nonce-2718281828.ppm`, `nonce-1618033988.ppm`); captures: `d_xwd.py`, byte-identical to a real `xwd -root -silent` except xwd's uninitialised colour pad bytes (evidence 08); variant `r43-desktop`: a real Qubes R4.3.2 desktop's captures, `xwininfo -root -tree` and `xprop` records and its client's nonce images, verbatim (`d_data/r43-s04`, `nonce-3415084269.ppm`, `nonce-1667897467.ppm`; PROVENANCE.md) | client lines: `vk-nonce-present.c` printf formats and the guest lane's real RADV run; `xwininfo -root -tree` and `xprop` of Xvfb; `journalctl -o short-monotonic` of a real host | nonces, window IDs (client `0x01600000`; the border calibration's earlier window `0x01200000`, showing S11's `nonce-1414213562.ppm`), 400x300 desktop, purple label, positions, times; variant `inner-outline`'s dark 1-pixel line between client area and border (no real dom0 was seen drawing it) |
| S11 | gpu-b's frame: `nonce-1414213562.ppm` in a `d_xwd` capture | `/proc/<pid>/status`, `ls -l /proc/<pid>/fd`, `readlink .../ns/net`, `getent group` of a real host; ACCESS/OPEN lines of RAW-FORMAT 2.1; the qubes lane's three units per domain ID and their descriptors (`HANDOFF.md`); systemd 256.17's `systemctl show` lines of the lane's `qubes-virtgpu-host@.service`, captured in a Fedora 41 container from that unit with a stand-in `ExecStart` | dynamic UIDs 61873-63305, GIDs, inode numbers, errnos of the sandboxed probe, invocation IDs |
| S12 | - | verbatim published logs (`d_data/s12/`): ci.sh, selftest.sh, pvh-config `check.py` (six historical strict libvirt failures), `verify_frames.py`, two `verify_native.py` verdicts; other items follow their harness's print statements (`harness-negative.sh`'s 42 checks, `qa/qubes/*`, `qa/render`, unittest `-v`, cargo test) | trees.json revisions, unit test list from the qubes lane's tree, vhost crate test names, disposable names |

S01's `recovery` stage is Debian 13 booted without Xen: `privcmd-note` fails with rc 1, the on-disk
module and its path are present, and there is no `probe` record (no probe qube outside Qubes).
On the Qubes stages collect starts the probe qube (`probe-start`), reads its XID (`probe-window-xid`)
and dom0's XenStore backend tree (`probe-window-xenstore`): stock has no virtio backend, so its OPEN
names the nominal range `0x140000` + 256; candidate and return list the virtio GPU's
`shm_base`/`shm_size` and open that window.

## Negatives

Each negative is its positive twin with exactly one file changed or removed (`casedir.make_negative`
checks it). A session record's negative changes only `<obs>.session.tsv`, the event list with stream
and time; the full-stream `.stdout`/`.stderr` copies keep the twin's bytes.

| Negative | Changed file (under `private/`) | must_fail |
|---|---|---|
| S01-stock-open-succeeded | `stock/probe.session.tsv`: `OPEN ... result=ok fd=4` | stock-open-unavailable |
| S01-stock-has-window | `stock/probe-window-xenstore.stdout`: the probe qube's virtio GPU backend with `shm_base`/`shm_size` | stage-window |
| S01-candidate-open-nominal | `candidate/probe.session.tsv`: `open 7 0x140000 256` and its OPEN, not the window's 262144 frames | stage-window |
| S01-gpu-vfio | `candidate/lspci.stdout`: 1002:13c0 `Kernel driver in use: vfio-pci` | amd-gpu-amdgpu |
| S02-disp-copy-device | `disp-copy/inventory.stdout`: `virtio GPU devices: 1` and a device line | disp-copy-no-device |
| S02-app-no-filter-unit | `app/units.stdout`: the XenStore filter's line removed | app-units-automatic |
| S02-added-privcmd-option | `app/cmdline.stdout`: `lockdown=none` appended | no-added-privcmd-relaxation |
| S02-privcmd-option-value | `app/cmdline.stdout`: `xen_privcmd.unrestricted=0` instead of the bare option | no-added-privcmd-relaxation |
| S02-stock-guest-kernel | `stock/kernel.stdout`: the guest bundle's kernel | no-added-privcmd-relaxation |
| S02-missing-lockdown | `stock/cmdline.stdout`: `lockdown=integrity` appended, so every subject lacks an option | no-added-privcmd-relaxation |
| S02-cmdline-from-prefs | `app/cmdline.cmd.json`: argv `qvm-prefs gpu-a kernelopts` in dom0, not /proc/cmdline in the qube | no-added-privcmd-relaxation |
| S02-subject-cmdline-from-stock | `app/cmdline.cmd.json`: /proc/cmdline read in the stock control `stock-a` | no-added-privcmd-relaxation |
| S02-sockets-one-tree | `control/sockets.cmd.json`: argv without `/run/qubes-virtgpu-xs/13` | control-no-sockets |
| S02-units-two-names | `control/units.cmd.json`: argv without `qubes-virtgpu-xenstore@13.service` | control-no-units |
| S03-wrong-alpha | `native/console.stdout`: alpha of pixel (0,0) is 0xfe in the readback | readback-pixels, native-verdict |
| S03-wrong-pixel | `native/console.stdout`: one green byte of pixel (200,100); printed hashes unchanged | readback-pixels, native-verdict |
| S03-missing-submission | `native/server-log.stdout`: one accepted submission left | host-submissions, native-verdict |
| S03-added-privcmd-option (twin `stock-without-unrestricted`) | `native/cmdline.stdout`: `xen_privcmd.dm_op_buf_max_size=1048576` appended | no-added-privcmd-relaxation |
| S03-hyphen-unrestricted (twin `stock-without-unrestricted`) | `native/cmdline.stdout`: `xen-privcmd.unrestricted=1` appended | no-added-privcmd-relaxation |
| S03-sysfs-unrestricted | `native/privcmd-params.stdout`: an `unrestricted:Y` line | no-added-privcmd-relaxation |
| S03-privcmd-param-value | `native/privcmd-params.stdout`: `dm_op_buf_max_size:1048576` | no-added-privcmd-relaxation |
| S03-missing-privcmd-option | `native/cmdline.stdout`: `xen_privcmd.unrestricted` removed | no-added-privcmd-relaxation |
| S03-stock-cmdline-other-qube | `stock/cmdline.cmd.json`: /proc/cmdline read in `gpu-a`, not in `stock-a` | no-added-privcmd-relaxation |
| S03-no-window-not-booted (twin `stock-without-unrestricted`) | `no-window/console.stdout`: empty | no-window-control-rejected |
| S03-no-window-unfinished | `no-window/console.stdout`: no `SMOKE_DONE` line | no-window-control-rejected |
| S03-no-window-has-window | `no-window/console.stdout`: `PROBE param HOST_VISIBLE=1` | no-window-control-rejected |
| S03-software-wrong-readback | `software/console.stdout`: one read-back byte flipped | software-control-rejected |
| S03-software-was-hardware | `software/console.stdout`: the native session's console (radeonsi) | software-control-rejected |
| S04-wrong-pixel | `capture-1.stdout.gz`: client pixel (100,50) black | desktop-pixels |
| S04-software-icd | `client.session.tsv`: `DRIVER id=13 name="llvmpipe" ...` | client-native-radv |
| S04-stale-screenshot | `capture-1.cmd.json`: starts 200 ms before `PRESENTED nonce=2718281828` | capture-after-present |
| S04-window-incarnation | `xprop-1.stdout`: `_QUBES_VMWINDOWID` `0x1600006` | window-identity |
| S04-border-colour | `capture-1.stdout.gz`: ring pixel (71,124) is `75507c` | label-border |
| S04-missing-submission | `server-log.stdout`: no accepted submission between capture-1 and capture-2 | new-submissions-per-marker |
| S04-calibration-missing | `calibration/capture-1.stdout.gz` removed | border-calibration, label-border |
| S04-calibration-after-run | `calibration/capture-1.cmd.json`: every time 600 s later, after the run's client started | border-calibration, label-border |
| S04-calibration-other-label | `calibration/xprop-1.stdout`: label blue (6, `3465a4`) | border-calibration, label-border |
| S04-calibration-no-left-band | `calibration/capture-1.stdout.gz`: pixels (93,94), (94,94), (95,94) are `75507c` | border-calibration, label-border |
| S04-border-outer-band | `capture-1.stdout.gz`: band pixel (69,124) is `75507c`, inside the calibrated band, outside round 3's ring | label-border |
| S04-r43-frame-removed | `calibration/capture-1.stdout.gz` of `r43-desktop`: the window's frame (264x156 at +380+321) painted `434b53` | border-calibration, label-border |
| S04-r43-frame-red | the same capture: the frame lines' hues turned to red's (0 degrees) | border-calibration, label-border |
| S04-r43-frame-grey | the same capture: the frame lines at a fifth of their saturation | border-calibration, label-border |
| S04-r43-frame-outer-desktop | the same capture: the left frame's outer line (x 380) painted `434b53` | border-calibration, label-border |
| S04-r43-frame-client-colour | the same capture: the left frame's inner line (x 383) painted the colour of client pixel (384,345) | border-calibration, label-border |
| S04-r43-frameless | `calibration/xprop-1.stdout` of `r43-desktop`: `_NET_FRAME_EXTENTS` 0, 0, 0, 0 | border-calibration, label-border |
| S04-r43-window-of-other-qube | `xprop-1.stdout` of `r43-desktop`: `_QUBES_VMNAME` gpu-b, class `gpu-b:vk-nonce-present` | window-identity |
| S04-calibration-desktop-label-colour | `calibration/capture-1.stdout.gz`: every pixel outside the calibration window's frame `75507b` | border-calibration, label-border |
| S11-capeff | `gpu-a/status-0.stdout` (renderer): CapPrm and CapEff `0000000000200000` | sandbox-capeff |
| S11-stale-socket | `stale-connect.stdout`: `result=ok` | stale-socket-rejected |
| S11-filter-capeff (twin `single-render-fd`, as the five below) | `gpu-a/status-1.stdout` (XenStore filter): CapPrm and CapEff `0000000000200000` | sandbox-capeff |
| S11-extra-dri-node | `gpu-a/fds-0.stdout`: fd 9 is `/dev/dri/card0` | sandbox-fds |
| S11-frontend-xenbus | `gpu-a/fds-2.stdout`: fd 6 is `/dev/xen/xenbus` instead of the filter connection | sandbox-fds |
| S11-sibling-properties | `sibling-probe.cmd.json`: argv without `--property=TemporaryFileSystem=/run` | sibling-properties |
| S11-no-filter-unit | `gpu-a/units.stdout`: the XenStore filter's line removed | services-per-app |
| S11-final-sockets-one-tree | `final-sockets.cmd.json`: argv without both `/run/qubes-virtgpu-xs/<xid>` | clean-after-stop |
| S11-listener-backdoor | two files (d_s11.py): gpu-a's renderer holds a listener at `/run/backdoor.sock` as fd 10 | sandbox-sockets-bound |
| S11-listener-other-qube | `gpu-a/fds-0.stdout`: fd 10 is gpu-b's listener `/run/qubes-virtgpu/21/gpu.sock0` | sandbox-sockets-bound |
| S11-pair-init-helper | two files: fd 10 is a socketpair end in `unix-init` whose peer a root helper holds | sandbox-sockets-pair |
| S11-pair-other-renderer | two files: fd 10 is a socketpair end whose peer gpu-b's renderer holds | sandbox-sockets-pair |
| S11-second-process | `gpu-a/procs-0.stdout`: a second process in the renderer's cgroup | sandbox-sockets (every per-service check) |
| S11-status-other-process | `gpu-a/status-0.stdout`: gpu-b's renderer's status | sandbox-uid (every per-service check) |
| S11-init-netns-empty | `init-netns.stdout` is empty | sandbox-netns |
| S11-kill-failed | `kill.cmd.json`: rc 1 | other-keeps-rendering |
| S11-stale-other-path | `stale-connect.stdout`: `gpu.sock`, not `gpu.sock0` | stale-socket-rejected |
| S11-second-not-running | two files: `second-before` and `second-after` show MainPID 0 and no InvocationID | restart-qubesd-survives |
| S11-cross-other-domain | `cross-qube.session.tsv`: OPEN of dom 99, not gpu-b's 21 | cross-qube-denied |
| S11-final-units-failed | `final-units.cmd.json`: rc 1 | clean-after-stop |
| S11-no-sensitive-paths | `expect.json`: `sensitive_paths` empty | sibling-denied |
| S12-new-failure | `final/kvm-harness-negative.stdout`: one `FAIL` check, `1 failure(s)` | no-new-failures |
| S12-missing-final | `final/render-vtest.cmd.json` removed | items-complete |
| S12-required-red-in-both (twin `baseline-red`) | `final/kvm-harness-negative.stdout`: the baseline's `FAIL` check again | required-green |
| S12-replay-empty | `final/xen-native-replay.stdout`: empty | required-green |
| S12-pvh-config-extra-failure | `final/pvh-config-verify.stdout`: a seventh `FAIL`, `7 check(s) failed` | required-green, no-new-failures |

The twins `stock-without-unrestricted`, `single-render-fd` and `baseline-red` are positives that
round 1's verifier also accepts, so `./check rounds` can show it accepting their negatives.

The brief asked for the software-ICD DRIVER line with id 10; lavapipe reports
`VK_DRIVER_ID_MESA_LLVMPIPE` = 13 (the guest lane's real lavapipe run), and 10 is SwiftShader's id, so
the negative uses 13. Both fail `client-native-radv`.

## Readings of the contract

Where RAW-FORMAT.md is ambiguous these fixtures take its most literal reading:

1. Unit and socket names (S02, S11): the qubes lane's three units per domain ID,
   `qubes-virtgpu-xenstore@<xid>.service`, `qubes-virtgpu-host@<xid>.service` and
   `xen-vhost-frontend@<xid>.service`, with sockets `/run/qubes-virtgpu/<xid>/gpu.sock0` and
   `/run/qubes-virtgpu-xs/<xid>/sock`. S04's server log still names its renderer by UUID, as round 1
   wrote it; no check reads that name.
2. S02 `xenstore-fe` lists `/local/domain/<xid>/device/virtio-mmio`, the frontend kind the
   project's libxl writes (xen-native `xenstore-backend.txt`, `qa/qubes/disposable-attachment`).
3. NEVRA values are `name-epoch:version-release.arch` with the epoch always present, as `%{EPOCHNUM}`
   prints it. `rpm -q` prints one line per package: the candidate transaction removed the stock
   kernel-latest. A real dom0 usually keeps older kernel-latest versions, so a verifier should pick
   the line whose NEVRA it expects.
4. Records of commands run in a qube have `where` `vm:<name>` and the full `qvm-run` argv.
5. S03, S04 and S12 have `expect.json` `{}`: the contract names no keys for them. S02's has
   `shm_size`, S11's `render_node` and `sensitive_paths`; S11's `single-render-fd` also keeps round
   1's `renderer_unit_glob` for round 1's verifier, which nothing in round 2 reads.
6. S12 keeps one record per item. `frontend-cargo-test` is one `sh -c` loop over the trees;
   harness-plus-verifier items are `harness | tee log && verifier log`; `xen-native-replay` prints both
   verify_native verdicts followed by `native rc=0` and `no-window rc=1`, record rc 0;
   `python3 -m unittest -v` output is on stderr, where unittest writes it. Items have the `where`
   the collector writes, `build-host` or `attachlab`. In `attachlab-not-run` each attachlab record
   has rc null and the collector's "the context configures no ..." error.
7. S11 records status, fds and net namespace for the three units of each app (n=0 renderer, n=1
   XenStore filter, n=2 frontend, in `list-units` order). The frontend holds privcmd, evtchn and
   gntdev and a socket to its filter, the filter dom0's xenbus; `basic`'s renderers hold the render
   node twice, as libdrm_amdgpu's fd duplicate does.
8. Flags: `apps` is the string `"gpu-a,gpu-b"`; `markers` is the integer 2.
9. ACCESS lines carry `mode=` as in RAW-FORMAT 2.1 (S11's text omits it).

Observations from real tools that matter for real runs:

- `%{SIGPGP:pgpsig}` is filled only for packages signed with `rpmsign --rpmv3` (the pkg lane and
  Qubes builderv2 sign that way); header-only signatures, Fedora's own packages included, print
  `(none)` on Fedora 41 (evidence 09).
- linux-master b83b037f still prints `[drm] Host memory window: 0x... +0x...` (virtgpu_kms.c:233,
  DRM_INFO) when the device has a host-visible region; the fixtures' dmesg contains it, but no
  check depends on it.
- `casedir.ARBITRARY_REAL_BASE_NS` is 2025-12-09T06:00Z, a year before the dates inside the tool
  output; no check compares them.
