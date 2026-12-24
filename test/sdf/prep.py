"""Prepare a routed netlist, its extracted SDF file and the PDK cell models for a simulation with real delays.

usage: prep.py NETLIST.v CORNER.sdf PDK_VERILOG_ROOT OUTDIR [--late | --early] [--plant INSTANCE PS]

The simulator (OSS-CVC) cannot take the three inputs as they are: it crashes on SDF wire delays, it does not match the
SRAM entries, and it lets the limit for a falling input overwrite the limit for a rising one. This script removes these
obstacles without dropping a number. See README.md for the reasons. It writes:

    netlist.v   the same netlist, with one `lyr_wire` cell in front of every input pin whose wire has a delay
    models.v    the PDK models, with every timing check as separate $setup, $hold, $recovery and $removal checks
    corner.sdf  every cell delay, wire delay and timing check, in picoseconds
    counts.json how many entries of each kind went in and came out

Every wire entry is checked against the netlist: its source pin must drive the net at its sink pin.
"""
import argparse
import collections
import json
import re
import sys
from pathlib import Path

TRIPLE = re.compile(r"\((-?[\d.]+):(-?[\d.]+):(-?[\d.]+)\)")
OUTPUT_PINS = {"X", "Y", "Q", "Q_N", "L_HI", "L_LO", "GCLK"}


def ps(text):
    v = float(text) * 1000
    assert abs(v - round(v)) < 1e-6, text
    return round(v)


class Netlist:
    """The flat netlist: a list of statements, and for each instance its cell and pins."""
    INST = re.compile(r"^ (\w+) (\\\S+ |\w+) ?\((\..*?)\);$", re.S | re.M)
    PIN = re.compile(r"\.(\w+)\s*\((\{.*?\}|\\\S+ (?:\[\d+\])?|[^(){}]*)\)", re.S)

    def __init__(self, text):
        self.text = text
        self.pins = {}       # instance -> {pin: [net, ...]}, most significant bit first
        self.cell = {}
        self.spans = {}      # instance -> (start, end) of the pin list
        for m in self.INST.finditer(text):
            name = m[2].strip().lstrip("\\")
            pins = {}
            for p in self.PIN.finditer(m[3]):
                e = p[2].strip()
                nets = e[1:-1].split(",") if e.startswith("{") else [e]
                pins[p[1]] = [" ".join(n.split()) for n in nets]
            assert name not in self.cell, name
            assert len(pins) == len(re.findall(r"(?:^|\n\s*)\.\w+\s*\(", m[3])), f"pins of {name} not understood"
            self.cell[name], self.pins[name], self.spans[name] = m[1], pins, m.span(3)
        self.alias = {a.strip(): b.strip() for a, b in re.findall(r"^ assign (.*?) = (.*?);$", text, re.M)}

    def bit(self, inst, pin):
        """Returns (pin name, index into its list of nets)."""
        m = re.fullmatch(r"(\w+)\[(\d+)\]", pin)
        if not m:
            return pin, 0
        return m[1], len(self.pins[inst][m[1]]) - 1 - int(m[2])


def split_ref(ref):
    """SDF 'core\\.imem0.A_DIN[3]' -> ('core.imem0', 'A_DIN[3]'); a chip port has no instance."""
    m = re.fullmatch(r"(?:(.*?)(?<!\\)\.)?([^.]+)", ref)
    unescape = lambda s: re.sub(r"\\(.)", r"\1", s) if s else s
    return unescape(m[1]), unescape(m[2])


