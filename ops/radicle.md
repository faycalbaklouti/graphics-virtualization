# Radicle mirrors

This repository and an encrypted backup of the project's working state are mirrored on the Radicle
peer-to-peer network, so they stay available without GitHub and without the workstation.

| Repository | RID |
|---|---|
| This repository (`graphics-virtualization`), mirror of GitHub `main` | `rad:znbar1cfBudRTRY54WoW3sgzFxp5` |
| Encrypted backups (`graphics-virtualization-backups`): newest snapshot, split in parts, plus `SHA256SUMS` | `rad:zaRNxnKjGtqnr1jKA8gTzNBBkZQ2` |

Both are published from the same Radicle node and key as the
[Qubes OS security audit's mirrors](https://github.com/faycalbaklouti/qubes-os-security-lab/blob/main/ops/radicle.md):
delegate `did:key:z6MkfFLodFnnnrgbj75nDCtqDsbqQhw5N46RS5vf5n9TQXYk` (alias `faycalbaklouti-qubes-audit`).
The node runs on the build host and only makes outbound connections.

Clone:

    rad clone rad:znbar1cfBudRTRY54WoW3sgzFxp5
    git clone https://iris.radicle.network/znbar1cfBudRTRY54WoW3sgzFxp5.git      # plain git, no Radicle tools
    git clone https://iris.radicle.network/zaRNxnKjGtqnr1jKA8gTzNBBkZQ2.git      # backups; cat part-* > x.gpg

Web views: https://radicle.network/nodes/iris.radicle.network/rad:znbar1cfBudRTRY54WoW3sgzFxp5 (also on
seed.cielago.xyz, seed.heptapod.dev, radicle.jarg.io, radicle.jobby.work and seed.pipapo.org), and for the
backups https://radicle.network/nodes/seed.cielago.xyz/rad:zaRNxnKjGtqnr1jKA8gTzNBBkZQ2.

## Git LFS

Radicle has no Git LFS, so the mirror carries LFS pointer files only. The content of LFS files lives in
the backup repository: every backup snapshot includes the GitHub repository's LFS objects under
`github-lfs/graphics-virtualization/`. The repository has no LFS objects yet, so the current snapshot
records 0. The first backup after a push that adds LFS files picks them up.

To restore LFS content into a clone, copy `github-lfs/graphics-virtualization/lfs/objects` from a decrypted
snapshot into the clone's `.git/lfs/objects`, then run `git lfs checkout`.

## Seeds

Checked on 12 December 2026 at 12:33 UTC from the publishing node. "In sync" means `rad sync status`
shows the seed holding our latest signed refs. "API ok" means the seed's radicle-httpd API
(`/api/v1/repos/<RID>`) returned the expected head commit. "Clone ok" means a plain `git clone` from the
seed gave parts that rejoin to a file byte-identical to the published archive.

| Seed | graphics-virtualization | graphics-virtualization-backups |
|---|---|---|
| iris.radicle.network | in sync, API ok | in sync, clone ok (its API still answered 404) |
| seed.radicle.at | in sync | in sync |
| seed.cielago.xyz | in sync, API ok | in sync, API ok, clone ok |
| seed.heptapod.dev | in sync, API ok | previous snapshot (catching up) |
| radicle.jarg.io | in sync, API ok | in sync, API ok |
| radicle.jobby.work | in sync, API ok | in sync, API ok |
| seed.pipapo.org | in sync, API ok | in sync, API ok |
| tsuchinoko.ovh | in sync | in sync |
| seed1.oak.radicle.garden | in sync | in sync |
| seed2.oak.radicle.garden | in sync | in sync |
| thistle.levitte.org | in sync | in sync |
| seed.clem.gleeze.com | in sync | in sync |
| haruka (`z6MkhXG`) | in sync | previous snapshot |

seed.radicle.at's API answers 404 for these repositories and for the audit's, so it is listed from
`rad sync status` only.

## How updates run

Two systemd user timers on the workstation run the updates. They call scripts on the build host
(`/srv/qubes-lab/radicle/gv/bin/`) over ssh and pass each passphrase on ssh stdin, so the host never
stores either passphrase.

| Timer | When (UTC) | What it runs |
|---|---|---|
| `gv-radicle-mirror.timer` | every 2 hours, at 00:05, 02:05, 04:05 and so on | `sync-mirror.sh`: fetch GitHub `main`, refuse anything that is not a fast-forward, push to Radicle, announce |
| `gv-radicle-backup.timer` | every 6 hours, at 05:50, 11:50, 17:50 and 23:50 | a new encrypted backup snapshot, built and published as below |

A backup run streams a tar of the project's working state to the host: the research and planning
notes, the agent memory repository and the agent session transcripts. The host adds the GitHub LFS
snapshot, lists the tar and refuses to continue if any member looks like a credential file: API tokens
and cloud keys, `*.pem`, `id_*`, `*ed25519*` other than `*.pub`, `*.key`, `credentials*`,
`*passphrase*`. Some committed test logs are named `*.key` (build and test output, no key material). The
tar leaves out their checked-out copies so that the deny list can stay strict; their content stays in the
backup in the git objects of the clone they belong to.

The host then compresses the tar with zstd and encrypts it with GnuPG (symmetric, AES-256), reading
the passphrase from a file descriptor. Before anything is published it proves a restore: it rejoins
the 95 MB parts, checks their sha256 against the archive, decrypts and extracts every file, and compares
five sample files with the originals on the workstation. It then deletes the decrypted copy and the
plaintext tar.

`sync-backups.sh` publishes the newest snapshot the same way as the audit's backups: a new orphan
history on `main`, pushed in stages of two parts per commit, because seeds refuse single fetches above
500 MiB. Only the newest snapshot is kept.

The timers and both passphrase files live on the workstation. The build host stores neither
passphrase. The node is shared with the audit, so its doc covers restarting it after a reboot.

## Restore

    git clone https://iris.radicle.network/zaRNxnKjGtqnr1jKA8gTzNBBkZQ2.git graphics-virtualization-backups
    cd graphics-virtualization-backups
    sha256sum -c SHA256SUMS --ignore-missing
    cat part-* > x.gpg
    sha256sum x.gpg        # must match the last line of SHA256SUMS
    gpg --decrypt x.gpg | zstd -d | tar -x

Paths in the archive are relative to the workstation user's home directory. The passphrase is not
published.
