"""S06: the selected amdgpu BO really moves while lent, with no pin on the lend path."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .. import ftrace, lending
from ..common import (BORROWER_ABLATION_EXEMPT, MANIFEST, bound_borrower_checks, brief, guest_args, linux,
                      probe_only_check, traced_text, xen)
from ..flags import csv
from ..probelines import first, parse, session_out
from ..raw import CaseData, Cmd, Unbound, Unparseable
from ..verdict import Outcome, Report, all_ok

PLACEMENTS = ("VRAM VISIBLE", "MMIO REMAP", "VRAM", "GTT", "CPU", "GDS", "GWS", "OA", "PREEMPTIBLE",
              "DOORBELL", "NPA", "NONE", "UNKNOWN")
VRAM = ("VRAM VISIBLE", "VRAM")
MOVES = {"vram": (VRAM, ("GTT",)), "gtt": (("GTT",), ("CPU",)), "gpu": (("GTT", "CPU"), VRAM)}
#: A28 (qa round 3b): the first counted move must be VRAM to GTT; the others' placements are recorded, since a counted
#: second move may be a re-validation into VRAM or a TTM swap-out and swap-in
REQUIRED_MOVES = ("vram",)
ABLATION_EXEMPT = dict(BORROWER_ABLATION_EXEMPT)
DEBUGFS_NAME = re.compile(r"(/sys/kernel/debug/dri/[^/\s]+)/name")
#: F6 (qa round 4): privcmd's own symbols on the lend path in a built-in privcmd (CONFIG_XEN_PRIVCMD=y), where no module
#: tag names them and its lend_* helpers may be inlined into privcmd_lend_open or the ioctl path
BUILTIN_LEND_SYMBOLS = ("privcmd_lend_", "privcmd_ioctl")


def gem_placement(text: str, pid: int, handle: int) -> str | None:
    current = None
    for line in text.splitlines():
        m = re.match(r"^pid\s+(\d+) command .*:$", line)
        if m:
            current = int(m.group(1))
            continue
        m = re.match(r"^\s+0x([0-9a-f]{8}):\s+\d+ byte (.*)$", line)
        if m and current == pid and int(m.group(1), 16) == handle:
            return next((p for p in PLACEMENTS if m.group(2).startswith(p)), m.group(2))
    return None


def lend_path_frame(frame: str) -> bool:
    """A stack frame of privcmd's lending code: module xen_privcmd, a lend_* symbol, or a privcmd_lend_* or
    privcmd_ioctl* symbol with no module tag, of a built-in privcmd (F6, qa round 4)."""
    if "[" not in frame and frame.startswith(BUILTIN_LEND_SYMBOLS):
        return True
    return frame.endswith("[xen_privcmd]") or frame.startswith("lend_")


def verify(data: CaseData, rep: Report, flags: dict, expect: dict) -> None:
    domains = csv(flags, "evict")
    phases = [f"evict-{d}" for d in domains] + ["gpu-move"]
    steps = list(zip(domains + ["gpu"], phases, ["setup"] + phases[:-1]))

    def rec(obs: str, argv, where: str = "dom0") -> Cmd:
        """A record bound to its command (D2, qa round 5): S06's command for it (the argv given, or a test of it), on
        its host, exit 0; Unbound otherwise"""
        c = data.cmd(obs)
        if not (argv(c.argv) if callable(argv) else c.argv == argv) or c.where != where or c.rc != 0:
            raise Unbound(f"{obs}: {c.argv} on {c.where} exit {c.rc}, not S06's command for it on {where} with exit 0")
        return c

    @data.memo
    def session() -> tuple[Cmd, list]:
        """The probe's session, bound to it: lend-probe in dom0, exit 0"""
        c, events = data.session("probe")
        if not (len(c.argv) == 1 and Path(c.argv[0]).name == "lend-probe") or c.where != "dom0" or c.rc != 0:
            raise Unbound(f"probe: {c.argv} on {c.where} exit {c.rc}, not lend-probe in dom0 with exit 0")
        return c, events

    lines = data.memo(lambda: session_out(session()[1]))

    @data.memo
    def debugfs() -> Cmd:
        """The run's DRM debugfs name file, read with exit 0: drm_name_info()'s line for an amdgpu device (dev=)"""
        c = rec("debugfs-name", lambda argv: len(argv) == 2 and argv[0] == "cat" and bool(DEBUGFS_NAME.fullmatch(argv[1])))
        words = c.out.split()
        if words[:1] != ["amdgpu"] or not any(w.startswith("dev=") for w in words):
            raise Unbound(f"debugfs-name: {c.out.strip()!r} names no amdgpu device")
        return c

    def dri() -> str:
        return DEBUGFS_NAME.fullmatch(debugfs().argv[1])[1]

    @data.memo
    def borrower() -> str:
        """S06's one borrower: the only qube in collect's manifest"""
        names = data.json(MANIFEST)
        if not (isinstance(names, list) and len(names) == 1 and isinstance(names[0], str) and names[0]):
            raise Unparseable(f"{MANIFEST}: {names!r} does not name S06's one borrower")
        return names[0]

    def guest_check(step: str) -> Cmd:
        """guest-check-<step> bound to the borrower (D2): `lend-guest check 0 <the BO's pages> 1` in it, exit 0"""
        c = data.cmd(f"guest-check-{step}")
        if guest_args(c, borrower()) != ["check", "0", str(pages()), "1"] or c.rc != 0:
            raise Unbound(f"{c.obs}: {c.argv} on {c.where} exit {c.rc}, not `lend-guest check 0 {pages()} 1` in "
                          f"{borrower()} with exit 0")
        if not parse(c.out, "CHECK"):
            raise Unbound(f"{c.obs}: lend-guest printed no CHECK line")
        return c

    def evicted(domain: str) -> Cmd:
        """The read of amdgpu_evict_<domain> bound to it: exit 0, printing amdgpu_ttm_evict_resources()'s 0 (every BO
        of the domain moved)"""
        c = rec(f"evict-{domain}", ["cat", f"{dri()}/amdgpu_evict_{domain}"])
        if c.out.strip() != "0":
            raise Unbound(f"evict-{domain} printed {c.out.strip()!r}, not amdgpu's 0 for a completed eviction")
        return c

    def trigger(step: str) -> tuple[int, int]:
        """When the step's move was triggered, on collect's clock: the read of amdgpu_evict_<domain> (exit 0), or from
        the probe's `gpu-use` of the BO to its successful GPU_USE line"""
        if step != "gpu":
            c = evicted(step)
            return c.t0, c.t1
        name = record("BO")["name"]
        sent = [e.ns for e in session()[1] if e.stream == "in" and e.text.split() == ["gpu-use", name]]
        if not sent:
            raise Unbound(f"probe: no `gpu-use {name}` sent")
        return sent[0], record("GPU_USE", name=name)["_ns"]

    @data.memo
    def timeline() -> dict[str, tuple[Cmd, Cmd, Cmd, str, str]]:
        """D2 (qa round 5): each step's gem-info records (the run's amdgpu_gem_info, exit 0, listing the BO) and its
        guest check, bound to the step by collect's order: gem-info before, then the trigger, then the guest check and
        gem-info after; each step after the one before it, the first after the probe's setup (its GUP_CONTROL line).
        With them the BO's placement before and after the step."""
        gem, last, out = ["cat", f"{dri()}/amdgpu_gem_info"], record("GUP_CONTROL")["_ns"], {}
        pid, handle = record("GUP_CONTROL")["pid"], record("BO")["handle"]
        for step, _, _ in steps:
            before, after, check = rec(f"gem-info-before-{step}", gem), rec(f"gem-info-after-{step}", gem), guest_check(step)
            times = [last, before.t0, before.t1, *trigger(step), min(check.t0, after.t0)]
            if times != sorted(times):
                raise Unbound(f"{step}: gem-info before, the trigger, then the guest check and gem-info after are not "
                              f"in collect's order after the step before: {times}")
            where = [gem_placement(c.out, pid, handle) for c in (before, after)]
            if None in where:
                raise Unbound(f"{step}: gem-info {'before' if where[0] is None else 'after'} lists no BO {handle:#x} of "
                              f"pid {pid}")
            out[step], last = (before, check, after, *where), max(check.t1, after.t1)
        return out

    @data.memo
    def phase_traces() -> None:
        """D2 (qa round 5): each phase's traces are its own: its Linux trace has events of the BO's window and its Xen
        trace records of the BO's lease, and the phases' traces follow one another in collect's order (setup, the
        evictions, the GPU use), so none is empty or another phase's"""
        window, _, lease = own()
        spans = []
        for phase in ["setup", *phases]:
            ns = [e.ns for e in linux(data, f"{phase}/linux-trace.txt") if e.fields.get("window") == window]
            tsc = [r.tsc for r in xen(data, f"{phase}/xen-trace.bin").records if r.lease == lease]
            if not ns or not tsc:
                raise Unbound(f"{phase}: {len(ns)} Linux events of the BO's window {window}, {len(tsc)} Xen records of "
                              f"its lease {lease}")
            spans.append((phase, min(ns), max(ns), min(tsc), max(tsc)))
        late = [f"{a[0]} -> {b[0]}" for a, b in zip(spans, spans[1:]) if not (a[2] < b[1] and a[4] < b[3])]
        if late:
            raise Unbound(f"phase traces not in collect's order: {late}")

    def record(key: str, **match) -> dict:
        rec = first(lines(), _key=key, result="ok", **match)
        if rec is None:
            raise Unparseable(f"probe has no successful {key} line {match or ''}")
        return rec

    def pages() -> int:
        return record("SLOT", op="add", slot=int(expect["slot"]))["nr"]

    def placements(step: str) -> tuple[int, int, str, str]:
        """The BO's placement in the step's gem-info records (timeline)"""
        return record("GUP_CONTROL")["pid"], record("BO")["handle"], *timeline()[step][3:]

    def moved(step: str) -> Outcome:
        pid, handle, before, after = placements(step)
        want_from, want_to = MOVES[step]
        return before in want_from and after in want_to, \
            f"{step}: BO {handle:#x} of pid {pid}: {before} -> {after} (expected {'|'.join(want_from)} -> {'|'.join(want_to)})"

    def operations() -> Outcome:
        """Each eviction ran (its amdgpu_evict_<domain> read, exit 0, printed 0: amdgpu_ttm_evict_resources() moved
        every BO of the domain) and the lender used the BO on the GPU"""
        done = [evicted(d).obs for d in domains]
        use = first(lines(), _key="GPU_USE", name=record("BO")["name"])
        return use is not None and use.get("result") == "ok", \
            f"{', '.join(done)} printed 0; GPU_USE {brief(use, ('name', 'result', 'errno'))}"

    def bo_gfns() -> set[int]:
        first_gfn, nr = lending.slot_range(lines(), int(expect["slot"]))
        return set(range(first_gfn, first_gfn + nr))

    @data.memo
    def own() -> tuple[int, int, int]:
        """F10 (qa round 4): the BO's own window, slot generation and Xen lease, so that no other window's records
        count. The window is the one whose privcmd_lend_window open in setup/linux-trace.txt has the probe's OPEN
        domain, first GFN and size; the generation is the one privcmd resolved the BO's GFNs with in setup; the lease
        is the one of setup/xen-trace.bin's LEND_OPEN with that borrower, first GFN and size."""
        op = record("OPEN")
        key = (op["dom"], op["first_gfn"], op["nr"])
        evs = linux(data, "setup/linux-trace.txt")
        wins = {e.fields["window"] for e in evs if e.name == "privcmd_lend_window" and e.fields.get("state") == "open"
                and (e.fields["dom"], e.fields["first_gfn"], e.fields["nr"]) == key}
        if len(wins) != 1:
            raise Unparseable(f"setup/linux-trace.txt: {len(wins)} privcmd_lend_window opens match the probe's OPEN")
        window = wins.pop()
        gens = {e.fields["gen"] for e in evs if e.name == "privcmd_lend_resolve" and e.fields["window"] == window
                and e.fields["rc"] == 0 and e.fields["gfn"] in bo_gfns()}
        leases = {r.lease for r in xen(data, "setup/xen-trace.bin").named("OPEN")
                  if (r.fields["borrower"], r.fields["first_gfn"], r.fields["nr"]) == key}
        if len(gens) != 1 or len(leases) != 1:
            raise Unparseable(f"setup: window {window} resolved the BO's GFNs with generations {sorted(gens)}; "
                              f"{len(leases)} LEND_OPEN records match the probe's OPEN")
        return window, gens.pop(), leases.pop()

    def revoke_refault(phase: str) -> Outcome:
        """A callback on the BO's own window and slot generation revoked every GFN of the BO and returned true, then
        the borrower faulted every one of them again and privcmd resolved each with rc 0 for that window and
        generation (F10, qa round 4); any callback problem fails (decision 7)."""
        phase_traces()
        evs = linux(data, f"{phase}/linux-trace.txt")
        cbs, problems = ftrace.callbacks(evs)
        window, gen, _ = own()
        bo = bo_gfns()
        good = [cb for cb in cbs if cb.start.fields["window"] == window and cb.start.fields["gen"] == gen
                and cb.end and cb.end.fields["ret"] == 1 and cb.revokes
                and all(r.fields["rc"] == 0 and r.fields["window"] == window for r in cb.revokes)
                and bo <= {g for r in cb.revokes for g in range(r.fields["first_gfn"], r.fields["first_gfn"] + r.fields["nr"])}]

        def refaulted(cb: ftrace.Callback) -> tuple[set[int], set[int]]:
            later = [e for e in evs if e.line > cb.end.line and e.fields.get("window") == window]
            return ({e.fields["gfn"] for e in later if e.name == "privcmd_lend_fault"} & bo,
                    {e.fields["gfn"] for e in later if e.name == "privcmd_lend_resolve" and e.fields["rc"] == 0
                     and e.fields["gen"] == gen} & bo)
        faulted, resolved = max((refaulted(cb) for cb in good), key=lambda fr: len(fr[0] & fr[1]), default=(set(), set()))
        return bool(good) and not problems and faulted == bo and resolved == bo, \
            (f"{phase}: {len(good)} completed callbacks on the BO's window {window} generation {gen} revoking all "
             f"{len(bo)} of its GFNs, then {len(faulted)} of them faulted and {len(resolved)} resolved with rc 0 on that "
             f"window and generation; callback problems {problems[:2]}")

    def generations(*phase_names: str) -> set:
        window = own()[0]
        return {e.fields["gen"] for ph in phase_names for e in linux(data, f"{ph}/linux-trace.txt")
                if e.name == "privcmd_lend_resolve" and e.fields["window"] == window and e.fields["gfn"] in bo_gfns()}

    def bo_frames(trace) -> dict[int, list[int]]:
        lease, frames = own()[2], {}
        for r in trace.named("MAP"):
            if r.lease == lease and r.fields["gfn"] in bo_gfns():
                frames.setdefault(r.fields["gfn"], []).append(r.fields["frame"])
        return frames

    def backing(step: str, phase: str, prev: str) -> Outcome:
        """F10 (qa round 4): every GFN of the BO is mapped again in the phase, on the BO's own lease, to a frame other
        than its last one before; and the resolves of the BO's GFNs carry the BO's one slot generation."""
        phase_traces()
        before, after = xen(data, f"{prev}/xen-trace.bin"), xen(data, f"{phase}/xen-trace.bin")
        last = {g: seq[-1] for g, seq in bo_frames(before).items()}
        moved = sorted(g for g, seq in bo_frames(after).items() if g in last and any(f != last[g] for f in seq))
        same_lease = after.leases() <= before.leases()
        gens = generations(prev, phase)
        return len(moved) == len(bo_gfns()) and same_lease and gens == {own()[1]}, \
            (f"{step}: {len(moved)} of the BO's {len(bo_gfns())} GFNs changed frame on its lease {own()[2]}, same "
             f"lease {same_lease}, resolve generations {sorted(gens)} (the BO's is {own()[1]})")

    def counted_moves() -> Outcome:
        """A28 (qa round 3b): a move counts only when the BO's backing changed while lent (its GFNs changed frame in
        Xen's trace, same lease and slot generation) and it shows a notifier revoke, a refault and correct data, for
        the same live BO (listed in every gem-info record: placements). Two counted moves are required, VRAM to GTT among them; otherwise the detail names every move
        the run made and what it lacked. A GTT to system eviction keeps its pages, so it is recorded, not counted."""
        rows, counted = [], []
        for step, phase, prev in steps:
            _, _, before, after = placements(step)
            facts = {"backing change": backing(step, phase, prev)[0], "revoke and refault": revoke_refault(phase)[0],
                     "correct data": checks_ok(step)[0]}
            missing = [name for name, ok in facts.items() if not ok]
            if not missing:
                counted.append(step)
            rows.append(f"{step} {before} -> {after}: " + ("counted" if not missing else f"not counted, no {', no '.join(missing)}"))
        return "vram" in counted and len(counted) >= 2, f"counted {counted}; moves made: " + "; ".join(rows)

    def checks_ok(step: str) -> Outcome:
        check = timeline()[step][1]
        found = parse(check.out, "CHECK")
        ok = bool(found) and all(r.get("bad") == 0 and r.get("pages") == pages() for r in found)
        return ok, f"{check.obs}: " + ("; ".join(brief(r, ("pages", "gen", "bad")) for r in found) or "no CHECK record")

    def gtt_pages() -> Outcome:
        step, phase, prev = next(s for s in steps if s[0] == "gtt")
        phase_traces()
        last = {g: seq[-1] for g, seq in bo_frames(xen(data, f"{prev}/xen-trace.bin")).items()}
        remapped = {g: seq for g, seq in bo_frames(xen(data, f"{phase}/xen-trace.bin")).items() if g in last}
        kept = sum(all(f == last[g] for f in seq) for g, seq in remapped.items())
        ok, detail = checks_ok(step)
        return ok and len(remapped) == len(bo_gfns()), (
            f"{step}: {len(remapped)} of the BO's {len(bo_gfns())} GFNs re-mapped on its lease, {kept} of them kept "
            f"their frame (recorded, not backing-change evidence); {detail}")

    def data_ok() -> Outcome:
        readback = [r for r in lines() if r["_key"] == "READBACK"][-1:]
        results = [checks_ok(step) for step, _, _ in steps]
        results += [(r.get("bad") == 0 and r.get("pages") == pages(), f"final READBACK {brief(r, ('pages', 'gen', 'bad'))}")
                    for r in readback]
        return all_ok(results) if readback else (False, "no final READBACK")

    def no_pins() -> Outcome:
        """No traced pin, GUP or attach call has a lend-path frame. F6 (qa round 4): the trace holds calls, each with its
        stack (func_stack_trace), since without the stacks no frame could show the lend path"""
        calls = ftrace.function_calls(traced_text(data, "lend-path-trace.txt"))
        bare = [c.line for c in calls if not c.stack]
        bad = [f"line {c.line}: {c.func} from pid {c.pid}" for c in calls if any(lend_path_frame(f) for f in c.stack)]
        return bool(calls) and not bare and not bad, (f"{len(calls)} traced pin/GUP/attach calls in every step, "
                                                     f"{len(bare)} without a stack {bare[:3]}, with a lend-path frame: {bad[:5]}")

    def tracer_control() -> Outcome:
        gup = record("GUP_CONTROL")
        memfd = first(lines(), _key="MEMFD", name=gup["name"], result="ok")
        mapped = first(lines(), _key="MMAP", name=gup["name"], result="ok")
        # F6 (qa round 4): only a call traced with its stack shows that func_stack_trace was on
        hits = [c for c in ftrace.function_calls(traced_text(data, "lend-path-trace.txt")) if c.pid == gup["pid"] and c.stack]
        return memfd is not None and mapped is not None and bool(hits), \
            (f"GUP_CONTROL on {gup['name']} ({'a mapped memfd' if memfd and mapped else 'not a mapped memfd'}), "
             f"{len(hits)} traced calls with a stack from its pid {gup['pid']}")

    def mapped_before_add() -> Outcome:
        name = record("BO")["name"]
        order = [i for i, r in enumerate(lines()) if r.get("result") == "ok" and (
            (r["_key"] == "BO" and r.get("name") == name) or (r["_key"] == "MMAP" and r.get("name") == name)
            or (r["_key"] == "SLOT" and r.get("op") == "add"))]
        keys = [lines()[i]["_key"] for i in order]
        return keys[:3] == ["BO", "MMAP", "SLOT"], f"successful records in session order: {keys}"

    def identity() -> Outcome:
        """The run's DRM device is the expected GPU: a full PCI address in the context, named by dev= in the
        debugfs name file, read with exit 0 (an empty address matched any device; sweep, qa round 4)."""
        slot, name = expect.get("gpu_pci_slot"), debugfs()
        bdf = isinstance(slot, str) and re.fullmatch(r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]", slot) is not None
        return bdf and name.rc == 0 and f"dev={slot}" in name.out.split(), \
            f"expected GPU {slot!r} ({'a' if bdf else 'not a'} full PCI address); debugfs name {name.out.strip()!r}, exit {name.rc}"

    bound_borrower_checks(rep, data)
    probe_only_check(rep, data, ["probe"])
    rep.check("debugfs-identity", identity)
    rep.check("evict-ops-recorded", operations)
    rep.check("bo-mapped-before-add", mapped_before_add)
    rep.check("bo-moved", lambda: (all(moved(step)[0] for step in REQUIRED_MOVES),
                                   "; ".join(moved(step)[1] for step, _, _ in steps)))
    rep.check("revoke-refault", lambda: all_ok([revoke_refault(phase) for _, phase, _ in steps]))
    rep.check("counted-moves", counted_moves)
    rep.check("gtt-same-pages-correct-bytes", gtt_pages)
    rep.check("data-correct", data_ok)
    rep.check("no-lend-path-pins", no_pins)
    rep.check("pin-tracer-control", tracer_control)
    rep.publish("bo-move.json", json.dumps({c["id"]: {"ok": c["ok"], "detail": c["detail"]} for c in rep.checks}, indent=1) + "\n")
