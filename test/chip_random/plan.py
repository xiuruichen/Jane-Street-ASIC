"""Campaign 1 stimulus.

Family B (forwarding, scoreboard): engine 0 echoes its TX words to its RX, or chains them into engine 1 (RX_DEST=1).
Engine 1 echoes its words to its RX and writes each word's low byte to P0-P7, strobing P13 after each one.
Before it chains, unchains or reloads, the host empties the engines with the procedure of docs/host.md ("Emptying an
engine before a change"): SPI commands and reads only, no model state.
The scoreboard knows which words each host push puts in front of the echo engines, in order. It checks the words the
host reads back and the strobed pin bytes against that list, from the RTL outputs only. The model is used only as a
flow-control oracle: the host never pushes into a full ring and never pops more than the ring holds.

While engine 0 is chained into engine 1 the host also pushes into engine 1 directly, so that engine 1's TX side has two
writers. Bit 8 of a word says which path it was sent on. The order of the words of one path is fixed; the two paths may
interleave in any way.
"""
from __future__ import annotations

import copy
import random

from lyrebird.asm import assemble
from lyrebird.regmap import config_words

from bench import (Bench, Frame, eng_reg, TX_BASE, TX_SIZE, RX_BASE, RX_SIZE, RX_DEST, PC, STATE, TX_COUNT, RX_COUNT,
                   G_ERR_FLAGS)
from run import read_words

ECHO0 = """
.config {{ div={div} }}
.wrap_target
    pull block
    mov isr, osr
    push block
.wrap
"""

ECHO1 = """
.config {{ out_base=0 out_count=8 set_base=13 set_count=1 div={div} }}
    mov osr, ~null
    out pindirs, 8
    set pindirs, 1
.wrap_target
    pull block
    mov isr, osr
    out pins, 8
    set pins, 1
    set pins, 0
    push block
.wrap
"""


def program(src: str, **kw):
    """Assemble, return (program words, EngineConfig). Words above the program are never executed (it ends in .wrap)."""
    prog = assemble(src.format(**kw))
    return list(prog.words), prog.config


def ring_layout(rng: random.Random) -> list[tuple[int, int]]:
    """Four rings (e0 TX, e0 RX, e1 TX, e1 RX) as (base, size), disjoint, size 0 = FIFO mode. Sizes include
    1, 2, 3, non-powers of two, and one ring that ends at word 512."""
    picks, cur = [], 0
    for _ in range(4):
        c = rng.random()
        if c < 0.12:
            size = rng.randint(1, 3)
        elif c < 0.25:
            size = rng.choice([5, 7, 13, 31])
        elif c < 0.35:
            size = 0
        else:
            size = rng.randint(4, 60)
        picks.append((cur, size))
        cur += size
    if picks[-1][1] and rng.random() < 0.5:
        size = picks[-1][1]
        picks[-1] = (512 - size, size)
    return picks


