"""CAN, I2C target, JTAG, SWD and PS/2 receive read by sigrok. The other tests of these five programs use bus models
written in this repository; here sigrok's own decoders say what is on the wires.
"""
import pytest

from fw_helpers import Bench, build, stim_device
from fw_models import sigrok_run
from lyrebird.firmware import can_tx_words, jtag_scan_words, swd_raw_words, swd_transfer_words
from lyrebird.trace import have_sigrok
from test_fw_i2c import RACK, RATES, RNACK, START, STOP, WRITE, cmd

pytestmark = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")


@pytest.mark.parametrize("ident, payload", [(0x42A, b""), (0x7E0, b"\x00\xff\x3c"), (0x001, b"\xff" * 8)])
def test_can_tx(tmp_path, ident, payload):
    """A second node acknowledges the frame; sigrok decodes the resolved bus."""
    words = can_tx_words(ident, payload)
    start = None

    def transceiver(b, cycle):
        nonlocal start
        tx = b.pin(0) if b.driven(0) else 1
        if start is None and tx == 0:
            start = cycle
        ack = start is not None and (cycle - start) // 120 == len(words) - 13
        b.set_in(8, 0 if ack else tx)

    b = Bench()
    b.devices.append(transceiver)
    b.add_net("bus", lambda b: b.ext_ui & 1)
    b.load(0, build("can_tx.pasm"), tx_ring=(0, 256), rx_ring=(256, 16))
    b.host.tx_push(0, words)
    b.host.start(1)
    assert b.drain_rx(0, 1, limit=24000) == [0]
    b.run(3000)
    out = [t for _, t in sigrok_run(tmp_path, b, ["bus"], "can:can_rx=bus:nominal_bitrate=500000",
                                    "can=id:dlc:data:crc-sequence:ack-slot:warnings", real=True)]
    print(out)
    assert any(f"{ident:#x})" in t for t in out if t.startswith("Identifier"))
    assert [t for t in out if t.startswith("Data length")] == [f"Data length code: {len(payload)}"]
    assert [int(t.split()[-1], 16) for t in out if t.startswith("Data byte")] == list(payload)
    assert "ACK slot: ACK" in out


@pytest.mark.parametrize("hz", RATES)
def test_i2c_target(tmp_path, hz):
    b = Bench()

    def connect(b, cycle):
        for group in ((0, 3), (1, 2)):
            level = int(not any(b.driven(pin) for pin in group))
            for pin in group:
                b.set_in(pin, level)

    b.devices.append(connect)
    b.add_net("sda", lambda b: b.ext_uio >> 2 & 1)
    b.add_net("scl", lambda b: b.ext_uio >> 3 & 1)
    tlow, thigh = RATES[hz]
    b.load(0, build("i2c_ctrl.pasm", SCL_HZ=hz, TLOW=tlow, THIGH=thigh), tx_ring=(0, 32), rx_ring=(32, 32))
    b.load(1, build("i2c_target.pasm", SDA=2), tx_ring=(64, 16), rx_ring=(80, 16))
    b.host.tx_push(1, [0xA5, 0x23])
    script = [cmd(START), cmd(WRITE, 0xA2), cmd(STOP),
              cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x80), cmd(WRITE, 0x7F),
              cmd(START), cmd(WRITE, 0xA1), cmd(RACK), cmd(RNACK), cmd(STOP)]
    b.host.tx_push(0, script)
    b.host.start(3)
    b.run(len(script) * 11 * b.f_clk / hz)
    out = [t for _, t in sigrok_run(tmp_path, b, ["scl", "sda"], "i2c:scl=scl:sda=sda:address_format=unshifted",
                                    "i2c=addr-data", real=True)]
    print(out)
    out = [t for t in out if t not in ("Write", "Read")]
    assert out == ["Start", "Address write: A2", "NACK", "Stop",
                   "Start", "Address write: A0", "ACK", "Data write: 80", "ACK", "Data write: 7F", "ACK",
                   "Start repeat", "Address read: A1", "ACK", "Data read: A5", "ACK", "Data read: 23", "NACK", "Stop"]


