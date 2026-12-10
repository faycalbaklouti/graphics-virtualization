#!/bin/sh
# s10-domctl as built (PLAN A34): the only Xen library calls it can make are set-target's three libxenctrl calls,
# it links no libxenlight (domain creation), and its usage lists set-target alone.
set -eu
bin=${1:-./s10-domctl}
calls=$(nm -D --undefined-only "$bin" | awk '{ sub(/@.*/, "", $2); print $2 }' | grep -E '^(xc|xs|xtl|libxl)_' | sort | tr '\n' ' ')
libs=$(readelf -d "$bin" | sed -n 's/.*Shared library: \[\(.*\)\]$/\1/p' | sort | tr '\n' ' ')
bad=0
if [ "$calls" = "xc_domain_set_target xc_interface_close xc_interface_open " ] && ! echo "$libs" | grep -q xenlight; then
	echo "PASS s10-domctl-set-target-symbols-only"
else
	echo "FAIL s10-domctl-set-target-symbols-only"
	echo "  Xen library calls: $calls"
	echo "  libraries: $libs"
	bad=1
fi
rc=0
usage=$("$bin" 2>&1 >/dev/null) || rc=$?
if [ "$rc" -eq 2 ] && [ "$usage" = "usage: s10-domctl set-target LENDER TARGET" ]; then
	echo "PASS s10-domctl-binary-usage"
else
	echo "FAIL s10-domctl-binary-usage"
	echo "  exit $rc, usage: $usage"
	bad=1
fi
exit $bad
