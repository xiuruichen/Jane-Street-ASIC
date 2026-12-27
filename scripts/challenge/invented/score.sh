#!/usr/bin/env bash
# Score every submission of the invented round that has no verdict yet, two at a time.
# usage: score.sh AUTHOR_DIR SEALED_DIR SIM RESULTS_DIR      (run in the frozen checkout, PYTHON may name the interpreter)
# The randomness comes from docs/process/invented-round/draw.json next to this script. SIM is the RTL replay for the
# score. With a gate-level replay as SIM and another RESULTS_DIR the same command repeats all runs on the netlist.
# A failed author gets AUTHOR_DIR/feedback/<id>-try<N>.txt: the text after "FAIL:".
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
author=$(realpath "$1") sealed=$(realpath "$2") sim=$(realpath "$3") results=$(mkdir -p "$4" && realpath "$4")
RND=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["randomness"])' "$here/../../../docs/process/invented-round/draw.json")
export here author sealed sim results RND PY=${PYTHON:-python3}
export PYTHONPATH=$here/../../../sw
mkdir -p "$author/feedback"

score() {
  proto=$(basename "$(dirname "$1")") id=$(basename "$(dirname "$1")")-$(basename "$1")
  copy=$results/$id.files
  rm -rf "$copy" && cp -r "$1" "$copy"            # judge a copy, so a later change to the folder cannot matter
  (cd "$copy" && find . -type f ! -path '*__pycache__*' -print0 | sort -z | xargs -0 sha256sum) > "$results/$id.sha256"
  rc=0
  timeout 900 "$PY" "$here/chip_run.py" "$sealed/$proto" "$copy" --sim "$sim" --randomness "$RND" > "$results/$id.log" 2>&1 || rc=$?
  if [ $rc = 1 ] && ! grep -q '^FAIL:' "$results/$id.log"; then rc=2; fi      # the runner itself did not start
  case $rc in
    0) verdict=PASS ;;
    1) verdict=FAIL; sed -n '/^FAIL:/,$p' "$results/$id.log" | sed '1s/^FAIL: *//' > "$author/feedback/$id.txt" ;;
    *) verdict="BENCH-ERROR($rc)" ;;               # repair the bench, and publish it
  esac
  [ $rc -gt 1 ] || echo "$verdict" > "$results/$id.verdict"
  echo "$id $verdict"
}
export -f score

for d in "$author"/submissions/p*/try*/; do
  [ -f "$d/adapter.py" ] || continue
  id=$(basename "$(dirname "$d")")-$(basename "$d")
  [ -f "$results/$id.verdict" ] || printf '%s\0' "${d%/}"
done | xargs -0 -r -P 2 -I{} bash -c 'score "$1"' _ {}
