"""Judge one submission of the invented round: the judge's test on the model, then the same pins on the RTL.

    python chip_run.py JUDGE_DIR SUBMISSION_DIR --sim REPLAY --randomness HEX

JUDGE_DIR is named after the protocol (p01 to p50) and holds judge.py, whose interface is described in wires.py.
SUBMISSION_DIR is described in chipbench.py. REPLAY is the RTL (scripts/challenge/blind/build_replay.sh) or a netlist
(test/gl/Makefile).

Exit code 0: pass. 1: the submission failed. 3: the judge's test or the bench broke, which is not a submission.
"""
import argparse
import hashlib
import random
import subprocess
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "blind"), str(HERE.parents[2] / "test" / "gl")]

import gl_shadow  # noqa: E402,F401  records the pins of every chip and notices access behind them
from chipbench import play  # noqa: E402
from wires import Fail  # noqa: E402


def rng(randomness, part, proto):
    text = f"lyrebird-invented-payload|{randomness}|{part}|{proto}"
    return random.Random(int.from_bytes(hashlib.sha256(text.encode()).digest(), "big"))


def replay(sim, pins, seed):
    p = subprocess.run([sim, str(seed)], input=bytes(pins), capture_output=True)
    return p.returncode, p.stdout.decode(errors="replace").strip()


def judge(judge_dir, sub_dir, sim, randomness):
    proto = Path(judge_dir).resolve().name
    count, bench = play(judge_dir, sub_dir, rng(randomness, "exchanges", proto), rng(randomness, "peer", proto))
    chip = bench.chip
    if chip._gl_why:
        raise Fail(f"the chip was changed behind its pins: {chip._gl_why}")
    pins = chip._gl_pins
    n = len(pins) // 5
    rc, text = replay(sim, pins, 1)
    if (rc, text) != (0, f"OK {n}"):
        raise Fail(f"the replay differs from the model: {text}")
    pins[5 * (n // 2) + 2] ^= 8         # the comparison must notice one wrong bit
    rc, text = replay(sim, pins, 1)
    if rc != 1 or not text.startswith(f"MISMATCH clk {n // 2}:"):
        raise RuntimeError(f"the replay accepted a wrong bit: {text}")
    return count, n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("judge_dir")
    ap.add_argument("submission_dir")
    ap.add_argument("--sim", required=True)
    ap.add_argument("--randomness", required=True)
    a = ap.parse_args()
    try:
        txns, clks = judge(a.judge_dir, a.submission_dir, a.sim, a.randomness)
    except Fail as e:
        print(f"FAIL: {e}")
        return 1
    except Exception:
        traceback.print_exc()
        return 3
    print(f"PASS: {txns} exchanges, {clks} clocks, pins of the replay equal to the model on every clock")
    return 0


if __name__ == "__main__":
    sys.exit(main())
