"""RDM controller firmware (``rdm_controller.pasm``) at the real 60 MHz clock.

The rules come from ANSI E1.20-2010 (read): Table 3-1 line 1 for the request (break 176-352 us, mark 12-88 us) and
line 2 for the response (break 88-352 us, mark 8-88 us, at most 2.1 ms between bytes), Table 3-2 for the times between
packets (response after 176 us to 2.8 ms). The checksum is the 16-bit sum of all bytes before it, start code included,
high byte first.

The responder model and the wire decoder are written from these rules and share no code or constants with
the firmware.
"""
import bisect

import pytest

from fw_helpers import Bench, build, fw_source
from lyrebird.asm import assemble

CLK_PER_US = 60
BIT = 240                       # 250 kbaud at 60 MHz (E1.11 framing)
START_CODE = 0xCC
RESP_MIN_US, RESP_MAX_US = 176, 2800
BRK_MIN_US, BRK_MAX_US = 176, 352
MAB_MIN_US, MAB_MAX_US = 12, 88
BRK_SEND_US, MAB_SEND_US = 192, 24        # what our own request and our responder model send
B2B_MIN_US = 1200                         # break-to-break at a controller (about 1.2 ms)
ST_OK, ST_BAD, ST_NORES, ST_FRAME, ST_NOBRK, ST_MAB = 0x200, 0x201, 0x100, 0x101, 0x102, 0x103
DEV_UID = bytes([0x00, 0x21, 0x12, 0x34, 0x56, 0x78])
CTL_UID = bytes([0x00, 0x21, 0xAB, 0xCD, 0xEF, 0x01])


def checksum(body: bytes) -> bytes:
    s = sum(body) & 0xFFFF                 # body starts with the start code: counted once
    return bytes([s >> 8, s & 0xFF])


def frame(dest, src, cc, pid, pdl: bytes, txn=1, resp_type=0):
    """24-byte RDM header + parameter data + checksum."""
    body = bytes([START_CODE, 0x01, 24 + len(pdl)]) + bytes(dest) + bytes(src)
    body += bytes([txn, resp_type, 0, 0, 0, cc, pid >> 8, pid & 0xFF, len(pdl)]) + bytes(pdl)
    return body + checksum(body)


def response_for(req: bytes, pdl: bytes, flip=None):
    """Response to ``req``: GET_RESPONSE / SET_RESPONSE, ACK, from the device UID to the controller UID."""
    cc = req[20] + 1
    r = bytearray(frame(CTL_UID, DEV_UID, cc, req[21] << 8 | req[22], pdl, txn=req[15], resp_type=0))
    if flip is not None:
        r[flip[0]] ^= flip[1]
    return bytes(r)


def wave(start: int, data, bit: float, gap=None):
    """DMX framing: start 0, 8 data bits LSB first, 2 stop bits, idle high. Returns (clk, level) events.
    ``gap`` = (n, us): line high for this time between byte n and the next one."""
    ev, t = [], float(start)
    for n, byte in enumerate(data):
        ev.append((round(t), 0))
        t += bit
        for i in range(8):
            ev.append((round(t), byte >> i & 1))
            t += bit
        ev.append((round(t), 1))
        t += 2 * bit
        if gap and gap[0] == n:
            t += gap[1] * CLK_PER_US
    ev.append((round(t), 1))
    return ev


