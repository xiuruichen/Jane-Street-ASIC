"""dmem_rings RTL vs the model Dmem (sw/lyrebird/dmem.py), cycle by cycle, at N=2 and N=3.

The engines' FIFOs are fake (deques the test mutates before each serve, like the engines would); the RTL sees the same
post-step views. Random ring configs (small sizes for wraparound/full/empty, bases anywhere), rx_dest chaining, engine
RX pushes / TX pops, and host traffic (dwr, drd, peek, push, pop, commit, flush, set_ring, result drain) during engine
traffic. Compared every clk: engine pops/pushes with words, host ack/ovf/unf/result, DMEM writes, slot, slot_prio,
in-flight reads, every ring pointer.
"""
import os
import sys
from collections import deque
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parent / "dmem"))
from lyrebird.dmem import Dmem  # noqa: E402
from dmem_proc import proc  # noqa: E402

M32 = 0xFFFFFFFF
SIZES = [0, 1, 2, 3, 4, 5, 8, 16, 33, 255, 256, 257, 300, 511, 512]  # must match test_dmem_deep.SIZES (prefix encodes with it)
KIND = {"dwr": 1, "drd": 2, "peek": 3, "push": 4, "pop": 5}


class Rec(deque):
    def __init__(self):
        super().__init__()
        self.log = []

    def append(self, w):
        self.log.append(("a", w))
        super().append(w)

    def popleft(self):
        w = super().popleft()
        self.log.append(("p", w))
        return w


class Cfg:
    def __init__(self, depth):
        self.fifo_depth = depth


class Eng:
    def __init__(self, depth):
        self.tx_fifo, self.rx_fifo, self.cfg = Rec(), Rec(), Cfg(depth)


class Chip:
    def __init__(self, n, depths):
        self.n = n
        self.engines = [Eng(d) for d in depths]
        self.host_ovf = [False] * n
        self.host_unf = [False] * n


class D(Dmem):
    def __init__(self, chip):
        self.pushed = []
        super().__init__(chip)

    def rq_push(self, word, ok=True):
        self.pushed.append((word, ok))
        super().rq_push(word, ok)


def word(a, k):
    return (a * 2654435761 + k * 40503 + 12345) & M32


def one_hot(n, es):
    return sum(1 << e for e in es)


