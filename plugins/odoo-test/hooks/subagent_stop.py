"""SubagentStop hook: an agent finished a turn. The agents of an oqa session carry a marker [oqa:d-0012/exec-3] in the prompt or message they were given: the last marker in
the agent's transcript names which oqa agent this was, and the hook records 'agent_idle'. oqa next settles it from there even if the coordinator forgets to report. It never
blocks: it only writes down what happened."""
import json
import os
import re
import sys
from pathlib import Path

for _root in (Path(__file__).resolve().parents[1], Path(__file__).resolve().parents[1] / "skills" / "odoo-test"):
    sys.path.insert(0, str(_root))      # the skill folder, or the plugin that holds it

from oqa import events, paths  # noqa: E402
from oqa.state import Session  # noqa: E402

MARKER = re.compile(r"\[oqa:(d-\d+)/([\w-]+)\]")


def record(event):
    transcript = event.get("agent_transcript_path") or ""
    if not transcript or not os.path.isfile(transcript):
        return None
    found = MARKER.findall(Path(transcript).read_text(encoding="utf-8", errors="ignore"))
    if not found:
        return None
    ws, session_id = paths.resolve_session(os.environ.get(paths.WS_ENV), os.environ.get(paths.SESSION_ENV))
    session = Session(ws, session_id)
    if session.state()["phase"] == "DONE":
        return None
    directive, agent = found[-1]
    events.append(session.dir, "agent_idle", agent=agent, directive=directive)
    return agent


if __name__ == "__main__":
    try:
        record(json.load(sys.stdin))
    except Exception:
        pass
    sys.exit(0)
