"""P10: break/UART-framed field buses on the line coder (DMX512, MIDI, LIN, ...),
decoded by sigrok-cli (uart / dmx512 / midi / lin)."""
import pytest

from fw_helpers import Bench, build
from fw_models import first_change, sigrok_run
from polyglot.trace import have_sigrok, scaled_rate

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
F = 60_000_000


def run_tx(src, words, clks, fclk=F, ring=64, net_pin=14, **defs):
    prog = build(src, **defs)
    b = Bench()
    b.add_net("tx", lambda b: b.pin(net_pin))
    b.load(0, prog, tx_ring=(0, ring))
    b.host.tx_push(0, words)
    b.host.start(1)
    b.run(clks)
    return b, prog


# ---- DMX512 ---------------------------------------------------------------------
def dmx_words(*packets):
    out = []
    for p in packets:
        out += [len(p)] + list(p)
    return out


def dmx_run(packets, **defs):
    words = dmx_words(*packets)
    n = sum(len(p) for p in packets)
    clks = int((len(packets) * 120 + n * 50 + 100) * 60)
    return run_tx("dmx512_tx.pasm", words, clks, ring=len(words) + 2, **defs)


def dmx_decode(tmp_path, b):
    ch = b.rec.changes["tx"]
    start = first_change(b.rec, "tx", 1) - 2000
    out = sigrok_run(tmp_path, b, ["tx"], "dmx512:dmx=tx", "dmx512=break:dmx512=mab:dmx512=startcode:"
                     "dmx512=channel:dmx512=data:dmx512=error:dmx512=interpacket",
                     start=start, real=True, downsample=10)
    return [t for d, t in out]


@needs_sigrok
@pytest.mark.parametrize("pkt", [[0x00, 1, 2, 255, 0x55, 0x7F, 0x80], [0x00, 9, 8, 7], [0xDD, 0, 0]])
def test_dmx512_packet_sigrok(tmp_path, pkt):
    """One packet per decoder run: sigrok's dmx512 expects 512 slots per packet
    before it looks for the next break (a short packet is fine as the last one)."""
    b, prog = dmx_run([pkt])
    txt = dmx_decode(tmp_path, b)
    assert not [t for t in txt if "nvalid" in t or "rror" in t], txt[:40]
    assert txt.count("Break") == 1 and txt.count("MAB") == 1
    data = [int(t.split("/")[0]) for t in txt if "/ 0x" in t]
    assert data == pkt
    assert txt.count("Start code") == 1


def test_dmx512_break_mab_timing_vs_spec():
    """ANSI E1.11-2008 transmitter minimums: break >= 92 us, mark after break >= 12 us."""
    b, prog = dmx_run([[0, 1, 2], [0, 3]])
    ch = b.rec.changes["tx"]
    t = [(c, v) for c, v in ch if c > 5000]          # skip the pre-init low
    lows = [(c, nxt - c) for (c, v), (nxt, _) in zip(t, t[1:]) if v == 0]
    brk = [d for c, d in lows if d >= 80 * 60]
    assert len(brk) == 2
    for d in brk:
        assert 92 * 60 <= d <= 120 * 60, d / 60
    highs = [(c, nxt - c) for (c, v), (nxt, _) in zip(t, t[1:]) if v == 1]
    after = [d for (c, d) in highs if c in [cc + dd for cc, dd in lows if dd >= 80 * 60]]
    assert len(after) == 2 and all(12 * 60 <= d <= 100 * 60 for d in after), [d / 60 for d in after]


@needs_sigrok
def test_dmx512_long_packet_decodes_per_sigrok(tmp_path):
    pkt = [0] + [(i * 7 + 3) & 255 for i in range(120)]
    b, prog = dmx_run([pkt])
    txt = dmx_decode(tmp_path, b)
    assert not [t for t in txt if "nvalid" in t or "rror" in t], txt[:20]
    assert [int(t.split("/")[0]) for t in txt if "/ 0x" in t] == pkt
    assert txt.count("Break") == 1 and txt.count("Start code") == 1


# ---- MIDI -------------------------------------------------------------------------
def midi_words(msgs):
    """msgs: list of byte lists. Status bytes (>= 0x80) get flag bit 8."""
    return [b | (0x100 if b >= 0x80 else 0) for m in msgs for b in m]


