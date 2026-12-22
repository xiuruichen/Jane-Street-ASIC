"""BiSS-C sensor-data reader firmware (``biss_c.pasm``) against a BiSS-C encoder model written from the frame description.
Real 60 MHz clock.

Oracle (self-oracle, not an independent implementation): ``BissEncoder`` sees only the MA clock (P0) and drives SL (P8).
Frame order follows the BiSS-C description (TI TIDUE73B section 2.3.1): ACK low after the second rising edge, START
high after the processing-time clocks, 22 data bits after START (CDS, 13 position bits, nE, nW, 6 CRC bits inverted),
then SL low for the encoder timeout. Each data bit is glitched to the wrong level for 0.3 us after its rising edge and
is valid after that. The encoder answers through a line delay (cycles) in both directions. The CRC6 (x^6 + x + 1,
seed 0, over position, nE and nW) is an assumption of this model; the host check below uses the same definition, so
it confirms the wire format and the inversion, not the published coverage. A worked BiSS-C vector was not available.
"""
from collections import deque

import pytest

from fw_helpers import Bench, build, fw_source
from lyrebird.asm import assemble
from lyrebird.trace import F_CLK

US = F_CLK // 1_000_000
POS_BITS = 13
TIMEOUT = 60 * US              # encoder SL-low time after the last bit (less than the 200 us master limit)
SETTLE = 18                    # 0.3 us data settling after the rising edge
FRAME_CYCLES = 400 * US        # budget per frame in the run loop
DATA_BITS = 22                 # CDS + 13 position + nE + nW + 6 CRC
LOW_FIRST = 1 << 22            # START bit position in the 23-bit word


def crc6(value: int, nbits: int) -> int:
    """Bitwise CRC-6, polynomial x^6 + x + 1 (0x43), seed 0, MSB first."""
    crc = 0
    for i in range(nbits - 1, -1, -1):
        top = ((crc >> 5) & 1) ^ ((value >> i) & 1)
        crc = (crc << 1) & 0x3F
        if top:
            crc ^= 0x03            # 0x43 without the x^6 term
    return crc


def frame_word(pos: int, ne: int, nw: int, cds: int = 0) -> int:
    """The 23 bits the firmware must push: START, CDS, position, nE, nW, inverted CRC6."""
    data = (pos << 2) | (ne << 1) | nw
    crc = crc6(data, POS_BITS + 2) ^ 0x3F
    return LOW_FIRST | (cds << 21) | (pos << 8) | (ne << 7) | (nw << 6) | crc


def host_check(word: int) -> bool:
    """Host-side CRC6 check of a received word (the firmware does not check it)."""
    if word >> 23 or not word & LOW_FIRST:
        return False
    pos, ne, nw, crc = (word >> 8) & 0x1FFF, (word >> 7) & 1, (word >> 6) & 1, word & 0x3F
    return crc6((pos << 2) | (ne << 1) | nw, POS_BITS + 2) == crc ^ 0x3F


class BissEncoder:
    """Encoder answering MA frames. ``frames`` holds one 23-bit word per frame it should answer. ``start_delay``
    is the number of extra clocks before START (processing-time request). ``line_delay`` is the one-way cycle delay
    of the line in each direction. ``ack=False`` gives a silent encoder."""

    def __init__(self, frames, start_delay=0, line_delay=0, ack=True):
        self.frames = list(frames)
        self.delay_k = start_delay
        self.d = line_delay
        self.ack = ack
        self.line = deque([1] * (line_delay + 1))
        self.clk_prev = 1
        self.out: deque = deque()           # (due cycle, level) queue towards the master
        self.level = 1
        self.state = "idle"
        self.rises = 0
        self.bit = 0
        self.k = 0                          # index of the next frame to answer
        self.idle_at = 0
        self.armed = False
        self.frame_rises: list[int] = []

    def _push(self, cycle: int, lvl: int, extra: int) -> None:
        self.out.append((cycle + self.d + extra, lvl))

    def __call__(self, b: Bench, cycle: int) -> None:
        clk = b.pin(0) if b.driven(0) else 1
        self.line.append(clk)
        seen = self.line.popleft()
        while self.out and self.out[0][0] <= cycle:
            _, self.level = self.out.popleft()
        if self.state == "busy" and cycle >= self.idle_at:
            self.state = "idle"
        if seen != self.clk_prev:
            self.clk_prev = seen
            if seen == 1:
                self.armed = True           # the reset level before the first MA rise is not a frame start
            if self.armed and self.state == "idle" and seen == 0 and self.k < len(self.frames):
                self.state, self.rises = "wait", 0
            elif self.state in ("wait", "data") and seen == 1:
                self.rises += 1
                if self.state == "wait" and self.rises == 2:
                    if self.ack:
                        self._push(cycle, 0, SETTLE)
                    else:
                        self.state = "idle"
                elif self.state == "wait" and self.rises == 3 + self.delay_k:
                    self._push(cycle, 1, SETTLE)
                    self.state, self.bit = "data", 0
                elif self.state == "data":
                    word = self.frames[self.k]
                    want = (word >> (DATA_BITS - 1 - self.bit)) & 1 if self.bit < DATA_BITS else 0
                    if self.bit < DATA_BITS:
                        self.out.append((cycle + self.d + 1, 1 - want))      # wrong until the data settles
                        self.out.append((cycle + self.d + SETTLE, want))
                        self.bit += 1
                    if self.bit == DATA_BITS:
                        self._finish(cycle)
        b.set_in(8, self.level)

    def _finish(self, cycle: int) -> None:
        """Last bit is valid: release SL after the master has sampled it (2 us), hold low for the timeout."""
        self.frame_rises.append(self.rises)
        self.k += 1
        self._push(cycle, 0, 3 * US)
        self._push(cycle, 1, 3 * US + TIMEOUT)
        self.idle_at = cycle + self.d + 3 * US + TIMEOUT
        self.state = "busy"