class Bus:
    """Half-duplex RS-485 model: P8 is the controller's P14 while DE (P13) is high, else the responder's level.
    For each request (one per DE fall) the responder pops the next entry of ``queue``: bytes are sent after
    ``delay_us``, as break (``brk_us`` low, 0 = no break), mark (``mab_us`` high) and the frame; None is silent."""

    def __init__(self, queue, delay_us=500.0, scale=1.0, brk_us=BRK_SEND_US, mab_us=MAB_SEND_US, cut=None,
                 gap=None):
        self.gap = gap
        self.queue = list(queue)
        self.delay, self.scale = delay_us, scale
        self.brk_us, self.mab_us, self.cut = brk_us, mab_us, cut
        self.prev_de, self.ev, self.lvl = 0, [], 1
        self.de_fall, self.end = None, -1
        self.de_violation = False
        self.de_falls = []

    def __call__(self, b: Bench, cycle: int) -> None:
        de = b.pin(13)
        if de and not self.prev_de and cycle < self.end:
            self.de_violation = True          # controller drove DE while the responder was still sending
        if self.prev_de and not de:
            self.de_fall = cycle
            self.de_falls.append(cycle)
            resp = self.queue.pop(0) if self.queue else None
            if resp is not None:
                if self.cut is not None:
                    resp = resp[:self.cut]
                t0 = cycle + round(self.delay * CLK_PER_US)
                ev, t = [], t0
                if self.brk_us:                     # break low, then mark high, then the frame
                    ev += [(t0, 0), (t0 + round(self.brk_us * CLK_PER_US), 1)]
                    t = t0 + round((self.brk_us + self.mab_us) * CLK_PER_US)
                ev += wave(t, resp, BIT * self.scale, self.gap)
                self.ev = ev
                self.end = ev[-1][0]
        self.prev_de = de
        while self.ev and self.ev[0][0] <= cycle + 1:
            self.lvl = self.ev.pop(0)[1]
        b.set_in(8, b.pin(14) if de else self.lvl)


class Trace:
    """Recorded net: level at any clk, and its edges."""

    def __init__(self, changes):
        self.t = [c for c, _ in changes]
        self.v = [v for _, v in changes]

    def at(self, c):
        i = bisect.bisect_right(self.t, c) - 1
        return self.v[i] if i >= 0 else 1

    def falls(self, after=-1):
        return [c for c, v in zip(self.t, self.v) if v == 0 and c > after and self.at(c - 1) == 1]

    def rises(self, after=-1):
        return [c for c, v in zip(self.t, self.v) if v == 1 and c > after and self.at(c - 1) == 0]


def decode_dmx(tr: Trace, start: int, bit: float = BIT):
    """8N2 decoder: frames start at falling edges after ``start``; each sampled mid-bit.
    Returns (bytes, framing errors, clk at which the last frame's stop bits end)."""
    out, err, end = [], 0, None
    for s in tr.falls(start):
        if end is not None and s < end - bit * 0.5:
            continue                           # inside the previous frame's stop bits
        bits = [tr.at(round(s + bit * (i + 0.5))) for i in range(11)]
        out.append(sum(bits[1 + i] << i for i in range(8)))
        if bits[0] != 0 or bits[9] != 1 or bits[10] != 1:
            err += 1
        end = s + 11 * bit
    return out, err, end


def run(reqs, responses, delay_us=500.0, scale=1.0, brk_us=BRK_SEND_US, mab_us=MAB_SEND_US, cut=None,
        gap=None, source=None, clks=1_500_000, nwords=None):
    """Send each request in ``reqs`` (one run, back to back); ``responses`` has one entry per request."""
    prog = assemble(source) if source is not None else build("rdm_controller.pasm")
    b = Bench()
    b.add_net("de", lambda b: b.pin(13))
    b.add_net("tx", lambda b: b.pin(14))
    b.add_net("rx", lambda b: b.ext_ui & 1)
    bus = Bus(responses, delay_us, scale, brk_us, mab_us, cut, gap)
    b.devices.append(bus)
    b.load(0, prog, tx_ring=(0, 128), rx_ring=(128, 128))
    words = []
    for req in reqs:
        words += [len(req)] + list(req)
    b.host.tx_push(0, words)
    b.host.start(1)
    if nwords is None:
        nwords = sum(len(r) + 1 if r is not None else 1 for r in responses)
    got = b.drain_rx(0, nwords, limit=clks)
    return b, bus, got


def expect(resp: bytes, ok=True):
    return list(resp) + [ST_OK if ok else ST_BAD]


