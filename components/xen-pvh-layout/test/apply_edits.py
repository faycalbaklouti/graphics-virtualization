import json, os, sys
edits = json.load(open(sys.argv[1]))
root = sys.argv[2]
for e in edits:
    p = os.path.join(root, e["file"])
    s = open(p).read()
    n = s.count(e["old"])
    if n != 1:
        sys.exit("%s: expected 1 match, found %d for %r" % (e["file"], n, e["old"][:70]))
    open(p, "w").write(s.replace(e["old"], e["new"], 1))
    print("ok", e["file"])
