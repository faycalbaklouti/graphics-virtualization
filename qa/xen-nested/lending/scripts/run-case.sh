#!/bin/bash
# Run one scenario in dom0 (scripts/dom0/lend-run.sh) and copy its output to
# evidence/RUN/CASE. Usage: scripts/run-case.sh RUN CASE SCENARIO NAME [ARG]
set -uo pipefail
N=/srv/qubes-lab/runs/lending.QfgOPc8i/nested
cd $N
run=$1 case=$2
shift 2
mkdir -p evidence/$run
timeout 2400 ./vm-ssh.sh "/root/lend/lend-run.sh $1 $2 /root/lend/ev/$run/$case ${3:-}"
rc=$?
timeout 600 ./vm-ssh.sh "tar -C /root/lend/ev/$run -cf - $case" | tar -C evidence/$run -xf -
echo "run-case: $run/$case exit $rc; files: $(ls evidence/$run/$case 2>/dev/null | wc -l)"
exit $rc
