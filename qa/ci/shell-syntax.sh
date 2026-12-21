#!/usr/bin/env bash
# sh -n or bash -n on every tracked shell script of the repository in the
# current directory: the interpreter its first line names, or bash for a
# *.sh file without one. Prints SHELL_SYNTAX files=N bad=M and each bad file;
# exits 0 only if it checked a script and none is bad, 2 if git cannot list
# the tracked files.
set -uo pipefail
list=$(mktemp) || exit 2
trap 'rm -f "$list"' EXIT
git ls-files -z > "$list" || { echo "SHELL_SYNTAX cannot list the tracked files"; exit 2; }
n=0 bad=0
while IFS= read -r -d '' f; do
    [ -f "$f" ] && [ ! -L "$f" ] || continue
    first=$(head -n 1 "$f" | tr -d '\0')
    case $first in
        '#!/bin/sh'* | '#!/usr/bin/sh'* | '#!/usr/bin/env sh'*) shell=sh ;;
        '#!/bin/bash'* | '#!/usr/bin/bash'* | '#!/usr/bin/env bash'*) shell=bash ;;
        *) case $f in *.sh) shell=bash ;; *) continue ;; esac ;;
    esac
    n=$((n + 1))
    "$shell" -n "$f" || { bad=$((bad + 1)); echo "SHELL_SYNTAX_BAD $f"; }
done < "$list"
echo "SHELL_SYNTAX files=$n bad=$bad"
[ "$n" -gt 0 ] && [ "$bad" -eq 0 ]