def insert_wires(nl, entries, count):
    """Put a lyr_wire cell in front of every sink. Returns the new netlist and [(cell, rise, fall)]."""
    new, wires, decl, body = {}, [], [], []
    ports = {}
    seen = set()
    for src, dst, rise, fall in entries:
        assert dst not in seen, f"two wire entries for {dst}"
        seen.add(dst)
        si, sp = split_ref(src)
        di, dp = split_ref(dst)
        if si is None:
            net = sp
        else:
            p, i = nl.bit(si, sp)
            net = nl.pins[si][p][i]
        if di is None:
            assert net == dp or nl.alias.get(dp) == net, f"{src} does not drive {dst}"
        else:
            p, i = nl.bit(di, dp)
            assert nl.pins[di][p][i] == net, f"{src} drives {net}, {dst} is on {nl.pins[di][p][i]}"
        count["wire entries checked against the netlist"] += 1
        if rise == 0 and fall == 0:
            count["wire entries of 0 ps"] += 1
            continue
        n = len(wires)
        wires.append((f"iw{n}", rise, fall))
        if di is None:
            count["wire cells at chip outputs"] += 1
            ports[dp] = (n, net)
        else:
            new.setdefault(di, {})[(p, i)] = f"wn{n}"
            decl.append(f" wire wn{n};\n")
            body.append(f" lyr_wire iw{n} (.X(wn{n}), .A({net} ));\n")
    count["wire cells inserted"] = len(wires)

    out, at, text = [], 0, nl.text
    for inst, (a, b) in nl.spans.items():
        if inst not in new:
            continue
        pins = {p: list(v) for p, v in nl.pins[inst].items()}
        for (p, i), w in new[inst].items():
            assert p not in OUTPUT_PINS, (inst, p)
            pins[p][i] = w
        out += [text[at:a], ",\n    ".join(
            f".{p}({'{' + ', '.join(x + ' ' for x in v) + '}' if len(v) > 1 else v[0] + ' '})" for p, v in pins.items())]
        at = b
    text = "".join(out) + text[at:]
    for port, (n, net) in ports.items():
        inner = f"wp{n}"
        if port in nl.alias:                       # assign port = net;
            text, k = re.subn(rf"^ assign {re.escape(port)} = .*?;$", "", text, flags=re.M)
            assert k == 1
            decl.append(f" wire {inner};\n assign {inner} = {net} ;\n")
        else:                                      # a cell drives the port directly
            text, k = re.subn(rf"\(\s*{re.escape(port)}\s*\)", f"({inner})", text)
            assert k >= 1, port
            body[:] = [x.replace(f".A({port} )", f".A({inner} )") for x in body]
            decl.append(f" wire {inner};\n")
        body.append(f" lyr_wire iw{n} (.X({port}), .A({inner}));\n")
    head = text.index(";\n\n") + 2
    end = text.rindex("endmodule")
    return "`timescale 1ps/1ps\n" + text[:head] + "".join(decl) + text[head:end] + "".join(body) + text[end:], wires


def convert_sdf(path, pick, count):
    """Returns (wire entries, [(celltype, instance, delay text, checks)])."""
    text = path.read_text()
    assert "(TIMESCALE 1ns)" in text and "(DIVIDER .)" in text
    choose = {"late": max, "early": min}[pick]

    def triple(m, how=choose):
        return "(%d)" % how(ps(x) for x in m.groups())

    wires, cells = [], []
    for block in re.split(r"(?m)^ \(CELL\n", text)[1:]:
        kind = re.search(r'\(CELLTYPE "(.*?)"\)', block)[1]
        inst = re.search(r"\(INSTANCE ?(.*?)\)\n", block)[1]
        for m in re.finditer(r"\(INTERCONNECT (\S+) (\S+) (\([^()]*\))(?: (\([^()]*\)))?\)", block):
            r, f = (int(TRIPLE.sub(triple, x)[1:-1]) for x in (m[3], m[4] or m[3]))
            wires.append((m[1], m[2], r, f))
        assert block.count("(INTERCONNECT") == (len(wires) if not inst else 0)
        count["wire entries in the SDF"] += block.count("(INTERCONNECT")
        if not inst:
            assert "IOPATH" not in block
            continue
        delay, _, checks = block.partition("(TIMINGCHECK")
        delay = delay[delay.index("(ABSOLUTE") + 9:]
        delay = TRIPLE.sub(triple, delay)
        # Keep what stands between "(ABSOLUTE" and its closing bracket.
        depth = 1
        for i, ch in enumerate(delay):
            depth += (ch == "(") - (ch == ")")
            if depth == 0:
                delay = delay[:i]
                break
        count["cell delays in the SDF"] += block.count("(IOPATH")
        count["cell delays written"] += delay.count("(IOPATH")
        lim = {}
        for line in checks.splitlines():
            m = re.match(r"\s*\((SETUP|HOLD|RECOVERY|REMOVAL|WIDTH|PERIOD)\b(.*)\)$", line)
            if not m:
                assert not re.search(r"\w", line), line
                continue
            count[f"{m[1]} in the SDF"] += 1
            # The largest of the three numbers is the strictest limit.
            v = max(ps(x) for x in TRIPLE.search(m[2]).groups())
            what = TRIPLE.sub("", m[2])
            what = re.sub(r"\(COND \w+ (\([^()]*\)|[\w\[\]]+)\)", r"\1", what).split()
            what = " ".join(what).replace("( ", "(")
            if m[1] in ("SETUP", "HOLD"):
                data, ref = re.fullmatch(r"(?:\((?:pos|neg)edge (\S+?)\)|\S+) (\(\w+ \w+\))", what), None
                pin = data[1] or what.split()[0]
                key = (m[1], pin, data[2])
            else:
                key = (m[1], what)
            lim[key] = max(v, lim.get(key, -10**9))
        cells.append((kind, inst, delay.strip(), lim))
    return wires, cells


