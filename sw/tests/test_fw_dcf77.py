"""DCF77 generator firmware (``dcf77_tx.pasm``), decoded by sigrok-cli ``dcf77``.

The host side (the minute built from a date, BCD fields and even parity) is written in this file from the DCF77 frame
description and is independent of the firmware. The firmware only times the marks. The run uses a 10 kHz pretend clock (the
divider scales, the instruction stream is the same); the VCD is written with the same clock so sigrok sees the real timing.
Exact mark and period lengths are asserted on the trace, and the real 60 MHz divider (60000 clks per ms) is asserted on the
assembled program."""
import pytest

from fw_helpers import Bench, build, fw_source, ticks_clks
from lyrebird.asm import assemble
from lyrebird.trace import have_sigrok, sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
FCLK = 10_000                    # pretend clock: 1 ms = 10 clks
MS = FCLK // 1000


def bcd(n, bits):
    v = (n // 10) << 4 | n % 10
    return [v >> i & 1 for i in range(bits)]


def parity(bits):
    return [sum(bits) & 1]


def minute_bits(minute, hour, day, dow, month, year, cest=0):
    """The 59 bits of one minute, even parity as in the DCF77 description."""
    b = [0] + [0] * 14 + [0, 0, cest, 1 - cest, 0, 1]                 # start of minute, weather, call, announce, CEST, CET, leap, start of time
    m = bcd(minute, 7)
    h = bcd(hour, 6)
    d = bcd(day, 6) + bcd(dow, 3) + bcd(month, 5) + bcd(year, 8)
    b += m + parity(m) + h + parity(h) + d + parity(d)
    assert len(b) == 59
    return b


def ms_vcd(path, b):
    """The trace as a VCD with a 1 ms timescale (a mark is then 100 or 200 samples, not 10^8)."""
    ch = [(c // MS, v) for c, v in b.rec.changes["dcf"] if c > 100]
    base = next(ms for ms, v in ch if v == 1) - 2006        # time zero 2 s before the first mark (the minute marker)
    ev = {}
    for ms, v in ch:
        ev[max(ms - base, 1)] = v
    lines = ["$timescale 1 ms $end", "$scope module chip $end", "$var wire 1 ! dcf $end", "$upscope $end", "$enddefinitions $end",
             "#0", "0!"]
    for ms in sorted(ev):
        lines += [f"#{ms}", f"{ev[ms]}!"]
    lines.append(f"#{b.rec.end // MS - base + 1}")
    path.write_text("\n".join(lines) + "\n")


def exact(b, minutes):
    """Mark widths, the 1000 ms second and the 2000 ms minute marker straight from the trace."""
    ch = [(c, v) for c, v in b.rec.changes["dcf"] if c > 100]
    rises = [c for c, v in ch if v == 1]
    widths = [(nxt - c) // MS for (c, v), (nxt, _) in zip(ch, ch[1:]) if v == 1]
    gaps = [(y - x) // MS for x, y in zip(rises, rises[1:])]
    bits = [x for m in minutes for x in m]
    exp_gaps = []
    for m in minutes:
        exp_gaps += [1000] * (len(m) - 1) + [2000]
    return widths[: len(bits)] == [100 * (1 + x) for x in bits] and gaps[: len(exp_gaps) - 1] == exp_gaps[:-1]


def run(words, source=None, fclk=FCLK, seconds=None):
    prog = build("dcf77_tx.pasm", FCLK=fclk) if source is None else assemble(source.replace("FCLK 60000000", f"FCLK {fclk}"))
    b = Bench()
    b.add_net("dcf", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, 128))
    b.host.tx_push(0, words)
    b.host.start(1)
    b.run(int(((seconds or len(words)) + 0.5) * fclk))
    return b


MIN1 = minute_bits(42, 13, 5, 2, 5, 26)
MIN2 = minute_bits(43, 13, 5, 2, 5, 26, cest=1)
WORDS = [2, 2] + MIN1 + [2] + MIN2 + [2]


def test_real_clock_divider_is_one_ms():
    prog = build("dcf77_tx.pasm")
    assert ticks_clks(prog) == 60000, ticks_clks(prog)


def test_mark_and_second_lengths_are_exact():
    b = run(WORDS)
    ch = [(c, v) for c, v in b.rec.changes["dcf"] if c > 100]
    rises = [c for c, v in ch if v == 1]
    widths = [(nxt - c) // MS for (c, v), (nxt, _) in zip(ch, ch[1:]) if v == 1]
    bits = MIN1 + MIN2
    assert widths[: len(MIN1)] == [100 * (1 + x) for x in MIN1]
    assert widths[len(MIN1):][: len(MIN2)] == [100 * (1 + x) for x in MIN2]
    gaps = [(y - x) // MS for x, y in zip(rises, rises[1:])]
    assert gaps[: len(MIN1) - 1] == [1000] * (len(MIN1) - 1)
    assert gaps[len(MIN1) - 1] == 2000, gaps[len(MIN1) - 1]            # second 59 has no mark
    assert bits


@needs_sigrok
def test_sigrok_decodes_the_time(tmp_path):
    b = run(WORDS)
    ann = ":".join("dcf77=" + n for n in ("minute", "minute-parity", "hour", "hour-parity", "day", "day-of-week", "month", "year",
                                         "date-parity", "warnings", "start-of-minute", "start-of-time", "cest", "cet"))
    ms_vcd(tmp_path / "d.vcd", b)
    out = sigrok(tmp_path / "d.vcd", "dcf77:data=dcf", ann)
    txt = [t for d, t in out]
    assert not [t for t in txt if "INVALID" in t or "!=" in t or "nvalid" in t], txt
    assert txt.count("Minutes: 42") == 1 and txt.count("Minutes: 43") == 1, txt
    assert txt.count("Hours: 13") == 2 and txt.count("Day: 5") == 2 and txt.count("Year: 26") == 2, txt
    assert [t for t in txt if t.startswith("Month")] == ["Month: 5 (May)"] * 2, txt
    assert [t for t in txt if t.startswith("Day of week")] == ["Day of week: 2 (Tuesday)"] * 2, txt
    assert txt.count("Minute parity: OK") == 2 and txt.count("Date parity: OK") == 2 and txt.count("Hour parity: OK") == 2, txt


def decoded_ok(tmp_path, source):
    b = run(WORDS, source=source)
    ann = ":".join("dcf77=" + n for n in ("minute", "hour", "day", "month", "year", "minute-parity", "date-parity", "warnings"))
    ms_vcd(tmp_path / "d.vcd", b)
    out = sigrok(tmp_path / "d.vcd", "dcf77:data=dcf", ann)
    txt = [t for d, t in out]
    return ("Minutes: 42" in txt and "Hours: 13" in txt and "Year: 26" in txt
            and not [t for t in txt if "INVALID" in t or "nvalid" in t] and exact(b, [MIN1]))


FAULTS = {
    "mark of a 0 too short (60 ms)": ("    ms 99                           ; mark 100 ticks", "    ms 59                           ; mark 100 ticks"),
    "mark of a 1 too long (260 ms)": ("    ms 199                          ; mark 200 ticks", "    ms 259                          ; mark 200 ticks"),
    "second too long": ("    ms 893", "    ms 993"),
    "no gap in second 59 (a mark is sent)": ("    ms 994                          ; second 59: no mark, 1000 ticks in all\n    jmp top", "    set pins, 1\n    ms 99\n    set pins, 0\n    ms 893\n    jmp top"),
}


@needs_sigrok
def test_good_firmware_passes_the_fault_scenario(tmp_path):
    assert decoded_ok(tmp_path, fw_source("dcf77_tx.pasm"))


@needs_sigrok
@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(tmp_path, name):
    old, new = FAULTS[name]
    src = fw_source("dcf77_tx.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    assert not decoded_ok(tmp_path, bad), name
