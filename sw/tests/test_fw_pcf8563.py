"""PCF8563 / RTC8564 access firmware (``pcf8563_rtc.pasm`` + ``i2c_ctrl.pasm``) against an I2C target model and the sigrok
``rtc8564`` decoder. Real 60 MHz clock, 100 kHz bus.

Oracles: the target model sees only the bus; ``Pcf8563Target`` is written from the NXP data sheet (register pointer with
auto-increment, registers 0 and 1 control, 2 to 8 time, voltage-low flag in bit 7 of the seconds). The sigrok ``rtc8564``
decoder stacked on ``i2c`` prints the date and time found in the register writes and reads."""
import pytest

from fw_helpers import Bench, build, fw_source
from fw_models import I2cBus, I2cTarget, first_change, sigrok_run
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
ADDR = 0x51


def bcd(n):
    return (n // 10) << 4 | n % 10


def regs_for(sec, minute, hour, day, wday, month, year):
    return [bcd(sec), bcd(minute), bcd(hour), bcd(day), wday, bcd(month), bcd(year)]


def run(words, target, clks, source=None):
    gen = build("pcf8563_rtc.pasm") if source is None else assemble(source)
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
    """Bytes a PCF8563 must see for a clock set: pointer 0, two control bytes, seven time registers with VL clear."""
    t = [regs[0] & 0x7F, regs[1] & 0x7F, regs[2] & 0x3F, regs[3] & 0x3F, regs[4] & 0x07, regs[5] & 0x9F, regs[6]]
    return [("start",), ("addr", ADDR, 0), ("w", 0), ("w", 0), ("w", 0)] + [("w", x) for x in t] + [("stop",)]


def test_set_the_clock_clears_vl_and_masks_unused_bits():
    t = I2cTarget(ADDR)
    regs = regs_for(5, 30, 14, 15, 2, 12, 26)
    host = [regs[0] | 0x80, regs[1] | 0x80, regs[2] | 0xC0, regs[3] | 0xC0, regs[4] | 0xF8, regs[5] | 0x80, regs[6]]
    b = run([0] + host, t, 150_000)
    assert t.log == write_expect(host)
    assert b.drain_rx(1, 11) == [0] * 11


def test_read_the_seven_time_registers():
    values = [0x45, 0x59, 0x23, 0x31, 0x04, 0x92, 0x26]
    t = I2cTarget(ADDR, tx_data=values)
    b = run([1], t, 120_000)
    assert t.log == [("start",), ("addr", ADDR, 0), ("w", 0x02), ("start",), ("addr", ADDR, 1)] + \
        [("r", v) for v in values] + [("stop",)]
    rx = b.drain_rx(1, 3 + 7)
    assert rx[:3] == [0, 0, 0] and rx[3:] == values


@needs_sigrok
def test_sigrok_rtc8564_decodes_the_written_time(tmp_path):
    t = I2cTarget(ADDR)
    b = run([0] + regs_for(5, 30, 14, 15, 2, 12, 26), t, 150_000)
    start = first_change(b.rec, "sda", 0) - 200
    out = sigrok_run(tmp_path, b, ["scl", "sda"], "i2c:scl=scl:sda=sda,rtc8564", "rtc8564=write:rtc8564=reg-write",
                     start=start, real=True)
    texts = [x for _, x in out]
    assert "Write date/time: 15.12.26 14:30:05" in texts or any(x.startswith("Write date/time: 15.12") and x.endswith("14:30:05") for x in texts), texts


@needs_sigrok
def test_sigrok_rtc8564_decodes_the_read_time(tmp_path):
    t = I2cTarget(ADDR, tx_data=[0x45, 0x59, 0x23, 0x31, 0x04, 0x12, 0x26])
    b = run([1], t, 120_000)
    start = first_change(b.rec, "sda", 0) - 200
    out = sigrok_run(tmp_path, b, ["scl", "sda"], "i2c:scl=scl:sda=sda,rtc8564", "rtc8564", start=start, real=True)
    texts = [x for _, x in out]
    assert any(x.startswith("Read date/time: 31.12") and x.endswith("23:59:45") for x in texts), texts


FAULTS = {
    "VL bit not cleared": ("    wrhost 0x7F                     ; seconds: VL = 0", "    wrhost 0xFF                     ; seconds: VL = 0"),
    "hours not masked": ("    wrhost 0x3F                     ; hours", "    wrhost 0xFF                     ; hours"),
    "weekday not masked": ("    wrhost 0x07                     ; weekdays", "    wrhost 0xFF                     ; weekdays"),
    "wrong pointer on read": ("    set x, 2\n    wr                              ; register pointer 2 (seconds)", "    set x, 3\n    wr                              ; register pointer 2 (seconds)"),
    "control register 2 skipped": ("    set x, 0\n    wr                              ; control 2: no alarm or timer interrupts\n", ""),
    "seven reads plus one": ("    set y, 5\n", "    set y, 6\n"),
    "century bit lost": ("    wrhost 0x9F                     ; months with the century bit", "    wrhost 0x1F                     ; months with the century bit"),
}


def scenario(source):
    t = I2cTarget(ADDR, tx_data=[1, 2, 3, 4, 5, 6, 7])
    regs = regs_for(5, 30, 14, 15, 2, 12, 26)
    host = [regs[0] | 0x80, regs[1], regs[2] | 0xC0, regs[3], regs[4] | 0xF8, regs[5] | 0x80, regs[6]]
    run([0] + host + [1], t, 300_000, source=source)
    exp = write_expect(host)
    n = len(exp)
    ok = t.log[:n] == exp
    ok &= t.log[n:] == [("start",), ("addr", ADDR, 0), ("w", 2), ("start",), ("addr", ADDR, 1)] + \
        [("r", v) for v in range(1, 8)] + [("stop",)]
    return bool(ok)


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(fw_source("pcf8563_rtc.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("pcf8563_rtc.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario(bad)
    except Exception:
        ok = False
    assert not ok, name
