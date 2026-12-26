#!/usr/bin/env python3
"""Build the Lyrebird site into site/dist (no framework; needs only `markdown`).

Everything factual is generated from the repo at build time so the site cannot
drift from it: the home page status table and pitch come from README.md, the ISA
and assembler pages from docs/isa.md and docs/pasm.md, the protocol table from
docs/protocols.md, the verification pages from README.md and docs/verification/.
The playground bundles the real `sw/lyrebird` package (plus the unmodified test
bench `sw/tests/fw_helpers.py`, the live reload run `sw/tests/live_swap.py` and every `sw/firmware/*.pasm`) as one zip that
Pyodide unpacks in the browser.

    python site/build.py [--out site/dist]
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import posixpath
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import markdown

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
GH = "https://github.com/xiuruichen/Jane-Street-ASIC"
PAGES_URL = "https://xiuruichen.github.io/Jane-Street-ASIC/"
PYODIDE_VERSION = "0.29.5"
MERMAID_VERSION = "12.4.1"
PYODIDE_BASE = f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE_VERSION}/full/"
MERMAID_URL = f"https://cdn.jsdelivr.net/npm/mermaid@{MERMAID_VERSION}/dist/mermaid.min.js"

# repo path -> page on the site (everything else links to GitHub)
PAGE_FOR = {
    "README.md": "index.html",
    "docs/isa.md": "isa.html",
    "docs/pasm.md": "assembler.html",
    "docs/protocols.md": "protocols.html",
    "docs/verification/mutations.md": "verification-mutations.html",
    "docs/verification/formal.md": "verification-formal.html",
    "docs/verification/gate-level.md": "verification-gates.html",
    "docs/verification/voltage-drop.md": "voltage-drop.html",
    "docs/verification/pin-timing.md": "pin-timing.html",
    "docs/writeup/lyrebird.md": "writeup.html",
    "docs/writeup/timing-history.md": "timing-history.html",
    "docs/writeup/comparison.md": "comparison.html",
    "docs/verification/findings.md": "findings.html",
}
NAV = [("index.html", "Home"), ("writeup.html", "Write-up"), ("isa.html", "ISA"), ("assembler.html", "Assembler"),
       ("protocols.html", "Protocols"), ("verification.html", "Verification"),
       ("live.html", "Live reload"), ("playground.html", "Playground")]


# -- helpers --------------------------------------------------------------------
def sh(*cmd: str) -> str:
    try:
        return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return ""


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def rename(md: str) -> str:
    """Prose 'Polyglot' -> 'Lyrebird'. Code spans, fences and paths are left alone:
    dated records keep the identifiers that were correct when they were written."""
    parts = re.split(r"(```.*?```|`[^`\n]*`)", md, flags=re.S)
    return "".join(p if i % 2 else re.sub(r"\bPolyglot\b", "Lyrebird", p) for i, p in enumerate(parts))


def fix_links(page_html: str, src_rel: str) -> str:
    """Relative links in rendered markdown -> site pages or GitHub."""
    base = posixpath.dirname(src_rel)

    def sub(m: re.Match) -> str:
        url = m.group(1)
        if re.match(r"([a-z]+:|#|//)", url):
            return m.group(0)
        path, _, frag = url.partition("#")
        full = posixpath.normpath(posixpath.join(base, path)) if path else src_rel
        frag = f"#{frag}" if frag else ""
        if full in PAGE_FOR:
            return f'href="{PAGE_FOR[full]}{frag}"'
        kind = "tree" if (ROOT / full).is_dir() or full.endswith("/") else "blob"
        return f'href="{GH}/{kind}/main/{full}{frag}"'

    page_html = re.sub(r'src="img/', 'src="', page_html)       # docs/writeup/img is copied next to the pages
    return re.sub(r'href="([^"]*)"', sub, page_html)


STATUS = {"✅": ("done", "done"), "🚧": ("wip", "in progress"), "⏳": ("planned", "planned")}


def badges(h: str) -> str:
    for ch, (cls, label) in STATUS.items():
        h = h.replace(ch, f'<span class="st {cls}">{label}</span>')
    return h


def gh_slug(text: str, sep: str) -> str:
    """Heading anchors as GitHub makes them, so that one link works in both places."""
    return re.sub(r"[^\w\- ]", "", text).strip().lower().replace(" ", sep)


def render(md: str, src_rel: str, toc: bool = False, ren: bool = True) -> tuple[str, str]:
    m = markdown.Markdown(extensions=["tables", "fenced_code", "toc", "sane_lists"],
                          extension_configs={"toc": {"toc_depth": "2-3", "slugify": gh_slug}})
    out = m.convert(rename(md) if ren else md)
    out = fix_links(out, src_rel)
    out = re.sub(r"<table>", '<div class="tablewrap"><table>', out)
    out = out.replace("</table>", "</table></div>")
    return out, (m.toc if toc else "")


def section(md: str, heading: str) -> str:
    """Body of the '## heading' section of md (up to the next '## ')."""
    m = re.search(rf"^## {re.escape(heading)}[^\n]*\n(.*?)(?=^## |\Z)", md, flags=re.S | re.M)
    if not m:
        raise SystemExit(f"README section not found: {heading}")
    return m.group(1).strip()


def first_table(md: str) -> str:
    lines, out = md.splitlines(), []
    for ln in lines:
        if ln.startswith("|"):
            out.append(ln)
        elif out:
            break
    if not out:
        raise SystemExit("table not found")
    return "\n".join(out)


# -- page shell -----------------------------------------------------------------
META = {}


def page(name: str, title: str, body: str, *, active: str = "", wide: bool = False,
         head: str = "", scripts: str = "", src: str = "") -> None:
    nav = "".join(f'<a href="{h}"{" aria-current=page" if h == active else ""}>{t}</a>' for h, t in NAV)
    edit = f'<a href="{GH}/blob/main/{src}">source: <code>{src}</code></a> &middot; ' if src else ""
    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} - Lyrebird</title>
<meta name="description" content="Lyrebird: a small array of cycle-exact bit engines that speaks any serial protocol as firmware. Jane Street protocol-emulator ASIC entry.">
<link rel="icon" href="data:,">
<link rel="stylesheet" href="style.css">
{head}
</head>
<body>
<header class="top"><div class="bar">
<a class="brand" href="index.html"><svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path d="M3 18c0-6 4-11 9-11 3 0 4 2 4 4 0 3-3 4-5 4 3 0 7-1 8-6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>Lyrebird</a>
<nav>{nav}<a class="ext" href="{GH}">GitHub</a></nav>
</div></header>
<main class="{'wide' if wide else ''}">
{body}
</main>
<footer><div class="bar">
<span>{edit}Built from <a href="{GH}/commit/{META['sha']}"><code>{META['sha'][:7]}</code></a> on {META['date']}.
Every number on this site comes from a file in the repository.</span>
</div></footer>
<script src="sw-register.js"></script>
{scripts}
</body>
</html>
"""
    (OUT / name).write_text(doc, encoding="utf-8", newline="\n")


