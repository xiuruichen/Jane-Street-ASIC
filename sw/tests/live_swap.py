"""Live reload of engine 1 while engine 0 plays 48 kHz I2S. Used by test_fw_live_swap.py and by the website's demo."""
import math

from fw_helpers import Bench, build
from lyrebird.asm import assemble
from lyrebird.crc import CrcConfig
from lyrebird.refdec import level

AUDIO = ("bclk", "ws", "sd")
FRAME = 1250                                  # clks per stereo sample at 48 kHz
RING = 256                                    # half of DMEM for each engine

SCRUB = """
.side_set 4
.config {
    side_base=8                     ; P8-P11 have no output driver
    out_base=0 out_count=16
}
    cfg coder_tx 0
    cfg line_force 0
    cfg coder_tx mode=nrz en        ; the line driver holds its last level: force it to 0
    cfg line_force en
    nop [7]
    cfg coder_tx 0
    cfg line_force 0
    cfg coder_rx 0
    cfg resync 0
    cfg crc_ctl 0
    crc disable
    crc reset
    setr tmr, 0
    setr matchv, 0
    setr matchm, 0
    mov pins, null
    mov pindirs, null
    mov x, null
    mov y, null
    mov isr, null
    mov osr, null
    out null, 32                    ; an empty OSR
done:
    jmp done
"""


def flexray_prog():
    prog = build("flexray_tx.pasm", BAUD=10_000_000)
    prog.config.crc_a = CrcConfig(24, 0x5D6DCB, 0xFEDCBA, False, False, 0, 0)     # frame CRC of channel A
    return prog


# name: program, clks to play the words of test_fw_live_swap.py
PROGRAMS = {
    "flexray": (flexray_prog, 6_000),
    "ethernet": (lambda: build("ethernet_tx.pasm"), 8_000),
    "ws2812": (lambda: build("ws2812_tx.pasm"), 33_000),
    "dmx512": (lambda: build("dmx512_tx.pasm"), 35_000),
    "usbpd": (lambda: build("usbpd_bmc_tx.pasm"), 170_000),
}


def samples(n):
    """Sample n of a stereo test tone, 480 Hz left and 720 Hz right: two 16-bit words."""
    return tuple(round(30_000 * math.sin(2 * math.pi * f * n / 48_000)) & 0xFFFF for f in (480, 720))


class Player:
    """Keeps the audio queue of engine 0 filled from elapsed time alone; it never reads the chip."""

    def __init__(self, b, depth=RING - 8):
        self.b, self.depth, self.sent = b, depth, 0

    def refill(self, t0=None):
        played = 0 if t0 is None else (self.b.host.cycle - t0) // FRAME
        want = played + self.depth - self.sent
        if want > 0:
            new = [samples(i) for i in range(self.sent, self.sent + want)]
            self.b.host.tx_push(0, [left << 16 | right for left, right in new])
            self.sent += want


def start_audio(depth=RING - 8):
    b = Bench()
    for i, name in enumerate(AUDIO):
        b.add_net(name, lambda b, i=i: b.pin(i))
    b.add_net("p", lambda b: b.pin(13))                                # the pins of engine 1
    b.add_net("n", lambda b: b.pin(14))
    b.load(0, build("i2s_tx.pasm"), tx_ring=(0, RING))
    audio = Player(b, depth)
    audio.refill()
    b.host.start(1)
    return b, audio, b.host.cycle


def reload(b, prog, **rings):
    """Give engine 1 a new program while engine 0 runs on."""
    b.host.halt(2)
    b.load(1, assemble(SCRUB))
    b.host.restart(2)
    b.host.start(2)
    b.run(100)
    b.host.halt(2)
    b.load(1, prog, **rings)
    b.host.restart(2)                                                  # pc 0, empty queues


def swap_in(b, audio, t0, name, words):
    """Reload engine 1, start it and let it play. Returns the clks of the halt, the start and the end."""
    prog, clks = PROGRAMS[name]
    halt = b.host.cycle
    reload(b, prog(), tx_ring=(RING, RING))
    begin = b.host.cycle
    audio.refill(t0)
    b.host.tx_push(1, words)
    b.host.start(2)
    b.run(clks)
    end = b.host.cycle
    audio.refill(t0)
    return halt, begin, end


def edges(b, t0, end):
    """Audio edges from the start of engine 0 on, as clks after the start."""
    return {n: [(c - t0, v) for c, v in b.rec.changes[n] if t0 <= c < t0 + end] for n in AUDIO}


def solo(clks):
    b, audio, t0 = start_audio()
    while b.host.cycle - t0 < clks:
        b.run(min(100_000, t0 + clks - b.host.cycle))
        audio.refill(t0)
    return edges(b, t0, clks)


def recording(ch, t0):
    """The level at t0, then the distance from each edge to the next. It repeats, so it compresses well."""
    t = [t0] + [c for c, _ in ch if c > t0]
    return [level(ch, t0)] + [b - a for a, b in zip(t, t[1:])]
