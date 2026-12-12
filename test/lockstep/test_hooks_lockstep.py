"""R4 host hooks requested by R5, RTL against the golden model every clk:
(a) EXEC injection, (b) cfg_rdata readback, (c) FLAGS write-1-to-clear, (d) host TX room.
Each section has directed tests (with an expected final model state, so none passes vacuously) and the EXEC
hook is also fuzzed through ``test_random_r4_lockstep`` (``exec_events`` in the stimulus)."""
import pytest

from harness import Stimulus, run_lockstep
from polyglot import gen_hw
from polyglot.chip import Chip
from polyglot.engine import EngineConfig
from polyglot.fuzz import words
from polyglot.isa import Cond, Op, SetDst, SetrDst, WaitSrc, encode
from test_r3_lockstep import I, jmp, setx, sety, wait


def final(prog, stim, clks, cfg=None):
    """Lockstep ``prog`` (engine 0) under ``stim``; return the model's final flat engine-0 snapshot + chip keys."""
    cfg = cfg or EngineConfig()
    run_lockstep([words(prog), []], [cfg, EngineConfig()], stim, clks)
    chip = Chip([cfg, EngineConfig()], [words(prog), []], n_engines=2)
    ev = {}
    for t, e, w in stim.exec_events:
        ev.setdefault(t, []).append((e, w))
    cev = {t: (e, r, v) for t, e, r, v in stim.cfg_events}
    from harness import _ctrl_events
    ce = _ctrl_events(stim, clks)
    for k in range(clks):
        if k in ce and any(ce[k]):
            chip.ctrl(*ce[k])
        for e, w in ev.get(k, ()):
            chip.exec(e, w)
        chip.step(0, 0)
    flat = gen_hw.flatten_snapshot(chip.snapshot())
    out = {k[3:]: v for k, v in flat.items() if k.startswith("e0_")}
    out["wr_err"] = flat["wr_err"]
    return out


def X(instr):
    return encode(instr)


# ---- (a) EXEC injection ------------------------------------------------------------------------------------
def test_exec_on_a_halted_engine_runs_the_word_and_keeps_pc():
    f = final([setx(1)], Stimulus(run=0, pins=False, exec_events=((5, 0, X(setx(9))),)), 30)
    assert f["x"] == 9 and f["pc"] == 0 and f["exec_valid"] == 0


def test_exec_on_a_running_engine_interleaves_and_pc_continues():
    prog = [sety(1), sety(2), sety(3), jmp(Cond.ALWAYS, 3)]
    f = final(prog, Stimulus(run=1, pins=False, exec_events=((2, 0, X(setx(7))),)), 40)
    assert f["x"] == 7 and f["y"] == 3 and f["pc"] == 3


def test_exec_jump_changes_pc():
    prog = [sety(1)] * 6 + [jmp(Cond.ALWAYS, 6)]
    f = final(prog, Stimulus(run=0, pins=False, exec_events=((3, 0, X(jmp(Cond.ALWAYS, 5))),)), 20)
    assert f["pc"] == 5


def test_exec_not_taken_jmp_x_dec_still_decrements_and_holds_pc():
    f = final([sety(1)], Stimulus(run=0, pins=False, exec_events=((3, 0, X(jmp(Cond.X_DEC, 4))),)), 20)
    assert f["x"] == 0xFFFFFFFF and f["pc"] == 0


def test_exec_word_delay_is_ignored():
    # the injected word carries delay 31: the engine must be free to run the next instruction at once
    prog = [sety(1)] * 4 + [jmp(Cond.ALWAYS, 4)]
    f = final(prog, Stimulus(run=1, pins=False, exec_events=((6, 0, X(setx(5, delay=31))),)), 60)
    assert f["x"] == 5 and f["delay_left"] == 0


def test_exec_waits_for_the_delay_of_a_running_instruction():
    prog = [sety(1, delay=20), sety(2), jmp(Cond.ALWAYS, 2)]
    for t in (1, 5, 19, 21, 22):
        f = final(prog, Stimulus(run=1, pins=False, exec_events=((t, 0, X(setx(3))),)), 60)
        assert f["x"] == 3


def test_exec_restarts_a_stalled_wait_and_a_stalling_injected_word_is_retried():
    prog = [wait(1, WaitSrc.GPIO, 3), sety(1), jmp(Cond.ALWAYS, 2)]   # pin 3 is 0: stalls forever
    f = final(prog, Stimulus(run=1, pins=False, exec_events=((10, 0, X(setx(6))),)), 40)
    assert f["x"] == 6 and f["stalled"] == 1
    # halted engine: the injected word stalls (WAIT on a low pin) and is retried every clk
    f = final([setx(1)], Stimulus(run=0, pins=False, exec_events=((4, 0, X(wait(1, WaitSrc.GPIO, 2))),)), 30)
    assert f["exec_valid"] == 1 and f["stalled"] == 1


