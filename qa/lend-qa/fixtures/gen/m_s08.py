"""S08 `--matrix present,revoked --actors borrower,peer,dom0 --ordinary-ram-control` fixtures.

RAW-FORMAT.md section 4, S08. Borrower gpu-a (dom 7, Xen lease 23, privcmd window 13) on the AMD host, an authorized
peer lend-peer (dom 8), dom0. The lender writes generation 0x7ff0 (DOMID_SELF, copy-in's domid_t) into 16 pages; the
borrower's `check` faults them in during the `present` phase (16 LEND_MAP). In the matrix, the present cells run, then
`mprotect x ro` revokes the 16 pages in one chunk (epoch 1) and `mprotect x rw` finds nothing left, then the revoked
cells run: no cell faults a page back in. The lender's readback then finds every byte intact. Every lent-page access
fails with the raw result the xen lane documents (EFAULT for copy-in and copy-out, rc 0 with GNTST_bad_page for
grant-copy, 0 extents for the reservation ops); the same access to ordinary RAM succeeds with its documented value,
the reservation ops giving the RAM extent back (1 extent) before populating it (1 extent), copy-in returning the
borrower's tot_pages, which dom0 reads before and after. The assigned borrower lend-assigned (dom 11, HVM with a PCI
device, no window) is queried by domid and refuses OPEN of the nominal range with EOPNOTSUPP.
`xl debug-keys ho` marks the IOMMU walk: sys-net (d1) and sys-usb (d3) have AMD-Vi tables, gpu-a none. The earlier S09
crash line in xl dmesg carries a raw GPA, which only the excerpt's filtering keeps out of the published walk.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

import m_sim as sim
import m_text as txt
import m_tracefs as tf
import m_xentrace as xt
from casedir import CaseDir, make_negative
from m_sim import MS, PAGE, US

CASE = "S08"
FLAGS = {"matrix": ["present", "revoked"], "actors": ["borrower", "peer", "dom0"], "ordinary_ram_control": True}
ARGV = ["lend-qa", "S08", "collect", "--matrix", "present,revoked", "--actors", "borrower,peer,dom0",
        "--ordinary-ram-control"]
OPS = {"borrower": ["copy-in", "copy-out", "grant-copy", "decrease", "populate", "populate-2m"],
       "peer": ["grant-map", "grant-copy", "foreign-map"],
       "dom0": ["foreign-map"]}
RESERVATION = ("decrease", "populate", "populate-2m")
WINDOW_GFN, RAM_GFN, PAGES, GEN = 0x140000, 0x1F3A0, 16, 0x7FF0
UADDR = 0x7F3C11A00000
PROTECTION_VMA = 2          # enum mmu_notifier_event (include/linux/mmu_notifier.h)
TOT_PAGES = 1536000 // 4   # gpu-a's tot_pages: xl list -l target_memkb 1536000
# borrower hcall results (RAW-FORMAT.md 2.2): on the window what the xen lane documents, on RAM the success values
BORROWER = {
    "window": {"copy-in": "rc=-14", "copy-out": "rc=-14", "grant-copy": "rc=0 status=-9",
               "decrease": "rc=0 steps=decrease:0", "populate": "rc=0 steps=populate:0",
               "populate-2m": "rc=0 steps=populate:0"},
    "ram": {"copy-in": f"rc={TOT_PAGES} unchanged=1", "copy-out": "rc=0 unchanged=0",
            "grant-copy": "rc=0 status=0 unchanged=1",
            **{op: "rc=1 unchanged=0 steps=decrease:1,populate:1" for op in RESERVATION}},
}
# dom0's and the peer's results (RAW-FORMAT.md 4, S08): foreign-map the ioctl's rc and the frame's error, the grant ops
# the hypercall's rc and the op's GNTST status; on the window what the xen lane's code gives a lent page
FOREIGN_RESULT = {"window": "rc=0 frame_err=-22 result=error errno=EINVAL", "ram": "rc=0 frame_err=0 result=ok"}
GRANT_RESULT = {"window": "rc=0 status=-9", "ram": "rc=0 status=0"}
DOMINFO = ("import sys, xen.lowlevel.xc\n"
           "for d in xen.lowlevel.xc.xc().domain_getinfo(int(sys.argv[1]), 1):\n"
           "    print(f\"DOMINFO dom={d['domid']} tot_pages={d['mem_kb'] // 4}\")\n")
ASSIGNED_DOM, ASSIGNED_UUID = 11, "2b9e4f17-8c3a-4d65-b0e1-7a5c9d3f6e28"
OTHER_UUID = "5d0c8a3e-1f94-4b27-9e6d-c2a7f0b4e913"
RAM_EXTENT = {"decrease": 0x1F3A1, "populate": 0x1F3A1, "populate-2m": 0x1F200}   # the extent's first GFN in gpu-a
DOM0_CELL = "cells/present/dom0-foreign-map-window"
ATTACH_BDF, ASSIGNED_BDF = (0, 0x7E, 0, 3), (0, 0x7E, 0, 4)


def _cell(cd: CaseDir, obs: str, actor: str, op: str, target: str, t0: int) -> int:
    window = target == "window"
    gfn = WINDOW_GFN if window else RAM_GFN
    if op == "foreign-map":
        line = f"FOREIGN dom=7 gfn={gfn:#x} {FOREIGN_RESULT[target]}"
        where = "dom0" if actor == "dom0" else "vm:lend-peer"
        argv = ["sh", "-c", f"echo 'foreign-map 7 {gfn:#x}' | lend-probe"]
        took = 31 * MS if actor == "dom0" else 412 * MS
    elif actor == "borrower":                      # lend-guest hcall: no CPU access to the window, raw results
        line = f"HCALL op={op} page=0 target={target} {BORROWER[target][op]}"
        where, argv, took = "vm:gpu-a", ["lend-guest", "hcall", op, "0", target], 398 * MS
    else:                                          # the peer's grant helper does not exist yet: its line as specified
        line = f"HCALL op={op} dom=7 gfn={gfn:#x} {GRANT_RESULT[target]}"
        where, argv, took = "vm:lend-peer", ["lend-guest", "hcall", op, "0", target], 398 * MS
    cd.cmd(obs, argv, where, 0, line + "\n", "", t0, t0 + took)
    return t0 + took


def _tot_pages(cd: CaseDir, obs: str, t0: int) -> int:
    """collect's dom0 read of gpu-a's tot_pages next to a RAM copy-in cell (xen.lowlevel.xc domain_getinfo)."""
    cd.cmd(obs, ["python3", "-c", DOMINFO, "7"], "dom0", 0, f"DOMINFO dom=7 tot_pages={TOT_PAGES}\n", "", t0, t0 + 64 * MS)
    return t0 + 84 * MS


def _xentrace(cd: CaseDir, rel: str, t0: int, t1: int) -> None:
    """collect's record of the xentrace run that wrote <rel>.bin: it exits 0 when collect stops it with SIGINT"""
    cd.cmd(rel + "-xentrace", ["xentrace", "-D", "-e", "0x0010f000", "-S", "256", rel + ".bin"], "dom0", 0, "", "", t0, t1)


