"""Hypothesis strategies for the lockstep co-simulation (test/lockstep), built from the isa tables.

``programs(ops=...)`` draws a list of instructions restricted to an allowlist of *op classes*; every RTL task
widens ``ALL_OPS`` / the allowlist it passes as the RTL grows (R2: ``nop`` and ``jmp_always``; R3: the data ops,
the I/O-free JMP conds, JTAB, WAIT PIN/GPIO and the reserved encodings). Op classes are finer than ISA ops on
purpose: the allowlist also restricts JMP conditions (``jmp_always`` vs ``jmp_cond``) and picks the no-op form
of MOV (``nop`` = ``MOV Y,Y``, what the assembler emits for ``nop``). A program item is an ``Instr`` or, for
the ``illegal`` class, a raw 32-bit word (reserved encodings cannot go through ``encode``).

``configs()`` draws an ``EngineConfig`` varying only the fields the RTL implements so far (R3: divider, wrap,
the pin bases/counts, ``in_shift_right``). Requires hypothesis (the ``dev`` extra).
"""

from __future__ import annotations

from hypothesis import strategies as st

from . import regmap
from .engine import EngineConfig
from .isa import (CFG_IMM_MASK, FIELDS, IMEM_DEPTH, Cond, InSrc, Instr, MovReg, Op, OutDst, SetDst, SetrDst, WaitSrc,
                  encode)

# op classes implemented in RTL, in the order the RTL tasks added them
R2_OPS = ("nop", "jmp_always")
R3_OPS = ("jmp_cond", "set", "setr", "mov", "alu", "jtab", "wait", "illegal")
R4_OPS = ("in", "out", "pushpull", "irq")
ALL_OPS = R2_OPS + R3_OPS + R4_OPS

# JMP conds that need no I/O beyond pins, TMR and ISR (R3)
R3_CONDS = (Cond.NOT_X, Cond.X_DEC, Cond.NOT_Y, Cond.Y_DEC, Cond.X_NE_Y, Cond.PIN, Cond.NOT_PIN,
            Cond.MATCH, Cond.NOT_MATCH, Cond.TMR_Z)

# R4 conds (shift counters) and the IN sources / OUT destinations the RTL implements (LINE and CRC are Phase 3)
R4_CONDS = (Cond.OSRE, Cond.ISRF)
IN_SRCS = (InSrc.PINS, InSrc.X, InSrc.Y, InSrc.NULL, InSrc.ISR, InSrc.OSR)
OUT_DSTS = (OutDst.PINS, OutDst.X, OutDst.Y, OutDst.NULL, OutDst.PINDIRS, OutDst.PC, OutDst.ISR)

_delay = st.one_of(st.just(0), st.integers(0, 3), st.integers(0, 31))
_side = st.integers(0, 15)  # ignored while side_count == 0, so any value is legal and must not matter
_target = st.one_of(st.integers(0, 6), st.integers(0, 6), st.integers(0, IMEM_DEPTH - 1))
_small = st.one_of(st.integers(0, 3), st.integers(0, 9))
_imm16 = st.one_of(_small, st.integers(0, 0xFF), st.integers(0, 0xFFFF))


def _i(opc: Op, draw, /, **args) -> Instr:
    return Instr(opc, delay=draw(_delay), side=draw(_side), args=args)


@st.composite
def _nop(draw) -> Instr:
    return _i(Op.MOV, draw, dst=MovReg.Y, op=0, src=MovReg.Y)


@st.composite
def _jmp_always(draw) -> Instr:
    return _i(Op.JMP, draw, cond=Cond.ALWAYS, target=draw(_target))


@st.composite
def _jmp_cond(draw) -> Instr:
    return _i(Op.JMP, draw, cond=draw(st.sampled_from(R3_CONDS + R4_CONDS)), target=draw(_target))


@st.composite
def _set(draw) -> Instr:
    dst = draw(st.sampled_from(SetDst))
    imm = draw(_imm16 if dst in (SetDst.PINS, SetDst.PINDIRS) else st.one_of(_small, _small, _imm16))
    return _i(Op.SET, draw, dst=dst, imm=imm)


