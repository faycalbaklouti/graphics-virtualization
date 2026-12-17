from __future__ import annotations

import re
import shlex
import weakref
from collections import Counter
from collections.abc import Callable

from . import ftrace, lending, order, probelines, xentrace
from .raw import CaseData, Cmd, Missing, Unbound, Unparseable
from .verdict import TRACE_GAP_NA, NotApplicable, Outcome, Report, all_ok

CRASH = r"\bd{dom}v\d+ lent gpa 0x[0-9a-f]+ (?:read|write): lender replied 0x[0-9a-f]+, crashing domain"
#: A34: S10's dom0 helper, the context's `tools.s10_set_target`: lend-qa's set-target-only build of the s10-lender
#: lane's s10-domctl (probes/s10-domctl.c)
SET_TARGET_HELPER = "s10-domctl"
#: A34: the lender qube's prefs that collect records before S10 changes anything
LENDER_PREFS = ("virt_mode", "maxmem", "kernel")
#: A34: every qube's kernel pref, one `<name>|<kernel>` line each (qvm-ls makes an unknown field a property column and
#: prints `-` for a qube without one: dom0)
QUBE_KERNELS = ["qvm-ls", "--raw-data", "--fields", "name,kernel"]
INJECT = re.compile(r"lent gpa .*\binject", re.I)
BLACKLIST = re.compile(r"(?:^|\s)module_blacklist=(\S+)")
DEVMEM = re.compile(r"^(?:# )?(CONFIG_(?:IO_)?STRICT_DEVMEM)(?:=(\w+)| is not set)$", re.M)
XS_LINE = re.compile(r'^(?P<path>/\S+) = "(?P<value>(?:[^"\\]|\\.)*)"')
MANIFEST = "borrowers.json"   # collect's list of the borrowers a run used, recreated incarnations included
#: R6-R84 (qa round 6): XEN_LEND_F_WRITABLE, bit 0 of LEND_MAP's flags (RAW-FORMAT.md 3.1)
MAP_WRITABLE = 1


def probe(data: CaseData, obs: str, key: str | None = None) -> list[dict]:
    if data.exists(obs + ".session.tsv"):
        return probelines.session_out(data.session(obs)[1], key)
    return probelines.parse(data.cmd(obs).out, key)


def guest_lines(data: CaseData, obs: str, key: str) -> list[dict]:
    return probelines.parse(data.cmd(obs).out, key)


def decoded(data: CaseData, rel: str) -> xentrace.Trace:
    trace = xentrace.decode(data.bytes(rel))
    if trace.lost_records:   # T1 (diag5): xentrace wrote a lost-record record, so Xen dropped trace records
        raise Unparseable(f"{rel}: {trace.lost_records} lost-record records: Xen dropped trace records, the trace is "
                          "incomplete")
    return trace


#: R6-R37 (qa round 6): a LEND_FAULT's access as a failed fault's crash line and privcmd_lend_fault name it (0 read,
#: 1 write); a fault with any other access (2 is a fetch) has no such line
ACCESS = {0: "read", 1: "write"}
#: R6-R53 (qa round 6): trace_gaps of each Xen trace a check read, per case directory
_GAPS: "weakref.WeakKeyDictionary[CaseData, dict[str, list[str]]]" = weakref.WeakKeyDictionary()


def xen(data: CaseData, rel: str) -> xentrace.Trace:
    """A Xen trace a check judges. R6-R53 (qa round 6): a phase's trace that lacks operations its Linux snapshot shows
    (trace_gaps) is not judged: the check ends not applicable (verdict.TRACE_GAP_NA), and trace-covers-operation fails
    for the gap. Whether it covers them is read outside the check's own reads, once per case directory. R6-R96c (qa
    round 6): only where the phase's halves are its own (binding): a missing, swapped or foreign half is no capture
    gap, and the checks judge it by their own binding, as trace-covers-operation does by name."""
    trace = decoded(data, rel)
    known = _GAPS.setdefault(data, {})
    if rel not in known:
        with data.unjudged("R6-R53: whether a phase's Xen trace covers its Linux operations, judged by "
                           "trace-covers-operation"):
            try:
                gaps = trace_gaps(data, rel)
                known[rel] = gaps if gaps and not binding(data, chain_of(data, rel)) else []
            except (Missing, Unparseable):
                known[rel] = []   # trace-covers-operation reads the same snapshot and fails on it by name
    if known[rel]:
        raise NotApplicable(TRACE_GAP_NA)
    return trace


def linux(data: CaseData, rel: str) -> list[ftrace.TraceEvent]:
    return ftrace.events(traced_text(data, rel))


def linux_of(rel: str) -> str | None:
    """R6-R53 (qa round 6): the Linux snapshot of the phase whose Xen trace is rel: <dir>/linux-trace.txt beside
    <dir>/xen-trace.bin, or <name>/linux-trace.txt for <name>-xen-trace.bin (S08's matrix)"""
    if rel.endswith("-xen-trace.bin"):
        return rel[:-len("-xen-trace.bin")] + "/linux-trace.txt"
    if rel == "xen-trace.bin" or rel.endswith("/xen-trace.bin"):
        return rel[:-len("xen-trace.bin")] + "linux-trace.txt"
    return None


def trace_gaps(data: CaseData, rel: str) -> list[str]:
    """R6-R53 (qa round 6): the operations the phase's Linux snapshot shows that its Xen trace rel lacks: a
    privcmd_lend_revoke with rc 0 whose chunk is not there with its REVOKE_BEGIN and REVOKE_END (the two bracket every
    record of a chunk, which Xen writes on one CPU), and privcmd_lend_faults of a vCPU, GFN and access beyond the
    LEND_FAULTs of that vCPU, GFN and access there. A revoke names its chunk by epoch, first GFN and frame count
    (order.chunk_index, as linux-link links them), never by its window id: privcmd's window ids and Xen's lease ids are
    separate counters, and each window numbers its own epochs. Faults are counted, not matched by request: Xen numbers
    a fault when it sends it and privcmd when it takes it, so two vCPUs' concurrent faults may swap numbers (live
    S09-r3's races phase). R6-R85 (qa round 6): a chained phase is judged with its chain (chain_of) as one: the events
    of its Linux snapshots, each once (an operation snapshot that still holds its setup's events, S05's of a buffer
    collect did not clear, repeats them), against the records of its Xen traces. A revoke is counted by its chunk, as
    faults are, since two windows may number a chunk alike. And in a chain, each revoke chunk of a window that its Xen
    trace opened, before the window's teardown (teardown_epoch), needs its privcmd_lend_revoke (of any rc): only a chain
    leaves Linux's trace off while Xen's records, from one phase's snapshot to the next phase's start. R6-R89 (qa round
    6): the chain's window is dom0's by the Xen trace, never by the snapshots: S05's and S06's chains are their part's,
    whose lend-probe runs in dom0 (collectors/memory.py) and whose LEND_OPEN binds them (order.opened_lease), and a
    capture that lost the revokes may have lost the window's privcmd_lend_window open with them. A lone phase starts its Linux trace before its Xen trace and stops it
    after (collectors/lab.py Phase), so there a chunk that privcmd did not trace is no capture gap: the product checks
    judge it."""
    chain = chain_of(data, rel)
    if any(linux_of(x) is None or not data.exists(linux_of(x)) for x in chain):
        return []
    events = chain_events([linux(data, linux_of(x)) for x in chain])
    trace = xentrace.Trace([r for x in chain for r in decoded(data, x).records])
    ended = {key: ep for key, ep in order.epochs(trace).items() if ep.first("REVOKE_END") is not None}
    chunks = order.chunk_index(ended)
    traced = Counter((r.fields["vcpu"], r.fields["gfn"], ACCESS.get(r.fields["access"])) for r in trace.records if r.name == "FAULT")
    asked = Counter((e.fields["vcpu"], e.fields["gfn"], e.fields["access"]) for e in events if e.name == ftrace.FAULT)
    # one chunk per window that revoked a key: a window takes each epoch once, so its second revoke of a key (a stale
    # handle's, S10-stale-revoke-new-window) is no chunk Xen owes but the product checks' to judge
    revoked = Counter(key for _, key in {(e.fields["window"], (e.fields["epoch"], e.fields["first_gfn"], e.fields["nr"]))
                                         for e in events if e.name == ftrace.REVOKE and e.fields["rc"] == 0})
    gaps = [f"{n - len(chunks[key])} of {n} revokes of epoch {key[0]}"
            for key, n in sorted(revoked.items()) if n > len(chunks[key])]
    gaps += [f"{n - traced[key]} of {n} faults of vCPU {key[0]} at one GFN ({key[2]})"
             for key, n in sorted(asked.items()) if n > traced[key]]
    asked_revokes = Counter((e.fields["epoch"], e.fields["first_gfn"], e.fields["nr"]) for e in events
                            if e.name == ftrace.REVOKE)
    own: Counter = Counter()
    lent = trace.borrowers() if len(chain) > 1 else {}
    for lease in sorted(lent):
        end = teardown_epoch(trace, lease)
        own.update((r.fields["epoch"], r.fields["first_gfn"], r.fields["nr"]) for r in trace.records
                   if r.name == "REVOKE_BEGIN" and r.lease == lease and (end is None or r.fields["epoch"] < end))
    gaps += [f"{n - asked_revokes[key]} of {n} Xen revoke chunks of epoch {key[0]} without their privcmd_lend_revoke"
             for key, n in sorted(own.items()) if n > asked_revokes[key]]
    return gaps


