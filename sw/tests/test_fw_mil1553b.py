"""MIL-STD-1553B transmitter (``mil1553b_tx.pasm``), checked by a decoder written from the standard.

MIL-STD-1553B (1978), read:
* 4.3.3.2 a one is positive then negative, a zero negative then positive; 4.3.3.3 1 Mbit/s;
* 4.3.3.4 word = sync, 16 bits, parity; 4.3.3.5.1 command and status sync = positive for 1.5 bit times, then
  negative; 4.3.3.5.2 data sync = the inverse; odd parity;
* 4.3.3.6 the words of a message are contiguous; 4.3.3.7 at least 4 us between messages, from the middle of
  the last bit to the middle of the next command sync;
* 4.5.2.1.1.2 zero crossings within 25 ns. The program's edges fall on its clock grid, so the decoder
  allows no deviation at all.

The decoder sees only the pin, one level per clk.
"""
import dataclasses

import pytest

from fw_helpers import Bench, build, fw_source
from lyrebird.asm import assemble
from test_fw_sensors import ODD_PARITY_1BIT

HALF = 30          # 0.5 us at 60 MHz
SYNC = 3 * HALF
WORD = 40 * HALF
MIN_GAP = 240      # 4 us, by the measure of 4.3.3.7
PIN = 14


def simulate(messages, src=None):
    """Send messages (lists of 16-bit words, command first). Return the pin level for every clk."""
    prog = assemble(src) if src else build("mil1553b_tx.pasm")
    prog = dataclasses.replace(prog, config=dataclasses.replace(prog.config, crc_b=ODD_PARITY_1BIT))
    n = 24000 + sum(len(m) * 1700 + 1200 for m in messages)     # loading 1 word over SPI takes < 500 clk
    b = Bench()
    b.add_net("bus", lambda bb: bb.pin(PIN))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.tx_push(0, [(i == 0) << 31 | (i == 0 and k > 0) << 30 | d << 14
                       for k, m in enumerate(messages) for i, d in enumerate(m)])
    b.host.start(1)
    b.run(n)
    wave = []
    ch = b.rec.changes["bus"]
    for (c, v), (nxt, _) in zip(ch, ch[1:] + [(n, 0)]):
        wave += [v] * (nxt - c)
    return wave


def decode(wave):
    """Return the messages as lists of 16-bit words. Raise ValueError on any violation."""
    def level(start, length, what):
        part = wave[start:start + length]
        if len(part) < length or len(set(part)) != 1:
            raise ValueError(f"{what}: level changes at clk {start}..{start + length}")
        return part[0]

    messages, end, t = [], None, 0
    while 1 in wave[t:]:
        rise = wave.index(1, t)
        data = end is not None and rise - end == SYNC       # low 1.5 us first: a data sync
        start = end if data else rise
        if not data and end is not None and (start + SYNC) - (end - HALF) < MIN_GAP:
            raise ValueError("messages less than 4 us apart")
        if level(start, SYNC, "sync") == level(start + SYNC, SYNC, "sync"):
            raise ValueError("no transition in the sync")
        bits = []
        for k in range(17):
            s = start + 2 * SYNC + 2 * k * HALF
            first, second = level(s, HALF, "bit"), level(s + HALF, HALF, "bit")
            if first == second:
                raise ValueError(f"bit {k}: no transition")
            bits.append(first)
        if sum(bits) % 2 != 1:
            raise ValueError("parity")
        value = int("".join(map(str, bits[:16])), 2)
        if data:
            messages[-1].append(value)
        else:
            messages.append([value])
        end = t = start + WORD
    return messages


def idle_times(wave, messages):
    """Clks from the end of each message to the first edge of the next one."""
    out, t = [], 0
    for m in messages:
        s = wave.index(1, t)
        out.append(s - t)
        t = s + len(m) * WORD
    return out[1:]


@pytest.mark.parametrize("message", [
    [0xA5C3], [0xA5C3, 0x1234, 0x00FF], [0x0000, 0xFFFF, 0x0001, 0x8000], [0xFFFF, 0x0000],
    [0x0843] + [(0x1357 * k) & 0xFFFF for k in range(32)]])
def test_one_message(message):
    assert decode(simulate([message])) == [message]


def test_messages_with_4_us_of_idle_line_between_them():
    messages = [[0xA5C3, 0x0F0F], [0x8001, 0x7FFE], [0x0000]]
    wave = simulate(messages)
    assert decode(wave) == messages
    assert idle_times(wave, messages) == [240, 240]


FAULTS = {
    "LSB first": ("out_shift_right=0", "out_shift_right=1"),
    "15 bits": ("    out line, 16            side 0\n", "    out line, 15            side 0\n"),
    "data word with command sync": ("dsync:                                       ; data word: always contiguous\n"
                                    "    nop                     side 0 [27]     ; 28 ticks, as above\n",
                                    "dsync:\n    jmp cnogap side 0 [27]\n"),
    "0.5 us between words": ("side 0 [27]     ; 28 ticks, as above", "side 0 [28]     ; 28 ticks, as above"),
    "bit rate 3 % low": ("baud=2000000", "baud=1935484"),
    "idle 2 us": ("side 0 [7]", "side 0 [3]"),       # legal by 4.3.3.7, but not what the header promises
    "idle 1 us": ("side 0 [7]", "side 0 [1]"),
    "parity over 15 bits": ("    out x, 1                side 0          ; command flag\n",
                            "    out x, 1                side 0          ; command flag\n    crc enable side 0\n"),
}


@pytest.mark.parametrize("name", FAULTS)
def test_faults_in_the_program_are_seen(name):
    old, new = FAULTS[name]
    src = fw_source("mil1553b_tx.pasm")
    assert old in src
    messages = [[0xA5C3, 0x1234], [0x8001, 0x7FFE]]
    wave = simulate(messages, src=src.replace(old, new))
    try:
        got = decode(wave)
    except ValueError:
        return
    assert (got, idle_times(wave, messages)) != (messages, [240])


def test_inverted_line_is_seen():
    wave = [1 - v for v in simulate([[0xA5C3, 0x1234]])]
    with pytest.raises(ValueError):
        decode(wave)
