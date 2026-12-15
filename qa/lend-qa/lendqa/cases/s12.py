"""S12: every established check stays green from the baseline run to the final run."""
from __future__ import annotations

import json
import re
from collections import Counter

from .. import regress
from ..raw import CaseData, Cmd, Missing, Unbound, Unparseable
from ..verdict import Outcome, Report

STAGES = ("baseline", "final")
REVISION = re.compile(r"[0-9a-f]{40}")
#: a line of `git ls-tree -r`: mode, type, object, a tab and the path
LISTED = re.compile(r"^(\d{6}) (blob|commit) ([0-9a-f]{40})\t(.+)$", re.M)
#: where collect runs S12: on the build host, not in Qubes (collectors/host.py s12)
WHERE = "build-host"
NOT_RUN_EXTRA = "not run (non-blocking, GOAL host-mapping update)"   # PLAN.md A30


def verify(data: CaseData, rep: Report, flags: dict, expect: dict) -> None:
    required = [item for item in regress.ITEMS if item.blocking]

    @data.memo
    def item_inputs(item: regress.Item) -> tuple[str, ...]:
        """r10 (COMPAT H5): the item's inputs as the run's context gives them (regress.inputs: the frontend items' may be
        the context's own)"""
        context = data.json("context.json")
        try:
            return regress.inputs(item, context if isinstance(context, dict) else {})
        except ValueError as exc:
            raise Unparseable(f"context.json: {exc}") from exc

    @data.memo
    def config(stage: str) -> dict:
        """The stage's section of the run's context (context.json `stages`): its project checkout and the values collect
        formats the items' commands with"""
        context = data.json("context.json")
        stages = context.get("stages") if isinstance(context, dict) else None
        cfg = stages.get(stage) if isinstance(stages, dict) else None
        if not isinstance(cfg, dict) or not isinstance(cfg.get("project"), str) or not cfg["project"]:
            raise Unparseable(f"context.json configures no {stage} stage with a project checkout")
        return cfg

    def revision(stage: str) -> Cmd:
        """The stage's project-rev record (D2): `git -C <the stage's project checkout> rev-parse HEAD` on the build host,
        exit 0, printing one word (identical-bases judges that it is a revision)"""
        c = data.cmd(f"{stage}/project-rev")
        want = ["git", "-C", config(stage)["project"], "rev-parse", "HEAD"]
        if c.argv != want or c.where != WHERE or c.rc != 0 or len(c.out.split()) != 1:
            raise Unbound(f"{stage}/project-rev: {c.argv} on {c.where} exit {c.rc} printed {c.out.strip()[:44]!r}, not "
                          f"{want} on {WHERE} with exit 0 and one word")
        return c

    def rec(stage: str, item: regress.Item) -> Cmd:
        """An item's record bound to its stage (D2): the item's command as collect formats it from the stage's
        configuration, on the item's host, taken after the stage's project-rev record and, in baseline, before final's
        (collect runs baseline, then final; CLOCK_MONOTONIC of the build host)"""
        c = data.cmd(f"{stage}/{item.name}")
        try:
            want = [a.format(**config(stage)) for a in item.argv]
        except (KeyError, IndexError) as exc:
            raise Unbound(f"{stage}/{item.name}: the context configures no {exc} for this stage") from exc
        if c.argv != want or c.where != item.where:
            raise Unbound(f"{stage}/{item.name}: {c.argv} on {c.where}, not {want} on {item.where}")
        start, end = revision(stage).t1, revision("final").t0 if stage == "baseline" else None
        if c.t0 < start or end is not None and c.t1 > end:
            raise Unbound(f"{stage}/{item.name} [{c.t0}, {c.t1}] was not taken after {stage}'s project-rev ({start})"
                          + (f" and before final's ({end})" if end is not None else ""))
        return c

    def result(stage: str, item: regress.Item, finished: bool = True) -> regress.Result:
        """The item's result in the stage, from its bound record; with `finished`, of one run of the harness to its own
        verdict (regress.unfinished), which items-complete and the comparison of the stages need. required-green judges
        the final run alone, and parse() fails a run without its pass marker or its passing exit status"""
        c = rec(stage, item)
        out = c.out + "\n" + c.err
        problem = regress.unfinished(item, c.rc, out, c.argv[-1]) if finished else None
        if problem:
            raise Unbound(f"{stage}/{item.name}: {problem}")
        return regress.parse(item, c.rc, out, c.argv[-1])

    def complete() -> Outcome:
        """Every required item ran to its harness's verdict in both stages, its record bound to the stage"""
        missing = []
        for stage in STAGES:
            for item in required:
                try:
                    result(stage, item)
                except (Missing, Unparseable, Unbound) as exc:
                    missing.append(f"{stage}/{item.name} ({exc})")
        return not missing, f"{len(required)} required items x 2 stages; not run to a verdict: {missing[:6]}"

    def commands() -> Outcome:
        """R6-A7: in each stage's context, every required item's command is its harness's (regress.command_problem); a
        lab chooses only paths, images, resource limits, cargo's packages and features and run-tests' test names.
        R6-R21: both stages lint the same trees with identical flags (regress.lint_mismatch)"""
        judged = [item for item in required if item.argv[:2] == ("sh", "-c")]
        bad = [f"{stage}/{item.name}: {problem}" for stage in STAGES for item in judged
               for problem in [regress.command_problem(item, config(stage))] if problem]
        mismatch = regress.lint_mismatch(config("baseline"), config("final"))
        bad += [f"frontend-lint: {mismatch}"] if mismatch else []
        return not bad, "; ".join(bad[:4]) if bad else f"{len(judged)} context commands x 2 stages run their harnesses"

    def listing(stage: str) -> dict[str, str]:
        """The stage's suite-inputs record (D2, V6): `git -C <the stage's project checkout> ls-tree -r <its project-rev>
        -- <regress.input_roots()>` on the build host, exit 0, as {path: "<mode> <type> <object>"} of the files it lists"""
        ls = data.cmd(f"{stage}/suite-inputs")
        context = data.json("context.json")
        try:
            roots = regress.input_roots(context if isinstance(context, dict) else {})
        except ValueError as exc:
            raise Unparseable(f"context.json: {exc}") from exc
        want = ["git", "-C", config(stage)["project"], "ls-tree", "-r", revision(stage).out.strip(), "--", *roots]
        if ls.argv != want or ls.where != WHERE or ls.rc != 0:
            raise Unbound(f"{stage}/suite-inputs: {ls.argv[:6]} on {ls.where} exit {ls.rc}, not {want[:6]} and the input "
                          f"roots on {WHERE} with exit 0")
        return {path: f"{mode} {kind} {obj}" for mode, kind, obj, path in LISTED.findall(ls.out)}

    def bases() -> Outcome:
        """V6: every required item reads the same project files in both stages; the revisions may differ, and so may
        any file that is no item's input"""
        revs = [revision(stage).out.strip() for stage in STAGES]
        if not all(REVISION.fullmatch(rev) for rev in revs):
            return False, f"project-rev {revs[0]!r} -> {revs[1]!r}, not a 40-digit hex revision in each stage"
        base, final = (listing(stage) for stage in STAGES)
        differ, files = [], set()
        for item in required:
            for spec in item_inputs(item):
                paths = sorted({p for p in (*base, *final) if regress.covers(spec, p)})
                if not paths:
                    differ.append(f"{item.name}: {spec} names no file in either stage")
                differ += [f"{item.name}: {p} {base.get(p, 'absent')} -> {final.get(p, 'absent')}"
                           for p in paths if base.get(p) != final.get(p)]
                files.update(paths)
        return not differ, ("; ".join(differ[:6]) if differ else
                            f"{len(files)} input files of {len(required)} required items identical from {revs[0]} to {revs[1]}")

    def green() -> Outcome:
        red = []
        for item in required:
            final = result("final", item, finished=False)
            if not final.passed:
                red.append(f"{item.name}: {final.failures[:3]}")
        return not red, "; ".join(red[:5]) if red else f"all {len(required)} required items pass in the final run"

    def no_new() -> Outcome:
        """No required item fails, fails anew (a failure name, or a lint finding, that baseline did not report as often),
        skips more or does less (regress.Result.counts) in final than in baseline; and pvh-config reports the same
        historical strict failures in both stages, whose inputs are identical: one that disappears was turned green
        (R6-A7, PLAN.md section 4)"""
        new = []
        for item in required:
            base, final = result("baseline", item), result("final", item)
            if base.passed and not final.passed:
                new.append(f"{item.name}: green in baseline, fails in final: {final.failures[:3]}")
            extra = sorted((Counter(final.failures) - Counter(base.failures)).elements())
            if extra:
                new.append(f"{item.name}: new failures {extra[:3]}")
            gone = sorted((set(base.failures) - set(final.failures)) & regress.HISTORICAL_STRICT_FAILURES)
            if gone:
                new.append(f"{item.name}: historical strict failures {gone[:3]} not reported in final")
            fewer = [f"{key} {n} -> {final.counts.get(key, 0)}" for key, n in base.counts.items()
                     if final.counts.get(key, 0) < n]
            if fewer:
                new.append(f"{item.name}: fewer in final: {fewer[:3]}")
            if final.skipped > base.skipped:
                new.append(f"{item.name}: skips {base.skipped} -> {final.skipped}")
        return not new, "; ".join(new[:5]) if new else "no new failure or skip, no count lower than in baseline"

    def not_run(item: regress.Item, reason: str) -> dict:
        """PLAN.md A30: an extra control (the Intel attachlab) that did not run is reported, never failed"""
        return {"not run": reason} if item.blocking else {"not run": reason, "status": NOT_RUN_EXTRA}

    def row(stage: str, item: regress.Item) -> dict:
        try:
            cmd = data.cmd(f"{stage}/{item.name}")
            if cmd.rc is None:
                return not_run(item, data.json(f"{stage}/{item.name}.cmd.json").get("error", "did not start"))
            r = regress.parse(item, cmd.rc, cmd.out + "\n" + cmd.err, (cmd.argv or [""])[-1])
            return {"passed": r.passed, "failures": r.failures, "skipped": r.skipped}
        except Missing:
            return not_run(item, "no record")
        except Unparseable as exc:
            return {"unparseable": str(exc)}

    rep.check("items-complete", complete)
    rep.check("suite-commands", commands)
    rep.check("identical-bases", bases)
    rep.check("required-green", green)
    rep.check("no-new-failures", no_new)
    with data.unjudged("regression.json reports every item's result as recorded; no verdict reads it"):
        table = {item.name: {"blocking": item.blocking, "role": "required" if item.blocking else "extra control",
                             **{stage: row(stage, item) for stage in STAGES}} for item in regress.ITEMS}
    rep.publish("regression.json", json.dumps(table, indent=1) + "\n")
