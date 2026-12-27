#!/bin/bash
# Builds the clean chip and runs the campaigns with fixed seeds. Usage: run_all.sh quick|full
#   quick: a few seeds of each campaign, under 2 minutes including the build. Directed seeds 8 and 9: seed 8 is the
#          first one in which case early sends words to a new destination, and the program fails if that never happens
#   full:  more seeds. The numbers in README.md come from the workflow chip-random, which uses more seeds still
# Results go to $CS_OUT (default ~/scoreboard-build/results-MODE), one JSON file per part.
set -eu
MODE=${1:?usage: run_all.sh quick|full}
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
W=$HOME/scoreboard-build
OUT=${CS_OUT:-$W/results-$MODE}
PY=${PYTHON:-python3}
export PYTHONPATH=$ROOT/sw:$HERE
mkdir -p "$OUT"
BIN=$W/vsim_clean
bash "$HERE/build_rtl.sh" "$ROOT" "$BIN" "$W/obj_clean"
case $MODE in
  quick)
    "$PY" "$HERE/campaign1.py" "$BIN" 0 2 --steps 60 --ops 150 --json "$OUT/campaign1.json"
    "$PY" "$HERE/directed.py" "$BIN" --first 8 --seeds 2 --trials 200 --json "$OUT/directed.json"
    "$PY" "$HERE/isolation.py" "$BIN" 0 6 --json "$OUT/isolation.json" ;;
  full)
    "$PY" "$HERE/campaign1.py" "$BIN" 0 24 --json "$OUT/campaign1.json"
    "$PY" "$HERE/directed.py" "$BIN" --seeds 10 --json "$OUT/directed.json"
    "$PY" "$HERE/isolation.py" "$BIN" 0 200 --json "$OUT/isolation.json" ;;
  *) echo "usage: run_all.sh quick|full" >&2; exit 2 ;;
esac
