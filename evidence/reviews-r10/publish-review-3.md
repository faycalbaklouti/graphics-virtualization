<!-- Redacted for public archive: lab host aliases, internal paths, cloud identifiers, and reviewer tool names replaced with placeholders; findings, verification evidence, and verdicts preserved. -->

# Independent Publication Re-Review (Round 3): Staged `allgpu-publish` Branch (`0705eab`)

Verdict: PASS

Pass 3 of `allgpu-publish` (head `0705eaba8588d270b117765004b5445d85de41f6`, 21 commits on public `main` `0d40d34d28355514ab7f68f3b443c7655ad635a4`, bundle `out/allgpu-publish.bundle`, 452,743 bytes, SHA-256 `e7330088812561262365747bf024f8db0fb26a2877a97677f579e5692e4584f0`) cleanly resolves all four round-2 findings (`REVIEW-2.md` `F1` to `F4`), stages the bare-metal Wayland run (`evidence/wayland-<amd-host>-20261213/`) byte-for-byte from `live3`'s manifests with its scope line and zero leaked identifiers, keeps every claim and tier label aligned with the cited records in the repository, and passes every privacy, whitespace, manifest, link/anchor, commit-hygiene, `git am`, and `stage-lfs.sh` conversion gate. The staged branch `0705eab` is ready to import and push to the public repository.

Reviewed target:
- `<build-host>:<build-workspace>` (`boot_id` `f5499e3c-8777-430a-b19c-e05bdad32330`), branch `allgpu-publish` at `0705eaba8588d270b117765004b5445d85de41f6` (`out/allgpu-publish.bundle` SHA-256 `e7330088812561262365747bf024f8db0fb26a2877a97677f579e5692e4584f0`, verified identical on `<build-host>`, `<archive-host>`, and workstation);
- Cross-checked against `<archive-host>:<build-workspace>` (`boot_id` `4dbd51d9-8c1c-46a5-88a0-5e36cbfc7725`), `<build-host>` (`boot_id` `5e6384ad-944f-4e81-9cb6-f6743021a317`), and workstation (`boot_id` `6932e0b8-3903-47d8-82b1-7f2b1e54c87f`, transient clone Peak `/tmp` usage `3 MB` `< 20 MB`, removed after verification).
- Scope: strictly read-only across all lane and public checkouts (`git status --porcelain` empty; all reviewer scratch directories deleted).

---

## Findings

None on the staged branch `0705eaba8588d270b117765004b5445d85de41f6`. Every pass-3 commit (`7520beb`, `d0ffcc1`, `4ff9144`, `c70e47e`, `0705eab`) and all 21 commits in `0d40d34..0705eab` held under refutation attempts.

---

## Notes (non-repo gate tooling & pre-push operational notes)

1. Re-sync `<internal-record>,internal-hostnames}` into `<internal-state-path>,internal-hostnames}` before running `stage/stage-publish.sh`:
   - `stage/scan-public.sh` and `stage/internal-hostnames` (`Dec 14 00:30`, 3 host names, `patterns: ids=18`) were copied before the orchestrator added `<build-host>` and `<build-host>` at `Dec 14 14:46` to `<internal-record>` and `<internal-record>` (mode `0600`, 5 host names, `patterns: ids=24`). Re-copying both files into `stage/` ensures `stage-publish.sh` runs the 5-host gate.
2. Add `stage/*.instance` (or `\bi-[0-9a-f]{8,17}\b`) to `scan-public-ext.sh` for future `<build-host>`/`<build-host>` runs:
   - `scan-public-ext.sh:32` collects EC2 instance IDs (`i-[0-9a-f]{8,17}`) only from `<workstation-path>` (which lists only `<instance-id>`), whereas the new `<build-host>` and `<build-host>` instance IDs live in `<internal-state-path>,<build-host>}.instance`. We independently checked `0d40d34..0705eab` against both `.instance` files and against `\bi-[0-9a-f]{8,17}\b` across the full 21-commit diff and commit log (`0` matches, `0` false positives), so `0705eab` is clean; reading `stage/*.instance` (or adding `\bi-[0-9a-f]{8,17}\b` to `$tmp/regex`) will catch them automatically when later `r10` lane logs from `<build-host>` and `<build-host>` are staged.