def chain_events(snaps: list[list[ftrace.TraceEvent]]) -> list[ftrace.TraceEvent]:
    """R6-R85 (qa round 6): the events of a chain's Linux snapshots, each once: an operation snapshot that still holds its
    setup's events (S05, a buffer collect did not clear) repeats them"""
    seen, events = set(), []
    for snap in snaps:
        for e in snap:
            key = (e.cpu, e.ns, e.pid, e.name, tuple(sorted(e.fields.items())))
            if key not in seen:
                seen.add(key)
                events.append(e)
    return events


_HALVES: "weakref.WeakKeyDictionary[CaseData, set[str]]" = weakref.WeakKeyDictionary()


def duplicate_halves(data: CaseData) -> set[str]:
    """R6-R96c (qa round 6): the phase halves (Xen traces, Linux snapshots) under private/, up to two levels down, whose
    bytes another phase's half of the same kind holds too: no two phases record the same non-empty trace, so such a
    half is another phase's. Phases that share a window (a chain's, S07's parts, S08's) are told apart this way."""
    if data not in _HALVES:
        seen: dict[tuple[str, bytes], list[str]] = {}

        def walk(rel: str, depth: int) -> None:
            for name in data.subdirs(rel):
                sub = f"{rel}/{name}" if rel else name
                for half in (f"{sub}/xen-trace.bin", f"{sub}-xen-trace.bin", f"{sub}/linux-trace.txt"):
                    if data.exists(half):
                        body = data.bytes(half)
                        if body.strip():
                            seen.setdefault((half[-13:], body), []).append(half)
                if depth < 2:
                    walk(sub, depth + 1)

        walk("", 0)
        _HALVES[data] = {rel for rels in seen.values() if len(rels) > 1 for rel in rels}
    return _HALVES[data]


def phase_of(rel: str) -> str:
    """The phase directory of a Xen trace: <dir> for <dir>/xen-trace.bin, <name> for <name>-xen-trace.bin"""
    return rel.removesuffix("-xen-trace.bin") if rel.endswith("-xen-trace.bin") else rel.rpartition("/")[0]


def binding(data: CaseData, chain: list[str]) -> list[str]:
    """R6-R93, R6-R96 (qa round 6): whether a phase's halves, or its chain's, are its own, not emptied or another
    phase's. A phase of DRIVER_LENT shows no privcmd lending event in dom0's snapshot, and its Xen trace holds the
    window's LEND_OPEN and a LEND_CLOSE for its dead lender. Otherwise its Xen traces hold only leases that a LEND_OPEN
    there opened (a chain's first phase opens the part's window, the others continue it; a lone phase of CONTINUED
    continues one opened before any trace); the windows its Linux snapshots show privcmd opening are the windows its
    Xen traces show Xen opening (borrower, first GFN and frames); and where it holds records it holds events: a lone
    phase's snapshot holds events beside records, and a chain's first snapshot holds events and each later one an event
    after the first's last where its phase holds anything (collect's trace clock orders events across CPUs; S05/one-node's
    move-pages operation holds neither events nor records). Counts and domains only: no GFN is printed."""
    snaps, xens = [linux(data, linux_of(x)) for x in chain], [decoded(data, x) for x in chain]
    events = chain_events(snaps)
    trace = xentrace.Trace([r for t in xens for r in t.records])
    sub = phase_of(chain[0])
    copies = sorted(rel for x in chain for rel in (x, linux_of(x)) if rel in duplicate_halves(data))
    if copies:   # R6-R96c (qa round 6): another phase's file, byte for byte
        return [f"{copies[:2]} hold another phase's bytes"]
    if len(chain) == 1 and sub in DRIVER_LENT:
        privcmd = sum(1 for e in events if e.name in ftrace.LINUX_EVENTS)
        died = any(r.name == "CLOSE" and r.fields["reason"] == 3 for r in trace.records)
        return ([f"{linux_of(chain[0])} holds {privcmd} privcmd lending events of a window dom0 does not lend"]
                if privcmd else []) + ([] if trace.named("OPEN") and died else
                                       [f"{chain[0]} holds no LEND_OPEN, or no LEND_CLOSE of a dead lender (reason 3)"])
    problems = []
    stray = sorted(trace.leases() - set(trace.borrowers()))
    if stray and not (len(chain) == 1 and sub in CONTINUED):
        problems.append(f"records of leases {stray[:3]} that no LEND_OPEN of the phase opened")
    windows = Counter((e.fields["dom"], e.fields["first_gfn"], e.fields["nr"]) for e in events
                      if e.name == "privcmd_lend_window" and e.fields.get("state") == "open")
    opened = Counter((r.fields["borrower"], r.fields["first_gfn"], r.fields["nr"]) for r in trace.records if r.name == "OPEN")
    if windows != opened:
        problems.append(f"privcmd opened {sum(windows.values())} windows of domains {sorted({k[0] for k in windows})}, "
                        f"Xen {sum(opened.values())} of domains {sorted({k[0] for k in opened})}, not the same windows")
    problems += [f"{x} holds no record, while its Linux snapshot holds events" for x, snap, xt in zip(chain, snaps, xens)
                 if snap and not xt.records]   # R6-R96b (qa round 6): an emptied Xen trace beside its operations
    last = max((e.ns for e in snaps[0]), default=None)
    if last is None and xens[0].records:
        problems.append(f"{linux_of(chain[0])} holds no event, while its Xen trace holds records")
    problems += [f"{linux_of(x)} holds no event after the last of {linux_of(chain[0])}"
                 for x, snap, xt in zip(chain[1:], snaps[1:], xens[1:])
                 if last is not None and (snap or xt.records) and not any(e.ns > last for e in snap)]
    return problems


#: R6-R96b (qa round 6): the lone phases whose window a domain other than dom0 lends, with the evidence
DRIVER_LENT = {"lender-death": "S10's lender-death race: its lender runs in the driver domain (A34, lendqa/cases/s10.py "
                                "DRIVER_LENDER), so dom0's snapshot holds no privcmd lending event of its window: the "
                                "S10 positives and live S10-final"}
#: R6-R96b (qa round 6): the lone phases that continue a window opened before any trace, with the evidence
CONTINUED = {"present": "S08's present phase: collectors/isolation.py lends the holder's slot (lend_memfd) before "
                        "Phase(col, 'present'): the S08 positive and live S08-final",
             "matrix": "S08's matrix trace continues the holder's window of present: the S08 positive and live "
                       "S08-final"}


