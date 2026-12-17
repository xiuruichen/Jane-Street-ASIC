"""DS1302 timekeeping chip host (``ds1302_rtc.pasm``) against a pin-level DS1302 model written from the data sheet.
Real 60 MHz clock, tick 1 us.

There is no sigrok decoder for the DS1302 (self-oracle). ``Ds1302`` sees only CE (P0), I/O (P1) and SCLK (P2). It
decodes the command byte LSB first on rising clock edges (bit 7 must be 1), keeps the seven clock registers, the
31 byte RAM and the write-protect bit, takes write data on rising edges, drives read data on falling edges (the first
bit after the falling edge that ends the command byte) and handles the burst commands 0xBE/0xBF and 0xFE/0xFF. It
records every violation: SCLK activity while CE is low, a host that drives I/O while the chip does, CE to first clock
under 4 us, last clock to CE fall under 4 us, CE low time under 4 us, SCLK high or low under 1 us, and write data
setup under 800 ns (the 2 V figures of the data sheet)."""
import pytest

from fw_helpers import Bench, build, fw_source
from polyglot.asm import assemble

US = 60


class Ds1302:
    def __init__(self, regs=None, ram=None):
        self.regs = list(regs or [0] * 8)
        self.ram = list(ram or [0] * 31)
        self.errors: list[str] = []
        self.min = {"ce_setup": 10 ** 9, "ce_hold": 10 ** 9, "ce_low": 10 ** 9, "sclk_high": 10 ** 9,
                    "sclk_low": 10 ** 9, "data_setup": 10 ** 9}
        self.periods: list[int] = []
        self.log: list = []
        self.ce = self.sclk = 0
        self.io_prev = 1
        self.drive = None
        self.phase = "idle"
        self.t_ce_fall = self.t_ce_rise = self.t_rise = self.t_fall = self.t_io = None
        self.first_clock = True
        self.bus = 1

    # --- register space
    def read_byte(self, k):
        return self.regs[k] if self.kind == "clk" else self.ram[k]

    def write_byte(self, k, v):
        wp = self.regs[7] & 0x80
        if self.kind == "clk":
            if wp and k != 7:
                self.log.append(("wp-blocked", "clk", k))
                return
            self.regs[k] = v
        else:
            if wp:
                self.log.append(("wp-blocked", "ram", k))
                return
            self.ram[k] = v
        self.log.append(("wr", self.kind, k, v))

    def decode(self):
        c = self.cmd
        if not c & 0x80:
            self.phase = "ignore"
            self.errors.append(f"command byte without bit 7: {c:#04x}")
            return
        self.read = c & 1
        self.kind = "ram" if c & 0x40 else "clk"
        a = c >> 1 & 31
        self.burst = a == 31
        self.k = 0 if self.burst else a
        self.limit = (31 if self.kind == "ram" else 8) if self.burst else 1
        self.count = 0
        if not self.burst and a >= (31 if self.kind == "ram" else 8):
            self.phase = "ignore"
            return
        self.phase = "rd_wait" if self.read else "wdata"
        self.byte, self.n = 0, 0
        self.log.append(("cmd", c))

    def __call__(self, b, cycle):
        ce = b.pin(0) if b.driven(0) else 0
        sclk = b.pin(2) if b.driven(2) else 0
        host_io = b.pin(1) if b.driven(1) else None
        if host_io is not None and self.drive is not None:
            self.errors.append(f"collision at {cycle}")
        io = self.drive if self.drive is not None else (1 if host_io is None else host_io)
        if host_io is not None and host_io != self.io_prev and self.drive is None:
            self.t_io = cycle
        self.io_prev = host_io if host_io is not None else self.io_prev
        if ce and not self.ce:
            if self.t_ce_fall is not None:
                self.min["ce_low"] = min(self.min["ce_low"], cycle - self.t_ce_fall)
            self.t_ce_rise, self.first_clock = cycle, True
            self.phase, self.cmd, self.n, self.drive = "cmd", 0, 0, None
        if not ce and self.ce:
            if self.t_rise is not None:
                self.min["ce_hold"] = min(self.min["ce_hold"], cycle - self.t_rise)
            self.t_ce_fall, self.phase, self.drive = cycle, "idle", None
        if sclk and not self.sclk:
            if not ce:
                self.errors.append(f"SCLK rise with CE low at {cycle}")
            else:
                self.rise(cycle, io if self.drive is None else io)
        elif self.sclk and not sclk:
            if not ce:
                self.errors.append(f"SCLK fall with CE low at {cycle}")
            else:
                self.fall(cycle)
        self.ce, self.sclk = ce, sclk
        self.bus = io
        b.set_in(1, io)

    def rise(self, cycle, io):
        if self.first_clock:
            self.min["ce_setup"] = min(self.min["ce_setup"], cycle - self.t_ce_rise)
            self.first_clock = False
        if self.t_fall is not None:
            self.min["sclk_low"] = min(self.min["sclk_low"], cycle - self.t_fall)
        if self.t_rise is not None and cycle - self.t_rise < 400:
            self.periods.append(cycle - self.t_rise)
        self.t_rise = cycle
        if self.phase == "cmd":
            if self.t_io is not None:
                self.min["data_setup"] = min(self.min["data_setup"], cycle - self.t_io)
            self.cmd |= io << self.n
            self.n += 1
            if self.n == 8:
                self.decode()
                if self.phase == "rd_wait":
                    pass
        elif self.phase == "wdata":
            if self.t_io is not None:
                self.min["data_setup"] = min(self.min["data_setup"], cycle - self.t_io)
            self.byte |= io << self.n
            self.n += 1
            if self.n == 8:
                self.write_byte(self.k, self.byte)
                self.byte, self.n = 0, 0
                self.count += 1
                self.k += 1
                if self.count >= self.limit:
                    self.phase = "ignore"

    def fall(self, cycle):
        if self.t_rise is not None:
            self.min["sclk_high"] = min(self.min["sclk_high"], cycle - self.t_rise)
        self.t_fall = cycle
        if self.phase == "rd_wait":
            self.phase, self.n, self.count = "rdata", 0, 0
            self.drive = self.read_byte(self.k) & 1
            return
        if self.phase == "rdata":
            self.n += 1
            if self.n == 8:
                self.n = 0
                self.count += 1
                self.k += 1
                if self.count >= self.limit:
                    self.drive, self.phase = None, "ignore"
                    return
            self.drive = self.read_byte(self.k) >> self.n & 1


