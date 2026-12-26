"""Tests of the static pin-timing checker: known answers, planted errors, and agreement with the model on random programs."""
from __future__ import annotations

import random
import sys
from dataclasses import replace
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from gaps import ANY, analyse                                                                             # noqa: E402
from pinmodel import EARLY, ROOT, Explorer                                                                # noqa: E402
from pintiming import Program, source                                                                     # noqa: E402

EXAMPLES = sorted((HERE / "examples").glob("*.pasm"))


def gap(p: Program, pin: str, a: str, b: str) -> dict:
    at = p.prog.labels
    return next(g for g in p.gaps(pin) if g["start"] == at[a] and g["end"] == at[b])


def report(p: Program):
    return p.unhandled, {k: (p.gaps(k), p.tails(k)) for k in p.results}


# -- examples -----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", EXAMPLES, ids=lambda f: f.stem)
def test_examples_meet_their_requirements(path):
    reqs = Program(source(path)).requirements()
    assert len(reqs) >= 3 and all(r["ok"] for r in reqs), reqs


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda f: f.stem)
def test_example_is_the_firmware_plus_requirements(path):
    kept = [x for x in path.read_text(encoding="utf-8").splitlines() if ".pintiming" not in x]
    assert kept == (ROOT / "sw" / "firmware" / path.name).read_text(encoding="utf-8").splitlines()


def test_requirement_that_matches_nothing_fails():
    p = Program("; .pintiming a: pin 3 = 1 clk\n; .pintiming nonsense\n; .pintiming b: pin 0 from nowhere = 1 clk\nx: jmp x\n")
    assert [r["ok"] for r in p.requirements()] == [False] * 3


# -- planted errors -----------------------------------------------------------------------------------------------------------
ARMS = """
; .pintiming period: pin 0 from bit = 12 tick
.config { out_base=0 out_count=1 set_base=0 set_count=1 div=4 autopull=1 pull_thresh=32 }
    set pindirs, 1
    pull block
    mov x, osr
    set y, 7
bit:
    mov pins, y
    jmp !x zero
    nop [3]
    jmp join [3]
zero:
    nop [%d]
join:
    jmp bit [1]
"""


def test_unbalanced_branches():
    good = Program(ARMS % 7)
    assert good.requirements()[0]["ok"]
    assert gap(good, "P0", "bit", "bit")["cls"] == "fixed"
    for delay in (6, 8):
        bad = Program(ARMS % delay)
        r = bad.requirements()[0]
        assert not r["ok"] and "required" in r["detail"]
        g = gap(bad, "P0", "bit", "bit")
        assert g["cls"] == "bounded" and g["max"] - g["min"] == 4


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda f: f.stem)
def test_wrong_divider(path):
    src = source(path)
    wrong = dict(uart_tx=("baud=1000000", "baud=960000"), ws2812_tx=("div=7.5", "div=10.5"), i2c_target=("div=2", "div=40"))
    assert src.count(wrong[path.stem][0]) >= 1
    assert not all(r["ok"] for r in Program(src.replace(*wrong[path.stem])).requirements())


def delays(p: Program):
    for k, w in enumerate(p.prog.words):
        for d in (-1, 1):
            if 0 <= (w >> 22 & 31) + d <= 31:
                yield k, d, [*p.prog.words[:k], w + (d << 22), *p.prog.words[k + 1:]]


@pytest.mark.parametrize("name", ["uart_tx", "ws2812_tx", "i2c_target", "spi_ctrl", "swd_ctrl", "ps2_device_tx"])
def test_every_delay_changed_by_one_tick_changes_the_report(name):
    """The exceptions are listed in ALLOWED: such a delay does not move any pin."""
    path = ROOT / "sw" / "firmware" / f"{name}.pasm"
    if not path.exists():
        pytest.skip(name)
    p = Program(source(path))
    want, missed, total = report(p), [], 0
    for k, d, words in delays(p):
        total += 1
        if report(Program(source(path), words=words)) == want:
            missed.append((k, d))
    print(f"{name}: {total} delays changed, {total - len(missed)} reported, not reported: {missed}")
    assert missed == ALLOWED.get(name, [])


ALLOWED = {
    "uart_tx": [(0, 1)],                                    # before the first pin event
    "ps2_device_tx": [(0, 1), (1, 1), (2, 1)],              # the same
    "spi_ctrl": [(18, 1), (19, 1), (20, 1)],                # only reached with LSB=1
    "i2c_target": [(k, 1) for k in (0, 1, 2)]               # before the first pin event
    + [(k, 1) for k in (25, *range(27, 33), 35, 36, *range(38, 43))],     # sampling code between two waits for SCL
}


