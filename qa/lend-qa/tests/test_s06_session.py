"""round 6 (review 5 F1): S06's exact lend-probe session format on an Intel host (lendqa.cases.s06.exact_session) against
a reference parser written from RAW-FORMAT.md 2.1 alone, token by token and without regular expressions, on sessions
changed at random: events reordered, moved, duplicated or dropped, another session's lines interleaved, whitespace,
number spellings, ids, times and streams varied, and values changed in one place or consistently in all. Both must give
every case the same verdict."""
from __future__ import annotations

import random
import sys
import unittest

from lendqa.cases import s06
from lendqa.raw import Event, Unparseable

#: the random sessions: SEEDS for each template list, CASES per seed
SEEDS, CASES = tuple(range(16)), 625
DEC, HEX, SIGNED = "dec", "hex", "signed"


def lender(dom=7, gfn=0x140000, nr=262144, size=262144, addr=0x7F8A17E00000, slot=1, pages=64):
    """the commands and answers of a lender session as collect and lend-probe write them (RAW-FORMAT.md S06), and the
    shape of each: (words of the command, KEY, fields of the answer), a number as (name, kind)"""
    lines = [(f"restrict {dom}", f"RESTRICT dom={dom} result=ok"),
             (f"open {dom} {gfn:#x} {nr}", f"OPEN dom={dom} first_gfn={gfn:#x} nr={nr} result=ok fd=4"),
             (f"bo-i915 b {size}", f"BO name=b bytes={size} domain=system handle=1 fd=5 result=ok"),
             ("mmap b rw", f"MMAP name=b prot=rw addr={addr:#x} len={size} tag=1 result=ok"),
             (f"slot-add {slot} b {gfn:#x} {pages} rw",
              f"SLOT op=add slot={slot} gfn={gfn:#x} nr={pages} prot=rw addr={addr:#x} tag=1 result=ok"),
             ("pattern b", f"PATTERN name=b gen=1 pages={pages} addr={addr:#x} len={size} tag=1 result=ok"),
             ("memfd g 1", "MEMFD name=g pages=1 result=ok"),
             ("mmap g rw", f"MMAP name=g prot=rw addr={addr - 4096:#x} len=4096 tag=2 result=ok"),
             ("gup-control g", "GUP_CONTROL name=g pid=2841 result=ok"),
             ("gpu-batch", "GPU_BATCH handle=1 result=ok"),
             ("readback b", f"READBACK name=b gen=1 pages={pages} bad=0 first_bad=-1 addr={addr:#x} len={size} tag=1")]
    n = lambda name, kind=DEC: (name, kind)   # noqa: E731
    shape = [(["restrict", n("dom")], "RESTRICT", [("dom", n("dom")), ("result", "ok")]),
             (["open", n("dom"), n("gfn", HEX), n("nr")], "OPEN",
              [("dom", n("dom")), ("first_gfn", n("gfn", HEX)), ("nr", n("nr")), ("result", "ok"), ("fd", n("open_fd"))]),
             (["bo-i915", "b", n("bytes")], "BO", [("name", "b"), ("bytes", n("bytes")), ("domain", "system"),
                                                   ("handle", n("handle")), ("fd", n("bo_fd")), ("result", "ok")]),
             (["mmap", "b", "rw"], "MMAP", [("name", "b"), ("prot", "rw"), ("addr", n("addr", HEX)), ("len", n("bytes")),
                                           ("tag", "1"), ("result", "ok")]),
             (["slot-add", n("slot"), "b", n("gfn", HEX), n("pages"), "rw"], "SLOT",
              [("op", "add"), ("slot", n("slot")), ("gfn", n("gfn", HEX)), ("nr", n("pages")), ("prot", "rw"),
               ("addr", n("addr", HEX)), ("tag", "1"), ("result", "ok")]),
             (["pattern", "b"], "PATTERN", [("name", "b"), ("gen", "1"), ("pages", n("pages")), ("addr", n("addr", HEX)),
                                           ("len", n("bytes")), ("tag", "1"), ("result", "ok")]),
             (["memfd", "g", "1"], "MEMFD", [("name", "g"), ("pages", "1"), ("result", "ok")]),
             (["mmap", "g", "rw"], "MMAP", [("name", "g"), ("prot", "rw"), ("addr", n("g_addr", HEX)), ("len", "4096"),
                                           ("tag", "2"), ("result", "ok")]),
             (["gup-control", "g"], "GUP_CONTROL", [("name", "g"), ("pid", n("pid")), ("result", "ok")]),
             (["gpu-batch"], "GPU_BATCH", [("handle", n("batch")), ("result", "ok")]),
             (["readback", "b"], "READBACK", [("name", "b"), ("gen", "1"), ("pages", n("pages")), ("bad", n("bad")),
                                             ("first_bad", n("first_bad", SIGNED)), ("addr", n("addr", HEX)),
                                             ("len", n("bytes")), ("tag", "1")])]
    return lines, shape


