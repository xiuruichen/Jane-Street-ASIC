"""P10: PS/2 firmware (device side TX, host side RX/TX), sigrok ps2 as the oracle."""
import pytest

from fw_helpers import Bench, build
from fw_models import _View, first_change, sigrok_run, slice_rec
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")


def bus_net(p):
    """Open-drain line with a pull-up: low when the chip drives it low."""
    return lambda b: 0 if (b.driven(p) and not b.pin(p)) else 1


def odd_parity(x):
    return 1 - bin(x).count("1") % 2


def ps2_frames(changes_clk, changes_data):
    """Reference decoder written from the spec: sample data on each falling clock
    edge; 11 bits per frame (start, 8 data LSB first, odd parity, stop)."""
    def lvl(ch, t):
        v = 1
        for c, x in ch:
            if c > t:
                break
            v = x
        return v
    falls = [c for c, v in changes_clk if v == 0]
    bits = [lvl(changes_data, c) for c in falls]
    out = []
    for i in range(0, len(bits) - 10, 11):
        f = bits[i:i + 11]
        val = sum(b << k for k, b in enumerate(f[1:9]))
        out.append((val, f[0] == 0 and f[10] == 1 and f[9] == odd_parity(val)))
    return out, falls


def run_dev(data):
    prog = build("ps2_device_tx.pasm")
    b = Bench()
    b.add_net("clk", bus_net(0))
    b.add_net("data", bus_net(1))
    b.load(0, prog, tx_ring=(0, 16))
    b.host.tx_push(0, data)
    b.host.start(1)
    b.run((len(data) * (11 * 80 + 340) + 200) * 60)
    return b, prog


DATA = [0x1C, 0xF0, 0x00, 0xFF, 0xA5, 0x5A, 0x81]


def test_ps2_device_frames_and_timing():
    b, prog = run_dev(DATA)
    frames, falls = ps2_frames(b.rec.changes["clk"], b.rec.changes["data"])
    assert frames == [(d, True) for d in DATA]
    assert len(falls) == 11 * len(DATA)
    # spec: clock 10..16.7 kHz, each phase 30..50 us (60 MHz clks)
    ch = b.rec.changes["clk"]
    for (c0, v0), (c1, v1) in zip(ch[2:], ch[3:]):
        if c1 - c0 < 60 * 60:                     # inside a frame
            assert 30 * 60 <= c1 - c0 <= 50 * 60, (c0, c1)


@needs_sigrok
def test_ps2_device_sigrok(tmp_path):
    """sigrok's ps2 decoder emits a frame on the falling clock edge AFTER the stop
    bit's own edge (it stores 12 edges per frame), so each frame is decoded from a
    slice of the trace with one extra falling clock edge appended."""
    b, prog = run_dev(DATA)
    frames, falls = ps2_frames(b.rec.changes["clk"], b.rec.changes["data"])
    words = []
    for i in range(len(DATA)):
        a, e = falls[11 * i] - 300, falls[11 * i + 10] + 2400
        r = slice_rec(b.rec, ["clk", "data"], a, e)
        r.changes["clk"].append((e + 3000, 0))
        r.end = e + 6000
        out = sigrok_run(tmp_path, _View(r), ["clk", "data"], "ps2:clk=clk:data=data",
                         "ps2=word:ps2=parity-ok:ps2=parity-err:ps2=start-bit:ps2=stop-bit",
                         start=a, name=f"f{i}.vcd")
        txt = [t for d, t in out]
        assert "Parity OK" in txt and "Start bit" in txt and "Stop bit" in txt, txt
        words += [int(t.split(": ")[1], 16) for t in txt if t.startswith("Data:")]
    assert words == DATA
