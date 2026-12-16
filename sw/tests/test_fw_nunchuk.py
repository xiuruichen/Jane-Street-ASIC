"""Nunchuk poller firmware (``nunchuk_poll.pasm`` + ``i2c_ctrl.pasm``) against a Nunchuk device model and the sigrok
``nunchuk`` decoder. Real 60 MHz clock, 100 kHz bus.

Oracles: ``NunchukTarget`` returns nothing useful until it has seen the 0x40 0x00 initialisation, then serves one
six-byte frame per poll (stick X and Y, accelerometer X, Y, Z high bytes, one byte of buttons and the low bits of the
accelerometer values) starting at the register the last write selected, and logs the bus. The pause between the pointer
write and the read is measured from the SCL and SDA trace (STOP to START). The sigrok ``nunchuk`` decoder stacked on
``i2c`` prints the initialisation and one summary line per frame."""
import pytest

from fw_helpers import Bench, build, fw_source
from fw_models import I2cBus, I2cTarget, first_change, sigrok_run
from polyglot.asm import assemble
from polyglot.trace import F_CLK, have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
US = F_CLK // 1_000_000


def frame(sx, sy, ax, ay, az, z_pressed, c_pressed):
    """Six bytes: ax, ay, az are 10-bit values; the two low bits of each go into byte 5 next to the button bits."""
    b5 = (0 if z_pressed else 1) | (0 if c_pressed else 2) | (ax & 3) << 2 | (ay & 3) << 4 | (az & 3) << 6
    return [sx, sy, ax >> 2, ay >> 2, az >> 2, b5]


FRAMES = [frame(126, 129, 512, 510, 700, True, False), frame(0, 255, 0, 1023, 340, False, True),
          frame(128, 128, 600, 601, 602, False, False)]


class NunchukTarget(I2cTarget):
    def __init__(self, frames):
        super().__init__(0x52)
        self.frames = frames
        self.inited = False
        self.polls = 0
        self.proc = 0
        self.wbytes: list[int] = []
        self.idx = 0
        self.cur_frame = [0xFF] * 6

    def _load_tx(self):
        if self.idx == 0:
            self.cur_frame = self.frames[self.polls % len(self.frames)] if self.inited else [0xFF] * 6
            self.polls += 1
        byte = self.cur_frame[self.idx % 6]
        self.idx += 1
        self.log.append(("r", byte))
        self.cur = [(byte >> (7 - i)) & 1 for i in range(8)]
        self._drive(self.cur[0])

    def step(self, scl, sda):
        super().step(scl, sda)
        while self.proc < len(self.log):
            e = self.log[self.proc]
            self.proc += 1
            if e[0] == "start":
                self.wbytes, self.idx = [], 0
            elif e[0] == "w":
                self.wbytes.append(e[1])
                if self.wbytes == [0x40, 0x00]:
                    self.inited = True


def run(words, target, clks, source=None):
    gen = build("nunchuk_poll.pasm") if source is None else assemble(source)
    b = Bench(n=2)
    bus = I2cBus(target)
    b.devices.append(bus)
    b.add_net("scl", lambda b: b.ext_uio & 1)
    b.add_net("sda", lambda b: b.ext_uio >> 1 & 1)
    b.load(0, gen, tx_ring=(0, 16), rx_dest=1)
    b.load(1, build("i2c_ctrl.pasm"), rx_ring=(16, 64))
    b.host.tx_push(0, words)
    b.host.start(0b11)
    b.run(clks)
    assert not bus.errors
    return b


def bus_events(rec):
    """(clk, 'start' | 'stop') from the SCL / SDA trace."""
    ev = []
    for c, v in rec.changes["sda"]:
        scl = rec.level_at("scl", c)
        prev = rec.level_at("sda", c - 1)
        if scl and prev and not v:
            ev.append((c, "start"))
        elif scl and not prev and v:
            ev.append((c, "stop"))
    while ev and ev[0][1] == "stop":                    # the bus settling to idle at power-up
        ev.pop(0)
    return ev


