"""SMBus host firmware: alert response (ARA) with arbitration among the alerting devices, and the 30 ms clock-low
timeout, at the real 60 MHz clock.

Oracle: Python targets on a wired-AND bus. ``AlertDevice`` is written for this test from the SMBus 3.0 text: it asserts
SMBALERT#, answers address 0x19, sends its own address byte MSB first while checking the line (a device that sends a 1
and reads a 0 loses and stays asserted), and releases SMBALERT# only when the host ACKs the byte. sigrok's i2c decoder
reads the same bus."""
import pytest

from fw_helpers import Bench, build, fw_source
from fw_models import I2cTarget
from polyglot.asm import assemble
from polyglot.trace import have_sigrok, sigrok, write_vcd
from test_fw_i2c import SPEC, measure

START, WRITE, RACK, RNACK, STOP = 0, 1, 2, 3, 4
ERR, NOANSWER = 0xFFFFFFFF, 0xFFFFFFFB
CLK_PER_MS = 60_000
needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")


def cmd(c, byte=0):
    return c << 8 | byte


class AlertDevice:
    """SMBus device that can assert SMBALERT# and answers the alert response address."""

    def __init__(self, addr, alerting=True):
        self.addr, self.alerting = addr, alerting
        self.pull_scl = 0
        self.pull_sda = 0
        self.scl = self.sda = 1
        self.edges = None                 # SCL rising edges since START (None: not in a transaction for us)
        self.addr_bits = []
        self.in_ara = False
        self.lost = False
        self.log = []                     # ("ara",), ("sent", byte, acked)
        self.last_bit = 1

    @property
    def alert_low(self):
        return self.alerting

    def _bit(self, i):
        return (self.addr << 1 >> (7 - i)) & 1

    def step(self, scl, sda):
        pscl, psda = self.scl, self.sda
        self.scl, self.sda = scl, sda
        if pscl and scl:
            if psda and not sda:                      # START
                self.edges, self.addr_bits, self.in_ara, self.lost = 0, [], False, False
                self.pull_sda = 0
            elif not psda and sda:                    # STOP
                self.edges = None
                self.pull_sda = 0
        if self.edges is None:
            return
        if not pscl and scl:                          # rising edge: sample
            self.edges += 1
            n = self.edges
            if n <= 8:
                self.addr_bits.append(sda)
                if n == 8:
                    byte = int("".join(map(str, self.addr_bits)), 2)
                    self.in_ara = byte == 0x19 and self.alerting
                    if self.in_ara:
                        self.log.append(("ara",))
                    else:
                        self.edges = None
            elif 10 <= n <= 17:
                i = n - 10
                if self._bit(i) == 1 and sda == 0:
                    self.lost = True                  # sent a 1, the bus shows a 0: lost the arbitration
            elif n == 18:
                if sda == 0 and not self.lost:
                    self.alerting = False             # the host ACKed the byte
                    self.log.append(("sent", self.addr << 1, True))
                self.edges = None
        if pscl and not scl and self.edges is not None:       # falling edge: drive
            n = self.edges
            if n == 8 and self.in_ara:
                self.pull_sda = 1                     # ACK the alert response address
            elif 9 <= n <= 16:
                i = n - 9
                self.pull_sda = 1 if (self._bit(i) == 0 and not self.lost) else 0
            else:
                self.pull_sda = 0


class SmbBus:
    """SCL = P0, SDA = P1 (open drain, wired-AND with the targets), SMBALERT# = P9 (wired-AND of the devices)."""

    def __init__(self, targets, stuck_alert=False):
        self.targets, self.stuck_alert = list(targets), stuck_alert
        self.scl = self.sda = self.alert = 1
        self.errors = []
        self.stretch_start = None

    def __call__(self, b, cycle):
        low = lambda p: b.driven(p) and not b.pin(p)           # noqa: E731
        for p in (0, 1):
            if b.driven(p) and b.pin(p):
                self.errors.append((cycle, p))
        scl = 0 if low(0) or any(t.pull_scl for t in self.targets) else 1
        sda = 0 if low(1) or any(t.pull_sda for t in self.targets) else 1
        if self.stretch_start is None and any(t.pull_scl for t in self.targets):
            self.stretch_start = cycle
        for t in self.targets:
            t.step(scl, sda)
        self.scl, self.sda = scl, sda
        self.alert = 0 if self.stuck_alert or any(getattr(t, "alert_low", False) for t in self.targets) else 1
        b.set_in(0, scl)
        b.set_in(1, sda)
        b.set_in(9, self.alert)


def make(targets, stuck_alert=False, source=None, start=True):
    prog = build("smbus_host.pasm") if source is None else assemble(source)
    b = Bench()
    bus = SmbBus(targets, stuck_alert)
    b.devices.append(bus)
    for n in ("scl", "sda", "alert"):
        b.add_net(n, (lambda n: lambda b: getattr(bus, n))(n))
    b.load(0, prog, tx_ring=(0, 64), rx_ring=(64, 64))
    if start:
        b.host.start(1)
    b.bus, b.prog = bus, prog
    return b


