"""Small git trees standing in for the xen and privcmd lanes' `lending` branches (test doubles, never lane code).

build(root, variant) writes the trees from lend-qa's own tables, so `match` agrees with them and every other
variant breaks exactly one contract rule.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from lendqa.ftrace import LINUX_EVENTS
from lendqa.xentrace import LEND_EVENTS, TRC_MEM, WORDS

PROBE_UAPI = Path(__file__).resolve().parents[1] / "probes/uapi/xen-privcmd-lend.h"
VARIANTS = ("match", "no-trees", "no-lending-branch", "no-trace-header", "no-uapi", "extra-event", "xen-extra-event",
            "payload-narrowed", "resolve-without-reason",
            # qa round 3, decision 9: one per parser rule; "printk-split", "define-event" and "trace-xd-same" match
            "printk-split", "printk-split-extra", "define-event", "define-event-class", "trace-untimed-site",
            "trace-xd-narrowed", "trace-xd-same", "trace-buffer-site")
IDENTITY = {"GIT_AUTHOR_NAME": "lend-qa test double", "GIT_AUTHOR_EMAIL": "test-double@invalid",
            "GIT_COMMITTER_NAME": "lend-qa test double", "GIT_COMMITTER_EMAIL": "test-double@invalid"}


def xen_files(variant: str) -> dict[str, str]:
    defines, calls, site = [], [], {}
    for name, (event_id, layout) in LEND_EVENTS.items():
        args = site[name] = [f"LEND_TRC64({field})" if WORDS[kind] == 2 else field for field, kind in layout]
        if variant == "payload-narrowed" and name == "FAULT":
            args[-1] = "(uint32_t)request"
        defines.append(f"#define TRC_MEM_LEND_{name} (TRC_MEM + {event_id - TRC_MEM})\n")
        calls.append(f"    TRACE_TIME(TRC_MEM_LEND_{name}, {', '.join(args)});\n")
    # a second call site of one event, in each of Xen's other trace forms
    if variant == "trace-untimed-site":
        calls.append(f"    TRACE(TRC_MEM_LEND_FAULT, {', '.join(site['FAULT'])});\n")
    if variant in ("trace-xd-narrowed", "trace-xd-same"):
        close = site["CLOSE"][:1] if variant == "trace-xd-narrowed" else site["CLOSE"]
        calls.append(f"    TRACE_{len(close)}D(TRC_MEM_LEND_CLOSE, {', '.join(close)});\n")
    if variant == "trace-buffer-site":
        calls.append("    trace_time(TRC_MEM_LEND_MAP, sizeof(d), &d);\n")
    if variant == "xen-extra-event":
        defines.append(f"#define TRC_MEM_LEND_EXTRA (TRC_MEM + {max(e for e, _ in LEND_EVENTS.values()) - TRC_MEM + 1})\n")
        calls.append("    TRACE_TIME(TRC_MEM_LEND_EXTRA, lease);\n")
    return {"xen/include/public/trace.h": f"#define TRC_MEM {TRC_MEM:#010x}\n" + "".join(defines),
            "xen/arch/x86/mm/mem_lending.c": "static void lend_trace(void)\n{\n" + "".join(calls) + "}\n"}


def privcmd_files(variant: str) -> dict[str, str]:
    events = dict(LINUX_EVENTS)
    if variant == "resolve-without-reason":
        events["privcmd_lend_resolve"] = tuple(f for f in events["privcmd_lend_resolve"] if f != "reason")
    if variant == "extra-event":
        events["privcmd_lend_extra"] = ("window",)
    files = {"include/uapi/xen/privcmd.h": "/* no lending definitions */\n" if variant == "no-uapi" else PROBE_UAPI.read_text()}
    if variant != "no-trace-header":
        files["include/trace/events/xen_privcmd.h"] = "".join(event_text(variant, name, fields) for name, fields in events.items())
    return files


def printk_args(fields, split: bool = False, extra: str = "") -> str:
    """TP_printk's format as one literal; split=True: the fields in two adjacent literals; extra: every field in the
    first literal and `extra` alone in a second (round 2's parser read only the first)"""
    fmt = [f + "=%u" for f in fields]
    if extra:
        return f'"{" ".join(fmt)}"\n\t\t  "{extra}"'
    if not split:
        return f'"{" ".join(fmt)}"'
    half = len(fmt) // 2
    return f'"{" ".join(fmt[:half])} "\n\t\t  "{" ".join(fmt[half:])}"'


def event_text(variant: str, name: str, fields) -> str:
    one = lambda event, fmt: f"TRACE_EVENT({event},\n\tTP_printk({fmt}, 0)\n);\n"
    if name != "privcmd_lend_resolve" or variant not in ("printk-split", "printk-split-extra", "define-event",
                                                          "define-event-class"):
        return one(name, printk_args(fields))
    if variant.startswith("printk-split"):
        return one(name, printk_args(fields, split=True, extra=" extra=%u" if variant == "printk-split-extra" else ""))
    class_fields = fields if variant == "define-event" else tuple(f for f in fields if f != "reason")
    text = ("DECLARE_EVENT_CLASS(privcmd_lend_resolve_class,\n\tTP_PROTO(int rc), TP_ARGS(rc),\n"
            "\tTP_STRUCT__entry(__field(int, rc)), TP_fast_assign(__entry->rc = rc;),\n"
            f"\tTP_printk({printk_args(class_fields)}, 0)\n);\n"
            f"DEFINE_EVENT(privcmd_lend_resolve_class, {name},\n\tTP_PROTO(int rc), TP_ARGS(rc)\n);\n")
    # round 2's parser took the next TP_printk for a DEFINE_EVENT: put the right fields there, in another event
    return text + (one("privcmd_lend_resolve_trace", printk_args(fields)) if variant == "define-event-class" else "")


def commit(root: Path, files: dict[str, str], branch: str) -> str:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    env = {**os.environ, **IDENTITY}
    for args in (["init", "-q", "-b", branch], ["add", "-A"], ["commit", "-q", "-m", "contract test double"]):
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, env=env)
    return str(root)


def build(root: Path, variant: str) -> tuple[str | None, str | None]:
    if variant not in VARIANTS:
        raise ValueError(f"unknown contract variant {variant}")
    if variant == "no-trees":
        return None, None
    branch = "main" if variant == "no-lending-branch" else "lending"
    return commit(root / "xen", xen_files(variant), branch), commit(root / "linux", privcmd_files(variant), branch)
