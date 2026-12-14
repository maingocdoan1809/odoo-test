"""PreToolUse guard (Claude Code / AGY / Codex): block shell commands that create, drop, duplicate or restore an Odoo database.
Pure stdlib (< 15ms); unexpected errors fail open so a hook never breaks a session.
"""
import json
import re
import sys

SHELL_TOOLS = {"Bash", "run_command"}

DB_DANGER = re.compile(
    r"(?:^|[\s;&|(])(?:dropdb|createdb|pg_restore)\b"
    r"|\b(?:drop|create)\s+database\b"
    r"|/web/database/(?:drop|create|duplicate|restore|manager)\b",
    re.I,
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
    cmd = str(tin.get("command") or tin.get("CommandLine") or "")
    if tool in SHELL_TOOLS and DB_DANGER.search(cmd):
        return "Blocked by oqa PreToolUse guard: never create, drop, duplicate, or restore an Odoo database."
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
