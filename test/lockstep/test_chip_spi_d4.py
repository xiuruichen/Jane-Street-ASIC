"""Host RX_POP lookahead through the SPI pins on the FIFO depth 4 build (``make -C test/lockstep all4``).

Found by mutation testing (scripts/mutgen, run 49886633265): ``fifo.second`` (the word behind the head, read by the host
RX_POP lookahead) is ``mem[rd_q + 1]``. At depth 2 the pointer has one bit, so ``rd_q + 1`` and ``rd_q - 1`` name the same
slot and a sign flip is invisible. Only a depth 4 chip with at least two words queued and the host peeking at offset 1
tells them apart, and test_chip_spi.py replays into the depth 2 build only. Same recording and replay as test_chip_spi
(model Chip driven through SpiHost, the identical pin stream replayed into the RTL, every implemented key compared each
clk), with the depth 4 vproc and ``fifo_depth=4`` in both engine configs.
"""
import pytest

import harness
import test_chip_spi as t
from lyrebird import regmap
from lyrebird.asm import assemble
from lyrebird.engine import EngineConfig
from lyrebird.host import SpiHost


@pytest.fixture(autouse=True)
def depth4(monkeypatch):
    monkeypatch.setattr(t, "shared_proc", lambda depth=2: harness.shared_proc(4))


def _bench(drive, **cfg):
    tap = t.Tap(t.LogChip([EngineConfig(fifo_depth=4), EngineConfig(fifo_depth=4)], n_engines=2))
    h = SpiHost(tap, sck_div=4, drive=drive)
    h.idle(4)
    h.configure(0, EngineConfig(in_base=8, fifo_depth=4, **cfg))
    h.configure(1, EngineConfig(fifo_depth=4))
    return tap, h


def test_chip_spi_rx_pop_burst_depth4():
    """Engine 0 queues up to four words from the pins and is halted; the host pops with lookahead of the second word
    (offset 1) at several FIFO read pointers, then lets it run again and reads a burst."""
    tap, h = _bench(lambda k: (k * 5 & 31, 0))
    h.load_program(0, assemble("loop:\n in pins, 4\n push block\n jmp loop\n").words)
    for rounds in range(3):
        h.ctrl(run=1)
        h.idle(60 + 7 * rounds)
        h.ctrl(halt=1)
        h.idle(10)
        h.rx_pop(0, 2)
        h.rx_pop(0, 1)
        h.rx_pop(0, 3)
        h.rx_pop(0, 2)
    h.read_reg(regmap.G_STATUS)
    h.idle(20)
    assert t.replay(tap, 21) > 600


def test_chip_spi_rx_pop_while_engine_pushes_depth4():
    """The engine keeps pushing while the host pops with RX_POP bursts of every length: the second word moves with
    each commit, across all four read-pointer positions."""
    tap, h = _bench(lambda k: (k * 3 & 31, 0), div_int=7)
    h.load_program(0, assemble("loop:\n in pins, 4\n push noblock\n jmp loop\n").words)
    h.ctrl(run=1)
    for k in range(24):
        h.rx_pop(0, 1 + k % 4)
        h.idle(k * 3 % 17)
    h.read_reg(regmap.G_STATUS)
    h.idle(20)
    assert t.replay(tap, 22) > 600
