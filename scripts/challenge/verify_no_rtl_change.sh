#!/usr/bin/env bash
# Prove that the solution commits changed neither the RTL nor the physical design.
#
#   scripts/challenge/verify_no_rtl_change.sh <freeze-tag> <solution-ref> [path ...]
#
# Default paths: rtl src info.yaml. For each path the git tree (or blob) hash at the freeze tag
# must equal the hash at EVERY commit between the tag and the solution ref (not just the
# last one), and `git diff --quiet` must be clean. Prints what the solution did change.
# Exit 0 only if nothing in the checked paths differs. Run it from a clone of the repository.
set -euo pipefail

if [ "$#" -lt 2 ]; then
  echo "usage: $0 <freeze-tag> <solution-ref> [path ...]" >&2
  exit 2
fi
freeze=$1; sol=$2; shift 2
paths=("$@")
[ "${#paths[@]}" -gt 0 ] || paths=(rtl src info.yaml)

git rev-parse --verify --quiet "${freeze}^{commit}" >/dev/null || { echo "unknown freeze ref: $freeze" >&2; exit 2; }
git rev-parse --verify --quiet "${sol}^{commit}" >/dev/null || { echo "unknown solution ref: $sol" >&2; exit 2; }
git merge-base --is-ancestor "$freeze" "$sol" || { echo "solution ref is not a descendant of the freeze tag" >&2; exit 2; }

bad=0
for p in "${paths[@]}"; do
  want=$(git rev-parse "${freeze}:${p}" 2>/dev/null || echo "absent")
  for c in $(git rev-list --reverse "${freeze}..${sol}"); do
    got=$(git rev-parse "${c}:${p}" 2>/dev/null || echo "absent")
    if [ "$got" != "$want" ]; then
      echo "CHANGED: $p differs at commit $c ($got != $want)" >&2
      bad=1
      break
    fi
  done
  if ! git diff --quiet "$freeze" "$sol" -- "$p"; then
    echo "CHANGED: git diff $freeze..$sol -- $p is not empty" >&2
    bad=1
  else
    echo "identical: $p ($want)"
  fi
done

echo "files changed by the solution commits:"
git diff --stat "$freeze" "$sol" | tail -n 20
if [ "$bad" -eq 0 ]; then
  echo "OK: ${paths[*]} are byte-identical from $freeze to $sol"
else
  echo "FAIL: the design changed after the freeze" >&2
fi
exit "$bad"
