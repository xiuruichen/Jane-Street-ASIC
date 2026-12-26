"""Test options. ``--div-min N`` clamps every engine divider period to at least N clks (the
pipelined-fetch clock fallback, ISA divider minimum 2). A test-side patch of
``Divider.period``; the model itself is unchanged. Only chips at the real 60 MHz clock are
clamped: scaled-clock tests (``f_clk`` below 60 MHz) deliberately run firmware that has a real
divider of 60 or more at a divider of 1, which the fallback does not affect. The clamp is applied to the
firmware tests only (test_fw_*, test_usb_*, test_eth_*), see _FW_TESTS."""
import re
import shutil

import pytest

_CUR = {"f_clk": 60_000_000}
# --div-min is about FIRMWARE: the fallback clock needs every protocol to run at divider >= 2. The model's own
# unit and property tests (test_engine, test_chip, test_divider, test_dmem_*, test_prop_*, test_asm_timing)
# state divider-1 behaviour of the golden model itself (tick every clk, 1 + delay clks per instruction, one
# RX word per N+1 clks) and are meaningless under the clamp, so the clamp applies only to the firmware tests.
_FW_TESTS = re.compile(r"^(test_fw_|test_usb_|test_eth_)")


def pytest_addoption(parser):
    parser.addoption("--div-min", type=int, default=2,
                     help="clamp every engine divider period to at least this many clks (2: the hardware minimum since "
                          "the pipelined fetch; pass --div-min=1 to run the divider-1 tests of the golden model)")
    parser.addoption("--shard", default=None, metavar="I/N",
                     help="run shard I (1-based) of N: deterministic split of the collected tests "
                          "balanced by the durations in shard_weights.json")
    parser.addoption("--report-json", default=None, metavar="PATH",
                     help="write {nodeid: {outcome, seconds, reason}} of every test that ran")


# Without sigrok-cli, a test that reaches it is skipped, never failed and never passed. A planted-fault test asserts
# that a decode goes wrong, so a missing tool would otherwise look like a caught fault. pytest.skip is not an
# Exception, so an "except Exception" in a test cannot hide it. Done here, before any test module imports the name.
if not shutil.which("sigrok-cli"):
    import lyrebird.trace

    def _no_sigrok(*args, **kwargs):
        pytest.skip("sigrok-cli missing")

    lyrebird.trace.sigrok = _no_sigrok


@pytest.fixture(autouse=True)
def _div_min(request, monkeypatch):
    n = request.config.getoption("--div-min")
    if n > 1 and _FW_TESTS.match(request.node.module.__name__):
        from lyrebird.chip import Chip
        from lyrebird.divider import Divider
        init = Chip.__init__

        def chip_init(self, *a, **kw):
            init(self, *a, **kw)
            _CUR["f_clk"] = getattr(self, "f_clk", None) or kw.get("f_clk", 60_000_000)

        _CUR["f_clk"] = 60_000_000
        monkeypatch.setattr(Chip, "__init__", chip_init)
        monkeypatch.setattr(Divider, "period", property(
            lambda self: max(self.int_part * 256 + self.frac,
                             256 * n if _CUR["f_clk"] >= 60_000_000 else 256)))
    yield


# ---------------------------------------------------------------------------------------------
# CI plumbing (.github/workflows/sw.yaml)
#
# * LYREBIRD_REQUIRE_ORACLES=1: a missing oracle (sigrok-cli and its decoders, tshark, scapy,
#   usb_protocol, crccheck) aborts the session, and a test that would be skipped FAILS instead.
#   The one allowed skip is "divider 1 not available", which is the meaning of --div-min >= 2.
# * --shard I/N: deterministic split of the collected tests, longest-processing-time-first on the
#   measured seconds in shard_weights.json (key: mode, then node id). Unknown tests get the median.
# * --report-json PATH: what ran, how it ended, how long it took (feeds the weights and the
#   union check that no test silently drops out of the shards).
# ---------------------------------------------------------------------------------------------
import json
import os
import subprocess
from pathlib import Path

_REQUIRE = os.environ.get("LYREBIRD_REQUIRE_ORACLES") == "1"
_WEIGHTS = Path(__file__).with_name("shard_weights.json")
_DECODERS = ["dali", "dmx512", "i2c", "i2s", "ir_nec", "ir_rc5", "ir_rc6", "em4100", "cec", "swim", "lin", "max7219", "mdio", "midi",
             "modbus", "nrf24l01", "onewire_link", "am230x", "can", "counter", "eeprom93xx", "microwire", "nes_gamepad", "parallel", "ps2", "pwm", "rgb_led_ws281x",
             "sdcard_sd", "sdcard_spi", "spi", "spiflash", "stepper_motor", "tlc5620", "uart", "usb_packet",
             "usb_request", "usb_signalling", "wiegand"]
