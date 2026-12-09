#!/bin/bash
# Negative control for run-vm.sh's memory gate: a stub 'free' reports 10 GiB
# available; run-vm.sh must refuse (exit 1) and start no QEMU.
set -euo pipefail
D=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
cat > "$T/free" <<'EOF'
#!/bin/sh
echo "               total        used        free      shared  buff/cache   available"
echo "Mem:              60          50          10           0           0          10"
EOF
chmod +x "$T/free"
before=$(pgrep -c -f 'qemu-system-x86_64 -name nested-prep-dom0' || true)
set +e
PATH=$T:$PATH "$D/run-vm.sh"
rc=$?
set -e
after=$(pgrep -c -f 'qemu-system-x86_64 -name nested-prep-dom0' || true)
echo "run-vm.sh exit status: $rc; nested-prep QEMU processes before: $before, after: $after"
if [ "$rc" = 1 ] && [ "$before" = "$after" ]; then echo "MEMORY GATE CONTROL PASS"; else echo "MEMORY GATE CONTROL FAIL"; exit 1; fi
