"""Live reload: one engine keeps streaming audio while the host gives the other engine one new protocol after another.

Engine 0 plays 48 kHz I2S. Engine 1 is halted, reloaded over SPI, configured and started five times: FlexRay, 10BASE-T
Ethernet, WS2812, DMX512 and USB Power Delivery. The host refills the audio queue between those steps.

A restart clears the pc and the queues but keeps registers, line state and pins (docs/isa.md), so each reload first runs
SCRUB, a short program that puts the rest of the engine back to its reset state.

Three things are checked:
  * every protocol that engine 1 plays is read back by its own oracle (sigrok, or the Ethernet frame reader and CRC-32);
  * SCRUB leaves an engine that every kind of state was changed in equal to one that never ran;
  * every edge of the three audio pins falls on the same clock as in a run where engine 1 is never touched.
A run in which the host refills too late must fail the last check, so the comparison can fail."""
import binascii
import copy
import struct
from types import SimpleNamespace

import pytest

from fw_helpers import Bench, build, fw_source
from fw_models import first_change, sigrok_run
from lyrebird.asm import assemble
from lyrebird.firmware import ethernet_tx_words
from lyrebird.trace import have_sigrok, sigrok, write_vcd
from test_fw_ethernet import differential_trace, frame_starts, read_frame, record_tx, udp_frame
from test_fw_flexray import CRC24_A, FRAMES, host_words
from test_fw_serial import dmx_decode, dmx_words
from test_fw_usbpd import SRC_CAP, symbols, words as pd_words
from test_fw_ws2812 import pixels

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
AUDIO = ("bclk", "ws", "sd")
FRAME = 1250                                  # clks per stereo sample at 48 kHz
RING = 256                                    # half of DMEM for each engine
PIXELS = pixels(8, seed=7)
DMX = [0x00, 1, 2, 255, 0x55, 0x7F, 0x80]
UDP = udp_frame(b"loaded while the music plays")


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

# Changes every register, the line port, the CRC, the divider and the pins, and stops with a half-used OSR and ISR.
DIRTY = """
.side_set 2
.config {
    side_base=3
    out_base=0 out_count=16
    div=3.5
}
    set x, 0x1234 side 3
    mov y, ~x side 3
    setr tmr, 40000 side 3
    setr matchv, 0x55AA side 3
    setr matchm, 0x0FF0 side 3
    mov pindirs, ~null side 3
    mov pins, y side 3
    cfg coder_tx mode=nrzi stuff=6 idle en side 3
    cfg coder_rx mode=nrzi stuff=6 en side 3
    cfg crc_ctl bank=b side 3
    crc enable side 3
    cfg resync 1 side 3
    mov osr, ~null side 3
    out line, 7 side 3
    in y, 13 side 3
    cfg line_force en p side 3
    setr div, 9 side 3
done:
    jmp done side 3
"""


def flexray_prog():
    prog = assemble(fw_source("flexray_tx.pasm"), defines={"BAUD": 10_000_000})
    prog.config.crc_a = CRC24_A
    return prog


# name, program, TX words, clks to play them
SWAPS = [
    ("flexray", flexray_prog, lambda: host_words(FRAMES[:1]), 6_000),
    ("ethernet", lambda: build("ethernet_tx.pasm"), lambda: ethernet_tx_words(UDP), 8_000),
    ("ws2812", lambda: build("ws2812_tx.pasm"), lambda: [p << 8 for p in PIXELS], 33_000),
    ("dmx512", lambda: build("dmx512_tx.pasm"), lambda: dmx_words(DMX), 35_000),
    ("usbpd", lambda: build("usbpd_bmc_tx.pasm"), lambda: pd_words(symbols(*SRC_CAP)), 170_000),
]


def samples(n):
    """A stereo test signal with all bits active: (left, right) of sample n."""
    return (n * 0x1357 + 0x2468) & 0xFFFF, (n * 0x7A3D + 0x0F1E) & 0xFFFF