@st.composite
def _setr(draw) -> Instr:
    dst = draw(st.sampled_from(SetrDst))
    if dst is SetrDst.TMR:
        imm = draw(st.one_of(_small, _small, st.integers(0, 40), st.integers(0, 0xFFFF)))
    elif dst is SetrDst.DIV:  # mostly small periods: a huge one freezes the engine for the rest of the run
        imm = draw(st.one_of(st.integers(0, 4), st.integers(0, 4), st.integers(0, 12), st.integers(0, 0xFFFF)))
    else:  # MATCHV / MATCHM: masks that split the two ISR halves and the byte lanes (MATCH looks at one 16-bit half)
        imm = draw(st.one_of(st.integers(0, 0xFFFF), st.sampled_from([0, 0xFFFF, 0xFF00, 0x00FF, 0xAAAA, 0x5555, 1, 0x8000])))
    return _i(Op.SETR, draw, dst=dst, imm=imm)


@st.composite
def _mov(draw) -> Instr:
    # bias towards registers that hold interesting values, and towards ISR/OSR as destinations (they are
    # otherwise written only by MOV in R3)
    dst = st.one_of(st.sampled_from(MovReg), st.sampled_from([MovReg.ISR, MovReg.OSR, MovReg.X, MovReg.Y]))
    src = st.one_of(st.sampled_from(MovReg), st.sampled_from([MovReg.X, MovReg.Y, MovReg.PC, MovReg.PINDIRS, MovReg.PINS]))
    return _i(Op.MOV, draw, dst=draw(dst), op=draw(st.integers(0, 2)), src=draw(src))


@st.composite
def _alu(draw) -> Instr:
    return _i(draw(st.sampled_from([Op.ADD, Op.SUB, Op.AND, Op.OR, Op.XOR])), draw, dst=draw(st.integers(0, 1)),
              use_reg=draw(st.integers(0, 1)), imm=draw(_imm16))


@st.composite
def _jtab(draw) -> Instr:
    # width 0 means 8 bits: weighted up, since it is the case a width-mask slip hides in
    return _i(Op.JTAB, draw, base=draw(_target), lo=draw(st.one_of(st.integers(0, 31), st.integers(0, 3), st.just(0))),
              width=draw(st.one_of(st.just(0), st.just(0), st.integers(0, 7), st.integers(7, 7))))


@st.composite
def _wait(draw) -> Instr:
    src = draw(st.sampled_from([WaitSrc.PIN, WaitSrc.GPIO, WaitSrc.IRQ]))
    idx = st.integers(0, 3) if src is WaitSrc.IRQ else st.one_of(st.integers(0, 15), st.integers(0, 31))
    return _i(Op.WAIT, draw, pol=draw(st.integers(0, 1)), src=src, idx=draw(idx), timeout_en=draw(st.integers(0, 1)),
              alt=draw(_target))


_cnt = st.one_of(st.integers(0, 31), st.sampled_from([0, 1, 2, 8, 16, 31]))   # count 0 means 32


@st.composite
def _in(draw) -> Instr:
    return _i(Op.IN, draw, src=draw(st.sampled_from(IN_SRCS)), count=draw(_cnt))


@st.composite
def _out(draw) -> Instr:
    # PC destinations are common enough to land in the program, but not so common that every OUT is a jump
    dst = draw(st.one_of(st.sampled_from(OUT_DSTS), st.sampled_from([OutDst.PINS, OutDst.X, OutDst.ISR, OutDst.PC])))
    return _i(Op.OUT, draw, dst=dst, count=draw(_cnt))


@st.composite
def _pushpull(draw) -> Instr:
    return _i(Op.PUSHPULL, draw, dir=draw(st.integers(0, 1)), if_fullempty=draw(st.integers(0, 1)),
              block=draw(st.integers(0, 1)))


