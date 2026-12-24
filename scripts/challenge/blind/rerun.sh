#!/usr/bin/env bash
# Repeats the published blind round and compares every verdict with the recorded one.
# usage: rerun.sh SIM OUT_DIR     SIM is rtlsim (build_replay.sh) or a gate-level glsim (test/gl/Makefile)
set -euo pipefail
sim=$(realpath "$1") out=$(mkdir -p "$2" && realpath "$2")
cd "$(dirname "$0")/../../.."
round=docs/process/blind-round
(cd $round/tests && sha256sum --quiet -c ../judges.sha256)
(cd $round/submissions && sha256sum --quiet -c ../try1.sha256)
work=$(mktemp -d) && trap 'rm -rf "$work"' EXIT
cp -r $round/submissions "$work/"
bash scripts/challenge/blind/score.sh "$work" "$PWD/$round/tests" "$sim" "$out/sealed"
bad=0
for d in $round/tests/*/; do
  p=$(basename "$d") want=PASS
  [ "$p" = em4305 ] && want=FAIL                  # the sealed test has a fault, see results.md
  got=$(cat "$out/sealed/$p-try1.verdict" 2>/dev/null || echo NONE)
  [ "$got" = $want ] || { echo "$p: $got, recorded $want"; cat "$out/sealed/$p-try1.log"; bad=1; }
done
mkdir -p "$work/c/submissions" && cp -r $round/submissions/em4305 "$work/c/submissions/"
bash scripts/challenge/blind/score.sh "$work/c" "$PWD/$round/tests-corrected" "$sim" "$out/corrected"
[ "$(cat "$out/corrected/em4305-try1.verdict")" = PASS ] || { echo "em4305 with the corrected test did not pass"; bad=1; }
tail -qn1 "$out"/*/*.log
exit $bad
