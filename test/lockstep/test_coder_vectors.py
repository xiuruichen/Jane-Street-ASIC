"""Directed coder vectors: absolute expected waveforms (not just model == RTL), the USB SYNC / bit-stuffing
vectors, a queued SE0-style force, Manchester and USB-style TX -> RX round trips, RX stuff error and overflow."""
import random

from coder_ref import LineRef
from proc import proc
from test_coder_lockstep import lockstep_ins

NRZ, NRZI, MANCH, MANCH_INV = 0, 1, 2, 3


def cfg(mode, inv=0, idle=0, sl=0, diff=0, en=1):
    return mode | inv << 4 | idle << 5 | sl << 6 | diff << 10 | en << 11


def push(bits):
    assert len(bits) <= 32
    return dict(push_en=1, push_n=len(bits), push_data=sum(b << i for i, b in enumerate(bits)))


def tx_wave(cfg_imm, bits, ticks, pre=()):
    """TX config + one push, then `ticks` TX slots: returns the (p, n) after each slot (and the post outputs)."""
    ins = [dict(tx_cfg_we=1, tx_cfg_imm=cfg_imm), *pre, push(bits)]
    ins += [dict(tx_tick=1)] * ticks
    posts = lockstep_ins(ins, 4)
    return [(o["p"], o["n"]) for o in posts[len(ins) - ticks:]], posts


def nrzi_stuff(bits, sl, start=1):
    """Independent USB-style encoder: stuff a 0 after sl ones, NRZI (0 = toggle). Returns levels."""
    out, lvl, ones = [], start, 0
    for b in bits:
        for x in ([b] + ([0] if (b and sl and ones + 1 == sl) else [])):
            if x:
                ones += 1
            else:
                ones, lvl = 0, lvl ^ 1
            out.append(lvl)
        if b and sl and ones == sl:
            ones = 0
    return out


def test_usb_sync_waveform():
    sync = [0, 0, 0, 0, 0, 0, 0, 1]  # SYNC 0x80, LSB first: K J K J K J K K
    wave, _ = tx_wave(cfg(NRZI, idle=1, diff=1), sync, 8)
    assert [p for p, _ in wave] == [0, 1, 0, 1, 0, 1, 0, 0]
    assert all(n == 1 - p for p, n in wave)


def test_usb_bit_stuffing_waveform():
    rnd = random.Random(5)
    bits = [1] * 7 + [0, 1, 1, 1, 1, 1, 1, 1, 0] + [rnd.randint(0, 1) for _ in range(6)]
    exp = nrzi_stuff(bits, 6)
    wave, _ = tx_wave(cfg(NRZI, idle=1, diff=1, sl=6), bits, len(exp))
    assert [p for p, _ in wave] == exp


def test_stuff_zero_is_inserted_after_six_ones():
    wave, posts = tx_wave(cfg(NRZ, idle=0, sl=6), [1] * 8, 9)
    assert [p for p, _ in wave] == [1] * 6 + [0, 1, 1] and posts[-1]["ltx_cnt"] == 0


def test_manchester_waveform_and_inverted():
    bits = [1, 0, 1, 1, 0]
    for mode, hi_first in ((MANCH, 0), (MANCH_INV, 1)):
        wave, _ = tx_wave(cfg(mode, idle=0), bits, 10)
        exp = []
        for b in bits:
            first = (1 - b) ^ hi_first
            exp += [first, 1 - first]
        assert [p for p, _ in wave] == exp


def test_se0_style_force_and_release():
    c = cfg(NRZI, idle=1, diff=1, sl=6)
    ins = [dict(tx_cfg_we=1, tx_cfg_imm=c), push([0, 1, 1, 0])] + [dict(tx_tick=1)] * 4
    ins += [dict(force_we=1, force_imm=0b0001, tx_tick=1)] + [dict(tx_tick=1)] * 2   # en, p=0, n=0
    ins += [dict(force_we=1, force_imm=0b0000, tx_tick=1)] + [dict(tx_tick=1)] * 2   # release
    posts = lockstep_ins(ins, 8)
    pn = [(o["p"], o["n"]) for o in posts]
    assert pn[6:9] == [(0, 0)] * 3                    # queued force starts after the data drained
    assert pn[9] == (1, 0) and pn[10] == (1, 0)      # idle J after release
    assert not posts[9]["force_active"]


def test_hiz_force_sets_oe_release():
    c = cfg(NRZ, idle=1)
    ins = [dict(tx_cfg_we=1, tx_cfg_imm=c), dict(force_we=1, force_imm=0b1001), dict(tx_tick=1),
           dict(tx_tick=1), dict(force_we=1, force_imm=0)]
    posts = lockstep_ins(ins, 2)
    assert posts[2]["force_active"] == 1 and posts[2]["oe_release"] == 1 and posts[4]["oe_release"] == 0


