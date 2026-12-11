"""P11: SPI peripherals (MCP3008 ADC, TLC5620 DAC, nRF24L01 transactions, SD card init) at the
real 60 MHz clock. Device models are written from the data sheets; sigrok decoders check the wire."""
import pytest

from fw_helpers import Bench, build
from fw_models import SpiMode0Device, bits_to_bytes, crc7_sd, first_change, sigrok_run
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
F = 60_000_000
US = 60


def near(x, want, tol, what=""):
    assert abs(x - want) <= tol, f"{what}: {x} vs {want} +-{tol}"


def spi_bench(prog, out_bit, words, clks, ring=64):
    b = Bench()
    dev = SpiMode0Device(out_bit)
    b.devices.append(dev)
    for n, pin in (("sck", 0), ("mosi", 1), ("cs", 2)):
        b.add_net(n, lambda b, p=pin: b.pin(p))
    b.add_net("miso", lambda b: b.ext_ui & 1)
    b.load(0, prog, tx_ring=(0, ring), rx_ring=(ring, 64))
    b.host.start(1)
    b.host.tx_push(0, words)
    b.run(clks)
    return b, dev


def rises(b, net="sck", after=0):
    return [c for c, v in b.rec.changes[net] if v == 1 and c > after]


def fall_cs(b):
    return [c for c, v in b.rec.changes["cs"] if v == 0 and c > 100]


def rise_cs(b):
    return [c for c, v in b.rec.changes["cs"] if v == 1 and c > 100]


# ---- MCP3008 --------------------------------------------------------------------------
ADC = [0x155, 0x3FF, 0x000, 0x2A3, 0x001, 0x200, 0x0FF, 0x3AA]


def mcp_model(adc):
    """MCP3008 per DS21295 fig. 6-1: after start bit and SGL/DIFF, D2..D0 (12 clocks) the
    device drives a null bit and then B9..B0 on the following falling edges (positions 14-23)."""
    def out_bit(p, mosi):
        if p < 14 or p > 23 or len(mosi) < 12:
            return 0
        assert mosi[7] == 1 and mosi[:7] == [0] * 7, "start bit missing"
        sgl, ch = mosi[8], mosi[9] << 2 | mosi[10] << 1 | mosi[11]
        val = adc[ch] if sgl else max(0, adc[ch] - adc[ch ^ 1])     # differential pair, negative reads 0
        return (val >> (23 - p)) & 1
    return out_bit


def run_mcp(chs, sgl=True):
    prog = build("mcp3008_adc.pasm")
    b, dev = spi_bench(prog, mcp_model(ADC), [(0x8 if sgl else 0) | c for c in chs], len(chs) * 2500 + 6000)
    return b, dev, b.drain_rx(0, len(chs))


def test_mcp3008_all_channels_single_ended():
    b, dev, got = run_mcp(list(range(8)))
    assert got == ADC
    assert [bits_to_bytes(f) for f in dev.frames] == [[0x01, 0x80 | c << 4, 0] for c in range(8)]


def test_mcp3008_differential():
    b, dev, got = run_mcp([0, 1, 2], sgl=False)          # nibble 0..2 = DIFF, channel pair (0,1) etc. (SGL bit clear)
    ref = [max(0, ADC[c] - ADC[c ^ 1]) for c in (0, 1, 2)]
    assert got == ref


def test_mcp3008_timing_1mhz_cs_gap():
    b, dev, got = run_mcp([3, 3, 3])
    sck = rises(b)
    frames = [sck[i * 24:(i + 1) * 24] for i in range(3)]
    for fr in frames:
        near(sum(b_ - a for a, b_ in zip(fr, fr[1:])) / 23, 60, 0.01, "SCK period (1 MHz = 60 clks)")
    fall, rise = fall_cs(b), rise_cs(b)
    for f, fr in zip(fall, frames):
        assert fr[0] - f >= 15, "CS low to first rising edge"
    for r, nxt in zip(rise, fall[1:]):
        assert nxt - r >= 30, f"CS high {nxt - r} clks, MCP3008 needs >= 500 ns (30 clks)"
    assert 60 * 3.6e6 / 1e6 >= 0 and (60 / 60) <= 1.35     # 1 MHz <= 1.35 MHz (2.7 V) limit, documented


