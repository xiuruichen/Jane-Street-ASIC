"""FB1: divider-2 safety of the firmware (clock fallback: one pipeline register on instruction
fetch, ISA divider minimum 2 clks).

* Static: every program's default build has a configured divider of at least 2 clks and no
  ``SETR DIV`` immediate below 2 (the only known exception is listed in OPEN).
* Dynamic: ``--div-min 2`` (see conftest.py) clamps every divider period to 2 clks in the model
  and the whole firmware suite is run under it (``test_whole_suite_under_div_min_2``, slow).
  KNOWN_FAIL lists the tests that cannot meet their spec timing at divider 2 (the impact list).
"""
import re
import subprocess
import sys
from pathlib import Path

import pytest

from fw_helpers import FW, build, fw_source, ticks_clks

# Programs that still use a divider below 2 and are being reworked by their owners.
OPEN = {"usb_ls_ep0.pasm": "U1 rework (setr div, 1 in arm_rx/stop_rx/bad_packet/end_reply)"}

# test ids (file::name prefix) that fail under --div-min 2 because the spec timing is out of reach
KNOWN_FAIL: dict[str, str] = {}

FILES = sorted(p.name for p in FW.glob("*.pasm"))


@pytest.mark.parametrize("name", FILES)
def test_configured_divider_at_least_2(name):
    prog = build(name)
    assert ticks_clks(prog) >= 2, f"{name}: div {ticks_clks(prog)} clks"


@pytest.mark.parametrize("name", FILES)
def test_no_setr_div_below_2(name):
    src = fw_source(name)
    bad = [m.group(0) for m in re.finditer(r"^\s*setr\s+div\s*,\s*(\d+)\b.*$", src, re.M | re.I)
           if int(m.group(1)) < 2]
    if name in OPEN:
        pytest.xfail(OPEN[name] if bad else "fixed: remove from OPEN")
    assert not bad, bad


def test_spi_defaults_are_divider_2():
    assert ticks_clks(build("spi_target.pasm")) == 2
    assert ticks_clks(build("spi_ctrl.pasm")) == 2
    assert ticks_clks(build("pdm_tx.pasm")) == 2


@pytest.mark.slow
def test_whole_suite_under_div_min_2():
    """Run every other test_fw_*.py with dividers clamped to 2 clks; only KNOWN_FAIL may fail."""
    here = Path(__file__).resolve().parent
    files = [str(f) for f in sorted(here.glob("test_fw_*.py")) if f.name != Path(__file__).name]
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "--div-min=2", "-p", "no:cacheprovider",
                        "-rf", *files], capture_output=True, text=True)
    failed = re.findall(r"^FAILED (\S+)", r.stdout, re.M)
    unexpected = [f for f in failed if not any(f.startswith(k) for k in KNOWN_FAIL)]
    assert not unexpected, "\n".join(unexpected)