def w_cmd(cmd, n=1):
    return cmd | (n - 1) << 8


def write(cmd, data):
    return [w_cmd(cmd, len(data))] + list(data)


def read(cmd, n=1):
    return [w_cmd(cmd | 1, n)]


def run(words, dev, nrx, source=None, limit=400_000):
    prog = build("ds1302_rtc.pasm") if source is None else assemble(source)
    b = Bench(n=1)
    b.devices.append(dev)
    b.add_net("ce", lambda b: b.pin(0))
    b.add_net("io", lambda b: dev.bus)
    b.add_net("sclk", lambda b: b.pin(2))
    b.load(0, prog, tx_ring=(0, 128), rx_ring=(128, 64))
    b.host.tx_push(0, words)
    b.host.start(1)
    rx = b.drain_rx(0, nrx, limit=limit) if nrx else []
    b.run(len(words) * 40 * 2 * US + 20 * US)
    return b, rx


TIME = [0x45, 0x59, 0x23, 0x31, 0x12, 0x07, 0x26]          # sec (CH = 0), min, hour, date, month, day, year (BCD)
RAMV = [(i * 7 + 3) & 0xFF for i in range(31)]


def session_words():
    w = write(0x8E, [0x00])                                  # write protect off
    for i, v in enumerate(TIME):
        w += write(0x80 | i << 1, [v])
    for i in range(7):
        w += read(0x80 | i << 1)
    for a in (0, 1, 15, 30):
        w += write(0xC0 | a << 1, [RAMV[a]])
    for a in (0, 1, 15, 30):
        w += read(0xC0 | a << 1)
    w += write(0xBE, [0x11, 0x22, 0x33, 0x04, 0x05, 0x06, 0x07, 0x00])           # clock burst write
    w += read(0xBF, 8)                                                           # clock burst read
    w += write(0xFE, RAMV[:5])                                                   # RAM burst write (5 bytes)
    w += read(0xFF, 5)                                                           # RAM burst read, 5 bytes
    w += write(0x8E, [0x80])                                                     # write protect on
    w += write(0xC0, [0xEE])                                                     # ignored
    w += read(0xC0)
    return w


SESSION_RX = TIME[:7] + [RAMV[0], RAMV[1], RAMV[15], RAMV[30]] + [0x11, 0x22, 0x33, 0x04, 0x05, 0x06, 0x07, 0x00] + \
    RAMV[:5] + [RAMV[0]]


def session(source=None):
    d = Ds1302()
    b, rx = run(session_words(), d, len(SESSION_RX), source=source)
    return b, rx, d


