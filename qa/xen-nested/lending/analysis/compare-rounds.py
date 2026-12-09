#!/usr/bin/env python3
"""Compare every CHECK line of two runs of the nested lending matrix.

Usage:
  compare-rounds.py RUN_A RUN_B OUTDIR   write OUTDIR/compare.md and OUTDIR/differences.txt
  compare-rounds.py --selftest RUN       plant defects in a copy of RUN; each must be reported

Checks come from CASE/lendtest.log ("LT [t] CHECK text PASS|FAIL") and
CASE/lendtrace-report.txt ("CHECK text PASS|FAIL"). Two checks are the same
check when their text is equal after numbers are replaced by '#'; values that
differ are reported, never hidden.
"""
import os
import re
import shutil
import sys
import tempfile

CASES = ["main", "teardown", "rofault", "main-timing-2",
         "control-stock-xen-lab-kernel", "control-lab-xen-stock-kernel"]
SOURCES = {"lendtest": ("lendtest.log", re.compile(r"^LT \[[0-9.]+\] CHECK (.*) (PASS|FAIL)$"),
                        re.compile(r"^LT \[[0-9.]+\] (RESULT .*)$")),
           "lendtrace": ("lendtrace-report.txt", re.compile(r"^CHECK (.*) (PASS|FAIL)$"),
                         re.compile(r"^(LENDTRACE .*)$"))}
NUMBER = re.compile(r"0x[0-9a-fA-F]+|\b[0-9a-f]*[0-9][0-9a-f]*\b|[0-9]+(?:\.[0-9]+)?")


def key(text):
    return re.sub(r"\s+", " ", NUMBER.sub("#", text)).strip()


def read_checks(run, case, source):
    name, check_re, summary_re = SOURCES[source]
    path = os.path.join(run, case, name)
    checks, summary = [], []
    if not os.path.exists(path):
        return None, summary
    with open(path, errors="replace") as f:
        for line in f:
            line = line.rstrip("\n")
            m = check_re.match(line)
            if m:
                checks.append((m.group(1), m.group(2), line))
                continue
            s = summary_re.match(line)
            if s:
                summary.append(s.group(1))
    return checks, summary


def pair(a, b):
    def indexed(checks):
        seen, out = {}, []
        for text, result, line in checks:
            k = key(text)
            seen[k] = seen.get(k, 0) + 1
            out.append(((k, seen[k]), text, result, line))
        return out
    ia, ib = indexed(a), indexed(b)
    bmap = {k: (t, r, l) for k, t, r, l in ib}
    used = set()
    rows = []
    for k, t, r, l in ia:
        if k in bmap:
            used.add(k)
            bt, br, bl = bmap[k]
            status = "same" if (t == bt and r == br) else ("RESULT DIFFERS" if r != br else "values differ")
            rows.append((k[0], t, r, bt, br, status, l, bl))
        else:
            rows.append((k[0], t, r, "", "", "ONLY IN A", l, ""))
    for k, t, r, l in ib:
        if k not in used:
            rows.append((k[0], "", "", t, r, "ONLY IN B", "", l))
    return rows


def compare(run_a, run_b):
    table, notes = [], []
    for case in CASES:
        for source in SOURCES:
            a, sa = read_checks(run_a, case, source)
            b, sb = read_checks(run_b, case, source)
            if a is None and b is None:
                continue
            if a is None or b is None:
                notes.append(f"{case}/{source}: file missing in {'A' if a is None else 'B'}")
                a, b = a or [], b or []
            for row in pair(a, b):
                table.append((case, source) + row)
            if sa != sb:
                notes.append(f"{case}/{source} summary: A {sa} | B {sb}")
            else:
                notes.append(f"{case}/{source} summary (equal): {sa}")
    return table, notes


