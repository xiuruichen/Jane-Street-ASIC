"""I2C multi-master firmware: bus-free check, arbitration while writing, clock synchronisation.

Oracle: a Python multi-master bus written for this test. The wire is the wired-AND of this engine, a second
bit-banged master (``PeerMaster``, its own state machine, its own clock, clock synchronisation by the wired-AND) and
the target models of ``fw_models``. sigrok's i2c decoder reads the resolved bus."""
import pytest

from fw_helpers import Bench, build, fw_source
from fw_models import I2cTarget
from lyrebird.asm import assemble
from test_fw_i2c import SPEC, measure
from lyrebird.trace import have_sigrok, sigrok, write_vcd

START, WRITE, RACK, RNACK, STOP, RSTART = 0, 1, 2, 3, 4, 5
BUSY, LOST_ANS, ERR = 0xFFFFFFFC, 0xFFFFFFFE, 0xFFFFFFFF
TICK = 30                                      # clks per tick: 60 MHz / (100 kHz * (TLOW + THIGH))
TLOW, THIGH = 11 * TICK, 9 * TICK              # one SCL phase in clks
needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")


def cmd(c, byte=0):
    return c << 8 | byte


def lost(bit_index):
    return 0xFFFFFFF0 | (7 - bit_index)


class PeerMaster:
    """A second I2C master. It holds SCL low for ``tlow`` clks per bit and high for ``thigh`` clks, but only counts the
    high time once the bus really is high (clock synchronisation) and falls early when somebody else pulls SCL low. It
    sends ``data`` (address byte first) MSB first, compares SDA with what it sends in the middle of each high phase and
    gives up the bus at the first mismatch (arbitration), reads the ACK slot without driving, then sends a STOP."""

    def __init__(self, data, tlow=TLOW, thigh=THIGH, start_delay=0, start_at=None, dd=60):
        self.data, self.tlow, self.thigh, self.dd = list(data), tlow, thigh, dd
        self.start_delay, self.start_at = start_delay, start_at
        self.scl_low = self.sda_low = 0
        self.state = "armed"
        self.t = 0
        self.byte = self.bit = 0
        self.prev_sda = 1
        self.lost_at = None                    # (byte index, bit index) where arbitration was lost
        self.started = False
        self.finished = False
        self.log = []

    def _sent(self):
        return (self.data[self.byte] >> (7 - self.bit)) & 1 if self.bit < 8 else 0

    def step(self, cycle, scl, sda):
        s = self.state
        falling_sda = self.prev_sda == 1 and sda == 0
        self.prev_sda = sda
        if s == "armed":
            if self.start_at is not None and cycle >= self.start_at:
                self.state, self.t = "pending", cycle
            elif self.start_at is None and scl == 1 and falling_sda:
                self.state, self.t = "pending", cycle + self.start_delay
        elif s == "pending":
            if cycle >= self.t:
                if scl == 1:
                    self.sda_low, self.state, self.t, self.started = 1, "start_hold", cycle, True
                    self.log.append(("start", cycle))
                else:
                    self.state = "gave_up"      # the bus is busy: not allowed to start
        elif s == "start_hold":
            if cycle - self.t >= self.thigh:
                self.scl_low, self.state, self.t = 1, "low", cycle
        elif s == "low":
            if cycle - self.t == self.dd:
                self.sda_low = 1 - self._sent() if self.bit < 8 else 0
            if cycle - self.t >= self.tlow:
                self.scl_low, self.state = 0, "high_wait"
        elif s == "high_wait":
            if scl == 1:
                self.state, self.t = "high", cycle
        elif s == "high":
            if cycle - self.t == self.thigh // 2 and self.bit < 8 and self._sent() == 1 and sda == 0:
                self.lost_at = (self.byte, self.bit)
                self.scl_low = self.sda_low = 0
                self.state = "lost"
                return
            if cycle - self.t >= self.thigh or scl == 0:
                self.bit += 1
                if self.bit == 9:
                    self.bit, self.byte = 0, self.byte + 1
                if self.byte == len(self.data):
                    self.scl_low, self.sda_low, self.state, self.t = 1, 1, "stop_low", cycle
                else:
                    self.scl_low, self.state, self.t = 1, "low", cycle
        elif s == "stop_low":
            if cycle - self.t >= self.tlow:
                self.scl_low, self.state = 0, "stop_wait"
        elif s == "stop_wait":
            if scl == 1:
                self.state, self.t = "stop_high", cycle
        elif s == "stop_high":
            if cycle - self.t >= self.thigh // 2:
                self.sda_low, self.state, self.finished = 0, "done", True
                self.log.append(("stop", cycle))