@st.composite
def _irq(draw) -> Instr:
    mode = draw(st.integers(0, 2))   # 0 set, 1 clear, 2 set and wait (clear + wait is reserved: the illegal class)
    return _i(Op.IRQ, draw, clr=int(mode == 1), wait=int(mode == 2), idx=draw(st.one_of(st.integers(0, 3), st.integers(0, 7))))


def raw_word(opc: int, delay: int = 0, side: int = 0, /, **fields: int) -> int:
    """A raw instruction word (no reserved-encoding check): operand fields packed MSB first like encode()."""
    word = opc << 27 | delay << 22 | side << 18
    if opc in set(Op):
        pos = 18
        for name, width in FIELDS[Op(opc)]:
            pos -= width
            word |= (fields.get(name, 0) & ((1 << width) - 1)) << pos
    else:
        word |= fields.get("operand", 0) & 0x3FFFF
    return word


@st.composite
def _illegal(draw) -> int:
    """Every kind of reserved encoding in isa.check_reserved, plus opcodes 17-31; random delay and side."""
    d, s = draw(_delay), draw(_side)
    kind = draw(st.integers(0, 8))
    if kind == 0:
        return raw_word(draw(st.integers(17, 31)), d, s, operand=draw(st.integers(0, 0x3FFFF)))
    if kind == 1:
        return raw_word(Op.JMP, d, s, cond=draw(st.integers(21, 31)), target=draw(_target))
    if kind == 2:
        return raw_word(Op.WAIT, d, s, src=WaitSrc.EDGE, idx=draw(st.integers(3, 31)), pol=draw(st.integers(0, 1)),
                        timeout_en=draw(st.integers(0, 1)), alt=draw(_target))
    if kind == 3:
        return raw_word(Op.WAIT, d, s, src=WaitSrc.IRQ, idx=draw(st.integers(8, 31)), pol=draw(st.integers(0, 1)),
                        timeout_en=draw(st.integers(0, 1)), alt=draw(_target))
    if kind == 4:
        return raw_word(Op.MOV, d, s, dst=draw(st.integers(0, 7)), op=3, src=draw(st.integers(0, 7)))
    if kind == 5:
        return raw_word(Op.IRQ, d, s, clr=1, wait=1, idx=draw(st.integers(0, 7)))
    if kind == 6:
        return raw_word(Op.CFG, d, s, sel=draw(st.integers(6, 15)), imm=draw(st.integers(0, 0x3FFF)))
    if kind == 7:  # undefined imm bits for a defined sel
        sel = draw(st.sampled_from(sorted(CFG_IMM_MASK)))
        undefined = 0x3FFF & ~CFG_IMM_MASK[sel]
        bad = (draw(st.integers(1, 0x3FFF)) & undefined) or undefined
        return raw_word(Op.CFG, d, s, sel=sel, imm=bad | (draw(st.integers(0, 3)) & CFG_IMM_MASK[sel]))
    return raw_word(Op.CFG, d, s, sel=draw(st.integers(0, 1)), imm=draw(st.integers(4, 15)))  # coder mode 4-15


# ISA ops, JMP conds and WAIT sources the op classes above can generate; a test pins them to what the RTL
# implements (gen_hw.IMPL_*) and to a baseline that may only grow
FUZZ_OPS = frozenset({Op.MOV, Op.JMP, Op.SET, Op.SETR, Op.ADD, Op.SUB, Op.AND, Op.OR, Op.XOR, Op.JTAB, Op.WAIT,
                      Op.IN, Op.OUT, Op.PUSHPULL, Op.IRQ})
FUZZ_CONDS = frozenset({Cond.ALWAYS, *R3_CONDS, *R4_CONDS})
FUZZ_WAIT_SRCS = frozenset({WaitSrc.PIN, WaitSrc.GPIO, WaitSrc.IRQ})
FUZZ_IN_SRCS = frozenset(IN_SRCS)
FUZZ_OUT_DSTS = frozenset(OUT_DSTS)

_BUILDERS = {"nop": _nop(), "jmp_always": _jmp_always(), "jmp_cond": _jmp_cond(), "set": _set(), "setr": _setr(),
             "mov": _mov(), "alu": _alu(), "jtab": _jtab(), "wait": _wait(), "illegal": _illegal(),
             "in": _in(), "out": _out(), "pushpull": _pushpull(), "irq": _irq()}


