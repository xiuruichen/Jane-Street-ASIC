"""P10: I2C-level protocol programs that drive i2c_ctrl through chaining (SMBus PEC, 24Cxx
EEPROM). Real 60 MHz clock, 100 kHz bus. Oracles: crcmod (PEC), sigrok i2c + eeprom24xx."""
import dataclasses

import crcmod
import pytest

from fw_helpers import Bench, build
from fw_models import I2cBus, I2cTarget, first_change, sigrok_run
from polyglot.crc import CrcConfig
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
F = 60_000_000
CRC8_SMBUS = CrcConfig(8, 0x07, 0x00, False, False, 0x00, 0x00)
crc8 = crcmod.mkCrcFun(0x107, initCrc=0, rev=False, xorOut=0)       # third-party CRC-8 (poly 0x07)


def run_gen(src, words, target, clks, fix=None):
    gen = build(src)
    if fix:
        gen = dataclasses.replace(gen, config=dataclasses.replace(gen.config, **fix))
    i2c = build("i2c_ctrl.pasm")
    b = Bench(n=2)
    bus = I2cBus(target)
    b.devices.append(bus)
    b.add_net("scl", lambda b: b.ext_uio & 1)
    b.add_net("sda", lambda b: b.ext_uio >> 1 & 1)
    b.load(0, gen, tx_ring=(0, 64), rx_dest=1)
    b.load(1, i2c, rx_ring=(64, 64))
    b.host.tx_push(0, words)
    b.host.start(0b11)
    b.run(clks)
    assert not bus.errors
    return b


# ---- SMBus PEC ----------------------------------------------------------------------
def pec_for(addr, data):
    return crc8(bytes([addr << 1] + list(data)))


@pytest.mark.parametrize("addr,data", [(0x2C, [0x05]), (0x48, [0x01, 0xA5, 0x5A]), (0x10, [0xFF, 0x00, 0x80, 0x7F])])
def test_smbus_pec_write(addr, data):
    t = I2cTarget(addr)
    b = run_gen("smbus_pec_tx.pasm", [len(data), addr] + data, t, int((len(data) + 4) * 9 * 600 + 40000),
                fix=dict(crc_a=CRC8_SMBUS))
    exp_pec = pec_for(addr, data)
    assert t.log == [("start",), ("addr", addr, 0)] + [("w", d) for d in data] + [("w", exp_pec), ("stop",)]
    assert b.drain_rx(1, len(data) + 2) == [0] * (len(data) + 2)          # every byte ACKed


def test_smbus_pec_two_transactions_and_scl_rate():
    t = I2cTarget(0x30)
    words = [2, 0x30, 0x11, 0x22, 1, 0x30, 0x99]
    b = run_gen("smbus_pec_tx.pasm", words, t, 90000, fix=dict(crc_a=CRC8_SMBUS))
    assert [x for x in t.log if x[0] == "w"] == [("w", 0x11), ("w", 0x22), ("w", pec_for(0x30, [0x11, 0x22])),
                                                 ("w", 0x99), ("w", pec_for(0x30, [0x99]))]
    rises = [c for c, v in b.rec.changes["scl"] if v == 1 and c > 3000]
    per = sorted(y - x for x, y in zip(rises, rises[1:]))
    med = per[len(per) // 2]
    assert abs(med - F / 100_000) <= 0.02 * F / 100_000, med           # 100 kHz SCL


@needs_sigrok
def test_smbus_pec_sigrok_i2c(tmp_path):
    t = I2cTarget(0x48)
    data = [0x01, 0xA5, 0x5A]
    b = run_gen("smbus_pec_tx.pasm", [len(data), 0x48] + data, t, 40000, fix=dict(crc_a=CRC8_SMBUS))
    start = first_change(b.rec, "sda", 0) - 200
    out = sigrok_run(tmp_path, b, ["scl", "sda"], "i2c:scl=scl:sda=sda", "i2c=data-write:i2c=address-write",
                     start=start, real=True)
    got = [t_.split(": ")[1] for d, t_ in out if t_.startswith(("Address write", "Data write"))]
    assert got == ["48"] + [f"{x:02X}" for x in data] + [f"{pec_for(0x48, data):02X}"]


# ---- 24Cxx EEPROM ---------------------------------------------------------------------
def test_eeprom_page_write_and_random_read():
    t = I2cTarget(0x52, tx_data=[0xDE, 0xAD, 0xBE, 0xEF])
    words = [0, 2, 0x1234, 3, 0x11, 0x22, 0x33,            # write 3 bytes at 0x1234, device A2A1A0 = 2
             1, 2, 0x0102, 4]                              # read 4 bytes from 0x0102
    b = run_gen("eeprom24_rw.pasm", words, t, 150000)
    assert t.log == [("start",), ("addr", 0x52, 0), ("w", 0x12), ("w", 0x34), ("w", 0x11), ("w", 0x22), ("w", 0x33),
                     ("stop",),
                     ("start",), ("addr", 0x52, 0), ("w", 0x01), ("w", 0x02), ("start",), ("addr", 0x52, 1),
                     ("r", 0xDE), ("r", 0xAD), ("r", 0xBE), ("r", 0xEF), ("stop",)]
    rx = b.drain_rx(1, 10 + 4)                 # 10 write ACKs, then the 4 bytes read
    assert rx[:10] == [0] * 10 and rx[10:] == [0xDE, 0xAD, 0xBE, 0xEF]


@needs_sigrok
def test_eeprom_sigrok_i2c_decode(tmp_path):
    """sigrok's eeprom24xx decoder only knows 1-byte word addresses (24C02), so the 16-bit
    address EEPROM sequence is checked at the i2c level: address bytes, data and directions."""
    t = I2cTarget(0x50, tx_data=[0xCA, 0xFE])
    words = [0, 0, 0x0040, 2, 0xAA, 0x55, 1, 0, 0x0040, 2]
    b = run_gen("eeprom24_rw.pasm", words, t, 120000)
    start = first_change(b.rec, "sda", 0) - 200
    out = sigrok_run(tmp_path, b, ["scl", "sda"], "i2c:scl=scl:sda=sda",
                     "i2c=address-read:i2c=address-write:i2c=data-read:i2c=data-write", start=start, real=True)
    txt = [t_ for d, t_ in out if t_.startswith(("Address", "Data"))]
    assert txt == ["Address write: 50", "Data write: 00", "Data write: 40", "Data write: AA", "Data write: 55",
                   "Address write: 50", "Data write: 00", "Data write: 40", "Address read: 50",
                   "Data read: CA", "Data read: FE"], txt
