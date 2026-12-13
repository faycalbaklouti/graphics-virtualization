"""S08 `--matrix present,revoked --actors borrower,peer,dom0 --ordinary-ram-control` fixtures.

RAW-FORMAT.md section 4, S08. Borrower gpu-a (dom 7, Xen lease 23, privcmd window 13) on the AMD host, the peer
lend-peer (dom 8), dom0. Before the matrix, collect makes the peer gpu-a's device model with the set-target-only
s10-domctl (its usage, the peer started, both XenStore names, `set-target 8 7`), and after the matrix destroys it while
XenStore still names it so. The peer runs lend-guest's peer form as root (`<peer_cmd> <op> 7 <gfn>`). The lender writes generation 0x7ff0 (DOMID_SELF, copy-in's domid_t) into 16 pages; the
borrower's `check` faults them in during the `present` phase (16 LEND_MAP). In the matrix, the present cells run, then
`mprotect x ro` revokes the 16 pages in one chunk (epoch 1) and `mprotect x rw` finds nothing left, then the revoked
cells run: no cell faults a page back in. The lender's readback then finds every byte intact. Every lent-page access
fails with the raw result the xen lane documents (EFAULT for copy-in and copy-out, rc 0 with GNTST_bad_page for
grant-copy, 0 extents for the reservation ops); the same access to ordinary RAM succeeds with its documented value,
the reservation ops giving the RAM extent back (1 extent) before populating it (1 extent), copy-in returning the
borrower's tot_pages, which dom0 reads before and after. The assigned borrower lend-assigned (dom 11, HVM with a PCI
device, no window) is queried by domid and refuses OPEN of the nominal range with EOPNOTSUPP.
Each IOMMU dump (`xl debug-keys hoh`: before any lending setup, while the pages are lent, after their revocation) lies
between two 'h' markers: sys-net (d1) and sys-usb (d3) have AMD-Vi tables, gpu-a none. Xen's command line asks for
conring_size=32M. The earlier S09 crash line in xl dmesg carries a raw GPA, which only the excerpt's filtering keeps
out of the published walk.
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
ASSIGNED_STUB, UNRELATED_DOM = 12, 13   # lend-assigned-dm, its device model stub domain (R6-R74); a domain S08 names nowhere
OTHER_UUID = "5d0c8a3e-1f94-4b27-9e6d-c2a7f0b4e913"
RAM_EXTENT = {"decrease": 0x1F3A1, "populate": 0x1F3A1, "populate-2m": 0x1F200}   # the extent's first GFN in gpu-a
DOM0_CELL = "cells/present/dom0-foreign-map-window"
#: the peer qube and the context's peer_cmd: lend-guest's peer form, `<peer_cmd> <op> <domid> <gfn>` (isolation.s08)
PEER, PEER_DOM, PEER_CMD = "lend-peer", 8, "/usr/local/bin/lend-guest hcall"
PEER_CELLS = [(state, op, target) for state in FLAGS["matrix"] for op in OPS["peer"] for target in ("window", "ram")]
#: the context's tools.s10_set_target (lend-qa's set-target-only s10-domctl) and its usage, as in m_s10
HELPER, USAGE = "/usr/libexec/lend-qa/s10-domctl", "usage: s10-domctl set-target LENDER TARGET\n"
#: the records of isolation.set_target for the peer: both XenStore names, then set-target
SET_TARGET_RECORDS = ("peer/lender-name", "peer/borrower-name", "peer/set-target")
#: the case's section of the context file, which collect copies to private/context.json
CONTEXT = {"borrower": "gpu-a", "slot": 1, "ram_gfn": f"{RAM_GFN:#x}", "peer": PEER, "peer_cmd": PEER_CMD,
           "assignable_bdf": "0000:7e:00.3", "window_lender_unit": "xen-vhost-frontend@{xid}.service",
           "assigned_borrower": "lend-assigned", "expect": {}}
ATTACH_BDF, ASSIGNED_BDF = (0, 0x7E, 0, 3), (0, 0x7E, 0, 4)


def _peer_argv(op: str, gfn: int, cmd: str = PEER_CMD) -> list[str]:
    """collect's argv for a peer cell: Collector.vm as root in the peer, `<peer_cmd> <op> <borrower domid> <gfn>`"""
    return ["qvm-run", "-p", "--no-gui", "-u", "root", PEER, f"{cmd} {op} 7 {gfn:#x}"]


def _cell(cd: CaseDir, obs: str, actor: str, op: str, target: str, t0: int) -> int:
    window = target == "window"
    gfn = WINDOW_GFN if window else RAM_GFN
    if actor == "peer":                            # lend-guest's peer form: lend-probe's FOREIGN line, or HCALL
        line = (f"FOREIGN dom=7 gfn={gfn:#x} {FOREIGN_RESULT[target]}" if op == "foreign-map"
                else f"HCALL op={op} dom=7 gfn={gfn:#x} {GRANT_RESULT[target]}")
        where, argv, took = f"vm:{PEER}", _peer_argv(op, gfn), 412 * MS if op == "foreign-map" else 398 * MS
    elif actor == "dom0":                          # lend-probe, the request on its stdin
        line = f"FOREIGN dom=7 gfn={gfn:#x} {FOREIGN_RESULT[target]}"
        where, argv, took = "dom0", ["lend-probe"], 31 * MS
    else:                                          # lend-guest hcall: no CPU access to the window, raw results
        line = f"HCALL op={op} page=0 target={target} {BORROWER[target][op]}"
        where, argv, took = "vm:gpu-a", ["lend-guest", "hcall", op, "0", target], 398 * MS
    cd.cmd(obs, argv, where, 0, line + "\n", "", t0, t0 + took)
    return t0 + took


