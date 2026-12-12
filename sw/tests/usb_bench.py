"""Bench glue for the USB enumeration tests (U1): wire model, SPI-side device controller."""
from __future__ import annotations

import random
import struct
from bisect import bisect_left

from fw_helpers import Bench, build
from polyglot.firmware import USB_EP0_STALL, usb_ep0_in_words
from polyglot.isa import Instr, Op, SetrDst, encode
from polyglot.regmap import E_REGS, G_IRQ_FLAGS
from polyglot.usb_host import J, K, SE0, bus_edges, decode_edges
from usb_protocol.emitters import DeviceDescriptorCollection
from usb_protocol.types import DescriptorTypes

# engine 0 = EP0 (IRQ 0 reset, 1 ack, 4 sent), engine 1 = EP1 interrupt IN (3 reset, 2 ack, 5 sent)
ENG_DEFINES = [dict(), dict(USB_ADDR=0x80, ACK_IRQ=2, RESET_IRQ=3, SENT_IRQ=5)]
RINGS = [dict(tx=(0, 32), rx=(32, 16)), dict(tx=(64, 32), rx=(96, 16))]
DMEM_WORDS_USED = sum(sz for r in RINGS for _, sz in r.values())

HID_REPORT = bytes.fromhex(  # boot keyboard (HID 1.11 appendix B.1)
    "05010906a101050719e029e715002501750195088102950175088101950575010508"
    "19012905910295017503910395067508150025650507190029658100c0")


class Wire(Bench):
    """Chip pins on one differential bus with a scheduled host driver."""

    def __init__(self, n: int = 2, progs: bool = True, fast_div: int = 1):
        super().__init__(n=n)
        self.ext_uio = J
        self._sched = None          # (start, symbols, period)
        self.last_host_j = 0
        self.host_windows: list[tuple[int, int]] = []   # (start, end) of every host-driven burst
        self._se0_until = 0
        self.add_net("usb_dm", lambda b: b.ext_uio & 1)
        self.add_net("usb_dp", lambda b: b.ext_uio >> 1 & 1)
        self.devices[:] = [self._peer]
        if progs:
            for e in range(n):
                self.load(e, build("usb_ls_ep0.pasm", FAST_DIV=fast_div, **ENG_DEFINES[e]), tx_ring=RINGS[e]["tx"], rx_ring=RINGS[e]["rx"])
            self.host.start((1 << n) - 1)
            self.run(600)

    @property
    def now(self) -> int:
        return self.host.cycle

    def _peer(self, b, cycle):
        chip = b.driven(0) or b.driven(1)
        host = None
        if self._sched:
            start, wave, period = self._sched
            slot = int((cycle + 1 - start) / period)
            if 0 <= slot < len(wave):
                host = wave[slot]
        elif cycle + 1 < self._se0_until:
            host = SE0
        if chip:
            assert host is None, "USB bus contention"
            b.ext_uio = b.pin(0) | b.pin(1) << 1
        else:
            b.ext_uio = J if host is None else host

    def drive(self, wave: list[int], period: float) -> None:
        start = self.now + 4
        self._sched = (start, wave, period)
        self.last_host_j = start + int((len(wave) - 1) * period)
        self.host_windows.append((start, int(start + len(wave) * period)))
        self.run(int(len(wave) * period) + 8)
        self._sched = None

    def se0(self, clks: int) -> None:
        self._se0_until = self.now + clks
        self.run(clks)
        self._se0_until = 0
        self.run(4)

    def idle(self, clks: int) -> None:
        self.run(clks)

    def _tail(self, name: str, lo: int):
        ch = self.rec.changes[name]
        i = bisect_left(ch, (lo, -1))
        return ch[max(i - 1, 0):]

    def edges(self, lo: int = 0, hi: int | None = None):
        return bus_edges(self._tail("usb_dm", lo), self._tail("usb_dp", lo), lo, hi)

    def packets(self, since: int):
        return decode_edges(self.edges(since))


def setr_matchv(v: int) -> int:
    return encode(Instr(Op.SETR, args={"dst": SetrDst.MATCHV, "imm": v}))