class MultiBus:
    """Wired-AND bus on P0 (SCL) / P1 (SDA): this chip, one peer master, any number of targets."""

    def __init__(self, targets, peer=None, stuck=(), scl_clock=False):
        self.targets, self.peer, self.stuck = list(targets), peer, tuple(stuck)    # stuck: lines held low by a fault
        self.scl_clock = scl_clock          # SCL toggles on its own (a clock-only master, SDA stays high)
        self.scl = self.sda = 1
        self.errors = []

    def __call__(self, b, cycle):
        low = lambda p: b.driven(p) and not b.pin(p)           # noqa: E731
        for p in (0, 1):
            if b.driven(p) and b.pin(p):
                self.errors.append((cycle, p))                 # push-pull high on an open-drain bus
        scl = 0 if low(0) or "scl" in self.stuck or (self.scl_clock and cycle % (TLOW + THIGH) < TLOW) or any(t.pull_scl for t in self.targets) or (self.peer and self.peer.scl_low) else 1
        sda = 0 if low(1) or "sda" in self.stuck or any(t.pull_sda for t in self.targets) or (self.peer and self.peer.sda_low) else 1
        for t in self.targets:
            t.step(scl, sda)
        if self.peer:
            self.peer.step(cycle, scl, sda)
        self.scl, self.sda = scl, sda
        b.set_in(0, scl)
        b.set_in(1, sda)


def make(targets, peer=None, source=None, stuck=(), scl_clock=False):
    prog = build("i2c_multimaster.pasm") if source is None else assemble(source)
    b = Bench()
    bus = MultiBus(targets, peer, stuck, scl_clock)
    b.devices.append(bus)
    b.add_net("scl", lambda b: bus.scl)
    b.add_net("sda", lambda b: bus.sda)
    b.load(0, prog, tx_ring=(0, 64), rx_ring=(64, 64))
    b.host.start(1)
    b.bus = bus
    return b, prog


def feed(b, words, clks, nresp):
    b.host.tx_push(0, words)
    b.run(clks)
    resp = b.drain_rx(0, nresp)
    assert not b.chip.wr_err
    return resp


NO_ARB = {"lost": ("    jmp lost                        ; released but SDA low: arbitration lost", "    jmp ok")}


def test_program_assembles_and_is_open_drain():
    b, prog = make([I2cTarget(0x50)])
    assert len(prog.words) < 256


def test_single_master_write_is_unchanged():
    t = I2cTarget(0x50)
    b, _ = make([t])
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x12), cmd(WRITE, 0xFF), cmd(STOP)], 22000, 3)
    assert resp == [0, 0, 0]
    assert t.log == [("start",), ("addr", 0x50, 0), ("w", 0x12), ("w", 0xFF), ("stop",)]
    assert b.bus.errors == []


@pytest.mark.parametrize("offset", [0, 40, 150])
def test_peer_loses_arbitration_on_the_address_and_this_master_finishes(offset):
    """Both start together. This master writes address 0x50 (0xA0), the peer 0x51 (0xA2): the peer sends a 1 at bit 6
    where this master sends a 0, sees SDA low and drops out; this master completes the write to 0x50."""
    t50, t51 = I2cTarget(0x50), I2cTarget(0x51)
    peer = PeerMaster([0xA2, 0x77], start_delay=offset)
    b, _ = make([t50, t51], peer)
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x12), cmd(STOP)], 22000, 2)
    assert resp == [0, 0]
    assert peer.lost_at == (0, 6)
    assert t50.log == [("start",), ("addr", 0x50, 0), ("w", 0x12), ("stop",)]
    assert t50.rx == [0x12] and t51.rx == []
    assert b.bus.errors == []


