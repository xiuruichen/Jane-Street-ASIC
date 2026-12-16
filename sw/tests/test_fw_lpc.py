"""LPC host (``lpc_host.pasm``): I/O read and write cycles against a peripheral model, read cycles decoded by sigrok-cli ``lpc``.

The peripheral is a cycle-accurate Python model in this file written from the LPC specification: it samples LAD on each rising LCLK
edge, follows START / cycle type / address / data / TAR, answers with SYNC (0101 wait states, then 0000), returns read data
low nibble first and releases the bus. It logs every write and returns the byte stored for the address on a read. The LAD net seen by
the sigrok decoder is the bus (chip drive where the chip drives, the peripheral or the pull-up elsewhere)."""
import pytest

from fw_helpers import Bench, build, fw_source, ticks_clks
from fw_models import first_change, sigrok_run
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")


class Peripheral:
    def __init__(self, mem=None, waits=0):
        self.mem = dict(mem or {})
        self.waits = waits
        self.log = []                  # ("w", addr, data) / ("r", addr)
        self.errors = []
        self.state = "idle"
        self.out = None                # nibble driven on LAD or None (released)
        self.prev_clk = 0
        self.q = []

    def lad(self, b):
        v = 0
        for p in range(4):
            if (b.oe >> p) & 1:
                v |= b.pin(p) << p
            else:
                v |= (self.out >> p & 1 if self.out is not None else 1) << p
        return v

    def __call__(self, b, cycle):
        clk = b.pin(5)
        rising = clk and not self.prev_clk
        self.prev_clk = clk
        lad_val = self.lad(b)
        if self.out is not None:
            for p in range(4):
                b.set_in(p, self.out >> p & 1)
        else:
            for p in range(4):
                b.set_in(p, 1)
        if not rising:
            return
        lframe = b.pin(4)
        st = self.state
        if st == "idle":
            if lframe == 0 and lad_val == 0:
                self.state = "ct"
            return
        if st == "ct":
            if lframe == 0:
                return
            self.ct = lad_val
            if lad_val not in (0b0000, 0b0010):
                self.errors.append(f"cycle type {lad_val:04b}")
                self.state = "idle"
                return
            self.addr, self.n = 0, 0
            self.state = "addr"
        elif st == "addr":
            self.addr = (self.addr << 4) | lad_val
            self.n += 1
            if self.n == 4:
                self.n = 0
                self.state = "data" if self.ct == 0b0010 else "tar1"
        elif st == "data":
            self.data = lad_val if self.n == 0 else self.data | lad_val << 4
            self.n += 1
            if self.n == 2:
                self.state = "tar1"
        elif st == "tar1":
            if lad_val != 0xF:
                self.errors.append("TAR1 not 1111")
            self.state = "tar2"
        elif st == "tar2":
            self.out = 0x5 if self.waits else 0x0                 # drive SYNC from now on
            self.w = self.waits
            self.state = "sync"
        elif st == "sync":
            if self.out == 0x5:
                self.w -= 1
                self.out = 0x5 if self.w else 0x0
                return
            if self.ct == 0b0010:                              # write: ready was sampled
                self.log.append(("w", self.addr, self.data))
                self.out = 0xF
                self.state = "end"
                return
            self.log.append(("r", self.addr))
            v = self.mem.get(self.addr, 0xFF)
            self.q = [v & 0xF, v >> 4]
            self.out = self.q.pop(0)
            self.state = "rdata"
        elif st == "rdata":
            if self.q:
                self.out = self.q.pop(0)
            else:
                self.out = 0xF
                self.state = "end"
        elif st == "end":
            self.out = None
            self.state = "idle"


def run(ops, source=None, waits=0, mem=None):
    prog = build("lpc_host.pasm") if source is None else assemble(source)
    words, nreads = [], 0
    for op in ops:
        if op[0] == "w":
            words += [1, op[1] << 16, op[2]]
        else:
            words += [0, op[1] << 16]
            nreads += 1
    b = Bench()
    per = Peripheral(mem, waits)
    b.devices.append(per)
    for i in range(4):
        b.add_net(f"lad{i}", (lambda p: (lambda bb: per_bus(bb, per, p)))(i))
    b.add_net("lframe", lambda bb: bb.pin(4))
    b.add_net("lclk", lambda bb: bb.pin(5))
    b.load(0, prog, tx_ring=(0, 64), rx_ring=(64, 64))
    b.host.tx_push(0, words)
    b.host.start(1)
    b.run(40_000 + len(ops) * (80 + 20 * waits) * 8)
    return b, per, b.drain_rx(0, nreads, limit=20000) if nreads else []


def per_bus(b, per, p):
    if (b.oe >> p) & 1:
        return b.pin(p)
    return (per.out >> p & 1) if per.out is not None else 1


MEM = {0x0060: 0xA5, 0x0064: 0x3C, 0x02F8: 0x81, 0x1234: 0xFF, 0x00CF: 0x00}


def test_real_tick_is_two_clks():
    assert ticks_clks(build("lpc_host.pasm")) == 2


