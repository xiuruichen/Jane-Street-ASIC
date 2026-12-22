"""EM4100 RFID tag reader. Oracles: sigrok ``em4100`` (validates the tag waveform the test generates) and an
independent frame checker (``check_frame``: row/column parity and stop bit; self-written, labelled so)."""
import pytest

from fw_helpers import Bench, build, fw_source, stim_device
from lyrebird.asm import assemble
from lyrebird.regmap import E_REGS
from lyrebird.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
FCLK = 60_000_000
PIN = 11


def frame_bits(tag: int, bad_row=None, bad_col=False, stop=0):
    """The 64 bits of one EM4100 frame for a 40-bit ``tag`` (10 nibbles)."""
    bits = [1] * 9
    cols = [0, 0, 0, 0]
    for i in range(10):
        nib = [(tag >> (36 - 4 * i + 3 - k)) & 1 for k in range(4)]
        par = sum(nib) & 1
        if bad_row == i:
            par ^= 1
        bits += nib + [par]
        cols = [c ^ n for c, n in zip(cols, nib)]
    if bad_col:
        cols[0] ^= 1
    return bits + cols + [stop]


def check_frame(bits55):
    """Independent check of the 55 bits after the header; returns the 40-bit tag or an error string."""
    tag = 0
    cols = [0] * 4
    for i in range(10):
        row = bits55[5 * i:5 * i + 5]
        if sum(row) & 1:
            return f"row parity {i}"
        for k in range(4):
            cols[k] ^= row[k]
            tag = tag << 1 | row[k]
    if bits55[50:54] != cols:
        return "column parity"
    if bits55[54] != 0:
        return "stop bit"
    return tag


def words_to_bits(words):
    return [(words[0] >> (31 - i)) & 1 for i in range(32)] + [(words[1] >> (22 - i)) & 1 for i in range(23)]


def waveform(bits, t, start_bit=0, frames=3, drift=0.0):
    """(clk, level) events: bit 1 = low then high, bit 0 = high then low; the frame repeats."""
    ev, cyc = [], 600
    seq = (bits * frames)[start_bit:]
    half = t / 2 * (1 + drift)
    last = None
    for b in seq:
        for lvl in ([0, 1] if b else [1, 0]):
            if lvl != last:
                ev.append((round(cyc), lvl))
                last = lvl
            cyc += half
    return ev, round(cyc)


def run(tag_bits, div=60, start_bit=0, frames=3, drift=0.0, source=None):
    b = Bench()
    b.add_net("tag", lambda b: (b.ext_ui >> (PIN - 8)) & 1)
    prog = build("em4100_rx.pasm", DIV=div) if source is None else assemble(source, defines={"DIV": div})
    b.load(0, prog, rx_ring=(0, 16))
    b.host.start(1)
    t = 16 * div
    ev, end = waveform(tag_bits, t, start_bit, frames, drift)
    ev = [(c + b.host.cycle, v) for c, v in ev]
    b.devices.append(stim_device(ev, PIN))
    b.run(end + 600)
    words = b.drain_rx(0, 2, limit=4000)
    return b, words, t


TAGS = [0x0123456789, 0x7F7F7F7F7F, 0xFFFFFFFFFF, 0x0000000000, 0xDEADBEEF42, 0x5A5A5A5A5A]


@pytest.mark.parametrize("tag", TAGS)
@pytest.mark.parametrize("start_bit", [0, 17, 40])
def test_em4100_decodes_tag_from_any_phase(tag, start_bit):
    bits = frame_bits(tag)
    b, words, t = run(bits, start_bit=start_bit)
    assert len(words) == 2, words
    assert check_frame(words_to_bits(words)) == tag
    assert words_to_bits(words) == bits[9:]


@pytest.mark.parametrize("drift", [-0.05, -0.03, 0.03, 0.05])
def test_em4100_tolerates_bit_time_error(drift):
    bits = frame_bits(0xDEADBEEF42)
    b, words, t = run(bits, start_bit=5, drift=drift)
    assert len(words) == 2 and check_frame(words_to_bits(words)) == 0xDEADBEEF42


def test_em4100_real_clock_timing():
    """512 us bit time at the real 60 MHz clock (div 1920): one tag decoded from 12 bits before a header."""
    bits = frame_bits(0x0123456789)
    b = Bench()
    prog = build("em4100_rx.pasm")
    assert prog.config.div_int == 1920
    b.load(0, prog, rx_ring=(0, 16))
    b.host.start(1)
    ev, end = waveform(bits, 16 * 1920, 52, 3)
    ev = [(c + b.host.cycle, v) for c, v in ev]
    b.devices.append(stim_device(ev, PIN))
    b.run(86 * 30720 + 600)                     # starts 12 bits before a header, so lock + header + 55 bits
    words = b.drain_rx(0, 2, limit=2000)
    assert len(words) == 2 and check_frame(words_to_bits(words)) == 0x0123456789


