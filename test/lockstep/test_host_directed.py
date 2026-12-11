"""Directed lockstep tests of the SPI host interface RTL (spi_target + regmap, R6a) against the golden model.

Every test records a ``SpiHost`` stream against the golden ``Chip`` and replays the same pins into the RTL
(``test/lockstep/host``); a mismatch in any strobe, state field, MISO bit or status bit fails with the clk.
"""
import atexit
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "host"))
import hostlib as hl  # noqa: E402

from polyglot import host as host_mod  # noqa: E402
from polyglot import regmap as rm  # noqa: E402
from polyglot.coder import CoderConfig, Enc  # noqa: E402
from polyglot.crc import CrcConfig  # noqa: E402
from polyglot.engine import EngineConfig  # noqa: E402

atexit.register(hl.close_all)
E = rm.E_REGS
NS = pytest.mark.parametrize("n", [2, 3])


def check(s: hl.Session, tag: str) -> None:
    s.finish(hl.rtl_for(s.n), tag)


def rich_cfg() -> EngineConfig:
    return EngineConfig(
        div_int=0x1234, div_frac=0x56, in_base=5, jmp_pin=9, out_base=3, out_count=7, set_base=12, set_count=16,
        side_base=15, side_count=4, autopush=True, autopull=True, push_thresh=17, pull_thresh=5,
        in_shift_right=False, out_shift_right=False, resync=19, fifo_depth=4, wrap_bottom=3, wrap_top=200,
        wrap_en=True, coder_tx=CoderConfig(stuff_len=6, enc=Enc.MANCH, manch_inv=True, diff=True, invert=True, idle=1),
        coder_rx=CoderConfig(stuff_len=15, enc=Enc.NRZI, diff=False, invert=True, idle=0),
        crc_a=CrcConfig(16, 0x1021, 0xFFFF, True, False, 0x1234, 0xF0B8),
        crc_b=CrcConfig(7, 0x09, 0x7F, False, True, 0x55, 0x2A))


@NS
def test_readback_every_register(n):
    """Write every register with a distinct value, then read the whole map back through the SPI read path."""
    s = hl.Session(n=n, seed=11, p_irq=0.002)
    h = s.host
    for e in range(n):
        h.configure(e, rich_cfg())
        h.set_ring(e, "tx", 16 * e, 100 + e)
        h.set_ring(e, "rx", 256 + 8 * e, 50 + e)
        h.set_rx_dest(e, 0xF if e == 0 else 0)
    h.write_reg(0x010, 0xA5)                      # IRQ_OUT_MASK
    s.scan_all()
    # model sanity: the readback really returned the written values (not just equal garbage)
    got = s.chip.regmap.read(0x100 + E["DIV"])
    assert got == 0x56 << 16 | 0x1234
    assert s.chip.regmap.read(0x100 + E["CRC_A_POLY"]) == 0x1021
    check(s, "readback")


@NS
def test_readback_after_defaults_and_bad_writes(n):
    """Reset values, read-only and unmapped writes, out-of-range blocks, running-engine refusals."""
    s = hl.Session(n=n, seed=12)
    h = s.host
    s.scan_all()
    for off in (0x00, 0x04, 0x08, 0x18, 0x20, 0x100 - 4):    # RO / unmapped global
        h.write_reg(off, 0xFFFFFFFF)
    for e in range(n):
        base = 0x100 * (e + 1)
        for name in ("TX_RING_HEAD", "TX_RING_TAIL", "RX_RING_HEAD", "RX_RING_TAIL", "PC", "STATE",
                     "TX_RING_COUNT", "RX_RING_COUNT"):
            h.write_reg(base + E[name], 0x1234)               # read-only
        h.write_reg(base + 0x8C, 1)                           # unmapped
    h.write_reg(0x100 * (n + 1), 5)                            # block above N
    h.write_reg(0x2000, 5)                                     # addr[15:12] != 0
    h.start(1)
    h.write_reg(0x100 + E["DIV"], 7)                           # engine-owned, engine running
    h.write_reg(0x100 + E["FIFO"], 4)                          # store-here, engine running
    h.write_reg(0x100 + E["FLAGS"], 0x3F)                      # W1C is legal while running
    h.halt(1)
    h.write_reg(0x14, 0x03000FF0)                              # clear wr_err
    s.scan_all()
    check(s, "defaults")


