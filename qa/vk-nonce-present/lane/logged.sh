#!/bin/bash
# Runs one command, tees its combined output to a log and appends its real exit status.
log=$1
shift
set -o pipefail
echo "COMMAND: $* (cwd $(pwd), start $(date -u +%FT%TZ))" | tee "$log"
"$@" 2>&1 | tee -a "$log"
rc=${PIPESTATUS[0]}
echo "EXIT=$rc $(date -u +%FT%TZ)" | tee -a "$log"
exit "$rc"