3. Non-repo helper script polish (`<build-host>:scripts/s16-links-commits.sh` and `<internal-record>`):
   - `<build-host>:<build-workspace>` prints `broken_new=...`, `anchors_bad=...`, `COMMITS bad=...`, and `DIFF_CHECK ... exit=$rc` without propagating a non-zero exit status if any of the four checks is non-zero (on `0705eab` all four counts/codes are `0`).
   - `<internal-record>` smudges all 30 unchanged `.tar.xz` LFS archives from `0d40d34` into `<local-scratch>` (~48 MB in `/tmp`, above the 20 MB workstation scratch budget; `<build-host>:scripts/s13-scan-local.sh` also still holds the pre-pass-3 copy). Passing `GIT_LFS_SKIP_SMUDGE=1` or sparse-checking-out `0d40d34..HEAD` while scanning `<workstation-path>` in place for the 30 `0d40d34` archives keeps `/tmp` under 5 MB.
4. `2026-12-13` snapshot dating vs ongoing `2026-12-14` `r10` lane activity:
   - `docs/security-compliance.md:3` explicitly dates the top tables `2026-12-13` and states the rule that rows report only results whose records are published in the repository. Later `2026-12-14` rounds tracked in `<program-doc>/C6-LEDGER-DELTA.md` (`wayland` rounds 4–8, `gpuhang` rounds 4–7, `sechost-sync2` rounds 5–6, `secnative` round 5 / `live2b`, `video` implementation lanes) have no published code or records in `0705eab`, so leaving them described as pending for `r10` as of `2026-12-13` is internally consistent and leaks zero unpublished claims.

---

## Checked and holds

### 1. Pass 3 commits (`39fac98..0705eab`) and all 21 commits on `0d40d34..0705eab`

- `7520bebe82725dd4994b38c30153d24e2f35d940` (`REVIEW-2` `F1`, `docs/security-compliance.md:14, 16`):
  - Row 6 (`S07`): Verified against `qa/lend-qa/evidence/live-final-<amd-host>-20261211T0701Z/S07/{S07,invocation,bounds}.json` and `live-final-<amd-host>-20261211T0701Z/README.md:23`. `S07` ran `--hot-pages 256 --rounds 1000 --deadline-ms 250` across two round parts (`refault` and `no-service`), producing `2,000` 256-page revoke rounds (`hot-pages`: `every round covers 256 pages, epochs <= 256 frames`) plus `3,998` one-page callbacks made by `shmem` inside each hole punch (`5,998` revoking callbacks in `round-one-chunk`, matching `revoke-epochs-cleared` `1,681 + 4,317 = 5,998`), each through one Xen epoch, with max callback durations `0.045 ms` and `0.042 ms` (`<= 250 ms`) and the full 1 GiB (262,144-page) sweep taking `37,827,000 ns` (`37.8 ms <= 5 s`).
  - Row 8 (`S11`): Verified against `S11/S11.json` and `qa/lend-qa/lendqa/cases/s11.py:36-45, 233-285, 303-355` (`SOCKET_CHECKS`): named sockets lie strictly under `/run/qubes-virtgpu/<xid>/` (`sandbox-sockets-bound`), fds `1` and `2` connect only to `/run/systemd/journal/stdout` (`sandbox-sockets-stdio`, `sandbox-sockets-stdout-fds`), fd `20` is an unnamed Unix socketpair with its own qube's frontend (`sandbox-sockets-pair`), and the server holds zero network sockets (`sandbox-sockets-inet`), zero native journal/syslog sockets (`sandbox-sockets-journal-native`), and zero Wayland or other dom0 sockets (`sandbox-sockets-dom0`, backed by `sibling-denied`).
- `d0ffcc1af8b9fb0909099e4ffc387df45e53766b` (`REVIEW-2` `F2`, `.gitattributes:103-104`):
  - Preserves `5dcc239` untouched (`D2`) and relaxes `-blank-at-eol,-blank-at-eof` on `components/guest-mesa/evidence/intel-virtio/**`.
  - Verified `git diff --check 0d40d34..HEAD` exits `0` (`0` lines) on `0705eab`, and verified by negative control (restoring `39fac98:.gitattributes` in the working tree) that removing the rule makes `git diff --check 0d40d34..HEAD` fail with exit `2` (`32` output lines on `mesa-build-config.txt:21, 27, 32, 41`).
