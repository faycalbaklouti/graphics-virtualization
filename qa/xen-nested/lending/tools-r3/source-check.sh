#!/bin/bash
# Prove xen-r3 is the libxl lane's round-3 head: commit, tree, and its parent chain on staging.
set -euo pipefail
N=/srv/qubes-lab/runs/lending.QfgOPc8i/nested
C=5b6baa52f2e4fee4359c6168468456e144606faf   # libxl/HANDOFF.md "Round 3": 0003
T=927f7561cd032c1dda375da22c21aa174a11df20   # libxl/HANDOFF.md: tree of lending after git am of the three patches
B=2886b63d36d2f51884bd70c3d6af10740657988f   # staging base
h=$(git -C $N/xen-r3 rev-parse HEAD); t=$(git -C $N/xen-r3 rev-parse 'HEAD^{tree}')
echo "HEAD $h"; echo "tree $t"
test "$h" = "$C"; test "$t" = "$T"
git -C $N/xen-r3 merge-base --is-ancestor $B HEAD
git -C $N/xen-r3 log --format='%h %s' $B..HEAD
echo "files under xen/ changed vs staging: $(git -C $N/xen-r3 diff --name-only $B HEAD -- xen/ | wc -l)"
test -z "$(git -C $N/xen-r3 diff --name-only $B HEAD -- xen/)"
echo "TOOLS SOURCE CHECK PASS"