def _peer_target(cd: CaseDir, t: int) -> int:
    """isolation.peer_target before the matrix: the helper's usage (exit 2), the peer started and its domid read, then
    set_target: XenStore names d8 lend-peer and d7 gpu-a, and s10-domctl makes d8 the device model of d7"""
    for obs, argv, rc, out, err, took in (
            ("preflight/s10-domctl", [HELPER], 2, "", USAGE, 3 * MS),
            ("peer/start", ["qvm-start", "--skip-if-running", PEER], 0, "", "", 2870 * MS),
            ("peer/xid", ["xl", "domid", PEER], 0, f"{PEER_DOM}\n", "", 9 * MS),
            ("peer/lender-name", ["xenstore-read", f"/local/domain/{PEER_DOM}/name"], 0, f"{PEER}\n", "", 5 * MS),
            ("peer/borrower-name", ["xenstore-read", "/local/domain/7/name"], 0, "gpu-a\n", "", 5 * MS),
            ("peer/set-target", [HELPER, "set-target", str(PEER_DOM), "7"], 0, f"SET_TARGET lender={PEER_DOM} target=7\n",
             "", 4 * MS)):
        cd.cmd(obs, argv, "dom0", rc, out, err, t, t + took)
        t += took + 15 * MS
    return t


def _tot_pages(cd: CaseDir, obs: str, t0: int) -> int:
    """collect's dom0 read of gpu-a's tot_pages next to a RAM copy-in cell (xen.lowlevel.xc domain_getinfo)."""
    cd.cmd(obs, ["python3", "-c", DOMINFO, "7"], "dom0", 0, f"DOMINFO dom=7 tot_pages={TOT_PAGES}\n", "", t0, t0 + 64 * MS)
    return t0 + 84 * MS


def _xentrace(cd: CaseDir, rel: str, t0: int, t1: int) -> None:
    """collect's records of the xentrace runs for <rel>.bin (R6-R53, qa round 6): the one that turns tracing on (-D -x,
    stopped about a second after its evtmask line), then the one that wrote <rel>.bin, without -D; each exits 0 when
    collect stops it with SIGINT"""
    cd.cmd(rel + "-arm-xentrace", ["xentrace", "-D", "-x", "-e", "0x0010f000", "-S", "256", rel + "-arm.bin"], "dom0", 0,
           "", "change evtmask to 0x10f000\n", t0 - 1_100 * MS, t0 - 40 * MS)
    cd.cmd(rel + "-xentrace", ["xentrace", "-e", "0x0010f000", "-S", "256", rel + ".bin"], "dom0", 0, "",
           "change evtmask to 0x10f000\n", t0, t1)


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
    del b_info["type.pvh"]
    if kind == "hvm":
        for key in ("kernel", "cmdline", "ramdisk"):
            del b_info[key]
        b_info.update({"device_model_version": "qemu_xen", "device_model_stubdomain_override": "True",
                       "type.hvm": {"pae": "True", "acpi": "True", "nographic": "True", "vga": {"kind": "none"}}})
    else:
        b_info["type.pv"] = {"e820_host": "True"}
    config["pcidevs"] = _pcidevs()
    return json.dumps(listing, indent=4) + "\n"


def _pcidevs() -> list[dict]:
    """lend-assigned's PCI device, as `xl list -l` lists it"""
    dom, bus, dev, fn = ASSIGNED_BDF
    return [{"func": fn, "dev": dev, "bus": bus, "domain": dom, "permissive": "True"}]


def _borrower_config(path: Path, edit) -> None:
    """R6-R60: the borrower's `xl list -l` with edit() applied to its libxl configuration"""
    listing = json.loads(path.read_text())
    edit(listing[0]["config"])
    path.write_text(json.dumps(listing, indent=4) + "\n")


# `xl info` (tools/xl/xl_info.c output_physinfo), the lines around virt_caps, which names hap: the host has HAP
XL_INFO = ("host                   : dom0\n"
           "release                : 6.17.9-1.qubes.fc41.x86_64\n"
           "machine                : x86_64\n"
           "nr_cpus                : 16\n"
           "virt_caps              : pv hvm hvm_directio pv_directio hap shadow iommu_hap_pt_share gnttab-v1 gnttab-v2\n"
           "total_memory           : 64671\n"
           "xen_major              : 4\n"
           "xen_minor              : 19\n"
           "xen_commandline        : placeholder console=none dom0_mem=min:1024M dom0_mem=max:4096M ucode=scan "
           "smt=off gnttab_max_frames=2048 gnttab_max_maptrack_frames=4096 conring_size=32M\n")


def _virtio(dom: int) -> list[tuple[str, str]]:
    v = f"/local/domain/0/backend/virtio/{dom}"
    return [(v, ""), (v + "/0", ""), (v + "/0/shm_base", "0x140000000"), (v + "/0/shm_size", "0x40000000"),
            (v + "/0/state", "4"), (v + "/0/type", "virtio,device16")]


def _pci_backend(dom: int, name: str) -> list[tuple[str, str]]:
    """`xenstore-ls -f /local/domain/0/backend/pci/<dom>`: lend-assigned's PCI device in the pci backend of a device
    model stub domain, with the keys Qubes R4.3's libxl writes (R6-R74)"""
    b, bdf = f"/local/domain/0/backend/pci/{dom}/0", "%04x:%02x:%02x.%01x" % ASSIGNED_BDF
    return [(b, ""), (b + "/frontend", f"/local/domain/{dom}/device/pci/0"), (b + "/frontend-id", str(dom)),
            (b + "/online", "1"), (b + "/state", "4"), (b + "/domain", name), (b + "/key-0", bdf), (b + "/dev-0", bdf),
            (b + "/opts-0", "msitranslate=0,power_mgmt=0,permissive=0,rdm_policy=strict"), (b + "/state-0", "3"),
            (b + "/num_devs", "1"), (b + "/vdev-0", "0000:00:00.00"), (b + "/root-0", "0000:00"), (b + "/root_num", "1")]


def _assigned_table(ns: int) -> tuple[str, int]:
    """lend-assigned's table in an 'o' dump: its PCI device gives it an IOMMU context (R6-R74); the header and the
    first leaves"""
    lines = [f"AMD IOMMU d{ASSIGNED_DOM} table has 4 levels",
             *(f"  dfn: {dfn:08x}  mfn: {0x3A0400 + dfn:08x}  rw" for dfn in range(4))]
    return "".join(txt.xen_line(ns + 1_700 * i, line) for i, line in enumerate(lines)), ns + 1_700 * len(lines)


