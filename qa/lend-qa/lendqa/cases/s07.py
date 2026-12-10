"""S07: bounded revoke and XSA-535 ordering, by causality only (lendqa/order.py)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .. import ftrace, order, xentrace
from ..common import (BORROWER_ABLATION_EXEMPT, bound_borrower_checks, guest_args, lower_generation_reads, probe,
                      probe_only_check)
from ..common import linux as linux_trace, xen as xen_trace
from ..probelines import first, parse
from ..raw import CaseData, Cmd, Event, Unbound
from ..salt import Salter, salt_path
from ..verdict import Outcome, Report, all_ok

PARTS = ("refault", "no-service", "sweep")
ROUND_PARTS = ("refault", "no-service")
SWEEP_PAGES = 262144
SWEEP_LIMIT_NS = 5_000_000_000
XEN_TSC = re.compile(r"TSC marked as reliable|TSC has constant rate|TSC not marked as either constant or reliable")
XEN_TSC_RELIABLE = re.compile(r"TSC marked as reliable|passed warp test, deemed reliable")
#: collect's commands for the TSC records (RAW-FORMAT.md S07), each in dom0
TSC_ARGV = {"tsc-cpu-flags": ["grep", "-m1", "^flags", "/proc/cpuinfo"], "tsc-xen-keys": ["xl", "debug-keys", "s"],
            "tsc-xen-dmesg": ["xl", "dmesg"]}
#: D3 exemptions: the borrower checks' scan of every record (common.py), and the trace clock files, which name no object
ABLATION_EXEMPT = {**BORROWER_ABLATION_EXEMPT,
                   ("linux-trace-clock", "*/linux-trace-clock.txt", "other"):
                       "each part's linux-trace-clock.txt is tracefs' trace_clock, a host-wide setting that collect writes "
                       "before every part: another part's copy holds the same bytes, so no check can tell them apart"}


def verify(data: CaseData, rep: Report, flags: dict, expect: dict) -> None:
    rounds, hot, deadline_ns = int(flags["rounds"]), int(flags["hot_pages"]), int(flags["deadline_ms"]) * 1_000_000
    n_vcpus = int(flags["vcpus"])

    @data.memo
    def borrower() -> tuple[str, int, Cmd]:
        """The borrower (D2): the qube the `window-xid` record names (`xl domid <qube>` in dom0, exit 0) and its XID"""
        c = data.cmd("window-xid")
        if len(c.argv) != 3 or c.argv[:2] != ["xl", "domid"] or c.where != "dom0" or c.rc != 0 \
                or not c.out.strip().isdigit():
            raise Unbound(f"window-xid: {c.argv} on {c.where} exit {c.rc} printed {c.out.strip()[:20]!r}: no borrower XID")
        return c.argv[2], int(c.out), c

    @data.memo
    def sessions() -> dict[str, tuple[Cmd, list[dict], dict]]:
        """Every part's lend-probe session bound to its part (D2): lend-probe in dom0, exit 0, its fd restricted to the
        borrower's XID with an OPEN of that XID's window. collect runs the parts one after another, so the first starts
        after the window-xid record and each after the part before it ended (refault, no-service, sweep)."""
        _, xid, named = borrower()
        out, after = {}, named.t1
        for p in PARTS:
            c = data.cmd(f"{p}/probe")
            if len(c.argv) != 1 or Path(c.argv[0]).name != "lend-probe" or c.where != "dom0" or c.rc != 0 \
                    or c.t0 < after:
                raise Unbound(f"{p}/probe: {c.argv} on {c.where} exit {c.rc}, not lend-probe in dom0 with exit 0 started "
                              f"after {'window-xid' if p == PARTS[0] else 'the part before it'}")
            lines = probe(data, f"{p}/probe")
            op = first(lines, _key="OPEN", result="ok")
            if first(lines, _key="RESTRICT", result="ok", dom=xid) is None or op is None or op.get("dom") != xid:
                raise Unbound(f"{p}/probe: no OPEN of the borrower d{xid} on a fd restricted to it")
            out[p], after = (c, lines, op), c.t1
        return out

    def probe_events(part: str) -> list[Event]:
        sessions()
        return data.session(f"{part}/probe")[1]

    def guest(part: str) -> tuple[Cmd, list[Event]]:
        """A round part's guest session bound to it (D2): lend-guest run 0 <hot-pages> <vcpus> <ms> in the borrower's
        qube, exit 0, while the part's probe session ran"""
        qube = borrower()[0]
        p = sessions()[part][0]
        c, events = data.session(f"{part}/guest")
        args = guest_args(c, qube) or []
        if args[:4] != ["run", "0", str(hot), str(n_vcpus)] or len(args) != 5 or not args[4].isdigit() or c.rc != 0 \
                or not p.t0 <= c.t0 <= c.t1 <= p.t1:
            raise Unbound(f"{part}/guest: {c.argv} on {c.where} exit {c.rc}, not lend-guest run 0 {hot} {n_vcpus} <ms> "
                          f"in {qube} with exit 0 during {part}/probe")
        return c, events

    @data.memo
    def xens() -> dict[str, xentrace.Trace]:
        """Every part's Xen trace bound to its part (D2): each opened its part's window (order.opened_lease), and they
        follow one another in Xen time in collection order"""
        ses, out = sessions(), {}
        for p in PARTS:
            op, where = ses[p][2], f"{p}/xen-trace.bin"
            out[p] = xen_trace(data, where)
            order.opened_lease(out[p], where, op["dom"], op["first_gfn"], op["nr"])
        for a, b in zip(PARTS, PARTS[1:]):
            order.ends_before(out[a], out[b], f"{a}/xen-trace.bin and {b}/xen-trace.bin")
        return out

    @data.memo
    def linuxes() -> dict[str, list[ftrace.TraceEvent]]:
        """Every part's tracefs snapshot bound to its part (D2): each opened its part's window (ftrace.opened_window),
        and they follow one another in collection order. The parts run seconds apart, far beyond any skew between
        CPUs, and linux-trace-clock judges the clock itself."""
        ses, out = sessions(), {}
        for p in PARTS:
            op, where = ses[p][2], f"{p}/linux-trace.txt"
            out[p] = linux_trace(data, where)
            ftrace.opened_window(out[p], where, op["dom"], op["first_gfn"], op["nr"])
        for a, b in zip(PARTS, PARTS[1:]):
            ftrace.ends_before(out[a], out[b], f"{a}/linux-trace.txt and {b}/linux-trace.txt")
        return out

    def xen(part: str) -> xentrace.Trace:
        return xens()[part]

    def linux(part: str) -> list[ftrace.TraceEvent]:
        return linuxes()[part]

    @data.memo
    def callbacks(part: str) -> tuple[list[ftrace.Callback], list[str]]:
        return ftrace.callbacks(linux(part))

    @data.memo
    def epochs(part: str) -> dict:
        return order.epochs(xen(part))

    def blockable(part: str) -> list[ftrace.Callback]:
        return [cb for cb in callbacks(part)[0] if cb.start.fields["blockable"] == 1]

    @data.memo
    def lent_at_start(part: str) -> dict[int, set[int]]:
        return ftrace.resident_at_start(linux(part))

    def span(cb: ftrace.Callback) -> set[int]:
        return set(range(cb.start.fields["first_gfn"], cb.start.fields["first_gfn"] + cb.start.fields["nr"]))

    @data.memo
    def tsc() -> tuple[bool | None, str]:
        """Decision 5: (invariant, detail) from dom0's CPU flags and the Xen TSC line of `xl debug-keys s`; None if
        unrecorded, or if the debug key failed (decision 8: a boot-time line left in Xen's console ring is no fresh
        check)."""
        recs = {name: data.cmd(name) for name in TSC_ARGV}
        for name, c in recs.items():
            # D2: success is required here where the output is evidence; the debug key prints nothing, and decision
            # 8's clause below judges its exit status
            if c.argv != TSC_ARGV[name] or c.where != "dom0" or (c.rc != 0 and name != "tsc-xen-keys"):
                raise Unbound(f"{name}: {c.argv} on {c.where} exit {c.rc}, not {' '.join(TSC_ARGV[name])} in dom0 with "
                              "the exit status its output needs")
        keys = recs["tsc-xen-keys"]
        if recs["tsc-xen-dmesg"].t0 < keys.t1:
            raise Unbound("tsc-xen-dmesg was read before xl debug-keys s ended: its TSC line may be an old one (decision 8)")
        flags = set(recs["tsc-cpu-flags"].out.split())
        lines = [line for line in recs["tsc-xen-dmesg"].out.splitlines() if XEN_TSC.search(line)]
        if keys.rc != 0 or "flags" not in flags or not lines:
            return None, (f"no TSC record: xl debug-keys s exit {keys.rc}, {len(flags)} CPU flag words, "
                          f"{len(lines)} Xen TSC lines")
        cpu = {"constant_tsc", "nonstop_tsc"} <= flags
        xen_ok = XEN_TSC_RELIABLE.search(lines[-1]) is not None
        return cpu and xen_ok, (f"constant_tsc and nonstop_tsc: {cpu}; Xen: {lines[-1].split(') ', 1)[-1].strip()[:90]}; "
                                f"invariant: {cpu and xen_ok}")

    def nonempty() -> Outcome:
        return all_ok([(bool(xen(p).records) and bool(linux(p)), f"{p}: {len(xen(p).records)} LEND records, "
                        f"{len(linux(p))} privcmd_lend events") for p in PARTS])

    def epoch_order() -> Outcome:
        problems = [f"{p}: {x}" for p in PARTS for ep in epochs(p).values() for x in order.epoch_problems(ep)]
        counts = {p: len(epochs(p)) for p in PARTS}
        empty = [p for p, n in counts.items() if n == 0]
        return not problems and not empty, "; ".join(problems[:5]) if problems else f"epochs per part {counts}"

    def round_revokes() -> Outcome:
        """F7: every round revokes frames the guest had lent before it, so a round with no revoke fails."""
        results = []
        for p in ROUND_PARTS:
            cbs = blockable(p)
            unlent = [cb.start.line for cb in cbs if not lent_at_start(p).get(cb.start.line, set()) & span(cb)]
            empty = [cb.start.line for cb in cbs if not cb.revokes or any(r.fields["rc"] != 0 for r in cb.revokes)]
            good = len(cbs) - len(set(unlent) | set(empty))
            results.append((not unlent and not empty and good >= rounds,
                            f"{p}: {good} of {rounds} rounds revoked lent frames; rounds without a revoke (lines) "
                            f"{empty[:3]}, with nothing lent before them {unlent[:3]}"))
        return all_ok(results)

    def guest_first() -> Outcome:
        """F7: lend-guest ran and had faulted every hot page in before the rounds started."""
        results = []
        for p in ROUND_PARTS:
            seen = [ev.ns for ev in guest(p)[1] if ev.stream == "out" and ev.text.startswith("OBS ")]
            sent = [ev.ns for ev in probe_events(p)
                    if ev.stream == "in" and ev.text.split()[:1] in (["rounds"], ["rounds-helper"])]
            cbs = blockable(p)
            lent = len(lent_at_start(p).get(cbs[0].start.line, set()) & span(cbs[0])) if cbs else 0
            ok = bool(seen) and bool(sent) and seen[0] < sent[0] and lent == hot
            results.append((ok, f"{p}: first guest OBS {'before' if seen and sent and seen[0] < sent[0] else 'not before'} "
                                f"the rounds command; {lent} of {hot} hot pages lent before the first round"))
        return all_ok(results)

    def complete() -> Outcome:
        problems = [f"{p}: {x}" for p in PARTS for x in order.contiguity_problems(epochs(p), xen(p))]
        return not problems, "; ".join(problems[:5]) if problems else "every incarnation's epochs are contiguous"

    def link() -> Outcome:
        problems = [f"{p}: {x}" for p in PARTS for x in callbacks(p)[1] + order.link_problems(epochs(p), linux(p), callbacks(p)[0])]
        return not problems, "; ".join(problems[:5]) if problems else "every epoch has its Linux revoke_done and ret=1"

    def one_chunk() -> Outcome:
        """Decision 5 (qa round 3b): --hot-pages 256 frames are one Xen revoke chunk, so each round revokes through one
        epoch: one privcmd_lend_revoke naming exactly one Xen epoch (rule 3's key). A round revoked through more fails
        here, as not one chunk, instead of being judged on order across its epochs."""
        bad, judged = [], 0
        for p in ROUND_PARTS:
            index, doms = order.chunk_index(epochs(p)), ftrace.window_doms(linux(p))
            for cb in blockable(p):
                if not cb.revokes:
                    continue   # round-revokes fails a round without a revoke
                judged += 1
                named = {ep.label for rv in cb.revokes for ep in order.named_epochs(rv, index, doms)}
                if len(cb.revokes) != 1 or len(named) != 1:
                    bad.append(f"{p} line {cb.start.line}: {len(cb.revokes)} revokes through Xen {sorted(named)}: not one chunk")
        return not bad and judged > 0, "; ".join(bad[:5]) or f"{judged} rounds, each one revoke through one Xen epoch"

    def cleared_epochs() -> Outcome:
        """F1 (qa round 4): Xen records LEAF_CLEAR, FLUSH_DONE and REF_PUT only for a chunk that cleared an entry, and
        xen-epoch-order passes an epoch without them. Each round revokes hot pages the guest had faulted in, and the
        sweep revokes a range it had faulted in, so every epoch a round's revoke names and every sweep epoch must have
        cleared leaves, flushed and put references (order.cleared); a part with no such epoch to judge fails."""
        bare, judged = [], {}
        for p in ROUND_PARTS:
            index, doms = order.chunk_index(epochs(p)), ftrace.window_doms(linux(p))
            named = [ep for cb in blockable(p) for rv in cb.revokes for ep in order.named_epochs(rv, index, doms)]
            judged[p] = len(named)
            bare += [f"{p} {ep.label}" for ep in named if not order.cleared(ep)]
        swept = list(epochs("sweep").values())
        judged["sweep"] = len(swept)
        bare += [f"sweep {ep.label}" for ep in swept if not order.cleared(ep)]
        none = [p for p, n in judged.items() if n == 0]
        return not bare and not none, (f"epochs without a cleared leaf, flush and reference put {bare[:5]} "
                                       f"({len(bare)}); parts with no epoch to judge {none}" if bare or none
                                       else f"every round's epoch and every sweep epoch cleared, flushed and put: {judged}")

    def finished() -> Outcome:
        results = []
        for p in ROUND_PARTS:
            done = [cb for cb in blockable(p) if cb.end is not None and cb.end.fields["ret"] == 1]
            open_ = [cb for cb in callbacks(p)[0] if cb.end is None]
            results.append((len(done) >= rounds and not open_, f"{p}: {len(done)} of {rounds} callbacks returned true, {len(open_)} never ended"))
        return all_ok(results)

    def deadline() -> Outcome:
        results = []
        for p in ROUND_PARTS:
            times = [(cb.ns if cb.ns is not None else float("inf"), cb.start.line) for cb in blockable(p)]
            if not times:
                results.append((False, f"{p}: no blockable callback"))
                continue
            ns, line = max(times)
            results.append((ns <= deadline_ns, f"{p}: longest blockable callback {ns / 1e6:.3f} ms (line {line}), "
                                               f"deadline {deadline_ns / 1e6:.0f} ms"))
        return all_ok(results)

    def hot_pages() -> Outcome:
        wrong = [f"{p} line {cb.start.line}: {cb.start.fields['nr']} frames"
                 for p in ROUND_PARTS for cb in blockable(p) if cb.start.fields["nr"] != hot]
        big = [f"{p} {ep.label}: nr {ep.first('REVOKE_BEGIN').fields['nr']}" for p in PARTS for ep in epochs(p).values()
               if ep.first("REVOKE_BEGIN") is not None and ep.first("REVOKE_BEGIN").fields["nr"] > 256]
        none = [p for p in ROUND_PARTS if not blockable(p)]     # W2 (qa round 4): no callback to judge is no pass
        return not wrong and not big and not none, "; ".join((wrong + big)[:5]) or (
            f"no blockable callback in {none}" if none else f"every callback covers {hot} pages, epochs <= 256 frames")

    def vcpus() -> Outcome:
        results = []
        for p in ROUND_PARTS:
            out = guest(p)[0].out
            threads, obs = parse(out, "THREAD"), parse(out, "OBS")
            cpus = {t.get("cpu") for t in threads}
            seen = {o.get("thread") for o in obs}
            ok = len(threads) == int(flags["vcpus"]) == len(cpus) and all(t.get("pinned") == 1 for t in threads) \
                and all(t.get("id") in seen for t in threads)
            results.append((ok, f"{p}: {len(threads)} threads on CPUs {sorted(c for c in cpus if c is not None)}, observing threads {sorted(seen)}"))
        return all_ok(results)

    def no_stale() -> Outcome:
        results = []
        for p in ROUND_PARTS:
            out = guest(p)[0].out
            run = first(parse(out, "RUN"), _key="RUN")
            obs = parse(out, "OBS")      # W3 (qa round 4): a run with no observation saw nothing stale and nothing else
            backwards = lower_generation_reads(obs)
            results.append((run is not None and run.get("stale") == 0 and backwards == 0 and bool(obs),
                            f"{p}: RUN stale={None if run is None else run.get('stale')}, {len(obs)} observations, "
                            f"{backwards} decreasing"))
        return all_ok(results)

    def helper() -> Outcome:
        rec = first(sessions()["no-service"][1], _key="HELPER")
        ok = rec is not None and rec.get("owner_stopped") == 1 and rec.get("done") == rounds
        return ok, f"HELPER {rec}"

    def sweep() -> Outcome:
        rec = first(sessions()["sweep"][1], _key="SWEEP")
        longest = max((cb.ns or 0 for cb in callbacks("sweep")[0]), default=None)
        put = sum(r.fields["count"] for ep in epochs("sweep").values() for r in ep.events if r.name == "REF_PUT")
        cbs = blockable("sweep")
        revoked = bool(cbs) and all(cb.end is not None and cb.end.fields["ret"] == 1 and cb.revokes for cb in cbs)
        ok = rec is not None and rec.get("pages") == SWEEP_PAGES and rec.get("result") == "ok" \
            and rec.get("elapsed_ns", SWEEP_LIMIT_NS + 1) <= SWEEP_LIMIT_NS and longest is not None \
            and longest <= SWEEP_LIMIT_NS and put > 0 and revoked
        return ok, (f"SWEEP {rec}, longest sweep callback {longest} ns, {len(epochs('sweep'))} epochs dropping {put} "
                    f"references, every sweep callback revoked and returned true: {revoked}")

    def control() -> Outcome:
        """The oracle rejects a copy of the refault trace with one epoch's FLUSH_DONE moved after its REF_PUT. Only epochs
        that pass in the run itself count (decision 5), so an epoch the run already fails, one on two CPUs included,
        cannot make the control pass."""
        copy = order.reordered_control(data.bytes("refault/xen-trace.bin"), xen("refault"))
        if copy is None:
            return False, "no epoch with both FLUSH_DONE and REF_PUT to reorder"
        failing = {key for key, ep in epochs("refault").items() if order.epoch_problems(ep)}
        caught = [x for key, ep in order.epochs(xentrace.decode(copy)).items() if key not in failing
                  for x in order.epoch_problems(ep)]
        return bool(caught), f"reordered control rejected: {caught[:1]}"

    bound_borrower_checks(rep, data)
    probe_only_check(rep, data, [f"{p}/probe" for p in PARTS])
    rep.check("trace-nonempty", nonempty)
    rep.check("xen-no-lost-records", lambda: all_ok([(xen(p).lost_records == 0, f"{p}: {xen(p).lost_records} lost-record markers") for p in PARTS]))
    rep.check("linux-trace-clock", lambda: all_ok([(ftrace.selected_clock(data.text(f"{p}/linux-trace-clock.txt")) in ftrace.CROSS_CPU_CLOCKS,
                                                    f"{p}: trace clock {ftrace.selected_clock(data.text(f'{p}/linux-trace-clock.txt'))}") for p in PARTS]))
    rep.check("tsc-recorded", lambda: (tsc()[0] is not None, tsc()[1]))
    rep.check("xen-epoch-order", epoch_order)
    rep.check("epochs-complete", complete)
    rep.check("linux-link", link)
    rep.check("callbacks-complete", finished)
    rep.check("round-revokes", round_revokes)
    rep.check("round-one-chunk", one_chunk)
    rep.check("revoke-epochs-cleared", cleared_epochs)
    rep.check("guest-before-rounds", guest_first)
    rep.check("callback-deadline", deadline)
    rep.check("hot-pages", hot_pages)
    rep.check("guest-vcpus", vcpus)
    rep.check("guest-no-stale", no_stale)
    rep.check("no-service-owner-stopped", helper)
    rep.check("sweep-bound", sweep)
    rep.check("reordered-control-caught", control)
    publish(rep, data)