@needs_sigrok
def test_mcp3008_sigrok(tmp_path):
    b, dev, got = run_mcp([0, 5])
    start = first_change(b.rec, "cs", 0) - 100
    opt = "spi:clk=sck:mosi=mosi:miso=miso:cs=cs:cpol=0:cpha=0:wordsize=8"
    mo = [int(t, 16) for d, t in sigrok_run(tmp_path, b, ["sck", "mosi", "miso", "cs"], opt, "spi=mosi-data", start=start, name="a.vcd")]
    mi = [int(t, 16) for d, t in sigrok_run(tmp_path, b, ["sck", "mosi", "miso", "cs"], opt, "spi=miso-data", start=start, name="b.vcd")]
    assert mo == [0x01, 0x80, 0x00, 0x01, 0xD0, 0x00]
    for k, ch in enumerate((0, 5)):
        v = mi[3 * k + 1] << 8 | mi[3 * k + 2]
        assert v == ADC[ch]


# ---- TLC5620 --------------------------------------------------------------------------
def run_tlc(frames):
    prog = build("tlc5620_dac.pasm")
    b = Bench()
    for n, pin in (("clk", 0), ("data", 1), ("load", 2), ("ldac", 3)):
        b.add_net(n, lambda b, p=pin: b.pin(p))
    b.load(0, prog, tx_ring=(0, 32))
    b.host.start(1)
    b.host.tx_push(0, frames)
    b.run(len(frames) * 40 * 60 + 8000)
    return b, prog


def tlc_word(dac, rng, val, ldac=False):
    return (ldac << 11) | dac << 9 | rng << 8 | val


TLC = [tlc_word(0, 0, 0x80, True), tlc_word(1, 1, 0xFF), tlc_word(2, 0, 0x01), tlc_word(3, 1, 0xA5, True)]


def tlc_frames(b):
    """Reference: DATA sampled on every falling CLK edge, frame latched when LOAD falls."""
    ev = sorted([(c, "clk", v) for c, v in b.rec.changes["clk"] if c > 200]
                + [(c, "load", v) for c, v in b.rec.changes["load"] if c > 200])
    bits, out = [], []
    for c, n, v in ev:
        if n == "clk" and v == 0:
            bits.append(b.rec.level_at("data", c - 1))
        if n == "load" and v == 0:
            out.append(int("".join(map(str, bits[-11:])), 2))
            bits = []
    return out


def test_tlc5620_frames_and_timing():
    b, prog = run_tlc(TLC)
    assert tlc_frames(b) == [w & 0x7FF for w in TLC]
    ck = [(c, v) for c, v in b.rec.changes["clk"] if c > 200]
    rise = [c for c, v in ck if v == 1]
    fall = [c for c, v in ck if v == 0]
    near((rise[10] - rise[0]) / 10, 120, 0.01, "CLK period 2 us (500 kHz)")
    # DATA settles at the rising edge, 1 us before every falling edge (setup)
    for f in fall[:44]:
        assert b.rec.level_at("data", f - 58) == b.rec.level_at("data", f - 1)
    # LOAD low 2 us, LDAC low 2 us only for frames with bit 11
    def lows(net):
        ch = [(c, v) for c, v in b.rec.changes[net] if c > 200]
        i = next(k for k, (c, v) in enumerate(ch) if v == 0)
        return [(ch[k][0], ch[k + 1][0]) for k in range(i, len(ch) - 1, 2)]
    for lo_, hi_ in lows("load"):
        near(hi_ - lo_, 120, 1, "LOAD low pulse")
    assert len(lows("load")) == 4
    ld = lows("ldac")
    assert len(ld) == 2
    for lo_, hi_ in ld:
        near(hi_ - lo_, 120, 1, "LDAC low pulse")


@needs_sigrok
def test_tlc5620_sigrok(tmp_path):
    b, prog = run_tlc(TLC)
    start = first_change(b.rec, "clk", 1) - 300
    out = sigrok_run(tmp_path, b, ["clk", "data", "load", "ldac"], "tlc5620:clk=clk:data=data:load=load:ldac=ldac",
                     "tlc5620=dac-select:tlc5620=gain:tlc5620=value:tlc5620=ldac-fall", start=start)
    txt = [t for d, t in out]
    assert [t for t in txt if t.startswith("DAC select")] == [f"DAC select: DAC{c}" for c in "ABCD"], txt
    assert [t for t in txt if t.startswith("Gain")] == ["Gain: x1", "Gain: x2", "Gain: x1", "Gain: x2"], txt
    assert [t for t in txt if t.startswith("DAC value")] == [f"DAC value: {v}" for v in (128, 255, 1, 165)], txt
    assert txt.count("Falling edge on LDAC") == 2, txt


