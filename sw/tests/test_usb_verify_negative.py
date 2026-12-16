"""Negative tests of the USB trace checker ``verify_protocol`` (test_usb_enum.py).

A checker that has never rejected anything proves nothing. Here one real enumeration trace is
replayed with a planted fault each (the packet list is edited, the checker is run on the edited
list) and the checker must raise ``AssertionError`` with the expected reason. Controls: the unedited
trace and a legal retransmission (data not ACKed, resent identically) must pass.

Fault table (index = position in the packet list of the nominal trace, see ``_find``):

| fault                        | edit                                                          | caught as           |
|------------------------------|---------------------------------------------------------------|---------------------|
| wrong DATA toggle (first)    | device DATA1 answer sent as DATA0                             | toggle              |
| wrong DATA toggle after NAK  | IN, NAK, IN, DATA with the toggle flipped                     | toggle              |
| answer to wrong address      | IN token addressed to 9, device still answers                 | answered address 9  |
| answer to address 0 late     | IN token to address 0 after SET_ADDRESS, device answers       | answered address 0  |
| answer after damaged data    | host SETUP DATA0 with a corrupted CRC16, device still ACKs    | no valid token      |
| answer after damaged token   | SETUP token with a corrupted CRC5, device still ACKs          | no valid token      |
| changed data on resend       | un-ACKed DATA resent with one payload byte changed (valid CRC)| retransmit differs  |
| changed toggle on resend     | un-ACKed DATA resent with the other DATA PID                  | retransmit differs  |
| missing SETUP ACK (NAK)      | device answers a SETUP with NAK                               | not answered        |
| missing SETUP ACK (silent)   | ACK after SETUP data removed (device silent)                  | not answered        |
| answer with no token         | IN token removed, device DATA remains                         | no valid token      |
| ACK in answer to IN          | device sends ACK where it should send data/NAK/STALL          | ACK never           |
"""
from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import pytest

from polyglot.usb_host import check_packet, data_pkt, token
from test_usb_enum import run_enum, verify_protocol

SHIFT = 5_000_000          # time offset of copied packets so that every packet start stays unique


@pytest.fixture(scope="module")
def seq():
    """[(kind, Packet)] of the nominal enumeration, kind is 'host' or 'dev'."""
    r = run_enum()
    w = r["w"]

    def is_dev(p):
        return not any(a - 6 <= p.t_start < b for a, b in w.host_windows)

    pk = [p for p in w.packets(0) if p.data]
    s = [("dev" if is_dev(p) else "host", p) for p in pk]
    assert not r["host"].injected
    return s


def stub(s):
    """A result dict for verify_protocol made from an edited packet list."""
    pk = [p for _, p in s]
    wins = [(p.t_start, p.t_j + 1) for k, p in s if k == "host"]
    w = SimpleNamespace(packets=lambda since: pk, host_windows=wins)
    return {"w": w, "host": SimpleNamespace(injected=set())}


def _find(s, kind, pid, start=0, nth=0, addr=None, nxt=None):
    """Index of the nth packet matching kind/pid (and token address, and the pid that follows)."""
    n = 0
    for i in range(start, len(s) - 1):
        k, p = s[i]
        if k != kind or p.pid != pid:
            continue
        if addr is not None and (int.from_bytes(p.data[1:], "little") & 0x7F) != addr:
            continue
        if nxt is not None and s[i + 1][1].pid not in ((nxt,) if isinstance(nxt, str) else nxt):
            continue
        if n == nth:
            return i
        n += 1
    raise LookupError((kind, pid, start, nth, addr, nxt))


def repl(s, i, data):
    k, p = s[i]
    out = list(s)
    new = dataclasses.replace(p, data=data)
    assert new.data != p.data
    out[i] = (k, new)
    return out


def shifted(items):
    return [(k, dataclasses.replace(p, t_start=p.t_start + SHIFT, t_se0=p.t_se0 + SHIFT,
                                    t_j=p.t_j + SHIFT)) for k, p in items]


def drop(s, i):
    return s[:i] + s[i + 1:]


# ---- the planted faults: each returns the edited list ----------------------------------------
def f_toggle(s):
    i = _find(s, "dev", "DATA1", nth=2)
    return repl(s, i, data_pkt("DATA0", s[i][1].data[1:-2]))


def f_toggle_after_nak(s):
    i = _find(s, "dev", "NAK", nth=3)                    # IN, NAK, IN, DATAx ...
    j = i + 2
    assert s[j][1].pid in ("DATA0", "DATA1")
    other = "DATA1" if s[j][1].pid == "DATA0" else "DATA0"
    return repl(s, j, data_pkt(other, s[j][1].data[1:-2]))


def f_wrong_address(s, nxt=("DATA0", "DATA1")):
    i = _find(s, "host", "IN", addr=5, nth=3, nxt=("DATA0", "DATA1"))
    ep = (int.from_bytes(s[i][1].data[1:], "little") >> 7) & 0xF
    return repl(s, i, token("IN", 9, ep))


def f_address0_late(s):
    i = _find(s, "host", "IN", addr=5, nth=3, nxt=("DATA0", "DATA1"))
    ep = (int.from_bytes(s[i][1].data[1:], "little") >> 7) & 0xF
    return repl(s, i, token("IN", 0, ep))


