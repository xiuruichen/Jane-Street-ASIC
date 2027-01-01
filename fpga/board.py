"""Drive the chip on the FPGA board from Python, with the calls of ``lyrebird.host.SpiHost``.

    python fpga/board.py COM5              # self-test over the board's USB cable (needs pyserial)

``BoardHost(port)`` replaces the simulated SPI host: ``load_program``, ``configure``, ``start``, ``tx_push``, ``rx_pop``
and the rest work unchanged, because they all go through ``frame``.
"""
from __future__ import annotations

import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sw"))

from lyrebird.asm import assemble  # noqa: E402
from lyrebird.host import SpiHost  # noqa: E402
from lyrebird.regmap import E_REGS  # noqa: E402

BAUD = 1_000_000
ECHO = """
next:
    pull block
    mov isr, osr
    push block
    jmp next
"""


class BoardHost(SpiHost):
    """``port``: an object with ``write(bytes)`` and ``read(n)``, for example ``serial.Serial(name, BAUD, timeout=1)``."""

    def __init__(self, port):
        self.port = port

    def idle(self, clks: int) -> None:
        time.sleep(clks / 30e6)

    def frame(self, tx, rx_bits: int = 0) -> list[int]:
        assert rx_bits % 8 == 0
        out = bytes(tx) + bytes(rx_bits // 8)
        self.port.write(len(out).to_bytes(2, "little") + out)
        got = self.port.read(len(out))
        if len(got) != len(out):
            raise TimeoutError(f"the board returned {len(got)} of {len(out)} bytes")
        return [b >> (7 - i) & 1 for b in got[len(tx):] for i in range(8)]


def self_test(h: BoardHost, rng=random) -> None:
    """Registers, data memory, program load and both engines. Raises AssertionError with the first difference."""
    h.halt(0b11)
    words = [rng.getrandbits(32) for _ in range(64)]
    h.write_dmem(0, words)
    got = h.read_dmem(0, 64)
    assert got == words, f"data memory: wrote {words}, read {got}"
    prog = assemble(ECHO)
    for e in (0, 1):
        h.load_program(e, prog.words)
        h.configure(e, prog.config)
        h.set_ring(e, "tx", 64 * e, 32)
        h.set_ring(e, "rx", 64 * e + 32, 32)
    h.restart(0b11)                             # an earlier program may have left its pc and words in the queues
    h.start(0b11)
    for e in (0, 1):
        words = [rng.getrandbits(32) for _ in range(20)]
        h.tx_push(e, words)
        h.idle(30_000)
        n = h.read_reg(0x100 * (e + 1) + E_REGS["RX_RING_COUNT"])
        assert n == 20, f"engine {e} returned {n} of 20 words"
        got = h.rx_pop(e, 20)
        assert got == words, f"engine {e}: sent {words}, got {got}"


if __name__ == "__main__":
    import serial
    with serial.Serial(sys.argv[1], BAUD, timeout=1) as port:
        self_test(BoardHost(port))
    print("self-test passed: data memory, both program memories, both engines")
