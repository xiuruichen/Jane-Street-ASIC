"""TCA6408A GPIO expander firmware (``tca6408a_gpio.pasm`` + ``i2c_ctrl.pasm``) against a device model written
from the Texas Instruments data sheet and the sigrok ``tca6408a`` decoder. Real 60 MHz clock, 100 kHz bus.

Oracles: ``Tca6408aTarget`` has the four registers (input, output 0xFF at power-on, polarity inversion 0x00,
configuration 0xFF), the command register that selects one of them, and port pins: a pin whose configuration bit is 0
is an output and shows the output register bit, a pin whose bit is 1 follows the external level the test sets. A read of
register 0 returns the pins XOR the polarity inversion register. The model sees only the bus. The sigrok decoder reads
the same trace (register names and values)."""
import pytest

from fw_helpers import Bench, build, fw_source
from fw_models import I2cBus, I2cTarget, first_change, sigrok_run
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
CONFIG, POLARITY, SET, CLEAR, TOGGLE, READ = 0, 1, 2, 3, 4, 5


class Tca6408aTarget(I2cTarget):
    def __init__(self, external=0x00):
        super().__init__(0x20)
        self.output, self.polarity, self.config = 0xFF, 0x00, 0xFF
        self.external = external
        self.pointer = 0
        self.proc = 0
        self.wbytes: list[int] = []
        self.output_history: list[int] = []

    def pins(self):
        return (self.output & ~self.config | self.external & self.config) & 0xFF

    def _load_tx(self):
        byte = (self.pins() ^ self.polarity) & 0xFF if self.pointer == 0 else \
            {1: self.output, 2: self.polarity, 3: self.config}[self.pointer]
        self.log.append(("r", byte))
        self.cur = [(byte >> (7 - i)) & 1 for i in range(8)]
        self._drive(self.cur[0])

    def step(self, scl, sda):
        super().step(scl, sda)
        while self.proc < len(self.log):
            e = self.log[self.proc]
            self.proc += 1
            if e[0] == "start":
                self.wbytes = []
            elif e[0] == "w":
                self.wbytes.append(e[1])
                if len(self.wbytes) == 1:
                    self.pointer = e[1] & 3
                else:
                    if self.pointer == 1:
                        self.output = e[1]
                        self.output_history.append(e[1])
                    elif self.pointer == 2:
                        self.polarity = e[1]
                    elif self.pointer == 3:
                        self.config = e[1]


def run(words, target, clks, source=None):
    gen = build("tca6408a_gpio.pasm") if source is None else assemble(source)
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


def test_config_and_polarity_registers_are_written():
    t = Tca6408aTarget()
    run([CONFIG, 0xF0, POLARITY, 0x10], t, 120_000)
    assert t.config == 0xF0 and t.polarity == 0x10
    assert t.log == [("start",), ("addr", 0x20, 0), ("w", 3), ("w", 0xF0), ("stop",),
                     ("start",), ("addr", 0x20, 0), ("w", 2), ("w", 0x10), ("stop",)]


def test_set_clear_toggle_work_on_the_shadow_register():
    t = Tca6408aTarget()
    run([TOGGLE, 0x0F, CLEAR, 0x30, SET, 0x03, SET, 0x00, CLEAR, 0x00], t, 300_000)
    # power-on shadow 0xFF: toggle 0x0F -> 0xF0, clear 0x30 -> 0xC0, set 0x03 -> 0xC3, then no-ops
    assert t.output_history == [0xF0, 0xC0, 0xC3, 0xC3, 0xC3]


def test_read_returns_pins_xor_polarity():
    t = Tca6408aTarget(external=0xA5)
    b = run([CONFIG, 0xF0, POLARITY, 0x10, SET, 0x00, CLEAR, 0xFC, READ], t, 400_000)
    # config F0: pins 7..4 inputs (external A), pins 3..0 outputs; output = FF & ~FC = 03 -> pins 0xA3; polarity 0x10
    assert t.pins() == 0xA3
    rd = [x for x in t.log if x[0] == "r"]
    assert rd == [("r", 0xA3 ^ 0x10)]
    assert t.log[-7:] == [("start",), ("addr", 0x20, 0), ("w", 0), ("start",), ("addr", 0x20, 1), ("r", 0xB3), ("stop",)]
    assert b.drain_rx(1, 3 + 3 + 3 + 3 + 3 + 1, limit=100_000)[-1] == 0xB3


@needs_sigrok
def test_sigrok_tca6408a_decodes_registers_and_values(tmp_path):
    t = Tca6408aTarget(external=0xA5)
    b = run([CONFIG, 0xF0, TOGGLE, 0x0F, READ], t, 300_000)
    start = first_change(b.rec, "sda", 0) - 200
    out = sigrok_run(tmp_path, b, ["scl", "sda"], "i2c:scl=scl:sda=sda,tca6408a", "tca6408a=register:tca6408a=value",
                     start=start, real=True)
    texts = [x for _, x in out]
    assert "Configuration: F0" in texts and "Outputs set: F0" in texts, texts
    assert "State of inputs: A0" in texts, texts                    # inputs A, outputs 0 (toggle gave F0)


FAULTS = {
    "set clears the bits": ("    or y, x\n", "    and y, x\n", None),
    "clear without inversion": ("    mov x, ~x\n    and y, x\n", "    and y, x\n", None),
    "toggle sets": ("    xor y, x\n", "    or y, x\n", None),
    "shadow powers up 0": ("    set y, 0xFF                     ; shadow output register, power-on value",
                           "    set y, 0x00                     ; shadow output register, power-on value", None),
    "config and polarity swapped": ("do_polarity:\n    regwrite 2", "do_polarity:\n    regwrite 3", None),
    "output register number wrong": ("    set x, 1\n    wr\n    mov x, y", "    set x, 2\n    wr\n    mov x, y", None),
    "read address without the read bit": ("    set x, 0x41", "    set x, 0x40", None),
}


def scenario(source):
    t = Tca6408aTarget(external=0xA5)
    words = [CONFIG, 0xF0, POLARITY, 0x10, TOGGLE, 0x0F, CLEAR, 0x30, SET, 0x03, READ, CLEAR, 0x01, SET, 0x40]
    b = run(words, t, 700_000, source=source)
    ok = t.config == 0xF0 and t.polarity == 0x10
    ok &= t.output_history == [0xF0, 0xC0, 0xC3, 0xC2, 0xC2 | 0x40]
    ok &= [x for x in t.log if x[0] == "r"] == [("r", ((0xC3 & 0x0F) | 0xA0) ^ 0x10)]
    ok &= all(x[1] == 0x20 for x in t.log if x[0] == "addr")
    return bool(ok)


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(fw_source("tca6408a_gpio.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new, _ = FAULTS[name]
    src = fw_source("tca6408a_gpio.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario(bad)
    except Exception:
        ok = False
    assert not ok, name