def words(b, n):
    got = b.drain_rx(0, n)
    assert not b.chip.wr_err
    return got


def bus_events(b, tmp_path, name="smb"):
    vcd = tmp_path / f"{name}.vcd"
    write_vcd(vcd, b.rec, ["scl", "sda"])
    out = sigrok(vcd, "i2c:scl=scl:sda=sda:address_format=shifted",
                 "i2c=start:repeat-start:stop:address-read:address-write:data-read:data-write:ack:nack")
    return [t.split(": ") if ": " in t else [t, ""] for _, t in out]


# ---- alert response -----------------------------------------------------------------------------------------
def test_single_alert_is_answered_without_the_host():
    d = AlertDevice(0x2A)
    b = make([d])
    b.run(40000)
    assert words(b, 1) == [0x100 | 0x54]
    assert not d.alerting and d.log == [("ara",), ("sent", 0x54, True)]
    assert b.bus.alert == 1 and b.bus.errors == []


def test_two_alerting_devices_lowest_address_first():
    lo, hi = AlertDevice(0x20), AlertDevice(0x30)
    b = make([hi, lo])
    b.run(70000)
    assert words(b, 2) == [0x100 | 0x40, 0x100 | 0x60]
    assert not lo.alerting and not hi.alerting
    assert hi.log[0] == ("ara",) and hi.log[-1] == ("sent", 0x60, True)
    assert b.bus.alert == 1


def test_three_devices_arbitrate_bit_by_bit_in_address_order():
    devs = [AlertDevice(a) for a in (0x5A, 0x0C ^ 0x01, 0x4F)]
    b = make(devs)
    b.run(110000)
    assert words(b, 3) == [0x100 | (a << 1) for a in sorted(d.addr for d in devs)]
    assert b.bus.alert == 1


@needs_sigrok
def test_sigrok_decodes_the_alert_response(tmp_path):
    d = AlertDevice(0x2A)
    b = make([d])
    b.run(40000)
    got = [(a, v) for a, v in bus_events(b, tmp_path) if a not in ("Write", "Read")]
    assert got == [("Start", ""), ("Address read", "0C"), ("ACK", ""), ("Data read", "54"), ("ACK", ""), ("Stop", "")], got


def test_alert_waits_for_the_end_of_a_host_transaction():
    """SMBALERT# goes low in the middle of a host write: SCL is held low from START to STOP, so the firmware does not
    start the alert response before the host's STOP, and answers it right after."""
    t, d = I2cTarget(0x50), AlertDevice(0x2A, alerting=False)
    b = make([t, d])
    b.host.tx_push(0, [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x11)])
    b.run(20000)
    d.alerting = True
    b.run(30000)
    assert b.bus.alert == 0 and d.log == [] and t.rx == [0x11] and ("stop",) not in t.log
    b.host.tx_push(0, [cmd(WRITE, 0x22), cmd(STOP)])
    b.run(30000)
    assert words(b, 4) == [0, 0, 0, 0x100 | 0x54]
    assert t.rx == [0x11, 0x22] and t.log[-1] == ("stop",)
    assert not d.alerting


def test_unanswered_alert_is_reported_once_and_not_hammered():
    b = make([I2cTarget(0x50)], stuck_alert=True)
    b.run(2 * CLK_PER_MS)
    assert words(b, 1) == [NOANSWER]
    starts = [c for c, v in b.rec.changes["sda"] if v == 0 and b.rec.level_at("scl", c)]
    assert len(starts) == 1, starts
    b.run(12 * CLK_PER_MS)                              # the back-off is 10 ms
    assert words(b, 1) == [NOANSWER]
    starts = [c for c, v in b.rec.changes["sda"] if v == 0 and b.rec.level_at("scl", c)]
    assert len(starts) == 2, starts
    assert 9.5 * CLK_PER_MS < starts[1] - starts[0] < 11.5 * CLK_PER_MS, (starts[1] - starts[0]) / CLK_PER_MS


def test_host_commands_still_work_and_are_not_confused_with_alerts():
    t = I2cTarget(0x50, tx_data=[0x11, 0x22])
    b = make([t])
    b.host.tx_push(0, [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x07), cmd(START), cmd(WRITE, 0xA1),
                       cmd(RACK), cmd(RNACK), cmd(STOP)])
    b.run(60000)
    assert words(b, 5) == [0, 0, 0, 0x11, 0x22]
    assert t.rx == [0x07] and b.bus.errors == []


