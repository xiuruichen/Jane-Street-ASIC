"""Plant faults in the final netlist. Each must make the proof fail, at exactly the obligations listed here.

usage: controls.py NETLIST GOLD.json WORKDIR gate.sh...   (called by run.sh)

A fault that is only "not proved" is not enough: Yices must give a counterexample for every obligation that fails.
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from prove import prove  # noqa: E402
from sat import run  # noqa: E402

E0, E1, H = "core.u_chip.g_eng[0].u_engine.", "core.u_chip.g_eng[1].u_engine.", "core.u_chip.u_host."


def cell(text, name):
    m = re.search(rf"^\s*\w+ {re.escape(name)}\s*\(.*?\);", text, re.S | re.M)
    if not m:
        raise SystemExit(f"no cell {name}")
    return m


def pin(block, p):
    m = re.search(rf"\.{p}\(([^()]*)\)", block)
    if not m:
        raise SystemExit(f"no pin {p}")
    return m


def tie(text, name, p, net):
    c = cell(text, name)
    m = pin(c[0], p)
    return text[:c.start() + m.start(1)] + net + text[c.start() + m.end(1):]


def swap(text, n1, p1, n2, p2):
    a, b = pin(cell(text, n1)[0], p1)[1], pin(cell(text, n2)[0], p2)[1]
    return tie(tie(text, n1, p1, b), n2, p2, a)


def retype(text, name, old, new):
    c = cell(text, name)
    if not c[0].split()[0] == old:
        raise SystemExit(f"{name} is not a {old}")
    return text[:c.start()] + c[0].replace(old, new, 1) + text[c.end():]


def swap_address(text, macro, i, j):
    c = cell(text, macro)
    m = re.search(r"\.A_ADDR\(\{(.*?)\}\)", c[0], re.S)
    bits = m[1].split(",")
    i, j = len(bits) - 1 - i, len(bits) - 1 - j
    bits[i], bits[j] = bits[j], bits[i]
    return text[:c.start() + m.start(1)] + ",".join(bits) + text[c.start() + m.end(1):]


def add(text, line):
    i = text.rindex("endmodule")
    return text[:i] + line + "\n" + text[i:]


FAULTS = [
    ("swapped cell: a NOR2 becomes a NAND2", lambda t: retype(t, "_29540_", "sg13cmos5l_nor2_1", "sg13cmos5l_nand2_1"),
     {f"flop: {E1}smask_sh_q[4].D"}),
    ("swapped inputs A0 and A1 of a multiplexer", lambda t: swap(t, "_32412_", "A0", "_32412_", "A1"),
     {f"flop: {E1}u_crc_core.poly[9].D"}),
    ("stuck net: one gate input at 1", lambda t: tie(t, "_29502_", "A1", "1'b1"),
     {f"flop: {H}u_regs.g_e[1].u_regs.tx_base_q[8].D"}),
    ("two flops with each other's D", lambda t: swap(t, "_57230_", "D", "_57046_", "D"),
     {f"flop: {E1}u_txf.mem[1][30].D", f"flop: {E0}u_txf.mem[0][6].D"}),
    ("data memory address bits 2 and 3 swapped", lambda t: swap_address(t, "\\core.dmem", 2, 3),
     {"SRAM pin: core.dmem.A_ADDR[2]", "SRAM pin: core.dmem.A_ADDR[3]"}),
    ("one bit of the recoded state register stuck at 0", lambda t: tie(t, "_55105_", "D", "1'b0"),
     {f"one-hot register: {H}u_spi.cur_q[1].D", "invariant: one-hot register stays one-hot"}),
    ("a duplicated flop loads something else", lambda t: tie(t, "_56886_", "D", "_00879_"),
     {f"invariant: copy _00002_ of {E0}u_rxf.rd_q[0]"}),
    ("the reset pin of one flop at 0", lambda t: tie(t, "_55492_", "RESET_B", "1'b0"),
     {"flop reset pin: core.u_chip.ring_cfg[9].RESET_B"}),
    ("one flop on another clock", lambda t: tie(t, "_55417_", "CLK", "_00002_"),
     {"flop clock: core.u_chip.r_tx_base[17].CLK"}),
    ("the reset synchroniser never sees the reset", lambda t: tie(t, "_55097_", "D", "1'b0"),
     {"flop: core.u_rst_sync.s1.D", "reset: clock 1: first synchroniser flop is 1"}),
    ("the self-test input of the data memory switched on", lambda t: tie(t, "\\core.dmem", "A_BIST_EN", "1'b1"),
     {"SRAM pin: core.dmem.A_BIST_EN[0]"}),
]
REJECTED = [
    ("a net with two drivers", lambda t: add(t, " sg13cmos5l_inv_1 planted (.A(net2479),\n    .Y(_00039_));"),
     r"multiple conflicting drivers|two drivers"),
    ("a cell model defined in the netlist file",
     lambda t: t + "\nmodule sg13cmos5l_nor2_1 (output Y, input A, input B);\nendmodule\n", r"must define tt_um_lyrebird and nothing else"),
    ("a missing gate", lambda t: t[:cell(t, "_32412_").start()] + t[cell(t, "_32412_").end():], r"no driver|undriven"),
]


def main():
    netlist, gold, work, *gate = sys.argv[1:]
    text, state_map, bad = open(netlist).read(), f"{HERE}/state_map.json", 0
    for k, (what, fault, want) in enumerate(FAULTS + REJECTED):
        d = f"{work}/control{k + 1}"
        os.makedirs(d, exist_ok=True)
        new = fault(text)
        if new == text:
            raise SystemExit(f"{what}: nothing changed")
        with open(f"{d}/netlist.v", "w") as f:
            f.write(new)
        r = subprocess.run([*gate, f"{d}/netlist.v", d], capture_output=True, text=True)
        log = r.stdout + r.stderr
        if r.returncode == 0:
            r = subprocess.run([sys.executable, "-I", f"{HERE}/miter.py", gold, f"{d}/gate.json", state_map, d, "--x", "0"],
                               capture_output=True, text=True)
            log += r.stdout + r.stderr
        if isinstance(want, str):
            m = re.search(rf"^.*(?:{want}).*$", log, re.M)
            ok, got = r.returncode != 0 and bool(m), m[0].strip()[:150] if m else log[-300:]
            print(f"{'ok ' if ok else 'BAD'} rejected: {what}: {got}")
        elif r.returncode:
            ok = False
            print(f"BAD {what}: the proof was not reached: {log[-300:]}")
        else:
            left, total = prove(d)
            res = run(gold, f"{d}/gate.json", state_map, d, only=left)
            got, sat = {": ".join(p) for p, _ in res}, sum(r == "sat" for _, r in res)
            ok = got == want and sat == len(res) > 0
            print(f"{'ok ' if ok else 'BAD'} {what}: {len(res)} of {sum(map(len, total.values()))} obligations fail, "
                  f"{sat} with a counterexample: {'; '.join(sorted(got)[:6])}")
        bad += not ok
        sys.stdout.flush()
    n = len(FAULTS) + len(REJECTED)
    print(f"controls: {n - bad} of {n} as expected")
    sys.exit(bool(bad))


main()
