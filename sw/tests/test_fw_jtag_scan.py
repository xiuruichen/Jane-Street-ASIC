"""JTAG IDCODE chain scan. Oracles: sigrok ``jtag`` (TAP states and the DR TDO bitstring) and a chain model with a full
16-state TAP controller per device (``Chain``; self-written from IEEE 1149.1, labelled so)."""
import pytest

from fw_helpers import Bench, build, fw_source
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")

# next state for (state, tms)
NEXT = {
    "TLR": ("RTI", "TLR"), "RTI": ("RTI", "SDR"),
    "SDR": ("CDR", "SIR"), "CDR": ("SHDR", "E1DR"), "SHDR": ("SHDR", "E1DR"),
    "E1DR": ("PDR", "UDR"), "PDR": ("PDR", "E2DR"), "E2DR": ("SHDR", "UDR"), "UDR": ("RTI", "SDR"),
    "SIR": ("CIR", "TLR"), "CIR": ("SHIR", "E1IR"), "SHIR": ("SHIR", "E1IR"),
    "E1IR": ("PIR", "UIR"), "PIR": ("PIR", "E2IR"), "E2IR": ("SHIR", "UIR"), "UIR": ("RTI", "SDR"),
}


class Tap:
    def __init__(self, idcode):
        self.idcode = idcode          # None: no IDCODE register, the device is in BYPASS after reset
        self.state, self.dr, self.n, self.tdo = "PDR", 0, 1, 1      # a TAP left in Pause-DR by an earlier session
        self.ir_is_id = idcode is not None

    def rising(self, tms, tdi):
        if self.state == "SHDR":
            self.dr = (self.dr >> 1) | tdi << (self.n - 1)
        self.state = NEXT[self.state][tms]
        if self.state == "TLR":
            self.ir_is_id = self.idcode is not None
        if self.state == "CDR":
            self.n = 32 if self.ir_is_id else 1
            self.dr = self.idcode if self.ir_is_id else 0

    def falling(self):
        self.tdo = self.dr & 1 if self.state == "SHDR" else 1


class Chain:
    """Devices in series: TDI -> taps[0] -> taps[1] -> ... -> TDO. TMS/TCK are common."""

    def __init__(self, ids):
        self.taps = [Tap(i) for i in ids]
        self.tck = 0
        self.states = []

    def tdo(self):
        return self.taps[-1].tdo

    def __call__(self, b, cycle):
        tms, tdi, tck = b.pin(0), b.pin(1), b.pin(2)
        if tck and not self.tck:
            ins = [tdi] + [t.tdo for t in self.taps[:-1]]
            for t, i in zip(self.taps, ins):
                t.rising(tms, i)
            self.states.append(self.taps[0].state)
        elif not tck and self.tck:
            for t in self.taps:
                t.falling()
        self.tck = tck
        b.set_in(8, self.tdo())


def run(ids, source=None, div=None, scans=1):
    chain = Chain(ids)
    b = Bench()
    b.devices.append(chain)
    for n, p in (("tms", 0), ("tdi", 1), ("tck", 2)):
        b.add_net(n, lambda b, p=p: b.pin(p))
    b.add_net("tdo", lambda b: chain.tdo())
    prog = build("jtag_idcode_scan.pasm") if source is None else assemble(source)
    b.load(0, prog, tx_ring=(0, 4), rx_ring=(4, 64))
    b.host.start(1)
    for _ in range(scans):
        b.host.tx_push(0, [1])
    want = scans * (len(ids) + 1)
    got = b.drain_rx(0, want, limit=60_000)
    b.run(200)
    return b, chain, got


IDS = [0x4BA00477, 0x1BA01477, 0x06431041]


@pytest.mark.parametrize("ids", [[0x4BA00477], IDS, [0x20000FE1, 0x3BA00477, 0x06431041, 0x10E16041]])
def test_chain_idcodes_are_found_in_order(ids):
    b, chain, got = run(ids)
    assert got == ids[::-1] + [0xFFFFFFFF]            # nearest the controller's TDO first
    assert chain.taps[0].state == "TLR"


