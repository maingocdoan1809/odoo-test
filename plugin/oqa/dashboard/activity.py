"""What a tool call of the agent is, in words for the chat of the page. Claude Code sends each one to `oqa dashboard hook`.

Only the agent that listens to the dashboard is shown, and only what it says about its work: the description of a command and the name of a
file, never the command itself or what is in the file."""
import re
import time
from pathlib import PurePath

from .. import home
from . import inbox

LISTENED_SECONDS = 600
LONGEST = 2000
OWN = re.compile(r"\boqa dashboard (note|next|done|fail|status|watch)\b")          # talking to the page is not work to show on it


def describe(event) -> tuple[str, str] | None:
    """(kind, text) for a hook event, or None when there is nothing to show."""
    if event.get("hook_event_name") == "Stop":
        said = (event.get("last_assistant_message") or "").replace("**", "").strip()
        return ("answer", said if len(said) <= LONGEST else said[:LONGEST].rstrip() + "…") if said else None
    tool, given = event.get("tool_name"), event.get("tool_input") or {}
    if tool in ("Bash", "Agent"):
        said = str(given.get("description") or "").strip()
        return ("step", said) if said and not (tool == "Bash" and OWN.fullmatch(_first(given.get("command")))) else None
    if tool == "Skill":
        return "step", f"Dùng skill {given.get('skill', '')}".strip()
    name = PurePath(str(given.get("file_path") or "").replace("\\", "/")).name
    return ("step", f"{'Đọc' if tool == 'Read' else 'Sửa'} {name}") if name and tool in ("Read", "Edit", "Write") else None


def _first(command):
    """`oqa dashboard note` of a command that does nothing else."""
    text = str(command or "").strip()
    found = OWN.match(text)
    return found.group(0) if found and not re.search(r"[;&|\n]", re.sub(r"\"[^\"]*\"|'[^']*'", "", text)) else ""


def record(event) -> bool:
    """Keep the event for the page when it comes from the agent that listens. True when it was kept."""
    mark = home.read_json(inbox.heartbeat_file()) or {}
    if not event.get("session_id") or event["session_id"] != mark.get("agent") or time.time() - (mark.get("seen") or 0) > LISTENED_SECONDS:
        return False
    said = describe(event)
    if said:
        inbox.keep_note(said[1], said[0])
    return bool(said)