def test_init_then_three_polls_return_the_three_frames():
    t = NunchukTarget(FRAMES)
    b = run([3], t, 1_000_000)
    assert t.log[:5] == [("start",), ("addr", 0x52, 0), ("w", 0x40), ("w", 0x00), ("stop",)]
    reads = [x[1] for x in t.log if x[0] == "r"]
    assert reads == [x for f in FRAMES for x in f]
    rx = b.drain_rx(1, 3 + 3 * 9, limit=200_000)               # init: 3 ACKs; a poll: 2 ACKs, 1 ACK, 6 bytes
    got = [rx[3 + k * 9 + 3:3 + k * 9 + 9] for k in range(3)]
    assert got == FRAMES


def test_every_poll_writes_the_pointer_and_pauses_before_the_read():
    t = NunchukTarget(FRAMES)
    b = run([2], t, 800_000)
    ev = bus_events(b.rec)
    kinds = [k for _, k in ev]
    assert kinds == ["start", "stop"] + ["start", "stop", "start", "stop"] * 2, kinds
    for k in range(2):
        stop_ptr, start_read = ev[2 + 4 * k + 1][0], ev[2 + 4 * k + 2][0]
        assert (start_read - stop_ptr) / US >= 2500, (start_read - stop_ptr) / US
    assert t.log.count(("w", 0x00)) == 3                              # the init's 0x00 plus the two pointer writes


def test_zero_polls_reinitialises_and_does_not_read():
    t = NunchukTarget(FRAMES)
    run([0], t, 300_000)
    assert [x for x in t.log if x[0] == "w"] == [("w", 0x40), ("w", 0x00)] * 2
    assert not [x for x in t.log if x[0] == "r"]


@needs_sigrok
def test_sigrok_nunchuk_decodes_init_and_first_frame(tmp_path):
    """One poll: the sigrok decoder keeps its register counter one too high after the first frame of a session
    (it sets it to 0 and then increments it), so later frames of the same trace are not decoded correctly. The
    device model above checks every frame; the decoder checks the init sequence and the first frame."""
    t = NunchukTarget(FRAMES)
    b = run([1], t, 500_000)
    start = first_change(b.rec, "sda", 0) - 200
    out = sigrok_run(tmp_path, b, ["scl", "sda"], "i2c:scl=scl:sda=sda,nunchuk",
                     "nunchuk=cmd-init:nunchuk=summary", start=start, real=True)
    texts = [x for _, x in out if x.startswith(("Initialize", "Analog stick:"))]
    assert texts == ["Initialize Nunchuk",
                     "Analog stick: 126/129, accelerometer: 512/510/700, Z: pressed, C: not pressed"], texts


FAULTS = {
    "init byte wrong": ("    set x, 0x40\n    wr", "    set x, 0x41\n    wr", None),
    "pause too short": (".define DELAY 3000", ".define DELAY 300", None),
    "last read ACKed": ("    set x, 0x300\n    mov isr, x\n    push block                      ; READ + NACK (the sixth byte)",
                        "    set x, 0x200\n    mov isr, x\n    push block                      ; READ + NACK (the sixth byte)", None),
    "five reads": ("    readack\n    readack\n    readack\n    readack\n    readack\n", "    readack\n    readack\n    readack\n    readack\n", None),
    "read address without the read bit": ("    set x, 0xA5", "    set x, 0xA4", None),
    "one poll too many": ("    sub y, 1                        ; the first poll runs before the loop test\n", "", None),
}


def scenario(source):
    t = NunchukTarget(FRAMES)
    b = run([2], t, 800_000, source=source)
    ev = bus_events(b.rec)
    ok = t.inited
    ok &= [x[1] for x in t.log if x[0] == "r"] == [x for f in FRAMES[:2] for x in f]
    ok &= [k for _, k in ev] == ["start", "stop"] + ["start", "stop", "start", "stop"] * 2
    ok &= all(ev[2 + 4 * k + 2][0] - ev[2 + 4 * k + 1][0] >= 2500 * US for k in range(2))
    return bool(ok)


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(fw_source("nunchuk_poll.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new, _ = FAULTS[name]
    src = fw_source("nunchuk_poll.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario(bad)
    except Exception:
        ok = False
    assert not ok, name