def request_breaks(b):
    """Clk of each request's break start (first P14 fall after each DE rise)."""
    tr = Trace(b.rec.changes["tx"])
    de = Trace(b.rec.changes["de"])
    return [tr.falls(up - 1)[0] for up in de.rises(-1)]


def check_request_on_wire(b, bus, req):
    """Break 176..352 us and mark 12..88 us (E1.11, RDM), then the request bytes decoded from the pins."""
    tr = Trace(b.rec.changes["tx"])
    f = request_breaks(b)[0]
    r = tr.rises(f)[0]
    brk = (r - f) / CLK_PER_US
    nxt = tr.falls(r)[0]
    mab = (nxt - r) / CLK_PER_US
    assert BRK_MIN_US <= brk <= BRK_MAX_US, brk
    assert MAB_MIN_US <= mab <= MAB_MAX_US, mab
    sent, err, end = decode_dmx(tr, nxt - 1)
    assert err == 0, err
    assert sent[:len(req)] == list(req), sent[:len(req)]
    return brk, mab, end


# ---- positive ------------------------------------------------------------------------------------------------------
REQS = [
    (0x0060, 0x20, b""),                          # GET DEVICE_INFO, no parameter data
    (0x0082, 0x20, b""),                          # GET DEVICE_LABEL
    (0x00F0, 0x30, bytes([0x01, 0x2C])),          # SET DMX_START_ADDRESS = 300
    (0x0100, 0x20, bytes(range(40))),             # long parameter data
]


@pytest.mark.parametrize("pid,cc,pdl", REQS)
def test_request_response_checksum_good(pid, cc, pdl):
    req = frame(DEV_UID, CTL_UID, cc, pid, pdl)
    resp = response_for(req, bytes([0x10, 0x20, 0x30]) if cc == 0x20 else b"")
    b, bus, got = run([req], [resp])
    check_request_on_wire(b, bus, req)
    assert got == expect(resp), got


def test_request_checksum_is_the_spec_sum():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    assert sum(req[:-2]) & 0xFFFF == req[-2] << 8 | req[-1]


@pytest.mark.parametrize("scale", [0.96, 1.04])
def test_response_bit_rate_tolerance(scale):
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0082, b"")
    resp = response_for(req, b"ABCDEFG")
    b, bus, got = run([req], [resp], scale=scale)
    assert got == expect(resp), got


@pytest.mark.parametrize("delay_us", [176.1, 2800.0])     # E1.20 Table 3-2 line 3
def test_responder_delay_min_and_max(delay_us):
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, bytes(range(20)))
    b, bus, got = run([req], [resp], delay_us=delay_us)
    first = Trace(b.rec.changes["rx"]).falls(bus.de_fall)[0]
    d = (first - bus.de_fall) / CLK_PER_US
    assert RESP_MIN_US <= d <= RESP_MAX_US, d
    assert got == expect(resp), got


def test_driver_released_after_last_stop_bit():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    b, bus, got = run([req], [response_for(req, b"\x01")])
    _, _, end = decode_dmx(Trace(b.rec.changes["tx"]), 0)
    assert end is not None and bus.de_fall >= end and bus.de_fall - end <= BIT, (bus.de_fall, end)


def test_two_transactions_in_a_row():
    """Two requests back to back: both responses are received, and the second break starts at least
    1.2 ms after the first, and after the first response ends, so DE never rises during a response."""
    r1 = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    r2 = frame(DEV_UID, CTL_UID, 0x30, 0x00F0, bytes([0x01, 0x2C]))
    a = response_for(r1, b"\x01\x02")
    c = response_for(r2, b"")
    b, bus, got = run([r1, r2], [a, c])
    assert got == expect(a) + expect(c), got
    brks = request_breaks(b)
    assert len(brks) == 2, brks
    gap_us = (brks[1] - brks[0]) / CLK_PER_US
    assert gap_us >= B2B_MIN_US, gap_us
    assert not bus.de_violation


def test_response_without_break_reports_0x102():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, b"\x01\x02")
    b, bus, got = run([req], [resp], brk_us=0, nwords=1)
    assert got == [ST_NOBRK], got