def write_outputs(run_a, run_b, outdir):
    table, notes = compare(run_a, run_b)
    os.makedirs(outdir, exist_ok=True)
    counts = {}
    for row in table:
        counts[row[7]] = counts.get(row[7], 0) + 1
    with open(os.path.join(outdir, "compare.md"), "w") as f:
        f.write(f"# Every check: A = `{run_a}`, B = `{run_b}`\n\n")
        f.write("Pairing key: the check text with numbers replaced by '#'. Status `values differ` means "
                "the same check and result with other numbers; the verbatim lines are in differences.txt.\n\n")
        f.write("| Case | Source | Check (A's text) | A | B | Status |\n|---|---|---|---|---|---|\n")
        for case, source, k, ta, ra, tb, rb, status, la, lb in table:
            text = (ta or tb).replace("|", "\\|")
            f.write(f"| {case} | {source} | {text} | {ra or '-'} | {rb or '-'} | {status} |\n")
        f.write("\n## Summary lines\n\n")
        for n in notes:
            f.write(f"- {n}\n")
    order = ["RESULT DIFFERS", "ONLY IN A", "ONLY IN B", "values differ"]
    with open(os.path.join(outdir, "differences.txt"), "w") as f:
        f.write(f"A = {run_a}\nB = {run_b}\n")
        for status in order:
            rows = [r for r in table if r[7] == status]
            f.write(f"\n=== {status}: {len(rows)}\n")
            for case, source, k, ta, ra, tb, rb, st, la, lb in rows:
                f.write(f"--- {case}/{source}\nA: {la}\nB: {lb}\n")
    summary = " ".join(f"{s}={counts.get(s, 0)}" for s in ["same"] + order)
    return table, notes, f"COMPARE checks={len(table)} {summary}"


def selftest(run):
    tmp = tempfile.mkdtemp(prefix="compare-selftest.")
    try:
        a = os.path.join(tmp, "a")
        b = os.path.join(tmp, "b")
        for d in (a, b):
            for case in CASES:
                for name, _, _ in SOURCES.values():
                    src = os.path.join(run, case, name)
                    if os.path.exists(src):
                        os.makedirs(os.path.join(d, case), exist_ok=True)
                        shutil.copy(src, os.path.join(d, case, name))
        table, notes, line = write_outputs(a, b, os.path.join(tmp, "same"))
        ok = True
        if any(r[7] != "same" for r in table) or not table:
            print(f"SELFTEST identical copies: FAIL ({line})"); ok = False
        else:
            print(f"SELFTEST identical copies: PASS ({line})")
        main_log = os.path.join(b, "main", "lendtest.log")
        with open(main_log) as f:
            lines = f.read().split("\n")
        check_re = SOURCES["lendtest"][1]
        checks = [i for i, l in enumerate(lines) if check_re.match(l)]
        flip, drop = checks[1], checks[2]
        renum = next(i for i in checks[3:] if any(c.isdigit() for c in check_re.match(lines[i]).group(1)))
        lines[flip] = lines[flip][:-4] + "FAIL"
        dropped = lines[drop]
        lines[drop] = "LT [0.0] dropped"
        m = check_re.match(lines[renum])
        text = m.group(1)
        at = max(i for i, c in enumerate(text) if c.isdigit())
        text = text[:at] + ("1" if text[at] != "1" else "2") + text[at + 1:]
        lines[renum] = lines[renum][:lines[renum].index(" CHECK ") + 7] + text + " " + m.group(2)
        with open(main_log, "w") as f:
            f.write("\n".join(lines))
        os.remove(os.path.join(b, "teardown", "lendtrace-report.txt"))
        table, notes, line = write_outputs(a, b, os.path.join(tmp, "planted"))
        st = {}
        for r in table:
            st.setdefault(r[7], []).append(r)
        got_flip = any(r[0] == "main" and r[9] == lines[flip] for r in st.get("RESULT DIFFERS", []))
        got_drop = any(r[0] == "main" and r[8] == dropped for r in st.get("ONLY IN A", []))
        got_missing = any("teardown/lendtrace: file missing in B" in n for n in notes)
        got_renum = any(r[0] == "main" and r[9] == lines[renum] for r in st.get("values differ", []))
        for name, got in [("flipped PASS->FAIL reported", got_flip), ("dropped check reported", got_drop),
                          ("missing trace report reported", got_missing), ("changed value reported", got_renum)]:
            print(f"SELFTEST planted: {name}: {'PASS' if got else 'FAIL'}")
            ok = ok and got
        print(f"SELFTEST {'PASS' if ok else 'FAIL'} ({line})")
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp)


def main(argv):
    if len(argv) == 3 and argv[1] == "--selftest":
        return selftest(argv[2])
    if len(argv) != 4:
        print(__doc__)
        return 2
    table, notes, line = write_outputs(argv[1], argv[2], argv[3])
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
