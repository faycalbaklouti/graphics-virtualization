"""Official Qubes OS security updates that the lab's dom0 builds hold back.

The lab repository rebuilds a few dom0 packages with its patches and pins
them with priority=10, so dnf keeps them even when Qubes OS publishes a newer
version; a few others outrank R4.3's builds by version alone (OVERRIDES).
``qubes-virtgpu-ctl check-upstream`` asks dnf in the UpdateVM, with the lab
repository disabled, which official updates exist and which official build
of each OVERRIDES package is the newest, and stores the answer;
``held_back`` compares it with what is installed. A failed check keeps the
updates that the last successful one found.
"""

from __future__ import annotations

import datetime
import functools
import json
import os
import re
import shlex
import subprocess
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Tuple

#: The lab's rebuilt dom0 packages: the binary package that stands for each
TRACKED = {
    "xen-hypervisor": "Xen",
    "kernel-latest": "Linux kernel (kernel-latest)",
    "libvirt-libs": "libvirt",
    "qubes-core-dom0": "qubes-core-dom0",
    "qubes-core-admin-client": "qubes-core-admin-client",
    "qubes-gui-daemon": "qubes-gui-daemon",
}
#: The packages of each tracked family, by name and pattern: those that the
#: lab repository pins (includepkgs= of [virtgpu-lab] in virtgpu-lab.repo)
#: and the lab's other builds. Upgrading them all, or for OVERRIDES
#: downgrading them, replaces every lab build of that family
FAMILIES = {
    "xen-hypervisor": ("xen", "xen-*", "python3-xen", "python3-xen-*"),
    "kernel-latest": ("kernel-latest", "kernel-latest-*"),
    "libvirt-libs": ("libvirt", "libvirt-*"),
    "qubes-core-dom0": ("qubes-core-dom0", "qubes-core-dom0-*"),
    "qubes-core-admin-client": ("qubes-core-admin-client", "python3-qubesadmin"),
    "qubes-gui-daemon": (
        "qubes-gui-daemon", "qubes-gui-daemon-*", "qubes-gui-dom0", "qubes-audio-daemon", "qubes-audio-dom0",
    ),
}
#: Lab builds made from Qubes' main branch, whose version outranks every R4.3
#: build, and the EVR of the newest R4.3 build whose fixes each one includes:
#: dnf offers no R4.3 update over them, so the check lists the newest official
#: build itself, and a later release of the same version counts as newer
OVERRIDES = {"qubes-gui-daemon": "0:4.3.21-1"}
LAB_REPO = "virtgpu-lab"
SECURITY_TESTING_REPO = "qubes-dom0-security-testing"
CHECK_COMMAND = (
    "qubes-dom0-update",
    "--check-only",
    "--disablerepo=" + LAB_REPO,
    "--enablerepo=" + SECURITY_TESTING_REPO,
)
#: With every lab repository off, the newest available build of a package is
#: the official one. --showduplicates keeps dnf 4 (the UpdateVM of a Debian or
#: Whonix template) from exiting 1 when a newer build than the available ones
#: is installed; each repository then lists its own build
LIST_COMMAND = (
    "qubes-dom0-update",
    "--action=list",
    "--available",
    "--showduplicates",
    "--disablerepo=" + LAB_REPO + "*",
    "--enablerepo=" + SECURITY_TESTING_REPO,
)
#: The UpdateVM downloads all repository metadata for the check
CHECK_TIMEOUT = 20 * 60
CACHE_PATH = "/var/lib/qubes-virtgpu-manager/upstream-check.json"
CACHE_FORMAT = 1
#: Without a held-back update, a successful check older than this tells
#: nothing reliable about current updates
MAX_AGE = datetime.timedelta(hours=48)

#: The release tag of a lab build; t2zc: the zero-copy window builds
LAB_TAG = re.compile(r"\.(?:virtgpulab|t2zc)[0-9]+(?:~[0-9A-Za-z]+)?")
DIST_TAG = re.compile(r"\.fc[0-9]+$")
#: The fields of an update, as dnf's check-update lists them and as the cache
#: stores them
FIELDS = {
    "name": r"[A-Za-z0-9][A-Za-z0-9._+-]*",
    "arch": r"x86_64|noarch|i686",
    "evr": r"(?:[0-9]+:)?[A-Za-z0-9._+~^-]+",
    "repo": r"[A-Za-z0-9._:-]+",
}
CHECK_LINE = re.compile(
    r"^(?P<name>{name})\.(?P<arch>{arch})\s+(?P<evr>{evr})\s+(?P<repo>{repo})\s*$".format(**FIELDS)
)
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def _digit(c: str) -> bool:
    return "0" <= c <= "9"


