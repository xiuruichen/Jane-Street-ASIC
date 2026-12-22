#!/usr/bin/env python3
"""Turn logic-analyzer captures of real devices into the small edge lists that test_fw_captures.py replays.

The captures come from the sigrok-dumps collection (https://github.com/sigrokproject/sigrok-dumps), whose README
releases them into the public domain unless noted otherwise. Nobody on this project made them, and the devices in
them were built by other people. This script needs a checkout of that collection and sigrok-cli; the tests do not.

    git clone https://github.com/sigrokproject/sigrok-dumps ~/sigrok-dumps
    git -C ~/sigrok-dumps checkout 0ad13477abc959d37fc9a5acbd23901c371c9c76
    python3 scripts/captures.py ~/sigrok-dumps            # rewrite sw/tests/captures/*.json
    python3 scripts/captures.py ~/sigrok-dumps --check    # fail if a committed file differs

Only two things are ever changed in a signal, and both are written into the output file: idle time (no edge on any
used channel) longer than ``idle_max`` samples is shortened to it, and a long capture is cut to a window.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

COMMIT = "0ad13477abc959d37fc9a5acbd23901c371c9c76"
DMX = dict(sigrok="uart:rx=DMX+:baudrate=250000:stop_bits=2.0:format=hex", ann="uart=rx-data:rx-break",
           keep=r"^([0-9A-F]{2}|Break condition)$")
OUT = Path(__file__).resolve().parents[1] / "sw" / "tests" / "captures"
UNITS = {"hz": 1, "khz": 1000, "mhz": 1_000_000}

NEC = "ir/nec/"
RC5 = "ir/rc-5/hama_8in1/vcr_philips_0082_"
MCP = "can/microchip_mcp2515dm-bm/mcp2515dm-bm-125kbits_"
CARDS = [f"rfid/{d}/rdm630/{d}_{t}" for d, t in (
    ("em4100", "010784f221_card"), ("em4100", "01092ade55_keyfob"), ("em4100", "041815e864_glass"),
    ("em4100", "19004f03d7_card"), ("em4100", "19004f246f_card"), ("em4100", "29000c2c34_glass"),
    ("em4100", "3b0033aaf2_keyfob"), ("em4100", "3b00344ce7_keyfob"), ("em4100", "3b0035c693_keyfob"),
    ("em4100", "8400043916_keyfob"), ("em4102", "1f0044de9c_card"), ("em4102", "24003dab13_card"),
    ("em4102", "24003e8ad1_card"), ("fk4100", "29004e292a_card"), ("fk4100", "29004f72fb_card"))]


def spec(src, channels, idle_ms=None, window_ms=None, sigrok=None, keep=None, ann=None):
    """channels: name -> bit number. sigrok: decoder string; ann: its annotation filter; keep: regex of what to store."""
    return {"src": src + ".sr", "channels": channels, "idle_ms": idle_ms, "window_ms": window_ms,
            "sigrok": sigrok, "keep": keep, "ann": ann}


SPECS = {
    "nec_joyit_all_keys": spec(NEC + "joy-it_sbc-irc01/joy_it_sbc_irc01_all", {"ir": 0}, 120),
    "nec_joyit_enter": spec(NEC + "joy-it_sbc-irc01/joy_it_sbc_irc01_enter_no_repeat", {"ir": 0}, 120),
    "nec_matsui_power": spec(NEC + "hama_8in1/tv_matsui_0001/tv_matsui_0001_button_power_hold_3x", {"ir": 6}, 120,
                             sigrok="ir_nec:ir=IR Toy IRRX", keep=r"^(Address|Command|Repeat)"),
    "nec_ceiling_light": spec(NEC + "extended/unknown_ceiling_light", {"ir": 0}, 120,
                              sigrok="ir_nec:ir=IR", keep=r"^(Address|Command|Repeat)"),
    "sirc_1": spec("ir/sirc/sirc-1", {"ir": 0}),
    "sirc_2": spec("ir/sirc/sirc-2", {"ir": 0}),
    **{f"rc5_philips_{k}": spec(RC5 + f, {"ir": 1}, sigrok="ir_rc5:ir=IR Toy IRRX", keep=r"^(Address|Command|Toggle)")
       for k, f in (("1", "button1_hold"), ("2", "button2_hold"), ("standby", "button_standby_hold"))},
    **{"rfid_" + c.rsplit("/", 1)[1]: spec(c, {"uart": 1, "tag": 2}, sigrok="em4100:data=RFID", keep=r"^Tag")
       for c in CARDS},
    "can_mcp2515_std": spec(MCP + "msg_222_5bytes", {"can": 2}, 0.5,
                            sigrok="can:can_rx=CAN_RX:nominal_bitrate=125000", keep=r"^(Identifier:|Data byte|CRC-15)"),
    "can_mcp2515_ext": spec(MCP + "extmsg_11223344_7bytes", {"can": 2}, 0.5,
                            sigrok="can:can_rx=CAN_RX:nominal_bitrate=125000", keep=r"^(Full Identifier|Data byte|CRC-15)"),
    "can_nmea2000_boat": spec("can/nmea2000/lowrance_ep_60r_garmin_gps_17x/nmea2000_fuel_flow_gps_snippet", {"can": 0},
                              0.3),
    "ps2_keyboard": spec("ps2/keyboard/ps2_keyboard_asdfgh_no_inhibit", {"clk": 0, "data": 1}, 2),
    "ps2_keyboard_inhibit": spec("ps2/keyboard/ps2_keyboard_asdfgh", {"clk": 3, "data": 2}, 2),
    "dmx_udmx_ramp": spec("dmx512/u_dmx/u-dmx_0-255", {"dmx": 0}, window_ms=(0, 60), **DMX),
    "dmx_ma_dot2_ramp": spec("dmx512/ma_lighting/dot2_0-255", {"dmx": 0}, window_ms=(0, 60), **DMX),
}


def read_sr(path: Path):
    """(samples per second, bytes per sample, raw samples) of a sigrok session file."""
    with zipfile.ZipFile(path) as z:
        kv = dict(re.findall(r"^\s*([\w ]+?)\s*=\s*(.*?)\s*$", z.read("metadata").decode(), re.M))
        num, unit = kv["samplerate"].split()
        base = kv.get("capturefile", "logic-1")
        names = [n for n in z.namelist() if n == base or re.fullmatch(re.escape(base) + r"-\d+", n)]
        names.sort(key=lambda n: 0 if n == base else int(n[len(base) + 1:]))
        return int(float(num) * UNITS[unit.lower()]), int(kv.get("unitsize", 1)), b"".join(z.read(n) for n in names)


def edges(data: bytes, unit: int, bit: int):
    """[(sample, level)] with the level at sample 0 first."""
    lane = data[bit // 8::unit].translate(bytes(i >> (bit % 8) & 1 for i in range(256)))
    out, v, pos = [(0, lane[0])], lane[0], 0
    while (pos := lane.find(bytes([1 - v]), pos)) >= 0:
        v = 1 - v
        out.append((pos, v))
    return out, len(lane)


def extract(dumps: Path, s: dict) -> dict:
    path = dumps / s["src"]
    rate, unit, data = read_sr(path)
    ch, n = {}, 0
    for name, bit in s["channels"].items():
        ch[name], n = edges(data, unit, bit)
    if s["window_ms"]:
        a, b = (round(x * rate / 1000) for x in s["window_ms"])
        ch = {k: [(0, [v for t, v in e if t <= a][-1])] + [(t - a, v) for t, v in e if a < t < b] for k, e in ch.items()}
        n = min(n, b) - a
    idle = s["idle_ms"] and round(s["idle_ms"] * rate / 1000)
    if idle:
        cut, prev, new = 0, 0, {}
        for t in sorted({t for e in ch.values() for t, _ in e} | {n}):
            cut += max(0, t - prev - idle)
            new[t], prev = t - cut, t
        ch, n = {k: [(new[t], v) for t, v in e] for k, e in ch.items()}, new[n]
    out = {"source": "sigrok-dumps/" + s["src"], "commit": COMMIT, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
           "samplerate": rate, "samples": n, "window_ms": s["window_ms"], "idle_max": idle}
    if s["sigrok"]:
        cmd = ["sigrok-cli", "-i", str(path), "-P", s["sigrok"], *(["-A", s["ann"]] if s["ann"] else [])]
        r = subprocess.run(cmd, capture_output=True, text=True, check=True)
        text = [ln.split(": ", 1)[1] for ln in r.stdout.splitlines() if ": " in ln]
        says = [t for t in text if re.search(s["keep"], t)]
        if "Break condition" in says:                  # DMX: the 513 bytes of the first whole packet
            k = says.index("Break condition") + 1
            says = [" ".join(says[k:k + 513])]
        out["sigrok"] = {"decoder": s["sigrok"], "on": "the whole original capture", "says": says}
    out["signals"] = {k: {"first": e[0][1], "gaps": [b[0] - a[0] for a, b in zip(e, e[1:])]} for k, e in ch.items()}
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dumps", type=Path)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    head = subprocess.run(["git", "-C", str(a.dumps), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    if head != COMMIT:
        print(f"{a.dumps} is at {head or 'no commit'}, expected {COMMIT}", file=sys.stderr)
        return 2
    OUT.mkdir(exist_ok=True)
    bad = 0
    for name, s in SPECS.items():
        text = json.dumps(extract(a.dumps, s), separators=(",", ":")).replace(',"', ',\n"') + "\n"
        f = OUT / f"{name}.json"
        if a.check:
            same = f.exists() and f.read_text() == text
            bad += not same
            print("ok     " if same else "DIFFERS", name)
        else:
            f.write_text(text)
            print(f"{len(text):7d} {name}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
