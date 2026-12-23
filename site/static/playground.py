"""Glue between the browser worker and the real Lyrebird model.

Everything that simulates or assembles is the repo's own code: ``lyrebird.asm``,
``lyrebird.chip`` through ``fw_helpers.Bench`` (the same bench the firmware tests
and the README quick start use), ``lyrebird.refdec`` and ``lyrebird.trace``.
This file only adds session state, JSON in and out, and two decoders that the
model package does not have (SPI, and UART frame positions for the waveform).
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import time
import zlib
from pathlib import Path

REPO = os.environ.get("LYREBIRD_REPO", "/repo")
for p in (f"{REPO}/sw", f"{REPO}/sw/tests"):
    if p not in sys.path:
        sys.path.insert(0, p)

import fw_helpers                                    # noqa: E402  (repo file, unmodified)
import live_swap                                     # noqa: E402  (repo file, unmodified)
from fw_helpers import Bench, stim_device            # noqa: E402
from lyrebird.asm import AsmError, assemble, disassemble   # noqa: E402
from lyrebird.refdec import level, uart_decode, uart_wave, ws2812_decode, ws2812_pulses  # noqa: E402
from lyrebird.regmap import E_REGS                   # noqa: E402
from lyrebird.trace import F_CLK, write_vcd          # noqa: E402

MAX_CHANGES = 400_000
S: dict = {}      # state of the last run


def expand(src: str) -> str:
    """Expand ``.include "file"`` against sw/firmware (pasm has no include)."""
    return re.sub(r'^\s*\.include\s+"([^"]+)"\s*$',
                  lambda m: (fw_helpers.FW / m.group(1)).read_text(), src, flags=re.M)


def _assemble(src: str, defines: dict):
    return assemble(expand(src), defines={k: int(v) for k, v in (defines or {}).items()} or None)


def assemble_src(src: str, defines_json: str) -> str:
    try:
        prog = _assemble(src, json.loads(defines_json))
    except AsmError as e:
        return json.dumps({"ok": False, "errors": [{"line": e.line, "col": e.col, "msg": e.msg}]})
    return json.dumps({
        "ok": True,
        "words": [f"{w:08x}" for w in prog.words],
        "labels": prog.labels,
        "source_map": prog.source_map,
        "listing": disassemble(prog.words, labels=prog.labels),
        "div": prog.config.div_int + prog.config.div_frac / 256,
    })


# -- simulation -----------------------------------------------------------------
def _net(p: int):
    if p < 8 or p >= 13:
        return lambda b: b.pin(p)
    return lambda b: (b.ext_ui >> (p - 8)) & 1


def sim_start(params_json: str) -> str:
    P = json.loads(params_json)
    S.clear()
    try:
        prog = _assemble(P["src"], P.get("defines"))
    except AsmError as e:
        return json.dumps({"ok": False, "errors": [{"line": e.line, "col": e.col, "msg": e.msg}]})
    e = int(P.get("engine", 0))
    b = Bench(n=2)
    pins = sorted(set(int(x) for x in P["pins"]))
    for p in pins:
        b.add_net(f"P{p}", _net(p))
    tx_ring = tuple(P.get("tx_ring", (0, 256)))
    rx_ring = tuple(P.get("rx_ring", (256, 256)))
    notes = []
    stim = P.get("stim")
    if stim and stim.get("kind") == "uart":
        pin = int(stim["pin"])
        b.set_in(pin, 1)                           # idle high
    b.load(e, prog, tx_ring=tx_ring, rx_ring=rx_ring)
    b.host.start(1 << e)
    t0 = b.host.cycle
    words = [int(w) & 0xFFFFFFFF for w in P.get("tx_words", [])]
    if len(words) > tx_ring[1]:
        notes.append(f"TX data clipped to the ring size ({tx_ring[1]} words)")
        words = words[:tx_ring[1]]
    if words:
        b.host.tx_push(e, words)
    if stim and stim.get("kind") == "uart":
        data = [int(x) for x in stim["bytes"]]
        bit = F_CLK / float(stim["baud"])
        ev, end = uart_wave(data, bit, b.host.cycle + 600)
        b.devices.append(stim_device(ev, int(stim["pin"])))
        S["stim_end"] = end - t0
    S.update(b=b, e=e, t0=t0, wall=time.time(), notes=notes, pins=pins, rx_used=bool(P.get("rx", True)))
    return json.dumps({"ok": True, "words": len(prog.words), "notes": notes, "t0": t0})


def sim_step(n: int) -> int:
    b = S["b"]
    b.run(int(n))
    return b.host.cycle - S["t0"]


def sim_finish() -> str:
    b, e, t0 = S["b"], S["e"], S["t0"]
    end = b.host.cycle - t0
    S["end"] = end
    S["wall"] = time.time() - S["wall"]
    nets, total, clipped = {}, 0, False
    for name in b.rec.names:
        flat = []
        ch = b.rec.changes[name]
        v0 = b.rec.level_at(name, t0)
        flat += [0, v0]
        for c, v in ch:
            if c > t0:
                if total >= MAX_CHANGES:
                    clipped = True
                    break
                flat += [c - t0, v]
                total += 1
        nets[name] = flat
    rx = []
    cnt_reg = 0x100 * (e + 1) + E_REGS["RX_RING_COUNT"]
    try:
        cnt = b.host.read_reg(cnt_reg)
        if cnt:
            rx = b.host.rx_pop(e, min(cnt, 256))
    except Exception as ex:                     # pragma: no cover - reported to the UI
        S["notes"].append(f"RX read failed: {ex}")
    if clipped:
        S["notes"].append(f"waveform truncated at {MAX_CHANGES} edges")
    return json.dumps({
        "end": end, "nets": nets, "rx": rx, "wall": S["wall"],
        "wr_err": bool(getattr(b.chip, "wr_err", False)), "notes": S["notes"],
        "stim_end": S.get("stim_end"),
    })


# -- decoders -------------------------------------------------------------------
def _changes(name: str):
    """Absolute-clk changes of a recorded net; (changes, t0)."""
    b = S["b"]
    if name not in b.rec.changes:
        raise KeyError(f"{name} is not recorded: tick it and run again")
    return b.rec.changes[name], S["t0"]


def _uart_positions(ch, bit, end, data_bits, parity, stop):
    """Frame start clks, mirroring the edge scan in refdec.uart_decode (which
    returns the bytes but not where they are)."""
    first = next((c for c, v in ch if v == 1), end)
    pos, t = [], 0.0
    k = 1 + data_bits + (1 if parity else 0) + stop
    for e in [c for c, v in ch if v == 0 and c > first]:
        if e < t:
            continue
        if level(ch, e + bit / 2) != 0:
            continue
        pos.append(e)
        t = e + bit * (k - .25)
        if t > end:
            break
    return pos, k


def _dec_uart(sp):
    ch, t0 = _changes(f"P{sp['pin']}")
    end = S["b"].host.cycle
    bit = F_CLK / float(sp["baud"])
    db = int(sp.get("data_bits", 8))
    par = sp.get("parity") or None
    stop = int(sp.get("stop", 1))
    res = uart_decode(ch, bit, end, db, par, stop)
    pos, k = _uart_positions(ch, bit, end, db, par, stop)
    ann = []
    if len(pos) == len(res):
        for e, (v, ok) in zip(pos, res):
            ch_ = chr(v) if 32 <= v < 127 else "."
            ann.append({"net": f"P{sp['pin']}", "t0": e - t0, "t1": e + bit * k - t0,
                        "text": f"0x{v:02X} '{ch_}'" + ("" if ok else " ERR"), "err": not ok})
    text = "".join(chr(v) if 32 <= v < 127 else f"\\x{v:02x}" for v, ok in res)
    return ann, f"UART P{sp['pin']} @ {sp['baud']}: {len(res)} frames, {sum(1 for _, ok in res if not ok)} errors, text: {text!r}", text


def _dec_ws2812(sp):
    ch, t0 = _changes(f"P{sp['pin']}")
    pulses = ws2812_pulses(ch, F_CLK, t0)
    frames = ws2812_decode(pulses)
    rises = [c for c, v in ch if v == 1 and c >= t0]
    ann = []
    for k in range(len(pulses) // 24):
        bits = "".join("1" if hi > 600 else "0" for hi, _ in pulses[24 * k:24 * k + 24])
        val = int(bits, 2)
        start = rises[24 * k]
        end = rises[24 * k + 23] + 75
        ann.append({"net": f"P{sp['pin']}", "t0": start - t0, "t1": end - t0,
                    "text": f"GRB {val:06X}", "err": False})
    n = sum(len(f) for f in frames)
    return ann, f"WS2812 P{sp['pin']}: {n} pixels in {len(frames)} frame(s): " + \
        ", ".join(f"{p:06X}" for f in frames for p in f[:8]), ""


def _dec_spi(sp):
    sck, t0 = _changes(f"P{sp['sck']}")
    mosi, _ = _changes(f"P{sp['mosi']}") if sp.get("mosi") is not None else ([], 0)
    miso, _ = _changes(f"P{sp['miso']}") if sp.get("miso") is not None else ([], 0)
    cs, _ = _changes(f"P{sp['cs']}") if sp.get("cs") is not None else ([], 0)
    mode, bits, lsb = int(sp.get("mode", 0)), int(sp.get("bits", 8)), bool(sp.get("lsb"))
    cpol, cpha = mode >> 1, mode & 1
    samp_level = 1 if (cpol ^ cpha) == 0 else 0    # sample on rising edge for modes 0 and 3
    edges = [c for (c, v) in sck if v == samp_level and c > t0]
    # keep only edges with CS low (if a CS pin is given), group by CS assertion
    cur, groups, last_cs = [], [], None
    for c in edges:
        sel = (level(cs, c) == 0) if sp.get("cs") is not None else True
        if sel:
            cur.append(c)
        elif cur:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    ann, outs = [], []
    for g in groups:
        for i in range(0, len(g) - bits + 1, bits):
            blk = g[i:i + bits]
            for lab, ch in (("MOSI", mosi), ("MISO", miso)):
                if not ch:
                    continue
                vals = [level(ch, c) for c in blk]
                v = sum(b << k for k, b in enumerate(vals if lsb else vals[::-1]))
                net = f"P{sp['mosi'] if lab == 'MOSI' else sp['miso']}"
                ann.append({"net": net, "t0": blk[0] - t0 - 30, "t1": blk[-1] - t0 + 30,
                            "text": f"{lab} 0x{v:0{(bits + 3) // 4}X}", "err": False})
                if lab == "MOSI":
                    outs.append(v)
    return ann, f"SPI mode {mode}, {bits} bit: MOSI words " + ", ".join(f"0x{v:X}" for v in outs), ""


def decode(specs_json: str) -> str:
    out, lines, text = [], [], ""
    for sp in json.loads(specs_json):
        try:
            fn = {"uart": _dec_uart, "ws2812": _dec_ws2812, "spi": _dec_spi}[sp["kind"]]
            ann, line, t = fn(sp)
            out += ann
            lines.append(line)
            text += t
        except Exception as ex:
            lines.append(f"{sp.get('kind', '?')} decoder: {ex}")
    return json.dumps({"ann": out, "lines": lines, "text": text})


def make_vcd(names_json: str) -> str:
    b = S["b"]
    names = [n for n in json.loads(names_json) if n in b.rec.changes]
    write_vcd("/tmp/lyrebird.vcd", b.rec, names, start=S["t0"])
    return Path("/tmp/lyrebird.vcd").read_text()


# -- live reload page -------------------------------------------------------------
LIVE: dict = {}


def _edges(gaps):
    """[(clk, level)] from the recording's first level and edge distances."""
    t, v, out = 0, gaps[0], []
    for g in gaps[1:]:
        t, v = t + g, v ^ 1
        out.append((t, v))
    return out