def f_damaged_data(s):
    # the host DATA0 of a SETUP at address 5 that the device ACKs
    for j in range(len(s) - 1):
        if s[j][0] == "host" and s[j][1].pid == "DATA0" and s[j + 1][1].pid == "ACK" and j > 200:
            i = j
            break
    d = bytearray(s[i][1].data)
    d[-1] ^= 0xFF
    out = repl(s, i, bytes(d))
    assert check_packet(out[i][1]) == ["CRC16"]
    return out


def f_damaged_token(s):
    i = _find(s, "host", "SETUP", addr=5, nth=1)
    d = bytearray(s[i][1].data)
    d[2] ^= 0x08                                          # flips a CRC5 bit
    out = repl(s, i, bytes(d))
    assert check_packet(out[i][1]) == ["CRC5"]
    return out


def _resend_scenario(s, change=None):
    """IN, DATA, [ACK lost], IN, DATA (resend, possibly edited), ACK."""
    i = _find(s, "dev", "DATA1", nth=20)
    assert [s[i - 1][1].pid, s[i + 1][1].pid] == ["IN", "ACK"]
    tok, dat = s[i - 1], s[i]
    again = shifted([tok, dat])
    if change:
        again[1] = (again[1][0], dataclasses.replace(again[1][1], data=change(dat[1])))
        assert again[1][1].data != dat[1].data
    return s[:i + 1] + again + s[i + 1:]


def f_resend_data(s):
    def chg(p):
        pl = bytearray(p.data[1:-2])
        pl[0] ^= 0x01
        return data_pkt(p.pid, bytes(pl))
    return _resend_scenario(s, chg)


def f_resend_pid(s):
    def chg(p):
        return data_pkt("DATA0" if p.pid == "DATA1" else "DATA1", p.data[1:-2])
    return _resend_scenario(s, chg)


def f_setup_nak(s):
    i = _find(s, "host", "SETUP", addr=5, nth=2)
    j = i + 2
    assert s[j][1].pid == "ACK"
    return repl(s, j, bytes([0x5A]))                     # NAK


def f_setup_silent(s):
    i = _find(s, "host", "SETUP", addr=5, nth=2)
    j = i + 2
    assert s[j][1].pid == "ACK" and s[j + 1][1].pid == "IN"
    return drop(s, j)


def f_no_token(s):
    i = _find(s, "dev", "DATA1", nth=5)
    assert s[i - 1][1].pid == "IN"
    return drop(s, i - 1)


def f_ack_for_in(s):
    i = _find(s, "dev", "DATA1", nth=5)
    return repl(s, i, bytes([0xD2]))                     # ACK


FAULTS = [
    ("toggle", f_toggle, "toggle"),
    ("toggle_after_nak", f_toggle_after_nak, "toggle"),
    ("wrong_address", f_wrong_address, "answered address 9"),
    ("address0_after_set_address", f_address0_late, "answered address 0"),
    ("damaged_data", f_damaged_data, "no valid token"),
    ("damaged_token", f_damaged_token, "no valid token"),
    ("resend_changed_data", f_resend_data, "retransmit differs"),
    ("resend_changed_pid", f_resend_pid, "retransmit differs"),
    ("setup_answered_nak", f_setup_nak, "SETUP data at .* not answered"),
    ("setup_ack_missing", f_setup_silent, "SETUP data at .* not answered"),
    ("answer_without_token", f_no_token, "no valid token"),
    ("ack_for_in", f_ack_for_in, r"\(.ACK."),
]


def test_control_unedited_trace_passes(seq):
    r = stub(seq)
    verify_protocol(r)
    assert r["proto"]["retx"] == 0 and r["proto"]["dev_data"] > 20


def test_control_legal_retransmission_passes(seq):
    """The edit machinery itself is sound: an identical resend after a lost ACK is accepted."""
    r = stub(_resend_scenario(seq))
    verify_protocol(r)
    assert r["proto"]["retx"] == 1


def test_rebuilt_packets_equal_originals(seq):
    """data_pkt/token reproduce the captured bytes, so a rebuilt packet differs only by the edit."""
    for k, p in seq:
        if p.pid in ("DATA0", "DATA1"):
            assert data_pkt(p.pid, p.data[1:-2]) == p.data
        elif p.pid in ("IN", "OUT", "SETUP"):
            v = int.from_bytes(p.data[1:], "little")
            assert token(p.pid, v & 0x7F, (v >> 7) & 0xF) == p.data


@pytest.mark.parametrize("name,fault,reason", FAULTS, ids=[f[0] for f in FAULTS])
def test_planted_fault_is_caught(seq, name, fault, reason):
    edited = fault(seq)
    assert edited != seq
    with pytest.raises(AssertionError, match=reason):
        verify_protocol(stub(edited))


def test_planted_fault_nak_to_wrong_address(seq):
    """A NAK/STALL answer is also bound to the addressed device."""
    i = _find(seq, "host", "IN", addr=5, nth=2, nxt=("NAK", "STALL"))
    ep = (int.from_bytes(seq[i][1].data[1:], "little") >> 7) & 0xF
    with pytest.raises(AssertionError, match=r"9 == 5"):
        verify_protocol(stub(repl(seq, i, token("IN", 9, ep))))
