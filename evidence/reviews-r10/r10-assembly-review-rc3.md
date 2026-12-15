<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

Verdict: PASS-WITH-FINDINGS

Final signed `r10-rc3` (`allgpu-pkg-r10-rc3`, `allgpu-pkg-r10-rc3-<amd-host>`, and `allgpu-vm-r10-rc3`, signed in one key session on `<archive-host>` at `2026-12-15 07:34:13..07:34:16 UTC`) passes every provenance, signature, EVR, payload, Fedora 41 `systemd 256.17` `S11` unit-binding, isolated container install/rollback/revert, and secret/key hygiene check with zero `BLOCKER` and zero `MAJOR` findings. It is ready for the bare-metal `<amd-host>` acceptance window (`live-r10`).

One non-blocking `MINOR` finding (`F1`, incomplete adaptation/cleanup notes in `LIVE-REQUEST.md` for reusing `live-r10pre`'s `rp-*.sh` scripts) and two non-blocking `LOW` findings (`F2`, untracked working directories in `<build-host>:r10-assembly/{repo,core}` plus stale `window-inputs/harness-r6/`; `F3`, `<build-host>`-only live kits outside this review's host scope and `<build-host>`'s differing `wayland/out/live/SHA256SUMS`) are recorded below.

All independent verification ran read-only on product repositories and signed bundles across `<build-host>` (`boot_id` `eabbd401-4f94-406b-8682-6afc77350be9`, load `34.88 < 96`, `252G` free), `<build-host>` (`boot_id` `b09c74d7-8e85-44e6-8f77-eae7f8c6831a`, load `21.12 < 48`, `119G` free), and `<archive-host>` (`boot_id` `4dbd51d9-8c1c-46a5-88a0-5e36cbfc7725`, load `3.69`, `196G` free). Review logs are stored under `<build-host>:<build-workspace>` (`212 KB`, all temporary unpacked trees and containers cleaned up; `0` leftover `rev-rc3-*` containers). `<amd-host>` was never touched.

---

## Findings

### F1 [MINOR] `LIVE-REQUEST.md` omits four `live-r10pre` `rp-*.sh` script dependencies and cleanup steps that will gate-fail or leave dom0 repo leftovers if reused unmodified

Locations:
- `<internal-record>` (Steps 6, 7, 15, 16)
- `<archive-host>:<build-workspace>,rp-tpl.sh,rp-revert.sh,rp-close.sh}`
- `<archive-host>:<build-workspace>`

Detail:
`LIVE-REQUEST.md` directs `live-r10` to reuse `rp-printk.sh`, `rp-tplswap.sh`, `rp-tpl.sh`, `rp-l3restore.sh`, and `rp-close.sh` from `<archive-host>:<build-workspace>` while naming only two changes in Step 7 (extending `rp-tplswap.sh`'s `QS` to 6 qubes and changing `rp-tpl.sh`'s candidate from `r10-rc3pre` to `r10-rc3`). Direct inspection of those scripts on `<archive-host>` shows four additional hardcoded `live-r10pre` / `rc3-pre` values:

1. `rp-lib.sh:74` `own_lock()` checks `grep -q '^owner live-r10pre ' "$LOCK"`, whereas `<program-doc>/LIVE-R10-BRIEF.md` replaces `live1` with `live-r10` (`owner live-r10`).
2. `rp-lib.sh:11,17-20` sources `$K/KIT.env` (which pins `rc3-pre`'s `VMB_SUMS=09ea1a1329f49f7e...` instead of `r10-rc3`'s `25558ec68a794039...`) and hardcodes `RC=r10-rc3pre`, `RC_EVR=0^20261214.1430-1.r10pre3.virtgpulab1.fc41`, `RC_CORE_EVR=4.3.53-1.virtgpulab3~r10pre3.fc41`, and `RC_VMK_EVR=7.4.0~rc4^next20261127-3.virtgpulab1.fc41`. Because `rp-tpl.sh copy` verifies `SHA256SUMS` against `$VMB_SUMS`, editing only `VB=/root/allgpu-vm-r10-rc3` in `rp-tpl.sh` without updating `KIT.env` will abort with `GATE_FAIL`.
3. `rp-close.sh:27` hardcodes `/root/allgpu-vm-r10-rc3pre:"$VMB_SUMS"`, so it will skip removing `/root/allgpu-vm-r10-rc3` (and does not cover `/root/allgpu-pkg-r10-rc3-<amd-host>`, `/root/allgpu-pkg-{install,revert}.log`, or `/root/r10-baseline-check`).
4. Step 6 (`pkg-vm` section 4 `dom0-vmkernel`) writes `/etc/yum.repos.d/virtgpu-lab-vmkernel.repo` and copies `dom0-vmkernel` into the UpdateVM (`QubesIncoming/dom0/dom0-vmkernel`). In the rehearsal, `rp-revert.sh cleanup` removed both; because Step 15 uses `revert-r9.sh` rather than `rp-revert.sh cleanup` and does not mention removing `virtgpu-lab-vmkernel.repo` or UpdateVM's `dom0-vmkernel`, `rp-close.sh:64` (`repo-files-differs`) will fail unless Step 15 deletes them before closing.

Impact:
No defect in the signed `r10-rc3` packages or bundles. `live-r10` should update `rp-lib.sh`, `KIT.env`, and `rp-close.sh` for `live-r10` / `r10-rc3` (updating `own_lock`, `VMB_SUMS=25558ec6...`, `RC*`, and `/root/allgpu-vm-r10-rc3`), and remove `/etc/yum.repos.d/virtgpu-lab-vmkernel.repo` plus UpdateVM's `dom0-vmkernel` during Step 15 before `rp-close.sh`.

---

### F2 [LOW] Untracked working directories in `<build-host>:r10-assembly/{repo,core}` (`git status --porcelain` non-empty, `0` tracked edits) and stale `window-inputs/harness-r6/`

Locations:
- `<build-host>:<build-workspace>` (`b029d6a0`, tree `10729a4b`)
- `<build-host>:<build-workspace>` (`d52544b0`, tree `89b3561d`)
- `<build-host>:<build-workspace>`

Detail:
`git diff`, `git diff --cached`, and `git status -uno --porcelain` are all `0` on both `repo` and `core`, confirming zero modified or staged tracked files and exact match to committed trees `10729a4b` and `89b3561d`. However, `git status --porcelain` lists `20` untracked build/work paths in `repo` (`builds/`, `cache/`, `dom0test/`, `inputs/*`, `logs/`, `stage-out/`, etc.) and `8` in `core` (`builds/`, `inputs/`, `logs/`, `stage-out/`, etc.) because these directories are not gitignored. Separately, `<build-host>:.../r10-assembly/window-inputs/` still holds superseded `harness-r6/` alongside `pkg-vm-r6/` and `gpuhang-livekit-r2/`. `LIVE-REQUEST.md` correctly pins `<build-workspace>` (round 7 `3f9fdb27`), not `window-inputs/harness-r6/`.

---

### F3 [LOW] `<build-host>`-only live kits (`sechost/live`, `wayland/out/live`) were outside review host scope, and `<build-host>`'s `wayland/out/live/SHA256SUMS` differs from `LIVE-REQUEST.md`

Locations:
- `<internal-record>` (`Inputs` table: `sechost probes`, `Wayland C5`)
- `<build-host>:<build-workspace>`

Detail:
`LIVE-REQUEST.md` pins `sechost/live/` (`SHA256SUMS` `bdc1e218...`) and `wayland/out/live/` (`SHA256SUMS` `35b10d2d...`) on `<build-host>`. Because this review's scope is strictly `<build-host>`, `<build-host>`, and `<archive-host>`, `<build-host>` was not probed directly. On `<build-host>`, `<build-workspace>` is absent, and `<build-workspace>` passes `sha256sum -c` with 12 files (including `228a8f1e...` for `qubes-gui-agent-wayland-0.0.1-8.allgpu.fc44.x86_64.rpm` and `b1cf3c8e...` for `vk-nonce-present`) but has `SHA256SUMS` file hash `a4d0b471d6d5eb06...` (line 1 uses `./qubes-gui-agent-wayland-...`) rather than `35b10d2d...`. `live-r10` should copy both kits from `<build-host>` and check their `SHA256SUMS` as `LIVE-REQUEST.md` specifies, rather than pulling `wayland/out/live` from `<build-host>`.

---

## Notes (informational, non-blocking)

1. On `<build-host>`, `<build-workspace>` is already 2 commits ahead of reviewed round 7 (`3f9fdb27`) at unreviewed round 8 (`4c5905a8`). `LIVE-REQUEST.md` properly pins `allgpu-harness.bundle` (`3472de6b...`, `SHA256SUMS` `7ea315a8...`), which independently verified to head `3f9fdb275c199c578e7309181dd00913b6426f84` (`tree 7b89512a...`).
2. `LIVE-REQUEST.md` Step 12 states `"step 1 now counts 6 filter lines and 0 pread64"`. That matches `lanes/sechost/LIVE-REQUEST.md`'s exact command `grep -c '^SystemCallFilter=pread64$'` (`0` on `663037ba`), while `pread64` is indeed present inline on line 129 (`SystemCallFilter=prctl pread64 preadv2 prlimit64 read recvfrom recvmsg rseq rt_sigaction`, so `grep -c '^SystemCallFilter=.*pread64'` is `1`).
3. Both open orchestrator items flagged in `LIVE-REQUEST.md` (`S11 killed-qube-blocked` under gpuhang blame design v3.1, and `gpuhang` qubes booting VM kernel release 4 on `fedora-44-gpu`) remain accurately surfaced for the orchestrator before the `<amd-host>` window opens.

---

## Verification Summary (Checklist 1 to 5)

| # | Check | Outcome | Tier / Evidence |
|---|---|---|---|
| 1a | Local review verdicts for all 11 input reviews (`gpuhang/REVIEW-9`, `gpuhang/REVIEW-LIVEKIT-2`, `secnative/REVIEW-{5,6}`, `sechost/REVIEW-3`, `sechost-sync2/REVIEW-6`, `pkg-core/REVIEW-8`, `pkg-vm/REVIEW-6`, `wayland/REVIEW-8`, `guest-unplug/REVIEW-4`, `harness/REVIEW-7`) | PASS: all 11 are `PASS` or `PASS-WITH-FINDINGS` with `LOW` or `MINOR` findings only (`0` BLOCKER/HIGH/MEDIUM) | static (local `<internal-record>`) |
| 1b | Provenance & source-equals-heads on `builds/r10-rc3/bp/tree` and `qubes-core-dom0` | PASS: `frontend` (`ac3dca47`, 25 files), `rust-vmm-xen` (`e9298dec`, 96), `server` (`3cccc514`, 25), `units` (`def3c263`, 11), `virglrenderer` (`2718011d`, 389), and `qubes/ext/virtio_gpu.py` (`e886f63c`, `a23f0eda...`) are byte-identical to their accepted heads; `rutabaga_gfx` matches `1e7f9fd6` plus `Cargo.lock` byte-identical to `rutabaga_gfx-0.1.85.crate`; `pkg-core` r8 (`63e2c55d`, `6ad4828d`) merged with all 9 files blob-identical; `tracked_modified=0` (`F2 [LOW]` for untracked build dirs) | static (`<build-host>` `logs/{01,03,03b,04}-*.log`) |
| 1c | Zero `PROVISIONAL` package inputs | PASS: `0` hits in `r10-rc3.manifest`, `core-r10-rc3.manifest` (`18eb1e80...`), and SRPM `qubes-virtgpu-dom0.manifest`; `PROVISIONAL.txt` in signed repos is `14-sign-on-<archive-host>.sh:175-182`'s standard RC notice | static (`<build-host>` `logs/{01,02c,03b}-*.log`) |
| 1d | EVR ordering (`rpm.vercmp` in Fedora 41) & `video-rc4` check | PASS (10/10): `qubes-virtgpu-dom0` `r9 < rc2 < r10-rc3 (0^20261214.1300-1.r10rc3.virtgpulab1.fc41) < video-rc4 (0^20261215.0345-1.r10rc4.virtgpulab1.fc41)` (and `< rc3-pre` by pin); `qubes-core-dom0` `r9 < ~r10pre3 < ~r10rc3 < ~r10rc4`; `qubes-virtgpu-vm-kernel` `-2 < -3 < -4 < -5`; `<archive-host>:<build-workspace>` RPM names confirmed | container (`<build-host>` `logs/02b-evr-sig-digest-prov.log`, `<archive-host>`) |
| 1e | Byte-identical bundles across `<archive-host>`, `<build-host>`, and `<build-host>` | PASS: full on-disk tree manifest SHA-256 identical on all 3 hosts for `allgpu-pkg-r10-rc3` (`11d5ea1f...`, `SHA256SUMS` `1f070c9f...`, 32/35 files), `allgpu-pkg-r10-rc3-<amd-host>` (`ab06110c...`, `SHA256SUMS` `7a1a4037...`, 32/35 files), and `allgpu-vm-r10-rc3` (`92303417...`, `SHA256SUMS` `25558ec6...`, 45/48 files); `pkg` vs `pkg-<amd-host>` differ only in `SHA256SUMS` and `r9-baseline.{txt,sha256}` | static (`<build-host>`, `<build-host>`, `<archive-host>`) |
| 2a | Fresh-keyring `gpg --verify` & `rpmkeys -K` + negative controls | PASS: lab key `9d4c66b8...` (fingerprint `7406F76088480BD9E8FA7D24BFE778D7F4520614`, `0` secret keys, identical across all 3 bundles and r9); `6/6` `repomd.xml.asc` `VALIDSIG`; `31/31` lab RPMs `digests signatures OK` (Key ID `bfe778d7f4520614`); `7/7` Fedora 44 deps fail lab key and pass `7/7` with Fedora 44 primary key; tampered `repomd.xml`, 1-byte-tampered RPM, and unsigned build RPM all refused | container (`<build-host>` `logs/{02b,02c}-*.log`) |
| 2b | `sha256sum -c`, `record-r9-baseline.sh`, `r9-baseline-<amd-host>`, `repo-r9`, and `<archive-host>` `47`/`48` checks | PASS: `sha256sum -c SHA256SUMS` PASS on all 3 bundles on all 3 hosts plus all 4 sub-repo `SHA256SUMS`; `record-r9-baseline.sh` (`8324501e`) matches `R/repo/dom0/`; `r9-baseline-<amd-host>` (`1373` unique `LC_ALL=C`-sorted pkgs, `7a8bd14d...`) byte-identical to `<archive-host>:.../live-r10pre/records/r9-baseline-<amd-host>/`; `repo-r9`'s 4 RPMs byte-identical to `lending-r9-offhost`; `47-verify-rc-<archive-host>.sh` `VERIFY PASS` and `48-verify-vm-<archive-host>.sh` `VERIFY-VM PASS` | static / container (`<build-host>`, `<build-host>`, `<archive-host>`) |
| 3a | Unpacked `qubes-virtgpu-dom0` (`83728b20`) payload & signed-vs-unsigned digests | PASS: all 6 signed-vs-unsigned RPM pairs (`virtgpu-dom0`, `-debuginfo`, `-debugsource`, `core-dom0`, `vm-kernel`, `wayland-agent`) plus all `13/13` Mesa RPMs match `SHA256HEADER` and `PAYLOADDIGEST`; unpacked units match `663037ba`, `87a7973d`, `23bae6e2`, `2fd705cf` (launcher `f98ca6c7`, frontend binary `7b03af0c`) | container / static (`<build-host>` `logs/{02,02c,04}-*.log`) |
| 3b | Live Fedora 41 `systemd 256.17` `harness` r7 (`3f9fdb27`) `lend-qa S11 verify` on extracted signed units | PASS: exact 4 extracted units live in `systemd-256.17-1.fc41.x86_64` return `PASS S11 frontend-binding` and `VERDICT S11 PASS failed=-` (`rc=0`), and `SIGKILL` of `qubes-virtgpu-host@12.service` leaves `observer`, `xenstore@12`, and `xen-vhost-frontend@12` `active` with unchanged `InvocationID`; both live negative controls (pre-observer server unit dropping `Wants=/After=` observer; `/etc/systemd/system/xen-vhost-frontend@.service.d/99-bad.conf`) fail with `VERDICT S11 FAIL failed=frontend-binding` (`rc=1`) | container (`<build-host>` `logs/{04,04b}-s11-*.log`) |
| 3c | `qubes-virtgpu-vm-kernel` release 4 (`4e304006`) and `qubes-gui-agent-wayland` (`d3ea0c4f`) payloads | PASS: all 5 unpacked VM kernel files (`vmlinuz` `157dcfbe...`, `initramfs` `29822a41...`, `modules.img` `f48102d9...`, `default-kernelopts-common.txt` `5762d3a0...`, `memory-hotplug-supported` `e3b0c442...`) match `for-pkg-vm-r4/MANIFEST.sha256` (`613b12552b05be3a...`) and `6bace2f0...`; all 7 unpacked Wayland agent files match `228a8f1e` byte-for-byte | static (`<build-host>` `logs/02-sig-evr-payload-scan.log`) |
| 4a | Isolated container install -> verify -> revert-to-r9 -> post-upgrade rollback | PASS: in fresh Fedora 41 `systemd-256.17-1.fc41` stand-in (`localhost/allgpu-pkg-dom0test:r9-core`, `--network=none`), `record-r9-baseline.sh` reproduces `37bf9d00...` (`210` pkgs); `allgpu-pkg-r10-rc3-<amd-host>` is refused (`rc=1`, no change, no lock) while its `check_baseline` accepts `r9-baseline-<amd-host>` (`1373` pkgs, `7a8bd14d...`) and refuses unsorted/wrong-sum copies; `install-rc.sh` -> `PASS install-rc.sh` (headers `058ba2fc...`, `b3f2abb3...`, units `663037ba`/`87a7973d`/`23bae6e2`/`2fd705cf`, `rpm -V` clean, lock held); `revert-r9.sh` -> `PASS revert-r9.sh` (`SWAP.log: LOCK released`, exact `37bf9d00...` pkgset and r9 headers `42b4677d...`/`0aab5696...`, `rpm -V` clean); induced post-upgrade `rpm -Vv` failure triggers automatic rollback (`rc=1`, exact r9 pkgset and headers restored, `SWAP.log: LOCK released`). Audited `177-dom0test` (`943` + `4,660` checks, `0 FAIL`) and `<build-host>` `tpl-check` (`TPL-CHECK PASS`, P6 cleanup verified) | container (`<build-host>` `logs/{05,05b}-dom0-e2e-*.log`, `<build-host>:.../tpl-check/`) |
| 4b | Secret, private key, and lab-identifier scan | PASS: `18-key-scan.sh` reports `key material found: 0` on `<build-host>:signed-rc3` and `<archive-host>:r10-assembly` (`keys-copy: absent`); independent regex scan across `599` files (all 3 signed bundles and unpacked payloads) and `--info --scripts --changelog` of all `38` RPMs found `0` private keys, tokens, cloud provider instance IDs, or lab IPs | static (`<build-host>` `logs/{02,02c}-*.log`, `<archive-host>`) |
| 5 | `LIVE-REQUEST.md` completeness against `<program-doc>/LIVE-R10-BRIEF.md` | PASS-WITH-FINDINGS (`F1 [MINOR]`, `F3 [LOW]`): all candidate bundles/EVRs, gates 1–5, P1–P7 closures (including P6 cleanup), `harness` r7 (`3f9fdb27`), `gpuhang` live-kit r2 (`842b670b`, `54160178`), `secnative` r6 (`6edd24e8`), `pkg-vm` r6 (`c624ee7c`, `d49e8f65`, `254afb25`), `sechost-sync2` (`b9da8fb7`), `guest-unplug` (6 files verified on `<build-host>`), `r9-baseline-<amd-host>` (`7a8bd14d`), `REVIEW-7` F1 manual `FragmentPath` check, `REVIEW-8` F1/F2 `tee -p` workaround, printk handling, and revert ordering are pinned; `rp-*.sh` adaptation gaps (`F1`) and `<build-host>`-only kits (`F3`) noted above | static (`RD`, `<archive-host>`, `<build-host>`, `<build-host>`) |
