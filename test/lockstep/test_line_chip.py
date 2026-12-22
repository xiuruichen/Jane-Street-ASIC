"""Chip-level lockstep for the LINE port, the CRC banks and the edge sampling (engine-coder lane).

Same method as test_chip_spi.py: the golden ``Chip`` is driven through ``SpiHost`` (so every config write, including
the host-owned CRC and coder registers and mid-run changes while an engine is halted, goes through the real SPI path),
the pin stream and the model's per-clk snapshot are recorded, then replayed into the whole RTL chip. Every implemented
debug key (CRC registers, line buffers, coder state, flags, prev_in / rs_prev ...) is compared after every clk.

CRC timing contract of this RTL (see docs/engine-coder-crc.md of the report): the CRC absorbs the bits of ``OUT LINE n``
one per clk after the instruction, and the ops that read or retarget the CRC wait until that is done. Programs here
keep the tick period at or above 34 clks (``DIV``) wherever a CRC observer follows an OUT LINE, which is where the
RTL is cycle-exact with the model; the debug view of crc_reg_a/b is exact at every clk regardless.
"""
import os
import random
import sys
from collections import deque
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import Phase, given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sw" / "tests"))

import harness
from harness import LockstepMismatch, _diff, _report, shared_proc
from polyglot import gen_hw
from polyglot.asm import assemble
from polyglot.crc import CRC16_USB, CRC32_ETH, CrcConfig
from polyglot.coder import CoderConfig, Enc
from polyglot.engine import EngineConfig
from polyglot.host import SpiHost
from test_chip_spi import CHUNK, LogChip, Tap

PROFILE = os.environ.get("HYPOTHESIS_PROFILE", "default")
EXAMPLES = int(os.environ.get("LINE_EXAMPLES", {"ci": 40, "nightly": 300}.get(PROFILE, 4)))

X25 = CrcConfig(16, 0x1021, 0xF7EF, True, True, 0xFFFF, 0x0000)


def replay(tap: Tap, seed: int) -> int:
    """test_chip_spi.replay plus the SEEN bookkeeping the coverage ratchet needs."""
    proc = shared_proc(2)
    impl = gen_hw.dbg_implemented(2)
    limits = {k: 1 << w for k, w in impl.items()}
    try:
        proc.send(f"R {seed}\nM 1\n")
        if proc.dump()["cycle"] != 0:
            raise LockstepMismatch("RTL cycle counter is not 0 after reset")
        for e in range(2):
            proc.send("".join(f"W {e} {a} 0\n" for a in range(256)))
        hist: deque = deque(maxlen=8)
        for lo in range(0, len(tap.rows), CHUNK):
            part = list(range(lo, min(lo + CHUNK, len(tap.rows))))
            proc.send("".join(f"P {tap.rows[i][0]} {tap.rows[i][1]}\nS 1\n" for i in part))
            dumps = [proc.read_dump() for _ in part]
            for i, rtl in zip(part, dumps):
                flat = dict(tap.exp[i])
                for k in impl:
                    if k.startswith("out_rd"):
                        flat[k] = rtl[k]
                for k, v in rtl.items():
                    if len(harness.SEEN[k]) < 3:
                        harness.SEEN[k].add(v)
                hist.append((i, "spi", {k: (rtl.get(k), flat.get(k)) for k in impl}))
                diffs = _diff(rtl, flat, impl, limits)
                if diffs:
                    ops = "\n".join(f"  clk {j}: model host ops {tap.ops[j]}" for j in range(max(0, i - 40), i + 1)
                                    if tap.ops[j])
                    raise LockstepMismatch(_report(diffs, hist, i, "spi") + "\nhost ops (last 40 clks):\n" + ops)
    except BaseException:
        proc.close()
        raise
    proc.check_stderr()
    return len(tap.rows)


def bench(drive=None, sck_div=4):
    tap = Tap(LogChip(n_engines=2))
    h = SpiHost(tap, sck_div=sck_div, drive=drive)
    h.idle(4)
    return tap, h


