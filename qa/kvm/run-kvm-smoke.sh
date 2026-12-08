#!/bin/bash
# Local entry point: syncs remote/, qa/render/render-check.c and the server recipe in
# components/virtgpu-host to the build host, runs the requested stages there and fetches this
# invocation's evidence into evidence/<RUN_ID>/.
#   ./run-kvm-smoke.sh [STAGE...]
#   default stages: sources host-image build guest-image initramfs run fetch
#   env: SMOKE_HOST (default aws); SMOKE_WORK (reuse a work dir this script created
#        earlier; otherwise a fresh one is made under SMOKE_BASE, default
#        /srv/qubes-lab/runs); MODES (crossdomain virgl venus native native-control; default
#        the first three); RUN_ID (default: unique per invocation); CARGO_SEED
# After a failed stage the remaining stages are skipped except fetch, so the requested
# evidence is still copied back before the script exits nonzero.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
host=${SMOKE_HOST:-aws}
base=${SMOKE_BASE:-/srv/qubes-lab/runs}
modes=${MODES:-crossdomain virgl venus}
run_id=${RUN_ID:-$(date -u +%Y%m%dT%H%M%SZ)-$(od -An -N3 -tx1 /dev/urandom | tr -d ' \n')}
seed=${CARGO_SEED:-}

die() {
    echo "run-kvm-smoke.sh: $*" >&2
    exit 2
}
safe_path() { [[ "$1" =~ ^/[A-Za-z0-9._/-]+$ && "$1" != *..* && "$1" != / ]]; }
shq() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }
remote() { ssh -- "$host" "$1"; }

[[ "$host" =~ ^[A-Za-z0-9][A-Za-z0-9._@-]*$ ]] || die "unsupported SMOKE_HOST"
safe_path "$base" || die "SMOKE_BASE must be a safe absolute path"
[[ "$run_id" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || die "RUN_ID must be a single name starting with a letter or digit"
[ -z "$seed" ] || safe_path "$seed" || die "CARGO_SEED must be a safe absolute path"
for mode in $modes; do
    case "$mode" in
        crossdomain | virgl | venus | native | native-control) ;;
        *) die "unknown mode '$mode' in MODES" ;;
    esac
done
[ $# -gt 0 ] || set -- sources host-image build guest-image initramfs run fetch
for stage in "$@"; do
    case "$stage" in
        sources | host-image | build | guest-image | initramfs | run | teardown | fetch) ;;
        *) die "unknown stage '$stage'" ;;
    esac
done

if [ -n "${SMOKE_WORK:-}" ]; then
    work=$SMOKE_WORK
    safe_path "$work" || die "SMOKE_WORK must be a safe absolute path"
    remote "test -f $(shq "$work/.qa-kvm-owner")" || die "$work has no .qa-kvm-owner; it was not created by this script"
else
    work=$(remote "bash -s -- $(shq "$base")" <<'EOF'
set -euo pipefail
mkdir -p "$1"
dir=$(mktemp -d "$1/qa-kvm.XXXXXX")
printf 'qa-kvm-%s\n' "$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n')" > "$dir/.qa-kvm-owner"
printf '%s\n' "$dir"
EOF
    )
    safe_path "$work" || die "the build host returned an unexpected work dir '$work'"
fi
echo "SMOKE_WORK=$work RUN_ID=$run_id"

fetch() {
    local src=$work/runs/$run_id dest=$here/evidence/$run_id
    if ! remote "test -f $(shq "$src/run-summary.txt")"; then
        echo "run-kvm-smoke.sh: no evidence for run $run_id in $work" >&2
        return 1
    fi
    mkdir -p "$dest"
    remote "tar -C $(shq "$src") -cf - --exclude=xdg --exclude=console.in ." | tar -C "$dest" -xf -
    echo "evidence in $dest"
}

upload=(qa/kvm/remote qa/render/render-check.c components/virtgpu-host/Containerfile)
for patch in "$repo"/components/virtgpu-host/0*.patch; do upload+=("components/virtgpu-host/${patch##*/}"); done
tar -C "$repo" --transform 's,^qa/kvm/remote,remote,;s,^qa/render/,render/,;s,^components/,,' -cf - "${upload[@]}" |
    remote "cd $(shq "$work") && rm -rf -- harness/remote harness/render harness/virtgpu-host && mkdir -p harness && tar -C harness -xf -"
rc=0
for stage in "$@"; do
    if [ "$stage" = fetch ]; then
        fetch || { [ "$rc" -ne 0 ] || rc=1; }
    elif [ "$rc" -ne 0 ]; then
        echo "run-kvm-smoke.sh: skipping $stage after an earlier failure" >&2
    else
        remote "WORK=$(shq "$work") RUN_ID=$(shq "$run_id") MODES=$(shq "$modes") CARGO_SEED=$(shq "$seed") bash $(shq "$work/harness/remote/stages.sh") $(shq "$stage")" ||
            rc=$?
    fi
done
exit "$rc"
