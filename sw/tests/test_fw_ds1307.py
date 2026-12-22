"""DS1307 RTC access firmware (``ds1307_rtc.pasm`` + ``i2c_ctrl.pasm``) against an I2C target model and the sigrok
``ds1307`` decoder. Real 60 MHz clock, 100 kHz bus.

Oracles: the target model sees only the bus (its log is the list of start, address, written and read bytes), and the
sigrok ``ds1307`` decoder, stacked on ``i2c``, reads the same trace and prints the date and time it finds in the
register writes and reads. The DS1307 data sheet rules (clock halt bit 7 of the seconds, 24-hour bit 6 of the hours,
register pointer, auto-increment burst) are written into the checks here, not taken from the firmware."""
import dataclasses

import pytest

from fw_helpers import Bench, build, fw_source
from fw_models import I2cBus, I2cTarget, first_change, sigrok_run
from lyrebird.asm import assemble
from lyrebird.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
ADDR = 0x68
DAYS = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")


def bcd(n):
    return (n // 10) << 4 | n % 10


def regs_for(sec, minute, hour, dow, date, month, year, ctrl=0):
    return [bcd(sec), bcd(minute), bcd(hour), dow, bcd(date), bcd(month), bcd(year), ctrl]


def run(words, target, clks, source=None):
    gen = build("ds1307_rtc.pasm") if source is None else assemble(source)
    b = Bench(n=2)
    bus = I2cBus(target)
    b.devices.append(bus)
    b.add_net("scl", lambda b: b.ext_uio & 1)
    b.add_net("sda", lambda b: b.ext_uio >> 1 & 1)
    b.load(0, gen, tx_ring=(0, 64), rx_dest=1)
    b.load(1, build("i2c_ctrl.pasm"), rx_ring=(64, 64))
    b.host.tx_push(0, words)
    b.host.start(0b11)
    b.run(clks)
    assert not bus.errors
    return b


def write_expect(regs):
    """What a DS1307 must see for a clock set: pointer 0, the eight registers, oscillator running, 24-hour mode."""
    return ([("start",), ("addr", ADDR, 0), ("w", 0x00)] +
            [("w", r) for r in (regs[0] & 0x7F, regs[1], regs[2] & 0x3F, *regs[3:])] + [("stop",)])


def test_set_the_clock_clears_halt_and_forces_24_hour_mode():
    t = I2cTarget(ADDR)
    regs = regs_for(5, 30, 14, 3, 15, 12, 26, 0x10)
    # the host hands over a seconds register with the clock-halt bit set and an hours register in 12-hour format
    host = [regs[0] | 0x80, regs[1], regs[2] | 0x40 | 0x20, *regs[3:]]
    b = run([0] + host, t, 120_000)
    assert t.log == write_expect(host)
    assert t.log[3][1] & 0x80 == 0                                  # CH bit clear: the oscillator runs
    assert t.log[5][1] & 0x40 == 0                                  # 24-hour mode
    assert b.drain_rx(1, 10) == [0] * 10                            # address, pointer and eight bytes ACKed


def test_read_the_seven_time_registers():
    values = [0x45, 0x59, 0x23, 0x02, 0x31, 0x12, 0x26]
    t = I2cTarget(ADDR, tx_data=values)
    b = run([1], t, 120_000)
    assert t.log == [("start",), ("addr", ADDR, 0), ("w", 0x00), ("start",), ("addr", ADDR, 1)] + \
        [("r", v) for v in values] + [("stop",)]
    rx = b.drain_rx(1, 3 + 7)
    assert rx[:3] == [0, 0, 0] and rx[3:] == values


def test_write_then_read_back_two_transactions():
    t = I2cTarget(ADDR, tx_data=[0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06])
    regs = regs_for(0, 0, 0, 1, 1, 1, 27, 0)
    b = run([0] + regs + [1], t, 220_000)
    assert t.log[:len(write_expect(regs))] == write_expect(regs)
    rest = t.log[len(write_expect(regs)):]
    assert rest[:5] == [("start",), ("addr", ADDR, 0), ("w", 0), ("start",), ("addr", ADDR, 1)]
    assert len(rest) == 5 + 7 + 1 and rest[-1] == ("stop",)


@needs_sigrok
def test_sigrok_ds1307_decodes_the_written_time(tmp_path):
    t = I2cTarget(ADDR)
    regs = regs_for(5, 30, 14, 3, 15, 12, 26, 0x10)
    b = run([0] + regs, t, 120_000)
    start = first_change(b.rec, "sda", 0) - 200
    out = sigrok_run(tmp_path, b, ["scl", "sda"], "i2c:scl=scl:sda=sda,ds1307",
                     "ds1307=write-datetime:ds1307=reg-write", start=start, real=True)
    texts = [x for _, x in out]
    assert any(x == f"Written date/time: {DAYS[2]}, 15.12.2026 14:30:05" for x in texts), texts


@needs_sigrok
def test_sigrok_ds1307_decodes_the_read_time(tmp_path):
    t = I2cTarget(ADDR, tx_data=[0x45, 0x59, 0x23, 0x06, 0x31, 0x12, 0x26])
    b = run([1], t, 120_000)
    start = first_change(b.rec, "sda", 0) - 200
    out = sigrok_run(tmp_path, b, ["scl", "sda"], "i2c:scl=scl:sda=sda,ds1307",
                     "ds1307=read-datetime", start=start, real=True)
    assert [x for _, x in out] == [f"Read date/time: {DAYS[5]}, 31.12.2026 23:59:45"], out


FAULTS = {
    "clock halt bit not cleared": ("    and x, 0x7F                     ; seconds: clock halt = 0 (oscillator runs)\n", "", None),
    "12-hour mode left on": ("    and x, 0x3F                     ; hours: 24-hour mode, no AM/PM bit\n", "", None),
    "wrong register pointer": ("    set x, 0\n    wr                              ; register pointer 0",
                               "    set x, 1\n    wr                              ; register pointer 0", None),
    "read ACKs the last byte": ("    set x, 0x300\n    mov isr, x\n    push block                      ; READ + NACK",
                                "    set x, 0x200\n    mov isr, x\n    push block                      ; READ + NACK", None),
    "one register short": ("    set y, 3                        ; day, date", "    set y, 2                        ; day, date", None),
    "read of eight": ("    set y, 5\n", "    set y, 6\n", None),
}


def run_scenario(source):
    """Write with CH and 12h set, then read: True if every DS1307 rule holds."""
    t = I2cTarget(ADDR, tx_data=[1, 2, 3, 4, 5, 6, 7])
    regs = regs_for(5, 30, 14, 3, 15, 12, 26, 0x10)
    host = [regs[0] | 0x80, regs[1], regs[2] | 0x60, *regs[3:]]
    run([0] + host + [1], t, 240_000, source=source)
    exp = write_expect(host)
    n = len(exp)
    ok = t.log[:n] == exp
    ok &= t.log[n:] == [("start",), ("addr", ADDR, 0), ("w", 0), ("start",), ("addr", ADDR, 1)] + \
        [("r", v) for v in range(1, 8)] + [("stop",)]
    return ok


def test_good_firmware_passes_the_fault_scenario():
    assert run_scenario(fw_source("ds1307_rtc.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new, _ = FAULTS[name]
    src = fw_source("ds1307_rtc.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = run_scenario(bad)
    except Exception:
        ok = False
    assert not ok, name
