#!/usr/bin/env bash
# Starts the author of the invented round, or continues it: start_author.sh AUTHOR_DIR LOG_FILE [SESSION_ID]
# User settings, plugins, hooks, memory and MCP servers are left out. Its rules are brief.md in the folder. No network tools.
set -euo pipefail
log=$(realpath "$2")
cd "$1"
[ -s order.txt ] || { echo "no sheets yet: run draw.py first"; exit 1; }
export CLAUDE_CODE_DISABLE_AUTO_MEMORY=1
echo "Read brief.md in this folder first and follow it. Do every protocol in order.txt. Nobody can answer questions in this session, so decide for yourself. Do not stop before every protocol has a try1 folder. If feedback files are there, work on the repairs." |
  claude -p ${3:+--resume "$3"} --model claude-opus-5-6 --setting-sources project --settings settings.json \
    --strict-mcp-config --tools "Bash,Read,Write,Edit,Glob,Grep" --allowedTools "Bash(python:*)" \
    --permission-mode acceptEdits --permission-prompts none --output-format stream-json --verbose >> "$log"
