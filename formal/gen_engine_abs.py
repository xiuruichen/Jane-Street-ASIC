#!/usr/bin/env python3
"""Write formal/engine_abs.sv: the ports of rtl/engine.sv and nothing else. --check: exit 1 if the file is out of date."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
HEAD = """// Abstract engine for f_chip_ni.sv: the ports of rtl/engine.sv, with no logic behind them. chip_ni.sby gives every output a
// free value on every clk (setundef -undriven -anyseq), so this engine can do all that a real engine can do and more: what is
// proven about the logic around it holds for every program.
// Written by formal/gen_engine_abs.py.
"""


def text() -> str:
    src = (ROOT / "rtl/engine.sv").read_text()
    start = src.index("module engine #(")
    return HEAD + src[start:src.index("\n);", start) + 3] + "\nendmodule\n"


if __name__ == "__main__":
    out = ROOT / "formal/engine_abs.sv"
    if "--check" in sys.argv:
        sys.exit(0 if out.read_text() == text() else "formal/engine_abs.sv does not match rtl/engine.sv: run formal/gen_engine_abs.py")
    out.write_text(text(), newline="\n")
