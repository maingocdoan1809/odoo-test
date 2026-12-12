"""PreToolUse guard (Claude Code / AGY / Codex):
1. Block destructive Odoo database commands (dropdb/createdb/pg_restore/DROP DATABASE/web/database/*).
2. Keep read-only agents (`oqa-advisor`, `oqa-reviewer`) strictly read-only.
3. Restrict `oqa-case` writes to mailbox reply files (never edit repository files).
Pure stdlib (< 15ms); unexpected errors fail open so a hook never breaks a session.
"""
import json
import re
import sys
from pathlib import Path

EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "edit_file", "write_file",
              "replace_file_content", "write_to_file", "multi_replace_file_content"}
SHELL_TOOLS = {"Bash", "run_command"}
READONLY_AGENTS = {"oqa-advisor", "oqa-reviewer"}

DB_DANGER = re.compile(
    r"(?:^|[\s;&|(])(?:dropdb|createdb|pg_restore)\b"
    r"|\b(?:drop|create)\s+database\b"
    r"|/web/database/(?:drop|create|duplicate|restore|manager)\b",
    re.I,
)
BASH_WRITE = re.compile(
    r"(?:^|[\s;&|(])(?:rm|mv|cp|mkdir|touch|chmod|tee|sed\s+-i|git\s+(?:commit|push|reset|checkout|merge|rebase|clean))(?:\s|$)"
    r"|[^>&0-9]>{1,2}\s*[^&\s]"
)


def _deny(reason):
    payload = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }
    print(json.dumps(payload, ensure_ascii=False))
    sys.exit(0)


def check_event(data):
    """Return a denial reason string if the tool call violates oqa safety rules, else None."""
    tool = data.get("tool_name") or data.get("tool") or ""
    tin = data.get("tool_input") or data.get("input") or {}
    if not isinstance(tin, dict):
        tin = {}
    agent = str(data.get("agent_type") or data.get("subagent_name") or data.get("agent") or "").strip().lower()
    cmd = str(tin.get("command") or tin.get("CommandLine") or "")
    target = str(tin.get("file_path") or tin.get("Path") or tin.get("TargetFile") or tin.get("notebook_path") or "")

    # 1. Hard DB lifecycle guard for every agent (CLAUDE.md / AGENTS.md environment rule)
    if tool in SHELL_TOOLS and DB_DANGER.search(cmd):
        return "Blocked by oqa PreToolUse guard: never create, drop, duplicate, or restore an Odoo database."

    # 2. Read-only enforcement for oqa-advisor and oqa-reviewer
    if agent in READONLY_AGENTS:
        if tool in EDIT_TOOLS:
            return f"Blocked by oqa PreToolUse guard: {agent} is read-only and cannot edit files."
        if tool in SHELL_TOOLS and BASH_WRITE.search(cmd):
            return f"Blocked by oqa PreToolUse guard: {agent} is read-only and cannot run write shell commands."

    # 3. Keep the legacy reply.txt and the current per-turn reply-NN.txt names.
    if agent == "oqa-case" and tool in EDIT_TOOLS and target:
        p = Path(target.replace("\\", "/"))
        if not (p.parent.name == "mail" and re.fullmatch(r"reply(?:-[0-9]{2,})?\.txt", p.name)):
            return f"Blocked by oqa PreToolUse guard: oqa-case may only write mailbox reply files ({target!r})."

    return None


def main():
    raw = sys.stdin.read().strip()
    if not raw:
        return
    reason = check_event(json.loads(raw))
    if reason:
        _deny(reason)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit(0)
