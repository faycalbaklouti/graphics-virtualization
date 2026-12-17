"""D3: ablate each observation a check reads, and require that check to fail (`./check ablate`).

A positive fixture is judged once in this process, with every read noted against the check that makes it
(raw.CaseData, verdict.Report.check). Then, for every observation a check read, the case is judged again with that one
observation changed, one variant at a time:
  missing  its files are absent (an expect.json key: the key is absent)
  empty    the record printed nothing (its stdout, or a session's events), or the file or the key is empty
  error    the command failed: exit status 1 (127 where the positive's own status is already non-zero: the command
           did not run at all) and an error line on stderr
  other    the same observation of another object present in the fixture: the record of the same name in a sibling
           directory (another stage, qube, role, unit or sub-run) or with another number in its last name (unit-1 and
           unit-2), all of its files swapped in. A tracefs snapshot comes with its ring-buffer statistics (T2,
           common.trace_stats), which the sibling's replace too: the two are one read of one ring buffer, and the
           statistics' own `other` variant swaps them alone
Every check that read the observation must fail on every variant that applies to what it read (APPLIES). A check
meant not to depend on what a variant changes says so in its case module, in ABLATION_EXEMPT, with the reason; an
exemption that matches no passing cell is stale and fails the run too. A check that raises fails closed (verify stops
without a verdict) and is listed as `crash`; checks it kept from running are `aborted`. A check that may end not
applicable (verdict.NOT_APPLICABLE, L6) may do so in a positive; ablated, it must fail like any other, so `n/a` there
is a violation as `pass` is. R6-R93, R6-R96c (qa round 6): but a check that ends not applicable for a capture gap
(verdict.TRACE_GAP_NA) on an emptied file (variant `empty`) is no violation when trace-covers-operation fails in the
same judging, on the same positive, observation, variant and sibling: the case then fails by name, as R6-R53 means it
to. The matrix lists such a cell as `n/a-gap` (gap_cells). A missing or swapped file is no capture gap, and the
binding checks judge it, so any other `n/a`, or a TRACE_GAP_NA one without that failure, stays a violation.
"""
from __future__ import annotations

import fnmatch
import gzip
import importlib
import json
import re
from multiprocessing import get_context
from pathlib import Path

from .cli import judge
from .common import trace_stats
from .raw import CaseData, Missing, observation
from .verdict import NA, TRACE_GAP_NA, Report

VARIANTS = ("missing", "empty", "error", "other")
#: the variants that apply to a check, by the parts of the observation it read (raw.CaseData); a part in none of these
#: (a directory `listing`) has no variant. These are the read kinds' own exceptions, with their reasons:
#:  - a `clock` read judges when a record was taken, not what it printed or returned: the checks that read the record
#:    with cmd() judge those, so empty and error do not apply to it;
#:  - an `exists` read tests presence only: whose record it is and what it holds are judged where it is read;
#:  - an expect.json `key` has no exit status and names no other object in the fixture.
APPLIES = {"missing": {"cmd", "stdout", "stderr", "session", "file", "clock", "exists", "key"},
           "empty": {"stdout", "session", "file", "key"},
           "error": {"cmd", "stdout", "stderr", "session"},
           "other": {"cmd", "stdout", "stderr", "session", "file", "clock"}}
#: what cli.judge reads before any check: invocation.json for the `invocation` check, and expect.json as a whole,
#: whose keys each check reads, and is ablated for, one by one
JUDGE_READS = {"../invocation.json", "../expect.json"}
SUFFIX = {"cmd": ".cmd.json", "session": ".session.tsv", "stdout": ".stdout", "stderr": ".stderr", "file": ""}
SIBLINGS_PER_LEVEL = 3
ERROR_LINE = b"lend-qa ablate: the command failed\n"
VIOLATIONS = ("pass", "absent", NA)
#: the parts of an observation that are its content: a check that reads none of them validates nothing of it
CONTENT = {"cmd", "stdout", "stderr", "session", "file", "key"}
NUMBER = re.compile(r"\d+")