def test_jtag_ctrl(tmp_path):
    """sigrok follows the TAP states and reads both directions of a 32-bit data scan."""
    idcode, in_word = 0x149511C3, 0xB42A19C6
    state, reg, clock = "reset", idcode, 0
    step = {"reset": ("idle", "reset"), "idle": ("idle", "select"), "select": ("capture", "reset"),
            "capture": ("shift", "exit"), "shift": ("shift", "exit"), "exit": ("pause", "update"),
            "pause": ("pause", "exit"), "update": ("idle", "select")}

    def tap(b, cycle):
        nonlocal state, reg, clock
        tck = b.pin(2)
        if tck and not clock:
            if state == "capture":
                reg = idcode
            if state == "shift":
                reg = reg >> 1 | b.pin(1) << 31
            state = step[state][b.pin(0)]
        if clock and not tck:
            b.set_in(8, reg & 1 if state == "shift" else 0)
        clock = tck

    b = Bench()
    b.devices.append(tap)
    for name, fn in (("tms", lambda b: b.pin(0)), ("tdi", lambda b: b.pin(1)), ("tck", lambda b: b.pin(2)),
                     ("tdo", lambda b: b.ext_ui & 1)):
        b.add_net(name, fn)
    b.load(0, build("jtag_ctrl.pasm"), tx_ring=(0, 32), rx_ring=(32, 32))
    b.host.start(1)
    for tms, tdi, n in ((0b001011111, 0, 9), (0, in_word & 0xFFFF, 16), (1 << 15, in_word >> 16, 16), (1, 0, 2)):
        b.host.tx_push(0, jtag_scan_words(tms, tdi, n))
    assert b.drain_rx(0, 4, limit=2000) == [0, idcode & 0xFFFF, idcode >> 16, 0]
    b.run(200)
    out = [t for _, t in sigrok_run(tmp_path, b, ["tms", "tdi", "tck", "tdo"], "jtag:tms=tms:tdi=tdi:tck=tck:tdo=tdo",
                                    "jtag=bitstring-tdi:bitstring-tdo", real=True)]
    print(out)
    assert any(f"{in_word:08x}" in t.lower() for t in out if "TDI" in t)
    assert any(f"{idcode:08x}" in t.lower() for t in out if "TDO" in t)


def test_swd_ctrl(tmp_path):
    """Line reset, mode select, DPIDR read, an AP read answered with WAIT, and a DP write."""
    responses, clocks, clock = [], 0, 0

    def target(b, cycle):
        nonlocal clock, clocks
        ck = b.pin(1)
        if ck and not clock:
            clocks += 1
        if not ck and clock:
            b.set_in(0, responses[clocks] if clocks < len(responses) else 1)
        clock = ck

    dpidr, data = 0x2BA01477, 0x80000000
    raw = [(0xFFFFFFFF, 32), (0xFFFFF, 20), (0xE79E, 16), (0xFFFFFFFF, 32), (0xFFFFF, 22)]
    words = [w for value, n in raw for w in swd_raw_words(value, n)]
    responses += [1] * (122 + 9) + [1, 0, 0] + [dpidr >> i & 1 for i in range(32)] + [dpidr.bit_count() % 2, 1]
    responses += [1] * 9 + [0, 1, 0, 1] + [1] * 9 + [1, 0, 0, 1]
    b = Bench()
    b.devices.append(target)
    b.ext_uio = 1
    b.add_net("swdio", lambda b: b.pin(0) if b.driven(0) else b.ext_uio & 1)
    b.add_net("swclk", lambda b: b.pin(1))
    b.load(0, build("swd_ctrl.pasm"), tx_ring=(0, 32), rx_ring=(32, 16))
    b.host.tx_push(0, words + swd_transfer_words(0) + swd_transfer_words(0xC, ap=True)
                   + swd_transfer_words(0x8, write=data))
    b.host.start(1)
    assert b.drain_rx(0, 5, limit=15000) == [1, dpidr, dpidr.bit_count() % 2, 2, 1]
    b.run(3500)
    out = [t for _, t in sigrok_run(tmp_path, b, ["swclk", "swdio"], "swd:swclk=swclk:swdio=swdio", "swd", real=True)]
    print(out)
    text = " | ".join(out).lower()
    assert "reset" in text and "idcode" in text and "wait" in text
    assert f"{dpidr:#010x}" in text and f"{data:#010x}" in text


def test_ps2_rx(tmp_path):
    """sigrok and the firmware read the same keyboard frames. sigrok's decoder finishes a frame only at a 12th clock edge,
    so it would swallow the start bit of the next frame. It therefore gets one view per frame, and an extra frame ends
    the last view."""
    b = Bench()
    b.ext_uio = 3
    b.add_net("clk", lambda b: b.ext_uio & 1)
    b.add_net("data", lambda b: b.ext_uio >> 1 & 1)
    b.load(0, build("ps2_rx.pasm"), rx_ring=(0, 16))
    b.host.start(1)
    half, sent, starts = 2400, [0x5A, 0x00, 0xF0, 0x1C], []
    clocks, values, t = [], [], b.host.cycle + half
    for byte in [*sent, 0x29]:
        starts.append(t)
        for bit in [0, *[byte >> i & 1 for i in range(8)], 1 ^ byte.bit_count() & 1, 1]:
            values.append((t, bit))
            clocks += [(t + half // 2, 0), (t + half * 3 // 2, 1)]
            t += 2 * half
        values.append((t, 1))
        t += 3 * half
    b.devices += [stim_device(clocks, 0), stim_device(values, 1)]
    b.run(t - b.host.cycle)
    got = b.drain_rx(0, len(sent) + 1, limit=1500)
    assert [w & 0xFF for w in got] == [*sent, 0x29]
    for n, byte in enumerate(sent):
        out = [t for _, t in sigrok_run(tmp_path, b, ["clk", "data"], "ps2:clk=clk:data=data",
                                        "ps2=word:parity-ok:parity-err", real=True, start=starts[n] - half, name=f"{n}.vcd")]
        print(out)
        assert out[:2] == [f"Data: {byte:02x}", "Parity OK"]