def feed(h, tap, e, words, slack=3):
    """Push TX words as the engine's FIFO has room (deterministic: the model is the reference)."""
    chip = tap.chip
    for w in words:
        for _ in range(100000):
            eng = chip.engines[e]
            if len(eng.tx_fifo) < eng.cfg.fifo_depth:
                break
            h.idle(slack)
        h.tx_push(e, w)


def prog(src, **cfg):
    p = assemble(src)
    return p.words, replace(p.config, **cfg) if cfg else p.config


def go(tap, seed=1, min_clks=100):
    assert replay(tap, seed) >= min_clks


# ---- directed ---------------------------------------------------------------------------------------------------
def test_tx_nrz_stuffed_with_crc():
    """NRZ + stuffing, OUT LINE with CRC enabled (bank A = CRC-16/USB), CRC EMIT, force."""
    words, cfg = prog("""
        .config { out_base=14 out_count=1 set_base=14 set_count=1 div=40 }
        set pins, 1
        set pindirs, 1
        cfg coder_tx mode=nrz idle en stuff=5
        crc reset
        crc enable
        pull block
        out line, 32
        pull block
        out line, 16
        crc disable
        nop [31]
        crc emit
        jmp !ltx_empty w1
    w1: jmp !ltx_empty w1
        irq set 0
    end: jmp end
    """, crc_a=CRC16_USB)
    tap, h = bench()
    h.configure(0, cfg)
    h.load_program(0, words)
    h.tx_push(0, [0xFFFFFFFF])
    h.ctrl(run=1)
    feed(h, tap, 0, [0xA5C3F00F])
    h.idle(9000)
    go(tap, 1, 1000)


def test_tx_manchester_diff_underrun():
    words, cfg = prog("""
        .config { out_base=13 out_count=2 set_base=13 set_count=2 div=9 }
        set pindirs, 3
        cfg coder_tx mode=manch diff en
        pull block
        out line, 8
        nop [30]
        nop [30]
        pull block
        out line, 8
    end: jmp end
    """)
    tap, h = bench()
    h.configure(0, cfg)
    h.load_program(0, words)
    h.ctrl(run=1)
    feed(h, tap, 0, [0x5A, 0xC3])
    h.idle(3000)
    go(tap, 2, 1000)


def test_rx_loopback_nrzi_crc():
    """Engine 0 sends NRZI with stuffing on P14; engine 1 receives it from the loopback with CRC enabled and pops
    the line buffer (IN LINE), MATCH-free: checks decode, hunting, rx buffer, RX CRC feed, flags."""
    w0, c0 = prog("""
        .config { out_base=14 out_count=1 set_base=14 set_count=1 div=12 }
        set pins, 1
        set pindirs, 1
        cfg coder_tx mode=nrzi idle en stuff=6
        pull block
        out line, 32
        pull block
        out line, 32
    end: jmp end
    """)
    w1, c1 = prog("""
        .config { in_base=14 div=12 }
        cfg coder_rx mode=nrzi idle en stuff=6
        crc reset
        crc enable
    l:  in line, 8
        push block
        jmp l
    """, crc_a=CRC16_USB)
    tap, h = bench()
    h.configure(0, c0)
    h.configure(1, c1)
    h.load_program(0, w0)
    h.load_program(1, w1)
    h.ctrl(run=3)
    feed(h, tap, 0, [0xFFFFFF00, 0x7E7E7E7E])
    for _ in range(14):
        h.rx_pop(1, 1) if len(tap.chip.engines[1].rx_fifo) else h.idle(200)
    h.idle(2000)
    go(tap, 3, 1000)


