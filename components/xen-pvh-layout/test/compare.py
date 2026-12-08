"""Compare pvh_virtio_test results of two builds.

Usage: compare.py BASE_RESULTS PATCHED_RESULTS [CHANGED]
Exit status 0 only if both runs finished (SUMMARY matches the CHECK lines),
both contain every scenario in SCENARIOS, they ran the same number of checks
for each scenario, and every section in UNCHANGED is identical.  With
CHANGED, a comma-separated list of scenarios, every section of every other
scenario must be identical instead.
"""
import re
import sys

SCENARIOS = [
    "memmap pvh-2g-none", "memmap pvh-8g-none",
    "memmap pvh-2g-transport-unset", "memmap hvm-2g-gpu",
    "memmap hvm-8g-none", "memmap pv-2g-gpu", "memmap pvh-2g-gpu",
    "memmap pvh-2g-gpu-rsdp-below-1m", "memmap pvh-8g-gpu",
    "memmap pvh-2g-two-devices", "memmap pvh-rdm-over-first-pages",
    "memmap pvh-rdm-unaligned", "memmap pvh-rdm-up-to-lapic",
    "memmap pvh-rdm-up-to-special", "memmap pvh-hole-full",
    "xenstore pvh-gpu", "xenstore pvh-two-devices", "xenstore hvm-gpu",
    "xenstore pv-gpu", "xenstore pvh-transport-unset",
    "memmap pvh-2g-shm", "memmap pvh-8g-shm", "memmap pvh-2g-two-shm",
    "memmap pvh-2g-shm-and-plain", "memmap pvh-2g-shm-3m",
    "memmap pvh-2g-shm-too-large", "memmap hvm-2g-shm", "memmap pv-2g-shm",
    "memmap pvh-2g-unset-shm", "xenstore pvh-shm",
    "xenstore pvh-shm-and-plain", "memmap pvh-2g-shm-top-rdm",
    "xenstore pvh-shm-read-back",
]
UNCHANGED = [
    "memmap pvh-2g-none", "memmap pvh-8g-none",
    "memmap pvh-2g-transport-unset", "memmap hvm-2g-gpu",
    "memmap hvm-8g-none", "memmap pv-2g-gpu",
    "xenstore hvm-gpu", "xenstore pv-gpu", "xenstore pvh-transport-unset",
    "check hvm-gpu", "check pv-gpu", "check pvh-transport-unset",
]


def load(path):
    sections, cur, summary, checks = {}, None, None, 0
    with open(path) as f:
        for line in f:
            m = re.match(r"^(memmap|xenstore) (\S+): ", line)
            c = re.match(r"^CHECK (\S+) ", line)
            s = re.match(r"^SUMMARY pass=(\d+) fail=(\d+)$", line)
            if m:
                cur = m.group(1) + " " + m.group(2)
                sections.setdefault(cur, []).append(line)
            elif c:
                sections.setdefault("check " + c.group(1), []).append(line)
                checks += 1
                cur = None
            elif s:
                summary = (int(s.group(1)), int(s.group(2)))
                cur = None
            elif line.startswith("  ") and cur:
                sections[cur].append(line)
    return sections, summary, checks


changed = set(filter(None, sys.argv[3].split(","))) \
    if len(sys.argv) > 3 else None
errors, runs = [], {}
for name, path in (("base", sys.argv[1]), ("patched", sys.argv[2])):
    try:
        sections, summary, checks = runs[name] = load(path)
    except OSError as e:
        errors.append("%s: cannot read %s: %s" % (name, path, e.strerror))
        continue
    if summary is None:
        errors.append("%s: no SUMMARY line, the run did not finish" % name)
    elif sum(summary) != checks:
        errors.append("%s: SUMMARY counts %d checks, the file has %d"
                      % (name, sum(summary), checks))
    for key in SCENARIOS:
        if key not in sections:
            errors.append("%s: missing section %s" % (name, key))
    print("%-8s checks=%d summary=%s" % (name, checks, summary))

if len(runs) == 2:
    base, patched = runs["base"][0], runs["patched"][0]
    scopes = sorted(k for k in set(base) | set(patched)
                    if k.startswith("check "))
    for key in scopes:
        nb, np_ = len(base.get(key, [])), len(patched.get(key, []))
        if nb != np_:
            errors.append("%s: base ran %d checks, patched %d"
                          % (key, nb, np_))
    if runs["base"][2] != runs["patched"][2]:
        errors.append("check totals differ: base %d, patched %d"
                      % (runs["base"][2], runs["patched"][2]))
    if changed is None:
        unchanged = UNCHANGED
    else:
        unchanged = sorted(k for k in set(base) | set(patched)
                           if k.split(" ", 1)[1] not in changed)
    for key in unchanged:
        if key not in base or key not in patched:
            errors.append("missing unchanged section %s" % key)
        elif base[key] != patched[key]:
            errors.append("unchanged section differs: %s" % key)
        else:
            print("IDENTICAL  %-32s %d lines" % (key, len(base[key])))

for e in errors:
    print("ERROR " + e)
print("COMPARE %s" % ("FAILED" if errors else "OK"))
sys.exit(1 if errors else 0)