def test_invalid_values():
    """Every validity rule of host.md refuses with wr_err and changes nothing."""
    s = hl.Session(n=2, seed=13)
    h = s.host
    b = 0x100
    bad = [("PIN_OUT", 17 << 8), ("PIN_SET", 20 << 8), ("PIN_SIDE", 31 << 8), ("SHIFT", 0x00202000 | 33 << 8),
           ("SHIFT", 0x00002000), ("SHIFT", 0x00200000), ("SHIFT", 0x00212003), ("FIFO", 0), ("FIFO", 3),
           ("FIFO", 8), ("CODER_TX", 0x800), ("CODER_TX", 4), ("CODER_RX", 0x8), ("CODER_RX", 0x10000),
           ("CRC_A_CTL", 0), ("CRC_A_CTL", 33), ("CRC_B_CTL", 0x40), ("TX_RING_BASE", 513),
           ("RX_RING_SIZE", 513), ("TX_RING_BASE", 0x10000), ("RX_DEST", 0), ("RX_DEST", 2), ("RX_DEST", 14)]
    for name, v in bad:
        h.write_reg(b + E[name], v)
        h.write_reg(0x14, 0x03000FF0)
    # a ring that fits only in one order: size first then base, and the reverse
    h.write_reg(b + E["TX_RING_SIZE"], 400)
    h.write_reg(b + E["TX_RING_BASE"], 200)                    # 600 > 512: refused
    h.write_reg(b + E["TX_RING_BASE"], 112)                    # 512: ok
    h.write_reg(b + E["TX_RING_SIZE"], 401)                    # refused
    h.write_reg(b + E["TX_RING_BASE"], 512)
    h.write_reg(b + E["TX_RING_SIZE"], 0)
    h.write_reg(b + E["TX_RING_BASE"], 512)                    # base 512 size 0 is legal
    h.write_reg(b + E["CRC_A_CTL"], 0x33F)                     # width 63? refused
    h.write_reg(b + E["CRC_A_CTL"], 0xFFFFFFFF & ~0x3C0 | 0x20)   # only {refout, refin, width} kept
    h.write_reg(b + E["CRC_A_POLY"], 0xFFFFFFFF)
    h.write_reg(b + E["RX_DEST"], 0xF)
    h.write_reg(b + E["RX_DEST"], 1)
    s.scan_all()
    check(s, "invalid")


@pytest.mark.parametrize("cut", range(0, 57, 1))
def test_abort_write_reg(cut):
    """A WRITE_REG frame cut after `cut` bits has no effect unless all 56 bits were clocked."""
    s = hl.Session(n=2, seed=14)
    h = s.host
    frame = [0x01, 0x01, E["DIV"], 0xDE, 0xAD, 0xBE, 0xEF]
    full, part = divmod(cut, 8)
    h.abort(frame[:full], part)
    after = s.chip.regmap.read(0x100 + E["DIV"])
    if cut < 56:   # (the last byte's MSBs are never enough)
        assert after == 1
    h.read_reg(0x100 + E["DIV"], 1)
    h.status()
    check(s, f"abort_wreg_{cut}")


@pytest.mark.parametrize("cmd,extra", [(0x01, 0), (0x03, 1), (0x04, 0), (0x06, 0), (0x09, 0), (0x0A, 0)])
def test_abort_every_bit_writes(cmd, extra):
    """Cut the frame of every write-type command at every bit; the next frame must see a clean target."""
    s = hl.Session(n=2, seed=15)
    h = s.host
    hdr = {0x01: [0x01, 0x01, 0x14], 0x03: [0x03, 0x00, 0x05], 0x04: [0x04, 0x00, 0x07],
           0x06: [0x06, 0x00], 0x09: [0x09, 0x00], 0x0A: [0x0A]}[cmd]
    data = [0x00, 0x00, 0x00, 0x02] * 2
    frame = hdr + data
    for cut in range(0, len(frame) * 8, 3):
        full, part = divmod(cut, 8)
        h.abort(frame[:full], part)
        h.read_reg(0x008, 1)
    check(s, f"abort_cmd_{cmd}")


@pytest.mark.parametrize("which", ["rdmem", "rxpop", "rdreg", "status"])
def test_abort_reads(which):
    """An aborted read (any bit) has no side effect: a word is consumed only when its last bit is clocked."""
    s = hl.Session(n=2, seed=16, p_rx=0.02)
    h = s.host
    h.write_dmem(5, [0x11111111, 0x22222222, 0x33333333])
    s.chip.engines[0].rx_fifo.extend([0xAAAA0001, 0xAAAA0002])
    s.host.idle(30)
    hdr = {"rdmem": [0x05, 0x00, 0x05, 0], "rxpop": [0x07, 0x00, 0], "rdreg": [0x02, 0x00, 0x08, 0],
           "status": [0x08, 0]}[which]
    bits0 = len(hdr) * 8
    for extra in list(range(0, 100, 7)) + [128, 129, 160]:
        n_full, part = divmod(extra, 8)
        h.abort(hdr + [0] * n_full, part)
        h.idle(4)
    # whatever was not consumed is still there
    h.rx_pop(0, 2)
    h.read_dmem(5, 3)
    assert bits0
    check(s, f"abort_{which}")


