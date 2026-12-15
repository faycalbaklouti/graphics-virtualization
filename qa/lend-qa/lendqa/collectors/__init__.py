import functools
import os

from . import gpu, host, isolation, lab, memory


def c_locale(collect_case):
    """Collect the case with LC_ALL=C, which every command collect starts in dom0 inherits: their messages are
    parsed, and dom0's UTF-8 locale changes them (update r6: GNU find quoted paths with U+2018 and U+2019)"""
    @functools.wraps(collect_case)
    def collect(col):
        os.environ["LC_ALL"] = "C"
        return collect_case(col)
    collect.c_locale = True
    return collect


# S05-S10 lend borrower windows from a probe in dom0 (lab.probe_lender: diag5's L1, T3 and T4). S01's collector is
# final since stage 1 (D4) and runs in dom0's own locale; no S01 check compares a locale-quoted message.
COLLECTORS = {"S01": host.s01, "S02": c_locale(host.s02), "S03": c_locale(gpu.s03), "S04": c_locale(gpu.s04),
              "S05": c_locale(lab.probe_lender(memory.s05)),
              "S06": c_locale(lab.probe_lender(memory.s06, ready=memory.s06_preflight)),
              "S07": c_locale(lab.probe_lender(memory.s07)), "S08": c_locale(lab.probe_lender(isolation.s08)),
              "S09": c_locale(lab.probe_lender(isolation.s09, kunit_logs=True)),
              "S10": c_locale(lab.probe_lender(isolation.s10, kunit_logs=True, lender=True)), "S11": c_locale(gpu.s11),
              "S12": c_locale(host.s12)}