# -- pages ----------------------------------------------------------------------
def build_home(readme: str) -> None:
    tagline = re.search(r"^\*\*(A small array.*?)\*\*\s*$", readme, flags=re.M).group(1)
    entry = re.search(r"^(Entry to the .*)$", readme, flags=re.M).group(1)
    diff = readme.split("What is different", 1)[1].split("\n## ", 1)[0]
    diff = "What is different" + diff
    mermaid = re.search(r"```mermaid\n(.*?)```", readme, flags=re.S).group(1)
    arch_bullets = section(readme, "Architecture").split("```", 2)[2].strip()
    status_md = first_table(section(readme, "Status at a glance"))
    status_after = section(readme, "Status at a glance").split(status_md, 1)[1].strip().split("\n\n")[0]
    name_note = re.search(r"^> \*\*Name change:\*\*(.*)$", readme, flags=re.M).group(1).strip()

    demo = re.search(r"^!\[(.*?)\]\(docs/writeup/img/live-reload\.svg\)\n\n(.*?)$", readme, flags=re.M)
    demo_h, _ = render(demo.group(2), "README.md")

    tag_h, _ = render(tagline, "README.md")
    entry_h, _ = render(entry, "README.md")
    diff_h, _ = render(diff, "README.md")
    arch_h, _ = render(arch_bullets, "README.md")
    status_h = badges(render(status_md, "README.md")[0])
    after_h, _ = render(status_after, "README.md")
    note_h, _ = render(name_note, "README.md", ren=False)   # the note is about the old name

    body = f"""
<section class="hero">
<h1>Lyrebird</h1>
<div class="lede">{tag_h}</div>
<p class="sub">{entry_h[3:-4] if entry_h.startswith('<p>') else entry_h}</p>
<p class="cta"><a class="btn primary" href="live.html">Five protocols while the music plays</a>
<a class="btn" href="playground.html">Open the playground</a>
<a class="btn" href="writeup.html">Read the write-up</a>
<a class="btn" href="{GH}">Repository</a></p>
<p class="small muted">The playground runs the repository's own golden model and assembler in your browser (Python via Pyodide). Nothing here is a mock-up. The status table below shows what is done and what is not.</p>
</section>

<section>
<h2>One engine plays on while the other is reloaded</h2>
<div class="prose">{demo_h}</div>
<video class="film" src="lyrebird.mp4" poster="film.jpg" controls preload="none" width="1920" height="1080" aria-label="One-minute film of the live reload, recorded from the chip simulation"></video>
<div class="card figure"><img src="live-reload.svg" width="980" height="500" alt="{html.escape(demo.group(1), quote=True)}"></div>
</section>

<section>
<h2>What is different</h2>
<div class="prose">{diff_h}</div>
</section>

<section>
<h2>Architecture</h2>
<figure class="diagram"><pre class="mermaid" id="arch">{html.escape(mermaid)}</pre>
<noscript><p>The diagram needs JavaScript. Source is in the README.</p></noscript></figure>
<div class="prose">{arch_h}</div>
</section>

<section id="status-at-a-glance">
<h2>Status at a glance</h2>
<p class="small muted">Generated from the status table in <a href="{GH}/blob/main/README.md#status-at-a-glance">README.md</a> at build time.</p>
{status_h}
<div class="prose">{after_h}</div>
</section>

<section>
<h2>Naming</h2>
<div class="prose note">{note_h}</div>
</section>
"""
    scripts = f'<script src="{MERMAID_URL}"></script>\n<script src="diagram.js"></script>'
    page("index.html", "A protocol-emulator ASIC", body, active="index.html", scripts=scripts, src="README.md")