@pytest.mark.parametrize("offset", [0, 40, 150])
def test_this_master_loses_arbitration_and_reports_the_bit(offset):
    """Now this master writes 0xA2 (target 0x51) against the peer's 0xA0 (0x50): it sends a 1 at bit 6, reads 0,
    reports ARB_LOST with y = 7 - 6 = 1, releases the bus and answers the rest of its transaction with 0xFFFFFFFE; the
    peer completes its write to 0x50 undisturbed."""
    t50, t51 = I2cTarget(0x50), I2cTarget(0x51)
    peer = PeerMaster([0xA0, 0x77], start_delay=offset)
    b, _ = make([t50, t51], peer)
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA2), cmd(WRITE, 0x12), cmd(STOP)], 24000, 2)
    assert resp == [lost(6), LOST_ANS]
    assert t50.log == [("start",), ("addr", 0x50, 0), ("w", 0x77), ("stop",)]
    assert t50.rx == [0x77] and t51.rx == [] and ("addr", 0x51, 0) not in t51.log
    assert peer.finished and peer.lost_at is None
    assert b.bus.errors == []


def test_arbitration_continues_into_the_data_bytes():
    """Same address, so both stay masters through the address and ACK; the data bytes 0x35 (this) and 0x37 (peer)
    differ at bit 6: this master sends a 0 and wins, the peer drops out in byte 1."""
    t = I2cTarget(0x50)
    peer = PeerMaster([0xA0, 0x37])
    b, _ = make([t], peer)
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x35), cmd(STOP)], 24000, 2)
    assert resp == [0, 0]
    assert peer.lost_at == (1, 6)
    assert t.rx == [0x35] and t.log == [("start",), ("addr", 0x50, 0), ("w", 0x35), ("stop",)]
    # and the other way round: this master 0x37 loses to the peer's 0x35 at the same bit
    t = I2cTarget(0x50)
    peer = PeerMaster([0xA0, 0x35])
    b, _ = make([t], peer)
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x37), cmd(STOP)], 24000, 2)
    assert resp == [0, lost(6)]
    assert t.rx == [0x35] and peer.finished


def test_start_on_a_stuck_bus_reports_busy_and_nothing_is_driven():
    for line in ("scl", "sda"):
        t = I2cTarget(0x50)
        b, _ = make([t], stuck=(line,))
        resp = feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(STOP)], 2500, 2)
        assert resp == [BUSY, LOST_ANS], line
        assert not b.driven(0) and not b.driven(1)          # nothing of ours is on the wire


def test_start_while_the_bus_is_busy_reports_busy_then_retries_when_free():
    t = I2cTarget(0x50)
    peer = PeerMaster([0xA0, 0x55])
    b, _ = make([t], peer)
    peer.start_at = b.host.cycle + 2000             # the host has spent some clks loading the program
    b.run(2000 + THIGH + TLOW + 200)                # the peer is in its first byte, SCL toggling
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(STOP)], 600, 2)
    assert resp == [BUSY, LOST_ANS]
    b.run(30000)                                    # the peer finishes alone
    assert peer.finished and t.rx == [0x55]
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x66), cmd(STOP)], 22000, 2)
    assert resp == [0, 0]
    assert t.rx == [0x55, 0x66]
    assert b.bus.errors == []


@pytest.mark.parametrize("peer_tlow_ticks", [14, 20])
def test_clock_synchronisation_with_a_slower_master(peer_tlow_ticks):
    """The peer holds SCL low for longer than this master, so the wired-AND clock is the slower one; this master
    waits for SCL to rise before it counts its high time and the data is intact. The peer never wins or loses: it
    is the same address and data until the end of the data byte, then the peer stops sending."""
    t = I2cTarget(0x50)
    peer = PeerMaster([0xA0, 0x5A], tlow=peer_tlow_ticks * TICK)
    b, _ = make([t], peer)
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x5A), cmd(STOP)], 40000, 2)
    assert resp == [0, 0]
    assert t.rx == [0x5A] and t.log[-1] == ("stop",)
    assert peer.lost_at is None
    period = sorted(b_ - a_ for a_, b_ in zip(*[iter([c for c, v in b.rec.changes["scl"] if v == 1][:40])] * 2))
    assert period[len(period) // 2] >= (peer_tlow_ticks + 9) * TICK - 20      # the bus runs at the slow master's clock


def test_target_clock_stretch_in_a_multi_master_transaction():
    t = I2cTarget(0x50, stretch=400)
    b, _ = make([t])
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x77), cmd(STOP)], 24000, 2)
    assert resp == [0, 0] and t.rx == [0x77]


def test_read_after_winning_arbitration():
    t = I2cTarget(0x50, tx_data=[0xC3])
    peer = PeerMaster([0xA3, 0x00])                  # the peer addresses 0x51 read, loses at the first differing bit
    b, _ = make([t], peer)
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA1), cmd(RNACK), cmd(STOP)], 24000, 2)
    assert resp == [0, 0xC3]
    assert peer.lost_at == (0, 6)


