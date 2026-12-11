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
    """sigrok's ps2 decoder only reports frame N when it sees the first falling clock edge of
    frame N+1 (it keeps 12 edges per frame), so each frame is decoded from a slice of the
    trace closed by ONE synthetic falling clock edge that stands for the next frame's start.
    The synthetic edge carries no data (the data line is idle high), so it cannot supply or
    change any decoded value; the test asserts the decoded bytes against the transmitted ones."""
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


# ---- host side -----------------------------------------------------------------
from fw_helpers import stim_device               # noqa: E402
from fw_models import Ps2Bus, Ps2DeviceModel      # noqa: E402


def ps2_stim(frames, start, half=2400, gap=6000):
    """Device-to-host waveform: ``frames`` = list of 11-bit lists (start..stop).
    Returns (clk events, data events, end clk). Data changes half/2 before the falling edge."""
    clk, data, t = [(0, 1)], [(0, 1)], start
    for fr in frames:
        for bit in fr:
            data.append((t, bit))
            clk.append((t + half // 2, 0))
            clk.append((t + half // 2 + half, 1))
            t += 2 * half
        data.append((t, 1))
        t += gap
    return clk, data, t


def good_frame(v, bad_parity=False, bad_stop=False, start=0):
    par = odd_parity(v) ^ int(bad_parity)
    return [start] + [(v >> i) & 1 for i in range(8)] + [par, 0 if bad_stop else 1]


def run_host_rx(frames, extra_clks=20000):
    prog = build("ps2_host_rx.pasm")
    b = Bench()
    b.ext_uio = 3                                   # CLK, DATA released (pull-ups)
    b.add_net("clk", lambda b: b.ext_uio & 1)
    b.add_net("data", lambda b: b.ext_uio >> 1 & 1)
    b.load(0, prog, rx_ring=(0, 16))
    b.host.start(1)
    clk, data, end = ps2_stim(frames, b.host.cycle + 3000)
    b.devices += [stim_device(clk, 0), stim_device(data, 1)]
    b.run(end - b.host.cycle + extra_clks)
    return b, prog


def test_ps2_host_rx_words():
    vals = [0x1C, 0xF0, 0x00, 0xFF, 0x5A]
    b, prog = run_host_rx([good_frame(v) for v in vals])
    assert b.drain_rx(0, len(vals), limit=2000) == [v | odd_parity(v) << 8 | 1 << 9 for v in vals]


def test_ps2_host_rx_errors_flagged_and_glitch_ignored():
    frames = [good_frame(0x12), good_frame(0x34, bad_parity=True), good_frame(0x56, bad_stop=True),
              good_frame(0x78)]
    b, prog = run_host_rx(frames)
    got = b.drain_rx(0, 4, limit=2000)
    assert got[0] == 0x12 | odd_parity(0x12) << 8 | 1 << 9
    assert got[1] >> 10 & 1 and got[1] & 255 == 0x34
    assert got[2] >> 10 & 1 and got[2] & 255 == 0x56
    assert got[3] == 0x78 | odd_parity(0x78) << 8 | 1 << 9


def test_ps2_host_rx_watchdog_abort_then_recovers():
    frames = [good_frame(0x21)]
    prog = build("ps2_host_rx.pasm")
    b = Bench()
    b.ext_uio = 3
    b.load(0, prog, rx_ring=(0, 16))
    b.host.start(1)
    # a half frame, clock then stuck low for 1 ms, then a good frame
    clk, data, t = ps2_stim([[0, 1, 0, 1]], b.host.cycle + 3000)
    clk = clk[:-1] + [(clk[-2][0] + 1, 0)]          # the last pulse never releases
    clk.append((t + 60000, 1))
    c2, d2, end = ps2_stim(frames, t + 70000)
    b.devices += [stim_device(sorted(clk + c2[1:]), 0), stim_device(sorted(data + d2[1:]), 1)]
    b.run(end - b.host.cycle + 20000)
    got = b.drain_rx(0, 2, limit=2000)
    assert got[0] == 0xFFFFFFFF
    assert got[1] == 0x21 | odd_parity(0x21) << 8 | 1 << 9


@needs_sigrok
def test_ps2_host_rx_stimulus_valid_per_sigrok(tmp_path):
    """sigrok decodes the stimulus; its bytes must be what the firmware delivered."""
    vals = [0x1C, 0xA5]
    b, prog = run_host_rx([good_frame(v) for v in vals])
    got = b.drain_rx(0, len(vals), limit=2000)
    frames, falls = ps2_frames(b.rec.changes["clk"], b.rec.changes["data"])
    words = []
    for i in range(len(vals)):
        a, e = falls[11 * i] - 300, falls[11 * i + 10] + 2400
        r = slice_rec(b.rec, ["clk", "data"], a, e)
        r.changes["clk"].append((e + 3000, 0))
        r.end = e + 6000
        out = sigrok_run(tmp_path, _View(r), ["clk", "data"], "ps2:clk=clk:data=data",
                         "ps2=word:ps2=parity-ok", start=a, name=f"h{i}.vcd")
        txt = [t for d, t in out]
        assert "Parity OK" in txt
        words += [int(t.split(": ")[1], 16) for t in txt if t.startswith("Data:")]
    assert words == vals == [w & 255 for w in got]


# ---- host to device -------------------------------------------------------------
def run_host_tx(cmds, ack=True, scale=1.0):
    prog = build("ps2_host_tx.pasm")
    dev = Ps2DeviceModel(ack=ack, clk_period_scale=scale)
    b = Bench()
    bus = Ps2Bus(dev)
    b.devices.append(bus)
    b.ext_uio = 3
    b.add_net("clk", lambda b: bus.clk)
    b.add_net("data", lambda b: bus.data)
    b.load(0, prog, tx_ring=(0, 8), rx_ring=(8, 8))
    b.host.tx_push(0, cmds)
    b.host.start(1)
    b.run(len(cmds) * (13 * 80 + 300) * 60 + 60 * 400)
    return b, prog, dev, bus


@pytest.mark.parametrize("scale", [0.75, 1.0, 1.25])
def test_ps2_host_tx_commands_self_oracle(scale):
    cmds = [0xF4, 0xED, 0x00, 0xFF]
    b, prog, dev, bus = run_host_tx(cmds, scale=scale)
    assert [f["byte"] for f in dev.frames] == cmds
    assert all(f["parity_ok"] and f["stop"] == 1 for f in dev.frames)
    assert b.drain_rx(0, len(cmds), limit=2000) == [1] * len(cmds)
    assert not bus.errors                              # never driven push-pull high


def test_ps2_host_tx_no_device_times_out_and_releases_bus():
    prog = build("ps2_host_tx.pasm")
    b = Bench()
    bus = Ps2Bus(None)
    b.devices.append(bus)
    b.ext_uio = 3
    b.load(0, prog, tx_ring=(0, 4), rx_ring=(4, 4))
    b.host.tx_push(0, [0xF4])
    b.host.start(1)
    b.run(60 * 14000)
    assert b.drain_rx(0, 1, limit=2000) == [0]
    assert bus.clk == 1 and bus.data == 1
