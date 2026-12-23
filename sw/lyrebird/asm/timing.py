"""pasm --timing: static cycle-timing analyzer (docs/pasm.md, "Timing analysis").

Model (docs/isa.md "Timing"): every instruction costs 1 + delay ticks, a stall
repeats a tick without consuming delay, and one tick is ``P/256`` clks on
average, where ``P = max(div_int*256 + div_frac, 512)`` (pipelined fetch: a tick is at least 2 clks). The span of N ticks,
measured tick to tick, is ``floor(N*P/256)`` to ``ceil(N*P/256)`` clks (exact
when ``N*P % 256 == 0``), so fractional-divider jitter is at most 1 clk and
never accumulates.

Directives live in comments so the assembler never sees them::

    ; .timing NAME = VALUE UNIT [± TOL[%|UNIT]] [at LABEL]
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from fractions import Fraction

from ..isa import (IMEM_DEPTH, CfgSel, Cond, InSrc, Instr, MovReg, Op, OutDst,
                   SetDst, SetrDst, check_reserved, decode)
from .expr import evaluate
from .lexer import tokenize
from .parser import parse

TMR_MAX = 0xFFFF
MAX_CYCLES = 64
STEP_LIMIT = 20000


def _fl(f: Fraction) -> float:
    return float(f)


@dataclass
class Block:
    start: int
    end: int                       # pc of last instruction (inclusive)
    labels: list[str]
    ticks: int = 0
    succs: list[tuple[int, str]] = field(default_factory=list)   # (block start, kind)
    indirect: bool = False
    stalls: list[int] = field(default_factory=list)


class Timing:
    def __init__(self, prog, src: str | None = None, defines: dict | None = None,
                 origin: int = 0, fclk: int = 60_000_000):
        self.prog, self.src, self.fclk = prog, src, fclk
        self.origin = prog.origin
        self.cfg = prog.config
        raw = self.cfg.div_int * 256 + self.cfg.div_frac
        self.P = max(raw, 512)
        self.warnings: list[str] = []
        if raw < 512:
            self.warnings.append(f"divider {raw / 256:g} clks/tick is below the minimum of 2 and clamps to 2 "
                                 "(pipelined fetch, docs/isa.md)")
        self._decode()
        self._edges()
        self._blocks()
        self._stalls()
        self._loops()
        self.checks: list[dict] = []
        if src is not None:
            self._directives(defines or {})

    # ---- clock arithmetic -------------------------------------------------
    def clks(self, ticks: int) -> tuple[Fraction, int, int]:
        ex = Fraction(ticks * self.P, 256)
        return ex, math.floor(ex), math.ceil(ex)

    def _clk_dict(self, ticks: int) -> dict:
        ex, lo, hi = self.clks(ticks)
        return {"clks": _fl(ex), "clks_min": lo, "clks_max": hi, "jitter": hi - lo}

    # ---- decode / CFG -------------------------------------------------------
    def _decode(self) -> None:
        self.ins: dict[int, Instr] = {}
        o = self.origin
        for k, w in enumerate(self.prog.words):
            try:
                i = decode(w)
                check_reserved(i)
            except ValueError:   # reserved or raw .word: runs as MOV Y,Y with its own delay
                i = Instr(Op.MOV, delay=w >> 22 & 31, side=w >> 18 & 15,
                          args=dict(dst=MovReg.Y, op=0, src=MovReg.Y))
            self.ins[o + k] = i
        self.pcs = sorted(self.ins)
        c = self.cfg
        for pc, i in self.ins.items():
            a = i.args
            if i.op == Op.SETR and a["dst"] == SetrDst.DIV:
                self.warnings.append(f"pc {pc}: SETR DIV changes the divider at run time; clks use .config")
            if i.op == Op.CFG and a["sel"] == CfgSel.DIV_FRAC:
                self.warnings.append(f"pc {pc}: CFG DIV_FRAC changes the divider at run time; clks use .config")
        if c.resync & 15:
            self.warnings.append("resync enabled: edge resync re-phases the divider; clks are nominal")

    def _nxt(self, pc: int):
        c = self.cfg
        if c.wrap_en and pc == c.wrap_top:
            n, kind = c.wrap_bottom, "wrap"
        else:
            n, kind = pc + 1, "fall"
        return (n % IMEM_DEPTH, kind) if (n % IMEM_DEPTH) in self.ins else (None, kind)

    def _edges(self) -> None:
        self.out: dict[int, list[tuple[int, str]]] = {}
        self.indirect: set[int] = set()
        for pc, i in self.ins.items():
            a, e = i.args, []
            n, nk = self._nxt(pc)
            if i.op == Op.JMP:
                e.append((a["target"], "jmp"))
                if a["cond"] != Cond.ALWAYS and n is not None:
                    e.append((n, nk))
            elif i.op == Op.WAIT and a["timeout_en"]:
                if n is not None:
                    e.append((n, nk))
                e.append((a["alt"], "timeout"))
            elif i.op == Op.JTAB:
                e += [((a["base"] + k) % IMEM_DEPTH, "jtab") for k in range(1 << a["width"])]
            elif (i.op == Op.OUT and a["dst"] == OutDst.PC) or \
                    (i.op == Op.MOV and a["dst"] == MovReg.PC):
                self.indirect.add(pc)
                self.warnings.append(f"pc {pc}: write to PC; successors unknown")
            elif n is not None:
                e.append((n, nk))
            else:
                self.warnings.append(f"pc {pc}: runs off the end of the image")
            self.out[pc] = [(t, k) for t, k in e if t in self.ins]
        self.pred: dict[int, list[int]] = {pc: [] for pc in self.ins}
        for pc, e in self.out.items():
            for t, _ in e:
                self.pred[t].append(pc)

    def _blocks(self) -> None:
        lead = {self.origin}
        for pc, e in self.out.items():
            i = self.ins[pc]
            branchy = (i.op in (Op.JMP, Op.JTAB) or (i.op == Op.WAIT and i.args["timeout_en"])
                       or pc in self.indirect or any(k == "wrap" for _, k in e))
            for t, k in e:
                if k != "fall":
                    lead.add(t)
            if branchy and pc + 1 in self.ins:
                lead.add(pc + 1)
        if self.cfg.wrap_en:
            lead.add(self.cfg.wrap_bottom)
        lead |= {a for a in self.prog.labels.values() if a in self.ins}
        names: dict[int, list[str]] = {}
        for n, a in self.prog.labels.items():
            names.setdefault(a, []).append(n)
        self.blocks: dict[int, Block] = {}
        self.block_of: dict[int, int] = {}
        cur = None
        for pc in self.pcs:
            if pc in lead or cur is None or pc - 1 not in self.ins:
                cur = Block(pc, pc, names.get(pc, []))
                self.blocks[pc] = cur
            cur.end = pc
            cur.ticks += 1 + self.ins[pc].delay
            self.block_of[pc] = cur.start
        for b in self.blocks.values():
            b.indirect = b.end in self.indirect
            seen = []
            for t, k in self.out[b.end]:
                if (t, k) not in seen:
                    seen.append((t, k))
            b.succs = [(t, k) for t, k in seen]   # every target is a leader

    def _stalls(self) -> None:
        self.stalls: list[dict] = []
        c = self.cfg
        for pc in self.pcs:
            i, a = self.ins[pc], self.ins[pc].args
            why = None
            if i.op == Op.WAIT:
                why = "WAIT"
            elif i.op == Op.PUSHPULL and a["block"]:
                why = "blocking PUSH" if a["dir"] == 0 else "blocking PULL"
            elif i.op == Op.IRQ and a["wait"]:
                why = "IRQ wait"
            elif i.op == Op.IN and (a["src"] == InSrc.LINE or c.autopush):
                why = "IN LINE (waits for bits)" if a["src"] == InSrc.LINE else "IN with autopush (RX FIFO full)"
            elif i.op == Op.OUT and (a["dst"] == OutDst.LINE or c.autopull):
                why = "OUT LINE (buffer full)" if a["dst"] == OutDst.LINE else "OUT with autopull (TX FIFO empty)"
            if not why:
                continue
            d = {"pc": pc, "line": self._line(pc), "kind": why,
                 "bound": "unbounded unless timeout", "timeout": None}
            if i.op == Op.WAIT and a["timeout_en"]:
                ub, known = self._tmr_before(pc)
                t = ub + 1 + i.delay
                d["timeout"] = {"alt": a["alt"], "tmr_bound": ub, "tmr_known": known,
                                "worst_ticks": t, **{k: v for k, v in self._clk_dict(t).items()
                                                     if k != "jitter"}}
            self.stalls.append(d)
            self.blocks[self.block_of[pc]].stalls.append(pc)

    def _line(self, pc: int):
        k = pc - self.origin
        sm = self.prog.source_map
        return sm[k] if 0 <= k < len(sm) else None

    # ---- constant search ------------------------------------------------------
    def _writes(self, i: Instr, reg: str):
        """-> ('const', v) | 'other' | None (does not write reg)."""
        a = i.args
        rid = {"x": 1, "y": 2}[reg]
        sd = {"x": SetDst.X, "y": SetDst.Y}[reg]
        mr = MovReg(rid)
        if i.op == Op.SET and a["dst"] == sd:
            return ("const", a["imm"])
        if i.op == Op.MOV and a["dst"] == mr:
            if a["src"] == MovReg.NULL and a["op"] == 0:
                return ("const", 0)
            return None if (a["src"] == mr and a["op"] == 0) else "other"
        if i.op == Op.OUT and a["dst"] == rid:
            return "other"
        if i.op in (Op.ADD, Op.SUB, Op.AND, Op.OR, Op.XOR) and a["dst"] == rid - 1:
            return "other"
        if i.op == Op.JMP and a["cond"] == {"x": Cond.X_DEC, "y": Cond.Y_DEC}[reg]:
            return "other"
        return None

    def _vals_before(self, pc: int, reg: str, stack: frozenset, budget: list):
        budget[0] -= 1
        if budget[0] < 0 or pc in stack:
            return None if budget[0] < 0 else set()
        ps = self.pred[pc]
        if not ps or pc in self.indirect:
            return None
        return self._union([self._vals_after(p, reg, stack | {pc}, budget) for p in ps])

    @staticmethod
    def _union(parts):
        out: set = set()
        for p in parts:
            if p is None:
                return None
            out |= p
        return out

    def _vals_after(self, p: int, reg: str, stack, budget):
        w = self._writes(self.ins[p], reg)
        if w == "other":
            return None
        if w:
            return {w[1]}
        return self._vals_before(p, reg, stack, budget)

    def _entry_values(self, h: int, reg: str, body: set):
        parts = [self._vals_after(p, reg, frozenset({h}), [4000]) for p in self.pred[h]
                 if p not in body]
        if not parts or h == self.origin and not [p for p in self.pred[h] if p not in body]:
            return None
        return self._union(parts)

    def _tmr_before(self, pc: int):
        """Upper bound of TMR as seen by the first tick of ``pc`` (and whether known)."""
        def before(q, stack, budget):
            budget[0] -= 1
            if budget[0] < 0:
                return TMR_MAX, False
            if q in stack:
                return 0, True
            ps = self.pred[q]
            if not ps or q in self.indirect:
                return TMR_MAX, False
            best, known = 0, True
            for p in ps:
                i = self.ins[p]
                if i.op == Op.SETR and i.args["dst"] == SetrDst.TMR:
                    v, k = max(0, i.args["imm"] - i.delay), True
                else:
                    v, k = before(p, stack | {q}, budget)
                    v = max(0, v - (1 + i.delay))
                best, known = max(best, v), known and k
            return best, known
        return before(pc, frozenset(), [4000])

    # ---- loops ------------------------------------------------------------------
    def _cycles(self, h: int, allowed: set | None = None) -> list[list[int]] | None:
        """Return None on budget exhaustion; partial paths cannot prove bounds."""
        out, steps = [], 0

        def dfs(b, path):
            nonlocal steps
            steps += 1
            if steps > STEP_LIMIT:
                return False
            for t, _ in self.blocks[b].succs:
                if allowed is not None and t not in allowed:
                    continue
                if t == h:
                    if len(out) >= MAX_CYCLES:
                        return False
                    out.append(path[:])
                elif t not in path:
                    path.append(t)
                    if not dfs(t, path):
                        return False
                    path.pop()
            return True
        return out if dfs(h, [h]) else None

    def _loops(self) -> None:
        entry = self.blocks[self.block_of[self.origin]].start
        color: dict[int, int] = {}
        back: dict[int, list[tuple[int, str]]] = {}

        def dfs(b):
            color[b] = 1
            for t, k in self.blocks[b].succs:
                if color.get(t) == 1:
                    back.setdefault(t, []).append((b, k))
                elif t not in color:
                    dfs(t)
            color[b] = 2
        for s in [entry] + sorted(self.blocks):
            if s not in color:
                dfs(s)
        preds: dict[int, list[int]] = {b: [] for b in self.blocks}
        for b, blk in self.blocks.items():
            for t, _ in blk.succs:
                preds[t].append(b)
        self.loops: list[dict] = []
        for h, bes in sorted(back.items()):
            body = {h}
            work = [u for u, _ in bes]
            while work:
                n = work.pop()
                if n not in body:
                    body.add(n)
                    work += preds[n]
            self.loops.append(self._loop(h, bes, body))

    def _loop(self, h: int, bes, body: set) -> dict:
        cyc = self._cycles(h, body)
        info = []
        for path in cyc or []:
            tk = sum(self.blocks[b].ticks for b in path)
            info.append({"blocks": path, "ticks": tk, **self._clk_dict(tk)})
        tks = [c["ticks"] for c in info] or [0]
        d = {"header": h, "labels": self.blocks[h].labels,
             "body": sorted(body), "cycles": info,
             "ticks_min": min(tks), "ticks_max": max(tks),
             "clks_per_iter_min": _fl(self.clks(min(tks))[0]),
             "clks_per_iter_max": _fl(self.clks(max(tks))[0]),
             "back_edges": [{"from": self.blocks[u].end, "kind": k} for u, k in bes],
             "stall_in_body": sorted(pc for b in body for pc in self.blocks[b].stalls),
             "kind": "wrap" if any(k == "wrap" for _, k in bes) else "jmp",
             "counted": None}
        if cyc is None:
            self.warnings.append(f"pc {h}: incomplete loop analysis (path or step limit)")
            d.update(ticks_min=None, ticks_max=None, clks_per_iter_min=None, clks_per_iter_max=None)
            return d
        # counted loop: one jmp x--/y-- inside the body, taken edge inside, exit outside
        cands = []
        for b in body:
            blk = self.blocks[b]
            i = self.ins[blk.end]
            if i.op == Op.JMP and i.args["cond"] in (Cond.X_DEC, Cond.Y_DEC):
                tgt = i.args["target"]
                fall = [t for t, k in blk.succs if k != "jmp"]
                if self.block_of[tgt] in body and (not fall or fall[0] not in body):
                    cands.append((b, "x" if i.args["cond"] == Cond.X_DEC else "y"))
        if len(cands) == 1:
            eb, reg = cands[0]
            writers = [pc for b in body for pc in range(self.blocks[b].start, self.blocks[b].end + 1)
                       if self._writes(self.ins[pc], reg) and pc != self.blocks[eb].end]
            pcs = {pc for b in body for pc in range(self.blocks[b].start, self.blocks[b].end + 1)}
            vals = None if writers else self._entry_values(h, reg, pcs)
            pre = []
            for path in cyc:
                if eb in path:
                    pre.append((sum(self.blocks[b].ticks for b in path[:path.index(eb) + 1]),
                                sum(self.blocks[b].ticks for b in path)))
            sym = reg.upper()
            exact = all(p == c for p, c in pre) and pre
            cd = {"reg": reg, "test_pc": self.blocks[eb].end,
                  "passes": f"{sym}+1" if exact else f"{sym} back-jumps",
                  "entry_values": sorted(vals) if vals is not None else None}
            if vals is not None and pre:
                tot = sorted({v * c + p for v in vals for p, c in pre})
                cd["total_ticks"] = tot
                cd["total_clks"] = [_fl(self.clks(t)[0]) for t in tot]
            d["kind"] = f"counted ({reg}--)"
            d["counted"] = cd
        return d

    # ---- .timing directives --------------------------------------------------------
    _DIR = re.compile(r"^\s*;\s*\.timing\s+(?P<name>\w+)\s*=\s*(?P<rest>.+?)\s*$")
    _REST = re.compile(
        r"^(?P<val>.+?)\s+(?P<unit>clks?|ticks?|ns|us)\b"
        r"(?:\s*(?:±|\+-|\+/-)\s*(?P<tol>[\d.]+)\s*(?P<tu>%|clks?|ticks?|ns|us)?)?"
        r"(?:\s+at\s+(?P<at>\w+))?\s*$")

    def _to_unit(self, ticks_or_clks: Fraction, have: str, unit: str) -> Fraction:
        """convert a measurement (``have`` is 'tick' or 'clk') into ``unit``."""
        clk = ticks_or_clks * Fraction(self.P, 256) if have == "tick" else ticks_or_clks
        u = unit.rstrip("s") if unit not in ("us", "ns") else unit
        if u == "tick":
            return clk * 256 / self.P
        if u == "clk":
            return clk
        return clk * (10**9 if u == "ns" else 10**6) / self.fclk

    def _directives(self, defines: dict) -> None:
        try:
            sym = parse(self.src, self.origin, dict(defines)).symbols
        except Exception:    # assemble() already succeeded; keep going without symbols
            sym = dict(defines)
        for n, text in enumerate(self.src.splitlines(), 1):
            m = self._DIR.match(text)
            if not m:
                continue
            chk = {"line": n, "name": m["name"], "text": text.strip(), "ok": False}
            self.checks.append(chk)
            r = self._REST.match(m["rest"])
            if not r:
                chk["error"] = "cannot parse; expected: VALUE UNIT [± TOL[%|UNIT]] [at LABEL]"
                continue
            try:
                target = self._value(r["val"], sym, n)
            except Exception as e:
                chk["error"] = f"bad value {r['val']!r}: {e}"
                continue
            unit = r["unit"]
            tol = Fraction(0)
            if r["tol"]:
                t = Fraction(r["tol"])
                tu = r["tu"] or "%"
                if tu == "%":
                    tol = target * t / 100
                elif tu in ("ns", "us"):
                    tol = self._abs_time(t, tu, unit)
                else:
                    tol = self._to_unit(t, "clk" if tu.startswith("clk") else "tick", unit)
            at = r["at"] or m["name"]
            tick_list = self._measure(at)
            if isinstance(tick_list, str):
                chk["error"] = tick_list
                continue
            got = [self._to_unit(Fraction(t), "tick", unit) for t in tick_list]
            chk.update(target=_fl(target), unit=unit, tol=_fl(tol), at=at,
                       ticks=sorted(set(tick_list)), measured=[_fl(g) for g in got],
                       ok=all(abs(g - target) <= tol for g in got))
            if not chk["ok"]:
                chk["error"] = (f"{m['name']}: measured {sorted(set(_fl(g) for g in got))} {unit}, "
                                f"expected {_fl(target)} ± {_fl(tol)}")

    def _abs_time(self, t: Fraction, tu: str, unit: str) -> Fraction:
        clk = t * self.fclk / (10**9 if tu == "ns" else 10**6)
        return self._to_unit(clk, "clk", unit)

    def _value(self, text: str, sym: dict, line: int) -> Fraction:
        try:
            return Fraction(text.strip())
        except (ValueError, ZeroDivisionError):
            pass
        toks = tokenize(text, line)

        def look(t):
            if t.text not in sym:
                raise ValueError(f"undefined symbol {t.text!r}")
            return sym[t.text]
        return Fraction(evaluate(toks, look, line))

    def _measure(self, at: str):
        if at == "tick":
            return [1]
        if at not in self.prog.labels or self.prog.labels[at] not in self.ins:
            return f"no label {at!r}"
        b = self.prog.labels[at]
        # the innermost loop containing the label: its cycles, not paths that leave it
        inner = [lp for lp in self.loops if b in lp["body"]]
        cyc = self._cycles(b, set(min(inner, key=lambda lp: len(lp["body"]))["body"])) if inner else []
        if cyc is None:
            return f"{at}: incomplete loop analysis (path or step limit)"
        if cyc:
            return [sum(self.blocks[x].ticks for x in p) for p in cyc]
        return [self.blocks[b].ticks]

    # ---- output ------------------------------------------------------------------------
    def _name(self, pc: int) -> str:
        b = self.blocks.get(pc)
        return (b.labels[0] if b and b.labels else f"pc{pc}")

    def to_dict(self) -> dict:
        c = self.cfg
        blocks = []
        for b in self.blocks.values():
            blocks.append({"start": b.start, "end": b.end, "labels": b.labels, "ticks": b.ticks,
                           **self._clk_dict(b.ticks),
                           "succs": [{"to": t, "kind": k} for t, k in b.succs],
                           "indirect_exit": b.indirect, "stall_pcs": b.stalls})
        return {"divider": {"div_int": c.div_int, "div_frac": c.div_frac,
                            "clks_per_tick": _fl(Fraction(self.P, 256)),
                            "fractional": self.P % 256 != 0},
                "blocks": blocks, "stalls": self.stalls, "loops": self.loops,
                "checks": self.checks, "warnings": self.warnings,
                "ok": all(k["ok"] for k in self.checks)}

    def report(self) -> str:
        c, o = self.cfg, []
        frac = self.P % 256 != 0
        o.append(f"divider: {_fl(Fraction(self.P, 256)):g} clks/tick "
                 f"(div_int={c.div_int} div_frac={c.div_frac})"
                 + ("  FRACTIONAL: N ticks = floor..ceil clks, jitter <= 1 clk" if frac else "  integer: exact"))
        for w in self.warnings:
            o.append(f"warning: {w}")
        o.append("")
        o.append("blocks (ticks = sum of 1+delay, no stalls):")
        for b in self.blocks.values():
            ex, lo, hi = self.clks(b.ticks)
            clk = f"{lo}" if lo == hi else f"{_fl(ex):g} [{lo}..{hi}, jitter {hi - lo}]"
            lab = ",".join(b.labels) or "-"
            succ = " ".join(f"{self._name(t)}({k})" for t, k in b.succs) or ("indirect" if b.indirect else "end")
            o.append(f"  pc {b.start:3}..{b.end:<3} {lab:<14} {b.ticks:4} ticks {clk:>22} clks  -> {succ}")
        o.append("")
        o.append("stalls (cycle counts above exclude them):")
        for s in self.stalls or []:
            ln = f"  pc {s['pc']:3} line {s['line']}: {s['kind']}: {s['bound']}"
            t = s["timeout"]
            if t:
                ln += (f"; timeout -> pc {t['alt']}, worst {t['worst_ticks']} ticks "
                       f"= {t['clks_max']} clks max (TMR <= {t['tmr_bound']}"
                       f"{'' if t['tmr_known'] else ', not set by a dominating SETR TMR'})")
            o.append(ln)
        if not self.stalls:
            o.append("  none")
        o.append("")
        o.append("loops:")
        for L in self.loops or []:
            name = ",".join(L["labels"]) or f"pc{L['header']}"
            if L["ticks_min"] is None:
                o.append(f"  {name}: incomplete loop analysis; bounds unknown")
                continue
            tk = (f"{L['ticks_min']}" if L["ticks_min"] == L["ticks_max"]
                  else f"{L['ticks_min']}..{L['ticks_max']}")
            ck = (f"{L['clks_per_iter_min']:g}" if L["ticks_min"] == L["ticks_max"]
                  else f"{L['clks_per_iter_min']:g}..{L['clks_per_iter_max']:g}")
            o.append(f"  {name}: {L['kind']}, {tk} ticks/iter = {ck} clks/iter mean, "
                     f"{len(L['cycles'])} path(s)"
                     + (", inner loops counted once" if any(
                         o2["header"] != L["header"] and o2["header"] in L["body"] for o2 in self.loops) else "")
                     + (f", stalls at pc {L['stall_in_body']}" if L["stall_in_body"] else ""))
            cd = L["counted"]
            if cd:
                ev = cd["entry_values"]
                s = f"      passes = {cd['passes']} ({cd['reg'].upper()} at entry: " + \
                    (", ".join(map(str, ev)) if ev is not None else "unknown") + ")"
                if "total_ticks" in cd:
                    s += f"; total {'/'.join(map(str, cd['total_ticks']))} ticks = " + \
                         "/".join(f"{x:g}" for x in cd["total_clks"]) + " clks"
                o.append(s)
        if not self.loops:
            o.append("  none")
        if self.checks:
            o.append("")
            o.append(".timing checks:")
            for k in self.checks:
                o.append(f"  {'ok  ' if k['ok'] else 'FAIL'} line {k['line']}: {k['text']}"
                         + ("" if k["ok"] else f"\n       {k.get('error', '')}")
                         + (f"  [measured {k['measured']}]" if k["ok"] else ""))
        return "\n".join(o) + "\n"
