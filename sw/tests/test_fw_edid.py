"""EDID reader firmware (``edid_read.pasm`` + ``i2c_ctrl.pasm``) against an EDID device model and the sigrok ``edid``
decoder. Real 60 MHz clock, 100 kHz bus.

Oracles: ``edid_image`` builds a 256-byte E-EDID 1.4 image (base block and one CEA extension) from the VESA layout, with
its own checksum bytes. ``EdidTarget`` serves it at address 0x50 with an offset register, honours the E-DDC segment
pointer at 0x60 (segment 1 selects the second 256 bytes) and sees only the bus. The bytes the firmware collects must
equal the image slice, both blocks must checksum to 0 mod 256, and sigrok ``edid`` decodes the same trace."""
import pytest

from fw_helpers import Bench, build, fw_source
from fw_models import I2cBus, I2cTarget, first_change, sigrok_run
from lyrebird.asm import assemble
from lyrebird.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")


def edid_image():
    b = bytearray(256)
    b[0:8] = bytes([0, 255, 255, 255, 255, 255, 255, 0])
    b[8:10] = ((12 << 10) | (25 << 5) | 18).to_bytes(2, "big")              # "LYR"
    b[10:12] = (0x1234).to_bytes(2, "little")
    b[12:16] = (0x00BC614E).to_bytes(4, "little")
    b[16], b[17], b[18], b[19] = 20, 2026 - 1990, 1, 4
    b[20], b[21], b[22], b[23], b[24] = 0x80, 52, 29, 120, 0x0A
    b[25:35] = bytes([0xEE, 0x91, 0xA3, 0x54, 0x4C, 0x99, 0x26, 0x0F, 0x50, 0x54])
    b[35:38] = bytes([0x21, 0x08, 0x00])
    for i in range(8):
        b[38 + 2 * i:40 + 2 * i] = bytes([0x01, 0x01])
    b[54:72] = bytes([0x02, 0x3A, 0x80, 0x18, 0x71, 0x38, 0x2D, 0x40, 0x58, 0x2C, 0x45, 0x00, 0xDC, 0x0B, 0x11, 0x00, 0x00, 0x1E])
    b[72:90] = bytes([0, 0, 0, 0xFC, 0]) + b"LYREBIRD\n    "
    b[90:108] = bytes([0, 0, 0, 0xFF, 0]) + b"0001\n        "
    b[108:126] = bytes([0, 0, 0, 0x10, 0] + [0] * 13)
    b[126] = 1
    b[127] = (-sum(b[:127])) & 0xFF
    b[128:132] = bytes([0x02, 0x03, 0x04, 0x00])
    b[255] = (-sum(b[128:255])) & 0xFF
    return bytes(b)


IMAGE = edid_image()


class _Addrs:
    """Compares equal to the EDID address 0x50 and the E-DDC segment pointer address 0x30."""

    def __eq__(self, other):
        return other in (0x50, 0x30)


class EdidTarget(I2cTarget):
    def __init__(self, image=IMAGE):
        super().__init__(0x50)
        self.addr = _Addrs()
        self.image = image
        self.segment = 0
        self.offset = 0
        self.proc = 0
        self.wbytes: list[int] = []
        self.seg_addr = False
        self.rd = 0
        self.cur_addr = 0x50

    def _load_tx(self):
        i = self.segment * 256 + (self.offset + self.rd) % 256
        byte = self.image[i] if i < len(self.image) else 0xFF
        self.rd += 1
        self.log.append(("r", byte))
        self.cur = [(byte >> (7 - i)) & 1 for i in range(8)]
        self._drive(self.cur[0])

    def step(self, scl, sda):
        super().step(scl, sda)
        while self.proc < len(self.log):
            e = self.log[self.proc]
            self.proc += 1
            if e[0] == "start":
                self.wbytes, self.rd = [], 0
            elif e[0] == "addr":
                self.seg_addr = e[1] == 0x30
            elif e[0] == "w":
                self.wbytes.append(e[1])
                if self.seg_addr:
                    self.segment = e[1]
                else:
                    self.offset = e[1]


def run(words, target, clks, source=None, rx_words=300):
    gen = build("edid_read.pasm") if source is None else assemble(source)
    b = Bench(n=2)
    bus = I2cBus(target)
    b.devices.append(bus)
    b.add_net("scl", lambda b: b.ext_uio & 1)
    b.add_net("sda", lambda b: b.ext_uio >> 1 & 1)
    b.load(0, gen, tx_ring=(0, 64), rx_dest=1)
    b.load(1, build("i2c_ctrl.pasm"), rx_ring=(64, 256))
    b.host.tx_push(0, words)
    b.host.start(0b11)
    b.run(clks)
    assert not bus.errors
    return b


def test_image_checksums():
    assert len(IMAGE) == 256
    assert sum(IMAGE[:128]) % 256 == 0 and sum(IMAGE[128:]) % 256 == 0
    assert IMAGE[:8] == bytes([0, 255, 255, 255, 255, 255, 255, 0])


