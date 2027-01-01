"""flash_read.py against the golden model with a flash memory on its pins: python fpga/replay/test_flash_read.py"""
import random
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "sw"), str(Path(__file__).resolve().parents[1])]

import flash_read  # noqa: E402
from board import BoardHost  # noqa: E402
from lyrebird.chip import Chip  # noqa: E402
from lyrebird.host import SpiHost  # noqa: E402

RDID = bytes.fromhex("0102194d0180")
CLKS_PER_BYTE = 160                             # one byte on the serial line: 10 bits of 16 clocks


class Flash:
    """Mode 0: takes data at the rising clock edge, gives data after the falling edge, as the data sheet draws it."""

    def __init__(self, data):
        self.data, self.miso, self.cs, self.sck, self.seen = data, 1, 1, 0, []

    def clk(self, _cycle, _uo, out, oe):
        pins = out & oe | ~oe & 0xFF
        sck, mosi, cs = pins & 1, pins >> 1 & 1, pins >> 2 & 1
        if cs:
            self.miso = 1
            if not self.cs and self.n:
                assert self.n % 8 == 0
        elif self.cs:
            self.n = self.sh = 0
            self.cmd = None
        elif sck and not self.sck:
            self.sh, self.n = self.sh << 1 | mosi, self.n + 1
            if self.n == 8:
                self.cmd = self.sh
                self.seen.append(self.cmd)
            if self.n == 32:
                self.addr = self.sh & 0xFFFFFF
        elif self.sck and not sck:
            k = self.n - (8 if self.cmd == 0x9F else 32)
            if self.cmd in (0x9F, 0x03) and k >= 0:
                b = RDID[k // 8 % 6] if self.cmd == 0x9F else self.data[self.addr + k // 8]
                self.miso = b >> (7 - k % 8) & 1
        self.sck, self.cs = sck, cs


class FakePort:
    """The bridge's protocol on the model's host pins."""

    def __init__(self, host):
        self.h, self.reply = host, b""

    def write(self, data):
        h = self.h
        while data:
            n = int.from_bytes(data[:2], "little")
            h.idle(2 * CLKS_PER_BYTE)
            if n:
                h._csn = 0
                h.idle(4)
            for b in data[2:2 + n]:
                h.idle(CLKS_PER_BYTE - 64)
                self.reply += bytes([sum(h._bit(b >> i & 1) << i for i in range(7, -1, -1))])
            if n:
                h.idle(8)
                h._csn = 1
                h.idle(16)
            data = data[2 + n:]

    def read(self, n):
        got, self.reply = self.reply[:n], self.reply[n:]
        return got


data = random.Random(1).randbytes(1000)
flash = Flash(data)
h = BoardHost(FakePort(SpiHost(Chip(), sck_div=8, drive=lambda _: (flash.miso, 0xFF), on_clk=flash.clk)))
h.idle = lambda clks: h.port.h.idle(clks)
flash_read.start(h)
assert flash_read.command(h, 0x9F, bytes(6)) == RDID
got = b"".join(flash_read.read(h, 300, 300))
assert got == data[300:600], (got.hex(), data[300:600].hex())
flash_read.start(h)                             # again, on a chip that is not fresh from reset
assert b"".join(flash_read.read(h, 0, 10)) == data[:10]
assert set(flash.seen) == {0x9F, 0x03}, "only read commands"
print("flash_read: identification and 300 bytes right, only commands 9F and 03 on the bus")
