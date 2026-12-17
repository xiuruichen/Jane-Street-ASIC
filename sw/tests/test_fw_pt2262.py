"""PT2262 tri-state remote encoder firmware (``pt2262_tx.pasm``), decoded by sigrok-cli ``rc_encode``.

Each of the 12 trits is decoded as 0, 1 or f by sigrok's pulse-ratio decoder; the trace is also checked for exact widths
(short = 8 ticks, long = 24 ticks, sync low = 248 ticks). The run uses a 160 kHz pretend clock, which makes the divider an exact
7 clks = 43.75 us (the real divider is 2625 clks at 60 MHz, asserted on the assembled program); the VCD is written with the same
clock, so sigrok sees an alpha of 350 us."""
import pytest

from fw_helpers import Bench, build, fw_source, ticks_clks
from fw_models import first_change, sigrok_run
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
FCLK = 160_000
TICK = 7                                  # clks per tick at the pretend clock
CODE = {"0": 0, "1": 1, "f": 2}


def word(trits):
    return sum(CODE[c] << 2 * i for i, c in enumerate(trits))


def run(trits_list, source=None):
    prog = build("pt2262_tx.pasm", FCLK=FCLK) if source is None else assemble(source.replace("FCLK 60000000", f"FCLK {FCLK}"))
    b = Bench()
    b.add_net("rf", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, 16))
    b.host.tx_push(0, [word(t) for t in trits_list])
    b.host.start(1)
    b.run(int((len(trits_list) * 0.0465 + 0.01) * FCLK))
    return b


WORDS = ["0000ffff1010", "1111000f0f0f", "f0f0f0f0f0f1"]


def test_real_divider_is_one_eighth_alpha():
    assert ticks_clks(build("pt2262_tx.pasm")) == 2625


def pulses(b):
    ch = [(c, v) for c, v in b.rec.changes["rf"] if c > 100]
    return [(v, (nxt - c) // TICK) for (c, v), (nxt, _) in zip(ch, ch[1:])]


def expected_widths(trits):
    pat = {"0": [8, 24, 8, 24], "1": [24, 8, 24, 8], "f": [8, 24, 24, 8]}
    w = [x for t in trits for x in pat[t]]
    return w + [8]


def test_pulse_widths_are_exact_and_sync_is_31_units():
    b = run(WORDS)
    pl = pulses(b)
    highs_lows = [w for v, w in pl]
    exp = []
    for t in WORDS:
        exp += expected_widths(t)
        exp += [248]
    # every pulse except the final sync low (the run stops inside it) must match
    assert highs_lows[: len(exp) - 1] == exp[:-1]
    levels = [v for v, w in pl[: len(exp) - 1]]
    assert levels == [1, 0] * (len(exp) // 2) or levels == ([1, 0] * len(exp))[: len(exp) - 1]


@needs_sigrok
@pytest.mark.parametrize("trits", WORDS)
def test_sigrok_decodes_each_trit(tmp_path, trits):
    b = run([trits, trits])
    start = first_change(b.rec, "rf", 1) - 20
    out = sigrok_run(tmp_path, b, ["rf"], "rc_encode:data=rf", "rc_encode=bit-0:rc_encode=bit-1:rc_encode=bit-f:rc_encode=bit-U",
                     start=start, f_clk=FCLK, real=True, downsample=1000)
    got = "".join(t for d, t in out if t in ("0", "1", "f", "U"))
    assert got == trits * 2, got


FAULTS = {
    "0 and 1 swapped": ("t1:\n    set pins, 1 [23]                ; \"1\": long, short, long, short\n    set pins, 0 [7]",
                        "t1:\n    set pins, 1 [7]                 ; \"1\": long, short, long, short\n    set pins, 0 [23]"),
    "float last pulse long": ("    set pins, 1 [23]\n    set pins, 0 [2]\n    jmp y-- trit\n    jmp sync\nt1:", "    set pins, 1 [23]\n    set pins, 0 [10]\n    jmp y-- trit\n    jmp sync\nt1:"),
    "short pulse 1.5 units": ("    set pins, 1 [7]                 ; \"0\"", "    set pins, 1 [11]                ; \"0\""),
    "sync low too short": ("    nop [17]\n", "    nop [1]\n"),
    "trit order reversed": ("    out_shift_right=1", "    out_shift_right=0"),
    "11 trits only": ("    set y, 11 ", "    set y, 10 "),
}


def scenario_ok(source, tmp_path):
    b = run(WORDS[:2], source=source)
    pl = pulses(b)
    exp = []
    for t in WORDS[:2]:
        exp += expected_widths(t) + [248]
    return [w for v, w in pl][: len(exp) - 1] == exp[:-1]


def test_good_firmware_passes_the_fault_scenario(tmp_path):
    assert scenario_ok(fw_source("pt2262_tx.pasm"), tmp_path)


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(tmp_path, name):
    old, new = FAULTS[name]
    src = fw_source("pt2262_tx.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario_ok(bad, tmp_path)
    except Exception:
        ok = False
    assert not ok, name