@pytest.mark.parametrize("brk_us,mab_us", [(88, 24), (176, 12), (352, 88), (192, 8)])
def test_break_and_mark_at_the_limits_are_accepted(brk_us, mab_us):
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, b"\x00\x01")
    b, bus, got = run([req], [resp], brk_us=brk_us, mab_us=mab_us)
    assert got == expect(resp), got


@pytest.mark.parametrize("brk_us", [84, 356])              # just below 88 us and just above 352 us
def test_break_out_of_range_reports_0x102(brk_us):
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    b, bus, got = run([req], [response_for(req, b"\x01")], brk_us=brk_us, nwords=1)
    assert got == [ST_NOBRK], got


@pytest.mark.parametrize("mab_us", [6, 92])               # just below 8 us and just above 88 us
def test_mark_out_of_range_reports_0x103(mab_us):
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    b, bus, got = run([req], [response_for(req, b"\x01")], mab_us=mab_us, nwords=1)
    assert got == [ST_MAB], got


GAP_RESP = bytes([0xFF, 0xFF, 1, 2])                       # bytes 24 to 27 of the response


@pytest.mark.parametrize("n", [0, 2, 24, 27, 28])          # start code, length, data, last data, checksum high byte
def test_gap_of_2_1_ms_between_bytes_is_accepted(n):
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, GAP_RESP)
    b, bus, got = run([req], [resp], gap=(n, 2100))
    assert got == expect(resp), got


def test_driver_stays_off_in_a_gap_of_a_rejected_response():
    """The longest high time in a response: byte 0xFF, two stop bits and 2.1 ms."""
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    b, bus, got = run([req, req], [response_for(req, GAP_RESP), None], gap=(25, 2100), nwords=2, brk_us=400)
    assert got[0] == ST_NOBRK and len(bus.de_falls) == 2, got
    assert not bus.de_violation


@pytest.mark.parametrize("old,new", [("BYTE_T 4220", "BYTE_T 4180"), ("QUIET_T 4300", "QUIET_T 4200")])
def test_fault_shorter_timeouts_are_seen(old, new):
    src = fw_source("rdm_controller.pasm")
    assert src.count(old) == 1
    src = src.replace(old, new)
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, GAP_RESP)
    if "BYTE" in old:
        b, bus, got = run([req], [resp], gap=(24, 2100), nwords=26, source=src)
        assert got[25] == ST_FRAME, got
    else:
        b, bus, got = run([req, req], [resp, None], gap=(25, 2100), nwords=2, brk_us=400, source=src)
        assert bus.de_violation


@pytest.mark.parametrize("bad", [dict(brk_us=0), dict(brk_us=400), dict(mab_us=100)])
def test_next_request_waits_for_the_end_of_a_rejected_response(bad):
    """A rejected response of 66 bytes lasts about 3 ms. The driver must stay off until it has ended."""
    r1 = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    r2 = frame(DEV_UID, CTL_UID, 0x20, 0x0082, b"")
    b, bus, got = run([r1, r2], [response_for(r1, bytes(range(40))), None], nwords=2, **bad)
    assert got[0] in (ST_NOBRK, ST_MAB) and got[1] in (ST_NOBRK, ST_MAB, ST_NORES), got
    assert len(bus.de_falls) == 2
    assert not bus.de_violation


def test_silent_responder_reports_timeout():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    b, bus, got = run([req], [None], clks=600_000)
    assert got == [ST_NORES], got


def test_corrupt_checksum_is_reported_bad():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, bytes([9, 8, 7]), flip=(-1, 0x01))
    b, bus, got = run([req], [resp])
    assert got == expect(resp, ok=False), got


def test_corrupt_data_byte_is_reported_bad():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, bytes([9, 8, 7]), flip=(26, 0x40))
    b, bus, got = run([req], [resp])
    assert got[:-1] == list(resp) and got[-1] == ST_BAD, got