def test_bypass_device_is_reported_as_zero_and_the_chain_still_scans():
    b, chain, got = run([0x4BA00477, None, 0x06431041])
    assert got == [0x06431041, 0, 0x4BA00477, 0xFFFFFFFF]


def test_empty_chain_returns_the_terminator_only():
    b, chain, got = run([None])
    assert got == [0, 0xFFFFFFFF]


def test_two_scans_in_a_row():
    b, chain, got = run(IDS, scans=2)
    assert got == (IDS[::-1] + [0xFFFFFFFF]) * 2


def test_tck_idles_low_and_shifts_at_2_5_mhz_at_the_real_clock():
    b, chain, got = run(IDS[:1])
    ch = b.rec.changes["tck"]
    highs = [c2 - c1 for (c1, v1), (c2, v2) in zip(ch, ch[1:]) if v1 == 1]
    lows = [c2 - c1 for (c1, v1), (c2, v2) in zip(ch, ch[1:]) if v1 == 0]
    assert ch[-1][1] == 0
    from collections import Counter
    assert Counter(highs).most_common(1)[0][0] == 12 and Counter(lows[:-1]).most_common(1)[0][0] == 12, (Counter(highs), Counter(lows))   # 3 ticks of 4 clks


@needs_sigrok
def test_sigrok_jtag_sees_the_states_and_the_idcode_bitstring(tmp_path):
    from polyglot.trace import sigrok, write_vcd
    b, chain, got = run(IDS[:2])
    vcd = tmp_path / "j.vcd"
    write_vcd(vcd, b.rec, ["tdi", "tdo", "tck", "tms"], real=True, start=0)
    out = sigrok(vcd, "jtag:tdi=tdi:tdo=tdo:tck=tck:tms=tms",
                 "jtag=test-logic-reset:jtag=shift-dr:jtag=capture-dr", downsample=1)
    txt = [t for _, t in out]
    assert "SHIFT-DR" in txt and "CAPTURE-DR" in txt and "TEST-LOGIC-RESET" in txt, txt[:8]
    bit_out = sigrok(vcd, "jtag:tdi=tdi:tdo=tdo:tck=tck:tms=tms", "jtag=bit-tdo", downsample=1)
    bits = "".join(t for _, t in bit_out if t in ("0", "1"))
    want = "".join(f"{x:032b}"[::-1] for x in (IDS[1], IDS[0]))        # LSB first, the device nearest TDO first
    assert want in bits, (bits[:80], want)


# ---- planted faults ----------------------------------------------------------------------------
FAULTS = {
    "TDO sampled a bit late": ("    in pins, 1                      ; TDO as it is at the rising edge\n    set pins, 6 [1]                 ; TCK high: every register shifts",
                                    "    set pins, 6 [1]\n    set pins, 2\n    in pins, 1"),
    "one IDCODE bit short": ("set y, 30", "set y, 29"),
    "no end detection": ("jmp !x done", "jmp x-- done"),
    "four reset clocks only": ("set y, 4                        ; Test-Logic-Reset", "set y, 2                        ; Test-Logic-Reset"),
    "TDI left at 0 in the IDCODE loop": ("id_bit:\n    set pins, 2 [1]\n    in pins, 1\n    set pins, 6 [1]", "id_bit:\n    set pins, 0 [1]\n    in pins, 1\n    set pins, 4 [1]"),
}


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("jtag_idcode_scan.pasm")
    assert old in src, name
    ids = IDS
    b = None
    try:
        b, chain, got = run(ids, source=src.replace(old, new, 1))
    except Exception:
        return                                       # a firmware that wedges the model is also a detection
    assert got != ids[::-1] + [0xFFFFFFFF], name
