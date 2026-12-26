"""Build example.pasm, load it into the chip over its SPI pins, send data and check the waveform.

    python examples/new-protocol/run.py                     # clock-exact model
    python examples/new-protocol/run.py --rtl build         # the same pins on the RTL as well (needs Verilator)
    python examples/new-protocol/run.py --data "any text"

The check below is written from the protocol, not from the program. If you change the sync word, the bit rate or the
polarity in only one of the two files, it fails. The CRC polynomial is a value that the host loads, so it stands only here:
it configures the chip's CRC unit and the separate bit-by-bit check in crc8().
"""
import argparse
import subprocess
import sys
from bisect import bisect_right
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "sw"), str(ROOT / "sw" / "tests")]

from fw_helpers import Bench  # noqa: E402
from lyrebird.asm import assemble  # noqa: E402
from lyrebird.crc import CrcConfig  # noqa: E402
from lyrebird.trace import write_vcd  # noqa: E402

# The protocol, as its receiver knows it. EDIT these together with example.pasm.
SYNC = 0x2DD4
BIT = 60_000_000 / 2_000_000        # clocks per bit
ONE_IS = (0, 1)                     # levels of the two halves of a Manchester 1
CRC_POLY, CRC_INIT = 0x2F, 0xFF     # any polynomial up to 32 bits; the host loads it with the program


def crc8(data):
    r = CRC_INIT
    for byte in data:
        r ^= byte
        for _ in range(8):
            r = (r << 1 ^ (CRC_POLY if r & 0x80 else 0)) & 0xFF
    return r


def receive(changes, n):
    """Decode one frame with ``n`` data bytes from the edges on the wire. Returns (sync, data, crc)."""
    times = [c for c, _ in changes]

    def level(t):
        return changes[bisect_right(times, t) - 1][1]

    want = [SYNC >> 15 - i & 1 for i in range(16)]
    for start in times + [c - BIT / 2 for c in times]:   # the frame starts at or near an edge
        if start < times[0]:
            continue
        bits = []
        for i in range(16 + 8 * n + 8):
            halves = level(start + BIT * (i + 0.25)), level(start + BIT * (i + 0.75))
            if halves[0] == halves[1]:
                break
            bits.append(int(halves == ONE_IS))
        if bits[:16] == want and len(bits) == 24 + 8 * n:
            value = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(16, len(bits), 8)]
            return SYNC, bytes(value[:-1]), value[-1]
    sys.exit("FAIL: no frame with this sync word, bit rate and Manchester polarity on the wire")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="Hello, chip!")
    ap.add_argument("--rtl", metavar="DIR", help="build the RTL in DIR and replay the same pins on it")
    ap.add_argument("--sim", metavar="FILE", help="the same with a replay program that is already built")
    a = ap.parse_args()
    data = a.data.encode()
    if not 1 <= len(data) <= 200:
        sys.exit("--data takes 1 to 200 bytes")

    program = assemble((HERE / "example.pasm").read_text())
    program.config.crc_a = CrcConfig(8, CRC_POLY, CRC_INIT, False, False, 0, 0)

    bench = Bench()                                         # chip model; everything below goes through its pins
    pins, step = bytearray(), bench.chip.step

    def record(ui=0, uio=0):
        out = step(ui, uio)
        pins.extend((ui & 255, uio & 255, *out))
        return out
    bench.chip.step = record
    bench.load(0, program, tx_ring=(0, 256))                # SPI: program, configuration, queue
    bench.host.tx_push(0, [len(data) - 1] + [b << 24 for b in data])    # SPI: queue one frame
    bench.add_net("wire", lambda b: b.pin(14))
    bench.host.start(1)                                     # SPI: start engine 0
    bench.run(BIT * (16 + 8 * len(data) + 8) + 2000)

    _, got, crc = receive(bench.rec.changes["wire"], len(data))
    write_vcd("new-protocol.vcd", bench.rec, ["wire"])
    print(f"program: {len(program.words)} instructions")
    print(f"received: {got!r}, CRC {crc:#04x}")
    if got != data or crc != crc8(data):
        sys.exit(f"FAIL: expected {data!r}, CRC {crc8(data):#04x}")
    print("PASS on the model; waveform in new-protocol.vcd (one clock is drawn as 1 ns)")

    if a.rtl:
        subprocess.run(["bash", str(ROOT / "scripts/challenge/blind/build_replay.sh"), a.rtl], check=True)
        a.sim = str(Path(a.rtl) / "rtlsim")
    if a.sim:
        out = subprocess.run([a.sim, "1"], input=bytes(pins), capture_output=True)
        text = out.stdout.decode().strip()
        if text != f"OK {len(pins) // 5}":
            sys.exit(f"FAIL: the RTL differs from the model: {text}")
        print(f"PASS on the RTL: every output pin equal on {len(pins) // 5} clocks")


if __name__ == "__main__":
    main()
