#!/usr/bin/env bash
# Score every blind-round submission that has no verdict yet, four at a time.
# usage: score.sh AUTHOR_DIR JUDGE_DIR RTLSIM RESULTS_DIR      (run in the pinned checkout, PYTHON may name the interpreter)
# AUTHOR_DIR/submissions/<protocol>/try<N>/ is judged by JUDGE_DIR/<protocol>/judge.py. The full log and the SHA-256 of
# the submitted files go to RESULTS_DIR. A failed author gets AUTHOR_DIR/feedback/<protocol>-try<N>.txt: the text after "FAIL:".
set -euo pipefail
author=$1 judges=$2 sim=$3 results=$4
export author judges sim results PY=${PYTHON:-python3} PYTHONPATH=sw
export RND=368ffe4a73f95178b6adeb7b95bd92ec379dd65f85c1b5819064219bc4ebf7bc
mkdir -p "$results" "$author/feedback"

score() {
  proto=$(basename "$(dirname "$1")") try=$(basename "$1") id=$(basename "$(dirname "$1")")-$(basename "$1")
  copy=$results/$id.files
  rm -rf "$copy" && cp -r "$1" "$copy"            # judge a copy, so a later change to the folder cannot matter
  (cd "$copy" && find . -type f ! -path '*__pycache__*' -print0 | sort -z | xargs -0 sha256sum) > "$results/$id.sha256"
  rc=0
  "$PY" scripts/challenge/blind/blind_run.py "$judges/$proto" "$copy" --sim "$sim" --randomness "$RND" \
    > "$results/$id.log" 2>&1 || rc=$?
  if [ $rc = 1 ] && ! grep -q '^FAIL:' "$results/$id.log"; then rc=2; fi      # the runner itself did not start
  case $rc in
    0) verdict=PASS ;;
    1) verdict=FAIL; sed -n '/^FAIL:/,$p' "$results/$id.log" | sed '1s/^FAIL: *//' > "$author/feedback/$id.txt" ;;
    *) verdict="BENCH-ERROR($rc)" ;;               # not a submission: repair the bench or the judge and record it
  esac
  [ $rc -gt 1 ] || echo "$verdict" > "$results/$id.verdict"
  echo "$id $verdict"
}
export -f score

for d in "$author"/submissions/*/try*/; do
  [ -f "$d/adapter.py" ] || continue
  id=$(basename "$(dirname "$d")")-$(basename "$d")
  [ -f "$results/$id.verdict" ] || printf '%s\0' "${d%/}"
done | xargs -0 -r -P 4 -I{} bash -c 'score "$1"' _ {}