class Ablated(CaseData):
    """A case directory with some files replaced (bytes) or removed (None), keyed by their name under private/
    without .gz, or `../<name>` for a top-level file"""

    def __init__(self, root: Path, overlay: dict[str, bytes | None]):
        super().__init__(root)
        self.overlay = overlay

    def _stored(self, rel: str) -> tuple[str, bytes, bool]:
        if rel in self.overlay:
            if self.overlay[rel] is None:
                raise Missing(rel)
            return f"private/{rel}", self.overlay[rel], False
        return super()._stored(rel)

    def _present(self, rel: str) -> bool:
        return self.overlay[rel] is not None if rel in self.overlay else super()._present(rel)

    def glob(self, pattern: str) -> list[str]:
        found = set(super().glob(pattern))
        for rel, value in self.overlay.items():
            if not rel.startswith("../") and fnmatch.fnmatchcase(rel, pattern):
                if value is None:
                    found.discard(rel)
                else:
                    found.add(rel)
        return sorted(found)

    def _top(self, name: str) -> bytes:
        key = f"../{name}"
        if key in self.overlay:
            if self.overlay[key] is None:
                raise Missing(key)
            return self.overlay[key]
        return super()._top(name)


def plain(root: Path, rel: str) -> bytes:
    path = root / "private" / rel
    return path.read_bytes() if path.is_file() else gzip.decompress((root / "private" / (rel + ".gz")).read_bytes())


def inventory(root: Path) -> dict[str, dict[str, str]]:
    """Every observation of a case directory: name -> {part: file name under private/, without .gz}"""
    found: dict[str, dict[str, str]] = {}
    private = root / "private"
    for path in sorted(p for p in private.rglob("*") if p.is_file()):
        rel = str(path.relative_to(private))
        rel = rel[:-3] if rel.endswith(".gz") else rel
        obs, part = observation(rel)
        found.setdefault(obs, {})[part] = rel
    return found


def kind(files: dict[str, str]) -> str:
    return "file" if "file" in files else "record"


def sibling_groups(inv: dict[str, dict[str, str]]) -> dict[tuple, list[str]]:
    """Observations that differ in one directory of their path, or in one number of their last name"""
    groups: dict[tuple, list[str]] = {}
    for obs, files in inv.items():
        parts = obs.split("/")
        for i in range(len(parts) - 1):
            groups.setdefault(("dir", i, kind(files), *parts[:i], "*", *parts[i + 1:]), []).append(obs)
        for n, m in enumerate(NUMBER.finditer(parts[-1])):
            masked = parts[-1][:m.start()] + "#" + parts[-1][m.end():]
            groups.setdefault(("num", n, kind(files), *parts[:-1], masked), []).append(obs)
    return {k: sorted(v) for k, v in groups.items() if len(v) > 1}


def siblings(obs: str, groups: dict[tuple, list[str]]) -> list[str]:
    """The nearest SIBLINGS_PER_LEVEL observations of each group obs belongs to (another object's record)"""
    found: list[str] = []
    for members in groups.values():
        if obs in members:
            at = members.index(obs)
            near = sorted((m for m in members if m != obs), key=lambda m: abs(members.index(m) - at))
            found += [m for m in near[:SIBLINGS_PER_LEVEL] if m not in found]
    return found


def empty_like(value):
    if isinstance(value, bool) or value is None:
        return None
    return type(value)() if isinstance(value, (str, list, dict, int, float)) else None


