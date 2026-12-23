"""The blind round's pool is complete and its draw is reproducible (docs/process/blind-round/README.md)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/challenge"))
import blind_draw  # noqa: E402

POOL = json.loads((ROOT / "docs/process/blind-round/pool.json").read_text(encoding="utf-8"))


def test_every_decoder_is_in_exactly_one_list():
    groups = [*POOL["eligible"].values(), *POOL["excluded"].values()]
    names = [n for g in groups for n in g]
    assert len(names) == len(set(names)) == POOL["decoders_total"]


def test_draw_is_reproducible_and_depends_on_the_randomness():
    a, b = "00" * 32, "11" * 32
    d = blind_draw.draw(POOL, a)
    assert d == blind_draw.draw(POOL, a) != blind_draw.draw(POOL, b)
    assert sorted(d["wire"]) == sorted(POOL["eligible"]["wire"])
    assert len(d["device"]) == POOL["device_sample"] and set(d["device"]) <= set(POOL["eligible"]["device"])
