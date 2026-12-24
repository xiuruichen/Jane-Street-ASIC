"""RDM controller firmware (``rdm_controller.pasm``) at the real 60 MHz clock.

Specification sources (opened):
* ANSI E1.20 (RDM) responder delay 176 us to 2 ms (Table 3-4), as quoted by the OLA transceiver_timing.h constants
  MINIMUM_RESPONDER_DELAY 1760 and MAXIMUM_RESPONDER_DELAY 20000 (10ths of a microsecond):
  https://docs.openlighting.org/ole/doc/latest/transceiver__timing_8h.html
* ANSI E1.11 (DMX512-A) break and mark limits for RDM packets (start code 0xCC): break 176-352 us, mark 12-88 us,
  as quoted in the TeensyDMX break-timing notes:
  https://github.com/ssilverman/TeensyDMX/blob/master/extras/break-timing.md
* RDM checksum: 16-bit sum seeded with the start code 0xCC over the bytes before it, sent high byte first
  (OLA common/rdm/RDMCommand.cpp, CalculateChecksum): https://github.com/OpenLightingProject/ola

Frames and the wire decoder are written here from those rules and share no code or constants with the firmware.
"""
import bisect

import pytest

from fw_helpers import Bench, build, fw_source
from lyrebird.asm import assemble

CLK_PER_US = 60
BIT = 240                       # 250 kbaud at 60 MHz (E1.11 framing)
START_CODE = 0xCC
RESP_MIN_US, RESP_MAX_US = 176, 2000
BRK_MIN_US, BRK_MAX_US = 176, 352
MAB_MIN_US, MAB_MAX_US = 12, 88
ST_OK, ST_BAD, ST_NORES = 0x200, 0x201, 0x100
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


def wave(start: int, data, bit: float):
    """DMX framing: start 0, 8 data bits LSB first, 2 stop bits, idle high. Returns (clk, level) events."""
    ev, t = [], float(start)
    for byte in data:
        ev.append((round(t), 0))
        t += bit
        for i in range(8):
            ev.append((round(t), byte >> i & 1))
            t += bit
        ev.append((round(t), 1))
        t += 2 * bit
    ev.append((round(t), 1))
    return ev


class Bus:
    """Half-duplex RS-485 model: P8 is the controller's P14 while DE (P13) is high, else the responder's level.
    The responder starts ``delay_us`` after DE falls and sends ``resp`` (None: stays silent)."""

    def __init__(self, resp, delay_us=500.0, scale=1.0):
        self.resp, self.delay, self.scale = resp, delay_us, scale
        self.prev_de, self.ev, self.lvl, self.de_fall = 0, [], 1, None
        self.de_violation = False

    def __call__(self, b: Bench, cycle: int) -> None:
        de = b.pin(13)
        if self.prev_de and not de:
            self.de_fall = cycle
            if self.resp is not None:
                self.ev = wave(cycle + round(self.delay * CLK_PER_US), self.resp, BIT * self.scale)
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


def run(req: bytes, resp, delay_us=500.0, scale=1.0, source=None, clks=1_500_000):
    prog = assemble(source) if source is not None else build("rdm_controller.pasm")
    b = Bench()
    b.add_net("de", lambda b: b.pin(13))
    b.add_net("tx", lambda b: b.pin(14))
    b.add_net("rx", lambda b: b.ext_ui & 1)
    bus = Bus(resp, delay_us, scale)
    b.devices.append(bus)
    b.load(0, prog, tx_ring=(0, 128), rx_ring=(0, 128))
    b.host.tx_push(0, [len(req)] + list(req))
    b.host.start(1)
    n = (len(resp) + 1) if resp is not None else 1   # data bytes + 2 checksum + status
    got = b.drain_rx(0, n, limit=clks)
    return b, bus, got


def expect(resp: bytes, ok=True):
    return list(resp) + [ST_OK if ok else ST_BAD]


def check_request_on_wire(b, bus, req):
    """Break 176..352 us and mark 12..88 us (E1.11, RDM), then the request bytes decoded from the pins."""
    tr = Trace(b.rec.changes["tx"])
    de = Trace(b.rec.changes["de"])
    de_up = de.rises(-1)[0]
    f = tr.falls(de_up - 1)[0]          # P14 goes low on the same clk as DE rises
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
    b, bus, got = run(req, resp)
    check_request_on_wire(b, bus, req)
    assert got == expect(resp), got


