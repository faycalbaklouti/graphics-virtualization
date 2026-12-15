"""Parse tracefs `trace` text (RAW-FORMAT.md 3.2).

LINUX_EVENTS is the one field map of the privcmd lending tracepoints, as the privcmd lane defines
them (branch lending, commit 6ced75c76b17: include/trace/events/xen_privcmd.h, system xen_privcmd);
`./check contract` compares it with that tree.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from .raw import Unbound, Unparseable

LINUX_EVENTS = {
    "privcmd_lend_window": ("window", "dom", "server", "first_gfn", "nr"),
    "privcmd_lend_fault": ("window", "dom", "gfn", "access", "vcpu", "request"),
    "privcmd_lend_resolve": ("window", "gen", "gfn", "access", "kind", "frame", "rc", "reason"),
    "privcmd_lend_reply": ("window", "vcpu", "request", "reply"),
    "privcmd_lend_invalidate_start": ("window", "gen", "first_gfn", "nr", "blockable", "seq", "event"),
    "privcmd_lend_revoke": ("window", "first_gfn", "nr", "epoch", "rc"),
    "privcmd_lend_invalidate_end": ("window", "gen", "ret"),
}
START, END, REVOKE = "privcmd_lend_invalidate_start", "privcmd_lend_invalidate_end", "privcmd_lend_revoke"
RESOLVE = "privcmd_lend_resolve"
FAULT = "privcmd_lend_fault"
MMU_NOTIFY_UNMAP, MMU_NOTIFY_RELEASE = 0, 5   # include/linux/mmu_notifier.h, enum mmu_notifier_event
SALTED_FIELDS = frozenset({"gfn", "first_gfn", "frame"})
CROSS_CPU_CLOCKS = frozenset({"global", "mono", "mono_raw", "boot"})

LINE = re.compile(r"^\s*(?P<task>.*?)-(?P<pid>\d+)\s+(?:\(\s*(?P<tgid>[\d-]+)\)\s+)?\[(?P<cpu>\d+)\]\s+"
                  r"(?:(?P<flags>\S+)\s+)?(?P<sec>\d+)\.(?P<frac>\d+):\s+(?P<rest>.*)$")
EVENT = re.compile(r"^(?P<name>\w+):\s*(?P<body>.*)$")
SYMBOL_SUFFIX = r"(?:\+0x[0-9a-f]+/0x[0-9a-f]+)?(?: \[\w+\])?"   # the sym-offset option's offset and module
CALL = re.compile(rf"^(?P<func>[\w.$]+){SYMBOL_SUFFIX}\s+<-(?P<caller>[\w.$]+){SYMBOL_SUFFIX}$")
PAIR = re.compile(r"(\w+)=(\S+)")
LOST = re.compile(r"^CPU:\d+ \[LOST \d+ EVENTS\]")
#: allgpu: i915's event for each batch that execbuffer2 submits, and its body as tracefs prints it (Linux v7.3.7
#: drivers/gpu/drm/i915/i915_trace.h:266-291; traced only in eb_submit(), gem/i915_gem_execbuffer.c:2418-2437), and a
#: trace_marker line
I915_EVENT = "i915_request_queue"
I915_REQUEST = re.compile(r"dev=\d+, engine=(\d+):\d+, ctx=\d+, seqno=\d+, flags=0x[0-9a-f]+")
AMDGPU_EVENT = "amdgpu_cs_ioctl"
AMDGPU_SUBMISSION = re.compile(r"timeline=[^,]+, fence=\d+:\d+, ring_name=[^,]+, num_ibs=(\d+)")
MARK = re.compile(r"tracing_mark_write: (.*)")


def _value(text: str) -> int | str:
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if re.fullmatch(r"0x[0-9a-fA-F]+", text):
        return int(text, 16)
    return {"true": 1, "false": 0}.get(text, text)


@dataclass
class TraceEvent:
    line: int
    task: str
    pid: int
    cpu: int
    ns: int
    name: str
    fields: dict[str, int | str]


@dataclass
class Callback:
    start: TraceEvent
    end: TraceEvent | None
    revokes: list[TraceEvent] = field(default_factory=list)

    @property
    def ns(self) -> int | None:
        return None if self.end is None else self.end.ns - self.start.ns


def _lines(text: str):
    for n, raw in enumerate(text.splitlines(), 1):
        if raw.startswith("#") or not raw.strip():
            continue
        if LOST.match(raw):
            raise Unparseable(f"trace line {n}: the ring buffer lost events: {raw.strip()}")
        m = LINE.match(raw)
        if m:
            ns = int(m["sec"]) * 1_000_000_000 + int(m["frac"].ljust(9, "0")[:9])
            yield n, m, ns
        elif not raw.startswith(" => "):
            raise Unparseable(f"trace line {n}: {raw!r}")


def events(text: str) -> list[TraceEvent]:
    out = []
    for n, m, ns in _lines(text):
        em = EVENT.match(m["rest"])
        if not em or not em["name"].startswith("privcmd_lend_"):
            continue
        wanted = LINUX_EVENTS.get(em["name"])
        if wanted is None:
            raise Unparseable(f"trace line {n}: unknown privcmd lending event {em['name']}")
        fields: dict[str, int | str] = {k: _value(v) for k, v in PAIR.findall(em["body"])}
        bare = [w for w in em["body"].split() if "=" not in w]
        if em["name"] == "privcmd_lend_window" and bare:
            fields["state"] = bare[-1]
        missing = [f for f in wanted if f not in fields]
        if missing:
            raise Unparseable(f"trace line {n}: {em['name']} lacks {','.join(missing)}")
        out.append(TraceEvent(n, m["task"].strip(), int(m["pid"]), int(m["cpu"]), ns, em["name"], fields))
    return out


def as_printed(ns: int) -> int:
    """allgpu: a time in ns as tracefs prints an event's on a clock that counts ns: rounded to the nearest microsecond
    (Linux v7.3.7 kernel/trace/trace_output.c:647-651, ns2usecs() at kernel/trace/trace.c:370-375), back in ns"""
    return (ns + 500) // 1000 * 1000


def i915_requests(text: str) -> tuple[list[tuple[int, str]], list[tuple[int, int | None, int]]]:
    """allgpu: a tracefs snapshot's trace_marker lines as (ns, text), and its I915_EVENT events as (ns, tgid, engine
    class); the tgid is None where tracefs' record-tgid option could name no process (`(-------)`)"""
    marks, requests = [], []
    for n, m, ns in _lines(text):
        if mark := MARK.fullmatch(m["rest"]):
            marks.append((ns, mark[1].strip()))
        elif m["rest"].startswith(f"{I915_EVENT}:"):
            body = I915_REQUEST.fullmatch(m["rest"].removeprefix(f"{I915_EVENT}:").strip())
            if body is None:
                raise Unparseable(f"trace line {n}: {I915_EVENT} without i915's fields: {m['rest']!r}")
            tgid = m["tgid"]
            requests.append((ns, int(tgid) if tgid and tgid.isdigit() else None, int(body[1])))
    return marks, requests