def instrs(ops=ALL_OPS) -> st.SearchStrategy[Instr | int]:
    unknown = set(ops) - set(_BUILDERS)
    if unknown:
        raise ValueError(f"unknown op classes {sorted(unknown)}; known: {sorted(_BUILDERS)}")
    return st.one_of(*[_BUILDERS[o] for o in ops])


@st.composite
def _seed_prologue(draw) -> list[Instr]:
    """0-4 instructions that load X, Y, ISR or OSR with an edge value (0xFFFFFFFF, 0x80000000, 0, 1) or a random
    16-bit one, so ADD/SUB/compare/JTAB/MATCH see more than the small numbers SET alone can build."""
    out: list[Instr] = []
    for _ in range(draw(st.integers(0, 4))):
        dst = draw(st.sampled_from([MovReg.X, MovReg.Y, MovReg.ISR, MovReg.OSR]))
        kind = draw(st.integers(0, 5))
        if kind == 0:    # all ones
            out.append(Instr(Op.MOV, args=dict(dst=dst, op=1, src=MovReg.NULL)))
        elif kind == 1:  # 0x80000000 = bit-reverse of 1
            out.append(Instr(Op.SET, args=dict(dst=SetDst.X, imm=1)))
            out.append(Instr(Op.MOV, args=dict(dst=dst, op=2, src=MovReg.X)))
        elif kind == 2:  # 0x7FFFFFFF = ~0x80000000
            out.append(Instr(Op.SET, args=dict(dst=SetDst.X, imm=1)))
            out.append(Instr(Op.MOV, args=dict(dst=MovReg.X, op=2, src=MovReg.X)))
            out.append(Instr(Op.MOV, args=dict(dst=dst, op=1, src=MovReg.X)))
        elif kind == 4:  # 0x0000FFFF: the two ISR halves differ, so a MATCH window slip is visible
            out.append(Instr(Op.SET, args=dict(dst=SetDst.X, imm=0xFFFF)))
            out.append(Instr(Op.MOV, args=dict(dst=dst, op=0, src=MovReg.X)))
        elif kind == 5:  # 0xFFFF0000
            out.append(Instr(Op.SET, args=dict(dst=SetDst.X, imm=0xFFFF)))
            out.append(Instr(Op.MOV, args=dict(dst=dst, op=2, src=MovReg.X)))
        else:            # a random 16-bit value, copied from X when the destination is not X
            out.append(Instr(Op.SET, args=dict(dst=SetDst.X, imm=draw(st.integers(0, 0xFFFF)))))
            out.append(Instr(Op.MOV, args=dict(dst=dst, op=0, src=MovReg.X)))
    return out


_SMALL_X = st.integers(0, 3)


