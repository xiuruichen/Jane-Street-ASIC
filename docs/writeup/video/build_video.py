#!/usr/bin/env python3
"""Render the film of the write-up from the recorded pins in site/live_reload.json.

    python docs/writeup/video/build_video.py lyrebird.mp4            (needs ffmpeg, playwright and a network)
    python docs/writeup/video/build_video.py still.png --at 20       (one frame)

The sound track is the audio that engine 0 sends in that run: decoded from its three I2S pins and repeated."""
import argparse
import base64
import json
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent), str(ROOT / "sw")]
from build_live_reload import END, SHOWN, changes, data, sound   # noqa: E402
from lyrebird.asm import assemble                                # noqa: E402

FPS = 30
PARTS = 3                                   # browsers that render at the same time
FILES = {"flexray": "flexray_tx", "ethernet": "ethernet_tx", "ws2812": "ws2812_tx", "dmx512": "dmx512_tx", "usbpd": "usbpd_bmc_tx"}


def film_data():
    nets = {n: changes(n) for n in ("bclk", "ws", "sd", "p", "n")}
    swaps = []
    for s in data["swaps"]:
        label, width, check = SHOWN[s["name"]]
        begin, stop = s["span"][1:]
        pins = [n for n in "pn" if any(begin < t < stop for t, _ in nets[n])]       # one pin, or a differential pair
        first = min(next(t for t, _ in nets[n] if begin < t < stop) for n in pins)
        prog = assemble((ROOT / "sw/firmware" / (FILES[s["name"]] + ".pasm")).read_text(encoding="utf-8"))
        swaps.append({"span": s["span"], "label": label, "check": check, "width": width, "pins": pins, "view": first - width // 20,
                      "program": len(prog.words)})
    edges = sorted(t for n in ("bclk", "ws", "sd") for t, _ in nets[n][1:])
    blind = HERE / "blind.json"
    return {"end": END, "nets": nets, "swaps": swaps, "edges": edges, "sound": sound(),
            "blind": json.loads(blind.read_text(encoding="utf-8")) if blind.exists() else None}


def sound_track(path, start, stop, total):
    """480 Hz and 720 Hz both repeat every 200 samples, so whole multiples of 200 join without a click."""
    pcm = [(l, r) for _, l, r in sound()]
    loop = pcm[:len(pcm) // 200 * 200]
    with wave.open(str(path), "wb") as f:
        f.setnchannels(2), f.setsampwidth(2), f.setframerate(48_000)
        out = bytearray()
        for i in range(int(total * 48_000)):
            t = i / 48_000
            g = 0.05 * max(0, min(1, (t - start) / 1.0, (stop - t) / 0.02))
            l, r = loop[i % len(loop)]
            out += struct.pack("<hh", int(l * g), int(r * g))
        f.writeframes(out)


ap = argparse.ArgumentParser()
ap.add_argument("out", type=Path)
ap.add_argument("--at", type=float, nargs="*")
ap.add_argument("--part", type=int, help="used by the script itself: render only this part, without sound")
args = ap.parse_args()
with sync_playwright() as p:
    page = p.chromium.launch(channel="chrome").new_page(viewport={"width": 1920, "height": 1080})
    page.goto((HERE / "video.html").as_uri())
    page.evaluate("d => { window.D = d; }", film_data())
    jpg = base64.b64encode((HERE / "layout.jpg").read_bytes()).decode()
    page.evaluate("async s => { const i = new Image(); i.src = 'data:image/jpeg;base64,' + s; await i.decode(); D.img = i; }", jpg)
    fonts = page.evaluate("async () => { await Promise.all(['500 40px Geist', '400 40px \\'Geist Mono\\''].map(f => document.fonts.load(f))); return document.fonts.check('500 40px Geist'); }")
    if not fonts:
        sys.exit("the fonts did not load (Google Fonts, needs a network)")
    total = page.evaluate("total()")

    def frame(t, kind="image/jpeg"):
        url = page.evaluate("([t, k]) => { draw(t); return c.toDataURL(k, 0.95); }", [t, kind])
        return base64.b64decode(url.split(",", 1)[1])

    if args.at:
        for t in args.at:
            out = args.out if len(args.at) == 1 else args.out.with_stem(f"{args.out.stem}-{t:g}")
            out.write_bytes(frame(t, "image/png"))
        sys.exit()
    if args.part is not None:
        n = int(total * FPS)
        ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(FPS), "-i", "-",
                               "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", str(args.out)], stdin=subprocess.PIPE)
        for i in range(n * args.part // PARTS, n * (args.part + 1) // PARTS):
            ff.stdin.write(frame(i / FPS))
        ff.stdin.close()
        sys.exit(ff.wait())
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    parts = [subprocess.Popen([sys.executable, __file__, str(tmp / f"{k}.mp4"), "--part", str(k)], stdout=subprocess.DEVNULL) for k in range(PARTS)]
    if any([p.wait() for p in parts]):
        sys.exit("a part failed")
    sound_track(tmp / "sound.wav", 5.5, 33.5, total)
    (tmp / "list").write_text("".join(f"file '{k}.mp4'\n" for k in range(PARTS)))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-i", str(tmp / "list"), "-i", str(tmp / "sound.wav"), "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(args.out)], check=True)
print(args.out, f"{total} s", args.out.stat().st_size, "bytes")
