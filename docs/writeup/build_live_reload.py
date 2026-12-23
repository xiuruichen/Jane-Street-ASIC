#!/usr/bin/env python3
"""Draw docs/writeup/img/live-reload.svg from the recorded pins in site/live_reload.json (no dependencies).

    python docs/writeup/build_live_reload.py

The sound is decoded here from the recorded I2S pins, not taken from the samples that the host sent. The recording is
written by site/record_live_reload.py and checked by sw/tests/test_fw_live_swap.py."""
import base64
import json
import zlib
from itertools import accumulate
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / "img" / "live-reload.svg"
CLK_MS = 60_000
INK, MUTED, GRID, AUDIO, WIRE, IDLE = "#191919", "#666666", "#e4e4e4", "#257de0", "#b8450a", "#ececec"
# protocol: label, clks shown in the detail box, what was read back from the pins
SHOWN = {
    "flexray": ("FlexRay, 10 Mbit/s", 480, "sigrok: both CRCs correct"),
    "ethernet": ("10BASE-T Ethernet", 240, "own reader: frame and CRC-32"),
    "ws2812": ("WS2812 pixels", 2_400, "sigrok: all 8 pixels"),
    "dmx512": ("DMX512 lighting", 14_000, "sigrok: all 7 slots"),
    "usbpd": ("USB Power Delivery", 7_200, "sigrok: message and CRC"),
}

data = json.loads((ROOT / "site/live_reload.json").read_text())
nets = json.loads(zlib.decompress(base64.b64decode(data["nets"])))
END = data["end"]


def changes(name):
    first, *gaps = nets[name]
    return [(0, first)] + [(t, first ^ (i & 1)) for i, t in enumerate(accumulate(gaps), 1)]


def sound():
    """(clk, left, right) of every stereo sample, read from the three pins."""
    sd, ws = changes("sd"), changes("ws")
    i = j = 0
    words, bits, side = [], [], None
    for t, v in changes("bclk")[1:]:
        if not v:
            continue
        while i + 1 < len(sd) and sd[i + 1][0] <= t:
            i += 1
        while j + 1 < len(ws) and ws[j + 1][0] <= t:
            j += 1
        bits.append(sd[i][1])                       # the bit after a word-select change still belongs to the old word
        if side is not None and ws[j][1] != side:
            words.append((t, side, bits))
            bits = []
        side = ws[j][1]
    out, left = [], None
    for t, side, bits in words[1:]:
        v = int("".join(map(str, bits[:16])), 2)
        v -= (v & 0x8000) << 1
        if side == 0:
            left = v
        elif left is not None:
            out.append((t, left, v))
    return out


W, X0, X1 = 980, 24, 956
els = []


def text(x, y, s, size=13, weight="normal", anchor="start", fill=INK):
    els.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" fill="{fill}">{escape(s)}</text>')


def path(d, stroke, width=1.5, extra=""):
    els.append(f'<path d="{d}" fill="none" stroke="{stroke}" stroke-width="{width}" stroke-linejoin="round"{extra}/>')


def rect(x, y, w, h, fill, stroke="none", rx=3):
    els.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" stroke="{stroke}"/>')


def px(t):
    return X0 + (X1 - X0) * t / END


def digital(ch, a, b, x, w, hi, lo):
    level = [v for t, v in ch if t <= a][-1]
    d = [f"M{x:.1f} {hi if level else lo}"]
    for t, v in ch:
        if a < t < b:
            d.append(f"H{x + w * (t - a) / (b - a):.2f}V{hi if v else lo}")
    return "".join(d) + f"H{x + w:.1f}"


pcm = sound()
# engine 0
text(X0, 22, "Engine 0 plays 48 kHz stereo sound on P0 to P2 and is never stopped", 15, "bold")
for k, (name, mid) in enumerate((("left", 74), ("right", 148)), 1):
    path(f"M{X0} {mid}H{X1}", GRID, 1)
    path("M" + "L".join(f"{px(s[0]):.1f} {mid - s[k] / 32768 * 26:.1f}" for s in pcm), AUDIO, 2)
    text(X0, mid - 30, f"{name} channel, decoded from the pins" if k == 1 else name + " channel", 11, fill=MUTED)

# engine 1
text(X0, 208, "Meanwhile engine 1 is reloaded five times and sends five protocols on P13 and P14", 15, "bold")
p14 = changes("n")
top, h = 222, 40
for s in data["swaps"]:
    halt, begin, end = s["span"]
    rect(px(halt) + 1, top, px(begin) - px(halt) - 2, h, IDLE)
    text((px(halt) + px(begin)) / 2, top + 25, "reload", 12, anchor="middle", fill=MUTED)
    rect(px(begin), top, max(3, px(end) - px(begin)), h, WIRE)
# axis
ay = 354
box_w, gap = 176, 13
for i, s in enumerate(data["swaps"]):
    halt, begin, end = s["span"]
    label, window, read = SHOWN[s["name"]]
    x = X0 + i * (box_w + gap)
    cx = (px(begin) + px(end)) / 2
    path(f"M{cx:.1f} {top + h}V{top + h + 14}L{x + box_w / 2:.1f} {ay - 34}V{ay - 22}", WIRE, 1)
    first = next(t for t, _ in p14 if t > begin + 60)
    if s["name"] == "ethernet":
        first += 330                                # most of the preamble, which only alternates
    a = first - window * 0.06
    text(x, ay, label, 13, "bold")
    path(digital(p14, a, a + window, x, box_w, ay + 18, ay + 52), WIRE, 1.4)
    text(x, ay + 72, f"{window / 60:.0f} µs of P14", 11, fill=MUTED)
    text(x, ay + 88, read, 11, fill=MUTED)
ty = top + h
for ms in range(0, 11, 2):
    if ms * CLK_MS <= END * 0.95:
        path(f"M{px(ms * CLK_MS):.1f} {ty}v5", MUTED, 1)
        text(px(ms * CLK_MS) + 3, ty + 14, f"{ms} ms" if ms else "0", 11, fill=MUTED)
text(X0, ay + 118, "Reload: halt, clean up, load the new program over SPI, start. In the white gaps the host refills the sound queue. "
     "Every edge of P0 to P2 falls on the", 12)
text(X0, ay + 134, "same 60 MHz clock as in a run where engine 1 is never touched.", 12)
H = ay + 146
svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
       'font-family="system-ui, Segoe UI, Roboto, sans-serif" role="img" aria-label="Two sine waves run on unbroken '
       'while the other engine is reloaded five times and sends five protocols">'
       f'<rect width="{W}" height="{H}" fill="#ffffff"/>' + "".join(els) + "</svg>\n")
OUT.write_text(svg, encoding="utf-8", newline="\n")
print(f"wrote {OUT}, {len(svg)} bytes, {len(pcm)} stereo samples; spans {[s['span'] for s in data['swaps']]}")