def run(n, events, depths, rates, seed, peek_max=6):
    """peek_max: peek index is x % peek_max (default 6, the random stream); directed sweeps pass 512."""
    chip = Chip(n, depths)
    dm = D(chip)
    ins, exp = [dict(clear=1)] * 2, []
    for cyc, (a, b, c, d) in enumerate(events):
        engs = chip.engines
        # --- engines step (before serve)
        for e in range(n):
            r = (a >> (8 * e)) & 255
            if r % rates[0] == 0 and len(engs[e].rx_fifo) < depths[e]:
                engs[e].rx_fifo.append(word(b, e + 7 * cyc))
            if (r >> 4) % rates[1] == 0 and engs[e].tx_fifo:
                engs[e].tx_fifo.popleft()
        for g in engs:
            g.tx_fifo.log.clear()
            g.rx_fifo.log.clear()
        # --- RTL inputs (state before serve, post engine step)
        i = dict(rx_ne=sum(1 << e for e in range(n) if engs[e].rx_fifo),
                 tx_room1=sum(1 << e for e in range(n) if len(engs[e].tx_fifo) < depths[e]),
                 tx_room2=sum(1 << e for e in range(n) if len(engs[e].tx_fifo) + 1 < depths[e]))
        i["rx_head"] = sum((engs[e].rx_fifo[0] if engs[e].rx_fifo else 0) << (32 * e) for e in range(n))
        for nm, rings, w in (("tx", dm.tx, 9), ("rx", dm.rx, 9)):
            i[f"{nm}_base"] = sum(rings[e].base << (9 * e) for e in range(n))
            i[f"{nm}_size"] = sum(rings[e].size << (10 * e) for e in range(n))
        i["rx_dest"] = sum(dm.rx_dest[e] << (4 * e) for e in range(n))
        req = dm.hostq[0] if dm.hostq else None
        if req:
            i["host_kind"] = KIND[req[0]]
            if req[0] == "dwr":
                i["host_a"], i["host_w"] = req[1], req[2]
            elif req[0] == "drd":
                i["host_a"] = req[1]
            elif req[0] == "peek":
                i["host_e"], i["host_a"] = req[1], req[2]
            else:
                i["host_e"], i["host_w"] = req[1], (req[2] if req[0] == "push" else 0)
        i["host_rq_room"] = int(dm.rq_room())
        # --- model serve
        rdp = dm.rd_pend
        hq, pend = len(dm.hostq), dm.host_pend
        chip.host_ovf = [False] * n
        chip.host_unf = [False] * n
        dm.pushed.clear()
        dm.serve(cyc)
        e_ = dict(
            rx_pop=sum(1 << e for e in range(n) if any(k == "p" for k, _ in engs[e].rx_fifo.log)),
            host_ack=int(len(dm.hostq) < hq), ovf=chip.host_ovf[:], unf=chip.host_unf[:],
            wr=dm.wr, res=dm.pushed[:], land=rdp, chain={})
        for e in range(n):
            ap = [w for k, w in engs[e].tx_fifo.log if k == "a"]
            if rdp and rdp[0] == e:
                assert ap and ap[0] == rdp[1]
                ap = ap[1:]
            assert len(ap) <= 1
            if ap:
                e_["chain"][e] = ap[0]
        # --- host / config phase (fixed order: set_ring, commit, flush)
        s_tx = s_rx = com = fl = 0
        for ops in (c & 0xFFFF, c >> 16):
            op, x = ops & 15, ops >> 4
            e = x % n
            if op == 5:
                dm.enqueue(("dwr", d % 512, word(d, 1)))
            elif op == 6:
                dm.enqueue(("drd", d % 600))
            elif op == 7:
                dm.enqueue(("peek", e, x % peek_max))
            elif op == 8:
                dm.enqueue(("push", e, word(d, 2)))
            elif op == 9:
                dm.enqueue(("pop", e))
            elif op in (10, 11):
                size = SIZES[(x >> 3) % len(SIZES)]
                base = (d >> 8) % (513 - size) if size else (d >> 8) % 512  # base 512 (size 0) does not fit the 9-bit port
                if op == 10:
                    s_tx |= 1 << e
                else:
                    s_rx |= 1 << e
                pend = ("tx" if op == 10 else "rx", e, base, size)
                dm.set_ring(pend[1], pend[0], pend[2], pend[3]) if False else None
                i.setdefault("_sets", []).append(pend)
            elif op == 12:
                com |= 1 << e
            elif op == 13 and (x & 3) == 0:
                fl |= 1 << e
            elif op == 14:
                dest = 0xF if (x & 3) == 0 else (e + 1 + (x >> 2) % (n - 1)) % n
                dm.rx_dest[e] = dest
            elif op == 15:
                dm.host_result()
        for kind, e, base, size in i.pop("_sets", []):
            dm.set_ring(e, kind, base, size)
        for e in range(n):
            if com >> e & 1:
                dm.commit_rx(e)
        for e in range(n):
            if fl >> e & 1:
                dm.flush_tx(e)
        i.update(set_tx=s_tx, set_rx=s_rx, commit_rx=com, flush_tx=fl)
        ins.append(i)
        e_["post"] = dict(
            slot_q=(cyc + 1) % (n + 1), prio_q=sum(dm.prio[e] << e for e in range(n)),
            rdp=dm.rd_pend, hp=dm.host_pend is not None,
            tx_cnt_o=sum(dm.tx[e].count << (10 * e) for e in range(n)),
            rx_cnt_o=sum(dm.rx[e].count << (10 * e) for e in range(n)),
            tx_head_o=sum(dm.tx[e].head << (9 * e) for e in range(n)),
            tx_tail_o=sum(dm.tx[e].tail << (9 * e) for e in range(n)),
            rx_head_o=sum(dm.rx[e].head << (9 * e) for e in range(n)),
            rx_tail_o=sum(dm.rx[e].tail << (9 * e) for e in range(n)))
        exp.append(e_)
    outs = proc(n).run(ins, seed)[2:]
    for cyc, (e_, (pre, post)) in enumerate(zip(exp, outs)):
        ctx = f"n={n} clk {cyc}"
        assert pre["rx_pop"] == e_["rx_pop"], ctx + " rx_pop"
        land = e_["land"]
        assert pre["tx_land"] == (1 << land[0] if land else 0), ctx + " tx_land"
        if land:
            assert pre["ram_q"] == land[1], ctx + " land word"
        assert pre["tx_chain"] == sum(1 << e for e in e_["chain"]), ctx + " tx_chain"
        for e, w in e_["chain"].items():
            assert pre["chain_w"] == w, ctx + " chain word"
        assert pre["host_ack"] == e_["host_ack"], ctx + " host_ack"
        assert pre["host_ovf_set"] == sum(int(x) << k for k, x in enumerate(e_["ovf"])), ctx + " ovf"
        assert pre["host_unf_set"] == sum(int(x) << k for k, x in enumerate(e_["unf"])), ctx + " unf"
        res = e_["res"]
        assert pre["res_valid"] == len(res), ctx + " res_valid"
        if res:
            assert (pre["res_ok"], pre["res_word"]) == (int(res[0][1]), res[0][0]), ctx + f" res {res}"
        wr = e_["wr"]
        assert pre["ram_en"] & pre["ram_we"] == int(wr is not None), ctx + f" write {wr}"
        if wr:
            assert (pre["ram_addr"], pre["ram_wdata"]) == wr, ctx + " write addr/data"
        p = e_["post"]
        for k in ("slot_q", "prio_q", "tx_cnt_o", "rx_cnt_o", "tx_head_o", "tx_tail_o", "rx_head_o", "rx_tail_o"):
            assert post[k] == p[k], ctx + f" {k}: rtl {post[k]:#x} model {p[k]:#x}"
        assert post["rdp_valid"] == int(p["rdp"] is not None), ctx + " rdp"
        if p["rdp"]:
            assert post["rdp_e"] == p["rdp"][0], ctx + " rdp_e"
        assert post["hp_valid"] == int(p["hp"]), ctx + " hp"


EV = st.tuples(st.integers(0, 2**24 - 1), st.integers(0, M32), st.integers(0, M32), st.integers(0, M32))


@pytest.mark.parametrize("n", [2, 3])
def test_dmem_random_lockstep(n):
    @settings(max_examples=int(os.environ.get("DMEM_EXAMPLES", 500)), deadline=None)
    @given(st.lists(EV, min_size=30, max_size=140), st.lists(st.sampled_from([2, 4]), min_size=n, max_size=n),
           st.tuples(st.sampled_from([1, 2, 3, 6]), st.sampled_from([1, 2, 3, 6])), st.integers(0, 2**31))
    def inner(events, depths, rates, seed):
        run(n, events, depths, rates, seed)

    inner()
