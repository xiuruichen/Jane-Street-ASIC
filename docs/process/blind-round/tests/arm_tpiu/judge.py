"""Blind round, protocol arm_tpiu: CoreSight TPIU formatter on the one-pin asynchronous trace port (TRACESWO).
Chip is the trace source: it writes formatted 16-byte trace frames out of P0 as 8N1 UART at 1 Mbaud.
Spec: ARM IHI 0029E (CoreSight Architecture Specification v3.0), D4.2 frames (p. D4-137 and D4-138, Table D4-1),
D4.2.2 frame sync (p. D4-140, Figure D4-3), D4.2.4 NULL source (p. D4-140). STMicro RM0008 Rev 20 31.17.7 (p. 1106):
UART (NRZ) capture needs 5 % clock accuracy. ARM DDI 0314H 11.x (p. 11-20, Figure 11-11, Table 11-12): UART frame.
Clock 60 MHz: 1 bit = 60 clocks = 1 us.
"""
import random
import tempfile
from pathlib import Path

from harness import F_CLK, Fail
from lyrebird.trace import Recorder, sigrok, write_vcd

TX = 0                          # P0 = TRACESWO
BAUD = 1_000_000                # 60 clocks per bit; TRACESWO divisor CODR = 59 (DDI0314 11.5.3)
BIT = F_CLK // BAUD             # 60
TOL = 0.02                      # judge: each bit within 2 % (the spec allows 5 %; see notes.md)
MAX_CLKS = 3_000_000            # 50 ms
TAIL = 40_000                   # clocks the run goes on after the last transact returns
STREAM = 1                      # trace source ID of the payload
SYNC = [0xFF, 0xFF, 0xFF, 0x7F]  # full frame sync 0x7FFFFFFF, LSB first (Figure D4-3)
DECODER = f"uart:rx=tx:baudrate={BAUD},arm_tpiu"
ANN = "arm_tpiu=data"
DOWN = 10                       # 10 ns per sample for the sigrok readback
LEAD = 500                      # clocks of idle high in the selftest before the first byte


# ---------------------------------------------------------------- transactions

def transactions(rng):
    return [{"data": [rng.randrange(256) for _ in range(rng.randint(4, 12))]} for _ in range(3)]


# ---------------------------------------------------------------- frame packing (the chip's job, used by the selftest)