def test_request_checksum_is_the_spec_sum():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    assert sum(req[:-2]) & 0xFFFF == req[-2] << 8 | req[-1]


@pytest.mark.parametrize("scale", [0.96, 1.04])
def test_response_bit_rate_tolerance(scale):
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0082, b"")
    resp = response_for(req, b"ABCDEFG")
    b, bus, got = run(req, resp, scale=scale)
    assert got == expect(resp), got


@pytest.mark.parametrize("delay_us", [176.5, 1900.0])     # 176.5: 0.5 us above the 176 us minimum
def test_responder_delay_min_and_near_max(delay_us):
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, bytes(range(20)))
    b, bus, got = run(req, resp, delay_us=delay_us)
    first = Trace(b.rec.changes["rx"]).falls(bus.de_fall)[0]
    d = (first - bus.de_fall) / CLK_PER_US
    assert RESP_MIN_US <= d <= RESP_MAX_US, d
    assert got == expect(resp), got


def test_driver_released_after_last_stop_bit():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    b, bus, got = run(req, response_for(req, b"\x01"))
    _, _, end = decode_dmx(Trace(b.rec.changes["tx"]), 0)
    assert end is not None and bus.de_fall >= end and bus.de_fall - end <= BIT, (bus.de_fall, end)


def test_silent_responder_reports_timeout():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    b, bus, got = run(req, None, clks=600_000)
    assert got == [ST_NORES], got


def test_corrupt_checksum_is_reported_bad():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, bytes([9, 8, 7]), flip=(-1, 0x01))
    b, bus, got = run(req, resp)
    assert got == expect(resp, ok=False), got


def test_corrupt_data_byte_is_reported_bad():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, bytes([9, 8, 7]), flip=(26, 0x40))
    b, bus, got = run(req, resp)
    assert got[:-1] == list(resp) and got[-1] == ST_BAD, got


# ---- negatives: planted firmware faults ------------------------------------------------------------------------------
FAULTS = {
    "checksum sum not accumulated": "    add y, x                        ; response sum\n",
    "response timeout 3 ms -> 0.1 ms": "setr tmr, RESP_T",
    "driver released before the stop bits end": "    set pins, 3 [15]                ; 2 stop bits",
    "break 192 us -> 32 us": "    set x, BRK_LOOPS",
}
REPLACE = {
    "response timeout 3 ms -> 0.1 ms": "setr tmr, 100",
    "driver released before the stop bits end": "    set pins, 3 [3]                 ; 2 stop bits",
    "break 192 us -> 32 us": "    set x, 0",
}


def fault_src(name):
    src = fw_source("rdm_controller.pasm")
    assert FAULTS[name] in src, name
    return src.replace(FAULTS[name], REPLACE.get(name, ""), 1)


def test_fault_sum_not_accumulated_is_seen():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, bytes([1, 2, 3, 4]))
    b, bus, got = run(req, resp, source=fault_src("checksum sum not accumulated"))
    assert got != expect(resp), "good response accepted with the sum missing"


def test_fault_timeout_too_short_is_seen():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, bytes([1, 2, 3, 4]))
    b, bus, got = run(req, resp, delay_us=500.0, source=fault_src("response timeout 3 ms -> 0.1 ms"))
    assert got != expect(resp), got


def test_fault_driver_early_is_seen():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    b, bus, got = run(req, response_for(req, b"\x01"), source=fault_src("driver released before the stop bits end"))
    _, _, end = decode_dmx(Trace(b.rec.changes["tx"]), 0)
    assert not (bus.de_fall >= end), "driver released early was not seen"


def test_fault_break_short_is_seen():
    req = frame(DEV_UID, CTL_UID, 0x20, 0x0060, b"")
    resp = response_for(req, b"\x01")
    b, bus, got = run(req, resp, source=fault_src("break 192 us -> 32 us"))
    with pytest.raises(AssertionError):
        check_request_on_wire(b, bus, req)
