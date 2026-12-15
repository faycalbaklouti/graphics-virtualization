"""tracefs `trace` text as Linux prints it (RAW-FORMAT.md section 3.2), fixture side only.

Second implementation written from Linux kernel/trace/trace.c (s_show, print_event_info,
print_func_help_header_irq, tracing_clock_show) and kernel/trace/trace_output.c
(trace_print_context, trace_print_lat_fmt, trace_print_time, print_fn_trace,
trace_stack_print), with the default trace options: irq-info on, record-tgid off,
sym-offset off. Entries are printed merged by timestamp, as the trace iterator does. The
xen_privcmd event lines follow the TP_printk formats of the privcmd lane's commit 6ced75c76b17
(`include/trace/events/xen_privcmd.h`). It shares no code with lend-qa.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

TRACE_CLOCKS = ["local", "global", "counter", "uptime", "perf", "mono", "mono_raw", "boot", "tai",
                "x86-tsc"]

IRQ_INFO_HEADER = [
    "#                                _-----=> irqs-off/BH-disabled",
    "#                               / _----=> need-resched",
    "#                              | / _---=> hardirq/softirq",
    "#                              || / _--=> preempt-depth",
    "#                              ||| / _-=> migrate-disable",
    "#                              |||| /     delay",
    "#           TASK-PID     CPU#  |||||  TIMESTAMP  FUNCTION",
    "#              | |         |   |||||     |         |",
]

# enum mmu_notifier_event (include/linux/mmu_notifier.h)
MMU_NOTIFY_UNMAP, MMU_NOTIFY_CLEAR, MMU_NOTIFY_RELEASE = 0, 1, 5


def trace_clock_text(selected: str = "global") -> str:
    return " ".join(f"[{c}]" if c == selected else c for c in TRACE_CLOCKS) + "\n"


def _ts(us: int) -> str:
    return f"{us // 1_000_000:5d}.{us % 1_000_000:06d}"


#: an event line of a tracefs `trace` read: `<comm>-<pid> [<cpu>] <flags> <seconds>.<microseconds>: `
EVENT = re.compile(r"-\d+\s+(?:\([^)]+\)\s+)?\[(\d+)\]\s+\S+\s+(\d+)\.(\d{6}): ")
#: its header line, whose numbers are the events the ring buffer holds and those written
ENTRIES = re.compile(r"^(# entries-in-buffer/entries-written: )\d+/\d+(\s+#P:\d+)$", re.M)


def recount(trace: str) -> str:
    """The trace with its header counting the events it holds, as the kernel prints it; for a fixture whose events a
    negative edited (casedir.restat)"""
    n = sum(1 for line in trace.splitlines() if not line.startswith("#") and EVENT.search(line))
    return ENTRIES.sub(lambda m: f"{m[1]}{n}/{n}{m[2]}", trace, count=1)


def stats_text(trace: str, overrun: dict[int, int] | None = None) -> str:
    """Every CPU's per_cpu/cpu<N>/stats as collect saves them with a snapshot (lend-qa RAW-FORMAT.md 3.2: each after a
    line `cpu<N>`), from kernel/trace/trace.c tracing_stats_read for a trace clock that counts nanoseconds: the CPU's
    buffered entries, its overrun, the oldest buffered event's time (0 when the CPU buffered none), and the clock when
    read, here 1 ms after the snapshot's last event. Derived from the snapshot's text."""
    ncpus = int(re.search(r"#P:(\d+)", trace)[1])
    first: dict[int, int] = {}
    count: Counter = Counter()
    last = 0
    for line in trace.splitlines():
        m = EVENT.search(line)
        if m and not line.startswith("#"):
            cpu, us = int(m[1]), int(m[2]) * 1_000_000 + int(m[3])
            first.setdefault(cpu, us)
            count[cpu] += 1
            last = max(last, us)
    return "".join(f"cpu{cpu}\nentries: {count[cpu]}\noverrun: {(overrun or {}).get(cpu, 0)}\ncommit overrun: 0\n"
                   f"bytes: {count[cpu] * 64}\noldest event ts: {_ts(first.get(cpu, 0))}\nnow ts: {_ts(last + 1000)}\n"
                   "dropped events: 0\nread events: 0\n" for cpu in range(ncpus))


@dataclass(eq=False)
class Entry:
    ns: int
    comm: str
    pid: int
    cpu: int
    text: str
    flags: str = "....."
    tags: dict = field(default_factory=dict)

    def render(self) -> str:
        usecs = (self.ns + 500) // 1000            # ns2usecs rounds to the nearest microsecond
        return (f"{self.comm:>16}-{self.pid:<7d} [{self.cpu:03d}] {self.flags} "
                f"{usecs // 1_000_000:5d}.{usecs % 1_000_000:06d}: {self.text}\n")


class TraceText:
    def __init__(self, ncpus: int, tracer: str = "nop"):
        self.ncpus = ncpus
        self.tracer = tracer
        self.entries: list[Entry] = []

    def event(self, ns: int, task: tuple[str, int], cpu: int, text: str, flags: str = ".....",
              **tags) -> Entry:
        entry = Entry(ns, task[0], task[1], cpu, text, flags, tags)
        self.entries.append(entry)
        return entry

    def function(self, ns: int, task: tuple[str, int], cpu: int, frames: list[str], **tags):
        """A function-tracer hit with func_stack_trace: `func <-parent`, then its stack entry."""
        hit = self.event(ns, task, cpu, f"{frames[0]} <-{frames[1]}", **tags)
        stack = self.event(ns + 2_300, task, cpu,
                           "<stack trace>\n" + "\n".join(f" => {f}" for f in ["[FTRACE TRAMPOLINE]", *frames]),
                           **tags)
        return hit, stack

    def render(self, entries: list[Entry] | None = None) -> str:
        entries = sorted(self.entries if entries is None else entries, key=lambda e: e.ns)
        head = [f"# tracer: {self.tracer}", "#",
                f"# entries-in-buffer/entries-written: {len(entries)}/{len(entries)}   #P:{self.ncpus}", "#",
                *IRQ_INFO_HEADER]
        return "\n".join(head) + "\n" + "".join(e.render() for e in entries)


def window(window_, dom, server, first_gfn, nr, open_):
    return (f"privcmd_lend_window: window={window_} dom={dom} server={server} first_gfn={first_gfn:#x} "
            f"nr={nr} {'open' if open_ else 'close'}")


def fault(window_, dom, gfn, write, vcpu, request):
    return (f"privcmd_lend_fault: window={window_} dom={dom} gfn={gfn:#x} "
            f"access={'write' if write else 'read'} vcpu={vcpu} request={request}")


def resolve(window_, gen, gfn, write, iomem, frame, rc, reason="none"):
    return (f"privcmd_lend_resolve: window={window_} gen={gen} gfn={gfn:#x} "
            f"access={'write' if write else 'read'} kind={'iomem' if iomem else 'ram'} frame={frame:#x} rc={rc} "
            f"reason={reason}")


def reply(window_, vcpu, request, value):
    return (f"privcmd_lend_reply: window={window_} vcpu={vcpu} request={request} "
            f"reply={('invalid', 'retry', 'fail')[value]}")


def invalidate_start(window_, gen, first_gfn, nr, blockable, seq, event):
    return (f"privcmd_lend_invalidate_start: window={window_} gen={gen} first_gfn={first_gfn:#x} nr={nr} "
            f"blockable={int(blockable)} seq={seq} event={event}")


def revoke(window_, first_gfn, nr, epoch, rc):
    return f"privcmd_lend_revoke: window={window_} first_gfn={first_gfn:#x} nr={nr} epoch={epoch} rc={rc}"


def invalidate_end(window_, gen, ret):
    return f"privcmd_lend_invalidate_end: window={window_} gen={gen} ret={'true' if ret else 'false'}"