_MODULES = ["scapy.all", "usb_protocol", "crccheck", "crcmod"]
_REPORT: dict[str, dict] = {}


def _mode(config) -> str:
    return "div2" if config.getoption("--div-min") > 1 else "standard"


def _missing_oracles() -> list[str]:
    import importlib
    out = []
    for m in _MODULES:
        try:
            importlib.import_module(m)
        except Exception as e:
            out.append(f"python module {m}: {e}")
    if not shutil.which("tshark"):
        out.append("tshark not on PATH")
    if not shutil.which("sigrok-cli"):
        out.append("sigrok-cli not on PATH")
    else:
        r = subprocess.run(["sigrok-cli", "-L"], capture_output=True, text=True)
        have = set(re.findall(r"^  (\w+)\s", r.stdout.split("protocol decoders:")[-1], re.M)) if r.returncode == 0 else set()
        out += [f"sigrok decoder {d} missing" for d in _DECODERS if d not in have]
    return out


def pytest_sessionstart(session):
    if _REQUIRE and not hasattr(session.config, "workerinput"):
        miss = _missing_oracles()
        if miss:
            pytest.exit("LYREBIRD_REQUIRE_ORACLES=1 and oracles are missing:\n  " + "\n  ".join(miss),
                        returncode=3)


def pytest_configure(config):
    config.addinivalue_line("markers", "needs_div1: needs a divider period of 1 clk, which the pipelined-fetch hardware does not have; "
                                       "deselected under --div-min >= 2 (the same behaviour is covered by a divider-2 twin, or the rate is "
                                       "listed as a divider-2 limitation in docs/protocols.md)")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--div-min") > 1:
        gone = [it for it in items if it.get_closest_marker("needs_div1")]
        if gone:
            config.hook.pytest_deselected(items=gone)
            items[:] = [it for it in items if not it.get_closest_marker("needs_div1")]
    spec = config.getoption("--shard")
    if not spec:
        return
    i, n = (int(x) for x in spec.split("/"))
    assert 1 <= i <= n, spec
    allw = json.loads(_WEIGHTS.read_text()) if _WEIGHTS.exists() else {}
    table = allw.get(_mode(config)) or allw.get("standard", {})     # no div2 table yet: use the standard one
    known = sorted(table.values())
    default = known[len(known) // 2] if known else 1.0
    w = {it.nodeid: table.get(it.nodeid, default) for it in items}
    load = [0.0] * n
    owner = {}
    for nid in sorted(w, key=lambda k: (-w[k], k)):
        s = min(range(n), key=lambda j: (load[j], j))
        owner[nid] = s
        load[s] += w[nid]
    keep = [it for it in items if owner[it.nodeid] == i - 1]
    drop = [it for it in items if owner[it.nodeid] != i - 1]
    config.hook.pytest_deselected(items=drop)
    items[:] = keep


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    out = yield
    rep = out.get_result()
    if _REQUIRE and rep.skipped and not hasattr(rep, "wasxfail"):     # an xfail is a known limitation, not a skip
        reason = rep.longrepr[2] if isinstance(rep.longrepr, tuple) else str(rep.longrepr)
        allowed = item.config.getoption("--div-min") > 1 and "divider 1 not available" in reason
        if not allowed:
            rep.outcome = "failed"
            rep.longrepr = f"skip is an error in CI (LYREBIRD_REQUIRE_ORACLES=1): {reason}"


def pytest_runtest_logreport(report):
    e = _REPORT.setdefault(report.nodeid, {"outcome": "passed", "seconds": 0.0, "reason": ""})
    e["seconds"] += report.duration
    if report.failed:
        e["outcome"] = "failed"
    elif report.skipped and hasattr(report, "wasxfail") and e["outcome"] != "failed":
        e["outcome"] = "xfailed"
        e["reason"] = str(report.wasxfail)
    elif report.skipped and e["outcome"] != "failed":
        e["outcome"] = "skipped"
        lr = report.longrepr
        e["reason"] = lr[2] if isinstance(lr, tuple) else str(lr)


def pytest_sessionfinish(session):
    path = session.config.getoption("--report-json")
    if path and not hasattr(session.config, "workerinput"):
        Path(path).write_text(json.dumps(_REPORT, indent=0, sort_keys=True))
