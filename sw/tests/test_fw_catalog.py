"""P10: every firmware has a standard header and documents its real size (a file without one fails).

Header lines checked: ``; Instructions : N`` equals the assembled word count with
default defines, and the oracle and engine/pin lines exist."""
import re
from pathlib import Path

import pytest

from fw_helpers import FW, build

FILES = sorted(p.name for p in Path(FW).glob("*.pasm"))   # every firmware, no filtering


@pytest.mark.parametrize("name", FILES)
def test_header_complete_and_count_matches(name):
    text = (FW / name).read_text()
    m = re.search(r"^; Instructions\s*:\s*(\d+)", text, re.M)
    assert m, "no instruction count"
    assert int(m.group(1)) == len(build(name).words), name
    for key in ("Engines/pins", "Oracle", "Timing"):
        assert re.search(rf"^; {re.escape(key)}\s*:", text, re.M), (name, key)