def amdgpu_submissions(text: str) -> tuple[list[tuple[int, str]], list[tuple[int, int | None, int]]]:
    marks, subs = [], []
    for n, m, ns in _lines(text):
        if mark := MARK.fullmatch(m["rest"]):
            marks.append((ns, mark[1].strip()))
        elif m["rest"].startswith(f"{AMDGPU_EVENT}:"):
            body = AMDGPU_SUBMISSION.fullmatch(m["rest"].removeprefix(f"{AMDGPU_EVENT}:").strip())
            if body is None:
                raise Unparseable(f"trace line {n}: {AMDGPU_EVENT} without amdgpu fields: {m['rest']!r}")
            tgid = m["tgid"]
            subs.append((ns, int(tgid) if tgid and tgid.isdigit() else None, int(body[1])))
    return marks, subs


def probe_events(text: str, names: frozenset[str]) -> list[TraceEvent]:
    """Events of the named kprobe events (R6-B3, qa round 6): `<name>: (<symbol>+<off>/<size>) <field>=<value> ...`; a
    field the probe could not read is the text `(fault)`"""
    out = []
    for n, m, ns in _lines(text):
        em = EVENT.match(m["rest"])
        if em and em["name"] in names:
            out.append(TraceEvent(n, m["task"].strip(), int(m["pid"]), int(m["cpu"]), ns, em["name"],
                                  {k: _value(v) for k, v in PAIR.findall(em["body"])}))
    return out