def test_back_to_back_frames(monkeypatch):
    """Frames with the minimum documented CS_n gap (CS_n low >= 2 clks before SCK, high >= 1 clk hold)."""
    monkeypatch.setattr(host_mod, "CS_SETUP", 2)
    monkeypatch.setattr(host_mod, "CS_HOLD", 1)
    s = hl.Session(n=2, seed=17, p_rx=0.01)
    h = s.host
    for k in range(6):
        h.write_reg(0x100 + E["DIV"], k + 1)
        h.read_reg(0x100 + E["DIV"], 1)
        h.write_dmem(k, [k * 0x01010101])
        h.read_dmem(k, 2)
        h.status()
        h.ctrl(run=0, halt=3)
        h.rx_pop(1, 1)
    check(s, "b2b")


@pytest.mark.parametrize("div", [4, 6, 8, 16])
def test_all_commands_at_rate(div):
    """Every command at the maximum SCK rate (clk/4) and slower."""
    s = hl.Session(n=2, seed=18, sck_div=div, p_irq=0.003, p_flag=0.003, p_rx=0.01)
    h = s.host
    h.configure(0, rich_cfg())
    h.load_program(0, [0x12345678, 0x9ABCDEF0, 7], 250)     # IMEM address wraps mod 256
    h.load_program(1, [1], 0)
    h.write_dmem(509, [1, 2, 3, 4, 5])                       # DMEM address wraps mod 512 on access
    h.write_dmem(0x2003, [9])
    h.read_dmem(509, 5)
    h.read_dmem(0x2003, 2)
    h.tx_push(0, [0xCAFEF00D, 2, 3])
    h.tx_push(1, [4])
    h.rx_pop(0, 2)
    h.rx_pop(1, 3)
    h.exec(0, 0xE001A000)
    h.start(1)
    h.load_program(0, [5])                                   # running engine: wr_err
    h.step_engines(2)
    h.restart(3)
    h.halt(3)
    h.status()
    h.read_reg(0x000, 8)
    h.write_reg(0x00C, 0xFF)                                 # IRQ_FLAGS W1C
    h.write_reg(0x01C, 0x03000000)                           # CTRL register
    h.write_reg(0x01C, 0x00030000)
    h.frame([0x77, 1, 2, 3])                                 # unknown command
    h.frame([0x0B])
    h.frame([0x00])
    h.frame([0x01, 0x01, 0x00, 1, 2, 3])                     # truncated word
    h.tx_push(2, [1])                                        # engine byte >= N
    h.tx_push(200, [1])
    h.rx_pop(7, 2)
    h.load_program(3, [1])
    h.exec(2, 1)
    h.write_reg(0x14, 0x03000FF0)
    h.status()
    s.scan_all()
    check(s, f"rate{div}")


def test_exec_and_ctrl_edge_cases():
    s = hl.Session(n=2, seed=19)
    h = s.host
    h.frame([0x09, 0x00, 1, 2, 3, 4, 5, 6, 7, 8])            # extra bytes after the EXEC word are ignored
    h.frame([0x0A, 1, 0, 0, 0, 7, 7, 7, 7])                  # CTRL: extra bytes ignored
    h.frame([0x0A, 3, 0, 0])                                 # CTRL one byte short: no effect
    h.ctrl(run=0xFF)                                         # masks cut to N
    h.ctrl(halt=1, run=2)                                    # halt wins on engine 0 only
    h.ctrl(step=3, restart=3)
    h.status()
    check(s, "ctrl")


@NS
def test_cfg_changed_pulses(n):
    """cfg_changed fires only when a write changes the masked CRC config / the line config."""
    s = hl.Session(n=n, seed=20)
    h = s.host
    b = 0x100
    h.write_reg(b + E["CRC_A_CTL"], 16)                  # width 32 -> 16: changed
    h.write_reg(b + E["CRC_A_POLY"], 0x1021)             # changed
    h.write_reg(b + E["CRC_A_POLY"], 0xABCD1021)         # only bits above the width: no pulse
    h.write_reg(b + E["CRC_A_POLY"], 0xABCD1021)         # same value: no pulse
    h.write_reg(b + E["CRC_A_CTL"], 16 | 0x200)          # refout: changed
    h.write_reg(b + E["CRC_A_CTL"], 32 | 0x200)          # width 32: upper poly bits now count: changed
    h.write_reg(b + E["CRC_A_CTL"], 0)                   # invalid: refused, no pulse
    h.write_reg(b + E["CRC_B_INIT"], 0)                  # unchanged
    h.write_reg(b + E["CRC_B_RESIDUE"], 5)               # changed (bank B)
    h.write_reg(b + E["CODER_TX"], 0x401)                # changed
    h.write_reg(b + E["CODER_TX"], 0x401)                # same: no pulse
    h.write_reg(b + E["CODER_RX"], 0x2)                  # changed (line rebuilt as a whole)
    h.write_reg(b + E["RESYNC"], 3)                      # changed
    h.write_reg(b + E["RESYNC"], 3)                      # same
    h.start(1)
    h.write_reg(b + E["RESYNC"], 4)                      # running: refused, no pulse
    s.scan_all()
    check(s, "pulses")
