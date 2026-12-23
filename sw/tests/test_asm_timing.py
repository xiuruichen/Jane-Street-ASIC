"""pasm --timing: the analyzer's numbers equal the cycle counts measured on the Python model."""
from __future__ import annotations

import json
import math

import pytest
from fw_helpers import FW, fw_source
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from lyrebird.asm import assemble
from lyrebird.asm.__main__ import main
from lyrebird.asm.timing import Timing
from lyrebird.engine import Engine

SET = settings(max_examples=60, deadline=None,
               suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])


@pytest.mark.parametrize("branches", [6, 7])
def test_cycle_budget(branches, tmp_path, capsys):
    # Equal-cost diamonds: 64 paths fit exactly, 128 cannot be certified.
    src = f"; .timing head = {3 * branches + 1} tick\nhead:\n"
    for n in range(branches):
        src += f" jmp !y alt{n}\n nop\n jmp join{n}\nalt{n}: nop [1]\njoin{n}:\n"
    f = tmp_path / "paths.pasm"
    f.write_text(src + " jmp head\n")
    rc = main([str(f), "--timing-json"])
    data = json.loads(capsys.readouterr().out)
    assert rc == (0 if branches == 6 else 2)
    assert data["ok"] == (branches == 6)
    if branches == 7:
        assert "incomplete" in data["checks"][0]["error"]
        assert data["loops"][0]["ticks_max"] is None


def test_step_limit_does_not_fall_back_to_block(monkeypatch):
    monkeypatch.setattr("lyrebird.asm.timing.STEP_LIMIT", 1)
    src = "; .timing head = 1 tick\nhead: nop\ntail: jmp head\n"
    timing = Timing(assemble(src), src)
    assert not timing.to_dict()["ok"]
    assert "bounds unknown" in timing.report()
    assert "FAIL" in timing.report()


class Rec(Engine):
    """Engine that logs every instruction execution: (clk, tick#, pc, stalled-on-entry)."""

    def __init__(self, *a, **k):
        self.log: list[tuple[int, int, int, bool]] = []
        self.nticks = self.clk = 0
        super().__init__(*a, **k)

    def _tick(self, pins, irq):
        self.nticks += 1
        super()._tick(pins, irq)

    def _exec(self, pins, irq):
        self.log.append((self.clk, self.nticks, self.pc, self.stalled))
        super()._exec(pins, irq)


def run(prog, *, pins=0, until_pc=None, extra=2, max_clks=200_000, acc=None, feed=None, setup=None):
    """Step Rec clk by clk. Stop ``extra`` executions after ``until_pc`` first starts."""
    e = Rec(prog.config, prog.words)
    e.fw = 0  # preloaded: no startup refetch block (a deferred tick would be caught up early)
    if acc is not None:
        e.divider.acc = acc % max(e.divider.period, 1)
    if setup:
        setup(e)
    seen = None
    for c in range(max_clks):
        e.clk = c
        if feed:
            feed(e)
        e.step(pins, 0)
        starts = [r for r in e.log if not r[3]]
        if until_pc is not None and seen is None and starts and starts[-1][2] == until_pc:
            seen = len(starts)
        if seen is not None and len(starts) >= seen + extra:
            break
    else:
        if until_pc is not None:
            raise AssertionError("did not reach the stop pc")
    return e


def starts_of(e):
    return [r for r in e.log if not r[3]]


def check_blocks(T: Timing, e: Rec) -> int:
    """Every completed block visit: measured ticks == analyzer ticks, clks within bounds
    (equal for an integer divider). Returns the number of visits checked."""
    s = starts_of(e)
    n = 0
    for j, r in enumerate(s):
        b = T.blocks.get(r[2])
        if not b or b.stalls:   # stall-free blocks only
            continue
        cnt = b.end - b.start + 1
        if j + cnt >= len(s):
            continue
        assert [x[2] for x in s[j:j + cnt]] == list(range(b.start, b.end + 1))
        nxt = s[j + cnt]
        assert nxt[1] - r[1] == b.ticks, (b, r, nxt)
        ex, lo, hi = T.clks(b.ticks)
        d = nxt[0] - r[0]
        assert lo <= d <= hi, (b, d, lo, hi)
        if ex.denominator == 1:
            assert d == ex
        n += 1
    return n