def write_sdf(cells, wires, plant, out, count):
    f = ['(DELAYFILE (SDFVERSION "3.0") (DESIGN "tt_um_lyrebird") (DIVIDER .) (TIMESCALE 1ps)\n']
    for name, r, fa in wires:
        f.append(f'(CELL (CELLTYPE "lyr_wire") (INSTANCE {name}) (DELAY (ABSOLUTE (IOPATH A X ({r}) ({fa})))))\n')
    planted = 0
    for kind, inst, delay, lim in cells:
        if plant and inst.replace("\\", "") == plant[0]:
            extra = int(plant[1])
            delay = re.sub(r"\((\d+)\)", lambda m: f"({int(m[1]) + extra})", delay)
            planted += 1
        f.append(f'(CELL (CELLTYPE "{kind}") (INSTANCE {inst})\n (DELAY (ABSOLUTE\n    {delay}))\n')
        if lim:
            f.append(" (TIMINGCHECK\n")
            for key, v in lim.items():
                if v < 0:
                    count[f"negative {key[0]} limits set to 0"] += 1
                    v = 0
                if key[0] in ("SETUP", "HOLD"):
                    for edge in ("posedge", "negedge"):
                        f.append(f"  ({key[0]} ({edge} {key[1]}) {key[2]} ({v}))\n")
                        count["check limits written"] += 1
                else:
                    f.append(f"  ({key[0]} {key[1]} ({v}))\n")
                    count["check limits written"] += 1
            f.append(" )\n")
        f.append(")\n")
    f.append(")\n")
    assert not plant or planted == 1, f"no cell {plant}"
    out.write_text("".join(f))


def split_checks(text):
    """$setuphold and $recrem become two checks each. CVC does not drive their delayed copies, so they are assigned."""
    text = re.sub(r"\$setuphold ?\((\w+ \w+), (\w+ \w+), 0, 0, notifier,,, \w+, \w+\);",
                  r"$setup (\2, \1, 0, notifier); $hold (\1, \2, 0, notifier);", text)
    text = re.sub(r"\$recrem ?\((\w+ \w+), (\w+ \w+), 0, 0, notifier,,, \w+, \w+\);",
                  r"$recovery (\1, \2, 0, notifier); $removal (\1, \2, 0, notifier);", text)
    assert "$setuphold" not in text and "$recrem" not in text

    def assign(m):
        names = [n.strip() for n in m[1].split(",")]
        assert all(n.startswith("delayed_") for n in names), names
        return m[0] + "".join(f"\n\tassign {n} = {n[8:]};" for n in names)
    return re.sub(r"(?m)^\s*wire\s+(delayed_[^;]+);", assign, text)


def sram_model(text):
    """The same memory, with one path and one check per bit, because the SDF file has one entry per bit."""
    body, rest = text.split("     specify\n", 1) if "     specify\n" in text else re.split(r"\n\s*specify\s*\n", text, maxsplit=1)
    rest = re.split(r"endspecify", rest, maxsplit=1)[1]
    text_ports = dict((n, int(w)) for w, n in re.findall(r"input \[(\d+):0\] (A_\w+);", text))
    body = re.sub(r"(?m)^(\s*wire\s*(?:\[[^\]]*\])?\s*(\w+)_DELAY;)", r"\1 assign \2_DELAY = \2;", body)
    s = ["\n    specify\n"]
    for i in range(32):
        s.append(f"      (posedge A_CLK => (A_DOUT[{i}] : A_DIN[{i}])) = 0;\n")
    for b in ("A_", "A_BIST_"):
        clk = f"posedge {b}CLK"
        s.append(f"      $width(posedge {b}CLK, 0, 0, notifier); $width(negedge {b}CLK, 0, 0, notifier);\n")
        pins = [("MEN", None)] + [(p, f"{b}MEN") for p in ("REN", "WEN")]
        for bus, cond in (("ADDR", "RW_ACCESS"), ("DIN", "W_ACCESS"), ("BM", "W_ACCESS")):
            pins += [(f"{bus}[{i}]", b + cond) for i in range(text_ports[b + bus] + 1)]
        for p, cond in pins:
            ref = clk + (f" &&& {cond}" if cond else "")
            for e in ("posedge", "negedge"):
                s.append(f"      $setup({e} {b}{p}, {ref}, 0, notifier); $hold({ref}, {e} {b}{p}, 0, notifier);\n")
    return body + "".join(s) + "    endspecify" + rest