def pack(tokens, flush=True):
    """Formatter frames for tokens. ("id", n) switches the trace source; ("d", b) is one byte of the current source.

    Odd byte slots (1, 3, ..., 13) are data only. An ID change needs an even slot. If an ID change would land on an
    odd slot, a 0x00 data byte of the current source is put in first (a pad). A change to ID 14 is repeated at slot 0
    of the next frame, because the new ID takes effect from the first data byte after that. Returns (bytes, pads).
    With flush=False, a frame that is not complete at the end is dropped.
    """
    out, slots, aux = [], [], [0] * 8
    cur, dup, pads, i = None, None, 0, 0
    while True:
        if not slots and dup is not None:
            slots.append((dup << 1) | 1)
            aux[0] = 0
            cur, dup = dup, None
            continue
        if len(slots) == 15:
            out += slots + [sum(a << n for n, a in enumerate(aux))]
            slots, aux = [], [0] * 8
            continue
        from_tokens = i < len(tokens)
        if from_tokens:
            t = tokens[i]
        elif slots:
            if not flush:
                return out, pads
            if cur != 0:
                raise ValueError("a flush needs the source switched to 0 first")
            t = ("d", 0)
        else:
            break
        p = len(slots)
        if p % 2 == 1:
            if t[0] == "id":
                slots.append(0)          # pad: 0x00 of the current source
                pads += 1
                continue
            slots.append(t[1])
        elif t[0] == "id":
            slots.append((t[1] << 1) | 1)
            aux[p // 2] = 0              # new ID takes effect at the next byte
            cur = t[1]
            if p == 14:
                dup = t[1]
        else:
            slots.append(t[1] & 0xFE)
            aux[p // 2] = t[1] & 1       # data bit 0 is carried by the aux bit
        if from_tokens:
            i += 1
    return out, pads


def trace_bytes(txns, stream=STREAM, flush=True):
    """Bytes after the sync for the transactions, and the pad count."""
    tokens = [("id", stream)]
    for t in txns:
        tokens += [("d", b) for b in t["data"]]
    tokens.append(("id", 0))
    frames, pads = pack(tokens, flush)
    return frames, pads


# ---------------------------------------------------------------- bench nets

def attach(bench):
    bench.add_net("tx", lambda b: b.pin(TX))
    bench.add_net("drv", lambda b: int(b.driven(TX)))
    return None


# ---------------------------------------------------------------- judge

def level_at(changes, c):
    lvl = None
    for t, v in changes:
        if t <= c:
            lvl = v
        else:
            break
    return lvl


def check(state, bench, txns, replies, tmp):
    rec, start = bench.rec, bench.setup_done
    payload = [b for t in txns for b in t["data"]]
    drv = rec.changes["drv"]
    if level_at(drv, start) != 1 or any(v != 1 for c, v in drv if c > start):
        raise Fail("TRACESWO not driven from setup() on: P0 must stay an output")
    tx = rec.changes["tx"]
    if level_at(tx, start) != 1:
        raise Fail("TRACESWO is low when setup() returns: the idle level is high")
    ch = [(c, v) for c, v in tx if c > start]
    falls = [c for c, v in ch if v == 0]

    got_bytes, s, k = [], (falls[0] if falls else None), 0
    if s is None:
        raise Fail("TRACESWO never went low after setup(): no byte was sent")
    while s is not None:
        for c, _ in ch:                                  # every edge inside this byte lies on the bit grid
            if s < c < s + 10 * BIT:
                off = c - s
                n = round(off / BIT)
                if n == 0 or abs(off - BIT * n) > TOL * BIT * n:
                    raise Fail(f"byte {k}: an edge at clock {c} is {off} clocks after its start bit, not a whole "
                               f"number of 60-clock bit times (2 % allowed)")
        vals = [level_at(tx, s + BIT * j + BIT // 2) for j in range(10)]
        if vals[0] != 0:
            raise Fail(f"byte {k} at clock {s}: start bit sampled high")
        if vals[9] != 1:
            raise Fail(f"byte {k} at clock {s}: stop bit sampled low (framing error, 8N1 needs a high stop bit)")
        got_bytes.append(sum(vals[1 + j] << j for j in range(8)))
        nxt = next((c for c in falls if c > s + 9 * BIT + BIT // 2), None)
        if nxt is not None:
            gap = nxt - (s + 10 * BIT)
            if abs(gap) > TOL * 10 * BIT:
                raise Fail(f"byte {k + 1} starts {gap:+d} clocks off the 600-clock byte grid: a start edge on the "
                           f"wrong part of the bit cell, or an idle (the stream is continuous, no idle allowed)")
        s, k = nxt, k + 1

    if got_bytes[:4] != SYNC:
        shown = " ".join(f"{b:02x}" for b in got_bytes[:4])
        raise Fail(f"trace starts {shown or 'with nothing'}, expected the full frame sync FF FF FF 7F "
                   f"(0x7FFFFFFF, D4.2.2)")

    vcd = Path(tmp) / "tpiu.vcd"
    write_vcd(vcd, rec, names=["tx"], f_clk=F_CLK, real=True, start=start)
    expect = payload + [0] * trace_bytes(txns)[1]     # a pad 0x00 of stream 1 is payload too
    got = [int(t, 16) for _, t in sigrok(vcd, DECODER, ANN, downsample=DOWN)]
    if got != expect:
        g = " ".join(f"0x{b:02x}" for b in got) or "nothing"
        e = " ".join(f"0x{b:02x}" for b in expect)
        raise Fail(f"sigrok arm_tpiu read {g}, expected {e}")


# ---------------------------------------------------------------- selftest and seeds

class FakeBench:
    """Scripted trace for the selftest and seed runs. Same recorder interface as harness.Bench."""

    def __init__(self):
        self.rec = Recorder(["tx", "drv"])
        self.setup_done = LEAD - 1      # setup() returns one clock before the first start bit


def uart_changes(bs, bit=BIT, gaps=None, shift=None, force=None):
    """Level changes (offset clock, level) of 8N1 bytes bs. gaps: {byte index: idle clocks before it};
    shift: {(byte, bit cell): clocks the cell starts late}; force: {(byte, cell): level}."""
    gaps, shift, force = gaps or {}, shift or {}, force or {}
    changes, t = [], 0
    for k, byte in enumerate(bs):
        t += gaps.get(k, 0)
        cells = [0] + [(byte >> j) & 1 for j in range(8)] + [1]
        for j, lev in enumerate(cells):
            changes.append((t + shift.get((k, j), 0), force.get((k, j), lev)))
            t += bit
    return changes


def fake_bench(bs, undriven_at=None, **kw):
    fb = FakeBench()
    events = [(LEAD + t, "tx", lev) for t, lev in uart_changes(bs, **kw)]
    if undriven_at is not None:
        events.append((undriven_at, "drv", 0))
    state = {"tx": 1, "drv": 1}
    fb.rec.log(0, **state)
    for c, name, lev in sorted(events, key=lambda e: e[0]):
        state[name] = lev
        fb.rec.log(c, **state)
    return fb


def run_case(txns, stream=STREAM, flush=True, skip_sync=False, flip_aux=None, payload_flip=None,
             no_bytes=False, **kw):
    expect = txns
    if payload_flip is not None:
        n, bit = payload_flip
        mut = [{"data": list(t["data"])} for t in txns]
        flat = [(i, j) for i, t in enumerate(mut) for j in range(len(t["data"]))]
        i, j = flat[n]
        mut[i]["data"][j] ^= 1 << bit
        txns = mut
    frames, _ = trace_bytes(txns, stream, flush)
    bs = [] if no_bytes else SYNC + frames
    if skip_sync:
        bs = bs[4:]
    if flip_aux is not None:
        fi, n = flip_aux
        bs[4 + 16 * fi + 15] ^= 1 << n
    fb = fake_bench(bs, **kw)
    with tempfile.TemporaryDirectory() as d:
        try:
            check(None, fb, expect, [None] * len(expect), Path(d))
            return "accepted", None
        except Fail as e:
            return "rejected", str(e)


def selftest():
    full = transactions(random.Random(1))
    assert len(full) >= 3 and len({repr(t) for t in full}) >= 3
    pad_txn = None
    rng = random.Random(7)
    for n in range(1, 16):
        cand = [{"data": [rng.randrange(256) for _ in range(n)]}]
        if trace_bytes(cand)[1]:
            pad_txn = cand
            break
    assert pad_txn is not None
    one = [{"data": [0x5A, 0xA5, 0x3C, 0xC3, 0x0F, 0xF0, 0x81, 0x18, 0x66, 0x99, 0x42, 0x24]}]
    cases = [
        ("spec waveform: three transactions with random data, each on stream 1, sync first", full, {}, "accepted"),
        ("legal: payload ends on an even byte, one 0x00 pad before the ID 0 switch", pad_txn, {}, "accepted"),
        ("legal fastest bit: 59 clocks (1.7 % fast)", one, dict(bit=59), "accepted"),
        ("legal slowest bit: 61 clocks (1.7 % slow)", one, dict(bit=61), "accepted"),
        ("bit 62 clocks (3.3 % slow)", one, dict(bit=62), "rejected"),
        ("chip drives the start bit of byte 2 half a bit late (edge on the wrong half of the cell)", full,
         dict(shift={(2, 0): 30}), "rejected"),
        ("stop bit of byte 6 driven low (framing error)", full, dict(force={(6, 9): 0}), "rejected"),
        ("idle of 600 clocks before byte 6", full, dict(gaps={6: 10 * BIT}), "rejected"),
        ("no sync packet: trace starts with frame bytes", full, dict(skip_sync=True), "rejected"),
        ("no bytes at all after setup()", full, dict(no_bytes=True), "rejected"),
        ("aux bit 1 wrong: data bit 0 of frame 0 byte 2 read from the wrong bit", full,
         dict(flip_aux=(0, 1)), "rejected"),
        ("payload on stream 2: nothing for stream 1", full, dict(stream=2), "rejected"),
        ("no flush: last frame not completed, last payload bytes never sent", full,
         dict(flush=False), "rejected"),
        ("payload byte bit 3 flipped in the trace (byte 5 of the payload)", full,
         dict(payload_flip=(5, 3)), "rejected"),
        ("P0 released after setup()", full, dict(undriven_at=LEAD + 30 * BIT), "rejected"),
    ]
    ok = True
    for name, txns, kw, want_v in cases:
        verdict, why = run_case(txns, **kw)
        print(f"{name} -> {verdict}" + (f": {why}" if why else ""))
        ok &= verdict == want_v
    if not ok:
        raise SystemExit("selftest: unexpected verdict")
    print("selftest passed")


def seeds(n=20):
    for seed in range(n):
        txns = transactions(random.Random(seed))
        assert len(txns) >= 3 and len({repr(t) for t in txns}) >= 3
        verdict, why = run_case(txns)
        print(f"seed {seed}: {verdict}" + (f": {why}" if why else ""))
        if verdict != "accepted":
            raise SystemExit(1)
    print(f"{n} seeds passed")


if __name__ == "__main__":
    import sys
    if "--seeds" in sys.argv:
        seeds()
    else:
        selftest()
    sys.exit(0)