@st.composite
def _probe(draw) -> list[Instr]:
    """A short setup + test sequence for the corners a random mix reaches too rarely (R4 mutation table: JTAB width
    mask, MATCH window, SETR TMR priority, X-- at zero). Every sequence is legal on its own; they only raise the
    odds that the setup (a value, a mask, a live timer) and the consuming instruction meet."""
    def setx_(imm): return Instr(Op.SET, args=dict(dst=SetDst.X, imm=imm))
    def movto(dst, op=0): return Instr(Op.MOV, args=dict(dst=dst, op=op, src=MovReg.X))
    kind = draw(st.integers(0, 3))
    if kind == 0:    # MATCH: ISR holds a 16-bit pattern in the low half (op 0) or the high half (REV); masks select it
        imm = draw(st.integers(0, 0xFFFF))
        m = draw(st.sampled_from([0xFFFF, 0xFFFF, 0xFF00, 0x00FF, draw(st.integers(1, 0xFFFF))]))
        v = (imm ^ draw(st.sampled_from([0, 0, 1, 0x100]))) & m
        return [setx_(imm), movto(MovReg.ISR, draw(st.sampled_from([0, 2]))),
                Instr(Op.SETR, args=dict(dst=SetrDst.MATCHM, imm=m)), Instr(Op.SETR, args=dict(dst=SetrDst.MATCHV, imm=v)),
                Instr(Op.JMP, args=dict(cond=draw(st.sampled_from([Cond.MATCH, Cond.NOT_MATCH])), target=draw(_target)))]
    if kind == 1:    # JTAB with the 8-bit index (width 0) or a wide one over an ISR byte that has its top bit set
        imm = draw(st.integers(0x80, 0xFF)) | draw(st.sampled_from([0, 0, 0x100, 0x8000, 0xFF00]))
        return [setx_(imm), movto(MovReg.ISR, draw(st.sampled_from([0, 0, 2]))),
                Instr(Op.JTAB, args=dict(base=draw(_target), lo=draw(st.sampled_from([0, 0, 1, 7, 8, 24])),
                                         width=draw(st.sampled_from([0, 0, 7, 6, 3]))))]
    if kind == 2:    # two SETR TMR back to back while the first is still counting down
        return [Instr(Op.SETR, args=dict(dst=SetrDst.TMR, imm=draw(st.integers(3, 12)))),
                Instr(Op.SETR, args=dict(dst=SetrDst.TMR, imm=draw(st.integers(0, 12))))]
    reg = draw(st.sampled_from([SetDst.X, SetDst.Y]))   # JMP X--/Y-- from 0, 1 or 2: the not-taken decrement wraps
    cond = Cond.X_DEC if reg is SetDst.X else Cond.Y_DEC
    return [Instr(Op.SET, args=dict(dst=reg, imm=draw(_SMALL_X)))] + \
           [Instr(Op.JMP, args=dict(cond=cond, target=draw(_target))) for _ in range(draw(st.integers(1, 3)))]


_PROBE_CLASSES = {"set", "mov", "setr", "jmp_cond", "jtab"}


def programs(ops=ALL_OPS, max_len: int = 12) -> st.SearchStrategy[list[Instr | int]]:
    """1..max_len instructions; the rest of IMEM is zero words (``JMP ALWAYS 0``). When the allowlist has both
    ``set`` and ``mov`` the program starts with a random edge-value prologue (see ``_seed_prologue``); jump
    targets are absolute, so the prologue shifts the body and most jumps land inside it. When the allowlist has the
    classes they need, one slot in five is a short ``_probe`` sequence (so a program can run past ``max_len``)."""
    plain = st.lists(instrs(ops), min_size=1, max_size=max_len)
    if _PROBE_CLASSES <= set(ops):
        slots = st.one_of(*[instrs(ops).map(lambda i: [i])] * 4, _probe())
        body = st.lists(slots, min_size=1, max_size=max_len).map(lambda ss: [i for s in ss for i in s])
    else:
        body = plain
    if "set" in ops and "mov" in ops:
        return st.builds(lambda pro, b: pro + b, _seed_prologue(), body)
    return body


def words(program: list[Instr | int]) -> list[int]:
    return [i if isinstance(i, int) else encode(i) for i in program]


_count = st.one_of(st.integers(0, 16), st.integers(0, 4), st.just(16))
_thresh = st.one_of(st.integers(1, 32), st.sampled_from([1, 2, 8, 16, 31, 32]), st.just(32))


@st.composite
def configs(draw) -> EngineConfig:
    """Divider, hardware wrap, pin bases/counts and ISR shift direction; biased to the small periods where ticks
    are dense. Fields the RTL does not implement yet stay at their defaults."""
    div_int = draw(st.one_of(st.just(1), st.integers(0, 4), st.integers(0, 4), st.integers(0, 300),
                             st.integers(0, 0xFFFF)))
    div_frac = draw(st.one_of(st.just(0), st.integers(0, 255)))
    wrap_en = draw(st.booleans())
    small = st.integers(0, 12)
    base = st.integers(0, 15)
    return EngineConfig(div_int=div_int, div_frac=div_frac, wrap_en=wrap_en,
                        wrap_bottom=draw(st.one_of(small, st.integers(0, 255))),
                        wrap_top=draw(st.one_of(small, st.integers(0, 255), st.just(255))),
                        in_base=draw(base), jmp_pin=draw(base), out_base=draw(base), out_count=draw(_count),
                        set_base=draw(base), set_count=draw(_count), side_base=draw(base),
                        side_count=draw(st.one_of(st.just(0), _count)), in_shift_right=draw(st.booleans()),
                        out_shift_right=draw(st.booleans()), autopush=draw(st.booleans()), autopull=draw(st.booleans()),
                        push_thresh=draw(_thresh), pull_thresh=draw(_thresh))


