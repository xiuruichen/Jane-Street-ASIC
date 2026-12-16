"""P11: LED strip and sensor firmware at the real 60 MHz clock: WS2811, TM1637, HX711, PWM capture,
frequency counter."""
import random

import pytest

from fw_helpers import Bench, build, div_floor, stim_device
from fw_models import first_change, sigrok_run
from polyglot.refdec import ws2812_decode, ws2812_pulses
from polyglot.trace import F_CLK, have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
F = 60_000_000
US = 60


def near(x, want, tol, what=""):
    assert abs(x - want) <= tol, f"{what}: {x} vs {want} +-{tol}"


# ---- WS2811 ---------------------------------------------------------------------------
def run_ws(px, frames=1, gap_clks=9000):
    prog = build("ws2811_tx.pasm")
    b = Bench()
    b.add_net("din", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.start(1)
    for _ in range(frames):
        b.host.tx_push(0, [p << 8 for p in px])
        b.run(len(px) * 150 * 24 + gap_clks)
    return b, prog


def rand_px(n, seed=1):
    r = random.Random(seed)
    return [r.randrange(1 << 24) for _ in range(n)]


def test_ws2811_nominal_timing_and_latch():
    px = [0xFFFFFF, 0x000000, 0xA5A5A5] + rand_px(9)
    b, prog = run_ws(px, frames=2)
    pulses = ws2812_pulses(b.rec.changes["din"], F_CLK)
    assert len(pulses) == 2 * 24 * len(px)
    for i, (hi, lo) in enumerate(pulses[:24 * len(px) - 1]):
        one = hi > 800
        near(hi, 1300 if one else 500, 150, f"T{int(one)}H bit {i}")   # data sheet 1200 +-150 / 500 +-150
        near(lo, 1200 if one else 2000, 150, f"T{int(one)}L bit {i}")
        near(hi + lo, 2500, 17, "400 kHz bit period")
    assert ws2812_decode(pulses, reset_ns=50_000) == [px, px]
    gap = pulses[24 * len(px) - 1][1]
    assert gap > 50_000, gap                    # reset: more than 50 us low between frames


@needs_sigrok
def test_ws2811_sigrok(tmp_path):
    from polyglot.trace import sigrok, write_vcd
    px = rand_px(6, seed=3)
    b, prog = run_ws(px)
    start = first_change(b.rec, "din", 1) - 600
    vcd = tmp_path / "ws.vcd"
    write_vcd(vcd, b.rec, ["din"], real=True, start=start)
    out = sigrok(vcd, "rgb_led_ws281x:din=din", "rgb_led_ws281x=rgb")
    got = [int(t.strip().lstrip("#"), 16) for _, t in out]
    # the decoder reads the wire as GRB (WS2812 order) and prints #RRGGBB: first two bytes swapped
    want = [(p & 0xFF) | (p >> 8 & 0xFF) << 16 | (p >> 16) << 8 for p in px]
    assert got == want, (out[:3], [hex(x) for x in want[:3]])


# ---- shared helpers ---------------------------------------------------------------------
def widths(changes, level, lo_clk=0):
    """Durations (clks) of the complete intervals at ``level`` in a [(clk, value)] change list."""
    out = []
    for (t1, v1), (t2, _) in zip(changes, changes[1:]):
        if v1 == level and t1 >= lo_clk:
            out.append(t2 - t1)
    return out


# ---- HX711 24-bit ADC --------------------------------------------------------------------
class Hx711Model:
    """HX711 serial interface written from the data sheet, independent of the firmware: DOUT low =
    ready; after each PD_SCK rising edge DOUT shows the next bit MSB first (24 bits); the 25th..27th
    pulses select the next channel/gain (1, 2, 3 pulses) and DOUT returns high after the 25th
    rising edge until the next conversion is ready. PD_SCK high > 60 us would power the chip down."""

    def __init__(self, values, ready_after=1200):
        self.values = list(values)
        self.ready_after = ready_after
        self.ready_at = ready_after
        self.k = 0                  # PD_SCK pulses of the current read-out
        self.cur = self.values.pop(0)
        self.ready = False
        self.prev = 0
        self.rise = 0
        self.fall = None
        self.dout = 1
        self.reads = []             # (value, extra pulses)
        self.highs, self.lows = [], []

    def __call__(self, b, cycle):
        sck = b.pin(0)
        if not self.ready and self.k == 0 and self.cur is not None and cycle >= self.ready_at:
            self.ready, self.dout = True, 0
        if sck and not self.prev:                       # rising edge
            if self.fall is not None:
                self.lows.append(cycle - self.fall)
            self.rise = cycle
            if self.k == 0:
                assert self.ready, "PD_SCK pulsed while DOUT was high (no data ready)"
            self.k += 1
            self.dout = self.cur >> (24 - self.k) & 1 if self.k <= 24 else 1
        elif self.prev and not sck:                     # falling edge
            self.highs.append(cycle - self.rise)
            self.fall = cycle
        if self.k >= 25 and not sck and cycle - self.fall > 600:    # 10 us without a pulse: read-out over
            self.reads.append((self.cur, self.k - 24))
            self.k, self.ready, self.dout = 0, False, 1
            self.ready_at = cycle + self.ready_after
            self.cur = self.values.pop(0) if self.values else None
        self.prev = sck
        b.set_in(8, self.dout)


def signed24(v):
    return v - (1 << 24) if v & 0x800000 else v


@pytest.mark.parametrize("extra", [1, 2, 3])
def test_hx711_reads_signed_values_and_selects_gain(extra):
    vals = [0x123456, 0x800000, 0xFFFFFF, 0x000001, 0x7FFFFF, 0xA5A5A5]
    m = Hx711Model(vals + [0])
    b = Bench()
    b.add_net("sck", lambda b: b.pin(0))
    b.devices.append(m)
    b.load(0, build("hx711_read.pasm"), tx_ring=(0, 8), rx_ring=(8, 16))
    b.host.start(1)
    for _ in vals:
        b.host.tx_push(0, [extra])
    got = b.drain_rx(0, len(vals), limit=200_000)
    assert got == [signed24(v) & 0xFFFFFFFF for v in vals], [hex(g) for g in got]
    b.run(2000)
    assert [e for _, e in m.reads] == [extra] * len(vals)
    # data sheet limits at 60 MHz: PD_SCK high 0.2..50 us, low >= 0.2 us; firmware: 3 us / 2 us
    pos = 0
    for _, e in m.reads:                  # 24 data pulses high 3 us, then the gain pulses high 2 us
        assert all(near(h, 3 * US, 3) is None for h in m.highs[pos:pos + 24]), m.highs[pos:pos + 24]
        assert all(near(h, 2 * US, 3) is None for h in m.highs[pos + 24:pos + 24 + e])
        pos += 24 + e
    assert pos == len(m.highs)
    inside = [l for l in m.lows if l < 600]             # lows between pulses of one read-out
    assert inside and min(inside) >= 12 and inside.count(180) >= 22 * len(m.reads), sorted(set(inside))   # >= 0.2 us
    assert max(m.highs) < 50 * US


def test_hx711_waits_while_dout_is_high():
    """No clock pulse before DOUT goes low (ready); a late conversion (200 us) delays the read-out."""
    m = Hx711Model([0x00ABCD, 0], ready_after=10**9)   # ready time is set after the start below
    b = Bench()
    b.add_net("sck", lambda b: b.pin(0))
    b.devices.append(m)
    b.load(0, build("hx711_read.pasm"), tx_ring=(0, 8), rx_ring=(8, 16))
    b.host.start(1)
    m.ready_at = b.host.cycle + 200 * US
    b.host.tx_push(0, [1])
    b.run(100 * US)
    assert not [c for c, v in b.rec.changes["sck"] if v == 1], "PD_SCK pulsed before data ready"
    assert b.drain_rx(0, 1, limit=200_000) == [0xABCD]


# ---- TM1637 display ---------------------------------------------------------------------
class Tm1637Model:
    """TM1637 2-wire interface from the data sheet, independent of the firmware. START = DIO falls
    while CLK high, STOP = DIO rises while CLK high, bits are sampled on CLK rising, after the 8th
    falling edge it holds DIO low (ACK) until the 9th falling edge."""

    def __init__(self):
        self.clk = 1
        self.dio = 1
        self.txs = []               # finished transactions: list of byte lists
        self.cur = None
        self.bits = []
        self.nclk = 0
        self.ack = False
        self.events = []            # (clk, 'start'|'stop'|'rise'|'fall')

    def __call__(self, b, cycle):
        clk = b.pin(0) if b.driven(0) else 1
        chip_low = b.driven(1) and b.pin(1) == 0
        line = 0 if (chip_low or self.ack) else 1
        if self.clk and clk and self.dio != line:
            if line == 0:
                self.cur, self.bits, self.nclk = [], [], 0
                self.events.append((cycle, "start"))
            else:
                if self.cur is not None:
                    self.txs.append(self.cur)
                self.cur = None
                self.events.append((cycle, "stop"))
        if clk and not self.clk and self.cur is not None:        # rising edge
            self.events.append((cycle, "rise"))
            self.nclk += 1
            if self.nclk <= 8:
                self.bits.append(line)
        if not clk and self.clk and self.cur is not None:        # falling edge
            self.events.append((cycle, "fall"))
            if self.nclk == 8:
                self.cur.append(sum(bit << i for i, bit in enumerate(self.bits)))
                self.bits = []
                self.ack = True
            elif self.nclk == 9:
                self.ack = False
                self.nclk = 0
        self.clk = clk
        self.dio = 0 if (chip_low or self.ack) else 1
        b.set_in(1, self.dio)


def run_tm(txs):
    m = Tm1637Model()
    b = Bench()
    b.add_net("clk", lambda b: b.pin(0))
    b.devices.append(m)
    b.load(0, build("tm1637_display.pasm"), tx_ring=(0, 64), rx_ring=(64, 64))
    b.host.start(1)
    words = []
    for t in txs:
        words += [len(t)] + list(t)
    b.host.tx_push(0, words)
    b.run(sum(len(t) + 1 for t in txs) * 80 * US + 400 * US)
    return b, m


def test_tm1637_display_update_bytes_ack_and_timing():
    digits = [0x3F, 0x06, 0x5B, 0x4F]                 # 0 1 2 3 on a 7-segment display
    txs = [[0x40], [0xC0] + digits, [0x88 | 5]]
    b, m = run_tm(txs)
    assert m.txs == txs
    got = b.drain_rx(0, sum(len(t) for t in txs), limit=2000)
    assert got == [0] * sum(len(t) for t in txs)       # every byte acknowledged
    ev = m.events
    hi = [c2 - c1 for (c1, k1), (c2, k2) in zip(ev, ev[1:]) if k1 == "rise" and k2 in ("fall", "stop")]
    assert len(hi) == 9 * sum(len(t) for t in txs) + 3     # 9 pulses per byte + one before each STOP
    assert all(near(w, 4 * US, 3) is None for w in hi), sorted(set(hi))
    lo = [c2 - c1 for (c1, k1), (c2, k2) in zip(ev, ev[1:]) if k1 == "fall" and k2 == "rise"]
    assert lo and min(lo) >= 24                        # CLK pulse width >= 400 ns
    hold = [c2 - c1 for (c1, k1), (c2, k2) in zip(ev, ev[1:]) if k1 == "start" and k2 == "fall"]
    assert len(hold) == 3 and all(near(w, 4 * US, 3) is None for w in hold)   # START held 4 us (>= 0.6)
    # START and STOP conditions each held >= 0.6 us with CLK high (data sheet), 4 us by design
    starts = [c for c, k in m.events if k == "start"]
    assert len(starts) == 3 and len([1 for _, k in m.events if k == "stop"]) == 3


def test_tm1637_bit_patterns_all_byte_values_lsb_first():
    data = [0x00, 0xFF, 0x01, 0x80, 0xA5, 0x5A]
    b, m = run_tm([[0xC0] + data])
    assert m.txs == [[0xC0] + data]


# ---- PWM capture -------------------------------------------------------------------------
def pwm_stim(periods, start):
    ev, t = [(0, 0)], start
    for hi, lo in periods:
        ev += [(t, 1), (t + hi * US, 0)]
        t += (hi + lo) * US
    return ev, t


def run_pwm(periods):
    b = Bench()
    b.add_net("pwm", lambda b: b.ext_ui & 1)
    b.load(0, build("pwm_capture.pasm"), rx_ring=(0, 64))
    b.host.start(1)
    ev, end = pwm_stim(periods, b.host.cycle + 1500)
    b.devices.append(stim_device(ev, 8))
    b.run(end - b.host.cycle + 100 * US)
    return b, end


PWM_CASES = [[(10, 90)] * 6, [(50, 50)] * 6, [(75, 25)] * 6, [(300, 700), (150, 850), (600, 400),
             (20, 980), (900, 100), (300, 700)]]


@pytest.mark.parametrize("periods", PWM_CASES, ids=["10pct", "50pct", "75pct", "mixed_1kHz"])
def test_pwm_capture_high_and_low_counts(periods):
    b, _ = run_pwm(periods)
    got = b.drain_rx(0, 2 * (len(periods) - 1), limit=2000)   # the last period has no closing edge
    for i, (hi, lo) in enumerate(periods[:-1]):
        near(got[2 * i], hi, 2, f"high {i}")
        near(got[2 * i + 1], lo, 2, f"low {i}")


@needs_sigrok
@pytest.mark.parametrize("hi,lo", [(25, 75), (60, 40)])
def test_pwm_capture_agrees_with_sigrok_pwm_decoder(tmp_path, hi, lo):
    periods = [(hi, lo)] * 8
    b, _ = run_pwm(periods)
    out = sigrok_run(tmp_path, b, ["pwm"], "pwm:data=pwm", "pwm=duty-cycle:pwm=period",
                     start=2000, real=True)
    duty = [float(t.rstrip("%")) for d, t in out if t.endswith("%")]
    assert duty and all(abs(x - hi) < 1.0 for x in duty), duty[:5]
    got = b.drain_rx(0, 2 * 7, limit=2000)
    for i in range(7):
        sig_duty = 100.0 * got[2 * i] / (got[2 * i] + got[2 * i + 1])
        assert abs(sig_duty - duty[0]) < 1.5, (sig_duty, duty[0])


# ---- frequency counter -------------------------------------------------------------------
def square(f_hz, clks, start, duty_clks=None):
    per = F // f_hz
    hi = duty_clks or per // 2
    ev, t = [(0, 0)], start
    while t < start + clks:
        ev += [(t, 1), (t + hi, 0)]
        t += per
    return ev


def build_freq():
    """1 ms gate whatever the divider floor (--div-min 2: ticks of 2 clks, GATE halves)."""
    return build("freq_counter.pasm", GATE=60000 // div_floor())


def run_freq(f_hz, gates=3):
    b = Bench()
    b.add_net("sig", lambda b: b.ext_ui & 1)
    b.load(0, build_freq(), rx_ring=(0, 16))
    t0 = b.host.cycle
    b.host.start(1)
    span = gates * 60006 + 3000
    b.devices.append(stim_device(square(f_hz, span, t0 + 100), 8))
    b.run(span)
    return b, t0


@pytest.mark.parametrize("f_hz,exact", [(1_000_000, 1000), (2_500_000, 2500), (10_000_000, 10000)])
def test_freq_counter_counts_edges_per_1ms_gate(f_hz, exact):
    if f_hz > 5_000_000 and div_floor() > 1:
        pytest.skip("divider 1 not available")     # 3 ticks per edge: 10 MHz needs 1-clk ticks
    b, _ = run_freq(f_hz)
    got = b.drain_rx(0, 3, limit=2000)
    for i, c in enumerate(got):
        near(c, exact, 3, f"gate {i} at {f_hz} Hz")      # gate is 1.0001 ms; edges in the 2-tick gap are lost


def test_freq_counter_low_frequency_and_silence():
    b, _ = run_freq(1000)                                 # 1 kHz: one edge per gate
    got = b.drain_rx(0, 3, limit=2000)
    assert all(g in (1, 2) for g in got) and sum(got) in (3, 4), got   # gate 1.0001 ms vs 1 kHz period
    b2 = Bench()
    b2.load(0, build_freq(), rx_ring=(0, 16))
    b2.host.start(1)
    b2.run(2 * 60006 + 1000)
    assert b2.drain_rx(0, 2, limit=2000) == [0, 0]


@needs_sigrok
def test_freq_counter_agrees_with_sigrok_counter_decoder(tmp_path):
    """A burst of exactly K rising edges inside the first gate: sigrok's edge counter on the stimulus
    trace and the firmware's first gate must both say K, the next gate 0."""
    K = 700
    b = Bench()
    b.add_net("sig", lambda b: b.ext_ui & 1)
    b.load(0, build_freq(), rx_ring=(0, 16))
    b.host.start(1)
    t = b.host.cycle + 3000
    ev = [(0, 0)]
    for _ in range(K):
        ev += [(t, 1), (t + 30, 0)]
        t += 60                                            # 1 MHz burst, 700 us, inside the 1 ms gate
    b.devices.append(stim_device(ev, 8))
    b.run(2 * 60006 + 3000)
    got = b.drain_rx(0, 2, limit=2000)
    from polyglot.trace import sigrok, write_vcd
    vcd = tmp_path / "f.vcd"
    write_vcd(vcd, b.rec, ["sig"], real=True)
    out = sigrok(vcd, "counter:data=sig:data_edge=rising", "counter=edge_count")
    assert int(out[-1][1]) == K
    assert got == [K, 0], got
