"""WS2801 LED chain firmware (``ws2801_tx.pasm``) against a WS2801 chain model written from the datasheet.

Oracle (independent of the firmware): ``WS2801Chain`` sees only CKI (P0) and SDI (P1). Rules taken from the WorldSemi
WS2801 Preliminary V0.3 (Nov 2008): data is read into the shift registers on each CKI rising edge (General
Description, page 1); a CKI low period longer than 500 us resets the status register and latches the shift-register
data (page 11); the chips relay the bits after their 24th rising edge, so the first 24-bit frame belongs to the chip
nearest the controller; the frame is R7..R0, G7..G0, B7..B0, MSB first (Fig 10, page 12). The model also flags any SDI
change while CKI is high. No setup or hold numbers are in the datasheet extract, so none are checked.

Second oracle: sigrok-cli ``spi`` (mode 0) chained to ``rgb_led_spi``, which groups three bytes as R, G, B.
"""
import pytest

from fw_helpers import Bench, build, fw_source
from fw_models import sigrok_run
from lyrebird.asm import assemble
from lyrebird.trace import F_CLK, have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")

US = F_CLK // 1_000_000
LATCH_LOW = 500 * US                 # datasheet: CKI low more than 500 us latches
COLOURS = [0xFF8000, 0x102030, 0x00FF7F, 0xC3A5F0]


class WS2801Chain:
    """Chain of WS2801 chips on CKI (pin 0) and SDI (pin 1). ``n`` chips; chip k holds the k-th 24-bit frame."""

    def __init__(self, n):
        self.n = n
        self.bits: list[int] = []
        self.leds = [0] * n
        self.history: list[list[int]] = []   # LED values after each latch
        self.violations = 0
        self.low = 0
        self.latched = False
        self.prev_clk = 1
        self.prev_sdi = 0

    def __call__(self, b: Bench, cycle: int) -> None:
        clk, sdi = b.pin(0), b.pin(1)
        if clk == 1 and sdi != self.prev_sdi:
            self.violations += 1                     # data must not change while CKI is high
        if clk == 0:
            self.low += 1
            if self.low > LATCH_LOW and not self.latched:
                self._latch()
        else:
            if self.prev_clk == 0:
                self.bits.append(sdi)                # rising edge: read SDI
            self.low = 0
            self.latched = False
        self.prev_clk, self.prev_sdi = clk, sdi

    def _latch(self) -> None:
        self.latched = True
        for k in range(self.n):
            frame = self.bits[24 * k: 24 * k + 24]
            if len(frame) == 24:
                v = 0
                for bit in frame:                    # first bit received is the MSB (R7)
                    v = v << 1 | bit
                self.leds[k] = v
        self.history.append(list(self.leds))
        self.bits = []                               # status register reset


def run(batches, latch_ticks=None, source=None):
    """Send each batch (a list of LED words) back to back. The firmware latches after each batch."""
    if source is not None:
        prog = assemble(source)
    elif latch_ticks is None:
        prog = build("ws2801_tx.pasm")
    else:
        prog = build("ws2801_tx.pasm", LATCH_TICKS=latch_ticks)
    chips = WS2801Chain(len(batches[0]))
    b = Bench()
    b.devices.append(chips)
    b.add_net("clk", lambda b: b.pin(0))
    b.add_net("sdi", lambda b: b.pin(1))
    b.load(0, prog, tx_ring=(0, 16))
    words = [w for batch in batches for w in [len(batch)] + list(batch)]
    b.host.tx_push(0, words)
    b.host.start(1)
    # 51 ticks per LED, latch 6000 ticks at 100 ns (div 6 = 6 clks per tick), plus margin
    n_leds = sum(len(x) for x in batches)
    b.run((51 * n_leds + 6100 * len(batches)) * 6 + 2000)
    return b, chips


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_each_chip_latches_its_own_frame(n):
    words = COLOURS[:n]
    b, chips = run([words])
    assert chips.history == [words]
    assert chips.violations == 0


@needs_sigrok
def test_sigrok_rgb_led_spi_decodes_the_frames(tmp_path):
    words = COLOURS[:3]
    b, chips = run([words])
    out = sigrok_run(tmp_path, b, ["clk", "sdi"], "spi:clk=clk:mosi=sdi:cpol=0:cpha=0,rgb_led_spi",
                     "rgb_led_spi=rgb", downsample=1)
    got = [int(t[1:], 16) for d, t in out if t.startswith("#")]
    assert got == words


# Two batches back to back: with a latch shorter than 500 us the second batch's bits pile onto the first.
BATCHES = [COLOURS[:3], COLOURS[1:4]]


def scenario(source=None, latch_ticks=None):
    b, chips = run(BATCHES, latch_ticks=latch_ticks, source=source)
    return chips.history == BATCHES and chips.violations == 0


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(source=fw_source("ws2801_tx.pasm"))


# Planted faults: source edits (old, new). The mid-frame gap is 600 us of CKI low inside one frame sequence.
SOURCE_FAULTS = {
    "23 bits per frame": ("    bits 24\n", "    bits 23\n"),
    "data changes while CKI is high": (
        "    out pins, 1 side 0\n    jmp x-- \\@b side 1",
        "    out pins, 1 side 1\n    jmp x-- \\@b side 0"),
    "500 us gap inside a frame sequence": (
        "    bits 24\n    jmp y-- led side 0",
        "    bits 12\n    setr tmr, 6000 side 0\n"
        "gap:\n    jmp tmr_z gap_done side 0\n    jmp gap side 0\n"
        "gap_done:\n    bits 12\n    jmp y-- led side 0"),
}
# Latch-length overrides (ticks of 100 ns): both below the 500 us minimum.
LATCH_FAULTS = {
    "latch 300 us, under 500 us": 3000,
    "latch 400 us, under 500 us": 4000,
}


@pytest.mark.parametrize("name", list(SOURCE_FAULTS))
def test_planted_source_fault_is_detected(name):
    old, new = SOURCE_FAULTS[name]
    src = fw_source("ws2801_tx.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    assert not scenario(source=bad), name


@pytest.mark.parametrize("name", list(LATCH_FAULTS))
def test_short_latch_is_detected(name):
    assert not scenario(latch_ticks=LATCH_FAULTS[name]), name
