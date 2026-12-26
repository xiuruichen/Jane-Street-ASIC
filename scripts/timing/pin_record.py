"""pytest plugin: measures the pin events of every program that a test runs and writes them for ``compare.py``.

    cd sw && PIN_RECORD=out.json PYTHONPATH=../scripts/timing python -m pytest -p pin_record tests/...

For each engine the recorder keeps the clk of the last event on every pin and of the last wait or outside event, and stores
the smallest and largest distance to the next event, per pair of instructions, together with the program words and the engine
configuration that really ran. It decides from the instruction and the engine state what an event is, with the same function
as the static tool (``PinCfg.events``), and checks on its own that no pin changes at a tick without an event.
"""
from __future__ import annotations

import dataclasses
import json
import os
from collections import Counter

from lyrebird import asm
from lyrebird.chip import Chip
from lyrebird.engine import Engine
from lyrebird.isa import Cond, InSrc, Op, OutDst
from pinmodel import EARLY, EXT_CONDS, M16, PinCfg, decode_word

FULL = 16                       # index of "any pin"
ANCHOR_CONDS = EXT_CONDS | {Cond.IRQ_SET}


class Epoch:
    """What was seen of one (program memory, configuration, start modes)."""

    def __init__(self, imem, cfg, start):
        self.words, self.cfg, self.start = imem, cfg, start
        self.pins = PinCfg(cfg)
        self.ins = [decode_word(w) for w in imem]
        self.winfo = [self.pins.write_info(i) for i in self.ins]
        self.active = [bool(w[0]) or i.op == Op.CFG for w, i in zip(self.winfo, self.ins)]
        self.gaps: dict = {}        # (pin, A, B, calm) -> [count, min, max]
        self.tails: dict = {}       # (pin, R, B, moved) -> [count, min, max]
        self.sites: dict = {}       # label -> mask
        self.pcs: set = set()
        self.name = None
        self.end = 256          # first word behind the program, if the program is known
        self.stats = Counter()
        self.problems: list = []


class State:
    """Recorder state of one engine."""

    def __init__(self):
        self.ep = None
        self.last = [None] * 17
        self.anchor = None
        self.host = self.moved = 0
        self.tick = None            # (cycle, period, resync possible) of the last tick
        self.cut_until = -1

    def __deepcopy__(self, memo):           # a test may copy a chip: both copies add to the same record
        c = State()
        c.__dict__.update(self.__dict__, last=list(self.last))
        return c

    def cut(self):
        self.last = [None] * 17
        self.anchor = self.tick = None


EPOCHS: dict = {}
PROGS: dict = {}
TOTAL = Counter()


def _known(e):
    return (M16, e._out, M16, e._oe, e._side_pins if e._side_on else None)


def _start_modes(e):
    ln, c = e.line, e.cfg
    fresh = (not (e.x or e.y or e.tmr or e.osr or e.isr or e.isr_cnt or e._out or e._oe or e._side_on or ln.tx_en
                  or ln.rx_en or ln.force_en or e.crc_en or e._pend) and e.osr_cnt == 32
             and e.divider.int_part == c.div_int and e.divider.frac == c.div_frac and e.resync_imm == c.resync
             and ln.tx_imm == c.coder_tx.to_cfg() & 0x7FF)
    if fresh:
        return None
    return ("restart", (e.divider.int_part, e.divider.frac),
            (int(ln.tx_en), ln.tx_imm, int(ln.rx_en), e.resync_imm, int(e.crc_en), int(ln.force_en)),
            e._side_pins & ~e._smask if e._side_on else 0)


def _open_epoch(e):
    if e.pc or e.delay_left or e.stalled or e._exec_word is not None:
        return None
    start = _start_modes(e)
    imem = tuple(e.imem)
    key = (imem, repr(e.cfg), start)
    ep = EPOCHS.get(key)
    if ep is None:
        ep = EPOCHS[key] = Epoch(imem, e.cfg, start)
        best = 0
        for (org, words), name in PROGS.items():
            if len(words) > best and imem[org:org + len(words)] == words:
                ep.name, ep.end, best = name, org + len(words), len(words)
    return ep


