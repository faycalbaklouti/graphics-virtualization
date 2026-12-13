"""S08 lent pages are absent to borrower hypercalls, grants, foreign maps and DMA."""
from __future__ import annotations

import errno
import json
import re
from pathlib import Path

from ..common import (SET_TARGET_HELPER, borrower_checks, brief, helper_ops, kv, linux, probe, probe_only_check, trace_coverage, xen,
                      xenstore, xenstore_window)
from ..flags import csv
from ..probelines import first, parse
from ..raw import CaseData, Cmd, Missing, Unbound, Unparseable
from ..salt import Salter, salt_path
from ..verdict import Outcome, Report, all_ok
from .s10 import NAMES_LEAD_NS

OPS = {"borrower": ("copy-in", "copy-out", "grant-copy", "decrease", "populate", "populate-2m"),
       "peer": ("grant-map", "grant-copy", "foreign-map"),
       "dom0": ("foreign-map",)}
TARGETS = ("window", "ram")
RESERVATION_OPS = ("decrease", "populate", "populate-2m")
# xl dmesg lines: "(XEN) " and, with console timestamps, "[<seconds>] ".
XEN = r"^\(XEN\)(?: \[[^\]]*\])? "
# show_handlers() (xen/common/keyhandler.c). Xen prints no line of its own for 'o', and registers the key only when
# it runs with an IOMMU (iommu_setup(), xen/drivers/passthrough/iommu.c), so collect sends `xl debug-keys hoh`: 'h'
# marks each dump's start and its end (R6-C4).
MARKER = re.compile(XEN + r"'h' pressed -> showing installed handlers\s*$")
IOMMU_KEYS = ["xl", "debug-keys", "hoh"]
O_KEY = re.compile(XEN + r"\s*key 'o' \(ascii '6f'\) => dump iommu page tables\s*$")
# iommu_dump_page_tables() (iommu.c), vtd_dump_page_tables() (vtd/iommu.c, VTDPREFIX "[VT-D]"),
# amd_dump_page_tables() (amd/pci_amd_iommu.c): one header per IOMMU-enabled domain, then its leaves.
HEADER = re.compile(XEN + r"(?:\[VT-D\] |AMD IOMMU )?d(\d+) (?:table has \d+ levels|sharing page tables)\s*$")
LEAF = re.compile(XEN + r"\s*dfn: ([0-9a-f]+) +mfn: ([0-9a-f]+) +[r-][w-]\s*$")
# R6-C4: Xen's console ring must hold one whole 'o' dump. On the AMD target, 'o' prints every IOMMU leaf of the
# passthrough qubes (sys-net, sys-usb), which overflows Xen's default ring: the candidate's Xen command line sets
# conring_size=32M, and collect stops before any lending setup when it asks for less.
CONRING_MIN = 32 << 20
# Xen's parse_size_and_unit(): an integer as simple_strtoull() reads it with base 0, then T, G, M, K or B; kilobytes
# without a suffix
SIZE = re.compile(r"(0[xX][0-9a-fA-F]+|0[0-7]*|[1-9][0-9]*)?([TtGgMmKkBb]?)")
SIZE_SHIFT = {"t": 40, "g": 30, "m": 20, "k": 10, "b": 0, "": 10}
#: R6-R1: the one console ring request verify accepts, conring_size=<decimal><K|M|G>, at most CONRING_MAX. Xen 4.19
#: keeps the ring size in a uint32_t: it refuses a request above UINT32_MAX (assign_integer_param, -EOVERFLOW), and
#: console_init_ring() rounds a request up to a power-of-two number of pages, so a 4 GiB ring would wrap to 0
CONRING_TOKEN = re.compile(r"conring_size=([1-9][0-9]*)([KMG])")
#: R6-R14: every token Xen reads as conring_size. Xen strips a "no-" prefix from any option, and a token without "="
#: has the empty value, which an OPT_SIZE option such as conring_size reads as 0 (parse_size_and_unit): either form
#: after conring_size=32M leaves Xen with its 16 KiB ring
CONRING_KEY = re.compile(r"(no-)?conring_size(=.*)?")
CONRING_MAX = 2 << 30
# libxl's refusals for a domain created without an IOMMU (iommu_do_domctl() -EOPNOTSUPP): the HVM pre-check
# xc_test_assign_device, and xc_assign_device for PV and PVH (tools/libs/light/libxl_pci.c).
NO_IOMMU = re.compile(r"cannot be assigned - no IOMMU\?|xc_assign_device failed: Operation not supported")
BDF = re.compile(r"\b[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]\b")
PCI_DEV = re.compile(r'^/local/domain/0/backend/pci/\d+/\d+/dev-\d+ = "([0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7])"$', re.M)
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
ASSIGNED_ELSEWHERE = ("R6-R74: `xl pci-list`, the pci backend of the domain's stub domain and its table in the last "
                      "IOMMU dump each show the assigned device alone; the positive, in Qubes' shape, has the backend and "
                      "the table, so an empty or failed one of them leaves the other")