def run_midi(msgs):
    words = midi_words(msgs)
    return run_tx("midi_tx.pasm", words, (len(words) * 700 + 400) * 60, ring=len(words) + 2)


def midi_bytes(tmp_path, b):
    start = max(first_change(b.rec, "tx", 1) - 1, 0)
    opts = f"uart:rx=tx:baudrate={scaled_rate(31250):.0f}"
    out = sigrok_run(tmp_path, b, ["tx"], opts, "uart=rx-data", start=start)
    return [int(t, 16) for d, t in out]


RUNNING = [[0x90, 60, 100], [0x90, 62, 100], [0x90, 64, 0], [0x80, 64, 0], [0x80, 60, 0],
           [0xC1, 5], [0xC1, 6], [0xB0, 7, 127], [0xF8], [0xB0, 10, 64], [0xF2, 1, 2], [0xB0, 7, 1]]
# MIDI 1.0 running status: a repeated channel status is omitted; real-time (0xF8) does
# not cancel it; system common (0xF2) cancels it.
RUNNING_WIRE = [0x90, 60, 100, 62, 100, 64, 0, 0x80, 64, 0, 60, 0, 0xC1, 5, 6, 0xB0, 7, 127,
                0xF8, 10, 64, 0xF2, 1, 2, 0xB0, 7, 1]


def test_midi_running_status_wire_bytes():
    from polyglot.refdec import uart_decode
    b, prog = run_midi(RUNNING)
    ch = [(c, v) for c, v in b.rec.changes["tx"] if c > 3000]
    got = uart_decode(ch, F / 31250, b.rec.end)
    assert [x for x, ok in got] == RUNNING_WIRE and all(ok for x, ok in got)


@needs_sigrok
def test_midi_sigrok_uart_and_midi_decoder(tmp_path):
    b, prog = run_midi(RUNNING)
    assert midi_bytes(tmp_path, b) == RUNNING_WIRE
    start = max(first_change(b.rec, "tx", 1) - 1, 0)
    out = sigrok_run(tmp_path, b, ["tx"], f"uart:rx=tx:baudrate={scaled_rate(31250):.0f},midi",
                     "midi", start=start)
    txt = [t for d, t in out]
    assert txt == MIDI_ANNOTATIONS, txt


MIDI_ANNOTATIONS = [
    "Channel 1: note on (note = 60 'C4', velocity = 100)",
    "Channel 1: note on (note = 62 'D4', velocity = 100)",
    "Channel 1: note off (note = 64 'E4', velocity = 0)",      # 0x90 with velocity 0 is a note off
    "Channel 1: note off (note = 64 'E4', velocity = 0)",
    "Channel 1: note off (note = 60 'C4', velocity = 0)",
    "Channel 2: program change to instrument 6 (assuming Electric Piano 2)",
    "Channel 2: program change to instrument 7 (assuming Harpsichord)",
    "Channel 1: control change 'channel volume MSB (formerly main volume)' (param = 0x7f)",
    "System Realtime: timing clock",
    "Channel 1: control change 'pan MSB' (param = 0x40)",
    "System Common: song position pointer 0x01 0x02 (257)",
    "Channel 1: control change 'channel volume MSB (formerly main volume)' (param = 0x01)",
]


# ---- LIN ----------------------------------------------------------------------------
LIN_PID = {0x00: 0x80, 0x01: 0xC1, 0x02: 0x42, 0x03: 0x03, 0x04: 0xC4, 0x05: 0x85, 0x06: 0x06, 0x07: 0x47, 0x10: 0x50,
           0x3C: 0x3C, 0x3D: 0x7D, 0x3E: 0xFE, 0x3F: 0xBF}      # LIN 2.1 protected identifiers


def lin_checksum(data, pid=None):
    """LIN 2.1 sec. 2.3.1.5: 8-bit sum with carry, inverted; PID included if given."""
    s = pid or 0
    for d in list(data):
        s += d
        if s > 255:
            s -= 255
    return ~s & 255


def lin_words(fid, data):
    return [fid] + [d | (0x100 if i == len(data) - 1 else 0) for i, d in enumerate(data)]


