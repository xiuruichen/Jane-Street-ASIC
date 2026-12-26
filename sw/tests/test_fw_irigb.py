"""IRIG-B DC level shift transmitter (``irigb_dc.pasm``), checked by a decoder that sees only the pin.

From IRIG Standard 200-04 (sections 3.2 and 6.3, tables 3-3, 6-2, 6-5 and 6-6): 100 pulses per second, 10 ms
apart; zero 2 ms, one 5 ms, marker 8 ms; markers at 0, 9, 19, ..., 99; BCD time of year, year and binary seconds
of the day, least significant bit first, at the positions in FIELDS.
"""
import pytest

from fw_helpers import Bench, build, fw_source, ticks_clks
from lyrebird.asm import assemble

TICK = 4                        # clks per 0.25 ms tick, to keep the tests short; the real divider is tested below
MS = 4 * TICK
MARKERS = [0] + list(range(9, 100, 10))
BCD = (1, 2, 4, 8)
FIELDS = {
    "s": ((1, BCD), (6, (10, 20, 40))),
    "m": ((10, BCD), (15, (10, 20, 40))),
    "h": ((20, BCD), (25, (10, 20))),
    "day": ((30, BCD), (35, (10, 20, 40, 80)), (40, (100, 200))),
    "year": ((50, BCD), (55, (10, 20, 40, 80))),
    "sbs": ((80, tuple(1 << k for k in range(9))), (90, tuple(1 << k for k in range(9, 17)))),
}
TIMES = [(26, 358, 12, 34, 57), (99, 366, 23, 59, 59), (0, 1, 0, 0, 0)]        # year, day, h, m, s


def host_words(year, day, h, m, s):
    def bcd(v):
        return v % 10 | v // 10 % 10 << 5 | v // 100 << 10          # one empty position between the digits
    sbs = 3600 * h + 60 * m + s
    line = (bcd(s) << 1 | bcd(m) << 10 | bcd(h) << 20 | bcd(day) << 30 | bcd(year) << 50
            | (sbs & 0x1FF) << 80 | (sbs >> 9) << 90)
    v = 0
    for i in range(100):
        if i not in MARKERS:
            v |= (line >> i & 1) << (i - 1 - i // 10)
    return [v >> 32 * k & 0xFFFFFFFF for k in range(3)]


def simulate(frames, src=None, late=0):
    """Rising edges and widths of all pulses, in clks. The last frame is pushed after ``late`` ms."""
    b = Bench()
    b.add_net("irig", lambda bb: bb.pin(14))
    b.load(0, assemble(src or fw_source("irigb_dc.pasm"), defines={"TICK_CLKS": TICK}), tx_ring=(0, 32))
    words = [host_words(*f) for f in frames]
    b.host.tx_push(0, sum(words[:-1] if late else words, []))
    b.host.start(1)
    if late:
        b.run(late * MS)
        b.host.tx_push(0, words[-1])
    b.run(8000 + len(frames) * 1000 * MS)
    ch = b.rec.changes["irig"]
    return [(c, e - c) for (c, v), (e, _) in zip(ch, ch[1:]) if v]


def decode(pulses):
    """One dict per frame. Every width must be exact, and every pulse of a frame 10 ms after the last one."""
    frames = []
    for k in range(0, len(pulses), 100):
        start = pulses[k][0]
        symbols = []
        for i, (c, w) in enumerate(pulses[k:k + 100]):
            if c != start + 10 * MS * i:
                raise ValueError(f"pulse {i} is not on the 10 ms grid")
            if w not in (2 * MS, 5 * MS, 8 * MS):
                raise ValueError(f"pulse {i} is {w / MS} ms long")
            symbols.append({2: "0", 5: "1", 8: "M"}[w // MS])
        if [i for i, s in enumerate(symbols) if s == "M"] != MARKERS:
            raise ValueError("markers")
        values, used = {}, set(MARKERS)
        for name, parts in FIELDS.items():
            values[name] = sum(w for pos, ws in parts for j, w in enumerate(ws) if symbols[pos + j] == "1")
            used |= {pos + j for pos, ws in parts for j in range(len(ws))}
        if any(symbols[i] != "0" for i in range(100) if i not in used):
            raise ValueError("a one in an unused position")
        if values.pop("sbs") != 3600 * values["h"] + 60 * values["m"] + values["s"]:
            raise ValueError("seconds of the day")
        frames.append((start, tuple(values[n] for n in ("year", "day", "h", "m", "s"))))
    return frames


def check(pulses):
    got = decode(pulses)
    if [t for _, t in got] != TIMES:
        raise ValueError("time")
    if [b[0] - a[0] for a, b in zip(got, got[1:])] != [1000 * MS] * (len(TIMES) - 1):
        raise ValueError("frames are not 1 s apart")


def test_three_frames():
    check(simulate(TIMES))


def test_tick_is_a_quarter_of_a_millisecond():
    assert ticks_clks(build("irigb_dc.pasm")) * 4000 == 60_000_000


def test_line_stays_low_while_the_host_is_late():
    (a, t0), (b, t1) = decode(simulate(TIMES[:2], late=1500))
    assert (t0, t1) == (TIMES[0], TIMES[1])
    assert 1490 * MS < b - a


FAULTS = {
    "MSB first": ("out_shift_right=1", "out_shift_right=0"),
    "ones and zeros swapped": ("jmp !x zero", "jmp x-- zero"),
    "marker 7.75 ms": ("[26]", "[25]"),
    "one 4.75 ms, same period": ("[19]                ; one: 20 ticks high, 20 low\n    set pins, 0 [14]",
                                 "[18]\n    set pins, 0 [15]"),
    "zero 2.25 ms, same period": ("[7]                 ; zero: 8 ticks high, 32 low\n    set pins, 0 [27]",
                                  "[8]\n    set pins, 0 [26]"),
    "gap after a marker too long": ("set pins, 0 [4]", "set pins, 0 [5]"),
    "one pulse too few in a group": ("set y, 8", "set y, 7"),
    "one marker missing": ("set x, 9", "set x, 8"),
    "no marker at index 99": ("    set pins, 1 [26]                ; marker: 32 ticks\n    mov x, isr\n    jmp x-- more\n",
                              "    mov x, isr\n    set pins, 1 [26]\n    jmp x-- more\n    set pins, 0\n"),
    "frame 0.25 ms long": ("set pins, 0 [5]", "set pins, 0 [6]"),
}


@pytest.mark.parametrize("name", FAULTS)
def test_faults_in_the_program_are_seen(name):
    old, new = FAULTS[name]
    src = fw_source("irigb_dc.pasm")
    assert src.count(old) == 1
    with pytest.raises((ValueError, IndexError)):
        check(simulate(TIMES, src=src.replace(old, new)))
