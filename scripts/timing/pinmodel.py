"""Abstract execution of one assembled program for the static pin-timing checker (docs/verification/pin-timing.md).

``Explorer(words, cfg).run()`` builds a graph of abstract engine states. A state holds what the tool knows about the engine
when an instruction starts: pc, ranges for X, Y and TMR, shift counters, known bits of the pin latches, the divider and the
line-port modes. An edge starts at the tick at which its source state executes; it carries the pin events of that tick and the
time to its destination. The semantics follow sw/lyrebird/engine.py, engine_ops.py, engine_line.py and divider.py; whatever
is not known is widened, never guessed, and what is not handled is listed in ``Explorer.unhandled``.

An event is a tick at which a pin can change:
  * side-set, SET PINS, SET PINDIRS and MOV from NULL: a tick at which the visible pin (0, 1 or not driven) changes;
  * OUT and other MOV to PINS or PINDIRS: every execution, whether or not the data repeats the old value, because the data is
    what the program is there to send. Pins that are not driven do not count;
  * CFG CODER_TX: when a pin passes to the line coder or back.
The bits that the line coder itself sends are not events. They are a separate track: they change only on ticks.
"""
from __future__ import annotations

import sys
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "sw") not in sys.path:
    sys.path.insert(0, str(ROOT / "sw"))

from lyrebird.engine_line import _tx_cfg                                                                      # noqa: E402
from lyrebird.isa import (CfgSel, Cond, CrcOp, InSrc, Instr, MovOp, MovReg, Op, OutDst, SetDst, SetrDst,       # noqa: E402
                          WaitSrc, check_reserved, decode)

M32 = 0xFFFFFFFF
M16 = 0xFFFF
TOP = (0, M32)
TMR_TOP = (0, M16)
SMALL = 1024            # a data-dependent range above this is treated as "any value"
PC_CAP = 3000           # abstract states per instruction before a register is widened
TMR_CAP = 40_000        # the same when the states differ mostly in a counting TMR
TOTAL_CAP = 400_000     # abstract states per program before the tool gives up
MIN_P = 512

# fields of a state
PC, X, Y, TMR, OSR, OSRC, ISR, ISRC, OUTK, OUTV, OEK, OEV, SIDE, DIVI, DIVF, MODES = range(16)
# fields of MODES
TXEN, TXIMM, RXEN, RESYNC, CRCEN, FORCE, PEND = range(7)
# Value of SIDE after a restart with another side_base or side_count: the last side-set of the old program still holds pins
# high that are no side pins any more (PinCfg.stray), until the first side-set of the new one.
STRAY = -1

EARLY = 256             # label offset: side-set event of an instruction that then stalls

EXT_CONDS = {Cond.PIN, Cond.NOT_PIN, Cond.RX_BOTH_LOW, Cond.STUFF_ERR, Cond.LRX_AVAIL}


def spread(v: int, base: int, n: int) -> int:
    out = 0
    for k in range(n):
        out |= (v >> k & 1) << ((base + k) % 16)
    return out


def decode_word(raw: int) -> Instr:
    """As Engine._exec: a reserved encoding runs as MOV Y,Y with the delay and side fields of the word."""
    try:
        i = decode(raw)
        check_reserved(i)
        # the address fields have 9 bits, the program memory has 256 words
        return Instr(i.op, delay=i.delay, side=i.side,
                     args={k: v & 255 if k in ("alt", "target", "base") else v for k, v in i.args.items()})
    except ValueError:
        return Instr(Op.MOV, delay=raw >> 22 & 31, side=raw >> 18 & 15, args=dict(dst=MovReg.Y, op=0, src=MovReg.Y))


