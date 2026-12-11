"""P11: UART-family firmware (RS-485 DE, J1708, NMEA, IrDA SIR), real 60 MHz clock."""
import pytest

from fw_helpers import Bench, build
from fw_models import first_change, sigrok_run
from polyglot.refdec import uart_decode
from polyglot.trace import have_sigrok, scaled_rate

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
F = 60_000_000


def near(x, want, tol, what=""):
    assert abs(x - want) <= tol, f"{what}: {x} vs {want} +-{tol}"


def uart_start(rec, net, after=0):
    return next(c for c, v in rec.changes[net] if v == 0 and c > after)


# ---- RS-485 ---------------------------------------------------------------------------
def run_rs485(msgs, baud=115200):
    prog = build("uart_rs485_tx.pasm", BAUD=baud)
    b = Bench()
    b.add_net("tx", lambda b: b.pin(14))
    b.add_net("de", lambda b: b.pin(0))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.tx_push(0, [w for m in msgs for w in [len(m)] + list(m)])
    b.host.start(1)
    b.run(int(sum(len(m) + 4 for m in msgs) * 10 * F / baud + 20000))
    return b, prog


MSGS = [[0x01, 0x03, 0xA5], [0xFF, 0x00, 0x55, 0x81]]


@pytest.mark.parametrize("baud", [115200, 1_000_000])
def test_rs485_de_timing_and_bytes(baud):
    b, prog = run_rs485(MSGS, baud)
    bit = F / baud
    tx = [(c, v) for c, v in b.rec.changes["tx"] if c > 2000]
    got = uart_decode(tx, bit, b.rec.end)
    assert [x for x, ok in got] == [x for m in MSGS for x in m] and all(ok for _, ok in got)
    de = [(c, v) for c, v in b.rec.changes["de"] if c > 2000]
    rises = [c for c, v in de if v == 1]
    falls = [c for c, v in de if v == 0]
    assert len(rises) == len(falls) == 2
    starts = [uart_start(b.rec, "tx", r) for r in rises]
    for r, s in zip(rises, starts):
        near(s - r, 2 * bit, 1.2, "DE lead (2 bit times)")
    # end of last stop bit of each message: start + 10 bits per byte
    for f, s, m in zip(falls, starts, MSGS):
        end = s + 10 * len(m) * bit
        near(f - end, 1 * bit, 2, "DE trail (1 bit time after stop)")
        assert f >= end, "DE dropped before the last stop bit ended"


@needs_sigrok
def test_rs485_sigrok(tmp_path):
    b, prog = run_rs485(MSGS)
    start = first_change(b.rec, "tx", 0) - 100
    out = sigrok_run(tmp_path, b, ["tx"],
                     f"uart:rx=tx:baudrate={scaled_rate(115200):.0f}:data_bits=8:parity=none:stop_bits=1.0",
                     "uart=rx-data", start=start)
    assert [int(t, 16) for d, t in out] == [x for m in MSGS for x in m]


# ---- J1708 ----------------------------------------------------------------------------
def run_j1708(msg, prio, busy_until_bits=0, baud=9600):
    """Bus (P11) is held low until ``busy_until_bits`` bit times after start, then idle."""
    prog = build("j1708_tx.pasm", BAUD=baud)
    b = Bench()
    bit = F / baud
    b.ext_ui = 0
    b.add_net("tx", lambda b: b.pin(14))
    b.add_net("bus", lambda b: b.ext_ui >> 3 & 1)
    b.load(0, prog, tx_ring=(0, 32))
    b.host.tx_push(0, [prio] + [m | (0x100 if i == len(msg) - 1 else 0) for i, m in enumerate(msg)])
    b.host.start(1)
    release = b.host.cycle + int(busy_until_bits * bit)
    state = {"done": busy_until_bits == 0}

    def bus(bb, cyc):
        if busy_until_bits == 0:
            bb.set_in(11, 1)
        else:
            bb.set_in(11, 1 if cyc >= release else 0)
    b.devices.append(bus)
    b.run(int((40 + 10 * (len(msg) + 1)) * bit))
    return b, prog, release, bit


MSG = [0x80, 0x0C, 0x34, 0x56]


def j1708_sum_ok(vals):
    return sum(vals) % 256 == 0


