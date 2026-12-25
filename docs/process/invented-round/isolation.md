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
