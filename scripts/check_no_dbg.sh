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
  yosys -q -p "read_verilog -sv $2 $SRC; hierarchy -check -top polyglot_top; synth -flatten -top polyglot_top; opt_clean -purge; tee -q -o $TMP/$1.stat stat; write_verilog -noattr $TMP/$1.v"
}
run plain ""
run sim "-DPOLYGLOT_SIM -noassert"
# The netlists must be the same design. yosys orders and names gates differently when an unrelated
# constant input changes how it walks the graph, so compare the per-type cell counts (same logic, same count)
# instead of the text; any surviving debug logic changes a count. The dbg-name scan below still runs.
if ! diff "$TMP/plain.stat" "$TMP/sim.stat" >"$TMP/netlist.diff"; then
  # abc is not deterministic across unrelated constant inputs (one gate more or less for the same function): before
  # failing, prove the two designs equivalent before abc (sequential induction over the shared flops)
  echo "cell counts differ ($(grep -c . "$TMP/netlist.diff") diff lines); proving equivalence before abc"
  P="proc; flatten; memory; memory_map; opt_clean"
  if ! yosys -q -p "read_verilog -sv $SRC; hierarchy -check -top polyglot_top; $P; rename polyglot_top gold; design -stash g; \
      design -reset; read_verilog -sv -DPOLYGLOT_SIM -noassert $SRC; hierarchy -check -top polyglot_top; $P; rename polyglot_top gate; \
      design -stash s; design -reset; design -copy-from g -as gold gold; design -copy-from s -as gate gate; \
      equiv_make gold gate eq; hierarchy -top eq; opt_clean; equiv_simple -seq 3; equiv_induct; equiv_status -assert" \
      >"$TMP/equiv.log" 2>&1; then
    echo "FAIL: the debug back door changes the synthesized design:" >&2
    head -20 "$TMP/netlist.diff" >&2
    tail -5 "$TMP/equiv.log" >&2
    exit 1
  fi
  echo "equivalent (abc structuring noise only)"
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
