"""Rebuild the set-up of the first, faulty attempt at this simulation, to explain what it reported.

usage: placeholder.py PREPARED_DIR

That attempt had no wire delays, and the hold limits of the memories were not annotated: they stayed at the 1,000 ps that
the PDK model holds as a placeholder. This script sets all wire delays to 0 and the hold limits of the data pins of the
two instruction memories to 1,000 ps. It is a diagnosis only. No result in the README's table uses it.
"""
import re
import sys
from pathlib import Path

path = Path(sys.argv[1], "corner.sdf")
text, wires = re.subn(r'(\(CELLTYPE "lyr_wire"\).*IOPATH A X) \(\d+\) \(\d+\)', r"\1 (0) (0)", path.read_text())
blocks = re.split(r"(?m)^(?=\(CELL )", text)
limits = 0
for i, b in enumerate(blocks):
    if re.search(r"\(INSTANCE \\?core\\?\.imem[01]\)", b):
        blocks[i], n = re.subn(r"(?m)^(  \(HOLD .*A_DIN\[.*) \(\d+\)\)$", r"\1 (1000))", b)
        limits += n
print(f"{wires} wire delays set to 0, {limits} hold limits set to 1000 ps")
assert wires and limits == 128, "expected 2 memories x 32 bits x 2 edges"
path.write_text("".join(blocks))