@pytest.mark.parametrize("prio", [1, 2, 3, 8])
def test_j1708_checksum_and_priority_idle_timing(prio):
    b, prog, release, bit = run_j1708(MSG, prio, busy_until_bits=5)
    tx = [(c, v) for c, v in b.rec.changes["tx"] if c > 100]
    got = uart_decode(tx, bit, b.rec.end)
    vals = [x for x, ok in got]
    assert all(ok for _, ok in got) and vals[:-1] == MSG and len(vals) == len(MSG) + 1
    assert j1708_sum_ok(vals)
    # start bit = first falling edge of TX; bus went idle at ``release``
    start = uart_start(b.rec, "tx", 100)
    want = (10 + 2 * (prio - 1)) * bit
    assert start - release >= want, "started before the idle time had elapsed"
    assert start - release <= want + 5 * bit, "start bit later than idle time + 5 bit times"
    if prio > 1:
        assert start - release >= (10 + 2 * (prio - 1)) * bit, "lower priority must wait 2 bit times per step"
    # byte timing: ten bit times per frame, bytes back to back or with a gap < 1 bit
    # (checked via decode success at the nominal bit time above)


def test_j1708_busy_bus_restarts_the_idle_count():
    """A low pulse during the wait restarts the idle count (re-arbitration)."""
    prog = build("j1708_tx.pasm")
    b = Bench()
    bit = F / 9600
    b.ext_ui = 1 << 3
    b.add_net("tx", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, 32))
    b.host.tx_push(0, [1, 0x81, 0x01 | 0x100])
    b.host.start(1)
    t0 = b.host.cycle
    pulse = (t0 + int(6 * bit), t0 + int(7 * bit))      # a low pulse inside the 10-bit idle window

    def bus(bb, cyc):
        bb.set_in(11, 0 if pulse[0] <= cyc < pulse[1] else 1)
    b.devices.append(bus)
    b.run(int(60 * bit))
    start = uart_start(b.rec, "tx", 100)
    assert start - pulse[1] >= 10 * bit - 400, (start - pulse[1]) / bit


@needs_sigrok
def test_j1708_sigrok(tmp_path):
    b, prog, release, bit = run_j1708(MSG, 2, busy_until_bits=5)
    start = first_change(b.rec, "tx", 0) - 100
    out = sigrok_run(tmp_path, b, ["tx"],
                     f"uart:rx=tx:baudrate={scaled_rate(9600):.0f}:data_bits=8:parity=none:stop_bits=1.0",
                     "uart=rx-data", start=start)
    vals = [int(t, 16) for d, t in out]
    assert vals[:-1] == MSG and j1708_sum_ok(vals)


# ---- NMEA 0183 ------------------------------------------------------------------------
NMEA_PUBLISHED = "GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,"   # "...*47" in NMEA docs


def nmea_ref(payload: str) -> bytes:
    cs = 0
    for ch in payload.encode():
        cs ^= ch
    return b"$" + payload.encode() + b"*" + b"%02X" % cs + b"\r\n"


def run_nmea(payloads, baud=4800):
    prog = build("nmea_tx.pasm", BAUD=baud)
    b = Bench()
    b.add_net("tx", lambda b: b.pin(14))
    words = []
    for p in payloads:
        bs = p.encode()
        words += list(bs[:-1]) + [bs[-1] | 0x100]
    b.load(0, prog, tx_ring=(0, 128))
    b.host.tx_push(0, words) if len(words) < 120 else None
    b.host.start(1)
    nbytes = sum(len(p) + 6 for p in payloads)
    b.run(int(nbytes * 18 * F / baud + 20000))
    return b, prog


def nmea_got(b, baud):
    bit = F / baud
    tx = [(c, v) for c, v in b.rec.changes["tx"] if c > 100]
    frames = uart_decode(tx, bit, b.rec.end)
    assert all(ok for _, ok in frames)
    return bytes(x for x, ok in frames)


def test_nmea_published_example_38400():
    """NMEA-HS rate (38400); the published GGA example ends in *47."""
    assert nmea_ref(NMEA_PUBLISHED).endswith(b"*47\r\n")          # checksum printed in the NMEA docs
    b, prog = run_nmea([NMEA_PUBLISHED], 38400)
    assert nmea_got(b, 38400) == nmea_ref(NMEA_PUBLISHED)


@pytest.mark.slow
def test_nmea_4800_default_rate_and_char_spacing():
    p = "GPHDT,90.0,T"
    b, prog = run_nmea([p], 4800)
    assert nmea_got(b, 4800) == nmea_ref(p)
    bit = F / 4800
    tx = [(c, v) for c, v in b.rec.changes["tx"] if c > 100]
    near(ticks_of(prog), bit, 1.0, "tick = one bit time at 4800 baud")
    n = len(nmea_ref(p))
    span = (tx[-1][0] - tx[0][0]) / bit                  # first edge to last edge of the sentence
    assert 10 * (n - 2) <= span <= 18 * n, (span, n)    # header: one character per 18 bit times