#: R6-R85 (qa round 6): the phases collect chains (RAW-FORMAT.md 3.1): S05's <part>/setup and <part>/operation, and
#: S06's setup, each evict-<domain> and gpu-move; allgpu: on an Intel host, S06's setup and its moves (I915_MOVES)
CHAIN_START, CHAINED = "setup", re.compile(r"operation|evict-.+|gpu-move|shrink-\d|swapout-\d")
#: R6-R93, R6-R96 (qa round 6): the phases whose collector never writes the other half: the half each may hold alone
#: (its Xen trace or its Linux snapshot), whether its directory must hold that half, and the evidence. Every other phase
#: holds both, as lab.Phase saves its Xen run and its tracefs snapshot, and trace-covers-operation fails a phase with one
#: half that is not named here.
ONE_HALF = {
    "preflight": ("xen", False, "the trace preflight's short xentrace run before any phase (collectors/lab.py "
                  "trace_preflight), which saves no tracefs snapshot: an empty file in every live record; the S08 and "
                  "S10 positives' preflight directories hold none"),
    "refs": ("linux", True, "S06's page-reference tracer (collectors/memory.py RefTrace refs/linux-trace.txt), with no Xen "
             "run: the S06 positives and live S06-final"),
    "reuse/stale": ("xen", True, "S10's inner phase (lab.Phase.inner): its own Xen run inside reuse, whose tracefs "
                    "snapshot covers it: the S10 positives"),
}


def chain_of(data: CaseData, rel: str) -> list[str]:
    """R6-R85 (qa round 6): the Xen traces of the chain of phases that the Xen trace rel is in (CHAINED), each beside
    its Linux snapshot, or rel alone. A chained phase's Xen trace stops before its Linux snapshot is taken, and the next
    phase's Linux trace starts after that phase's Xen trace took over: an operation at the boundary is in one phase's
    Linux snapshot and the other's Xen trace, so only the chain as a whole holds both."""
    parts = rel.split("/")
    if len(parts) < 2 or parts[-1] != "xen-trace.bin" or not (parts[-2] == CHAIN_START or CHAINED.fullmatch(parts[-2])):
        return [rel]
    parent = "/".join(parts[:-2])
    names = [CHAIN_START] + sorted(n for n in data.subdirs(parent) if CHAINED.fullmatch(n))
    chain = [f"{parent}/{n}/xen-trace.bin" if parent else f"{n}/xen-trace.bin" for n in names]
    chain = [x for x in chain if data.exists(x) and data.exists(linux_of(x))]
    return chain if rel in chain else [rel]


def teardown_epoch(trace: xentrace.Trace, lease: int) -> int | None:
    """R6-R84, R6-R85 (qa round 6): the epoch at which a closed window's teardown begins (lend_window_teardown() at its
    LEND_CLOSE, lending.death_begin): the revoke chunks from there on are Xen's own, which no privcmd revoke asked for"""
    if not any(r.name == "CLOSE" and r.lease == lease for r in trace.records):
        return None
    begin = lending.death_begin(trace, lease)
    return None if begin is None else begin.fields["epoch"]


def follows(first: xentrace.Trace, then: xentrace.Trace, where: str) -> None:
    """R6-R84, R6-R92 (qa round 6): two Xen traces of one boot in the order collect took them (S05's chained phases,
    S07's parts), the later one after the earlier where Xen orders them, never one CPU's TSC against another's (they may
    differ: s10-m1's by 24 ms). On each CPU both traces used, by its TSC; and in a window both traces hold, by its
    epochs, which Xen takes under the window lock: each revoke chunk of the later trace has a later epoch than every
    chunk of its window in the earlier one, and comes after every LEND_MAP of that window there (lending.after_chunk).
    Some CPU or window must order them. S07's parts each open a window of their own, so only their CPUs can."""
    shared = sorted({r.cpu for r in first.records} & {r.cpu for r in then.records})
    behind = [c for c in shared if max(r.tsc for r in first.records if r.cpu == c)
              >= min(r.tsc for r in then.records if r.cpu == c)]
    chunks = [r for r in first.records if r.name == "REVOKE_BEGIN"]
    maps = [r for r in first.records if r.name == "MAP"]
    begins = [r for r in then.records if r.name == "REVOKE_BEGIN"]
    windows = {r.lease for r in chunks + maps} & {r.lease for r in begins}
    early = [b.fields["epoch"] for b in begins
             if any(b.fields["epoch"] <= c.fields["epoch"] for c in chunks if c.lease == b.lease)
             or any(lending.after_chunk(m, b.fields["epoch"]) for m in maps if m.lease == b.lease)]
    if not (shared or windows) or behind or early:
        raise Unbound(f"{where}: the later trace does not follow the earlier one: on CPUs {behind[:3]} of the {len(shared)} "
                      f"both used it starts first (TSC), and its revoke epochs {early[:3]} of {len(begins)} come no later "
                      f"than the earlier trace's chunks and maps of their window"
                      + ("" if shared or windows else "; no CPU or window orders them"))


def trace_coverage(data: CaseData) -> Outcome:
    """R6-R53 (qa round 6): trace-covers-operation. Each phase with a Xen trace and a Linux snapshot (linux_of) under
    private/, up to two levels down: its Xen trace has the records of every operation its Linux snapshot shows, and the
    other way round (trace_gaps; a chained phase with its chain, whose halves must be its own: chain_binding). R6-R93 (qa
    round 6): and every phase holds both halves but the phases of ONE_HALF, which hold the half named there. A gap is a
    capture gap, reported here once: the checks that read that Xen trace do not judge it."""
    halves: dict[str, tuple[str | None, str | None]] = {}

    def walk(rel: str, depth: int) -> None:
        for name in data.subdirs(rel):
            sub = f"{rel}/{name}" if rel else name
            xrel = next((x for x in (f"{sub}/xen-trace.bin", f"{sub}-xen-trace.bin") if data.exists(x)), None)
            lrel = f"{sub}/linux-trace.txt" if data.exists(f"{sub}/linux-trace.txt") else None
            if xrel or lrel or ONE_HALF.get(sub, ("", False, ""))[1]:
                halves[sub] = (xrel, lrel)
            if depth < 2:
                walk(sub, depth + 1)

    walk("", 0)
    results = []
    for sub, (xrel, lrel) in sorted(halves.items()):
        if lrel and not data.text(lrel).strip():   # R6-R96 (qa round 6): a one-half phase's snapshot too
            results.append((False, f"{sub}: its Linux snapshot is an empty file, no read of its ring buffer"))
        if not (xrel and lrel):
            need = ONE_HALF.get(sub, ("both", False, ""))[0]
            ok = need == "xen" and xrel is not None or need == "linux" and lrel is not None
            results.append((ok, f"{sub}: {'its Xen trace' if xrel else 'its Linux snapshot' if lrel else 'no trace'} "
                                f"alone{', as ONE_HALF names' if ok else ', not both halves'}"))
    found = [xrel for xrel, lrel in halves.values() if xrel and lrel]
    for chain in sorted({tuple(chain_of(data, xrel)) for xrel in found}):   # R6-R85 (qa round 6): a chain once
        gaps = trace_gaps(data, chain[0]) + binding(data, list(chain))
        results.append((not gaps, f"{' + '.join(chain)}: {len(gaps)} operations that one side shows and the other "
                                  f"lacks {gaps[:3]}"))
    return all_ok(results)


def trace_stats(rel: str) -> str:
    """T2 (diag5): the ring-buffer statistics collect records when a tracefs snapshot is taken (RAW-FORMAT.md 3.2)"""
    return rel.removesuffix(".txt") + "-stats.txt"


def trace_setting(rel: str, name: str) -> str:
    """R6-B3 (qa round 6): a tracefs instance setting collect records with the instance's snapshot <rel>:
    <rel>-filter.txt (set_ftrace_filter), <rel>-clock.txt (trace_clock)"""
    return rel.removesuffix(".txt") + f"-{name}.txt"


