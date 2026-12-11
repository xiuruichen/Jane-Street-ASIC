"""P10: HD44780 4-bit LCD driver, sigrok parallel decoder + nibble reassembly."""
import pytest

from fw_helpers import Bench, build
from fw_models import first_change, sigrok_run
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
PRETEND = 200_000          # 10 us tick at div 2: the VCD time base seen by the decoder


def run_lcd(chars):
    prog = build("hd44780_4bit.pasm", TICK=2)
    b = Bench()
    for n, p in (("d4", 0), ("d5", 1), ("d6", 2), ("d7", 3), ("e", 4), ("rs", 5)):
        b.add_net(n, lambda b, p=p: b.pin(p))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.tx_push(0, [rs << 31 | v << 23 for rs, v in chars])
    b.host.start(1)
    b.run((128 + 13 + 4 + 2 + 2 + (5 + len(chars)) * 34 + 2) * 33 * 2 + 4000)
    return b, prog


CHARS = [(1, ord("H")), (1, ord("i")), (0, 0xC0), (1, ord("!")), (0, 0x01)]


def captured_bytes(b):
    """Reference: sample D4-D7 and RS at every falling edge of E, then join nibble pairs."""
    nibs = []
    for c, v in b.rec.changes["e"]:
        if v == 0 and c > 100:
            n = sum(b.rec.level_at(f"d{4 + i}", c - 1) << i for i in range(4))
            nibs.append((n, b.rec.level_at("rs", c - 1)))
    return nibs


def test_lcd_init_and_bytes():
    b, prog = run_lcd(CHARS)
    nibs = captured_bytes(b)
    assert [n for n, rs in nibs[:4]] == [3, 3, 3, 2]
    by = [(rs, hi << 4 | lo) for (hi, rs), (lo, _) in zip(nibs[4::2], nibs[5::2])]
    assert [v for rs, v in by[:5]] == [0x28, 0x08, 0x01, 0x06, 0x0C]
    assert all(rs == 0 for rs, v in by[:5])
    assert by[5:] == CHARS


@needs_sigrok
def test_lcd_sigrok_parallel(tmp_path):
    b, prog = run_lcd(CHARS)
    start = first_change(b.rec, "e", 1) - 50
    out = sigrok_run(tmp_path, b, ["d4", "d5", "d6", "d7", "rs", "e"],
                     "parallel:clk=e:d0=d4:d1=d5:d2=d6:d3=d7:d4=rs:clock_edge=falling", "parallel",
                     start=start, f_clk=PRETEND, real=True, downsample=10)
    vals = [int(t, 16) for d, t in out]
    exp = [3, 3, 3, 2]
    for v in [0x28, 0x08, 0x01, 0x06, 0x0C]:
        exp += [v >> 4, v & 15]
    for rs, v in CHARS:
        exp += [rs << 4 | v >> 4, rs << 4 | v & 15]
    # the VCD ends at the last pin change, so the decoder drops the final nibble
    assert vals == exp[:-1], (vals, exp)