def build_doc(name: str, title: str, src_rel: str, active: str, intro: str = "") -> None:
    h, toc = render(read(src_rel), src_rel, toc=True)
    body = f"""<div class="doc"><aside class="toc"><div class="tochead">On this page</div>{toc}</aside>
<article class="prose">{intro}{badges(h)}</article></div>"""
    page(name, title, body, active=active, wide=True, src=src_rel)


def build_protocols(fw_names: set[str]) -> None:
    md = read("docs/protocols.md")
    h, toc = render(md, "docs/protocols.md", toc=True)

    def link(m: re.Match) -> str:
        n = m.group(1)
        stem = n[:-5]
        if stem in fw_names:
            return f'<code>{n}</code> <a class="try" href="playground.html#{stem}" title="open in the playground">run</a>'
        return m.group(0)

    h = re.sub(r"<code>([A-Za-z0-9_]+\.pasm)</code>", link, h)
    h = h.replace('<div class="tablewrap"><table>', '<div class="tablewrap protocols"><table id="ptable">', 1)
    rows = len(re.findall(r"<tr>", h.split('id="ptable"', 1)[1].split("</table>", 1)[0])) - 1
    intro = (f'<p class="muted small">Table generated from <a href="{GH}/blob/main/docs/protocols.md">docs/protocols.md</a> '
             f'({rows} rows). Rows with a <span class="try">run</span> link open that firmware in the playground. '
             f'"pass" means the test in the repo passes on the chip model. The same tests are replayed on the gate-level netlist; none of this is silicon yet.</p>'
             '<p><input id="pfilter" type="search" placeholder="Filter protocols (uart, i2c, usb, ...)" aria-label="Filter protocols"></p>')
    body = f"""<div class="doc"><aside class="toc"><div class="tochead">On this page</div>{toc}</aside>
<article class="prose">{intro}{badges(h)}</article></div>"""
    page("protocols.html", "Protocols", body, active="protocols.html", wide=True,
         scripts='<script src="filter.js"></script>', src="docs/protocols.md")