class Player:
    """Keeps the audio queue of engine 0 filled from elapsed time alone; it never reads the chip."""

    def __init__(self, b, level=RING - 8):
        self.b, self.level, self.sent = b, level, 0

    def refill(self, t0=None):
        played = 0 if t0 is None else (self.b.host.cycle - t0) // FRAME
        want = played + self.level - self.sent
        if want > 0:
            new = [samples(i) for i in range(self.sent, self.sent + want)]
            self.b.host.tx_push(0, [left << 16 | right for left, right in new])
            self.sent += want


def start_audio(level=RING - 8):
    b = Bench()
    for i, name in enumerate(AUDIO):
        b.add_net(name, lambda b, i=i: b.pin(i))
    record_tx(b)                                                       # P13 and P14, the pins of engine 1
    b.load(0, build("i2s_tx.pasm"), tx_ring=(0, RING))
    audio = Player(b, level)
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


def run_swaps(swaps, level=RING - 8):
    b, audio, t0 = start_audio(level)
    spans = {}
    for name, prog, words, clks in swaps:
        reload(b, prog(), tx_ring=(RING, RING))
        begin = b.host.cycle
        audio.refill(t0)
        b.host.tx_push(1, words())
        b.host.start(2)
        b.run(clks)
        spans[name] = begin, b.host.cycle
        audio.refill(t0)
    return b, audio, t0, spans


def edges(b, t0, end):
    """Audio edges from the start of engine 0 on, as clks after the start."""
    return {n: [(c - t0, v) for c, v in b.rec.changes[n] if t0 <= c < t0 + end] for n in AUDIO}


def solo(clks):
    b, audio, t0 = start_audio()
    while b.host.cycle - t0 < clks:
        b.run(min(100_000, t0 + clks - b.host.cycle))
        audio.refill(t0)
    return edges(b, t0, clks)


def segment(b, span):
    """The recorded pins of one swap only, with P14 also under the net names the decoders use."""
    begin, end = span
    rec = copy.copy(b.rec)
    rec.changes = {n: [(begin, b.rec.level_at(n, begin))] + [(c, v) for c, v in ch if begin < c < end]
                   for n, ch in b.rec.changes.items()}
    rec.changes["tx"] = rec.changes["n"]
    rec.end = end
    return SimpleNamespace(rec=rec)


@pytest.fixture(scope="module")
def swapped():
    return run_swaps(SWAPS)


