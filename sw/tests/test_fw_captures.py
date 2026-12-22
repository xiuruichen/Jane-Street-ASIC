"""Signals from real devices, recorded by other people, replayed into the chip's input pins.

Every other receiver test in this directory builds its own stimulus, so one misreading of a protocol could sit in
both the program and its test. These signals come from remote controls, RFID cards, a keyboard, a boat's CAN bus and
lighting desks that this project had no part in: captures/*.json holds the edges of logic-analyzer recordings from
the public-domain sigrok-dumps collection (scripts/captures.py says how they were extracted and what was shortened).

The chip clock is scaled down so that seconds of signal simulate quickly; each program keeps its real tick length in
seconds, so the signal keeps its real timing, jitter included. What the answer is checked against is stated per test,
and it is never this project's own model of the protocol alone.
"""
import dataclasses
import functools
import json
from pathlib import Path

import pytest

from fw_helpers import Bench, build, stim_device
from test_fw_can_rx import check_capture
from test_fw_em4100 import check_frame, words_to_bits

CAPTURES = Path(__file__).with_name("captures")
RFID = sorted(p.stem for p in CAPTURES.glob("rfid_*.json"))


def capture(name):
    return json.loads((CAPTURES / f"{name}.json").read_text())


def events(cap, signal, f_clk, invert=0):
    """[(clk, level)] of one recorded signal; the first entry is the level at clk 0."""
    s = cap["signals"][signal]
    t, v = 0, s["first"] ^ invert
    out = [(0, v)]
    for g in s["gaps"]:
        t, v = t + g, 1 - v
        out.append((round(t * f_clk / cap["samplerate"]), v))
    return out


def with_tick(prog, clks):
    return dataclasses.replace(prog, config=dataclasses.replace(prog.config, div_int=clks, div_frac=0))


def replay(name, f_clk, programs, pins, tail_s=0.001):
    """Run ``programs`` (one per engine) while the recorded signals play on ``pins`` ({signal: pin}).
    Returns the words each engine gave the host, which reads them over SPI while the signal is running."""
    cap = capture(name)
    b = Bench(f_clk=f_clk)
    ev = {s: events(cap, s, f_clk) for s in pins}
    for s, p in pins.items():
        b.set_in(p, ev[s][0][1])
    for e, prog in enumerate(programs):
        b.load(e, prog, rx_ring=(256 * e, 256))
    b.host.start((1 << len(programs)) - 1)
    t0 = b.host.cycle + 200
    for s, p in pins.items():
        b.devices.append(stim_device([(t0 + c, v) for c, v in ev[s][1:]], p))
    end = t0 + round((cap["samples"] / cap["samplerate"] + tail_s) * f_clk)
    words = [[] for _ in programs]
    while b.host.cycle < end:
        b.run(min(20_000, end - b.host.cycle))
        for e, w in enumerate(words):
            w += pop_all(b, e)
    for e, w in enumerate(words):
        w += pop_all(b, e)
    return words


def pop_all(b, e):
    from lyrebird.regmap import E_REGS
    n = b.host.read_reg(0x100 * (e + 1) + E_REGS["RX_RING_COUNT"])
    return b.host.rx_pop(e, n) if n else []


# ---- RFID cards: a commercial reader is the reference, and the chip listens to both -------------------------------
@functools.lru_cache(maxsize=None)
def rfid(name):
    """Engine 0 reads the card's Manchester signal, engine 1 the serial output of the RDM630 reader module that was
    reading the same card when the recording was made."""
    f = 1_000_000
    card, reader = replay(name, f, [build("em4100_rx.pasm", DIV=32, INVERT=1),
                                    with_uart(build("uart_rx_line.pasm", PIN=12), f, 9600)], {"tag": 11, "uart": 12})
    frames = [[w ^ 0xFFFFFFFF, x ^ 0x7FFFFF] for w, x in zip(card[::2], card[1::2])]
    return [check_frame(words_to_bits(f)) for f in frames], bytes(w & 0xFF for w in reader)


def with_uart(prog, f_clk, baud):
    d = round(f_clk * 256 / baud)
    return dataclasses.replace(prog, config=dataclasses.replace(prog.config, div_int=d >> 8, div_frac=d & 255))


@pytest.mark.parametrize("name", RFID)
def test_rfid_card_matches_the_commercial_reader(name):
    tags, reader = rfid(name)
    # RDM630 output: STX, ten hex digits of tag, two of XOR checksum, ETX
    assert (reader[0], reader[-1], len(reader)) == (2, 3, 14)
    payload = bytes.fromhex(reader[1:13].decode())
    assert functools.reduce(lambda a, x: a ^ x, payload) == 0
    want = int.from_bytes(payload[:5], "big")
    assert f"{want:010x}" in name                      # the number whoever recorded it gave the file
    good = [t for t in tags if isinstance(t, int)]
    assert set(good) == {want}
    said = capture(name)["sigrok"]["says"]
    assert set(said) == {f"Tag: {want:010X}"}
    print(name, len(good), "frames read,", len(tags) - len(good), "rejected by parity, sigrok", len(said))
    assert len(tags) - len(good) <= 1 and len(good) >= len(said) - 1


