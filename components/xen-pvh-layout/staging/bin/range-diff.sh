#!/bin/bash
# What round 3 changed: git range-diff of the round-2 series (branch
# lending-r2, 57daac5e38) against the round-3 series (lending).  The three
# commits pair one to one.
set -u
X=/srv/qubes-lab/runs/lending.QfgOPc8i/libxl/xen
B=2886b63d36d2f51884bd70c3d6af10740657988f
git -C "$X" log --oneline $B..lending-r2
echo
git -C "$X" log --oneline $B..lending
echo
git -C "$X" range-diff --no-color $B..lending-r2 $B..lending
