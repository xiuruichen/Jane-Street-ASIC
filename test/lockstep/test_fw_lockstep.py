"""Firmware in lockstep on the RTL (engine-coder lane).

The firmware scenarios of sw/tests (Bench: SPI host, DMEM rings, pin-level peers) run on the golden model; every clk's
pins and model snapshot are recorded and replayed into the whole RTL chip, which must match all implemented debug
keys after every clk. Scenarios are the same ones the sw tests check against independent oracles (decoders, CRC
division, peer models), so this adds RTL == model on real programs: usb_ls_ep0, ethernet_tx, can_tx, hdlc_tx.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sw" / "tests"))

import fw_helpers
from lyrebird import gen_hw
from lyrebird.chip import Chip
from test_line_chip import replay


class RecChip(Chip):
    """A Chip that records the pin stream and the flat snapshot of every clk (the interface of test_chip_spi.Tap)."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.rows, self.exp, self.ops = [], [], []

    def step(self, ui_in=0, uio_in=0):
        out = super().step(ui_in, uio_in)
        flat = gen_hw.flatten_snapshot(self.snapshot())
        flat.update(out_uo=out[0], out_uio=out[1], out_uio_oe=out[2])
        self.rows.append((ui_in & 255, uio_in & 255))
        self.exp.append(flat)
        self.ops.append([])
        return out


@pytest.fixture(autouse=True)
def recording(monkeypatch):
    """Record every clk of the firmware bench's chip; the scenarios run unchanged on the DMEM rings."""
    monkeypatch.setattr(fw_helpers, "Chip", RecChip)


def stalls(b):
    return {e: getattr(x, "crc_stalls", 0) for e, x in enumerate(b.chip.engines)}


def check(b, seed, name):
    n = replay(b.chip, seed)
    print(f"FWLOCK {name}: {n} clks, crc stall ticks {stalls(b)}")


def test_usb_ls_ep0_lockstep():
    import test_fw_usb_ls as u
    b = u.UsbBench()
    request = bytes.fromhex("8006000100001200")
    b.send(u.token(u.SETUP))
    b.send(u.data(u.DATA0, request), gap=u.host_gap())
    b.expect(bytes([u.ACK]))
    b.drain_rx(0, 2, limit=1500)
    b.send(u.token(u.IN))
    b.expect(bytes([u.NAK]))
    from lyrebird.firmware import usb_ep0_in_words
    payload = bytes.fromhex("1201000100000008")
    b.host.tx_push(0, usb_ep0_in_words(payload, data1=True))
    b.send(u.token(u.IN))
    b.expect(u.data(u.DATA1, payload))
    b.send(bytes([u.ACK]))
    b.send(u.token(u.OUT))
    b.send(u.data(u.DATA1), gap=u.host_gap())
    b.expect(bytes([u.ACK]))
    check(b, 31, "usb_ls_ep0")


def test_ethernet_tx_lockstep():
    import test_fw_ethernet as t
    from lyrebird.firmware import ethernet_tx_words
    b = fw_helpers.Bench()
    t.record_tx(b)
    b.load(0, fw_helpers.build("ethernet_tx.pasm"), tx_ring=(0, 512))
    frames = [t.udp_frame(bytes(i % 251 for i in range(n))) for n in (0, 21)]
    b.host.start(1)
    for frame in frames:
        b.host.tx_push(0, ethernet_tx_words(frame))
    b.run(sum((len(f) + 24) * 48 + 620 for f in frames))
    assert not b.chip.wr_err
    check(b, 32, "ethernet_tx")


def test_can_tx_lockstep():
    from lyrebird.firmware import can_tx_words
    words = can_tx_words(0x42A, b"\x00\xff\x3c")
    start = None

    def transceiver(b, cycle):
        nonlocal start
        tx = b.pin(0) if b.driven(0) else 1
        if start is None and tx == 0:
            start = cycle
        if start is not None:
            bit = (cycle - start) // 120
            if bit < len(words) - 1:
                b.set_in(8, 0 if bit == len(words) - 13 else tx)
                return
        b.set_in(8, tx)

    b = fw_helpers.Bench()
    b.devices.append(transceiver)
    b.load(0, fw_helpers.build("can_tx.pasm"), tx_ring=(0, 256), rx_ring=(256, 16))
    b.host.tx_push(0, words)
    b.host.start(1)
    assert b.drain_rx(0, 1, limit=24000) == [0]
    check(b, 33, "can_tx")


def test_hdlc_tx_lockstep():
    b = fw_helpers.Bench()
    p = fw_helpers.build("hdlc_tx.pasm")
    import dataclasses
    from lyrebird.crc import CrcConfig
    x25 = CrcConfig(16, 0x1021, 0xF7EF, True, True, 0xFFFF, 0x0000)
    p = dataclasses.replace(p, config=dataclasses.replace(p.config, crc_a=x25))
    b.load(0, p, tx_ring=(0, 64))
    b.host.start(1)
    b.host.tx_push(0, [3, 0x12, 0x34, 0x56, 2, 0xAA, 0x55])
    b.run(60000)
    check(b, 34, "hdlc_tx")


def test_tx_ring_push_lockstep():
    import test_line_chip as t
    from lyrebird.asm import assemble
    p = assemble(""".config { div=1 }
l:  pull block
    out x, 32
    jmp l
""")
    tap, h = t.bench()
    h.configure(0, p.config)
    h.load_program(0, p.words)
    h.set_ring(0, "tx", 0, 64)
    h.ctrl(run=1)
    h.tx_push(0, [1, 2, 3])
    h.idle(200)
    t.go(tap, 1, 100)