def name_open_outputs(netlist, model_text):
    """Write unconnected outputs (clock load cells) as `.X()`, so that a really missing pin would stand out in the log."""
    outputs = {m[1]: re.findall(r"^\s*output\s+(\w+)\s*;", m[0], re.M)
               for m in re.finditer(r"(?ms)^module (\w+) .*?^endmodule", model_text)}

    def add(m):
        missing = [o for o in outputs.get(m[1], []) if not re.search(rf"\.{o}\s*\(", m[3])]
        return f" {m[1]} {m[2]} ({m[3]}{''.join(f',{chr(10)}    .{o}()' for o in missing)});"
    return Netlist.INST.sub(add, netlist)


def models(root, cells, out):
    std = root / "sg13cmos5l_stdcell" / "verilog"
    sram = root / "sg13cmos5l_sram" / "verilog"
    parts = [(std / "sg13cmos5l_udp.v").read_text(), split_checks((std / "sg13cmos5l_stdcell.v").read_text()),
             (sram / "RM_IHPSG13_1P_core_behavioral_bm_bist.v").read_text()]
    parts += [sram_model((sram / f"{c}.v").read_text()) for c in sorted(cells) if c.startswith("RM_")]
    parts.append("`celldefine\nmodule lyr_wire (X, A);\n  output X;\n  input A;\n  buf (X, A);\n"
                 "  specify\n    (A => X) = 0;\n  endspecify\nendmodule\n`endcelldefine\n")
    text = "\n".join(parts)
    # Only the cells that the chip uses: an unused module would become a second top module.
    text = re.sub(r"(?ms)^module (sg13cmos5l_\w+) .*?^endmodule", lambda m: m[0] if m[1] in cells else "", text)
    assert all(re.search(rf"(?m)^module {c}\b", text) for c in cells)
    text = re.sub(r"\bspecify\s*endspecify\b", "", text)          # tie, fill and antenna cells
    text = re.sub(r"`timescale\s+\S+\s*/\s*\S+", "`timescale 1ps/1ps", text)
    out.write_text("`timescale 1ps/1ps\n" + text)


def main():
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("netlist", type=Path)
    a.add_argument("sdf", type=Path)
    a.add_argument("pdk", type=Path, help="libs.ref of the PDK")
    a.add_argument("out", type=Path)
    a.add_argument("--early", action="store_const", const="early", default="late", dest="pick",
                   help="use the smallest number of each delay triple (default: the largest)")
    a.add_argument("--plant", nargs=2, metavar=("INSTANCE", "PS"), help="slow one cell down (negative control)")
    a = a.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    count = collections.Counter()
    source = a.netlist.read_text()
    models(a.pdk, set(re.findall(r"^ ((?:sg13cmos5l|RM)_\w+) ", source, re.M)), a.out / "models.v")
    nl = Netlist(name_open_outputs(source, (a.out / "models.v").read_text()))
    entries, cells = convert_sdf(a.sdf, a.pick, count)
    text, wires = insert_wires(nl, entries, count)
    for kind, inst, *_ in cells:
        name = inst.replace("\\", "")
        assert nl.cell.get(name) == kind, f"SDF cell {inst} ({kind}) is not in the netlist"
    count["cells in the SDF"], count["cells with pins in the netlist"] = len(cells), len(nl.cell)
    timed = {i.replace("\\", "") for _, i, *_ in cells}
    untimed = collections.Counter(c for n, c in nl.cell.items() if n not in timed)
    count.update({f"cells without SDF entry: {c}": v for c, v in untimed.items()})
    (a.out / "netlist.v").write_text(text)
    write_sdf(cells, wires, a.plant, a.out / "corner.sdf", count)
    (a.out / "counts.json").write_text(json.dumps(count, indent=1) + "\n")
    for k, v in count.items():
        print(f"{v:8d}  {k}")


if __name__ == "__main__":
    sys.exit(main())
