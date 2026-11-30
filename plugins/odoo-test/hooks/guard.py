"""PreToolUse hook: stops the shortcuts around the process. Reads the tool call as JSON on stdin; exit 2 blocks it and the message goes back to the
assistant. The process itself is enforced inside oqa (every command checks the session's phase); this only closes the doors oqa cannot see:
editing its files by hand, reading signed-in cookies, confirming for the user, and running a case script without the runner's evidence checks."""
import json
import re
import sys
from pathlib import Path

for _root in (Path(__file__).resolve().parents[1], Path(__file__).resolve().parents[1] / "skills" / "odoo-test"):
    sys.path.insert(0, str(_root))      # the skill folder, or the plugin that holds it

from oqa import paths  # noqa: E402

OWNED = re.compile(r"/sessions/[^/]+/(state\.json|events\.jsonl|cases\.json|refs\.json|analysis\.json|strategy\.json|strategy\.md|operation_planner\.json|operation_planner\.json|evidence/|report/|logs/)|/workspace\.json$|/knowledge/index\.md$|\.odoo-test\.json$")
SECRET = re.compile(r"/sessions/[^/]+/auth(?:_env)?/|storageState|/credentials", re.I)
# oqa, a path to oqa.py (quoted or not) or -m oqa, then any of the global options (--json, --ws X, --session X) before the command
CONFIRM = re.compile(r"(^|[\s;&|\"'(])(?:[^\s\"']*oqa(?:\.py)?[\"']?|-m\s+oqa)\s+(?:--json\s+|--(?:ws|session)(?:=|\s+)\S+\s+)*"
                     r"(?:confirm|resume|stop|run-more|select\s+(?:--all|--cases))\b")
SCRIPT = re.compile(r"\bpython[\w.]*\s+(?:-\S+\s+)*\S*[/\\]workspaces[/\\][^\s]+[/\\]scripts[/\\]\S+\.py")
SECRET_SHELL = re.compile(r"(sessions[/\\][^\s\"']+[/\\]auth|storageState)", re.I)


def inside_home(path):
    try:
        return Path(path).resolve().is_relative_to(paths.home().resolve())
    except (OSError, ValueError):
        return False


def verdict(call):
    tool, args = call.get("tool_name", ""), call.get("tool_input") or {}
    target = str(args.get("file_path") or args.get("path") or "").replace("\\", "/")
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit") and target and inside_home(target):
        if SECRET.search(target) or OWNED.search(target):
            return "This file belongs to oqa (session state, evidence, workspace or knowledge). Change it with an oqa command, not by hand: oqa knowledge learn, oqa analyze --submit, oqa ask / answer, oqa finish."
    if tool in ("Read", "Grep", "Glob") and target and SECRET.search(target):
        return "Signed-in cookies and passwords are never read: they are used by oqa only."
    if tool in ("Bash", "PowerShell"):
        command = str(args.get("command", ""))
        if CONFIRM.search(command):
            return "Only the user chooses the cases, confirms the strategy and stops or resumes the test: they do it on the dashboard or run the command in their own terminal. Tell them what is waiting, then `oqa wait` in the background."
        if SECRET_SHELL.search(command):
            return "Signed-in cookies and passwords are never read: they are used by oqa only."
        if SCRIPT.search(command):
            return "A case script is run by oqa only: running one directly skips the evidence checks."
    return None


if __name__ == "__main__":
    try:
        message = verdict(json.load(sys.stdin))
    except Exception:
        sys.exit(0)                 # a hook that cannot read its input must not stop the work
    if message:
        print(message, file=sys.stderr)
        sys.exit(2)
