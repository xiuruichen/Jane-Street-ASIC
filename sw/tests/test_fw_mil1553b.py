"""MIL-STD-1553B bus transmitter (mil1553b_tx.pasm), checked by an independent decoder.

The decoder sees only the pin waveform (one level per clk) and the constants below. It does not
read the program, its defines, the CRC bank or the host packing helper. sigrok has no 1553
decoder, so this decoder is the oracle.

Constants (MIL-STD-1553B, 1 Mbit/s Manchester II; from the standard's word and message
descriptions as summarised by secondary sources, primary paragraphs not verified here):
  bit = 1 us, half-bit = 0.5 us. Logic 1 = high then low; logic 0 = low then high.
  Command sync = high 1.5 us then low 1.5 us; data sync = the inverse. Sync = 3 us.
  Word = sync + 16 data bits MSB first + 1 odd-parity bit = 20 us.
  Words of one message are contiguous. Messages are separated by an idle of at least 4 us.
"""
import dataclasses

import pytest

from fw_helpers import Bench, build
from test_fw_sensors import ODD_PARITY_1BIT

HALF = 30          # 0.5 us at 60 MHz
SYNC = 90          # 1.5 us
BODY = 34 * HALF   # 17 us of data and parity
WORD = 1200        # 20 us
GAP = 240          # 4 us idle between messages
TOL = 6            # 0.1 us allowed on edge placement
PIN = 14


def simulate(messages):
    """Run the firmware on messages. Each message is a list of 16-bit words, command first.

    Return the pin waveform, one level per clk.
    """
    prog = build("mil1553b_tx.pasm")
    prog = dataclasses.replace(prog, config=dataclasses.replace(prog.config, crc_b=ODD_PARITY_1BIT))
    total = sum(len(m) for m in messages)
    n = 20000 + total * WORD + len(messages) * GAP + 4000   # first edge near clk 17830
    b = Bench()
    b.add_net("bus", lambda bb: bb.pin(PIN))
    b.load(0, prog, tx_ring=(0, 64))
    pushes = []
    for k, msg in enumerate(messages):
        for i, data in enumerate(msg):
            cmd = 1 if i == 0 else 0
            gap = 1 if (i == 0 and k > 0) else 0
            pushes.append((cmd << 31) | (gap << 30) | ((data & 0xFFFF) << 14))
    b.host.tx_push(0, pushes)
    b.host.start(1)
    b.run(n)
    ch = b.rec.changes["bus"]
    wave = [0] * n
    for i, (c, v) in enumerate(ch):
        nxt = ch[i + 1][0] if i + 1 < len(ch) else n
        for x in range(c, min(nxt, n)):
            wave[x] = v
    return wave


