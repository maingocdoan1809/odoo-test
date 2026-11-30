"""PreToolUse hook: stops the shortcuts around the process. Reads the tool call as JSON on stdin; exit 2 blocks it and the message goes back to the
assistant. The process itself is enforced inside oqa (every command checks the session's phase and who is calling); this only closes the doors oqa cannot see:
editing its files by hand, reading signed-in cookies, confirming for the user, running a case script without the runner's evidence checks, starting or messaging an
agent other than the one oqa next issued, and the coordinator doing an executor's work."""
import json
import re
import sys
from pathlib import Path

for _root in (Path(__file__).resolve().parents[1], Path(__file__).resolve().parents[1] / "skills" / "odoo-test"):
    sys.path.insert(0, str(_root))      # the skill folder, or the plugin that holds it

from oqa import paths  # noqa: E402

OWNED = re.compile(r"/sessions/[^/]+/(state\.json|events\.jsonl|cases\.json|refs\.json|analysis\.json|strategy\.json|strategy\.md|operation_planner\.json|agents\.json|directives\.json|flow\.json|claims\.json|evidence/|report/|logs/)|/workspace\.json$|/knowledge/index\.md$|\.odoo-test\.json$")
SECRET = re.compile(r"/sessions/[^/]+/auth(?:_env)?/|storageState|/credentials", re.I)
# oqa, a path to oqa.py (quoted or not) or -m oqa, then any of the global options (--json, --ws X, --session X) before the command
OQA = r"(?:[^\s\"']*oqa(?:\.py)?[\"']?|-m\s+oqa)\s+(?:--json\s+|--(?:ws|session)(?:=|\s+)\S+\s+)*"
CONFIRM = re.compile(r"(^|[\s;&|\"'(])" + OQA + r"(?:confirm|resume|stop|run-more|select\s+(?:--all|--cases))\b")
# what only an executor runs: working a case in the browser, its records, its database picture, its tools, the catalog runner
WORKER = re.compile(r"(^|[\s;&|\"'(])" + OQA + r"(?:live\s+(?:start|act|profile|shot|step|end)|fixture\s+(?:key|ui|ref|apply)|pgadmin\s+shot|tool\s+\S+\s+\S+|planned\s+--cases)\b")
SCRIPT = re.compile(r"\bpython[\w.]*\s+(?:-\S+\s+)*\S*[/\\]workspaces[/\\][^\s]+[/\\]scripts[/\\]\S+\.py")
SECRET_SHELL = re.compile(r"(sessions[/\\][^\s\"']+[/\\]auth|storageState)", re.I)
MARKER = re.compile(r"\[oqa:(d-\d+)/([\w-]+)\]")


def inside_home(path):
    try:
        return Path(path).resolve().is_relative_to(paths.home().resolve())
    except (OSError, ValueError):
        return False


def current_session():
    try:
        from oqa.state import Session

        ws, session_id = paths.resolve_session(None, None)
        return Session.open(ws, session_id) if ws else None
    except Exception:
        return None


def active(session):
    return session is not None and session.state()["phase"] != "DONE" and not session.state().get("stopped")


def issued(session, text):
    """The directive and agent entry a prompt or message carries the marker of, or (None, None)."""
    from oqa import directives

    found = MARKER.search(text or "")
    if not found:
        return None, None
    directive = directives.get(session, found.group(1))
    entry = next((a for a in (directive or {}).get("agents", []) if a.get("agent_id") == found.group(2)), None)
    return directive, entry


def spawn_verdict(args):
    """An Agent call that starts an odoo-test agent must be the one oqa next issued: same prompt, same model, same agent type."""
    from oqa import directives

    prompt, kind = str(args.get("prompt") or ""), str(args.get("subagent_type") or "")
    if not (kind.startswith("odoo-test:") or MARKER.search(prompt)):
        return None
    session = current_session()
    if not active(session):
        return None
    directive, entry = issued(session, prompt)
    if not entry or directive["action"] != "spawn_agent":
        return "An odoo-test agent is started only from a spawn_agent directive of oqa next, with its prompt word for word (it begins with the [oqa:...] marker). Run oqa next and do what it says."
    if directives.sha(prompt) != entry.get("prompt_sha"):
        return f"The prompt differs from the one issued for {entry['agent_id']}. Use the prompt of directive {directive['directive_id']} word for word."
    wanted = entry.get("host", {}).get("claude_code", {})
    if wanted.get("model") and str(args.get("model") or "") != wanted["model"]:
        return f"{entry['agent_id']} runs on model {wanted['model']} (directive {directive['directive_id']}); the call asked for {args.get('model') or 'the default'}."
    if wanted.get("subagent_type") and kind != wanted["subagent_type"]:
        return f"{entry['agent_id']} is a {wanted['subagent_type']} (directive {directive['directive_id']}); the call asked for {kind or 'no type'}."
    return None


def message_verdict(args):
    """A message to an agent of this session must be the one oqa next issued (the field names of SendMessage vary: look at every string)."""
    from oqa import agents, directives

    target = str(args.get("to") or args.get("recipient") or args.get("agent") or "")
    text = "\n".join(str(v) for k, v in args.items() if isinstance(v, str) and k not in ("to", "recipient", "agent", "summary"))
    session = current_session()
    if not active(session) or not target or not agents.get(session, target):
        return None
    directive, entry = issued(session, text)
    if not entry or entry["agent_id"] != target or directive["action"] != "message_agent":
        return f"{target} gets work only from a message_agent directive of oqa next, word for word (it begins with the [oqa:...] marker). Run oqa next and do what it says."
    body = str(args.get("message") or args.get("content") or text)
    if directives.sha(body) != entry.get("prompt_sha"):
        return f"The message differs from the one issued for {target}. Send the text of directive {directive['directive_id']} word for word."
    return None


def verdict(call):
    tool, args = call.get("tool_name", ""), call.get("tool_input") or {}
    target = str(args.get("file_path") or args.get("path") or "").replace("\\", "/")
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit") and target and inside_home(target):
        if SECRET.search(target) or OWNED.search(target):
            return "This file belongs to oqa (session state, evidence, workspace or knowledge). Change it with an oqa command, not by hand: oqa knowledge learn, oqa analyze --submit, oqa ask / answer, oqa next."
    if tool in ("Read", "Grep", "Glob") and target and SECRET.search(target):
        return "Signed-in cookies and passwords are never read: they are used by oqa only."
    if tool == "Agent":
        return spawn_verdict(args)
    if tool == "SendMessage":
        return message_verdict(args)
    if tool in ("Bash", "PowerShell"):
        command = str(args.get("command", ""))
        if CONFIRM.search(command):
            return "Only the user chooses the cases, confirms the strategy and stops or resumes the test: they do it on the dashboard or run the command in their own terminal. Tell them what is waiting, then `oqa wait` in the background."
        if SECRET_SHELL.search(command):
            return "Signed-in cookies and passwords are never read: they are used by oqa only."
        if SCRIPT.search(command):
            return "A case script is run by oqa only: running one directly skips the evidence checks."
        if WORKER.search(command) and not call.get("agent_id") and "--agent" not in command:
            return "That command belongs to an executor agent, not to the coordinator. Run oqa next: it says which agent to start or message."
    return None


if __name__ == "__main__":
    try:
        message = verdict(json.load(sys.stdin))
    except Exception as error:      # a hook that cannot read its input must not stop the work; but say so, so a broken guard is noticed
        print(f"odoo-test guard could not check this call ({type(error).__name__}); allowed.", file=sys.stderr)
        sys.exit(0)
    if message:
        print(message, file=sys.stderr)
        sys.exit(2)