- `4ff9144960a1a77384a353b6eb7903e4f02899af` (`REVIEW-2` `F3`, `README.md:70-73`):
  - Places the historical roadmap, server-lifecycle, and open-blockers paragraphs under `## The status of 2026-12-04`, matching `D10` (`docs/security-compliance.md:51`).
  - Verified paragraph dates via `git log -L 75,80:README.md` and `git log -S`: written on `2026-12-03` (`08d6849`, `3d60c48`) and `2026-12-04` (`02f1c12`, `469bb59`, `f0953eb`, `194d3b9`), with additions on `2026-12-08` (`e9f7af4`, `a2aac5d`, `36e1223`, `6488563`) and `2026-12-09` (`d5ebc23`, `6afb18a`), confirming `"2026-12-04, with additions up to 2026-12-09"` is exact.
  - Verified all six clauses in `"Changed since:"` (automatic frontend + server start in `qubes-lending` superseding `gpu-lifecycle`, memory lending replacing host-visible memory, `r9` drawing on bare-metal Qubes R4.3.2 with `guest-mesa`, `gntdev-restrict` kernel patch in `r9`'s dom0 kernel, `media-engines` keeping GPU qubes off video engines, and the in-qube Wayland compositor over the Qubes GUI protocol) match the top table and component READMEs.
- `c70e47e7de26ea33d294b792568d029d704452f1` (Item 5 / `R9`, `.gitattributes`, `AGENTS.md`, `evidence/wayland-<amd-host>-20261213/`):
  - Detailed byte-for-byte, pixel, scope, and privacy verification in Section 2 below.
- `0705eaba8588d270b117765004b5445d85de41f6` (`REVIEW-2` `F4`, `README.md:16-18`, `docs/security-compliance.md:16, 19`):
  - `README.md` NVIDIA, Wayland, and Hardware video decoding rows and `docs/security-compliance.md` Row 11 accurately summarize `nv/DESIGN-REVIEW-3.md` (`PASS-WITH-FINDINGS`, implementation on test doubles, no hardware, no published code), `wayland/REVIEW-3.md` (`PASS-WITH-FINDINGS`, naming `R3-F1` focused-unmap abort, `R3-F2` missing redraw after same-size unmap/remap, plus two Low findings, round 4 in progress, final run pending with `r10`), and `video/DESIGN-REVIEW-3.md` (`PASS-WITH-FINDINGS`, revision being written, implementation not started), citing zero unpublished run counts.
  - Row 8's move to `"Met in r9 on bare metal"` holds: under `r6-security-expectations.md` (`valpackett`, `#8552#issuecomment-6480648058`), bar item 8 requires that no host process hold both the GPU render node and a Wayland socket. On bare-metal `r9`, `S11` `sandbox-fds` proves only `qubes-virtgpu-host` holds a host render node; `qubes-virtgpu-host@.service:27` and `capset.txt:2` confirm it runs with `--capset drm` (`08ec7eb7...`); transport server patch `0006` (`capset_ids_name_only_enabled_capsets`, `contexts_get_only_an_offered_capset`, `native_contexts_get_no_host_channel`) passes `None` for host channels and refuses unoffered capsets; `S11` `sandbox-sockets-*` proves the running bare-metal server holds zero Wayland or other dom0 sockets; and `evidence/wayland-<amd-host>-20261213/` (`capset.txt`, `capset-probe-2.txt`) proves the guest device offers only `DRM` (`0x40`, `[drm] number of cap sets: 1`) while Wayland apps render on the GPU through the in-qube compositor (whose remaining guest-side defects belong to Row 11, which stays `"Not met yet; one bare-metal run passed"`).
- All `21/21` commits in `0d40d34..0705eab`:
  - Verified author and committer `faycalbaklouti <133955468+faycalbaklouti@users.noreply.github.com>`, lower-case typed imperative subjects (`build:`, `test:`, `docs:`, `fix:`, `feat:`), final trailer `Co-authored-by: sisyphus-dev-ai <sisyphus-dev-ai@users.noreply.github.com>`, and `0` `Signed-off-by:` lines.

### 2. `c70e47e` (`evidence/wayland-<amd-host>-20261213/`): byte-for-byte provenance, pixels, scope, LFS, and privacy

- Byte-for-byte equality with `<archive-host>:<build-workspace>`:
  - Verified `evidence/wayland-<amd-host>-20261213/SHA256SUMS` (`12/12` `OK`) and compared every file directly against `<archive-host>:<build-workspace>`:
    - `9/9` dom0 capture files (`agent-journal-renderer.txt` `7a9736be...`, `agent.txt` `b6c454c5...`, `arranged2-windows.txt` `cdc8d5f7...`, `capset-probe-2.txt` `926e2e16...`, `capset.txt` `16294895...`, `clients.txt` `7c589e3a...`, `dom0-before.txt` `2d181495...`, `nonce.txt` `0fd26554...`, `session.txt` `41fc290b...`) match both the files under `live3/records/dom0/` and `dom0/MANIFEST-live3.sha256` (`85683490da2a834f...`) byte-for-byte.
    - `dom0-after.txt` (`ea9f354a...`) matches `live3/records/dom0-close/root/allgpu/allgpu-live3-20261213/records/after.txt` byte-for-byte.
    - `2/2` whole-screen PNGs (`dom0-root-arranged2.png` `140a74f4...`, 111,968 B; `dom0-root-nonce-2718281828.png` `47ac4092...`, 208,825 B) match `live3/records/png/` and `png/SHA256SUMS` (`9538ccfb...`) byte-for-byte.
- Independent PNG chunk, visual, and 32,768-pixel verification:
  - Parsed every PNG chunk and verified CRCs on both PNGs: both contain only `IHDR` (`1024x768`, 8-bit RGB `ctype=2`, non-interlaced), `1` `IDAT` chunk, and `IEND`, with `0` `tEXt`/`zTXt`/`iTXt`/`eXIf`/`tIME` metadata chunks and `0` trailing bytes.
  - Visually inspected both screenshots: whole `1024x768` dom0 Xfce desktop showing all 8 green-bordered `[wl-gpu]` windows (including `xeyes`, `xterm`, `glxgears`, `simple-egl`, `GTK Demo`, Chromium and Firefox displaying their `radeonsi` WebGL titles and orange canvases, and the untitled keyring dialog) plus the orange-bordered `[wl-control]` terminal window, and in `dom0-root-nonce-2718281828.png` the green-bordered `[wl-gpu] vk-nonce-present` window at `(384, 345, 256, 128)`. Zero host addresses, hostnames, serials, or credentials appear anywhere on screen.
  - Decoded `dom0-root-nonce-2718281828.png` raw RGB pixels and ran `vk-nonce-present`'s `mix32(mix32((row << 8) | col) ^ nonce)` check across `(384, 345, 256, 128)`: `0/32,768` pixels wrong for nonce `2718281828` (and `32,768/32,768` wrong against control nonce `1234567891`).
- Scope line, RPM provenance, and claim accuracy in `evidence/wayland-<amd-host>-20261213/README.md`:
  - `README.md:7` states `Scope: bare-metal Qubes R4.3.2 on <amd-host>, r9, Wayland agent round 3 (agent 55022a93).`, and `dom0-before.txt`, `clients.txt`, and `live3/records/dom0/logs/capset2.txt` confirm all records come from the single bare-metal dom0 boot `163d8cd2-5aa7-49fb-afde-e4ddeeefc5a1` (`2026-12-13T22:26:42Z`–`22:42:30Z`) with `ksm run=0` and unchanged `r9` dom0 packages (`rpm -qa count=1373 sha256=3eaef3e7...`, `rpm -V qubes-virtgpu-dom0: clean`).
  - Verified on `<archive-host>:<build-workspace>` that the RPM file's SHA-256 is `55022a9337b217a9...`, its `%{SHA256HEADER}` is `1a1ca8d869ec2730...` (matching `agent.txt:1`), and `/usr/bin/qubes-compositor` is `cf21f5683c05018e...` (matching `agent.txt:2`, `session.txt:1`, and `wayland/REVIEW-3.md`).

### 3. Changed gate tools and independent gate reproduction on `0705eaba8588d270b117765004b5445d85de41f6`

- Extended workstation privacy scan (`<internal-record>`, covering `<build-host>` and `<build-host>`):
  - Verified all 5 live internal EC2 hostnames (`<archive-host>`, `<build-host>`, `<build-host>`, `<build-host>`, `<build-host>`) are present in mode-`0600` `<internal-record>` (`5` lines).
  - Ran `scan-public-ext.sh --range 0d40d34..HEAD` on a fresh workstation checkout of `0705eab` (`Peak /tmp = 3 MB < 20 MB`, covering all added/modified files including both plain PNGs, all tracked file names, and the full `0d40d34..0705eab` patch/commit history), plus `scan-public-ext.sh` on `<workstation-path>` (covering all `30/30` smudged `0d40d34` `.tar.xz` LFS archives):
    `patterns: ids=24 serial=1 secrets=16 provider=11 regex=5 (values not shown)`, `secret sources: <archive-host>=2 <secondary-build-host>=2 ghub=1 ovh=3 ovh2=3 ovh3=3 secondary build host=1 matrix-org-tok=1; provider files: 3`, `host names: 5 from internal-hostnames`, `SCAN_PUBLIC findings=0` (`exit 0`).
  - Also ran `stage/scan-public.sh --range 0d40d34..HEAD` (`ids=18`, `findings=0`, `exit 0`), `stage/scan-public.sh.pre-allgpu-20261213 --range 0d40d34..HEAD` (`ids=4`, `findings=0`, `exit 0`), and direct diff checks for `/home/` paths (`1` in-qube Firefox SELinux line `/home/user/.config/mozilla/firefox/...`, `0` workstation paths), IPv4 tokens (only Vulkan version numbers `1.4.341.0` and `1.4.5.3`), `i-[0-9a-f]{8,17}` (`0`), `ip-A-B-C-D` (`0`), and unauthorized emails (`0`).
- Gate self-test (`<internal-record>`):
  - Ran `bash <internal-record>`: `SELFTEST PASS` (`exit 0`; `16/16` synthetic credential, provider, commit-message, and RFC 5737 host/address stand-ins detected with exact classes; `0` false matches on real sources; `exit 2` refusals on missing/empty credential, provider, and `internal-hostnames` files).
  - Negative control against `stage/scan-public.sh.pre-allgpu-20261213`: `SELFTEST FAIL failed=29` (`exit 1`).
- Full-tree manifests, links, anchors, lean check, `git diff --check`, `git am`, and `stage-lfs.sh` migration proof:
  - Verified all 4 `SHA256SUMS` manifests on a full checkout of `0705eab`: `components/guest-mesa/SHA256SUMS` (`60/60` OK), `components/media-engines/patches/SHA256SUMS` (`25/25` OK), `evidence/media-engines-<amd-host>-20261213/SHA256SUMS` (`39/39` OK), and `evidence/wayland-<amd-host>-20261213/SHA256SUMS` (`12/12` OK).
  - Verified all `273` outgoing relative links and `29` outgoing `#anchor` fragments across the `10` added/modified Markdown files, plus all `14` incoming links and `5` incoming `#anchor` fragments from the repository's `87` Markdown files into those `10` files: `0` broken links and `0` broken anchors.
  - Verified `git diff --check 0d40d34..HEAD` exits `0` (`0` lines).
  - Verified lean listing: only `components/guest-mesa/evidence` (`D1`) among component red-flag dirs receives new files; `components/media-engines/` has `0` binaries/archives and `0` red-flag dirs; the only added binaries are the 2 LFS-tracked PNGs in `evidence/wayland-<amd-host>-20261213/`.
  - Independently re-ran `am-check` in an isolated scratch directory on `<archive-host>`: `0` modified or deleted patch files, `25` added patch files, `AM-CHECK pass=24 applied-not-compared=2 skipped=0 fail=0` (`exit 0`).
  - Independently re-ran `stage/stage-lfs.sh` on a scratch clone from `0d40d34` (`allgpu-publish` `0705eaba8588`): `commits 21 -> 21; messages same`, `CONVERTED 2; MISMATCH 0; OTHER-CHANGED 0; PLAIN-BEFORE 2; PLAIN-LEFT 0`, `LFS_OK`, post-conversion `git status --porcelain` empty, `git lfs ls-files` showing `140a74f4eb *` and `47ac4092ab *`, post-conversion `SHA256SUMS` `12/12` OK, and post-conversion `git diff --check 0d40d34..allgpu-publish` exit `0`.