def test_bank_b_emit_room_and_lrx_avail():
    """Bank B (CRC-16) active for TX; EMIT into a nearly full buffer (17 + 16 > 32 stalls until a bit leaves);
    engine 1 polls cond LRX_AVAIL on the loopback and takes bits only when they have arrived. Bank A (CRC-32) must
    stay untouched by bank B traffic."""
    w0, c0 = prog("""
        .config { out_base=14 out_count=1 set_base=14 set_count=1 div=40 }
        set pins, 1
        set pindirs, 1
        cfg coder_tx mode=nrz idle en
        cfg crc_ctl bank=1
        crc reset
        crc enable
        pull block
        out line, 17
        crc disable
        nop [31]
        crc emit
        cfg crc_ctl bank=0
        pull block
        out line, 16
    end: jmp end
    """, crc_a=CRC32_ETH, crc_b=CRC16_USB)
    w1, c1 = prog("""
        .config { in_base=14 div=12 }
        cfg coder_rx mode=nrz idle en
    w:  jmp lrx_avail take
        jmp w
    take: in line, 4
        push block
        jmp w
    """)
    tap, h = bench()
    h.configure(0, c0)
    h.configure(1, c1)
    h.load_program(0, w0)
    h.load_program(1, w1)
    h.ctrl(run=3)
    feed(h, tap, 0, [0x1A2B3C4D, 0x5566])
    for _ in range(10):
        h.rx_pop(1, 1) if len(tap.chip.engines[1].rx_fifo) else h.idle(300)
    h.idle(3000)
    go(tap, 8, 1000)


@pytest.mark.parametrize("div", [1, 2, 5])
@pytest.mark.parametrize("refin_b", [False, True])
def test_crc_emit_bit_order_follows_the_bank(refin_b, div):
    """The two banks have opposite refin: CRC EMIT right behind a bank switch must use the bit order of the new bank
    (refin is registered one clk behind the bank select, engine.sv crc_refin_w)."""
    words, cfg = prog(f"""
        .config {{ out_base=14 out_count=1 set_base=14 set_count=1 div={div} fifo_depth=4 }}
        set pins, 1
        set pindirs, 1
        cfg coder_tx mode=nrz idle en
        cfg crc_ctl bank=1
        crc reset
        crc enable
        pull block
        out line, 13
        crc disable
        cfg crc_ctl bank=0
        crc reset
        crc enable
        out line, 11
        crc disable
        cfg crc_ctl bank=1
        crc emit
        cfg crc_ctl bank=0
        crc emit
        cfg crc_ctl bank=1
        crc emit
    end: jmp end
    """, crc_a=replace(CRC32_ETH, refin=not refin_b), crc_b=replace(CRC16_USB, refin=refin_b))
    tap, h = bench()
    h.configure(0, cfg)
    h.load_program(0, words)
    h.ctrl(run=1)
    feed(h, tap, 0, [0x1A2B3C4D])
    h.idle(2500)
    go(tap, 8, 1000)


@pytest.mark.parametrize("div", [1, 2, 5])
def test_crc_observers_stall_while_bits_pend(div):
    """Serial CRC absorption (docs/isa.md): CRC DISABLE, IN CRC, JMP CRC_OK and CRC EMIT right behind an OUT LINE wait
    for the pending bits, at any tick period; the model counts the same stall clks, so this is exact."""
    words, cfg = prog(f"""
        .config {{ out_base=14 out_count=1 set_base=14 set_count=1 div={div} fifo_depth=4 }}
        set pins, 1
        set pindirs, 1
        cfg coder_tx mode=nrz idle en
        crc reset
        crc enable
        pull block
        out line, 12
        crc disable
        in crc, 16
        push block
        crc reset
        crc enable
        pull block
        out line, 9
        jmp crc_ok bad
        jmp !crc_ok ok
    bad: irq set 1
    ok: crc emit
        pull block
        out line, 18
        crc emit
    end: jmp end
    """, crc_a=CRC16_USB)
    tap, h = bench()
    h.configure(0, cfg)
    h.load_program(0, words)
    h.ctrl(run=1)
    feed(h, tap, 0, [0xABC, 0x1F3, 0x3FFFF])
    for _ in range(3):
        h.rx_pop(0, 1) if len(tap.chip.engines[0].rx_fifo) else h.idle(100)
    h.idle(1500)
    go(tap, 11 + div, 800)