def test_audio_edges_equal_a_run_without_swaps(swapped):
    b, audio, t0, _ = swapped
    assert not b.chip.wr_err
    clks = b.host.cycle - t0
    assert clks > 200 * FRAME                                          # more than 4 ms of sound across five swaps
    got, exp = edges(b, t0, clks), solo(clks)
    assert len(exp["bclk"]) > 60 * (clks // FRAME)
    assert got == exp


@needs_sigrok
def test_audio_samples_sigrok(swapped, tmp_path):
    b, audio, t0, _ = swapped
    out = sigrok_run(tmp_path, b, AUDIO, "i2s:sck=bclk:ws=ws:sd=sd", "i2s=left:i2s=right",
                     start=first_change(b.rec, "bclk", 1) - 200, real=True)
    got = [int(t.split(": ")[1], 16) for _, t in out]
    assert len(got) >= 2 * ((b.host.cycle - t0) // FRAME) - 2
    assert got == [x for i in range(len(got) // 2 + 1) for x in samples(i)][:len(got)]


def test_ethernet_frame_after_the_swap(swapped):
    b, *_, spans = swapped
    trace = differential_trace(segment(b, spans["ethernet"]))
    start = frame_starts(trace)[-1]
    padded = UDP.ljust(60, b"\0")
    wire = b"\x55" * 7 + b"\xd5" + padded + struct.pack("<I", binascii.crc32(padded))
    assert read_frame(trace, start, len(wire)) == wire


@needs_sigrok
def test_flexray_after_the_swap(swapped, tmp_path):
    b, *_, spans = swapped
    out = sigrok_run(tmp_path, segment(b, spans["flexray"]), ["tx"], "flexray:channel=tx", "flexray=header-crc:flexray=frame-crc:flexray=data-byte",
                     start=spans["flexray"][0], real=True)
    txt = [t for _, t in out]
    assert [t for t in txt if t.startswith("Header CRC") and t.endswith("(OK)")], txt
    assert [t for t in txt if t.startswith("Frame CRC") and t.endswith("(OK)")], txt
    assert [int(t.split("0x")[1], 16) for t in txt if t.startswith("Data byte")] == list(FRAMES[0][3])


@needs_sigrok
def test_ws2812_after_the_swap(swapped, tmp_path):
    b, *_, spans = swapped
    seg = segment(b, spans["ws2812"])
    vcd = tmp_path / "ws.vcd"
    start = next(c for c, v in seg.rec.changes["tx"][1:] if v == 1) - 600
    write_vcd(vcd, seg.rec, ["tx"], real=True, start=start)
    got = [int(t.strip().lstrip("#"), 16) for _, t in sigrok(vcd, "rgb_led_ws281x:din=tx", "rgb_led_ws281x=rgb")]
    assert got == [((p >> 8 & 255) << 16) | ((p >> 16 & 255) << 8) | (p & 255) for p in PIXELS]


@needs_sigrok
def test_dmx512_after_the_swap(swapped, tmp_path):
    b, *_, spans = swapped
    txt = dmx_decode(tmp_path, segment(b, spans["dmx512"]))
    assert not [t for t in txt if "nvalid" in t or "rror" in t], txt
    assert [int(t.split("/")[0]) for t in txt if "/ 0x" in t] == DMX


@needs_sigrok
def test_usbpd_after_the_swap(swapped, tmp_path):
    b, *_, spans = swapped
    seg = segment(b, spans["usbpd"])
    out = sigrok_run(tmp_path, seg, ["tx"], "usb_power_delivery:cc1=tx",
                     "usb_power_delivery=type:usb_power_delivery=crc:usb_power_delivery=data:usb_power_delivery=warnings",
                     start=next(c for c, v in seg.rec.changes["tx"][1:] if v == 1) - 1000, real=True)
    txt = [t for _, t in out]
    body = SRC_CAP[1]
    assert not [t for t in txt if "CRC!" in t or "Bad CRC" in t], txt
    assert f"CRC:{int.from_bytes(body[-4:], 'little'):08x}" in txt, txt
    assert any("SOURCE CAP" in t for t in txt), txt


def test_a_late_refill_is_seen():
    """Planted fault: a queue of 4 samples runs dry during the first reload."""
    b, audio, t0, _ = run_swaps(SWAPS[:1], level=4)
    clks = b.host.cycle - t0
    assert edges(b, t0, clks) != solo(clks)


def state(b):
    """Engine 1 as the model sees it, without what a new program cannot notice: the free-running input samples, the divider
    phase, and the side-set driver, which stays on with level 0 (docs/host.md)."""
    snap = b.chip.engines[1].snapshot()
    return {k: v for k, v in snap.items() if k not in ("acc", "rs_prev", "prev_in", "side_on", "pins_oe")}


@pytest.mark.parametrize("scrub", [True, False])
def test_scrub_equals_a_fresh_engine(scrub):
    prog = build("uart_tx_line.pasm")
    fresh = Bench()
    fresh.load(1, prog, tx_ring=(RING, RING))
    b = Bench()
    b.load(1, assemble(DIRTY), tx_ring=(RING, RING))
    b.host.start(2)
    b.run(400)
    if scrub:
        reload(b, prog, tx_ring=(RING, RING))
    else:
        b.host.halt(2)
        b.load(1, prog, tx_ring=(RING, RING))
        b.host.restart(2)
    diff = {k: (v, state(fresh)[k]) for k, v in state(b).items() if v != state(fresh)[k]}
    if scrub:
        assert not diff
    else:
        assert len(diff) >= 8, diff                                    # without SCRUB the old program shows through
