"""Chip-level lockstep through the SPI pins (R5).

The golden ``Chip`` is driven by ``SpiHost`` through its pins only (no back door): config writes, IMEM load, TX
pushes, CTRL, EXEC, register reads and writes, random engine input pins. Every clk's pin inputs and the model's
snapshot are recorded, then the identical pin stream is replayed into the whole RTL chip (``polyglot_dbg``: sync2,
host_if, N=2 engines, pin merge, IRQ flags, IMEM macros written through the host path) and every implemented debug
key plus the three output buses (uo_out incl. MISO and IRQ_OUT, uio_out, uio_oe) is compared after every clk.

Setup differences (both sides see the same architectural state): the sim IMEM is zero-preloaded at time zero (the
model's unwritten words are zero), the SPI path then overwrites the program words.

Exclusions (listed, not silent), each lifted when its RTL lands:
  * DMEM read/write, RX_POP and every result-queue read: the DMEM host path is a shell (dmem lane).
  * TX pushes only before the engines run (setup): a push into a FIFO that is full while the engine pops in the same
    clk needs an engine-side "room" strobe (hook request in the R5 report).
  * EXEC: host_if drives exec_valid/exec_word to the engines, but engine.sv has no injection yet (hook request).
  * Reads of engine-owned config registers (the engine's `cfg_rdata` is tied 0 on main, R4).
"""
import os
import random

import pytest

from hypothesis import Phase, given, settings, strategies as st

from harness import LockstepMismatch, Vproc, _check_config, _diff, _report, shared_proc
from polyglot import gen_hw, regmap
from polyglot.chip import Chip
from polyglot.fuzz import ALL_OPS, MIDRUN_REGS, configs, programs, reg_writes, words
from polyglot.host import SpiHost
from collections import deque
from collections.abc import Mapping

PROFILE = os.environ.get("HYPOTHESIS_PROFILE", "default")
EXAMPLES = int(os.environ.get("CHIP_EXAMPLES", {"ci": 40, "nightly": 300}.get(PROFILE, 3)))
CHUNK = 64
ERR_W1C = 0x03000FF0


class LogChip(Chip):
    """Golden chip that logs the host ops applied each clk (shown with a mismatch report)."""

    def __init__(self, *a, **k):
        self.oplog: list = []
        super().__init__(*a, **k)

    def host_reg_write(self, addr, val):
        self.oplog.append(("reg", hex(addr), hex(val & 0xFFFFFFFF)))
        super().host_reg_write(addr, val)

    def write_imem(self, engine, addr, word):
        self.oplog.append(("imem", engine, addr, hex(word & 0xFFFFFFFF), "running" if self.engines[engine].running else "halted"))
        super().write_imem(engine, addr, word)

    def exec(self, engine, word):
        self.oplog.append(("exec", engine, hex(word & 0xFFFFFFFF)))
        super().exec(engine, word)

    def ctrl(self, run=0, halt=0, step=0, restart=0):
        self.oplog.append(("ctrl", run, halt, step, restart))
        super().ctrl(run, halt, step, restart)


class _Row(Mapping):
    """One recorded model snapshot: the values as a tuple, the key -> index map shared by rows with the same key set. A full dict per
    clk (about 200 keys) used to cost 10 KB, so a 100k-clk random example needed over 1 GB; this costs about 1.6 KB."""

    __slots__ = ("_ix", "_v")

    def __init__(self, ix: dict, vals: tuple):
        self._ix = ix
        self._v = vals

    def __getitem__(self, k):
        return self._v[self._ix[k]]

    def __iter__(self):
        return iter(self._ix)

    def __len__(self):
        return len(self._ix)