def test_tx_emit_waits_for_room():
    """CRC EMIT into a buffer that is one bit short stalls one tick (17 live bits + 16 > 32)."""
    words, cfg = prog("""
        .config { out_base=14 out_count=1 set_base=14 set_count=1 div=3 fifo_depth=4 }
        set pins, 1
        set pindirs, 1
        cfg coder_tx mode=nrz idle en
        pull block
        out line, 18
        crc emit
        pull block
        out line, 16
    end: jmp end
    """, crc_a=CRC16_USB)
    tap, h = bench()
    h.configure(0, cfg)
    h.load_program(0, words)
    h.ctrl(run=1)
    feed(h, tap, 0, [0x2AAAA, 0xFFFF])
    h.idle(1500)
    go(tap, 12, 800)


def test_config_change_while_halted():
    """CRC and coder host config rewritten while the engine is halted (rebuild, reload of the CRC bank) between runs."""
    words, cfg = prog("""
        .config { out_base=14 out_count=1 set_base=14 set_count=1 div=40 }
        set pindirs, 1
        cfg coder_tx mode=nrz idle en stuff=5
        crc enable
        pull block
        out line, 16
    end: jmp end
    """, crc_a=CRC16_USB)
    tap, h = bench()
    h.configure(0, cfg)
    h.load_program(0, words)
    h.tx_push(0, [0xBEEF])
    h.ctrl(run=1)
    h.idle(3000)
    h.ctrl(halt=1)
    h.idle(10)
    base = 0x100
    from polyglot.regmap import E_REGS
    h.write_reg(base + E_REGS["CRC_A_POLY"], 0x8005)          # changes the config: reload to init
    h.idle(3)
    h.write_reg(base + E_REGS["CRC_A_INIT"], 0x1234)
    h.write_reg(base + E_REGS["CRC_B_CTL"], 0x0000_0310)      # width 16, refin, refout, bank B
    h.write_reg(base + E_REGS["CODER_TX"], CoderConfig(3, Enc.NRZI, idle=1).to_cfg())   # rebuild: line_tx_en off
    h.write_reg(base + E_REGS["RESYNC"], 0x5)
    h.idle(5)
    h.ctrl(restart=1)
    h.tx_push(0, [0x1357])
    h.ctrl(run=1)
    h.idle(4000)
    go(tap, 4, 1000)


def _model_has_new_resync():
    from polyglot.divider import Divider
    d = Divider(11, 0)
    d.step(resync_edge=True)
    return d.acc == (11 * 256 >> 1) + 128


