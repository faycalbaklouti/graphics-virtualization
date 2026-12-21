#!/usr/bin/python3
"""Scan the tracked files of this repository for identifiers that must never
be published: IPv4 addresses outside the ranges that tests and documents may
use, AWS resource IDs and access keys, private keys, and service tokens.

Exact values that only the maintainers know (host names, addresses) can be
added without publishing them: PRIVACY_DENYLIST holds one literal per line,
matched case-insensitively, for example from a CI secret. Findings print as
FILE:LINE RULE, never with the matched text.

A version number in a record that must stay as captured, which no rule below
tells from an address, is listed in privacy-scan-exceptions.txt next to this
script: the SHA-256 of the number, FILE:LINE and why it is a version. A
changed number or a moved line is a finding again.

usage: privacy-scan.py [REPO]   (exit 0: no finding; 1: findings; 2: error)"""

import hashlib
import ipaddress
import os
import re
import subprocess
import sys

ALLOWED_NETWORKS = tuple(
    ipaddress.ip_network(n)
    for n in (
        "0.0.0.0/32",
        "127.0.0.0/8",
        "10.0.2.0/24",
        "10.137.0.0/16",
        "10.138.0.0/16",
        "10.139.0.0/16",
        "192.168.0.0/16",
        "192.0.2.0/24",
        "198.51.100.0/24",
        "203.0.113.0/24",
        "255.255.255.0/24",
    )
)
RULES = (
    ("aws-resource-id", re.compile(rb"\b(?:i|vol|snap|ami|sg|subnet|vpc|eni|igw|rtb|eipalloc)-[0-9a-f]{17}\b")),
    ("aws-access-key", re.compile(rb"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("aws-secret-key", re.compile(rb"(?i)aws_secret_access_key\s*[=:]\s*[A-Za-z0-9/+]{40}")),
    ("private-key", re.compile(rb"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----")),
    ("pgp-private-key", re.compile(rb"-----BEGIN PGP PRIVATE " rb"KEY BLOCK-----")),
    ("github-token", re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b")),
    ("slack-token", re.compile(rb"\bxox[abprs]-[0-9A-Za-z-]{10,}\b")),
    ("matrix-token", re.compile(rb"\bsyt_[A-Za-z0-9_]{20,}\b")),
)
IPV4 = re.compile(rb"(?<![0-9.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9]|\.[0-9])")
# Four-part version numbers look like addresses. These forms are not
# findings: a version with its release, in a package name or an RPM
# dependency (name-1.2.3.4-1.fc41, name = 1.2.3.4-1.fc41), and a number right
# after a word that names it, on the same line (conformance=1.4.0.0,
# version 1.2.3.4, section 2.1.2.1, §2.1.2.1, virtio 1.3, 2.1.2.1). \Z, since $
# also matches before a newline that ends the text before the number.
RELEASE = re.compile(rb"-[0-9]+(?:\.[A-Za-z0-9_]+)*")
DEPENDENCY = re.compile(rb"(?:[<>]=?|=) \Z")
VERSION_MARKER = re.compile(
    rb"(?i)(?:(?:conformance|version|section)[=: \t]+|\xc2\xa7[ \t]*|\bvirtio [0-9]+\.[0-9]+,[ \t]*)\Z"
)
EXCEPTIONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "privacy-scan-exceptions.txt")


def is_version(data, match):
    before = data[max(0, match.start() - 32) : match.start()]
    if (before.endswith(b"-") or DEPENDENCY.search(before)) and RELEASE.match(data, match.end()):
        return True
    return VERSION_MARKER.search(before) is not None


def exceptions(path=None):
    """(SHA-256, FILE:LINE) of each listed version number"""
    path = path or EXCEPTIONS
    listed = set()
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if not line.strip() or line.startswith("#"):
                continue
            fields = line.split(None, 2)
            if len(fields) != 3 or not re.fullmatch("[0-9a-f]{64}", fields[0]) or not re.fullmatch(r"\S+:[1-9][0-9]*", fields[1]):
                raise ValueError("{}:{}: not SHA256 FILE:LINE REASON".format(path, n))
            listed.add((fields[0], fields[1]))
    return listed


LFS_POINTER = b"version https://git-lfs.github.com/spec/v1\n"


def tracked_files(repo):
    out = subprocess.run(
        ["git", "-C", repo, "ls-files", "-z"], stdout=subprocess.PIPE, check=True
    ).stdout
    return [p.decode() for p in out.split(b"\0") if p]


def denylist():
    values = os.environ.get("PRIVACY_DENYLIST", "")
    return [v.strip().lower().encode() for v in values.splitlines() if v.strip()]


def findings_in(data, deny):
    """(offset, rule, SHA-256 of an address-like match or None) of each finding"""
    for rule, pattern in RULES:
        for m in pattern.finditer(data):
            yield m.start(), rule, None
    for m in IPV4.finditer(data):
        try:
            addr = ipaddress.ip_address(m.group().decode())
        except ValueError:
            continue
        if not any(addr in net for net in ALLOWED_NETWORKS) and not is_version(data, m):
            yield m.start(), "ipv4-address", hashlib.sha256(m.group()).hexdigest()
    lowered = data.lower()
    for index, value in enumerate(deny):
        start = lowered.find(value)
        while start != -1:
            yield start, "denylist-{}".format(index + 1), None
            start = lowered.find(value, start + 1)


def scan(repo, files, deny, listed=frozenset()):
    findings = []
    for path in files:
        full = os.path.join(repo, path)
        if os.path.islink(full) or not os.path.isfile(full):
            continue
        with open(full, "rb") as f:
            data = f.read()
        if data.startswith(LFS_POINTER):
            continue
        for offset, rule, digest in findings_in(data, deny):
            line = data.count(b"\n", 0, offset) + 1
            if (digest, "{}:{}".format(path, line)) not in listed:
                findings.append((path, line, rule))
    return findings


def main(argv):
    repo = argv[1] if len(argv) > 1 else "."
    try:
        files = tracked_files(repo)
        listed = exceptions()
    except (OSError, ValueError, subprocess.CalledProcessError) as err:
        print("privacy-scan: {}".format(err), file=sys.stderr)
        return 2
    deny = denylist()
    findings = scan(repo, files, deny, listed)
    for path, line, rule in sorted(set(findings)):
        print("{}:{} {}".format(path, line, rule))
    print(
        "PRIVACY_SCAN files={} denylist_values={} findings={}".format(
            len(files), len(deny), len(set(findings))
        )
    )
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
