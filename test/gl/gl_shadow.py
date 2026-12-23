"""pytest plugin: repeat every chip a firmware test simulates on a gate-level netlist, pin for pin.

    cd sw && PYTHONPATH=../test/gl python -m pytest -p gl_shadow --gl-sim SIM [--gl-report FILE] tests/test_fw_*.py

The firmware tests drive the golden model through its pins only: programs, configuration and data go in over SPI, and
Python peers answer on the other pins. The plugin records both directions of all 24 pins on every clock. After a test
passes, SIM (test/gl/replay.cpp around the netlist) gets the same inputs and must drive the same outputs on every
clock. The independent decoders have already accepted that waveform, so their verdict then holds for the netlist too.

A chip that a test changes behind its pins cannot be replayed. It is counted as "backdoor" and reported, never
silently passed over. The plugin finds a chip by the clocks it runs, not by where a test builds it, so fixtures, caches
and copies are covered. At the end every clock that any model chip ran must be in the report, or the run fails.

Tests in MODEL_FAULTS put a fault into the model itself. There the netlist must differ, or the comparison is blind.
"""
import functools
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sw" / "tests"))

from lyrebird import asm as asm_mod  # noqa: E402
from lyrebird import chip as chip_mod  # noqa: E402
from lyrebird import host as host_mod  # noqa: E402

Chip = chip_mod.Chip
BACKDOORS = ("ctrl", "exec", "write_imem", "set_ring", "set_rx_dest", "push_tx", "pop_rx", "host_reg_write",
             "host_reg_write_direct", "dmem_write", "clear_err", "reset_state")
MODEL_FAULTS = ("test_fw_ethernet_rx.py::test_old_resync_rule_would_lose_the_fast_frame",)
_open: dict = {}      # id -> [chip, clks it ran that no report row covers yet], in the order they were first clocked
_count = {"stepped": 0, "reported": 0}
_names: dict = {}     # program words -> firmware file


def _wrap_chip():
    init, step = Chip.__init__, Chip.step

    @functools.wraps(init)
    def new_init(self, cfgs=None, imems=None, *a, **k):
        self._gl_busy, self._gl_why, self._gl_pins, self._gl_fw = True, None, bytearray(), set()
        init(self, cfgs, imems, *a, **k)
        self._gl_busy = False
        if cfgs or imems:
            self._gl_why = "built with a program"
        elif self.n != 2:
            self._gl_why = f"{self.n} engines"

    @functools.wraps(step)
    def new_step(self, ui_in=0, uio_in=0):
        self._gl_busy = True
        out = step(self, ui_in, uio_in)
        self._gl_busy = False
        self._gl_pins += bytes((ui_in & 255, uio_in & 255, *out))
        _open.setdefault(id(self), [self, 0])[1] += 1
        _count["stepped"] += 1
        return out

    Chip.__init__, Chip.step = new_init, new_step
    for name in BACKDOORS:
        def guard(fn, name=name):
            @functools.wraps(fn)
            def call(self, *a, **k):
                if not self._gl_busy:
                    self._gl_why = self._gl_why or f"{name}() called"
                return fn(self, *a, **k)
            return call
        setattr(Chip, name, guard(getattr(Chip, name)))


def _wrap_names():
    assemble, load = asm_mod.assemble, host_mod.SpiHost.load_program
    firmware = Path(__file__).resolve().parents[2] / "sw" / "firmware"
    title = {p.read_text()[:400]: p.name for p in firmware.glob("*.pasm")}    # the header names the program

    @functools.wraps(assemble)
    def new_assemble(src, *a, **k):
        p = assemble(src, *a, **k)
        name = title.get(src[:400])
        if name:
            _names[tuple(p.words)] = name
        return p

    @functools.wraps(load)
    def new_load(self, engine, words, *a, **k):
        words = list(words)
        if hasattr(self.chip, "_gl_fw") and tuple(words) in _names:
            self.chip._gl_fw.add(_names[tuple(words)])
        return load(self, engine, words, *a, **k)

    asm_mod.assemble, host_mod.SpiHost.load_program = new_assemble, new_load


_wrap_chip()
_wrap_names()


def pytest_addoption(parser):
    g = parser.getgroup("gate level")
    g.addoption("--gl-sim", required=False, help="replay program built around the netlist")
    g.addoption("--gl-report", help="append one JSON line per replayed chip")


def replay(item, passed):
    """Replay every chip with clks that are not reported yet. Returns the differences."""
    sim, path = item.config.getoption("--gl-sim"), item.config.getoption("--gl-report")
    chips = list(_open.values())
    _open.clear()
    if not sim:
        return []
    rows, bad = [], []
    for i, (c, new) in enumerate(chips):
        n = len(c._gl_pins) // 5
        row = {"test": item.nodeid, "chip": i, "clks": n, "new": new, "firmware": sorted(c._gl_fw)}
        if not passed:
            row["result"] = "FAIL the test itself did not pass"
        elif c._gl_why:
            row["result"] = f"backdoor: {c._gl_why}"
        else:
            seed = int(hashlib.sha256(f"{item.nodeid}#{i}".encode()).hexdigest()[:7], 16) + 1
            p = subprocess.run([sim, str(seed)], input=bytes(c._gl_pins), capture_output=True)
            text = p.stdout.decode(errors="replace").strip()
            row["result"] = "ok" if p.returncode == 0 and text == f"OK {n}" else f"FAIL {text or p.stderr[-300:]}"
            if row["result"] != "ok":
                bad.append(f"chip {i} {row['firmware']} seed {seed}: {row['result']}")
        rows.append(row)
        _count["reported"] += new
    if passed and chips and item.nodeid.endswith(MODEL_FAULTS):
        for row in rows:
            row["result"] = row["result"].replace("FAIL MISMATCH", "control: differs as it must,")
        bad = [] if bad else ["the model has a planted fault and the netlist did not differ"]
    if path:
        with open(path, "a") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
    return bad


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    outcome = yield
    bad = replay(item, not outcome.excinfo)
    if bad:
        outcome.force_exception(AssertionError("gate-level netlist differs from the model:\n" + "\n".join(bad)))


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_teardown(item, nextitem):
    outcome = yield
    bad = replay(item, True)                      # clks that ran in the clean-up of a fixture
    if bad:
        outcome.force_exception(AssertionError("gate-level netlist differs from the model:\n" + "\n".join(bad)))


def pytest_sessionfinish(session):
    path = session.config.getoption("--gl-report")
    if not session.config.getoption("--gl-sim") or not (_count["stepped"] or path):
        return
    if path:
        with open(path, "a") as f:
            f.write(json.dumps({"count": _count}) + "\n")
    if _count["stepped"] != _count["reported"]:
        session.exitstatus = 1
        raise pytest.UsageError(f"chips ran {_count['stepped']} clks, the report covers {_count['reported']}")