# ---------------------------------------------------------------- generators
DIVS = st.one_of(st.tuples(st.integers(2, 9), st.just(0)),
                 st.tuples(st.integers(2, 9), st.integers(1, 255)))
DEL = st.integers(0, 9)
PLAIN = ["set x, {k}", "set y, {k}", "nop", "mov x, y", "mov y, ~x", "add x, {k}", "xor y, 5",
         "set pins, 1", "setr matchv, {k}", "in null, 3", "sub y, 1", "irq set 1", "crc reset"]
CONDS = ["", "!x", "!y", "x!=y", "x--", "y--", "pin"]


def cfg(div) -> str:
    return f".config {{ div_int={div[0]} div_frac={div[1]} }}\n"


@st.composite
def straight(draw):
    n = draw(st.integers(1, 10))
    lines = []
    for i in range(n):
        lines.append(f"L{i}:")
        if draw(st.booleans()) and i < n - 1 and draw(st.integers(0, 3)) == 0:
            tgt = draw(st.integers(i + 1, n))
            lines.append(f"    jmp {draw(st.sampled_from(CONDS))} L{tgt} [{draw(DEL)}]".replace("jmp  ", "jmp "))
        else:
            op = draw(st.sampled_from(PLAIN)).format(k=draw(st.integers(0, 9)))
            lines.append(f"    {op} [{draw(DEL)}]")
    lines += [f"L{n}:", "end: jmp end"]
    return "\n".join(lines), n


@given(straight(), DIVS, st.integers(0, 5000))
@SET
def test_blocks_match_model(prog_n, div, acc):
    body, _ = prog_n
    src = cfg(div) + body
    prog = assemble(src)
    T = Timing(prog, src)
    e = run(prog, until_pc=prog.labels["end"], extra=4, acc=acc)
    assert check_blocks(T, e) >= 1


@st.composite
def counted(draw):
    nb = draw(st.integers(1, 4))
    diamond = draw(st.booleans())
    lines = [f"    set x, {draw(st.integers(0, 6))}", f"    set y, {draw(st.integers(0, 1))}",
             f"    nop [{draw(DEL)}]", "head:"]
    for _ in range(nb):
        lines.append(f"    {draw(st.sampled_from(PLAIN[2:3] + ['mov y, y', 'set pins, 1', 'in null, 2']))} [{draw(DEL)}]")
    if diamond:
        lines += [f"    jmp !y els [{draw(DEL)}]", f"    nop [{draw(DEL)}]", f"    jmp join [{draw(DEL)}]",
                  f"els: nop [{draw(DEL)}]", "join:"]
    lines += [f"    jmp x-- head [{draw(DEL)}]", "done: jmp done"]
    return "\n".join(lines)


@given(counted(), DIVS, st.integers(0, 5000))
@SET
def test_counted_loops_match_model(body, div, acc):
    src = cfg(div) + body
    prog = assemble(src)
    T = Timing(prog, src)
    h = prog.labels["head"]
    (L,) = [lp for lp in T.loops if lp["header"] == h]
    assert L["counted"] and L["counted"]["entry_values"] is not None
    e = run(prog, until_pc=prog.labels["done"], extra=2, acc=acc)
    s = starts_of(e)
    visits = [r for r in s if r[2] == h]
    cyc = {c["ticks"] for c in L["cycles"]}
    for a, b in zip(visits, visits[1:]):
        t = b[1] - a[1]
        assert t in cyc
        ex, lo, hi = T.clks(t)
        assert lo <= b[0] - a[0] <= hi
        if ex.denominator == 1:
            assert b[0] - a[0] == ex
    done = next(r for r in s if r[2] == prog.labels["done"])
    tot = done[1] - visits[0][1]
    assert tot in L["counted"]["total_ticks"]
    _, lo, hi = T.clks(tot)
    assert lo <= done[0] - visits[0][0] <= hi
    check_blocks(T, e)