def displacement(held=4096, addr=0x7F3B5C000000):
    lines = [(f"hold-i915 {held}", f"HOLD pages={held} held={held} result=ok"),
             (f"memfd m {held}", f"MEMFD name=m pages={held} result=ok"),
             ("mmap m rw", f"MMAP name=m prot=rw addr={addr:#x} len={held * 4096} tag=1 result=ok"),
             ("pattern m", f"PATTERN name=m gen=1 pages={held} addr={addr:#x} len={held * 4096} tag=1 result=ok")]
    h, a, b = ("held", DEC), ("addr", HEX), ("bytes", DEC)
    shape = [(["hold-i915", h], "HOLD", [("pages", h), ("held", h), ("result", "ok")]),
             (["memfd", "m", h], "MEMFD", [("name", "m"), ("pages", h), ("result", "ok")]),
             (["mmap", "m", "rw"], "MMAP", [("name", "m"), ("prot", "rw"), ("addr", a), ("len", b), ("tag", "1"),
                                           ("result", "ok")]),
             (["pattern", "m"], "PATTERN", [("name", "m"), ("gen", "1"), ("pages", h), ("addr", a), ("len", b),
                                           ("tag", "1"), ("result", "ok")])]
    return lines, shape


def events_of(lines, t0=3_402_731_000_000, step=140_000):
    """the session's events: command n as `id=<n> ...`, its answer with ` id=<n>` after the KEY, in time order"""
    out = []
    for n, (command, answer) in enumerate(lines, 1):
        key, rest = answer.split(" ", 1)
        out += [Event(t0 + (2 * n - 2) * step, "in", f"id={n} {command}"),
                Event(t0 + (2 * n - 1) * step, "out", f"{key} id={n} {rest}")]
    return out


def number(text: str, kind: str) -> bool:
    """canonical decimal, 0x and lower-case hex, or decimal and -1, read character by character"""
    digits, hexdigits = "0123456789", "0123456789abcdef"
    if kind == SIGNED and text == "-1":
        return True
    if kind == HEX:
        if not text.startswith("0x"):
            return False
        text, digits = text[2:], hexdigits
    return text == "0" or (text != "" and text[0] in digits[1:] and all(c in digits for c in text))


def reference(events: list, shape: list) -> bool:
    """True when the session is exactly `shape`: in, out, in, out ... and nothing else, each time later than the one
    before (round 7, review 6 F3), command n the words `id=<n>` and its own, its answer KEY `id=<n>` and its fields, every
    token one space from the next, every number in its spelling, each name's number the same text wherever it recurs"""
    if [e.stream for e in events] != ["in", "out"] * len(shape):
        return False
    if any(a.ns >= b.ns for a, b in zip(events, events[1:])):
        return False
    seen: dict[str, str] = {}

    def same(token: str, want) -> bool:
        if isinstance(want, str):
            return token == want
        name, kind = want
        if not number(token, kind):
            return False
        return seen.setdefault(name, token) == token

    for n, (words, key, fields) in enumerate(shape, 1):
        command, answer = events[2 * n - 2].text.split(" "), events[2 * n - 1].text.split(" ")
        if len(command) != len(words) + 1 or command[0] != f"id={n}":
            return False
        if not all(same(token, want) for token, want in zip(command[1:], words)):
            return False
        if len(answer) != len(fields) + 2 or answer[0] != key or answer[1] != f"id={n}":
            return False
        for token, (name, want) in zip(answer[2:], fields):
            if not token.startswith(name + "=") or not same(token[len(name) + 1:], want):
                return False
    return True


def ours(events: list, templates: tuple) -> bool:
    try:
        s06.exact_session(events, templates, "probe")
    except Unparseable:
        return False
    return True


SPACES = ("  ", "\t", "\xa0", "\x1f", "\u2003", " \r", "")
RESPELL = (lambda t: "0" + t, lambda t: "+" + t, lambda t: t.upper(), lambda t: t.replace("0x", "0X"),
           lambda t: t.replace("0x", "0x0"), lambda t: "0x" + t, lambda t: t[2:] if t.startswith("0x") else t + "0",
           lambda t: t.replace("1", "\uff11"), lambda t: "-" + t, lambda t: t + " ")