#: S06's pin tracer (collectors.lab.PinTrace): the set_ftrace_filter patterns of the pin, GUP and attach entry points
PIN_FUNCTIONS = ("pin_user_pages*", "get_user_pages*", "__get_user_pages", "dma_buf_attach",
                 "dma_buf_dynamic_attach", "dma_buf_pin", "memfd_pin_folios")
NOUVEAU_PIN_FUNCTIONS = (*PIN_FUNCTIONS, "nouveau_bo_pin", "nouveau_bo_pin_locked", "nouveau_gem_prime_pin")

#: allgpu (PLAN A3): S06 on an Intel host moves the lent i915 BO twice, each move a shrink and a reclaim in a phase of
#: its own (collectors/memory.py s06_i915)
I915_MOVES = ("shrink-1", "shrink-2")
#: what each move writes to i915_gem_drop_caches: DROP_IDLE | DROP_ACTIVE | DROP_SHRINK_ALL (Linux v7.3.7
#: drivers/gpu/drm/i915/i915_debugfs.c:562-571). The first two wait for the GT to idle (:602-612); the third shrinks
#: bound and unbound objects under a runtime-PM wakeref (:649-650, gem/i915_gem_shrinker.c i915_gem_shrink_all())
I915_DROP = "0x68"
NOUVEAU_MOVES = ("swapout-1", "swapout-2")
TT_SHRINK = "/sys/kernel/debug/ttm/tt_shrink"
#: the transient scope lend-probe runs in on an Intel host, so that a reclaim of its cgroup reaches the lender's memory,
#: the BO's shmem pages among it, and nothing else
LENDER_UNIT = "lend-qa-lender.scope"
LENDER_SCOPE = ["systemd-run", "--scope", "--quiet", f"--unit={LENDER_UNIT}", "--property=MemoryAccounting=yes"]
CGROUP = "/sys/fs/cgroup"
#: how collect writes one value into a kernel file: `sh -c WRITE sh <value> <path>`
WRITE = 'echo "$1" > "$2"'
#: allgpu (review 2 F1): how often S06 asks the lender unit's memory.reclaim in one move at most, how long it waits
#: after each ask, and over how many memory.stat reads without shmem its swap-cached bytes must stay the same to count as
#: settled (drained). A page that a reclaim wrote to swap is freed only by a later pass once its write completed, and
#: memory.reclaim waits for no write (Linux v7.3.7 mm/vmscan.c user_proactive_reclaim()), so one ask may leave pages
#: in the swap cache or answer EAGAIN
RECLAIM_ATTEMPTS, RECLAIM_WAIT, RECLAIM_SETTLED = 100, 0.01, 20
#: what a reclaim ask may fail with: EAGAIN (glibc's strerror), as the shell's echo reports a failed write
EAGAIN = "Resource temporarily unavailable"
#: allgpu (review 2 F2): the least that S06's displacement holds per page type while the guest faults the BO in again
DISPLACE_MIN = 16 << 20


def memory_stat(text: str) -> dict[str, int]:
    """allgpu: cgroup v2 memory.stat, one `<key> <bytes>` per line"""
    return {words[0]: int(words[1]) for words in map(str.split, text.splitlines())
            if len(words) == 2 and words[1].isdigit()}


#: allgpu (review 2 F1): the memory.stat keys of the lender unit's swap-backed memory, which S06's reclaim asks for
RECLAIMED = ("anon", "shmem", "swapcached")


def reclaim_request(stat: str) -> str | None:
    """allgpu (PLAN A3): what S06 writes to the lender unit's memory.reclaim on an Intel host: all of its swap-backed
    memory (memory.stat's anon + shmem + swapcached), with swappiness=max so that only that counts (Linux v7.3.7
    mm/vmscan.c user_proactive_reclaim()); None without the three keys. Review 2 F1: swapcached too, since a shmem page
    whose swap write is in flight has left shmem for the swap cache, and the lender's own anonymous pages that it read
    back from swap stay there, so a request without them could be met by those pages alone"""
    values = memory_stat(stat)
    return f"{sum(values[key] for key in RECLAIMED)} swappiness=max" if set(RECLAIMED) <= values.keys() else None


def drained(stats: list[str]) -> bool:
    """allgpu (review 2 F1): a move's memory.stat reads of the lender unit, in order, show its shmem pages out of memory:
    the last has no shmem, and either nothing in the swap cache or the same swap-cached bytes as the RECLAIM_SETTLED reads
    before it, none of which had shmem. The unit's swap cache also holds the lender's own anonymous pages, a few of which
    no ask may free (a model of r9's dom0 kernel kept 4 to 48 KiB there through 99 asks while every BO frame moved); a
    BO page left there keeps its frame, which counted-moves fails"""
    tail = [memory_stat(text) for text in stats[-RECLAIM_SETTLED - 1:]]
    last = tail[-1] if tail else {}
    if last.get("shmem") != 0:
        return False
    return last.get("swapcached") == 0 or len(tail) == RECLAIM_SETTLED + 1 and all(
        read.get("shmem") == 0 and read.get("swapcached") == last.get("swapcached") for read in tail)

#: R6-B3 (qa round 6): S06's page-reference instrument, two kprobe events on /proc/kpageflags' read path
#: (collectors.lab.RefTrace). Reading a page frame's 8-byte entry runs kpageflags_read() (pos: the entry's offset, 8 x
#: the frame), then stable_page_flags() on the frame's struct page, whose _refcount is at offset 52 on x86-64
REF_GROUP = "lend_qa_refs"
REF_PROBES = (f"p:{REF_GROUP}/kpf_read kpageflags_read pos=+0($arg4):u64",
              f"p:{REF_GROUP}/page_ref stable_page_flags page=$arg1:x64 refcount=+52($arg1):s32")
