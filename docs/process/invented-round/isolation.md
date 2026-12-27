# How the sessions were kept apart, and how that was checked

All checks were made on Dec 25, 2026 (UTC), before the first protocol was invented, except where noted.

## Inventors and second readers

[`forge.py`](../../../scripts/challenge/invented/forge.py) starts each session as `claude -p` in its own empty folder, two sessions at a time, with

```
--safe-mode --restricted --strict-mcp-config --tools Read,Write,Edit
--permission-mode acceptEdits --permission-prompts none --model claude-opus-5-6
```

and with automatic memory switched off. They have no shell, no network, no MCP server and no subagents.

A probe session with the same flags was asked to list everything in its context and to try forbidden reads:

- **Tools:** Read, Write and Edit. Nothing else.
- **Project rules, user rules, memory, git status:** none was in its context.
- **Reading the user's own rules file and the folder of the earlier blind round:** both refused, "path outside the working directory".
- **What it could still see:** the account's e-mail address, the Windows user name and the names of folders in its own path.

The first place chosen for the folders failed this probe. It lay inside the home folder, which is itself a git repository, and the git status shown to the session contained two folder names of this project. The folders were moved to a place outside every repository, and the probe was repeated there before any inventor started.

The files that a session gets are written by the script: the brief, the wire limits without their sources, one row of the grid, `wires.py` and `softbench.py`. The later messages to a session are the raw output of `validate.py`, or the text written by the second reader. The organiser adds nothing to them.

## Author

The author needs a shell to run the assembler and the model, so a file rule alone cannot confine it. Two things are used:

- [`author-settings.json`](author-settings.json) refuses reads of the home folder and of the inventors' folders, all network tools, WSL, git and subagents. A probe with these settings confirmed that a read of the home folder, `git status` and a listing of the home folder were refused and that Python runs.
- Python could still open other files. For this reason the whole session log is kept, and [`search_log.py`](../../../scripts/challenge/invented/search_log.py) lists every tool call that names a path outside the author's folder. The result is published with the scores.

The author's folder holds no rules file that loads by itself. The start message tells the session to read [`author-brief.md`](author-brief.md), which lies there as `brief.md`.

## After the last protocol, before the seal (Dec 26, 2026)

- **Transcripts:** [`check_sessions.py`](../../../scripts/challenge/invented/check_sessions.py) read all 181 session transcripts of inventors and second readers. Only Read (710), Write (365) and Edit (732) were called, no call named a file outside the session's own folder, and no transcript contains a name from this project. All sessions ran on `claude-opus-5-6`.
- **Protocols:** 50 were invented, one for each row of the grid. All 50 passed every check of the procedure and are sealed. None was discarded.
- **Repairs before the seal:** 6 protocols needed none, 35 needed one, 6 two, 2 three and 1 four. The number for each protocol is in [`seal.json`](seal.json).
- **Test bench of the chip:** each test was also run once against the chip model without firmware. All 50 tests ran without an error of the bench and gave a fail, as they must.
- **Draw round:** the round named first in the procedure (35139412) passed before the seal, because the sessions stopped several times at a usage limit of the account. The rule in the procedure for this case gives the round in `seal.json`. A usage limit is not a reason to discard, so the seal waited for the last protocol.
- **What the organiser saw:** the organiser has read sheets and readers' notes before the seal, to compare them with the grid and with published protocols. No sheet or test was edited or discarded by the organiser.
- **Log search:** a last test with planted calls showed that `search_log.py` missed three ways to find the home folder (`expanduser`, `Path.home()`, environment variables). It then listed all nine planted calls and none of the three harmless ones. This was changed after the seal and before any author started.

## After the seal, before the author (Dec 26 and 27, 2026)

- **Tests encrypted while the author works.** All sealed files, the inventors' and readers' folders, their transcripts and every copy were packed into one encrypted archive, and the readable copies were removed after the draw and before the author started. The author's session runs under the same Windows account, so this is not a wall: a session that looked for the archive and its key could open it. That would take explicit commands, which the log search looks for. The archive is opened only while the author's session is stopped.
- **Log search extended.** Planted calls showed that `search_log.py` missed bare roots (`Path("/")`, `ls /`), other spellings of a path and `openssl`. It now lists all twenty planted calls and none of six harmless ones. With `--sealed` it also searches the whole log, outputs included, for lines of the sealed tests and devices.
- **What stayed readable.** The organiser's own session log quotes 248 lines of the sealed files. 45 of them belong to seven tests (p01, p03, p17, p19, p23, p30, p35), the others almost all to sheets. The log lies in the home folder, which the author's settings refuse to its file tools; its Python could still have opened it, and the log search looks for that. It was not altered.
- **Pilot.** The whole chain ran once with an unsealed pilot protocol, p00, in a folder of its own: submission, verdict, feedback, continued session, repair, replay on the RTL and on the netlist of `v6-closes`, log search. The first pilot sheet was a stub of one letter. The author said so, handed in an empty submission that failed, and wrote a passing one after the sheet was completed.