def _backends() -> list[tuple[str, str]]:
    """`xenstore-ls -f /local/domain/0/backend`: dom0's block backends, the virtio GPU of gpu-a (dom 7), and the pci
    backend of lend-assigned's stub domain (dom 12) only."""
    nodes = [("/local/domain/0/backend", ""), ("/local/domain/0/backend/vbd", "")]
    for d in (1, 2, 3, 7, 8, ASSIGNED_DOM):
        b = f"/local/domain/0/backend/vbd/{d}/51712"
        nodes += [(f"/local/domain/0/backend/vbd/{d}", ""), (b, ""), (b + "/frontend", f"/local/domain/{d}/device/vbd/51712"),
                  (b + "/state", "4")]
    return nodes + [("/local/domain/0/backend/virtio", ""), *_virtio(7), ("/local/domain/0/backend/pci", ""),
                    (f"/local/domain/0/backend/pci/{ASSIGNED_STUB}", ""), *_pci_backend(ASSIGNED_STUB, "lend-assigned-dm")]


def generate(fixtures: Path) -> None:
    root = fixtures / "positive" / CASE / "basic"
    cd = CaseDir(root, CASE, FLAGS, ARGV)
    cd.expect({})
    cd.file("context.json", json.dumps(CONTEXT, indent=1) + "\n")
    clk = sim.Clocks(-1_870_412, 11_482_337_190)
    # Xen's console ring as each xl dmesg prints it, oldest first: an earlier crash excerpt, then collect's dumps
    ring = [txt.crash_excerpt(clk.xen(3_687_400_000_000), 13, 0, 3, WINDOW_GFN, "write", 0x401C3E, 0x7FFD9B2E1478)]
    dumps: dict[str, tuple[str, str, str, str, int]] = {}

    def iommu_dump(phase: str, t: int) -> int:
        """collect's IOMMU dump (R6-C3, C4): `xl debug-keys hoh`, then `xl dmesg` of the whole ring"""
        cd.cmd(f"iommu/{phase}-keys", ["xl", "debug-keys", "hoh"], "dom0", 0, "", "", t, t + 140 * MS)
        opening, ns_listed = txt.key_handlers(clk.xen(t + 20 * MS))
        dump1, ns = txt.amd_iommu_dump(ns_listed + 30 * US, 1, 0x19000, 0x1A0000)
        dump3, ns = txt.amd_iommu_dump(ns + 40 * US, 3, 0x12C00, 0x2C0000)
        dump11, ns = _assigned_table(ns + 40 * US)
        closing, _ = txt.key_handlers(ns + 20 * US)
        dumps[phase] = ("".join(ring), opening, dump1 + dump3 + dump11, closing, ns_listed)
        ring.append(opening + dump1 + dump3 + dump11 + closing)
        cd.cmd(f"iommu/{phase}", ["xl", "dmesg"], "dom0", 0, "".join(ring), "", t + 150 * MS, t + 330 * MS)
        return t + 400 * MS

    # R6-C4 preflight, collect's first step: Xen's command line asks for a 32 MiB ring, and one dump kept both markers
    t = 3_688_000_000_000
    cd.cmd("preflight/xl-info", ["xl", "info"], "dom0", 0, XL_INFO, "", t, t + 40 * MS)
    iommu_dump("preflight", t + 100 * MS)
    sim.borrower_facts(cd, "gpu-a", 3_690_000_000_000)
    rng = random.Random(0x808)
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
    t = iommu_dump("present", tg + 60 * MS)   # R6-C3: the tables while the 16 pages are lent
    # R6-R59: collect reads the borrower's hugetlb pool before the matrix; the populate-2m RAM cells map its one page
    cd.cmd("borrower/hugepages", ["qvm-run", "-p", "--no-gui", "-u", "root", "gpu-a",
                                  "grep -E '^HugePages_(Total|Free|Rsvd):' /proc/meminfo"], "vm:gpu-a", 0,
           "HugePages_Total:       1\nHugePages_Free:        1\nHugePages_Rsvd:        0\n", "", t, t + 85 * MS)
    t = _peer_target(cd, t + 100 * MS)

    # the matrix: present cells, the lender's mprotect revoke, revoked cells
    t += 40 * MS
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
    # set-target cannot be undone: collect destroys the peer after the matrix while XenStore still names it so
    cd.cmd("peer/end-name", ["xenstore-read", f"/local/domain/{PEER_DOM}/name"], "dom0", 0, f"{PEER}\n", "", t, t + 5 * MS)
    cd.cmd("peer/destroy", ["xl", "destroy", str(PEER_DOM)], "dom0", 0, "", "", t + 20 * MS, t + 1400 * MS)
    t += 1420 * MS
    cd.file("cells.tsv", "".join(rows))
    _xentrace(cd, "matrix-xen-trace", m0, t + 10 * MS)
    cd.file("matrix-xen-trace.bin", x.encode())
    cd.file("matrix/linux-trace.txt", lm.render())
    # R6-C3: the tables after the revocation, before the holder's READBACK
    t = holder.exch(iommu_dump("revoked", t + 30 * MS), f"readback x {GEN}",
                    [f"READBACK name=x gen={GEN} pages={PAGES} bad=0 first_bad=-1"], took=2 * MS) + 50 * MS
    ns_listed = dumps["present"][4]
    shared = txt.xen_line(ns_listed + 10 * US, "d7 sharing page tables")
    orphan = txt.xen_line(ns_listed + 10 * US, "  dfn: 00140000  mfn: 0021c3a7  rw")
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
    # R6-R74: Qubes gives lend-assigned's device to its stub domain, whose pci backend holds it; `xl pci-list` lists none
    cd.cmd("assign-pci-list", ["xl", "pci-list", str(ASSIGNED_DOM)], "dom0", 0, txt.pci_list([]), "", t, t + 50 * MS)
    t += 60 * MS
    cd.cmd("assign-dm-domid", ["xenstore-read", f"/local/domain/{ASSIGNED_DOM}/image/device-model-domid"], "dom0", 0,
           f"{ASSIGNED_STUB}\n", "", t, t + 6 * MS)
    t += 20 * MS
    cd.cmd("assign-pci-backend", ["xenstore-ls", "-f", f"/local/domain/0/backend/pci/{ASSIGNED_STUB}"], "dom0", 0,
           txt.xenstore_ls(_pci_backend(ASSIGNED_STUB, "lend-assigned-dm")), "", t, t + 8 * MS)
    t += 40 * MS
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
    _negatives(fixtures, x, lm, dumps, shared, orphan)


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