REF_EVENTS = frozenset(probe.split()[0].split("/")[1] for probe in REF_PROBES)
#: R6-B3, R6-R58 (qa round 6): the measurement collect runs in dom0 while RefTrace's events are on, `python3 -c
#: REFS_SCRIPT <during|before> <lender pid> <BO bytes> <kind>:<frame> ...`, one pair per BO page: the frames the lend path
#: resolved (lab.resolved_frames), since /proc/<pid>/pagemap cannot give them: TTM maps every BO VM_PFNMAP | VM_IO and the
#: page walker skips such a VMA. It prints SELF (its pid), then reads a control page's entry three times: a memfd page
#: alone, while a pipe holds a vmsplice'd reference to it, and after the pipe is drained (CONTROL). Then BO (how many of
#: the lender's /dev/dri mappings have the BO's size: one) and a PAGE line per BO page after reading its /proc/kpageflags
#: entry: on PV dom0 a ram frame is a machine frame, so it goes through Xen's M2P (libxenguest's xc_map_m2p) to the dom0
#: pfn kpageflags is indexed by; an iomem frame is identity-mapped. `entry=` is the bytes kpageflags returned: 8 for a pfn
#: in dom0's memmap, 0 past it.
REFS_SCRIPT = r'''import ctypes, ctypes.util, mmap, os, struct, sys

PAGE = 4096
FRAME = (1 << 55) - 1
mode, pid, size = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
given = [(kind, int(frame, 16)) for kind, frame in (a.split(":") for a in sys.argv[4:])]
flags = os.open("/proc/kpageflags", os.O_RDONLY)


class Iovec(ctypes.Structure):
    _fields_ = [("base", ctypes.c_void_p), ("len", ctypes.c_size_t)]


def entry(pagemap, va):
    return struct.unpack("<Q", os.pread(pagemap, 8, va // PAGE * 8))[0]


def measure(pfn):
    return len(os.pread(flags, 8, pfn * 8))


def pfn_of_ram():
    if open("/sys/hypervisor/guest_type").read().strip() != "PV":
        return lambda frame: frame
    xc = ctypes.CDLL(ctypes.util.find_library("xenctrl"))
    xg = ctypes.CDLL(ctypes.util.find_library("xenguest"))
    xc.xc_interface_open.restype = ctypes.c_void_p
    xc.xc_interface_open.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
    xc.xc_maximum_ram_page.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    xg.xc_map_m2p.restype = ctypes.POINTER(ctypes.c_uint64)
    xg.xc_map_m2p.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_void_p]
    xch = xc.xc_interface_open(None, None, 0)
    top = ctypes.c_ulong()
    if not xch or xc.xc_maximum_ram_page(xch, ctypes.byref(top)):
        sys.exit(2)
    table = xg.xc_map_m2p(xch, top.value, mmap.PROT_READ, None)
    if not table:
        sys.exit(2)
    return lambda frame: table[frame] if frame < top.value else FRAME + 1


print(f"SELF pid={os.getpid()}", flush=True)
memfd = os.memfd_create("lend-qa-refs")
os.ftruncate(memfd, PAGE)
page = mmap.mmap(memfd, PAGE)
page[0] = 1
va = ctypes.addressof(ctypes.c_char.from_buffer(page))
control = entry(os.open("/proc/self/pagemap", os.O_RDONLY), va) & FRAME
r, w = os.pipe()
measure(control)
spliced = ctypes.CDLL(None, use_errno=True).vmsplice(w, ctypes.byref(Iovec(va, PAGE)), 1, 0)
measure(control)
os.read(r, PAGE)
measure(control)
print(f"CONTROL pfn={control:#x} spliced={spliced}", flush=True)
maps = [line.split() for line in open(f"/proc/{pid}/maps")]
bo = [[int(x, 16) for x in m[0].split("-")] for m in maps if len(m) == 6 and m[5].startswith("/dev/dri/")]
bo = [lo for lo, hi in bo if hi - lo == size]
print(f"BO mappings={len(bo)} pages={size // PAGE}", flush=True)
if len(bo) != 1 or len(given) != size // PAGE:
    sys.exit(1)
ram_pfn = pfn_of_ram()
for i, (kind, frame) in enumerate(given):
    pfn = ram_pfn(frame) if kind == "ram" else frame
    got = measure(pfn) if pfn <= FRAME else 0
    print(f"PAGE index={i} kind={kind} frame={frame:#x} pfn={pfn:#x} entry={got}", flush=True)
'''

def traced_text(data: CaseData, rel: str) -> str:
    """A tracefs snapshot whose ring buffer kept every event of its phase (T2, diag5; ftrace.complete)"""
    text = data.text(rel)
    ftrace.complete(text, data.text(trace_stats(rel)), trace_stats(rel))
    return text


def lower_generation_reads(obs: list[dict]) -> int:
    """The guest's OBS reads (RAW-FORMAT.md 2.2) that saw a lower generation of a page than one the same thread had
    already read there, in the thread's own order. L3 (diag5): a torn read (`gen=-1`, the page changed while the guest
    read it) holds no generation, so it is neither stale nor the reference for later reads."""
    last: dict[tuple, int] = {}
    lower = 0
    for o in sorted(obs, key=lambda o: (o.get("thread"), o.get("seq"))):
        if o.get("gen") == -1:
            continue
        gen = o.get("gen", -1)
        k = (o.get("thread"), o.get("page"))
        lower += gen < last.get(k, -1)
        last[k] = max(last.get(k, -1), gen)
    return lower


#: GNU find quotes a path in its messages with ASCII quotes in the C locale and with U+2018 and U+2019 in a UTF-8
#: one, such as dom0's on Qubes R4.3 (seen on the bare-metal run of update r6)
FIND_QUOTES = (("'", "'"), ("\u2018", "\u2019"))


def find_missing(dirs) -> set[str]:
    """The line GNU find prints for each of dirs that does not exist, in either quoting"""
    return {f"find: {left}{d}{right}: No such file or directory" for d in dirs for left, right in FIND_QUOTES}


def kv(text: str, sep: str = "=") -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        if sep in line:
            k, v = line.split(sep, 1)
            out[k.strip()] = v.strip()
    return out


def int_any(text) -> int:
    try:
        return text if isinstance(text, int) else int(str(text).strip(), 0)
    except ValueError as exc:
        raise Unparseable(f"not a number: {text!r}") from exc


def xenstore(text: str) -> dict[str, str]:
    return {m["path"]: m["value"] for m in map(XS_LINE.match, text.splitlines()) if m}


def xenstore_window(listing: str, xid: int) -> tuple[int, int] | None:
    """First GFN and frame count of domain xid's lending window in an `xenstore-ls -f` listing: the shm_base and
    shm_size keys libxl writes in the directory of its virtio backend. None when no backend directory of xid has both
    or a value is no number (stock Qubes, a qube without the opt-in). collect's window() and the verifiers share it."""
    found: dict[str, dict[str, str]] = {}
    for path, value in xenstore(listing).items():
        if m := re.fullmatch(rf"(/local/domain/\d+/backend/virtio/{xid}/[^/]+)/shm_(base|size)", path):
            found.setdefault(m.group(1), {})[m.group(2)] = value
    for keys in found.values():
        if len(keys) == 2:
            try:
                return int(keys["base"], 0) >> 12, int(keys["size"], 0) >> 12
            except ValueError:
                return None
    return None


def crashed(dmesg: str, dom: int, pattern: str = CRASH) -> bool:
    return re.search(pattern.format(dom=dom), dmesg) is not None


def helper_ops(usage: str) -> list[str]:
    """A34: the operations an s10-domctl usage offers: the word after the program's name on each of its lines
    (`usage: s10-domctl set-target LENDER TARGET`, and one more line per further operation)"""
    ops = []
    for line in usage.splitlines():
        words = line.split()[1:] if line.split()[:1] == ["usage:"] else line.split()
        if len(words) >= 2 and words[0].rsplit("/", 1)[-1] == SET_TARGET_HELPER:
            ops.append(words[1])
    return ops


def brief(rec: dict | None, keys: tuple[str, ...] = ("_key", "dom", "slot", "op", "mm", "result", "errno", "rc", "unchanged")) -> str:
    """A probe record for a published detail: only fields that are never frame numbers or addresses."""
    return "none" if rec is None else " ".join(f"{k}={rec[k]}" for k in keys if k in rec)


PRIVCMD_PARAMS = "/sys/module/xen_privcmd/parameters"
PRIVCMD_PARAMS_CMD = f"grep -H . {PRIVCMD_PARAMS}/*"
PROC_CMDLINE = "cat /proc/cmdline"
#: L1 (diag5): collect's listing of every process in dom0 that holds a lend session (an fd to anon_inode:[privcmd-lend]):
#: one `pid=<pid> unit=<systemd unit>` line per holder, then `HOLDERS <count>`
HOLDERS = ["sh", "-c", 'n=0; for p in /proc/[0-9]*; do ls -l "$p/fd" 2>/dev/null | grep -q "privcmd-lend" || continue; '
                       'n=$((n + 1)); echo "pid=${p#/proc/} unit=$(ps -o unit= -p "${p#/proc/}" | tr -d "[:space:]")"; '
                       'done; echo "HOLDERS $n"']
#: how long before its probe session started a holders listing may have ended: collect starts the probe right after it
HOLDERS_LEAD_NS = 250_000_000
HOLDER = re.compile(r"pid=\d+ unit=\S*")
#: L1 (diag5): the runtime drop-in that makes every instance of a context's window_lender_unit a no-op while a probe
#: session lends a borrower's window (collectors/lab.probe_only; live-diag5's 91-diag-noop.conf)
PROBE_ONLY_DROPIN = "lend-qa-probe-only.conf"
#: r10 (COMPAT H3): and with no system-call filter, which an empty SystemCallFilter= resets: the no-op stand-in is not
#: the frontend, whose own allow-list is not written for it (verify reads the drop-in's name, never its text)
PROBE_ONLY_TEXT = "[Service]\nType=simple\nExecStart=\nExecStart=/usr/bin/sleep infinity\nSystemCallFilter=\n"


