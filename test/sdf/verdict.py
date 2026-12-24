"""Read one simulation log. usage: verdict.py LOG pass|fail"""
import collections
import re
import sys
from pathlib import Path

text = Path(sys.argv[1]).read_text(errors="replace")
result = re.search(r"^RESULT clocks=(\d+) mismatches=(\d+) period=(\d+)", text, re.M)
# Every error or warning except a fired check concerns the source or the annotation.
other = collections.Counter(re.findall(r"(?:ERROR|WARN)\*\* (?:now \d+ )?\[(\d+)\]", text))
fired = other.pop("566", 0)
where = collections.Counter(re.findall(r"\[566\] timing violation in (\S+)", text))
kinds = collections.Counter(re.findall(r"^\s*\$(setup|hold|recovery|removal|width|period)\(", text, re.M))
first = re.search(r"now (\d+) \[566\]", text)
print(f"{Path(sys.argv[1]).parent}/{Path(sys.argv[1]).name}:", result[0] if result else "NO RESULT")
print("  " + (re.search(r"^MEMORY.*", text, re.M) or [""])[0])
print(f"  annotation messages: {dict(other) or 'none'}; timing checks fired: {fired} {dict(kinds) if fired else ''}")
if fired:
    print(f"  first at {first[1]} ps; cells: {len(where)}, most often {where.most_common(4)}")
for m in re.findall(r"^MISMATCH.*", text, re.M)[:2]:
    print("  " + m)
clean = bool(result) and not fired and result[2] == "0"
ok = bool(result) and not other and clean == (sys.argv[2] == "pass")
print("  " + ("PASS" if ok else "FAIL") + (" (a failure was expected)" if sys.argv[2] == "fail" else ""))
sys.exit(not ok)
