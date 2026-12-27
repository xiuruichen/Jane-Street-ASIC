"""Pin-level host bench for lyrebird_top.

Every clk goes through Bench.clk(ui_in, uio_in). The bench steps the golden model (sw/lyrebird Chip) with the same
pins and keeps the model's 3 outputs per clk as the expected waveform. The RTL is then replayed on the same pins
(replay.cpp) and must match clock for clock. The model is also used as a flow-control oracle while a plan runs, so
the host only pushes into a non-full ring. The verdict of the independent scoreboard never comes from the model.

The SPI master below is written from docs/host.md (framing, sampling, CS_n timing), not from sw/lyrebird/host.py.
Timing is randomised: SCK period from 4 clks up, uneven high and low halves, CS_n high from 1 clk, lead-in of 2 clks,
aborts at any clk. A frame is recorded so that the decoder can read MISO from the RTL's own outputs.
"""
from __future__ import annotations

import os
import random
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sw"))

from lyrebird.chip import Chip  # noqa: E402  (the golden model, used for expected outputs and flow control only)

MOSI, CSN, SCK = 1 << 5, 1 << 6, 1 << 7
CMD = {"WRITE_REG": 0x01, "READ_REG": 0x02, "WRITE_IMEM": 0x03, "WRITE_DMEM": 0x04, "READ_DMEM": 0x05,
       "TX_PUSH": 0x06, "RX_POP": 0x07, "STATUS": 0x08, "EXEC": 0x09, "CTRL": 0x0A}
# Register offsets (docs/host.md, register map).
G_IRQ_FLAGS, G_ERR_FLAGS, G_CTRL = 0x0C, 0x14, 0x1C


def eng_reg(e: int, off: int) -> int:
    return 0x100 * (e + 1) + off


DIV, PIN_IN, PIN_OUT, PIN_SET, PIN_SIDE, SHIFT, FIFO = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18
TX_BASE, TX_SIZE, TX_HEAD, TX_TAIL = 0x54, 0x58, 0x5C, 0x60
RX_BASE, RX_SIZE, RX_HEAD, RX_TAIL = 0x64, 0x68, 0x6C, 0x70
RX_DEST, PC, FLAGS, STATE, TX_COUNT, RX_COUNT = 0x74, 0x78, 0x7C, 0x80, 0x84, 0x88


def be32(words) -> bytes:
    return b"".join((w & 0xFFFFFFFF).to_bytes(4, "big") for w in words)


@dataclass
class Frame:
    kind: str
    start: int                      # clk of the first clk with CS_n low
    hdr_len: int                    # command and header bytes (MOSI)
    rises: list[int] = field(default_factory=list)   # clk of each completed SCK rising edge
    rx_bits: int = 0                # MISO bits the host asked for after the header (0 for write frames)
    aborted: bool = False
    words_in: list[int] = field(default_factory=list)  # data words the host sent (write frames)
    eng: int | None = None
    unf_mask: int = 0               # RX_POP that may find nothing: its host_unf bit, and the ERR_FLAGS read that follows
    unf_read: Frame | None = None


