"""src/lib must match the PDK timing libraries except for the fanout limit."""

import hashlib
import json
import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
PDK_SHA256 = {
    "fast_1p32V_m40C": "af12d75a72d19648fa690027d29843fbae550aa91f4e40dd3339c7116d6e425d",
    "slow_1p08V_125C": "3ee222c580ba33acb2131ac2bf224ff8ee9700751835b73aaec72b670bb31d3c",
    "typ_1p20V_25C": "34163f3e7de9f854afac57332ba06f1739b78e7ac35660a8a5ddd39c570124ad",
}
LIMIT = re.compile(rb"^  default_max_fanout : (\d+);[^\n]*$", re.M)


@pytest.mark.parametrize("corner", PDK_SHA256)
def test_only_the_fanout_limit_differs(corner):
    data = (SRC / "lib" / f"sg13cmos5l_stdcell_{corner}.lib").read_bytes()
    limits = LIMIT.findall(data)
    config = json.loads((SRC / "config.json").read_text(encoding="utf-8"))
    assert limits == [str(config["MAX_FANOUT_CONSTRAINT"]).encode()]
    original = LIMIT.sub(b"  default_max_fanout : 8;", data)
    assert hashlib.sha256(original).hexdigest() == PDK_SHA256[corner]