def _argv(path: Path, argv: list[str]) -> None:
    """the record of another command, as collect writes it"""
    record = json.loads(path.read_text())
    record["argv"] = argv
    path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")


def _mono(path: Path, key: str) -> int:
    return json.loads(path.read_text())[key]


def _timed_out(path: Path) -> None:
    """A command record as collect writes it when the command times out: no exit status, the exception named."""
    rec = json.loads(path.read_text())
    rec["rc"], rec["error"] = None, f"TimeoutExpired({rec['argv']!r}, 1800)"
    path.write_text(json.dumps(rec, indent=1) + "\n")


def _negatives(fixtures: Path, x: xt.XenTrace, lm: tf.TraceText, dumps: dict[str, tuple[str, str, str, str, int]],
               shared: str, orphan: str) -> None:
    def priv(d: Path) -> Path:
        return d / "private"

    before, opening, tables, closing, _ = dumps["present"]   # the present dump: the ring before it, then its parts
    _, _, pre_tables, pre_closing, _ = dumps["preflight"]

    revoke = [r for r in x.recs if r.tags.get("lease") == 23 and r.tags.get("epoch") == 1]
    # R6-R53 (qa round 6): a matrix whose traces both lack an operation, as privcmd and Xen would show it, not a capture
    # gap: the matrix's Linux trace without its revoke, or with no privcmd event at all
    unrevoked = [e for e in lm.entries if not (e.text.startswith("privcmd_lend_revoke:") and e.tags.get("epoch") == 1)]
    assert len(unrevoked) == len(lm.entries) - 1
    # every check that binds each cell (s08.cell_record) fails on an unbound or missing peer cell; window-absent or
    # ram-control-succeeds on its target
    every_cell = ["matrix-complete", "no-ioreq-during-matrix", "peer-set-target", "revoked-state-traced", "window-bytes-intact"]
    window_cell, ram_cell = sorted(every_cell + ["window-absent"]), sorted(every_cell + ["ram-control-succeeds"])

    def set_target_late(d: Path) -> None:
        first = _mono(priv(d) / "cells/present/peer-grant-map-window.cmd.json", "t0_mono_ns")
        _shift(priv(d) / "peer/set-target.cmd.json", first - _mono(priv(d) / "peer/set-target.cmd.json", "t0_mono_ns") + MS)

    def end_name_early(d: Path) -> None:
        last = _mono(priv(d) / "cells/revoked/peer-foreign-map-ram.cmd.json", "t1_mono_ns")
        _shift(priv(d) / "peer/end-name.cmd.json", last - _mono(priv(d) / "peer/end-name.cmd.json", "t0_mono_ns") - MS)

    for defect, description, must_fail, mutate in (
        ("missing-output", f"{DOM0_CELL}.stdout (dom0 foreign-map of the present window page) is removed",
         ["matrix-complete"], lambda d: (priv(d) / f"{DOM0_CELL}.stdout").unlink()),
        ("dom0-maps-lent", "the dom0 foreign-map of the present window page reports result=ok", ["window-absent"],
         lambda d: (priv(d) / f"{DOM0_CELL}.stdout").write_text(f"FOREIGN dom=7 gfn={WINDOW_GFN:#x} result=ok\n")),
        ("window-bytes-changed", "holder.session.tsv: the lender's readback after the matrix finds page 0 changed",
         ["window-bytes-intact"],
         lambda d: _sub(priv(d) / "holder.session.tsv", f"pages={PAGES} bad=0 first_bad=-1",
                        f"pages={PAGES} bad=1 first_bad=0")),
        ("ram-populate-first", "the present populate-2m RAM control populated before it decreased "
         "(steps=populate,decrease)", ["ram-decrease-before-populate"],
         lambda d: _sub(priv(d) / "cells/present/borrower-populate-2m-ram.stdout", "steps=decrease:1,populate:1",
                        "steps=populate:1,decrease:1")),
        ("iommu-shared-tables", "iommu/present.stdout: after the dump's opening marker Xen reports `d7 sharing page "
         "tables` for the borrower", ["no-iommu-leaf"],
         lambda d: (priv(d) / "iommu/present.stdout").write_text(before + opening + shared + tables + closing)),
        ("iommu-keys-failed", "iommu/present-keys.cmd.json: `xl debug-keys hoh` exited 1, so xl dmesg holds no dump of "
         "the present state", ["no-iommu-leaf"],
         lambda d: _sub(priv(d) / "iommu/present-keys.cmd.json", '"rc": 0', '"rc": 1')),
        ("iommu-no-table-header", "iommu/present.stdout: between its markers the present dump lists no IOMMU table, "
         "which lend-qa c79183a's no-iommu-leaf accepted (R6-C3)", ["no-iommu-leaf"],
         lambda d: (priv(d) / "iommu/present.stdout").write_text(before + opening + closing)),
        ("conring-unset", "preflight/xl-info.stdout: the Xen command line sets no conring_size, so Xen keeps its "
         "default console ring (R6-C4)", ["iommu-preflight"],
         lambda d: _sub(priv(d) / "preflight/xl-info.stdout", " conring_size=32M", "")),
        ("conring-16m", "preflight/xl-info.stdout: conring_size=16M, less than the 32 MiB a dump of the target's "
         "passthrough qubes needs (R6-C4)", ["iommu-preflight"],
         lambda d: _sub(priv(d) / "preflight/xl-info.stdout", "conring_size=32M", "conring_size=16M")),
        ("conring-twice", "preflight/xl-info.stdout: two conring_size= tokens, 16M then 32M; Xen takes the last, verify "
         "takes exactly one (R6-R1)", ["iommu-preflight"],
         lambda d: _sub(priv(d) / "preflight/xl-info.stdout", "conring_size=32M", "conring_size=16M conring_size=32M")),
        ("conring-no-unit", "preflight/xl-info.stdout: conring_size=32768, which Xen reads as KiB; verify takes only "
         "<decimal><K|M|G> (R6-R1)", ["iommu-preflight"],
         lambda d: _sub(priv(d) / "preflight/xl-info.stdout", "conring_size=32M", "conring_size=32768")),
        ("conring-4g", "preflight/xl-info.stdout: conring_size=4G, which Xen 4.19 refuses as above UINT32_MAX, so its "
         "16 KiB ring stays (R6-R1)", ["iommu-preflight"],
         lambda d: _sub(priv(d) / "preflight/xl-info.stdout", "conring_size=32M", "conring_size=4G")),
        ("conring-bare-after", "preflight/xl-info.stdout: conring_size=32M, then a bare conring_size, which Xen reads as "
         "a size of 0, so its 16 KiB ring stays (R6-R14)", ["iommu-preflight"],
         lambda d: _sub(priv(d) / "preflight/xl-info.stdout", "conring_size=32M", "conring_size=32M conring_size")),
        ("conring-no-after", "preflight/xl-info.stdout: conring_size=32M, then no-conring_size, which Xen also reads as "
         "a size of 0 (R6-R14)", ["iommu-preflight"],
         lambda d: _sub(priv(d) / "preflight/xl-info.stdout", "conring_size=32M", "conring_size=32M no-conring_size")),
        ("preflight-opening-marker-lost", "iommu/preflight.stdout: the console ring dropped the dump's start, its "
         "opening 'h' marker with it (R6-C4)", ["iommu-preflight"],
         lambda d: (priv(d) / "iommu/preflight.stdout").write_text(pre_tables + pre_closing)),
        ("peer-cleanup-exit-0", "cells/present/peer-grant-map-window.stdout: after the op the peer could not clear its "
         "grant entry (CLEANUP step=grant-ref rc=-16), although lend-guest exited 0 (R6-C8)", window_cell,
         lambda d: (lambda p: p.write_text(p.read_text() + "CLEANUP step=grant-ref rc=-16\n"))(
             priv(d) / "cells/present/peer-grant-map-window.stdout")),
        ("attach-refused-elsewhere", "open-then-assign.stderr: xl pci-attach failed because the device was not "
         "assignable, not for want of an IOMMU", ["open-then-assign-refused"],
         lambda d: (priv(d) / "open-then-assign.stderr").write_text(
             "libxl: error: libxl_pci.c:1582:libxl__device_pci_add: Domain 7:PCI device 0:7e:0.3 is not assignable\n")),
        ("no-assignable-device", "assignable.stdout is empty: the host has no assignable PCI device",
         ["open-then-assign-refused"], lambda d: (priv(d) / "assignable.stdout").write_text("")),
        ("open-refused-eperm", "assign-then-open.session.tsv: the OPEN on the assigned borrower failed with EPERM, "
         "not EOPNOTSUPP", ["assign-then-open-refused"],
         lambda d: _sub(priv(d) / "assign-then-open.session.tsv", "errno=EOPNOTSUPP", "errno=EPERM")),
        ("orphan-iommu-leaf", "iommu/present.stdout: an IOMMU page-table leaf follows the opening marker with no table "
         "header naming its domain", ["iommu-walk-excerpt"],
         lambda d: (priv(d) / "iommu/present.stdout").write_text(before + opening + orphan + tables + closing)),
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
        ("assign-borrower-pv", "assign-xl-list.stdout: the assigned borrower is a PV domain (a PV sys-net), which "
         "lend_borrower_check() refuses for !hap_enabled() before is_iommu_enabled() (review F3)",
         ["assign-then-open-refused"], lambda d: (priv(d) / "assign-xl-list.stdout").write_text(_assigned_config("pv"))),
        ("attach-other-guest", "open-then-assign.cmd.json: xl pci-attach ran against sys-firewall, a guest without an "
         "IOMMU context, not against the borrower that holds the window (review F3)", ["open-then-assign-refused"],
         lambda d: _sub(priv(d) / "open-then-assign.cmd.json", '"gpu-a"', '"sys-firewall"')),
        ("attach-pci-list-failed", "open-then-assign-pci-list.cmd.json: `xl pci-list` after the attach exited 1, so its "
         "empty output shows nothing", ["open-then-assign-refused"],
         lambda d: _sub(priv(d) / "open-then-assign-pci-list.cmd.json", '"rc": 0', '"rc": 1')),
        ("matrix-xentrace-failed", "matrix-xen-trace-xentrace.cmd.json: xentrace exited 1 during the matrix, so its trace "
         "may miss the cells after it failed", ["no-ioreq-during-matrix"],
         lambda d: _sub(priv(d) / "matrix-xen-trace-xentrace.cmd.json", '"rc": 0', '"rc": 1')),
        ("present-trace-stopped-early", "present/xen-trace-xentrace.cmd.json: xentrace stopped when make-present started, "
         "so a revoke during the reads would be missing", ["present-state-traced"], _stopped_before),
        ("xl-list-other-domain", "xl-list.stdout: `xl list -l` described sys-firewall (dom 2), not the borrower whose "
         "window the holder opened", ["no-iommu-leaf"],
         lambda d: (priv(d) / "xl-list.stdout").write_text(
             txt.xl_list_long(2, "sys-firewall", OTHER_UUID, 2, 1024000, 1024000))),
        ("borrower-pcidevs", "xl-list.stdout: the borrower's configuration sets no passthrough but lists a PCI device, so "
         "libxl creates it with an IOMMU context (R6-R60)", ["no-iommu-leaf"],
         lambda d: _borrower_config(priv(d) / "xl-list.stdout", lambda c: c.update(pcidevs=_pcidevs()))),
        ("borrower-passthrough-enabled", "xl-list.stdout: the borrower's configuration sets passthrough enabled, which "
         "gives it an IOMMU context (R6-R60)", ["no-iommu-leaf"],
         lambda d: _borrower_config(priv(d) / "xl-list.stdout", lambda c: c["c_info"].update(passthrough="enabled"))),
        ("cell-other-op", "cells/present/borrower-copy-in-window.cmd.json: the copy-in cell's record ran lend-guest's "
         "copy-out, whose documented window result is the same -EFAULT (D2, qa round 5)", ["matrix-complete", "window-absent"],
         lambda d: _sub(priv(d) / "cells/present/borrower-copy-in-window.cmd.json", '"copy-in",', '"copy-out",')),
        ("iommu-read-before-keys", "iommu/present.cmd.json: xl dmesg was started 10 ms before `xl debug-keys hoh` "
         "returned, so the dump in it may not be complete (D2, qa round 5; R5 D3, qa round 6: both inside the present "
         "window)", ["no-iommu-leaf", "iommu-walk-excerpt"],
         lambda d: _shift(priv(d) / "iommu/present.cmd.json", -20 * MS)),
        ("assign-uuid-after-early", "assign-uuid-after.cmd.json: /local/domain/<xid>/vm was read 'after' before "
         "assign-then-open ran (D2, qa round 5)", ["assign-then-open-refused"],
         lambda d: _shift(priv(d) / "assign-uuid-after.cmd.json", -100 * MS)),
        ("peer-grant-map-window-leak", "cells/revoked/peer-grant-map-window.stdout: the peer's map of the borrower's grant "
         "of the lent page succeeded (status GNTST_okay): a leak", ["window-absent"],
         lambda d: _sub(priv(d) / "cells/revoked/peer-grant-map-window.stdout", "status=-9", "status=0")),
        ("peer-grant-ram-fails", "cells/present/peer-grant-copy-ram.stdout: the peer's grant copy of ordinary RAM failed "
         "(status -1, GNTST_general_error)", ["ram-control-succeeds"],
         lambda d: _sub(priv(d) / "cells/present/peer-grant-copy-ram.stdout", "status=0", "status=-1")),
        ("peer-foreign-ram-eperm", "cells/revoked/peer-foreign-map-ram.stdout: the peer's foreign map of ordinary RAM got "
         "EPERM, as for a peer that is not the borrower's device model", ["ram-control-succeeds"],
         lambda d: _sub(priv(d) / "cells/revoked/peer-foreign-map-ram.stdout", "frame_err=0 result=ok",
                        "frame_err=-1 result=error errno=EPERM")),
        ("peer-setup-exit-0", "cells/present/peer-grant-copy-window.stdout: the peer's grant-ref step failed, so it issued no "
         "grant op, although lend-guest exited 0: a missing observation, not a judged one", window_cell,
         lambda d: (priv(d) / "cells/present/peer-grant-copy-window.stdout").write_text(
             f"HCALL op=grant-copy dom=7 gfn={WINDOW_GFN:#x} setup=grant-ref errno=EBUSY\n")),
        ("peer-ram-other-gfn", "cells/revoked/peer-grant-copy-ram.stdout: the peer's line names another RAM GFN than the "
         "one collect asked for", ram_cell,
         lambda d: _sub(priv(d) / "cells/revoked/peer-grant-copy-ram.stdout", f"gfn={RAM_GFN:#x}", f"gfn={RAM_GFN + 0x10:#x}")),
        ("peer-helper-more-ops", "preflight/s10-domctl.stderr: the staged s10-domctl's usage also offers create",
         ["peer-set-target"], lambda d: (priv(d) / "preflight/s10-domctl.stderr").write_text(
             USAGE + "       s10-domctl create --domid N CONFIG.json\n")),
        ("peer-name-other", "peer/lender-name.stdout: right before set-target XenStore named the peer's domid sys-firewall",
         ["peer-set-target"], lambda d: (priv(d) / "peer/lender-name.stdout").write_text("sys-firewall\n")),
        ("peer-set-target-other-domain", "peer/set-target.stdout: s10-domctl made d8 the device model of dom 11, not of "
         "the borrower", ["peer-set-target"],
         lambda d: (priv(d) / "peer/set-target.stdout").write_text(f"SET_TARGET lender={PEER_DOM} target=11\n")),
        ("peer-set-target-late", "peer/set-target.cmd.json: set-target ran after the first peer cell had started",
         ["peer-set-target"], set_target_late),
        ("peer-end-name-other", "peer/end-name.stdout: after the matrix XenStore named d8 sys-usb, yet collect destroyed d8",
         ["peer-set-target"], lambda d: (priv(d) / "peer/end-name.stdout").write_text("sys-usb\n")),
        ("peer-end-name-early", "peer/end-name.cmd.json: the peer's end name was read before the last peer cell ended",
         ["peer-set-target"], end_name_early),
    ):
        make_negative(fixtures, CASE, "basic", defect, description, must_fail, mutate)
    ram_files = sorted(str(path.relative_to(fixtures / "positive" / CASE / "basic"))
                       for path in (fixtures / "positive" / CASE / "basic" / "private").rglob("*")
                       if path.is_file() and f"{RAM_GFN:#x}" in path.read_text(errors="replace"))

    def ram_in_window(d: Path) -> None:
        """R5 D3 (qa round 6): the context's ram_gfn lies inside the borrower's window, past its slot, so each RAM
        control (every peer and dom0 cell on `ram`) was given that GFN and names it; their results are RAM's"""
        old, new = f"{RAM_GFN:#x}", f"{WINDOW_GFN + 0x100:#x}"
        for rel in ram_files:
            path = d / rel
            path.write_text(path.read_text().replace(f'"{old}"', f'"{new}"').replace(f" 7 {old}", f" 7 {new}")
                            .replace(f"gfn={old} ", f"gfn={new} "))
    make_negative(fixtures, CASE, "basic", "peer-ram-maps-window",
                  "context.json's ram_gfn lies inside the borrower's window, past its slot: the peer's and dom0's RAM "
                  "controls mapped a GFN of the window, with RAM's results (review F2; R5 D3, qa round 6)",
                  ["ram-control-succeeds"], ram_in_window, files=ram_files)
    matrix_traces = ["private/matrix-xen-trace.bin", "private/matrix/linux-trace.txt"]
    make_negative(fixtures, CASE, "basic", "revoke-not-traced",
                  "matrix-xen-trace.bin has no revoke chunk of the lent pages, and the matrix's Linux trace no revoke of "
                  "them: the revoked cells met present pages", ["revoked-state-traced"],
                  lambda d: ((priv(d) / "matrix-xen-trace.bin").write_bytes(x.encode([r for r in x.recs if r not in revoke])),
                             (priv(d) / "matrix/linux-trace.txt").write_text(lm.render(unrevoked))), files=matrix_traces)
    make_negative(fixtures, CASE, "basic", "matrix-trace-empty",
                  "matrix-xen-trace.bin is empty and the matrix's Linux trace holds no privcmd event: nothing was traced "
                  "while the matrix ran", ["no-ioreq-during-matrix"],
                  lambda d: ((priv(d) / "matrix-xen-trace.bin").write_bytes(b""),
                             (priv(d) / "matrix/linux-trace.txt").write_text(lm.render([]))), files=matrix_traces)
    make_negative(fixtures, CASE, "basic", "present-trace-empty",
                  "present/xen-trace.bin is empty while the present phase's Linux trace shows its faults: a capture gap "
                  "(R6-R53)", ["trace-covers-operation"], lambda d: (priv(d) / "present/xen-trace.bin").write_bytes(b""))

    # R6-R74: assign-then-open-refused's assignment evidence, bound to dom 11 and to the time before its RESTRICT
    backend = [f"private/assign-pci-backend.{part}" for part in ("cmd.json", "stdout", "stderr")]
    last = "private/iommu/revoked.stdout"
    _, _, last_tables, _, _ = dumps["revoked"]
    table = last_tables[last_tables.rindex("\n", 0, last_tables.index(f"AMD IOMMU d{ASSIGNED_DOM} table")) + 1:]

    def no_backend(d: Path) -> None:
        """lend-assigned-dm has no pci backend: xenstore-ls exits 1 (err(), tools/xenstore/xenstore_client.c)"""
        _sub(priv(d) / "assign-pci-backend.cmd.json", '"rc": 0', '"rc": 1')
        (priv(d) / "assign-pci-backend.stdout").write_text("")
        (priv(d) / "assign-pci-backend.stderr").write_text(
            f"xenstore-ls: xs_directory (/local/domain/0/backend/pci/{ASSIGNED_STUB}): No such file or directory\n")

    def after_open(d: Path, names: list[str]) -> None:
        late = (_mono(priv(d) / "assign-then-open.cmd.json", "t1_mono_ns") + MS
                - _mono(priv(d) / f"{names[0]}.cmd.json", "t0_mono_ns"))
        for name in names:
            _shift(priv(d) / f"{name}.cmd.json", late)

    def other_backend(d: Path) -> None:
        _argv(priv(d) / "assign-pci-backend.cmd.json", ["xenstore-ls", "-f", f"/local/domain/0/backend/pci/{UNRELATED_DOM}"])
        (priv(d) / "assign-pci-backend.stdout").write_text(txt.xenstore_ls(_pci_backend(UNRELATED_DOM, "sys-usb-dm")))

    def every_backend(d: Path) -> None:
        """R6-R75: assign-dm-domid read an empty value, and assign-pci-backend listed /local/domain/0/backend/pci/, the
        parent of every domain's pci backend, which holds sys-usb-dm's (dom 13) alone"""
        (priv(d) / "assign-dm-domid.stdout").write_text("\n")
        _argv(priv(d) / "assign-pci-backend.cmd.json", ["xenstore-ls", "-f", "/local/domain/0/backend/pci/"])
        (priv(d) / "assign-pci-backend.stdout").write_text(txt.xenstore_ls(_pci_backend(UNRELATED_DOM, "sys-usb-dm")))

    other_table = table.replace(f"AMD IOMMU d{ASSIGNED_DOM} table", f"AMD IOMMU d{UNRELATED_DOM} table")
    for defect, description, must_fail, mutate, files in (
        ("assign-no-evidence", "assign-pci-list.stdout is empty, lend-assigned-dm has no pci backend, and the last "
         "IOMMU dump has no table of dom 11: nothing shows a device assigned to it (R6-R74)", ["assign-then-open-refused"],
         lambda d: (no_backend(d), _sub(priv(d) / "iommu/revoked.stdout", table, "")), [*backend, last]),
        ("assign-table-other-domain", "the last IOMMU dump has a table of dom 13, not of the assigned borrower dom 11, "
         "and lend-assigned-dm has no pci backend (R6-R74)", ["assign-then-open-refused"],
         lambda d: (no_backend(d), _sub(priv(d) / "iommu/revoked.stdout", table, other_table)), [*backend, last]),
        ("assign-backend-other-domain", "assign-pci-backend lists the pci backend of dom 13, not of dom 11's stub domain "
         "dom 12, and the last IOMMU dump has no table of dom 11 (R6-R74)", ["assign-then-open-refused"],
         lambda d: (other_backend(d), _sub(priv(d) / "iommu/revoked.stdout", table, "")),
         ["private/assign-pci-backend.cmd.json", "private/assign-pci-backend.stdout", last]),
        ("assign-dm-domid-empty", "assign-dm-domid read an empty value, and assign-pci-backend lists "
         "/local/domain/0/backend/pci/, every domain's pci backend, which holds dom 13's device; the last IOMMU dump "
         "has no table of dom 11 (R6-R75)", ["assign-then-open-refused"],
         lambda d: (every_backend(d), _sub(priv(d) / "iommu/revoked.stdout", table, "")),
         ["private/assign-dm-domid.stdout", "private/assign-pci-backend.cmd.json", "private/assign-pci-backend.stdout",
          last]),
        ("assign-backend-after-open", "assign-dm-domid and assign-pci-backend were read after assign-then-open, and the "
         "last IOMMU dump has no table of dom 11 (R6-R74)", ["assign-then-open-refused"],
         lambda d: (after_open(d, ["assign-dm-domid", "assign-pci-backend"]), _sub(priv(d) / "iommu/revoked.stdout", table, "")),
         ["private/assign-dm-domid.cmd.json", "private/assign-pci-backend.cmd.json", last]),
        ("assign-table-after-open", "iommu/revoked-keys and iommu/revoked, the last IOMMU dump, were taken after "
         "assign-then-open, and lend-assigned-dm has no pci backend (R6-R74)",
         ["assign-then-open-refused", "iommu-walk-excerpt", "no-iommu-leaf"],
         lambda d: (after_open(d, ["iommu/revoked-keys", "iommu/revoked"]), no_backend(d)),
         ["private/iommu/revoked-keys.cmd.json", "private/iommu/revoked.cmd.json", *backend]),
    ):
        make_negative(fixtures, CASE, "basic", defect, description, must_fail, mutate, files=files)

    peer = "cells/present/peer-grant-map-window"

    def peer_setup(d: Path) -> None:
        (priv(d) / f"{peer}.stdout").write_text(f"HCALL op=grant-map dom=7 gfn={WINDOW_GFN:#x} setup=open errno=EACCES\n")
        _sub(priv(d) / f"{peer}.cmd.json", '"rc": 0', '"rc": 1')

    make_negative(fixtures, CASE, "basic", "peer-grant-setup-exit-1", f"{peer}: lend-guest's peer form could not open "
                  "its device (setup=open errno=EACCES) and exited 1, issuing no grant op (review F2)", ["window-absent"],
                  peer_setup, files=[f"private/{peer}.cmd.json", f"private/{peer}.stdout"])

    # R6-C3, C4: where and whether the dumps were taken, and their markers
    shapes = [f"private/iommu/{state}.stdout" for state in ("present", "revoked")]

    def one_marker(d: Path) -> None:
        for state, path in zip(("present", "revoked"), shapes):
            (d / path).write_text(dumps[state][1] + dumps[state][2])

    make_negative(fixtures, CASE, "basic", "iommu-dumps-one-marker", "iommu/present.stdout and iommu/revoked.stdout: "
                  "each dump in the shape lend-qa c79183a accepted, one 'h' marker before the tables (the ring's oldest "
                  "line) and none after them (R6-C4)", ["no-iommu-leaf", "iommu-walk-excerpt"], one_marker, files=shapes)
    present = sorted(f"private/iommu/{p.name}" for p in (fixtures / "positive" / CASE / "basic" / "private" / "iommu").glob("present*"))
    make_negative(fixtures, CASE, "basic", "no-present-dump", "the present state has no IOMMU dump: lend-qa c79183a's "
                  "collector takes one only after the holder's READBACK (R6-C3)", ["no-iommu-leaf", "iommu-walk-excerpt"],
                  lambda d: [(d / f).unlink() for f in present], files=present)
    timed = ["private/iommu/present-keys.cmd.json", "private/iommu/present.cmd.json"]
    make_negative(fixtures, CASE, "basic", "present-dump-after-readback", "iommu/present-keys and iommu/present were "
                  "taken an hour later, after the holder's READBACK, where c79183a's collector took its only dump (R6-C3)",
                  ["no-iommu-leaf", "iommu-walk-excerpt"],
                  lambda d: [_shift(d / f, 3_600_000 * MS) for f in timed], files=timed)

    def preflight_late(d: Path) -> None:
        late = _mono(priv(d) / "holder.cmd.json", "t0_mono_ns") + 100 * MS - _mono(priv(d) / "iommu/preflight-keys.cmd.json",
                                                                              "t0_mono_ns")
        for name in ("preflight-keys", "preflight"):
            _shift(priv(d) / f"iommu/{name}.cmd.json", late)

    make_negative(fixtures, CASE, "basic", "preflight-after-lending", "iommu/preflight-keys and iommu/preflight were "
                  "taken after the holder's lend session had started (R6-C4)", ["iommu-preflight"], preflight_late,
                  files=["private/iommu/preflight-keys.cmd.json", "private/iommu/preflight.cmd.json"])

    def cell(state: str, op: str, target: str) -> str:
        return f"cells/{state}/peer-{op}-{target}"

    def gfn_of(target: str) -> int:
        return WINDOW_GFN if target == "window" else RAM_GFN

    def old_argv(d: Path) -> None:
        for state, op, target in PEER_CELLS:
            _argv(priv(d) / f"{cell(state, op, target)}.cmd.json",
                  ["sh", "-c", f"echo 'foreign-map 7 {gfn_of(target):#x}' | lend-probe"] if op == "foreign-map"
                  else ["lend-guest", "hcall", op, "0", target])

    def other_tool(d: Path) -> None:
        tool = "/usr/local/lib/lendqa-peer/peer-grant"
        _sub(priv(d) / "context.json", f'"peer_cmd": "{PEER_CMD}"', f'"peer_cmd": "{tool}"')
        for state, op, target in PEER_CELLS:
            _argv(priv(d) / f"{cell(state, op, target)}.cmd.json", _peer_argv(op, gfn_of(target), tool))

    def without(d: Path, names) -> None:
        for name in names:
            for part in ("cmd.json", "stdout", "stderr"):
                (priv(d) / f"{name}.{part}").unlink()

    def no_set_target(d: Path) -> None:
        without(d, SET_TARGET_RECORDS)
        for state, op, target in PEER_CELLS:
            rel, gfn = cell(state, op, target), gfn_of(target)
            (priv(d) / f"{rel}.stdout").write_text(f"FOREIGN dom=7 gfn={gfn:#x} setup=target result=error errno=EPERM\n"
                                                   if op == "foreign-map" else
                                                   f"HCALL op={op} dom=7 gfn={gfn:#x} setup=target errno=EPERM\n")
            _sub(priv(d) / f"{rel}.cmd.json", '"rc": 0', '"rc": 1')

    cmd_files = [f"private/{cell(*c)}.cmd.json" for c in PEER_CELLS]
    every_peer_cell = sorted(set(window_cell + ram_cell))
    for defect, description, must_fail, mutate, files in (
        ("peer-old-argv", "the 12 peer cells' records carry the argv of the fixture before qa round 5 (`lend-guest hcall "
         "<op> 0 <target>`, and lend-probe for foreign-map), which collect never writes for the peer", every_peer_cell,
         old_argv, cmd_files),
        ("peer-other-tool", "private/context.json names another peer tool as peer_cmd, and the 12 peer cells ran it: only "
         "lend-guest's hcall prints the lines S08 judges", every_peer_cell, other_tool, ["private/context.json", *cmd_files]),
        ("peer-set-target-missing", "peer/set-target is missing: no record shows that the peer became the borrower's "
         "device model", ["peer-set-target"],
         lambda d: without(d, ["peer/set-target"]),
         [f"private/peer/set-target.{part}" for part in ("cmd.json", "stderr", "stdout")]),
        ("peer-no-set-target", "a peer that is not the borrower's device model: no set-target records, and every peer "
         "cell stops at step target (EPERM from XSM_TARGET) and exits 1: missing observations, not judged ones",
         every_peer_cell, no_set_target,
         [f"private/{name}.{part}" for name in SET_TARGET_RECORDS for part in ("cmd.json", "stderr", "stdout")]
         + cmd_files + [f"private/{cell(*c)}.stdout" for c in PEER_CELLS]),
    ):
        make_negative(fixtures, CASE, "basic", defect, description, must_fail, mutate, files=files)
