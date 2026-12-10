"""KUnit citations (PLAN A26, A27): a check whose evidence is privcmd's KUnit run on the final series cites it by
test name, commit and log sha256. collect copies each source's log into the case (`kunit/<source>`, a `cat` command
record) and writes `kunit/<source>.json` ({"log", "commit", "sha256", "tests"}); expect.json pins each source's
commit and sha256 (`kunit.<source>`), read from the lane's HANDOFF.md."""
from __future__ import annotations

import hashlib
import re

from .raw import CaseData
from .verdict import Outcome

# The final series: privcmd's upstream round 4 and the R4.3 kernel's merged KUnit run.
SOURCES = ("privcmd", "r43-kernel")
SUITE = "xen_privcmd_lend"
RESULT = re.compile(r"^(?P<indent>\s*)(?P<status>not ok|ok) (?P<n>\d+) (?P<name>[^\s#]+)\s*(?:#\s*(?P<directive>\S*).*)?$")
BUILT = re.compile(r"^Linux version \S+-g(?P<sha>[0-9a-f]{12}) ", re.M)
HEX40 = re.compile(r"^[0-9a-f]{40}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def ktap(text: str) -> tuple[dict[str, dict], list[str]]:
    """KTAP result lines: {suite: {"ok": bool, "tests": {test: bool}}} and every `not ok` line. A subtest's
    result lines are indented and come before their suite's own result line; `ok ... # SKIP` is not a pass."""
    suites: dict[str, dict] = {}
    pending: dict[str, bool] = {}
    failed = []
    for line in text.splitlines():
        m = RESULT.match(line)
        if not m:
            continue
        ok = m["status"] == "ok" and (m["directive"] or "").upper() != "SKIP"
        if m["status"] != "ok":
            failed.append(line.strip())
        if m["indent"]:
            pending[m["name"]] = ok
        else:
            suites[m["name"]] = {"ok": ok, "tests": pending}
            pending = {}
    return suites, failed


def passed(suites: dict[str, dict], test: str) -> bool:
    """`suite.test`: that test's own line and its suite's are ok; `suite`: the suite and every test in it are ok."""
    suite, _, name = test.partition(".")
    found = suites.get(suite)
    if found is None or not found["ok"] or not found["tests"]:
        return False
    return found["tests"].get(name) is True if name else all(found["tests"].values())


def source_problems(data: CaseData, expect: dict, source: str, tests: list[str]) -> tuple[list[str], str]:
    pin = expect.get("kunit", {}).get(source, {})
    commit, sha = str(pin.get("commit", "")), str(pin.get("sha256", ""))
    if not HEX40.match(commit) or not HEX64.match(sha):
        return [f"{source}: expect.json pins no 40-hex commit and 64-hex sha256"], source
    record, log = data.json(f"kunit/{source}.json"), data.cmd(f"kunit/{source}")
    raw = data.bytes(f"kunit/{source}.stdout")
    got = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8", "replace")
    built = BUILT.search(text)
    suites, failed = ktap(text)
    problems = [p for p, bad in (
        (f"{source}: copying the log exited {log.rc}", log.rc != 0),
        (f"{source}: log sha256 {got[:12]}, recorded {str(record.get('sha256'))[:12]}, pinned {sha[:12]}",
         not got == record.get("sha256") == sha),
        (f"{source}: recorded commit {str(record.get('commit'))[:12]}, pinned {commit[:12]}", record.get("commit") != commit),
        (f"{source}: kernel built from {built['sha'] if built else 'no Linux version line'}, not {commit[:12]}",
         not built or not commit.startswith(built["sha"])),
        (f"{source}: the record cites {record.get('tests')}, not {tests}", sorted(record.get("tests") or []) != sorted(tests)),
        (f"{source}: not ok lines {failed[:2]}", bool(failed)),
    ) if bad]
    problems += [f"{source}: {t} did not pass (or is missing)" for t in tests if not passed(suites, t)]
    return problems, f"{source} {commit[:12]} log sha256 {got[:16]}"


def cited(data: CaseData, expect: dict, tests: list[str]) -> Outcome:
    """Every source's copied log has its pinned sha256, was built from its pinned commit, and passes every named test
    (KTAP `ok`), with no `not ok` line anywhere."""
    problems, cites = [], []
    for source in SOURCES:
        found, cite = source_problems(data, expect, source, tests)
        problems += found
        cites.append(cite)
    return not problems, f"KUnit evidence {', '.join(tests)}: {'; '.join(cites)}; problems {problems[:3]}"