class Tap:
    """Stands in for the chip towards SpiHost: forwards ``step`` and records the pins and the model snapshot."""

    def __init__(self, chip: Chip):
        self.chip = chip
        self.rows: list[tuple[int, int]] = []
        self.exp: list[dict] = []
        self.ops: list = []
        self._ix: dict | None = None

    def step(self, ui: int, uio: int = 0):
        self.chip.oplog = []
        uo, uio_o, oe = self.chip.step(ui, uio)
        self.ops.append(self.chip.oplog or ())
        flat = gen_hw.flatten_snapshot(self.chip.snapshot())
        flat.update(out_uo=uo, out_uio=uio_o, out_uio_oe=oe)
        if self._ix is None or self._ix.keys() != flat.keys():  # keys vary by clk (ring-only dmem keys)
            self._ix = {k: i for i, k in enumerate(flat)}
        self.rows.append((ui & 255, uio & 255))
        self.exp.append(_Row(self._ix, tuple(flat[k] for k in self._ix)))
        return uo, uio_o, oe


def record(progs, cfgs, regw, seed, n_events, pin_mode):
    """Run the model through SpiHost; returns the Tap (pin stream + per-clk model values)."""
    rng = random.Random(seed)
    tap = Tap(LogChip(n_engines=2))
    state = {"bits": 0}

    def drive(k):
        if pin_mode == 0:
            state["bits"] = rng.getrandbits(13)
        else:  # slow: edges are rare, waits last
            for b in range(13):
                if rng.getrandbits(3) == 0:
                    state["bits"] ^= 1 << b
        return state["bits"] & 31, state["bits"] >> 5 & 255

    h = SpiHost(tap, sck_div=rng.choice([4, 4, 6, 8]), drive=drive)
    h.idle(rng.randrange(0, 8))
    h.write_reg(regmap.G_IRQ_OUT_MASK, rng.getrandbits(8))
    for e, cfg in enumerate(cfgs):
        for off, val in _check_config(e, cfg):
            h.write_reg(0x100 * (e + 1) + off, val)
    for e, p in enumerate(progs):
        h.load_program(e, words(p))
    h.tx_push(0, [rng.getrandbits(32) for _ in range(rng.choice([1, 2, 3]))])   # a third word overflows (host_ovf)
    h.tx_push(1, rng.getrandbits(32))
    h.read_reg(regmap.G_STATUS)
    h.ctrl(run=rng.choice([1, 2, 3, 3]))
    for _ in range(n_events):
        k = rng.randrange(10)
        if k < 3:
            h.idle(rng.randrange(1, 400))
        elif k == 3:
            h.ctrl(rng.getrandbits(2) & rng.getrandbits(2), rng.getrandbits(2) & rng.getrandbits(2),
                   rng.getrandbits(2) & rng.getrandbits(2), rng.getrandbits(2) & rng.getrandbits(2))
        elif k == 4:   # config write: refused while the engine runs (wr_err), applied otherwise
            reg, val = rng.choice(regw)
            h.write_reg(0x100 * (rng.randrange(2) + 1) + regmap.E_REGS[reg], val)
        elif k == 5:   # EXEC is excluded until engine.sv implements injection (fetch ignores exec_valid on main)
            h.idle(rng.randrange(1, 60))
        elif k == 6:
            h.read_reg(rng.choice([regmap.G_STATUS, regmap.G_IRQ_FLAGS, regmap.G_IRQ_OUT_MASK, regmap.G_ERR_FLAGS,
                                   regmap.G_CTRL_STATUS, regmap.G_ID]))
        elif k == 7:
            h.write_reg(regmap.G_IRQ_FLAGS, rng.getrandbits(8))
        elif k == 8:
            h.write_reg(rng.choice([regmap.G_ERR_FLAGS, regmap.G_IRQ_OUT_MASK]), rng.getrandbits(32) & ERR_W1C
                        if rng.getrandbits(1) else rng.getrandbits(8))
        else:
            e = rng.randrange(2)   # IMEM write mid-run: refused while running (wr_err), applied while halted
            h.load_program(e, [rng.getrandbits(32)], addr=rng.randrange(0, 40))
    h.idle(40)
    return tap


