"""SD native-mode command engine (``sd_native_cmd.pasm``) against a pin-level SD card model written from the
SD Physical Layer Simplified Specification, and against the sigrok ``sdcard_sd`` decoder.

Oracles:
* ``crccheck`` CRC-7 (third-party) checks every command CRC and every response CRC; the published CMD0, CMD8 and
  CMD55 frames (0x95, 0x87, 0x65) are checked as spec vectors.
* ``SdCard`` is a card model written from the spec. It drives responses on falling CLK edges and samples commands on
  rising edges. It records: a command with a bad CRC7, start bit or end bit (the card ignores it); fewer than 74 init
  clocks with CMD high; fewer than 8 clocks between the end of one response or command and the next start bit; an
  init-phase command (CMD0, CMD8, CMD55, ACMD41) clocked faster than 400 kHz; CMD driven by the host while the card
  drives it; CMD changed while CLK is high.
* sigrok ``sdcard_sd`` decodes the pin trace. It does not check CRC7, so the command and response CRCs come from
  ``crccheck``.

The host supplies the command CRC7 (as in ``sd_spi_init.pasm``). The test computes it, so a wrong CRC in the
firmware is not what this test checks; the card model checks the CRC on the wire.
"""
import pytest
from crccheck.crc import Crc7

from fw_helpers import Bench, build, fw_source
from polyglot.asm import assemble
from polyglot.trace import have_sigrok, sigrok, write_vcd

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
FW = "sd_native_cmd.pasm"
CID = int("A5" * 15, 16)                      # 120-bit CID value driven by the card model for CMD2
RCA = 0x1234