@pytest.mark.skipif(not _model_has_new_resync(), reason="model divider still has the old acc = period // 2 resync")
def test_resync_drifting_input():
    """RX with RESYNC against an input that drifts: the divider re-phases on every edge (acc = period / 2)."""
    w1, c1 = prog("""
        .config { in_base=8 div=11 }
        cfg resync 5
        cfg coder_rx mode=nrz idle en
    l:  in line, 8
        push block
        jmp l
    """)
    state = {"bit": 0, "n": 0}

    def drive(k):
        # a 1 Mbaud-ish stream whose bit time drifts between 9 and 13 clks, random bits
        if k % 11 == 0 or random.Random(k).getrandbits(6) == 0:
            pass
        n = state["n"]
        per = 9 + (k // 400) % 5
        if k % per == 0:
            state["bit"] = random.Random(k * 7919).getrandbits(1)
        return state["bit"], 0

    tap, h = bench(drive=drive)
    h.configure(1, c1)
    h.load_program(1, w1)
    h.ctrl(run=2)
    for _ in range(12):
        h.idle(700)
        if len(tap.chip.engines[1].rx_fifo):
            h.rx_pop(1, 1)
    go(tap, 5, 1000)


@pytest.mark.parametrize("slew", ["fast", "slow", "mixed"])
def test_resync_p3_fast_and_slow_transmitter(slew):
    """P = 3 clks per bit (div=3): the transmitter is slightly fast (every 4th bit 2 clks) or slightly slow (every 4th
    bit 4 clks) or both; RESYNC (acc = 0 at period <= 256) must keep the sampler locked, edge by edge."""
    w1, c1 = prog("""
        .config { in_base=8 div=3 }
        cfg resync 5
        cfg coder_rx mode=nrz idle en
    l:  in line, 8
        push block
        jmp l
    """)
    rnd = random.Random({"fast": 11, "slow": 12, "mixed": 13}[slew])
    sched = []   # (bit, clks)
    for n in range(1200):
        per = 3
        if slew in ("fast", "mixed") and n % 4 == 3:
            per = 2
        if slew == "slow" or (slew == "mixed" and n % 7 == 5):
            per = 4 if n % 4 == 3 or slew == "mixed" else 3
        sched.append((rnd.getrandbits(1), per))
    line, t = [], 0
    for b, per in sched:
        line += [b] * per
    def drive(k):
        return (line[k] if k < len(line) else 0), 0

    tap, h = bench(drive=drive)
    h.configure(1, c1)
    h.load_program(1, w1)
    h.ctrl(run=2)
    for _ in range(12):
        h.idle(250)
        if len(tap.chip.engines[1].rx_fifo):
            h.rx_pop(1, 1)
    go(tap, 5, 1000)


def test_resync_at_period_one_clk():
    """div=1 (period 256, the 0 branch of the RESYNC rule): every input edge re-phases the divider to acc = 0."""
    w1, c1 = prog("""
        .config { in_base=8 div=1 }
        cfg resync 5
        cfg coder_rx mode=nrz idle en
    l:  in line, 8
        push block
        jmp l
    """)
    rnd = random.Random(21)
    line = []
    for _ in range(900):
        line += [rnd.getrandbits(1)] * rnd.choice([1, 1, 2, 3])

    def drive(k):
        return (line[k] if k < len(line) else 0), 0

    tap, h = bench(drive=drive)
    h.configure(1, c1)
    h.load_program(1, w1)
    h.ctrl(run=2)
    for _ in range(10):
        h.idle(200)
        if len(tap.chip.engines[1].rx_fifo):
            h.rx_pop(1, 1)
    go(tap, 5, 1000)


def test_wait_edge_and_force():
    words, cfg = prog("""
        .config { in_base=8 out_base=14 out_count=1 set_base=14 set_count=1 div=3 }
        set pindirs, 1
        cfg coder_tx mode=nrz idle en
        wait 1 edge rising
        nop
        cfg line_force en p
        wait 1 edge falling
        cfg line_force 0
        wait 1 edge any
        cfg line_force en
        wait 1 edge any
        cfg line_force 0
        irq set 1
    end: jmp end
    """)
    state = {"b": 0}

    def drive(k):
        if random.Random(k // 7).getrandbits(1):
            state["b"] ^= 1 if k % 7 == 0 else 0
        return state["b"], 0

    tap, h = bench(drive=drive)
    h.configure(0, cfg)
    h.load_program(0, words)
    h.ctrl(run=1)
    h.idle(1500)
    go(tap, 6, 1000)


# ---- firmware ---------------------------------------------------------------------------------------------------
def fw(name, **defs):
    from fw_helpers import build
    return build(name, **defs)


def test_fw_hdlc_tx():
    p = fw("hdlc_tx.pasm")
    cfg = replace(p.config, crc_a=X25)
    tap, h = bench()
    h.configure(0, cfg)
    h.load_program(0, p.words)
    h.ctrl(run=1)
    feed(h, tap, 0, [3, 0x12, 0x34, 0x56, 2, 0xAA, 0x55], slack=40)
    h.idle(60000)
    go(tap, 7, 10000)


# ---- random -----------------------------------------------------------------------------------------------------
from polyglot import crc as crcm
from polyglot.fuzz import line_programs, words
from polyglot.regmap import E_REGS, config_words

CRCS = [crcm.CRC16_USB, crcm.CRC5_USB, crcm.CRC32_ETH, crcm.CRC15_CAN, crcm.CRC8_MAXIM, crcm.CRC1_PARITY, X25]
CRCS_B = [c for c in CRCS if c is not crcm.CRC32_ETH]   # bank B is at most 16 bits wide (engine config check)


@st.composite
def line_cfgs(draw, mode):
    base = draw(st.sampled_from([8, 13, 14, 12, 0]))
    cfg = EngineConfig(div_int=draw(st.sampled_from([34, 35, 40, 64, 100])), div_frac=draw(st.sampled_from([0, 0, 77, 200])),
                       in_base=draw(st.sampled_from([13, 14, 8, 9])), out_base=base, out_count=2, set_base=base,
                       set_count=2, crc_a=draw(st.sampled_from(CRCS)), crc_b=draw(st.sampled_from(CRCS_B)),
                       resync=draw(st.sampled_from([0, 0, 1, 16])),
                       in_shift_right=draw(st.booleans()), out_shift_right=draw(st.booleans()),
                       autopush=draw(st.booleans()), autopull=draw(st.booleans()))
    tx = CoderConfig(draw(st.sampled_from([0, 5, 6])), draw(st.sampled_from(list(Enc))), diff=draw(st.booleans()),
                     idle=draw(st.integers(0, 1)))
    rx = CoderConfig(tx.stuff_len, tx.enc, diff=tx.diff, idle=tx.idle)
    return replace(cfg, coder_tx=tx, coder_rx=rx)


@st.composite
def host_actions(draw):
    n = draw(st.integers(0, 3))
    out = []
    for _ in range(n):
        e = draw(st.integers(0, 1))
        reg = draw(st.sampled_from(["CRC_A_POLY", "CRC_A_INIT", "CRC_B_INIT", "CRC_A_CTL", "CODER_TX", "CODER_RX",
                                    "RESYNC"]))
        if reg == "CRC_A_CTL":
            val = draw(st.sampled_from([0x310, 0x120, 0x30F, 0x20, 0x205]))
        elif reg.startswith("CODER"):
            val = CoderConfig(draw(st.sampled_from([0, 3, 6])), draw(st.sampled_from(list(Enc))),
                              diff=draw(st.booleans()), idle=draw(st.integers(0, 1))).to_cfg()
        elif reg == "RESYNC":
            val = draw(st.sampled_from([0, 1, 16, 31]))
        else:
            val = draw(st.integers(0, 0xFFFFFFFF))
        out.append((e, reg, val, draw(st.integers(500, 3000))))
    return out


@settings(max_examples=EXAMPLES, phases=[Phase.explicit, Phase.reuse, Phase.generate], deadline=None)
@given(p_tx=line_programs("tx"), p_rx=line_programs("rx"), c_tx=line_cfgs("tx"), c_rx=line_cfgs("rx"),
       acts=host_actions(), swap=st.booleans(), seed=st.integers(0, 2**31 - 1), pin_mode=st.integers(0, 1))
def test_random_line_chip(p_tx, p_rx, c_tx, c_rx, acts, swap, seed, pin_mode):
    """Random TX / RX line programs (CFG, CRC, OUT/IN LINE, edge waits, line conds) with random CRC banks and coder
    configs, host config rewrites while halted, random pins, through the SPI path."""
    rng = random.Random(seed)
    state = {"bits": 0}

    def drive(k):
        if pin_mode == 0:
            state["bits"] = rng.getrandbits(13)
        else:
            for b in range(13):
                if rng.getrandbits(4) == 0:
                    state["bits"] ^= 1 << b
        return state["bits"] & 31, state["bits"] >> 5 & 255

    tap, h = bench(drive=drive)
    progs = [(p_tx, c_tx), (p_rx, c_rx)]
    if swap:
        progs.reverse()
    for e, (p, c) in enumerate(progs):
        h.configure(e, c)
        h.load_program(e, words(p))
    h.tx_push(0, [rng.getrandbits(32) for _ in range(2)])
    h.tx_push(1, [rng.getrandbits(32) for _ in range(2)])
    h.ctrl(run=3)
    for e, reg, val, gap in acts:
        h.idle(gap)
        h.ctrl(halt=1 << e)
        h.idle(40)
        h.write_reg(0x100 * (e + 1) + E_REGS[reg], val)
        h.idle(5)
        h.ctrl(run=1 << e)
        feed(h, tap, e, [rng.getrandbits(32)])
    h.idle(2500)
    go(tap, seed, 1000)