def replay(tap: Tap, seed: int) -> int:
    proc: Vproc = shared_proc(2)
    impl = gen_hw.dbg_implemented(2)
    limits = {k: 1 << w for k, w in impl.items()}
    try:
        proc.send(f"R {seed}\nM 1\n")
        if proc.dump()["cycle"] != 0:
            raise LockstepMismatch("RTL cycle counter is not 0 after reset")
        for e in range(2):
            proc.send("".join(f"W {e} {a} 0\n" for a in range(256)))
        hist: deque = deque(maxlen=8)
        for lo in range(0, len(tap.rows), CHUNK):
            part = list(range(lo, min(lo + CHUNK, len(tap.rows))))
            proc.send("".join(f"P {tap.rows[i][0]} {tap.rows[i][1]}\nS 1\n" for i in part))
            dumps = [proc.read_dump() for _ in part]
            for i, rtl in zip(part, dumps):
                flat = dict(tap.exp[i])
                for k in impl:   # out_rd*: the dbg_rd readback port (back door, 0 here), not a model key
                    if k.startswith("out_rd"):
                        flat[k] = rtl[k]
                hist.append((i, "spi", {k: (rtl.get(k), flat.get(k)) for k in impl}))
                diffs = _diff(rtl, flat, impl, limits)
                if diffs:
                    ops = "\n".join(f"  clk {j}: model host ops {tap.ops[j]}" for j in range(max(0, i - 40), i + 1)
                                     if tap.ops[j])
                    raise LockstepMismatch(_report(diffs, hist, i, "spi") + "\nhost ops (last 40 clks):\n" + ops)
    except BaseException:
        proc.close()
        raise
    proc.check_stderr()
    return len(tap.rows)


# no shrinking: an example takes seconds and the failure report already lists the clk, keys and the last 8 clks
@settings(max_examples=EXAMPLES, phases=[Phase.explicit, Phase.reuse, Phase.generate])
@given(progs=st.lists(programs(ALL_OPS), min_size=2, max_size=2), cfgs=st.lists(configs(), min_size=2, max_size=2),
       regw=st.lists(reg_writes(MIDRUN_REGS), min_size=4, max_size=8), seed=st.integers(0, 2**31 - 1),
       n_events=st.integers(4, 14), pin_mode=st.integers(0, 1))
def test_chip_spi_lockstep(progs, cfgs, regw, seed, n_events, pin_mode):
    """Random programs and configs loaded and run through the SPI pins, random mid-run host traffic, random pins."""
    tap = record(progs, cfgs, regw, seed, n_events, pin_mode)
    n = replay(tap, seed)
    assert n > 1000   # the SPI traffic really ran


def test_chip_spi_smoke():
    """Fixed scenario: zero programs (JMP ALWAYS 0), default configs, a few host events."""
    from polyglot.engine import EngineConfig
    tap = record([[], []], [EngineConfig(), EngineConfig()], [("DIV", 0)], 1, 6, 0)
    assert replay(tap, 1) > 1000


def test_chip_spi_irq_w1c_race():
    """Both engines set IRQ 0 every other tick while the host W1Cs IRQ_FLAGS over SPI: the host clear lands in the
    same clk as an engine set about half the time. The model applies the host clear after the engine tick (clear
    wins); a different order in chip.sv shows in the irq_flags snapshot key."""
    from polyglot.asm import assemble
    from polyglot.engine import EngineConfig
    prog = assemble("loop:\n irq set 0\n irq set 1\n jmp loop\n").words
    tap = Tap(LogChip(n_engines=2))
    h = SpiHost(tap, sck_div=4)
    h.idle(4)
    for e in range(2):
        h.load_program(e, prog)
    h.write_reg(regmap.G_IRQ_OUT_MASK, 0xFF)
    h.ctrl(run=3)
    for k in range(60):
        h.write_reg(regmap.G_IRQ_FLAGS, 0x03 if k % 3 else 0x01)
        h.idle(k % 5)
    h.read_reg(regmap.G_IRQ_FLAGS)
    h.idle(20)
    assert replay(tap, 7) > 1000