# -- descriptors (third-party emitter) -------------------------------------------------
def make_descriptors() -> DeviceDescriptorCollection:
    c = DeviceDescriptorCollection()
    with c.DeviceDescriptor() as d:
        d.bcdUSB = 1.10
        d.bDeviceClass = 0
        d.bMaxPacketSize0 = 8
        d.idVendor = 0x1209
        d.idProduct = 0x4C59
        d.bcdDevice = 1.00
        d.iManufacturer = "Lyrebird"
        d.iProduct = "Lyrebird HID Keyboard"
        d.iSerialNumber = "LB0001"
        d.bNumConfigurations = 1
    with c.ConfigurationDescriptor() as cfg:
        cfg.bConfigurationValue = 1
        cfg.bmAttributes = 0xA0
        cfg.bMaxPower = 25
        with cfg.InterfaceDescriptor() as i:
            i.bInterfaceNumber = 0
            i.bInterfaceClass = 3
            i.bInterfaceSubclass = 1
            i.bInterfaceProtocol = 1
            n = len(HID_REPORT)
            i.add_subordinate_descriptor(bytes([9, 0x21, 0x11, 0x01, 0, 1, 0x22, n & 255, n >> 8]))
            with i.EndpointDescriptor() as e:
                e.bEndpointAddress = 0x81
                e.bmAttributes = 3
                e.wMaxPacketSize = 8
                e.bInterval = 10
    return c


