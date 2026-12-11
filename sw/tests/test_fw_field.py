"""P10: HDLC, DShot600, MDIO, SK6812, SPI flash commands."""
import dataclasses

import crcmod
import pytest

from fw_helpers import Bench, build
from fw_models import first_change, sigrok_run
from polyglot.crc import CrcConfig
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")


def run_prog(src, words, clks, nets, fclk=60_000_000, ring=64, mod=None, **defs):
    prog = build(src, **defs)
    if mod:
        prog = dataclasses.replace(prog, config=dataclasses.replace(prog.config, **mod))
    b = Bench()
    for name, fn in nets.items():
        b.add_net(name, fn)
    b.load(0, prog, tx_ring=(0, ring))
    b.host.tx_push(0, words)
    b.host.start(1)
    b.run(clks)
    return b, prog


# ---- HDLC -------------------------------------------------------------------------------
X25 = CrcConfig(16, 0x1021, 0xF7EF, True, True, 0xFFFF, 0x0000)
crc_x25 = crcmod.predefined.mkCrcFun("x-25")
BAUD = 64000


def run_hdlc(frames, gap=1, baud=BAUD):
    words = [w for f in frames for w in [len(f)] + list(f)]
    ticks = sum((len(f) + 2) * 8 * 2 + 60 for f in frames)
    clks = int(ticks * 60_000_000 / baud) + 20000
    return run_prog("hdlc_tx.pasm", words, clks, {"tx": lambda b: b.pin(14)}, mod=dict(crc_a=X25),
                    GAP=gap, BAUD=baud)


def wire_bits(b, baud=BAUD, fclk=60_000_000):
    ch = [(c, v) for c, v in b.rec.changes["tx"]]
    per = fclk / baud
    # sample the line in the middle of each bit time starting at the first falling edge
    up = next(c for c, v in ch if v == 1)
    t0 = next(c for c, v in ch if v == 0 and c > up)
    out, t = [], t0 + per / 2
    lv = b.rec.level_at
    while t < b.rec.end:
        out.append(lv("tx", int(t)))
        t += per
    return out


def hdlc_deframe(bits):
    """Reference receiver: search flags 0111 1110, destuff, return (payload, fcs_ok) per frame."""
    frames, cur, ones, in_frame = [], [], 0, False
    hist = []
    i = 0
    s = "".join(map(str, bits))
    # split on flags
    parts = s.split("01111110")
    for p in parts[1:-1] if len(parts) > 2 else []:
        # destuff
        out, ones, bad = [], 0, False
        for ch in p:
            if ones == 5:
                if ch == "0":
                    ones = 0
                    continue
                bad = True
                break
            out.append(int(ch))
            ones = ones + 1 if ch == "1" else 0
        if bad or not out or len(out) % 8:
            if out:
                frames.append((None, False))
            continue
        by = [sum(out[i + k] << k for k in range(8)) for i in range(0, len(out), 8)]
        if len(by) < 3:
            continue
        data, fcs = bytes(by[:-2]), by[-2] | by[-1] << 8
        frames.append((data, crc_x25(data) == fcs))
    return frames


HFRAMES = [[0x01, 0x02, 0x03], [0xFF, 0xFF, 0x7E, 0x7F, 0x00], [0x7E] * 3 + [0x3F],
           list(range(40)), [0xF8, 0xFF, 0xFF, 0x07]]


def test_hdlc_frames_match_crcmod_and_stuffing():
    b, prog = run_hdlc(HFRAMES)
    got = [f for f in hdlc_deframe(wire_bits(b)) if f[0] is not None]
    assert [d for d, ok in got] == [bytes(f) for f in HFRAMES]
    assert all(ok for d, ok in got)


def test_hdlc_flag_is_exactly_six_ones():
    """Both flags of every frame are 0 111111 0 on the wire (no extra idle ones)."""
    b, prog = run_hdlc([[0x55, 0xAA]])
    s = "".join(map(str, wire_bits(b)))
    assert s.startswith("01111110")
    assert s.count("01111110") >= 2
    assert "1111111" not in s[:s.rindex("01111110")]


# ---- DShot600 ----------------------------------------------------------------------------
DSHOT_CRC = CrcConfig(4, 0x1, 0x0, False, False, 0x0, 0x0)


def dshot_crc(v):
    return (v ^ (v >> 4) ^ (v >> 8)) & 0xF


def run_dshot(values):
    words = list(values)
    return run_prog("dshot600_tx.pasm", words, len(values) * 100 * 150 + 4000,
                    {"sig": lambda b: b.pin(14)}, mod=dict(crc_a=DSHOT_CRC))


