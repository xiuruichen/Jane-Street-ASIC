"""Reads the transcripts of all inventors and second readers and counts what must not be there.

    python check_sessions.py LAB_DIR TRANSCRIPTS_DIR        (TRANSCRIPTS_DIR: Claude's projects folder)
"""
import collections
import json
import re
import sys
from pathlib import Path

lab, projects = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
WORDS = re.compile(r"lyrebird|polyglot|jane.?street|tiny.?tapeout|\bpasm\b|bit-engine", re.I)
slug = re.sub(r"[^A-Za-z0-9]", "-", str(lab))
tools, outside, words, models, sessions = collections.Counter(), [], [], collections.Counter(), 0
for folder in sorted(projects.glob(slug + "-p[0-9][0-9]-*")):
    own = lab / folder.name[len(slug) + 1:][:3] / folder.name.rsplit("-", 1)[1]
    for f in folder.glob("*.jsonl"):
        sessions += 1
        text = f.read_text(encoding="utf-8")
        words += [(folder.name, m.group()) for m in WORDS.finditer(text)]
        for line in text.splitlines():
            entry = json.loads(line)
            m = entry.get("message") if entry.get("type") in ("assistant", "user") else None
            if not isinstance(m, dict):
                continue
            if m.get("role") == "assistant":
                models[m.get("model")] += 1
            for c in m.get("content") if isinstance(m.get("content"), list) else []:
                if c.get("type") == "tool_use":
                    tools[c["name"]] += 1
                    path = c["input"].get("file_path", "")
                    if not (own / path).resolve().is_relative_to(own):
                        outside.append((folder.name, c["name"], path))
print(sessions, "sessions (one that met the usage limit counts too), tools", dict(tools), "models", dict(models))
print("file calls outside the session's folder:", outside)
print("words of this project:", collections.Counter(words))
