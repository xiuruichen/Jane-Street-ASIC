#!/bin/bash
# One simulation: run.sh PREPARED_DIR VECTORS [+T=PERIOD_PS ...]
# Passes only if every SDF entry was annotated, no timing check fired and no output differed.
# EXPECT=fail turns the verdict round, for the negative controls (the annotation must still be complete).
set -u
here=$(cd "$(dirname "$0")" && pwd)
dir=$1; vec=$(realpath "$2"); shift 2
cd "$dir" || exit 2
log=run-$(basename "$vec" .hex)$(printf '%s' "$@" | tr -c 'A-Za-z0-9=' '-').log
ulimit -v 3500000   # a runaway must not take the machine down
probe=(); [ -f probe.v ] && probe=(probe.v)
"${CVC:-cvc64}" +interp +typdelays "+vectors=$vec" "$@" "$here/tb.v" "${probe[@]}" netlist.v models.v 2>&1 | head -c 60000000 > "$log"
exec python3 "$here/verdict.py" "$log" "${EXPECT:-pass}"