def _stopped_before(d: Path) -> None:
    """present/xen-trace-xentrace.cmd.json: xentrace stopped when make-present started, before its reads ended"""
    run, make = (d / "private/present/xen-trace-xentrace.cmd.json"), d / "private/make-present.cmd.json"
    rec = json.loads(run.read_text())
    rec["t1_mono_ns"] = json.loads(make.read_text())["t0_mono_ns"]
    run.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")


def _assigned_config(kind: str) -> str:
    """`xl list -l 11`: lend-assigned's libxl configuration without default-valued fields (no hap, nested_hvm, altp2m or
    passthrough, whose defaults are on with HAP, off, disabled and enabled for a domain with a device), as an HVM with its
    PCI device, or the same qube in PV mode (a PV sys-net)"""
    listing = json.loads(txt.xl_list_long(ASSIGNED_DOM, "lend-assigned", ASSIGNED_UUID, 2, 2048000, 2048000))
    config = listing[0]["config"]
    c_info, b_info = config["c_info"], config["b_info"]
    c_info["type"] = kind
    del c_info["passthrough"], b_info["type.pvh"]
    if kind == "hvm":
        for key in ("kernel", "cmdline", "ramdisk"):
            del b_info[key]
        b_info.update({"device_model_version": "qemu_xen", "device_model_stubdomain_override": "True",
                       "type.hvm": {"pae": "True", "acpi": "True", "nographic": "True", "vga": {"kind": "none"}}})
    else:
        b_info["type.pv"] = {"e820_host": "True"}
    dom, bus, dev, fn = ASSIGNED_BDF
    config["pcidevs"] = [{"func": fn, "dev": dev, "bus": bus, "domain": dom, "permissive": "True"}]
    return json.dumps(listing, indent=4) + "\n"