class Bench:
    def __init__(self, seed: int, *, peer_ui: bool = False, peer_uio: bool = False, max_div: int = 8,
                 min_csn_high: int = 1, min_lead: int = 2, model: bool = True, prime: int = 6):
        self.rng = random.Random(seed)
        self.seed = seed
        self.chip = Chip(n_engines=2) if model else None
        # replay.cpp runs 8 idle clks (ui_in = 64) between reset release and the first input byte. The reset
        # synchronizer holds the chip in reset for the first 2 of them, so the chip has then run 6 clks. The model
        # must have run the same number mod 3 (the DMEM slot is the clk count mod 3), and long enough for CS_n = 1
        # to pass the input flops. These clks are not recorded in exp.
        if self.chip is not None:
            for _ in range(prime):
                self.chip.step(64, 0)
        self.ui: list[int] = []      # pins driven per clk
        self.uio: list[int] = []
        self.exp: list[tuple[int, int, int]] = []   # model outputs per clk
        self.frames: list[Frame] = []
        self.peer_ui, self.peer_uio = peer_ui, peer_uio
        self.max_div = max_div
        self.min_csn_high = min_csn_high
        self.min_lead = min_lead
        self.ctl: list[int] = []     # control byte per clk: bit 0 rst_n, bit 1 ena
        self.rst_at: dict[int, int] = {}   # clk -> number of clks with rst_n low, starting there
        self.rst_left = 0
        self.n_resets = 0
        self.clear_pipe = [0, 0]     # the chip's 2-flop reset synchronizer
        self.ena_rng = None          # a Random: ena takes a random value on every clk
        self.stop_model = False      # True: if the model refuses a CRC use that docs/isa.md rules out, go on without it
        self.model_stopped_at = None     # the clk of that refusal; exp ends before it
        self.probe = None            # called with the model after each model clk (event counting only)
        self.ui_hold = 0            # engine input pins (P8-P12) held at this value
        self.toggle_p = 0.0         # chance per clk that P8 (held in ui_hold) toggles

    # ------------------------------------------------------------------ pins
    def clk(self, ui: int, uio: int = 0) -> None:
        ui &= 0xFF
        uio &= 0xFF
        if self.toggle_p and self.rng.random() < self.toggle_p:
            self.ui_hold ^= 1
        self.ui.append(ui)
        self.uio.append(uio)
        self.rst_left = max(self.rst_left - 1, 0)
        if len(self.ctl) in self.rst_at:
            self.rst_left = self.rst_at[len(self.ctl)]
            self.n_resets += 1
        rst = self.rst_left > 0
        ena = 1 if self.ena_rng is None else self.ena_rng.getrandbits(1)
        self.ctl.append((not rst) | ena << 1)
        clear = self.clear_pipe[1]
        self.clear_pipe = [int(rst), self.clear_pipe[0]]
        if self.chip is None:
            return
        if clear:
            self.chip = self._after_reset(self.chip)
            self.exp.append((self.chip.uo_out, self.chip.uio_out, self.chip.uio_oe))
        else:
            try:
                self.exp.append(self.chip.step(ui, uio))
            except ValueError as err:
                if not self.stop_model or "serial CRC absorption" not in str(err):
                    raise
                self.chip, self.model_stopped_at = None, len(self.exp)
                return
            if self.probe is not None:
                self.probe(self.chip)

    @staticmethod
    def _after_reset(old):
        """A chip in its reset state with the memory contents of `old`: reset does not clear the SRAMs."""
        new = Chip(n_engines=2)
        new.dmem.mem[:] = old.dmem.mem
        for a, b in zip(new.engines, old.engines):
            a.imem[:] = b.imem
        return new

    def _noise(self) -> tuple[int, int]:
        r = self.rng
        ui = (r.getrandbits(5) if self.peer_ui else self.ui_hold) | CSN
        uio = r.getrandbits(8) if self.peer_uio else 0
        return ui, uio

    def idle(self, n: int) -> None:
        for _ in range(n):
            ui, uio = self._noise()
            self.clk(ui, uio)

    @property
    def now(self) -> int:
        return len(self.ui)

    # ------------------------------------------------------------------ SPI frames
    def frame(self, kind: str, mosi: bytes, hdr_len: int, *, rx_bits: int = 0, eng: int | None = None,
              abort_at: int | None = None, words_in=(), sck_fixed: tuple[int, int] | None = None,
              lead: int | None = None) -> Frame:
        """One SPI frame. mosi = all MOSI bytes (command, header, data). rx_bits extra clocks with MOSI 0.
        abort_at = number of SCK rising edges after which CS_n goes high (None = complete).
        lead = clks from CS_n low to the first SCK low half (None = random)."""
        r = self.rng
        total = 8 * len(mosi) + rx_bits
        bits = [0] * total
        for k in range(8 * len(mosi)):
            bits[k] = mosi[k // 8] >> (7 - k % 8) & 1
        if sck_fixed is None:
            lo_max = r.choice([2, 2, 3, 5, 9])           # half-period range, uneven per frame
            hi_max = r.choice([2, 2, 4, 6, 10])
        else:
            lo_max, hi_max = sck_fixed
        lo_base, hi_base = r.randint(2, lo_max), r.randint(2, hi_max)
        seq: list[tuple[int, int, int]] = []         # (csn, sck, mosi) per clk, relative to the frame start
        rnd_lead = r.randint(self.min_lead, self.min_lead + 2)
        lead = rnd_lead if lead is None else lead
        seq += [(0, 0, 0)] * lead
        rises: list[int] = []
        his: list[int] = []
        for k in range(total):
            lo = lo_base if r.random() < 0.7 else r.randint(2, lo_max)
            hi = hi_base if r.random() < 0.7 else r.randint(2, hi_max)
            seq += [(0, 0, bits[k])] * lo
            rises.append(len(seq))
            his.append(hi)
            seq += [(0, 1, bits[k])] * hi
        fr = Frame(kind=kind, start=self.now, hdr_len=hdr_len, rx_bits=rx_bits, eng=eng, words_in=list(words_in))
        last = total                      # edges that the master completes
        if abort_at is not None and abort_at < total:
            a = abort_at
            if a == 0:
                cut = lead + r.randint(0, 1)
            else:
                cut = rises[a - 1] + r.randint(1, his[a - 1] + 1)   # CS_n rises inside edge a-1's high or low
            last = a
            fr.aborted = True
        else:
            h = r.randint(1, his[-1])    # CS_n rises 1 or more clks after the last rise
            cut = rises[-1] + h
        seq = seq[:cut]
        fr.rises = [self.now + rises[k] for k in range(last) if rises[k] < cut]
        for csn, sck, m in seq:
            ui = (MOSI if m else 0) | (SCK if sck else 0) | (CSN if csn else 0)
            _, uio = self._noise()
            self.clk(ui | (self.rng.getrandbits(5) if self.peer_ui else self.ui_hold), uio)
        self.frames.append(fr)
        gap = r.randint(self.min_csn_high, self.min_csn_high + 6)
        for _ in range(gap):
            ui, uio = self._noise()
            self.clk(ui, uio)
        return fr

    # ------------------------------------------------------------------ host ops (command encodings)
    def write_reg(self, addr: int, words, **kw) -> Frame:
        return self.frame("WRITE_REG", bytes([1, addr >> 8 & 0xFF, addr & 0xFF]) + be32(words), 3,
                          words_in=words, **kw)

    def read_reg(self, addr: int, n: int = 1, **kw) -> Frame:
        return self.frame("READ_REG", bytes([2, addr >> 8 & 0xFF, addr & 0xFF, 0]), 4, rx_bits=32 * n, **kw)

    def write_imem(self, eng: int, addr: int, words, **kw) -> Frame:
        return self.frame("WRITE_IMEM", bytes([3, eng, addr & 0xFF]) + be32(words), 3, eng=eng,
                          words_in=words, **kw)

    def write_dmem(self, addr: int, words, **kw) -> Frame:
        return self.frame("WRITE_DMEM", bytes([4, addr >> 8 & 0xFF, addr & 0xFF]) + be32(words), 3,
                          words_in=words, **kw)

    def read_dmem(self, addr: int, n: int = 1, **kw) -> Frame:
        return self.frame("READ_DMEM", bytes([5, addr >> 8 & 0xFF, addr & 0xFF, 0]), 4, rx_bits=32 * n, **kw)

    def tx_push(self, eng: int, words, **kw) -> Frame:
        return self.frame("TX_PUSH", bytes([6, eng]) + be32(words), 2, eng=eng, words_in=words, **kw)

    def rx_pop(self, eng: int, n: int = 1, **kw) -> Frame:
        return self.frame("RX_POP", bytes([7, eng, 0]), 3, rx_bits=32 * n, eng=eng, **kw)

    def status(self, **kw) -> Frame:
        return self.frame("STATUS", bytes([8, 0]), 2, rx_bits=32, **kw)

    def exec_(self, eng: int, word: int, **kw) -> Frame:
        return self.frame("EXEC", bytes([9, eng]) + be32([word]), 2, eng=eng, words_in=[word], **kw)

    def ctrl(self, run: int = 0, halt: int = 0, step: int = 0, restart: int = 0, **kw) -> Frame:
        return self.frame("CTRL", bytes([0x0A, run, halt, step, restart]), 5, **kw)

    # register helpers (a register is a host op at a word address)
    def set_reg(self, addr: int, val: int) -> Frame:
        return self.write_reg(addr, [val])

    # ------------------------------------------------------------------ model oracle (flow control only)
    def m_ring(self, e: int, kind: str):
        snap = self.chip.snapshot()
        rings = snap["rings"][e]
        base, size, head, tail, count = rings[0] if kind == "tx" else rings[1]
        return base, size, count

    def m_hostq(self) -> int:
        return len(self.chip.snapshot()["hostq"])

    def m_rx_count(self, e: int) -> int:
        return self.m_ring(e, "rx")[2]

    def wait_model(self, pred, limit: int = 400000) -> None:
        """Idle until pred(model) is true. Used by the planner only: the verdict never depends on this."""
        n = 0
        while not pred(self):
            self.idle(1)
            n += 1
            if n > limit:
                raise RuntimeError("model did not reach the state the plan waits for")