@given(st.integers(0, 40), st.integers(0, 6), st.integers(0, 5), st.integers(0, 4), DIVS)
@SET
def test_wait_timeout_worst_case(n, d_setr, nops, d_wait, div):
    src = (cfg(div) + f"    setr tmr, {n} [{d_setr}]\n" + "    nop [1]\n" * nops +
           f"    wait 1 pin 0 timeout alt [{d_wait}]\n    jmp end\nalt: nop\nend: jmp end\n")
    prog = assemble(src)
    T = Timing(prog, src)
    (s,) = [x for x in T.stalls if x["timeout"]]
    assert s["timeout"]["tmr_known"]
    e = run(prog, until_pc=prog.labels["alt"], extra=1)
    st_ = starts_of(e)
    w = next(r for r in st_ if r[2] == s["pc"])
    a = next(r for r in st_ if r[2] == prog.labels["alt"])
    assert a[1] - w[1] == s["timeout"]["worst_ticks"]
    _, lo, hi = T.clks(a[1] - w[1])
    assert lo <= a[0] - w[0] <= hi
    # the stalled instruction really stalled: delay not consumed during the stall
    assert any(r[3] for r in e.log) or n == 0 or s["timeout"]["tmr_bound"] == 0


def test_unknown_tmr_is_flagged():
    src = ".config { div=1 }\n wait 1 pin 0 timeout t\n t: jmp t\n"
    T = Timing(assemble(src), src)
    s = T.stalls[0]["timeout"]
    assert not s["tmr_known"] and s["tmr_bound"] == 65535


def test_stall_list_and_symbolic_count():
    src = (".config { div=2 }\n pull block\n set x, 4\n l: nop [1]\n jmp x-- l\n wait 1 irq 0\n"
           " push block\n")
    T = Timing(assemble(src), src)
    kinds = [s["kind"] for s in T.stalls]
    assert kinds == ["blocking PULL", "WAIT", "blocking PUSH"]
    assert all(s["bound"] == "unbounded unless timeout" for s in T.stalls)
    (L,) = T.loops
    assert L["counted"]["passes"] == "X+1" and L["counted"]["total_ticks"] == [15]
    src2 = ".config { div=2 }\n l: nop\n jmp x-- l\n nop\n"
    (L2,) = Timing(assemble(src2), src2).loops
    assert L2["counted"]["entry_values"] is None and L2["counted"]["passes"] == "X+1"


# ---------------------------------------------------------------- real firmware
def fw(name, **defs):
    src = fw_source(name)
    prog = assemble(src, defines=defs or None)
    return src, prog, Timing(prog, src, defs)


def topup(word, depth=2):
    def f(e):
        if len(e.tx_fifo) < depth:
            e.tx_fifo.append(word)
    return f


def drain(inner=None):
    def f(e):
        e.rx_fifo.clear()
        if inner:
            inner(e)
    return f


def intervals(e, pc, body):
    """(ticks, clks) between consecutive visits of ``pc`` that stay inside the loop body
    and do not stall."""
    out, prev = [], None
    for r in e.log:
        if r[3] or r[2] not in body:
            prev = None
        if r[3]:
            continue
        if r[2] == pc:
            if prev:
                out.append((r[1] - prev[1], r[0] - prev[0]))
            prev = r
    return out


@pytest.mark.parametrize("name,label,pins,feed,clks,setup", [
    ("uart_tx.pasm", "bit", 0, topup(0x55), 6000, None),
    ("uart_rx.pasm", "bit", 0, drain(), 6000, None),
    ("ws2812_tx.pasm", "bitloop", 0, topup(0xA5C3F100), 6000, None),
    ("spi_ctrl.pasm", "L_out", 0, drain(topup(0xA5)), 3000, None),
    ("i2c_ctrl.pasm", "wbit", 0b11, drain(topup(0x1A5)), 20000, None),
    ("ethernet_tx.pasm", "poll", 0, None, 3000, None),
    ("ethernet_tx.pasm", "gap", 0, None, 3000,
     lambda e: (setattr(e, "pc", 56), setattr(e, "x", 6))),
])
@pytest.mark.parametrize("acc", [0, 77, 1500])
def test_firmware_loops_match_model(name, label, pins, feed, clks, setup, acc):
    src, prog, T = fw(name)
    pc = prog.labels[label]
    e = run(prog, pins=pins, max_clks=clks, acc=acc, feed=feed, setup=setup)
    body = {p for lp in T.loops if lp["header"] == pc for b in lp["body"]
            for p in range(T.blocks[b].start, T.blocks[b].end + 1)}
    iv = intervals(e, pc, body)
    assert len(iv) >= 5, "loop did not run"
    cyc = {c["ticks"] for lp in T.loops if lp["header"] == pc for c in lp["cycles"]}
    assert cyc
    for t, c in iv:
        assert t in cyc
        ex, lo, hi = T.clks(t)
        assert lo <= c <= hi
        if ex.denominator == 1:
            assert c == ex
    check_blocks(T, e)


