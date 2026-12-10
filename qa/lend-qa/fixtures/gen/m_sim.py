"""Shared scenario pieces of the memory-lending fixtures (S05-S10), fixture side only.

A part has three clocks that are never compared with each other by a verifier (RAW-FORMAT.md
3.1): collect's CLOCK_MONOTONIC (session and command records), dom0's tracefs `global` clock
and Xen system time (the TSC of xen-trace.bin). The scenario runs on the first and the other
two are fixed offsets of it, so causality is the same in every record.

`Lending` replays one lending window as the privcmd lane's drivers/xen/privcmd-lend.c (165ba925)
and the xen lane's xen/arch/x86/mm/mem_lending.c (e96b07f5) would record it: Xen's `lease`
comes from Xen's global window counter, privcmd's `window` and slot `gen` from the lender
kernel's own counters, and fault requests are numbered per window on both sides.
"""
from __future__ import annotations

import json
import random
from dataclasses import dataclass, field

import gzipped
import m_tracefs as tf
import m_xentrace as xt

PAGE = 4096
US = 1_000
MS = 1_000_000
IRQ_TASK = ("<idle>", 0)     # lend_claim() runs in the event channel's hardirq handler
IRQ_FLAGS = "d.h1."


class Clocks:
    def __init__(self, trace_minus_mono: int, xen_minus_mono: int):
        self.trace_off = trace_minus_mono
        self.xen_off = xen_minus_mono

    def trace(self, mono: int) -> int:
        return mono + self.trace_off

    def xen(self, mono: int) -> int:
        return mono + self.xen_off

    def mono_of_xen(self, xen_ns: int) -> int:
        return xen_ns - self.xen_off


class Frames:
    """Distinct machine frames (dom0 is PV: privcmd lends MFNs of RAM, never pseudo-physical frames)."""

    def __init__(self, rng: random.Random, mfn_range: tuple[int, int]):
        self.rng = rng
        self.mfn_range = mfn_range
        self.used: set[int] = set()

    def new(self) -> int:
        while True:
            mfn = self.rng.randrange(*self.mfn_range)
            if mfn not in self.used:
                self.used.add(mfn)
                return mfn


class Session:
    """A lend-probe session record (RAW-FORMAT.md 1.2)."""

    def __init__(self):
        self.events: list[tuple[int, str, str]] = []

    def send(self, t: int, line: str) -> int:
        self.events.append((t, "in", line))
        return t

    def recv(self, t: int, *lines: str) -> int:
        for line in lines:
            self.events.append((t, "out", line))
            t += 9 * US
        return t

    def exch(self, t: int, line: str, outs: list[str], took: int = 140 * US) -> int:
        self.send(t, line)
        return self.recv(t + took, *outs)

    def write(self, cd, obs: str, argv: list[str], where: str, rc: int | None, t0: int, t1: int, holders: bool = True):
        """The session, after collect's listing of dom0's lend-session holders, which ends 1 ms before a lend-probe
        session in dom0 starts (L1, diag5: lendqa.collectors.lab.window_free); holders=False for a session's marked
        tail (collect.Session.mark), which starts no probe"""
        self.events.sort(key=lambda e: e[0])
        if holders and where == "dom0" and any(a.rsplit("/", 1)[-1] == "lend-probe" for a in argv):
            cd.cmd(f"{obs}-holders", HOLDERS, "dom0", 0, "HOLDERS 0\n", "", t0 - 4 * MS, t0 - MS)
        cd.session(obs, argv, where, rc, self.events, t0, t1)


#: lendqa.common.HOLDERS, collect's listing of every holder of a lend session in dom0 (L1, diag5)
HOLDERS = ["sh", "-c", 'n=0; for p in /proc/[0-9]*; do ls -l "$p/fd" 2>/dev/null | grep -q "privcmd-lend" || continue; '
                       'n=$((n + 1)); echo "pid=${p#/proc/} unit=$(ps -o unit= -p "${p#/proc/}" | tr -d "[:space:]")"; '
                       'done; echo "HOLDERS $n"']


def gz(text: str | bytes) -> bytes:
    return gzipped.compress(text.encode() if isinstance(text, str) else text)


QUBES_CMDLINE = ("root=/dev/mapper/dmroot ro nomodeset console=hvc0 rd_NO_PLYMOUTH rd.plymouth.enable=0 plymouth.enable=0 "
                 "xen_scrub_pages=0 swiotlb=8192 xen_privcmd.unrestricted=1 module_blacklist=virtio_gpu\n")
DEVMEM_GREP = "{ zcat /proc/config.gz 2>/dev/null || cat /boot/config-$(uname -r); } | grep -E '^(# )?CONFIG_(IO_)?STRICT_DEVMEM[= ]'"