def variants(root: Path, obs: str, inv: dict[str, dict[str, str]], groups) -> list[tuple[str, str, dict]]:
    """(variant, sibling, overlay) of one observation; a variant that would change nothing is left out"""
    if obs.startswith("../expect.json#"):
        key = obs.split("#", 1)[1]
        expect = json.loads((root / "expect.json").read_bytes())
        if key not in expect:
            return []
        out = [("missing", "", {"../expect.json": json.dumps({k: v for k, v in expect.items() if k != key}).encode()})]
        empty = empty_like(expect[key])
        if empty is not None and expect[key] != empty:
            out.append(("empty", "", {"../expect.json": json.dumps({**expect, key: empty}).encode()}))
        return out
    files = inv.get(obs)
    if not files:
        return []
    out = [("missing", "", {rel: None for rel in files.values()})]
    content = files.get("session") or files.get("stdout") or files.get("file")
    if content and plain(root, content):
        overlay = {content: b""}
        if "session" in files and "stdout" in files and plain(root, files["stdout"]):
            overlay[files["stdout"]] = b""
        out.append(("empty", "", overlay))
    if "cmd" in files:
        try:
            rec = json.loads(plain(root, files["cmd"]))
        except ValueError:
            rec = None
        if isinstance(rec, dict):
            rec["rc"] = 1 if rec.get("rc") == 0 else 127
            stderr = files.get("stderr")
            out.append(("error", "", {files["cmd"]: json.dumps(rec).encode(),
                                      stderr or f"{obs}.stderr": (plain(root, stderr) if stderr else b"") + ERROR_LINE}))
    for other in siblings(obs, groups):
        overlay: dict[str, bytes | None] = {rel: None for rel in files.values()}
        for part, rel in inv[other].items():
            overlay[obs + SUFFIX[part]] = plain(root, rel)
        pair, other_pair = trace_stats(obs), trace_stats(other)
        if pair in inv and other_pair in inv:
            overlay.update({rel: None for rel in inv[pair].values()})
            for part, rel in inv[other_pair].items():
                overlay[pair + SUFFIX[part]] = plain(root, rel)
        out.append(("other", other, overlay))
    return out


def judge_in_place(case: str, root: Path, overlay: dict) -> tuple[dict[str, tuple[str, str, dict]], dict, bool]:
    """check id -> (pass, fail or crash; detail; reads) for one judging of the case with the overlay in place, the reads
    made outside any check, and whether a check (or the verifier outside one) raised"""
    data = Ablated(root, overlay)
    rep = Report(case, data)
    crash = None
    try:
        judge(rep)
    except Exception as exc:   # fails closed: verify would stop here without a verdict
        crash = (rep.running or "(outside a check)", f"{type(exc).__name__}: {exc}")
    results = {c["id"]: (NA if c.get("state") == NA else "pass" if c["ok"] else "fail", c["detail"], c["reads"])
               for c in rep.checks}
    if crash:
        results[crash[0]] = ("crash", crash[1], {})
    return results, data.outside, crash is not None


def exemptions(case: str) -> dict[tuple[str, str, str], str]:
    return getattr(importlib.import_module(f"lendqa.cases.{case.lower()}"), "ABLATION_EXEMPT", {})


def exempt(rules: dict, check: str, obs: str, variant: str) -> tuple[str, str, str] | None:
    return next((key for key in rules if key[0] == check and key[2] in (variant, "*")
                 and fnmatch.fnmatchcase(obs, key[1])), None)


def readers(base: dict) -> dict[str, dict[str, set[str]]]:
    """observation -> {check: the parts of it the check read} in the positive's judging"""
    found: dict[str, dict[str, set[str]]] = {}
    for check, (_, _, reads) in base.items():
        for obs, parts in reads.items():
            found.setdefault(obs, {})[check] = set(parts)
    return found


_POSITIVE: dict[tuple[str, str], tuple] = {}


def ablate_observation(job: tuple[str, str, str]) -> list[tuple]:
    """Matrix rows for one observation of one positive: (case, positive, check, observation, variant, sibling,
    verdict, detail)"""
    case, root_name, obs = job
    root = Path(root_name)
    if (case, root_name) not in _POSITIVE:
        inv = inventory(root)
        _POSITIVE[case, root_name] = readers(judge_in_place(case, root, {})[0]), inv, sibling_groups(inv)
    by_obs, inv, groups = _POSITIVE[case, root_name]
    by = by_obs.get(obs, {})
    rows = []
    for variant, sibling, overlay in variants(root, obs, inv, groups):
        results, _, crashed = judge_in_place(case, root, overlay)
        for check, parts in sorted(by.items()):
            if not parts & APPLIES[variant]:
                continue
            verdict, detail, _ = results.get(check, ("aborted" if crashed else "absent", "", {}))
            rows.append((case, root.name, check, obs, variant, sibling, verdict, " ".join(str(detail).split())[:240]))
    return rows