def build_verification(readme: str) -> None:
    table = first_table(section(readme, "Verification strategy"))
    table_h = badges(render(table, "README.md")[0])
    mut = read("docs/verification/mutations.md")
    mut_line = re.search(r"^Generated by.*$", mut, flags=re.M)
    mut_h = render(mut_line.group(0), "docs/verification/mutations.md")[0] if mut_line else ""
    mut_rows = first_table(mut.split("| # |", 1)[0] + "| # |" + mut.split("| # |", 1)[1])
    mut_rows_h = render(mut_rows, "docs/verification/mutations.md")[0]
    formal = read("docs/verification/formal.md")
    f_tab = formal.split("## Properties", 1)[1]
    f_tab_md = first_table(f_tab[f_tab.index("|"):])
    f_h = badges(render(f_tab_md, "docs/verification/formal.md")[0])
    lock = section(readme, "Verification strategy")
    why = lock.split("\n\n")[0]
    why_h = render(why, "README.md")[0]
    body = f"""
<h1>Verification</h1>
<div class="prose">{why_h}</div>

<section>
<h2>Layers</h2>
<p class="small muted">From the README, generated at build time. Symbols are the README's own status marks.</p>
{table_h}
</section>

<section>
<h2>Lockstep co-simulation</h2>
<div class="prose">
<p>A persistent Verilator process, driven by Hypothesis, runs random pasm programs on the RTL and on the Python model and compares
179 of the model's 206 state elements every clock. The other 27 sit inside the SPI and memory ports and are checked through the pins. Mismatches shrink to a minimal program plus a VCD excerpt.
Code: <a href="{GH}/tree/main/test/lockstep">test/lockstep/</a>; the model side is the same package the
<a href="playground.html">playground</a> runs.</p>
</div>
</section>

<section>
<h2>Mutation testing</h2>
<div class="prose">{mut_h}</div>
{mut_rows_h}
<p><a href="verification-mutations.html">Full mutation page</a> &middot; <a href="{GH}/blob/main/docs/verification/mutations.md">source</a></p>
</section>

<section>
<h2>Formal (SymbiYosys)</h2>
<p class="small muted">Property table from <a href="verification-formal.html">docs/verification/formal.md</a>. Status is whatever that file says today.</p>
{f_h}
<p><a href="verification-formal.html">Full formal page</a> &middot; <a href="{GH}/tree/main/formal">formal/</a></p>
</section>

<section>
<h2>Independent oracles</h2>
<div class="prose"><p>The same AI team wrote the model and the RTL, so firmware is checked against things we did not write:
sigrok decoders, <code>crcmod</code>, Scapy, and in-repo reference decoders (<code>lyrebird.refdec</code>, also used by the playground). See the
<a href="protocols.html">protocol table</a> for the oracle used per program.</p></div>
</section>
"""
    page("verification.html", "Verification", body, active="verification.html", src="README.md")


# -- bundle, firmware, assets ---------------------------------------------------
def parse_fw(path: Path) -> dict:
    src = path.read_text(encoding="utf-8")
    src = re.sub(r'^\s*\.include\s+"([^"]+)"\s*$', lambda m: (path.parent / m.group(1)).read_text(encoding="utf-8"),
                 src, flags=re.M)
    meta = {}
    for ln in src.splitlines():
        m = re.match(r";\s*(Instructions|Engines/pins|Timing|Oracle|Spec)\s*:\s*(.*)$", ln)
        if m:
            meta[m.group(1)] = m.group(2).strip()
    title = ""
    for ln in src.splitlines():
        if ln.startswith(";") and not re.match(r";\s*(Instructions|Engines/pins|Timing|Oracle|Spec)\s*:", ln) \
                and ln.strip(" ;"):
            title = ln.strip(" ;")
            break
    defs = [(m.group(1), m.group(2).strip()) for m in
            re.finditer(r"^\.define\s+(\w+)\s+(-?(?:0[xX][0-9a-fA-F]+|\d+))\s*(?:;.*)?$", src, flags=re.M)]
    return {"name": path.stem, "title": title, "meta": meta, "defines": defs, "source": src}


