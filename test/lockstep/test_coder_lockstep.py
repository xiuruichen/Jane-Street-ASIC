"""line_tx / line_rx RTL vs the model LinePort, cycle by cycle (standalone wrapper, see test/lockstep/coder/).

Random coder configs (mode, invert, idle, stuff_len, diff, enable), queued line forces, pushes of random bit runs
(biased to 1s so stuffing triggers), RX pins (biased to hold so NRZI/stuff errors and both-low occur), RX pops,
host rebuilds, flag W1C and resets. Compared after every clk: every TX/RX state field the model exposes, the
decoded RX bit in the clk it is produced, and the valid bits of both line buffers.
"""
import os

from hypothesis import given, settings, strategies as st

from coder_ref import SL_TABLE, LineRef, mask_view
from proc import proc

KINDS = ["none"] * 6 + ["tx_cfg"] * 4 + ["force"] * 3 + ["push"] * 6 + ["rx_cfg"] * 3 + ["pop"] * 3 + \
        ["rebuild", "flagclr", "flagclr", "clear"]
EV = st.tuples(st.sampled_from(KINDS), st.integers(0, 2**32 - 1), st.integers(0, 2**32 - 1),
               st.integers(0, 255), st.integers(0, 255))


def cfg_from(a: int, force_en: bool = False) -> int:
    mode = a & 3
    en = ((a >> 11) & 3) != 0
    return (mode | (a >> 4 & 1) << 4 | (a >> 5 & 1) << 5 | SL_TABLE[(a >> 6) & 15] << 6 | (a >> 10 & 1) << 10
            | int(en) << 11)


def first_cfg(a: int) -> int:
    return cfg_from(a) | 1 << 11


def build(events, seed_cfg_tx, seed_cfg_rx, hold=0, popmod=1):
    """Resolve raw events against the model; returns (ins, expected list)."""
    ref = LineRef()
    ins = [dict(clear=1)] * 2
    for _ in range(2):
        ref.step(dict(clear=1))
    exp = []
    last_p = 0
    pre = [dict(tx_cfg_we=1, tx_cfg_imm=first_cfg(seed_cfg_tx), tx_tick=1),
           dict(rx_cfg_we=1, rx_cfg_imm=first_cfg(seed_cfg_rx), rx_tick=1)]
    steps = [(d, 0) for d in pre] + [(None, e) for e in events]
    for d0, e in steps:
        if d0 is not None:
            d = dict(d0)
        else:
            kind, a, b, c, t = e
            d = dict(tx_tick=int(t & 7 != 0), rx_tick=int(t >> 3 & 7 != 0))
            flip = ((b >> 28) & ((1 << (2 + 2 * hold)) - 1)) == 0
            last_p ^= int(flip)
            d["p_in"] = last_p
            r = (a >> 24) & 15
            d["n_in"] = (1 - last_p) if r < 13 else (r & 1)
            if kind == "tx_cfg":
                d.update(tx_cfg_we=1, tx_cfg_imm=cfg_from(a))
            elif kind == "force":
                d.update(force_we=1, force_imm=a & 15)
            elif kind == "push":
                room = 32 - len(ref.lp.ltx)
                n = (b % (room + 1))
                form = c & 3
                data = a if form == 0 else (a | b if form == 1 else (0xFFFFFFFF if form == 2 else a | b | (a >> 1)))
                d.update(push_en=1, push_n=n, push_data=data & 0xFFFFFFFF)
            elif kind == "rx_cfg":
                d.update(rx_cfg_we=1, rx_cfg_imm=cfg_from(a))
            elif kind == "pop":
                if c % popmod == 0:
                    d.update(pop_en=1, pop_n=b % (len(ref.lp.lrx) + 1))
            elif kind == "rebuild":
                d.update(rebuild=1, tx_rebuild_cfg=cfg_from(a) & 0x7FF, rx_rebuild_cfg=cfg_from(b) & 0x7FF)
            elif kind == "flagclr":
                d.update(unf_clr=c & 1, flag_clr=(c >> 1) & 7)
            elif kind == "clear":
                d.update(clear=1)
        bit, ex = ref.step(d)
        ins.append(d)
        exp.append((bit, ex))
    return ins, exp


def check(ins, exp, seed):
    outs = proc().run(ins, seed)[2:]
    for i, ((bit, ex), (pre, post)) in enumerate(zip(exp, outs)):
        got, want = mask_view(post, ex)
        assert got == want, f"clk {i} {ins[2 + i]}: " + ", ".join(
            f"{k}: rtl {got[k]:#x} model {want[k]:#x}" for k in want if got[k] != want[k])
        want_valid = bit is not None
        assert (pre["dec_valid"], pre["dec_bit"] if want_valid else 0) == (int(want_valid), bit or 0), \
            f"clk {i} {ins[2 + i]}: decoded bit rtl {pre['dec_valid']}/{pre['dec_bit']} model {bit}"


@settings(max_examples=int(os.environ.get("CODER_EXAMPLES", 500)), deadline=None)
@given(st.lists(EV, min_size=30, max_size=160), st.integers(0, 2**32 - 1), st.integers(0, 2**32 - 1),
       st.integers(0, 2**31), st.integers(0, 2), st.sampled_from([1, 1, 7, 255]))
def test_coder_random_lockstep(events, ctx, crx, seed, hold, popmod):
    ins, exp = build(events, ctx, crx, hold, popmod)
    check(ins, exp, seed)


def lockstep_ins(ins_in, seed):
    """Run explicit per-clk inputs (after the 2 clear clks) against the model; returns the RTL post-edge outputs."""
    ref = LineRef()
    ins = [dict(clear=1)] * 2 + list(ins_in)
    for _ in range(2):
        ref.step(dict(clear=1))
    exp = [ref.step(d) for d in ins_in]
    check(ins, exp, seed)
    return [post for _, post in proc().run(ins, seed)[2:]]
