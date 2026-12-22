"""Independent low-speed USB host model and bus-trace decoder (U1).

Oracles: CRC-16 comes from the third-party ``crccheck`` package, descriptor and
request constants and parsing from Great Scott Gadgets' ``usb_protocol``; every
packet on the trace (both directions) is also decoded by sigrok's
usb_signalling / usb_packet / usb_request decoders in the tests. Only the
host state machine, CRC-5 (not byte aligned, so no library applies) and the
edge-based NRZI trace decoder are written here. The decoder is separate from
``refdec`` and from the chip model: it sees only the D-/D+ trace.

Symbols: 1 = J (D- high, D+ low, low-speed idle), 2 = K, 0 = SE0.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from crccheck.crc import Crc16Usb

J, K, SE0 = 1, 2, 0
PID_NIB = {"OUT": 0x1, "IN": 0x9, "SETUP": 0xD, "DATA0": 0x3, "DATA1": 0xB,
           "ACK": 0x2, "NAK": 0xA, "STALL": 0xE}


def pid_byte(name: str) -> int:
    n = PID_NIB[name]
    return n | (~n & 0xF) << 4


def pid_name(byte: int) -> str | None:
    if (byte & 0xF) ^ (byte >> 4) != 0xF:
        return None
    return next((k for k, v in PID_NIB.items() if v == byte & 0xF), None)


def crc5(value11: int) -> int:
    c = 0x1F
    for i in range(11):
        fb = (c ^ (value11 >> i)) & 1
        c >>= 1
        if fb:
            c ^= 0x14
    return c ^ 0x1F


def crc16(data: bytes) -> int:
    return Crc16Usb.calc(bytes(data))


def token(name: str, addr: int, ep: int, bad_crc: bool = False) -> bytes:
    v = addr | ep << 7
    c = crc5(v) ^ (1 if bad_crc else 0)
    return bytes([pid_byte(name)]) + (v | c << 11).to_bytes(2, "little")


def data_pkt(name: str, payload: bytes = b"", bad_crc: bool = False) -> bytes:
    c = crc16(payload) ^ (1 if bad_crc else 0)
    return bytes([pid_byte(name)]) + bytes(payload) + c.to_bytes(2, "little")


def handshake(name: str) -> bytes:
    return bytes([pid_byte(name)])


def symbols(packet: bytes) -> list[int]:
    """SYNC + NRZI + bit stuffing + EOP (SE0, SE0, J), one symbol per bit time."""
    line, ones, out = J, 0, []
    for byte in bytes([0x80]) + packet:
        for i in range(8):
            if byte >> i & 1:
                ones += 1
            else:
                line ^= J | K
                ones = 0
            out.append(line)
            if ones == 6:
                line ^= J | K
                out.append(line)
                ones = 0
    return out + [SE0, SE0, J]


KEEPALIVE = [SE0, SE0, J]


@dataclass
class Packet:
    data: bytes
    t_start: int          # first K edge (SYNC start)
    t_se0: int            # EOP SE0 start
    t_j: int              # EOP J edge (end of EOP)
    errors: list[str] = field(default_factory=list)

    @property
    def se0_clks(self) -> int:
        return self.t_j - self.t_se0

    @property
    def pid(self) -> str | None:
        return pid_name(self.data[0]) if self.data else None


def bus_edges(dm: list[tuple[int, int]], dp: list[tuple[int, int]],
              lo: int = 0, hi: int | None = None) -> list[tuple[int, int]]:
    """Merge D-/D+ value changes into ``[(clk, symbol)]`` (symbol = dm | dp << 1)."""
    ev = sorted({t for t, _ in dm} | {t for t, _ in dp})
    out, a, b, i, j = [], 0, 0, 0, 0
    for t in ev:
        while i < len(dm) and dm[i][0] <= t:
            a = dm[i][1]
            i += 1
        while j < len(dp) and dp[j][0] <= t:
            b = dp[j][1]
            j += 1
        s = a | b << 1
        if (not out or out[-1][1] != s) and t >= lo and (hi is None or t < hi):
            out.append((t, s))
    return out


def decode_edges(edges: list[tuple[int, int]], period: float = 40.0) -> list[Packet]:
    """Decode every packet (and keep-alive/reset SE0 pulse) in an edge list."""
    pkts: list[Packet] = []
    i, n = 0, len(edges)
    while i < n:
        t0, s0 = edges[i]
        if s0 == SE0:                      # bare SE0: keep-alive or reset
            j = i + 1
            tj = edges[j][0] if j < n else t0
            pkts.append(Packet(b"", t0, t0, tj))
            i = j
            continue
        if s0 != K:
            i += 1
            continue
        bits, j, errs = [], i, []
        while j + 1 < n:
            t, s = edges[j]
            t2, s2 = edges[j + 1]
            nb = max(1, round((t2 - t) / period))
            bits += [0] + [1] * (nb - 1)
            j += 1
            if s2 == SE0:
                break
        else:
            pkts.append(Packet(b"", t0, edges[-1][0], edges[-1][0], ["no EOP"]))
            break
        if j + 1 >= n:                      # SE0 seen, J not yet: still in progress
            pkts.append(Packet(b"", t0, edges[j][0], edges[j][0], ["no EOP"]))
            break
        t_se0 = edges[j][0]
        t_j = edges[j + 1][0] if j + 1 < n and edges[j + 1][1] == J else t_se0
        if not (j + 1 < n and edges[j + 1][1] == J):
            errs.append("EOP not followed by J")
        out, ones, k = [], 0, 0
        while k < len(bits):
            b = bits[k]
            if ones == 6:
                if b != 0:
                    errs.append("stuff error")
                ones = 0
            else:
                out.append(b)
                ones = ones + 1 if b else 0
            k += 1
        if out[:8] != [0] * 7 + [1]:
            errs.append("bad SYNC")
        body = out[8:]
        if len(body) % 8:
            errs.append(f"{len(body)} body bits")
        data = bytes(sum(b << i for i, b in enumerate(body[x:x + 8]))
                     for x in range(0, len(body) - len(body) % 8, 8))
        pkts.append(Packet(data, t0, t_se0, t_j, errs))
        i = j + 2 if j + 1 < n and edges[j + 1][1] == J else j + 1
    return pkts


def check_packet(p: Packet) -> list[str]:
    """Structure/CRC errors of a decoded packet (third-party CRC-16)."""
    e = list(p.errors)
    if not p.data:
        return e
    name = p.pid
    d = p.data
    if name is None:
        e.append("bad PID")
    elif name in ("ACK", "NAK", "STALL"):
        if len(d) != 1:
            e.append("handshake length")
    elif name in ("IN", "OUT", "SETUP"):
        if len(d) != 3:
            e.append("token length")
        else:
            v = int.from_bytes(d[1:], "little")
            if crc5(v & 0x7FF) != v >> 11:
                e.append("CRC5")
    elif name in ("DATA0", "DATA1"):
        if len(d) < 3 or crc16(d[1:-2]) != int.from_bytes(d[-2:], "little"):
            e.append("CRC16")
    return e


# ---------------------------------------------------------------------------
@dataclass
class Faults:
    """Host-side fault injection; every rate is a probability per opportunity."""
    bad_setup_crc: float = 0.0    # corrupt SETUP DATA0 CRC16 (device must stay silent)
    bad_token_crc: float = 0.0    # corrupt a token CRC5 (device must stay silent)
    drop_ack: float = 0.0         # host did not see the device DATA: no ACK, retry IN
    corrupt_ack: float = 0.0      # host ACK damaged on the wire: device never sees it


class UsbError(Exception):
    pass


class LsHost:
    """Minimal low-speed host: control transfers and interrupt polling.

    ``wire`` provides ``now``, ``drive(symbols, period)``, ``idle(clks)``,
    ``se0(clks)`` and ``packets(since)`` (decoded from the trace).
    ``on_idle`` runs between transactions (the device-side SPI controller).
    """

    def __init__(self, wire, *, ppm: float = 0.0, seed: int = 1, faults: Faults | None = None,
                 on_idle=None, gap_bits: float = 4, keepalive_clks: int = 60_000):
        self.w = wire
        self.period = 40.0 * (1 + ppm)
        self.rng = random.Random(seed)
        self.f = faults or Faults()
        self.on_idle = on_idle or (lambda: None)
        self.gap = gap_bits
        self.keepalive = keepalive_clks
        self._next_ka = wire.now + keepalive_clks
        self.log: list[str] = []
        self.stats = dict(naks=0, timeouts=0, retries=0, dropped_acks=0, bad_crc=0, dev_pkts=0)
        self.turnarounds: list[int] = []
        self.dev_pkts: list = []
        self.injected: set[bytes] = set()     # deliberately damaged host packets
        self.mark = wire.now

    # -- wire primitives -----------------------------------------------------------
    def _roll(self, p: float) -> bool:
        return p > 0 and self.rng.random() < p

    def _tx(self, pkt: bytes) -> None:
        self.w.drive(symbols(pkt), self.period)

    def _rx(self) -> Packet | None:
        """Wait up to 18 bit times for a device packet (USB 2.0 7.1.19: 16-18)."""
        t_j = self.w.last_host_j
        deadline = t_j + int(18 * self.period)
        while True:
            self.w.idle(8)
            pk = [p for p in self.w.packets(t_j) if p.t_start > t_j and p.data]
            if pk and self.w.now > pk[0].t_j + 8:
                p = pk[0]
                errs = check_packet(p)
                if errs:
                    self.stats["bad_crc"] += 1
                    self.log.append(f"{p.t_start}: DEV bad packet {errs}")
                    return None
                self.turnarounds.append(p.t_start - t_j)
                self.dev_pkts.append(p)
                self.stats["dev_pkts"] += 1
                return p
            started = any(sym == K and t > t_j for t, sym in self.w.edges(t_j))
            if self.w.now > deadline and not started:
                self.stats["timeouts"] += 1
                return None

    def _gap(self) -> None:
        self.w.idle(int(self.gap * 40 + self.rng.randrange(0, 40)))

    def _frame_tick(self) -> None:
        if self.w.now >= self._next_ka:      # LS keep-alive EOP every 1 ms
            self.w.drive(KEEPALIVE, self.period)
            self._next_ka = self.w.now + self.keepalive
            self._gap()

    def _tok(self, name: str, addr: int, ep: int) -> None:
        self._frame_tick()
        bad = self._roll(self.f.bad_token_crc)
        pkt = token(name, addr, ep, bad_crc=bad)
        if bad:
            self.injected.add(pkt)
        self._tx(pkt)
        self._gap()

    def _idle_service(self) -> None:
        self.w.idle(240)
        self.on_idle()

    # -- transactions ----------------------------------------------------------------
    def setup(self, addr: int, req: bytes) -> bool:
        assert len(req) == 8
        self._tok("SETUP", addr, 0)
        bad = self._roll(self.f.bad_setup_crc)
        pkt = data_pkt("DATA0", req, bad_crc=bad)
        if bad:
            self.injected.add(pkt)
        self._tx(pkt)
        p = self._rx()
        self._idle_service()
        return bool(p and p.pid == "ACK")

    def in_(self, addr: int, ep: int, toggle: int):
        """-> ('data', payload, new_data) | ('nak',) | ('stall',) | None."""
        self._tok("IN", addr, ep)
        p = self._rx()
        if p is None:
            self._idle_service()
            return None
        if p.pid in ("NAK", "STALL"):
            self.stats["naks"] += p.pid == "NAK"
            self._idle_service()
            return (p.pid.lower(),)
        if p.pid not in ("DATA0", "DATA1"):
            return None
        want = "DATA1" if toggle else "DATA0"
        if self._roll(self.f.drop_ack):
            self.stats["dropped_acks"] += 1
            self._idle_service()
            return None                      # treated as a lost packet: no ACK, IN again
        self._gap()
        ack = handshake("ACK")
        if p.data[1:-2] and self._roll(self.f.corrupt_ack):
            ack = bytes([ack[0] ^ 0x10])
            self.injected.add(ack)
            self.stats["dropped_acks"] += 1
        self._tx(ack)
        self._idle_service()
        return ("data", p.data[1:-2], p.pid == want)

    def out_zlp(self, addr: int, ep: int, toggle: int = 1) -> str | None:
        self._tok("OUT", addr, ep)
        self._tx(data_pkt("DATA1" if toggle else "DATA0", b""))
        p = self._rx()
        self._idle_service()
        return p.pid if p else None

    # -- transfers -------------------------------------------------------------------
    def control(self, addr: int, req: bytes, tries: int = 12) -> bytes | str:
        """Control transfer without OUT data stage. Returns IN data, b"" or 'stall'."""
        wlen = int.from_bytes(req[6:8], "little")
        direction_in = bool(req[0] & 0x80)
        for a in range(tries):
            if self.setup(addr, req):
                break
            self.stats["retries"] += 1
            self.w.idle(400)
        else:
            raise UsbError("SETUP never acknowledged")
        got = b""
        if direction_in and wlen:
            toggle, naks = 1, 0
            while True:
                r = self.in_(addr, 0, toggle)
                if r is None or r[0] == "nak":
                    naks += 1
                    if naks > 40:
                        raise UsbError("data stage stuck")
                    self.stats["retries"] += 1
                    self.w.idle(200)
                    self.on_idle()
                    continue
                if r[0] == "stall":
                    return "stall"
                naks = 0
                if r[2]:
                    got += r[1]
                    toggle ^= 1
                    if len(r[1]) < 8 or len(got) >= wlen:
                        break
            self._status_out(addr)
            return got
        # no data stage or OUT data (unused): status IN, DATA1 zero length
        naks = 0
        while True:
            r = self.in_(addr, 0, 1)
            if r is not None and r[0] == "data":
                if r[1] != b"" or not r[2]:
                    raise UsbError(f"bad status stage req={req.hex()} got={r}")
                return b""
            if r is not None and r[0] == "stall":
                return "stall"
            naks += 1
            if naks > 40:
                raise UsbError("status stage stuck")
            self.stats["retries"] += 1
            self.w.idle(200)
            self.on_idle()

    def _status_out(self, addr: int) -> None:
        for _ in range(40):
            r = self.out_zlp(addr, 0)
            if r == "ACK":
                return
            self.stats["retries"] += 1
            self.w.idle(200)
            self.on_idle()
        raise UsbError("status OUT never acknowledged")

    def bus_reset(self, clks: int, recovery: int) -> None:
        self.w.se0(clks)
        self.w.idle(recovery)
        self.on_idle()
        self._next_ka = self.w.now + self.keepalive