def probe_only_path(unit: str) -> tuple[str, str]:
    """The folder and path of the drop-in for window_lender_unit `unit`, an instance name with {xid}"""
    folder = f"/run/systemd/system/{unit.replace('{xid}', '')}.d"
    return folder, f"{folder}/{PROBE_ONLY_DROPIN}"


def privcmd_options(cmdline: str) -> dict[str, list[str]]:
    """The xen_privcmd.* and lockdown= options of a /proc/cmdline, each with its values in order ("" when bare).
    Names read '-' as '_', as Linux's parameq() and modprobe do, so xen-privcmd.unrestricted is xen_privcmd.unrestricted."""
    found: dict[str, list[str]] = {}
    for token in re.findall(r'(?:[^\s"]|"[^"]*")+', cmdline):
        name, _, value = token.replace('"', "").partition("=")
        name = name.replace("-", "_")
        if name.startswith("xen_privcmd.") or name == "lockdown":
            found.setdefault(name, []).append(value)
    return found


def privcmd_params(text: str) -> dict[str, str]:
    """`grep -H . /sys/module/xen_privcmd/parameters/*`: parameter -> value. Linux registers `unrestricted` with
    permission 0, so a stock kernel has no such file; a kernel that exposes it shows it here."""
    params = {}
    for line in text.splitlines():
        m = re.fullmatch(rf"{PRIVCMD_PARAMS}/([^/:]+):(.*)", line)
        if not m:
            raise Unparseable(f"not a {PRIVCMD_PARAMS} line: {line!r}")
        params[m[1]] = m[2]
    return params


def cmdline_qube(cmd: Cmd) -> str | None:
    """The qube whose running kernel a `cmdline` record read (`qvm-run ... <vm> 'cat /proc/cmdline'` in `vm:<vm>`;
    qvm-run starts a halted qube first), or None for any other source"""
    vm = cmd.argv[-2] if len(cmd.argv) > 2 else ""
    return vm if cmd.argv[0] == "qvm-run" and cmd.argv[-1] == PROC_CMDLINE and cmd.where == f"vm:{vm}" else None


def no_added_privcmd_relaxation(data: CaseData, subjects: list[str]) -> tuple[bool, str]:
    """D10 (PLAN.md A23, A24): each subject's privcmd-related kernel options and xen_privcmd's sysfs parameters equal
    those of the stock control qube `stock/`, which runs Qubes' VM kernel (qubes-prefs default-kernel). Every option
    line is /proc/cmdline of a running qube: the stock control's from the qube whose kernel was checked, and no
    subject's from that qube."""
    kernel, default = data.cmd("stock/kernel").out.strip(), data.cmd("stock/default-kernel").out.strip()
    if not kernel or kernel != default:
        return False, f"the stock control runs kernel {kernel!r}, not Qubes' default VM kernel {default!r}"
    stock_vm = data.cmd("stock/kernel").argv[1]   # qvm-prefs <vm> kernel

    def observed(subject: str) -> tuple[dict | None, tuple]:
        cmdline, params = data.cmd(f"{subject}/cmdline"), data.cmd(f"{subject}/privcmd-params")
        options = privcmd_options(cmdline.out) if cmdline.rc == 0 and cmdline.out.strip() else None
        return options, (params.rc, privcmd_params(params.out))

    want_options, want_params = observed("stock")
    if want_options is None:
        return False, "the stock control has no /proc/cmdline"
    if want_params[0] != 0 or not want_params[1]:   # equal failures everywhere would compare equal
        return False, f"the stock control's xen_privcmd parameters were not read (exit {want_params[0]})"
    qube = {s: cmdline_qube(data.cmd(f"{s}/cmdline")) for s in ["stock"] + subjects}
    bad = [f"{s}: cmdline {data.cmd(f'{s}/cmdline').argv} is not /proc/cmdline read in a qube"
           for s, vm in qube.items() if vm is None]
    if qube["stock"] not in (None, stock_vm):
        bad.append(f"stock: /proc/cmdline read in {qube['stock']}, not in {stock_vm}, whose kernel was checked")
    bad += [f"{s}: /proc/cmdline read in the stock control {stock_vm}" for s in subjects if qube[s] == stock_vm]
    for subject in subjects:
        options, params = observed(subject)
        if options != want_options:
            bad.append(f"{subject}: kernel options {options} differ from the stock control's {want_options}")
        if params != want_params:
            bad.append(f"{subject}: xen_privcmd parameters (rc, values) {params} differ from the stock control's {want_params}")
    return not bad, "; ".join(bad) if bad else (f"{len(subjects)} qubes equal the stock control ({kernel}): options "
                                                f"{want_options}, parameters {want_params[1]}")


#: the stock control's dom0 commands (collectors/host.py stock_control); {vm} is the context's stock_vm
STOCK_COMMANDS = {"default-kernel": ("qubes-prefs", "default-kernel"), "kernel": ("qvm-prefs", "{vm}", "kernel"),
                  "start": ("qvm-start", "--skip-if-running", "{vm}"), "shutdown": ("qvm-shutdown", "--wait", "{vm}")}


def stock_record(data: CaseData, name: str) -> Cmd:
    """A record of the stock control (collectors/host.py stock_control) bound to it (D2): its dom0 commands are
    STOCK_COMMANDS for the context's stock_vm and exited 0; its other records (cmdline, privcmd-params) were taken while
    that qube ran, between its start and its shutdown. Which qube those read and how they exited,
    no_added_privcmd_relaxation judges."""
    vm = data.json("context.json").get("stock_vm")
    if not isinstance(vm, str) or not vm:
        raise Unparseable("context.json names no stock_vm")
    c = data.cmd(f"stock/{name}")
    if name in STOCK_COMMANDS:
        want = [a.format(vm=vm) for a in STOCK_COMMANDS[name]]
        if c.argv != want or c.where != "dom0":
            raise Unbound(f"stock/{name}: {c.argv} on {c.where}, not {want} in dom0")
        if c.rc != 0:
            raise Unbound(f"stock/{name}: {c.argv} exit {c.rc}")
        return c
    start, shutdown = stock_record(data, "start"), stock_record(data, "shutdown")
    if not start.t1 <= c.t0 <= c.t1 <= shutdown.t0:
        raise Unbound(f"stock/{name} [{c.t0}, {c.t1}] was not taken while {vm} ran ({start.t1} to {shutdown.t0})")
    return c


class BoundRecords:
    """A case's records as the case binds them (D2), for a shared check that reads records by name, such as
    no_added_privcmd_relaxation: cmd(obs) is the case's binder, which returns the record or raises raw.Unbound"""

    def __init__(self, bind: Callable[[str], Cmd]):
        self.cmd = bind


def records(data: CaseData) -> list[Cmd]:
    """Every command record of the case, in the order they started."""
    names = {str(p.relative_to(data.private)).rsplit(".cmd.json", 1)[0]
             for pattern in ("*.cmd.json", "*.cmd.json.gz") for p in data.private.rglob(pattern)}
    return sorted((data.cmd(n) for n in names), key=lambda c: (c.t0, c.obs))


def used_borrowers(data: CaseData) -> set[str]:
    """F11 (qa round 4): the borrowers the case's own records show, to hold collect's manifest against. A borrower is
    a qube in which lend-guest ran anything but `hcall` (S08's peer, which lends nothing, runs only that). A qube that
    runs lend-guest again after an `xl destroy`, qvm-kill or qvm-shutdown of it is a new incarnation, <qube>@<n>, as
    collect's recreated() names it."""
    incarnation: dict[str, int] = {}
    ended: set[str] = set()
    used: set[str] = set()
    for c in records(data):
        words = " ".join(c.argv).split()
        if c.argv[:2] == ["xl", "destroy"] or c.argv[:1] in (["qvm-kill"], ["qvm-shutdown"]):
            if words[-1] in incarnation:
                ended.add(words[-1])
            continue
        at = next((i for i, w in enumerate(words) if w == "lend-guest" or w.endswith("/lend-guest")), None)
        if not c.where.startswith("vm:") or at is None or words[at + 1:at + 2] == ["hcall"]:
            continue
        vm = c.where[3:]
        if vm not in incarnation or vm in ended:
            incarnation[vm] = incarnation.get(vm, 0) + 1
            ended.discard(vm)
        used.add(vm if incarnation[vm] == 1 else f"{vm}@{incarnation[vm]}")
    return used