def window_doms(evs: list[TraceEvent]) -> dict[int, int]:
    """Kernel window id -> borrower domid, from the privcmd_lend_window ... open events."""
    return {e.fields["window"]: e.fields["dom"] for e in evs
            if e.name == "privcmd_lend_window" and e.fields.get("state") == "open"}


def window_lenders(evs: list[TraceEvent]) -> dict[int, int]:
    """Kernel window id -> pid of the lender's task: the one that traced its privcmd_lend_window ... open (lend_create)."""
    return {e.fields["window"]: e.pid for e in evs
            if e.name == "privcmd_lend_window" and e.fields.get("state") == "open"}


def selected_clock(text: str) -> str | None:
    m = re.search(r"\[(\w+)\]", text)
    return m.group(1) if m else None


def upgrade_revokes(evs: list[TraceEvent]) -> set[int]:
    """Lines of the revokes privcmd's fault path issues before it lends a read-only frame writable (lend_install):
    one frame, outside any invalidate callback of its pid, paired by (window, gen, gfn) with the next write resolve of
    that window and GFN, which must carry the slot generation of the read-only frame it replaces. Events in between
    do not matter: a hardirq fault claim on the worker's CPU is stamped with the worker's pid."""
    inside: set[int] = set()
    read_gen: dict[tuple[int, int], int] = {}
    pending: dict[tuple[int, int], TraceEvent] = {}
    found: set[int] = set()
    for e in evs:
        if e.name == START:
            inside.add(e.pid)
        elif e.name == END:
            inside.discard(e.pid)
        elif e.name == REVOKE and e.pid not in inside and e.fields["nr"] == 1:
            pending[(e.fields["window"], e.fields["first_gfn"])] = e
        elif e.name == RESOLVE:
            key = (e.fields["window"], e.fields["gfn"])
            rv = pending.pop(key, None) if e.fields["access"] == "write" else None
            if rv is not None and e.fields["gen"] == read_gen.get(key):
                found.add(rv.line)
            if e.fields["rc"] == 0 and e.fields["access"] == "read":
                read_gen[key] = e.fields["gen"]
    return found


def resident_at_start(evs: list[TraceEvent]) -> dict[int, set[int]]:
    """GFNs of each window that are lent (resolved with rc 0, not revoked since) when each callback starts, keyed
    by the callback's invalidate_start line."""
    resident: dict[int, set[int]] = defaultdict(set)
    at: dict[int, set[int]] = {}
    for e in evs:
        window = e.fields["window"]
        if e.name == START:
            at[e.line] = set(resident[window])
        elif e.name == RESOLVE and e.fields["rc"] == 0:
            resident[window].add(e.fields["gfn"])
        elif e.name == REVOKE and e.fields["rc"] == 0:
            resident[window] -= set(range(e.fields["first_gfn"], e.fields["first_gfn"] + e.fields["nr"]))
    return at


def callbacks(evs: list[TraceEvent]) -> tuple[list[Callback], list[str]]:
    """Pair each invalidate_start with the same pid's next invalidate_end of the same window and slot generation; the
    revokes in between belong to it. R6-B5 (qa round 6): an invalidate_end of another window or generation leaves the
    callback open, and a revoke in it of another window, or outside its GFN range, is a problem.

    Outside a callback a revoke is an install-path upgrade (upgrade_revokes) or a slot kill: lend_slot_kill() revokes
    a slot for a slot DELETE, which privcmd takes only from the lender's mm, and at the lending fd's last close, both
    in the lender's task, the one that traced the window's open (lend_create)."""
    open_by_pid: dict[int, Callback] = {}
    done, problems = [], []
    upgrades = upgrade_revokes(evs)
    lenders = window_lenders(evs)
    for e in evs:
        cb = open_by_pid.get(e.pid)
        if e.name == START:
            if cb:
                problems.append(f"line {e.line}: pid {e.pid} starts a callback inside the one of line {cb.start.line}")
            open_by_pid[e.pid] = Callback(e, None)
        elif e.name == REVOKE:
            if cb:
                cb.revokes.append(e)
                s, r = cb.start.fields, e.fields
                inside = r["window"] == s["window"] and \
                    s["first_gfn"] <= r["first_gfn"] <= r["first_gfn"] + r["nr"] <= s["first_gfn"] + s["nr"]
                if not inside:
                    problems.append(f"line {e.line}: revoke of window {r['window']} outside the window and GFN range of "
                                    f"the callback of line {cb.start.line}")
            elif e.line not in upgrades and lenders.get(e.fields["window"]) != e.pid:
                problems.append(f"line {e.line}: revoke of epoch {e.fields['epoch']} outside a callback of pid {e.pid}, "
                                "neither an install-path upgrade nor a slot kill by the window's lender")
        elif e.name == END:
            if cb and (e.fields["window"], e.fields["gen"]) == (cb.start.fields["window"], cb.start.fields["gen"]):
                cb.end = e
                done.append(open_by_pid.pop(e.pid))
            elif cb:
                problems.append(f"line {e.line}: invalidate_end of window {e.fields['window']} generation {e.fields['gen']} "
                                f"inside the callback of line {cb.start.line}, of window {cb.start.fields['window']} "
                                f"generation {cb.start.fields['gen']}")
            else:
                problems.append(f"line {e.line}: invalidate_end without invalidate_start on pid {e.pid}")
    for cb in open_by_pid.values():
        problems.append(f"line {cb.start.line}: invalidate_start on pid {cb.start.pid} never ends")
        done.append(cb)
    return sorted(done, key=lambda c: c.start.line), problems


