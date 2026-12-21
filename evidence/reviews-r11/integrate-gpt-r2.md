# Unified r11 qubes-virtgpu-dom0: Round 2 verification

Verdict: PASS-WITH-FINDINGS

All four Round 1 findings are closed in the 07:28 build. The server can no longer change the name file used by the privileged hooks. I found no remaining release blocker in the reviewed changes.

The saved mutation run did mix earlier mutations into 12 later test binaries. I rebuilt all 28 cases in isolation and each failed its intended test. Use that result, not the original ledger alone, as evidence of coverage. Sustained descriptor exhaustion can still cause repeated listener wakeups.

This is a build-host review on 21 December 2026. I verified the files in the RPM and replayed the tests identified below. I checked the recorded Fedora PID-1 and installation runs; I did not install an RPM, start a system service, boot Xen or use a physical GPU.

## Findings that remain

### Medium, verification tooling: shared Cargo targets mix independent mutations

`scripts/mutants.py:723-728,743-756,896-923,962-980` makes a separate source copy for each mutant but reuses a target directory per feature set and worker slot. The compile check requires a server compile, not a fresh export dependency for that copy. Per-run log isolation does not isolate the binaries.

In `logs/mutants/selected-20261221T073145Z-f4c9ccd3/`, all 28 entries have the declared edit, exit 101 and a named failed test. I also checked the compile directories in the retained executables. In the following cases the host came from the intended copy, but the linked export crate came from a different, deliberately changed copy:

| Earlier export mutation linked | Later host tests affected |
|---|---|
| `s1` private-blob policy | `s6`, `s7`, `s10`, `s14`, `s15` |
| `s2` export failure status | `s5`, `s8`, `s11` |
| `s3` blocking accept | `s9`, `s16` |
| `s21` recorded-size check | `s22`, `s26` |

Example: `s26` changes the accept quota, not sizing. Its saved log has two failures: the expected quota failure and the 3-versus-2 size assertion from `s21`. The test binary contains 256 host compilation units from `s26` and 90 export compilation units from `s21`. The slot's export dep-info also names the `s21` source. To inspect the retained evidence without rebuilding, from this directory:

```sh
bin=target-mut-srv-shipped-3/debug/build/qubes-virtgpu-host/056677f82676c04f/out/qubes_virtgpu_host-056677f82676c04f
sha256sum "$bin"
readelf --debug-dump=info --dwarf-depth=1 "$bin" |
  awk '/DW_AT_name +:/ { export_src = index($0, "qubes-dmabuf-export/src/"); host_src = index($0, "vhost-device-gpu/src/") }
       /DW_AT_comp_dir +:/ && (export_src || host_src) { n[$NF]++ }
       END { for (d in n) print n[d],d }'
```

Binary SHA-256 `ec6892cdf79c5de097d9e02859602d7db1c4f57bc0a01c9428225090fc9c7cc5`. The other cross-copy references I found were to **unchanged** export sources. I did not count them as mixed mutations. This concerns the mutant targets, not the release build.

Independent result: **28/28 isolated kills**. I used Rust 1.88.0, the local locked vendor inputs, no network and a read-only mount of the entire integration directory. For each feature set I first built clean controls, then removed both product packages from the private dependency seed. Each mutation got a new source copy and target copied from that seed. I reused the runner's edit, features, target and test selection. A result counted only with both `Compiling` paths in that copy, exit 101, a complete failed test summary and a named failure.

| Isolated replay | Result |
|---|---|
| Clean shipped library | 48 passed, 1 ignored |
| Clean default library and export target | 97 passed, 3 ignored; 6 passed, 0 ignored |
| 21 shipped and 7 default mutants | 28 named kills, 13 additional failing tests versus 26 in the saved run |
| `s26` alone | Only `a_flood_of_peers_is_taken_a_batch_per_event` failed |
| `s21` alone | Only `only_blobs_that_the_guest_created_shareable_are_exported` failed |
| `s27` alone | Only `every_peer_of_a_flood_gets_an_answer` failed |

This is independent corroboration on 1.88.0, not a replacement claim about the original compiler run. Isolate the target per mutant, or evict both product packages before every reuse and verify both compilation paths. Add a back-to-back same-slot regression for `s21` followed by `s26`. Keep the original logs.

### Low, availability: no backoff during sustained `EMFILE`

`vhost-device-gpu/src/export.rs:162-200` returns on a non-peer accept error. `device.rs:502-540,1358-1362` leaves the listener registered for level-triggered input. This avoids stranding a peer after the error clears. The 16-attempt budget limits a single event, not the number of events per second.