def borrower_record(data: CaseData, vm: str, name: str) -> Cmd:
    """borrowers/<vm>/<name> bound to its borrower (D2, qa round 5): run in that qube (an incarnation <qube>@<n> runs in
    <qube>) with exit 0; raw.Unbound otherwise"""
    rec, qube = data.cmd(f"borrowers/{vm}/{name}"), vm.split("@")[0]
    if rec.where != f"vm:{qube}" or rec.rc != 0:
        raise Unbound(f"borrowers/{vm}/{name}: `{' '.join(rec.argv)[:80]}` on {rec.where} exit {rec.rc}, not run in {qube} "
                      "with exit 0")
    return rec


def borrower_checks(rep: Report, data: CaseData, borrower_record: Callable[[CaseData, str, str], Cmd] = borrower_record) -> None:
    """Decision 7: lend-guest runs only in borrowers whose kernel cannot bind virtio_gpu (module_blacklist), so no
    driver claims the window, and the run records each guest kernel's CONFIG_STRICT_DEVMEM and IO_STRICT_DEVMEM.
    The borrowers are the names in collect's manifest (decision 6): every borrower the case used and every recreated
    incarnation needs its own record, and the virtio driver listing must have run (exit 0). The manifest must list
    every borrower and incarnation the case's own records show (F11, qa round 4: used_borrowers). Each record is
    read through borrower_record, which binds it; bound_borrower_checks passes a reader of the records it has already
    bound more tightly, so that no record is bound twice."""

    def borrowers() -> tuple[list[str], list[Outcome]]:
        names = data.json(MANIFEST)
        if not isinstance(names, list) or not names or not all(isinstance(n, str) and n for n in names):
            raise Unparseable(f"{MANIFEST} is not a list of borrower names: {names!r}")
        unrecorded = [n for n in names if not data.exists(f"borrowers/{n}/cmdline.cmd.json")]
        unlisted = sorted(used_borrowers(data) - set(names))
        return ([n for n in names if n not in unrecorded],
                [(False, f"{n}: listed in {MANIFEST}, but collect recorded no borrower facts of it") for n in unrecorded]
                + [(False, f"{n}: the case's records run lend-guest in it, but {MANIFEST} does not list it")
                   for n in unlisted])

    def unbound() -> Outcome:
        vms, results = borrowers()
        for vm in vms:
            listed = {m.replace("-", "_") for tok in BLACKLIST.findall(borrower_record(data, vm, "cmdline").out)
                      for m in tok.split(",")}
            drivers = borrower_record(data, vm, "virtio-drivers").out.split()
            results.append(("virtio_gpu" in listed and "virtio_gpu" not in drivers,
                            f"{vm}: module_blacklist names virtio_gpu: {'virtio_gpu' in listed}; virtio drivers {drivers}"))
        return all_ok(results)

    def devmem() -> Outcome:
        vms, results = borrowers()
        for vm in vms:
            values = {k: v or "not set" for k, v in DEVMEM.findall(borrower_record(data, vm, "devmem-config").out)}
            results.append((set(values) == {"CONFIG_STRICT_DEVMEM", "CONFIG_IO_STRICT_DEVMEM"},
                            f"{vm}: {values or 'nothing recorded'}"))
        return all_ok(results)

    rep.check("borrower-no-virtio-gpu", unbound)
    rep.check("devmem-config-recorded", devmem)


def fail_closed(data: CaseData, sub: str, require_readback: bool) -> tuple[bool, str]:
    """A fault Xen cannot resolve (A9): the guest's last write FAULT on the GFN gets FAULT_DONE FAIL, the borrower
    crashes with a logged reason, no MAP follows, and, where the backing still exists (require_readback), the
    lender's bytes stay intact."""
    lines = probe(data, f"{sub}/probe")
    opened = probelines.first(lines, _key="OPEN", result="ok")
    guest_write = data.cmd(f"{sub}/guest-write")
    words = shlex.split(" ".join(guest_write.argv))
    if not opened or "write" not in words[:-1]:
        return False, f"{sub}: no successful OPEN, or the guest record is not a lend-guest write"
    if probelines.first(probelines.parse(guest_write.out, "WRITE"), result="ok"):
        return False, f"{sub}: the guest's write completed (WRITE result=ok); it must not"
    dom, gfn = opened["dom"], opened["first_gfn"] + int(words[words.index("write") + 1], 0)
    xt = xen(data, f"{sub}/xen-trace.bin")
    trace = xt.records
    # R6-R52 (qa round 6): the GFN's write faults in Xen's order of sending, by request number, not TSC
    faults = sorted((r for r in trace if r.name == "FAULT" and r.fields["gfn"] == gfn and r.fields["access"] == 1),
                    key=lambda r: r.fields["request"])
    if not faults:
        return False, f"{sub}: no write LEND_FAULT for the written GFN"
    fault = faults[-1]
    # R6-R102 (qa round 6): fail_closed binds its own trace to the probe's window (D2: its one LEND_OPEN, and no LEND
    # record of another lease), and pairs the fault with its own completion in a trace that pairs uniquely
    lease = order.opened_lease(xt, f"{sub}/xen-trace.bin", dom, opened["first_gfn"], opened["nr"])
    done = lending.completions(xt, lease, sub).get(fault.fields["request"])
    if done is None or done.fields["reply"] != 2:
        return False, (f"{sub}: the fault's LEND_FAULT_DONE is {'missing' if done is None else done.fields['reply']}, "
                       "not FAIL (2)")
    # R6-R84 (qa round 6): the maps that follow the fault by the window lock's rules, never by the order xentrace wrote
    # its per-CPU buffers in. A revoke chunk over the GFN before the window's teardown (teardown_epoch) took its
    # backing (truncate, slot-del), so no map may follow that chunk; without one (a read-only slot) the guest's check
    # left the GFN its one read-only map, and any other map came after the fault.
    lease, end = fault.lease, teardown_epoch(xt, fault.lease)
    taken = [r.fields["epoch"] for r in trace if r.name == "REVOKE_BEGIN" and r.lease == lease
             and r.fields["first_gfn"] <= gfn < r.fields["first_gfn"] + r.fields["nr"]
             and (end is None or r.fields["epoch"] < end)]
    maps = [r for r in trace if r.name == "MAP" and r.fields["gfn"] == gfn]
    if taken:
        later_maps = [m for m in maps if lending.after_chunk(m, max(taken))]
    else:
        later_maps = ([m for m in maps if m.fields["flags"] & MAP_WRITABLE]
                      + [m for m in maps if not m.fields["flags"] & MAP_WRITABLE][1:])
    if later_maps:
        return False, (f"{sub}: {len(later_maps)} LEND_MAP of the GFN after the fault ("
                       + (f"after revoke epoch {max(taken)}, which took its backing)" if taken else
                          "writable, or beyond the guest check's one read-only map)"))
    if not crashed(data.text(f"{sub}/xl-dmesg.stdout"), dom):
        return False, f"{sub}: xl dmesg has no lending crash line for d{dom}"
    readback = [r for r in lines if r["_key"] == "READBACK"]
    if require_readback and (not readback or any(r.get("bad") != 0 or not r.get("pages") for r in readback)):
        return False, f"{sub}: lender READBACK reports changed bytes, no pages, or is missing"
    return True, f"{sub}: FAULT -> FAIL, d{dom} crashed with a logged reason" + (", bytes intact" if require_readback else "")


