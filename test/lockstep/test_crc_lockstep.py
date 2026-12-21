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

OPS = st.sampled_from(["step", "step", "step", "step", "load", "write", "rewrite", "rewrite_hi", "bank", "nop"])


@st.composite
def streams(draw):
    width = draw(st.integers(1, 32))
    mask = (1 << width) - 1
    val = st.one_of(st.integers(0, M32), st.integers(0, mask), st.sampled_from([0, mask, 1, mask >> 1]))
    first = []
    for bank in (0, 1):
        w = width if bank == 0 else draw(st.integers(1, 16))
        first += [
            ("write", bank, 0, w | draw(st.integers(0, 1)) << 8 | draw(st.integers(0, 1)) << 9 | draw(st.integers(0, 3)) << 6),
            ("write", bank, 1, draw(val)), ("write", bank, 2, draw(val)), ("write", bank, 3, draw(val)),
            ("write", bank, 4, draw(val))]
    first += [("load", 0, 0, 0), ("bank", 1, 0, 0), ("load", 0, 0, 0), ("bank", 0, 0, 0)]
    n = draw(st.integers(20, 120))
    ev = []
    for _ in range(n):
        k = draw(OPS)
        bank = draw(st.integers(0, 1))
        if k == "step":
            ev.append(("step", 0, 0, draw(st.integers(0, 1))))
        elif k == "write":
            sel = draw(st.integers(0, 4))
            v = draw(st.integers(1, 16 if bank else 32)) | draw(st.integers(0, 3)) << 8 if sel == 0 else draw(val)
            ev.append(("write", bank, sel, v))
        elif k in ("rewrite", "rewrite_hi"):
            ev.append((k, bank, draw(st.integers(0, 4)), draw(st.integers(0, M32))))
        elif k == "bank":
            ev.append(("bank", bank, 0, 0))
        else:
            ev.append((k, 0, draw(st.integers(0, 7)), 0))
    return first + ev, draw(st.integers(0, 2**31))


def run_stream(events, seed):
    refs = [CrcRef(0), CrcRef(1)]
    ins = [dict(clear=1)] * 2
    plan = []
    sel, abank, wbank = 0, 0, 0
    for kind, bank, a, b in events:
        d = {}
        if kind in ("write", "rewrite", "rewrite_hi"):
            wbank, sel, ref = bank, a, refs[bank]
            if kind == "write":
                v = b
            else:
                cur = ref.raw["ctl" if sel == 0 else ("poly", "init", "xorout", "residue")[sel - 1]]
                v = cur
                if kind == "rewrite_hi" and sel > 0:
                    v = cur ^ (b & ~((1 << ref.cfg.width) - 1) & M32)
            d = dict(crc_cfg_we=1, crc_wbank=wbank, crc_sel=sel, crc_wdata=v)
            ref.write(sel, v)
        elif kind == "bank":
            abank = bank
        elif kind == "load":
            refs[abank].crc.reset()
            d = dict(crc_load=1)
        elif kind == "step":
            refs[abank].crc.feed_bit(b)
            d = dict(crc_step=1, crc_bit=b)
        else:
            wbank, sel = bank, a % 8
        d.update(crc_abank=abank, crc_sel=sel, crc_wbank=wbank)
        ins.append(d)
        act = refs[abank].crc
        plan.append(((kind, bank, a, b), refs[0].crc.raw, refs[1].crc.raw, act.ok(), act.value(),
                     refs[wbank].rdata(sel)))
    outs = proc().run(ins, seed)
    for i, ((desc, ra, rb, ok, val, rd), (pre, post)) in enumerate(zip(plan, outs[2:])):
        got = (post["crc_a"], post["crc_b"], post["crc_ok"], post["crc_result"], post["crc_rdata"])
        want = (ra, rb, int(ok), val, rd)
        assert got == want, f"clk {i} {desc}: rtl {got} model {want}"


@settings(max_examples=int(os.environ.get("CODER_EXAMPLES", 500)), deadline=None)
@given(streams())
def test_crc_random_lockstep(arg):
    run_stream(*arg[:1], arg[1])


def test_crc_reset_state():
    ref = CrcRef()
    outs = proc().run([dict(clear=1)] * 2 + [dict(crc_sel=s) for s in range(6)], 7)
    for s, (pre, post) in enumerate(outs[2:]):
        assert (post["crc_a"], post["crc_ok"], post["crc_result"], post["crc_rdata"]) == (0, 0, 0, ref.rdata(s))


def test_crc_inert_bank_never_ok():
    random.seed(3)
    ins = [dict(clear=1)] * 2 + [dict(crc_step=1, crc_bit=random.randint(0, 1)) for _ in range(64)]
    outs = proc().run(ins, 5)
    assert all(post["crc_ok"] == 0 and post["crc_a"] == 0 for _, post in outs[2:])