class FamilyB:
    """One family B run. Each push frame is tagged with the engine whose RX receives its echo (route)."""

    def __init__(self, seed: int, *, steps: int = 150, abort_p: float = 0.08, layout=None, div=None,
                 fixed_sck=None, guard: bool = False):
        self.seed = seed
        self.rng = random.Random(seed ^ 0x5EED)
        self.steps = steps
        self.abort_p = abort_p
        self.b = Bench(seed, peer_ui=self.rng.random() < 0.5, peer_uio=False, min_csn_high=1)
        self.chain = False
        self.drains = self.drain_rounds = 0
        self.guard = guard          # write all of DMEM first and read back every word outside the rings at the end
        self.guard_mem: list[int] = []
        self.guard_reads: list[Frame] = []
        self.word_no = 0
        self.sck = {} if fixed_sck is None else dict(sck_fixed=fixed_sck)
        self.layout = layout if layout is not None else ring_layout(self.rng)
        c = [2, 3, 4, 5]
        self.div = div if div is not None else {0: self.rng.choice(c + [23, 61]), 1: self.rng.choice(c)}
        self.fifo = {0: 2, 1: 2}    # FIFO depth of the chip
        # An engine holds no word only while it stalls on its `pull`, the first instruction of the loop. A stall on
        # `push` looks the same in `stalled`, and with a slow divider it lasts after a pop has made room.
        self.pull_at = {0: program(ECHO0, div=2)[1].wrap_bottom, 1: program(ECHO1, div=2)[1].wrap_bottom}
        self.b.idle(seed % 3)       # moves the whole run against the DMEM slot (clk count mod 3)
        if self.rng.random() < 0.5:
            self.b.ena_rng = random.Random(seed)

    # --- model oracle (flow control only) ---------------------------------
    def st(self, e: int) -> dict:
        fr = self.b.frames[-1] if self.b.frames else None   # model sees pins 2 clks late: wait for the
        if fr is not None and fr.rises and self.b.now - fr.rises[-1] < 4:   # last rise to commit
            self.b.idle(4 - (self.b.now - fr.rises[-1]))
        s = self.b.chip.snapshot()
        eng = s["engines"][e]
        tx, rx = s["rings"][e]
        pend = s["dmem_rd_pend"]
        return dict(rd_pend=int(pend is not None and pend[0] == e), tx_size=tx[1], tx_count=tx[4], rx_size=rx[1], rx_count=rx[4],
                    tx_fifo=len(eng["tx_fifo"]), rx_fifo=len(eng["rx_fifo"]),
                    waits=eng["stalled"] and eng["pc"] == self.pull_at[e], hostq=len(s["hostq"]),
                    pops=sum(1 for q in s["hostq"] if q[0] == "pop" and q[1] == e))

    def rx_avail(self, e: int) -> int:
        """Words a pop may ask for now. A ring pop still in hostq has not reached the ring yet, and a pop
        issued before it lands reads an empty result (0), so pops wait while any is pending."""
        s = self.st(e)
        if s["pops"]:
            return 0
        return s["rx_count"] if s["rx_size"] else s["rx_fifo"]

    def tx_space(self, e: int) -> int:
        s = self.st(e)
        if s["tx_size"]:
            return s["tx_size"] - s["tx_count"] - s["hostq"]
        return self.fifo[e] - s["tx_fifo"] - s["hostq"]

    def direct_space(self) -> int:
        """Words the host may push into engine 1 while engine 0 is chained into it: the words still inside
        engine 0 may arrive first, so each of them (and one the engine may hold in OSR or ISR) keeps its place."""
        s = self.st(0)
        held = 0 if s["waits"] and s["tx_fifo"] == 0 and s["rx_fifo"] == 0 else 1
        return self.tx_space(1) - s["tx_count"] - s["rd_pend"] - s["tx_fifo"] - s["rx_fifo"] - held

    # --- the host procedure "Emptying an engine before a change" of docs/host.md: SPI commands and reads only ------
    def host_reads(self, addr: int, n: int = 1) -> list[int]:
        """Register values as the host sees them on MISO. (In a run without lockstep errors these are the RTL's bits.)"""
        return read_words(self.b.exp, self.b.read_reg(addr, n, **self.sck))

    def pop_all(self, e: int) -> None:
        """Pop until engine e's RX side is empty. With a ring the count tells; without one, host_unf does."""
        b, unf = self.b, 1 << 8 + e
        if self.layout[2 * e + 1][1]:
            while n := self.host_reads(eng_reg(e, RX_COUNT))[0]:
                self.pop(e, min(n, self.rng.randint(1, 4)))
            return
        while True:
            b.write_reg(G_ERR_FLAGS, [unf], **self.sck)
            fr = b.rx_pop(e, 1, **self.sck)
            fr.unf_mask = unf
            fr.unf_read = b.read_reg(G_ERR_FLAGS, 1, **self.sck)     # the scoreboard drops the word if this says so
            if read_words(b.exp, fr.unf_read)[0] & unf:
                return

    def drain(self, e: int) -> None:
        """Leaves engine e halted with no word in its TX ring, FIFOs, OSR or ISR. Its RX words have been popped, or,
        while engine 0 is chained, are on their way into engine 1."""
        b = self.b
        for n in range(5000):
            for k in (0, 1):
                if not (self.chain and k == 0):
                    self.pop_all(k)             # an engine that cannot push does not get back to its `pull`
            if self.host_reads(eng_reg(e, TX_COUNT))[0]:
                continue
            b.idle(2 * self.div[e] + 8)         # the last word has left the ring: let `pull` run once more
            b.ctrl(halt=1 << e, **self.sck)
            pc = self.host_reads(eng_reg(e, PC))[0]
            if pc == self.pull_at[e] and self.host_reads(eng_reg(e, STATE))[0] & 2:
                if not (self.chain and e == 0):
                    self.pop_all(e)
                self.drain_rounds += n
                return
            b.ctrl(run=1 << e, **self.sck)
        raise RuntimeError(f"seed {self.seed}: engine {e} did not get empty")

    def settle_all(self) -> None:
        """Empty both engines and leave them halted. The end is checked against the model, which is not used to wait."""
        self.drain(0)
        self.drain(1)
        if self.chain:          # up to two words were still in engine 0's RX FIFO
            self.b.ctrl(run=2, **self.sck)
            self.drain(1)
        self.drains += 1
        for e in (0, 1):
            s, eng = self.st(e), self.b.chip.engines[e]
            left = {k: s[k] for k in ("rd_pend", "tx_count", "tx_fifo", "rx_count", "rx_fifo", "hostq") if s[k]}
            if left or not s["waits"]:
                raise RuntimeError(f"seed {self.seed}: the host procedure left a word in engine {e}: {left} pc {eng.pc}")

    # --- host ops -------------------------------------------------------------
    def _abort(self, total: int) -> dict:
        if self.rng.random() < self.abort_p:
            return dict(abort_at=self.rng.randint(0, total - 1))
        return {}

    def push(self, e: int, n: int, **kw) -> Frame:
        words = []
        for _ in range(n):
            self.word_no += 1
            words.append(self.rng.getrandbits(23) << 9 | e << 8 | self.word_no & 0xFF)
        fr = self.b.tx_push(e, words, **self._abort(8 * (2 + 4 * n)), **self.sck, **kw)
        fr.route = 1 if (e == 1 or self.chain) else 0
        return fr

    def pop(self, e: int, n: int) -> Frame:
        return self.b.rx_pop(e, n, **self._abort(8 * 3 + 32 * n))

    def set_chain(self, on: bool) -> None:
        self.settle_all()
        self.b.write_reg(eng_reg(0, RX_DEST), [1 if on else 0xF])
        self.b.ctrl(run=3)
        self.chain = on

    def reload_e1(self) -> None:
        self.settle_all()
        b = self.b
        b.ctrl(run=1)
        words, _ = program(ECHO1, div=self.div[1])
        b.write_imem(1, 0, words)
        b.ctrl(restart=2)
        b.ctrl(run=2)

    # --- run -------------------------------------------------------------------
    def setup(self) -> None:
        b = self.b
        b.ctrl(halt=3)
        if self.guard:
            self.guard_mem = [self.rng.getrandbits(32) for _ in range(512)]
            b.write_dmem(0, self.guard_mem, sck_fixed=(2, 2))
        w0, c0 = program(ECHO0, div=self.div[0])
        w1, c1 = program(ECHO1, div=self.div[1])
        b.write_imem(0, 0, w0)
        b.write_imem(1, 0, w1)
        for e, cfg in ((0, c0), (1, c1)):
            for off, val in config_words(cfg):
                b.write_reg(eng_reg(e, off), [val])
        for idx, (base, size) in enumerate(self.layout):
            e = idx // 2
            r_base, r_size = (TX_BASE, TX_SIZE) if idx % 2 == 0 else (RX_BASE, RX_SIZE)
            b.write_reg(eng_reg(e, r_base), [base])
            b.write_reg(eng_reg(e, r_size), [size])
        b.ctrl(run=3)

    def read_guard(self) -> None:
        """Read every DMEM word that belongs to no ring."""
        used = {a for base, size in self.layout for a in range(base, base + size)}
        a = 0
        while a < 512:
            n = 0
            while a + n < 512 and a + n not in used:
                n += 1
            if n:
                fr = self.b.read_dmem(a, n, sck_fixed=(2, 2))
                fr.addr = a
                self.guard_reads.append(fr)
            a += n + 1

    def run_sweep(self, trials: int) -> Bench:
        """Engine 0 chained into engine 1's TX FIFO (no TX ring): in every trial the host push into engine 1 is placed
        within 3 clks of the clk in which engine 0's word is moved, so that some trials land both in the same clk.
        A copy of the model run ahead gives that clk."""
        self.setup()
        self.set_chain(True)
        b = self.b
        self.both = 0
        for i in range(trials):
            self.push(0, 1)
            ahead = copy.deepcopy(b.chip)
            t = 0
            while not ahead.engines[1].tx_fifo:
                ahead.step(64 | b.ui_hold, 0)
                t += 1
                if t > 5000:
                    raise RuntimeError("sweep: engine 0's word was not moved")
            # last SCK rise of a 6-byte frame: lead 2, then low 2 and high 2 per bit; commit 2 clks later
            wait = t - 1 - (2 + 2 + 4 * 47 + 2) + i % 7 - 3
            if wait < 0:
                raise RuntimeError("sweep: engine 0 is too fast")
            b.idle(wait)
            n0 = len(b.chip.engines[1].tx_fifo)

            def probe(chip):
                nonlocal n0
                n = len(chip.engines[1].tx_fifo)
                self.both += n - n0 == 2
                n0 = n
            b.probe = probe
            self.push(1, 1, lead=2)
            b.probe = None
            self.settle_all()
            b.ctrl(run=3)
        b.idle(20)
        return b

    def run(self) -> Bench:
        self.setup()
        rng, b = self.rng, self.b
        for _ in range(self.steps):
            r = rng.random()
            if r < 0.42:
                e = rng.choice([0, 1])
                space = self.direct_space() if self.chain and e == 1 else self.tx_space(e)
                if space > 0:
                    self.push(e, rng.randint(1, min(space, 4)))
            elif r < 0.74:
                e = rng.choice([0, 1])
                if e == 0 and self.chain:
                    continue
                n_av = self.rx_avail(e)
                if n_av:
                    self.pop(e, rng.randint(1, min(n_av, 4)))
            elif r < 0.80:
                self.set_chain(not self.chain)
            elif r < 0.83:
                self.reload_e1()
            else:
                b.idle(rng.choice([0, 1, 2, 5, 30, 120]))
        self.settle_all()
        if self.chain:
            self.set_chain(False)
            self.settle_all()
        if self.guard:
            self.read_guard()
        b.idle(20)
        return b

