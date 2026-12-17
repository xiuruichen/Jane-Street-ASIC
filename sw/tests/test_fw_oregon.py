"""Oregon Scientific v3.0 sensor transmitter (``oregon_v3_tx.pasm``), decoded by sigrok-cli ``ook`` + ``ook_oregon``.

The nibble layout and checksum below come from the Oregon v3 protocol description (sensor ID, channel, rolling code, flags,
BCD measurement, nibble-sum checksum). The Manchester slot model is independent of the firmware and the coder.

The temperature-only sensor is the THWR288A (ID EA4C): the sigrok decoder mistakes a 24-ones preamble followed by the
THN132N ID EC40 for a v2.1 packet, so that ID cannot be decoded with it (the bit stream is checked by the slot model)."""
import pytest

from fw_helpers import Bench, build, fw_source, ticks_clks
from fw_models import first_change, sigrok_run
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
CLK = 60_000_000
TICK = round(CLK / 2048)                    # one half-bit slot, 29297 clks (488.28 us)


def nibble_sum(nibs):
    s = 0
    for n in nibs:
        s += n
        if s > 255:
            s -= 255
    return s


def temp_nibbles(tenths):
    mag = abs(tenths)
    return [mag % 10, mag // 10 % 10, mag // 100 % 10, 8 if tenths < 0 else 0]


def thwr288a(ch, rc, tenths, batt_low=False):
    body = [0xE, 0xA, 4, 0xC, ch, rc & 15, rc >> 4, 4 if batt_low else 0] + temp_nibbles(tenths)
    c = nibble_sum(body)
    return body + [c & 15, c >> 4]


def thgr228n(ch, rc, tenths, hum):
    body = [1, 0xD, 2, 0, ch, rc & 15, rc >> 4, 0] + temp_nibbles(tenths) + [hum % 10, hum // 10, 0]
    c = nibble_sum(body)
    return body + [c & 15, c >> 4]


def stream_bits(nibs):
    return [(n >> i) & 1 for n in nibs for i in range(4)]


def tx_words(nibs):
    bits = stream_bits(nibs)
    words = [len(bits) - 1]
    for i in range(0, len(bits), 32):
        words.append(sum(b << k for k, b in enumerate(bits[i:i + 32])))
    return words


def slot_levels(nibs):
    """Independent Manchester model (1 = high then low, the Oregon / sigrok OOK convention): 24 ones, the sync 0101, then the nibbles LSB first."""
    bits = [1] * 24 + [0, 1, 0, 1] + stream_bits(nibs)
    out = []
    for b in bits:
        out += [1, 0] if b else [0, 1]
    return out


def edge_slots(levels):
    prev, first, out = 0, None, []
    for i, lv in enumerate(levels):
        if lv != prev:
            first = i if first is None else first
            out.append(i - first)
        prev = lv
    return out


def run(packets, source=None):
    prog = build("oregon_v3_tx.pasm") if source is None else assemble(source)
    b = Bench()
    b.add_net("tx", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, 128))
    for p in packets:
        b.host.tx_push(0, tx_words(p))
    b.host.start(1)
    b.run(len(packets) * (len(p) * 8 + 24 + 4 + 40) * TICK + 20 * TICK)
    return b


def trace_edges(b):
    ch = [c for c, v in b.rec.changes["tx"] if c > 100]
    return [(c - ch[0]) / TICK for c in ch]


A = thwr288a(1, 0x7B, 213)
B = thwr288a(3, 0x21, -57, batt_low=True)
C = thgr228n(2, 0x44, 184, 55)


@pytest.mark.parametrize("nibs", [A, B, C])
def test_edges_match_the_independent_manchester_model(nibs):
    b = run([nibs])
    got, exp = trace_edges(b), edge_slots(slot_levels(nibs))
    assert len(exp) <= len(got) <= len(exp) + 1, (len(got), len(exp))
    for g, e in zip(got, exp):
        assert abs(g - e) < 0.05, (g, e)


def decode(tmp_path, nibs):
    b = run([nibs])
    start = first_change(b.rec, "tx", 1) - 20 * TICK
    out = sigrok_run(tmp_path, b, ["tx"], "ook:data=tx,ook_oregon", "ook_oregon=field:ook_oregon=l2",
                     start=start, f_clk=CLK, real=True, downsample=10)
    return [t for d, t in out]


@needs_sigrok
def test_sigrok_decodes_a_temperature_sensor(tmp_path):
    txt = decode(tmp_path, A)
    assert any("THWR288A" in t and "Temp" in t for t in txt), txt
    assert "SensorID: ea4c" in txt, txt
    assert "Ch 1" in txt or any(t == "1" for t in txt), txt
    assert any("+21.3" in t for t in txt), txt
    assert any(t.startswith("Checksum OK") for t in txt), txt


@needs_sigrok
def test_sigrok_decodes_negative_temperature_and_low_battery(tmp_path):
    txt = decode(tmp_path, B)
    assert any("-5.7" in t for t in txt), txt
    assert "Batt Low" in txt or any("Low" in t for t in txt), txt
    assert any(t.startswith("Checksum OK") for t in txt), txt
    assert any("Ch 3" in t for t in txt), txt


@needs_sigrok
def test_sigrok_decodes_temperature_and_humidity(tmp_path):
    txt = decode(tmp_path, C)
    assert any("THGR228N" in t for t in txt), txt
    assert any("+18.4" in t for t in txt), txt
    assert any("Hum 55%" in t for t in txt), txt
    assert any(t.startswith("Checksum OK") for t in txt), txt


@needs_sigrok
def test_a_wrong_checksum_is_reported_bad(tmp_path):
    bad = list(A)
    bad[-2] ^= 1
    txt = decode(tmp_path, bad)
    assert any(t.startswith("Checksum BAD") for t in txt), txt


def test_tick_is_half_a_bit():
    assert ticks_clks(build("oregon_v3_tx.pasm")) == pytest.approx(TICK, abs=1)


def test_packets_are_separated_by_the_idle_gap():
    b = run([A, A])
    e = trace_edges(b)
    gaps = [y - x for x, y in zip(e, e[1:])]
    assert max(gaps) >= 30, max(gaps)


FAULTS = {
    "preamble of 20 ones": ("    out line, 8\n", "    out line, 4\n"),
    "wrong sync nibble": ("    set x, 0x000A", "    set x, 0x0005"),
    "bits MSB first": ("    out_shift_right=1", "    out_shift_right=0"),
    "NRZ instead of Manchester": ("    cfg coder_tx mode=manch_inv en", "    cfg coder_tx mode=nrz en"),
    "plain Manchester polarity": ("    cfg coder_tx mode=manch_inv en", "    cfg coder_tx mode=manch en"),
    "baud 1024": ("    baud=2048 fclk=FCLK", "    baud=1024 fclk=FCLK"),
    "one bit short": ("    out y, 8                        ; message bits - 1", "    out y, 8\n    sub y, 1"),
}


def scenario_ok(source):
    try:
        b = run([A], source=source)
    except Exception:
        return False
    got, exp = trace_edges(b), edge_slots(slot_levels(A))
    return len(exp) <= len(got) <= len(exp) + 1 and all(abs(g - e) < 0.05 for g, e in zip(got, exp))


def test_good_firmware_passes_the_fault_scenario():
    assert scenario_ok(fw_source("oregon_v3_tx.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("oregon_v3_tx.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    assert not scenario_ok(bad), name