def _body(wave, body):
    """Decode the 34 half-bits after a sync. Raise ValueError on a grid or Manchester violation."""
    for x in range(body + 1, body + BODY):
        if wave[x] != wave[x - 1]:
            off = (x - body) % HALF
            if min(off, HALF - off) > TOL:
                raise ValueError(f"edge off the half-bit grid at clk {x}")
    bits = []
    for k in range(0, 34, 2):
        first = wave[body + k * HALF + HALF // 2]
        second = wave[body + (k + 1) * HALF + HALF // 2]
        if first == second:
            raise ValueError(f"no Manchester transition in bit {k // 2} at clk {body}")
        bits.append(1 if first == 1 else 0)
    return bits


def _body(wave, body):
    """Decode the 34 half-bits after a sync. Raise ValueError on a grid or Manchester violation."""
    for x in range(body + 1, body + BODY):
        if wave[x] != wave[x - 1]:
            off = (x - body) % HALF
            if min(off, HALF - off) > TOL:
                raise ValueError(f"edge off the half-bit grid at clk {x}")
    bits = []
    for k in range(0, 34, 2):
        first = wave[body + k * HALF + HALF // 2]
        second = wave[body + (k + 1) * HALF + HALF // 2]
        if first == second:
            raise ValueError(f"no Manchester transition in bit {k // 2} at clk {body}")
        bits.append(1 if first == 1 else 0)
    return bits


def _candidates(wave):
    """Every position where an exact command or data sync pattern starts."""
    out = []
    for s in range(len(wave) - 2 * SYNC - BODY + 1):
        if all(wave[s:s + SYNC]) and not any(wave[s + SYNC:s + 2 * SYNC]):
            out.append((s, "command"))
        elif not any(wave[s:s + SYNC]) and all(wave[s + SYNC:s + 2 * SYNC]):
            out.append((s, "data"))
    return out


def decode(wave):
    """Find every word from exact sync patterns. Raise ValueError on a coding or timing violation.

    The idle low before a command sync matches a data sync pattern 1.5 us earlier. Such a
    candidate is ignored when the other hypothesis 1.5 us later decodes; otherwise it is an error.
    """
    good, bad = {}, {}
    for s, kind in _candidates(wave):
        try:
            good[(s, kind)] = _body(wave, s + 2 * SYNC)
        except ValueError as exc:
            bad[(s, kind)] = str(exc)
    for (s, kind), msg in bad.items():
        other = (s + SYNC, "command") if kind == "data" else (s - SYNC, "data")
        if other not in good:
            raise ValueError(msg)
    words, last_end = [], -1
    for (s, kind) in sorted(good):
        if s < last_end:
            continue
        other = (s + SYNC, "command") if kind == "data" else (s - SYNC, "data")
        if other in good and other[0] > s - 2 * SYNC and kind == "command":
            pass
        bits = good[(s, kind)]
        data_bits, parity_bit = bits[:16], bits[16]
        value = 0
        for bit in data_bits:
            value = (value << 1) | bit
        end = s + 2 * SYNC + BODY
        words.append({"start": s, "kind": kind, "data": value, "parity_bit": parity_bit,
                      "parity_ok": (sum(data_bits) + parity_bit) % 2 == 1, "end": end})
        last_end = end
    return words


def _first_sync(wave):
    return next(x for x in range(len(wave)) if wave[x] == 1)


def test_message_command_then_two_data_words_are_contiguous():
    wave = simulate([[0xA5C3, 0x1234, 0x00FF]])
    got = decode(wave)
    assert [w["kind"] for w in got] == ["command", "data", "data"]
    assert [w["data"] for w in got] == [0xA5C3, 0x1234, 0x00FF]
    assert all(w["parity_ok"] for w in got)
    # no interword gap: each word starts exactly one 20 us word after the previous one
    assert got[1]["start"] - got[0]["start"] == WORD
    assert got[2]["start"] - got[1]["start"] == WORD


def test_two_messages_are_separated_by_exactly_4_us_idle():
    wave = simulate([[0xA5C3, 0x0F0F], [0x8001, 0x7FFE]])
    got = decode(wave)
    assert [w["kind"] for w in got] == ["command", "data", "command", "data"]
    assert [w["data"] for w in got] == [0xA5C3, 0x0F0F, 0x8001, 0x7FFE]
    # command of message 2 starts 4 us after the end of the last word of message 1
    assert got[2]["start"] - got[1]["end"] == GAP
    assert got[2]["start"] - got[1]["start"] == WORD + GAP


def test_odd_parity_bit_values():
    # 0x0000: no ones -> parity bit 1. 0xFFFF: sixteen ones -> parity bit 1 (17 ones total).
    # 0x0001: one one -> parity bit 0. Every word must have an odd total.
    wave = simulate([[0x0000, 0xFFFF, 0x0001]])
    got = decode(wave)
    assert [w["data"] for w in got] == [0x0000, 0xFFFF, 0x0001]
    assert [w["parity_bit"] for w in got] == [1, 1, 0]
    assert all(w["parity_ok"] for w in got)


def test_timing_sync_halves_exact_and_half_bit_grid_exact():
    wave = simulate([[0xA5C3, 0x0F0F]])
    got = decode(wave)
    assert len(got) == 2
    w0, w1 = got
    # command sync: 1.5 us high then 1.5 us low, exact in clk
    assert sum(wave[w0["start"]:w0["start"] + SYNC]) == SYNC
    assert sum(wave[w0["start"] + SYNC:w0["start"] + 2 * SYNC]) == 0
    # data sync: low then high
    assert sum(wave[w1["start"]:w1["start"] + SYNC]) == 0
    assert sum(wave[w1["start"] + SYNC:w1["start"] + 2 * SYNC]) == SYNC
    assert w0["end"] - w0["start"] == WORD
    # every data edge sits on the 30 clk half-bit grid exactly (60 MHz build)
    body = w0["start"] + 2 * SYNC
    edges = [x for x in range(body, w0["end"]) if wave[x] != wave[x - 1]]
    assert edges and all((x - body) % HALF == 0 for x in edges)


def test_negative_edge_moved_0p2_us_is_rejected():
    wave = simulate([[0xA5C3]])
    assert decode(wave)[0]["data"] == 0xA5C3
    body = _first_sync(wave) + 2 * SYNC
    e = next(x for x in range(body + 1, body + BODY) if wave[x] != wave[x - 1])
    bad = list(wave)
    bad[e:e + 12] = [wave[e - 1]] * 12          # this edge comes 0.2 us late
    with pytest.raises(ValueError):
        decode(bad)


def test_negative_missing_transition_is_rejected():
    wave = simulate([[0xA5C3]])
    r = _first_sync(wave)
    body = r + 2 * SYNC
    k = 3                                        # half-bit 3 joins half-bit 2: no transition
    lvl = wave[body + (k - 1) * HALF + HALF // 2]
    bad = list(wave)
    for x in range(body + k * HALF, body + (k + 1) * HALF):
        bad[x] = lvl
    with pytest.raises(ValueError):
        decode(bad)


def test_negative_swapped_bit_fails_parity():
    wave = simulate([[0x8001]])
    body = _first_sync(wave) + 2 * SYNC
    k = 2 * 5                                    # data bit 5: swap its two halves
    h0, h1 = body + k * HALF, body + (k + 1) * HALF
    bad = list(wave)
    bad[h0:h1] = [wave[h1 + 1]] * HALF
    bad[h1:h1 + HALF] = [wave[h0 + 1]] * HALF
    got = decode(bad)
    assert got and got[0]["parity_ok"] is False
