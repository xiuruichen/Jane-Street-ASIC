"""Count the words of the answers in docs/process/submission-form.md that have a limit, and check the links into this repository.

A link counts as one word. The exit status is 1 if an answer is too long or a linked file is missing.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
text = (ROOT / "docs/process/submission-form.md").read_text(encoding="utf8")
bad = 0
for title, limit, body in re.findall(r"^## (.+)\n\n<!-- limit (\d+) -->\n((?:>.*\n)+)", text, re.M):
    words = [w for w in re.sub(r"^> ?", "", body, flags=re.M).split() if re.search(r"\w", w)]
    print(f"{len(words):4} of {limit}  {title}")
    bad += len(words) > int(limit)
for path in sorted(set(re.findall(r"/(?:blob|tree)/TAG/([\w./-]*[\w/-])", text))):
    if not (ROOT / path).exists():
        print("missing:", path)
        bad += 1
sys.exit(bool(bad))
