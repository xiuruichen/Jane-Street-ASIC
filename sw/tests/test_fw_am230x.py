"""AM2302 / DHT22 reader at the real 60 MHz clock. Oracles: sigrok ``am230x`` on the bus trace and a
sensor pin model written from the data sheet (self-model); planted faults must fail or be flagged."""
import pytest

from fw_helpers import Bench, build
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
US = 60


class Am2302:
    """Open-drain sensor: waits for a start pulse >= 800 us, then answers 30 us after the release."""

    def __init__(self, hum, temp, checksum=None, silent=False, long_bit=None, one_us=70, zero_us=27):
        raw = [hum >> 8 & 255, hum & 255, temp >> 8 & 255, temp & 255]
        self.chk = (sum(raw) & 255) if checksum is None else checksum
        bits = []
        for byte in raw + [self.chk]:
            bits += [(byte >> (7 - i)) & 1 for i in range(8)]
        self.bits = bits
        self.segs = []                       # (level, microseconds), level 0 = sensor pulls low
        self.segs += [(1, 30), (0, 80), (1, 80)]
        for k, bit in enumerate(bits):
            hi = one_us if bit else zero_us
            if long_bit == k:
                hi = 400
            self.segs += [(0, 50), (1, hi)]
        self.segs += [(0, 50), (1, 10)]
        self.silent = silent
        self.low_since = None
        self.t_rel = None
        self.starts = []
        self.chip_low_prev = False

    def dev_low(self, cycle):
        if self.t_rel is None or self.silent:
            return False
        t = (cycle - self.t_rel) / US
        for level, dur in self.segs:
            if t < dur:
                return level == 0
            t -= dur
        return False

    def __call__(self, b, cycle):
        chip_low = b.driven(0) and b.pin(0) == 0
        if chip_low and not self.chip_low_prev:
            self.low_since = cycle
        if not chip_low and self.chip_low_prev and self.low_since is not None:
            width = (cycle - self.low_since) / US
            self.starts.append(width)
            if width >= 800:
                self.t_rel = cycle
            self.low_since = None
        self.chip_low_prev = chip_low
        b.set_in(0, 0 if (chip_low or self.dev_low(cycle)) else 1)


def run(sensor, readings=1):
    b = Bench()
    b.add_net("dht", lambda b: b.ext_uio & 1)
    b.devices.append(sensor)
    b.load(0, build("am230x_read.pasm"), tx_ring=(0, 8), rx_ring=(8, 16))
    b.host.start(1)
    for _ in range(readings):
        b.host.tx_push(0, [1])
    got = b.drain_rx(0, 2 * readings, limit=700_000)
    b.run(2000)
    return b, got


@pytest.mark.parametrize("hum,temp", [(523, 241), (1000, 0x8005), (0, 0), (999, 355)])
def test_am2302_reading_checksum_and_timing(hum, temp):
    s = Am2302(hum, temp)
    b, got = run(s)
    assert got == [hum << 16 | temp, s.chk], [hex(x) for x in got]
    assert sum(got[0].to_bytes(4, "big")) & 255 == got[1]
    assert 999 <= s.starts[0] <= 1002, s.starts       # start pulse 1.000 ms (data sheet: >= 0.8 ms)


def test_am2302_two_readings_back_to_back():
    s = Am2302(600, 220)
    b, got = run(s, readings=2)
    assert got == [600 << 16 | 220, s.chk] * 2


def test_planted_bad_checksum_is_flagged():
    s = Am2302(523, 241, checksum=0x00)
    b, got = run(s)
    assert got[0] == 523 << 16 | 241
    assert sum(got[0].to_bytes(4, "big")) & 255 != got[1]      # the host-side checksum test fails


def test_planted_missing_sensor_gives_error_words():
    b, got = run(Am2302(523, 241, silent=True))
    assert got == [0xFFFFFFFF, 0xFFFFFFFF]


def test_planted_stuck_high_bit_aborts():
    b, got = run(Am2302(523, 241, long_bit=17))
    assert got == [0xFFFFFFFF, 0xFFFFFFFF]


def test_bit_threshold_tolerance_data_sheet_limits():
    """0 is 26-28 us high and 1 is 68-75 us in the data sheet; the 48 us threshold has wide margin."""
    s = Am2302(0x1234 & 0x3FF, 0x0F0F, one_us=75, zero_us=20)
    b, got = run(s)
    assert got[0] == (0x1234 & 0x3FF) << 16 | 0x0F0F


@needs_sigrok
def test_am2302_agrees_with_sigrok_am230x_decoder(tmp_path):
    from polyglot.trace import sigrok, write_vcd
    s = Am2302(523, 241)
    b, got = run(s)
    vcd = tmp_path / "dht.vcd"
    write_vcd(vcd, b.rec, ["dht"], real=True)
    out = sigrok(vcd, "am230x:sda=dht", "am230x=humidity:temperature:checksum:byte")
    txt = " | ".join(t for _, t in out)
    assert "52.3" in txt and "24.1" in txt, txt
    assert got[0] >> 16 == 523 and got[0] & 0xFFFF == 241