def _anchor(e, i):
    """True if the instruction, with the shift counters it starts with, can wait without a bound or reads the outside."""
    a, c = i.args, e.cfg
    op = i.op
    if op == Op.WAIT:
        return True
    if op == Op.JMP:
        return a["cond"] in ANCHOR_CONDS
    if op == Op.OUT:
        return c.autopull and e.osr_cnt >= c.pull_thresh
    if op == Op.IN:
        return a["src"] == InSrc.LINE or c.autopush and min(32, e.isr_cnt + (a["count"] or 32)) >= c.push_thresh
    if op == Op.PUSHPULL:
        full = e.isr_cnt >= c.push_thresh if a["dir"] == 0 else e.osr_cnt >= c.pull_thresh
        return bool(a["block"]) and (not a["if_fullempty"] or full)
    return op == Op.IRQ and not a["clr"] and bool(a["wait"])


def _host_wait(e, i, ltx, lrx):
    """The instruction waits, and it waits for the host's side of a FIFO."""
    if i.op == Op.PUSHPULL:
        return True
    if i.op == Op.OUT:
        return i.args["dst"] != OutDst.LINE or ltx + (i.args["count"] or 32) <= 32
    if i.op == Op.IN and i.args["src"] != InSrc.CRC:
        return i.args["src"] != InSrc.LINE or lrx >= (i.args["count"] or 32)
    return False


def _add(table, key, d):
    r = table.get(key)
    if r is None:
        table[key] = [1, d, d]
    else:
        r[0] += 1
        if d < r[1]:
            r[1] = d
        elif d > r[2]:
            r[2] = d


_orig_tick = Engine._tick


def _tick(e, pins, irq):
    st = e.__dict__.get("_pt")
    if st is None:
        return _orig_tick(e, pins, irq)
    cyc = e._pt_chip.cycle
    if not e.running or e._exec_word is not None:
        st.cut()
        st.ep = None
        TOTAL["ticks outside"] += 1
        return _orig_tick(e, pins, irq)
    ep = st.ep
    if ep is None:
        ep = st.ep = _open_epoch(e)
        st.cut()
        if ep is None:
            TOTAL["ticks outside"] += 1
            return _orig_tick(e, pins, irq)
    TOTAL["ticks"] += 1
    ln = e.line
    if st.tick is not None:
        c0, p, res = st.tick
        d = cyc - c0
        if not p >> 8 <= d <= -(-p >> 8):
            if res:
                st.moved += 1
            else:
                ep.stats["grid"] += 1
    execs = not e.delay_left
    pre = _known(e)
    lm0 = ep.pins.line_mask(ln.tx_en, ln.tx_imm)
    v0 = (ln.out, ln.force_active) if lm0 else None
    if execs:
        pc = e.pc
        i = ep.ins[pc]
        ep.pcs.add(pc)
        anchor = _anchor(e, i)
        ltx, lrx, was_stalled = len(ln.ltx), len(ln.lrx), e.stalled
    o0, d0 = (e.pins_out, e.pins_oe) if execs and (ep.active[pc] or ep.pins.smask) or lm0 else (0, 0)
    _orig_tick(e, pins, irq)
    ev = 0
    if execs:
        done = not e.stalled
        if anchor and done:
            st.anchor = (pc, cyc, st.moved)
        if ep.active[pc] or ep.pins.smask or lm0:
            lm1 = ep.pins.line_mask(ln.tx_en, ln.tx_imm)
            w, dirs, slot = ep.winfo[pc] if done else (0, False, False)
            post = _known(e)
            if done or not was_stalled:
                ev, _ = ep.pins.events(pre, post, lm0, lm1, w, dirs, slot)
            o1, d1 = e.pins_out, e.pins_oe
            if not (ep.active[pc] or ep.pins.smask):
                o0, d0 = o1, d1
            real = (d0 ^ d1) | (o0 ^ o1) & d0 & d1
            bad = real & ~ev & ~(lm0 & lm1)
            if bad:
                ep.problems.append(f"pin change without an event: instruction {pc}, pins {bad:#06x}")
            ep.stats["pin changes"] += bin(real & ~(lm0 & lm1)).count("1")
        if ev:
            label = pc if done else pc + EARLY
            ep.sites[label] = ep.sites.get(label, 0) | ev
            an = st.anchor
            which = [k for k in range(16) if ev >> k & 1]
            which.append(FULL)
            for k in which:
                la = st.last[k]
                if la is not None:
                    _add(ep.gaps, (k, la[0], label, la[2] == st.host and la[3] == st.moved), cyc - la[1])
                if an is not None and (la is None or an[1] > la[1]):
                    _add(ep.tails, (k, an[0], label, an[2] != st.moved), cyc - an[1])
                st.last[k] = (label, cyc, st.host, st.moved)
        if not done and _host_wait(e, i, ltx, lrx):
            st.host += 1
    if lm0 and (ln.out, ln.force_active) != v0:
        ep.stats["line changes"] += 1
    if cyc <= st.cut_until:
        st.cut()
    else:
        st.tick = (cyc, e.divider.period, bool(e.resync_imm & 15 and ln.rx_en and not ln.tx_en))


