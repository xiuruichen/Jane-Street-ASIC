#!/usr/bin/env bash
# The sim back door (POLYGLOT_SIM dbg_* ports) must cost nothing in silicon. Synthesizes polyglot_top (flattened)
# twice, without and with -DPOLYGLOT_SIM (back door tied to 0 in polyglot_top), and fails if
#   - the netlists differ (debug logic was not folded away), or
#   - any net/cell/port name containing "dbg" survives in the netlist without the define.
# Needs no PDK (generic yosys gates). Usage: scripts/check_no_dbg.sh
set -euo pipefail
cd "$(dirname "$0")/.."
SRC="rtl/isa_pkg.sv $(ls rtl/*.sv | grep -v isa_pkg | tr "\n" " ") rtl/stubs/*.sv"
TMP=${TMPDIR:-/tmp}/check_no_dbg.$$
mkdir -p "$TMP"
run() {  # $1 = tag, $2 = extra read_verilog flags
  yosys -q -p "read_verilog -sv $2 $SRC; hierarchy -check -top polyglot_top; synth -flatten -noabc -top polyglot_top; opt_clean -purge; tee -q -o $TMP/$1.stat stat; write_verilog -noattr $TMP/$1.v"
}
run plain ""
run sim "-DPOLYGLOT_SIM"
# The netlists must be the same design. The compare runs BEFORE technology mapping (`synth -noabc`: word-level cells
# after full optimization and constant folding): abc reorders its structural hash when an unrelated constant input
# changes the graph walk and then differs by a few gates between two logically identical designs (seen with the live
# host_if logic, +11 of 16k cells), so a post-abc count is noise once real logic reaches the pins. Any surviving
# debug logic still changes a word-level cell count. Wire counts are ignored (they follow instance naming: the sim
# build keeps the generate block g_imem[e].u_imem, synthesis the explicit imem0/imem1). The dbg-name scan below still runs.
if ! diff <(grep -v " wire" "$TMP/plain.stat") <(grep -v " wire" "$TMP/sim.stat") >"$TMP/netlist.diff"; then
  echo "FAIL: the debug back door changes the synthesized cell counts:" >&2
  head -20 "$TMP/netlist.diff" >&2
  exit 1
fi
echo "cell counts identical with and without POLYGLOT_SIM ($(wc -l < "$TMP/plain.v") lines)"
if [ "$(grep -c "endmodule" "$TMP/plain.v")" = 1 ] && ! grep -qE '^\s+(\\\$|[A-Za-z_]+ )[^ ]+ *\(' "$TMP/plain.v"; then
  echo "note: the design currently optimizes to constants (no engine output reaches a pin before R3-R5), so this check is vacuous until then"
fi
if grep -qi "dbg" "$TMP/plain.v"; then
  echo "FAIL: dbg names survive in the netlist built without POLYGLOT_SIM:" >&2
  grep -i "dbg" "$TMP/plain.v" | head >&2
  exit 1
fi
rm -rf "$TMP"
echo "check_no_dbg ok"