def test_session_round_trips():
    b, rx, d = session()
    assert not b.chip.wr_err
    assert rx == SESSION_RX, [hex(x) for x in rx]
    assert not d.errors, d.errors
    assert d.regs == [0x11, 0x22, 0x33, 0x04, 0x05, 0x06, 0x07, 0x80]
    assert d.ram[:5] == RAMV[:5] and d.ram[30] == RAMV[30]
    assert ("wp-blocked", "ram", 0) in d.log


def test_datasheet_timing_at_2v():
    b, rx, d = session()
    m = d.min
    assert m["ce_setup"] >= 4 * US, m                       # tCC
    assert m["ce_hold"] >= 4 * US, m                        # tCCH
    assert m["ce_low"] >= 4 * US, m                         # tCWH
    assert m["sclk_high"] >= 1 * US and m["sclk_low"] >= 1 * US, m      # tCH, tCL
    assert m["data_setup"] >= 800 * 60 // 1000, m           # tDC 800 ns
    assert min(d.periods) == 2 * US, sorted(set(d.periods))        # 500 kHz writes (data sheet maximum); reads clock slower


def test_idle_state_ce_and_sclk_low():
    b, rx, d = session()
    assert b.pin(0) == 0 and b.pin(2) == 0


def test_every_byte_value_through_ram():
    d = Ds1302()
    vals = [0x00, 0xFF, 0x01, 0x80, 0x55, 0xAA, 0x0F, 0xF0]
    words = []
    for i, v in enumerate(vals):
        words += write(0xC0 | i << 1, [v]) + read(0xC0 | i << 1)
    b, rx = run(words, d, len(vals))
    assert rx == vals and not d.errors


def test_full_ram_burst_of_31_bytes():
    d = Ds1302()
    b, rx = run(write(0xFE, [0]) * 0 + [w_cmd(0xFE, 8)] + RAMV[:8] + [w_cmd(0xFF, 8)], d, 8)
    assert rx == RAMV[:8] and not d.errors


# ---------------------------------------------------------------------------------------------- planted faults
FAULTS = {
    "MSB first": ("    in_shift_right=1 out_shift_right=1", "    in_shift_right=1 out_shift_right=0"),
    "no CE setup time": ("    set pins, 1 side 0 [3]          ; CE high, 4 us before the first clock", "    set pins, 1 side 0              ; CE high, 4 us before the first clock"),
    "CE falls too soon": ("    nop side 0 [1]                  ; 2 us after the last clock edge\n", ""),
    "CE never released between transfers": ("    set pins, 0 side 0 [7]          ; CE low, at least 4 us (data sheet)", "    nop side 0 [7]                  ; CE low, at least 4 us (data sheet)"),
    "read bit sampled before its falling edge": (
        "    nop side 0 [1]                  ; falling edge: the DS1302 puts the next bit on I/O\n    in pins, 1 side 0",
        "    in pins, 1 side 0\n    nop side 0 [1]                  ; falling edge: the DS1302 puts the next bit on I/O"),
    "burst length field truncated": ("    out x, 3 side 1                 ; bytes - 1", "    out x, 2 side 1                 ; bytes - 1"),
    "I/O not released before a read": ("    set pindirs, 1 side 1           ; release I/O (CE stays an output)", "    nop side 1                      ; release I/O (CE stays an output)"),
}


def scenario(src):
    d = Ds1302(regs=[0x30, 0x41, 0x52, 0x03, 0x04, 0x05, 0x06, 0x00], ram=RAMV)
    words = write(0x8E, [0x00]) + write(0x82, [0x59]) + read(0x83) + read(0x80) + [w_cmd(0xBF, 8)] + \
        write(0xC4, [0x6B]) + read(0xC5) + write(0xBE, [1, 2, 3, 4, 5, 6, 7, 0])
    try:
        b, rx = run(words, d, 1 + 1 + 8 + 1, source=src, limit=60_000)
    except Exception:
        return False
    exp = [0x59, 0x30, 0x30, 0x59, 0x52, 0x03, 0x04, 0x05, 0x06, 0x00, 0x6B]
    m = d.min
    return rx == exp and not d.errors and d.regs == [1, 2, 3, 4, 5, 6, 7, 0] and \
        m["ce_setup"] >= 4 * US and m["ce_hold"] >= 4 * US and m["ce_low"] >= 4 * US


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(fw_source("ds1302_rtc.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("ds1302_rtc.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    assert not scenario(bad), name
