#!/usr/bin/env bash
# Repeat the published invented round on one replay program. usage: rerun.sh REPLAY OUT_DIR
# Checks the published hashes, then runs same_memory.py on all 32 submissions. Fails unless every run passes and the
# control differs for exactly the 15 protocols listed below, which include the nine that failed the first score.
set -euo pipefail
sim=$(realpath -e "$1")
out=$(mkdir -p "$2" && realpath "$2")
cd "$(dirname "$0")/../../.."
R=docs/process/invented-round
(cd $R && sed 's/ \*/  /' try1.sha256 | sha256sum -c --quiet)
python3 - $R <<'PY'
import hashlib, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
want = {f"{p}/{f}": h for p, files in json.load(open(root / "seal.json"))["sealed"].items() for f, h in files.items()}
have = {f.relative_to(root / "sealed").as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
        for f in (root / "sealed").rglob("*") if f.is_file() and "__pycache__" not in f.parts}
sys.exit(0 if want == have and len(want) == 200 else "the sealed files differ from seal.json")
PY
RND=$(python3 -c "import json; print(json.load(open('$R/draw.json'))['randomness'])")
export sim out RND R PYTHONPATH=sw
python3 -c "import json; print(*sorted(json.load(open('$R/draw.json'))['drawn']), sep='\n')" > "$out/drawn"
[ "$(wc -l < "$out/drawn")" = 32 ]
xargs -P "$(nproc)" -I{} sh -c 'python3 scripts/challenge/invented/same_memory.py $R/sealed/{} $R/submissions/{}/try1 \
  --sim "$sim" --randomness "$RND" > "$out/{}.txt" 2>&1 || echo "{} FAILED" >> "$out/{}.txt"' < "$out/drawn"
cat "$out"/p*.txt
[ "$(cat "$out"/p*.txt | grep -c ': PASS, ')" = 32 ]
if grep -q FAILED "$out"/p*.txt; then exit 1; fi
shown=$(cat "$out"/p*.txt | sed -n 's/^\(p[0-9]*\) .*inverted words: differs.*/\1/p' | xargs)
[ "$shown" = "p02 p04 p05 p09 p11 p13 p20 p23 p31 p33 p35 p40 p41 p48 p50" ]
echo "32 of 32 pass; the control differs for: $shown"