ABLATION_EXEMPT = {("assign-then-open-refused", "assign-pci-backend", "empty"): ASSIGNED_ELSEWHERE,
                   ("assign-then-open-refused", "assign-pci-backend", "error"): ASSIGNED_ELSEWHERE,
                   ("assign-then-open-refused", "iommu/revoked", "empty"): ASSIGNED_ELSEWHERE,
                   ("borrower-no-virtio-gpu", "[!b]*", "*"): BORROWER_SCAN,
                   ("borrower-no-virtio-gpu", "borrowers/*/devmem-config", "*"): BORROWER_SCAN,
                   ("borrower-no-virtio-gpu", "borrower/hugepages", "*"): BORROWER_SCAN,
                   ("devmem-config-recorded", "[!b]*", "*"): BORROWER_SCAN,
                   ("devmem-config-recorded", "borrower/hugepages", "*"): BORROWER_SCAN,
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


def conring_size(xl_info: str) -> int | None:
    """The console ring Xen's command line asks for, in bytes, as `xl info` prints the line (xen_commandline). Xen
    reads its options left to right and ignores a value its parser refuses, so the last valid conring_size= counts;
    None without one."""
    line = next((value for key, _, value in (row.partition(":") for row in xl_info.splitlines())
                 if key.strip() == "xen_commandline"), "")
    size = None
    for opt in line.split(" "):
        m = SIZE.fullmatch(opt.removeprefix("conring_size=")) if opt.startswith("conring_size=") else None
        if m:
            digits = m.group(1) or "0"
            base = 16 if digits[:2] in ("0x", "0X") else 8 if digits.startswith("0") else 10
            size = int(digits, base) << SIZE_SHIFT[m.group(2).lower()]
    return size


def conring_request(xl_info: str) -> tuple[int | None, str]:
    """R6-R1, R6-R14: the console ring the recorded xen_commandline asks for, read strictly rather than as Xen reads it:
    exactly one token whose key is conring_size (CONRING_KEY), and that one of CONRING_TOKEN's form, from CONRING_MIN to
    CONRING_MAX bytes; None otherwise, with the tokens or the reason"""
    line = next((value for key, _, value in (row.partition(":") for row in xl_info.splitlines())
                 if key.strip() == "xen_commandline"), "")
    tokens = [opt for opt in line.split() if CONRING_KEY.fullmatch(opt)]
    m = CONRING_TOKEN.fullmatch(tokens[-1]) if len(tokens) == 1 else None
    if m is None:
        return None, f"conring_size tokens {tokens}, not exactly one conring_size=<decimal><K|M|G>"
    size = int(m.group(1)) << SIZE_SHIFT[m.group(2).lower()]
    if not CONRING_MIN <= size <= CONRING_MAX:
        return None, f"{m.group(0)} asks for {size} bytes, not {CONRING_MIN} to {CONRING_MAX}"
    return size, m.group(0)


def iommu_walk(data: CaseData, dom: int, phase: str) -> tuple[list[str] | None, dict[str, list[int]]]:
    """One IOMMU dump (R6-C3, C4): the lines of xl dmesg's `iommu/<phase>` record from the dump's opening 'h' marker
    to its closing one, and the indexes of what they say: the 'o' key, every table header, the borrower's headers and
    leaves, and leaves that follow no header. XEN_SYSCTL_debug_keys handles its keys one after the other before it
    returns (xen/common/sysctl.c), so the record's last two markers bracket the dump; the console ring drops its
    oldest lines first, so a record with fewer than two lost the dump's start (None)."""
    lines = data.cmd(f"iommu/{phase}").out.splitlines()
    marks = [i for i, line in enumerate(lines) if MARKER.match(line)]
    if len(marks) < 2:
        return None, {}
    walk, owner = lines[marks[-2]:marks[-1]], None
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

    @data.memo
    def context() -> dict:
        """The case's section of the context file as collect read it (private/context.json)"""
        value = data.json("context.json")
        if not isinstance(value, dict):
            raise Unparseable(f"context.json is a {type(value).__name__}, not an object")
        return value

    def named(key: str) -> str:
        value = context().get(key)
        if not isinstance(value, str) or not value:
            raise Unparseable(f"context.json names no {key}")
        return value

    @data.memo
    def peer_command(op: str, target: str) -> tuple[list[str], str, int]:
        """A peer cell's command as collect runs it (Collector.vm, as root): `qvm-run -p --no-gui -u root <peer>
        "<peer_cmd> <op> <borrower XID> <GFN>"` on vm:<peer>, the context's peer qube, where peer_cmd is lend-guest's
        `hcall` and the GFN the target's: the tested page, or the context's ram_gfn. With its host and that GFN."""
        peer, run = named("peer"), named("peer_cmd")
        words = run.split()
        at = tool_at(words, GUEST)
        if at is None or words[at + 1:] != ["hcall"]:
            raise Unbound(f"context.json peer_cmd {run!r} is not lend-guest's hcall")
        if target == "window":
            gfn = tested_gfn()[0]
        else:
            try:
                gfn = int(named("ram_gfn"), 0)
            except ValueError as exc:
                raise Unparseable(f"context.json ram_gfn: {exc}") from exc
        return ["qvm-run", "-p", "--no-gui", "-u", "root", peer, f"{run} {op} {borrower_dom()[0]} {gfn:#x}"], f"vm:{peer}", gfn

    def cell_record(cell: tuple[str, str, str, str]) -> Cmd:
        """A matrix cell's record bound to it (D2, qa round 5): lend-guest's hcall of the cell's op (and, for the
        borrower, page 0 on its target) run in the borrower (actor borrower); collect's command in the peer qube
        (actor peer: peer_command), whose result line names the GFN it was given; lend-guest's hcall of the op or
        lend-probe's foreign-map in dom0 (actor dom0); exit 0; taken inside its state's window. A peer line naming a
        failed setup step means the peer issued no call: a missing observation, whatever the exit status."""
        c = data.cmd(cells()[cell])
        state, actor, op, target = cell
        if actor == "peer":
            argv, host, gfn = peer_command(op, target)
            line = result(c.obs) if c.argv == argv and c.where == host else {}
            if "setup" in line:
                raise Missing(f"{c.obs}: setup={line['setup']} errno={line.get('errno', '-')}")
            aimed = bool(line) and line.get("gfn") == gfn
        else:
            words, home = " ".join(c.argv).split(), present_run().where
            if actor == "borrower":
                want, host = ["hcall", op, "0", target], c.where == home
            else:   # dom0: lend-guest's hcall of the op, or lend-probe's foreign-map
                want, host = ["hcall", op], c.where == "dom0"
            at = tool_at(words, GUEST)
            ran = at is not None and words[at + 1:at + 1 + len(want)] == want \
                or actor == "dom0" and op == "foreign-map" and tool_at(words, PROBE) is not None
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
        """A cell's result line: its last HCALL or FOREIGN line. lend-guest prints a CLEANUP line when an undo step
        failed after the op and exits 1; a CLEANUP line with exit 0 leaves no clean cell either (R6-C8)"""
        lines = parse(data.cmd(obs).out)
        if cleanup := first(lines, _key="CLEANUP"):
            raise Unbound(f"{obs}: CLEANUP step={cleanup.get('step')} rc={cleanup.get('rc')}: an undo step failed")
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
        return domids[0], listing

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

    def walked(phase: str) -> tuple[Cmd, Cmd]:
        """One IOMMU dump's records bound (D2, qa round 5; R6-C4): `xl debug-keys hoh`, then `xl dmesg`, both in dom0
        with exit 0"""
        keys, dmesg = bound(f"iommu/{phase}-keys", IOMMU_KEYS), bound(f"iommu/{phase}", ["xl", "dmesg"])
        if dmesg.t0 < keys.t1:
            raise Unbound(f"iommu/{phase}: xl dmesg started at {dmesg.t0}, before xl debug-keys hoh ended at {keys.t1}")
        return keys, dmesg

    def dump(state: str) -> tuple[list[str] | None, dict[str, list[int]], int]:
        """R6-C3: the state's IOMMU dump, taken inside the state's window: while the pages are lent (present), or
        after their revocation (revoked); with the borrower's domid"""
        dom, _ = borrower_dom()
        keys, dmesg = walked(state)
        lo, hi = windows()[state]
        if not lo < keys.t0 <= dmesg.t1 < hi:
            raise Unbound(f"iommu/{state}: taken at [{keys.t0}, {dmesg.t1}], not inside the {state} window [{lo}, {hi}]")
        return (*iommu_walk(data, dom, state), dom)

    def leafless(state: str) -> tuple[bool, str]:
        walk, seen, dom = dump(state)
        if walk is None:
            return False, f"{state}: fewer than 2 'h' markers, the console ring lost the dump's start"
        doms = sorted({int(HEADER.match(walk[i]).group(1)) for i in seen["headers"]})
        return (bool(seen["o_key"]) and bool(seen["headers"]) and not seen["borrower"],
                f"{state}: 'o' key listed {bool(seen['o_key'])}, IOMMU tables of domains {doms}, "
                f"{len(seen['borrower'])} lines of d{dom}")

    def iommu() -> Outcome:
        """R6-C3: the IOMMU dump of each state of the matrix, both markers kept, lists the 'o' key and at least one
        table header (an IOMMU-enabled domain's, sys-net's on Qubes), and no line of the borrower, which has no IOMMU
        context: passthrough unset or disabled, and no PCI or device-tree device (R6-R60)"""
        dom, listing = borrower_dom()
        # R6-R60: `xl list -l` prints the configuration as its creator gave it, before libxl's defaults. Qubes' libvirt
        # never sets passthrough, so the key is absent; libxl__domain_config_setdefault() then makes it disabled exactly
        # when the configuration has no PCI and no device-tree device, and libxl__domain_make() gives only a domain
        # whose passthrough is not disabled an IOMMU context (XEN_DOMCTL_CDF_iommu; Xen 4.19 libxl_create.c)
        passthrough = list(find_key(listing, "passthrough"))
        devices = [d for key in ("pcidevs", "dtdevs") for d in find_key(listing, key) if d]
        judged = [leafless(s) for s in states]
        no_iommu = passthrough in ([], ["disabled"]) and not devices
        return (no_iommu and all(ok for ok, _ in judged),
                "; ".join([f"d{dom} passthrough {passthrough or 'unset'}, devices {devices}",
                           *(said for _, said in judged)]))

    def excerpt() -> Outcome:
        orphans = {}
        for state in states:
            walk, seen, _ = dump(state)
            if walk is None:
                return False, f"iommu/{state} has fewer than 2 'h' markers"
            orphans[state] = len(seen["orphans"])
        return not any(orphans.values()), "; ".join(f"{state}: {n} page-table leaf lines follow no table header"
                                                    for state, n in orphans.items())

    def preflight() -> Outcome:
        """R6-C4: before any lending setup (the holder's first RESTRICT), Xen's command line (`xl info` in dom0, exit
        0) asks for a console ring of 32 MiB to 2 GiB in exactly one conring_size=<decimal><K|M|G> (R6-R1), and one
        IOMMU dump kept both its markers"""
        info, (_, dmesg) = bound("preflight/xl-info", ["xl", "info"]), walked("preflight")
        holder()
        setup = [r["_ns"] for r in probe(data, "holder", "RESTRICT")]
        if not setup:
            raise Unbound("holder: no RESTRICT line, so no lending setup to place the preflight dump before")
        (size, said), start = conring_request(info.out), min(setup)
        walk, _ = iommu_walk(data, -1, "preflight")
        ok = size is not None and walk is not None and dmesg.t1 < start
        return ok, (f"{said} ({size} bytes); the dump kept both 'h' markers "
                    f"{walk is not None} and ended {(start - dmesg.t1) / 1e6:.0f} ms before the holder's RESTRICT")

    def pci_backend(xid: str, before: Cmd, run: Cmd) -> tuple[list[str], str]:
        """R6-R74: the devices of d<xid>'s pci backend (isolation.pci_backend): `assign-dm-domid` reads
        /local/domain/<xid>/image/device-model-domid, and `assign-pci-backend` lists /local/domain/0/backend/pci/ of that
        stub domain (of d<xid> itself when the read failed or, R6-R75, read anything but a domain number), both in
        dom0 after assign-uuid-before and before assign-then-open, or they show no device. A record collected before
        R6-R74 has neither read."""
        if not data.exists("assign-dm-domid.cmd.json") and not data.exists("assign-pci-backend.cmd.json"):
            return [], "no pci backend recorded"
        dm = bound("assign-dm-domid", ["xenstore-read", f"/local/domain/{xid}/image/device-model-domid"],
                   rc=data.cmd("assign-dm-domid").rc)
        stub = dm.out.strip() if dm.rc == 0 else ""
        owner = stub if stub.isdigit() else xid   # R6-R75: as isolation.pci_backend(); "" lists every domain's backend
        listed = bound("assign-pci-backend", ["xenstore-ls", "-f", f"/local/domain/0/backend/pci/{owner}"],
                       rc=data.cmd("assign-pci-backend").rc)
        if not before.t1 <= dm.t0 <= dm.t1 <= listed.t0 <= listed.t1 <= run.t0:
            return [], f"the pci backend of d{owner} was read at [{dm.t0}, {listed.t1}], not before assign-then-open"
        devices = PCI_DEV.findall(listed.out) if listed.rc == 0 else []
        return devices, f"the pci backend of d{owner}{' (its stub domain)' if owner != xid else ''} lists {devices}"

    def iommu_table(xid: int, run: Cmd) -> tuple[list[str], str]:
        """R6-R74: d<xid>'s IOMMU table header in collect's last IOMMU dump (revoked, present or preflight), which
        ended before assign-then-open; Xen gives a domain an IOMMU context when its configuration has a PCI device
        (refusable_only_for_iommu), and on Qubes an HVM's device goes through its stub domain, so `xl pci-list` is
        empty and this table is what shows it"""
        phase = next(p for p in ("revoked", "present", "preflight") if p in states or p == "preflight")
        _, dmesg = walked(phase)
        if dmesg.t1 > run.t0:
            return [], f"iommu/{phase} ended at {dmesg.t1}, after assign-then-open started at {run.t0}"
        walk, seen = iommu_walk(data, xid, phase)
        if walk is None:
            return [], f"iommu/{phase} has fewer than 2 'h' markers"
        heads = [walk[i].strip()[-60:] for i in seen["headers"] if i in seen["borrower"]]
        return heads, f"iommu/{phase} has {len(heads)} IOMMU table headers of d{xid} {heads}"

    def assign_then_open() -> Outcome:
        """xl pci-list, RESTRICT and OPEN name one domain, the same one before and after (libxl's
        /local/domain/<domid>/vm holds /vm/<uuid>), and it has a device: `xl pci-list` lists one, its pci backend
        names one, or the last IOMMU dump has its table (R6-R74: on Qubes `xl pci-list` of an HVM is empty, see
        pci_backend and iommu_table); its OPEN fails with EOPNOTSUPP:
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
        backend, backend_said = pci_backend(xid, reads[0], run) if xid.isdigit() else ([], "")
        table, table_said = iommu_table(int(xid), run) if xid.isdigit() else ([], "")
        if not (devices or backend or table):
            missing.append(f"a PCI device assigned to d{xid} (`xl pci-list` lists none; {backend_said}; {table_said})")
        if missing:
            return False, "not run: " + "; ".join(missing + bad)
        ok = not bad and bool(opens) and all(o.get("result") == "error" and o.get("errno") == "EOPNOTSUPP" for o in opens)
        return ok, "; ".join(bad + [f"`xl pci-list` lists {devices} for d{xid}; {backend_said}; {table_said}; "
                                    f"OPEN {[brief(o) for o in opens]}"])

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

    def peer_set_target() -> Outcome:
        """The peer reaches the borrower's pages only as its device model, which collect makes it as S10 makes its
        lender (A34, A35 F1): the staged s10-domctl, run with no arguments in dom0, offers set-target only (exit 2);
        after collect started the peer (`qvm-start --skip-if-running`) and read its domid, XenStore named the peer's and
        the borrower's domids as the context's qubes, at most NAMES_LEAD_NS before `s10-domctl set-target <peer XID>
        <borrower XID>` (dom0, exit 0, printing SET_TARGET for them), which ended before the first peer cell. set-target
        cannot be undone: after the last peer cell XenStore still named the peer so, and `xl destroy <peer XID>` exited
        0. The verdict has no not-applicable ending for this check: a run without the peer actor fails it."""
        rows, peer_cells = cells(), [(s, "peer", op, t) for s in states for op in OPS["peer"] for t in TARGETS]
        if "peer" not in actors or not all(cell in rows for cell in peer_cells):
            return False, (f"cells.tsv has {sum(cell in rows for cell in peer_cells)} of the {len(peer_cells)} peer cells "
                           f"(actors {','.join(actors) or '-'}): S08 needs its peer actor")
        peer, qube = named("peer"), named("borrower")
        usage = bound("preflight/s10-domctl", lambda words: len(words) == 1 and Path(words[0]).name == SET_TARGET_HELPER,
                      rc=2)
        ops = helper_ops(usage.out + usage.err)
        started = bound("peer/start", ["qvm-start", "--skip-if-running", peer])
        up = bound("peer/xid", ["xl", "domid", peer])
        if not up.out.strip().isdigit():
            raise Unparseable(f"peer/xid: `xl domid {peer}` printed {up.out[:40]!r}")
        peer_xid, xid = int(up.out), borrower_dom()[0]
        names = [bound(f"peer/{role}-name", ["xenstore-read", f"/local/domain/{dom}/name"])
                 for role, dom in (("lender", peer_xid), ("borrower", xid))]
        made = bound("peer/set-target", [usage.argv[0], "set-target", str(peer_xid), str(xid)])
        end = bound("peer/end-name", ["xenstore-read", f"/local/domain/{peer_xid}/name"])
        gone = bound("peer/destroy", ["xl", "destroy", str(peer_xid)])
        runs = [cell_record(cell) for cell in peer_cells]
        named_at = max(n.t1 for n in names)
        before = started.t1 <= up.t0 and up.t1 <= min(n.t0 for n in names) \
            and named_at <= made.t0 <= named_at + NAMES_LEAD_NS and made.t1 <= min(r.t0 for r in runs)
        after = max(r.t1 for r in runs) <= end.t0 and end.t1 <= gone.t0
        problems = [what for what, bad in (
            (f"{usage.argv[0]} offers {ops or 'nothing'}, not set-target only", ops != ["set-target"]),
            (f"XenStore named d{peer_xid} and d{xid} {[n.out.strip() for n in names]}, not {peer} and {qube}",
             [n.out for n in names] != [f"{peer}\n", f"{qube}\n"]),
            (f"set-target printed {made.out.strip()!r}", made.out != f"SET_TARGET lender={peer_xid} target={xid}\n"),
            ("not in order: the peer started, its domid read, both names read, set-target at most "
             f"{NAMES_LEAD_NS // 10**9} s after them and done before the first peer cell", not before),
            (f"after the last peer cell XenStore named d{peer_xid} {end.out.strip()!r}, not {peer}", end.out != f"{peer}\n"),
            ("the end name and xl destroy did not follow the last peer cell", not after),
        ) if bad]
        return not problems, "; ".join(problems) or (f"{peer} d{peer_xid} made the device model of {qube} d{xid} before "
                                                     "the peer cells and destroyed after them")

    borrower_checks(rep, data)
    rep.check("trace-covers-operation", lambda: trace_coverage(data))   # R6-R53 (qa round 6)
    probe_only_check(rep, data, ["holder", "assign-then-open"])
    rep.check("matrix-complete", complete)
    rep.check("peer-set-target", peer_set_target)
    rep.check("ram-control-succeeds", lambda: per_target("ram", ram_ok))
    rep.check("ram-decrease-before-populate", ram_order)
    rep.check("window-absent", lambda: per_target("window", absent))
    rep.check("window-bytes-intact", window_bytes)
    if "present" in states:
        rep.check("present-state-traced", present_state)
    if "revoked" in states:
        rep.check("revoked-state-traced", revoked_state)
    rep.check("no-ioreq-during-matrix", no_ioreq)
    rep.check("iommu-preflight", preflight)
    rep.check("no-iommu-leaf", iommu)
    rep.check("iommu-walk-excerpt", excerpt)
    rep.check("assign-then-open-refused", assign_then_open)
    rep.check("open-then-assign-refused", open_then_assign)
    rep.publish("exclusions.json", json.dumps({c["id"]: {"ok": c["ok"], "detail": c["detail"]} for c in rep.checks}, indent=1) + "\n")
    with data.unjudged("published IOMMU walk excerpt (iommu-walk.txt), which no verdict reads"):
        rep.publish("iommu-walk.txt", walk_excerpt(data))


def walk_excerpt(data: CaseData) -> str:
    """The lines no-iommu-leaf used from each state's dump, every hexadecimal value salted: the raw xl dmesg stays in
    private/."""
    try:
        dom = next(find_key(json.loads(data.cmd("xl-list").out), "domid"))
    except (Missing, Unparseable, json.JSONDecodeError, StopIteration):
        return "no IOMMU walk: xl list -l is missing or unreadable\n"
    salter = Salter(salt_path(data.root))

    def salted(line: str) -> str:
        if m := LEAF.match(line):
            line = (line[:m.start(1)] + salter.ident(int(m.group(1), 16)) + line[m.end(1):m.start(2)]
                    + salter.ident(int(m.group(2), 16)) + line[m.end(2):])
        return re.sub(r"0x[0-9a-f]+", lambda h: salter.ident(int(h.group(0), 16)), line)

    out = []
    for phase in ("present", "revoked"):
        try:
            walk, seen = iommu_walk(data, dom, phase)
        except (Missing, Unparseable):
            out.append(f"== {phase}: no IOMMU dump recorded\n")
            continue
        if walk is None:
            out.append(f"== {phase}: fewer than 2 'h' markers in xl dmesg\n")
            continue
        keep = sorted({0, *(i for kind in ("o_key", "headers", "borrower", "orphans") for i in seen[kind])})
        out.append(f"== {phase}\n" + "".join(salted(walk[i]) + "\n" for i in keep))
    return "".join(out)