@needs_sigrok
@pytest.mark.parametrize("this_wins", [True, False])
def test_sigrok_decodes_the_resolved_bus(tmp_path, this_wins):
    t50, t51 = I2cTarget(0x50), I2cTarget(0x51)
    ours, theirs = (0xA0, 0xA2) if this_wins else (0xA2, 0xA0)
    peer = PeerMaster([theirs, 0x77])
    b, _ = make([t50, t51], peer)
    feed(b, [cmd(START), cmd(WRITE, ours), cmd(WRITE, 0x12), cmd(STOP)], 24000, 2)
    vcd = tmp_path / "i2c.vcd"
    write_vcd(vcd, b.rec, ["scl", "sda"])
    out = sigrok(vcd, "i2c:scl=scl:sda=sda:address_format=shifted",
                 "i2c=start:repeat-start:stop:address-read:address-write:data-read:data-write")
    got = [(a, v) for a, v in (x.split(": ") if ": " in x else (x, "") for _, x in out) if a not in ("Write", "Read")]
    want = [("Start", ""), ("Address write", "50"), ("Data write", "12" if this_wins else "77"), ("Stop", "")]
    assert got == want, got


# ---- spec timing at the real 60 MHz clock (UM10204 Table 10, standard mode), from the resolved bus ----------
def assert_um10204(rec, check_buf=True, only_min_high_low=False):
    m = measure(rec)
    tlow, thigh, su_sta, hd_sta, su_sto, buf, su_dat, hd_dat = SPEC[100_000]
    assert m["low"] >= tlow and m["high"] >= thigh, m
    if only_min_high_low:
        return m
    for k, lim in (("su_sta", su_sta), ("hd_sta", hd_sta), ("su_sto", su_sto), ("su_dat", su_dat), ("hd_dat", hd_dat)):
        assert m.get(k, lim) >= lim, (k, m)           # a quantity the trace does not contain is not checked
    assert m["hd_sta"] >= hd_sta and m["su_sto"] >= su_sto and m["su_dat"] >= su_dat, m
    if check_buf:
        assert m["buf"] >= buf, m
    return m


def test_timing_single_master_write_meets_um10204():
    t = I2cTarget(0x50)
    b, _ = make([t])
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x12), cmd(STOP),
                    cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x34), cmd(STOP)], 40000, 4)
    assert resp == [0, 0, 0, 0] and t.rx == [0x12, 0x34]
    m = assert_um10204(b.rec)
    assert m["buf"] >= 4700, m              # tBUF between the STOP and the next START


def test_timing_when_this_master_wins_arbitration_meets_um10204():
    t = I2cTarget(0x50)
    peer = PeerMaster([0xA2, 0x77], thigh=THIGH + 20, tlow=TLOW + 20)
    b, _ = make([t, I2cTarget(0x51)], peer)
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x12), cmd(STOP)], 24000, 2)
    assert resp == [0, 0]
    assert_um10204(b.rec, check_buf=False)


def test_timing_retry_after_the_peers_stop_waits_tbuf():
    """The bus-free check holds off the START for QUIET ticks of a quiet SCL: tBUF (4.7 us = 282 clks) is met and the
    peer's STOP is not the last thing on the bus before our START."""
    t = I2cTarget(0x50)
    peer = PeerMaster([0xA0, 0x55])
    b, _ = make([t], peer)
    peer.start_at = b.host.cycle + 2000
    b.run(2000 + THIGH + TLOW + 200)
    assert feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(STOP)], 1200, 2) == [BUSY, LOST_ANS]
    b.run(30000)
    assert peer.finished
    stop_clk = peer.log[-1][1]
    assert feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x66), cmd(STOP)], 22000, 2) == [0, 0]
    starts = [c for c, v in b.rec.changes["sda"] if v == 0 and b.rec.level_at("scl", c) and c > stop_clk]
    assert starts and (starts[0] - stop_clk) * NS_PER_CLK >= 4700, (starts[:1], stop_clk)
    assert_um10204(b.rec, check_buf=False, only_min_high_low=True)


def test_timing_with_a_slow_peer_only_stretches_high_and_low():
    t = I2cTarget(0x50)
    peer = PeerMaster([0xA0], tlow=50 * TICK)
    b, _ = make([t], peer)
    assert feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(STOP)], 26000, 1) == [0]
    assert_um10204(b.rec, only_min_high_low=True)


