"""Compare arrival times in the simulation with a path of the static timing report, pin by pin.

usage: probe.py make  STA_max.rpt STARTPOINT_REGEX OUTDIR    writes probe.v (a second top module) and probe.json
       probe.py check OUTDIR SIMULATION_LOG                  prints the table; fails if a clock-tree or launch pin differs

For every pin on the path the simulation records the longest time from a rising edge at the clock port to a change of the
pin. The clock tree switches in every cycle, so there the two tools must agree within 3 ps. Further along the path the simulation can
only be earlier, because no program needs to exercise the slowest path in full.
"""
import json
import re
import sys
from pathlib import Path


DERATE = 1.05


def make(report, start, out):
    for path in Path(report).read_text().split("Startpoint: ")[1:]:
        if re.match(start, path):
            break
    else:
        sys.exit(f"no path starts at {start}")
    data = path.split("data arrival time")[0]
    pins = re.findall(r"([\d.]+) ([\^v]) (\S+)/([^\s/]+) \((\w+)\)", data)
    # Both tools count from the clock edge; the driver of the port is in the SDF too, as part of its wire delay.
    # STA makes late paths 5% slower (set_timing_derate in the constraints). The SDF file does not contain that margin.
    rows, v = [], ["`timescale 1ps/1ps\nmodule probe;\n  integer t;\n  always @(posedge tb.clk) t = $time;\n"]
    launched = False
    for i, (at, edge, inst, pin, cell) in enumerate(pins):
        clock = not launched
        if clock and (pin.startswith("Q") or "DOUT" in pin):
            launched = True
        rows.append({"pin": f"{inst}/{pin}", "cell": cell, "edge": edge, "sta": round(float(at) * 1000 / DERATE),
                     "exact": clock})
        ref = "tb.dut." + (f"\\{inst.replace(chr(92), '')} " if not re.fullmatch(r"\w+", inst) else inst) + "." + pin
        when = f"@({ref})" if "[" in pin else f"@({'posedge' if edge == '^' else 'negedge'} {ref})"
        test = "" if "[" not in pin else f"if ({ref} === 1'b{int(edge == '^')}) "
        v.append(f"  integer m{i}; initial m{i} = 0;\n"
                 f"  always {when} {test}if (tb.s >= tb.PRE && $time - t > m{i}) m{i} = $time - t;\n")
    # One memory output, against the number that the SDF file holds: the read delay of the macro alone.
    sdf = Path(out, "corner.sdf").read_text()
    mem = sdf[sdf.index("(INSTANCE core\\.imem0)"):]
    r, f = re.search(r"\(IOPATH A_CLK A_DOUT\[16\] \((\d+)\) \((\d+)\)\)", mem).groups()
    v.append("  integer tm;\n  always @(posedge tb.dut.\\core.imem0 .A_CLK) tm = $time;\n")
    for level, limit in ((1, r), (0, f)):
        i = len(rows)
        rows.append({"pin": "core.imem0/A_CLK to A_DOUT[16]", "cell": "memory read, SDF value", "edge": "v^"[level],
                     "sta": int(limit), "exact": True})
        v.append(f"  integer m{i}; initial m{i} = 0;\n  always @(tb.dut.\\core.imem0 .A_DOUT[16]) if (tb.s >= tb.PRE && "
                 f"tb.dut.\\core.imem0 .A_DOUT[16] === 1'b{level} && $time - tm > m{i}) m{i} = $time - tm;\n")
    v.append("  always @(tb.s) if (tb.s == tb.cycles - 1) begin\n" +
             "".join(f'    $display("PROBE {i} %0d", m{i});\n' for i in range(len(rows))) + "  end\nendmodule\n")
    Path(out, "probe.v").write_text("".join(v))
    Path(out, "probe.json").write_text(json.dumps(rows, indent=1))


def check(out, log):
    rows = json.loads(Path(out, "probe.json").read_text())
    got = dict((int(a), int(b)) for a, b in re.findall(r"^PROBE (\d+) (\d+)", Path(log).read_text(), re.M))
    bad = 0
    print("| pin | cell | STA without its 5% margin, ps after the clock edge | simulation, longest seen |\n|---|---|---|---|")
    for i, r in enumerate(rows):
        g = got.get(i, 0)
        wrong = abs(g - r["sta"]) > 3 if r["exact"] else g > r["sta"] + 5
        bad += wrong
        print(f"| `{r['pin']}` {r['edge']} | {r['cell']} | {r['sta']} | {g}{' DIFFERS' if wrong else ''} |")
    return bad


if __name__ == "__main__":
    sys.exit(make(*sys.argv[2:5]) if sys.argv[1] == "make" else check(*sys.argv[2:4]))
