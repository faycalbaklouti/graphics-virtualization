"""./check rounds: each round's fixes, shown on inputs that the round before judged wrongly.

Six tables, each run between two trees and on the newer tree's own fixtures and mutants as handed off:
tests/round2.json, round 1's tree against round 2's; tests/round3.json, round 2's against round 3's (58a475c);
tests/round3b.json, round 3's against round 3b's (d84aa14); tests/round4.json, round 3b's against round 4's (53fedd8);
tests/round5.json, round 4's against this one; tests/round5b.json, the S01 revision's (round 5 stage 1's branch
lending-r5-s01, 30a2249, against this one); tests/round5c.json, S01c's (the revision's branch lending-r5-s01b,
ee19d00, against this one). Entry kinds, "older" and "newer" being the pair's trees:
  negative           the older verifier passes the fixture (its verdict; with "compare": "check" only the named check,
                     for S08 inputs, which round 2 rejects at ram-control-succeeds whatever else they hold), the newer
                     one fails it with the named check. With "older": {"positive", optional "file", "from", "to"},
                     the older verifier judges its own positive with that one change instead: the same defect in
                     the older probe's line format, for a decision whose new format no older check can read, or
                     whose new positive the older verifier rejects whatever the defect (round 3b's S11 stdio)
  positive           the older verifier fails the fixture with the named check, the newer one passes it, the named
                     check included; with "state": "n/a", the newer one ends the named check not applicable (L6)
  contract           the older `check contract` accepts a stand-in tree pair (tests/contract_trees.py, test doubles),
                     the newer one rejects it with a line containing the named check
  contract-positive  the other way round: the older rejects a matching stand-in, the newer accepts it
  unit               the newer tree's unit test (module.Class.method) fails against the older tree's lendqa, on the
                     test itself and not on loading it, and passes against the newer one (both with the newer
                     tree's fixtures)
  ablated            D3: the newer tree's positive with one observation ablated as `./check ablate` does it
                     ("positive", "observation", "variant", optional "sibling"): the older verifier passes it (with
                     "compare": "check", the named check passes it while another check of the older tree reads the
                     same record and fails), the newer one fails it with the named check
Every entry names mutants of the newer tree that have a `caught_by`, and every item of the round has an entry.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, NamedTuple

ITEMS = {"round2": [f"D{n}" for n in (1, 2, 3, 4, 5, 6, 7, 8, 10)] + [f"F{n}" for n in range(1, 18)],
         "round3": [f"D{n}" for n in range(1, 10)], "round3b": ["D4", "D5"] + [f"A{n}" for n in range(24, 31)],
         "round4": [f"F{n}" for n in range(1, 12)] + [f"W{n}" for n in (*range(1, 7), *range(20, 32), *range(40, 54),
                                                                    *range(60, 64))],
         "round5": ["F7", "D1", "D3", "X1", "D2", "F1", "F2", "F3", "F4", "F5", "F6", "L1", "L2", "L3", "L4", "L5", "L6", "T1", "T2", "T3", "T4", "T5", "T6", "T7", "A33", "A34-reuse", "A34-lender", "V1", "V2", "V3", "V4", "V5", "V6"], "round5b": ["R1", "R2", "R3", "R4", "R5", "R6", "R8", "R9", "S01b-F2", "S01b-F3", "S01b-F4"],
         "round5c": ["S01c-1", "S01c-2", "S01c-3"]}
LABELS = {"round2": ("round 1", "round 2"), "round3": ("round 2", "round 3"), "round3b": ("round 3", "round 3b"),
          "round4": ("round 3b", "round 4"), "round5": ("round 4", "round 5"),
          "round5b": ("stage 1 (lending-r5-s01)", "the S01 revision"),
          "round5c": ("the S01 revision (lending-r5-s01b)", "S01c")}


class Pair(NamedTuple):
    table: str
    older: Path
    newer: Path


class Run(NamedTuple):
    tmp: Path
    verifier_env: Callable[[], dict]


def verify(tree: Path, case: str, src: Path, work: Path, run: Run, change: dict | None = None) -> tuple[int, dict | None]:
    shutil.copytree(src, work, ignore=shutil.ignore_patterns("NEGATIVE.json"))
    for path in (work, *work.rglob("*")):   # an older tree's fixtures may be read-only, and copytree keeps their mode
        if not path.is_symlink():
            path.chmod(path.stat().st_mode | 0o200)
    if change and "file" in change:
        target = work / change["file"]
        text = target.read_text()
        if text.count(change["from"]) != 1:
            return -1, None
        target.write_text(text.replace(change["from"], change["to"]))
    proc = subprocess.run([sys.executable, str(tree / "lend-qa"), case, "verify", str(work)], capture_output=True,
                          text=True, env=run.verifier_env(), timeout=900)
    report = work / f"{case}.json"
    return proc.returncode, json.loads(report.read_text()) if report.is_file() else None


def fixture(entry: dict, pair: Pair, run: Run) -> tuple[str, bool, str, bool, str]:
    kind, name = entry.get("kind", "negative"), entry.get("negative") or entry["positive"]
    src = (pair.newer / "fixtures/negative" / name if kind == "negative"
           else pair.newer / "fixtures/positive" / name)
    if not src.is_dir():
        return f"{kind} {name}", False, "has no such fixture", False, "not run"
    case = json.loads((src / "NEGATIVE.json").read_text())["case"] if kind == "negative" else name.split("/", 1)[0]
    key = re.sub(r"[^\w.-]", "-", f"{pair.table}-{entry['item']}-{kind}-{name}-{entry['check']}")
    older = entry.get("older")
    if older:
        rc_old, old = verify(pair.older, case, pair.older / "fixtures/positive" / older["positive"],
                             run.tmp / "older" / key, run, older)
        name += (f" (older: its {older['positive']}, {older['file']}: {older['from']!r} -> {older['to']!r})" if "file" in older
                 else f" (older: its {older['positive']} as it is)")
    else:
        rc_old, old = verify(pair.older, case, src, run.tmp / "older" / key, run)
    rc_new, new = verify(pair.newer, case, src, run.tmp / "newer" / key, run)
    old_failed, new_failed = (old or {}).get("failed", []), (new or {}).get("failed", [])
    if kind == "positive":
        return (f"positive {name}", rc_old != 0 and entry["check"] in old_failed, f"fails {old_failed}",
                *positive_new(entry, rc_new, new))
    return (f"negative {name}", *rejected(entry, rc_old, old, rc_new, new))


def positive_new(entry: dict, rc_new: int, new: dict | None) -> tuple[bool, str]:
    """A positive entry's newer side: the newer verifier passes the fixture, and the named check ends in the state the
    entry gives: not applicable with "state": "n/a" (L6, verdict.NOT_APPLICABLE), else PASS"""
    new_failed = (new or {}).get("failed", [])
    na = entry["check"] in (new or {}).get("not_applicable", [])
    ok = rc_new == 0 and (new or {}).get("verdict") == "PASS" and na == (entry.get("state") == "n/a")
    return ok, f"fails {new_failed}" if new_failed else f"PASS, {entry['check']} {'not applicable' if na else 'passes'}"


def rejected(entry: dict, rc_old: int, old: dict | None, rc_new: int, new: dict | None) -> tuple[bool, str, bool, str]:
    """The older verifier accepts the input (its verdict, or with "compare": "check" the named check alone) and the
    newer one fails it with the named check"""
    old_failed, new_failed = (old or {}).get("failed", []), (new or {}).get("failed", [])
    if entry.get("compare") == "check":
        mine = [c for c in (old or {}).get("checks", []) if c["id"] == entry["check"]]
        old_ok, old_text = len(mine) == 1 and mine[0]["ok"], f"{entry['check']} {'passes' if mine and mine[0]['ok'] else 'fails or is absent'} (compare=check)"
    else:
        old_ok, old_text = rc_old == 0 and (old or {}).get("verdict") == "PASS", f"fails {old_failed}" if old_failed else "PASS"
    return (old_ok, old_text, rc_new != 0 and entry["check"] in new_failed,
            f"fails {entry['check']}" if entry["check"] in new_failed else f"fails {new_failed}, not {entry['check']}")


def contract_trees(tree: Path, out: Path, variant: str) -> list[str]:
    """`check contract` arguments for a stand-in pair built by the newer tree's tests/contract_trees.py"""
    code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); from tests import contract_trees as c; "
            "print(*c.build(Path(sys.argv[2]), sys.argv[3]))")
    made = subprocess.run([sys.executable, "-c", code, str(tree), str(out), variant], capture_output=True, text=True,
                          check=True, timeout=300).stdout.split()
    return [arg for flag, path in zip(("--xen-tree", "--privcmd-tree"), made) if path != "None" for arg in (flag, path)]