def _alpha(c: str) -> bool:
    return "a" <= c <= "z" or "A" <= c <= "Z"


def rpmvercmp(a: str, b: str) -> int:
    """rpm's version comparison (rpmio/rpmvercmp.c): -1, 0 or 1"""
    if a == b:
        return 0
    i = j = 0
    while i < len(a) or j < len(b):
        while i < len(a) and not (_digit(a[i]) or _alpha(a[i])) and a[i] not in "~^":
            i += 1
        while j < len(b) and not (_digit(b[j]) or _alpha(b[j])) and b[j] not in "~^":
            j += 1
        if a[i:i + 1] == "~" or b[j:j + 1] == "~":
            if a[i:i + 1] != "~":
                return 1
            if b[j:j + 1] != "~":
                return -1
            i += 1
            j += 1
            continue
        if a[i:i + 1] == "^" or b[j:j + 1] == "^":
            if i == len(a):
                return -1
            if j == len(b):
                return 1
            if a[i] != "^":
                return 1
            if b[j] != "^":
                return -1
            i += 1
            j += 1
            continue
        if i == len(a) or j == len(b):
            break
        isnum = _digit(a[i])
        kind = _digit if isnum else _alpha
        si, sj = i, j
        while i < len(a) and kind(a[i]):
            i += 1
        while j < len(b) and kind(b[j]):
            j += 1
        one, two = a[si:i], b[sj:j]
        if not two:
            return 1 if isnum else -1
        if isnum:
            one, two = one.lstrip("0"), two.lstrip("0")
            if len(one) != len(two):
                return 1 if len(one) > len(two) else -1
        if one != two:
            return 1 if one > two else -1
    if i == len(a) and j == len(b):
        return 0
    return -1 if i == len(a) else 1


def split_evr(evr: str) -> Tuple[int, str, str]:
    epoch, _, rest = evr.rpartition(":")
    version, _, release = rest.partition("-")
    return (int(epoch) if epoch else 0), version, release


def evr_compare(a: str, b: str) -> int:
    ea, va, ra = split_evr(a)
    eb, vb, rb = split_evr(b)
    if ea != eb:
        return 1 if ea > eb else -1
    return rpmvercmp(va, vb) or rpmvercmp(ra, rb)


def is_lab_build(evr: str) -> bool:
    return bool(LAB_TAG.search(split_evr(evr)[2]))


def base_evr(evr: str) -> str:
    """EVR without the lab's release tag and the dist tag: the official
    build that a lab build was made from"""
    epoch, version, release = split_evr(evr)
    release = DIST_TAG.sub("", LAB_TAG.sub("", release))
    return "{}:{}-{}".format(epoch, version, release)


@dataclass
class Update:
    name: str
    arch: str
    evr: str
    repo: str


@dataclass
class UpstreamCheck:
    """A check, or after a failed one, the last successful check (ok, its
    time and updates) with the failed one's time in last_attempt and its
    error"""

    checked: str
    ok: bool
    error: str = ""
    updates: List[Update] = field(default_factory=list)
    last_attempt: str = ""

    def to_dict(self) -> Dict:
        return {"format": CACHE_FORMAT, **asdict(self)}


@dataclass
class HeldBack:
    name: str
    label: str
    installed: str
    official: str
    repo: str


def parse_check_output(text: str) -> List[Update]:
    """The updates that dnf's check-update listed: only lines of exactly
    NAME.ARCH EVR REPO; the rest (progress, headers) is ignored"""
    updates = []
    for line in text.splitlines():
        m = CHECK_LINE.match(line.strip())
        if m:
            updates.append(Update(**m.groupdict()))
    return updates


def newest_per_package(updates: List[Update]) -> List[Update]:
    """The highest EVR of each package name, in order of first appearance:
    several enabled repositories list a build each"""
    newest: Dict[str, Update] = {}
    for update in updates:
        best = newest.get(update.name)
        if best is None or evr_compare(update.evr, best.evr) > 0:
            newest[update.name] = update
    return list(newest.values())


