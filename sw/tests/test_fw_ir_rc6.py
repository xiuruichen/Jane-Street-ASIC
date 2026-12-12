"""Philips RC-6 mode 0 transmitter. Oracles: sigrok ``ir_rc6``, and a reference waveform built from the RC-6
definition in units of t (``ref_halves``, written separately from the firmware; self-written, labelled so)."""
from bisect import bisect_right

import pytest

from fw_helpers import Bench, build, fw_source
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
PIN = 14
FCLK = 60_000_000
T_US = 16 / 36_000 * 1e6          # t = 16 periods of 36 kHz = 444.44 us


def word(mode, toggle, addr, cmd):
    return mode << 17 | toggle << 16 | addr << 8 | cmd


def ref_halves(w):
    """Levels of every t slot of one frame, from the RC-6 mode 0 definition (leader 6t/2t, start 1,
    mode, trailer 2t+2t, address, command)."""
    bits = lambda v, n: [(v >> (n - 1 - i)) & 1 for i in range(n)]    # noqa: E731
    out = [1] * 6 + [0] * 2 + [1, 0]
    for b in bits(w >> 17 & 7, 3):
        out += [b, 1 - b]
    tb = w >> 16 & 1
    out += [tb, tb, 1 - tb, 1 - tb]
    for b in bits(w & 0xFFFF, 16):
        out += [b, 1 - b]
    return out


def run(w, div=None, source=None, extra=0):
    b = Bench()
    b.add_net("ir", lambda b: b.pin(PIN))
    prog = build("ir_rc6_tx.pasm", **({"DIV": div} if div else {})) if source is None else assemble(source, defines={"DIV": div} if div else None)
    b.load(0, prog, tx_ring=(0, 8))
    b.host.tx_push(0, [w])
    b.host.start(1)
    tick = prog.config.div_int + prog.config.div_frac / 256
    t_clks = 3 * tick
    b.run(int(t_clks * 58) + extra)
    return b, t_clks


def levels(b, t_clks, n):
    ch = b.rec.changes["ir"]
    t0 = next(c for c, v in ch if v == 1)
    cyc = [c for c, _ in ch]
    val = [v for _, v in ch]
    got = []
    for k in range(n):
        i = bisect_right(cyc, t0 + (k + 0.5) * t_clks) - 1
        got.append(val[i] if i >= 0 else 0)
    return got, t0, ch


def edge_errors(ch, t0, t_clks):
    """How far every edge is from the t grid, in clks."""
    return max(abs(((c - t0 + t_clks / 2) % t_clks) - t_clks / 2) for c, _ in ch if c >= t0)


CASES = [word(0, 0, 0x0F, 0xA5), word(0, 1, 0xFF, 0x00), word(0, 0, 0x00, 0xFF), word(0, 1, 0x35, 0x5C)]


def test_rc6_real_clock_waveform_and_timing():
    w = CASES[0]
    b, t_clks = run(w)
    assert abs(t_clks - FCLK * T_US * 1e-6) < 5                      # t = 444.44 us at 60 MHz
    want = ref_halves(w)
    got, t0, ch = levels(b, t_clks, len(want))
    assert got == want
    assert edge_errors(ch, t0, t_clks) < 4
    assert ch[-1][1] == 0                                              # line returns to space


@pytest.mark.parametrize("w", CASES)
def test_rc6_waveform_matches_reference_scaled_clock(w):
    b, t_clks = run(w, div=60)
    want = ref_halves(w)
    got, t0, ch = levels(b, t_clks, len(want))
    assert got == want
    assert edge_errors(ch, t0, t_clks) < 2


@needs_sigrok
@pytest.mark.parametrize("w", CASES)
def test_rc6_sigrok_decodes_address_command_toggle(tmp_path, w):
    from polyglot.trace import sigrok, write_vcd
    div = 60
    b, t_clks = run(w, div=div, extra=5000)
    f_clk = FCLK * div / 8889                                       # pretend clock: the decoder sees real RC-6 timing
    start = next(c for c, v in b.rec.changes["ir"] if v == 1) - 100
    vcd = tmp_path / "rc6.vcd"
    write_vcd(vcd, b.rec, ["ir"], f_clk=f_clk, real=True, start=start)
    out = sigrok(vcd, "ir_rc6:polarity=active-high",
                 "ir_rc6=sync:ir_rc6=startbit:ir_rc6=field:ir_rc6=togglebit:ir_rc6=address:ir_rc6=command", downsample=1)
    txt = [t for _, t in out]
    pick = lambda pre: [t for t in txt if t.startswith(pre)]            # noqa: E731
    assert pick("Address: ") == [f"Address: {w >> 8 & 255:02X}"], txt
    assert pick("Data: ") == [f"Data: {w & 255:02X}"], txt
    assert set(pick("Toggle: ")) == {f"Toggle: {w >> 16 & 1}"}, txt          # the decoder prints it more than once
    assert set(pick("Field: ")) == {"Field: 0"}, txt


# ---- planted faults: the reference waveform and the sigrok decoder must both notice -----------------
FAULTS = {
    "trailer is single width": ("mov pins, x [5]", "mov pins, x [2]"),
    "leader mark 5t": ("set pins, 1 [17]", "set pins, 1 [14]"),
    "second half of a data bit 1 tick long": ("mov pins, ~x\n    jmp y-- data", "mov pins, ~x [1]\n    jmp y-- data"),
    "data bit polarity swapped": ("data:\n    out x, 1\n    mov pins, x [2]\n    mov pins, ~x\n",
                                  "data:\n    out x, 1\n    mov pins, ~x [2]\n    mov pins, x\n"),
    "short first mode bit": ("mode:\n    out x, 1\n    mov pins, x [2]", "mode:\n    out x, 1\n    mov pins, x [1]"),
}


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_breaks_the_reference_waveform(name):
    old, new = FAULTS[name]
    src = fw_source("ir_rc6_tx.pasm")
    assert old in src, name
    w = CASES[0]
    b, t_clks = run(w, div=60, source=src.replace(old, new, 1))
    want = ref_halves(w)
    got, t0, ch = levels(b, t_clks, len(want))
    assert got != want or edge_errors(ch, t0, t_clks) >= 2, name


@needs_sigrok
def test_planted_trailer_fault_changes_what_sigrok_decodes(tmp_path):
    from polyglot.trace import sigrok, write_vcd
    old, new = FAULTS["data bit polarity swapped"]
    src = fw_source("ir_rc6_tx.pasm").replace(old, new, 1)
    w = CASES[0]
    b, t_clks = run(w, div=60, source=src, extra=5000)
    f_clk = FCLK * 60 / 8889
    start = next(c for c, v in b.rec.changes["ir"] if v == 1) - 100
    vcd = tmp_path / "rc6bad.vcd"
    write_vcd(vcd, b.rec, ["ir"], f_clk=f_clk, real=True, start=start)
    out = sigrok(vcd, "ir_rc6:polarity=active-high", "ir_rc6=address:ir_rc6=command", downsample=1)
    txt = [t for _, t in out]
    assert f"Data: {w & 255:02X}" not in txt, txt