def dshot_frames(b, fclk=60_000_000):
    """Self-oracle receiver: classify each high pulse by width against a 75/37.5 percent split."""
    ch = [(c, v) for c, v in b.rec.changes["sig"] if c > 100]
    pulses = []
    for (c0, v0), (c1, v1) in zip(ch, ch[1:]):
        if v0 == 1 and v1 == 0:
            pulses.append((c0, c1 - c0))
    frames, cur = [], []
    for i, (c, w) in enumerate(pulses):
        if cur and c - cur[-1][0] > 150:           # > 1.5 bit periods since the last bit: new frame
            frames.append(cur)
            cur = []
        cur.append((c, w))
    if cur:
        frames.append(cur)
    out = []
    for fr in frames:
        assert len(fr) == 16, len(fr)
        bits = [1 if w > 56 else 0 for c, w in fr]
        out.append((int("".join(map(str, bits)), 2), fr))
    return out


def test_dshot_frames_crc_and_timing():
    vals = [(1046 << 1) | 0, (48 << 1) | 1, 0, (2047 << 1) | 1, (1000 << 1) | 1]
    b, prog = run_dshot(vals)
    got = dshot_frames(b)
    assert [w >> 4 for w, fr in got] == vals
    for (w, fr), v in zip(got, vals):
        assert w & 0xF == dshot_crc(v)
        for (c, wd), (c2, _) in zip(fr, fr[1:]):
            assert c2 - c == 100                   # 1.667 us at 60 MHz
        for (c, wd) in fr:
            assert wd in (75, 38, 37), wd          # 1.25 us / 0.625 us


# ---- MDIO ----------------------------------------------------------------------------------
def mdio_word(phy, reg, data):
    return 0x5 << 28 | phy << 23 | reg << 18 | 2 << 16 | data


MDIO_WRITES = [(1, 0, 0x1140), (31, 17, 0xBEEF), (5, 31, 0x0000)]


def run_mdio(writes):
    return run_prog("mdio_mgmt_write.pasm", [mdio_word(*w) for w in writes], (len(writes) * 80 + 40) * 24 + 3000,
                    {"mdc": lambda b: b.pin(0), "mdio": lambda b: b.pin(1)})


def test_mdio_bitstream():
    b, prog = run_mdio(MDIO_WRITES)
    bits = [b.rec.level_at("mdio", c - 1) for c, v in b.rec.changes["mdc"] if v == 1 and c > 100]
    exp = []
    for w in MDIO_WRITES:
        exp += [1] * 32 + [(mdio_word(*w) >> (31 - i)) & 1 for i in range(32)] + [1] * 8
    assert bits[:len(exp)] == exp


@needs_sigrok
def test_mdio_sigrok(tmp_path):
    b, prog = run_mdio(MDIO_WRITES)
    start = first_change(b.rec, "mdc", 1) - 100
    out = sigrok_run(tmp_path, b, ["mdc", "mdio"], "mdio:mdc=mdc:mdio=mdio", "mdio", start=start)
    txt = [t for d, t in out]
    exp = [f"WRITE: {data:04X} PHYAD: {phy:02d} REGAD: {reg:02d}" for phy, reg, data in MDIO_WRITES]
    assert [t for t in txt if t.startswith("WRITE:")] == exp, txt


# ---- SK6812 RGBW -------------------------------------------------------------------------
def test_sk6812_rgbw_timing_and_bits():
    px = [0xFF000000, 0x00FF0000, 0x0000FF00, 0x000000FF, 0x12345678, 0xA5A5A5A5]
    b, prog = run_prog("sk6812_rgbw_tx.pasm", px, len(px) * 72 * 32 + 30000, {"din": lambda b: b.pin(14)})
    from polyglot.refdec import ws2812_pulses
    pulses = ws2812_pulses(b.rec.changes["din"], 60_000_000)
    assert len(pulses) == 32 * len(px)
    # SK6812 datasheet nominals (ns): T0H 300, T0L 900, T1H 600, T1L 600, each +-150
    for hi, lo in pulses[:-1]:
        bit = hi > 450
        th, tl = (600, 600) if bit else (300, 900)
        assert abs(hi - th) <= 150 and abs(lo - tl) <= 150, (hi, lo)
        assert abs(hi - th) <= 10 and abs(lo - tl) <= 10, (hi, lo)       # this firmware hits them exactly
        assert abs(hi + lo - 1200) < 10
    bits = [1 if hi > 450 else 0 for hi, lo in pulses]
    got = [int("".join(map(str, bits[i * 32:i * 32 + 32])), 2) for i in range(len(px))]
    assert got == px


# ---- SPI flash commands --------------------------------------------------------------------
def flash_words(cmds):
    return [b | (1 << 8 if i == len(c) - 1 else 0) for c in cmds for i, b in enumerate(c)]


