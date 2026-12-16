"""T55xx style RFID write command (``t55xx_write.pasm``), decoded by sigrok-cli ``t55xx``.

The host side (opcode, optional password, lock, data and address bit order) is built here from the T55xx write description. The
exact widths of the start gap, every on time and every write gap are compared with the specified field-clock counts on the
trace, in addition to the decoder."""
import pytest

from fw_helpers import Bench, build, fw_source, ticks_clks
from fw_models import first_change, sigrok_run
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
FC = 480                           # clks per field clock (8 us at 60 MHz)


def bits_of(v, n):
    return [v >> (n - 1 - i) & 1 for i in range(n)]


def command(opcode, data, addr, lock=0, password=None):
    b = bits_of(opcode, 2)
    if password is not None:
        b += bits_of(password, 32)
    return b + [lock] + bits_of(data, 32) + bits_of(addr, 3)


def words(bits):
    return [((b << 1) | (i == len(bits) - 1)) << 30 for i, b in enumerate(bits)]


def run(cmds, source=None):
    prog = build("t55xx_write.pasm") if source is None else assemble(source)
    b = Bench()
    b.add_net("rf", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, 256))
    for c in cmds:
        b.host.tx_push(0, words(c))
    b.host.start(1)
    ticks = sum(30 + 96 + sum(24 + 32 * x + 14 for x in c) for c in cmds)
    b.run(60_000 + (ticks + 200) * FC)
    return b


def widths(b):
    ch = [(c, v) for c, v in b.rec.changes["rf"] if c > 100]
    return [((y[0] - x[0]) // FC, x[1]) for x, y in zip(ch, ch[1:])]


def test_real_tick_is_one_field_clock():
    assert ticks_clks(build("t55xx_write.pasm")) == FC


def expected_widths(c):
    w = [(30, 0)]
    for i, x in enumerate(c):
        w += [(56 if x else 24, 1), (14, 0)]
    return w


def test_start_gap_on_times_and_write_gaps_are_exact():
    c = command(0b10, 0xDEADBEEF, 5, lock=1)
    b = run([c])
    got = widths(b)
    k = next(i for i, (n, v) in enumerate(got) if v == 0 and n == 30)
    assert got[k:k + 1 + 2 * len(c)] == expected_widths(c)[:1 + 2 * len(c)]


CASES = {
    "block 1": (command(0b10, 0x12345678, 1), "12345678", 1),
    "config block 0": (command(0b10, 0x00148040, 0), "148040", 0),
    "all ones": (command(0b10, 0xFFFFFFFF, 7), "FFFFFFFF", 7),
    "with password": (command(0b10, 0xCAFEF00D, 3, password=0x51243648), "CAFEF00D", 3),
}


def decode(tmp_path, b):
    start = first_change(b.rec, "rf", 0) - 20 * FC
    out = sigrok_run(tmp_path, b, ["rf"], "t55xx:data=rf",
                     "t55xx=opcode:t55xx=lock:t55xx=data:t55xx=password:t55xx=address:t55xx=start-gap:t55xx=write-gap",
                     start=start, f_clk=60_000_000, real=True, downsample=40)
    return [t for d, t in out]


@needs_sigrok
@pytest.mark.parametrize("name", list(CASES))
def test_sigrok_decodes_the_command(tmp_path, name):
    c, data, addr = CASES[name]
    txt = decode(tmp_path, run([c]))
    print(txt)
    assert f"Data: {data}" in txt, txt
    assert f"Addr: {addr:X}" in txt, txt
    assert f"Opcode: 10" in txt, txt