def publish(rep: Report, data: CaseData) -> None:
    """The published summaries, read from the traces as recorded: no verdict depends on them, so they are read apart
    from every check (CaseData.unjudged) and a trace that fails its binding is still summarised"""
    salter = Salter(salt_path(data.root))
    rows = ["part\tlease\tepoch\tcpu\trecords\tfirst_gfn"]
    bounds = {}
    with data.unjudged("flush-order.tsv and bounds.json, published summaries that no check reads"):
        for p in PARTS:
            if not data.exists(f"{p}/xen-trace.bin"):
                continue
            for ep in sorted(order.epochs(xentrace.decode(data.bytes(f"{p}/xen-trace.bin"))).values(),
                             key=lambda e: (e.lease, e.epoch)):
                begin = ep.first("REVOKE_BEGIN")
                rows.append(f"{p}\tw{ep.lease}\t{ep.epoch}\t{ep.events[0].cpu}\t{','.join(r.name for r in ep.events)}\t"
                            f"{salter.ident(begin.fields['first_gfn']) if begin else '-'}")
            if p in ROUND_PARTS and data.exists(f"{p}/linux-trace.txt"):
                times = [cb.ns for cb in ftrace.callbacks(ftrace.events(data.text(f"{p}/linux-trace.txt")))[0]
                         if cb.start.fields["blockable"] == 1 and cb.ns is not None]
                bounds[p] = {"callbacks": len(times), "max_ms": max(times) / 1e6 if times else None}
    rep.publish("flush-order.tsv", "\n".join(rows) + "\n")
    rep.publish("bounds.json", json.dumps(bounds, indent=1) + "\n")
    rep.publish("controls.json", json.dumps({c["id"]: c["detail"] for c in rep.checks if c["id"] == "reordered-control-caught"}, indent=1) + "\n")
