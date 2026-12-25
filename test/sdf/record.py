#!/usr/bin/env python3
"""Save the pins of a firmware test as vectors. Give this file to test/gl/gl_shadow.py as its --gl-sim.

The plugin passes the pins of each chip that a test simulates on stdin, five bytes per clock: ui_in, uio_in, uo_out,
uio_out, uio_oe. The outputs are those of the golden model. They go to $REC/<number>.hex."""
import os
import sys
from pathlib import Path

data = sys.stdin.buffer.read()
n = len(data) // 5
out = Path(os.environ["REC"])
name = out / f"{len(list(out.glob('*.hex'))):02d}.hex"
name.write_text(f"{n}\n" + "".join(data[i:i + 5].hex() + "\n" for i in range(0, n * 5, 5)))
print(f"OK {n}")
