"""Two engines at once: SPI on one, UART on the other, decoded by sigrok from the pins of the RTL."""
from pathlib import Path

import pytest

from harness import Stimulus, run_lockstep
from lyrebird.asm import assemble
from lyrebird.trace import Recorder, have_sigrok, sigrok, write_vcd

FW = Path(__file__).resolve().parents[2] / 'sw' / 'firmware'
SPI = 0x96C35A87
UART = 0x55
HALF, TICK = 2, 2        # SCK = 60 MHz / (2 * HALF * TICK) = 7.5 MHz


def capture(mode, run):
    spi = assemble((FW / 'spi_ctrl.pasm').read_text(),
                   defines=dict(FRAME=32, HALF=HALF, TICK=TICK, CPOL=mode >> 1, CPHA=mode & 1))
    uart = assemble((FW / 'uart_tx.pasm').read_text())
    events = [(1, 1, 'push', UART)]
    if run & 1:
        events.append((250, 0, 'push', SPI))
    trace = []
    run_lockstep([spi.words, uart.words], [spi.config, uart.config],
                 Stimulus(run=run, fifo_events=tuple(events)), 850, rtl_pins=trace)
    assert len(trace) == 850
    return trace


@pytest.mark.parametrize('mode', range(4))
def test_concurrent_wire_timing(mode):
    pins = capture(mode, 3)
    tx = [(uo >> 4) & 1 for uo, _, _ in pins]
    assert tx == [(uo >> 4) & 1 for uo, _, _ in capture(mode, 2)]
    start = next(i for i in range(1, len(tx)) if tx[i-1] and not tx[i])
    bits = [0] + [(UART >> n) & 1 for n in range(8)] + [1]
    assert tx[start:start+600] == [bit for bit in bits for _ in range(60)]

    # Ignore undriven CS during reset. Require a single selected interval.
    active = [i for i, (_, bus, oe) in enumerate(pins) if oe & 4 and not bus & 4]
    assert active and active == list(range(active[0], active[-1]+1))
    assert start < active[0] < active[-1] < start + 600
    assert all(pins[i][2] & 7 == 7 for i in active)
    clk = [bus & 1 for _, bus, _ in pins]
    assert clk[active[0]-1] == clk[active[-1]+1] == mode >> 1
    edges = [i for i in active if clk[i] != clk[i-1]]
    assert len(edges) == 64
    assert all(b-a == HALF * TICK for a, b in zip(edges, edges[1:]))
    samples = edges[mode & 1::2]
    word = 0
    for i in samples:
        assert not (pins[i][1] ^ pins[i-1][1]) & 2, 'MOSI changed on sample edge'
        word = word * 2 + ((pins[i][1] >> 1) & 1)
    assert word == SPI


@pytest.mark.skipif(not have_sigrok(), reason='sigrok-cli missing')
@pytest.mark.parametrize('mode', range(4))
def test_external_decoders(mode, tmp_path):
    rec = Recorder(['sck', 'mosi', 'cs', 'tx'])
    for i, (uo, bus, oe) in enumerate(capture(mode, 3)):
        rec.log(i, sck=bus & 1, mosi=(bus >> 1) & 1,
                cs=(bus >> 2) & 1 if oe & 4 else 1, tx=(uo >> 4) & 1)
    vcd = tmp_path / f'dual-mode-{mode}.vcd'
    write_vcd(vcd, rec, real=True, start=90)
    spi = f'spi:clk=sck:mosi=mosi:cs=cs:cpol={mode >> 1}:cpha={mode & 1}:wordsize=32'
    assert [int(t, 16) for _, t in sigrok(vcd, spi, 'spi=mosi-data')] == [SPI]
    uart = 'uart:rx=tx:baudrate=1000000'
    assert [int(t, 16) for _, t in sigrok(vcd, uart, 'uart=rx-data')] == [UART]
