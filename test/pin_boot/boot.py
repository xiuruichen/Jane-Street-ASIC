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


gates = sys.argv[1] == '--vectors'
for div in ((4,) if gates else (4, 8)):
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
    # Repurpose the UART pin in the same simulation without resetting the chip.
    led = assemble(Path('sw/firmware/ws2812_tx.pasm').read_text())
    h.restart(1)
    h.load_program(0, led.words)
    h.configure(0, led.config)
    pixel = 0x96c35a
    h.tx_push(0, pixel << 8)
    # Restart preserves the shift registers. Replace the partially shifted
    # UART byte before enabling the new program's automatic pulls.
    h.exec(0, assemble('pull block\n').words[0])
    h.start(1)
    begin = h.cycle
    h.idle(19000)
    end = h.cycle
    h.halt(1)
    h.restart(2)
    rx = assemble(Path('sw/firmware/uart_rx.pasm').read_text())
    h.drive = lambda _: (8, 0)
    h.load_program(1, rx.words)
    h.configure(1, rx.config)
    h.start(2)
    h.idle(120)
    for byte in (0xa5, 0x3c):
        for bit in [0, *[(byte >> n) & 1 for n in range(8)], 1]:
            h.drive = lambda _, bit=bit: (bit << 3, 0)
            h.idle(60)
    h.idle(120)
    # Abort one bit before commit. Both original bytes must survive.
    h.abort([7, 1, 0], extra_bits=31)
    received = h.rx_pop(1, 2)
    assert received == [0xa5, 0x3c], received
    assert h.rx_pop(1) == [0]
    assert h.status() & (1 << 9)
    # Continuous 8N1, with the host draining each byte during the next one.
    payload = [(n * 157 + 31) & 255 for n in range(4 if gates else 256)]
    stream = [bit for byte in payload for bit in [0, *[(byte >> k) & 1 for k in range(8)], 1]]
    origin = h.cycle

    def drive(t):
        pos = (t - origin) // 60
        return ((stream[pos] if pos < len(stream) else 1) << 3, 0)

    h.drive = drive
    for n, expected_byte in enumerate(payload):
        h.idle(origin + (n + 1) * 600 - h.cycle)
        word = h.rx_pop(1)[0]
        assert word == expected_byte, (n, word, expected_byte)
    # Change only the consumer. The already loaded UART source feeds SPI
    # directly and the host stays deselected throughout the entire transfer.
    h.halt(3)
    h.restart(3)
    sink = assemble(Path('sw/firmware/spi_sink.pasm').read_text())
    h.load_program(0, sink.words)
    h.configure(0, sink.config)
    h.set_rx_dest(1, 0)
    h.start(3)
    h.idle(120)
    origin = h.cycle
    h.idle(len(payload) * 600 + 150)
    assert all(ui & 0xe0 == 0x40 for ui in stimulus[origin:])
    # Independent wire oracle: require complete, correctly timed SPI frames.
    # Apply to the model before exporting vectors, then to the live RTL pins.
    def decode_bridge(outputs):
        frames, edges = [], []
        prev = 4
        for i, (_, bus, oe) in enumerate(outputs):
            assert oe & 7 == 7
            if not bus & 4 and not prev & 1 and bus & 1:
                assert not (bus ^ prev) & 2
                edges.append((i, (bus >> 1) & 1))
            if not prev & 4 and bus & 4:
                assert len(edges) == 8, edges
                assert all(b[0]-a[0] == 8 for a, b in zip(edges, edges[1:]))  # TICK 2: clk/8 SCK
                frames.append(sum(bit << (7-j) for j, (_, bit) in enumerate(edges)))
                edges = []
            prev = bus
        assert not edges and frames == payload, (len(frames), frames[:8])

    decode_bridge(h.trace[origin:])
    if gates:
        with Path(sys.argv[2]).open('w') as f:
            print(len(stimulus), file=f)
            for ui, (uo, bus, oe) in zip(stimulus, h.trace, strict=True):
                print(f'{ui:02x}{uo:02x}{bus:02x}{oe:02x}', file=f)
        print(f'Generated {len(stimulus)} gate vectors')
        continue
    data = subprocess.check_output([sys.argv[1]], input=stimulus)
    assert len(data) == 3 * len(stimulus)
    for i, expected in enumerate(h.trace):
        got = tuple(data[3*i:3*i+3])
        assert got == expected, (i, got, expected)
    assert sum(bool(v & 16) for v in data[::3]) > 250
    assert sum(bool(v & 1) for v in data[1:3*begin:3]) == 32  # SCK high 4 clks per bit at TICK 2
    decode_bridge(zip(data[3*origin::3], data[3*origin+1::3], data[3*origin+2::3]))
    print(f'Host idle: {len(payload)} UART bytes -> {len(payload)} SPI frames PASS')
    line = [bool(v & 16) for v in data[3*begin:3*end:3]]
    rises = [i for i in range(1, len(line)) if line[i] and not line[i-1]]
    assert len(rises) == 24, rises
    assert all(b-a == 75 for a, b in zip(rises, rises[1:]))
    for n, i in enumerate(rises):
        high = line.index(False, i) - i
        assert high in ((45,) if pixel & (1 << (23-n)) else (22, 23))
    assert not any(line[-16800:])  # 280 us latch at 60 MHz
    print(f'SCK div={div}: {len(stimulus)} clocks match, UART + SPI, WS2812 reload, RX abort/burst/empty + 256 gapless bytes PASS')
