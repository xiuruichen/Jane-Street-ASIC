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
import base64
import binascii
import copy
import json
import struct
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from fw_helpers import Bench, build
from fw_models import first_change, sigrok_run
from lyrebird.asm import assemble
from lyrebird.firmware import ethernet_tx_words
from live_swap import AUDIO, FRAME, RING, edges, recording, reload, samples, solo, start_audio, swap_in
from lyrebird.trace import have_sigrok, sigrok, write_vcd
from test_fw_ethernet import differential_trace, frame_starts, read_frame, udp_frame
from test_fw_flexray import FRAMES, host_words
from test_fw_serial import dmx_decode, dmx_words
from test_fw_usbpd import SRC_CAP, symbols, words as pd_words
from test_fw_ws2812 import pixels

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
PIXELS = pixels(8, seed=7)
DMX = [0x00, 1, 2, 255, 0x55, 0x7F, 0x80]
UDP = udp_frame(b"loaded while the music plays")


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


# The TX words of each protocol, in the order in which engine 1 plays them.
WORDS = {
    "flexray": lambda: host_words(FRAMES[:1]),
    "ethernet": lambda: ethernet_tx_words(UDP),
    "ws2812": lambda: [p << 8 for p in PIXELS],
    "dmx512": lambda: dmx_words(DMX),
    "usbpd": lambda: pd_words(symbols(*SRC_CAP)),
}


def run_swaps(names, depth=RING - 8):
    b, audio, t0 = start_audio(depth)
    spans = {name: swap_in(b, audio, t0, name, WORDS[name]()) for name in names}
    return b, audio, t0, spans


def segment(b, span):
    """The recorded pins of one swap only, with P14 also under the net names the decoders use."""
    _, begin, end = span
    rec = copy.copy(b.rec)
    rec.changes = {n: [(begin, b.rec.level_at(n, begin))] + [(c, v) for c, v in ch if begin < c < end]
                   for n, ch in b.rec.changes.items()}
    rec.changes["tx"] = rec.changes["n"]
    rec.end = end
    return SimpleNamespace(rec=rec)


@pytest.fixture(scope="module")
def swapped():
    return run_swaps(WORDS)


def test_audio_edges_equal_a_run_without_swaps(swapped):
    b, audio, t0, _ = swapped
    assert not b.chip.wr_err
    clks = b.host.cycle - t0
    assert clks > 200 * FRAME                                          # more than 4 ms of sound across five swaps
    got, exp = edges(b, t0, clks), solo(clks)
    assert len(exp["bclk"]) > 60 * (clks // FRAME)
    assert got == exp


def test_the_website_shows_this_run(swapped):
    """site/live_reload.json (written by site/record_live_reload.py) is the recording of this run."""
    b, _, t0, spans = swapped
    data = json.loads((Path(__file__).resolve().parents[2] / "site" / "live_reload.json").read_text())
    nets = json.loads(zlib.decompress(base64.b64decode(data["nets"])))
    for name, ch in b.rec.changes.items():
        assert nets[name] == recording(ch, t0), name
    assert data["end"] == b.host.cycle - t0
    assert [d["name"] for d in data["swaps"]] == list(spans)
    for d in data["swaps"]:
        assert d["span"] == [c - t0 for c in spans[d["name"]]]
        assert d["words"] == WORDS[d["name"]]()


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
                     start=spans["flexray"][1], real=True)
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
    b, audio, t0, _ = run_swaps(["flexray"], depth=4)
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
