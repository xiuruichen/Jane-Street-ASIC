"""SPI pin-only boot of two independent engines; compare all external outputs."""
import subprocess
import sys
from pathlib import Path

from polyglot.asm import assemble
from polyglot.chip import Chip
from polyglot.host import SpiHost


class Recorder(Chip):
    def step(self, ui, uio):
        stimulus.append(ui)
        return super().step(ui, uio)


for div in (4, 8):
    stimulus = bytearray()
    h = SpiHost(Recorder(), sck_div=div, record=True)
    h.idle(10)
    for e, name in enumerate(('uart_tx', 'spi_ctrl')):
        p = assemble(Path(f'sw/firmware/{name}.pasm').read_text())
        h.load_program(e, p.words)
        h.configure(e, p.config)
        h.tx_push(e, [0x55, 0x96][e])
    h.start(3)
    assert h.status() == 3
    h.idle(850)
    h.load_program(0, [0])  # a running engine must reject a write
    assert h.status() == (1 << 24) | 3
    h.halt(3)
    assert h.status() == 1 << 24
    data = subprocess.check_output([sys.argv[1]], input=stimulus)
    assert len(data) == 3 * len(stimulus)
    for i, expected in enumerate(h.trace):
        got = tuple(data[3*i:3*i+3])
        assert got == expected, (i, got, expected)
    assert sum(bool(v & 16) for v in data[::3]) > 250
    assert sum(bool(v & 1) for v in data[1::3]) == 16
    print(f'SCK div={div}: {len(stimulus)} clocks match, UART + SPI, write rejection, halt PASS')