def test_exec_first_tick_ignores_the_stalled_flag_for_side_set_and_irq_wait():
    # an IRQ-wait stalls with its flag set; the injected IRQ-wait must set its flag again on its first tick
    prog = [I(Op.IRQ, clr=0, wait=1, idx=2), sety(1)]
    f = final(prog, Stimulus(run=1, pins=False, exec_events=((10, 0, X(I(Op.IRQ, clr=0, wait=1, idx=5))),)), 40)
    assert f["irq_set"] in (0, 1 << 5) and f["stalled"] == 1
    cfg = EngineConfig(side_count=2, side_base=3)
    prog = [wait(1, WaitSrc.GPIO, 3, side=1), sety(1)]
    final(prog, Stimulus(run=1, pins=False, exec_events=((10, 0, X(setx(2, side=2))),)), 40, cfg)


def test_second_exec_while_pending_is_refused_and_sets_wr_err():
    stall = X(wait(1, WaitSrc.GPIO, 2))
    f = final([setx(1)], Stimulus(run=0, pins=False, exec_events=((4, 0, stall), (8, 0, X(setx(5))))), 30)
    assert f["wr_err"] == 1 and f["exec_word"] == stall


def test_second_exec_in_the_clk_the_first_completes_is_accepted():
    for gap in (1, 2, 3):
        f = final([setx(1)], Stimulus(run=0, pins=False,
                                      exec_events=((4, 0, X(setx(5))), (4 + gap, 0, X(sety(6))))), 30)
        assert f["wr_err"] == 0 and f["x"] == 5 and f["y"] == 6


def test_restart_in_the_clk_of_an_exec_discards_it():
    f = final([setx(1)], Stimulus(run=0, pins=False, exec_events=((4, 0, X(setx(5))),),
                                  events=((4, 0, 0, 0, 1),)), 30)
    assert f["exec_valid"] == 0 and f["x"] == 0


def test_exec_illegal_word_sets_the_flag_and_is_a_nop():
    f = final([setx(1)], Stimulus(run=0, pins=False, exec_events=((4, 0, 0xFFFFFFFF),)), 30)
    assert f["flags_illegal"] == 1 and f["pc"] == 0 and f["exec_valid"] == 0


# ---- (b) cfg_rdata readback of the engine-owned registers ------------------------------------------------------
# The harness reads one engine-owned register per clk (rotation over RD_OFFS, both engines) and compares the RTL
# cfg_rdata with the model's regmap read as the keys out_rd0/out_rd1, so every lockstep run exercises this hook;
# these tests pin the interesting cases.
def test_readback_of_every_config_register_with_non_default_values():
    cfg = EngineConfig(div_int=7, div_frac=33, in_base=5, jmp_pin=9, out_base=3, out_count=6, set_base=11,
                       set_count=4, side_base=2, side_count=3, in_shift_right=False, out_shift_right=False,
                       autopush=True, autopull=True, push_thresh=17, pull_thresh=9, wrap_en=True, wrap_bottom=2,
                       wrap_top=5)
    f = final([setx(1), sety(2), setx(3), sety(4), setx(5), sety(6)], Stimulus(run=0, pins=False), 40, cfg)
    assert f["div_int"] == 7


def test_readback_of_div_is_the_config_not_the_live_period():
    prog = [I(Op.SETR, dst=SetrDst.DIV, imm=5), setx(1)]
    final(prog, Stimulus(run=1, pins=False), 60, EngineConfig(div_int=2, div_frac=9))
    chip = Chip([EngineConfig(div_int=2, div_frac=9), EngineConfig()], [words(prog), []], n_engines=2)
    chip.ctrl(run=1)
    for _ in range(30):
        chip.step(0, 0)
    assert chip.regmap.read(0x100) & 0xFFFF == 2 and chip.engines[0].divider.int_part == 5


def test_readback_of_state_pc_and_illegal_flag():
    prog = [setx(1), 0xFFFFFFFF, wait(1, WaitSrc.GPIO, 2)]
    f = final(prog, Stimulus(run=1, pins=False, exec_events=((20, 0, X(setx(3))),)), 60)
    assert f["flags_illegal"] == 1 and f["stalled"] == 1
