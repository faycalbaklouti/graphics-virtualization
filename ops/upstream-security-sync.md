# Upstream security sync

The lab repository pins its rebuilds of Xen, kernel-latest, libvirt and qubes-core-dom0 with `priority=10`, so a newer official Qubes OS update of one of them waits until the lab publishes a rebuild. [Qubes issue 8972](https://github.com/QubesOS/qubes-issues/issues/8972) asks that kernel fixes reach security-testing within a day. `upstream-security-sync.py` finds each official update that a lab rebuild is behind, so the rebuild can start the same day.

## What it checks

For each channel (`current` and `security-testing` by default) it reads `https://yum.qubes-os.org/r4.3/<channel>/dom0/fc41/`, and it reads the lab's dom0 repository. It parses nothing before `repomd.xml` has a good signature by its pinned key (Qubes R4.3 `F3FA3F99…7F3FADA4`, lab `DCC9B959…30E4355C`) and the primary metadata matches the checksum in it. A lab build is behind when the newest official build has a higher version than the build that the lab's newest rebuild was made from: `4.19.6-9.fc41` is ahead of `4.19.6-7.virtgpulab3.fc41`, while `4.19.6-7.fc41` is not.

| Exit status | Meaning |
|---|---|
| 0 | no lab build is behind |
| 10 | at least one is behind: each gets one item in `--queue`, written once |
| 1 | a repository could not be read or failed its signature or checksum, or the queue could not take an item |

A warning is printed when a channel's signed revision is more than 7 days old, which a frozen mirror would show.

Signed metadata is still read defensively. Metadata that declares a document type (the only place where XML entities can be declared), that is larger than 512 MiB uncompressed, whose primary metadata is not a file in `repodata/`, or whose tracked packages have a version with characters that RPM does not use is exit status 1, and nothing is queued.

## Where it runs

- On the build host, as a user timer every 6 hours: copy `systemd/upstream-security-sync.{service,timer}` to `~/.config/systemd/user/`, write `~/.config/qubes-virtgpu/upstream-security-sync.env` with `REPO`, `LAB_KEY`, `QUEUE` and optionally `ON_NEW_ITEM` (a command that gets each new item's path), then run `systemctl --user enable --now upstream-security-sync.timer`. The unit fails while a rebuild is due.
- On GitHub, `.github/workflows/upstream-security-sync.yml` runs every 6 hours and fails while a lab build is behind, with the report in the run summary.

The queue only records what to rebuild. Rebasing the lab's patches onto the new official release, building, testing and signing stay a rebuild lane's work.

The comparison code is shared with `qubes-virtgpu-manager`, whose `qubes-virtgpu-ctl check-upstream` runs the same comparison in dom0 through `qubes-dom0-update --check-only`.