def build_bundle() -> None:
    skip = {"fuzz.py", "gen_hw.py"}       # fuzz needs hypothesis; gen_hw is a hardware generator
    with zipfile.ZipFile(OUT / "lyrebird-bundle.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted((ROOT / "sw/lyrebird").rglob("*.py")):
            if f.name not in skip and "__pycache__" not in f.parts:
                z.write(f, f"sw/{f.relative_to(ROOT / 'sw').as_posix()}")
        for f in ("fw_helpers.py", "live_swap.py"):
            z.write(ROOT / "sw/tests" / f, f"sw/tests/{f}")
        z.write(HERE / "live_reload.json", "live_reload.json")
        for f in sorted((ROOT / "sw/firmware").glob("*")):
            if f.is_file():
                z.write(f, f"sw/firmware/{f.name}")


def build_firmware_index() -> list[dict]:
    fws = [parse_fw(p) for p in sorted((ROOT / "sw/firmware").glob("*.pasm"))]
    examples = json.loads((HERE / "examples.json").read_text(encoding="utf-8"))
    names = {f["name"] for f in fws}
    bad = set(examples["recipes"]) - names
    if bad:
        raise SystemExit(f"examples.json names unknown firmware: {sorted(bad)}")
    for f in fws:
        f["recipe"] = examples["recipes"].get(f["name"])
    (OUT / "firmware.json").write_text(json.dumps({"default": examples["default"], "firmware": fws}),
                                       encoding="utf-8")
    return fws


def write_sw(files: list[str]) -> None:
    h = hashlib.sha256()
    for f in files:
        h.update(f.encode())
        h.update((OUT / f).read_bytes())
    ver = h.hexdigest()[:12]
    tpl = (HERE / "static/sw.js").read_text(encoding="utf-8")
    (OUT / "sw.js").write_text(tpl.replace("__VERSION__", ver).replace("__FILES__", json.dumps(sorted(files))),
                               encoding="utf-8", newline="\n")


def main() -> None:
    global OUT
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(HERE / "dist"))
    OUT = Path(ap.parse_args().out).resolve()
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    META["sha"] = sh("git", "rev-parse", "HEAD") or "0" * 40
    META["date"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    for f in sorted((HERE / "static").iterdir()):
        if f.is_file() and f.name != "sw.js":
            shutil.copyfile(f, OUT / f.name)
    (OUT / "config.json").write_text(json.dumps({
        "pyodide": PYODIDE_VERSION, "pyodide_base": PYODIDE_BASE, "built_from": META["sha"],
        "built": META["date"]}), encoding="utf-8")

    readme = read("README.md")
    fws = build_firmware_index()
    build_bundle()
    build_home(readme)
    isa_intro = ('<p class="muted small">Rendered from <code>docs/isa.md</code>, the binding executable spec.</p>')
    build_doc("isa.html", "ISA reference", "docs/isa.md", "isa.html", isa_intro)
    build_doc("assembler.html", "Assembler (pasm)", "docs/pasm.md", "assembler.html")
    build_protocols({f["name"] for f in fws})
    build_verification(readme)
    build_doc("verification-mutations.html", "RTL mutation results", "docs/verification/mutations.md",
              "verification.html")
    build_doc("verification-formal.html", "Formal verification", "docs/verification/formal.md",
              "verification.html")
    build_doc("verification-gates.html", "Firmware on the gates", "docs/verification/gate-level.md", "verification.html")
    build_doc("voltage-drop.html", "Voltage drop", "docs/verification/voltage-drop.md", "verification.html")
    build_doc("pin-timing.html", "When can the pins change?", "docs/verification/pin-timing.md", "verification.html")
    build_doc("writeup.html", "Write-up", "docs/writeup/lyrebird.md", "writeup.html")
    build_doc("timing-history.html", "How the layout closed", "docs/writeup/timing-history.md", "writeup.html")
    build_doc("comparison.html", "Compared with PIO and the TI PRU", "docs/writeup/comparison.md", "writeup.html")
    build_doc("findings.html", "Bugs that verification found", "docs/verification/findings.md", "verification.html")
    for f in (ROOT / "docs/writeup/img").glob("*.svg"):
        shutil.copyfile(f, OUT / f.name)
    pg = (HERE / "playground.html").read_text(encoding="utf-8")
    body = pg
    page("playground.html", "Playground", body, active="playground.html", wide=True,
         scripts='<script src="waveform.js"></script>\n<script src="playground.js"></script>')
    page("live.html", "Live reload", (HERE / "live.html").read_text(encoding="utf-8"), active="live.html", wide=True,
         scripts='<script src="waveform.js"></script>\n<script src="live.js"></script>')
    shutil.copyfile(HERE / "live_reload.json", OUT / "live_reload.json")
    (OUT / ".nojekyll").write_text("")
    files = [p.relative_to(OUT).as_posix() for p in OUT.rglob("*") if p.is_file() and p.name != ".nojekyll"]
    write_sw(files)
    print(f"built {len(files)} files into {OUT} (from {META['sha'][:7]})")


OUT: Path

if __name__ == "__main__":
    sys.exit(main())
