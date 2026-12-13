#!/bin/bash
# Run lend-qa's oracle proofs in rootless podman containers without network and save each command's
# full output with its exit status. Usage: tests/run-evidence.sh EVIDENCE_DIR [check-mode...]
# `rounds` compares round 1 (commit ROUND1, default 0d6f3f0, exported into EVIDENCE_DIR) with round 2, round 2
# (commit ROUND2, default 8acb3dd) with round 3 (commit ROUND3, default 58a475c), round 3 with round 3b (commit
# ROUND3B, default d84aa14), round 3b with round 4 (commit ROUND4, default 53fedd8), round 4 with round 5 (commit ROUND5,
# default e760e57), round 5 stage 1 (commit ROUND5S01, default 30a2249) with round 5, and round 5 stage 1's revision
# (commit ROUND5S01B, default ee19d00) with round 5, so each round is judged between its own trees: round 5's own
# `./check rounds` runs every table. All of these are exported with their fixtures into temporary directories. Round 6
# has no rounds table; a table that this tree adds and round 5 lacks fails the mode. `ablate` writes its matrix to
# EVIDENCE_DIR/ablate-matrix.tsv (ABLATE_CASE=<case> for one case); SWAP_CASE=<case> and MUTANTS_ONLY=<ids> narrow
# `swap` and `mutants` the same way. `mutants` runs each verifier-caught mutant on its catcher's case alone (record
# mutants-scoped-*), or on every case with MUTANTS_ALL_CASES=1 (record mutants-all-cases-*). Each container gets
# LEND_QA_PODMAN_CPUS CPUs (default 6) and
# LEND_QA_PODMAN_MEMORY memory (default 12g), for a host shared with other work.
set -euo pipefail
out=$(realpath "$1"); shift
repo=$(cd "$(dirname "$0")/.." && pwd)
project=$(realpath "$repo/../project-ref")
round1=${ROUND1:-0d6f3f0f4a7164b1e896d29c7648ebefd0ef99e8}
round2=${ROUND2:-8acb3dd19552d85bd4c9cd65382c330b4bbba398}
round3=${ROUND3:-58a475c9cc398e02a238b49fdcb2139ba075a47c}
round3b=${ROUND3B:-d84aa14715dc5f0251a4a88fd56aa858983d8363}
round4=${ROUND4:-53fedd8635131fe177bbc970395ea54aec1b0deb}
round5=${ROUND5:-e760e57ad6a6f217eed464c4a49328bab27149a1}
round5s01=${ROUND5S01:-30a2249b00c993de2cd3614fce396ba3f51d1ec2}
round5s01b=${ROUND5S01B:-ee19d003867f798e6982e14863e961e594e2a00e}
mounts=()
cpus=${LEND_QA_PODMAN_CPUS:-6}
memory=${LEND_QA_PODMAN_MEMORY:-12g}
modes=("$@")
[ ${#modes[@]} -gt 0 ] || modes=(verifier unit swap mutants)
mkdir -p "$out"

record() { # NAME IMAGE CMD...
    local name=$1 image=$2; shift 2
    local log="$out/$name.txt"
    {
        echo "command: podman run --rm --network=none --cpus $cpus --memory $memory -v <lend-qa>:/w:Z -v <project-ref>:/project:ro,Z ${mounts[*]+${mounts[*]} }-w /w $image $*"
        echo "image: $image $(podman image inspect --format '{{.Id}}' "$image")"
        echo "lend-qa tree: $(cd "$repo" && git rev-parse HEAD 2>/dev/null || echo uncommitted) $(cd "$repo" && git status --short | wc -l) changed files"
        echo "date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
        echo "---"
    } > "$log"
    set +e
    podman run --rm --network=none --cpus "$cpus" --memory "$memory" -e LEND_QA_PROJECT=/project \
        -v "$repo":/w:Z -v "$project":/project:ro,Z ${mounts[@]+"${mounts[@]}"} -w /w "$image" "$@" >> "$log" 2>&1
    local rc=$?
    set -e
    echo "--- exit: $rc" >> "$log"
    echo "$name exit $rc"
}

for mode in "${modes[@]}"; do
    case $mode in
        verifier)
            record verifier-fedora41 localhost/lending-qa-test:f41 python3 ./check verifier --all-cases --negative-fixtures
            record verifier-debian13 localhost/lending-qa-test:deb13 python3 ./check verifier --all-cases --negative-fixtures ;;
        unit)
            record unit-fedora41 localhost/lending-qa-test:f41 python3 ./check unit
            record unit-debian13 localhost/lending-qa-test:deb13 python3 ./check unit ;;
        swap) record swap-fedora41 localhost/lending-qa-test:f41 python3 ./check swap ${SWAP_CASE:+--case "$SWAP_CASE"} ;;
        mutants)
            if [ -n "${MUTANTS_ALL_CASES:-}" ]; then mode=all-cases; else mode=scoped; fi
            record "mutants-$mode-fedora41" localhost/lending-qa-test:f41 python3 ./check mutants \
                ${MUTANTS_ALL_CASES:+--all-cases} ${MUTANTS_ONLY:+--only "$MUTANTS_ONLY"} ;;
        rounds)
            base="$out/round1-tree"
            rm -rf "$base" && mkdir -p "$base"
            git -C "$repo" archive "$round1" lend-qa check lendqa tests probes/uapi | tar -x -C "$base"
            echo "round-1 tree: $round1 (lend-qa, check, lendqa, tests, probes/uapi) in $base" > "$out/round1-tree.txt"
            base2=$(mktemp -d "${TMPDIR:-/tmp}/lend-qa-round2.XXXXXX")
            git -C "$repo" archive "$round2" lend-qa check lendqa tests probes/uapi fixtures | tar -x -C "$base2"
            echo "round-2 tree: $round2 (lend-qa, check, lendqa, tests, probes/uapi, fixtures: $(find "$base2" -type f | wc -l) files), exported for the run and removed" > "$out/round2-tree.txt"
            base3=$(mktemp -d "${TMPDIR:-/tmp}/lend-qa-round3.XXXXXX")
            git -C "$repo" archive "$round3" lend-qa check lendqa tests probes/uapi fixtures | tar -x -C "$base3"
            echo "round-3 tree: $round3 (lend-qa, check, lendqa, tests, probes/uapi, fixtures: $(find "$base3" -type f | wc -l) files), exported for the run and removed" > "$out/round3-tree.txt"
            base3b=$(mktemp -d "${TMPDIR:-/tmp}/lend-qa-round3b.XXXXXX")
            git -C "$repo" archive "$round3b" lend-qa check lendqa tests probes/uapi fixtures | tar -x -C "$base3b"
            echo "round-3b tree: $round3b (lend-qa, check, lendqa, tests, probes/uapi, fixtures: $(find "$base3b" -type f | wc -l) files), exported for the run and removed" > "$out/round3b-tree.txt"
            base4=$(mktemp -d "${TMPDIR:-/tmp}/lend-qa-round4.XXXXXX")
            git -C "$repo" archive "$round4" lend-qa check lendqa tests probes/uapi fixtures | tar -x -C "$base4"
            echo "round-4 tree: $round4 (lend-qa, check, lendqa, tests, probes/uapi, fixtures: $(find "$base4" -type f | wc -l) files), exported for the run and removed" > "$out/round4-tree.txt"
            base5s=$(mktemp -d "${TMPDIR:-/tmp}/lend-qa-round5s01.XXXXXX")
            git -C "$repo" archive "$round5s01" lend-qa check lendqa tests probes/uapi fixtures | tar -x -C "$base5s"
            echo "lending-r5-s01 tree: $round5s01 (lend-qa, check, lendqa, tests, probes/uapi, fixtures: $(find "$base5s" -type f | wc -l) files), exported for the run and removed" > "$out/round5s01-tree.txt"
            base5sb=$(mktemp -d "${TMPDIR:-/tmp}/lend-qa-round5s01b.XXXXXX")
            git -C "$repo" archive "$round5s01b" lend-qa check lendqa tests probes/uapi fixtures | tar -x -C "$base5sb"
            echo "lending-r5-s01b tree: $round5s01b (lend-qa, check, lendqa, tests, probes/uapi, fixtures: $(find "$base5sb" -type f | wc -l) files), exported for the run and removed" > "$out/round5s01b-tree.txt"
            base5=$(mktemp -d "${TMPDIR:-/tmp}/lend-qa-round5.XXXXXX")
            git -C "$repo" archive "$round5" lend-qa check lendqa tests probes/uapi fixtures | tar -x -C "$base5"
            echo "round-5 tree: $round5 (lend-qa, check, lendqa, tests, probes/uapi, fixtures: $(find "$base5" -type f | wc -l) files), exported for the run and removed; its own ./check rounds runs every table" > "$out/round5-tree.txt"
            extra=$(cd "$repo/tests" && for t in round*.json; do [ -e "$base5/tests/$t" ] || printf '%s ' "$t"; done)
            mounts=(-v "$base":/base:ro,Z -v "$base2":/round2:ro,Z -v "$base3":/round3:ro,Z -v "$base3b":/round3b:ro,Z -v "$base4":/round4:ro,Z -v "$base5s":/round5s01:ro,Z -v "$base5sb":/round5s01b:ro,Z -v "$base5":/round5:Z)
            record rounds-fedora41 localhost/lending-qa-test:f41 sh -c 'echo "rounds: run by the round-5 tree $0, each round between its own trees"; [ -z "$1" ] || { echo "rounds: this tree adds tables that round 5 lacks, with no pair to judge them: $1"; exit 1; }; shift; cd /round5 && exec python3 ./check rounds "$@"' "$round5" "$extra" --base-tree /base --round2-tree /round2 --round3-tree /round3 --round3b-tree /round3b --round4-tree /round4 --round5-s01-tree /round5s01 --round5-s01b-tree /round5s01b ${ROUNDS_TABLES:+--tables "$ROUNDS_TABLES"}
            rm -rf "$base2" "$base3" "$base3b" "$base4" "$base5s" "$base5sb" "$base5"
            mounts=() ;;
        ablate)
            mounts=(-v "$out":/out:Z)
            record ablate-fedora41 localhost/lending-qa-test:f41 python3 ./check ablate ${ABLATE_CASE:+--case "$ABLATE_CASE"} --matrix /out/ablate-matrix.tsv
            mounts=() ;;
        help) record help-fedora41 localhost/lending-qa-test:f41 sh -c 'for c in "" S01 S02 S03 S04 S05 S06 S07 S08 S09 S10 S11 S12; do echo "== lend-qa $c --help"; python3 ./lend-qa $c --help; done' ;;
        *) echo "unknown mode $mode" >&2; exit 2 ;;
    esac
done
