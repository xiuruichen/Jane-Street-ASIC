"""Catalogue check values: model == catalogue and RTL == model for the library presets (and CRC_OK on the
message + transmitted CRC in wire order). Check string "123456789"."""
import pytest

from crc_ref import cfg_writes
from polyglot import crc as C
from proc import proc

MSG = b"123456789"
VECTORS = [  # (name, preset, catalogue check value)
    ("CRC-32/ISO-HDLC", C.CRC32_ETH, 0xCBF43926),
    ("CRC-16/USB", C.CRC16_USB, 0xB4C8),
    ("CRC-5/USB", C.CRC5_USB, 0x19),
    ("CRC-15/CAN", C.CRC15_CAN, 0x059E),
    ("CRC-8/MAXIM-DOW", C.CRC8_MAXIM, 0xA1),
]


def wire_bits(cfg, data: bytes) -> list[int]:
    return [(b >> (i if cfg.refin else 7 - i)) & 1 for b in data for i in range(8)]


def crc_bits(cfg, value: int) -> list[int]:
    w = cfg.width
    return [(value >> (k if cfg.refin else w - 1 - k)) & 1 for k in range(w)]


def drive(cfg, bits):
    ins = [dict(clear=1)] * 2
    ins += [dict(crc_cfg_we=1, crc_sel=s, crc_wdata=v) for s, v in cfg_writes(cfg)]
    ins += [dict(crc_load=1)]
    ins += [dict(crc_step=1, crc_bit=b) for b in bits]
    return proc().run(ins, 11)[-1][1]


@pytest.mark.parametrize("name,cfg,check", VECTORS)
def test_check_value(name, cfg, check):
    assert C.crc_bytes(cfg, MSG) == check, f"model != catalogue for {name}"
    post = drive(cfg, wire_bits(cfg, MSG))
    assert post["crc_result"] == check, f"rtl != catalogue for {name}"


@pytest.mark.parametrize("name,cfg,check", VECTORS)
def test_residue(name, cfg, check):
    post = drive(cfg, wire_bits(cfg, MSG) + crc_bits(cfg, check))
    assert post["crc_ok"] == 1, f"{name}: CRC_OK not set after message + CRC"
    assert post["crc_a"] == cfg.residue
    bad = drive(cfg, wire_bits(cfg, MSG[:-1] + b"X") + crc_bits(cfg, check))
    assert bad["crc_ok"] == 0


def test_crc1_parity():
    cfg = C.CRC1_PARITY
    bits = [1, 0, 1, 1, 0, 0, 1]
    post = drive(cfg, bits)
    assert post["crc_result"] == sum(bits) & 1


def test_bank_reload_and_inert():
    """Rewriting an equal masked config keeps the register; a changed one reloads init."""
    cfg = C.CRC32_ETH
    ins = [dict(clear=1)] * 2 + [dict(crc_cfg_we=1, crc_sel=s, crc_wdata=v) for s, v in cfg_writes(cfg)]
    ins += [dict(crc_load=1)] + [dict(crc_step=1, crc_bit=1)] * 5
    mid = proc().run(ins, 2)[-1][1]["crc_a"]
    assert mid != cfg.init
    # same value again: keeps; hi bits only differ (width 32: none) -> use poly rewrite of the same value
    same = proc().run([dict(crc_cfg_we=1, crc_sel=1, crc_wdata=cfg.poly)], None)[-1][1]["crc_a"]
    assert same == mid
    chg = proc().run([dict(crc_cfg_we=1, crc_sel=1, crc_wdata=cfg.poly ^ 1)], None)[-1][1]["crc_a"]
    assert chg == cfg.init
