#!/usr/bin/env python3
"""Write site/live_reload.json: the pins of the live reload run in sw/tests/test_fw_live_swap.py.

    python site/record_live_reload.py          (about 30 s, needs the packages of the test suite)

The website, its playback page and the figure in the write-up all draw this file. A test in test_fw_live_swap.py fails
if the file differs from the run it checks."""
import base64
import json
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "sw"), str(ROOT / "sw/tests")]

from live_swap import recording                      # noqa: E402
from test_fw_live_swap import WORDS, run_swaps       # noqa: E402

b, _, t0, spans = run_swaps(WORDS)
nets = {name: recording(ch, t0) for name, ch in b.rec.changes.items()}
data = {
    "end": b.host.cycle - t0,
    "swaps": [{"name": n, "span": [c - t0 for c in s], "words": WORDS[n]()} for n, s in spans.items()],
    "nets": base64.b64encode(zlib.compress(json.dumps(nets, separators=(",", ":")).encode(), 9)).decode(),
}
out = ROOT / "site/live_reload.json"
out.write_text(json.dumps(data) + "\n", encoding="utf-8", newline="\n")
print(out, out.stat().st_size, "bytes", data["end"], "clks", {k: len(v) - 1 for k, v in nets.items()})