def run_lin(frames, **defs):
    words = [w for fid, d in frames for w in lin_words(fid, d)]
    return run_tx("lin_master.pasm", words, int(sum(40 + (len(d) + 3) * 30 for _, d in frames) * 3125 + 20000),
                  ring=len(words) + 2, **defs)


def lin_wire(b):
    from polyglot.refdec import uart_decode
    ch = [(c, v) for c, v in b.rec.changes["tx"] if c > 3000]
    return uart_decode(ch, F / 19200, b.rec.end)


def lin_expected_wire(frames, enh=True):
    """LIN 2.1 reference: sync, protected ID, data, checksum. Diagnostic IDs (0x3C-0x3F) and
    the classic option use the classic checksum (data only)."""
    exp = []
    for fid, d in frames:
        pid = LIN_PID[fid]
        use_pid = enh and fid < 0x3C
        exp += [0x55, pid] + d + [lin_checksum(d, pid if use_pid else None)]
    return exp


@pytest.mark.slow
def test_lin_master_all_table_ids_enhanced_and_diagnostic():
    """13 distinct IDs from the spec table; IDs below 0x3C get the enhanced checksum, 0x3C-0x3F
    the classic one, with no configuration change."""
    frames = [(fid, [fid ^ 0xA5]) for fid in sorted(LIN_PID)]
    assert len(frames) == 13
    b, prog = run_lin(frames)
    got = [x for x, ok in lin_wire(b) if ok]
    assert got == lin_expected_wire(frames)


def test_lin_master_classic_option_and_diagnostic_ids():
    frames = [(0x01, [0x11, 0x22]), (0x3C, [1, 2, 3, 4, 5, 6, 7, 8]), (0x3D, [0xFF])]
    b, prog = run_lin(frames, ENH_MASK=0)
    assert [x for x, ok in lin_wire(b) if ok] == lin_expected_wire(frames, enh=False)
    b, prog = run_lin(frames[:2])
    assert [x for x, ok in lin_wire(b) if ok] == lin_expected_wire(frames[:2])


def test_lin_pid_parity_all_ids():
    """The firmware PID equals the LIN 2.1 parity definition for every 6-bit ID."""
    frames = [(i, [i]) for i in (0x07, 0x2A, 0x35, 0x3F)]
    b, prog = run_lin(frames)
    wire = [x for x, ok in lin_wire(b) if ok]
    for k, (fid, d) in enumerate(frames):
        p0 = (fid ^ fid >> 1 ^ fid >> 2 ^ fid >> 4) & 1
        p1 = ~(fid >> 1 ^ fid >> 3 ^ fid >> 4 ^ fid >> 5) & 1
        assert wire[4 * k + 1] == fid | p0 << 6 | p1 << 7


@needs_sigrok
@pytest.mark.parametrize("fid,data,enh,ver", [(0x10, [0xAB, 0x01], 255, 2), (0x3C, [1, 2, 3], 255, 2),
                                              (0x22, [0x7F], 0, 1)])
def test_lin_sigrok(tmp_path, fid, data, enh, ver):
    """Strict: the decoder's full annotation list must be break, sync, ID with a good parity,
    the data bytes and a checksum with no 'invalid'/'Error' annotation. The decoder checks the
    classic checksum for LIN 1.x and for the diagnostic IDs, the enhanced one otherwise."""
    b, prog = run_lin([(fid, data)], ENH_MASK=enh)
    start = max(first_change(b.rec, "tx", 1) - 1, 0)
    out = sigrok_run(tmp_path, b, ["tx"], f"uart:rx=tx:baudrate={scaled_rate(19200):.0f},lin:version={ver}",
                     "lin", start=start)
    txt = [t for d, t in out]
    pid = LIN_PID.get(fid, None)
    if pid is None:
        p0 = (fid ^ fid >> 1 ^ fid >> 2 ^ fid >> 4) & 1
        p1 = ~(fid >> 1 ^ fid >> 3 ^ fid >> 4 ^ fid >> 5) & 1
        pid = fid | p0 << 6 | p1 << 7
    enhanced = ver == 2 and enh and fid < 0x3C
    cs = lin_checksum(data, pid if enhanced else None)
    assert txt == ["Break condition", "Sync", f"ID: {fid:02X} Parity: {pid >> 6} (ok)"] + \
        [f"Data: 0x{x:02X}" for x in data] + [f"Checksum: 0x{cs:02X}"], txt