# registers the RTL implements (R3 added the pin and shift registers)
REG_NAMES = ("DIV", "WRAP", "PIN_IN", "PIN_OUT", "PIN_SET", "PIN_SIDE", "SHIFT")
# Registers written mid-run and in halted episodes. PIN_SIDE is included since fix round 1: the model's
# Chip._merge runs before the host ops of a clk, so a side-set mask change shows on the chip outputs one clk later
# than on the engine's own pins; the RTL reproduces that with a one-clk shadow of the mask (notebook section 6).
MIDRUN_REGS = REG_NAMES + ("FLAGS",)   # FLAGS is write-1-to-clear and accepted while the engine runs (R4 hook c)
_RAW = st.one_of(st.integers(0, 0xFFFFFFFF), st.integers(0, 0x1F1F1F1F))


@st.composite
def reg_writes(draw, names=REG_NAMES) -> tuple[str, int]:
    """A host write to one of the config registers the RTL implements: mostly the packed register word of a
    drawn config (always valid), sometimes a raw 32-bit word (a count above 16 or a threshold outside 1..32 must
    be refused with wr_err and change nothing)."""
    reg = draw(st.sampled_from(list(names)))
    if reg == "FLAGS":   # W1C mask: single flags, both software-visible bits, everything, or raw junk (bits above 5 are ignored)
        return reg, draw(st.one_of(st.sampled_from([0x10, 0x20, 0x30, 0x3F, 0, 1 << 31]), st.integers(0, 63), _RAW))
    if draw(st.integers(0, 3)) == 0:
        return reg, draw(_RAW)
    if reg == "DIV" and draw(st.booleans()):  # small periods, so a host write can equal what SETR DIV left live
        cfg = EngineConfig(div_int=draw(st.integers(0, 4)), div_frac=0)
        return reg, regmap.pack(cfg, regmap.SIMPLE[regmap.E_REGS[reg]])
    cfg = draw(configs())
    return reg, regmap.pack(cfg, regmap.SIMPLE[regmap.E_REGS[reg]])


# ---- LINE port, CRC and edge ops (engine-coder lane) -----------------------------------------------------------
# Generated by `line_programs` for the chip-level lockstep (test_line_chip.py), not by ALL_OPS: the RTL's serial CRC
# is cycle-exact with the model only when the tick period is at least 34 clks (docs/isa.md "CRC timing"), and the
# CRC bank is fed by one direction at a time, so a program is either a TX program or an RX program (`mode`).
LINE_CONDS = (Cond.CRC_OK, Cond.NOT_CRC_OK, Cond.RX_BOTH_LOW, Cond.STUFF_ERR, Cond.IRQ_SET, Cond.LTX_EMPTY,
              Cond.LRX_AVAIL, Cond.NOT_LTX_EMPTY)
LINE_IN_SRCS = (InSrc.LINE, InSrc.CRC)
LINE_OUT_DSTS = (OutDst.LINE,)
FUZZ_OPS = FUZZ_OPS | {Op.CFG, Op.CRC}
FUZZ_CONDS = FUZZ_CONDS | set(LINE_CONDS)
FUZZ_WAIT_SRCS = FUZZ_WAIT_SRCS | {WaitSrc.EDGE}
FUZZ_IN_SRCS = FUZZ_IN_SRCS | set(LINE_IN_SRCS)
FUZZ_OUT_DSTS = FUZZ_OUT_DSTS | set(LINE_OUT_DSTS)


