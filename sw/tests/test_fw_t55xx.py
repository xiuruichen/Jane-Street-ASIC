"""T55xx style RFID write command (``t55xx_write.pasm``), decoded by sigrok-cli ``t55xx`` on the raw coil waveform.

The host side (opcode, optional password, lock, data and address bit order) is built here from the T55xx write description. In
addition to the decoder, the carrier cycles in every burst and the width of every write gap are counted on the trace and
compared with the specified field-clock counts (24 cycles for a 0, 56 for a 1, a 24 field clock gap)."""
import pytest

from fw_helpers import Bench, build, fw_source, ticks_clks
from fw_models import first_change, sigrok_run
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
FC = 480                           # clks per field clock (8 us at 60 MHz)
TICK = 160


def bits_of(v, n):
    return [v >> (n - 1 - i) & 1 for i in range(n)]


def command(opcode, data, addr, lock=0, password=None):
    b = bits_of(opcode, 2)
    if password is not None:
        b += bits_of(password, 32)
    return b + [lock] + bits_of(data, 32) + bits_of(addr, 3)


def words(bits):
    return [b << 30 for b in bits] + [3 << 30]


def run(cmds, source=None):
    prog = build("t55xx_write.pasm") if source is None else assemble(source)
    b = Bench()
    b.add_net("rf", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, 256))
    for c in cmds:
        b.host.tx_push(0, words(c))
    b.host.start(1)
    fcs = sum(30 + 96 + sum(24 + 32 * x + 24 for x in c) for c in cmds)
    b.run(60_000 + (fcs + 100) * FC)
    return b


def bursts(b):
    """[(cycles, gap_clks_before_next_burst or None)] from the recorded pin changes: a rise starts a cycle; a low run of more
    than two carrier lows ends a burst."""
    ch = [(c, v) for c, v in b.rec.changes["rf"] if c > 100]
    rises = [c for c, v in ch if v == 1]
    falls = [c for c, v in ch if v == 0]
    out, cur = [], 1
    for r0, r1 in zip(rises, rises[1:]):
        if r1 - r0 <= FC + 5:
            cur += 1
        else:
            fall = max(f for f in falls if r0 <= f < r1)
            out.append((cur, r1 - fall))
            cur = 1
    out.append((cur, None))
    return out


def test_real_tick_is_a_third_of_a_field_clock():
    assert ticks_clks(build("t55xx_write.pasm")) == TICK


def test_carrier_cycles_and_gaps_are_exact():
    c = command(0b10, 0xDEADBEEF, 5, lock=1)
    got = bursts(run([c]))
    assert [g[0] for g in got[:len(c)]] == [56 if x else 24 for x in c], got
    assert all(g[1] == 24 * FC for g in got[:len(c)]), [g[1] for g in got]      # 24 field clocks from the last falling edge
    assert got[len(c)] == (96, None)


def test_two_commands_are_separated_by_a_start_gap():
    c1 = command(0b10, 1, 1)
    c2 = command(0b11, 2, 2)
    got = bursts(run([c1, c2]))
    n1 = len(c1)
    assert got[n1][0] == 96                      # the idle carrier after the first command
    assert got[n1][1] > 30 * FC                  # the start gap of the second command
    assert [g[0] for g in got[n1 + 1:n1 + 1 + len(c2)]] == [56 if x else 24 for x in c2]


CASES = {
    "block 1": (command(0b10, 0x12345678, 1), "12345678", 1),
    "config block 0": (command(0b10, 0x00148040, 0), "148040", 0),
    "all ones": (command(0b10, 0xFFFFFFFF, 7), "FFFFFFFF", 7),
    "with password": (command(0b10, 0xCAFEF00D, 3, password=0x51243648), "CAFEF00D", 3),
}


def decode(tmp_path, b):
    start = first_change(b.rec, "rf", 1) - 40 * FC
    out = sigrok_run(tmp_path, b, ["rf"], "t55xx:data=rf",
                     "t55xx=opcode:t55xx=lock:t55xx=data:t55xx=password:t55xx=address",
                     start=start, f_clk=60_000_000, real=True, downsample=100)
    return [t for d, t in out]


@needs_sigrok
@pytest.mark.parametrize("name", list(CASES))
def test_sigrok_decodes_the_command(tmp_path, name):
    c, data, addr = CASES[name]
    txt = decode(tmp_path, run([c]))
    print(txt)
    assert f"Data: {data}" in txt, txt
    assert f"Addr: {addr:X}" in txt, txt
    assert "Opcode: 10" in txt, txt
    if len(c) == 70:
        assert "Password: 51243648" in txt, txt


FAULTS = {
    "bit order reversed": ("    out_shift_right=0", "    out_shift_right=1"),
    "a 1 is 55 cycles": ("    add y, 25 ", "    add y, 24 "),
    "a 0 is 22 cycles": ("    set y, 23 ", "    set y, 21 "),
    "write gap 1 field clock short": ("    set pins, 0 [29]\n    jmp nxt", "    set pins, 0 [26]\n    jmp nxt"),
    "gap after a 0 one tick short": ("    nop [3] ", "    nop [2] "),
    "idle carrier below 64 cycles": ("    add y, 64 ", "    add y, 20 "),
}


def scenario_ok(source):
    c = command(0b10, 0xA5C3F00F, 5, lock=1)
    got = bursts(run([c], source=source))
    return ([g[0] for g in got[:len(c)]] == [56 if x else 24 for x in c]
            and all(g[1] == 24 * FC for g in got[:len(c)]) and got[len(c)] == (96, None))


def test_good_firmware_passes_the_fault_scenario():
    assert scenario_ok(fw_source("t55xx_write.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("t55xx_write.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    assert not scenario_ok(bad), name
