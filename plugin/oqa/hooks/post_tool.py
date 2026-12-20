"""PostToolUse audit logger (Claude Code / AGY / Codex):
Appends a lightweight 1-line JSONL entry to `<OQA_HOME>/hook_audit.log` whenever an `oqa` CLI command runs.
Pure stdlib (< 10ms); never blocks.
"""
import json
import os
import re
import sys
import time
from pathlib import Path

_OQA_CMD = re.compile(r"(?:^|[\s/\\\"'])(?:oqa(?:\.cmd)?|python[3]?\s+-m\s+oqa)\s+", re.I)


def _oqa_home():
    env = os.environ.get("OQA_HOME")
    return Path(env).expanduser() if env else Path.home() / ".odoo-test-v2"


def record_event(data, *, home=None):
    tool = data.get("tool_name") or data.get("tool") or ""
    tin = data.get("tool_input") or data.get("input") or {}
    cmd = str((tin.get("command") or tin.get("CommandLine") or "") if isinstance(tin, dict) else "").strip()
    if not cmd or not _OQA_CMD.search(cmd):
        return None
    resp = data.get("tool_response") or data.get("output") or {}
    exit_code = resp.get("exit_code") if isinstance(resp, dict) else None
    entry = {
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "tool": tool,
        "agent": str(data.get("agent_type") or data.get("subagent_name") or "main"),
        "cmd": cmd[:240],
        "exit_code": exit_code,
    }
    log_file = (Path(home) if home else _oqa_home()) / "hook_audit.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def main():
    raw = sys.stdin.read().strip()
    if raw:
        record_event(json.loads(raw))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit(0)