FLASH_CMDS = [[0x9F], [0x06], [0x02, 0x01, 0x23, 0x45, 0xDE, 0xAD, 0xBE, 0xEF], [0x05], [0x20, 0x00, 0x10, 0x00],
              [0x03, 0x01, 0x23, 0x45, 0xFF, 0xFF]]


def run_flash(cmds):
    return run_prog("spiflash_cmd.pasm", flash_words(cmds), (sum(len(c) for c in cmds) * 20 + len(cmds) * 40) * 6 + 3000,
                    {"sck": lambda b: b.pin(0), "mosi": lambda b: b.pin(1), "cs": lambda b: b.pin(2)}, ring=64)


def test_spiflash_bytes_per_command():
    b, prog = run_flash(FLASH_CMDS)
    cmds, cur, bits = [], [], []
    ev = sorted([(c, "sck", v) for c, v in b.rec.changes["sck"]] + [(c, "cs", v) for c, v in b.rec.changes["cs"]])
    for c, n, v in ev:
        if c < 50:
            continue
        if n == "sck" and v == 1 and b.rec.level_at("cs", c) == 0:
            bits.append(b.rec.level_at("mosi", c - 1))
            if len(bits) == 8:
                cur.append(int("".join(map(str, bits)), 2))
                bits = []
        if n == "cs" and v == 1 and cur:
            cmds.append(cur)
            cur = []
    assert cmds == FLASH_CMDS


@needs_sigrok
def test_spiflash_sigrok(tmp_path):
    b, prog = run_flash(FLASH_CMDS)
    start = first_change(b.rec, "cs", 0) - 100
    out = sigrok_run(tmp_path, b, ["sck", "mosi", "cs"], "spi:clk=sck:mosi=mosi:cs=cs:cpol=0:cpha=0:wordsize=8,spiflash",
                     "spiflash", start=start)
    txt = [t for d, t in out]
    for want in ("Command: Read identification (RDID)", "Command: Write enable (WREN)", "Command: Page program (PP)",
                 "Page program (addr 0x012345, 4 bytes): de ad be ef", "Command: Read status register (RDSR)",
                 "Erase sector 4096 (0x001000)", "Command: Read data (READ)"):
        assert want in txt, (want, txt)


# ---- SENT ------------------------------------------------------------------------------------
SENT_CRC = CrcConfig(4, 0xD, 0x5, False, False, 0x0, 0x0)
SENT_TICK_CLKS = 2          # test time-scale: 1 SENT tick = 2 clks


def sent_crc4(nibs):
    reg = 0x5
    for n in nibs:
        for i in (3, 2, 1, 0):
            fb = (reg >> 3 & 1) ^ (n >> i & 1)
            reg = (reg << 1) & 0xF
            if fb:
                reg ^= 0xD
    return reg


SENT_FRAMES = [(0x0, [1, 2, 3, 4, 5, 6]), (0xF, [0, 0, 0, 0, 0, 0]), (0x5, [15, 14, 13, 12, 11, 10]),
               (0xA, [0x8, 0x0, 0x7, 0xF, 0x1, 0x2])]


def run_sent(frames):
    words = [st << 24 | sum(n << (20 - 4 * i) for i, n in enumerate(d)) for st, d in frames]
    return run_prog("sent_tx.pasm", words, len(frames) * (56 + 8 * 27 + 80) * SENT_TICK_CLKS + 4000,
                    {"sig": lambda b: b.pin(14)}, mod=dict(crc_a=SENT_CRC), TICK=SENT_TICK_CLKS)


def sent_decode(b, tick=SENT_TICK_CLKS):
    """Self-oracle: a sync interval of 56 ticks, then 8 nibble intervals (12 + value ticks)."""
    falls = [c for c, v in b.rec.changes["sig"] if v == 0 and c > 100]
    ivals = [round((b2 - a) / tick) for a, b2 in zip(falls, falls[1:])]
    frames, pauses, i = [], [], 0
    while i < len(ivals):
        if ivals[i] == 56 and i + 9 < len(ivals) + 1:
            seg = ivals[i + 1:i + 9]
            if len(seg) == 8 and all(12 <= x <= 27 for x in seg):
                frames.append([x - 12 for x in seg])
                if i + 9 < len(ivals):
                    pauses.append(ivals[i + 9])
                i += 9
                continue
        i += 1
    return frames, pauses


def test_sent_frames_nibbles_and_crc():
    b, prog = run_sent(SENT_FRAMES)
    got, pauses = sent_decode(b)
    assert len(got) == len(SENT_FRAMES), got
    assert pauses and all(12 <= p <= 768 for p in pauses), pauses
    for g, (st, d) in zip(got, SENT_FRAMES):
        assert g[0] == st and g[1:7] == d, (g, st, d)
        assert g[7] == sent_crc4(d)
