"""Joybus host firmware (joybus_host.pasm, N64/GameCube console side) on the model from real
pins. The check is independent of the firmware: a Python controller and a pin decoder written
from the published timing (no code or constants shared with the firmware):
  https://n64brew.dev/wiki/Joybus_Protocol      Zero, One and controller stop 4 us,
                                                console stop 3 us, 0x00 -> 3 bytes, 0x01 -> 4 bytes
  https://github-wiki-see.page/m/ZadenRB/OpenGCC_Firmware/wiki/The-Joybus-Protocol
                                                zero low 75 % of 4 us, one low 25 %, console stop
                                                50 % low, controller stop 33 % low.
Those pages give nominal values only. The tolerance of +-0.5 us is this test's choice.
Bit order within a byte is not stated in either page; MSB first is assumed on both sides."""
import pytest

from fw_helpers import Bench, build
from lyrebird.asm import assemble
from lyrebird.trace import F_CLK, write_vcd

US = F_CLK // 1_000_000
NOBODY = 0xFFFFFFFF
ZERO_LOW, ONE_LOW, BIT = 3.0, 1.0, 4.0          # us, Joybus nominal
CON_STOP_LOW, CTL_STOP_LOW = 1.5, 1.33          # us, console 50 % of 3 us, controller 33 % of 4 us
TOL = 0.5                                        # us, this test's choice
TIMEOUT_US = 200                                 # firmware reply timeout (source comment)
ERR_TAIL_US = 6


class Controller:
    """Joybus device on P0. Decodes the console's frame (8 bits + console stop) and answers
    ``replies[cmd]`` (list of bytes; the last entry repeats) 2 us after the console stop bit.
    A cmd with no entry gets no answer."""

    def __init__(self, replies, delay_us=2.0):
        self.replies = {k: list(v) for k, v in replies.items()}
        self.delay = round(delay_us * US)
        self.m_prev = 0
        self.fall = None
        self.pulses = []
        self.ivals = []
        self.bus = 1
        self.frames = []

    def __call__(self, b, cycle):
        m = int(b.driven(0) and not b.pin(0))         # console pulls the line low
        if m and not self.m_prev:
            self.fall = cycle
        if self.m_prev and not m:                    # console low ended
            self.pulses.append((self.fall, cycle))
            if len(self.pulses) == 9:
                cmd = 0
                for s, e in self.pulses[:8]:
                    cmd = cmd << 1 | int((e - s) < 2 * US)   # low < 2 us = one, else zero
                self.pulses = []
                lst = self.replies.get(cmd)
                reply = None if not lst else (lst.pop(0) if len(lst) > 1 else lst[0])
                self.frames.append((cmd, reply))
                if reply is not None:
                    self._schedule(cycle + self.delay, reply)
        self.m_prev = m
        self.ivals = [(s, e) for s, e in self.ivals if e > cycle]
        ctl_low = any(s <= cycle < e for s, e in self.ivals)
        self.bus = 0 if (m or ctl_low) else 1
        b.set_in(0, self.bus)

    def _schedule(self, t, data):
        for byte in data:
            for i in range(7, -1, -1):
                low = ZERO_LOW if not byte >> i & 1 else ONE_LOW
                self.ivals.append((t, t + round(low * US)))
                t += round(BIT * US)
        self.ivals.append((t, t + round(CTL_STOP_LOW * US)))   # controller stop bit


def low_runs(ch):
    """[(start, end)] clk of each low run in a value-change list."""
    return [(c0, c1) for (c0, v0), (c1, _) in zip(ch, ch[1:]) if v0 == 0]