def now_utc() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def dom0_update(command, ok_statuses, runner=subprocess.run) -> Tuple[Optional[subprocess.CompletedProcess], str]:
    """Run qubes-dom0-update: its process, or None and why it failed"""
    try:
        proc = runner(
            list(command),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
            timeout=CHECK_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return None, "qubes-dom0-update did not finish in {} minutes".format(CHECK_TIMEOUT // 60)
    except OSError as exc:
        return None, str(exc)
    if proc.returncode in ok_statuses:
        return proc, ""
    tail = " ".join((proc.stderr or proc.stdout or "").strip().splitlines()[-3:])
    return None, "qubes-dom0-update exited {}: {}".format(proc.returncode, tail)


def run_check(runner=subprocess.run) -> UpstreamCheck:
    """Run qubes-dom0-update --check-only with the lab repository disabled:
    exit status 0 means no update, 100 updates, anything else an error; then
    list the newest official build of each OVERRIDES package"""
    checked = now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")
    proc, error = dom0_update(CHECK_COMMAND, (0, 100), runner)
    if proc is None:
        return UpstreamCheck(checked=checked, ok=False, error=error)
    updates = parse_check_output(proc.stdout) if proc.returncode == 100 else []
    proc, error = dom0_update(LIST_COMMAND + tuple(OVERRIDES), (0,), runner)
    if proc is None:
        return UpstreamCheck(checked=checked, ok=False, error=error)
    updates += newest_per_package([u for u in parse_check_output(proc.stdout) if u.name in OVERRIDES])
    return UpstreamCheck(checked=checked, ok=True, updates=updates)


def merge(previous: Optional[UpstreamCheck], latest: UpstreamCheck) -> UpstreamCheck:
    """What to store after LATEST: a failed check keeps the updates of the
    last successful one, so that a known held-back update stays shown"""
    if latest.ok or previous is None or not previous.ok:
        return latest
    return UpstreamCheck(
        checked=previous.checked, ok=True, error=latest.error, updates=previous.updates, last_attempt=latest.checked
    )


def store(check: UpstreamCheck, path: Optional[str] = None) -> None:
    path = path or CACHE_PATH
    tmp = path + ".new"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(check.to_dict(), f, indent=1)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def load(path: Optional[str] = None) -> Optional[UpstreamCheck]:
    """The stored check, or None when there is none or it is not one: every
    field must have the form that run_check gives it"""
    try:
        with open(path or CACHE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("format") != CACHE_FORMAT or not isinstance(data["ok"], bool):
            return None
        updates = [Update(**{k: u[k] for k in FIELDS}) for u in data["updates"]]
        check = UpstreamCheck(
            checked=data["checked"],
            ok=data["ok"],
            error=data.get("error", ""),
            updates=updates,
            last_attempt=data.get("last_attempt", ""),
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    valid = (
        all(isinstance(v, str) for v in (check.checked, check.error, check.last_attempt))
        and TIMESTAMP.fullmatch(check.checked)
        and (not check.last_attempt or TIMESTAMP.fullmatch(check.last_attempt))
        and all(isinstance(getattr(u, k), str) and re.fullmatch(p, getattr(u, k)) for u in updates for k, p in FIELDS.items())
    )
    return check if valid else None


def installed_evrs(runner=subprocess.run) -> Dict[str, List[str]]:
    """EPOCH:VERSION-RELEASE of each installed TRACKED package (all of the
    installed kernel-latest versions)"""
    proc = runner(
        ["rpm", "-q", "--qf", "%{NAME} %{EPOCHNUM}:%{VERSION}-%{RELEASE}\\n", *TRACKED],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        check=False,
    )
    found: Dict[str, List[str]] = {}
    for line in proc.stdout.splitlines():
        name, _, evr = line.partition(" ")
        if name in TRACKED and evr:
            found.setdefault(name, []).append(evr)
    return found


def held_back(installed: Dict[str, List[str]], updates: List[Update]) -> List[HeldBack]:
    """Official updates of a package with a lab build installed that are
    newer than every installed build of it, lab builds counted as the build
    they were made from (an installonly kernel keeps the lab build installed
    beside the official one); of OVERRIDES, official builds newer than the
    R4.3 release that the lab build includes"""
    held = []
    order = functools.cmp_to_key(evr_compare)
    for update in updates:
        evrs = installed.get(update.name, ())
        lab = sorted((evr for evr in evrs if is_lab_build(evr)), key=order)
        if update.name not in TRACKED or not lab:
            continue
        if update.name in OVERRIDES:
            newer = evr_compare(DIST_TAG.sub("", update.evr), OVERRIDES[update.name]) > 0
        else:
            newer = evr_compare(DIST_TAG.sub("", update.evr), max((base_evr(evr) for evr in evrs), key=order)) > 0
        if newer:
            held.append(HeldBack(update.name, TRACKED[update.name], lab[-1], update.evr, update.repo))
    return held


def upgrade_command(held: List[HeldBack]) -> str:
    """The commands that install the official builds of each held-back
    package's whole family instead of the lab builds: an upgrade past the
    pinned ones, and with every lab repository off a downgrade below those
    that outrank R4.3 (OVERRIDES)"""
    commands = []
    for action, disable, override in (("upgrade", LAB_REPO, False), ("downgrade", LAB_REPO + "*", True)):
        group = [h for h in held if (h.name in OVERRIDES) == override]
        if not group:
            continue
        cmd = ["sudo", "qubes-dom0-update", "--disablerepo=" + disable]
        if any(h.repo == SECURITY_TESTING_REPO for h in group):
            cmd.append("--enablerepo=" + SECURITY_TESTING_REPO)
        cmd.append("--action=" + action)
        for name in sorted({h.name for h in group}):
            cmd.extend(FAMILIES[name])
        commands.append(" ".join(shlex.quote(part) for part in cmd))
    return " && ".join(commands)


def families(conjunction: str) -> str:
    """The tracked families by label, for messages: A, B and C"""
    labels = list(TRACKED.values())
    return "{} {} {}".format(", ".join(labels[:-1]), conjunction, labels[-1])


@dataclass
class SecurityStatus:
    #: "ok", "held-back" or "unknown"
    level: str
    message: str
    command: str = ""
    checked: str = ""
    held: List[HeldBack] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return asdict(self)


def security_status(
    installed: Dict[str, List[str]], check: Optional[UpstreamCheck], now: Optional[datetime.datetime] = None
) -> SecurityStatus:
    if not any(is_lab_build(evr) for evrs in installed.values() for evr in evrs):
        return SecurityStatus("ok", "No lab build of {} is installed.".format(families("or")))
    if check is None:
        return SecurityStatus(
            "unknown",
            "The check for official Qubes OS security updates has not run. Lab builds of {} hold such "
            "updates back. Run: sudo qubes-virtgpu-ctl check-upstream".format(families("and")),
            command="sudo qubes-virtgpu-ctl check-upstream",
        )
    try:
        checked = datetime.datetime.strptime(check.checked, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        checked = None
    failed = " The latest check, at {}, failed: {}.".format(check.last_attempt, check.error) if check.last_attempt else ""
    held = held_back(installed, check.updates) if check.ok else []
    if held:
        # Shown at any age: it ends when an installed build is as new as the
        # official one, which held_back reads from the packages installed now.
        command = upgrade_command(held)
        items = "; ".join("{} {} ({}), lab build {}".format(h.label, h.official, h.repo, h.installed) for h in held)
        return SecurityStatus(
            "held-back",
            "SECURITY: Qubes OS has newer official updates than the lab builds installed here: {} (checked {}). "
            "Installing them replaces the lab builds, and the GPU features of those builds stop working "
            "until the lab publishes rebuilds. To install them now: {}{}".format(items, check.checked, command, failed),
            command=command,
            checked=check.checked,
            held=held,
        )
    if not check.ok or checked is None or (now or now_utc()) - checked > MAX_AGE:
        reason = check.error if not check.ok else "the last successful one is from {}".format(check.checked)
        return SecurityStatus(
            "unknown",
            "No recent check for official Qubes OS security updates ({}). Lab builds hold such "
            "updates back. Run: sudo qubes-virtgpu-ctl check-upstream{}".format(reason, failed),
            command="sudo qubes-virtgpu-ctl check-upstream",
            checked=check.checked,
        )
    return SecurityStatus(
        "ok",
        "No official Qubes OS update is held back (checked {}).{}".format(check.checked, failed),
        checked=check.checked,
    )
