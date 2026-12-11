#!/usr/bin/env python3
"""Generate docs/writeup/img/architecture.svg (hand-written SVG, no dependencies).

    python docs/writeup/build_diagram.py

The diagram is drawn from the README architecture section: host SPI, N engines each
with a private IMEM macro, a shared DMEM on a TDM schedule, a pin merge, and the
Tiny Tapeout pins. Change the ENGINES constant to redraw for another engine count.
"""
from pathlib import Path
from xml.sax.saxutils import escape

ENGINES = 2
OUT = Path(__file__).resolve().parent / "img" / "architecture.svg"

W = 980
EW, EH = 300, 210           # engine box
GAP = 70
H = 120 + EH + 260
els: list[str] = []


def rect(x, y, w, h, fill="#ffffff", stroke="#1d2023", rx=8, dash=None, sw=1.5):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    els.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')


def text(x, y, s, size=13, weight="normal", anchor="middle", fill="#1d2023"):
    els.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" fill="{fill}">{escape(s)}</text>')


def arrow(x1, y1, x2, y2, label=None, both=False, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    ms = ' marker-start="url(#a)"' if both else ""
    els.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#0b6e69" stroke-width="1.8"{d} marker-end="url(#a)"{ms}/>')
    if label:
        text((x1 + x2) / 2, (y1 + y2) / 2 - 5, label, 11, fill="#0b6e69")


# host and SPI
rect(30, 20, 150, 50, "#eef2f4")
text(105, 50, "Host MCU (SPI mode 0)", 13)
rect(230, 20, W - 260, 50, "#e8f3f1")
text(230 + (W - 260) / 2, 42, "SPI target + register map", 13, "bold")
text(230 + (W - 260) / 2, 60, "IMEM load, config, start mask, FIFOs", 11)
arrow(180, 45, 230, 45)

# engines
total = ENGINES * EW + (ENGINES - 1) * GAP
x0 = (W - total) / 2
ey = 120
for i in range(ENGINES):
    x = x0 + i * (EW + GAP)
    rect(x, ey, EW, EH, "#fbfbf9")
    text(x + EW / 2, ey + 22, f"Engine {i}", 14, "bold")
    rect(x + 15, ey + 36, EW - 30, 36, "#fff4dc")
    text(x + EW / 2, ey + 59, "IMEM 256x32 SRAM macro (private)", 12)
    rect(x + 15, ey + 82, EW - 30, 46, "#e8f3f1")
    text(x + EW / 2, ey + 102, "fetch, ALU, X Y ISR OSR TMR", 12)
    text(x + EW / 2, ey + 119, "17 opcodes, 1 tick + delay", 11)
    rect(x + 15, ey + 138, EW - 30, 58, "#e3ecf9")
    text(x + EW / 2, ey + 157, "line coder TX/RX (NRZ NRZI Manchester stuff)", 11)
    text(x + EW / 2, ey + 173, "CRC banks A/B, any polynomial", 11)
    text(x + EW / 2, ey + 189, "edge-resync fractional divider", 11)
    arrow(x + EW / 2, 70, x + EW / 2, ey, both=True)

# DMEM and IRQ flags
dx = x0 + total + 20
my = ey + EH + 30
rect(x0, my, total, 46, "#f2ecf8")
text(x0 + total / 2, my + 20, f"Shared DMEM 512x32 SRAM macro: TDM slot = cycle mod (N+1) (N = {ENGINES})", 13, "bold")
text(x0 + total / 2, my + 37, "per-engine TX/RX rings, engine-to-engine chaining (rx_dest), host slot", 11)
for i in range(ENGINES):
    x = x0 + i * (EW + GAP) + EW / 2
    arrow(x, ey + EH, x, my, both=True)
if ENGINES > 1:
    arrow(x0 + EW + 10, ey + 100, x0 + EW + GAP - 10, ey + 100, "IRQ", both=True, dash="5 4")

# pin merge and pins
py = my + 46 + 34
rect(x0, py, total, 40, "#eef2f4")
text(x0 + total / 2, py + 25, "2-flop input sync in, pin merge out (lowest engine with OE wins), 16 logical pins", 12)
arrow(W / 2 - 150, my + 46, W / 2 - 150, py)
rect(x0, py + 54, total, 34, "#ffffff", dash="6 4")
text(x0 + total / 2, py + 76, "Tiny Tapeout pins: P0-P7 bidirectional (uio), P8-P12 in (ui_in), P13-P15 out (uo_out), SPI, IRQ_OUT", 12)
arrow(W / 2 - 150, py + 40, W / 2 - 150, py + 54, both=True)
text(W - 20, H - 8, "Tiny Tapeout IHP SG13 CMOS5L, 8x4 tiles, 60 MHz. Diagram of the design in the README; numbers in the text.", 10, anchor="end", fill="#5d6670")

svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
       'font-family="system-ui, Segoe UI, Roboto, sans-serif">'
       '<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
       '<path d="M0 0L10 5L0 10z" fill="#0b6e69"/></marker></defs>'
       f'<rect width="{W}" height="{H}" fill="#ffffff"/>' + "".join(els) + "</svg>\n")
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(svg, encoding="utf-8", newline="\n")
print(f"wrote {OUT} ({ENGINES} engines)")