def bit_errors(runs, bits, stop_low=None):
    """Compare low runs with an expected bit list: zero = 3 us low, one = 1 us low, starts
    4 us apart. Returns a list of violations (empty = pass)."""
    out = []
    if len(runs) != len(bits) + (stop_low is not None):
        out.append(f"runs {len(runs)} != bits {len(bits)}")
    for k, bit in enumerate(bits):
        if k >= len(runs):
            break
        s, e = runs[k]
        want = ONE_LOW if bit else ZERO_LOW
        d = (e - s) / US
        if abs(d - want) > TOL:
            out.append(f"bit {k}: low {d:.2f} us, want {want}")
        if k + 1 < len(runs) and abs((runs[k + 1][0] - s) / US - BIT) > TOL:
            out.append(f"bit {k}: period {(runs[k + 1][0] - s) / US:.2f} us")
    if stop_low is not None and len(runs) > len(bits):
        s, e = runs[len(bits)]
        d = (e - s) / US
        if abs(d - stop_low) > TOL:
            out.append(f"stop: low {d:.2f} us, want {stop_low}")
    return out


def decode_bits(runs):
    return [int((e - s) < 2 * US) for s, e in runs]


def run_joy(frames, ctrl, nrx, budget_us, src=None):
    prog = assemble(src, defines=None) if src else build("joybus_host.pasm")
    b = Bench()
    b.devices.append(ctrl)
    b.add_net("dq", lambda b: ctrl.bus)
    b.add_net("mst", lambda b: 1 - int(b.driven(0) and not b.pin(0)))
    b.add_net("oh", lambda b: int(b.driven(0) and b.pin(0)))    # open drain: must stay 0
    b.load(0, prog, tx_ring=(0, 32), rx_ring=(32, 32))
    b.host.start(1)
    words = []
    for cmd, n in frames:
        words += [n << 24, cmd << 24]
    b.host.tx_push(0, words)
    b.run(budget_us * US)
    resp = b.drain_rx(0, nrx)
    assert not b.chip.wr_err
    assert all(v == 0 for _, v in b.rec.changes["oh"]), "chip drove P0 high"
    return b, resp


def frames_of(b, nframes):
    """Per frame: (master runs, controller runs after the console stop bit)."""
    m = low_runs(b.rec.changes["mst"])
    d = low_runs(b.rec.changes["dq"])
    out = []
    for k in range(nframes):
        mr = m[9 * k: 9 * k + 9]
        stop_end = mr[8][1]
        nxt = m[9 * (k + 1)][0] if 9 * (k + 1) < len(m) else float("inf")
        out.append((mr, [r for r in d if stop_end < r[0] < nxt]))
    return out


def budget(frames):
    us = 0
    for cmd, n in frames:
        us += 35 + 2 + 32 * n + 4 + 6 + TIMEOUT_US + 10     # generous per-frame allowance
    return us + 300


def check_frame(mr, reply_runs, cmd, n, reply):
    """Master frame and controller reply vs the spec timings and the expected bits."""
    errs = bit_errors(mr, [cmd >> i & 1 for i in range(7, -1, -1)], CON_STOP_LOW)
    if reply is not None:
        bits = [v >> i & 1 for v in reply for i in range(7, -1, -1)]
        errs += bit_errors(reply_runs, bits, CTL_STOP_LOW)
        got = [sum(decode_bits(reply_runs[8 * k: 8 * k + 8])[i] << (7 - i) for i in range(8))
               for k in range(n)]
        assert got == list(reply), (got, reply)
    return errs


def test_controller_state_four_payloads():
    pays = [b"\x00\x00\x00\x00", b"\x80\x00\x00\x00", b"\xa5\x3c\x7f\x01", b"\xff\xff\xff\x00"]
    ctrl = Controller({0x01: pays})
    frames = [(0x01, 4)] * 4
    b, resp = run_joy(frames, ctrl, sum(4 for _ in frames), budget(frames))
    assert resp == [v for p in pays for v in p]
    fr = frames_of(b, 4)
    for k, (mr, rr) in enumerate(fr):
        assert check_frame(mr, rr, 0x01, 4, pays[k]) == [], (k, check_frame(mr, rr, 0x01, 4, pays[k]))


