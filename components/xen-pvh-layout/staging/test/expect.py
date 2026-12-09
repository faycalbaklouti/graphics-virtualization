"""Accept one pvh_virtio_test run only if it ended as expected.

Usage: expect.py OUTDIR STATUS EXPECT [WANT]
  OUTDIR  test/out-<name> as written by run.sh
  STATUS  run.sh's exit status
  EXPECT  pass       the harness ran every check and all of them passed
          checks     the harness ran every check, and exactly the scenarios
                     listed in WANT (comma separated) had failing checks
          sanitizer  AddressSanitizer stopped the harness in function WANT
A failed build, a missing or inconsistent log, a sanitizer report where none
is expected, or any other outcome is rejected with exit status 1.
"""
import os
import re
import sys

CHECK = re.compile(r"^CHECK (\S+) .*? (PASS|FAIL)  ", re.M)
SUMMARY = re.compile(r"^SUMMARY pass=(\d+) fail=(\d+)$", re.M)
SANITIZER = ("ERROR: AddressSanitizer", "ERROR: LeakSanitizer",
             "runtime error:")


def read(outdir, name, problems):
    path = os.path.join(outdir, name)
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        problems.append("missing " + path)
        return None


def check_results(expect, status, want, results, stderr, problems):
    checks = CHECK.findall(results)
    failing = sorted({scope for scope, verdict in checks if verdict == "FAIL"})
    nr_fail = sum(verdict == "FAIL" for _, verdict in checks)
    summary = SUMMARY.search(results)
    reports = [s for s in SANITIZER if s in stderr]

    if expect == "sanitizer":
        if status != 3:
            problems.append("exit status %d, expected 3" % status)
        start = stderr.find("ERROR: AddressSanitizer")
        frame = re.search(r"#0 0x[0-9a-f]+ in (\S+)", stderr[start:])
        if start < 0:
            problems.append("no AddressSanitizer report")
        elif not frame or frame.group(1) != want:
            problems.append("report starts in %s, expected %s"
                            % (frame.group(1) if frame else "nothing", want))
        return "sanitizer stop in %s" % want

    if reports:
        problems.append("sanitizer report: " + ", ".join(reports))
    if not checks:
        problems.append("no CHECK lines")
    if not summary:
        problems.append("no SUMMARY line, the harness did not finish")
    elif (int(summary.group(1)) != len(checks) - nr_fail
          or int(summary.group(2)) != nr_fail):
        problems.append("SUMMARY pass=%s fail=%s does not match %d CHECK "
                        "lines with %d failures"
                        % (summary.group(1), summary.group(2), len(checks),
                           nr_fail))
    if expect == "pass":
        if status != 0:
            problems.append("exit status %d, expected 0" % status)
        if failing:
            problems.append("failing scenarios " + ",".join(failing))
        return "%d checks passed" % len(checks)

    wanted = sorted(set(filter(None, want.split(","))))
    if status != 1:
        problems.append("exit status %d, expected 1" % status)
    if not wanted:
        problems.append("no expected failing scenarios given")
    elif failing != wanted:
        problems.append("failing scenarios %s, expected %s"
                        % (",".join(failing) or "none", ",".join(wanted)))
    return "%d of %d checks failed in %s" % (nr_fail, len(checks),
                                            ",".join(failing))


def main():
    if len(sys.argv) not in (4, 5) or \
            sys.argv[3] not in ("pass", "checks", "sanitizer"):
        sys.exit(__doc__)
    outdir, status, expect = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    want = sys.argv[4] if len(sys.argv) == 5 else ""
    problems = []

    build_log = read(outdir, "build.log", problems)
    if status == 2:
        errors = [line.strip() for line in (build_log or "").splitlines()
                  if "error" in line]
        problems.append("the build failed: "
                        + (errors[0] if errors else "see build.log"))
    if not os.access(os.path.join(outdir, "pvh_virtio_test"), os.X_OK):
        problems.append("no harness binary")
    recorded = read(outdir, "exit-status.txt", problems)
    if recorded is not None and recorded.strip() != "exit=%d" % status:
        problems.append("exit-status.txt says %r, run.sh returned %d"
                        % (recorded.strip(), status))
    results = read(outdir, "results.txt", problems)
    stderr = read(outdir, "libxl-stderr.txt", problems)
    what = ""
    if results is not None and stderr is not None:
        what = check_results(expect, status, want, results, stderr, problems)

    if problems:
        print("UNEXPECTED %s %s: %s" % (expect, outdir, "; ".join(problems)))
        return 1
    print("EXPECTED %s %s: %s" % (expect, outdir, what))
    return 0


if __name__ == "__main__":
    sys.exit(main())