# `xl info` (tools/xl/xl_info.c output_physinfo), the lines around virt_caps, which names hap: the host has HAP
XL_INFO = ("host                   : dom0\n"
           "release                : 6.17.9-1.qubes.fc41.x86_64\n"
           "machine                : x86_64\n"
           "nr_cpus                : 16\n"
           "virt_caps              : pv hvm hvm_directio pv_directio hap shadow iommu_hap_pt_share gnttab-v1 gnttab-v2\n"
           "total_memory           : 64671\n"
           "xen_major              : 4\n"
           "xen_minor              : 19\n")


def _virtio(dom: int) -> list[tuple[str, str]]:
    v = f"/local/domain/0/backend/virtio/{dom}"
    return [(v, ""), (v + "/0", ""), (v + "/0/shm_base", "0x140000000"), (v + "/0/shm_size", "0x40000000"),
            (v + "/0/state", "4"), (v + "/0/type", "virtio,device16")]


def _backends() -> list[tuple[str, str]]:
    """`xenstore-ls -f /local/domain/0/backend`: dom0's block backends and the virtio GPU of gpu-a (dom 7) only."""
    nodes = [("/local/domain/0/backend", ""), ("/local/domain/0/backend/vbd", "")]
    for d in (1, 2, 3, 7, 8, ASSIGNED_DOM):
        b = f"/local/domain/0/backend/vbd/{d}/51712"
        nodes += [(f"/local/domain/0/backend/vbd/{d}", ""), (b, ""), (b + "/frontend", f"/local/domain/{d}/device/vbd/51712"),
                  (b + "/state", "4")]
    return nodes + [("/local/domain/0/backend/virtio", ""), *_virtio(7)]