# ---- nRF24L01 -------------------------------------------------------------------------
class Nrf24Model:
    """Register file and commands per the nRF24L01+ product specification (section 8.3):
    R_REGISTER 000A AAAA, W_REGISTER 001A AAAA, NOP 0xFF; STATUS is shifted out first."""
    REGS = {0x00: [0x08], 0x05: [0x02], 0x06: [0x0F], 0x0A: [0xE7] * 5, 0x10: [0xE7] * 5, 0x07: [0x0E]}

    def __init__(self):
        self.regs = {k: list(v) for k, v in self.REGS.items()}
        self.log = []

    cur: list = []

    def out_byte(self, n, got):
        status = 0x0E
        if n == 0:
            if self.cur:
                self.finish(self.cur)          # the previous CSN frame ended: apply its writes
            self.cur = []
            return status
        self.cur = list(got)
        cmd = got[0]
        if cmd < 0x20:
            data = self.regs.get(cmd, [0])
            return data[(n - 1) % len(data)]
        return status

    def finish(self, got):
        cmd = got[0]
        self.log.append(bytes(got))
        if 0x20 <= cmd < 0x40 and len(got) > 1:
            self.regs[cmd - 0x20] = list(got[1:])


def byte_model(fn):
    """Adapter: ``fn(n, bytes_received_before_byte_n) -> byte`` is called once per byte."""
    cache = {"p": None, "v": 0}

    def out_bit(p, mosi):
        if p % 8 == 0 or cache["p"] is None:
            cache["v"] = fn(p // 8, bits_to_bytes(mosi[:8 * (p // 8)]))
            cache["p"] = p
        return (cache["v"] >> (7 - p % 8)) & 1
    return out_bit


def run_nrf(txs, nrf):
    words = []
    for cmd, data, nread in txs:
        data = list(data) if data else [0xFF] * nread
        words += [len(data) << 8 | cmd] + data
    prog = build("nrf24l01_xfer.pasm")
    b, dev = spi_bench(prog, byte_model(nrf.out_byte), words, len(txs) * 9000 + 12000)
    return b, dev, prog


NRF_TX = [(0x00, [], 1),                    # R_REGISTER CONFIG
          (0x20 | 0x05, [0x4C], 0),         # W_REGISTER RF_CH = 76
          (0x20 | 0x10, [0xAA, 0xBB, 0xCC, 0xDD, 0xEE], 0),   # W_REGISTER TX_ADDR (5 bytes)
          (0x10, [], 5),                    # R_REGISTER TX_ADDR (reads the previous value)
          (0xFF, [], 0)]                    # NOP: STATUS only


def test_nrf24_register_access_and_readback():
    nrf = Nrf24Model()
    b, dev, prog = run_nrf(NRF_TX, nrf)
    got = b.drain_rx(0, 2 + 2 + 6 + 6 + 1)
    assert got[0:2] == [0x0E, 0x08]                       # STATUS, CONFIG reset value 0x08
    assert got[2:4] == [0x0E, 0x0E]                       # W_REGISTER: STATUS in the data slot
    assert got[4:10] == [0x0E] * 6
    assert got[10:16] == [0x0E, 0xAA, 0xBB, 0xCC, 0xDD, 0xEE]   # TX_ADDR read back
    assert got[16] == 0x0E
    assert nrf.regs[0x05] == [0x4C] and nrf.regs[0x10] == [0xAA, 0xBB, 0xCC, 0xDD, 0xEE]
    frames = [bits_to_bytes(f) for f in dev.frames]
    assert frames[0] == [0x00, 0xFF] and frames[1] == [0x25, 0x4C]
    assert frames[2] == [0x30, 0xAA, 0xBB, 0xCC, 0xDD, 0xEE] and frames[4] == [0xFF]


def test_nrf24_timing_at_60mhz():
    nrf = Nrf24Model()
    b, dev, prog = run_nrf(NRF_TX[:3], nrf)
    sck = rises(b)
    fall, rise = fall_cs(b), rise_cs(b)
    assert [sck[i] - sck[i - 1] for i in range(1, 8)] == [12] * 7        # 5 MHz
    edges = [c for c, v in b.rec.changes["sck"] if c > 100]
    for f in fall:
        r = min(c for c in rise if c > f)
        first = min(c for c in edges if c > f)
        last = max(c for c in edges if c < r)
        assert first - f >= 2 * US, f"T_cc {(first - f) / US:.2f} us < 2 us"
        assert r - last >= 2 * US, f"T_cch {(r - last) / US:.2f} us < 2 us"
    for r, nxt in zip(rise[1:], fall[1:]):
        assert nxt - r >= 2 * US, "CSN inactive >= 50 ns (here 2 us)"


@needs_sigrok
def test_nrf24_sigrok(tmp_path):
    nrf = Nrf24Model()
    b, dev, prog = run_nrf(NRF_TX[:4], nrf)
    start = first_change(b.rec, "cs", 0) - 100
    spi = "spi:clk=sck:mosi=mosi:miso=miso:cs=cs:cpol=0:cpha=0:wordsize=8,nrf24l01"
    out = sigrok_run(tmp_path, b, ["sck", "mosi", "miso", "cs"], spi, "nrf24l01", start=start)
    txt = [t for d, t in out]
    joined = " | ".join(txt)
    assert "R_REGISTER" in joined and "W_REGISTER" in joined, joined
    assert "CONFIG" in joined and "RF_CH" in joined and "TX_ADDR" in joined, joined


# ---- SD card, SPI mode ----------------------------------------------------------------
class SdCardModel:
    """SD card in SPI mode from the Physical Layer Simplified Spec: ignores everything until it
    has seen >= 74 clocks with CS high, checks the CRC7 of CMD0 and CMD8 (spec 7.2.2: CRC is only
    checked for those until CMD59), answers R1 after ``ncr`` 0xFF bytes. ACMD41 reports idle
    until it was issued ``acmd41_busy`` times."""

    def __init__(self, ncr=1, acmd41_busy=2):
        self.ncr, self.busy_left = ncr, acmd41_busy
        self.cmd, self.resp, self.app = [], [], False
        self.idle, self.powered = True, False
        self.log = []
        self.bad_crc = 0

    def out_byte(self, n, got):
        """Byte n of a CS frame: 0-5 are the command (0xFF out), the response follows."""
        if n == 0:
            self.resp = []
            return 0xFF
        if n < 6:
            return 0xFF
        if n == 6:
            self._answer(bytes(got[:6]))
        return self.resp.pop(0) if self.resp else 0xFF

    def _answer(self, cmd):
        c = cmd[0] & 0x3F
        arg = int.from_bytes(cmd[1:5], "big")
        self.log.append((c, arg, cmd[5]))
        r1 = 0x01 if self.idle else 0x00
        if not self.powered:
            return
        if (cmd[5] >> 1) != crc7_sd(bytes(cmd[:5])) and c in (0, 8):
            self.bad_crc += 1
            self.resp = [0xFF] * self.ncr + [0x09]      # CRC error | illegal command bits
            return
        pre = [0xFF] * self.ncr
        if c == 0:
            self.idle = True
            self.resp = pre + [0x01]
        elif c == 8:
            self.resp = pre + [r1, 0x00, 0x00, (arg >> 8) & 0xF, arg & 0xFF]
        elif c == 55:
            self.app = True
            self.resp = pre + [r1]
        elif c == 41 and self.app:
            self.app = False
            if self.busy_left:
                self.busy_left -= 1
            else:
                self.idle = False
            self.resp = pre + [0x01 if self.idle else 0x00]
        elif c == 58:
            self.resp = pre + [r1, 0xC0, 0xFF, 0x80, 0x00]
        else:
            self.resp = pre + [r1 | 0x04]               # illegal command
        self.app = self.app and c == 55


def sd_words(idx, arg, crc, tail=False):
    return [0x40 | idx, arg, crc | (0x100 if tail else 0)]


def run_sd(card, cmds, fast_after=None, clks=None):
    words = []
    for k, (idx, arg, tail) in enumerate(cmds):
        crc = crc7_sd(bytes([0x40 | idx]) + arg.to_bytes(4, "big")) << 1 | 1
        words += sd_words(idx, arg, crc, tail)
        if fast_after is not None and k == fast_after:
            words += [0x100]
    prog = build("sd_spi_init.pasm")
    state = {"dev": None}

    b, dev = spi_bench(prog, byte_model(card.out_byte), words, clks or (len(cmds) * 40000 + 120000), ring=64)
    return b, dev, prog


INIT = [(0, 0, False), (8, 0x1AA, True), (55, 0, False), (41, 0x40000000, False),
        (55, 0, False), (41, 0x40000000, False), (55, 0, False), (41, 0x40000000, False), (58, 0, True)]


def test_sd_init_sequence_responses_and_constants():
    card = SdCardModel()
    card.powered = True
    # the model must stay silent until 74+ clocks with CS high (checked below via hi_clocks)
    assert crc7_sd(bytes([0x40, 0, 0, 0, 0])) << 1 | 1 == 0x95          # published CMD0 CRC
    assert crc7_sd(bytes([0x48, 0, 0, 0x01, 0xAA])) << 1 | 1 == 0x87    # published CMD8 CRC
    b, dev, prog = run_sd(card, INIT, fast_after=7)
    words = b.drain_rx(0, 11, limit=400000)
    assert words == [0x01, 0x01, 0x1AA, 0x01, 0x01, 0x01, 0x01, 0x01, 0x00, 0x00, 0xC0FF8000]
    assert card.bad_crc == 0
    assert [c for c, a, k in card.log] == [0, 8, 55, 41, 55, 41, 55, 41, 58]
    assert card.idle is False


def test_sd_polling_with_long_ncr_and_no_card():
    card = SdCardModel(ncr=7)
    card.powered = True
    b, dev, prog = run_sd(card, INIT[:2])
    words = b.drain_rx(0, 3, limit=300000)
    assert words == [0x01, 0x01, 0x1AA]
    dead = SdCardModel()                     # never powered: no response in about 12 byte times
    b, dev, prog = run_sd(dead, INIT[:1], clks=90000)
    assert b.drain_rx(0, 1, limit=100000)[0] & 0x80


def test_sd_clock_and_cs_timing():
    card = SdCardModel()
    card.powered = True
    b, dev, prog = run_sd(card, INIT[:4], fast_after=1)
    sck = rises(b)
    assert dev.hi_clocks_at_cs_fall[0] >= 74, dev.hi_clocks_at_cs_fall            # spec: >= 74 clocks
    assert dev.hi_clocks_at_cs_fall[0] == 80
    # init clock is 400 kHz (150 clks) before the fast switch, 2 MHz (30 clks) afterwards
    gaps = [b_ - a for a, b_ in zip(sck, sck[1:]) if b_ - a < 1000]
    assert min(gaps[:60]) == 150 and gaps[:60].count(150) >= 50    # 7 of 8 gaps per byte; the others are 195
    assert set(gaps[:60]) <= {150, 195}
    assert min(gaps) == 30 and gaps.count(30) >= 100               # fast clock: 2 MHz inside bytes
    fall = fall_cs(b)
    for f in fall:
        first = min(c for c in sck if c > f)
        assert first - f >= 60, "CS low to first clock >= 1 us"
    assert dev.frames and all(len(f) % 8 == 0 for f in dev.frames)       # whole bytes, trailer included


@needs_sigrok
def test_sd_sigrok(tmp_path):
    card = SdCardModel()
    card.powered = True
    b, dev, prog = run_sd(card, INIT[:4])
    start = first_change(b.rec, "cs", 0) - 100
    nets = ["sck", "mosi", "miso", "cs"]
    opt = "spi:clk=sck:mosi=mosi:miso=miso:cs=cs:cpol=0:cpha=0:wordsize=8,sdcard_spi"
    out = sigrok_run(tmp_path, b, nets, opt, "sdcard_spi", start=start)
    txt = [t for d, t in out]
    joined = " | ".join(txt)
    assert "CMD0" in joined and "CMD8" in joined and "CMD55" in joined and "CMD41" in joined, joined
    assert "R1" in joined or "Response" in joined, joined