#: R6-R93 (qa round 6): a TRACE_GAP_NA cell whose trace-covers-operation cell fails (gap_cells), no violation
GAP_NA = "n/a-gap"


def cell_key(row: tuple) -> tuple:
    """R6-R93 (qa round 6): the cell a matrix row is of: case, positive, observation, variant and sibling"""
    return (row[0], row[1], row[3], row[4], row[5])


def gap_cells(rows: list[tuple]) -> list[tuple]:
    """R6-R93, R6-R96c (qa round 6): the matrix rows, with each cell that ended not applicable for a capture gap
    (verdict.TRACE_GAP_NA) on an emptied file listed as GAP_NA where trace-covers-operation fails on the same cell"""
    gap = " ".join(TRACE_GAP_NA.split())[:240]   # as ablate_observation() keeps a detail
    failed = {cell_key(row) for row in rows
              if row[2] == "trace-covers-operation" and row[6] == "fail"}
    return [row[:6] + (GAP_NA, row[7]) if row[6] == NA and row[7] == gap and row[4] == "empty"
            and cell_key(row) in failed else row for row in rows]


def ablate(positives: list[tuple[str, Path]], workers: int) -> tuple[list[tuple], list[str]]:
    """The matrix of every positive, and the problems: a positive that fails, a read outside any check, a present
    observation that no check reads for its content (only for its clock or presence: S01b R5), a check that passes an
    ablated observation it read without an exemption, and an exemption no cell needs. An observation that must be
    read for its clock or presence alone is exempted as ("*", pattern, "content") with the reason, and listed in the
    matrix as `exempt-unread`."""
    problems, jobs, unread, used = [], [], [], set()
    _POSITIVE.clear()   # the workers fork from here: no positive's reads cached under another verifier
    for case, root in positives:
        base, outside, crashed = judge_in_place(case, root, {})
        failing = sorted(c for c, (v, _, _) in base.items() if v not in ("pass", NA))
        if crashed or failing:
            problems.append(f"{case}/{root.name}: the positive does not pass: {failing}")
        stray = sorted(set(outside) - JUDGE_READS)
        if stray:
            problems.append(f"{case}/{root.name}: read outside any check: {stray[:6]}")
        by_obs, present, rules = readers(base), inventory(root), exemptions(case)
        for obs, by in sorted(by_obs.items()):
            if obs not in present or set().union(*by.values()) & CONTENT:
                continue
            rule = exempt(rules, "*", obs, "content")
            if rule:
                used.add((case, rule))
                unread.append((case, root.name, "*", obs, "content", "", "exempt-unread", rules[rule]))
            else:
                problems.append(f"{case}/{root.name}: {obs} is read only for its clock or presence, by {sorted(by)}")
        jobs += [(case, str(root), obs) for obs in sorted(by_obs)]
    with get_context("fork").Pool(max(1, workers)) as pool:
        rows = gap_cells([row for part in pool.imap(ablate_observation, jobs, chunksize=4) for row in part] + unread)
    for case in sorted({c for c, _ in positives}):
        rules = exemptions(case)
        for i, row in enumerate(rows):
            if row[0] != case or row[6] not in VIOLATIONS:
                continue
            rule = exempt(rules, row[2], row[3], row[4])
            if rule:
                used.add((case, rule))
                rows[i] = row[:6] + (f"exempt-{row[6]}", rules[rule])
            else:
                problems.append(f"{case}/{row[1]} {row[2]} passes {row[3]} {row[4]}{' <- ' + row[5] if row[5] else ''}"
                                f" ({row[6]})")
        problems += [f"{case}: stale exemption {' '.join(k)}" for k in rules if (case, k) not in used]
    return rows, problems


def write_matrix(path: Path, rows: list[tuple]) -> None:
    with path.open("w") as out:
        out.write("case\tpositive\tcheck\tobservation\tvariant\tsibling\tverdict\tdetail\n")
        for row in rows:
            out.write("\t".join(str(x).replace("\t", " ") for x in row) + "\n")
