"""Write a Verilator view of the standard cells a netlist uses.

Combinational cells are copied unchanged from the PDK's own Verilog. The only sequential cell in the netlist, the
resettable flop, is a UDP with timing checks there; it is replaced by the equivalent always block. Any other
sequential cell is an error, so a new flop or latch type cannot slip through unmodelled.
"""
import re
import sys

netlist, stdcell, udp, out = sys.argv[1:5]
FLOPS = {"sg13cmos5l_dfrbpq_1", "sg13cmos5l_dfrbpq_2"}
used = set(re.findall(r"^\s*(sg13cmos5l_\w+)\s", open(netlist).read(), re.M))
text = open(stdcell).read()
mods = {m[1]: m[0] for m in re.finditer(r"^module\s+(\w+).*?^endmodule", text, re.M | re.S)}
parts = ["`timescale 1ns/1ps"]
prims = set()
for name in sorted(used):
    if name in FLOPS:
        parts.append(f"module {name} (output reg Q, input CLK, input D, input RESET_B);\n"
                     "  always @(posedge CLK or negedge RESET_B) if (!RESET_B) Q <= 1'b0; else Q <= D;\nendmodule")
        continue
    body = re.sub(r"^\s*specify\b.*?^\s*endspecify", "", mods[name], flags=re.M | re.S)
    p = set(re.findall(r"\b(ihp_\w+)\s*\(", body))
    bad = {x for x in p if "dff" in x or "latch" in x}
    if bad:
        raise SystemExit(f"{name}: sequential primitive {bad} has no Verilator view")
    prims |= p
    parts.append(body)
for m in re.finditer(r"^primitive\s+(\w+).*?^endprimitive", open(udp).read(), re.M | re.S):
    if m[1] in prims:
        parts.append(m[0])
open(out, "w").write("\n\n".join(parts) + "\n")
print(f"{len(used)} cell types, {len(prims)} primitives {sorted(prims)}")