def contract(entry: dict, pair: Pair, run: Run) -> tuple[str, bool, str, bool, str]:
    argv = contract_trees(pair.newer, run.tmp / "contract" / f"{pair.table}-{entry['item']}-{entry['tree']}", entry["tree"])
    old, new = (subprocess.run([sys.executable, str(root / "check"), "contract", *argv], capture_output=True, text=True,
                               timeout=600) for root in (pair.older, pair.newer))
    if entry["kind"] == "contract-positive":
        return (f"contract-positive {entry['tree']}", old.returncode == 1 and entry["check"] in old.stdout,
                f"exit {old.returncode}", new.returncode == 0, f"exit {new.returncode}")
    named = [line.strip() for line in new.stdout.splitlines() if entry["check"] in line]
    return (f"contract {entry['tree']}", old.returncode == 0, f"exit {old.returncode}", new.returncode == 1 and bool(named),
            f"fails {entry['check']}" if new.returncode == 1 and named else f"exit {new.returncode}, not {entry['check']}")


def unit(entry: dict, pair: Pair, run: Run) -> tuple[str, bool, str, bool, str]:
    module = entry["test"].split(".", 1)[0]
    status = {}
    for side, tree in (("older", pair.older), ("newer", pair.newer)):
        top = run.tmp / "unit" / f"{pair.table}-{entry['item']}-{entry['test']}-{side}"
        (top / "tests").mkdir(parents=True)
        shutil.copy(pair.newer / "tests" / f"{module}.py", top / "tests")
        (top / "lendqa").symlink_to(tree / "lendqa")
        (top / "fixtures").symlink_to(pair.newer / "fixtures")   # both sides judge the newer tree's inputs
        proc = subprocess.run([sys.executable, "-B", "-m", "unittest", "-v", entry["test"]], cwd=top / "tests",
                              capture_output=True, text=True, timeout=600)
        own = re.search(rf"^\w+ \({re.escape(entry['test'])}\) \.\.\. (ok|FAIL|ERROR)$", proc.stderr, re.M)
        status[side] = (proc.returncode, own.group(1) if own else "not run (the module did not load)")
    (rc_old, old), (rc_new, new) = status["older"], status["newer"]
    return (f"unit {entry['test']}", rc_old != 0 and old in ("FAIL", "ERROR"), old, rc_new == 0 and new == "ok", new)


