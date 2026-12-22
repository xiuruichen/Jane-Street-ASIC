"""FB1: divider-2 safety of the firmware (clock fallback: one pipeline register on instruction
fetch, ISA divider minimum 2 clks).

* Static: with the divider knobs raised to 2 (``fallback_defines``) every program has a configured
  divider of at least 2 clks and no ``SETR DIV`` immediate below 2; default builds keep divider 1.
* Dynamic: ``--div-min 2`` (see conftest.py) clamps every divider period to 2 clks in the model
  and the whole firmware suite is run under it (``test_whole_suite_under_div_min_2``, slow).
  KNOWN_FAIL lists the tests that cannot meet their spec timing at divider 2 (the impact list).
"""
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

from fw_helpers import FW, build, div_floor, fallback_defines, fw_source, ticks_clks
from polyglot.asm import assemble

# test ids (file::name prefix) that fail under --div-min 2 because the spec timing is out of reach
KNOWN_FAIL: dict[str, str] = {}

FILES = sorted(p.name for p in FW.glob("*.pasm"))


@pytest.mark.parametrize("name", FILES)
def test_fallback_build_divider_at_least_2(name):
    """With the divider knobs (DIV, FAST_DIV, TICK) raised to 2 the configured divider is >= 2."""
    prog = assemble(fw_source(name), defines=fallback_defines(name, 2) or None)
    assert ticks_clks(prog) >= 2, f"{name}: div {ticks_clks(prog)} clks"


@pytest.mark.parametrize("name", FILES)
def test_fallback_build_no_setr_div_below_2(name):
    defs = fallback_defines(name, 2)
    src = fw_source(name)
    bad = []
    for m in re.finditer(r"^\s*setr\s+div\s*,\s*(\w+)\b.*$", src, re.M | re.I):
        v = m.group(1)
        if v.isdigit():
            n = int(v)
        else:                                    # a .define name: its default, or the fallback value
            d = re.search(rf"^\s*\.define\s+{v}\s+(\d+)\b", src, re.M)
            if d is None:
                continue                         # computed or register-valued: not a literal
            n = defs.get(v, int(d.group(1)))
        if n < 2:
            bad.append(m.group(0).strip())
    assert not bad, bad


@pytest.mark.needs_div1
def test_normal_mode_defaults_unchanged():
    """Fallback support must not slow normal mode: default builds keep divider 1."""
    for name in ("spi_target.pasm", "spi_ctrl.pasm", "pdm_tx.pasm", "eeprom24_rw.pasm",
                 "smbus_pec_tx.pasm"):
        assert ticks_clks(build(name)) == 1, name
    assert fallback_defines("usb_ls_ep0.pasm", 2) == {"FAST_DIV": 2}
    assert ticks_clks(build("spi_target.pasm", DIV=2)) == 2
    assert ticks_clks(build("spi_ctrl.pasm", TICK=2)) == 2
    assert ticks_clks(build("pdm_tx.pasm", DIV=2)) == 2


PARTS = 6                                        # one per CI shard: as a single test this took 40 min on one runner


@pytest.mark.slow
@pytest.mark.parametrize("part", range(1, PARTS + 1))
def test_whole_suite_under_div_min_2(part):
    """Run every other test_fw_*.py with dividers clamped to 2 clks; only KNOWN_FAIL may fail. The parts are the
    deterministic --shard split of conftest.py, so together they run every test exactly once."""
    here = Path(__file__).resolve().parent
    files = [str(f) for f in sorted(here.glob("test_fw_*.py")) if f.name != Path(__file__).name]
    par = ["-n", "4"] if importlib.util.find_spec("xdist") else []   # CI has pytest-xdist: 4 cores
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "--div-min=2", f"--shard={part}/{PARTS}",
                        "-p", "no:cacheprovider", *par, "-rf", *files], capture_output=True, text=True)
    assert r.returncode in (0, 1), r.stdout[-2000:] + r.stderr[-2000:]     # 1: some test failed, listed below
    failed = re.findall(r"^FAILED (\S+)", r.stdout, re.M)
    unexpected = [f for f in failed if not any(f.startswith(k) for k in KNOWN_FAIL)]
    assert not unexpected, "\n".join(unexpected)
