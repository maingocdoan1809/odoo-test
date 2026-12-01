"""Acceptance-suite stand-in for the host: it plays the coordinator that Claude Code or Copilot CLI is in real use. It does exactly what oqa next says: starts each agent
the directives name (one 'claude --print' process, with the model of the directive), sends a message_agent directive to the SAME agent by resuming its Claude session, and
reports each agent back with oqa next --done. This belongs to the test harness only: oqa itself starts no model."""
import json
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oqa import agents, flow  # noqa: E402
from oqa.state import GateError  # noqa: E402
from oqa.store import read_json  # noqa: E402

HIDDEN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
POLL = 3.0


class Host:
    """The Agent and SendMessage tools of the host, as Claude CLI processes: agent id -> Claude session id, so a message continues the agent where it stopped."""

    def __init__(self, session, timeout):
        self.session, self.timeout, self.claude_sessions, self.pool, self.running = session, timeout, {}, ThreadPoolExecutor(max_workers=16), {}
        self.counts = {"spawned": 0, "messaged": 0}
        self.models = {}
        self.api_error = False                      # the Claude API refused (usage limit, outage): no agent can work, so do not start more

    def start(self, entry, message=False):
        agent = entry["agent_id"]
        text = entry["message"] if message else entry["prompt"]
        model = (entry.get("host") or {}).get("claude_code", {}).get("model") or self.models.get(agent) or "haiku"
        self.models[agent] = model
        self.counts["messaged" if message else "spawned"] += 1
        self.running[agent] = self.pool.submit(self._run, agent, text, model)

    def _run(self, agent, text, model):
        folder = self.session.dir / "logs" / agent
        folder.mkdir(parents=True, exist_ok=True)
        scratch = Path(tempfile.gettempdir()) / "oqa" / self.session.id / agent         # where the agent writes its files: the same folder its prompt names
        scratch.mkdir(parents=True, exist_ok=True)
        args = [shutil.which("claude"), "--print", "--output-format", "json", "--model", model, "--disable-slash-commands", "--permission-mode", "dontAsk", "--allowedTools", "Bash,Write,Edit,Read"]
        if self.claude_sessions.get(agent):
            args += ["--resume", self.claude_sessions[agent]]
        try:
            done = subprocess.run(args, input=text, capture_output=True, text=True, encoding="utf-8", timeout=self.timeout, cwd=scratch, creationflags=HIDDEN)
        except subprocess.TimeoutExpired:
            (folder / "worker.log").open("a", encoding="utf-8").write(f"timed out after {self.timeout}s\n")
            return "The agent timed out."
        with (folder / "worker.log").open("a", encoding="utf-8") as log:
            log.write(done.stdout + done.stderr + "\n----\n")
        try:
            data = json.loads(done.stdout)
            if data.get("terminal_reason") == "api_error":
                self.api_error = True
            self.claude_sessions[agent] = data.get("session_id") or self.claude_sessions.get(agent)
            return str(data.get("result") or "")
        except ValueError:
            return done.stdout[-3000:]

    def finished(self):
        out = [(agent, future.result()) for agent, future in list(self.running.items()) if future.done()]
        for agent, _ in out:
            del self.running[agent]
        return out


def _carry_out(host, answer):
    """What a coordinator does with directives: only agents are started here; the harness runs the report itself."""
    for directive in answer["directives"]:
        if directive["action"] == "spawn_agent":
            for entry in directive["agents"]:
                host.start(entry)
        elif directive["action"] == "message_agent":
            for entry in directive["agents"]:
                host.start(entry, message=True)


def run(session, worker_model="haiku", coordinator_model="sonnet", timeout=480, limit=3600):
    """Do what oqa next says until every case is settled or the time limit is reached."""
    if not shutil.which("claude"):
        raise GateError("The harness needs the Claude CLI to stand in for the host's agents.")
    order = (read_json(session.dir / "strategy.json", {}) or {})["order"]
    host = Host(session, timeout)
    began, idle = time.monotonic(), 0
    answer = flow.step(session)
    _carry_out(host, answer)
    while time.monotonic() - began < limit:
        state = session.state()
        settling = state["phase"] == "REPORT" and flow.busy_count(session)
        if (state["phase"] != "EXECUTE" and not settling) or state.get("stopped") or state.get("waiting"):
            break
        if host.api_error:
            print("The Claude API refused the agents (usage limit or outage): stopping the harness.", flush=True)
            break
        reports = host.finished()
        if not reports and not host.running and all(d["action"] == "wait" for d in answer["directives"]):
            idle += 1
            if idle >= 4:
                break                                              # nothing running and, four polls in a row, nothing to hand out: stuck
        else:
            idle = 0
        for agent, text in reports:
            report = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8")
            report.write(text)
            report.close()
            answer = flow.step(session, done=agent, report_file=report.name)
            Path(report.name).unlink(missing_ok=True)
            _carry_out(host, answer)
        if not reports:
            time.sleep(POLL)
            answer = flow.step(session)
            _carry_out(host, answer)
    for future in host.running.values():
        future.cancel()
    state = session.state()
    registry = {name: {"role": rec["role"], "model": rec["model"], "cases": rec["done"]} for name, rec in agents.load(session).items() if not name.startswith("_")}
    return {"phase": state["phase"], "results": state["results"], "pending": [case for case in order if case not in state["results"]],
            "agents": {**host.counts, "registry": registry}}
