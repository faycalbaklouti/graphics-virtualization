"""S08 lent pages are absent to borrower hypercalls, grants, foreign maps and DMA."""
from __future__ import annotations

import errno
import json
import re

from ..common import borrower_checks, brief, kv, linux, probe, probe_only_check, xen, xenstore, xenstore_window
from ..flags import csv
from ..probelines import first, parse
from ..raw import CaseData, Cmd, Missing, Unbound, Unparseable
from ..salt import Salter, salt_path
from ..verdict import Outcome, Report, all_ok

OPS = {"borrower": ("copy-in", "copy-out", "grant-copy", "decrease", "populate", "populate-2m"),
       "peer": ("grant-map", "grant-copy", "foreign-map"),
       "dom0": ("foreign-map",)}
TARGETS = ("window", "ram")
RESERVATION_OPS = ("decrease", "populate", "populate-2m")
# xl dmesg lines: "(XEN) " and, with console timestamps, "[<seconds>] ".
XEN = r"^\(XEN\)(?: \[[^\]]*\])? "
# show_handlers() (xen/common/keyhandler.c). Xen prints no line of its own for 'o', and registers the key only when
# it runs with an IOMMU (iommu_setup(), xen/drivers/passthrough/iommu.c), so collect sends `xl debug-keys ho`.
MARKER = re.compile(XEN + r"'h' pressed -> showing installed handlers\s*$")
O_KEY = re.compile(XEN + r"\s*key 'o' \(ascii '6f'\) => dump iommu page tables\s*$")
# iommu_dump_page_tables() (iommu.c), vtd_dump_page_tables() (vtd/iommu.c, VTDPREFIX "[VT-D]"),
# amd_dump_page_tables() (amd/pci_amd_iommu.c): one header per IOMMU-enabled domain, then its leaves.
HEADER = re.compile(XEN + r"(?:\[VT-D\] |AMD IOMMU )?d(\d+) (?:table has \d+ levels|sharing page tables)\s*$")
LEAF = re.compile(XEN + r"\s*dfn: ([0-9a-f]+) +mfn: ([0-9a-f]+) +[r-][w-]\s*$")
# libxl's refusals for a domain created without an IOMMU (iommu_do_domctl() -EOPNOTSUPP): the HVM pre-check
# xc_test_assign_device, and xc_assign_device for PV and PVH (tools/libs/light/libxl_pci.c).
NO_IOMMU = re.compile(r"cannot be assigned - no IOMMU\?|xc_assign_device failed: Operation not supported")
BDF = re.compile(r"\b[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]\b")
UUID_PATH = re.compile(r"/vm/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
HCALL_KEYS = ("op", "target", "rc", "status", "steps", "refill", "setup", "errno", "unchanged")
# a dom0 or peer result line in a published detail: no GFN, which is a frame number
FOREIGN_KEYS = ("_key", "op", "dom", "setup", "rc", "status", "frame_err", "result", "errno")
GNTST_OKAY, GNTST_BAD_PAGE = 0, -9   # xen/include/public/grant_table.h
# What each borrower hypercall returns, as the xen lane documents it (xen 6f214c921f09; HANDOFF = its HANDOFF.md). A
# lent page is absent to every GFN-to-page lookup (HANDOFF line 520), so on the window:
WINDOW = {
    # copy_to_guest fails (xen/common/kernel.c:581-582): hvm_copy_*() reach hvm_translate_get_page() ->
    # HVMTRANS_bad_gfn_to_mfn (HANDOFF line 708, GFN-caller row 50, "so hypercall buffers fail")
    "copy-out": {"rc": -errno.EFAULT},
    # XENMEM_current_reservation cannot read its domid from the page (common/memory.c:1672-1673; lines 708, 520)
    "copy-in": {"rc": -errno.EFAULT},
    # the hypercall returns 0 and the op fails: get_paged_frame() turns check_get_page_from_gfn()'s -EINVAL for a
    # lookup without a page into GNTST_bad_page (common/grant_table.c:505-520; HANDOFF lines 854, 864, rows 196, 206)
    "grant-copy": {"rc": 0, "status": GNTST_BAD_PAGE},
    # guest_remove_page() is masked and refused by the gate (HANDOFF lines 857, 859, rows 199, 201; mm/p2m.c:633), so
    # decrease_reservation() stops at memory.c:604-614 with 0 extents done
    "decrease": {"rc": 0, "steps": "decrease:0"},
    # p2m_add_page() refuses window GFNs up front (HANDOFF lines 807-810, rows 149-152; mm/p2m.c:671), so
    # populate_physmap() stops at memory.c:392-393 with 0 extents done, at order 0 and 9
    "populate": {"rc": 0, "steps": "populate:0"},
    "populate-2m": {"rc": 0, "steps": "populate:0"},
}
# Ordinary RAM, the documented success values: copy-out 0 (kernel.c:583), grant-copy GNTST_okay, and each reservation
# call completes its one extent, decrease first. copy-in returns tot_pages (memory.c:1689-1690): see copy_in_ram().
RAM = {"copy-out": {"rc": 0}, "grant-copy": {"rc": 0, "status": GNTST_OKAY},
       **{op: {"rc": 1, "steps": "decrease:1,populate:1"} for op in RESERVATION_OPS}}
# What a dom0 or peer access to the borrower's page returns (xen 4de49e4944dc, privcmd 6a28b5578e0d). A lent frame, and a
# window frame with nothing lent (p2m_lent_absent), is never handed to a GFN lookup (xen/arch/x86/mm/p2m.c:311-316), so
# get_page_from_gfn() finds no page:
FOREIGN_WINDOW = {
    # PV dom0's mmu_update: mod_l1_entry() returns -EINVAL (xen/arch/x86/mm.c:2251-2252); a translated peer's
    # XENMEM_add_to_physmap_batch: p2m_add_foreign() returns -EINVAL (mm/p2m.c:1975-1979) once XSM allowed the peer
    # (:1967; an unauthorized peer's -EPERM there says nothing about the page). privcmd keeps it as the frame's error
    # (arch/x86/xen/mmu_pv.c:2528, drivers/xen/xlate_mmu.c:125-127), writes it back for version 2 (privcmd.c:419) and
    # fails the ioctl itself only for -ENOENT, a paged-out frame (privcmd.c:379-387, 596-597)
    "foreign-map": {"rc": 0, "frame_err": -errno.EINVAL},
    # GNTTABOP_map_grant_ref and GNTTABOP_copy on the borrower's grant: check_get_page_from_gfn() returns -EINVAL for no
    # page (xen/common/memory.c:2133-2134), get_paged_frame() turns it into GNTST_bad_page (common/grant_table.c:505-519),
    # the op's status (map_grant_ref 1127-1130, acquire_grant_for_copy 2819-2821); the hypercall returns 0
    **{op: {"rc": 0, "status": GNTST_BAD_PAGE} for op in ("grant-map", "grant-copy")},
}
# The same accesses to the borrower's ordinary RAM succeed: the frame maps, the grant ops complete
FOREIGN_RAM = {"foreign-map": {"rc": 0, "frame_err": 0}, "grant-map": {"rc": 0, "status": GNTST_OKAY},
               "grant-copy": {"rc": 0, "status": GNTST_OKAY}}
REASONS = {
    errno.EPERM: "refused by privcmd's domain restriction or by XSM (copy-in: Xen read a domid other than DOMID_SELF)",
    errno.ENOENT: "no such file, frame or domain (round 2's lend-guest printed a failed open of /dev/xen/privcmd so)",
    errno.EACCES: "privcmd refused the caller (round 2's lend-guest printed a failed open of /dev/xen/privcmd so)",
    errno.EBADF: "the hypercall ioctl failed on its file descriptor: no hypercall reached Xen",
    errno.ENOTTY: "privcmd has no hypercall ioctl: no hypercall reached Xen",
    errno.EINVAL: "Xen or privcmd rejected the arguments (round 2's lend-guest printed 0 extents so)",
}


PROBE, GUEST = "lend-probe", "lend-guest"   # lend-qa's tools, by their file names: the context names their paths
#: xl's EXIT_FAILURE: main_pciattach() when libxl refuses the device (tools/xl/xl_pci.c:148-149 at xen 4de49e4944dc)
XL_FAILURE = 1
#: D3 (qa round 5): what a check must not depend on, per lendqa/ablate.py variant, and why
BORROWER_SCAN = ("common.used_borrowers() reads every command record of the case for the qube that lend-guest ran in "
                 "alone, to hold collect's manifest against; what a record printed, its exit status and whose it is are "
                 "judged by the checks that own it, and the borrower checks bind their own records (borrower_record)")
ABLATION_EXEMPT = {("borrower-no-virtio-gpu", "[!b]*", "*"): BORROWER_SCAN,
                   ("borrower-no-virtio-gpu", "borrowers/*/devmem-config", "*"): BORROWER_SCAN,
                   ("devmem-config-recorded", "[!b]*", "*"): BORROWER_SCAN,
                   ("devmem-config-recorded", "borrowers/*/cmdline", "*"): BORROWER_SCAN,
                   ("devmem-config-recorded", "borrowers/*/virtio-drivers", "*"): BORROWER_SCAN}


def tool_at(words: list[str], name: str) -> int | None:
    """Where the tool `name` stands among a command's words, by its file name (a path or the bare name), or None"""
    return next((i for i, w in enumerate(words) if w == name or w.endswith("/" + name)), None)


def why(rec: dict) -> str:
    """An HCALL line in words: its fields, and for an error its errno name and what that means here."""
    rc, text = rec.get("rc"), brief(rec, HCALL_KEYS)
    if isinstance(rc, int) and rc < 0:
        text += f" ({errno.errorcode.get(-rc, f'errno {-rc}')}: {REASONS.get(-rc, 'not the documented result')})"
    return text


def find_key(node, name: str):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == name:
                yield v
            yield from find_key(v, name)
    elif isinstance(node, list):
        for v in node:
            yield from find_key(v, name)


def chunks(trace) -> dict[tuple[int, int], dict[str, list]]:
    """Xen revoke chunks of a trace by (lease, epoch): BEGIN, LEAF_CLEAR, FLUSH_DONE, REF_PUT and END records."""
    out: dict[tuple[int, int], dict[str, list]] = {}
    for r in trace.merged():
        if r.name in ("REVOKE_BEGIN", "LEAF_CLEAR", "FLUSH_DONE", "REF_PUT", "REVOKE_END"):
            out.setdefault((r.lease, r.fields["epoch"]), {}).setdefault(r.name, []).append(r)
    return out


def covers(chunk: dict, gfn: int) -> bool:
    begin = chunk.get("REVOKE_BEGIN", [None])[0]
    return begin is not None and begin.fields["first_gfn"] <= gfn < begin.fields["first_gfn"] + begin.fields["nr"]


def iommu_walk(data: CaseData, dom: int) -> tuple[list[str] | None, dict[str, list[int]]]:
    """The xl dmesg lines from the last 'h' marker on, and the indexes of what they say: the 'o' key, every table
    header, the borrower's headers and leaves, and leaves that follow no header."""
    lines = data.cmd("iommu").out.splitlines()
    marks = [i for i, line in enumerate(lines) if MARKER.match(line)]
    if not marks:
        return None, {}
    walk, owner = lines[marks[-1]:], None
    seen: dict[str, list[int]] = {"o_key": [], "headers": [], "borrower": [], "orphans": []}
    for i, line in enumerate(walk):
        if O_KEY.match(line):
            seen["o_key"].append(i)
        elif m := HEADER.match(line):
            owner = int(m.group(1))
            seen["headers"].append(i)
            if owner == dom:
                seen["borrower"].append(i)
        elif LEAF.match(line):
            if owner is None:
                seen["orphans"].append(i)
            elif owner == dom:
                seen["borrower"].append(i)
    return walk, seen


def verify(data: CaseData, rep: Report, flags: dict, expect: dict) -> None:
    states, actors = csv(flags, "matrix"), csv(flags, "actors")

    def bound(obs: str, argv, where: str = "dom0", rc: int = 0) -> Cmd:
        """A record bound to its command (D2, qa round 5): S08's argv for it (a list, or a test of the argv's words),
        taken on `where`, with exit status `rc`; raw.Unbound otherwise"""
        c = data.cmd(obs)
        words = " ".join(c.argv).split()
        if not (argv(words) if callable(argv) else c.argv == list(argv)) or c.where != where or c.rc != rc:
            raise Unbound(f"{obs}: `{' '.join(c.argv)[:120]}` on {c.where} exit {c.rc}, not S08's command for it on "
                          f"{where} with exit {rc}")
        return c

    @data.memo
    def present_run() -> Cmd:
        """make-present: the borrower's lend-guest check that faulted the window in before the matrix, run in the
        borrower qube with exit 0; its host is the borrower's"""
        made = data.cmd("make-present")
        words = " ".join(made.argv).split()
        at = tool_at(words, GUEST)
        if at is None or words[at + 1:at + 2] != ["check"] or not made.where.startswith("vm:") or made.rc != 0:
            raise Unbound(f"make-present: `{' '.join(made.argv)[:100]}` on {made.where} exit {made.rc}, not lend-guest's "
                          "check in a qube with exit 0")
        if not parse(made.out, "CHECK"):
            raise Unbound("make-present: lend-guest's check printed no CHECK line")
        return made

    @data.memo
    def holder() -> Cmd:
        """The lender's lend-probe session in dom0, exit 0"""
        return bound("holder", lambda words: tool_at(words, PROBE) is not None)

    @data.memo
    def windows() -> dict[str, tuple[int, int]]:
        """state -> the CLOCK_MONOTONIC span its cells must lie in (D2, qa round 5): present from make-present's end to
        the lender's first mprotect (to its READBACK when no revoked state follows), revoked from its last mprotect to
        its READBACK"""
        made, _ = present_run(), holder()
        marks = [r["_ns"] for r in probe(data, "holder", "MPROTECT") if r.get("result") == "ok"]
        back = min((r["_ns"] for r in probe(data, "holder", "READBACK") if r["_ns"] > made.t1), default=None)
        if back is None or ("revoked" in states and not marks):
            raise Unbound(f"holder: READBACK after make-present at {back}, {len(marks)} mprotects: no window for the cells")
        spans = {"present": (made.t1, min(marks) if "revoked" in states else back)}
        if "revoked" in states:
            spans["revoked"] = (max(marks), back)
        return spans

    def cell_record(cell: tuple[str, str, str, str]) -> Cmd:
        """A matrix cell's record bound to it (D2, qa round 5): lend-guest's hcall of the cell's op (and, for the
        borrower, page 0 on its target) run in the borrower (actor borrower) or in another qube (peer), or lend-probe in
        dom0 (actor dom0); exit 0; taken inside its state's window"""
        c = data.cmd(cells()[cell])
        state, actor, op, target = cell
        words, home = " ".join(c.argv).split(), present_run().where
        if actor == "borrower":
            want, host = ["hcall", op, "0", target], c.where == home
        else:   # a peer qube or dom0: lend-guest's hcall of the op, or lend-probe's foreign-map
            want, host = ["hcall", op], c.where == "dom0" if actor == "dom0" else c.where.startswith("vm:") and c.where != home
        at = tool_at(words, GUEST)
        ran = at is not None and words[at + 1:at + 1 + len(want)] == want \
            or actor != "borrower" and op == "foreign-map" and tool_at(words, PROBE) is not None
        aimed = ran and host
        lo, hi = windows()[state]
        if not aimed or c.rc != 0 or not lo < c.t0 <= c.t1 < hi:
            raise Unbound(f"{c.obs}: on {c.where} exit {c.rc} at [{c.t0}, {c.t1}]: not the {'/'.join(cell)} cell's "
                          f"command (aimed {aimed}) with exit 0 inside the {state} window [{lo}, {hi}]")
        result(c.obs)   # and it printed its result line
        return c

    def outcome(cell: tuple[str, str, str, str]) -> tuple[str, dict]:
        """A bound cell's observation and its result line"""
        obs = cell_record(cell).obs
        return obs, result(obs)

    def cells() -> dict[tuple[str, str, str, str], str]:
        rows = {}
        for n, line in enumerate(data.text("cells.tsv").splitlines(), 1):
            parts = line.split("\t")
            if n == 1 and parts[0] == "state" or not line.strip():
                continue
            if len(parts) != 5:
                raise Unparseable(f"cells.tsv line {n} {line!r}")
            rows[tuple(parts[:4])] = parts[4]
        return rows

    def result(obs: str) -> dict:
        lines = parse(data.cmd(obs).out)
        last = [r for r in lines if r["_key"] in ("HCALL", "FOREIGN")][-1:]
        if not last:
            raise Unparseable(f"{obs} no HCALL or FOREIGN result line")
        return last[0]

    def wanted() -> list[tuple[str, str, str, str]]:
        return [(s, a, op, t) for s in states for a in actors for op in OPS.get(a, ()) for t in TARGETS]

    def complete() -> Outcome:
        rows, missing = cells(), []
        for cell in wanted():
            if cell not in rows:
                missing.append("/".join(cell) + " (no row)")
                continue
            try:
                outcome(cell)
            except (Missing, Unparseable, Unbound) as exc:
                missing.append(f"{'/'.join(cell)} ({exc})")
        unknown_actor = [a for a in actors if a not in OPS]
        return not missing and not unknown_actor, f"{len(wanted())} cells; missing {missing[:5]}; unknown actors {unknown_actor}"

    def per_target(target: str, judge) -> Outcome:
        rows = cells()
        return all_ok([judge(cell, *outcome(cell)) for cell in wanted() if cell[3] == target and cell in rows])

    def documented(name: str, obs: str, rec: dict, want: dict) -> Outcome:
        """A borrower cell: the hypercall was issued, lend-guest exited 0, and the result is exactly `want`."""
        if "setup" in rec:
            return False, f"{name}: lend-guest issued no hypercall, its {rec['setup']} step failed ({rec.get('errno', '-')})"
        got = {k: rec.get(k) for k in want}
        return got == want, f"{name} {why(rec)}" + ("" if got == want else f"; documented: {want}")

    def tot_pages(obs: str) -> tuple[int | None, int | None, str]:
        run = data.cmd(obs)
        found = parse(run.out, "DOMINFO")
        if run.rc != 0 or run.where != "dom0" or run.argv[:2] != ["python3", "-c"] or len(found) != 1:
            return None, None, f"{obs} `{' '.join(run.argv[:2])}` on {run.where} exit {run.rc} with {len(found)} DOMINFO lines"
        return found[0].get("dom"), found[0].get("tot_pages"), ""

    def copy_in_ram(name: str, obs: str, rec: dict, state: str) -> Outcome:
        """XENMEM_current_reservation returns the borrower's tot_pages (memory.c:1689-1690), read in dom0 just before
        and after the cell. A change between the reads means memory balancing moved it."""
        ok, detail = documented(name, obs, rec, {})
        if not ok:
            return ok, detail
        dom, _ = borrower_dom()
        (d0, t0, e0), (d1, t1, e1) = tot_pages(f"{obs}-tot-before"), tot_pages(f"{obs}-tot-after")
        if e0 or e1:
            return False, f"{name}: tot_pages not read: {e0 or e1}"
        run, around, (lo, hi) = data.cmd(obs), [data.cmd(f"{obs}-tot-{when}") for when in ("before", "after")], windows()[state]
        if not lo < around[0].t0 <= around[0].t1 <= run.t0 <= run.t1 <= around[1].t0 <= around[1].t1 < hi:
            return False, f"{name}: tot_pages was not read just before and just after the cell, inside the {state} window"
        if d0 != dom or d1 != dom:
            return False, f"{name}: domain_getinfo described d{d0} and d{d1}, not the borrower d{dom}"
        if t0 != t1:
            return False, (f"{name}: the borrower's tot_pages went from {t0} to {t1} around the cell: memory balancing "
                           "moved it (the S08 borrower must run without memory balancing)")
        if rec.get("rc") != t0:
            return False, f"{name}: copy-in returned {why(rec)}, not the borrower's tot_pages {t0}"
        return True, f"{name} rc={t0}, the tot_pages of d{dom} before and after"

    def foreign(cell: tuple[str, str, str, str], obs: str, rec: dict, want: dict) -> Outcome:
        """A dom0 or peer cell: its tool exited 0 and issued the call (no setup step failed), on the borrower's domain,
        on `window` the tested page and on `ram` a GFN outside the window, with exactly the documented result `want`."""
        name = "/".join(cell)
        dom, _ = borrower_dom()
        page, opened = tested_gfn()
        gfn, start = rec.get("gfn"), opened["first_gfn"]
        got, bad = {k: rec.get(k) for k in want}, []
        if rec.get("dom") != dom:
            bad.append(f"it targeted d{rec.get('dom')}, not the borrower d{dom}")
        if cell[3] == "window" and gfn != page:
            bad.append("its GFN is not the tested page")
        if cell[3] == "ram" and not (isinstance(gfn, int) and not start <= gfn < start + opened["nr"]):
            bad.append("its GFN is not ordinary RAM outside the window")
        if "setup" in rec or got != want:
            bad.append(f"its {rec['setup']} step failed, so it issued no call" if "setup" in rec else f"documented: {want}")
        return not bad, f"{name} {brief(rec, FOREIGN_KEYS)}" + "".join(f"; {b}" for b in bad)

    def ram_ok(cell: tuple[str, str, str, str], obs: str, rec: dict) -> Outcome:
        name = "/".join(cell)
        if cell[1] != "borrower":
            return foreign(cell, obs, rec, FOREIGN_RAM[cell[2]])
        if cell[2] == "copy-in":
            return copy_in_ram(name, obs, rec, cell[0])
        return documented(name, obs, rec, RAM[cell[2]])

    def absent(cell: tuple[str, str, str, str], obs: str, rec: dict) -> Outcome:
        name = "/".join(cell)
        if cell[1] == "borrower":
            return documented(name, obs, rec, WINDOW[cell[2]])
        return foreign(cell, obs, rec, FOREIGN_WINDOW[cell[2]])

    def ram_order() -> Outcome:
        """Ordinary RAM gives its extent back before it populates one, so tot_pages never exceeds max_pages."""
        rows = cells()
        recs = [("/".join(c), outcome(c)[1]) for c in wanted()
                if c[1] == "borrower" and c[2] in RESERVATION_OPS and c[3] == "ram" and c in rows]
        calls = {name: [s.split(":")[0] for s in str(r.get("steps")).split(",")] for name, r in recs}
        return all_ok([(calls[name] == ["decrease", "populate"], f"{name} steps={r.get('steps')}") for name, r in recs])

    def tested_gfn() -> tuple[int, dict]:
        holder()
        opened = first(probe(data, "holder"), _key="OPEN", result="ok")
        if not opened:
            raise Unparseable("holder has no successful OPEN")
        rows = cells()
        pages = {outcome(c)[1].get("page") for c in wanted() if c[1] == "borrower" and c[3] == "window" and c in rows}
        if len(pages) != 1 or None in pages:
            raise Unparseable(f"window cells use pages {sorted(map(str, pages))}, expected one page")
        return opened["first_gfn"] + pages.pop(), opened

    def window_bytes() -> Outcome:
        """The lender reads the lent pages back after the matrix: no hypercall changed them."""
        holder()
        pattern = first(probe(data, "holder"), _key="PATTERN", result="ok")
        rows = cells()
        last_cell = max(cell_record(c).t1 for c in wanted() if c in rows)
        backs = [r for r in probe(data, "holder", "READBACK") if r["_ns"] > last_cell]
        ok = bool(pattern) and len(backs) == 1 and backs[0].get("gen") == pattern.get("gen") \
            and backs[0].get("pages") == pattern.get("pages") and backs[0].get("bad") == 0
        return ok, f"lender READBACK after the last cell: {[(b.get('gen'), b.get('pages'), b.get('bad')) for b in backs]}"

    def present_state() -> Outcome:
        """Before the matrix the borrower faulted the tested page in: privcmd resolved it, Xen mapped it, and no
        revoke followed in that phase."""
        gfn, _ = tested_gfn()
        if gap := traced("present/xen-trace.bin", data.cmd("make-present").t1):
            return False, gap
        check = first(parse(data.cmd("make-present").out, "CHECK"))
        trace = xen(data, "present/xen-trace.bin")
        maps = [r for r in trace.named("MAP") if r.fields["gfn"] == gfn]
        revokes = [c["REVOKE_BEGIN"][0] for c in chunks(trace).values() if covers(c, gfn)]
        last_revoke = max((r.tsc for r in revokes), default=-1)
        resolved = [e for e in linux(data, "present/linux-trace.txt")
                    if e.name == "privcmd_lend_resolve" and e.fields["gfn"] == gfn and e.fields["rc"] == 0]
        ok = bool(check) and check.get("bad") == 0 and bool(maps) and maps[-1].tsc > last_revoke and bool(resolved)
        return ok, (f"make-present CHECK bad={check.get('bad') if check else None}; tested page: {len(maps)} LEND_MAP, "
                    f"{len(revokes)} revoke chunks, last event a MAP {bool(maps) and maps[-1].tsc > last_revoke}; "
                    f"{len(resolved)} privcmd_lend_resolve rc=0")

    def revoked_state() -> Outcome:
        """Between the states the lender's mprotect revoked every page the borrower had faulted in, and nothing
        faulted them back in (no-ioreq-during-matrix)."""
        gfn, _ = tested_gfn()
        present = {r.fields["gfn"] for r in xen(data, "present/xen-trace.bin").named("MAP")}
        hits = [(key, c) for key, c in chunks(xen(data, "matrix-xen-trace.bin")).items() if covers(c, gfn)]
        if len(hits) != 1:
            return False, f"{len(hits)} Xen revoke chunks of the tested page in the matrix, expected 1"
        (lease, epoch), c = hits[0]
        begin = c["REVOKE_BEGIN"][0].fields
        lent = len({g for g in present if begin["first_gfn"] <= g < begin["first_gfn"] + begin["nr"]})
        puts = sum(r.fields["count"] for r in c.get("REF_PUT", []))
        ends = [r.fields["rc"] for r in c.get("REVOKE_END", [])]
        linked = [e for e in linux(data, "matrix/linux-trace.txt") if e.name == "privcmd_lend_revoke"
                  and e.fields["epoch"] == epoch and e.fields["rc"] == 0
                  and e.fields["first_gfn"] <= gfn < e.fields["first_gfn"] + e.fields["nr"]]
        rows = cells()
        t = {s: [cell_record(cell) for cell in wanted() if cell[0] == s and cell in rows] for s in ("present", "revoked")}
        holder()
        mprotects = [r["_ns"] for r in probe(data, "holder", "MPROTECT") if r.get("result") == "ok"]
        between = bool(mprotects) and bool(t["present"]) and bool(t["revoked"]) \
            and max(c.t1 for c in t["present"]) < min(mprotects) and max(mprotects) < min(c.t0 for c in t["revoked"])
        ok = bool(c.get("LEAF_CLEAR")) and bool(c.get("FLUSH_DONE")) and puts == lent > 0 and ends == [0] \
            and bool(linked) and between
        return ok, (f"epoch {epoch}: {puts} frames put of {lent} lent before the matrix, REVOKE_END {ends}, "
                    f"{len(linked)} privcmd_lend_revoke rc=0 of that epoch; lender mprotect between the states {between}")

    def traced(rel: str, until: int) -> str:
        """'' when xentrace recorded <rel> until after `until` and exited 0, as it does when collect stops it with SIGINT
        (tools/xentrace/xentrace.c:1222-1234 at xen 4de49e4944dc); else why the trace may miss part of the phase"""
        run = data.cmd(rel.removesuffix(".bin") + "-xentrace")
        if run.rc != 0 or run.t1 <= until:
            return (f"xentrace of {rel} exit {run.rc}, stopped {abs(run.t1 - until) / 1e6:.0f} ms "
                    f"{'after' if run.t1 > until else 'before'} the phase it traces ended")
        return ""

    def no_ioreq() -> Outcome:
        rows = cells()
        if cut := traced("matrix-xen-trace.bin", max(cell_record(c).t1 for c in wanted() if c in rows)):
            return False, cut
        trace = xen(data, "matrix-xen-trace.bin")
        hits = [r.name for r in trace.records if r.name in ("FAULT", "MAP")]
        # an empty trace (xentrace recorded nothing) cannot show that no cell faulted a page in
        return bool(trace.records) and not hits, (f"{len(hits)} LEND_FAULT/LEND_MAP records while the matrix ran, of "
                                                  f"{len(trace.records)} records")

    def borrower_dom() -> tuple[int, list]:
        try:
            listing = json.loads(bound("xl-list", ["xl", "list", "-l", present_run().where[3:]]).out)
        except json.JSONDecodeError as exc:
            raise Unparseable(f"xl list -l {exc}") from exc
        domids = list(find_key(listing, "domid"))
        if not domids:
            raise Unparseable("xl list -l output has no domid")
        holder()
        opened = first(probe(data, "holder"), _key="OPEN", result="ok")
        if not opened or domids[0] != opened.get("dom"):
            raise Unparseable(f"xl list -l describes d{domids[0]}, not the borrower that the holder's window is lent to "
                              f"(OPEN dom {opened.get('dom') if opened else None})")
        return domids[0], list(find_key(listing, "passthrough"))

    def config(obs: str) -> tuple[int | None, dict]:
        """`xl list -l <domain>` of one domain: its domid and libxl configuration."""
        rec = data.cmd(obs)
        try:
            listing = json.loads(rec.out)
        except json.JSONDecodeError as exc:
            raise Unparseable(f"{obs}: xl list -l {exc}") from exc
        if rec.rc != 0 or not isinstance(listing, list) or len(listing) != 1 or not isinstance(listing[0], dict):
            raise Unparseable(f"{obs}: `{' '.join(rec.argv)}` exit {rec.rc}, not one domain")
        return listing[0].get("domid"), listing[0].get("config", {})

    def refusable_only_for_iommu(xid: str) -> list[str]:
        """What, besides is_iommu_enabled(), would make lend_borrower_check() refuse d<xid> with EOPNOTSUPP
        (xen/arch/x86/mm/mem_lending.c:137-139; its other refusals are EPERM and EBUSY, 131-135 and 141-143): not HVM or
        PVH, no HAP, nested HVM, altp2m. xl list -l prints libxl's configuration without default-valued fields: an
        absent hap is on exactly when the host has HAP (tools/libs/light/libxl_create.c:39-44, `xl info` virt_caps), an
        absent nested_hvm is off (:407), an absent altp2m disabled. passthrough other than disabled gives the domain its
        IOMMU context (XEN_DOMCTL_CDF_iommu, libxl_create.c:630-631)."""
        listed = data.cmd("assign-xl-list")
        dom, cfg = config("assign-xl-list")
        c_info, b_info = cfg.get("c_info", {}), cfg.get("b_info", {})
        legacy = b_info.get("type.hvm", {})
        caps = kv(bound("assign-xl-info", ["xl", "info"]).out, ":").get("virt_caps", "").split()
        missing = []
        if listed.argv != ["xl", "list", "-l", xid] or dom != int(xid):
            missing.append(f"`xl list -l {xid}` (got `{' '.join(listed.argv)}`, describing d{dom})")
        if c_info.get("type") not in ("hvm", "pvh"):
            missing.append(f"an HVM or PVH borrower (d{xid} is {c_info.get('type')}, which !hap_enabled() refuses first)")
        if c_info.get("hap", "True" if "hap" in caps else "False") != "True":
            missing.append(f"HAP (hap {c_info.get('hap', 'not set')}, host HAP {'hap' in caps})")
        if "True" in (b_info.get("nested_hvm"), legacy.get("nested_hvm")):
            missing.append("nested HVM off")
        if b_info.get("altp2m", "disabled") != "disabled" or legacy.get("altp2m") == "True":
            missing.append("altp2m off")
        if c_info.get("passthrough") == "disabled":
            missing.append("an IOMMU context (passthrough disabled)")
        return missing

    def walked() -> None:
        """The IOMMU walk's records bound (D2, qa round 5): `xl debug-keys ho`, then `xl dmesg`, both exit 0"""
        keys, dmesg = bound("iommu-keys", ["xl", "debug-keys", "ho"]), bound("iommu", ["xl", "dmesg"])
        if dmesg.t0 < keys.t1:
            raise Unbound(f"iommu: xl dmesg started at {dmesg.t0}, before xl debug-keys ho ended at {keys.t1}")

    def iommu() -> Outcome:
        dom, passthrough = borrower_dom()
        walked()
        walk, seen = iommu_walk(data, dom)
        if walk is None:
            return False, "xl dmesg has no 'h' marker: the IOMMU walk was not captured (enlarge Xen's conring_size)"
        doms = sorted({int(HEADER.match(walk[i]).group(1)) for i in seen["headers"]})
        ok = passthrough == ["disabled"] and bool(seen["o_key"]) and not seen["borrower"]
        return ok, (f"d{dom} passthrough {passthrough}; after the last 'h' marker: 'o' key listed {bool(seen['o_key'])}, "
                    f"IOMMU tables of domains {doms}, {len(seen['borrower'])} lines of d{dom}")

    def excerpt() -> Outcome:
        dom, _ = borrower_dom()
        walked()
        walk, seen = iommu_walk(data, dom)
        if walk is None:
            return False, "xl dmesg has no 'h' marker"
        return not seen["orphans"], f"{len(seen['orphans'])} page-table leaf lines follow no table header"

    def assign_then_open() -> Outcome:
        """xl pci-list, RESTRICT and OPEN name one domain, the same one before and after (libxl's
        /local/domain/<domid>/vm holds /vm/<uuid>), and it has a device; its OPEN fails with EOPNOTSUPP:
        lend_borrower_check() refuses a borrower with an IOMMU (xen/arch/x86/mm/mem_lending.c:128-130; xen HANDOFF
        lines 527, 577-578), and privcmd returns that rc (privcmd-lend.c at de92b31720a6: lend_start() 1149-1151,
        lend_create() 1292-1295, privcmd_lend_open() 1337-1339)."""
        xid = bound("assign-window-xid", lambda words: words[:2] == ["xl", "domid"] and len(words) == 3).out.strip()
        listing = bound("assign-pci-list", lambda words: words[:2] == ["xl", "pci-list"])
        devices = BDF.findall(listing.out)
        reads = [bound(f"assign-uuid-{when}", ["xenstore-read", f"/local/domain/{xid}/vm"]) for when in ("before", "after")]
        uuids = [r.out.strip() for r in reads]
        run = bound("assign-then-open", lambda words: tool_at(words, PROBE) is not None)
        lines = probe(data, "assign-then-open")
        opens = [r for r in lines if r["_key"] == "OPEN"]
        named = {(r["_key"], r.get("dom")) for r in lines if r["_key"] in ("RESTRICT", "OPEN")}
        shown = bound("assign-window-xenstore", lambda words: words[:2] == ["xenstore-ls", "-f"])
        window = xenstore_window(shown.out, int(xid)) if xid.isdigit() else None
        bad = []
        if not any(re.match(rf"/local/domain/\d+/backend/[^/]+/{re.escape(xid)}(?:/|$)", path) for path in xenstore(shown.out)):
            bad.append(f"assign-window-xenstore lists no backend of d{xid}: not a listing taken while it ran")
        if not reads[0].t1 <= run.t0 <= run.t1 <= reads[1].t0:
            bad.append(f"/local/domain/{xid}/vm was not read just before and just after assign-then-open")
        if listing.argv != ["xl", "pci-list", xid]:
            bad.append(f"`{' '.join(listing.argv)}` did not list the devices of d{xid}")
        if not xid.isdigit() or {d for _, d in named} != {int(xid)} or len({k for k, _ in named}) != 2:
            bad.append(f"RESTRICT and OPEN named {sorted(named, key=str)}, not d{xid}")
        if not all(UUID_PATH.fullmatch(u) for u in uuids) or uuids[0] != uuids[1]:
            bad.append(f"/local/domain/{xid}/vm read {uuids[0]!r}, then {uuids[1]!r}: not one well-formed domain")
        if window is not None and any((o.get("first_gfn"), o.get("nr")) != window for o in opens):
            bad.append(f"OPEN did not name d{xid}'s window")
        missing = refusable_only_for_iommu(xid) if xid.isdigit() else []
        if not devices:
            missing.append(f"a PCI device assigned to d{xid} (`xl pci-list` lists none)")
        if missing:
            return False, "not run: " + "; ".join(missing + bad)
        ok = not bad and bool(devices) and bool(opens) and all(o.get("result") == "error" and o.get("errno") == "EOPNOTSUPP" for o in opens)
        return ok, "; ".join(bad + [f"{len(devices)} PCI devices assigned to d{xid}; OPEN {[brief(o) for o in opens]}"])

    def open_then_assign() -> Outcome:
        assignable = BDF.findall(bound("assignable", ["xl", "pci-assignable-list"]).out)
        attach, listing = data.cmd("open-then-assign"), data.cmd("open-then-assign-pci-list")
        bdf = attach.argv[-1]
        if bdf not in assignable:
            return False, (f"{bdf} is not assignable ({len(assignable)} devices in `xl pci-assignable-list`"
                           + (", none on this host" if not assignable else "")
                           + "): assignment to a borrower with a window was not exercised")
        session = holder()
        opened = first(probe(data, "holder"), _key="OPEN", result="ok")
        window_open = bool(opened) and opened["_ns"] < attach.t0 and attach.t1 < session.t1
        # the attach and the listing after it name the domain that holds the window: the xl-list domain is the OPEN's
        dom, cfg = config("xl-list")
        names = [cfg.get("c_info", {}).get("name"), str(dom)]
        aimed = bool(opened) and opened.get("dom") == dom and attach.argv[:3] in (["xl", "pci-attach", n] for n in names) \
            and listing.argv in (["xl", "pci-list", n] for n in names)
        refused = attach.rc == XL_FAILURE and NO_IOMMU.search(attach.err) is not None
        after = BDF.findall(listing.out)
        ok = window_open and aimed and refused and listing.rc == 0 and not after
        return ok, (f"{bdf} assignable; window open during the attach {window_open}; `{' '.join(attach.argv[:3])}` and "
                    f"`{' '.join(listing.argv)}` on the window's domain d{dom} {aimed}; xl pci-attach exit {attach.rc}, "
                    f"no-IOMMU refusal {refused}; xl pci-list exit {listing.rc}, devices after {after}")

    borrower_checks(rep, data)
    probe_only_check(rep, data, ["holder", "assign-then-open"])
    rep.check("matrix-complete", complete)
    rep.check("ram-control-succeeds", lambda: per_target("ram", ram_ok))
    rep.check("ram-decrease-before-populate", ram_order)
    rep.check("window-absent", lambda: per_target("window", absent))
    rep.check("window-bytes-intact", window_bytes)
    if "present" in states:
        rep.check("present-state-traced", present_state)
    if "revoked" in states:
        rep.check("revoked-state-traced", revoked_state)
    rep.check("no-ioreq-during-matrix", no_ioreq)
    rep.check("no-iommu-leaf", iommu)
    rep.check("iommu-walk-excerpt", excerpt)
    rep.check("assign-then-open-refused", assign_then_open)
    rep.check("open-then-assign-refused", open_then_assign)
    rep.publish("exclusions.json", json.dumps({c["id"]: {"ok": c["ok"], "detail": c["detail"]} for c in rep.checks}, indent=1) + "\n")
    with data.unjudged("published IOMMU walk excerpt (iommu-walk.txt), which no verdict reads"):
        rep.publish("iommu-walk.txt", walk_excerpt(data))


def walk_excerpt(data: CaseData) -> str:
    """The lines no-iommu-leaf used, every hexadecimal value salted: the raw xl dmesg stays in private/."""
    try:
        dom = next(find_key(json.loads(data.cmd("xl-list").out), "domid"))
        walk, seen = iommu_walk(data, dom)
    except (Missing, Unparseable, json.JSONDecodeError, StopIteration):
        return "no IOMMU walk: xl list -l or xl dmesg is missing or unreadable\n"
    if walk is None:
        return "no IOMMU walk: xl dmesg has no 'h' marker\n"
    salter = Salter(salt_path(data.root))

    def salted(line: str) -> str:
        if m := LEAF.match(line):
            line = (line[:m.start(1)] + salter.ident(int(m.group(1), 16)) + line[m.end(1):m.start(2)]
                    + salter.ident(int(m.group(2), 16)) + line[m.end(2):])
        return re.sub(r"0x[0-9a-f]+", lambda h: salter.ident(int(h.group(0), 16)), line)

    keep = sorted({0, *(i for kind in ("o_key", "headers", "borrower", "orphans") for i in seen[kind])})
    return "".join(salted(walk[i]) + "\n" for i in keep)
