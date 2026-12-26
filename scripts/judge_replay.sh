#!/usr/bin/env bash
# One-command judge replay for the Lyrebird protocol-emulator submission.
#
#   ./scripts/judge_replay.sh            # quick: model demo + key model tests + formal timing + lockstep build
#   ./scripts/judge_replay.sh full       # adds the full model suite and the full lockstep suite
#
# The script does not harden the chip. The committed src/ is a copy of rtl/ (the
# current chip); the GDS, precheck and gate-level evidence are CI artifacts of
# run 51655282802 (tag v6-closes), linked in docs/judge-replay.md. Everything this script reports
# is run locally, from this checkout, with the Python environment and the
# open-source tools named in the output.
set -uo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT" || exit 2

MODE=${1:-quick}
case "$MODE" in
  quick|full) ;;
  -h|--help|help)
    sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'
    exit 0
    ;;
  *)
    echo "usage: $0 [quick|full]" >&2
    exit 2
    ;;
esac

PY=${PYTHON:-python3}
LOGDIR=$(mktemp -d "${TMPDIR:-/tmp}/lyrebird-replay.XXXXXX")
PASS=0
FAIL=0
SKIP=0

step() { printf '\n== %s\n' "$*"; }
ok()   { printf 'PASS: %s\n' "$*"; PASS=$((PASS + 1)); }
bad()  { printf 'FAIL: %s\n' "$*"; FAIL=$((FAIL + 1)); }
skp()  { printf 'SKIP: %s\n' "$*"; SKIP=$((SKIP + 1)); }

run_log() {
  local name=$1
  shift
  local log="$LOGDIR/$name.log"
  if "$@" >"$log" 2>&1; then
    grep -E '^[= ]*[0-9]+ passed' "$log" | tail -n 1 | sed 's/^/    /'      # pytest: tests passed and skipped
    ok "$name"
    return 0
  fi
  bad "$name (log: $log)"
  tail -n 25 "$log" | sed 's/^/    /'
  return 1
}

# Toolchain environment used by the RTL and formal jobs. Missing tools turn the
# relevant step into a SKIP, not a failure: the Python model is self-contained.
if [ -f scripts/env.sh ]; then
  # shellcheck disable=SC1091
  . scripts/env.sh
fi

printf 'Lyrebird judge replay: %s mode\n' "$MODE"
printf 'repo: %s\n' "$ROOT"
printf 'log:  %s\n' "$LOGDIR"
git -C "$ROOT" log --oneline -1 2>/dev/null || true

step "Python environment"
if "$PY" -c 'import sys, lyrebird; print(sys.version.split()[0], lyrebird.__file__)' >"$LOGDIR/python.log" 2>&1; then
  cat "$LOGDIR/python.log" | sed 's/^/    /'
  ok "lyrebird imports"
else
  cat "$LOGDIR/python.log" | sed 's/^/    /'
  bad "lyrebird is not installed (run: pip install -e \"sw[dev]\")"
  printf '\nSummary: %d passed, %d failed, %d skipped. Logs: %s\n' "$PASS" "$FAIL" "$SKIP" "$LOGDIR"
  exit 1
fi

step "Generated RTL and ISA tables are fresh"
(cd sw && "$PY" -m lyrebird.gen_hw --check) >"$LOGDIR/gen.log" 2>&1 \
  && ok "gen_hw --check" \
  || { bad "gen_hw --check (log: $LOGDIR/gen.log)"; tail -n 25 "$LOGDIR/gen.log" | sed 's/^/    /'; }

step "UART firmware on the cycle-exact chip model, decoded by the reference decoder"
if "$PY" - "$LOGDIR/demo.vcd" >"$LOGDIR/demo.log" 2>&1 <<'PY'
import sys
sys.path.insert(0, "sw/tests")
from fw_helpers import Bench, build
from lyrebird.refdec import uart_decode
from lyrebird.trace import write_vcd