def test_read_the_base_block():
    t = EdidTarget()
    b = run([0, 0, 128], t, 1_800_000)
    got = [x[1] for x in t.log if x[0] == "r"]
    assert got == list(IMAGE[:128])
    assert t.log[:5] == [("start",), ("addr", 0x50, 0), ("w", 0), ("start",), ("addr", 0x50, 1)]
    assert t.log[-1] == ("stop",)
    rx = b.drain_rx(1, 3 + 128, limit=100_000)
    assert rx[3:] == list(IMAGE[:128]) and rx[:3] == [0, 0, 0]


def test_random_offset_read():
    t = EdidTarget()
    b = run([0, 0x36, 18, 0, 0x48, 10], t, 700_000)
    assert [x[1] for x in t.log if x[0] == "r"] == list(IMAGE[0x36:0x36 + 18]) + list(IMAGE[0x48:0x48 + 10])
    assert [x[1] for x in t.log if x[0] == "w"] == [0x36, 0x48]


def test_extension_block_through_offset_128():
    t = EdidTarget()
    run([0, 128, 128], t, 1_800_000)
    assert [x[1] for x in t.log if x[0] == "r"] == list(IMAGE[128:256])


def test_segment_pointer_selects_the_upper_256_bytes():
    upper = bytes((7 * i + 3) & 0xFF for i in range(256))
    t = EdidTarget(image=IMAGE + upper)
    run([1, 0x10, 8], t, 500_000)
    assert t.log[:5] == [("start",), ("addr", 0x30, 0), ("w", 1), ("start",), ("addr", 0x50, 0)]
    assert t.log[5:8] == [("w", 0x10), ("start",), ("addr", 0x50, 1)]
    assert [x[1] for x in t.log if x[0] == "r"] == list(upper[0x10:0x18])
    assert t.log[-1] == ("stop",)


@needs_sigrok
def test_sigrok_edid_decodes_the_base_block(tmp_path):
    t = EdidTarget()
    b = run([0, 0, 128], t, 1_800_000)
    start = first_change(b.rec, "sda", 0) - 200
    out = sigrok_run(tmp_path, b, ["scl", "sda"], "i2c:scl=scl:sda=sda,edid", "edid=fields:edid=sections",
                     start=start, real=True)
    texts = [x for _, x in out]
    for want in ("Offset: 0", "LYR", "Product 0x1234", "Serial 12345678", "Manufactured week 20, 2026", "Version 1",
                 "Revision 4", "Physical size: 52x29cm", "Gamma: 2.20", "Pixel clock: 148.50 MHz",
                 "Horizontal active: 1920, blanking: 280", "Vertical active: 1080, blanking: 45", "Monitor name",
                 "LYREBIRD", "Serial number", "0001", "Extensions present: 1", f"Checksum: {IMAGE[127]} (OK)"):
        assert want in texts, (want, texts)


@needs_sigrok
def test_sigrok_edid_decodes_the_offset_of_a_partial_read(tmp_path):
    t = EdidTarget()
    b = run([0, 0x48, 20], t, 700_000)
    start = first_change(b.rec, "sda", 0) - 200
    out = sigrok_run(tmp_path, b, ["scl", "sda"], "i2c:scl=scl:sda=sda,edid", "edid=sections", start=start, real=True)
    assert "Offset: 72" in [x for _, x in out]


FAULTS = {
    "offset byte not sent": ("    mov x, osr\n    wr                              ; offset", "    mov x, osr                      ; offset"),
    "read address without the read bit": ("    set x, 0xA1", "    set x, 0xA0"),
    "last read ACKed": ("    set x, 0x300\n    mov isr, x\n    push block                      ; READ + NACK", "    set x, 0x200\n    mov isr, x\n    push block                      ; READ + NACK"),
    "one byte short": ("    sub y, 1                        ; y = N - 1", "    sub y, 2                        ; y = N - 1"),
    "segment pointer address wrong": ("    set x, 0x60", "    set x, 0x62"),
    "segment byte not sent": ("    mov x, y\n    wr                              ; segment pointer", "    mov x, y                        ; segment pointer"),
    "segment ignored": ("    jmp !x no_segment\n", "    jmp no_segment\n"),
}


def scenario(source):
    upper = bytes((7 * i + 3) & 0xFF for i in range(256))
    t = EdidTarget(image=IMAGE + upper)
    run([0, 0x36, 18, 1, 0x10, 8], t, 900_000, source=source)
    reads = [x[1] for x in t.log if x[0] == "r"]
    ok = reads == list(IMAGE[0x36:0x36 + 18]) + list(upper[0x10:0x18])
    ok &= t.log.count(("addr", 0x30, 0)) == 1 and t.log.count(("stop",)) == 2
    ok &= [x for x in t.log if x[0] == "addr" and x[2] == 1] == [("addr", 0x50, 1)] * 2
    return bool(ok)


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(fw_source("edid_read.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("edid_read.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario(bad)
    except Exception:
        ok = False
    assert not ok, name
