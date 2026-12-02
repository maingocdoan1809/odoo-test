"""The host agents of a session: who was issued, in which role, which cases each has done, and what it is working on now.

oqa starts no agent itself. 'oqa next' tells the coordinator to spawn (or message) an agent and registers it here first, so every worker command can be
checked against the registry: a command that needs an executor is refused for anyone else, the coordinator included. Registry file: <session>/agents.json.

    {"_seq": {"executor": 3, ...},
     "exec-1": {"role", "model", "alive", "cur": case|None, "done": [cases], "awaiting": {"directive", "at"}|None, "seen": ts|None, "spawned": ts}}
"""
import time

from .state import GateError
from .store import locked, read_json, write_json

PREFIX = {"planner": "plan", "executor": "exec", "digest": "dig"}

# The model of each role, and how each host names it. The directive prints this table for the coordinator, so it never has to choose.
ROLES = {
    "planner": {"model": "sonnet", "subagent_type": "odoo-test:planner",
                "codex": "the host's mid-tier model (Sonnet class), never the lowest",
                "copilot": "an available Sonnet model ID"},
    "executor": {"model": "haiku", "subagent_type": "odoo-test:worker",
                 "codex": "the lowest Luna model ID listed in the tool schema (fresh context if the tool needs it for a model override)",
                 "copilot": "an available Haiku model ID"},
    "digest": {"model": "sonnet", "subagent_type": "odoo-test:planner",
               "codex": "the host's mid-tier model (Sonnet class)",
               "copilot": "an available Sonnet model ID"},
}


def host_params(role):
    spec = ROLES[role]
    return {"claude_code": {"subagent_type": spec["subagent_type"], "model": spec["model"], "run_in_background": True},
            "codex": {"model": spec["codex"]},
            "copilot": {"tool": "task", "agent_type": "general-purpose", "mode": "background", "model": spec["copilot"], "name": "<agent_id>", "message_tool": "write_agent"},
            "if_the_host_cannot_use_this_model": "stop and tell the user; never substitute another model family"}


def _file(session):
    return session.dir / "agents.json"


def load(session):
    return read_json(_file(session), {}) or {}


def get(session, agent):
    return load(session).get(agent)


def next_id(session, role):
    return f"{PREFIX[role]}-{load(session).get('_seq', {}).get(role, 0) + 1}"


def register(session, role, agent, directive=None, cur=None):
    """Record an issued agent (the id comes from next_id). Returns its record."""
    with locked(_file(session)):
        data = load(session)
        seq = data.setdefault("_seq", {})
        tail = agent.rsplit("-", 1)[-1]
        seq[role] = max(seq.get(role, 0), int(tail) if tail.isdigit() else 0)
        data[agent] = {"role": role, "model": ROLES[role]["model"], "alive": True, "cur": cur, "done": [], "seen": None, "directive": directive,
                       "spawned": time.time(), "awaiting": {"directive": directive, "at": time.time()} if directive else None}
        write_json(_file(session), data)
        return data[agent]


def update(session, agent, **fields):
    with locked(_file(session)):
        data = load(session)
        if agent not in data:
            raise GateError(f"{agent} is not an agent of this session.")
        data[agent].update(fields)
        write_json(_file(session), data)
        return data[agent]


def give(session, agent, directive, cur):
    """A directive hands the agent its next piece of work (a message to an agent that already exists)."""
    return update(session, agent, cur=cur, directive=directive, awaiting={"directive": directive, "at": time.time()})


def finish_case(session, agent, case):
    with locked(_file(session)):
        data = load(session)
        record = data.get(agent)
        if record is not None:
            record["cur"] = None
            if case and case not in record["done"]:
                record["done"].append(case)
            write_json(_file(session), data)


def touch(session, agent):
    """The agent ran an oqa command: it is alive and has seen what it was sent."""
    with locked(_file(session)):
        data = load(session)
        record = data.get(agent)
        if record is None:
            return None
        record["seen"] = time.time()
        record["awaiting"] = None
        write_json(_file(session), data)
    if record.get("cur") and record["role"] == "executor":
        from . import claims

        claims.renew(session, record["cur"], agent)             # any command of the agent shows it is working: its case is not free for someone else
    return record


def idle(session, role="executor"):
    return [(name, record) for name, record in load(session).items()
            if not name.startswith("_") and record["role"] == role and record["alive"] and not record["cur"] and not record["awaiting"]]


def require(session, agent, role, case=None):
    """The check every worker command makes: the caller is an agent this session issued for the role (and, for an executor, holds the case)."""
    if not agent:
        raise GateError(f"This is a {role} command: pass --agent <your id>. The coordinator never runs it; its next step comes from oqa next.")
    record = get(session, agent)
    if record is None or record["role"] != role or not record["alive"]:
        raise GateError(f"{agent} is not a live {role} of this session. Only agents issued by oqa next may run this command.")
    if case and role == "executor":
        from . import claims

        claims.require_owner(session, case, agent)
    touch(session, agent)
    return record


def require_repair(session, agent, case):
    """The agent that ran the case may fix its saved script after the verdict (live script, live replay): it is the one repairing it now."""
    record = get(session, agent) if agent else None
    if record is None or record["role"] != "executor" or not record["alive"] or record.get("cur") != case:
        raise GateError(f"{agent or 'no agent'} is not repairing {case}: only the executor that ran it, when oqa next sent it the repair, may fix its script.")
    touch(session, agent)
    return record