# ---- clock-low timeout (SMBus tTIMEOUT 25 to 35 ms) --------------------------------------------------------------
def stretch_run(source, stretch_ms, run_ms, wait_for_abort=True):
    """A target holds SCL low for ``stretch_ms`` after the address byte. Returns (responses, abort time in ms from the
    clk the target began pulling SCL low, bench). The abort clk is the first clk the engine is at the ``err`` label."""
    t = I2cTarget(0x50, stretch=int(stretch_ms * CLK_PER_MS), stretch_on="addr")
    b = make([t], source=source)
    err_pc = b.prog.labels["err"]
    seen = []

    def probe(bench, cycle):
        if not seen and bench.chip.engines[0].pc == err_pc and bench.bus.stretch_start is not None:
            seen.append(cycle)

    b.devices.append(probe)
    b.host.tx_push(0, [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x33), cmd(STOP)])
    b.run(int(run_ms * CLK_PER_MS))
    t0 = b.bus.stretch_start
    return t, b, ((seen[0] - t0) / CLK_PER_MS if seen else None)


def test_a_stretch_just_inside_the_25_ms_limit_is_waited_out():
    t, b, abort = stretch_run(None, 24.5, 24.5 + 3)
    assert abort is None
    assert words(b, 3) == [0, 0]
    assert t.rx == [0x33] and t.log[-1] == ("stop",)


def test_a_longer_stretch_is_abandoned_after_the_timeout_window():
    t, b, abort = stretch_run(None, 60, 36)
    assert abort is not None and 25.0 <= abort <= 35.0, abort
    assert words(b, 1) == [ERR]
    assert b.bus.errors == []
    assert not b.driven(0) and not b.driven(1), "both lines released"
    print("timeout after", round(abort, 3), "ms")


# ---- spec timing from the pin trace --------------------------------------------------------------------------------
def test_alert_response_meets_the_100khz_minimums():
    d = AlertDevice(0x2A)
    b = make([d])
    b.run(40000)
    m = measure(b.rec)
    tlow, thigh, su_sta, hd_sta, su_sto, buf, su_dat, hd_dat = SPEC[100_000]
    assert m["low"] >= tlow and m["high"] >= thigh, m
    assert m["hd_sta"] >= hd_sta and m["su_sto"] >= su_sto and m["su_dat"] >= su_dat, m
    assert m.get("hd_dat", hd_dat) >= hd_dat, m


# ---- planted faults ---------------------------------------------------------------------------------------------
def scenario_two_devices(source):
    lo, hi = AlertDevice(0x20), AlertDevice(0x30)
    b = make([hi, lo], source=source)
    b.run(70000)
    return words(b, 2) == [0x100 | 0x40, 0x100 | 0x60] and not lo.alerting and not hi.alerting


def scenario_in_transaction(source):
    t, d = I2cTarget(0x50), AlertDevice(0x2A, alerting=False)
    b = make([t, d], source=source)
    b.host.tx_push(0, [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x11)])
    b.run(20000)
    d.alerting = True
    b.run(30000)
    ok = d.log == [] and t.rx == [0x11]
    b.host.tx_push(0, [cmd(WRITE, 0x22), cmd(STOP)])
    b.run(30000)
    return ok and t.rx == [0x11, 0x22]


def scenario_backoff(source):
    b = make([I2cTarget(0x50)], stuck_alert=True, source=source)
    b.run(3 * CLK_PER_MS)
    starts = [c for c, v in b.rec.changes["sda"] if v == 0 and b.rec.level_at("scl", c)]
    return len(starts) == 1


def scenario_tag(source):
    d = AlertDevice(0x2A)
    b = make([d], source=source)
    b.run(40000)
    return words(b, 1) == [0x100 | 0x54]


def scenario_timeout(source):
    t, b, abort = stretch_run(source, 60, 36)
    return abort is not None and 25.0 <= abort <= 35.0


def scenario_long_stretch_ok(source):
    t, b, abort = stretch_run(source, 24.5, 27.5)
    return abort is None and t.rx == [0x33]


FAULTS = {
    "wrong alert response address": ("    set x, 0x19\n", "    set x, 0x18\n", scenario_two_devices),
    "alert byte NACKed": ("answered:\n    set y, 0\n", "answered:\n    set y, 1\n", scenario_two_devices),
    "alert response inside a host transaction": ("    wait 1 gpio 0 timeout poll      ; SCL low: a host transaction is in progress\n",
                                                  "    nop\n", scenario_in_transaction),
    "no back-off after an unanswered alert": ("    wait 1 gpio 9 timeout cmd       ; do not hammer the bus: wait for SMBALERT# or 10 ms\n",
                                              "    nop\n", scenario_backoff),
    "alert word without the 0x100 tag": ("    or x, 0x100\n", "    nop\n", scenario_tag),
    "timeout too short (20 ms)": (".define TMO 60000", ".define TMO 40000", scenario_long_stretch_ok),
}


def test_good_firmware_passes_every_scenario():
    src = fw_source("smbus_host.pasm")
    for sc in (scenario_two_devices, scenario_in_transaction, scenario_backoff, scenario_tag, scenario_timeout,
               scenario_long_stretch_ok):
        assert sc(src), sc.__name__


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new, scenario = FAULTS[name]
    src = fw_source("smbus_host.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario(bad)
    except Exception:
        ok = False
    assert not ok, name
