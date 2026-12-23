"""Judge one submission of the blind round: the judge's test on the model, then the same pins on the RTL.

    python blind_run.py JUDGE_DIR SUBMISSION_DIR --sim RTL_REPLAY --randomness HEX

JUDGE_DIR/judge.py defines:
    MAX_CLKS, TAIL                                  clocks allowed, clocks to run after the last transaction
    transactions(rng) -> list[dict]                 at least three, payloads from ``rng``
    attach(bench) -> state                          peers and recorded nets
    check(state, bench, txns, replies, tmp)         raises harness.Fail

Exit code 0: pass. 1: the submission failed. 3: the judge's test or the bench broke, which is not a submission.
"""
import argparse
import hashlib
import importlib.util
import random
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2] / "test" / "gl"))

import gl_shadow  # noqa: E402,F401  records the pins of every chip and notices access behind them
from harness import Bench, Fail, run_adapter  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def replay(sim, pins, seed):
    p = subprocess.run([sim, str(seed)], input=bytes(pins), capture_output=True)
    return p.returncode, p.stdout.decode(errors="replace").strip()


def judge(judge_dir, sub_dir, sim, randomness):
    jd = Path(judge_dir)
    j = load("judge", jd / "judge.py")
    seed = hashlib.sha256(f"lyrebird-blind-payload|{randomness}|{jd.name}".encode()).digest()
    txns = j.transactions(random.Random(int.from_bytes(seed, "big")))
    if len(txns) < 3 or len({repr(t) for t in txns}) < 3:
        raise RuntimeError("fewer than three different transactions")
    bench = Bench(max_clks=j.MAX_CLKS)
    state = j.attach(bench)
    try:
        replies = run_adapter(bench, load("adapter", Path(sub_dir) / "adapter.py"), sub_dir, txns, j.TAIL)
    except Fail:
        raise
    except Exception as e:
        if any(Path(f.filename).resolve().is_relative_to(jd.resolve())
               for f in traceback.extract_tb(e.__traceback__)):
            raise                       # a peer of the judge broke
        raise Fail("exception in the submission:\n" + traceback.format_exc()) from e
    chip = bench.chip
    if chip._gl_why:
        raise Fail(f"the chip was changed behind its pins: {chip._gl_why}")
    with tempfile.TemporaryDirectory() as tmp:
        j.check(state, bench, txns, replies, Path(tmp))
    pins = chip._gl_pins
    n = len(pins) // 5
    rc, text = replay(sim, pins, 1)
    if (rc, text) != (0, f"OK {n}"):
        raise Fail(f"the RTL differs from the model: {text}")
    pins[5 * (n // 2) + 2] ^= 8         # the comparison must notice one wrong bit
    rc, text = replay(sim, pins, 1)
    if rc != 1 or not text.startswith(f"MISMATCH clk {n // 2}:"):
        raise RuntimeError(f"the replay accepted a wrong bit: {text}")
    return len(txns), n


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
    print(f"PASS: {txns} transactions, {clks} clocks, RTL pins equal to the model on every clock")
    return 0


if __name__ == "__main__":
    sys.exit(main())