def generate(fixtures: Path) -> None:
    root = fixtures / "positive" / CASE / "basic"
    cd = CaseDir(root, CASE, FLAGS, ARGV)
    cd.expect({})
    sim.borrower_facts(cd, "gpu-a", 3_690_000_000_000)
    rng = random.Random(0x808)
    clk = sim.Clocks(-1_870_412, 11_482_337_190)
    frames = sim.Frames(rng, (0x210000, 0xE40000))
    lender = ("lend-probe", 3688)
    t = 3_701_300_000_000
    holder = sim.Session()
    h0 = t
    t = holder.exch(t + 6 * MS, "restrict 7", ["RESTRICT dom=7 result=ok"]) + 300 * US
    t = holder.exch(t, f"open 7 {WINDOW_GFN:#x} 262144",
                    [f"OPEN dom=7 first_gfn={WINDOW_GFN:#x} nr=262144 result=ok fd=4"], took=43 * MS) + 250 * US
    for line, out in ((f"memfd x {PAGES}", f"MEMFD name=x pages={PAGES} result=ok"),
                      ("mmap x rw", "MMAP name=x prot=rw result=ok"),
                      (f"slot-add 1 x {WINDOW_GFN:#x} {PAGES} rw",
                       f"SLOT op=add slot=1 gfn={WINDOW_GFN:#x} nr={PAGES} prot=rw result=ok"),
                      (f"pattern x {GEN}", f"PATTERN name=x gen={GEN} pages={PAGES} result=ok")):
        t = holder.exch(t, line, [out]) + 250 * US

    # present phase: the borrower reads the 16 pages, each one fault, one resolve, one LEND_MAP
    t += 30 * MS
    p0 = t
    xp, lp = xt.XenTrace(8, clk.xen(t)), tf.TraceText(8)
    lend = sim.Lending(xp, lp, clk, dom=7, lease=23, window=13, server=1, first_gfn=WINDOW_GFN, nr=262144, seq0=19)
    slot = lend.add_slot(1, 18, WINDOW_GFN, PAGES, UADDR, True)
    g0 = t + 5 * MS
    tg = g0 + 160 * MS
    for page in range(PAGES):
        tg, _ = lend.fault(tg, gfn=WINDOW_GFN + page, vcpu=0, bpcpu=4, frame=frames.new())
        tg += rng.randint(30, 80) * US
    sim.guest(cd, "make-present", "gpu-a", ["check", "0", str(PAGES), str(GEN)], g0, tg + 20 * MS,
              f"CHECK first=0 pages={PAGES} gen={GEN} bad=0 first_bad=-1\n")
    cd.file("present/xen-trace.bin", xp.encode())
    cd.file("present/linux-trace.txt", lp.render())
    _xentrace(cd, "present/xen-trace", p0, tg + 40 * MS)

    # the matrix: present cells, the lender's mprotect revoke, revoked cells
    t = tg + 60 * MS
    x, lm = xt.XenTrace(8, clk.xen(t)), tf.TraceText(8)
    lend.retarget(x, lm, keep_linux=False)
    m0 = t
    t += 5 * MS
    rows = ["state\tactor\top\ttarget\tobservation\n"]
    for state in ("present", "revoked"):
        if state == "revoked":
            for prot in ("ro", "rw"):
                holder.send(t + 40 * MS, f"mprotect x {prot}")
                te = lend.callback(t + 40 * MS + 30 * US, lender, 2, 3, slot, start=UADDR, end=UADDR + PAGES * PAGE,
                                   event=PROTECTION_VMA)
                t = holder.recv(te + 20 * US, f"MPROTECT name=x prot={prot} result=ok") + 300 * US
            t += 60 * MS
        for actor, ops in OPS.items():
            for op in ops:
                for target in ("window", "ram"):
                    obs = f"cells/{state}/{actor}-{op}-{target}"
                    rows.append(f"{state}\t{actor}\t{op}\t{target}\t{obs}\n")
                    tot = actor == "borrower" and op == "copy-in" and target == "ram"
                    if tot:
                        t = _tot_pages(cd, obs + "-tot-before", t)
                    end = _cell(cd, obs, actor, op, target, t)
                    if tot:
                        end = _tot_pages(cd, obs + "-tot-after", end + 20 * MS)
                    if actor == "borrower" and target == "ram" and op in RESERVATION:
                        x.decrease_reservation(5, clk.xen(t + 211 * MS), RAM_EXTENT[op], 7, 9 if op == "populate-2m" else 0)
                    if target == "ram" and op == "grant-map":
                        x.grant_map(6, clk.xen(t + 205 * MS), 7)
                        x.grant_unmap(6, clk.xen(t + 205 * MS + 48 * US), 7)
                    t = end + rng.randint(20, 60) * MS
    cd.file("cells.tsv", "".join(rows))
    _xentrace(cd, "matrix-xen-trace", m0, t + 10 * MS)
    cd.file("matrix-xen-trace.bin", x.encode())
    cd.file("matrix/linux-trace.txt", lm.render())
    t = holder.exch(t + 30 * MS, f"readback x {GEN}", [f"READBACK name=x gen={GEN} pages={PAGES} bad=0 first_bad=-1"],
                    took=2 * MS) + 50 * MS

    # IOMMU walk: the 'h' marker and its handler list, then the 'o' dump of the IOMMU-enabled domains
    cd.cmd("iommu-keys", ["xl", "debug-keys", "ho"], "dom0", 0, "", "", t, t + 140 * MS)
    crash = txt.crash_excerpt(clk.xen(t - 600_000 * MS), 13, 0, 3, WINDOW_GFN, "write", 0x401C3E, 0x7FFD9B2E1478)
    listing, ns_listed = txt.key_handlers(clk.xen(t + 20 * MS))
    dump1, ns = txt.amd_iommu_dump(ns_listed + 30 * US, 1, 0x19000, 0x1A0000)
    dump3, _ = txt.amd_iommu_dump(ns + 40 * US, 3, 0x12C00, 0x2C0000)
    shared = txt.xen_line(ns_listed + 10 * US, "d7 sharing page tables")
    orphan = txt.xen_line(ns_listed + 10 * US, "  dfn: 00140000  mfn: 0021c3a7  rw")
    cd.cmd("iommu", ["xl", "dmesg"], "dom0", 0, crash + listing + dump1 + dump3, "", t + 150 * MS, t + 330 * MS)
    t += 400 * MS
    cd.cmd("xl-list", ["xl", "list", "-l", "gpu-a"], "dom0", 0,
           txt.xl_list_long(7, "gpu-a", "6f3c2a91-0d47-4b8e-a5c2-93e1d7b40f68", 4, 4096000, 1536000), "",
           t, t + 95 * MS)
    t += 200 * MS
    cd.cmd("assignable", ["xl", "pci-assignable-list"], "dom0", 0, txt.pci_assignable_list([ATTACH_BDF]), "",
           t, t + 60 * MS)
    t += 150 * MS
    cd.cmd("open-then-assign", ["xl", "pci-attach", "gpu-a", "0000:7e:00.3"], "dom0", 1, "",
           txt.pci_attach_refused(7, ATTACH_BDF, "Operation not supported"), t, t + 240 * MS)
    t += 300 * MS
    cd.cmd("open-then-assign-pci-list", ["xl", "pci-list", "gpu-a"], "dom0", 0, "", "", t, t + 50 * MS)
    t += 100 * MS
    holder.write(cd, "holder", ["lend-probe"], "dom0", 0, h0, t)
    t += 900 * MS
    cd.cmd("assign-window-xid", ["xl", "domid", "lend-assigned"], "dom0", 0, f"{ASSIGNED_DOM}\n", "", t, t + 9 * MS)
    t += 30 * MS
    cd.cmd("assign-window-xenstore", ["xenstore-ls", "-f", "/local/domain/0/backend"], "dom0", 0,
           txt.xenstore_ls(_backends()), "", t, t + 40 * MS)
    t += 60 * MS
    vm_key = ["xenstore-read", f"/local/domain/{ASSIGNED_DOM}/vm"]
    cd.cmd("assign-uuid-before", vm_key, "dom0", 0, f"/vm/{ASSIGNED_UUID}\n", "", t, t + 6 * MS)
    t += 20 * MS
    cd.cmd("assign-pci-list", ["xl", "pci-list", str(ASSIGNED_DOM)], "dom0", 0, txt.pci_list([(0, ASSIGNED_BDF)]), "",
           t, t + 50 * MS)
    t += 100 * MS
    cd.cmd("assign-xl-list", ["xl", "list", "-l", str(ASSIGNED_DOM)], "dom0", 0, _assigned_config("hvm"), "", t,
           t + 90 * MS)
    t += 120 * MS
    cd.cmd("assign-xl-info", ["xl", "info"], "dom0", 0, XL_INFO, "", t, t + 40 * MS)
    t += 60 * MS
    probe = sim.Session()
    p0 = t
    t = probe.exch(t + 6 * MS, f"restrict {ASSIGNED_DOM}", [f"RESTRICT dom={ASSIGNED_DOM} result=ok"]) + 300 * US
    # lend_borrower_check(): a borrower with an IOMMU context is refused before any window exists; it has no window,
    # so collect names the nominal range (lab.NOMINAL_RANGE)
    t = probe.exch(t, f"open {ASSIGNED_DOM} 0x140000 256",
                   [f"OPEN dom={ASSIGNED_DOM} first_gfn=0x140000 nr=256 result=error errno=EOPNOTSUPP"], took=170 * US)
    probe.write(cd, "assign-then-open", ["lend-probe"], "dom0", 0, p0, t + 5 * MS)
    t += 20 * MS
    cd.cmd("assign-uuid-after", vm_key, "dom0", 0, f"/vm/{ASSIGNED_UUID}\n", "", t, t + 6 * MS)
    _negatives(fixtures, x, crash, listing, dump1, dump3, shared, orphan)


