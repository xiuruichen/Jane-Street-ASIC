"""Joybus host firmware (``joybus_host.pasm``): commands of one to three bytes and their replies, from the pins.

There is no public specification. The timing below comes from descriptions and code of working systems:
* https://n64brew.dev/wiki/Joybus_Protocol: zero, one and controller stop bit 4 us, console stop bit 3 us,
  command 0x00 has a 3-byte reply, 0x01 a 4-byte reply, reply starts within about 62.5 us.
* OpenGCC wiki, The-Joybus-Protocol: zero low for 75 % of the bit, one 25 %, stop bits low for 33 % (console)
  and 50 % (controller).
* https://github.com/JonnyHaystack/joybus-pio: most significant bit first, console stop bit low 1 us,
  GameCube poll = 0x40, 0x03, rumble with an 8-byte reply.

The controller model and the decoder share no code or constants with the firmware.
"""
import pytest

from fw_helpers import Bench, build, fw_source
from lyrebird.asm import assemble
from lyrebird.trace import F_CLK

US = F_CLK // 1_000_000
NO_EDGE = 0xFFFFFFFF
ZERO_LOW, ONE_LOW, BIT = 3.0, 1.0, 4.0           # us
CON_STOP_LOW, CTL_STOP_LOW = 1.0, 2.0            # us
TOL = 0.05                                       # us; the program's grid allows exact times
LENGTH = {0x40: 3}                               # commands longer than one byte