@pytest.mark.parametrize("waits", [0, 1, 4])
def test_reads_return_the_peripheral_data(waits):
    addrs = [0x0060, 0x0064, 0x02F8, 0x1234, 0x00CF]
    b, per, got = run([("r", a) for a in addrs], waits=waits, mem=MEM)
    assert not per.errors, per.errors
    assert got == [MEM[a] for a in addrs]
    assert per.log == [("r", a) for a in addrs]


@pytest.mark.parametrize("waits", [0, 3])
def test_writes_reach_the_peripheral(waits):
    ops = [("w", 0x0080, 0x5A), ("w", 0x03F8, 0x01), ("w", 0xFFFF, 0xC3), ("w", 0x0000, 0x00)]
    b, per, got = run(ops, waits=waits)
    assert not per.errors, per.errors
    assert per.log == [("w", a, d) for _, a, d in ops]


def test_mixed_sequence_in_order():
    ops = [("w", 0x0070, 0x12), ("r", 0x0060), ("w", 0x0071, 0x34), ("r", 0x1234)]
    b, per, got = run(ops, waits=2, mem=MEM)
    assert not per.errors
    assert per.log == [("w", 0x70, 0x12), ("r", 0x60), ("w", 0x71, 0x34), ("r", 0x1234)]
    assert got == [0xA5, 0xFF]


@needs_sigrok
@pytest.mark.parametrize("addr", [0x0060, 0x02F8, 0x1234])
def test_sigrok_decodes_a_read_cycle(tmp_path, addr):
    b, per, got = run([("r", addr)], waits=0, mem=MEM)
    start = first_change(b.rec, "lframe", 0) - 20
    out = sigrok_run(tmp_path, b, ["lframe", "lclk", "lad0", "lad1", "lad2", "lad3"],
                     "lpc:lframe=lframe:lclk=lclk:lad0=lad0:lad1=lad1:lad2=lad2:lad3=lad3",
                     "lpc=start:lpc=cycle-type:lpc=addr:lpc=tar1:lpc=sync:lpc=data:lpc=tar2:lpc=warnings",
                     start=start, f_clk=60_000_000, real=True, downsample=1)
    txt = [t for d, t in out]
    assert "Start of cycle for a target" in txt, txt
    assert "Cycle type: I/O read" in txt, txt
    assert f"Address: 0x{addr:04x}" in txt, txt
    assert "SYNC, cycle 0: 0000" in txt, txt
    assert f"DATA: 0x{MEM[addr]:02x}" in txt, txt
    assert not [t for t in txt if "expected" in t or "Invalid" in t or "changed" in t], txt


@needs_sigrok
def test_sigrok_sees_the_start_type_and_address_of_a_write(tmp_path):
    b, per, got = run([("w", 0x0080, 0x5A)], mem=MEM)
    start = first_change(b.rec, "lframe", 0) - 20
    out = sigrok_run(tmp_path, b, ["lframe", "lclk", "lad0", "lad1", "lad2", "lad3"],
                     "lpc:lframe=lframe:lclk=lclk:lad0=lad0:lad1=lad1:lad2=lad2:lad3=lad3",
                     "lpc=start:lpc=cycle-type:lpc=addr", start=start, f_clk=60_000_000, real=True, downsample=1)
    txt = [t for d, t in out]
    assert "Start of cycle for a target" in txt and "Cycle type: I/O write" in txt and "Address: 0x0080" in txt, txt


FAULTS = {
    "write type nibble wrong": ("    add y, x side 0                 ; y = 2 * x", "    add y, y side 0                 ; y = 2 * x"),
    "address nibbles dropped": ("    out pins, 4 side 0              ; address nibbles, MSN first\n    nop side 1\n",
                                "    nop side 0                      ; address nibbles, MSN first\n    nop side 1\n"),
    "data high nibble first": ("    mov pins, y side 0              ; data, low nibble first", "    mov pins, x side 0              ; data, low nibble first"),
    "sync wait ignored": ("    jmp !x wdone side 1             ; 0000 = ready", "    jmp wdone side 1                ; 0000 = ready"),
    "read data not byte aligned": ("    in null, 24 side 1              ; byte in bits 7:0", "    in null, 20 side 1              ; byte in bits 7:0"),
    "LFRAME not released": ("    set pins, 0b10000 side 0        ; cycle type clock: LFRAME# high again", "    set pins, 0b00000 side 0        ; cycle type clock: LFRAME# high again"),
}


def scenario_ok(source):
    ops = [("w", 0x0080, 0x5A), ("r", 0x0060), ("w", 0x03F8, 0xC3), ("r", 0x02F8)]
    try:
        b, per, got = run(ops, source=source, waits=2, mem=MEM)
    except Exception:
        return False
    return (not per.errors and per.log == [("w", 0x80, 0x5A), ("r", 0x60), ("w", 0x3F8, 0xC3), ("r", 0x2F8)]
            and got == [0xA5, 0x81])


def test_good_firmware_passes_the_fault_scenario():
    assert scenario_ok(fw_source("lpc_host.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("lpc_host.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    assert not scenario_ok(bad), name
