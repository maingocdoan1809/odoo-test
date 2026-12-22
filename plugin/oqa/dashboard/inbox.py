"""The queue between the dashboard and the agent.

A button that needs the AI (analyse a workbook, write recipes, repair a paused case) writes a request file; the agent of the user's
Claude, Codex or agy session takes it with `oqa dashboard next`, runs the matching skill, and answers with `done` or `fail`.
Buttons that need no AI (create a workspace, run, stop, report) never go through here.
"""
import json
import os
import time
from pathlib import Path

from .. import home

# request type -> the skill that handles it
SKILLS = {"bd": "odoo-test:bd", "analyze": "odoo-test:analyze", "answer": "odoo-test:analyze", "start": "odoo-test:start", "repair": "odoo-test:run", "look": "odoo-test:run", "review": "odoo-test:run",
          "chat": "odoo-test:dashboard"}
CHAT_LENGTH = 4000
KEPT_NOTES = 150
NOTES_BYTES = 400_000                                   # the file is cut back to the kept notes when it is larger
AGENT_SEEN_SECONDS = 45
BUSY_SECONDS = 600


def folder() -> Path:
    path = home.require() / "requests"
    path.mkdir(exist_ok=True)
    return path


def heartbeat_file() -> Path:
    return home.require() / "agent.json"


def me() -> str:
    """Which agent runs this command. Empty when its client does not say."""
    return next((os.environ[key] for key in ("OQA_AGENT", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID") if os.environ.get(key)), "")


def beat():
    home.write_json(heartbeat_file(), {"seen": time.time(), "agent": me()})


def other_agent() -> str:
    """Another agent that is listening or in the middle of a request, or ''."""
    mark = home.read_json(heartbeat_file()) or {}
    listening = [mark.get("agent")] if time.time() - (mark.get("seen") or 0) < AGENT_SEEN_SECONDS else []
    working = [r.get("agent") for r in all_requests(50) if r["status"] == "running" and time.time() - r["updated"] < BUSY_SECONDS]
    return next((agent for agent in listening + working if me() and agent and agent != me()), "")


def create(kind, params) -> dict:
    if kind not in SKILLS:
        raise ValueError(f"Unknown request {kind!r}. Requests: {', '.join(SKILLS)}")
    if kind == "chat" and not (isinstance(params.get("text"), str) and 0 < len(params["text"].strip()) <= CHAT_LENGTH):
        raise ValueError(f"A message has 1 to {CHAT_LENGTH} characters")
    request = {"id": home.new_id("r-"), "type": kind, "skill": SKILLS[kind], "params": params, "status": "pending",
               "created": time.time(), "updated": time.time(), "messages": [], "result": None}
    home.write_json(folder() / f"{request['id']}.json", request)
    return request


def load(request_id) -> dict | None:
    return home.read_json(folder() / f"{home.valid_name(request_id)}.json")


def save(request):
    request["updated"] = time.time()
    home.write_json(folder() / f"{request['id']}.json", request)
    return request


def all_requests(limit=30) -> list[dict]:
    """The newest requests, newest first. Ids start with their time, so older files are not read."""
    rows = []
    for path in sorted(folder().glob("r-*.json"), reverse=True):
        request = home.read_json(path)
        if request:
            rows.append(request)
        if len(rows) == limit:
            break
    return sorted(rows, key=lambda r: r["created"], reverse=True)


def take_next() -> dict | None:
    """The oldest pending request, marked running, a message of the user before other work. Also records that an agent is listening."""
    beat()
    pending = sorted((r for r in all_requests(200) if r["status"] == "pending"), key=lambda r: (r["type"] != "chat", r["created"]))
    if not pending:
        return None
    request = pending[0]
    request.update(status="running", agent=me())
    request["messages"].append({"at": time.time(), "text": f"{request['skill']} started", "kind": "step"})
    return save(request)


NOTE_KINDS = ("step", "thought")


def notes_file() -> Path:
    return home.require() / "agent-notes.jsonl"


def notes() -> list[dict]:
    """What the agent said it is doing outside any request, oldest first."""
    return home.read_journal(notes_file())[-KEPT_NOTES:]


def keep_note(text, kind):
    """One line is added at a time, because several tool calls can report at once."""
    path = notes_file()
    if path.is_file() and path.stat().st_size > NOTES_BYTES:
        kept = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in notes())
        path.write_text(kept, encoding="utf-8", newline="\n")
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps({"at": time.time(), "text": text, "kind": kind}, ensure_ascii=False) + "\n")


def note(request_id, text, kind="step"):
    """A line the agent shows on the page: a `step` (what it is doing) or a `thought` (what it noticed or decided). Without a request it is
    kept beside them."""
    if kind not in NOTE_KINDS:
        raise ValueError(f"A note is one of {', '.join(NOTE_KINDS)}")
    beat()              # an agent writing notes is alive
    if not request_id:
        keep_note(text, kind)
        return None
    request = load(request_id)
    request["messages"].append({"at": time.time(), "text": text, "kind": kind})
    return save(request)


def finish(request_id, ok, text="", result=None):
    request = load(request_id)
    beat()
    request.update(status="done" if ok else "failed", result=result)
    request["messages"].append({"at": time.time(), "text": text or ("done" if ok else "failed"), "kind": "step"})
    return save(request)


def agent_seen() -> float | None:
    return (home.read_json(heartbeat_file()) or {}).get("seen")


def agent_busy(requests) -> bool:
    """An agent is in the middle of a request: it is not listening now, and takes the next one when it is done."""
    return any(r["status"] == "running" and time.time() - r["updated"] < BUSY_SECONDS for r in requests)


def agent_connected() -> bool:
    seen = agent_seen()
    return bool(seen) and time.time() - seen < AGENT_SEEN_SECONDS
