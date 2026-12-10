"""Compare lend-qa's event tables and the probes' lending UAPI with the xen and privcmd lanes' trees.

Both trees are required, each with a branch `lending` that carries the trace header, the traced payloads and
the UAPI. Anything missing, different or extra fails. Only `--spec-only` compares nothing and reports that.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from lendqa.ftrace import LINUX_EVENTS
from lendqa.xentrace import LEND_EVENTS, TRC_MEM, WORDS

BRANCH = "lending"
XEN_TRACE_H = "xen/include/public/trace.h"
XEN_SOURCES = ("xen/arch", "xen/common")
PRIVCMD_TRACE_H = "include/trace/events/xen_privcmd.h"
PRIVCMD_UAPI_H = "include/uapi/xen/privcmd.h"
PROBE_UAPI = Path(__file__).resolve().parents[1] / "probes/uapi/xen-privcmd-lend.h"
PROBLEMS = ("DIFFERS", "MISSING", "EXTRA")
#: Xen's trace call forms, all scanned: TRACE and TRACE_TIME (xen/include/xen/trace.h at the xen lane's head) and
#: TRACE_0D..TRACE_6D (before Xen 4.19); trace() and trace_time() take the payload as a buffer.
TRACE_FORMS = "TRACE_TIME|TRACE_[0-6]D|TRACE|trace_time|trace"
#: the forms whose record carries a timestamp and whose payload words are the call's arguments
TIMED_WORDS = re.compile(r"TRACE_TIME|TRACE_[0-6]D")
#: Linux trace-event macros (include/linux/tracepoint.h, include/trace/define_trace.h): events with their own
#: TP_printk, a class, events of a class; not TRACE_EVENT_FLAGS or TRACE_EVENT_PERF_PERM, which only annotate one
EVENT_MACROS = ("TRACE_EVENT|TRACE_EVENT_CONDITION|TRACE_EVENT_FN|TRACE_EVENT_FN_COND|DECLARE_EVENT_CLASS|"
                "DEFINE_EVENT|DEFINE_EVENT_CONDITION|DEFINE_EVENT_FN|DEFINE_EVENT_PRINT")
LITERALS = re.compile(r'(?:\s*"(?:[^"\\]|\\.)*")+\s*')


def git(tree: str, *args: str) -> str | None:
    proc = subprocess.run(["git", "-C", tree, *args], capture_output=True, text=True)
    return proc.stdout if proc.returncode == 0 else None


def head(tree: str) -> str | None:
    out = git(tree, "rev-parse", "--verify", "--quiet", f"{BRANCH}^{{commit}}")
    return out.strip() if out else None


def show(tree: str, path: str) -> str | None:
    return git(tree, "show", f"{BRANCH}:{path}")


def mask(text: str, literals: bool) -> str:
    """text with each comment blanked, and with literals=True each string or character literal's contents too;
    lengths and newlines stay, so offsets into the result are offsets into text."""
    out, i, n = list(text), 0, len(text)
    while i < n:
        if text.startswith(("/*", "//"), i):
            end = text.find("*/", i + 2) + 2 if text.startswith("/*", i) else text.find("\n", i)
            end = n if end < 2 or end > n else end
            out[i:end] = [c if c == "\n" else " " for c in text[i:end]]
        elif text[i] in "\"'":
            end = i + 1
            while end < n and text[end] != text[i]:
                end += 2 if text[end] == "\\" else 1
            if literals:
                out[i + 1:end] = [c if c == "\n" else " " for c in text[i + 1:end]]
            end += 1
        else:
            end = i + 1
        i = end
    return "".join(out[:n])


def call_args(text: str, names: str) -> list[tuple[str, list[str] | None]]:
    """(name, top-level arguments) of each call of a macro or function whose whole name matches `names`, in order.
    Comments are dropped; string and character literals never open, close or split a call. None: no closing parenthesis."""
    code, bare, out = mask(text, True), mask(text, False), []
    for m in re.finditer(rf"\b({names})\s*\(", code):
        args, depth, start = None, 0, m.end()
        for i in range(m.end() - 1, len(code)):
            depth += (code[i] == "(") - (code[i] == ")")
            if code[i] == "," and depth == 1 or depth == 0:
                args = (args or []) + [bare[start:i].strip()]
                start = i + 1
            if depth == 0:
                break
        out.append((m.group(1), args if depth == 0 else None))
    return out


def printk(args: list[str] | None) -> str | None:
    """The TP_printk format among a trace-event macro's arguments, its adjacent string literals joined; None when it
    has none or the format is not literals alone."""
    for arg in args or []:
        inner = call_args(arg, "TP_printk")
        if arg.startswith("TP_printk") and inner and inner[0][1] and LITERALS.fullmatch(inner[0][1][0]):
            return "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', inner[0][1][0]))
    return None


def printk_formats(text: str) -> dict[str, str | None]:
    """Trace event -> its TP_printk format. A DEFINE_EVENT (but DEFINE_EVENT_PRINT) takes its class's format; an
    unknown class or an unreadable format gives None."""
    classes: dict[str, str | None] = {}
    events: dict[str, str | None] = {}
    for macro, args in call_args(text, EVENT_MACROS):
        if not args:
            continue
        if macro == "DECLARE_EVENT_CLASS":
            classes[args[0]] = printk(args)
        elif macro.startswith("TRACE_EVENT"):
            events[args[0]] = printk(args)
        elif len(args) > 1:
            events[args[1]] = printk(args) if macro == "DEFINE_EVENT_PRINT" else classes.get(args[0])
    return events


def payload_words(source: str) -> dict[str, list[tuple[str, list[int]]]]:
    """(form, word widths) of each trace call of TRC_MEM_LEND_<NAME>, in any of Xen's forms: LEND_TRC64(x) is two
    words, any other value one."""
    calls: dict[str, list[tuple[str, list[int]]]] = {}
    for form, args in call_args(source, TRACE_FORMS):
        if args and (m := re.search(r"\bTRC_MEM_LEND_(\w+)", args[0])):
            calls.setdefault(m.group(1), []).append((form, [2 if a.startswith("LEND_TRC64(") else 1 for a in args[1:]]))
    return calls


def xen_report(tree: str) -> list[str]:
    sha = head(tree)
    if sha is None:
        return [f"MISSING xen: {tree} has no branch {BRANCH}"]
    trace_h = show(tree, XEN_TRACE_H)
    if trace_h is None:
        return [f"MISSING xen: branch {BRANCH} at {sha[:12]} has no {XEN_TRACE_H}"]
    defined = {m.group(1): TRC_MEM + int(m.group(2), 0) for m in
               re.finditer(r"#define\s+TRC_MEM_LEND_(\w+)\s+\(TRC_MEM\s*\+\s*(0x[0-9a-fA-F]+|\d+)\)", trace_h)}
    files = (git(tree, "grep", "-l", "TRC_MEM_LEND_", BRANCH, "--", *XEN_SOURCES) or "").split()
    calls = payload_words("".join(show(tree, f.split(":", 1)[1]) or "" for f in files))
    lines = [f"xen: branch {BRANCH} at {sha}"]
    for name, (event_id, layout) in LEND_EVENTS.items():
        got, ours = defined.get(name), [WORDS[t] for _, t in layout]
        sites, other = [w for _, w in calls.get(name, [])], sorted({f for f, _ in calls.get(name, []) if not TIMED_WORDS.fullmatch(f)})
        lines.append(f"  {'MISSING' if got is None else 'same' if got == event_id else 'DIFFERS'} TRC_MEM_LEND_{name}: "
                     f"lend-qa {event_id:#x}, xen lane {None if got is None else hex(got)}")
        lines.append(f"  {'MISSING' if not sites else 'same' if all(s == ours for s in sites) and not other else 'DIFFERS'} payload {name}: "
                     f"lend-qa words {ours}, xen lane {calls.get(name) or 'no trace call'}"
                     + (f"; {other}: no timestamp, or a buffer lend-qa cannot read" if other else ""))
    lines += [f"  EXTRA TRC_MEM_LEND_{name}: defined or traced by the xen lane, unknown to lend-qa"
              for name in sorted((set(defined) | set(calls)) - set(LEND_EVENTS))]
    return lines


def privcmd_report(tree: str) -> list[str]:
    sha = head(tree)
    if sha is None:
        return [f"MISSING privcmd: {tree} has no branch {BRANCH}"]
    text = show(tree, PRIVCMD_TRACE_H)
    if text is None:
        return [f"MISSING privcmd: branch {BRANCH} at {sha[:12]} has no {PRIVCMD_TRACE_H}"]
    events = printk_formats(text)
    lines = [f"privcmd: branch {BRANCH} at {sha}"]
    for name, fields in LINUX_EVENTS.items():
        got = None if name not in events else \
            "no readable TP_printk format" if events[name] is None else tuple(re.findall(r"(\w+)=", events[name]))
        lines.append(f"  {'MISSING' if got is None else 'same' if got == fields else 'DIFFERS'} {name}: "
                     f"lend-qa {fields}, privcmd lane {got}")
    lines += [f"  EXTRA {name}: traced by the privcmd lane, unknown to lend-qa"
              for name in sorted(set(events) - set(LINUX_EVENTS)) if name.startswith("privcmd_lend_")]
    return lines


def uapi_items(text: str) -> dict[str, str]:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S).replace("\\\n", " ").replace("domid_t", "__u16")
    items = {f"struct {m.group(1)}": " ".join(m.group(2).split())
             for m in re.finditer(r"struct (privcmd_lend_\w+) \{(.*?)\};", text, re.S)}
    items.update({m.group(1): " ".join(m.group(2).split())
                  for m in re.finditer(r"#define\s+((?:IOCTL_)?PRIVCMD_LEND_\w+)\s+(.+)", text)})
    return items


def uapi_report(tree: str) -> list[str]:
    theirs = uapi_items((show(tree, PRIVCMD_UAPI_H) if head(tree) else None) or "")
    if not theirs:
        return [f"MISSING uapi: branch {BRANCH} of {tree} has no lending definition in {PRIVCMD_UAPI_H}"]
    ours = uapi_items(PROBE_UAPI.read_text())
    state = lambda k: "MISSING" if k not in theirs else "EXTRA" if k not in ours else "same" if ours[k] == theirs[k] else "DIFFERS"
    return ["uapi: probes/uapi/xen-privcmd-lend.h against the privcmd lane's include/uapi/xen/privcmd.h"] + [
        f"  {state(k)} {k}: probes {ours.get(k)!r}, privcmd lane {theirs.get(k)!r}" for k in sorted(set(ours) | set(theirs))]


def compare(xen_tree: str | None, privcmd_tree: str | None, spec_only: bool = False) -> int:
    if spec_only:
        if xen_tree or privcmd_tree:
            print("contract: --spec-only compares no tree; drop --xen-tree and --privcmd-tree")
            return 2
        print(f"contract: specification only, by request: {len(LEND_EVENTS)} Xen events, {len(LINUX_EVENTS)} privcmd "
              f"events and {PROBE_UAPI.name} were compared with nothing")
        return 0
    lines = [f"MISSING {lane}: no --{lane}-tree given" for lane, tree in (("xen", xen_tree), ("privcmd", privcmd_tree)) if not tree]
    lines += (xen_report(xen_tree) if xen_tree else []) + (privcmd_report(privcmd_tree) + uapi_report(privcmd_tree) if privcmd_tree else [])
    bad = [line for line in lines if line.split()[0] in PROBLEMS]
    print("\n".join(lines + [f"CONTRACT {'FAIL' if bad else 'PASS'}: {len(bad)} problem(s)"]))
    return 1 if bad else 0