I checked the kernel behavior separately, with one private Unix seqpacket listener, one queued connection and a limit applied only to the probe process. Four successive zero-timeout epoll polls returned readable, and each accept failed with `EMFILE`. Restoring the limit let the same pending connection through; the next poll was empty. This was not a saturation run on the RPM. I did not demonstrate lost guest work, a deadlock or permanent exhaustion.

An exhausted process can therefore keep waking until a descriptor becomes available. A warning call on every turn does not imply a journal flood by default: `main.rs:183` uses `env_logger::init()`, the unit sets no `RUST_LOG`, and the bundled `env_filter` defaults to errors. Consider a bounded retry delay for persistent resource errors with a test for recovery and continued guest progress. Do not sleep in the shared worker or revert to edge-triggered accept.

## Round 1 dispositions

Source references below are relative to `src/virtgpu-units/units`, `src/qubes-virtgpu-host/vhost-device-gpu`, or `src/qubes-virtgpu-host/qubes-dmabuf-export` as indicated.

### 1. Privileged hook environment: closed

`qubes-virtgpu-host@.service:35-59,90-103` uses `EnvironmentFile=-/run/qubes-virtgpu-launch/qube-%i.env`. This directory is neither the dynamic user's runtime directory nor one of the paths bound into its private `/run`. The important change is the protected parent, not just mode 0600 on the file.

`qubes-virtgpu-launch:431-459,496-519,715-742,1455-1469,2779-2816` validates the domain, checks its UUID, restricts the grant device and validates the name before passing it on. The launcher creates the parent with mode 0700, reapplies 0700 on reuse, and writes a separate file per domain with `O_NOFOLLOW`. A failure after writing but before completing the handoff removes the name. The stop hook removes it before processing the end record. The driver-domain path does not write the name.

The service, launcher, XenStore filter and notifier in the binary RPM match the reviewed files byte for byte. All three Python programs start with `#!/usr/bin/python3 -I`. The service commands invoke the executables directly. Isolation is additional protection; it is not what protects the directory entry.

I reran all 26 name tests unprivileged. The host's unrelated pytest plugin cache blocked initial discovery. With third-party plugin autoload disabled, the unchanged tests passed using built-in fixtures. The Fedora records exercise the actual launcher name methods with a XenStore double, not a live Xen service.

### PID 1 evidence: 79/79, with different binaries for different checks

I derived 79 distinct expectations from `e2e/systemd-e2e.sh:46-96`. All 79 match `logs/r2/systemd-e2e.out` and appear exactly once in `logs/e2e/e2e.txt`. The remaining 18 raw lines include control observations. I checked `logs/e2e/journal.txt` and the binary hashes. This was Fedora 41 with systemd `256.17-1.fc41` as PID 1. The harness bypassed missing Qubes dependencies, masked the observer and used test doubles for Xen and the grant device.

| Cases | What the evidence establishes |
|---|---|
| A, B, E | The packaged server reached the absent render node; pre3 refused the two descriptor names; the packaged server rejected an empty qube name. A left no name file. |
| C | The dynamic stand-in saw `--domid 5 --qube-name work-gpu`, `LISTEN_FDNAMES=dmabuf-export:gntdev`, listener 3 and character fd 4. The file was root-owned, 0600 under 0700. Stop, kill and refusal after writing removed the name. |
| D | The separate cross-domain-capable build completed HELLO with Track 2's C client and refused the missing resource. Wrong name and domain gave `EPROTO`. Two starts of domain 5 gave `work-gpu` and `personal`. The second name was checked by the protocol client, not by another physical GPU run. |
| F, shipped settings | The dynamic test peer could not read, open for writing, unlink or recreate the protected path. Direct and `/proc` reads gave `ENOENT`, directory creation gave `EACCES`. Both root hooks saw `work-gpu`, isolation enabled and no injected settings. The marker count was zero. |
| G, old environment path with `-I` | Both hooks saw the wrong name and the planted environment. The marker count remained zero. Isolated Python alone does not protect the hook inputs. |
| H, old path without `-I` | Both hooks saw the planted environment and the marker count was two. F, G and H all reported the protected name gone after stop. |

The case F observation is about the sandboxed server. The parent mode also separates it from ordinary users outside the sandbox. I did not rerun the PID-1 harness because it replaces the recorded logs and installs packages.

### 2. Export only after validation: closed

The original `qubes-dmabuf-export-src.tar.gz` has SHA-256 `217dc7ff9e8230d7ce8f6e08997fd7cba99dde9ee9092b53e5b6eacc40970a45`. In a disposable Git index I checked and applied the three exported patches with whitespace errors fatal. The initial tree and each successive tree matched Git:

| State | Crate tree |
|---|---|
| Track 2 0.1.0 | `55e812327be5bb5796e2c5c1774d8954a7f2e5d1` |
| After 0001 | `21600948d12da391951f1cac24fadaddc17fcbef` |
| After 0002 | `9f5b36936507752f9cf68d3d3ead00b1ff1e4125` |
| After 0003, 0.2.0 | `4fa698218c7f4138a487679a6f638694c8b54e1d` |

The adapter in `vhost-device-gpu/src/export.rs:217-249` returns metadata with a borrowed `Buffer::OnDemand`. `qubes-dmabuf-export/src/server.rs:211-272` checks layout shape, creation flags and recorded size before calling the renderer. It retains the real descriptor size check. The lookup and acquisition run on the same worker with the renderer borrowed for this request. I found no new cross-thread resource ownership or lock inversion.

`vhost-device-gpu/src/renderer.rs:1016-1033` preserves the owned buffer and optional sync file. A requested sync file is reused if present. Only the missing-fence path queries the buffer again. An unrequested fence drops locally. Held fds drop on rejection or after the send.

I traced the retained shipped-feature tests at the syscall boundary. The 512-byte recorded blob received no export for a 1,024-byte layout. Only the two eligible requests exported, each returning one fd. The separate short-actual-buffer case exported once, measured 512 bytes, closed the duplicate and returned no rights. The sync test returned two fds when requested, one otherwise, with no sync ioctl on the supplied-fence path. These tests use memfds. I also replayed all 31 crate tests with `T2ZC_REQUIRE_DEVICES=1`; the virtual DRM card, `udmabuf` and software fence paths could not silently skip.

### 3. Nonblocking HELLO and bounded accept: closed, with the exhaustion caveat above

The crate's `src/sys.rs:213-227` requests both flags in `accept4`. In each of four traced tests the new fd had both flags before the first 48-byte `QDBH` send:

```text
accept4(8, NULL, NULL, SOCK_CLOEXEC|SOCK_NONBLOCK) = 10
sendmsg(10, ... "QDBH" ... iov_len=48 ..., MSG_NOSIGNAL) = 48
```

The send line is abbreviated. The listener registration uses `IN` without edge triggering. The worker bounds the loop at 16 attempts, counts refusals, continues after peer errors, and returns on an empty queue or other accept error. The two-slot connection limit is separate.

I replayed the empty-listener, refused-peer and batch tests. The refused-peer trace includes `EPIPE` followed by progress. The 19-peer test required a second turn. The default-feature server test `every_peer_of_a_flood_gets_an_answer` handled 35 queued peers without needing another connection to trigger a wakeup. The isolated `s26` and `s27` builds caught loss of the budget and level triggering respectively.

### 4. TSan report attribution: closed

`scripts/mutants.py:761-875` identifies the active test before the warning. It still requires two different threads and the two intended functions in their respective access stacks. `--self-test-races` returned 12/12, byte-identical to `logs/races-selftest-r2.out`. `scripts/races-round1-compare.py` reproduced the previous false positive and rejected it under the new matcher.

I also fed both saved `c11` logs to the new matcher in memory. Both originals counted. A completed target followed by the other test no longer counted in either log. Wrong-test, completed-on-the-same-line, completed-on-the-next-line and missing-summary controls also failed as intended.

In `logs/mutants/selected-20261221T073301Z-b680d58d/mut/c11-shmem-plain-stores-unlocked.log`, the target starts at line 15 and the warning follows at 16. The T1 read and T2 write start at 17 and 45, with the intended frames at 37 and 48. The summary is at 92 and exit 66 at 97. I verified the saved kill, not a new sanitizer build.

## Package and test evidence

