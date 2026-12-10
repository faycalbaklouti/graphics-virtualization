"""KUnit logs and citations for S09 and S10 (lendqa/kunit.py, PLAN A26 and A27), in the KTAP layout of the privcmd
lane's round 4 log (evidence/r4/kunit-r4.raw.log) and the R4.3 kernel lane's merged log
(evidence/round3/kunit/merged-slab_debug_P.raw.log), built from the commits their HANDOFF.md names."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from casedir import CaseDir
from m_sim import MS

PRIVCMD_HEAD = "6a28b5578e0d5816eccb53aa6f02277c9ae71bdd"    # privcmd round 4
R43_HEAD = "c3aed5ce7a98084fbe0ca2bc9f1e7ed6cfbebe3c"        # the R4.3 kernel lane's round 3 tree
PRIVCMD_ROUND3 = "de92b31720a6628c2a275dbb89212c2134835c94"
COMMITS = {"privcmd": PRIVCMD_HEAD, "r43-kernel": R43_HEAD}
RELEASES = {"privcmd": "7.4.0-rc6", "r43-kernel": "7.3.7"}
LOGS = {"privcmd": "/usr/local/lib/lend-qa/kunit/privcmd-r4.raw.log",
        "r43-kernel": "/usr/local/lib/lend-qa/kunit/r43-merged-slab_debug_P.raw.log"}
PRIVCMD_TESTS = ["lend_test_uapi_layout", "lend_test_ioctl_dispatch", "lend_test_open_checks", "lend_test_open_order",
                 "lend_test_bind_close", "lend_test_lookup_rcu", "lend_test_pv_map", "lend_test_slot_checks",
                 "lend_test_wrong_mm", "lend_test_add_unwind", "lend_test_install_invalidate_revoke",
                 "lend_test_revoke_batches", "lend_test_revoke_errors", "lend_test_revoke_contract",
                 "lend_test_stale_sequence", "lend_test_classify_locked", "lend_test_nonblockable",
                 "lend_test_fault_policy", "lend_test_cache_class", "lend_test_pmd_leaf", "lend_test_pfnmap_admission",
                 "lend_test_pfnmap_fixup", "lend_test_read_required", "lend_test_refusal_trace", "lend_test_claim_reply"]
GNTDEV = {"xen_gntdev_restrict_check": ["gntdev_test_domid_allowed", "gntdev_test_copy_seg_allowed"],
          "xen_gntdev_restrict_ioctl": ["gntdev_test_restrict_once", "gntdev_test_restrict_invalid",
                                        "gntdev_test_map_restricted", "gntdev_test_map_unrestricted",
                                        "gntdev_test_restrict_waits", "gntdev_test_locked_requests",
                                        "gntdev_test_unlocked_requests", "gntdev_test_copy_restricted",
                                        "gntdev_test_copy_unrestricted", "gntdev_test_copy_seg_recheck",
                                        "gntdev_test_copy_killed", "gntdev_test_notify_restricted",
                                        "gntdev_test_notify_unrestricted", "gntdev_test_dmabuf_exp",
                                        "gntdev_test_dmabuf_imp"]}


def log(source: str, results: dict[str, str] | None = None, built: str | None = None) -> str:
    """The source's KUnit console log; `results` maps a test to its KTAP result ("not ok", "ok # SKIP ...") or to
    None (no line), every other test is "ok"."""
    results = results or {}
    suites = ({} if source == "privcmd" else dict(GNTDEV)) | {"xen_privcmd_lend": PRIVCMD_TESTS}
    lines = [f"Linux version {RELEASES[source]}-g{(built or COMMITS[source])[:12]} (root@2f35b6272be0) (gcc (GCC) "
             "14.3.1 20251022 (Red Hat 14.3.1-4), GNU ld version 2.43.1-14.fc41) #1 PREEMPT_DYNAMIC Wed Dec  9 14:51:07 UTC 2026",
             "Command line: kunit.enable=1 console=ttyS0 kunit_shutdown=reboot", "KTAP version 1", f"1..{len(suites)}"]
    for n, (suite, tests) in enumerate(suites.items(), 1):
        kept = [t for t in tests if results.get(t, "ok") is not None]
        module = "xen_privcmd" if suite.startswith("xen_privcmd") else "xen_gntdev"
        lines += ["    KTAP version 1", f"    # Subtest: {suite}", f"    # module: {module}", f"    1..{len(kept)}"]
        counts = {"pass": 0, "fail": 0, "skip": 0}
        for i, test in enumerate(kept, 1):
            head, _, tail = results.get(test, "ok").partition(" #")
            lines.append(f"    {head} {i} {test}" + (f" #{tail}" if tail else ""))
            counts["skip" if "SKIP" in tail else "fail" if head == "not ok" else "pass"] += 1
        lines += [f"# Totals: pass:{counts['pass']} fail:{counts['fail']} skip:{counts['skip']} total:{len(kept)}",
                  f"{'not ok' if counts['fail'] else 'ok'} {n} {suite}"]
    return "\n".join(lines + ["reboot: Restarting system"]) + "\n"


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def pins() -> dict:
    """expect.json's `kunit`: each source's commit and the sha256 of its log."""
    return {"kunit": {s: {"commit": COMMITS[s], "sha256": sha256(log(s))} for s in COMMITS}}


def cite(cd: CaseDir, tests: list[str], t: int) -> int:
    """What collect's kunit_cite() records: each source's log as a `cat` command and its citation record."""
    for source in COMMITS:
        text = log(source)
        cd.cmd(f"kunit/{source}", ["cat", LOGS[source]], "dom0", 0, text, "", t, t + MS)
        cd.file(f"kunit/{source}.json", json.dumps({"log": LOGS[source], "commit": COMMITS[source], "sha256": sha256(text),
                                                    "tests": tests}, indent=1, sort_keys=True) + "\n")
        t += 2 * MS
    return t


def recite(source: str, text: str, commit: str | None = None):
    """A negative's mutate(): the source's log replaced, and its citation record and expect.json pin updated to
    match (sha256, and the commit when given); the files of one defect, consistent with each other."""
    def mutate(d: Path) -> None:
        (d / "private/kunit" / f"{source}.stdout").write_text(text)
        record_path = d / "private/kunit" / f"{source}.json"
        record = json.loads(record_path.read_text())
        expect = json.loads((d / "expect.json").read_text())
        for pin in (record, expect["kunit"][source]):
            pin["sha256"] = sha256(text)
            pin["commit"] = commit or pin["commit"]
        record_path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
        (d / "expect.json").write_text(json.dumps(expect, indent=1, sort_keys=True) + "\n")
    return mutate


def files(source: str) -> list[str]:
    return ["expect.json", f"private/kunit/{source}.json", f"private/kunit/{source}.stdout"]
