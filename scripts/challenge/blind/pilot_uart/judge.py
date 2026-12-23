"""Pilot, not part of the round: UART 8N1 transmit at 115200 baud. It shows judges the shape of a test."""
import sys

from harness import F_CLK, Fail
from lyrebird.trace import sigrok, write_vcd

TX, BAUD = 13, 115200
MAX_CLKS, TAIL = 1_000_000, 12 * F_CLK // BAUD


def transactions(rng):
    return [{"data": [rng.randrange(256) for _ in range(n)]} for n in (1, 3, 5)]


def attach(bench):
    bench.add_net("tx", lambda b: b.pin(TX))
    return None


def check_trace(changes, start, txns, tmp, rec):
    edges = [c for c, _ in changes if c > start]
    if not edges:
        raise Fail("TX never changed after setup()")
    for a, b in zip(edges, edges[1:]):
        bits = (b - a) * BAUD / F_CLK
        if bits < 11 and abs(bits - round(bits)) > 0.2:
            raise Fail(f"an edge at clock {b} is {bits:.2f} bit times after the previous one")
    vcd = tmp / "t.vcd"
    write_vcd(vcd, rec, ["tx"], f_clk=F_CLK, real=True, start=start)
    got = [int(t, 16) for _, t in sigrok(vcd, f"uart:rx=tx:baudrate={BAUD}", "uart=rx-data", downsample=100)]
    want = [b for t in txns for b in t["data"]]
    if got != want:
        raise Fail(f"sigrok uart read {got}, expected {want}")


def check(state, bench, txns, replies, tmp):
    check_trace(bench.rec.changes["tx"], bench.setup_done, txns, tmp, bench.rec)


def selftest():
    import random
    import tempfile
    from pathlib import Path
    from lyrebird.trace import Recorder

    def wave(txns, flip=None, baud=BAUD):
        rec, t = Recorder(["tx"]), 1000.0
        rec.log(0, tx=1)
        bits = [b for x in txns for v in x["data"] for b in [0, *((v >> i) & 1 for i in range(8)), 1]]
        if flip is not None:
            bits[flip] ^= 1
        for b in bits:
            rec.log(round(t), tx=b)
            t += F_CLK / baud
        rec.log(round(t) + 9000, tx=0)      # ends the recording
        return rec

    txns = transactions(random.Random(1))
    for name, kw, ok in (("correct", {}, 1), ("one data bit wrong", dict(flip=4), 0), ("8 % slow", dict(baud=BAUD * .92), 0)):
        rec = wave(txns, **kw)
        with tempfile.TemporaryDirectory() as d:
            try:
                check_trace(rec.changes["tx"][:-1], 100, txns, Path(d), rec)
                verdict = "accepted"
            except Fail as e:
                verdict = f"rejected: {e}"
        print(name, "->", verdict)
        assert (verdict == "accepted") == bool(ok)


if __name__ == "__main__":
    selftest()
    sys.exit(0)