def guest_args(c: Cmd, vm: str) -> list[str] | None:
    """lend-guest's arguments in a "guest X" record (RAW-FORMAT.md 4) run in the qube vm: `qvm-run ... <vm>
    '<path>/lend-guest X'` as collect writes it, or `lend-guest X` with the qube in `where` alone (the fixtures' form);
    None when the record is not lend-guest run in vm"""
    if c.where != f"vm:{vm}":
        return None
    if c.argv[:1] == ["qvm-run"]:
        words = shlex.split(c.argv[-1]) if len(c.argv) >= 3 and c.argv[-2] == vm else []
    else:
        words = list(c.argv)
    return words[1:] if words and words[0].rsplit("/", 1)[-1] == "lend-guest" else None


#: what collect runs as root in each borrower for its borrower records (collectors/lab.borrower_facts)
BORROWER_COMMANDS = {"cmdline": "cat /proc/cmdline", "virtio-drivers": "ls -1 /sys/bus/virtio/drivers",
                     "devmem-config": "{ zcat /proc/config.gz 2>/dev/null || cat /boot/config-$(uname -r); } "
                                      "| grep -E '^(# )?CONFIG_(IO_)?STRICT_DEVMEM[= ]'"}
#: the borrower records each borrower check judges
BORROWER_RECORDS = {"borrower-no-virtio-gpu": ("cmdline", "virtio-drivers"), "devmem-config-recorded": ("devmem-config",)}
_SCAN = ("used_borrowers (F11) and the borrower records' time binding read every record only for which qube ran "
         "lend-guest when, and which qube a command destroyed: a record's output and exit status do not change that, and "
         "another record of the case swapped in runs lend-guest in a qube the manifest lists, or nothing")
_OTHER = "the other borrower check's record, read here only by that scan of every record"
#: ABLATION_EXEMPT entries of a case that judges its borrowers with bound_borrower_checks. `[!b]*` is every observation
#: outside borrowers/ and borrowers.json: the two checks read those only through the scan. The records each check judges
#: are bound (bound_borrower_checks) and none of them is exempt.
BORROWER_ABLATION_EXEMPT = {("borrower-no-virtio-gpu", "[!b]*", "*"): _SCAN,
                            ("devmem-config-recorded", "[!b]*", "*"): _SCAN,
                            ("borrower-no-virtio-gpu", "borrowers/*/devmem-config", "*"): _OTHER,
                            ("devmem-config-recorded", "borrowers/*/cmdline", "*"): _OTHER,
                            ("devmem-config-recorded", "borrowers/*/virtio-drivers", "*"): _OTHER}


def bound_borrower_checks(rep: Report, data: CaseData) -> None:
    """borrower_checks, each borrower record a check judges bound first (D2, qa round 5): collect's command for it
    (BORROWER_COMMANDS, as root in the borrower's qube), run in that qube, exit 0, and taken in the domain lend-guest then
    ran in: a record runs lend-guest in the qube after it, and no record destroys, kills or shuts the qube down in
    between. That domain is the incarnation the record's name gives (<qube>@<n>, collect's recreated(); qa round 5): n - 1
    of the qube's domains ended (destroyed, killed or shut down after lend-guest ran in them) before the record was
    taken. A manifest that is no list of names, and a name without records, are left to borrower_checks, which fails
    them by name."""

    def guest_runs() -> tuple[dict[str, list[int]], dict[str, list[int]]]:
        runs: dict[str, list[int]] = {}
        ends: dict[str, list[int]] = {}
        for c in records(data):
            words = " ".join(c.argv).split()
            if c.argv[:2] == ["xl", "destroy"] or c.argv[:1] in (["qvm-kill"], ["qvm-shutdown"]):
                ends.setdefault(words[-1], []).append(c.t0)
                continue
            at = next((i for i, w in enumerate(words) if w == "lend-guest" or w.endswith("/lend-guest")), None)
            if c.where.startswith("vm:") and at is not None and words[at + 1:at + 2] != ["hcall"]:
                runs.setdefault(c.where[3:], []).append(c.t0)
        return runs, ends

    def bind(check_id: str) -> None:
        listed = data.json(MANIFEST)
        if not isinstance(listed, list) or not all(isinstance(n, str) and n for n in listed):
            return
        runs, ends = guest_runs()
        for name in listed:
            vm = name.split("@")[0]
            for kind in BORROWER_RECORDS[check_id]:
                obs = f"borrowers/{name}/{kind}"
                if not data.exists(obs + ".cmd.json"):
                    continue
                c = data.cmd(obs)
                if c.argv != ["qvm-run", "-p", "--no-gui", "-u", "root", vm, BORROWER_COMMANDS[kind]] \
                        or c.where != f"vm:{vm}" or c.rc != 0:
                    raise Unbound(f"{obs}: {c.argv[:6]} on {c.where} exit {c.rc}, not collect's {kind} command as root "
                                  f"in {vm} with exit 0")
                after = [t for t in runs.get(vm, []) if t >= c.t1]
                if not after or any(c.t1 <= t < min(after) for t in ends.get(vm, [])):
                    raise Unbound(f"{obs}: no record runs lend-guest in the domain of {vm} this record was taken in")
                gone = [t for t in ends.get(vm, []) if t < c.t0 and any(r < t for r in runs.get(vm, []))]
                if len(gone) != (int(name.split("@")[1]) - 1 if "@" in name else 0):
                    raise Unbound(f"{obs}: taken after {len(gone)} of {vm}'s domains ended, so not in {name}")

    class Bound:
        def check(self, check_id: str, fn) -> bool:
            return rep.check(check_id, lambda: (bind(check_id), fn())[1])

    def bound(data: CaseData, vm: str, name: str) -> Cmd:
        """a borrower record that bind() has bound: collect's command, in that qube's domain, exit 0"""
        return data.cmd(f"borrowers/{vm}/{name}")

    borrower_checks(Bound(), data, bound)


def holders(text: str) -> list[str]:
    """The holder lines of a HOLDERS listing; Unparseable unless it ends with `HOLDERS <n>` and n counts them"""
    lines = text.splitlines()
    count = re.fullmatch(r"HOLDERS (\d+)", lines[-1]) if lines else None
    found = lines[:-1]
    if count is None or int(count[1]) != len(found) or not all(HOLDER.fullmatch(line) for line in found):
        raise Unparseable(f"not a lend-session holders listing: {text[-160:]!r}")
    return found


def probe_only_check(rep: Report, data: CaseData, sessions: list[str] | Callable[[], list[str]]) -> None:
    """L1 (diag5): the probe was the only lender of each borrower window it opened. Before each of the case's probe
    sessions in dom0, collect listed every holder of a lend session (`<session>-holders`: HOLDERS in dom0, exit 0,
    ended at most HOLDERS_LEAD_NS before the session started) and stopped if there was any; another holder, such as a
    borrower's own xen-vhost-frontend, would answer the window's faults instead of the probe (its OPEN gets EEXIST).
    A callable `sessions` is called inside the check, for a list that depends on what the case reads (S10, A32)."""

    def judge() -> Outcome:
        results = []
        for session in sessions() if callable(sessions) else sessions:
            listing, started = data.cmd(f"{session}-holders"), data.clock(session)[0]
            if listing.argv != HOLDERS or listing.where != "dom0" or listing.rc != 0 \
                    or not listing.t1 <= started <= listing.t1 + HOLDERS_LEAD_NS:
                raise Unbound(f"{session}-holders: {listing.argv[:2]} on {listing.where} exit {listing.rc}, ended "
                              f"{(started - listing.t1) / 1e6:.1f} ms before {session} started: not collect's listing "
                              f"right before it")
            found = holders(listing.out)
            results.append((not found, f"{session}: {len(found)} other lend-session holders before it {found[:2]}"))
        return all_ok(results)

    rep.check("borrower-window-probe-only", judge)
