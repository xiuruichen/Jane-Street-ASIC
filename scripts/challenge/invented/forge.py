"""Runs the inventor and the second reader of each protocol and the checks between them.

    python forge.py LAB_DIR ID [ID ...]

LAB_DIR lies outside every repository and home folder. Each session starts in its own folder LAB_DIR/<id>/inventor or
LAB_DIR/<id>/reader, with file tools only, confined to that folder. A protocol that passes every check is copied to
LAB_DIR/sealed/<id>. LAB_DIR/<id>/history.jsonl records each turn. Two protocols are worked on at a time. A second start
goes on where the first one stopped.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOCS = HERE.parents[2] / "docs/process/invented-round"
MODEL = "claude-opus-5-6"
FLAGS = ["--safe-mode", "--restricted", "--strict-mcp-config", "--tools", "Read,Write,Edit", "--permission-mode",
         "acceptEdits", "--permission-prompts", "none", "--model", MODEL, "--output-format", "json"]
MAX_REPAIRS = 8
GRID = json.loads((DOCS / "grid.json").read_text(encoding="utf-8"))
STOP = threading.Event()

FIRST = "Read brief.md in this folder and do what it says. Nobody can answer questions, so decide for yourself. " \
        "End with a short summary."
COMPARE = """judge.py, the test, is now in your folder. Compare it with sheet.md rule by rule, all numbers included, and \
write `contradictions.md`. List only real defects:
(a) a device that follows the sheet, anywhere in its allowed ranges, could be refused by the test;
(b) the test enforces a rule that the sheet does not state, or uses another number;
(c) the test's own peer breaks a rule or a time of the sheet;
(d) the test accepts a device that breaks an important rule of the sheet;
(e) the sheet leaves open something that a device builder has to know;
(f) the protocol is a published one, renamed or slightly changed (name it).
Give each defect a number, quote both places, and say what goes wrong. Ignore style. Think each one through before you \
list it, and drop it if it does not hold. If nothing is left, the file consists of the single word NONE."""


def row_text(pid):
    row = next(r for r in GRID["rows"] if r["id"] == pid)
    lines = [f"- **{k}:** {GRID['legend'][k][row[k]]}" for k in GRID["legend"]]
    return "# Properties that this protocol must have\n\n" + "\n".join(lines) + "\n"


class Work:
    def __init__(self, lab, pid):
        self.pid, self.dir = pid, lab / pid
        self.inv, self.rd, self.sealed = self.dir / "inventor", self.dir / "reader", lab / "sealed" / pid
        self.state_file = self.dir / "state.json"
        self.state = json.loads(self.state_file.read_text()) if self.state_file.exists() else {"repairs": 0}

    def note(self, **kw):
        with open(self.dir / "history.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **kw}) + "\n")
        print(self.pid, *(f"{k}={str(v)[:150]!r}" for k, v in kw.items()), flush=True)

    def save(self, **kw):
        self.state.update(kw)
        self.state_file.write_text(json.dumps(self.state))

    def ask(self, role, prompt):
        """One turn of a session, a new one or the role's own."""
        cwd, key = {"inventor": self.inv, "reader": self.rd}[role], f"{role}_session"
        cmd = [shutil.which("claude"), "-p", *FLAGS]
        if key in self.state:
            cmd += ["--resume", self.state[key]]
        env = {**os.environ, "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
        attempt = 0
        while attempt < 8:
            if STOP.is_set():
                raise SystemExit
            t = time.time()
            p = subprocess.run(cmd, cwd=cwd, input=prompt, capture_output=True, text=True, encoding="utf-8", env=env)
            try:
                r = json.loads(p.stdout)
            except ValueError:
                r = {"is_error": True, "result": (p.stdout + p.stderr)[-500:]}
            if not r.get("is_error"):
                self.save(**{key: r["session_id"]})
                self.note(turn=role, seconds=round(time.time() - t), out_tokens=r.get("usage", {}).get("output_tokens"),
                          denied=len(r.get("permission_denials", [])), said=r["result"][:300])
                return
            self.note(turn=role, error=r.get("result"))
            if "limit" in str(r.get("result")):          # usage limit of the account: wait, it is no fault of the session
                time.sleep(600)
                continue
            time.sleep(60 * 2 ** min(attempt, 4))
            attempt += 1
        raise RuntimeError("the session keeps failing")

    def validate(self, reader=False):
        box = self.dir / "check"
        shutil.rmtree(box, ignore_errors=True)
        box.mkdir()
        for n in ("sheet.md", "judge.py", "reference.py"):
            if (self.inv / n).exists():
                shutil.copy(self.inv / n, box)
        if reader:
            if (self.rd / "reader_ref.py").exists():
                shutil.copy(self.rd / "reader_ref.py", box)
        p = subprocess.run([sys.executable, str(HERE / "validate.py"), str(box), *(["--reader"] if reader else [])],
                           capture_output=True, text=True, encoding="utf-8")
        text = (p.stdout + p.stderr[-1500:])[:6000]
        self.note(check="reader" if reader else "inventor", ok=p.returncode == 0, text=text[:1500])
        return p.returncode == 0, text

    def repair(self, text):
        """Another turn of the inventor, then the checks, until they pass."""
        while True:
            if self.state["repairs"] >= MAX_REPAIRS:
                raise Discard(f"checks still fail after {MAX_REPAIRS} repairs")
            self.save(repairs=self.state["repairs"] + 1)
            self.ask("inventor", text + "\n\nRepair the files. Keep sheet.md, judge.py and reference.py in agreement. "
                     "Do not weaken the test only to silence the checker.")
            ok, out = self.validate()
            if ok:
                return
            text = "The checker says:\n\n" + out

    def run(self):
        if self.sealed.exists() or "discarded" in self.state:
            return
        limits = (DOCS / "limits.md").read_text(encoding="utf-8").split("## Where the numbers come from")[0]
        for folder, brief in ((self.inv, "inventor-brief.md"), (self.rd, "reader-brief.md")):
            if f"{folder.name}_session" not in self.state:   # a first turn that was cut off leaves nothing behind
                shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copy(DOCS / brief, folder / "brief.md")
            for n in ("wires.py", "softbench.py"):
                shutil.copy(HERE / n, folder)
        (self.inv / "limits.md").write_text(limits, encoding="utf-8")
        (self.inv / "row.md").write_text(row_text(self.pid), encoding="utf-8")
        try:
            if "inventor_session" not in self.state:
                self.ask("inventor", FIRST)
            ok, out = self.validate()
            if not ok:
                self.repair("The checker says:\n\n" + out)
            self.read()
        except Discard as e:
            self.save(discarded=str(e))
            self.note(discarded=str(e))

    def read(self):
        fresh = "reader_session" not in self.state
        while True:
            shutil.copy(self.inv / "sheet.md", self.rd)
            defects = None
            if fresh:
                self.ask("reader", FIRST)
                fresh = False
            for _ in range(4):
                ok, out = self.validate(reader=True)
                if ok:
                    break
                (self.rd / "dispute.md").unlink(missing_ok=True)
                self.ask("reader", "sheet.md is in its current version. The test refused your device:\n\n" + out +
                         "\n\nRead sheet.md again. If your device departs from it, repair reader_ref.py. If the sheet is on "
                         "your side, or can be read both ways, write dispute.md with the passage and your reading.")
                if (self.rd / "dispute.md").exists():
                    defects = "The second reader built a device from the sheet alone. The test refused it, and the reader " \
                              "disputes that:\n\n" + (self.rd / "dispute.md").read_text(encoding="utf-8")
                    break
            else:
                defects = "A second reader built a device from the sheet alone, and the test keeps refusing it. Make the " \
                          "sheet clearer where it can be misread, or repair the test. The last output was:\n\n" + out
            if defects is None:
                shutil.copy(self.inv / "judge.py", self.rd)
                (self.rd / "contradictions.md").unlink(missing_ok=True)
                self.ask("reader", COMPARE)
                f = self.rd / "contradictions.md"
                text = f.read_text(encoding="utf-8").strip() if f.exists() else "no file"
                self.note(contradictions=text[:3000])
                if re.fullmatch(r"\W*NONE\W*", text):
                    break
                defects = "A second reader compared the sheet with the test and lists these defects. Repair each one that is " \
                          "real. For one that is not, make the sheet clear enough that nobody can think so:\n\n" + text
            self.repair(defects)
        for n in ("sheet.md", "judge.py", "reference.py"):
            assert (self.dir / "check" / n).read_bytes() == (self.inv / n).read_bytes(), "a file changed after its check"
        tmp = self.sealed.with_suffix(".tmp")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        for n in ("sheet.md", "judge.py", "reference.py"):
            (tmp / n).write_bytes((self.inv / n).read_bytes().replace(b"\r\n", b"\n"))
        (tmp / "reader_ref.py").write_bytes((self.rd / "reader_ref.py").read_bytes().replace(b"\r\n", b"\n"))
        tmp.rename(self.sealed)
        self.note(done="ready to seal", repairs=self.state["repairs"])


class Discard(Exception):
    pass


def main():
    lab = Path(sys.argv[1])

    def one(pid):
        try:
            Work(lab, pid).run()
        except Exception as e:
            print(pid, "STOPPED", repr(e), flush=True)

    with ThreadPoolExecutor(int(os.environ.get("JOBS", 2))) as ex:
        list(ex.map(one, sys.argv[2:]))


if __name__ == "__main__":
    main()