@needs_sigrok
@pytest.mark.parametrize("tag", [0x0123456789, 0xDEADBEEF42])
def test_sigrok_em4100_accepts_the_waveform_and_the_firmware_agrees(tmp_path, tag):
    from lyrebird.trace import sigrok, write_vcd
    bits = frame_bits(tag)
    div = 60
    b, words, t = run(bits, div=div, frames=2)
    assert check_frame(words_to_bits(words)) == tag
    vcd = tmp_path / "em.vcd"
    f_clk = FCLK * div / 1920
    write_vcd(vcd, b.rec, ["tag"], f_clk=f_clk, real=True, start=0)
    out = sigrok(vcd, "em4100:polarity=active-low", "em4100", downsample=1)
    assert any(t_ == f"Tag: {tag:010X}" for _, t_ in out), out


def card_pulled(cut, invert, source=None):
    """Card A gives the end of a frame, a whole one and ``cut`` bits of the next; then card B arrives. Returns the raw RX words."""
    a, bb, div = frame_bits(0x0123456789), frame_bits(0xDEADBEEF42), 60
    defs = {"DIV": div, "INVERT": invert}
    b = Bench()
    b.load(0, assemble(source or fw_source("em4100_rx.pasm"), defines=defs), rx_ring=(0, 64))
    b.set_in(PIN, 1 ^ invert)
    b.host.start(1)
    one, end1 = waveform(a[40:] + a + a[:cut], 16 * div, frames=1)
    two, end2 = waveform(bb, 16 * div, frames=4)
    ev = one + [(end1, 1)] + [(end1 + 20 * div + c, v) for c, v in two]
    b.devices.append(stim_device([(c + b.host.cycle, v ^ invert) for c, v in ev], PIN))
    b.run(end1 + end2 + 40 * div)
    words = [b.host.rx_pop(0, 1)[0] for _ in range(b.host.read_reg(0x100 + E_REGS["RX_RING_COUNT"]))]
    return [w ^ (0xFFFFFFFF if i % 2 == 0 else 0x7FFFFF) if invert else w for i, w in enumerate(words)]


@pytest.mark.parametrize("invert", [0, 1])
@pytest.mark.parametrize("cut", [10, 30, 41, 42, 50, 63])
def test_em4100_card_pulled_inside_a_frame(cut, invert):
    """The host takes words in pairs, so a frame that is cut off must not leave a single word behind."""
    words = card_pulled(cut, invert)
    assert len(words) % 2 == 0
    tags = [check_frame(words_to_bits(words[i:i + 2])) for i in range(0, len(words), 2)]
    good = [t for t in tags if isinstance(t, int)]
    assert good[-3:] == [0xDEADBEEF42] * 3 and set(good) == {0x0123456789, 0xDEADBEEF42}


def test_planted_fault_orphan_word_is_detected():
    """Without the fill, a cut after the first word shifts every later pair, and card B is never read."""
    src = fw_source("em4100_rx.pasm")
    assert src.count("timeout cut") == 2
    words = card_pulled(50, 0, src.replace("timeout cut", "timeout acquire"))
    assert len(words) % 2 == 1
    assert 0xDEADBEEF42 not in [check_frame(words_to_bits(words[i:i + 2])) for i in range(0, len(words) - 1, 2)]


# ---- planted faults ------------------------------------------------------------------------------
@needs_sigrok
def test_sigrok_rejects_a_row_parity_error(tmp_path):
    from lyrebird.trace import sigrok, write_vcd
    bits = frame_bits(0x0123456789, bad_row=3)
    b, words, t = run(bits, frames=2)
    assert words and check_frame(words_to_bits(words)) == "row parity 3"
    vcd = tmp_path / "bad.vcd"
    write_vcd(vcd, b.rec, ["tag"], f_clk=FCLK * 60 / 1920, real=True, start=0)
    out = sigrok(vcd, "em4100:polarity=active-low", "em4100", downsample=1)
    assert not any(t_.startswith("Tag:") for _, t_ in out) and any("Row parity: ERROR" in t_ for _, t_ in out), out


def test_checker_flags_column_and_stop_faults():
    bits = frame_bits(0x0123456789, bad_col=True)
    b, words, t = run(bits, frames=2)
    assert check_frame(words_to_bits(words)) == "column parity"
    b, words, t = run(frame_bits(0x0123456789, stop=1), frames=2)
    assert isinstance(check_frame(words_to_bits(words)), str)    # a stop bit of 1 merges with the next header: the frame is misframed and fails a parity check


FAULTS = {
    "boundary edge taken for a mid-bit edge": ("snext:\n    nop [4]", "snext:\n    nop [0]"),
    "header of eight ones": ("set y, 8", "set y, 7"),
    "capture one bit short": ("set x, 54", "set x, 53"),
    "capture timeout too short": ("ch:\n    setr tmr, 8", "ch:\n    setr tmr, 1"),
    "no resync in the capture": ("cnext:\n    nop [6]", "cnext:\n    nop [14]"),
}


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_firmware_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("em4100_rx.pasm")
    assert old in src, name
    tag = 0x7F7F7F7F7F if "header" in name else 0xDEADBEEF42
    bits = frame_bits(tag)
    b, words, t = run(bits, start_bit=3, source=src.replace(old, new))
    ok = len(words) == 2 and words_to_bits(words) == bits[9:]
    assert not ok, name
