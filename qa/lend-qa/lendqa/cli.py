"""lend-qa command line: `<CASE> collect FLAGS`, `<CASE> verify DIR`, or `<CASE> FLAGS` (collect, then verify)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import flags
from .cases import VERIFIERS
from .raw import CaseData, Expect, Missing, Unparseable
from .verdict import INTEL_CASES, NVIDIA_CASES, VENDORS, Outcome, Report

ENVIRONMENT = """environment:
  LEND_QA_CONTEXT    JSON file with this host's expected values and paths (see RAW-FORMAT.md)
  LEND_QA_EVIDENCE   evidence root (default ./evidence); cases go to <root>/<RUN_ID>/<CASE>
  LEND_QA_RUN_ID     run id (default: UTC time of the first collect)
  LEND_QA_STAGE      S01: the stage this collect run records; S04: `calibration` (PLAN.md A29), collected before
                     the run; S05: the parts to collect (comma list)
  LEND_QA_SALT_FILE  0600 salt for published IDs (default <root>/../.lend-qa-private/<RUN_ID>.salt)
  LEND_QA_PROJECT    graphics-virtualization checkout (default: two levels above lend-qa)"""


def top_parser() -> argparse.ArgumentParser:
    usage = "lend-qa CASE [collect] FLAGS | lend-qa CASE verify DIR"
    lines = ["cases and their flags (GOAL.md):"]
    for case, spec in flags.GOAL.items():
        lines.append(f"  {case}  " + " ".join(f"--{f}" if v is True else f"--{f} {v}" for f, v, _ in spec))
    return argparse.ArgumentParser(prog="lend-qa", usage=usage, formatter_class=argparse.RawDescriptionHelpFormatter,
                                   description="Acceptance harness for the memory-lending gates S01-S12.",
                                   epilog="\n".join(lines) + "\n\n" + ENVIRONMENT)


def case_parser(case: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=f"lend-qa {case}", formatter_class=argparse.RawDescriptionHelpFormatter,
                                usage=f"lend-qa {case} [collect] FLAGS | lend-qa {case} verify DIR",
                                epilog=f"`lend-qa {case} verify DIR` checks a case directory written by collect.\n\n" + ENVIRONMENT)
    flags.add_flags(p, case)
    return p


def invocation_check(case: str, invocation: dict) -> Outcome:
    """The run's flags are GOAL's scenario (flags.invocation_outcome); allgpu: and its vendor is one the verifiers know,
    with predicates for the case (INTEL_CASES)"""
    if invocation.get("case") != case:
        return False, f"invocation.json is for case {invocation.get('case')!r}"
    ok, detail = flags.invocation_outcome(case, invocation.get("flags", {}))
    vendor = invocation.get("vendor", VENDORS[0])
    if vendor not in VENDORS:
        return False, f"{detail}; invocation.json names vendor {vendor!r}, not one of {', '.join(VENDORS)}"
    if vendor == "intel" and case not in INTEL_CASES:
        return False, f"{detail}; invocation.json names vendor intel, and {case} has no Intel predicates"
    if vendor == "nvidia" and case not in NVIDIA_CASES:
        return False, f"{detail}; invocation.json names vendor nvidia, and {case} has no NVIDIA predicates"
    return ok, detail if vendor == VENDORS[0] else f"{detail}; vendor {vendor}"


def judge(rep: Report) -> Report:
    """Run every check of a case over its directory into rep (verify writes the result; ablate.py reads it in place,
    and on an exception finds the check that raised in rep.running)"""
    case, data = rep.case, rep.data
    invocation, expect = {}, Expect(data, {})
    try:
        invocation = data.top_json("invocation.json")
        expect = data.expectations()
    except (Missing, Unparseable) as exc:
        rep.check("observations", lambda: (False, f"missing or unparseable {exc}"))
    run_flags = invocation.get("flags", {})
    rep.vendor = invocation.get("vendor", VENDORS[0])
    rep.check("invocation", lambda: invocation_check(case, invocation))
    try:
        VERIFIERS[case](data, rep, flags.normalized(run_flags) or flags.scenario(case), expect)
    except (Missing, Unparseable) as exc:
        rep.check("observations", lambda: (False, f"outside a check: {exc}"))
    return rep


def verify(case: str, root: Path) -> int:
    return judge(Report(case, CaseData(root))).finish()


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        top_parser().print_help()
        return 0 if argv else 2
    case = argv[0].upper()
    if case not in flags.GOAL:
        top_parser().error(f"unknown case {argv[0]!r}; expected one of {', '.join(flags.GOAL)}")
    rest = argv[1:]
    if rest[:1] == ["verify"]:
        if len(rest) != 2 or rest[1].startswith("-"):
            case_parser(case).error("verify takes exactly one case directory")
        return verify(case, Path(rest[1]))
    collect_only = rest[:1] == ["collect"]
    args = case_parser(case).parse_args(rest[1:] if collect_only else rest)
    from .collect import run_case
    case_dir = run_case(case, vars(args))
    return 0 if collect_only else verify(case, case_dir)