def test_info_and_long_reply_and_both_directions():
    info = b"\x05\x00\x02"
    long9 = bytes(range(0x10, 0x19))
    ctrl = Controller({0x00: [info], 0x03: [long9]})
    frames = [(0x00, 3), (0x03, 9), (0x00, 3)]
    nrx = 3 + 9 + 3
    b, resp = run_joy(frames, ctrl, nrx, budget(frames))
    assert resp == list(info) + list(long9) + list(info)
    fr = frames_of(b, 3)
    assert check_frame(*fr[0], 0x00, 3, info) == []
    assert check_frame(*fr[1], 0x03, 9, long9) == []
    assert check_frame(*fr[2], 0x00, 3, info) == []


def test_no_controller_reports_error():
    ctrl = Controller({})
    frames = [(0x01, 4)]
    b, resp = run_joy(frames, ctrl, 1, budget(frames))
    assert resp == [NOBODY]
    assert ctrl.frames == [(0x01, None)]
    assert bit_errors(frames_of(b, 1)[0][0], [0, 0, 0, 0, 0, 0, 0, 1], CON_STOP_LOW) == []


def test_truncated_reply_keeps_received_bytes_then_error():
    ctrl = Controller({0x01: [b"\x11\x22"]})    # device sends 2 of the 4 bytes asked for
    frames = [(0x01, 4)]
    b, resp = run_joy(frames, ctrl, 3, budget(frames))
    assert resp == [0x11, 0x22, NOBODY]


def test_unknown_command_no_answer_then_normal_frame():
    ctrl = Controller({0x01: [b"\x0f\xf0\x33\xcc"]})
    frames = [(0xA5, 1), (0x01, 4)]
    b, resp = run_joy(frames, ctrl, 1 + 4, budget(frames))
    assert resp == [NOBODY, 0x0F, 0xF0, 0x33, 0xCC]


# ---- negatives: patched firmware must fail the spec timing check ----------------------------

def _src(old, new):
    from fw_helpers import fw_source
    src = fw_source("joybus_host.pasm")
    assert src.count(old) == 1, old
    return src.replace(old, new, 1)


def test_negative_zero_bit_too_short():
    src = _src("set pindirs, 1 [16]             ; low 18 ticks (3 us), out takes the 18th",
               "set pindirs, 1 [10]             ; low 18 ticks (3 us), out takes the 18th")
    ctrl = Controller({0x01: [b"\x01\x02\x03\x04"]})
    frames = [(0x01, 4)]
    b, resp = run_joy(frames, ctrl, 4, budget(frames), src=src)
    mr, rr = frames_of(b, 1)[0]
    errs = bit_errors(mr, [0x01 >> i & 1 for i in range(7, -1, -1)], CON_STOP_LOW)
    assert errs, "zero bit timing patch not caught"


def test_negative_console_stop_too_short():
    src = _src("set pindirs, 1 [8]\n    set pindirs, 0\n    setr tmr",
               "set pindirs, 1 [0]\n    set pindirs, 0\n    setr tmr")
    ctrl = Controller({0x01: [b"\x01\x02\x03\x04"]})
    frames = [(0x01, 4)]
    b, resp = run_joy(frames, ctrl, 4, budget(frames), src=src)
    mr, rr = frames_of(b, 1)[0]
    errs = bit_errors(mr, [0x01 >> i & 1 for i in range(7, -1, -1)], CON_STOP_LOW)
    assert any("stop" in e for e in errs), errs


def test_negative_reply_timeout_too_short_drops_slow_controller():
    """A controller that answers after the firmware's 200 us reply window gets no data."""
    ctrl = Controller({0x01: [b"\x01\x02\x03\x04"]}, delay_us=260.0)
    frames = [(0x01, 4)]
    b, resp = run_joy(frames, ctrl, 1, budget(frames))
    assert resp == [NOBODY]