class DeviceCtl:
    """SPI-host side of the device: control policy for EP0, report queue for EP1.

    The bit-engines do all signalling (NRZI, stuffing, CRC, handshakes, address
    filter); this class only decides which reply to queue (docs/protocols.md).
    """

    RESET_BITS = 0b1001

    def __init__(self, w: Wire, seed: int = 7, defer: float = 0.0):
        self.w, self.h = w, w.host
        self.rng = random.Random(seed)
        self.defer = defer             # chance to be "too slow" -> device NAKs the IN
        self.desc = make_descriptors()
        self.reports: list[bytes] = []
        self.leds = 0
        self.stats = dict(setups=0, resets=0, requeued=0, flushes=0, spi_ops=0)
        self.state_reset()

    def state_reset(self):
        self.addr = self.cfg = 0
        self.chunks: list[bytes] = []
        self.inflight = [None, None]       # (payload, toggle, on_ack)
        self.sent = [False, False]
        self.stale = [False, False]       # a retransmission is queued but was never sent
        self.toggle = [1, 0]
        self.pending_addr = None

    # -- SPI helpers --
    def _rd(self, addr):
        self.stats["spi_ops"] += 1
        return self.h.read_reg(addr)

    def _count(self, e, kind):
        return self._rd(0x100 * (e + 1) + E_REGS[f"{kind}_RING_COUNT"])

    def _discard(self, e):
        """Drop queued TX words. The ring flush leaves up to two words in the engine FIFO,
        so a stale retransmission needs an engine restart (then re-apply the address)."""
        self._flush(e)
        if self.stale[e]:
            self.stats["restarts"] = self.stats.get("restarts", 0) + 1
            self.h.restart(1 << e)
            self.h.exec(e, setr_matchv(self.addr | e << 7))
            self.stale[e] = False

    def _flush(self, e):
        self.stats["flushes"] += 1
        self.h.set_ring(e, "tx", *RINGS[e]["tx"])

    def _push(self, e, payload, toggle):
        self.stats["spi_ops"] += 1
        self.h.tx_push(e, usb_ep0_in_words(payload, data1=bool(toggle)))

    # -- request handling --
    def string_desc(self, idx):
        return self.desc.get_descriptor_bytes(DescriptorTypes.STRING, idx)

    def handle_setup(self, req: bytes):
        self.stats["setups"] += 1
        rt, rq, wv, wi, wl = struct.unpack("<BBHHH", req)
        self.chunks, self.inflight[0], self.sent[0] = [], None, False
        self._discard(0)
        data, on_ack = None, None
        if (rt, rq) == (0x80, 6):                               # GET_DESCRIPTOR
            t, i = wv >> 8, wv & 255
            try:
                data = self.desc.get_descriptor_bytes(t, i)
            except Exception:
                data = None
        elif (rt, rq) == (0x81, 6) and wv >> 8 == 0x22:         # HID report descriptor
            data = HID_REPORT
        elif (rt, rq) == (0x81, 6) and wv >> 8 == 0x21:         # HID descriptor
            data = bytes([9, 0x21, 0x11, 0x01, 0, 1, 0x22, len(HID_REPORT) & 255, len(HID_REPORT) >> 8])
        elif (rt, rq) == (0x00, 5):                             # SET_ADDRESS
            data, on_ack = b"", ("addr", wv & 127)
        elif (rt, rq) == (0x00, 9):                             # SET_CONFIGURATION
            data, on_ack = b"", ("cfg", wv & 255)
        elif (rt, rq) == (0x80, 8):                             # GET_CONFIGURATION
            data = bytes([self.cfg])
        elif (rt, rq) == (0x21, 10):                            # HID SET_IDLE
            data, on_ack = b"", None
        elif (rt, rq) == (0xC0, 0x01):                          # vendor IN: identify
            data = b"Lyrebird\x01"
        elif (rt, rq) == (0x40, 0x02):                          # vendor OUT no data: LEDs
            data, on_ack = b"", ("led", wv & 255)
        if data is None:
            self.h.tx_push(0, USB_EP0_STALL)
            return
        if rq in (6, 8, 1) and rt & 0x80:
            data = data[:wl]
            chunks = [data[i:i + 8] for i in range(0, len(data), 8)]
            if len(data) < wl and len(data) % 8 == 0:
                chunks.append(b"")                             # short transfer ends with a ZLP
            self.chunks = chunks
        else:
            self.chunks = [b""]
        self.toggle[0] = 1
        self.on_ack0 = on_ack

    def _applied(self, ev):
        kind, v = ev
        if kind == "addr":
            self.addr = v
            self.h.exec(0, setr_matchv(v))
            self.h.exec(1, setr_matchv(v | 0x80))
        elif kind == "cfg":
            self.cfg = v
        elif kind == "led":
            self.leds = v

    def press(self, *keys: int):
        self.reports.append(bytes([0, 0, *keys, *([0] * (6 - len(keys)))]))
        self.reports.append(bytes(8))

    def service(self):
        fl = self._rd(G_IRQ_FLAGS)
        if fl:
            self.h.write_reg(G_IRQ_FLAGS, fl)
        if fl & self.RESET_BITS:
            self.stats["resets"] += 1
            self.state_reset()
            for e in (0, 1):
                self._discard(e)
            while self._count(0, "RX"):
                self.h.rx_pop(0, 1)
            return
        # new SETUP packets
        while self._count(0, "RX") >= 2:
            words = self.h.rx_pop(0, 2)
            self.handle_setup(struct.pack("<II", *words))
        for e, bit, sbit in ((0, 2, 16), (1, 4, 32)):
            if fl & sbit:
                self.sent[e] = True
                self.stale[e] = False
            self._progress(e, bool(fl & bit))

    def _progress(self, e, acked):
        infl = self.inflight[e]
        if infl:
            payload, tg, cb = infl
            if acked:
                self.toggle[e] ^= 1
                self.inflight[e] = None
                self.sent[e] = self.stale[e] = False
                if cb:
                    self._applied(cb)
            elif self.sent[e]:                      # sent, never acknowledged: retransmit
                self.stats["requeued"] += 1
                self.sent[e] = False
                self.stale[e] = True
                self._push(e, payload, tg)
            return
        if self.defer and self.rng.random() < self.defer:
            return
        if e == 0 and self.chunks:
            p = self.chunks.pop(0)
            cb = None if self.chunks else getattr(self, "on_ack0", None)
            self.inflight[0] = (p, self.toggle[0], cb)
            self._push(0, p, self.toggle[0])
        elif e == 1 and self.cfg and self.reports:
            p = self.reports.pop(0)
            self.inflight[1] = (p, self.toggle[1], None)
            self._push(1, p, self.toggle[1])