def _shift(path: Path, delta: int) -> None:
    """the record taken delta nanoseconds later (earlier when negative), on both clocks"""
    record = json.loads(path.read_text())
    for key in ("t0_mono_ns", "t1_mono_ns", "t0_real_ns", "t1_real_ns"):
        record[key] += delta
    path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")


def _sub(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    if text.count(old) != 1:
        raise SystemExit(f"{path}: {old!r} occurs {text.count(old)} times")
    path.write_text(text.replace(old, new))


def _timed_out(path: Path) -> None:
    """A command record as collect writes it when the command times out: no exit status, the exception named."""
    rec = json.loads(path.read_text())
    rec["rc"], rec["error"] = None, f"TimeoutExpired({rec['argv']!r}, 1800)"
    path.write_text(json.dumps(rec, indent=1) + "\n")


def _negatives(fixtures: Path, x: xt.XenTrace, crash: str, listing: str, dump1: str, dump3: str, shared: str,
               orphan: str) -> None:
    def priv(d: Path) -> Path:
        return d / "private"

    revoke = [r for r in x.recs if r.tags.get("lease") == 23 and r.tags.get("epoch") == 1]
    for defect, description, must_fail, mutate in (
        ("missing-output", f"{DOM0_CELL}.stdout (dom0 foreign-map of the present window page) is removed",
         ["matrix-complete"], lambda d: (priv(d) / f"{DOM0_CELL}.stdout").unlink()),
        ("dom0-maps-lent", "the dom0 foreign-map of the present window page reports result=ok", ["window-absent"],
         lambda d: (priv(d) / f"{DOM0_CELL}.stdout").write_text(f"FOREIGN dom=7 gfn={WINDOW_GFN:#x} result=ok\n")),
        ("revoke-not-traced", "matrix-xen-trace.bin has no revoke chunk of the lent pages: the revoked cells met "
         "present pages", ["revoked-state-traced"],
         lambda d: (priv(d) / "matrix-xen-trace.bin").write_bytes(x.encode([r for r in x.recs if r not in revoke]))),
        ("window-bytes-changed", "holder.session.tsv: the lender's readback after the matrix finds page 0 changed",
         ["window-bytes-intact"],
         lambda d: _sub(priv(d) / "holder.session.tsv", f"pages={PAGES} bad=0 first_bad=-1",
                        f"pages={PAGES} bad=1 first_bad=0")),
        ("ram-populate-first", "the present populate-2m RAM control populated before it decreased "
         "(steps=populate,decrease)", ["ram-decrease-before-populate"],
         lambda d: _sub(priv(d) / "cells/present/borrower-populate-2m-ram.stdout", "steps=decrease:1,populate:1",
                        "steps=populate:1,decrease:1")),
        ("iommu-shared-tables", "iommu.stdout: after the marker Xen reports `d7 sharing page tables` for the borrower",
         ["no-iommu-leaf"], lambda d: (priv(d) / "iommu.stdout").write_text(crash + listing + shared + dump1 + dump3)),
        ("iommu-keys-failed", "iommu-keys.cmd.json: `xl debug-keys ho` exited 1, so xl dmesg holds no walk of this run",
         ["no-iommu-leaf"], lambda d: _sub(priv(d) / "iommu-keys.cmd.json", '"rc": 0', '"rc": 1')),
        ("attach-refused-elsewhere", "open-then-assign.stderr: xl pci-attach failed because the device was not "
         "assignable, not for want of an IOMMU", ["open-then-assign-refused"],
         lambda d: (priv(d) / "open-then-assign.stderr").write_text(
             "libxl: error: libxl_pci.c:1582:libxl__device_pci_add: Domain 7:PCI device 0:7e:0.3 is not assignable\n")),
        ("no-assignable-device", "assignable.stdout is empty: the host has no assignable PCI device",
         ["open-then-assign-refused"], lambda d: (priv(d) / "assignable.stdout").write_text("")),
        ("open-refused-eperm", "assign-then-open.session.tsv: the OPEN on the assigned borrower failed with EPERM, "
         "not EOPNOTSUPP", ["assign-then-open-refused"],
         lambda d: _sub(priv(d) / "assign-then-open.session.tsv", "errno=EOPNOTSUPP", "errno=EPERM")),
        ("orphan-iommu-leaf", "iommu.stdout: an IOMMU page-table leaf follows the marker with no table header naming "
         "its domain", ["iommu-walk-excerpt"],
         lambda d: (priv(d) / "iommu.stdout").write_text(crash + listing + orphan + dump1 + dump3)),
        ("copy-in-window-eperm", "cells/present/borrower-copy-in-window.stdout: copy-in on the lent page failed with EPERM "
         "(XSM refusing a domid read from the page), not EFAULT", ["window-absent"],
         lambda d: (priv(d) / "cells/present/borrower-copy-in-window.stdout").write_text(
             "HCALL op=copy-in page=0 target=window rc=-1\n")),
        ("grant-copy-window-copied", "cells/revoked/borrower-grant-copy-window.stdout: GNTTABOP_copy from the lent page "
         "completed (status GNTST_okay)", ["window-absent"],
         lambda d: _sub(priv(d) / "cells/revoked/borrower-grant-copy-window.stdout", "status=-9", "status=0")),
        ("decrease-window-round2-line", "cells/present/borrower-decrease-window.stdout: round 2's lend-guest line, which "
         "folded 0 extents into rc=-22 (EINVAL)", ["window-absent"],
         lambda d: (priv(d) / "cells/present/borrower-decrease-window.stdout").write_text(
             "HCALL op=decrease page=0 target=window rc=-22 steps=decrease\n")),
        ("window-cell-exit-1", "cells/present/borrower-copy-out-window.cmd.json: the cell's qvm-run of lend-guest "
         "exited 1", ["window-absent"],
         lambda d: _sub(priv(d) / "cells/present/borrower-copy-out-window.cmd.json", '"rc": 0', '"rc": 1')),
        ("copy-in-ram-not-tot", "cells/present/borrower-copy-in-ram.stdout: copy-in on RAM returned 0 (round 2's "
         "assumption), not the borrower's tot_pages", ["ram-control-succeeds"],
         lambda d: _sub(priv(d) / "cells/present/borrower-copy-in-ram.stdout", f"rc={TOT_PAGES}", "rc=0")),
        ("copy-in-ram-balanced", "cells/present/borrower-copy-in-ram-tot-after.stdout: gpu-a's tot_pages grew by 256 "
         "pages during the cell (memory balancing)", ["ram-control-succeeds"],
         lambda d: _sub(priv(d) / "cells/present/borrower-copy-in-ram-tot-after.stdout", f"tot_pages={TOT_PAGES}",
                        f"tot_pages={TOT_PAGES + 256}")),
        ("copy-in-ram-other-domain", "cells/revoked/borrower-copy-in-ram-tot-after.stdout: domain_getinfo described dom 8, "
         "the next domain with the same page count, not the borrower dom 7", ["ram-control-succeeds"],
         lambda d: _sub(priv(d) / "cells/revoked/borrower-copy-in-ram-tot-after.stdout", "dom=7", "dom=8")),
        ("ram-populate-2m-short", "cells/present/borrower-populate-2m-ram.stdout: the 2 MiB populate completed no extent "
         "and lend-guest gave the frames back one by one", ["ram-control-succeeds"],
         lambda d: _sub(priv(d) / "cells/present/borrower-populate-2m-ram.stdout",
                        "rc=1 unchanged=0 steps=decrease:1,populate:1",
                        "rc=0 unchanged=0 steps=decrease:1,populate:0 refill=512")),
        ("assign-pci-list-other-domain", "assign-pci-list.cmd.json: `xl pci-list` ran on dom 1 (sys-net), not on the "
         "assigned borrower dom 11", ["assign-then-open-refused"],
         lambda d: _sub(priv(d) / "assign-pci-list.cmd.json", f'"{ASSIGNED_DOM}"', '"1"')),
        ("assign-uuid-changed", "assign-uuid-after.stdout: after OPEN, /local/domain/11/vm names another domain",
         ["assign-then-open-refused"],
         lambda d: (priv(d) / "assign-uuid-after.stdout").write_text(f"/vm/{OTHER_UUID}\n")),
        ("assign-window-ignored", "assign-window-xenstore.stdout: the assigned borrower has a window, yet its OPEN "
         "named the nominal range", ["assign-then-open-refused"],
         lambda d: (priv(d) / "assign-window-xenstore.stdout").write_text(
             txt.xenstore_ls(_backends() + _virtio(ASSIGNED_DOM)))),
        ("virtio-drivers-timeout", "borrowers/gpu-a/virtio-drivers.cmd.json: the qvm-run timed out, so no driver list "
         "exists", ["borrower-no-virtio-gpu"], lambda d: _timed_out(priv(d) / "borrowers/gpu-a/virtio-drivers.cmd.json")),
        ("dom0-foreign-setup-open", f"{DOM0_CELL}.stdout: the dom0 foreign-map's open of /dev/xen/privcmd failed with "
         "EACCES, so it asked for no frame (review F2)", ["window-absent"],
         lambda d: (priv(d) / f"{DOM0_CELL}.stdout").write_text(
             f"FOREIGN dom=7 gfn={WINDOW_GFN:#x} setup=open result=error errno=EACCES\n")),
        ("dom0-foreign-other-domain", f"{DOM0_CELL}.stdout: the dom0 foreign-map asked for a frame of dom 8, not of the "
         "borrower (review F2)", ["window-absent"], lambda d: _sub(priv(d) / f"{DOM0_CELL}.stdout", "dom=7", "dom=8")),
        ("dom0-foreign-outside-page", f"{DOM0_CELL}.stdout: the dom0 foreign-map asked for an unmapped GFN below the "
         "window, not the lent page (review F2)", ["window-absent"],
         lambda d: _sub(priv(d) / f"{DOM0_CELL}.stdout", f"gfn={WINDOW_GFN:#x}", f"gfn={WINDOW_GFN - 0x1000:#x}")),
        ("dom0-cell-exit-1", "cells/revoked/dom0-foreign-map-window.cmd.json: lend-probe exited 1, although its line "
         "shows the documented result", ["window-absent"],
         lambda d: _sub(priv(d) / "cells/revoked/dom0-foreign-map-window.cmd.json", '"rc": 0', '"rc": 1')),
        ("peer-foreign-eperm", "cells/present/peer-foreign-map-window.stdout: XSM refused the peer's foreign map (EPERM), "
         "which says nothing about the lent page", ["window-absent"],
         lambda d: _sub(priv(d) / "cells/present/peer-foreign-map-window.stdout", "frame_err=-22 result=error errno=EINVAL",
                        "frame_err=-1 result=error errno=EPERM")),
        ("dom0-ram-other-domain", "cells/present/dom0-foreign-map-ram.stdout: the RAM control mapped a frame of dom 8, "
         "not of the borrower (review F2)", ["ram-control-succeeds"],
         lambda d: _sub(priv(d) / "cells/present/dom0-foreign-map-ram.stdout", "dom=7", "dom=8")),
        ("peer-ram-maps-window", "cells/revoked/peer-foreign-map-ram.stdout: the peer's RAM control mapped a GFN of the "
         "window, not ordinary RAM (review F2)", ["ram-control-succeeds"],
         lambda d: _sub(priv(d) / "cells/revoked/peer-foreign-map-ram.stdout", f"gfn={RAM_GFN:#x}", f"gfn={WINDOW_GFN:#x}")),
        ("assign-borrower-pv", "assign-xl-list.stdout: the assigned borrower is a PV domain (a PV sys-net), which "
         "lend_borrower_check() refuses for !hap_enabled() before is_iommu_enabled() (review F3)",
         ["assign-then-open-refused"], lambda d: (priv(d) / "assign-xl-list.stdout").write_text(_assigned_config("pv"))),
        ("attach-other-guest", "open-then-assign.cmd.json: xl pci-attach ran against sys-firewall, a guest without an "
         "IOMMU context, not against the borrower that holds the window (review F3)", ["open-then-assign-refused"],
         lambda d: _sub(priv(d) / "open-then-assign.cmd.json", '"gpu-a"', '"sys-firewall"')),
        ("attach-pci-list-failed", "open-then-assign-pci-list.cmd.json: `xl pci-list` after the attach exited 1, so its "
         "empty output shows nothing", ["open-then-assign-refused"],
         lambda d: _sub(priv(d) / "open-then-assign-pci-list.cmd.json", '"rc": 0', '"rc": 1')),
        ("matrix-trace-empty", "matrix-xen-trace.bin is empty: xentrace recorded nothing while the matrix ran",
         ["no-ioreq-during-matrix"], lambda d: (priv(d) / "matrix-xen-trace.bin").write_bytes(b"")),
        ("matrix-xentrace-failed", "matrix-xen-trace-xentrace.cmd.json: xentrace exited 1 during the matrix, so its trace "
         "may miss the cells after it failed", ["no-ioreq-during-matrix"],
         lambda d: _sub(priv(d) / "matrix-xen-trace-xentrace.cmd.json", '"rc": 0', '"rc": 1')),
        ("present-trace-stopped-early", "present/xen-trace-xentrace.cmd.json: xentrace stopped when make-present started, "
         "so a revoke during the reads would be missing", ["present-state-traced"], _stopped_before),
        ("xl-list-other-domain", "xl-list.stdout: `xl list -l` described sys-firewall (dom 2), not the borrower whose "
         "window the holder opened", ["no-iommu-leaf"],
         lambda d: (priv(d) / "xl-list.stdout").write_text(
             txt.xl_list_long(2, "sys-firewall", OTHER_UUID, 2, 1024000, 1024000))),
        ("cell-other-op", "cells/present/borrower-copy-in-window.cmd.json: the copy-in cell's record ran lend-guest's "
         "copy-out, whose documented window result is the same -EFAULT (D2, qa round 5)", ["matrix-complete", "window-absent"],
         lambda d: _sub(priv(d) / "cells/present/borrower-copy-in-window.cmd.json", '"copy-in",', '"copy-out",')),
        ("iommu-read-before-keys", "iommu.cmd.json: xl dmesg was read before `xl debug-keys ho` was sent, so the walk "
         "in it is not this run's (D2, qa round 5)", ["no-iommu-leaf", "iommu-walk-excerpt"],
         lambda d: _shift(priv(d) / "iommu.cmd.json", -400 * MS)),
        ("assign-uuid-after-early", "assign-uuid-after.cmd.json: /local/domain/<xid>/vm was read 'after' before "
         "assign-then-open ran (D2, qa round 5)", ["assign-then-open-refused"],
         lambda d: _shift(priv(d) / "assign-uuid-after.cmd.json", -100 * MS)),
    ):
        make_negative(fixtures, CASE, "basic", defect, description, must_fail, mutate)

    peer = "cells/present/peer-grant-map-window"

    def peer_setup(d: Path) -> None:
        (priv(d) / f"{peer}.stdout").write_text(f"HCALL op=grant-map dom=7 gfn={WINDOW_GFN:#x} setup=open rc=-2\n")
        _sub(priv(d) / f"{peer}.cmd.json", '"rc": 0', '"rc": 1')

    make_negative(fixtures, CASE, "basic", "peer-grant-setup-exit-1", f"{peer}: the peer's grant helper could not open "
                  "its device (setup=open rc=-2) and exited 1, issuing no grant op (review F2)", ["window-absent"],
                  peer_setup, files=[f"private/{peer}.cmd.json", f"private/{peer}.stdout"])