def crc7_bits(bits: list[int]) -> int:
    """CRC-7 (poly x^7 + x^3 + 1, init 0, MSB first) of a bit list whose length is a multiple of 8."""
    assert len(bits) % 8 == 0
    val = 0
    for i in range(0, len(bits), 8):
        val = val << 8 | int("".join(map(str, bits[i:i + 8])), 2)
    return Crc7.calc(val.to_bytes(len(bits) // 8, "big"))


def to_bits(v: int, n: int) -> list[int]:
    return [v >> (n - 1 - i) & 1 for i in range(n)]


def cmd_bits(idx: int, arg: int) -> list[int]:
    head = [0, 1] + to_bits(idx, 6) + to_bits(arg, 32)
    return head + to_bits(crc7_bits(head) << 1 | 1, 8)


def resp48(idx: int, status: int) -> list[int]:
    """R1/R3/R6/R7 frame: start 0, transmission bit 0, 6-bit field, 32-bit status, CRC7, end 1."""
    head = [0, 0] + to_bits(idx, 6) + to_bits(status, 32)
    return head + to_bits(crc7_bits(head) << 1 | 1, 8)


def host_words(idx: int, arg: int, nbits: int) -> list[int]:
    """Four TX words: 0x40 | index, argument, CRC7 << 1 | 1, response bits after the start bit."""
    f = cmd_bits(idx, arg)
    crc_byte = int("".join(map(str, f[40:48])), 2)
    return [0x40 | idx, arg, crc_byte, nbits]


FAST_WORDS = [0x0]


class SdCard:
    """Card model. ``ncr`` is the number of falling edges between the end of a command and the response start."""

    def __init__(self, ncr: int = 2):
        self.ncr = ncr
        self.errors: list[str] = []
        self.log: list = []
        self.clk = 0
        self.bus = 1
        self.drive = None
        self.host_prev = None
        self.t_rise = None
        self.periods: list[int] = []
        self.started = False
        self.init_clk = 0
        self.since_end = 0
        self.frame: list[int] | None = None
        self.resp = None
        self.resp_k = -1
        self.wait = 0
        self.app = False
        self.ocr_calls = 0
        self.ident = False
        self.cmds: list[tuple[int, int]] = []

    def __call__(self, b: Bench, cycle: int) -> None:
        clk = b.pin(0) if b.driven(0) else 0
        host_drv = b.driven(1)
        host = b.pin(1) if host_drv else None
        if host_drv and self.drive is not None:
            self.errors.append(f"CMD contention at {cycle}")
        if host is not None and self.host_prev is not None and host != self.host_prev and clk:
            self.errors.append(f"CMD changed while CLK high at {cycle}")
        self.host_prev = host
        bus = self.drive if self.drive is not None else (host if host is not None else 1)
        if clk and not self.clk:
            self.on_rise(cycle, bus)
        elif self.clk and not clk:
            self.on_fall()
        self.clk = clk
        self.bus = bus
        b.set_in(1, bus)

    def on_rise(self, cycle: int, bus: int) -> None:
        if self.t_rise is not None:
            self.periods.append(cycle - self.t_rise)
        self.t_rise = cycle
        if self.frame is not None:
            self.frame.append(bus)
            if len(self.frame) == 48:
                self.command(cycle, self.frame)
                self.frame = None
            return
        if self.resp is not None:
            return
        if not self.started and bus:
            self.init_clk += 1
        if bus == 0:                          # start bit of a command
            if not self.started:
                self.started = True
                if self.init_clk < 74:
                    self.errors.append(f"only {self.init_clk} init clocks with CMD high")
            elif self.since_end < 8:
                self.errors.append(f"only {self.since_end} clocks between frames")
            self.frame = [bus]
        self.since_end += 1

    def on_fall(self) -> None:
        if self.resp is None:
            return
        if self.resp_k < 0:
            if self.wait > 0:
                self.wait -= 1
                return
            self.resp_k = 0
        else:
            self.resp_k += 1
        if self.resp_k < len(self.resp):
            self.drive = self.resp[self.resp_k]
        else:
            self.drive, self.resp, self.since_end = None, None, 0

    def command(self, cycle: int, f: list[int]) -> None:
        idx = int("".join(map(str, f[2:8])), 2)
        arg = int("".join(map(str, f[8:40])), 2)
        crc = int("".join(map(str, f[40:47])), 2)
        self.cmds.append((idx, arg))
        if f[0] != 0 or f[1] != 1 or f[47] != 1 or crc != crc7_bits(f[:40]):
            self.errors.append(f"bad command frame CMD{idx} at {cycle}")
            self.since_end = 0
            return
        init_cmd = idx in (0, 8, 55, 41) and not self.ident
        if idx == 2:
            self.ident = True
        self.since_end = 0
        resp = None
        if idx == 0:
            self.app = False
        elif idx == 8 and arg & 0xFFF == 0x1AA:
            resp = resp48(8, 0x1AA)
        elif idx == 55:
            self.app = True
            resp = resp48(55, 0x120)
        elif idx == 41 and self.app:
            self.app = False
            self.ocr_calls += 1
            ocr = 0xC0FF8000 if self.ocr_calls >= 2 else 0x00FF8000
            resp = [0, 0] + [1] * 6 + to_bits(ocr, 32) + [1] * 7 + [1]    # R3: CRC7 field all ones
        elif idx == 2:
            resp = [0, 0] + [1] * 6 + to_bits(CID, 120) + [1] * 7 + [1]    # R2: CRC not checked here
        elif idx == 3:
            resp = resp48(3, RCA << 16)
        else:
            self.log.append(("no response", idx))
        if init_cmd and self.periods and self.periods[-1] < 150:
            self.errors.append(f"init-phase clock faster than 400 kHz at CMD{idx}")
        if resp is not None:
            self.resp, self.resp_k, self.wait = resp, -1, self.ncr


def run_card(words: list[int], nrx: int, source: str | None = None, ncr: int = 2, limit: int = 400_000):
    dev = SdCard(ncr=ncr)
    prog = build(FW) if source is None else assemble(source)
    b = Bench(n=1)
    b.devices.append(dev)
    b.add_net("clk", lambda b: b.pin(0))
    b.add_net("cmd", lambda b: dev.bus)
    b.load(0, prog, tx_ring=(0, 128), rx_ring=(128, 64))
    b.host.tx_push(0, words)
    b.host.start(1)
    rx = b.drain_rx(0, nrx, limit=limit) if nrx else []
    b.run(limit // 4)
    return b, rx, dev


def init_words():
    """CMD0, CMD8, CMD55 + ACMD41 (busy, then ready), fast clock, CMD2, CMD3."""
    w = host_words(0, 0, 0)
    w += host_words(8, 0x1AA, 47)
    w += host_words(55, 0, 47) + host_words(41, 0x40FF8000, 47)
    w += host_words(55, 0, 47) + host_words(41, 0x40FF8000, 47)
    w += FAST_WORDS
    w += host_words(2, 0, 135)
    w += host_words(3, 0, 47)
    return w


INIT_RX = 2 + 2 + 2 + 2 + 2 + 5 + 2       # words returned by init_words(), in order


def decode_r1(w: list[int]) -> tuple[int, int, bool]:
    """Two RX words = 47 bits after the start bit: transmission, index, status, CRC7, end.
    Returns (index field, status, CRC7 and end bit ok). The CRC7 is checked with crccheck."""
    v = w[0] << 15 | (w[1] & 0x7FFF)          # bit 46 = transmission bit, bit 0 = end bit
    head = v >> 8                             # the 39 bits after the start bit; with the start bit 0 in front it is 40 bits
    ok = crc7_bits(to_bits(head, 40)) == (v >> 1 & 0x7F) and v & 1 == 1 and v >> 46 & 1 == 0
    return v >> 40 & 0x3F, v >> 8 & 0xFFFFFFFF, ok


def decode_r2(w: list[int]) -> int:
    return (w[0] << 103 | w[1] << 71 | w[2] << 39 | w[3] << 7 | w[4]) & ((1 << 135) - 1)


def test_crc7_spec_vectors():
    """Published SD frames: CMD0 byte 0x95, CMD8 0x87, CMD55 0x65 (CRC7 << 1 | 1)."""
    assert host_words(0, 0, 0)[2] == 0x95
    assert host_words(8, 0x1AA, 47)[2] == 0x87
    assert host_words(55, 0, 47)[2] == 0x65


def test_init_and_identification_on_the_wire():
    b, rx, dev = run_card(init_words(), INIT_RX)
    assert not dev.errors, dev.errors
    assert not b.chip.wr_err
    assert [c[0] for c in dev.cmds] == [0, 8, 55, 41, 55, 41, 2, 3]
    assert rx[0:2] and decode_r1(rx[0:2])[0:2] == (8, 0x1AA)                 # R7 echo
    assert decode_r1(rx[2:4])[0:2] == (55, 0x120) and decode_r1(rx[2:4])[2]
    ocr1 = decode_r1(rx[4:6])
    ocr2 = decode_r1(rx[8:10])
    assert ocr1[0] == 0x3F and ocr1[1] == 0x00FF8000
    assert ocr2[0] == 0x3F and ocr2[1] == 0xC0FF8000
    r2 = decode_r2(rx[10:15])
    assert r2 >> 135 == 0 and (r2 >> 134) & 1 == 0 and (r2 >> 128) & 0x3F == 0x3F
    assert (r2 >> 8) & ((1 << 120) - 1) == CID        # CID bits 127..8, CRC7 bits 7..1, end bit 0
    r6 = decode_r1(rx[15:17])
    assert r6[0] == 3 and r6[1] >> 16 == RCA and r6[2]


def test_no_response_gives_timeout_marker():
    w = host_words(17, 0, 47)                         # CMD17 is not in the card model: no response
    b, rx, dev = run_card(w, 1, limit=200_000)
    assert rx == [0xFFFFFFFF]
    assert not dev.errors, dev.errors


@needs_sigrok
def test_sdcard_sd_decodes_the_pin_trace(tmp_path):
    b, rx, dev = run_card(init_words(), INIT_RX)
    vcd = tmp_path / "sd_native.vcd"
    write_vcd(vcd, b.rec, ["clk", "cmd"])
    out = sigrok(vcd, "sdcard_sd:cmd=cmd:clk=clk", "sdcard_sd=cmd")
    text = "\n".join(t for _, t in out)
    for name in ("CMD0", "CMD8", "CMD55", "ACMD41", "CMD2", "CMD3"):
        assert name in text, (name, text[:800])


# ---------------------------------------------------------------------------------------------- planted faults
FAULTS = {
    "CMD not released for the response": (
        "    set pindirs, 0 side 0           ; CMD released for the response\n", ""),
    "no 8 trailing clocks": ("    set y, 7 side 0\n", "    set y, 2 side 0\n"),
    "fewer init clocks": ("    set y, 9 side 0\n", "    set y, 5 side 0\n"),
    "init clock at fast speed": (".define TICK 15", ".define TICK 3"),
    "NCR timeout too short": ("    setr tmr, 640 side 0", "    setr tmr, 8 side 0"),
    "response bit count off by one": ("    sub y, 1 side 0", "    sub y, 2 side 0"),
    "CMD changes while CLK is high": ("    out pins, 1 side 0 [4]\n    nop side 1 [3]\n    jmp x-- \\@b side 1",
                                      "    out pins, 1 side 1 [4]\n    nop side 1 [3]\n    jmp x-- \\@b side 1"),
}
# Not planted: moving the response sample inside the low phase (before the rising edge) gives the same bit here,
# because the card model changes its bit only on falling edges. Only a sample after a card change would show it.


def scenario(src: str) -> bool:
    """True when the good sequence runs with no card errors and the expected decoded responses."""
    try:
        b, rx, dev = run_card(init_words(), INIT_RX, source=src, limit=400_000)
    except Exception:
        return False
    if dev.errors or len(rx) != INIT_RX:
        return False
    try:
        return decode_r1(rx[0:2])[0:2] == (8, 0x1AA) and decode_r1(rx[4:6])[1] == 0x00FF8000 and \
            decode_r1(rx[8:10])[1] == 0xC0FF8000 and decode_r2_ok(rx[10:15]) and decode_r1(rx[15:17])[1] >> 16 == RCA
    except Exception:
        return False


def decode_r2_ok(w: list[int]) -> bool:
    r2 = decode_r2(w)
    return (r2 >> 128) & 0x3F == 0x3F and (r2 >> 8) & ((1 << 120) - 1) == CID


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(fw_source(FW))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source(FW)
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    assert not scenario(bad), name