def test_uart_requirements_catch_every_delay_of_the_bit_path():
    path = HERE / "examples" / "uart_tx.pasm"
    p = Program(source(path))
    first, last = p.prog.labels["next"] + 2, p.prog.labels["bit"] + 2
    for k, d, words in delays(p):
        if first <= k <= last and (k, d) != (last, -1):      # the stop bit has 60 clks to spare
            bad = Program(source(path), words=words)
            assert not all(r["ok"] for r in bad.requirements()), k


# -- known answers ------------------------------------------------------------------------------------------------------------
def test_fractional_divider_and_timeout():
    p = Program("""
.config { set_base=0 set_count=1 div=2.5 }
    set pindirs, 1
a:  set pins, 1
    setr tmr, 9
    wait 1 gpio 5 timeout late
late:
b:  set pins, 0 [3]
    jmp a
""")
    g = gap(p, "P0", "a", "b")
    assert g["cls"] == "bounded" and (g["min"], g["max"]) == (6, 30)
    assert (gap(p, "P0", "b", "a")["min"], gap(p, "P0", "b", "a")["max"]) == (11, 13)     # 1 clk of start slack below 3 clks a tick


def test_unknown_jump_is_reported():
    p = Program("in pins, 8\nmov pc, isr\n")
    assert p.unhandled and p.program_class() == "unknown"


# -- the static bounds against the model, on random programs -----------------------------------------------------------------
def test_addresses_wrap_at_256_words():
    """The address fields have 9 bits. A target of 256 + 2 is word 2, as in the engine, also in words that never run."""
    from lyrebird.engine import EngineConfig
    from lyrebird.isa import Instr, Op, decode, encode
    from lyrebird.asm import assemble
    cfg = replace(EngineConfig(), set_count=1, div_int=2)
    words = assemble("set pindirs, 1\nset pins, 1\nset pins, 0\njmp x-- 2\njmp 1\n").words
    lsb = encode(Instr(Op.JMP, args={"target": 1})) ^ encode(Instr(Op.JMP, args={"target": 0}))
    far = [w | lsb << 8 if decode(w).op == Op.JMP else w for w in words]
    assert [decode(w).args["target"] for w in far if decode(w).op == Op.JMP] == [258, 257]
    rnd = random.Random(5)
    junk = far + [rnd.getrandbits(32) for _ in range(256 - len(far))]
    want = Explorer(words, cfg).run()
    got = Explorer(junk, cfg).run()
    assert len(want.edges) == len(got.edges) and not got.unhandled


def test_restart_with_other_side_set_pins(tmp_path):
    """The old program leaves P4 high as a side-set pin. The first side-set of the new one, on P8, lets go of P4."""
    import json
    import subprocess
    code = f"""
import sys
sys.path[:0] = [{str(HERE)!r}, {str(ROOT / 'sw')!r}]
import pin_record
import test_pintiming
test_pintiming.two_programs()
pin_record.dump({str(tmp_path / 'r.json')!r})
"""
    subprocess.run([sys.executable, "-c", code], check=True)
    rec = json.loads((tmp_path / "r.json").read_text())
    second = [e for e in rec["epochs"] if e["start"]]
    assert len(second) == 1 and second[0]["start"][3] == 1 << 4 and [0, 1 << 4] in second[0]["sites"]
    for stray, want in ((1 << 4, 0), (0, 1)):
        second[0]["start"][3] = stray
        (tmp_path / "s.json").write_text(json.dumps(rec))
        r = subprocess.run([sys.executable, str(HERE / "compare.py"), str(tmp_path / "s.json")], capture_output=True, text=True)
        assert r.returncode == want, r.stdout[-3000:] + r.stderr[-3000:]


def two_programs() -> None:
    from lyrebird.asm import assemble
    from lyrebird.chip import Chip
    old = assemble(".side_set 1\n.config { side_base=4 set_base=4 set_count=1 div=2 }\nset pindirs, 1 side 1\n"
                   "l: jmp l side 1\n")
    new = assemble(".side_set 1\n.config { side_base=8 set_base=0 set_count=1 div=2 }\nl: set pins, 1 side 0\n"
                   "set pins, 0 side 1\njmp l side 0\n")
    run_random(Chip, old, random.Random(1), None, new)