def changed(rng: random.Random, events: list, other: list, lines: list, make) -> list:
    """events with one to three random changes; `other` is another session to interleave; `make` builds the session of
    other values (a consistent change)"""
    ev = list(events)
    for _ in range(rng.randint(1, 3)):
        kind = rng.randrange(13)
        i, j = rng.randrange(len(ev)), rng.randrange(len(ev))
        e = ev[i]
        if kind == 0:                                   # two events swapped
            ev[i], ev[j] = ev[j], ev[i]
        elif kind == 1:                                 # an event moved
            ev.insert(j, ev.pop(i))
        elif kind == 2:                                 # an event duplicated
            ev.insert(j, e)
        elif kind == 3 and len(ev) > 1:                 # an event dropped
            ev.pop(i)
        elif kind == 4:                                 # another session's lines interleaved
            for o in rng.sample(other, rng.randint(1, 4)):
                ev.insert(rng.randrange(len(ev) + 1), o)
        elif kind == 5:                                 # one space spelled otherwise
            spaces = [k for k, c in enumerate(e.text) if c == " "]
            if spaces:
                k = rng.choice(spaces)
                ev[i] = Event(e.ns, e.stream, e.text[:k] + rng.choice(SPACES) + e.text[k + 1:])
        elif kind == 6:                                 # leading or trailing whitespace
            ev[i] = Event(e.ns, e.stream, rng.choice((" ", "\t", "")) + e.text + rng.choice((" ", "\r", "\n", "")))
        elif kind == 7:                                 # one token spelled otherwise
            tokens = e.text.split(" ")
            k = rng.randrange(len(tokens))
            name, sep, value = tokens[k].rpartition("=")
            tokens[k] = name + sep + rng.choice(RESPELL)(value)
            ev[i] = Event(e.ns, e.stream, " ".join(tokens))
        elif kind == 8:                                 # an id changed
            tokens = e.text.split(" ")
            at = 0 if e.stream == "in" else min(1, len(tokens) - 1)
            tokens[at] = f"id={rng.choice((0, 1, 2, len(lines), len(lines) + 1, rng.randint(1, 99)))}"
            ev[i] = Event(e.ns, e.stream, " ".join(tokens))
        elif kind == 9:                                 # a time changed: earlier, later, or equal to the one before
            ns = rng.choice((e.ns - rng.randint(1, 300_000), e.ns + rng.randint(1, 300_000), ev[i - 1].ns if i else e.ns))
            ev[i] = Event(ns, e.stream, e.text)
        elif kind == 10:                                # a stream changed
            ev[i] = Event(e.ns, rng.choice(("in", "out", "err")), e.text)
        elif kind == 11:                                # one value changed in one place
            tokens = e.text.split(" ")
            k = rng.randrange(len(tokens))
            name, sep, value = tokens[k].rpartition("=")
            if value.isdigit():
                tokens[k] = name + sep + str(int(value) + rng.choice((1, 4096)))
            elif value.startswith("0x"):
                tokens[k] = name + sep + f"{int(value, 16) + rng.choice((1, 4096)):#x}"
            ev[i] = Event(e.ns, e.stream, " ".join(tokens))
        else:                                           # every value of the session other, consistently
            ev = events_of(make(rng), t0=ev[0].ns + rng.randint(-1000, 1000))
    return ev


class SessionFormat(unittest.TestCase):
    def check(self, template_list: tuple, build, other_build, make) -> tuple[int, int]:
        lines, shape = build()
        positive = events_of(lines)
        self.assertTrue(ours(positive, template_list) and reference(positive, shape), "the positive session is refused")
        other = events_of(other_build()[0], t0=positive[0].ns + 70_000)
        accepted = refused = 0
        mismatches = []
        for seed in SEEDS:
            rng = random.Random(seed)
            for case in range(CASES):
                ev = changed(rng, positive, other, lines, make)
                verdict = ours(ev, template_list)
                if verdict != reference(ev, shape):
                    mismatches.append((seed, case, verdict, [(e.ns, e.stream, e.text) for e in ev][:30]))
                accepted += verdict
                refused += not verdict
        self.assertEqual(mismatches[:3], [], f"{len(mismatches)} verdicts differ from the reference parser's")
        self.assertGreater(accepted, len(SEEDS))
        self.assertGreater(refused, accepted)
        return accepted, refused

    def test_s06_lender_session_verdicts_match_a_reference_parser(self):
        accepted, refused = self.check(
            s06.LENDER_SESSION, lender, displacement,
            lambda rng: lender(dom=rng.randint(1, 999), gfn=rng.randrange(1, 1 << 30), nr=rng.randint(1, 1 << 20),
                               size=4096 * rng.randint(1, 512), addr=4096 * rng.randrange(2, 1 << 30),
                               slot=rng.randint(0, 9), pages=rng.randint(1, 512))[0])
        print(f"S06 lender session: {len(SEEDS) * CASES} random cases (seeds {SEEDS[0]}-{SEEDS[-1]}), {accepted} "
              f"accepted, {refused} refused, every verdict the reference parser's", file=sys.stderr)

    def test_s06_displacement_session_verdicts_match_a_reference_parser(self):
        accepted, refused = self.check(
            s06.DISPLACE_SESSION, displacement, lender,
            lambda rng: displacement(held=rng.randint(1, 1 << 16), addr=4096 * rng.randrange(1, 1 << 30))[0])
        print(f"S06 displacement session: {len(SEEDS) * CASES} random cases (seeds {SEEDS[0]}-{SEEDS[-1]}), {accepted} "
              f"accepted, {refused} refused, every verdict the reference parser's", file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
