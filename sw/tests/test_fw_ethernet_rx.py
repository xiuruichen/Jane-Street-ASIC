"""10BASE-T receiver. Oracles: frames built by scapy (independent of the firmware), FCS from ``binascii.crc32``,
and the 10BASE-T transmit firmware as a second source of the waveform."""
import binascii
import struct

import pytest

from fw_helpers import Bench, build, fw_source, stim_device
from lyrebird.asm import assemble
from lyrebird.regmap import E_REGS

PIN_P, PIN_N = 8, 9
CLK_PER_BIT = 6          # 10 Mbit/s at the 60 MHz clock (div 3)


def fcs(frame):
    return struct.pack("<I", binascii.crc32(frame) & 0xFFFFFFFF)


def scapy_frame(payload, dst="02:00:00:00:00:02", src="02:00:00:00:00:01"):
    scapy = pytest.importorskip("scapy.all")
    pkt = (scapy.Ether(dst=dst, src=src) / scapy.IP(src="192.0.2.1", dst="192.0.2.2")
           / scapy.UDP(sport=1024, dport=2048) / scapy.Raw(payload))
    raw = bytes(pkt)
    return raw + bytes(max(0, 60 - len(raw)))             # padded to the 60-byte minimum before the FCS


def wire_bits(frame_with_fcs):
    """Preamble, SFD and the frame, every byte LSB first."""
    out = []
    for byte in b"\x55" * 7 + b"\xd5" + frame_with_fcs:
        out += [(byte >> i) & 1 for i in range(8)]
    return out


def waveform(bits, start, ppm=0, idle_after=40, clk_per_bit=CLK_PER_BIT, slot_clks=None):
    """Per-pin events (clk, level): bit 1 = (n high, then p high), bit 0 = (p high, then n high), idle (0, 0)."""
    half = clk_per_bit / 2 * (1 + ppm * 1e-6)
    p, n, t, k = [(0, 0)], [(0, 0)], float(start), 0
    for bit in bits:
        first, second = ((0, 1), (1, 0)) if bit else ((1, 0), (0, 1))
        for (pv, nv) in (first, second):
            p.append((round(t), pv))
            n.append((round(t), nv))
            t += (slot_clks or {}).get(k, half)
            k += 1
    p.append((round(t), 0))
    n.append((round(t), 0))
    return p, n, round(t) + idle_after


def run(frames, ppm=0, source=None, gap=300, div=None, slot_clks=None, phase=0, skip_bits=0, swap=False):
    """``ppm`` > 0 is a SLOW transmitter (slots longer than nominal), < 0 a FAST one. ``phase`` delays the first edge by
    that many clks, which moves it against the divider's free-running tick phase. ``skip_bits`` drops that many leading
    bits of every frame (a receive path that ate the start of the preamble); ``swap`` exchanges the P and N inputs."""
    b = Bench()
    prog = build("ethernet_rx.pasm", **({"DIV": div} if div else {})) if source is None else assemble(source, defines={"DIV": div} if div else None)
    b.load(0, prog, rx_ring=(0, 448))              # DMEM has 512 words: room for a 1518-byte frame (383 words)
    b.host.start(1)
    t = b.host.cycle + 400 + phase
    allp, alln = [], []
    for f in frames:
        p, n, end = waveform(wire_bits(f)[skip_bits:], t, ppm, clk_per_bit=2 * (div or 3), slot_clks=slot_clks)
        if swap:
            p, n = n, p
        allp += p
        alln += n
        t = end + gap
    b.devices += [stim_device(sorted(allp), PIN_P), stim_device(sorted(alln), PIN_N)]
    words, cnt_reg = [], 0x100 + E_REGS["RX_RING_COUNT"]
    while b.host.cycle < t + 200:                      # drain while running: a full frame is longer than the ring
        b.run(4000)
        n = b.host.read_reg(cnt_reg)
        if n:
            words += b.host.rx_pop(0, n)
    words += b.drain_rx(0, 4000, limit=2000)
    return b, words


def parse(words, count):
    """Split the RX words of one frame: data words, partial word, byte count, fcs flag."""
    n_full = count // 4
    data = b"".join(struct.pack("<I", w) for w in words[:n_full])
    part = words[n_full]
    rest = count % 4
    if rest:
        data += struct.pack("<I", part)[4 - rest:]
    assert words[n_full + 1] == count
    return data, words[n_full + 2]


PAYLOADS = [b"hello", bytes(range(100)), bytes(i % 251 for i in range(1472)), b"x" * 18]


@pytest.mark.parametrize("payload", PAYLOADS)
def test_scapy_frame_is_received_with_a_good_fcs(payload):
    frame = scapy_frame(payload)
    full = frame + fcs(frame)
    b, words = run([full])
    data, ok = parse(words, len(full))
    assert data == full and ok == 1