def test_random_programs_against_the_model(tmp_path):
    import json
    import subprocess
    code = f"""
import sys
sys.path[:0] = [{str(HERE)!r}, {str(ROOT / 'sw')!r}]
import pin_record
import test_pintiming
test_pintiming.random_programs(pin_record, 150)
pin_record.dump({str(tmp_path / 'r.json')!r})
"""
    subprocess.run([sys.executable, "-c", code], check=True)
    rec = json.loads((tmp_path / "r.json").read_text())
    assert sum(len(e["gaps"]) for e in rec["epochs"]) > 300
    # small limits, so that the widening of registers is tested as well
    for shift, want in ((0, 0), (1, 1)):
        r = subprocess.run([sys.executable, str(HERE / "compare.py"), str(tmp_path / "r.json"), "--shift", str(shift),
                            "--caps", "60,120,40000"],
                           capture_output=True, text=True)
        assert r.returncode == want, r.stdout[-3000:] + r.stderr[-3000:]


def random_programs(rec, count: int) -> None:
    """Runs random branchy programs with waits, timeouts, FIFO traffic and side-set on the model, under the recorder."""
    from lyrebird.chip import Chip
    from lyrebird.asm import assemble
    rnd = random.Random(20261224)
    before = None
    for k in range(count):
        n = rnd.randint(8, 22)
        body = []
        for m in range(n):
            t = f"l{rnd.randrange(n)}"
            op = rnd.choice(["set pins, %d" % rnd.randrange(4), "set pindirs, %d" % rnd.randrange(4), "out pins, 1",
                             "out x, 2", "mov pins, x", "mov pins, null", "set y, %d" % rnd.randrange(6),
                             "set x, %d" % rnd.randrange(6), "jmp x-- " + t, "jmp y-- " + t, "jmp !x " + t, "jmp pin " + t,
                             "jmp " + t, "setr tmr, %d" % rnd.randrange(1, 30), "wait 1 gpio 5 timeout " + t,
                             "wait 0 gpio 5 timeout " + t, "wait 1 gpio 6", "pull block", "pull noblock", "nop",
                             "in pins, 3", "push noblock", "push block", "jmp osre " + t, "add x, 3", "sub y, 1"])
            side = f" side {rnd.randrange(2)}" if rnd.random() < 0.3 else ""
            body.append(f"l{m}: {op}{side}" + (f" [{rnd.randrange(4)}]" if rnd.random() < 0.4 else ""))
        div = rnd.choice([2, 2, 3, 5, "2.5", "3.25", "7.5"])
        prog = assemble(".side_set 1\n.config { side_base=3 set_base=0 set_count=2 out_base=0 out_count=2 in_base=5 "
                        f"jmp_pin=5 div={div} autopull={rnd.randrange(2)} pull_thresh={rnd.choice([8, 24, 32])} }}\n"
                        "set pindirs, 3 side 0\n" + "\n".join(body) + "\n")
        run_random(Chip, prog, rnd)
        if before and k % 3 == 0:
            # the same program after another one, with other side-set pins: a restart keeps the old pins and registers
            old = replace(before.config, side_base=rnd.randrange(3), side_count=rnd.randrange(1, 3))
            run_random(Chip, before, rnd, old, prog)
        before = prog


def run_random(Chip, prog, rnd, cfg=None, then=None) -> None:
    chip = Chip([cfg or prog.config])
    load(chip, prog)
    chip.ctrl(run=1)
    drive(chip, rnd)
    if then:
        chip.ctrl(halt=1)
        for _ in range(8):
            chip.step()
        load(chip, then)
        chip.engines[0].reconfigure(then.config)
        chip.ctrl(restart=1)
        chip.step()
        chip.ctrl(run=1)
        drive(chip, rnd)


def load(chip, prog) -> None:
    for a, w in enumerate(prog.words + [0] * (256 - len(prog.words))):
        chip.write_imem(0, a, w)
    chip.step()


def drive(chip, rnd) -> None:
    pins = 0
    for _ in range(3000):
        if rnd.random() < 0.05:
            pins ^= 1 << rnd.choice([5, 6])
        if rnd.random() < 0.03:
            chip.push_tx(0, rnd.getrandbits(32))
        if rnd.random() < 0.03:
            chip.pop_rx(0)
        chip.step(uio_in=pins)
