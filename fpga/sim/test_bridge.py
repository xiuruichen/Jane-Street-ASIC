"""The board's self-test on the RTL behind the USB bridge: ``python fpga/sim/test_bridge.py SIM``."""
import random
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from board import BoardHost, self_test  # noqa: E402


class Pipe:
    def __init__(self, sim, ppm, seed):
        self.p = subprocess.Popen([sim, str(ppm), str(seed)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def write(self, data):
        self.p.stdin.write(struct.pack("<II", len(data), len(data) - 2) + data)
        self.p.stdin.flush()

    def read(self, n):
        return self.p.stdout.read(n)


class Host(BoardHost):
    def idle(self, clks):           # an empty frame passes 20 bit times and more
        for _ in range(clks // 2500 + 1):
            self.port.write(b"\0\0")


for seed, ppm in enumerate((0, 10000, -10000), 1):
    h = Host(Pipe(sys.argv[1], ppm, seed))
    self_test(h, random.Random(seed))
    h.port.p.stdin.close()
    assert h.port.p.wait() == 0
    print(f"passed with the PC's bit rate off by {ppm} ppm")
