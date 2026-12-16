"""LM75 access firmware (``lm75_ctl.pasm`` + ``i2c_ctrl.pasm``) against an LM75 device model and sigrok ``lm75``.
Real 60 MHz clock, 100 kHz bus.

Oracles: ``Lm75Target`` is a device written from the National Semiconductor LM75 data sheet: pointer register
(power-on value 0), 16-bit temperature, T_HYST and T_OS registers (temperature in the top 9 bits, 0.5 C per LSB,
two's complement), an 8-bit configuration register, MSB first on reads and writes. It sees only the bus. Its register
file after the run, the bytes it returned and the bytes the firmware read back are the checks. The sigrok ``lm75``
decoder reads the same trace for the plain temperature read (the decoder does not follow the pointer, so register
writes are checked against the device model only)."""
import pytest

from fw_helpers import Bench, build, fw_source
from fw_models import I2cBus, I2cTarget, first_change, sigrok_run
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
READ, POINTER, CONFIG, LIMIT = 0, 1, 2, 3
TEMP, CFG, T_HYST, T_OS = 0, 1, 2, 3


def reg16(half_degrees):
    """LM75 register image of a signed temperature in units of 0.5 C: the 9-bit value sits in the top bits."""
    return (half_degrees & 0x1FF) << 7


class Lm75Target(I2cTarget):
    def __init__(self, a=0, temp=51):
        super().__init__(0x48 | a)
        self.regs = {TEMP: reg16(temp), CFG: 0x00, T_HYST: reg16(150), T_OS: reg16(160)}
        self.pointer = 0
        self.proc = 0
        self.wbytes: list[int] = []
        self.rd_idx = 0
        self.rw = 0

    def _load_tx(self):
        v = self.regs[self.pointer]
        if self.pointer == CFG:
            byte = v & 0xFF
        else:
            byte = (v >> 8) & 0xFF if self.rd_idx == 0 else v & 0xFF
        self.rd_idx += 1
        self.log.append(("r", byte))
        self.cur = [(byte >> (7 - i)) & 1 for i in range(8)]
        self._drive(self.cur[0])

    def step(self, scl, sda):
        super().step(scl, sda)
        while self.proc < len(self.log):
            e = self.log[self.proc]
            self.proc += 1
            if e[0] == "start":
                self.wbytes, self.rd_idx = [], 0
            elif e[0] == "addr":
                self.rw = e[2]
            elif e[0] == "w":
                self.wbytes.append(e[1])
                if len(self.wbytes) == 1:
                    self.pointer = e[1] & 3
                else:
                    self.write_reg()

    def write_reg(self):
        n = len(self.wbytes) - 1
        if self.pointer == CFG:
            self.regs[CFG] = self.wbytes[1]
        elif self.pointer in (T_HYST, T_OS) and n == 2:
            self.regs[self.pointer] = (self.wbytes[1] << 8 | self.wbytes[2]) & 0xFF80


def run(words, target, clks, source=None):
    gen = build("lm75_ctl.pasm") if source is None else assemble(source)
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


def test_read_temperature_two_bytes():
    t = Lm75Target(temp=51)                                         # 25.5 C
    b = run([READ, 0, 2], t, 60_000)
    assert t.log == [("start",), ("addr", 0x48, 1), ("r", 0x19), ("r", 0x80), ("stop",)]
    assert b.drain_rx(1, 3) == [0, 0x19, 0x80]


def test_device_select_bits_reach_the_address_byte():
    for a in (0, 5, 7):
        t = Lm75Target(a=a)
        run([READ, a, 1], t, 50_000)
        assert t.log[:2] == [("start",), ("addr", 0x48 | a, 1)], a


def test_pointer_then_read_selects_the_register():
    t = Lm75Target()
    b = run([POINTER, 0, T_OS, READ, 0, 2, POINTER, 0, T_HYST, READ, 0, 2], t, 200_000)
    assert [x for x in t.log if x[0] == "r"] == [("r", 0x50), ("r", 0x00), ("r", 0x4B), ("r", 0x00)]
    assert t.pointer == T_HYST
    assert b.drain_rx(1, 10) == [0, 0, 0, 0x50, 0x00, 0, 0, 0, 0x4B, 0x00]