@dataclass
class Call:
    line: int
    pid: int
    task: str
    func: str
    stack: list[str] = field(default_factory=list)


def function_calls(text: str) -> list[Call]:
    """Function-tracer calls with the `<stack trace>` frames that func_stack_trace prints after them."""
    calls: list[Call] = []
    last_by_pid: dict[int, Call] = {}
    current: Call | None = None
    for n, raw in enumerate(text.splitlines(), 1):
        if raw.startswith(" => "):
            if current is None:
                raise Unparseable(f"trace line {n}: stack frame without a call")
            current.stack.append(raw[4:].strip())
            continue
        if raw.startswith("#") or not raw.strip():
            continue
        m = LINE.match(raw)
        if not m:
            raise Unparseable(f"trace line {n}: {raw!r}")
        pid = int(m["pid"])
        if m["rest"].strip() == "<stack trace>":
            current = last_by_pid.get(pid)
            if current is None:
                raise Unparseable(f"trace line {n}: stack trace without a call on pid {pid}")
            continue
        current = None
        cm = CALL.match(m["rest"].strip())
        if cm:
            call = Call(n, pid, m["task"].strip(), cm["func"], [])
            calls.append(call)
            last_by_pid[pid] = call
    return calls


def opened_window(evs: list[TraceEvent], where: str, dom: int, first_gfn: int, nr: int) -> int:
    """D2 (qa round 5): the kernel id of the one lending window a sub-run's tracefs trace opened, which binds the trace
    to the sub-run: exactly one `privcmd_lend_window ... open`, for the borrower XID and range the sub-run's lender
    opened (its probe's OPEN line), and every privcmd_lend event of that window. Unbound otherwise: an empty trace, one
    started after the open, or another sub-run's."""
    opens = [e for e in evs if e.name == "privcmd_lend_window" and e.fields.get("state") == "open"]
    if len(opens) != 1:
        raise Unbound(f"{where}: {len(opens)} privcmd_lend_window open events, not the one of this sub-run's window")
    o = opens[0].fields
    if (o["dom"], o["first_gfn"], o["nr"]) != (dom, first_gfn, nr):
        raise Unbound(f"{where}: window {o['window']} opened for d{o['dom']}, {o['nr']} frames at {o['first_gfn']:#x}; "
                      f"the sub-run opened d{dom}, {nr} frames at {first_gfn:#x}")
    continued_window(evs, where, o["window"])
    return o["window"]


def continued_window(evs: list[TraceEvent], where: str, window: int) -> None:
    """D2 (qa round 5): a tracefs snapshot of the window: privcmd_lend events, every one of that window"""
    other = sorted({e.fields["window"] for e in evs} - {window})
    if not evs or other:
        raise Unbound(f"{where}: {len(evs)} privcmd_lend events, of windows {other[:3]} besides window {window}")


def ends_before(first: list[TraceEvent], then: list[TraceEvent], where: str) -> None:
    """D2 (qa round 5): two tracefs snapshots of one kernel and trace clock, in the order collect took them (collect
    clears the buffer as each phase starts): every event of the earlier precedes every event of the later one"""
    if not first or not then or max(e.ns for e in first) >= min(e.ns for e in then):
        raise Unbound(f"{where}: the two traces do not follow one another in trace-clock time as collect took them")


