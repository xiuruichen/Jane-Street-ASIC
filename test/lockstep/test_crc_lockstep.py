"""CRC bank RTL vs the Python Crc model, cycle by cycle (standalone wrapper, see test/lockstep/coder/).

Random widths, polynomials, init, xorout, residue, refin/refout and random op streams (host config writes with the
reload-on-masked-change rule, CRC RESET, one data bit per clk). Compared after every clk: raw register, CRC_OK,
value() and the raw read-back of the selected config register.
"""
import random

import os

from hypothesis import given, settings, strategies as st

from crc_ref import M32, CrcRef, cfg_writes
from proc import proc

OPS = st.sampled_from(["step", "step", "step", "step", "load", "write", "rewrite", "rewrite_hi", "nop"])


@st.composite
def streams(draw):
    width = draw(st.integers(1, 32))
    mask = (1 << width) - 1
    val = st.one_of(st.integers(0, M32), st.integers(0, mask), st.sampled_from([0, mask, 1, mask >> 1]))
    first = [
        ("write", 0, width | draw(st.integers(0, 1)) << 8 | draw(st.integers(0, 1)) << 9 | draw(st.integers(0, 3)) << 6),
        ("write", 1, draw(val)), ("write", 2, draw(val)), ("write", 3, draw(val)), ("write", 4, draw(val)),
        ("load", 0, 0),
    ]
    n = draw(st.integers(20, 120))
    ev = []
    for _ in range(n):
        k = draw(OPS)
        if k == "step":
            ev.append(("step", 0, draw(st.integers(0, 1))))
        elif k == "write":
            sel = draw(st.integers(0, 4))
            v = draw(st.integers(1, 32)) | draw(st.integers(0, 3)) << 8 if sel == 0 else draw(val)
            ev.append(("write", sel, v))
        elif k in ("rewrite", "rewrite_hi"):
            ev.append((k, draw(st.integers(0, 4)), draw(st.integers(0, M32))))
        else:
            ev.append((k, draw(st.integers(0, 7)), 0))
    return first + ev, draw(st.integers(0, 2**31))


def run_stream(events, seed):
    ref = CrcRef()
    ins = [dict(clear=1)] * 2
    plan = []  # per clk: (event) after the 2 clear clks
    sel = 0
    for ev in events:
        kind, a, b = ev
        d = {}
        if kind == "write":
            sel = a
            d = dict(crc_cfg_we=1, crc_sel=sel, crc_wdata=b)
        elif kind in ("rewrite", "rewrite_hi"):
            sel = a
            cur = ref.raw["ctl" if sel == 0 else ("poly", "init", "xorout", "residue")[sel - 1]]
            # rewrite the same raw value, or (hi) the same value with bits above the width flipped
            v = cur
            if kind == "rewrite_hi" and sel > 0:
                v = cur ^ (b & ~((1 << ref.cfg.width) - 1) & M32)
            d = dict(crc_cfg_we=1, crc_sel=sel, crc_wdata=v)
            kind, b = "write", v
        elif kind == "load":
            d = dict(crc_load=1, crc_sel=sel)
        elif kind == "step":
            d = dict(crc_step=1, crc_bit=b, crc_sel=sel)
        else:
            sel = a % 8
            d = dict(crc_sel=sel)
        plan.append((kind, sel, b))
        ins.append(d)
        # model
        if kind == "write":
            ref.write(sel, b)
        elif kind == "load":
            ref.crc.reset()
        elif kind == "step":
            ref.crc.feed_bit(b)
        plan[-1] = (plan[-1], ref.crc.raw, ref.crc.ok(), ref.crc.value(), ref.rdata(sel))
    outs = proc().run(ins, seed)
    for i, ((desc, raw, ok, val, rd), (pre, post)) in enumerate(zip(plan, outs[2:])):
        got = (post["crc"], post["crc_ok"], post["crc_result"], post["crc_rdata"])
        assert got == (raw, int(ok), val, rd), f"clk {i} {desc}: rtl {got} model {(raw, int(ok), val, rd)}"


@settings(max_examples=int(os.environ.get("CODER_EXAMPLES", 500)), deadline=None)
@given(streams())
def test_crc_random_lockstep(arg):
    run_stream(*arg[:1], arg[1])


def test_crc_reset_state():
    ref = CrcRef()
    outs = proc().run([dict(clear=1)] * 2 + [dict(crc_sel=s) for s in range(6)], 7)
    for s, (pre, post) in enumerate(outs[2:]):
        assert (post["crc"], post["crc_ok"], post["crc_result"], post["crc_rdata"]) == (0, 0, 0, ref.rdata(s))


def test_crc_inert_bank_never_ok():
    random.seed(3)
    ins = [dict(clear=1)] * 2 + [dict(crc_step=1, crc_bit=random.randint(0, 1)) for _ in range(64)]
    outs = proc().run(ins, 5)
    assert all(post["crc_ok"] == 0 and post["crc"] == 0 for _, post in outs[2:])