def test_chip_spi_chain_host_push_collision():
    """Engine 0 chains its RX words to engine 1's TX FIFO (rx_dest = 1) in its TDM slot while the host pushes TX words
    to engine 1 at varying phases: some host pushes land in the clk of the chain move. The model moves the word in
    serve() and then applies the host push (both happen when there is room); the RTL must match every clk."""
    from polyglot.asm import assemble
    from polyglot.engine import EngineConfig
    p0 = assemble("loop:\n in pins, 4\n push block\n jmp loop\n").words
    p1 = assemble("loop:\n pull block\n jmp loop\n").words
    tap = Tap(LogChip(n_engines=2))
    h = SpiHost(tap, sck_div=4, drive=lambda k: (k * 7 & 31, 0))
    h.idle(4)
    h.load_program(0, p0)
    h.load_program(1, p1)
    h.set_rx_dest(0, 1)
    h.ctrl(run=3)
    for k in range(80):
        h.tx_push(1, 0x1000 + k)
        h.idle(k % 7)
    h.idle(40)
    assert replay(tap, 11) > 1000


def test_chip_spi_chain_moves():
    """Engine 0 chains RX words to engine 1's TX FIFO (rx_dest = 1); the host pushes nothing during the run, so only
    the TDM slot logic decides when a word moves."""
    from polyglot.asm import assemble
    p0 = assemble("loop:\n in pins, 4\n push block\n jmp loop\n").words
    p1 = assemble("loop:\n pull block\n jmp loop\n").words
    tap = Tap(LogChip(n_engines=2))
    h = SpiHost(tap, sck_div=4, drive=lambda k: (k * 7 & 31, 0))
    h.idle(4)
    h.load_program(0, p0)
    h.load_program(1, p1)
    h.set_rx_dest(0, 1)
    h.ctrl(run=3)
    h.idle(600)
    assert replay(tap, 12) > 500


def test_chip_spi_tx_push_room_vs_pop():
    """Engine 1 pops its TX FIFO slowly (divider 40) while the host pushes in bursts at drifting phases: a push into
    a full FIFO in the clk of the engine's pop is accepted (room = !full | pop), otherwise it sets host_ovf. The
    STATUS reads make the sticky flag visible through the pins."""
    from polyglot.asm import assemble
    from polyglot.engine import EngineConfig
    p1 = assemble("loop:\n pull block\n jmp loop\n").words
    tap = Tap(LogChip(n_engines=2))
    h = SpiHost(tap, sck_div=4)
    h.idle(4)
    h.configure(1, EngineConfig(div_int=40))
    h.load_program(1, p1)
    h.ctrl(run=2)
    for k in range(300):
        h.tx_push(1, 0x2000 + k)
        h.idle((k * 5) % 11)
        if k % 25 == 24:
            h.read_reg(regmap.G_STATUS)
            h.write_reg(regmap.G_ERR_FLAGS, 0x03000FF0)
    h.idle(40)
    assert replay(tap, 13) > 1000


def test_chip_spi_exec_while_pending():
    """Two EXEC words to a slow halted engine: the second finds one pending and is refused with wr_err."""
    from polyglot.engine import EngineConfig
    tap = Tap(LogChip(n_engines=2))
    h = SpiHost(tap, sck_div=4)
    h.idle(4)
    h.configure(0, EngineConfig(div_int=2000))
    h.exec(0, 0xA0000000)
    h.exec(0, 0xA0000000)
    h.read_reg(regmap.G_STATUS)
    h.read_reg(regmap.G_ERR_FLAGS)
    h.read_reg(0x100 + regmap.E_REGS["STATE"])
    h.idle(60)
    assert replay(tap, 14) > 300