prog = build("uart_tx_line.pasm", BAUD=115200)
b = Bench(n=2)
b.add_net("tx", lambda b: b.pin(14))
b.load(0, prog, tx_ring=(0, 32))
b.host.start(1)
b.host.tx_push(0, list(b"Hello, Lyrebird!"))
bit = 60e6 / 115200
b.run(16 * 10 * bit + 2000)
got = bytes(v for v, ok in uart_decode(b.rec.changes["tx"], bit, b.host.cycle))
write_vcd(sys.argv[1], b.rec, ["tx"])
assert got.startswith(b"Hello"), got
print("decoded:", got)
PY
then
  sed 's/^/    /' "$LOGDIR/demo.log"
  ok "model UART decode"
else
  bad "model UART decode (log: $LOGDIR/demo.log)"
  tail -n 25 "$LOGDIR/demo.log" | sed 's/^/    /'
fi

step "Model, assembler, CRC, coder and divider tests"
if (cd sw && "$PY" -m pytest -q tests/test_asm_roundtrip.py tests/test_crc.py \
      tests/test_coder.py tests/test_divider.py tests/test_engine.py) \
      >"$LOGDIR/model-tests.log" 2>&1; then
  tail -n 3 "$LOGDIR/model-tests.log" | sed 's/^/    /'
  ok "model test slice"
else
  bad "model test slice (log: $LOGDIR/model-tests.log)"
  tail -n 25 "$LOGDIR/model-tests.log" | sed 's/^/    /'
fi

if [ "$MODE" = full ]; then
  # pytest-xdist (in the dev extras) runs the long suites on several processes: JOBS=N, default 4.
  par=""
  "$PY" -c "import xdist" 2>/dev/null && par="-n ${JOBS:-4}"
  step "Full model suite"
  # test_whole_suite_under_div_min_2 only starts this same suite in this same mode again.
  run_log model-full bash -c 'cd sw && "$0" -m pytest -q --div-min=2 --deselect tests/test_fw_div2.py::test_whole_suite_under_div_min_2 $1' "$PY" "$par"
fi

step "Formal proofs on the real engine RTL"
if command -v sby >/dev/null 2>&1; then
  if [ "$MODE" = full ]; then
    run_log formal-all bash -c 'cd formal && ./run.sh'
  else
    run_log formal-timing bash -c 'cd formal && ./check_leaves.sh && sby -f -d work/timing timing.sby prove'
  fi
else
  skp "sby not found (install oss-cad-suite and source scripts/env.sh)"
fi

step "Lockstep RTL vs. golden model (Verilator)"
if command -v verilator >/dev/null 2>&1; then
  # The full suite also has tests on a second build with FIFO depth 4.
  target=build/vproc
  [ "$MODE" = full ] && target=all4
  if run_log lockstep-build make -C test/lockstep "$target"; then
    if [ "$MODE" = full ]; then
      run_log lockstep-full env HYPOTHESIS_PROFILE=ci "$PY" -m pytest -q $par test/lockstep
    else
      # One directed test keeps this replay short. The full random and
      # long-run suites are the 'full' mode and the CI lockstep job.
      run_log lockstep-smoke "$PY" -m pytest -q test/lockstep/test_r3_lockstep.py -k test_set_x_y
    fi
  fi
else
  skp "verilator not found"
fi

step "GDS, precheck and gate-level evidence (CI, not rebuilt here)"
if [ -d src ]; then
  printf '    committed src/: a copy of rtl/ (generated)\n'
fi
printf '    gds + precheck + gl_test: see the Actions runs linked in docs/judge-replay.md\n'
printf '    v6-closes (tag): GDS, precheck and gl_test green in run 51655282802; gl_test replays 63,366 pin cycles (zero-delay, no SDF)\n'
skp "GDS/GL not rebuilt locally; use the linked CI artifacts"

printf '\nSummary: %d passed, %d failed, %d skipped.\n' "$PASS" "$FAIL" "$SKIP"
printf 'Logs: %s\n' "$LOGDIR"
[ "$FAIL" -eq 0 ]
