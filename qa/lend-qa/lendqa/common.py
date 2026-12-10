from __future__ import annotations

import re
import shlex
from collections.abc import Callable

from . import ftrace, probelines, xentrace
from .raw import CaseData, Cmd, Unbound, Unparseable
from .verdict import Outcome, Report, all_ok

CRASH = r"\bd{dom}v\d+ lent gpa 0x[0-9a-f]+ (?:read|write): lender replied 0x[0-9a-f]+, crashing domain"
#: A34, A35 F4: how Xen crashes a borrower once its lender died (R4.3 xen/arch/x86/mm/mem_lending.c): a fault the dead
#: lender had claimed is failed (reply 0x2, IOREQ_FAULT_FAIL: 981-985); a vCPU whose last fault in the window was
#: retried crashes it at its next access there (884-889, 943-946)
LENDER_GONE = (r"\bd{dom}v\d+ lent (?:gpa 0x[0-9a-f]+ (?:read|write): lender replied 0x2|"
               r"gfn 0x[0-9a-f]+ (?:fetch|read|write): retried after its window went), crashing domain")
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


def probe(data: CaseData, obs: str, key: str | None = None) -> list[dict]:
    if data.exists(obs + ".session.tsv"):
        return probelines.session_out(data.session(obs)[1], key)
    return probelines.parse(data.cmd(obs).out, key)


def guest_lines(data: CaseData, obs: str, key: str) -> list[dict]:
    return probelines.parse(data.cmd(obs).out, key)


def xen(data: CaseData, rel: str) -> xentrace.Trace:
    trace = xentrace.decode(data.bytes(rel))
    if trace.lost_records:   # T1 (diag5): xentrace wrote a lost-record record, so Xen dropped trace records
        raise Unparseable(f"{rel}: {trace.lost_records} lost-record records: Xen dropped trace records, the trace is "
                          "incomplete")
    return trace


def linux(data: CaseData, rel: str) -> list[ftrace.TraceEvent]:
    return ftrace.events(traced_text(data, rel))


def trace_stats(rel: str) -> str:
    """T2 (diag5): the ring-buffer statistics collect records when a tracefs snapshot is taken (RAW-FORMAT.md 3.2)"""
    return rel.removesuffix(".txt") + "-stats.txt"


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
    trace = xen(data, f"{sub}/xen-trace.bin").merged()
    faults = [r for r in trace if r.name == "FAULT" and r.fields["gfn"] == gfn and r.fields["access"] == 1]
    if not faults:
        return False, f"{sub}: no write LEND_FAULT for the written GFN"
    fault = faults[-1]
    done = [r for r in trace if r.name == "FAULT_DONE" and r.fields["request"] == fault.fields["request"]]
    if not done or done[0].fields["reply"] != 2:
        return False, f"{sub}: the fault's LEND_FAULT_DONE is {'missing' if not done else done[0].fields['reply']}, not FAIL (2)"
    later_maps = [r for r in trace[trace.index(fault):] if r.name == "MAP" and r.fields["gfn"] == gfn]
    if later_maps:
        return False, f"{sub}: {len(later_maps)} LEND_MAP of the GFN after the fault"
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