#: the fields of the kernel's per_cpu/cpu<N>/stats (kernel/trace/trace.c, tracing_stats_read), times as printed for a
#: trace clock that counts nanoseconds (`global`, which collect selects)
STATS_FIELDS = ("entries", "overrun", "commit overrun", "bytes", "oldest event ts", "now ts", "dropped events",
                "read events")
STATS_TIME = re.compile(r"(\d+)\.(\d{6})")
#: the header line of every tracefs `trace` read: the events its ring buffer holds, those written, and online CPUs
ENTRIES_HEADER = re.compile(r"^# entries-in-buffer/entries-written: (\d+)/(\d+)\s+#P:(\d+)\s*$", re.M)


def cpu_stats(text: str) -> dict[int, dict[str, int]]:
    """T2 (diag5): each CPU's ring-buffer statistics in a `*-stats.txt` file (RAW-FORMAT.md 3.2), the kernel's
    per_cpu/cpu<N>/stats after a line `cpu<N>`; times in microseconds of the trace clock"""
    out: dict[int, dict[str, int]] = {}
    cpu = None
    for n, raw in enumerate(text.splitlines(), 1):
        head = re.fullmatch(r"cpu(\d+)", raw.strip())
        if head:
            cpu = int(head[1])
            out[cpu] = {}
            continue
        key, sep, value = (part.strip() for part in raw.partition(":"))
        time = STATS_TIME.fullmatch(value)
        if cpu is None or not sep or key not in STATS_FIELDS or not (time if key.endswith(" ts") else value.isdigit()):
            raise Unparseable(f"stats line {n} is no per-CPU ring-buffer statistic: {raw!r}")
        out[cpu][key] = int(time[1]) * 1_000_000 + int(time[2]) if key.endswith(" ts") else int(value)
    lacking = [cpu for cpu, fields in out.items() if not {"entries", "overrun", "oldest event ts", "now ts"} <= set(fields)]
    if not out or lacking:
        raise Unparseable(f"ring-buffer statistics of no CPU, or without entries, overrun and event times on CPUs {lacking}")
    return out


def complete(text: str, stats_text: str, where: str) -> None:
    """T2 (diag5): a tracefs snapshot holds every event of its phase. Its ring-buffer statistics, read right after it
    with tracing off, are bound to it (D2): the CPUs' `entries` add up to the events the snapshot's own header says its
    ring buffer holds, each CPU that traced an event held one at least as old as the snapshot's first there (the
    kernel's `oldest event ts` is its oldest buffer page's first event), and every CPU's clock was read after the
    snapshot's last event. A CPU whose ring buffer overwrote events (`overrun` above 0) means the snapshot lost them.
    An empty file is no read of the ring buffer, so it binds no count; the checks that read it judge it as holding no
    event (W2, W3)."""
    stats = cpu_stats(stats_text)
    header = ENTRIES_HEADER.search(text)
    if header is None and text.strip():
        raise Unparseable(f"{where}: its trace has no `# entries-in-buffer/entries-written` header line")
    first: dict[int, int] = {}
    last = None
    for _, m, ns in _lines(text):
        first.setdefault(int(m["cpu"]), ns // 1000)
        last = ns // 1000 if last is None else max(last, ns // 1000)
    held = sum(s["entries"] for s in stats.values())
    if header is not None:
        if held != int(header[1]):
            raise Unbound(f"{where}: not the statistics of this trace's ring buffer: they count {held} events in it, "
                          f"the trace's header {header[1]}")
    late = [cpu for cpu, us in sorted(first.items()) if cpu not in stats or stats[cpu]["oldest event ts"] > us]
    if late or last is not None and any(s["now ts"] < last for s in stats.values()):
        raise Unbound(f"{where}: not the statistics of this trace's ring buffer: CPUs {late} held no event as old as "
                      "the trace's first there, or the statistics were read before its last event")
    lost = {cpu: s["overrun"] for cpu, s in sorted(stats.items()) if s["overrun"] > 0}
    if lost:
        raise Unparseable(f"{where}: the ring buffer overwrote {sum(lost.values())} events (overrun on CPUs "
                          f"{sorted(lost)}): the trace is incomplete")