def test_back_to_back_frames_and_a_corrupted_fcs_is_reported():
    f1, f2 = scapy_frame(b"first"), scapy_frame(b"second one")
    good = f1 + fcs(f1)
    bad = f2 + fcs(f2)[:-1] + bytes([fcs(f2)[-1] ^ 0x01])
    b, words = run([good, bad, good])
    n1 = len(good)
    per = n1 // 4 + 3
    d1, ok1 = parse(words, n1)
    d2, ok2 = parse(words[per:], len(bad))
    d3, ok3 = parse(words[per + len(bad) // 4 + 3:], n1)
    assert (ok1, ok2, ok3) == (1, 0, 1) and d1 == good and d2 == bad and d3 == good


@pytest.mark.parametrize("ppm", [-5000, -1000, -100, 100, 1000, 5000])
def test_receiver_follows_a_transmitter_off_frequency_at_half_rate(ppm):
    """Scaled rate (div 6, 6 clks per slot): the same edge resync tolerates +-0.5 % in both directions, because a
    slot that rounds to 5 clks is still sampled inside itself. The real-rate sweep is below."""
    frame = scapy_frame(bytes(range(200)))
    full = frame + fcs(frame)
    b, words = run([full], ppm=ppm, div=6)
    data, ok = parse(words, len(full))
    assert data == full and ok == 1


def clean(words, full):
    try:
        data, ok = parse(words, len(full))
    except (AssertionError, IndexError):
        return False
    return data == full and ok == 1


def full_frame(total):
    """A scapy frame of ``total`` bytes including the 4-byte FCS (64 to 1518 on the wire)."""
    frame = scapy_frame(bytes((i * 7) % 251 for i in range(max(0, total - 4 - 42))))
    full = frame + fcs(frame)
    assert len(full) == max(total, 64)
    return full


@pytest.mark.parametrize("ppm", [-1000, -100, 100, 1000])
@pytest.mark.parametrize("total, phase", [(64, 0), (64, 1), (64, 2), (300, 1), (1518, 0), (1518, 2)])
def test_real_rate_ppm_sweep(ppm, total, phase):
    """Real rate (3 clks per slot at 60 MHz). Sign convention: positive ppm = a SLOW transmitter (slots longer than
    nominal), negative = a FAST one. 10BASE-T allows +-100 ppm; +-1000 ppm is ten times that. ``phase`` moves the first
    edge against the divider's free-running tick phase (3 clks: phases 0, 1, 2 cover all of it). A fast transmitter
    shows 2-clk slots, a slow one 4-clk slots."""
    full = full_frame(total)
    b, words = run([full], ppm=ppm, phase=phase)
    assert clean(words, full)


def slot_lengths(bits, phase, ppm):
    """Clk length of every Manchester slot of the stimulus ``run`` builds (the base cycle is an integer, so it does not
    change the rounding)."""
    p, n, end = waveform(bits, 1000 + phase, ppm)
    t = [c for c, _ in p]
    return [b - a for a, b in zip(t[1:], t[2:])]


@pytest.mark.parametrize("total, k", [(64, 10), (64, 125), (64, 600), (1518, 3000)])
@pytest.mark.parametrize("ppm", [-100, 100])
def test_real_rate_100ppm_puts_a_2_or_4_clk_slot_at_a_chosen_place(ppm, total, k):
    """At +-100 ppm the quantised slots drift by 3e-4 clk per slot, so with integer start phases a 64-byte frame never
    contains a 2-clk (fast) or 4-clk (slow) slot and the sweep above proves little. Here the first edge gets a fractional
    phase of 0.5 +- 3e-4 * (k + 0.5), which makes the rounding of the slot edges cross a tie exactly at slot k: the
    slot that ends there is 2 clks (ppm < 0) or 4 clks (ppm > 0); the pattern repeats every 1/3e-4 = 3333 slots, so k stays below that. The assertions check that the stimulus really has
    that slot (and no other odd length), then that the frame is received."""
    full = full_frame(total)
    bits = wire_bits(full)
    phase = 0.5 + (3e-4 * (k + 0.5)) * (1 if ppm < 0 else -1)
    lens = slot_lengths(bits, phase, ppm)
    odd = 2 if ppm < 0 else 4
    assert lens.count(odd) >= 1 and set(lens) <= {3, odd}, (lens.count(odd), set(lens))
    assert abs(lens.index(odd) - k) <= 1, lens.index(odd)
    b, words = run([full], ppm=ppm, phase=phase)
    assert clean(words, full)


@pytest.mark.parametrize("ppm", [-150_000, 150_000])
def test_real_rate_band_is_wide_in_both_directions(ppm):
    """Measured band after the centred RESYNC rule (2026-12-12): +-15 % passes at 3 clks per slot (a slot is 2 to 4 clks)."""
    full = full_frame(100)
    b, words = run([full], ppm=ppm)
    assert clean(words, full)


def test_real_rate_four_clk_slots_anywhere_are_tolerated():
    frame = scapy_frame(bytes(range(200)))
    full = frame + fcs(frame)
    for k in (5, 50, 200, 800, 1500):
        b, words = run([full], slot_clks={k: 4})
        assert clean(words, full), k


def test_real_rate_two_clk_slots_anywhere_are_tolerated():
    """Was the architecture finding "a 2-clk slot loses the frame" (RESYNC acc = period // 2 ticked 2 clks after the
    edge, on the very clk of the next edge, which is a resync clk that never ticks). With the centred RESYNC rule the tick is
    1 clk after the edge for a 3-clk period, inside a 2-, 3- or 4-clk slot."""
    frame = scapy_frame(bytes(range(200)))
    full = frame + fcs(frame)
    for k in (5, 50, 200, 800, 1500):
        b, words = run([full], slot_clks={k: 2})
        assert clean(words, full), k


def test_old_resync_rule_would_lose_the_fast_frame(monkeypatch):
    """The sweep above has teeth: put the old rule (acc = period // 2) back and a transmitter that is fast by 100 ppm
    loses the frame, as measured before the centred rule."""
    from lyrebird.divider import Divider

    def old_step(self, resync_edge=False, allow=True):
        p = self.period
        if resync_edge:
            self.acc = p // 2
            return False
        self.acc += 256
        if self.acc >= p and allow:
            self.acc -= p
            return True
        return False

    monkeypatch.setattr(Divider, "step", old_step)
    full = full_frame(100)
    b, words = run([full], ppm=-100)
    assert not clean(words, full)


# ---- known limitation: Manchester hunting aligns only on the first slot of a "1" bit ------------------------
# The RX coder takes the first slot that is not idle as the first half of a bit. Every preamble starts with a 1
# (p low, then high), so an intact frame aligns. When the receive path has eaten an odd number of leading preamble
# bits, or the pair is reversed, the first non-idle slot is the second half of a bit and the frame yields no bits.
# Ruling (2026-12-15): the hardware fix is "the first edge after idle is a mid-bit edge", to be built later; no
# firmware workaround is built. The strict xfails below fail the day the hardware fixes it and must then be flipped.
@pytest.mark.parametrize("lost_bits", [2, 4, 6])
def test_preamble_short_by_an_even_number_of_bits_is_received(lost_bits):
    full = full_frame(100)
    b, words = run([full], skip_bits=lost_bits)
    assert clean(words, full)


@pytest.mark.xfail(strict=True, reason="known limitation: hunting aligns only on the first slot of a 1 bit; hardware fix "
                   "(first edge after idle is a mid-bit edge) is planned, no firmware workaround")
@pytest.mark.parametrize("lost_bits", [1, 3, 5])
def test_preamble_short_by_an_odd_number_of_bits_is_received(lost_bits):
    full = full_frame(100)
    b, words = run([full], skip_bits=lost_bits)
    assert clean(words, full)


@pytest.mark.xfail(strict=True, reason="known limitation: reversed pair polarity starts on the second half of a bit; "
                   "hardware fix is planned, no firmware workaround")
def test_reversed_pair_polarity_is_received():
    full = full_frame(100)
    b, words = run([full], swap=True)
    assert clean(words, full)


def test_receives_the_waveform_of_the_transmit_firmware():
    """Loop the 10BASE-T transmitter's P13/P14 outputs into the receiver on a second engine of the chip."""
    from lyrebird.firmware import ethernet_tx_words
    frame = scapy_frame(b"loopback")
    full = frame + fcs(frame)
    b = Bench()
    b.load(0, build("ethernet_tx.pasm"), tx_ring=(0, 128))
    b.load(1, build("ethernet_rx.pasm"), rx_ring=(128, 64))
    b.devices.append(lambda b, cycle: (b.set_in(PIN_P, b.pin(13)), b.set_in(PIN_N, b.pin(14))))
    b.host.tx_push(0, ethernet_tx_words(frame))
    b.host.start(0b11)
    b.run(30_000)
    words = b.drain_rx(1, len(full) // 4 + 3, limit=40000)
    data, ok = parse(words, len(full))
    assert data == full and ok == 1


# ---- planted faults ----------------------------------------------------------------------------
FAULTS = {
    "no resync": ("resync=1", "resync=0"),
    "SFD never matches (wrong byte)": ("setr matchv, 0xD555", "setr matchv, 0xD455"),
    "CRC never enabled": ("    crc enable                      ; taps the preamble too; it is reset the moment the SFD is seen", "    nop"),
    "frame end ignored": ("    jmp rx_both_low end\n", ""),
    "byte count not kept": ("    add x, 1\n", "    nop\n"),
}


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("ethernet_rx.pasm")
    assert old in src, name
    frame = scapy_frame(bytes(range(150)))
    full = frame + fcs(frame)
    ppm, div = (5000, 6) if name == "no resync" else (0, None)
    b, words = run([full], ppm=ppm, source=src.replace(old, new, 1), div=div)
    try:
        data, ok = parse(words, len(full))
        clean = data == full and ok == 1
    except (AssertionError, IndexError):
        clean = False
    assert not clean, name