class Controller:
    """Decodes the console's frames and answers ``replies[command bytes]``. The first byte tells the length.
    ``scale`` stretches the controller's own bit times."""

    def __init__(self, replies, delay_us=5.0, scale=1.0, stop=True):
        self.replies, self.delay, self.scale, self.stop = replies, delay_us, scale, stop
        self.prev = self.start = 0
        self.lows, self.bits, self.frames = [], [], []
        self.bus = 1

    def __call__(self, b, cycle):
        low = int(b.driven(0) and not b.pin(0))
        if low and not self.prev:
            self.start = cycle
        if self.prev and not low:
            self.bits.append(int(cycle - self.start < 2 * US))
            first = int("".join(map(str, self.bits[:8])), 2)
            if len(self.bits) >= 8 and len(self.bits) == 8 * LENGTH.get(first, 1) + 1:
                v = int("".join(map(str, self.bits[:-1])), 2)
                cmd = v.to_bytes(len(self.bits) // 8, "big")
                self.frames.append(cmd)
                self.bits = []
                if cmd in self.replies:
                    self.answer(cycle + self.delay * US, self.replies[cmd])
        self.prev = low
        self.lows = [r for r in self.lows if r[1] > cycle]
        self.bus = int(not low and not any(s <= cycle < e for s, e in self.lows))
        b.set_in(0, self.bus)

    def answer(self, t, data):
        def low(us):
            nonlocal t
            self.lows.append((round(t), round(t + us * self.scale * US)))
            t += BIT * self.scale * US
        for byte in data:
            for i in range(7, -1, -1):
                low(ONE_LOW if byte >> i & 1 else ZERO_LOW)
        if self.stop:
            low(CTL_STOP_LOW)


def run(frames, ctrl, nrx, src=None):
    """frames: [(command bytes, number of reply bytes)]. Returns (bench, received words)."""
    b = Bench()
    b.devices.append(ctrl)
    b.add_net("dq", lambda b: ctrl.bus)
    b.add_net("console", lambda b: 1 - int(b.driven(0) and not b.pin(0)))
    b.add_net("driven_high", lambda b: int(b.driven(0) and b.pin(0)))
    b.load(0, assemble(src) if src else build("joybus_host.pasm"), tx_ring=(0, 32), rx_ring=(32, 32))
    b.host.start(1)
    words = []
    for cmd, n in frames:
        words += [len(cmd)] + [c << 24 for c in cmd] + [n]
    b.host.tx_push(0, words)
    b.run(US * (300 + sum(60 + 32 * len(cmd) + 36 * n + 220 for cmd, n in frames)))
    got = b.drain_rx(0, nrx)
    assert not b.chip.wr_err
    assert all(v == 0 for _, v in b.rec.changes["driven_high"]), "the chip drove the line high"
    return b, got


def console_errors(b, frames):
    """Compare every low pulse of the console with the times required for ``frames``. Empty list = correct."""
    ch = b.rec.changes["console"]
    runs = [(c0 / US, c1 / US) for (c0, v0), (c1, _) in zip(ch, ch[1:]) if v0 == 0]
    out, k = [], 0
    for cmd, _ in frames:
        want = [ONE_LOW if c >> i & 1 else ZERO_LOW for c in cmd for i in range(7, -1, -1)] + [CON_STOP_LOW]
        part, k = runs[k:k + len(want)], k + len(want)
        if len(part) != len(want):
            return out + ["pulse missing"]
        for i, ((s, e), w) in enumerate(zip(part, want)):
            name = "stop bit" if i == len(want) - 1 else f"bit {i}"
            if abs(e - s - w) > TOL:
                out.append(f"{name}: low {e - s:.2f} us, not {w}")
            if i and abs(s - part[i - 1][0] - BIT) > TOL:
                out.append(f"{name}: starts {s - part[i - 1][0]:.2f} us after the bit before")
    return out + ["extra pulse"] * (len(runs) - k)


POLL, REPORT = b"\x40\x03\x01", bytes.fromhex("0180807f7e81001f")


def test_gamecube_poll_of_three_bytes():
    ctrl = Controller({POLL: REPORT})
    frames = [(POLL, 8)] * 2
    b, got = run(frames, ctrl, 16)
    assert got == list(REPORT) * 2
    assert ctrl.frames == [POLL] * 2
    assert console_errors(b, frames) == []


def test_n64_info_and_state():
    ctrl = Controller({b"\x00": b"\x05\x00\x02", b"\x01": b"\xa5\x3c\x7f\x81"})
    frames = [(b"\x00", 3), (b"\x01", 4), (b"\x00", 3)]
    b, got = run(frames, ctrl, 10)
    assert got == [5, 0, 2, 0xA5, 0x3C, 0x7F, 0x81, 5, 0, 2]
    assert console_errors(b, frames) == []


@pytest.mark.parametrize("scale,delay", [(0.8, 2.0), (1.0, 62.5), (1.25, 5.0)])
def test_controller_bit_rate_and_delay(scale, delay):
    ctrl = Controller({b"\x01": b"\xa5\x00\xff\x5a"}, delay_us=delay, scale=scale)
    _, got = run([(b"\x01", 4)] * 2, ctrl, 8)
    assert got == [0xA5, 0, 0xFF, 0x5A] * 2


def test_no_controller_then_normal_frame():
    ctrl = Controller({b"\x01": b"\x0f\xf0\x33\xcc"})
    frames = [(b"\xa5", 1), (b"\x01", 4)]
    b, got = run(frames, ctrl, 5)
    assert got == [NO_EDGE, 0x0F, 0xF0, 0x33, 0xCC]
    assert console_errors(b, frames) == []


def test_short_reply_keeps_the_bytes_received():
    # The controller's stop bit is taken as the first bit of the missing byte.
    _, got = run([(b"\x01", 4)], Controller({b"\x01": b"\x11\x22"}), 3)
    assert got == [0x11, 0x22, NO_EDGE]


def test_missing_stop_bit_is_reported():
    _, got = run([(b"\x01", 1)], Controller({b"\x01": b"\x11"}, stop=False), 2)
    assert got == [0x11, NO_EDGE]


def test_reply_after_the_listening_time_is_refused():
    _, got = run([(b"\x01", 4)], Controller({b"\x01": b"\x01\x02\x03\x04"}, delay_us=260.0), 1)
    assert got == [NO_EDGE]


FAULTS = {
    "zero 11 % short": ("out pindirs, 1 [11] ", "out pindirs, 1 [9] "),
    "one 17 % short": ("set pindirs, 1 [5]              ; ticks", "set pindirs, 1 [4]              ; ticks"),
    "bit 4 % long": ("jmp tx_bit [3]", "jmp tx_bit [4]"),
    "gap between bytes": ("    set y, 7\ntx_bit:", "    set y, 7 [1]\ntx_bit:"),
    "stop bit 2 us": ("set pindirs, 1 [5]              ; stop", "set pindirs, 1 [11]              ; stop"),
    "seven bits": ("    set y, 7\ntx_bit:", "    set y, 6\ntx_bit:"),
    "LSB first": ("out_shift_right=0", "out_shift_right=1"),
    "inverted": ("mov osr, ~osr", "mov osr, osr"),
}


@pytest.mark.parametrize("name", FAULTS)
def test_transmit_faults_are_seen(name):
    old, new = FAULTS[name]
    src = fw_source("joybus_host.pasm")
    assert src.count(old) == 1
    b, _ = run([(POLL, 1)], Controller({POLL: b"\xa5"}), 0, src=src.replace(old, new))
    assert console_errors(b, [(POLL, 1)])