def borrower_facts(cd, vm: str, t0: int, name: str | None = None) -> None:
    """Decision 7's records of one borrower incarnation (name: the qube, or <qube>@<n> once recreated), listed in the
    run's manifest borrowers.json: kernel command line, registered virtio drivers (none), /dev/mem options."""
    qvm = lambda command: ["qvm-run", "-p", "--no-gui", "-u", "root", vm, command]
    manifest = cd.private / "borrowers.json"
    listed = json.loads(manifest.read_text()) if manifest.is_file() else []
    cd.file("borrowers.json", json.dumps(listed + [name or vm]) + "\n")
    base = f"borrowers/{name or vm}"
    cd.cmd(f"{base}/cmdline", qvm("cat /proc/cmdline"), f"vm:{vm}", 0, QUBES_CMDLINE, "", t0, t0 + 180 * MS)
    cd.cmd(f"{base}/virtio-drivers", qvm("ls -1 /sys/bus/virtio/drivers"), f"vm:{vm}", 0, "", "",
           t0 + 200 * MS, t0 + 370 * MS)
    cd.cmd(f"{base}/devmem-config", qvm(DEVMEM_GREP), f"vm:{vm}", 0, "CONFIG_STRICT_DEVMEM=y\nCONFIG_IO_STRICT_DEVMEM=y\n", "",
           t0 + 400 * MS, t0 + 590 * MS)


def guest(cd, obs: str, vm: str, args: list[str], t0: int, t1: int, stdout: str, rc: int = 0,
          compress: bool = False):
    """`qvm-run -p -u root <vm> lend-guest ...` (RAW-FORMAT.md 4: "guest X")."""
    cd.cmd(obs, ["lend-guest", *args], f"vm:{vm}", rc, stdout, "", t0, t1, compress=compress)


@dataclass(eq=False)
class Slot:
    sid: int
    gen: int
    gfn: int
    nr: int
    uaddr: int
    writable: bool
    resident: dict = field(default_factory=dict)   # index -> lent writable (privcmd's bitmaps)
    lost: set = field(default_factory=set)
    dead: bool = False