def live_start(depth: int, path: str = f"{REPO}/live_reload.json") -> None:
    data = json.loads(Path(path).read_text())
    nets = json.loads(zlib.decompress(base64.b64decode(data["nets"])))
    b, audio, t0 = live_swap.start_audio(int(depth) or live_swap.RING - 8)
    LIVE.update(b=b, audio=audio, t0=t0, ref={n: _edges(g) for n, g in nets.items()}, ref_end=data["end"],
                spans={s["name"]: s["span"] for s in data["swaps"]})


def _pulses(ch, begin, end):
    """Edges of one swap, counted from the first of them."""
    ch = [(c, v) for c, v in ch if begin < c < end]
    return [(c - ch[0][0], v) for c, v in ch]


def live_reload(name: str, words_json: str, clks: int, progress) -> str:
    """Load one protocol into engine 1 and compare the pins with the recording."""
    b, t0, ref = LIVE["b"], LIVE["t0"], LIVE["ref"]
    first = b.host.cycle

    def report(_, cycle):
        if cycle % 4000 == 0:
            progress(min(1.0, (cycle - first) / clks))
    b.devices[:] = [report]
    span = [c - t0 for c in live_swap.swap_in(b, LIVE["audio"], t0, name, json.loads(words_json))]
    now = b.host.cycle - t0
    ch = {n: [(c - t0, v) for c, v in b.rec.changes[n] if c > t0] for n in ref}
    end = min(now, LIVE["ref_end"])
    compared = moved = 0
    for n in live_swap.AUDIO:
        got, exp = ({e for e in c if e[0] < end} for c in (ch[n], ref[n]))
        compared += len(exp)
        moved += len(exp - got)
    same = all(_pulses(ch[n], *span[1:]) == _pulses(ref[n], *LIVE["spans"][name][1:]) for n in "pn")
    return json.dumps({
        "span": span, "end": now, "compared": compared, "moved": moved, "same": same,
        "pulses": sum(len(_pulses(ch[n], *span[1:])) for n in "pn"),
        "nets": {n: [0, level(b.rec.changes[n], t0)] + [x for e in c for x in e] for n, c in ch.items()}})
