"""The one shape oqa next answers in. A directive is a single thing the coordinator must do now, with everything it needs to do it: for an agent, the model, the
agent type and the finished prompt. The coordinator decides nothing: it carries the directive out as written and calls oqa next again.

    action   spawn_agent    start a new agent (host.* says how, prompt is the whole brief)
             message_agent  send the next piece of work to an agent that already exists (the host's message tool, to=agent_id), so it keeps what it learned
             self           something only the coordinator does itself (prompt says what)
             run            run exactly one oqa command, then call oqa next
             ask_user       tell the user what they owe, with the dashboard link, and wait for them
             wait           nothing to do until an agent reports or the user acts: run the wait command in the background and stop
             done           the session is finished: tell the user where the results are

Stored in <session>/directives.json so the hooks can check that what the coordinator spawns or sends is exactly what was issued."""
import hashlib
import time

from .store import locked, read_json, write_json

ACTIONS = ("spawn_agent", "message_agent", "self", "run", "ask_user", "wait", "done")

MUST = {
    "spawn_agent": ["Start one sub-agent for each entry of agents with your host's sub-agent tool (Claude Code: Agent; Copilot CLI: the task tool with host.copilot's agent_type, mode and name=agent_id; Codex: the spawn tool), in the background, with that entry's prompt word for word and the model listed under host.<your host>. Only Claude Code takes subagent_type.",
                    "When the agent reports, run oqa next --done <agent_id> --directive <directive_id> --report-file <file with its final report>."],
    "message_agent": ["Send the message word for word to the agent_id with your host's way of messaging a running sub-agent (Claude Code: SendMessage; Copilot CLI: write_agent or the equivalent). If the host has none, resume that same agent with the same text. Do NOT spawn a new agent for this work.",
                      "When the agent reports, run oqa next --done <agent_id> --directive <directive_id> --report-file <file with its final report>."],
    "self": ["Do what the prompt says yourself, then run oqa next."],
    "run": ["Run exactly the command given, then run oqa next."],
    "ask_user": ["Tell the user what they owe and give the dashboard link in the conversation, start the wait command in the background, then stop."],
    "wait": ["Start the wait command in the background and stop. oqa next again when it returns or an agent reports."],
    "done": ["Tell the user the result and where it is."],
}
MUST_NOT = {
    "spawn_agent": ["Change the prompt, the model or the agent type.", "Do the agent's work yourself.", "Spawn a different agent instead."],
    "message_agent": ["Spawn a new agent for it.", "Shorten or add to the message."],
    "self": ["Run a worker command (oqa live, fixture, pgadmin, tool): those belong to executors."],
    "run": ["Run anything else first."],
    "ask_user": ["Answer, confirm, resume or stop for the user."],
    "wait": ["Start any work meanwhile."],
    "done": [],
}


def sha(text):
    return hashlib.sha256((text or "").strip().encode("utf-8")).hexdigest()[:16]


def _file(session):
    return session.dir / "directives.json"


def load(session):
    return read_json(_file(session), {"seq": 0, "items": {}}) or {"seq": 0, "items": {}}


def get(session, directive_id):
    return load(session)["items"].get(directive_id)


def next_id(session):
    return f"d-{load(session)['seq'] + 1:04d}"


def make(session, action, step, why, **fields):
    """Build and keep one directive. 'agents' entries carry their finished prompt (or message) under 'prompt'/'message'; only its hash is kept on file."""
    assert action in ACTIONS, action
    with locked(_file(session)):
        data = load(session)
        data["seq"] += 1
        did = f"d-{data['seq']:04d}"
        directive = {"directive_id": did, "action": action, "step": step, "why": why, **fields,
                     "coordinator_must": MUST[action], "coordinator_must_not": MUST_NOT[action]}
        kept = [{key: value for key, value in agent.items() if key not in ("prompt", "message")} for agent in fields.get("agents", [])]
        data["items"][did] = {**directive, "agents": kept, "issued_at": time.time()}
        data["items"] = dict(list(data["items"].items())[-200:])
        write_json(_file(session), data)
    return directive


def agent_entry(role, agent_id, case, prompt, host, description, **extra):
    return {"role": role, "agent_id": agent_id, "case": case, "host": host, "description": description, "prompt": prompt, "prompt_sha": sha(prompt), **extra}


def message_entry(role, agent_id, case, message, summary, **extra):
    return {"role": role, "agent_id": agent_id, "reuse": True, "tool": "SendMessage", "to": agent_id, "case": case, "summary": summary, "message": message,
            "prompt_sha": sha(message), **extra}