class PinCfg:
    """Pin mapping of one engine configuration, shared by the static tool and the recorder."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.smask = spread(M16, cfg.side_base, cfg.side_count)
        self.side = [spread(v & ((1 << min(cfg.side_count, 16)) - 1), cfg.side_base, cfg.side_count) for v in range(16)]
        self.stray = 0          # see STRAY
        self._lm: dict[int, int] = {}

    def line_mask(self, txen: int, tximm: int) -> int:
        if not txen:
            return 0
        if tximm not in self._lm:
            m = 1 << self.cfg.out_base
            if _tx_cfg(tximm).diff:
                m |= 1 << ((self.cfg.out_base + 1) % 16)
            self._lm[tximm] = m
        return self._lm[tximm]

    def write_info(self, i: Instr) -> tuple[int, bool, bool]:
        """(mask of written latch bits, writes direction, is a data slot) of an instruction."""
        c = self.cfg
        if i.op == Op.SET and i.args["dst"] in (SetDst.PINS, SetDst.PINDIRS):
            return spread(M16, c.set_base, c.set_count), i.args["dst"] == SetDst.PINDIRS, False
        if i.op == Op.OUT and i.args["dst"] in (OutDst.PINS, OutDst.PINDIRS):
            return spread(M16, c.out_base, c.out_count), i.args["dst"] == OutDst.PINDIRS, True
        if i.op == Op.MOV and i.args["dst"] in (MovReg.PINS, MovReg.PINDIRS):
            return (spread(M16, c.out_base, c.out_count), i.args["dst"] == MovReg.PINDIRS,
                    i.args["src"] != MovReg.NULL)
        return 0, False, False

    def events(self, pre: tuple, post: tuple, lm0: int, lm1: int, written: int = 0, dirs: bool = False,
               slot: bool = False) -> tuple[int, int]:
        """(pins that have an event, pins that may have one). ``pre`` and ``post`` are (outk, outv, oek, oev, side)."""
        ho = lm0 ^ lm1
        if pre == post and not written:
            return ho, 0
        sm = self.smask
        ok0, ov0, ek0, ev0, s0 = pre
        ok1, ov1, ek1, ev1, s1 = post
        touched = written | (sm if s0 != s1 else 0)
        if self.stray and STRAY in (s0, s1):
            if s0 != s1:
                touched |= self.stray
            if s0 == STRAY:
                ok0, ov0, s0 = ok0 | self.stray, ov0 | self.stray, None
            if s1 == STRAY:
                ok1, ov1, s1 = ok1 | self.stray, ov1 | self.stray, None
        # effective latches: side pins override
        ok0, ov0 = ok0 | sm, (ov0 & ~sm) | (s0 or 0)
        ok1, ov1 = ok1 | sm, (ov1 & ~sm) | (s1 or 0)
        if s0 is not None:
            ek0, ev0 = ek0 | sm, ev0 | sm
        if s1 is not None:
            ek1, ev1 = ek1 | sm, ev1 | sm
        ek = ek0 & ek1
        differ = ek & (ev0 ^ ev1)
        driven = ek & ev0 & ev1
        differ |= driven & ok0 & ok1 & (ov0 ^ ov1)
        same = ek & ~ev0 & ~ev1 | driven & ok0 & ok1 & ~(ov0 ^ ov1)
        maybe = touched & ~differ & ~same & M16
        if slot:
            w = written & ~sm
            if dirs:
                differ |= w
            else:
                differ |= w & ek1 & ev1
                maybe |= w & ~ek1
                differ &= ~(w & ek1 & ~ev1)
            maybe &= ~differ
        lm = lm0 | lm1
        return (differ & ~lm | ho) & M16, maybe & ~lm & M16


class Edge:
    __slots__ = ("src", "dst", "label", "must", "may", "anchor", "lo", "hi", "clo", "chi", "why", "host", "ticks", "inf")

    def __init__(self, src, dst, label, must, may, anchor, ticks, period, res, floor_p, why, host=False, inf=""):
        self.src, self.dst, self.label, self.must, self.may = src, dst, label, must, may
        self.anchor = anchor           # cause of the wait or outside event that ends at the start of this edge
        tlo, thi = ticks
        self.ticks = ticks
        lo_p = floor_p(period)
        # 1 + ceil(((P - (P >> 1)) - 128) / 256) clks after a resync edge right behind a tick
        res_p = (1 + max(1, -((period >> 1) + 128 - period) + 255 >> 8)) * 256 if res else lo_p
        self.lo = tlo * min(lo_p, res_p)
        self.hi = None if thi is None or res else thi * period
        self.clo = tlo * lo_p
        self.chi = None if thi is None else thi * period
        self.why = why                 # frozenset of reasons for a branch or an open wait on this edge
        self.host = host               # a wait for the host: left out of the undisturbed view
        self.inf = ("resync " if res else "") + inf


def _norm(lo: int, hi: int) -> tuple[int, int]:
    if lo == hi or hi <= SMALL:
        return (lo, hi)
    return (lo if lo else 0, hi) if hi - lo <= SMALL else TOP


def _dec(t: tuple[int, int], k: int) -> tuple[int, int]:
    return (max(t[0] - k, 0), max(t[1] - k, 0))


def _bits(hi: int) -> int:
    return (1 << hi.bit_length()) - 1


NONE = frozenset()


class Explorer:
    def __init__(self, words, cfg, start=None):
        self.cfg = cfg
        self.pins = PinCfg(cfg)
        self.pins.stray = start[3] if start and len(start) > 3 else 0
        self.ins = [decode_word(w) for w in (list(words) + [0] * 256)[:256]]
        self.winfo = [self.pins.write_info(i) for i in self.ins]
        self.unhandled: list[str] = []
        self.widened: set[int] = set()
        self.gave_up = False
        self.index: dict[tuple, int] = {}
        self.nodes: list[tuple | None] = []
        self.edges: list[Edge] = []
        self.wide_at: dict[int, set[int]] = {}
        self.per_pc: dict[int, list[tuple]] = {}
        self.queue: deque[int] = deque()
        # periods in use: with resync and a fraction, sums of ticks are rounded down tick by tick (safe)
        fracs = {cfg.div_frac} | {i.args["imm"] & 255 for i in self.ins
                                  if i.op == Op.CFG and i.args["sel"] == CfgSel.DIV_FRAC}
        res = cfg.resync & 15 or any(i.op == Op.CFG and i.args["sel"] == CfgSel.RESYNC and i.args["imm"] & 15
                                     for i in self.ins)
        self.slack = 0      # clks that may be missing at the start of a run (see Divider and the pipelined fetch)
        if any(fracs):
            sm = start[1] if start else None
            p0 = max((sm[0] * 256 + sm[1]) if sm else cfg.div_int * 256 + cfg.div_frac, MIN_P)
            self.slack = 1 if p0 < 768 else 0
        self.floor_p = (lambda p: p >> 8 << 8) if res and any(fracs) else (lambda p: p)
        self.start = start
        self.live = self._liveness()

    # -- values that nothing reads any more are forgotten, so that states which differ only in them become one ------------
    def _next(self, pc: int) -> int:
        c = self.cfg
        return c.wrap_bottom if c.wrap_en and pc == c.wrap_top else (pc + 1) % 256

    def _liveness(self) -> list[set[int]]:
        ins, c = self.ins, self.cfg
        succ, always = [], set()
        for pc, i in enumerate(ins):
            a, nx = i.args, self._next(pc)
            if i.op == Op.JMP:
                succ.append([a["target"] % 256] + ([nx] if a["cond"] != Cond.ALWAYS else []))
            elif i.op == Op.JTAB:
                succ.append([(a["base"] + k) % 256 for k in range(1 << (a["width"] or 8))])
            elif i.op == Op.WAIT and a["timeout_en"]:
                succ.append([nx, a["alt"]])
            elif i.op == Op.OUT and a["dst"] == OutDst.PC or i.op == Op.MOV and a["dst"] == MovReg.PC:
                succ.append(list(range(256)))
            else:
                succ.append([nx])
            if i.op == Op.JMP and a["cond"] == Cond.OSRE or i.op == Op.PUSHPULL and a["dir"] and a["if_fullempty"]:
                always.add(OSRC)
            if i.op == Op.JMP and a["cond"] == Cond.ISRF or i.op == Op.PUSHPULL and not a["dir"] and a["if_fullempty"]:
                always.add(ISRC)
        if c.autopull:
            always.add(OSRC)
        if c.autopush:
            always.add(ISRC)
        live = [set(always) for _ in ins]
        pred: list[list[int]] = [[] for _ in ins]
        for pc, t in enumerate(succ):
            for x in set(t):
                pred[x].append(pc)
        todo = deque(range(255, -1, -1))
        while todo:
            pc = todo.popleft()
            after = set().union(*(live[t] for t in succ[pc]))
            now = self._live_before(ins[pc], after) | always
            if now != live[pc]:
                live[pc] = now
                todo.extend(pred[pc])
        return live

    @staticmethod
    def _live_before(i: Instr, after: set[int]) -> set[int]:
        a, op, v = i.args, i.op, set(after)
        if op == Op.JMP:
            v |= {Cond.NOT_X: {X}, Cond.X_DEC: {X}, Cond.NOT_Y: {Y}, Cond.Y_DEC: {Y}, Cond.X_NE_Y: {X, Y},
                  Cond.TMR_Z: {TMR}}.get(a["cond"], set())
        elif op == Op.WAIT:
            if a["timeout_en"]:
                v.add(TMR)
        elif op == Op.IN:
            if ISR in after:
                v |= {InSrc.X: {X}, InSrc.Y: {Y}, InSrc.OSR: {OSR}}.get(a["src"], set())
        elif op == Op.OUT:
            r = {OutDst.X: X, OutDst.Y: Y, OutDst.ISR: ISR}.get(a["dst"])
            if a["dst"] in (OutDst.PINS, OutDst.PINDIRS, OutDst.PC) or r in after:
                v.add(OSR)
            v.discard(r)
            if r is not None and OSR in after or r in after:
                v.add(OSR)
        elif op == Op.PUSHPULL:
            v.discard(OSR if a["dir"] else ISR)
        elif op == Op.MOV:
            r = {MovReg.X: X, MovReg.Y: Y, MovReg.ISR: ISR, MovReg.OSR: OSR}
            d = r.get(a["dst"])
            v.discard(d)
            if d in after or a["dst"] in (MovReg.PINS, MovReg.PINDIRS, MovReg.PC):
                v |= {r[a["src"]]} if a["src"] in r else set()
        elif op == Op.SET:
            v.discard({SetDst.X: X, SetDst.Y: Y}.get(a["dst"]))
        elif op == Op.SETR:
            if a["dst"] == SetrDst.TMR:
                v.discard(TMR)
        elif op == Op.JTAB:
            v.add(ISR)
        elif op in (Op.ADD, Op.SUB, Op.AND, Op.OR, Op.XOR) and (Y if a["dst"] else X) in after and a["use_reg"]:
            v.add(X if a["dst"] else Y)
        return v

    # -- states ---------------------------------------------------------------------------------------------------------
    def initial(self) -> tuple:
        c = self.cfg
        if self.start is None:      # after reset and a program load: everything is zero
            modes = (0, c.coder_tx.to_cfg() & 0x7FF, 0, c.resync, 0, 0, 0)
            return (0, (0, 0), (0, 0), (0, 0), 0, 32, 0, 0, M16, 0, M16, 0, None, c.div_int, c.div_frac, modes)
        div, modes = self.start[1:3]    # restarted: registers and latches hold anything, the modes are known
        side = STRAY if self.pins.stray else None
        return (0, TOP, TOP, TMR_TOP, None, None, None, None, 0, 0, 0, 0, side, div[0], div[1], tuple(modes) + (33 * 256,))

    def node(self, st: tuple) -> int:
        k = self.index.get(st)
        if k is not None:
            return k
        pc = st[PC]
        wide = self.wide_at.get(pc)
        if wide:
            st = self._widen(st, wide)
            k = self.index.get(st)
            if k is not None:
                return k
        seen = self.per_pc.setdefault(pc, [])
        if len(seen) >= PC_CAP * (1 + len(wide or ())) and len(seen) % (PC_CAP // 6) == 0 and self._too_many(seen, wide or ()):
            wide = self.wide_at.setdefault(pc, set())
            rest = [f for f in (TMR, X, Y, OSR, ISR, OSRC, ISRC, MODES) if f not in wide]
            if rest:
                f = max(rest, key=lambda f: len({s[f] for s in seen}))
                wide.add(f)
                self.widened.add(f)
                st = self._widen(st, wide)
                k = self.index.get(st)
                if k is not None:
                    return k
        k = len(self.nodes)
        if k >= TOTAL_CAP:
            self.gave_up = True
            return 0
        self.index[st] = k
        self.nodes.append(st)
        seen.append(st)
        self.queue.append(k)
        return k

    @staticmethod
    def _too_many(seen: list[tuple], wide) -> bool:
        return len(seen) >= TMR_CAP or TMR in wide or len({s[TMR] for s in seen}) < 0.4 * len(seen)

    @staticmethod
    def _widen(st: tuple, wide: set[int]) -> tuple:
        s = list(st)
        for f in wide:
            if f == MODES:
                s[f] = s[f][:PEND] + ((33 * 256) if s[f][PEND] else 0,)
            else:
                s[f] = {X: TOP, Y: TOP, TMR: TMR_TOP}.get(f)
        return tuple(s)

    # -- run --------------------------------------------------------------------------------------------------------------
    def run(self) -> "Explorer":
        self.nodes, self.index = [], {}
        self.node(self.initial())
        while self.queue and not self.gave_up:
            n = self.queue.popleft()
            self._expand(n, self.nodes[n])
        if self.gave_up:
            self.unhandled.append(f"more than {TOTAL_CAP} abstract states")
        return self

    def _period(self, s) -> int:
        return max(s[DIVI] * 256 + s[DIVF], MIN_P)

    def _res(self, s) -> bool:
        m = s[MODES]
        return bool(m[RESYNC] & 15 and m[RXEN] and not m[TXEN])

    def _lm(self, s) -> int:
        return self.pins.line_mask(s[MODES][TXEN], s[MODES][TXIMM])

    def _emit(self, n, pre, start, comp, npc, *, stall=None, cause="", anchor="", why=NONE, early=EARLY, d=None,
              t_adj=0):
        """One outcome of the instruction at node ``n``. ``pre``: state before it; ``start``: with its side-set applied;
        ``comp``: a list state after completion (TMR as seen on the completion tick). ``stall``: (min, max or None) ticks."""
        pc = pre[PC]
        i = self.ins[pc]
        d = i.delay if d is None else d
        w, dirs, slot = self.winfo[pc]
        post = list(comp)
        post[PC] = npc % 256
        post[TMR] = _dec(post[TMR], 1 + d - t_adj)
        p1 = self._period(post)
        res1 = self._res(post)
        lo_t = Edge(0, 0, 0, 0, 0, "", (1 + d, 1 + d), p1, res1, self.floor_p, NONE).lo
        if post[MODES][PEND]:
            m = post[MODES]
            post[MODES] = m[:PEND] + (max(0, m[PEND] - lo_t),)
        live = self.live[post[PC]]
        for f, top in ((X, TOP), (Y, TOP), (TMR, TMR_TOP), (OSR, None), (ISR, None), (OSRC, None), (ISRC, None)):
            if f not in live:
                post[f] = top
        post = tuple(post)
        a = pre[OUTK:SIDE + 1]
        b = post[OUTK:SIDE + 1]
        lm0, lm1 = self._lm(pre), self._lm(post)
        dst = self.node(post)
        if stall is None:
            must, may = self.pins.events(a, b, lm0, lm1, w, dirs, slot)
            self.edges.append(Edge(n, dst, pc, must, may, anchor, (1 + d, 1 + d), p1, res1, self.floor_p, why))
            return
        c = start[OUTK:SIDE + 1]
        must, may = self.pins.events(a, c, lm0, lm0)
        k = len(self.nodes)
        self.nodes.append(None)
        self.edges.append(Edge(n, k, pc + early, must, may, "", stall, self._period(pre), self._res(pre), self.floor_p,
                               why | ({cause} if cause else NONE), host=cause == "host", inf=cause))
        must, may = self.pins.events(c, b, lm0, lm1, w, dirs, slot)
        self.edges.append(Edge(k, dst, pc, must, may, anchor, (1 + d, 1 + d), p1, res1, self.floor_p, NONE))

    def _finish(self, n, pre, start, comp, npc, causes=(), always_stall=False, why=NONE):
        """Outcomes of an instruction that may wait. ``causes``: list of (cause, min, max or None, is an anchor)."""
        anc = " ".join(sorted({c[0] for c in causes if c[3]}))
        if not always_stall:
            self._emit(n, pre, start, comp, npc, anchor=anc, why=why)
        for cause, lo, hi, _ in causes:
            t = comp[TMR]
            hi_t = max(t[1] - lo, 0)
            c = list(comp)
            c[TMR] = (0 if hi is None else max(t[0] - hi, 0), hi_t)
            self._emit(n, pre, start, c, npc, stall=(lo, hi), cause=cause, anchor=anc, why=why)

    # -- pins and registers ------------------------------------------------------------------------------------------------
    @staticmethod
    def _write(s: list, w: int, dirs: bool, bits: int | None) -> None:
        k, v = (OEK, OEV) if dirs else (OUTK, OUTV)
        if bits is None:
            s[k] &= ~w
            s[v] &= ~w
        else:
            s[k] |= w
            s[v] = s[v] & ~w | bits & w

    def _slots(self, bits: int, s) -> int | None:
        """Most ticks the line coder needs to send ``bits`` more bits, stuff bits and the bit in progress included."""
        m = s[MODES]
        if not m[TXEN] or m[FORCE]:
            return None
        return 4 * (bits + 1) + 2       # at most two slots per bit (Manchester) and one stuff bit per bit

    def _expand(self, n: int, st: tuple) -> None:
        i = self.ins[st[PC]]
        cfg = self.cfg
        s = list(st)
        if cfg.side_count:
            s[SIDE] = self.pins.side[i.side]
        start = tuple(s)
        pc = st[PC]
        nxt = cfg.wrap_bottom if cfg.wrap_en and pc == cfg.wrap_top else (pc + 1) % 256
        getattr(self, "_i_" + i.op.name.lower())(n, st, start, s, nxt, i)

    def _crc_wait(self, s) -> list:
        """An instruction that observes the CRC waits until the queued bits are absorbed, one bit per clk."""
        p = s[MODES][PEND]
        return [("crc", 1, -(-p // self._period(s)), False)] if p else []

    def _pend0(self, s: list) -> None:
        if s[MODES][PEND]:
            s[MODES] = s[MODES][:PEND] + (0,)

    def _i_jmp(self, n, pre, start, s, nxt, i):
        c, tgt = Cond(i.args["cond"]), i.args["target"] % 256
        if c in (Cond.X_DEC, Cond.Y_DEC):
            return self._dec_jump(n, pre, start, s, nxt, i, X if c == Cond.X_DEC else Y, tgt)
        causes: list = []
        yes, no = list(s), list(s)
        why, anchor = "data", ""
        x, y = s[X], s[Y]
        t = None
        if c == Cond.ALWAYS:
            t = True
        elif c in (Cond.NOT_X, Cond.NOT_Y):
            r = X if c == Cond.NOT_X else Y
            lo, hi = s[r]
            t = True if hi == 0 else False if lo > 0 else None
            yes[r], no[r] = (0, 0), (max(lo, 1), hi)
            why = self._reg_why(r)
        elif c == Cond.X_NE_Y:
            if x[0] == x[1] and y[0] == y[1]:
                t = x != y
            elif x[1] < y[0] or y[1] < x[0]:
                t = True
            else:
                v = (max(x[0], y[0]), min(x[1], y[1]))
                no[X] = no[Y] = v
                why = "limit" if {X, Y} & self.widened else "data"
        elif c == Cond.OSRE:
            t = None if s[OSRC] is None else s[OSRC] >= self.cfg.pull_thresh
        elif c == Cond.ISRF:
            t = None if s[ISRC] is None else s[ISRC] >= self.cfg.push_thresh
        elif c == Cond.TMR_Z:
            lo, hi = s[TMR]
            t = True if hi == 0 else False if lo > 0 else None
            yes[TMR], no[TMR] = (0, 0), (max(lo, 1), hi)
            why = "limit" if TMR in self.widened else "timer"
        elif c in (Cond.CRC_OK, Cond.NOT_CRC_OK):
            causes = self._crc_wait(s)
            self._pend0(yes)
            self._pend0(no)
        elif c in (Cond.LTX_EMPTY, Cond.NOT_LTX_EMPTY):
            why = "line"
        elif c == Cond.IRQ_SET:
            why = anchor = "irq"
        elif c in EXT_CONDS:
            why = anchor = "external"
        out = []
        if t is not False:
            out.append((yes, tgt))
        if t is not True:
            out.append((no, nxt))
        w = frozenset([why]) if len(out) > 1 else NONE
        for comp, npc in out:
            if anchor:
                self._emit(n, pre, start, comp, npc, anchor=anchor, why=w)
            else:
                self._finish(n, pre, start, comp, npc, causes, why=w)

    def _reg_why(self, r: int) -> str:
        return "limit" if r in self.widened else "data"

    def _dec_jump(self, n, pre, start, s, nxt, i, r, tgt):
        lo, hi = s[r]
        why = frozenset([self._reg_why(r)]) if lo != hi else NONE
        done = list(s)
        done[r] = (M32, M32)
        if tgt == pre[PC]:      # a delay loop of one instruction: taken in one step
            per = 1 + i.delay
            if lo == 0:
                self._emit(n, pre, start, done, nxt, why=why)
            if hi:
                stall = (max(lo, 1) * per, None if (lo, hi) == TOP else hi * per)
                t = done[TMR]
                done[TMR] = (0 if stall[1] is None else max(t[0] - stall[1], 0), max(t[1] - stall[0], 0))
                self._emit(n, pre, start, done, nxt, stall=stall, cause="" if stall[1] else self._reg_why(r), why=why,
                           early=0)
            return
        if hi:
            s[r] = TOP if (lo, hi) == TOP else (max(lo, 1) - 1, hi - 1)
            self._emit(n, pre, start, s, tgt, why=why)
        if lo == 0:
            self._emit(n, pre, start, done, nxt, why=why)

    def _i_wait(self, n, pre, start, s, nxt, i):
        a = i.args
        cause = "irq" if a["src"] == WaitSrc.IRQ else "external"
        w = frozenset([cause])
        if not a["timeout_en"]:
            return self._finish(n, pre, start, s, nxt, [(cause, 1, None, True)])
        lo, hi = s[TMR]
        self._emit(n, pre, start, s, nxt, anchor=cause, why=w)
        if hi:
            steps = [(k, k) for k in range(1, hi + 1)] if lo == hi and hi <= 32 else [(1, hi)]
            for k0, k1 in steps:
                c = list(s)
                c[TMR] = (max(lo - k1, 0), max(hi - k0, 0))
                self._emit(n, pre, start, c, nxt, stall=(k0, k1), anchor=cause, why=w)
        c = list(s)
        c[TMR] = (0, 0)
        if lo == 0:
            self._emit(n, pre, start, c, a["alt"], anchor=cause, why=w)
        if hi:
            self._emit(n, pre, start, c, a["alt"], stall=(max(lo, 1), hi), anchor=cause, why=w)

    def _i_in(self, n, pre, start, s, nxt, i):
        src, cnt, cfg = i.args["src"], i.args["count"] or 32, self.cfg
        causes = []
        if src == InSrc.CRC:
            causes += self._crc_wait(s)
            self._pend0(s)
        if src == InSrc.LINE:
            causes.append(("external", 1, None, True))
        v = {InSrc.X: self._exact(s[X]), InSrc.Y: self._exact(s[Y]), InSrc.NULL: 0, InSrc.ISR: s[ISR],
             InSrc.OSR: s[OSR]}.get(src)
        if v is None or s[ISR] is None:
            s[ISR] = None
        elif cfg.in_shift_right:
            s[ISR] = (s[ISR] >> cnt | (v & ((1 << cnt) - 1)) << (32 - cnt)) & M32
        else:
            s[ISR] = (s[ISR] << cnt | v & ((1 << cnt) - 1)) & M32
        old = s[ISRC]
        s[ISRC] = None if old is None else min(32, old + cnt)
        if not cfg.autopush or (old is not None and s[ISRC] < cfg.push_thresh):
            return self._finish(n, pre, start, s, nxt, causes)
        if old is None:
            self._finish(n, pre, start, s, nxt, causes)
        s[ISR], s[ISRC] = 0, 0
        self._finish(n, pre, start, s, nxt, causes + [("host", 1, None, True)])

    @staticmethod
    def _exact(r):
        return r[0] if r[0] == r[1] else None

    def _i_out(self, n, pre, start, s, nxt, i):
        dst, cnt, cfg = i.args["dst"], i.args["count"] or 32, self.cfg
        causes = []
        if dst == OutDst.LINE:
            causes.append(("line", 1, self._slots(cnt, s), False))
        cases = [(s[OSR], s[OSRC], [])]
        if cfg.autopull:
            if s[OSRC] is None:
                cases.append((None, 0, [("host", 1, None, True)]))
            elif s[OSRC] >= cfg.pull_thresh:
                cases = [(None, 0, [("host", 1, None, True)])]
        for osr, c, more in cases:
            t = list(s)
            v = None
            if osr is not None:
                v = osr & ((1 << cnt) - 1) if cfg.out_shift_right else osr >> (32 - cnt)
                osr = osr >> cnt if cfg.out_shift_right else (osr << cnt) & M32
            t[OSR] = osr
            t[OSRC] = None if c is None else min(32, c + cnt)
            npc = nxt
            if dst in (OutDst.PINS, OutDst.PINDIRS):
                w = self.winfo[pre[PC]][0]
                self._write(t, w, dst == OutDst.PINDIRS,
                            None if v is None else spread(v, cfg.out_base, cfg.out_count))
            elif dst in (OutDst.X, OutDst.Y):
                t[X if dst == OutDst.X else Y] = _norm(0, (1 << cnt) - 1) if v is None else (v, v)
            elif dst == OutDst.ISR:
                t[ISR], t[ISRC] = v, cnt
            elif dst == OutDst.LINE:
                m = t[MODES]
                if m[CRCEN]:
                    t[MODES] = m[:PEND] + (min(33 * 256, m[PEND] + (cnt + 1) * 256),)
            elif dst == OutDst.PC:
                if v is None:
                    self.unhandled.append(f"instruction {pre[PC]}: OUT PC with a value that is not known")
                    continue
                npc = v
            self._finish(n, pre, start, t, npc, causes + more)

    def _i_pushpull(self, n, pre, start, s, nxt, i):
        a, cfg = i.args, self.cfg
        push = a["dir"] == 0
        c, thr = (s[ISRC], cfg.push_thresh) if push else (s[OSRC], cfg.pull_thresh)
        if a["if_fullempty"] and (c is None or c < thr):
            self._emit(n, pre, start, s, nxt)
            if c is not None:
                return
        t = list(s)
        if push:
            t[ISR], t[ISRC] = 0, 0
        else:
            t[OSR], t[OSRC] = None, 0
        self._finish(n, pre, start, t, nxt, [("host", 1, None, True)] if a["block"] else [])

    def _i_mov(self, n, pre, start, s, nxt, i):
        a, cfg = i.args, self.cfg
        src, dst, op = a["src"], a["dst"], a["op"]
        r = {MovReg.X: s[X], MovReg.Y: s[Y], MovReg.NULL: (0, 0), MovReg.PC: (pre[PC], pre[PC]),
             MovReg.ISR: TOP if s[ISR] is None else (s[ISR], s[ISR]),
             MovReg.OSR: TOP if s[OSR] is None else (s[OSR], s[OSR])}.get(src, TOP)
        v = self._exact(r)
        if v is not None:
            v = ~v & M32 if op == MovOp.INV else int(format(v, "032b")[::-1], 2) if op == MovOp.REV else v
            r = (v, v)
        elif op in (MovOp.INV, MovOp.REV):
            r = TOP
        npc = nxt
        if dst in (MovReg.PINS, MovReg.PINDIRS):
            self._write(s, self.winfo[pre[PC]][0], dst == MovReg.PINDIRS,
                        None if v is None else spread(v, cfg.out_base, cfg.out_count))
        elif dst in (MovReg.X, MovReg.Y):
            s[X if dst == MovReg.X else Y] = r
        elif dst == MovReg.ISR:
            s[ISR], s[ISRC] = v, 0
        elif dst == MovReg.OSR:
            s[OSR], s[OSRC] = v, 0
        elif dst == MovReg.PC:
            if v is None:
                self.unhandled.append(f"instruction {pre[PC]}: MOV PC with a value that is not known")
                return
            npc = v
        self._emit(n, pre, start, s, npc)

    def _i_irq(self, n, pre, start, s, nxt, i):
        a = i.args
        if a["clr"] or not a["wait"]:
            return self._emit(n, pre, start, s, nxt)
        self._finish(n, pre, start, s, nxt, [("irq", 1, None, True)], always_stall=True)

    def _i_set(self, n, pre, start, s, nxt, i):
        d, imm, cfg = i.args["dst"], i.args["imm"], self.cfg
        if d in (SetDst.PINS, SetDst.PINDIRS):
            self._write(s, self.winfo[pre[PC]][0], d == SetDst.PINDIRS, spread(imm, cfg.set_base, cfg.set_count))
        else:
            s[X if d == SetDst.X else Y] = (imm, imm)
        self._emit(n, pre, start, s, nxt)

    def _i_setr(self, n, pre, start, s, nxt, i):
        d, imm = i.args["dst"], i.args["imm"]
        adj = 0
        if d == SetrDst.TMR:
            s[TMR] = (imm & M16, imm & M16)
            adj = 1                     # the write wins over the decrement of its own tick
        elif d == SetrDst.DIV:
            s[DIVI] = imm
        self._emit(n, pre, start, s, nxt, t_adj=adj)

    def _i_cfg(self, n, pre, start, s, nxt, i):
        sel, imm = i.args["sel"], i.args["imm"]
        m = list(s[MODES])
        causes = []
        if sel == CfgSel.CODER_TX:
            m[TXEN], m[TXIMM] = imm >> 11 & 1, imm & 0x7FF
        elif sel == CfgSel.CODER_RX:
            m[RXEN] = imm >> 11 & 1
        elif sel == CfgSel.CRC_CTL:
            causes = self._crc_wait(s)
            m[PEND] = 0
        elif sel == CfgSel.RESYNC:
            m[RESYNC] = imm
        elif sel == CfgSel.LINE_FORCE:
            m[FORCE] = imm & 1
        else:
            s[DIVF] = imm & 0xFF
        s[MODES] = tuple(m)
        self._finish(n, pre, start, s, nxt, causes)

    def _i_crc(self, n, pre, start, s, nxt, i):
        op = i.args["op"]
        causes = []
        if op == CrcOp.ENABLE:
            s[MODES] = s[MODES][:CRCEN] + (1,) + s[MODES][CRCEN + 1:]
        else:
            causes = self._crc_wait(s)
            self._pend0(s)
            if op == CrcOp.DISABLE:
                s[MODES] = s[MODES][:CRCEN] + (0,) + s[MODES][CRCEN + 1:]
            elif op != CrcOp.RESET:     # EMIT waits for room for the CRC, behind the wait for pending bits
                k = self._slots(32, s)
                extra = causes[0][2] if causes else 0
                causes.append(("line", 1, None if k is None else k + extra, False))
        self._finish(n, pre, start, s, nxt, causes)

    def _i_jtab(self, n, pre, start, s, nxt, i):
        a = i.args
        w = a["width"] or 8
        if s[ISR] is not None:
            return self._emit(n, pre, start, s, a["base"] + (s[ISR] >> a["lo"] & ((1 << w) - 1)))
        for t in sorted({(a["base"] + k) % 256 for k in range(1 << min(w, 8))}):
            self._emit(n, pre, start, s, t, why=frozenset(["data"]))

    def _alu(self, n, pre, start, s, nxt, i):
        a, op = i.args, i.op
        r = Y if a["dst"] else X
        d = s[r]
        o = s[X if a["dst"] else Y] if a["use_reg"] else (a["imm"], a["imm"])
        if d[0] == d[1] and o[0] == o[1]:
            v = {Op.ADD: d[0] + o[0], Op.SUB: d[0] - o[0], Op.AND: d[0] & o[0], Op.OR: d[0] | o[0],
                 Op.XOR: d[0] ^ o[0]}[op] & M32
            s[r] = (v, v)
        elif op == Op.ADD:
            s[r] = _norm(d[0] + o[0], d[1] + o[1]) if d[1] + o[1] <= M32 else TOP
        elif op == Op.SUB:
            s[r] = _norm(d[0] - o[1], d[1] - o[0]) if d[0] >= o[1] else TOP
        elif op == Op.AND:
            s[r] = _norm(0, min(d[1], o[1]))
        else:
            s[r] = _norm(0, _bits(d[1] | o[1]))
        self._emit(n, pre, start, s, nxt)

    _i_add = _i_sub = _i_and = _i_or = _i_xor = _alu