def test_truncated_response_reports_framing_error():
    """Responder stops after 5 bytes of a longer frame: the byte timeout ends it, no hang."""
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, bytes(range(20)))
    b, bus, got = run([req], [resp], cut=5, clks=1_000_000, nwords=6)
    assert got == list(resp[:5]) + [ST_FRAME], got


def test_message_length_below_three_is_framing_error():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    bad = bytes([START_CODE, 0x01, 0x02, 0x00, 0x00])
    b, bus, got = run([req], [bad], clks=1_000_000, nwords=6)
    assert got == [START_CODE, 0x01, 0x02, 0, 0, ST_FRAME], got


# ---- negatives: planted firmware faults ------------------------------------------------------------------------------
FAULTS = {
    "checksum sum not accumulated": "    add y, x                        ; response sum\n",
    "response timeout 3 ms -> 0.1 ms": "setr tmr, RESP_T",
    "driver released before the stop bits end": "    set pins, 3 [15]                ; 2 stop bits",
    "break 192 us -> 32 us": "    set x, BRK_LOOPS",
    "no wait for a quiet line": "    jmp quiet                       ; low: start the time again\n",
}
REPLACE = {
    "response timeout 3 ms -> 0.1 ms": "setr tmr, 100",
    "driver released before the stop bits end": "    set pins, 3 [3]                 ; 2 stop bits",
    "break 192 us -> 32 us": "    set x, 0",
    "no wait for a quiet line": "    jmp top\n",
}


def fault_src(name):
    src = fw_source("rdm_controller.pasm")
    assert FAULTS[name] in src, name
    return src.replace(FAULTS[name], REPLACE.get(name, ""), 1)


def test_fault_sum_not_accumulated_is_seen():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, bytes([1, 2, 3, 4]))
    b, bus, got = run([req], [resp], source=fault_src("checksum sum not accumulated"))
    assert got != expect(resp), "good response accepted with the sum missing"


def test_fault_timeout_too_short_is_seen():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, bytes([1, 2, 3, 4]))
    b, bus, got = run([req], [resp], delay_us=500.0, source=fault_src("response timeout 3 ms -> 0.1 ms"))
    assert got != expect(resp), got


def test_fault_driver_early_is_seen():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    b, bus, got = run([req], [response_for(req, b"\x01")], source=fault_src("driver released before the stop bits end"))
    _, _, end = decode_dmx(Trace(b.rec.changes["tx"]), 0)
    assert not (bus.de_fall >= end), "driver released early was not seen"


def test_fault_break_short_is_seen():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, b"\x01")
    b, bus, got = run([req], [resp], source=fault_src("break 192 us -> 32 us"))
    with pytest.raises(AssertionError):
        check_request_on_wire(b, bus, req)


def test_fault_no_quiet_wait_is_seen():
    r = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    b, bus, got = run([r, r], [response_for(r, bytes(range(40))), None], nwords=2, brk_us=0,
                      source=fault_src("no wait for a quiet line"))
    assert bus.de_violation


@pytest.mark.parametrize("old,new", [
    ("out_shift_right=1", "out_shift_right=0"),                                 # request most significant bit first
    ("baud=250000", "baud=237500"),                                             # 5 % slow
    ("    set pins, 1 [6]                 ; start bit", "    set pins, 3 [6] ; start bit"),       # no start bit
    ("    set x, 7\ndbit:", "    set x, 6\ndbit:"),                             # 7 data bits
    ("    sub y, 1  ", "    sub y, 2  "),                                       # last byte missing
    ("    mov x, osr                      ; X = H", "    nop"),                 # checksum high byte not compared
])
def test_more_faults_are_seen(old, new):
    src = fw_source("rdm_controller.pasm")
    assert src.count(old) == 1, old
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0082, b"")
    resp = response_for(req, b"ABCDEFG")
    try:
        b, bus, got = run([req], [resp], source=src.replace(old, new))
        check_request_on_wire(b, bus, req)
        assert got == expect(resp)
    except Exception:
        return
    pytest.fail("fault not seen")