| Check | Result |
|---|---|
| Server | Both 1.100.1 and Fedora 1.91.1 rosters match. I replayed nine targets per configuration per compiler: shipped 51 passed, 16 ignored; default 140 passed, 19 ignored. Zero failed. The RPM release `%check` roster matches shipped. |
| Commit builds | The six server commit records have 182 passes before the test commit and 191 afterward, each with 35 ignored. The three unit commits have 561, 561 and 573 passes plus 113 observer tests each. |
| Units | I replayed 573 unit, 131 control and 113 observer/notifier tests. All passed. `logs/t3-r2/` also shows 573 passes each on Fedora 41 and 44 and identical 57 launcher and 381 XenStore regression results. The 13 pre-fix checks, including 11 against Round 1, failed their intended assertions. |
| Unit mutants | I checked all 219 unique edits and their named outcomes, then replayed in private copies: 69/69 units, 43/43 control, 107/107 observer. None survived or counted as a checker error. The control lock timeout is an explicitly expected negative, not a passing clean test. |
| Installation | All 39 observations in `logs/r2/install-check.out` match `logs/install/`: 15 fresh/removal and 12 each from r10-rc5 and r11pre3. All three report `rpm -V` success, the right server digest and all 14 bundle checks. The deliberately invalid socket unit failed analysis. The tests used `--nodeps`, not a fully resolved dom0 installation. |
| Messages | 19 exact Git commits: 3 engine, 10 host, 6 units. Author and committer match, no trailers. I replayed the lane's checker with all 19 messages. Result: 19 clean, zero warnings or failures. |
| Lint | Format and standalone crate Clippy checks passed. Whole-server Clippy still exits 101 on both feature sets and compilers. I checked all 14 and 15 source diagnostics per compiler against changed lines. None are on the integration changes. Manifest and engine import warnings remain in the newer build logs. |

The original runner's server ledger is `1aea4e744dfea56e89a9bcde5b4268bb83c19c079128d44caa6768f8145e8d75`. The isolated replay left no modified source copies, binaries or replacement logs in the build directory.

### Artifact identity

| Repository | HEAD | Tree |
|---|---|---|
| rutabaga_gfx | `e5a645ee4d9e694c0f421dacc3d4353dc16916a8` | `1fbae85e67354e10fa1eef815c3545229b9494cb` |
| qubes-virtgpu-host | `dec68d7ca3db487254849c867096947dddcb356c` | `92de8573385bb8070c507b1e446ce8d0acc45c67` |
| virtgpu-units | `838fe1ff7a850eeb4dc8b21c9cf9138cabde9012` | `edd0f7525b0d027894fe44b96768a348a1e1fbdb` |

| Input | SHA-256 |
|---|---|
| `HANDOFF.md` | `f2d023548a2d0af6775492183c3af9ff8ead907ba1ba77786bc183934752db08` |
| `REVIEW-gpt-r1.md` | `087eb42fab0487657854716d42325e1bbfaa9ef7552fe4b3997b0f1ec64a3c17` |
| `rpms/SHA256SUMS` | `86762b302726f661645d2ace90ff7c449d23ebe92a2ec4ef49c467a2970493f5` |
| `qubes-virtgpu-dom0-0^20261221.0728-1.r11.virtgpulab1.fc41.x86_64.rpm` | `48129e59ca9fd2b18c890a2e364410c516f17b1b29e791736b6ed0e1236c0233` |
| `/usr/bin/qubes-virtgpu-host`, 3,197,248 bytes | `06254626f3d58a5fdaad3efa73996581661567f5e3468aa7a09eaba72a17c911` |

All four RPM digests, 22 patches and 16 bundle entries passed their manifests. I compared the server and debug file directly with the RPM payloads. Build ID `d0197b7c90a5f341fc5d3556f471e4307ac2a63b` matches. `readelf -dW` reports only `libgcc_s.so.1`, `libc.so.6` and the ELF loader. There is no RPATH or RUNPATH. I found zero virglrenderer implementation matches in 116 dynamic and 6,013 debug symbols. The latter include 226 native engine, 26 export-crate and 13 host export entries. `--help` offers only DRM. The RPM is unsigned.

All 11 SRPM members matched the prepared inputs. The four Git archive streams and unit bundle reproduced the SRPM hashes. The 40 mapped Rust debugsource files and 14 installed unit files and modes matched. The corrected changelog retains the individual preview versions. This comparison is not a second RPM build.

The host and unit `r11-integrate-r1` tags match the reviewed Round 1 trees. The engine file fingerprint is unchanged. The Round 1 handoff, four RPMs and ten patches verify. `logs-r1/rpmbuild.log` is missing as noted in the handoff, so the archived log set is incomplete.

### Privacy

The original five scanner controls matched their required results. The saved scan covered 1,246 files, followed by the tail and final handoff scans. I compared the scanned histories with Git and all 92 cached archive checksums with the lockfile. My offline, read-only replay covered 1,252 files, eight RPMs, 1,114 payload files and 14 archives containing 16,880 files. Result: **zero reportable findings**. The configured exceptions covered 632 fixture timestamps, 89 scanner-output lines and 756 matches in byte-identical published crate files. This is a scoped scanner result, not proof of absence of every possible secret.

Internal review by GPT 6.3 Astra. No changes to the reviewed source trees, patches, commits, RPMs or saved test evidence.