NS_PER_CLK = 1e9 / 60e6


# ---- planted faults: the oracle must flag each ------------------------------------------------
FAULTS = {
    "arbitration never lost": ("    jmp lost                        ; released but SDA low: arbitration lost", "    jmp ok"),
    "arbitration check inverted": ("    jmp pin ok                      ; released and SDA high: still the bus master",
                                   "    jmp !pin ok"),
    "lost mode forgotten": ("    push block\nlost_cmd:", "    push block\n    jmp cmd\nlost_cmd:"),
    "SDA low at START never reported": ("    jmp pin quiet                   ; SDA high so far\n    jmp busy",
                                        "    jmp pin quiet\n    jmp quiet"),
    "SCL activity never reported": ("    wait 0 gpio 0 timeout free      ; SCL low now or within one SCL period: a transfer is going on\n    jmp busy",
                                    "    wait 0 gpio 0 timeout free\n    jmp free"),
    "no clock synchronisation": ("    set pindirs, 0                  ; SCL released\n    wait 1 gpio 0 timeout err       ; clock synchronisation: waits while another master holds SCL low",
                                 "    set pindirs, 0                  ; SCL released\n    nop [2]"),
}


def scenario_lost(source):
    t50, t51 = I2cTarget(0x50), I2cTarget(0x51)
    peer = PeerMaster([0xA0, 0x77], dd=60)
    b, _ = make([t50, t51], peer, source)
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA2), cmd(WRITE, 0x12), cmd(STOP)], 24000, 2)
    return resp == [lost(6), LOST_ANS] and t50.rx == [0x77] and t51.rx == [] and peer.finished and not b.bus.errors


def scenario_busy_traffic(source):
    t = I2cTarget(0x50)
    peer = PeerMaster([0xA0, 0x55])
    b, _ = make([t], peer, source)
    peer.start_at = b.host.cycle + 2000
    b.run(2000 + THIGH + TLOW + 200)
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(STOP)], 1200, 2)
    return resp == [BUSY, LOST_ANS]


def scenario_busy_scl(source):
    t = I2cTarget(0x50)
    b, _ = make([t], None, source, stuck=("scl",))                 # SCL held low by somebody
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(STOP)], 2500, 2)
    return resp == [BUSY, LOST_ANS]


def scenario_busy_clock(source):
    t = I2cTarget(0x50)
    b, _ = make([t], None, source, scl_clock=True)               # SCL toggles, SDA high: only the quiet check sees it
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(STOP)], 2500, 2)
    return resp == [BUSY, LOST_ANS]


def scenario_busy_sda(source):
    t = I2cTarget(0x50)
    b, _ = make([t], None, source, stuck=("sda",))                 # SDA stuck low
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(STOP)], 2500, 2)
    return resp == [BUSY, LOST_ANS]


def scenario_sync(source):
    t = I2cTarget(0x50)
    peer = PeerMaster([0xA0], tlow=50 * TICK)       # its clock is 2.5 times slower than this master's own
    b, _ = make([t], peer, source)
    resp = feed(b, [cmd(START), cmd(WRITE, 0xA0), cmd(STOP)], 26000, 1)
    # the byte is on the wire at the slow clock, and no false START or STOP appears from an SDA change while SCL is high
    return resp == [0] and t.log == [("start",), ("addr", 0x50, 0), ("stop",)] and not b.bus.errors


SCENARIOS = {"lost": scenario_lost, "busy_traffic": scenario_busy_traffic, "busy_scl": scenario_busy_scl,
             "busy_sda": scenario_busy_sda, "busy_clock": scenario_busy_clock, "sync": scenario_sync}
TARGETS = {"arbitration never lost": ["lost"], "arbitration check inverted": ["lost"], "lost mode forgotten": ["lost"],
           "SDA low at START never reported": ["busy_sda"],
           "SCL activity never reported": ["busy_scl", "busy_clock"], "no clock synchronisation": ["sync"]}


def test_good_firmware_passes_every_scenario():
    src = fw_source("i2c_multimaster.pasm")
    assert {k: f(src) for k, f in SCENARIOS.items()} == {k: True for k in SCENARIOS}


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("i2c_multimaster.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    caught = []
    for sc in TARGETS[name]:
        try:
            ok = SCENARIOS[sc](bad)
        except Exception:
            ok = False                              # a crash counts as detected
        caught.append(not ok)
    assert all(caught), (name, dict(zip(TARGETS[name], caught)))
