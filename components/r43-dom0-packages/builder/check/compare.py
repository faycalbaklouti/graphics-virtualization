#!/usr/bin/python3
"""Stock Qubes R4.3 RPMs against the lab rebuilds.

NEVRA: name, epoch, version and arch must be equal, and the release must be
equal once the lab dist tag is mapped back to the stock one.
File lists: `rpm -qlp` of every package present on both sides, with the
/usr/lib/.build-id, /usr/lib/debug and /usr/src/debug paths removed, compared
as they are and again with the lab release string mapped back to the stock
one (a kernel's release string is part of its paths).
Build IDs: the /usr/lib/.build-id links of both sides, written out for later
comparison with running binaries; a rebuild is not expected to reproduce them.

usage: compare.py STOCK_DIR LAB_DIR OUT_DIR LAB_DIST STOCK_DIST REQUIRED_NAME...
Prints RESULT PASS when every shared package passes both comparisons, every
stock package was rebuilt and every REQUIRED_NAME exists on both sides.
"""
import os
import subprocess
import sys

EXCLUDED = ("/usr/lib/.build-id", "/usr/lib/debug", "/usr/src/debug")


def rpmq(path, *args):
    return subprocess.run(["rpm", "-qp", "--nosignature", "--nodigest", *args, path],
                          capture_output=True, text=True, check=True).stdout


def index(directory):
    idx = {}
    for f in sorted(os.listdir(directory)):
        if f.endswith(".rpm") and not f.endswith(".src.rpm"):
            p = os.path.join(directory, f)
            n, e, v, r, a = rpmq(p, "--qf", "%{NAME} %{EPOCHNUM} %{VERSION} %{RELEASE} %{ARCH}").split()
            idx[n] = dict(e=e, v=v, r=r, a=a, path=p)
    return idx


def excluded(path):
    """Debug trees, and build-id paths wherever they are (/usr/lib/.build-id,
    /lib/modules/<release>/vdso/.build-id)."""
    return (any(path == d or path.startswith(d + "/") for d in EXCLUDED)
            or "/.build-id/" in path or path.endswith("/.build-id"))


def file_list(path):
    lines = rpmq(path, "-l").splitlines()
    kept = [x for x in lines if not excluded(x)]
    return kept, len(lines) - len(kept)


def build_ids(path):
    ids = []
    for line in rpmq(path, "--qf", "[%{FILENAMES}\t%{FILELINKTOS}\n]").splitlines():
        name, _, target = line.partition("\t")
        parts = name.split("/")
        if len(parts) == 6 and name.startswith("/usr/lib/.build-id/") and target and not name.endswith(".debug"):
            ids.append((parts[4] + parts[5], os.path.normpath(os.path.join(os.path.dirname(name), target))))
    return ids


def nevra(n, x):
    return f"{n}-{x['e']}:{x['v']}-{x['r']}.{x['a']}"


def main():
    stock_dir, lab_dir, out_dir, lab_dist, stock_dist, *required = sys.argv[1:]
    S, L = index(stock_dir), index(lab_dir)
    shared = sorted(set(S) & set(L))
    os.makedirs(out_dir, exist_ok=True)
    print(f"stock RPMs: {len(S)}; lab RPMs: {len(L)}; lab release tag '{lab_dist}' maps to '{stock_dist}'")
    only_stock, only_lab = sorted(set(S) - set(L)), sorted(set(L) - set(S))
    print("only in stock (not rebuilt):", " ".join(only_stock) or "none")
    print("only in lab (not in the stock download):", " ".join(only_lab) or "none")

    print("\n== NEVRA (stock, lab)")
    nevra_bad = []
    for n in shared:
        s, l = S[n], L[n]
        same = ((s["e"], s["v"], s["a"]) == (l["e"], l["v"], l["a"])
                and lab_dist in l["r"] and l["r"].replace(lab_dist, stock_dist) == s["r"])
        print(f"{'PASS' if same else 'FAIL'} {nevra(n, s)} {nevra(n, l)}")
        if not same:
            nevra_bad.append(n)
    for n in required:
        if n not in S or n not in L:
            print(f"FAIL required package {n} missing (stock: {n in S}, lab: {n in L})")
            nevra_bad.append(n)
        else:
            print(f"required {n}: {'PASS' if n not in nevra_bad else 'FAIL'}")

    print("\n== file lists (rpm -qlp without build-id paths (any .build-id directory) and /usr/lib/debug, /usr/src/debug)")
    files_bad, mapped = [], []
    for n in shared:
        sf, sx = file_list(S[n]["path"])
        lf, lx = file_list(L[n]["path"])
        removed, added = sorted(set(sf) - set(lf)), sorted(set(lf) - set(sf))
        lm = [x.replace(lab_dist, stock_dist) for x in lf]
        m_removed, m_added = sorted(set(sf) - set(lm)), sorted(set(lm) - set(sf))
        if not removed and not added:
            status = "IDENTICAL"
        elif not m_removed and not m_added:
            status = "IDENTICAL-AFTER-RELEASE-MAPPING"
            mapped.append(n)
        else:
            status = "DIFFERENT"
            files_bad.append(n)
        print(f"{status} {n}: {len(sf)} stock / {len(lf)} lab paths compared; build-id/debug paths removed: "
              f"stock {sx}, lab {lx}; raw differences: -{len(removed)} +{len(added)}")
        if status == "IDENTICAL-AFTER-RELEASE-MAPPING":
            for a, b in list(zip(removed, added))[:2]:
                print(f"    example: stock {a}\n             lab   {b}")
        if status == "DIFFERENT":
            with open(os.path.join(out_dir, f"{n}.diff"), "w") as fh:
                fh.writelines([f"- {x}\n" for x in m_removed] + [f"+ {x}\n" for x in m_added])
            print(f"    differences after release mapping: -{len(m_removed)} +{len(m_added)}, see {n}.diff")

    for side, idx in (("lab", L), ("stock", S)):
        with open(os.path.join(out_dir, f"build-ids-{side}.txt"), "w") as fh:
            fh.write(f"# {side} RPMs: package build-id path (from /usr/lib/.build-id links)\n")
            for n in sorted(idx):
                for bid, target in build_ids(idx[n]["path"]):
                    fh.write(f"{n} {bid} {target}\n")
    print("\n== build IDs (information only)")
    for n in shared:
        sb = {b for b, _ in build_ids(S[n]["path"])}
        lb = {b for b, _ in build_ids(L[n]["path"])}
        if sb or lb:
            print(f"{n}: stock {len(sb)}, lab {len(lb)}, equal {len(sb & lb)}")

    print("\nsummary: NEVRA failures:", " ".join(nevra_bad) or "none")
    print("summary: file lists identical:", len(shared) - len(mapped) - len(files_bad),
          "; identical after release mapping:", " ".join(mapped) or "none",
          "; different:", " ".join(files_bad) or "none")
    ok = not nevra_bad and not files_bad and not only_stock and shared
    print("RESULT PASS" if ok else "RESULT FAIL")


if __name__ == "__main__":
    main()