def ablated(entry: dict, pair: Pair, run: Run) -> tuple[str, bool, str, bool, str]:
    from lendqa import ablate
    case = entry["positive"].split("/", 1)[0]
    src = pair.newer / "fixtures/positive" / entry["positive"]
    sibling = entry.get("sibling", "")
    label = f"ablated {entry['positive']} {entry['observation']} {entry['variant']}" + (f" <- {sibling}" if sibling else "")
    inv = ablate.inventory(src)
    found = [overlay for variant, other, overlay in ablate.variants(src, entry["observation"], inv, ablate.sibling_groups(inv))
             if (variant, other) == (entry["variant"], sibling)]
    if len(found) != 1:
        return label, False, "has no such variant", False, "not run"
    key = re.sub(r"[^\w.-]", "-", f"{pair.table}-{entry['item']}-{label}-{entry['check']}")
    src_copy = run.tmp / "ablated" / key
    shutil.copytree(src, src_copy)
    for rel, content in found[0].items():
        target = src_copy / rel[3:] if rel.startswith("../") else src_copy / "private" / rel
        for stored in (target, target.with_name(target.name + ".gz")):
            stored.unlink(missing_ok=True)
        if content is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
    rc_old, old = verify(pair.older, case, src_copy, run.tmp / "older" / key, run)
    rc_new, new = verify(pair.newer, case, src_copy, run.tmp / "newer" / key, run)
    return (label, *rejected(entry, rc_old, old, rc_new, new))


def one(entry: dict, pair: Pair, run: Run, mutants: dict) -> tuple[bool, str]:
    judge = {"contract": contract, "contract-positive": contract, "unit": unit, "ablated": ablated}.get(entry.get("kind"), fixture)
    label, old_ok, old, new_ok, new = judge(entry, pair, run)
    missing = [m for m in entry["mutants"] if not mutants.get(m)]
    ok = old_ok and new_ok and bool(entry["mutants"]) and not missing
    older, newer = LABELS[pair.table]
    return ok, (f"{'PASS' if ok else 'FAIL'} {pair.table} {entry['item']} {label}: {older} {old}, {newer} {new}; "
                f"mutants {entry['mutants']}" + (f" (missing or without caught_by: {missing})" if missing else ""))


def main(round1: Path, round2: Path, round3: Path, round3b: Path, round4: Path, round5s01: Path, round5s01b: Path,
         current: Path, run: Run, workers: int, tables: set[str] | None = None) -> int:
    pairs = [Pair("round2", round1, round2), Pair("round3", round2, round3), Pair("round3b", round3, round3b),
             Pair("round4", round3b, round4), Pair("round5", round4, current), Pair("round5b", round5s01, current),
             Pair("round5c", round5s01b, current)]
    pairs = [p for p in pairs if tables is None or p.table in tables]
    jobs, absent = [], []
    for pair in pairs:
        table = json.loads((pair.newer / "tests" / f"{pair.table}.json").read_text())
        mutants = {m["id"]: m.get("caught_by") for m in json.loads((pair.newer / "tests/mutants.json").read_text())}
        jobs += [(entry, pair, mutants) for entry in table]
        absent += [f"{pair.table} {i}" for i in ITEMS[pair.table] if i not in {e["item"] for e in table}]
    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(lambda job: one(job[0], job[1], run, job[2]), jobs))
    print("\n".join(line for _, line in results))
    bad = sum(not ok for ok, _ in results)
    if absent:
        print(f"FAIL items without an entry: {absent}")
    print("ROUNDS PASS" if not bad and not absent else f"ROUNDS FAIL: {bad} of {len(results)} entries, {len(absent)} items missing")
    return 1 if bad or absent else 0