def _wrap(cls, name, before):
    orig = getattr(cls, name)

    def f(self, *a, **k):
        before(self, *a, **k)
        return orig(self, *a, **k)
    f.__name__ = name
    setattr(cls, name, f)


def _drop(e, *_a, **_k):
    st = e.__dict__.get("_pt")
    if st is not None:
        TOTAL["cuts"] += st.ep is not None
        st.cut()
        st.ep = None


def _ctrl(chip, run=0, halt=0, step=0, restart=0):
    for k, e in enumerate(chip.engines):
        if (run | halt | step | restart) >> k & 1 and "_pt" in e.__dict__:
            e._pt.cut()
            e._pt.cut_until = chip.cycle + 2


def install():
    Engine._tick = _tick
    for n in ("restart", "write_imem", "reconfigure", "inject", "request_tick", "reset"):
        _wrap(Engine, n, _drop)
    _wrap(Chip, "ctrl", _ctrl)
    init = Chip.__init__

    def chip_init(self, *a, **k):
        init(self, *a, **k)
        for e in self.engines:
            e._pt, e._pt_chip = State(), self
    Chip.__init__ = chip_init
    orig = asm.assemble
    titles = {}

    def assemble(src, *a, **k):
        prog = orig(src, *a, **k)
        if not titles:
            from pathlib import Path
            fw = Path(asm.__file__).resolve().parents[2] / "firmware"
            for f in sorted(fw.glob("*.pasm")):
                titles[f.read_text(encoding="utf-8")[:400]] = f.stem
        name = titles.get(src[:400])
        if name:
            PROGS[(prog.origin or 0, tuple(prog.words))] = name
        return prog
    asm.assemble = assemble


def config_json(cfg):
    return json.loads(json.dumps(dataclasses.asdict(cfg), default=int))


def dump(path):
    out = []
    for ep in EPOCHS.values():
        out.append(dict(name=ep.name, end=ep.end, words=list(ep.words), cfg=config_json(ep.cfg), start=ep.start,
                        gaps=[[*k, *v] for k, v in ep.gaps.items()], tails=[[*k, *v] for k, v in ep.tails.items()],
                        sites=list(ep.sites.items()), stats=dict(ep.stats), pcs=sorted(ep.pcs),
                        problems=sorted(set(ep.problems))))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(dict(total=dict(TOTAL), epochs=out), f)


install()


def pytest_sessionfinish(session):
    if os.environ.get("PIN_RECORD") and EPOCHS:
        dump(os.environ["PIN_RECORD"].replace("PID", str(os.getpid())))
