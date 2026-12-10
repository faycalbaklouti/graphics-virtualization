"""Run named checks over a case directory and write <CASE>.json (RAW-FORMAT.md 1.3)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Callable

from .raw import CaseData, Missing, Unbound, Unparseable

Outcome = tuple[bool, str]
PACKAGE = Path(__file__).resolve().parent
NA = "n/a"
#: L6 (diag5): the only checks that may end "not applicable" rather than PASS or FAIL, each with the one reason it
#: may give; a check that raises NotApplicable anywhere else, or with another reason, ends FAIL
#: A33: S10's XID reuse part on the R4.3 target, whose Xen never reuses a domid; its checks share this one reason
S10_REUSE_NA = "not applicable on R4.3 (Qubes patch 1011 never reuses domids)"
NOT_APPLICABLE = {("S05", "move-distinct-nodes"): "not applicable on a one-node host",
                  **{("S10", check): S10_REUSE_NA for check in ("stale-handle-rejected", "reuse-domid-held", "reuse-same-xid",
                                                                "new-incarnation-intact")}}


class NotApplicable(Exception):
    """A check's criterion cannot apply to this run (L6), raised with the reason; see NOT_APPLICABLE"""


def tool_digest() -> str:
    h = hashlib.sha256()
    for path in sorted(PACKAGE.rglob("*.py")):
        h.update(str(path.relative_to(PACKAGE)).encode() + b"\0" + path.read_bytes())
    return h.hexdigest()


class Report:
    def __init__(self, case: str, data: CaseData):
        self.case = case
        self.data = data
        self.checks: list[dict] = []
        self.published: dict[str, str | bytes] = {}
        self.running: str | None = None
        self.verdict_note: str | None = None    # A34: follows the verdict, as an imported record's name
        #: lines printed after the checks: a part's line (A33) or information no check judges (A35), as (kind, text)
        self.notes: list[tuple[str, str]] = []

    def check(self, check_id: str, fn: Callable[[], Outcome]) -> bool:
        """Run one check, recording with it the observations it read (raw.CaseData; ablate.py, D3)"""
        outer, reads = self.data.reading, {}
        self.data.reading, self.running = reads, check_id
        state = None
        try:
            ok, detail = fn()
        except NotApplicable as exc:
            ok, detail = False, str(exc)
            if NOT_APPLICABLE.get((self.case, check_id)) == detail:
                state = NA
            else:
                detail = f"{check_id} may not end not applicable ({detail})"
        except Missing as exc:
            ok, detail = False, f"missing observation: {exc.rel}"
        except Unparseable as exc:
            ok, detail = False, f"unparseable observation: {exc}"
        except Unbound as exc:
            ok, detail = False, f"unbound observation: {exc}"
        finally:
            self.data.reading = outer
        self.running = None
        self.checks.append({"id": check_id, "ok": bool(ok), **({"state": state} if state else {}), "detail": detail,
                            "reads": {obs: sorted(parts) for obs, parts in sorted(reads.items())}})
        return bool(ok)

    def publish(self, name: str, content: str | bytes) -> None:
        self.published[name] = content

    def finish(self) -> int:
        na = [c["id"] for c in self.checks if c.get("state") == NA]
        failed = [c["id"] for c in self.checks if not c["ok"] and c["id"] not in na]
        verdict = "PASS" if self.checks and not failed else "FAIL"
        for c in self.checks:
            line = f"{'N/A' if c['id'] in na else 'PASS' if c['ok'] else 'FAIL'} {self.case} {c['id']}"
            print(line + (f": {c['detail']}" if not c["ok"] and c["detail"] else ""))
        for kind, text in self.notes:
            print(f"{kind} {self.case} {text}")
        print(f"VERDICT {self.case} {verdict} failed={','.join(failed) or '-'}" + (f" not-applicable={','.join(na)}" if na else "")
              + (f" {self.verdict_note}" if self.verdict_note else ""))
        for name, content in self.published.items():
            target = self.data.root / name
            if isinstance(content, bytes):
                target.write_bytes(content)
            else:
                target.write_text(content)
        report = {"case": self.case, "verdict": verdict, "failed": failed, "not_applicable": na, "checks": self.checks,
                  "inputs": dict(sorted(self.data.inputs.items())), "tool": {"lend_qa": tool_digest()},
                  "published": sorted(self.published), **({"note": self.verdict_note} if self.verdict_note else {}),
                  **({"notes": [list(note) for note in self.notes]} if self.notes else {})}
        (self.data.root / f"{self.case}.json").write_text(json.dumps(report, indent=1) + "\n")
        return 0 if verdict == "PASS" else 1


def declared_not_applicable(report: dict | None, declared: list[str]) -> str | None:
    """L6: why a positive fixture's report does not end not applicable in exactly the checks its POSITIVE.json declares
    (none when it has no such file), or None"""
    got = sorted((report or {}).get("not_applicable", []))
    return None if got == sorted(declared) else f"not applicable in {got}, declared {sorted(declared)}"


def all_ok(results: list[Outcome]) -> Outcome:
    bad = [detail for ok, detail in results if not ok]
    return (not bad and bool(results)), "; ".join(bad) if bad else f"{len(results)} observations"


def expect_eq(what: str, got, want) -> Outcome:
    return got == want, f"{what}: got {got!r}, expected {want!r}"