def loopback(tx_imm, rx_imm, bits, extra, seed=3):
    """Closed loop: the RTL TX outputs of clk t are the RX pins of clk t+1. Returns the RX buffer bits."""
    P = proc()
    ref = LineRef()
    ins = [dict(clear=1)] * 2
    P.run(ins, seed)
    for d in ins:
        ref.step(d)
    p = n = 0
    first = [dict(tx_cfg_we=1, tx_cfg_imm=tx_imm), dict(rx_cfg_we=1, rx_cfg_imm=rx_imm), push(bits)]
    stream = first + [dict()] * extra
    last = None
    for d in stream:
        d = dict(d, tx_tick=1, rx_tick=1, p_in=p, n_in=n)
        bit, exp = ref.step(d)
        (pre, post), = P.run([d], None)
        assert post["rx_cnt"] == exp["rx_cnt"] and post["p"] == exp["p"], (d, post, exp)
        p, n, last = post["p"], post["n"], post
    return [last["rx_buf"] >> i & 1 for i in range(last["rx_cnt"])]


def test_manchester_round_trip():
    rnd = random.Random(1)
    bits = [1] + [rnd.randint(0, 1) for _ in range(15)]  # first bit 1: first half differs from the idle level
    got = loopback(cfg(MANCH, idle=1), cfg(MANCH, idle=1), bits, 2 * len(bits) + 4)
    assert got[:len(bits)] == bits and set(got[len(bits):]) <= {1}  # idle J after the packet decodes as 1s


def test_usb_style_round_trip_with_stuffing():
    rnd = random.Random(2)
    sync = [0, 0, 0, 0, 0, 0, 0, 1]
    data = [1] * 7 + [rnd.randint(0, 1) for _ in range(10)] + [1] * 6
    bits = sync + data
    P = proc()
    got = loopback_two(cfg(NRZI, idle=1, diff=1, sl=6), bits)
    assert got[:len(bits)] == bits and set(got[len(bits):]) <= {1}  # idle J after the packet decodes as 1s


def loopback_two(c, bits):
    P = proc()
    ref = LineRef()
    P.run([dict(clear=1)] * 2, 6)
    for _ in range(2):
        ref.step(dict(clear=1))
    p, n = 1, 0
    pending = list(bits)
    last = None
    ticks = 0
    first = [dict(tx_cfg_we=1, tx_cfg_imm=c), dict(rx_cfg_we=1, rx_cfg_imm=c)]
    for t in range(200):
        d = dict(tx_tick=1, rx_tick=1, p_in=p, n_in=n)
        if t < len(first):
            d.update(first[t])
        elif pending and len(ref.lp.ltx) + min(len(pending), 8) <= 32:
            chunk, pending = pending[:8], pending[8:]
            d.update(push(chunk))
        bit, exp = ref.step(d)
        (pre, post), = P.run([d], None)
        assert post["rx_cnt"] == exp["rx_cnt"] and post["p"] == exp["p"] and post["n"] == exp["n"]
        p, n, last = post["p"], post["n"], post
        if not pending and exp["ltx_cnt"] == 0 and t > 60:
            break
    return [last["rx_buf"] >> i & 1 for i in range(last["rx_cnt"])]


def test_rx_stuff_error_and_flag_clear():
    c = cfg(NRZ, idle=0, sl=3)
    ins = [dict(rx_cfg_we=1, rx_cfg_imm=c)] + [dict(rx_tick=1, p_in=1, n_in=0)] * 6
    ins += [dict(flag_clr=0b010), dict(), dict(rx_tick=1, p_in=1, n_in=0)]
    posts = lockstep_ins(ins, 9)
    assert posts[6]["flag_stuff"] == 1            # 4th one with stuff_len 3 is a stuff violation
    assert posts[7]["flag_stuff"] == 0            # host W1C
    assert posts[-1]["flag_stuff"] == 1           # the coder's own sticky bit sets the flag again (model quirk)


def test_rx_overflow_sets_line_ovf():
    ins = [dict(rx_cfg_we=1, rx_cfg_imm=cfg(NRZ, idle=0))]
    ins += [dict(rx_tick=1, p_in=1 if i % 3 else 0, n_in=0) for i in range(45)]
    posts = lockstep_ins(ins, 12)
    assert posts[-1]["rx_cnt"] == 32 and posts[-1]["flag_ovf"] == 1


def test_tx_underrun_flag():
    ins = [dict(tx_cfg_we=1, tx_cfg_imm=cfg(NRZ, idle=0)), push([1, 0])] + [dict(tx_tick=1)] * 5
    posts = lockstep_ins(ins, 3)
    assert posts[-1]["line_unf"] == 1


def test_diff_rx_both_low_and_line_error():
    c = cfg(NRZ, idle=1, diff=1)
    ins = [dict(rx_cfg_we=1, rx_cfg_imm=c), dict(rx_tick=1, p_in=0, n_in=0), dict(rx_tick=1, p_in=1, n_in=1),
           dict(rx_tick=1, p_in=0, n_in=1)]
    posts = lockstep_ins(ins, 1)
    assert posts[1]["both_low"] == 1 and posts[2]["flag_lerr"] == 1 and posts[3]["both_low"] == 0
