"""Repeat a judged run with the same power-up contents of the data memory in the model and in the chip.

    python same_memory.py JUDGE_DIR SUBMISSION_DIR --sim REPLAY [REPLAY ...] --randomness HEX [--noise 130 131 ...]

The data memory of the chip is not cleared at power-up. The bench fills the memory of the model with random words, and
REPLAY starts with other random words. chip_run.py then reports a difference as soon as a word that nobody has written
appears on MISO, which also happens on the look-ahead bit after the last word of a correct READ_DMEM. That is a fault of
the comparison. Here the pins of the judged run stay as they are. Only the replay gets a prefix: an SPI host writes the
words that the model started with into the chip.

Noise 130 is the content that chip_run.py uses, so that run is the judged run itself. Other numbers repeat the test with
other contents, which shows whether the submission depends on them. Control: the prefix writes every word inverted. Then
each bit of an unwritten word that reaches a pin must differ, so every run that chip_run.py failed must fail again.
"""
import argparse
import random
import sys

import chip_run
import chipbench
from chip_run import replay, rng
from harness import Bench, F_CLK
from lyrebird.chip import Chip
from lyrebird.host import SpiHost
from pathlib import Path
from wires import Fail


def contents(noise):
    """The words that harness.Bench draws for the data memory: first two instruction memories, then the data memory."""
    r = random.Random(noise)
    words = [r.getrandbits(32) for _ in range(2 * 256 + 512)]
    return words[:512], words[512:]


def prefix(words):
    """Pins of a fresh chip to which a host writes the whole data memory. The length keeps the memory schedule."""
    chip = Chip(n_engines=2, f_clk=F_CLK)
    host = SpiHost(chip, sck_div=4)
    host.write_dmem(0, words)
    host.idle(24)
    host.idle(-host.cycle % 3)
    if chip._gl_why or chip.dmem.mem != words:
        raise RuntimeError("the prefix did not fill the memory over the pins")
    return bytes(chip._gl_pins)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("judge_dir")
    ap.add_argument("submission_dir")
    ap.add_argument("--sim", required=True, nargs="+")
    ap.add_argument("--randomness", required=True)
    ap.add_argument("--noise", type=int, nargs="+", default=[130])
    a = ap.parse_args()
    proto, bad = Path(a.judge_dir).resolve().name, 0

    for noise in a.noise:
        imem, dmem = contents(noise)

        class Filled(Bench):
            def __init__(self, *args, **kw):
                super().__init__(*args, **kw)
                if noise == 130 and self.chip.dmem.mem != dmem:
                    raise RuntimeError("harness.py draws the memory in another order")
                self.chip.engines[0].imem[:], self.chip.engines[1].imem[:] = imem[:256], imem[256:]
                self.chip.dmem.mem[:] = dmem

        chipbench.Bench = Filled
        try:
            count, bench = chipbench.play(a.judge_dir, a.submission_dir, rng(a.randomness, "exchanges", proto),
                                          rng(a.randomness, "peer", proto))
        except Fail as e:
            print(f"{proto} noise {noise}: FAIL on the model: {e}")
            bad = 1
            continue
        if bench.chip._gl_why:
            raise RuntimeError(bench.chip._gl_why)
        pins, pre = bytes(bench.chip._gl_pins), prefix(dmem)
        n, skip = len(pins) // 5, len(pre) // 5
        inverted = prefix([w ^ 0xFFFFFFFF for w in dmem])
        for sim in a.sim:
            same = [replay(sim, pre + pins, seed) for seed in (1, 2, 3)]
            ok = same == [(0, f"OK {n + skip}")] * 3
            rc, text = replay(sim, inverted + pins, 1)
            if rc == 1 and text.startswith("MISMATCH clk "):
                text = f"differs at clock {int(text[13:].split(':')[0]) - skip}"
            elif (rc, text) == (0, f"OK {n + skip}"):
                text = "no difference"
            else:
                raise RuntimeError(text)
            print(f"{proto} noise {noise} {Path(sim).name}: {'PASS' if ok else 'FAIL ' + str(same)}, {count} exchanges, "
                  f"{n} clocks; inverted words: {text}")
            bad |= not ok
    return bad


if __name__ == "__main__":
    sys.exit(main())