def test_chip_spi_err_flags_w1c():
    """Provoke wr_err (IMEM write to a running engine) and a host_ovf (third TX push), read STATUS, W1C ERR_FLAGS,
    read STATUS again: the sticky flags and their clear are visible on the pins and in the debug keys."""
    from polyglot.asm import assemble
    prog = assemble("loop:\n jmp loop\n").words
    tap = Tap(LogChip(n_engines=2))
    h = SpiHost(tap, sck_div=4)
    h.idle(4)
    h.load_program(0, prog)
    h.tx_push(1, [1, 2, 3])
    h.read_reg(regmap.G_STATUS)
    h.ctrl(run=1)
    h.load_program(0, [0x12345678], addr=3)     # engine 0 runs: refused, wr_err
    h.read_reg(regmap.G_STATUS)
    h.read_reg(regmap.G_ERR_FLAGS)
    h.write_reg(regmap.G_ERR_FLAGS, 0x03000FF0)
    h.read_reg(regmap.G_ERR_FLAGS)
    h.read_reg(regmap.G_STATUS)
    h.idle(30)
    assert replay(tap, 15) > 300


def _chain_setup(p1_src, e1_run):
    from polyglot.asm import assemble
    from polyglot.engine import EngineConfig
    tap = Tap(LogChip(n_engines=2))
    h = SpiHost(tap, sck_div=4, drive=lambda k: (k * 7 & 31, 0))
    h.idle(4)
    h.configure(0, EngineConfig(in_base=8))      # IN PINS reads P8..P11 = ui_in[3:0]: the data really toggles
    h.load_program(0, assemble("loop:\n in pins, 4\n push block\n jmp loop\n").words)
    h.load_program(1, assemble(p1_src).words)
    h.set_rx_dest(0, 1)
    h.ctrl(run=3 if e1_run else 1)
    return tap, h


def test_chip_spi_chain_backpressure():
    """Engine 1 is halted, so its TX FIFO fills through the chain and then refuses: the word stays in engine 0's RX
    FIFO (and the blocking PUSH stalls) instead of being dropped."""
    tap, h = _chain_setup("loop:\n pull block\n jmp loop\n", e1_run=False)
    h.idle(500)
    assert replay(tap, 16) > 400


def test_chip_spi_rx_pop_burst():
    """Engine 0 fills its RX FIFO from the pins and is halted; the host reads it with RX_POP (lookahead of the second
    word, commit per word, empty reads), then lets it run again and reads a burst."""
    from polyglot.asm import assemble
    from polyglot.engine import EngineConfig
    tap = Tap(LogChip(n_engines=2))
    h = SpiHost(tap, sck_div=4, drive=lambda k: (k * 5 & 31, 0))
    h.idle(4)
    h.configure(0, EngineConfig(in_base=8))
    h.load_program(0, assemble("loop:\n in pins, 4\n push block\n jmp loop\n").words)
    h.ctrl(run=1)
    h.idle(60)
    h.ctrl(halt=1)
    h.idle(10)
    h.rx_pop(0, 2)
    h.rx_pop(0, 1)
    h.ctrl(run=1)
    h.idle(40)
    h.ctrl(halt=1)
    h.idle(10)
    h.rx_pop(0, 3)
    h.read_reg(regmap.G_STATUS)
    h.idle(20)
    assert replay(tap, 17) > 600


def test_chip_spi_rx_pop_while_engine_pushes():
    """The engine keeps pushing into its RX FIFO while the host pops it with RX_POP bursts (including empty reads):
    commits land in the same clk as engine pushes, also into an empty FIFO."""
    from polyglot.asm import assemble
    from polyglot.engine import EngineConfig
    tap = Tap(LogChip(n_engines=2))
    h = SpiHost(tap, sck_div=4, drive=lambda k: (k * 3 & 31, 0))
    h.idle(4)
    h.configure(0, EngineConfig(in_base=8, div_int=7))
    h.load_program(0, assemble("loop:\n in pins, 4\n push noblock\n jmp loop\n").words)
    h.ctrl(run=1)
    for k in range(12):
        h.rx_pop(0, 1 + k % 3)
        h.idle(k * 3 % 17)
    h.read_reg(regmap.G_STATUS)
    h.idle(20)
    assert replay(tap, 18) > 600
