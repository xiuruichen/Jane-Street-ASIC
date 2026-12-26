"""When can the pins of a program change? A static pin-timing checker for .pasm programs.

    python scripts/timing/pintiming.py PROG.pasm [-D NAME=INT] [--fclk HZ] [--json] [--each-pin]
    python scripts/timing/pintiming.py --table docs/verification/pin-timing.md [--check]

It assembles the program, walks every path through it and reports the smallest and largest number of clocks between each two
consecutive pin events. ``; .pintiming`` lines in the program state requirements; the exit status is 2 when one of them fails
and 3 when the program contains something that the tool cannot follow. docs/verification/pin-timing.md describes the model.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from gaps import ANY, CLASSES, adjacency, analyse, classify, event_pins
from pinmodel import EARLY, MODES, ROOT, TXEN, TXIMM, Explorer
from lyrebird.asm import assemble

FW = ROOT / "sw" / "firmware"
EXPLAIN = dict(host="the host", irq="an interrupt flag", external="an input pin", resync="an input edge",
               data="the data", limit="a limit of the tool", unknown="something the tool cannot follow")


def source(path: Path) -> str:
    """Text of a program with its ``.include`` lines expanded (as the test helpers do)."""
    def inc(m):
        return source(path.parent / m.group(1))
    return re.sub(r'^\s*\.include\s+"([^"]+)"[^\n]*$', inc, path.read_text(encoding="utf-8"), flags=re.M)


class Program:
    def __init__(self, src: str, defines: dict | None = None, fclk: int = 60_000_000, each_pin: bool = True,
                 words: list[int] | None = None):
        self.src, self.fclk = src, fclk
        p = self.prog = assemble(src, defines=defines or {})
        self.words = [0] * p.origin + list(p.words if words is None else words)   # words: a changed program
        self.period = max(p.config.div_int * 256 + p.config.div_frac, 512)
        self.ex = ex = Explorer(self.words, p.config).run()
        self.unhandled = list(ex.unhandled)
        self.names: dict[int, str] = {}
        for name, at in p.labels.items():
            self.names.setdefault(at, name)
        self.pins = event_pins(ex)
        self.line = 0
        for n in ex.nodes:
            if n is not None and n[MODES][TXEN]:
                self.line |= ex.pins.line_mask(1, n[MODES][TXIMM])
        self.out = adjacency(ex)
        self.results = {}
        if not self.unhandled:
            self.results["any"] = analyse(ex, ANY, self.out)
            for k in range(16) if each_pin else ():
                if self.pins >> k & 1:
                    self.results[f"P{k}"] = analyse(ex, 1 << k, self.out)

    def at(self, label: int) -> str:
        pc = label % EARLY
        best = max((a for a in self.names if a <= pc), default=None)
        s = f"{pc}" if best is None else f"{pc} ({self.names[best]}{f'+{pc - best}' if pc != best else ''})"
        return s + (" side-set" if label >= EARLY else "")

    def gaps(self, pin: str = "any") -> list[dict]:
        r = self.results.get(pin)
        if r is None:
            return []
        ends: dict[int, bool] = {}
        for (_, b), t in r.tail.items():
            ends[b] = ends.get(b, True) and t.hi is not None
        rows = []
        for (a, b), g in sorted(r.full.items()):
            lo, hi = g.clks(r.slack)
            row = dict(start=a, end=b, min=lo, max=hi, cls=classify(g, r.slack, ends.get(b, True)), why=sorted(g.why))
            c = r.calm.get((a, b))
            if c is not None:
                row["fed_min"], row["fed_max"] = c.clks(r.slack)
                row["fed_cls"] = classify(c, r.slack, ends.get(b, True))
            rows.append(row)
        return rows

    def tails(self, pin: str = "any") -> list[dict]:
        r = self.results.get(pin)
        return [] if r is None else [
            dict(after=a, cause=r.causes[a], end=b, min=t.clks(r.slack)[0], max=t.clks(r.slack)[1])
            for (a, b), t in sorted(r.tail.items())]

    def program_class(self, fed: bool = False) -> str:
        if self.unhandled:
            return "unknown"
        cls = [g.get("fed_cls") if fed else g["cls"] for g in self.gaps()]
        cls = [c for c in cls if c]
        if cls:
            return max(cls, key=CLASSES.index)
        return "line coder only" if self.line else "no pin events"

    # -- requirements ---------------------------------------------------------------------------------------------------
    def requirements(self) -> list[dict]:
        out = []
        for no, text in enumerate(self.src.splitlines(), 1):
            m = re.match(r"\s*;\s*\.pintiming\b(.*)", text)
            if m:
                try:
                    out.append(self._require(m.group(1).strip()))
                except ValueError as x:
                    out.append(dict(name=m.group(1).strip(), ok=False, checked=0, detail=f"line {no}: {x}"))
        return out

    def _clks(self, num: str, unit: str) -> float:
        return float(num) * {"clk": 1, "tick": self.period / 256, "ns": self.fclk / 1e9, "us": self.fclk / 1e6}[unit]

    def _place(self, s: str | None) -> int | None:
        if s is None:
            return None
        name, _, k = s.partition("+")
        if name not in self.prog.labels:
            raise ValueError(f"no label {name}")
        return (self.prog.labels[name] + int(k or 0)) % 256

    def _require(self, text: str) -> dict:
        m = re.fullmatch(r"(\w+):\s*pin\s+(any|\d+)(?:\s+(from|after)\s+(\w+(?:\+\d+)?))?(?:\s+to\s+(\w+(?:\+\d+)?))?"
                         r"\s*(=|>=|<=)\s*([\d.]+)\s*(clk|tick|ns|us)(?:\s*(?:\+-|±)\s*([\d.]+)\s*(%|clk|tick|ns|us))?"
                         r"(\s+fed)?\s*(?:;.*)?", text)
        if not m:
            raise ValueError("cannot read this .pintiming line")
        name, pin, rel, a, b, op, val, unit, tol, tunit, fed = m.groups()
        want = self._clks(val, unit)
        t = 0.0 if tol is None else want * float(tol) / 100 if tunit == "%" else self._clks(tol, tunit)
        a, b, key = self._place(a), self._place(b), "any" if pin == "any" else f"P{int(pin)}"
        if self.unhandled:
            return dict(name=name, ok=False, checked=0, detail="the tool cannot follow this program")
        if key not in self.results and key != "any":
            self.results[key] = analyse(self.ex, 1 << int(pin), self.out)
        if rel == "after":
            rows = [(r["after"], r["end"], r["min"], r["max"]) for r in self.tails(key)]
        elif fed:
            rows = [(r["start"], r["end"], r["fed_min"], r["fed_max"]) for r in self.gaps(key) if "fed_min" in r]
        else:
            rows = [(r["start"], r["end"], r["min"], r["max"]) for r in self.gaps(key)]
        rows = [r for r in rows if (a is None or r[0] % EARLY == a) and (b is None or r[1] % EARLY == b)]
        eps = 1e-6
        bad = [r for r in rows if op != "<=" and r[2] < want - t - eps
               or op != ">=" and (r[3] is None or r[3] > want + t + eps)]
        detail = "" if rows else "no such gap"
        if bad:
            r = bad[0]
            detail = (f"{self.at(r[0])} to {self.at(r[1])}: {r[2]} to {'no maximum' if r[3] is None else r[3]} clk, "
                      f"required {op} {want:g} clk" + (f" +- {t:g}" if t else "")
                      + (f" ({len(bad)} of {len(rows)} gaps fail)" if len(rows) > 1 else ""))
        return dict(name=name, ok=bool(rows) and not bad, checked=len(rows), detail=detail)

    # -- output ---------------------------------------------------------------------------------------------------------
    def as_json(self) -> dict:
        return dict(clocks_per_tick=self.period / 256, program_class=self.program_class(),
                    program_class_fed=self.program_class(True), line_coder_pins=[k for k in range(16) if self.line >> k & 1],
                    widened=sorted(self.ex.widened), unhandled=self.unhandled, requirements=self.requirements(),
                    pins={p: dict(gaps=self.gaps(p), tails=self.tails(p)) for p in self.results})

    def text(self, name: str, each_pin: bool = False) -> str:
        def rng(lo, hi):
            return f"{lo} clk" if lo == hi else f"{lo} clk or more" if hi is None else f"{lo} to {hi} clk"
        o = [f"{name}: {self.program_class()}; with a host that is never late: {self.program_class(True)}",
             f"  tick: {self.period / 256:g} clk ({self.period / 256 / self.fclk * 1e9:.4g} ns)"]
        o += [f"  NOT HANDLED: {u}" for u in self.unhandled]
        if self.line:
            o.append("  line coder drives " + ", ".join(f"P{k}" for k in range(16) if self.line >> k & 1)
                     + ": its bits change on ticks only, at least 1 tick apart; they depend on the data and are not listed")
        for p in self.results if each_pin else [p for p in self.results if p == "any"]:
            o.append(f"  {'any pin' if p == 'any' else p}:")
            for g in self.gaps(p):
                s = f"    {self.at(g['start'])} to {self.at(g['end'])}: {rng(g['min'], g['max'])}, {g['cls']}"
                if g["max"] is None:
                    s += " (open because of " + ", ".join(EXPLAIN.get(w, w) for w in g["why"]) + ")"
                    if g.get("fed_max") is not None:
                        s += f"; host never late: {rng(g['fed_min'], g['fed_max'])}"
                o.append(s)
            for t in self.tails(p):
                o.append(f"    after the {t['cause']} wait at {self.at(t['after'])} to {self.at(t['end'])}: "
                         f"{rng(t['min'], t['max'])}")
        for r in self.requirements():
            o.append(f"  {'PASS' if r['ok'] else 'FAIL'} {r['name']} ({r['checked']} gaps)"
                     + (f": {r['detail']}" if r["detail"] else ""))
        return "\n".join(o)


# -- table ------------------------------------------------------------------------------------------------------------------
def row(path: str) -> dict:
    p = Program(source(Path(path)), each_pin=False)
    g = p.gaps()
    finite = [x["max"] for x in g if x["max"] is not None]
    return dict(name=Path(path).stem, tick=p.period / 256, cls=p.program_class(), fed=p.program_class(True),
                hist=dict(Counter(x["cls"] for x in g)), fhist=dict(Counter(x["fed_cls"] for x in g if "fed_cls" in x)),
                min=min((x["min"] for x in g), default=None), maxfin=max(finite, default=None),
                tail=max((t["max"] for t in p.tails() if t["max"] is not None), default=None),
                line=bool(p.line), unhandled=p.unhandled, widened=sorted(p.ex.widened))


# Programs without pins that prepare the words of a program on the other engine.
FEEDS = {"i2c_ctrl": ("ds1307_rtc", "edid_read", "eeprom24_rw", "lm75_ctl", "nunchuk_poll", "pcf8563_rtc", "tca6408a_gpio",
                      "uart_i2c_bridge"),
         "spdif_line": ("spdif_tx",), "aud_trace": ("aud_feed",)}


def no_pins(rows: list[dict]) -> str:
    none = {r["name"] for r in rows if r["cls"] == "no pin events"}
    fed = [n for v in FEEDS.values() for n in v]
    assert none.issuperset(fed), "FEEDS names a program that has pin events"
    to = ", ".join(f"`{k}` ({', '.join(f'`{n}`' for n in v)})" for k, v in FEEDS.items())
    return (f"*No pin events* is not a gap in the analysis: these {len(none)} programs never write a pin. {len(none) - len(fed)} "
            f"of them only receive or measure. The other {len(fed)} prepare words for a second program on the other engine, and "
            f"the pins are analysed in the row of that program: {to}. In such a pair the first program takes the place of the "
            "host in the classes above.")


def table(jobs: int) -> str:
    files = [str(f) for f in sorted(FW.glob("*.pasm"))]
    if jobs > 1:
        with ProcessPoolExecutor(jobs) as pool:
            rows = list(pool.map(row, files))
    else:
        rows = [row(f) for f in files]
    head = (Path(__file__).with_name("pin-timing-head.md")).read_text(encoding="utf-8")
    names = [*CLASSES, "line coder only", "no pin events"]
    a, b = Counter(r["cls"] for r in rows), Counter(r["fed"] for r in rows)
    ga, gb = Counter(), Counter()
    for r in rows:
        ga.update(r["hist"])
        gb.update(r["fhist"])
    o = [head.rstrip(), "", "## Summary", "",
         f"{len(rows)} programs. A program has the class of its worst gap, in the order of the table.", "",
         "| Class | Programs, any host | Programs, host never late | Gaps, any host | Gaps, host never late |",
         "|---|---:|---:|---:|---:|"]
    o += [f"| {n} | {a[n]} | {b[n]} | {ga[n]} | {gb[n]} |" for n in names if a[n] or b[n]]
    o += ["", no_pins(rows)]
    o += ["", "## All programs", "",
          "Gaps are between consecutive events on any pin, in clocks. *Gaps* counts them per class: "
          "F fixed, B bounded, A anchored, D data, H host, U unknown. "
          "*Longest bounded* is the largest maximum among the gaps that have one. "
          "*After a wait* is the largest time from the end of a wait to the next pin event.", "",
          "| Program | Clocks per tick | Class, any host | Class, host never late | Gaps | Shortest | Longest bounded | After a wait |",
          "|---|---:|---|---|---|---:|---:|---:|"]
    for r in rows:
        h = " ".join(f"{r['hist'][c]}{c[0].upper()}" for c in CLASSES if r["hist"].get(c)) or "none"
        dash = lambda v: "" if v is None else str(v)                                                         # noqa: E731
        o.append(f"| `{r['name']}`{' (line coder)' if r['line'] else ''} | {r['tick']:g} | {r['cls']} | {r['fed']} | {h} | "
                 f"{dash(r['min'])} | {dash(r['maxfin'])} | {dash(r['tail'])} |")
    un = [f"- `{r['name']}`: {u}" for r in rows for u in r["unhandled"]]
    o += ["", "## Not handled", "", *(un or ["Nothing: the tool follows every instruction of every program."]), ""]
    return "\n".join(o)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("program", nargs="*", type=Path)
    ap.add_argument("-D", action="append", default=[], metavar="NAME=INT")
    ap.add_argument("--fclk", type=int, default=60_000_000)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--each-pin", action="store_true")
    ap.add_argument("--table", type=Path)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("-j", type=int, default=1)
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if a.table:
        new = table(a.j)
        if a.check:
            same = a.table.exists() and a.table.read_text(encoding="utf-8") == new
            print(f"{a.table}: {'current' if same else 'OUT OF DATE, run with --table and without --check'}")
            return 0 if same else 1
        a.table.write_text(new, encoding="utf-8", newline="\n")
        return 0
    defines = {k: int(v, 0) for k, v in (d.split("=", 1) for d in a.D)}
    rc, js = 0, {}
    for f in a.program:
        p = Program(source(f), defines, a.fclk, a.json or a.each_pin)
        if a.json:
            js[f.stem] = p.as_json()
        else:
            print(p.text(f.stem, a.each_pin))
        rc = max(rc, 3 if p.unhandled else 0, 2 if any(not r["ok"] for r in p.requirements()) else 0)
    if a.json:
        print(json.dumps(js, indent=1))
    return rc


if __name__ == "__main__":
    sys.exit(main())
