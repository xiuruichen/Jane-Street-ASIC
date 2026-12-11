"""P10: Modbus RTU master (CRC-16/MODBUS on the CRC unit), crcmod + sigrok modbus."""
import dataclasses

import crcmod
import pytest

from fw_helpers import Bench, build
from fw_models import first_change, sigrok_run
from polyglot.crc import CrcConfig
from polyglot.refdec import uart_decode
from polyglot.trace import have_sigrok, scaled_rate

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
MODBUS_CRC = CrcConfig(16, 0x8005, 0xFFFF, True, True, 0x0000, 0x0000)
F = 60_000_000
crc16 = crcmod.predefined.mkCrcFun("modbus")


def run_modbus(frames, baud=9600):
    prog = build("modbus_rtu_master.pasm", BAUD=baud)
    prog = dataclasses.replace(prog, config=dataclasses.replace(prog.config, crc_a=MODBUS_CRC))
    words = [w for fr in frames for w in [len(fr)] + list(fr)]
    b = Bench()
    b.add_net("tx", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.tx_push(0, words)
    b.host.start(1)
    b.run(int(sum(len(fr) + 4 for fr in frames) * 14 * F / baud + 900_000 * 9600 / baud))
    return b, prog


def with_crc(fr):
    c = crc16(bytes(fr))
    return list(fr) + [c & 255, c >> 8]


FRAMES = [[0x01, 0x03, 0x00, 0x00, 0x00, 0x0A], [0x11, 0x06, 0x00, 0x01, 0x12, 0x34],
          [0x02, 0x10, 0x00, 0x08, 0x00, 0x02, 0x04, 0x00, 0x0A, 0x01, 0x02]]


@pytest.mark.parametrize("baud", [9600, 19200])
def test_modbus_frames_match_crcmod(baud):
    b, prog = run_modbus(FRAMES, baud)
    ch = [(c, v) for c, v in b.rec.changes["tx"] if c > 3000]
    got = [x for x, ok in uart_decode(ch, F / baud, b.rec.end) if ok]
    assert got == [x for fr in FRAMES for x in with_crc(fr)]


@needs_sigrok
@pytest.mark.parametrize("baud", [9600, 19200])
def test_modbus_sigrok(tmp_path, baud):
    b, prog = run_modbus(FRAMES[:2], baud)
    start = max(first_change(b.rec, "tx", 1) - 1, 0)
    out = sigrok_run(tmp_path, b, ["tx"],
                     f"uart:tx=tx:baudrate={scaled_rate(baud):.0f}:data_bits=8:parity=none:stop_bits=1.0,modbus:cschannel=TX:scchannel=RX",
                     "modbus", start=start)
    txt = [t for d, t in out]
    assert txt[:5] == ["Slave ID: 1", "Function 3: Read Holding Registers", "Start at address 0x0 / 30001",
                       "Read 10 units of data", "CRC correct"], txt
    assert "Slave ID: 17" in txt and txt.count("CRC correct") == 2, txt
    assert not [t for t in txt if "Unknown" in t or "rror" in t], txt


@pytest.mark.parametrize("baud", [9600, 19200])
def test_modbus_inter_frame_silence_is_3_5_chars(baud):
    b, prog = run_modbus(FRAMES[:2], baud)
    bt = F / baud
    ch = [(c, v) for c, v in b.rec.changes["tx"] if c > 3000]
    gaps = [c1 - c0 for (c0, v0), (c1, v1) in zip(ch, ch[1:]) if v0 == 1 and c1 - c0 > 20 * bt]
    assert gaps and all(g >= 3.5 * 11 * bt for g in gaps), [g / (11 * bt) for g in gaps]