def ticks_of(prog):
    from fw_helpers import ticks_clks
    return ticks_clks(prog)


def test_nmea_other_sentence_matches_xor_reference():
    p = "GPVTG,054.7,T,034.4,M,005.5,N,010.2,K"
    b, prog = run_nmea([p], 38400)
    assert nmea_got(b, 38400) == nmea_ref(p)


@needs_sigrok
def test_nmea_sigrok(tmp_path):
    b, prog = run_nmea([NMEA_PUBLISHED], 38400)
    start = first_change(b.rec, "tx", 0) - 100
    out = sigrok_run(tmp_path, b, ["tx"],
                     f"uart:rx=tx:baudrate={scaled_rate(38400):.0f}:data_bits=8:parity=none:stop_bits=1.0",
                     "uart=rx-data", start=start)
    assert bytes(int(t, 16) for d, t in out) == nmea_ref(NMEA_PUBLISHED)


# ---- IrDA SIR -------------------------------------------------------------------------
def run_sir(data, baud=115200):
    prog = build("irda_sir_tx.pasm", BAUD=baud)
    b = Bench()
    b.add_net("led", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.tx_push(0, data)
    b.host.start(1)
    b.run(int((len(data) + 2) * 11 * F / baud + 4000))
    return b, prog


def sir_pulses(b):
    ch = b.rec.changes["led"]
    out, up = [], None
    for c, v in ch:
        if v == 1:
            up = c
        elif up is not None:
            out.append((up, c))
            up = None
    return out


def sir_to_uart(pulses, bit):
    """Pulse train -> UART waveform (pulse in a bit slot = 0). Returns (changes, end)."""
    ev, i = [(0, 1)], 0
    while i < len(pulses):
        t0 = pulses[i][0]
        frame = [p for p in pulses[i:] if p[0] < t0 + 9 * bit - bit / 2]
        i += len(frame)
        zeros = {round((p[0] - t0) / bit) for p in frame}
        lvl = [0 if k in zeros else 1 for k in range(9)] + [1]
        cur = 1
        for k, v in enumerate(lvl):
            if v != cur:
                ev.append((round(t0 + k * bit), v))
                cur = v
    return ev, round(pulses[-1][1] + 12 * bit)


DATA_SIR = [0x55, 0x00, 0xFF, 0xA5, 0x01, 0x80, 0x7E]


@pytest.mark.parametrize("baud,lo,hi_", [(115200, 1.41, 2.23), (9600, 1.41, 22.13)])
def test_sir_pulse_width_and_bit_period(baud, lo, hi_):
    b, prog = run_sir(DATA_SIR, baud)
    bit = F / baud
    pulses = sir_pulses(b)
    assert pulses
    for a, z in pulses:
        w = z - a
        near(w, 3 / 16 * bit, 1.6, "pulse = 3/16 bit")
        assert lo * 60 <= w <= hi_ * 60, f"pulse {w / 60:.2f} us outside the IrDA limits {lo}-{hi_} us"
    # bit slot period: every pulse start is a whole number of bit times (+-1.5 clk) after the first of its byte
    ev, end = sir_to_uart(pulses, bit)
    got = uart_decode(ev, bit, end)
    assert [x for x, ok in got] == DATA_SIR and all(ok for _, ok in got)
    # all pulse starts: constant phase within a byte
    t0 = pulses[0][0]
    for a, z in pulses[:6]:
        k = (a - t0) / bit
        if k < 9:
            near(k, round(k), 0.02, "pulse phase (bit slots)")


@needs_sigrok
def test_sir_sigrok_after_reconstruction(tmp_path):
    from polyglot.trace import Recorder
    b, prog = run_sir(DATA_SIR)
    bit = F / 115200
    ev, end = sir_to_uart(sir_pulses(b), bit)
    r = Recorder(["u"])
    r.changes["u"] = ev
    r._last["u"] = ev[-1][1]
    r.end = end
    out = sigrok_run(tmp_path, _View(r), ["u"],
                     f"uart:rx=u:baudrate={scaled_rate(115200):.0f}:data_bits=8:parity=none:stop_bits=1.0",
                     "uart=rx-data")
    assert [int(t, 16) for d, t in out] == DATA_SIR


class _View:
    def __init__(self, rec):
        self.rec = rec
