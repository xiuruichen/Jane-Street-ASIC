"""P9: SPI controller firmware (modes 0-3, 8/32 bit, MSB/LSB first, clk/4 and slower; clk/6 and slower at divider 2)
against a Python SPI target model and sigrok's spi decoder."""
import random

import pytest

from fw_helpers import Bench, build
from fw_models import SpiTargetModel
from lyrebird.trace import have_sigrok, sigrok, write_vcd

# name -> (HALF ticks, TICK clks per tick); SCK = 60 MHz / (2 * HALF * TICK), except HALF = 1
# (3 ticks per bit, duty 2:1): SCK = 60 MHz / (3 * TICK). Rates with TICK 1 need divider 1 and are
# skipped when the model clamps dividers to 2; "@2" rates are the divider-2 equivalents.
RATES = {"clk/4": (2, 1), "clk/8": (4, 1), "clk/16": (8, 1), "1MHz": (30, 1), "100kHz": (30, 10),
         "clk/6@2": (1, 2), "clk/8@2": (2, 2), "clk/16@2": (4, 2), "clk/32@2": (8, 2),
         "1MHz@2": (15, 2)}
needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")


def D1(v):
    """A parameter that needs a 1 clk divider (deselected under --div-min 2; its divider-2 twin has the same rate)."""
    return pytest.param(*v if isinstance(v, tuple) else (v,), marks=pytest.mark.needs_div1)


def run_spi(mode, bits, lsb, rate, n_words=6, seed=1):
    r = random.Random(seed)
    half, tick = RATES[rate]
    cpol, cpha = mode >> 1, mode & 1
    mask = (1 << bits) - 1
    tx = [r.randrange(mask + 1) for _ in range(n_words)]
    tx[0], tx[1] = 0, mask                         # all-zero / all-one words too
    peer = [r.randrange(mask + 1) for _ in range(n_words)]
    prog = build("spi_ctrl.pasm", FRAME=bits, CPOL=cpol, CPHA=cpha, LSB=int(lsb),
                 HALF=half, TICK=tick)
    b = Bench()
    dev = SpiTargetModel(cpol, cpha, bits, lsb, peer)
    b.devices.append(dev)
    b.add_net("sck", lambda b: b.pin(0))
    b.add_net("mosi", lambda b: b.pin(1))
    b.add_net("cs", lambda b: b.pin(2))
    b.add_net("miso", lambda b: b.ext_ui & 1)
    b.load(0, prog, tx_ring=(0, 16), rx_ring=(16, 16))
    b.host.start(1)
    b.host.tx_push(0, tx)
    frame_clks = (bits * max(2 * half, 3) + 20) * tick
    b.run(n_words * frame_clks + 400)
    got = b.drain_rx(0, n_words)
    assert not b.chip.wr_err
    return b, prog, dev, tx, peer, got


@pytest.mark.parametrize("lsb", [False, True], ids=["msb", "lsb"])
@pytest.mark.parametrize("bits", [8, 32])
@pytest.mark.parametrize("mode", [0, 1, 2, 3])
@pytest.mark.parametrize("rate", [D1("clk/4"), D1("clk/8"), "clk/6@2", "clk/8@2"])
def test_spi_modes_bits_order(mode, bits, lsb, rate):
    b, prog, dev, tx, peer, got = run_spi(mode, bits, lsb, rate)
    assert dev.partial == []
    assert dev.rx == tx            # what the target saw on MOSI
    assert got == peer             # what the controller shifted in from MISO


@pytest.mark.parametrize("rate", [D1("clk/16"), D1("1MHz"), "100kHz", "clk/16@2", "clk/32@2", "1MHz@2"])
@pytest.mark.parametrize("mode", [0, 3])
def test_spi_rates(mode, rate):
    b, prog, dev, tx, peer, got = run_spi(mode, 8, False, rate, n_words=4, seed=2)
    assert dev.rx == tx and got == peer


@needs_sigrok
@pytest.mark.parametrize("mode,bits,lsb,rate", [
    D1((0, 8, False, "clk/4")), D1((1, 8, True, "clk/4")), D1((2, 32, False, "clk/8")),
    D1((3, 32, True, "clk/4")), D1((0, 8, False, "1MHz")),
    (0, 8, False, "clk/6@2"), (1, 8, True, "clk/6@2"), (2, 32, False, "clk/8@2"),
    (3, 32, True, "clk/6@2"), (0, 8, False, "1MHz@2")])
def test_spi_sigrok(tmp_path, mode, bits, lsb, rate):
    b, prog, dev, tx, peer, got = run_spi(mode, bits, lsb, rate, n_words=5, seed=3)
    vcd = tmp_path / "spi.vcd"
    start = next(c for c, v in b.rec.changes["cs"] if v == 1) + 1   # CS idles high
    write_vcd(vcd, b.rec, ["sck", "mosi", "miso", "cs"], start=start)
    opt = (f"spi:clk=sck:mosi=mosi:miso=miso:cs=cs:cpol={mode >> 1}:cpha={mode & 1}"
           f":wordsize={bits}:bitorder={'lsb-first' if lsb else 'msb-first'}")
    mo = [int(t, 16) for _, t in sigrok(vcd, opt, "spi=mosi-data")]
    mi = [int(t, 16) for _, t in sigrok(vcd, opt, "spi=miso-data")]
    assert mo == tx and mi == peer
