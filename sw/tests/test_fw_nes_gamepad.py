"""NES gamepad reader at the real 60 MHz clock. Oracles: sigrok ``spi`` (mode 2, LATCH as chip select)
stacked with ``nes_gamepad``, and a pad model written from the NES pad description (self-model)."""
import pytest

from fw_helpers import Bench, build, fw_source
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
US = 60
SIGROK = {"Up": "North", "Down": "South", "Left": "West", "Right": "East"}   # the decoder names the d-pad by compass point
NAMES = ["A", "B", "Select", "Start", "Up", "Down", "Left", "Right"]


class Pad:
    """Shift register: LATCH high loads it, the first bit is on DATA, every CLK rising edge shifts."""

    def __init__(self, pressed):
        self.btn = [n in pressed for n in NAMES]
        self.idx = 0
        self.latch = 0
        self.clk = 1
        self.rises = 0

    def __call__(self, b, cycle):
        latch = b.pin(0)
        clk = b.pin(1) if b.driven(1) else 1          # idle high (pull-up) until the chip drives it
        if latch:
            self.idx = 0
        if clk and not self.clk and not latch:
            self.idx += 1
            self.rises += 1
        self.clk, self.latch = clk, latch
        data = 0 if self.idx < 8 and self.btn[self.idx] else 1
        b.set_in(8, data)


def run(pressed, reads=1, source=None):
    pad = Pad(pressed)
    b = Bench()
    b.add_net("latch", lambda b: b.pin(0))
    b.add_net("clk", lambda b: b.pin(1))
    b.add_net("data", lambda b: b.ext_ui & 1)
    b.devices.append(pad)
    prog = build("nes_gamepad_read.pasm") if source is None else assemble(source)
    b.load(0, prog, tx_ring=(0, 8), rx_ring=(8, 16))
    b.host.start(1)
    for _ in range(reads):
        b.host.tx_push(0, [1])
    got = b.drain_rx(0, reads, limit=40_000)
    b.run(1000)
    return b, got, pad


@pytest.mark.parametrize("pressed", [[], ["A"], ["Start", "Right"], NAMES, ["B", "Up", "Left"]])
def test_nes_read_buttons_and_timing(pressed):
    b, got, pad = run(pressed)
    want = sum((0 if n in pressed else 1) << (7 - i) for i, n in enumerate(NAMES))
    assert got == [want]
    assert pad.rises == 8
    lat = [(c, v) for c, v in b.rec.changes["latch"] if c > 1000]
    assert abs((lat[1][0] - lat[0][0]) - 12 * US) <= 2          # LATCH 12 us
    clk = [(c, v) for c, v in b.rec.changes["clk"] if c > lat[0][0]]
    lows = [c2 - c1 for (c1, v1), (c2, v2) in zip(clk, clk[1:]) if v1 == 0]
    highs = [c2 - c1 for (c1, v1), (c2, v2) in zip(clk, clk[1:]) if v1 == 1]
    assert lows and all(abs(w - 6 * US) <= 2 for w in lows), lows
    assert all(abs(w - 6 * US) <= 2 for w in highs[:-1]), highs


def test_nes_two_reads_and_planted_wrong_button_is_visible():
    b, got, pad = run(["Select"], reads=2)
    assert got == [0b11011111] * 2
    assert got[0] != 0b11111111                      # a planted missing press would read as nothing pressed


@needs_sigrok
@pytest.mark.parametrize("pressed", [["A", "Start"], ["Down"], []])
def test_nes_agrees_with_sigrok_nes_gamepad(tmp_path, pressed):
    from polyglot.trace import sigrok, write_vcd
    b, got, pad = run(pressed)
    vcd = tmp_path / "nes.vcd"
    write_vcd(vcd, b.rec, ["latch", "clk", "data"], real=True, start=1000)
    out = sigrok(vcd, "spi:clk=clk:miso=data:cpol=1:cpha=0,nes_gamepad",
                 "nes_gamepad=button:no-press:not-connected")
    txt = " ".join(t for _, t in out)
    if pressed:
        for n in pressed:
            assert SIGROK.get(n, n).lower() in txt.lower(), (n, txt)
    else:
        assert "no" in txt.lower() and "press" in txt.lower(), txt


# ---- planted faults: the pad model plus a timing/count checker must flag each one ---------------
def violations(pressed, source=None):
    """Everything the oracle can see wrong with one read: the byte, the clock count, LATCH and CLK widths."""
    try:
        b, got, pad = run(pressed, source=source)
    except AssertionError:
        return ["no word returned"]
    want = sum((0 if n in pressed else 1) << (7 - i) for i, n in enumerate(NAMES))
    bad = []
    if got != [want]:
        bad.append(f"byte {got} != {want}")
    if pad.rises != 8:
        bad.append(f"{pad.rises} clock pulses")
    lat = [(c, v) for c, v in b.rec.changes["latch"] if c > 1000]
    if len(lat) < 2 or abs((lat[1][0] - lat[0][0]) - 12 * US) > 2:
        bad.append("latch width")
    clk = [(c, v) for c, v in b.rec.changes["clk"] if lat and c > lat[0][0]]
    lows = [c2 - c1 for (c1, v1), (c2, v2) in zip(clk, clk[1:]) if v1 == 0]
    if not lows or any(abs(w - 6 * US) > 2 for w in lows):
        bad.append("clock low width")
    return bad


FAULTS = {
    "seven clocks": ("set x, 7", "set x, 6"),
    "nine clocks": ("set x, 7", "set x, 8"),
    "short latch": ("set pins, 3 [11]", "set pins, 3 [3]"),
    "fast clock low": ("set pins, 0 [4]", "set pins, 0 [1]"),
    "sample after the rising edge": ("in pins, 1                      ; sample at the end of the 6 us low phase\n    set pins, 2 [4]",
                                     "set pins, 2 [4]\n    in pins, 1"),
}


def test_good_firmware_has_no_violations():
    assert violations(["Start", "Down"]) == []


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_flagged(name):
    old, new = FAULTS[name]
    src = fw_source("nes_gamepad_read.pasm")
    assert old in src, name
    assert violations(["Start", "Down"], source=src.replace(old, new, 1)), name