# ---- infrared remote controls ----------------------------------------------------------------------------------
REPEAT = 0xFFFFFFFF


def nec(name):
    return replay(name, 200_000, [build("ir_nec_rx.pasm", FCLK=200_000)], {"ir": 8})[0]


def test_nec_remote_all_21_keys():
    """Every key of a 21-key remote, held long enough to repeat. A NEC frame carries each byte and its inverse, so a
    wrong bit cannot pass. The packaged sigrok decoder misreads this remote (its README warns that the timing is far
    off nominal), so the frame's own redundancy is the reference."""
    words = nec("nec_joyit_all_keys")
    keys = [w for w in words if w != REPEAT]
    for w in keys:
        b = w.to_bytes(4, "little")
        assert b[0] == 0 and b[0] ^ b[1] == 0xFF and b[2] ^ b[3] == 0xFF, hex(w)
    assert len(keys) == 21 and len(set(keys)) == 21
    assert words[0] != REPEAT and len(words) == 51


def test_nec_remote_one_key_five_times():
    assert nec("nec_joyit_enter") == [0xEA15FF00] * 5


@pytest.mark.parametrize("name", ["nec_matsui_power", "nec_ceiling_light"])
def test_nec_remote_matches_sigrok(name):
    out = []
    for w in nec(name):
        if w == REPEAT:
            out.append("Repeat code")
            continue
        a, na, c, nc = w.to_bytes(4, "little")
        # an extended-NEC remote uses the inverse byte for eight more address bits; sigrok reports that as an error
        out += [f"Address: 0x{a:02X}", f"Address#: 0x{na:02X}" if a ^ na == 0xFF else f"Address# error: 0x{na:02X}{a:02X}",
                f"Command: 0x{c:02X}", f"Command#: 0x{nc:02X}"]
    want = capture(name)["sigrok"]["says"]
    if name == "nec_ceiling_light":                     # sigrok stops decoding a frame at the address error
        out = [x for x in out if not x.startswith("Command")]
    assert out == want


@pytest.mark.parametrize("key", ["1", "2", "standby"])
def test_rc5_remote_matches_sigrok(key):
    name = f"rc5_philips_{key}"
    words = replay(name, 144_000, [build("ir_rc5_rx.pasm", FCLK=144_000)], {"ir": 8})[0]
    out = [x for w in words for x in (f"Togglebit: {w >> 11 & 1}", f"Address: {w >> 6 & 31}", f"Command: {w & 63}")]
    assert out == [x.split(" (")[0] for x in capture(name)["sigrok"]["says"]] and len(words) == 17


def sirc_by_pulse_width(cap):
    """The reference for SIRC (sigrok's package has no decoder for it): classify the recorded low pulses by length.
    A recording that starts in the middle of a start burst (sirc_2 does) has no beginning for that frame, so the
    reference ignores it, as the chip does."""
    us = 1e6 / cap["samplerate"]
    v, frames, cur = cap["signals"]["ir"]["first"], [], None
    for i, g in enumerate(cap["signals"]["ir"]["gaps"]):
        if v == 0 and g * us > 1800 and i:
            cur = []
            frames.append(cur)
        elif v == 0 and cur is not None:
            cur.append(int(g * us > 900))
        elif g * us > 1800:
            cur = None
        v = 1 - v
    return [(sum(b << i for i, b in enumerate(f)), len(f)) for f in frames]


@pytest.mark.parametrize("name", ["sirc_1", "sirc_2"])
def test_sony_remote_matches_pulse_widths(name):
    words = replay(name, 200_000, [build("ir_sirc_rx.pasm", FCLK=200_000)], {"ir": 8}, tail_s=0.01)[0]
    got = list(zip(words[::2], words[1::2]))
    assert got == sirc_by_pulse_width(capture(name)) and got[0][1] == 20


# ---- CAN: a demo board and the bus of a boat -------------------------------------------------------------------
def can(name, bitrate):
    f = bitrate * 40                                   # 20 ticks per bit, 2 clks per tick
    words = replay(name, f, [with_tick(build("can_rx.pasm"), 2)], {"can": 8})[0]
    frames, i = [], 0
    while i < len(words):
        # A frame is n // 32 whole words, one partial word and n. Raw bits can look like a count, so take the split
        # whose CRC-15 is right; a word that starts no such frame is skipped.
        best = None
        for j in range(i + 1, min(len(words), i + 7)):
            n = words[j]
            if n <= 192 and n // 32 == j - i - 1 and words[j - 1] >> n % 32 == 0:
                bits = "".join(f"{w:032b}" for w in words[i:j - 1])
                bits += f"{words[j - 1]:0{n % 32}b}" if n % 32 else ""
                frame = check_capture([int(x) for x in bits])
                if best is None or "error" not in frame:
                    best = (j + 1, frame)
                if "error" not in frame:
                    break
        if best:
            frames.append(best[1])
        i = best[0] if best else i + 1
    return frames