def run(frames, start_delay=0, line_delay=0, source=None, ack=True, reads=None):
    prog = build("biss_c.pasm") if source is None else assemble(source)
    enc = BissEncoder(frames, start_delay, line_delay, ack)
    b = Bench(n=1)
    b.devices.append(enc)
    b.add_net("ma", lambda b: b.pin(0))
    b.load(0, prog, tx_ring=(0, 32), rx_ring=(32, 32))
    n = len(frames) if reads is None else reads
    b.host.tx_push(0, [1] * n)
    b.host.start(1)
    b.run(n * FRAME_CYCLES)
    return b, enc


# (pos, nE, nW, CDS): boundary positions, error and warning bits, and a control-bit frame
FRAMES = [(0x0AAA, 0, 0, 0), (0x1555, 1, 0, 0), (0x1FFF, 0, 1, 0), (0x0000, 0, 0, 1), (0x0001, 1, 1, 0), (0x1000, 0, 0, 0)]
WORDS = [frame_word(*f) for f in FRAMES]


def test_frame_words_pass_the_host_crc_check():
    # the test's own word builder and checker agree; both use the same CRC6 definition
    for f in FRAMES:
        assert host_check(frame_word(*f))
    assert not host_check(frame_word(0x0AAA, 0, 0) ^ 1)        # flipped CRC bit is caught


@pytest.mark.parametrize("start_delay", [0, 3])
@pytest.mark.parametrize("line_delay", [0, 30])
def test_frames_come_back_with_the_expected_bits(start_delay, line_delay):
    b, enc = run(WORDS, start_delay, line_delay)
    got = b.drain_rx(0, len(WORDS), limit=400_000)
    assert got == WORDS
    assert all(host_check(w) for w in got)
    # rising edges per frame: 2 ACK clocks, start_delay clocks, START, 22 data bits
    assert enc.frame_rises == [25 + start_delay] * len(WORDS)


def test_silent_encoder_gives_the_timeout_marker():
    b, enc = run(WORDS[:1], ack=False, reads=1)
    assert b.drain_rx(0, 1, limit=100_000) == [0xFFFFFFFF]


def test_encoder_timeout_is_waited_for_between_frames():
    b, enc = run(WORDS[:3], 0, 0)
    got = b.drain_rx(0, 3, limit=400_000)
    assert got == WORDS[:3]
    # each frame was answered only after the previous timeout ended
    assert enc.k == 3


FAULTS = {
    "bit sampled before the rising edge": (
        "    set pins, 0 [1]\n    set pins, 1 [1]\n    in pins, 1",
        "    set pins, 0 [1]\n    in pins, 1\n    set pins, 1 [1]"),
    "START not waited for": ("    jmp x-- started                 ; SL high: START bit",
                             "    jmp started"),
    "timeout too short": ("    setr tmr, 200", "    setr tmr, 30"),
    "one data bit too few": ("    set y, 21                       ; 22 more bits", "    set y, 20                       ; 22 more bits"),
    "ACK ignored": ("    jmp !x acked                    ; SL low = ACK\n    jmp noframe", "    jmp acked"),
}


def scenario(source):
    b, enc = run(WORDS, 3, 30, source=source)
    got = b.drain_rx(0, len(WORDS), limit=400_000)
    return got == WORDS


def scenario_silent(source):
    b, _ = run(WORDS[:1], ack=False, reads=1, source=source)
    return b.drain_rx(0, 1, limit=100_000) == [0xFFFFFFFF]


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(fw_source("biss_c.pasm"))
    assert scenario_silent(fw_source("biss_c.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("biss_c.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario(bad) and scenario_silent(bad)
    except Exception:
        ok = False
    assert not ok, name
