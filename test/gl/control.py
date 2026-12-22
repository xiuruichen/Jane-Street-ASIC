"""Negative control of the gate-level replay: it must accept a correct trace and reject a trace with one wrong bit."""
import subprocess
import sys

from fw_helpers import Bench, build

b = Bench()
pins = bytearray()
step = b.chip.step


def record(ui=0, uio=0):
    out = step(ui, uio)
    pins.extend((ui & 255, uio & 255, *out))
    return out


b.chip.step = record
b.load(0, build("uart_tx_line.pasm"), tx_ring=(0, 16))
b.host.start(1)
b.host.tx_push(0, list(b"Hi"))
b.run(14000)


def run(data):
    p = subprocess.run([sys.argv[1], "7"], input=bytes(data), capture_output=True)
    return p.returncode, p.stdout.decode().strip()


n = len(pins) // 5
edges = sum(pins[5 * i + 2] != pins[5 * i - 3] for i in range(1, n))
assert edges > 10, f"the trace is almost idle ({edges} output changes)"
assert run(pins) == (0, f"OK {n}"), run(pins)
for clk, byte, bit in ((n - 1, 2, 4), (n // 2, 3, 0), (n // 3, 4, 7)):
    bad = bytearray(pins)
    bad[5 * clk + byte] ^= 1 << bit
    rc, text = run(bad)
    assert rc == 1 and text.startswith(f"MISMATCH clk {clk}:"), (rc, text)
print(f"control passed: {n} clocks accepted, 3 single-bit errors rejected at the right clock")