class Lending:
    def __init__(self, x: xt.XenTrace | None, lt: tf.TraceText | None, clk: Clocks, *, dom: int, lease: int,
                 window: int, server: int, first_gfn: int, nr: int, worker=("kworker/u33:2", 412),
                 worker_cpu: int = 5, worker_pcpu: int = 1, irq_cpu: int = 0, seq0: int = 3):
        self.x, self.lt, self.clk = x, lt, clk
        self.dom, self.lease, self.window, self.server = dom, lease, window, server
        self.first_gfn, self.nr = first_gfn, nr
        self.worker, self.worker_cpu, self.worker_pcpu, self.irq_cpu = worker, worker_cpu, worker_pcpu, irq_cpu
        self.epoch = 0            # the window's revoke epoch in Xen
        self.xreq = 0             # fault requests Xen sent for the window
        self.lreq = 0             # fault requests privcmd claimed for the window
        self.leaves: dict[int, int] = {}   # gfn -> machine frame Xen has lent
        self.slots: dict[int, Slot] = {}
        self.seq = seq0           # the slot owner's mm: mmu interval notifier sequence
        self.dead = False         # privcmd's lend->dead
        self.cb = 0
        self.cur_cb = None        # the callback whose revokes are being traced
        self.max_span = xt.LEND_CHUNK   # frames of one XEN_DMOP_lend_revoke that privcmd issues

    def retarget(self, x: xt.XenTrace | None, lt: tf.TraceText | None = None, keep_linux: bool = True):
        """The next phase's Xen trace (collect stops one xentrace before the next phase starts)."""
        self.x = x
        if not keep_linux:
            self.lt = lt

    def xen(self, mono: int) -> int:
        return self.clk.xen(mono)

    def linux(self, t: int, task, cpu: int, text: str, flags: str = ".....", **tags):
        if self.lt is not None:
            return self.lt.event(self.clk.trace(t), task, cpu, text, flags, **tags)
        return None

    # --- window life cycle -------------------------------------------------------------------
    def open(self, t: int, task, cpu: int, pcpu: int) -> int:
        """IOCTL_PRIVCMD_LEND_OPEN: Xen fills the 1 GiB window (LEND_OPEN), then privcmd arms it."""
        fill = 160 * self.nr                      # 262144 p2m_set_entry() calls, 512 per p2m lock
        if self.x is not None:
            self.x.open(pcpu, self.xen(t + 260 * US + fill), self.dom, self.lease, self.first_gfn, self.nr)
        t += 260 * US + fill + 180 * US           # enable the server, bind one event channel per vCPU
        self.linux(t, task, cpu, tf.window(self.window, self.dom, self.server, self.first_gfn, self.nr, True))
        return t + 20 * US

    def add_slot(self, sid: int, gen: int, gfn: int, nr: int, uaddr: int, writable: bool) -> Slot:
        slot = Slot(sid, gen, gfn, nr, uaddr, writable)
        self.slots[sid] = slot
        return slot

    def slot_of(self, gfn: int) -> Slot | None:
        for slot in self.slots.values():
            if slot.gfn <= gfn < slot.gfn + slot.nr:
                return slot
        return None

    def next_seq(self) -> int:
        self.seq += 2
        return self.seq

    # --- faults ------------------------------------------------------------------------------
    def fault(self, t: int, *, gfn: int, vcpu: int, bpcpu: int, write: bool = False, frame: int | None = None,
              iomem: bool = False, resolve_ns: int = 6 * US, rc: int = 0, claimed: bool = True,
              answered: bool = True, done: bool = True) -> tuple[int, int]:
        """A borrower access to an absent or read-only leaf of the window, sent to the lender.

        frame is what lend_resolve() finds; rc a resolve failure (-14 VMA gone or SIGBUS beyond EOF).
        Returns (time the vCPU runs again, Xen's request number)."""
        self.xreq += 1
        xreq = self.xreq
        if self.x is not None:
            self.x.fault(bpcpu, self.xen(t), self.lease, gfn, xt.WRITE if write else xt.READ, vcpu, xreq)
        if not claimed:
            return t, xreq
        self.lreq += 1
        lreq = self.lreq
        tc = t + 7 * US
        self.linux(tc, IRQ_TASK, self.irq_cpu, tf.fault(self.window, self.dom, gfn, write, vcpu, lreq),
                   IRQ_FLAGS, req=lreq)
        if not answered:
            return tc, xreq
        tw = tc + 9 * US
        slot = self.slot_of(gfn)
        value = xt.FAIL
        if self.dead or slot is None or (write and not slot.writable):
            tr = tw + 3 * US                       # lend_fault() fails it before resolving
        else:
            idx = gfn - slot.gfn
            tr = tw + resolve_ns
            if rc == 0 and (slot.dead or idx in slot.lost):
                rc = -2                            # -ENOENT under the slot lock
            if rc == 0 and idx in slot.resident and (not write or slot.resident[idx]):
                value = xt.RETRY                   # lend_install(): a sufficient frame is lent
                tr += 2 * US
            elif rc == 0:
                if idx in slot.resident and write and not slot.resident[idx]:
                    # Xen never replaces a lent frame: revoke the read-only one first
                    tr = self.revoke(tr, self.worker, self.worker_cpu, self.worker_pcpu, slot, idx, idx + 1)
                slot.resident[idx] = write
                flags = (xt.F_WRITABLE if write else 0) | (xt.F_CACHE_WC if iomem else xt.F_CACHE_WB)
                if self.x is not None:
                    self.x.map(self.worker_pcpu, self.xen(tr + 2 * US), self.lease, gfn, frame,
                               xt.MMIO if iomem else xt.RAM, flags, self.epoch, req=xreq)
                self.leaves[gfn] = frame
                tr += 4 * US
                value = xt.RETRY
            self.linux(tr, self.worker, self.worker_cpu,
                       tf.resolve(self.window, slot.gen, gfn, write, iomem, frame if rc != -14 else 0, rc),
                       gfn=gfn, req=lreq)
        self.linux(tr + 2 * US, self.worker, self.worker_cpu, tf.reply(self.window, vcpu, lreq, value), req=lreq)
        t_done = tr + 9 * US
        if done and self.x is not None:
            self.x.fault_done(bpcpu, self.xen(t_done), xreq, value)
        return t_done + 1 * US, xreq

    # --- revocation --------------------------------------------------------------------------
    def chunk(self, t: int, pcpu: int, first_gfn: int, frames: int) -> tuple[int, int]:
        """One Xen revoke chunk of the window; returns (mono time it returned, epoch)."""
        self.epoch += 1
        cleared = sorted(g for g in self.leaves if first_gfn <= g < first_gfn + frames)
        for g in cleared:
            del self.leaves[g]
        end = self.x.chunk(pcpu, self.xen(t), self.lease, self.epoch, first_gfn, frames, cleared)
        return self.clk.mono_of_xen(end), self.epoch

    def revoke(self, t: int, task, cpu: int, pcpu: int, slot: Slot, first: int, last: int,
               gone: bool = False) -> int:
        """lend_revoke(slot, first, last): one XEN_DMOP_lend_revoke per span of resident frames
        (at most 256), each traced as privcmd_lend_revoke after it returned."""
        idxs = sorted(i for i in slot.resident if first <= i < last)
        while idxs:
            start = idxs[0]
            span = [i for i in idxs if i < min(start + self.max_span, last)]
            end = span[-1] + 1
            gfn = slot.gfn + start
            t += 3 * US
            if gone:                               # the borrower is gone: -ESRCH, no epoch
                epoch, rc = 0, -3
                t += 2 * US
                self.dead = True
            else:
                t, epoch = self.chunk(t, pcpu, gfn, end - start)
                rc = 0
            t += 2 * US
            self.linux(t, task, cpu, tf.revoke(self.window, gfn, end - start, epoch, rc), epoch=epoch,
                       cb=self.cur_cb)
            for i in span:
                del slot.resident[i]
            idxs = [i for i in idxs if i >= end]
            t += 1 * US
        return t

    def bounded(self, slot: Slot, first: int, last: int) -> bool:
        idxs = sorted(i for i in slot.resident if first <= i < last)
        return not idxs or idxs[-1] < idxs[0] + xt.LEND_CHUNK

    def callback(self, t: int, task, cpu: int, pcpu: int, slot: Slot, *, start: int, end: int, event: int,
                 blockable: bool = True, would_block: bool = False, seq: int | None = None,
                 extra_ns: int = 0, end_at: int | None = None) -> int:
        """lend_invalidate(): an MMU interval notifier callback for [start, end) of the slot owner's mm; end_at, when
        given, is when it returns instead of extra_ns after its last revoke."""
        self.cb += 1
        cb = self.cb
        slot_end = slot.uaddr + slot.nr * PAGE
        first = (max(start, slot.uaddr) - slot.uaddr) // PAGE
        last = (min(end, slot_end) - slot.uaddr + PAGE - 1) // PAGE
        seq = self.next_seq() if seq is None else seq
        self.linux(t, task, cpu, tf.invalidate_start(self.window, slot.gen, slot.gfn + first, last - first,
                                                     blockable, seq, event), cb=cb, step="start")
        t += 2 * US
        if not blockable and (would_block or not self.bounded(slot, first, last)):
            t += 1 * US
            self.linux(t, task, cpu, tf.invalidate_end(self.window, slot.gen, False), cb=cb, step="end")
            return t
        self.cur_cb = cb
        t = self.revoke(t, task, cpu, pcpu, slot, first, last)
        self.cur_cb = None
        if event in (tf.MMU_NOTIFY_UNMAP, tf.MMU_NOTIFY_RELEASE):
            slot.lost.update(range(first, last))
        if end_at is not None and end_at < t + 2 * US:
            raise ValueError(f"callback {cb} revoked until {t}, after end_at {end_at}")
        t = end_at if end_at is not None else t + extra_ns + 2 * US
        self.linux(t, task, cpu, tf.invalidate_end(self.window, slot.gen, True), cb=cb, step="end")
        return t

    def slot_kill(self, t: int, task, cpu: int, pcpu: int, slot: Slot, gone: bool = False) -> int:
        """lend_slot_kill(): fence the slot and revoke everything it lent (slot delete, fd release)."""
        slot.dead = True
        t = self.revoke(t + 4 * US, task, cpu, pcpu, slot, 0, slot.nr, gone=gone)
        self.slots.pop(slot.sid, None)
        return t + 6 * US

    def teardown(self, t: int, pcpu: int, reason: int, dying: bool = False) -> int:
        """lend_window_teardown(): revoke the whole window chunk by chunk, release it, CLOSE."""
        for first in range(self.first_gfn, self.first_gfn + self.nr, xt.LEND_CHUNK):
            t, _ = self.chunk(t + 150, pcpu, first, xt.LEND_CHUNK)
        t += 410 * US                              # superpage entries replace the leaf tables
        if not dying:
            t += 35 * US                           # domain_pause()/domain_unpause()
        self.x.close(pcpu, self.xen(t), self.lease, reason)
        return t

    def destroy(self, t: int, task, cpu: int, pcpu: int) -> int:
        """lend_destroy() on the last close of the lending fd."""
        self.dead = True
        t += 45 * US                               # disable the IRQs, drain the workers, unbind
        for slot in list(self.slots.values()):
            t = self.slot_kill(t, task, cpu, pcpu, slot)
        t = self.teardown(t + 20 * US, pcpu, xt.CLOSE_UNMAP) + 30 * US   # unmap_io_range LEND
        t += 25 * US                               # destroy_ioreq_server: the window is gone
        self.linux(t, task, cpu, tf.window(self.window, self.dom, self.server, self.first_gfn, self.nr, False))
        return t + 10 * US