def _coder_imm(draw, en: bool | None) -> int:
    mode = draw(st.integers(0, 3))
    inv = draw(st.integers(0, 1)) if mode == 3 else draw(st.integers(0, 1))
    idle, diff = draw(st.integers(0, 1)), draw(st.integers(0, 1))
    stuff = draw(st.sampled_from([0, 0, 3, 5, 6, 15]))
    e = draw(st.integers(0, 1)) if en is None else int(en)
    return mode | inv << 4 | idle << 5 | stuff << 6 | diff << 10 | e << 11


def _cfg_instr(draw, mode: str) -> Instr:
    from .isa import CfgSel
    sel = draw(st.sampled_from([CfgSel.CODER_TX, CfgSel.CODER_RX, CfgSel.CRC_CTL, CfgSel.RESYNC, CfgSel.DIV_FRAC,
                                CfgSel.LINE_FORCE, CfgSel.CODER_TX, CfgSel.CODER_RX]))
    if sel is CfgSel.CODER_TX:
        imm = _coder_imm(draw, None if mode == "tx" else False)
    elif sel is CfgSel.CODER_RX:
        imm = _coder_imm(draw, None if mode == "rx" else False)
    elif sel is CfgSel.CRC_CTL:
        imm = draw(st.integers(0, 1))
    elif sel is CfgSel.RESYNC:
        imm = draw(st.sampled_from([0, 1, 3, 15, 16, 31]))
    elif sel is CfgSel.DIV_FRAC:
        imm = draw(st.integers(0, 255))
    else:
        imm = draw(st.integers(0, 15))
    return _i(Op.CFG, draw, sel=sel, imm=imm)


@st.composite
def _line_instr(draw, mode: str) -> Instr:
    kinds = ["cfg", "cfg", "crc", "in_line", "in_crc", "jmp", "jmp", "wait_edge", "nop", "set", "push", "pull"]
    if mode == "tx":
        kinds += ["out_line", "out_line", "out_line"]
    k = draw(st.sampled_from(kinds))
    if k == "cfg":
        return _cfg_instr(draw, mode)
    if k == "crc":
        op = draw(st.integers(0, 3))
        if mode == "rx" and op == 3:
            op = 1
        return _i(Op.CRC, draw, op=op)
    if k == "in_line":
        return _i(Op.IN, draw, src=InSrc.LINE, count=draw(_cnt))
    if k == "in_crc":
        return _i(Op.IN, draw, src=InSrc.CRC, count=draw(_cnt))
    if k == "out_line":
        return _i(Op.OUT, draw, dst=OutDst.LINE, count=draw(_cnt))
    if k == "jmp":
        return _i(Op.JMP, draw, cond=draw(st.sampled_from(LINE_CONDS)), target=draw(_target))
    if k == "wait_edge":
        return _i(Op.WAIT, draw, pol=draw(st.integers(0, 1)), src=WaitSrc.EDGE, idx=draw(st.integers(0, 2)),
                  timeout_en=draw(st.integers(0, 1)), alt=draw(_target))
    if k == "set":
        return _i(Op.SET, draw, dst=SetDst.X, imm=draw(st.integers(0, 3)))
    if k in ("push", "pull"):
        return _i(Op.PUSHPULL, draw, dir=int(k == "pull"), if_fullempty=draw(st.integers(0, 1)),
                  block=draw(st.integers(0, 1)))
    return _i(Op.MOV, draw, dst=MovReg.Y, op=0, src=MovReg.Y)


def line_programs(mode: str, max_len: int = 14) -> st.SearchStrategy[list[Instr]]:
    """A TX ('tx') or RX ('rx') line program: mostly line, CRC and edge ops with a few data ops mixed in."""
    assert mode in ("tx", "rx")
    data = instrs(("nop", "set", "mov", "pushpull", "out", "in")).filter(
        lambda i: not (i.op is Op.OUT and i.args["dst"] in (OutDst.PC, OutDst.PINS)))
    return st.lists(st.one_of(_line_instr(mode), _line_instr(mode), data), min_size=2, max_size=max_len)
