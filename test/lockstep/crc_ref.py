"""Shared helpers for the standalone CRC / coder lockstep tests (see test/lockstep/coder/)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "coder"))

from lyrebird.crc import Crc  # noqa: E402
from lyrebird.regmap import crc_cfg, crc_raw  # noqa: E402

M32 = 0xFFFFFFFF
FIELDS = ("ctl", "poly", "init", "xorout", "residue")


class CrcRef:
    """The model of one CRC bank as the engine/regmap drive it (host write = Engine.reconfigure semantics)."""

    def __init__(self, bank: int = 0):
        self.bank = bank   # bank B is at most 16 bits wide (2026-12-15 ruling): reset width 16, fields keep 16 bits
        self.raw = dict(ctl=16 if bank else 32, poly=0, init=0, xorout=0, residue=0)
        self.cfg = crc_cfg(self.raw, bank)
        self.crc = Crc(self.cfg)

    def write(self, sel: int, val: int) -> None:
        self.raw[FIELDS[sel]] = val & (0x33F if sel == 0 else (0xFFFF if self.bank else M32))
        new = crc_cfg(self.raw, self.bank)
        if new != self.cfg:
            self.cfg, self.crc = new, Crc(new)

    def rdata(self, sel: int) -> int:
        return self.raw[FIELDS[sel]] if sel < 5 else 0


def cfg_writes(cfg) -> list[tuple[int, int]]:
    raw = crc_raw(cfg)
    return [(k, raw[f]) for k, f in enumerate(FIELDS)]


def clk_in(**kw) -> dict:
    return kw
