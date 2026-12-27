#!/usr/bin/env bash
# Makes the author's folder: documents, assembler, model and bench of the frozen commit. No firmware, no tests, no sheets.
#   scripts/challenge/invented/make_author_kit.sh AUTHOR_DIR       (draw.py adds the drawn sheets later)
set -euo pipefail
pin=34aab3a out=$1
cd "$(dirname "$0")/../../.."
[ ! -e "$out" ] || { echo "$out exists already"; exit 1; }
mkdir -p "$out"/{docs,submissions,work,feedback,sheets}
for f in isa pasm host; do git show $pin:docs/$f.md > "$out/docs/$f.md"; done
git show $pin:scripts/challenge/blind/harness.py > "$out/harness.py"
git archive --format=tar $pin:sw lyrebird | tar -x -C "$out"
cp scripts/challenge/invented/{chipbench,wires}.py "$out/"
cp docs/process/invented-round/author-brief.md "$out/brief.md"
cp docs/process/invented-round/author-settings.json "$out/settings.json"
(cd "$out" && find . -type f ! -name kit.sha256 -print0 | sort -z | xargs -0 sha256sum > kit.sha256)
echo "$out: $(wc -l < "$out/kit.sha256") files"
