"""Stress scenarios for the line coder lockstep: the situations the uniform random stream rarely reaches.

Found by mutation testing (scripts/mutgen): flag W1C while a flag is set, RX line buffer overflow (no pops), long
runs of ones with the stuff length changed mid-stream (the ones counters saturate at 16), clear / rebuild while flags
and counters are non-zero, force release at every TX phase, TX underrun and buffer-full pushes. One scenario is a
few hundred clks drawn from a seeded `random.Random`; the RTL is compared with the model after every clk exactly as
in test_coder_lockstep (state, decoded bit, valid buffer bits).
"""
import os
import random

from hypothesis import given, settings, strategies as st

from coder_ref import SL_TABLE, LineRef
from test_coder_lockstep import cfg_from, check

HOLDS = [1, 2, 3, 5, 8, 13, 40, 200]
SL_LEN = sorted(set(SL_TABLE))


def _cfg(rng, old=None, sl_only=False, mode=None):
    a = rng.getrandbits(32)
    c = cfg_from(a) | 1 << 11
    if mode is not None:
        c = (c & ~3) | mode
    if sl_only and old is not None:
        sl = rng.choice(SL_LEN)
        c = (old & ~(15 << 6)) | sl << 6
    return c


def scenario(seed, n_clk=420):
    rng = random.Random(seed)
    hold = rng.choice(HOLDS)
    p_ntog = rng.choice([0, 0, 0.03, 0.15])
    p_tx = rng.choice([0.3, 0.9, 1, 1])
    p_rx = rng.choice([0.5, 0.95, 1, 1])
    p_push = rng.choice([0.02, 0.1, 0.3])
    p_pop = rng.choice([0, 0, 0.003, 0.05, 0.3])
    p_fc = rng.choice([0, 0.01, 0.05, 0.2])
    p_cfg = rng.choice([0.004, 0.02, 0.06])
    p_force = rng.choice([0, 0.01, 0.05])
    p_reb = rng.choice([0, 0.003, 0.01, 0.04, 0.12])
    p_clr = rng.choice([0, 0.002, 0.006, 0.03])
    ones_bias = rng.choice([0.5, 0.9, 1.0])
    mode = rng.choice([None, 0, 1, 2, 3])
    ref = LineRef()
    ins = [dict(clear=1)] * 2
    for _ in range(2):
        ref.step(dict(clear=1))
    exp = []
    tx_c, rx_c = _cfg(rng, mode=mode), _cfg(rng, mode=mode)
    for d in (dict(tx_cfg_we=1, tx_cfg_imm=tx_c, tx_tick=1), dict(rx_cfg_we=1, rx_cfg_imm=rx_c, rx_tick=1)):
        ins.append(d)
        exp.append(ref.step(d))
    p = rng.getrandbits(1)
    for _ in range(n_clk):
        d = {}
        if rng.random() < 1 / hold:
            p ^= 1
        d["p_in"] = p
        d["n_in"] = (1 - p) if rng.random() >= p_ntog else rng.getrandbits(1)
        d["tx_tick"] = int(rng.random() < p_tx)
        d["rx_tick"] = int(rng.random() < p_rx)
        if rng.random() < p_cfg:
            if rng.random() < 0.5:
                tx_c = _cfg(rng, tx_c, sl_only=rng.random() < 0.7, mode=mode)
                d.update(tx_cfg_we=1, tx_cfg_imm=tx_c)
            else:
                rx_c = _cfg(rng, rx_c, sl_only=rng.random() < 0.7, mode=mode)
                d.update(rx_cfg_we=1, rx_cfg_imm=rx_c)
        if rng.random() < p_push:
            room = 32 - len(ref.lp.ltx)
            nn = rng.choice([room, room, rng.randint(0, room)]) if room else 0
            data = 0
            for k in range(32):
                data |= int(rng.random() < ones_bias) << k
            d.update(push_en=1, push_n=nn, push_data=data)
        if rng.random() < p_pop and len(ref.lp.lrx):
            d.update(pop_en=1, pop_n=rng.choice([len(ref.lp.lrx), rng.randint(0, len(ref.lp.lrx))]))
        if rng.random() < p_fc:
            r = rng.getrandbits(3)
            d["flag_clr"] = r if rng.random() < 0.5 else 1 << rng.randrange(3)
            d["unf_clr"] = rng.getrandbits(1)
        if rng.random() < p_force:
            d.update(force_we=1, force_imm=rng.getrandbits(4))
        if rng.random() < p_reb:
            d.update(tx_tick=int(rng.random() < 0.8), rx_tick=int(rng.random() < 0.8))
            if rng.random() < 0.5:
                d["flag_clr"] = rng.getrandbits(3)
                d["unf_clr"] = rng.getrandbits(1)
            d.update(rebuild=1, tx_rebuild_cfg=_cfg(rng, mode=mode) & 0x7FF, rx_rebuild_cfg=_cfg(rng, mode=mode) & 0x7FF)
        if rng.random() < p_clr:
            d.update(clear=1, tx_tick=int(rng.random() < 0.8), rx_tick=int(rng.random() < 0.8))
        # operands the engine may drive while the enable is low: the RTL must ignore them
        if not d.get("push_en"):
            d.update(push_n=rng.getrandbits(6), push_data=rng.getrandbits(32))
        if not d.get("pop_en"):
            d["pop_n"] = rng.getrandbits(6)
        ins.append(d)
        exp.append(ref.step(d))
    return ins, exp


@settings(max_examples=int(os.environ.get("GAP_EXAMPLES", 150)), deadline=None, database=None)
@given(st.integers(0, 2**40))
def test_coder_gap_scenarios(seed):
    ins, exp = scenario(seed)
    check(ins, exp, seed & 0x7FFFFFFF)