@pytest.mark.parametrize("pointer,half", [(T_OS, -50), (T_OS, 161), (T_HYST, 0), (T_HYST, -110), (T_OS, 250), (T_OS, -1)])
def test_limit_write_converts_half_degrees_to_the_register(pointer, half):
    t = Lm75Target()
    run([LIMIT, 0, pointer, half & 0x1FF], t, 90_000)
    assert t.regs[pointer] == reg16(half)
    assert t.log == [("start",), ("addr", 0x48, 0), ("w", pointer), ("w", (reg16(half) >> 8) & 0xFF),
                     ("w", reg16(half) & 0xFF), ("stop",)]


def test_config_write_and_read_back():
    t = Lm75Target()
    b = run([CONFIG, 0, 0x1B, POINTER, 0, CFG, READ, 0, 1], t, 160_000)
    assert t.regs[CFG] == 0x1B
    assert b.drain_rx(1, 3 + 2 + 2)[-1] == 0x1B


def test_limits_read_back_through_the_pointer():
    t = Lm75Target()
    words = [LIMIT, 0, T_OS, (-25 * 2) & 0x1FF, POINTER, 0, T_OS, READ, 0, 2]
    b = run(words, t, 200_000)
    rx = b.drain_rx(1, 4 + 2 + 3)
    assert rx[-2:] == [0xE7, 0x00], [hex(x) for x in rx]            # -25.0 C = 0x1CE << 7 = 0xE700


@needs_sigrok
def test_sigrok_lm75_decodes_the_temperature(tmp_path):
    t = Lm75Target(temp=51)
    b = run([READ, 0, 2], t, 60_000)
    start = first_change(b.rec, "sda", 0) - 200
    out = sigrok_run(tmp_path, b, ["scl", "sda"], "i2c:scl=scl:sda=sda,lm75", "lm75=celsius:lm75=kelvin",
                     start=start, real=True)
    texts = [x for _, x in out]
    assert "Temperature: 25.5 °C" in texts and "Temperature: 298.6 K" in texts, texts


FAULTS = {
    "limit not shifted into the high byte": ("    out x, 8                        ; value[8:1]", "    out x, 7                        ; value[8:1]", None),
    "limit low byte missing the half degree": ("    in y, 1\n    in null, 7", "    in null, 8", None),
    "read address without the read bit": ("    devsel 0x91", "    devsel 0x90", None),
    "wrong write address base": ("limit:\n    devsel 0x90", "limit:\n    devsel 0x92", None),
    "last read ACKed": ("    set x, 0x300\n    mov isr, x\n    push block                      ; READ + NACK",
                        "    set x, 0x200\n    mov isr, x\n    push block                      ; READ + NACK", None),
    "config pointer wrong": ("config:\n    devsel 0x90\n    set x, 1", "config:\n    devsel 0x90\n    set x, 2", None),
    "pointer byte not sent": ("pointer:\n    devsel 0x90\n    pull block\n    mov x, osr\n    wr",
                              "pointer:\n    devsel 0x90\n    pull block\n    mov x, osr", None),
}


def scenario(source):
    t = Lm75Target(a=3)
    words = [LIMIT, 3, T_OS, (-50) & 0x1FF, LIMIT, 3, T_HYST, 161, CONFIG, 3, 0x1B, POINTER, 3, T_OS, READ, 3, 2,
             POINTER, 3, CFG, READ, 3, 1, POINTER, 3, TEMP, READ, 3, 2]
    b = run(words, t, 400_000, source=source)
    rx = b.drain_rx(1, 25, limit=100_000)
    ok = t.regs[T_OS] == reg16(-50) and t.regs[T_HYST] == reg16(161) and t.regs[CFG] == 0x1B
    reads = [x[1] for x in t.log if x[0] == "r"]
    ok &= reads == [0xE7, 0x00, 0x1B, 0x19, 0x80]
    ok &= all(x[1] == 0x4B for x in t.log if x[0] == "addr")
    ok &= len(rx) >= 4 and rx[-2:] == [0x19, 0x80]
    return bool(ok)


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(fw_source("lm75_ctl.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new, _ = FAULTS[name]
    src = fw_source("lm75_ctl.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario(bad)
    except Exception:
        ok = False
    assert not ok, name