@pytest.mark.parametrize("name", ["can_mcp2515_std", "can_mcp2515_ext"])
def test_can_board_matches_sigrok(name):
    out = []
    for fr in can(name, 125_000):
        # check_capture reports the 11 base bits of an extended identifier; its other 18 are covered by the CRC
        out.append(f"id {fr['id']:03x}")
        out += [f"Data byte {i}: 0x{x:02x}" for i, x in enumerate(fr["data"])]
        out.append(f"CRC-15 sequence: 0x{fr['crc']:04x}")
    want = []
    for t in capture(name)["sigrok"]["says"]:
        if "dentifier" in t:
            v = int(t.split("(")[1][:-1], 16)
            t = f"id {v >> 18 if t.startswith('Full') else v:03x}"
        want.append(t)
    assert out == want and len(out) in (3 * 7, 5 * 9)


def can_from_edges(cap, bitrate):
    """The reference for the boat: turn each run between two recorded edges into whole bits, no chip involved."""
    spb = cap["samplerate"] / bitrate
    v, cur, frames = cap["signals"]["can"]["first"], None, []
    for g in cap["signals"]["can"]["gaps"] + [cap["samplerate"]]:
        k = int(g / spb + 0.5)
        if v == 0 and cur is None:
            cur = []
        if cur is not None:
            cur += [v] * min(k, 6 if v else k)
            if v and k >= 6:
                frames.append(check_capture(cur))
                cur = None
        v = 1 - v
    return frames


def test_can_boat_bus():
    """The first 88 ms of idle-trimmed traffic between a GPS receiver and a fuel-flow sensor on a boat (NMEA 2000,
    250 kbit/s). It was recorded at 500 kHz, two samples per bit, so every edge is off by up to half a bit: 4 of the
    113 frames cannot be decoded from the recording at all, and the chip loses one of the other 109."""
    ref = can_from_edges(capture("can_nmea2000_boat"), 250_000)
    want = [f for f in ref if "error" not in f]
    got = [f for f in can("can_nmea2000_boat", 250_000) if "error" not in f]
    assert (len(ref), len(want), len(got)) == (113, 109, 108)
    rest = iter(want)
    assert all(f in rest for f in got)                 # the same frames in the same order, nothing invented
    assert all(f["ext"] for f in got)                  # NMEA 2000 only uses 29-bit identifiers


# ---- PS/2 keyboard and DMX512 lighting desks --------------------------------------------------------------------
def test_ps2_keyboard_typing():
    """a s d f g h typed on a PC keyboard, fast enough that the keys overlap. The scan codes are the published set 2;
    every key must go down once and come up (F0 prefix) once. (The packaged sigrok decoder loses bit sync here.)"""
    f = 1_000_000
    words = replay("ps2_keyboard", f, [build("ps2_host_rx.pasm", FCLK=f)], {"clk": 0, "data": 1})[0]
    assert all(w >> 9 == 1 and (w & 0x1FF).bit_count() % 2 for w in words)     # stop bit 1, no error flag, odd parity
    data, down, up, i = [w & 0xFF for w in words], [], [], 0
    while i < len(data):
        (up if data[i] == 0xF0 else down).append(data[i + 1] if data[i] == 0xF0 else data[i])
        i += 2 if data[i] == 0xF0 else 1
    assert down == up == [0x1C, 0x1B, 0x23, 0x2B, 0x34, 0x33]                  # a s d f g h


def dmx_from_edges(cap):
    """Slots of the first whole packet, read from the recording at the middle of each 4 us bit."""
    s, us = cap["signals"]["dmx"], cap["samplerate"] // 1_000_000
    lane, v = [], s["first"]
    for g in s["gaps"]:
        lane += [v] * g
        v = 1 - v
    lane += [v] * (cap["samples"] - len(lane))
    t = next(i for i in range(len(lane)) if not any(lane[i:i + 88 * us]) and (i == 0 or lane[i - 1]))
    t = lane.index(1, t)
    slots = []
    while len(slots) < 513:
        t = lane.index(0, t)
        slots.append(sum(lane[t + (6 + 4 * k) * us] << k for k in range(8)))
        t += 38 * us
        assert lane[t]
    return slots


@pytest.mark.parametrize("name", ["dmx_udmx_ramp", "dmx_ma_dot2_ramp"])
def test_dmx_lighting_controllers(name):
    """A USB-DMX adapter and a professional lighting desk, each with its first 256 of 512 channels set to a ramp. (The
    desk was still being set when it was recorded: a few of its channels are one step off or out of order.)"""
    f = 6_000_000
    words = replay(name, f, [build("dmx512_rx.pasm", FCLK=f)], {"dmx": 8})[0]
    first = words.index(0x100) + 1
    slots = words[first:first + 513]
    assert slots == dmx_from_edges(capture(name))
    assert slots[0] == 0 and not any(slots[257:]) and (name != "dmx_udmx_ramp" or slots[1:257] == list(range(256)))
