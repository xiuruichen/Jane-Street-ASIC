"""Bench of the blind round. The judge's runner and the author use this same file.

An author submits a directory with ``.pasm`` files and an ``adapter.py`` that defines two functions:

    def setup(kit): ...              # assemble, load, configure, start. Called once.
    def transact(kit, txn): ...      # carry out one transaction, return what the chip read back (or None)

``kit`` reaches the chip only through its SPI host pins. After ``setup`` returns, programs can no longer be loaded.
"""
from __future__ import annotations

import random
from pathlib import Path

from lyrebird.asm import assemble
from lyrebird.chip import Chip
from lyrebird.host import SpiHost
from lyrebird.regmap import E_REGS
from lyrebird.trace import Recorder

F_CLK = 60_000_000
HOST_CALLS = ("write_reg", "read_reg", "set_ring", "set_rx_dest", "ctrl", "start", "halt", "restart", "tx_push",
              "rx_pop", "read_dmem", "write_dmem", "exec", "status", "idle")


class Fail(Exception):
    """The submission broke a requirement. The message is all that its author gets to see."""


class Bench:
    """Chip at 60 MHz, SPI host, external devices and a recorder of named nets.

    A device is a callable ``dev(bench, cycle)`` that runs after every clock. It reads ``pin(p)`` and ``driven(p)`` and
    calls ``set_in(p, level)``, which the chip sees on the next clock.
    """

    def __init__(self, max_clks: int = 10_000_000):
        self.chip = Chip(n_engines=2, f_clk=F_CLK)
        noise = random.Random(130)      # SRAM powers up with arbitrary contents
        for e in self.chip.engines:
            e.imem[:] = [noise.getrandbits(32) for _ in e.imem]
        self.chip.dmem.mem[:] = [noise.getrandbits(32) for _ in self.chip.dmem.mem]
        self.max_clks = max_clks
        self.ext_ui = self.ext_uio = 0
        self.uo = self.uio = self.oe = 0
        self.devices: list = []
        self.nets: dict = {}
        self.rec = Recorder([])
        self.setup_done: int | None = None      # clock at which setup() returned
        self.host = SpiHost(self.chip, sck_div=8, drive=lambda c: (self.ext_ui, self.ext_uio), on_clk=self._on_clk)

    @property
    def cycle(self) -> int:
        return self.host.cycle

    def pin(self, p: int) -> int:
        """Level the chip drives on P0-P7 or P13-P15 (0 if it does not drive the pin)."""
        if p < 8:
            return (self.uio >> p) & 1 if (self.oe >> p) & 1 else 0
        if 13 <= p <= 15:
            return (self.uo >> (p - 10)) & 1
        raise ValueError("P8-P12 are inputs of the chip")

    def driven(self, p: int) -> bool:
        return bool((self.oe >> p) & 1) if p < 8 else p >= 13

    def set_in(self, p: int, v: int) -> None:
        """Drive P0-P7 or P8-P12 from outside. For P0-P7 give the level of the wire, the chip's own drive included."""
        if p < 8:
            self.ext_uio = (self.ext_uio & ~(1 << p)) | (v & 1) << p
        elif p <= 12:
            self.ext_ui = (self.ext_ui & ~(1 << (p - 8))) | (v & 1) << (p - 8)
        else:
            raise ValueError("P13-P15 are outputs of the chip")

    def add_net(self, name: str, fn) -> None:
        """Record ``fn(bench)`` under ``name``; the changes are in ``bench.rec.changes[name]`` as (clock, level)."""
        self.nets[name] = fn
        self.rec.names.append(name)
        self.rec.changes[name] = []
        self.rec._last[name] = None

    def _on_clk(self, cycle, uo, uio, oe):
        self.uo, self.uio, self.oe = uo, uio, oe
        for d in self.devices:
            d(self, cycle)
        if self.nets:
            self.rec.log(cycle, **{n: f(self) for n, f in self.nets.items()})
        if cycle > self.max_clks:
            raise Fail(f"not finished after {self.max_clks} clocks")

    def run(self, clks: int) -> None:
        self.host.idle(int(clks))


class _Host:
    """The run-time part of ``lyrebird.host.SpiHost``."""

    def __init__(self, host: SpiHost):
        for name in HOST_CALLS:
            setattr(self, name, getattr(host, name))


class Kit:
    """What an adapter may use."""

    def __init__(self, bench: Bench, directory: Path):
        self.host = _Host(bench.host)
        self._bench, self._dir, self.loads = bench, Path(directory), 0

    @property
    def cycle(self) -> int:
        return self._bench.cycle

    def assemble(self, name: str, **defines):
        """Assemble ``name`` from the submission's directory. ``defines`` override its ``.define`` lines."""
        return assemble((self._dir / name).read_text(), defines=defines or None)

    def load(self, engine: int, prog, tx_ring=None, rx_ring=None, rx_dest=None) -> None:
        """Load a program and its configuration into a halted engine. Rings are (base, size) in DMEM words."""
        if self._bench.setup_done is not None:
            raise Fail("a program was loaded after setup()")
        if len(prog.words) > 256:
            raise Fail("a program is longer than 256 instructions")
        h = self._bench.host
        h.load_program(engine, prog.words)
        h.configure(engine, prog.config)
        if tx_ring:
            h.set_ring(engine, "tx", *tx_ring)
        if rx_ring:
            h.set_ring(engine, "rx", *rx_ring)
        if rx_dest is not None:
            h.set_rx_dest(engine, rx_dest)
        self.loads += 1

    def run(self, clks: int) -> None:
        self._bench.run(clks)

    def drain_rx(self, engine: int, n: int, limit: int = 2_000_000) -> list[int]:
        """Pop up to ``n`` words from the engine's RX ring over SPI, waiting at most ``limit`` clocks for them."""
        out: list[int] = []
        waited, count = 0, 0x100 * (engine + 1) + E_REGS["RX_RING_COUNT"]
        while len(out) < n and waited <= limit:
            have = self.host.read_reg(count)
            if have:
                out += self.host.rx_pop(engine, min(have, n - len(out)))
            else:
                self.run(1000)
                waited += 1000
        return out


def run_adapter(bench: Bench, adapter, directory, txns: list[dict], tail: int = 0) -> list:
    """Run a submission over all transactions on one chip load. Returns what ``transact`` returned for each."""
    kit = Kit(bench, directory)
    adapter.setup(kit)
    bench.setup_done = bench.cycle
    replies = [adapter.transact(kit, dict(t)) for t in txns]
    bench.run(tail)
    return replies
