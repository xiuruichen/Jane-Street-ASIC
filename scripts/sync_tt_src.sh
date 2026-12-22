#!/usr/bin/env bash
# Copy the real RTL into src/ (the Tiny Tapeout flow reads sources from src/ only) and regenerate the
# source_files list of info.yaml. Run after any change in rtl/ or after a rebase; the gds workflow runs it too.
set -euo pipefail
cd "$(dirname "$0")/.."
mapfile -t files < <(ls rtl/*.sv | grep -v -e isa_pkg -e lyrebird_top | xargs -n1 basename)
find src -maxdepth 1 -name '*.sv' -delete
cp rtl/isa_pkg.sv src/
for f in "${files[@]}"; do cp "rtl/$f" "src/$f"; done
python3 - "${files[@]}" <<'PY'
import re, sys
names = ["isa_pkg.sv", *sys.argv[1:], "sram_bb.v", "tt_um_lyrebird.v"]
t = open("info.yaml").read()
block = "  source_files:\n" + "".join(f'    - "{n}"\n' for n in names) + "\n"
t = re.sub(r"  source_files:\n(?:    - .*\n)+\n", block, t)
open("info.yaml", "w").write(t)
srcs = " ".join(names)
m = open("test/Makefile").read()
m = re.sub(r"^PROJECT_SOURCES = .*$", "PROJECT_SOURCES = " + srcs, m, flags=re.M)
open("test/Makefile", "w").write(m)
PY