def test_ws2812_fractional_blocks_bounded_loop_exact():
    _, prog, T = fw("ws2812_tx.pasm")
    assert T.P == 1920
    b = T.blocks[prog.labels["do_one"]]
    assert T.clks(b.ticks)[1:] == (22, 23)
    (L,) = T.loops
    assert L["clks_per_iter_min"] == L["clks_per_iter_max"] == 75.0
    assert all(c["clks_min"] == c["clks_max"] == 75 for c in L["cycles"])


def test_i2c_wbit_and_rbit_cycles():
    _, prog, T = fw("i2c_ctrl.pasm")
    by = {tuple(lp["labels"]): lp for lp in T.loops}
    assert by[("wbit",)]["cycles"][0]["ticks"] == 20     # TLOW + THIGH
    assert by[("rbit",)]["cycles"][0]["ticks"] == 21     # reported to the firmware owner, not fixed here


def test_uart_tx_counted_total_matches_model():
    _, prog, T = fw("uart_tx.pasm")
    (L,) = [x for x in T.loops if x["labels"] == ["bit"]]
    assert L["counted"]["total_ticks"] == [16]
    e = run(prog, until_pc=7, extra=1, feed=topup(0x55))
    s = starts_of(e)
    a = next(r for r in s if r[2] == prog.labels["bit"])
    b = next(r for r in s if r[2] == 7)
    assert b[1] - a[1] == 16 and b[0] - a[0] == 480


# ---------------------------------------------------------------- directives / CLI
def test_firmware_directives_hold():
    n = 0
    for p in sorted(FW.glob("*.pasm")):
        if ".timing" not in p.read_text():
            continue
        assert main([str(p), "--timing"]) == 0, p.name
        n += 1
    assert n >= 6


GOOD = """.config { div=7.5 }
; .timing per = 10 tick
; .timing per = 75 clk ±0.5% at per
; .timing per = 1.25 us at per
.wrap_target
per: nop [4]
 nop [4]
.wrap
"""


def test_directive_pass_fail_and_exit_code(tmp_path, capsys):
    f = tmp_path / "g.pasm"
    f.write_text(GOOD, encoding="utf-8")
    assert main([str(f), "--timing"]) == 0
    f.write_text(GOOD.replace("= 75 clk", "= 80 clk"), encoding="utf-8")
    assert main([str(f), "--timing"]) == 2
    assert "FAIL" in capsys.readouterr().out
    f.write_text(GOOD.replace("; .timing per = 10 tick", "; .timing per = 9 tick"), encoding="utf-8")
    assert main([str(f), "--timing"]) == 2
    f.write_text(GOOD + "; .timing nope = 1 clk\n", encoding="utf-8")
    assert main([str(f), "--timing"]) == 2
    f.write_text(GOOD.replace("; .timing per = 10 tick", "; .timing per = 5 clk +-x"), encoding="utf-8")
    assert main([str(f), "--timing"]) == 2


def test_directive_ignored_without_flag_and_symbols(tmp_path, capsys):
    f = tmp_path / "s.pasm"
    f.write_text(".define N 3\n.config { div=4 }\n; .timing l = N*2*4 clk\nl: nop [N-1]\n jmp l [N-1]\n",
                 encoding="utf-8")
    assert main([str(f)]) == 0
    assert main([str(f), "--timing"]) == 0
    assert main([str(f), "--timing", "-D", "N=4"]) == 0
    capsys.readouterr()
    assert main([str(f), "--timing", "-D", "N=5"]) == 0


def test_json_mode_and_text_snippet(tmp_path, capsys):
    f = tmp_path / "j.pasm"
    f.write_text(".config { div=7.5 }\n set x, 3\nl: nop [2]\n jmp x-- l\n", encoding="utf-8")
    assert main([str(f), "--timing-json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["divider"]["fractional"] and d["ok"]
    (lp,) = d["loops"]
    assert lp["counted"]["total_ticks"] == [16] and lp["ticks_min"] == 4
    assert math.isclose(lp["clks_per_iter_min"], 30.0)
    assert main([str(f), "--timing"]) == 0
    out = capsys.readouterr().out
    assert "FRACTIONAL" in out and "counted (x--)" in out and "passes = X+1 (X at entry: 3)" in out
